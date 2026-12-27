"""SharePoint's address and site list, and its section on the page (openspec
sharepoint-read-only, D7)."""

import json
import re

import pytest
from starlette.testclient import TestClient

from lollo_outlook.app import create_app
from lollo_outlook.levels import (
    MAX_SITES,
    InvalidPolicy,
    Policy,
    apply_update,
    parse_policy,
    policy_to_json,
    site_of,
)
from lollo_outlook.service import MAX_REFUSED_SITES
from lollo_outlook.signin import SHAREPOINT_AGAIN, SigninError

from .conftest import NAVIGATE, ORIGIN, PEER, connect, make_jwt
from .sharepoint import ONEDRIVE, SITES, fedauth, turn_on

ON = {"levels": {"sharepoint": "readonly"}, "sharepointAddress": SITES}

# ── the policy ───────────────────────────────────────────────────────────────


def test_off_until_the_person_turns_it_on():
    old = {"levels": {"mail": "send", "calendar": "readonly", "tasks": None}, "allowedRecipients": ["@example.com"]}
    policy = parse_policy(old)  # a file from before SharePoint
    assert policy.level("sharepoint") is None and policy.sharepoint_hosts == () and policy.sharepoint_sites == ()
    assert policy.level("mail") == "send" and policy.allowed_recipients == ("@example.com",)


def test_the_address_gives_both_hosts():
    policy = apply_update(Policy(), {**ON, "sharepointAddress": " Example.SharePoint.com "})
    assert policy.sharepoint_hosts == (SITES, ONEDRIVE)
    loaded = parse_policy(policy_to_json(policy))
    assert (loaded.sharepoint_hosts, loaded.sharepoint_sites) == (policy.sharepoint_hosts, policy.sharepoint_sites)
    assert apply_update(policy, {"levels": {"sharepoint": None}}).sharepoint_hosts == ()


@pytest.mark.parametrize(
    "address",
    [
        "https://example.sharepoint.com/sites/finance",
        "https://example.sharepoint.com",
        "example.sharepoint.com/",
        "example.sharepoint.com:443",
        "alfred@example.sharepoint.com",
        "example.sharepoint.com.example.net",
        "example-my.sharepoint.com",
        "example-admin.sharepoint.com",
        "a.example.sharepoint.com",
        "sharepoint.com",
        ".sharepoint.com",
        "example.sharepoint.com.",
        "ex\u0430mple.sharepoint.com",
        "example.sharepoint.de",
    ],
)
def test_anything_but_one_tenants_address_is_refused(address):
    with pytest.raises(InvalidPolicy, match=r"example\.sharepoint\.com"):
        apply_update(Policy(), {**ON, "sharepointAddress": address})
    # In a file it loads as off, never as another host.
    loaded = parse_policy({"levels": {"sharepoint": "readonly", "mail": "readonly"}, "sharepointAddress": address})
    assert loaded.sharepoint_hosts == () and loaded.level("sharepoint") is None and loaded.level("mail") == "readonly"


def test_it_needs_an_address_and_has_one_level():
    with pytest.raises(InvalidPolicy, match="needs your address"):
        apply_update(Policy(), {"levels": {"sharepoint": "readonly"}})
    with pytest.raises(InvalidPolicy, match="Unknown sharepoint level"):
        apply_update(Policy(), {"levels": {"sharepoint": "full"}, "sharepointAddress": SITES})
    assert parse_policy({"levels": {"sharepoint": "full"}, "sharepointAddress": SITES}).sharepoint_hosts == ()


@pytest.mark.parametrize(
    "entry",
    [
        "/sites/finance/Shared Documents",
        "/sites/",
        "/sites",
        "finance",
        "/",
        "/hr/finance",
        "/sites/..",
        '/sites/a"b',
        "/sites/*",
        "/sites/a%2fb",
        "/sites/a\\b",
        "/sites/a\u202eb",
        "https://example.sharepoint.com/sites/finance",
        "/sites/" + "a" * 129,
    ],
)
def test_an_entry_that_is_no_site_is_refused(entry):
    with pytest.raises(InvalidPolicy, match="/sites/name"):
        apply_update(Policy(), {**ON, "sharepointSites": ["/sites/finance", entry]})
    loaded = parse_policy({**ON, "sharepointSites": ["/sites/finance", entry, 5, None]})
    assert loaded.sharepoint_sites == ("/sites/finance",)


def test_the_list_is_kept_as_typed_once_each_and_at_most_so_many():
    policy = apply_update(Policy(), {**ON, "sharepointSites": ["/Sites/Finance", "/sites/finance", " /teams/Design ", ""]})
    assert policy.sharepoint_sites == ("/sites/Finance", "/teams/Design")
    many = [f"/sites/s{i}" for i in range(MAX_SITES + 1)]
    assert len(apply_update(Policy(), {**ON, "sharepointSites": many[1:]}).sharepoint_sites) == MAX_SITES
    with pytest.raises(InvalidPolicy, match="At most 50"):
        apply_update(Policy(), {**ON, "sharepointSites": many})


def test_another_address_empties_the_earlier_ones_list():
    policy = apply_update(Policy(), {**ON, "sharepointSites": ["/sites/finance"]})
    # Also when the page's form sends the old list along with it.
    other = apply_update(
        policy, {"sharepointAddress": "other.sharepoint.com", "sharepointSites": ["/sites/finance", "/sites/new"]}
    )
    assert other.sharepoint_sites == ("/sites/new",)
    assert apply_update(policy, {"sharepointAddress": SITES}).sharepoint_sites == ("/sites/finance",)


@pytest.mark.parametrize(
    ("listed", "path", "allowed"),
    [
        ("/sites/fin", "/sites/finance/a.docx", False),
        ("/sites/finance", "/sites/fin/a.docx", False),
        ("/sites/Finance", "/sites/finance/a.docx", True),
        ("/sites/finance", "/SITES/FINANCE/a.docx", True),
        ("/sites/finance", "/sites/finance", True),
        ("/sites/finance", "/sites/finance/below/Shared Documents/a.docx", True),
        ("/sites/finance", "/teams/finance/a.docx", False),
        ("/sites/finance", "/x/sites/finance/a.docx", False),
        ("/personal/alfred_example_com", "/personal/hal_example_com/Documents/a.docx", False),
        ("/personal/alfred_example_com", "/personal/alfred_example_com/Documents/a.docx", True),
        ("", "/sites/finance/a.docx", False),
        ("/sites/finance", "", False),
    ],
)
def test_a_path_is_matched_by_whole_segments(listed, path, allowed):
    policy = Policy(sharepoint_sites=(listed,) if listed else ())
    assert policy.lists_site(path) is allowed


def test_the_site_of_a_path():
    assert site_of("/Sites/Finance/a/b") == "/sites/Finance"
    assert [site_of(p) for p in ("", "/", "/sites", "/sites/", "sites/finance", "/lists/x/y")] == [""] * 6


# ── the page ─────────────────────────────────────────────────────────────────


@pytest.fixture
def page(service, authenticator, signing_key):
    connect(service)
    with TestClient(create_app(service, authenticator, ORIGIN), base_url=ORIGIN, follow_redirects=False, client=PEER) as client:
        client.headers["cf-access-jwt-assertion"] = make_jwt(signing_key)
        # Turning it on would open the sign-in browser, which there is none of here.
        service.signin.connect_sharepoint = lambda: service.connects.append(True)
        service.connects = []
        yield client


def show(page):
    r = page.get("/outlook/", headers=NAVIGATE)
    assert r.status_code == 200
    return r.text


def post(page, path, csrf=True, origin=ORIGIN, **form):
    if csrf:
        form["csrf"] = re.search(r'name="csrf" value="([^"]+)"', show(page))[1]
    return page.post(f"/outlook/{path}", data=form, headers={**NAVIGATE, "origin": origin})


def save(page, level="readonly", address=SITES, sites="/sites/finance"):
    return post(page, "sharepoint", sharepoint_level=level, sharepoint_address=address, sharepoint_sites=sites)


def test_the_section_says_what_it_is_and_saves(page, service):
    html = show(page)
    section = html[html.index('id="sharepoint"') : html.index('id="screening"')]
    for said in ("never change, share or delete", "own limit, not Microsoft's", "ask your IT", "Nothing checks the text inside a file"):
        assert said in section
    assert "Sign in to SharePoint" not in section
    r = save(page, sites="/sites/finance\r\n/personal/alfred_example_com")
    assert (r.status_code, r.headers["location"]) == (303, "/outlook/#sharepoint")
    assert service.policy.sharepoint_hosts == (SITES, ONEDRIVE) and service.connects == [True]
    assert service.policy.sharepoint_sites == ("/sites/finance", "/personal/alfred_example_com")
    html = show(page)
    assert SITES in html and ONEDRIVE in html and html.count("not connected") == 2


def test_saving_the_other_levels_leaves_sharepoint_as_it_was(page, service):
    save(page)
    service.sharepoint.keep(service.store.connection, SITES, [fedauth(SITES)])
    before = json.dumps(policy_to_json(service.policy)["sharepointSites"])
    assert "level_sharepoint" not in show(page)
    assert post(page, "policy", level_mail="send").status_code == 303
    assert service.policy.level("mail") == "send" and service.policy.level("sharepoint") == "readonly"
    assert service.policy.sharepoint_address == SITES
    assert json.dumps(policy_to_json(service.policy)["sharepointSites"]) == before
    assert service.sharepoint.cookies(SITES) is not None
    # And the other way round.
    save(page, sites="/sites/hr")
    assert service.policy.level("mail") == "send"


@pytest.mark.parametrize("address", ["https://example.sharepoint.com/sites/finance", "example-my.sharepoint.com", ""])
def test_a_refused_address_changes_nothing_and_shows_the_form_to_use(page, service, address):
    r = save(page, address=address)
    assert r.status_code == 400 and "as example.sharepoint.com" in r.text and "Nothing was changed" in r.text
    assert f'value="{address}"' in r.text and "/sites/finance</textarea>" in r.text  # what was typed stays
    assert service.policy.sharepoint_hosts == () and service.connects == []


def test_each_form_needs_its_token_and_this_page(page, service):
    save(page)
    service.note_refused_site("/sites/design")
    forms = [
        ("sharepoint", {"sharepoint_level": ""}),
        ("sharepoint/sites/add", {"site": "/sites/design"}),
        ("sharepoint/signin", {}),
    ]
    for path, form in forms:
        assert post(page, path, csrf=False, **form).status_code == 403
        assert post(page, path, origin="https://evil.example.com", **form).status_code == 403
    page.headers.pop("cf-access-jwt-assertion")
    for path, form in forms:
        assert page.post(f"/outlook/{path}", data=form, headers={**NAVIGATE, "origin": ORIGIN}).status_code in (401, 403)
    assert service.policy.sharepoint_hosts and service.policy.sharepoint_sites == ("/sites/finance",)


def test_every_control_has_a_label_and_works_without_script(page, service):
    save(page)
    service.note_refused_site("/sites/design")
    html = show(page)
    section = html[html.index('id="sharepoint"') : html.index('id="screening"')]
    controls = set(re.findall(r'<(?:input|select|textarea) id="([^"]+)"', section))
    assert controls == {"sharepoint_level", "sharepoint_address", "sharepoint_sites"}
    assert controls == set(re.findall(r'<label for="([^"]+)"', section))
    for hint in re.findall(r'aria-describedby="([^"]+)"', section):
        assert f'id="{hint}"' in section
    # Every action is a form's own button, so the keyboard reaches it; nothing sets an order.
    assert section.count("<form") == section.count("<button") and "tabindex" not in section and "<script" not in section
    assert 'aria-label="Add /sites/design"' in section


def test_a_site_an_agent_asked_for_is_offered_as_text_and_added(page, service):
    save(page)
    odd = "/sites/<img src=x onerror=alert(1)>"
    service.note_refused_site(odd)
    service.note_refused_site("/sites/Design")
    html = show(page)
    assert "Sites an agent asked for" in html and "<img" not in html.replace('<img class="app-icon"', "")
    assert "/sites/&lt;img src=x onerror=alert(1)&gt;" in html
    r = post(page, "sharepoint/sites/add", site="/sites/Design")
    assert r.status_code == 303 and service.policy.sharepoint_sites == ("/sites/finance", "/sites/Design")
    assert service.refused_sites() == [odd]
    # Only what is offered can be added here.
    assert post(page, "sharepoint/sites/add", site="/sites/hr").status_code == 404
    assert "/sites/hr" not in service.policy.sharepoint_sites


def test_the_sites_asked_for_are_few_and_the_latest(service):
    connect(service)
    turn_on(service)
    for i in range(MAX_REFUSED_SITES + 5):
        service.note_refused_site(f"/sites/s{i}")
    service.note_refused_site("/sites/S7")
    service.note_refused_site('/sites/a"b')  # which the list could not hold
    asked = service.refused_sites()
    assert len(asked) == MAX_REFUSED_SITES and asked[:2] == ["/sites/S7", "/sites/s24"]


def test_a_withheld_part_of_a_page_is_shown_as_one(page, service):
    from .conftest import verdict
    from lollo_outlook.screenstore import Withheld

    path = "/sites/finance/SitePages/<b>Plan</b>.aspx"
    service.screening.withhold(
        Withheld("k", "page", path, "", "2026-01-20T09:00:00Z", "Plan (part 2 of 3)", verdict("suspect", "steers_assistant@own"))
    )
    html = show(page)
    assert "SharePoint page /sites/finance/SitePages/&lt;b&gt;Plan&lt;/b&gt;.aspx, 2026-01-20 09:00" in html
    assert "Plan (part 2 of 3)" in html and "unreadable address" not in html and "<b>Plan" not in html


def test_the_page_offers_the_sign_in_and_says_why(page, service):
    save(page)
    service.sharepoint.keep(service.store.connection, SITES, [fedauth(SITES)])
    service.sharepoint.note(ONEDRIVE, SHAREPOINT_AGAIN)
    html = show(page)
    assert "<strong>Sites</strong>" in html and ": connected" in html
    assert f"not connected. {SHAREPOINT_AGAIN}" in html and "/outlook/sharepoint/signin" in html
    service.sharepoint.opening((ONEDRIVE,))
    html = show(page)
    assert ": connecting" in html and "/outlook/sharepoint/signin" not in html

    async def refuse(service_name):
        assert service_name == "sharepoint"
        raise SigninError("Outlook is busy; try again in a minute.")

    service.signin.begin = refuse
    r = post(page, "sharepoint/signin")
    assert r.status_code == 409 and "Outlook is busy" in r.text
