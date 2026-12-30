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

from .conftest import NAVIGATE, ORIGIN, PEER, connect, in_view, make_jwt, panel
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
    section = panel(html, "sharepoint")
    for said in ("never change, share or delete", "own limit, not Microsoft's", "ask your IT", "Nothing checks the text inside a file"):
        assert said in " ".join(section.split())
    limits = " ".join(panel(section, "sharepoint-limits").split())
    for said in ("own limit, not Microsoft's", "ask your IT department first", "Nothing checks the text inside a file"):
        assert said in limits and said not in in_view(section)
    assert "never change, share or delete" in in_view(section) and "Sign in to SharePoint" not in section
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


@pytest.mark.parametrize("address", ["https://example.sharepoint.com.example.net/", "example-admin.sharepoint.com", ""])
def test_a_refused_address_changes_nothing_and_shows_the_form_to_use(page, service, address):
    r = save(page, address=address)
    assert r.status_code == 400 and "as example.sharepoint.com" in r.text and "Nothing was changed" in r.text
    assert f'value="{address}"' in r.text and "/sites/finance</textarea>" in r.text  # what was typed stays
    assert service.policy.sharepoint_hosts == () and service.connects == []


@pytest.mark.parametrize(
    "address", ["https://example.sharepoint.com/sites/hr", "https://example.sharepoint.com/", "example.sharepoint.com/"]
)
def test_an_address_as_the_browser_shows_it_saves_at_once(page, service, address):
    assert save(page, address=address).status_code == 303
    assert service.policy.sharepoint_hosts == (SITES, ONEDRIVE)
    assert service.policy.sharepoint_sites == (("/sites/finance", "/sites/hr") if "/sites/" in address else ("/sites/finance",))


def test_a_link_to_a_page_or_folder_lists_its_site_only_once_the_person_saw_it(page, service):
    r = save(page, address=f"https://{SITES}/sites/hr/SitePages/Home.aspx", sites="/sites/finance/Shared Documents")
    assert r.status_code == 400 and "Nothing is saved yet" in r.text and "Agents may read all of it" in r.text
    assert service.policy.sharepoint_hosts == () and service.policy.sharepoint_sites == () and service.connects == []
    # The form now holds what will be saved.
    assert f'value="{SITES}"' in r.text and "/sites/finance\n/sites/hr</textarea>" in r.text
    assert save(page, sites="/sites/finance\r\n/sites/hr").status_code == 303
    assert service.policy.sharepoint_sites == ("/sites/finance", "/sites/hr")


@pytest.mark.parametrize(
    "link, why",
    [
        ("https://supplier.sharepoint.com/sites/finance", "is on supplier.sharepoint.com, not on example.sharepoint.com"),
        ("https://example.sharepoint.com/:w:/s/finance/EaBcD", "say which site it is"),
    ],
)
def test_a_link_to_another_company_or_to_no_site_is_refused_as_typed(page, service, link, why):
    # With a folder too: its site must not be in the form without the words about it.
    r = save(page, sites=f"{link}\n/sites/hr/Docs")
    assert r.status_code == 400 and why in r.text and f"{link}\n/sites/hr/Docs</textarea>" in r.text
    assert service.policy.sharepoint_sites == () and service.connects == []


def hidden(html, name):
    return re.search(rf'name="{name}" value="([^"]*)"', html)[1]


def test_another_address_keeps_the_site_its_own_link_names(page, service):
    save(page, sites="/sites/finance\n/sites/hr")
    assert save(page, address="https://other.sharepoint.com/sites/finance", sites="/sites/finance\n/sites/hr").status_code == 303
    assert service.policy.sharepoint_address == "other.sharepoint.com"
    assert service.policy.sharepoint_sites == ("/sites/finance",)


def test_a_folder_on_another_address_is_kept_once_the_person_saw_it(page, service):
    save(page)
    r = save(page, address="https://other.sharepoint.com/sites/finance/Docs")
    assert r.status_code == 400 and service.policy.sharepoint_address == SITES
    form = {name: hidden(r.text, name) for name in ("sharepoint_shown", "sharepoint_shown_for")}
    assert form == {"sharepoint_shown": "/sites/finance", "sharepoint_shown_for": "other.sharepoint.com"}
    again = {"sharepoint_level": "readonly", "sharepoint_address": "other.sharepoint.com", "sharepoint_sites": "/sites/finance"}
    # With yet another address, it goes.
    assert post(page, "sharepoint", **{**again, **form, "sharepoint_address": "third.sharepoint.com"}).status_code == 303
    assert service.policy.sharepoint_sites == ()
    assert post(page, "sharepoint", **again, **form).status_code == 303
    assert (service.policy.sharepoint_address, service.policy.sharepoint_sites) == ("other.sharepoint.com", ("/sites/finance",))


def test_every_site_a_folder_stands_for_is_named(page):
    names = [f"/sites/a-rather-long-name-of-a-site-{i}" for i in range(MAX_SITES)]
    r = save(page, sites="\n".join(f"{name}/Docs" for name in names))
    banner = re.search(r'role="alert"><p>(.*?)</p>', panel(r.text, "sharepoint"), re.DOTALL)[1]
    assert r.status_code == 400 and all(name in banner for name in names)


def test_the_forms_script_is_served_and_knows_the_saved_address(page, service):
    save(page)
    assert f'data-saved="{SITES}"' in show(page) and "/outlook/sharepoint.js" in show(page)
    r = page.get("/outlook/sharepoint.js")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/javascript")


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
    section = panel(html, "sharepoint")
    controls = set(re.findall(r'<(?:input|select|textarea) id="([^"]+)"', section))
    assert controls == {"sharepoint_level", "sharepoint_address", "sharepoint_sites"}
    assert controls == set(re.findall(r'<label for="([^"]+)"', section))
    for hint in re.findall(r'aria-describedby="([^"]+)"', section):
        assert f'id="{hint}"' in section
    # Every action is a form's own button, so the keyboard reaches it; nothing sets an order.
    assert section.count("<form") == section.count('<button class="button') and "tabindex" not in section and "<script" not in section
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
