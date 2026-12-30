"""What a collapsed panel's header says and which panels are open (openspec
outlook-page-less-text, D3, D4, specs settings-page): panels.py, then the page."""

import copy
import re
from html import unescape

import pytest
from starlette.testclient import TestClient

from lollo_outlook.app import create_app
from lollo_outlook.levels import LEVELS
from lollo_outlook.panels import Panel, Screening, panels
from lollo_outlook.screenstore import Withheld

from .conftest import NAVIGATE, ORIGIN, PEER, make_jwt, panel, verdict
from .planner import turn_on as turn_planner_on
from .teams import graph_token, sign_in
from .teams import turn_on as turn_teams_on

SITES, ONEDRIVE = "example.sharepoint.com", "example-my.sharepoint.com"
OK = Screening(on=True, works=True, withheld=0)
IDS = ["hosts", "email", "screening", "sharepoint", "teams", "planner"]


def status(**over):
    """Everything off, with these keys of its sections changed: teams={"on": True}."""
    base = {
        "signin": {"refused": [], "allowed": [], "stopped_by": ""},
        "sharepoint": {"on": False, "hosts": [], "refused_sites": []},
        "teams": {"on": False, "state": "not connected", "allowed": False, "level": "", "only_reads": False},
        "planner": {"on": False, "state": "not connected", "level": "", "plans": 0},
        "policy": {"sharepointAddress": SITES, "sharepointSites": []},
    }
    given = copy.deepcopy(base)
    for section, changed in over.items():
        given[section] |= changed
    return given


def sharepoint(sites, onedrive, *asked):
    states = zip((SITES, ONEDRIVE), (sites, onedrive), strict=True)
    return {"on": True, "hosts": [{"host": host, "state": state} for host, state in states], "refused_sites": list(asked)}


def listed(*sites):
    return {"sharepointSites": list(sites)}


YES, NO, WAIT = "connected", "not connected", "connecting"
TEAMS = {"on": True, "state": YES, "allowed": True, "level": "readonly"}


@pytest.mark.parametrize(
    ("name", "over", "text", "marked"),
    [
        ("hosts", {"signin": {"allowed": ["a.example.com"]}}, "1 allowed", False),
        ("hosts", {"signin": {"refused": ["a.example.com", "b.example.com"], "allowed": ["c.example.com"]}}, "2 to review", False),
        ("hosts", {"signin": {"refused": ["a.example.com"], "stopped_by": "a.example.com"}}, "1 to review", True),
        ("sharepoint", {}, "Off", False),
        ("sharepoint", {"sharepoint": sharepoint(WAIT, NO), "policy": listed("/sites/finance")}, "Connecting", False),
        ("sharepoint", {"sharepoint": sharepoint(NO, NO)}, "Sign-in needed", True),
        ("sharepoint", {"sharepoint": sharepoint(NO, YES), "policy": listed("/sites/finance")}, "Sign-in needed", True),
        ("sharepoint", {"sharepoint": sharepoint(YES, NO), "policy": listed("/personal/alfred")}, "Sign-in needed", True),
        ("sharepoint", {"sharepoint": sharepoint(NO, NO, "/sites/x"), "policy": listed("/sites/finance")}, "Sign-in needed", True),
        ("sharepoint", {"sharepoint": sharepoint(YES, NO, "/sites/x"), "policy": listed("/sites/finance")}, "1 site asked for", True),
        ("sharepoint", {"sharepoint": sharepoint(YES, YES, "/sites/x", "/sites/y")}, "2 sites asked for", True),
        ("sharepoint", {"sharepoint": sharepoint(YES, NO), "policy": listed("/sites/finance")}, "Connected", False),
        ("sharepoint", {"sharepoint": sharepoint(YES, YES), "policy": listed("/Personal/alfred", "/teams/x")}, "Connected", False),
        ("sharepoint", {"sharepoint": sharepoint(YES, YES)}, "No sites listed", True),
        ("sharepoint", {"sharepoint": sharepoint(NO, YES)}, "No sites listed", True),
        ("teams", {}, "Off", False),
        ("teams", {"teams": {**TEAMS, "state": WAIT}}, "Connecting", False),
        ("teams", {"teams": {**TEAMS, "state": NO, "allowed": False}}, "Not connected", True),
        ("teams", {"teams": {**TEAMS, "allowed": False, "level": ""}}, "Agents can't read", True),
        ("teams", {"teams": TEAMS}, "Connected, readonly", False),
        ("teams", {"teams": {**TEAMS, "level": "self-messages"}}, "Connected, self-messages", False),
        ("teams", {"teams": {**TEAMS, "level": "self-messages", "only_reads": True}}, "Connected, readonly", False),
        ("planner", {}, "Off", False),
        ("planner", {"planner": {"on": True, "state": WAIT, "level": "edit"}}, "Connecting", False),
        ("planner", {"planner": {"on": True, "state": NO, "level": "edit"}}, "Not connected", True),
        ("planner", {"planner": {"on": True, "state": YES}}, "Connected, level off", False),
        ("planner", {"planner": {"on": True, "state": YES, "level": "readonly"}}, "Connected, readonly", False),
        ("planner", {"planner": {"on": True, "state": YES, "level": "create"}}, "Connected, create, no plans listed", False),
        ("planner", {"planner": {"on": True, "state": YES, "level": "edit", "plans": 1}}, "Connected, edit", False),
        ("planner", {"planner": {"on": True, "state": NO, "level": "edit", "plans": 0}}, "Not connected", True),
    ],
)
def test_the_status_of_a_service(name, over, text, marked):
    said = panels(status(**over), OK)[name]
    assert (said.text, said.marked) == (text, marked)


@pytest.mark.parametrize(
    ("screening", "text", "marked"),
    [
        (Screening(False, False, 3), "Off", False),
        (Screening(True, False, 1), "On, not working", True),
        (Screening(True, True, 3), "3 withheld", True),
        (Screening(True, True, 0, unscreened=12), "On, 12 unscreened", False),
        (Screening(True, True, 3, unscreened=12), "3 withheld", True),
        (Screening(True, False, 0, unscreened=12), "On, not working", True),
        (Screening(False, True, 0, unscreened=12), "Off", False),
        (OK, "On", False),
    ],
)
def test_the_status_of_screening(screening, text, marked):
    said = panels(status(), screening)["screening"]
    assert (said.text, said.marked) == (text, marked)


def test_which_panels_are_open():
    def opened(given, errors=()):
        return [name for name, one in panels(given, OK, errors).items() if one.open]

    assert list(panels(status(), OK)) == IDS
    assert opened(status()) == ["email"] and panels(status(), OK)["email"] == Panel("", False, True)
    refused = {"refused": ["a.example.com"]}
    assert opened(status(signin=refused)) == ["email"]
    assert opened(status(signin={**refused, "stopped_by": "a.example.com"})) == ["hosts", "email"]
    for name in IDS:
        assert set(opened(status(), [name])) == {"email", name}


def test_no_status_holds_text_from_others():
    """Only the module's own words, a level and numbers, whatever the names say."""
    words = re.compile(
        r"|Off|On|On, not working|Connecting|Connected|Not connected|Sign-in needed|Agents can't read|No sites listed"
        r"|\d+ (to review|allowed|withheld|sites? asked for)|On, \d+ unscreened|Connected, (level off|[a-z-]+)(, no plans listed)?"
    )
    evil = "evil.example.com"
    for state in (YES, NO, WAIT):
        given = status(
            signin={"refused": [evil], "allowed": [evil], "stopped_by": evil},
            sharepoint=sharepoint(state, state, f"/sites/{evil}"),
            teams={**TEAMS, "state": state, "why": evil},
            planner={"on": True, "state": state, "level": "full", "why": evil},
            policy=listed(f"/sites/{evil}"),
        )
        for one in panels(given, OK).values():
            assert words.fullmatch(one.text) and "evil" not in one.text


# ── the page ─────────────────────────────────────────────────────────────────


@pytest.fixture
def page(service, authenticator, signing_key):
    sign_in(service)
    with TestClient(create_app(service, authenticator, ORIGIN), base_url=ORIGIN, follow_redirects=False, client=PEER) as client:
        client.headers["cf-access-jwt-assertion"] = make_jwt(signing_key)
        yield client


@pytest.fixture
def both(service, fake_teams, fake_planner):
    """Connects Teams and Planner, with the one token they share."""

    def connect(sends=True, teams="readonly", planner="readonly"):
        chats = "Chat.ReadWrite" if sends else "Chat.Read"
        fake_teams.token = fake_planner.token = graph_token(scp=f"{chats} Group.ReadWrite.All User.Read")
        service.graph.clear()
        turn_teams_on(service, fake_teams, level=teams)
        turn_planner_on(service, fake_planner, level=planner)

    return connect


def show(page):
    r = page.get("/outlook/", headers=NAVIGATE)
    assert r.status_code == 200, r.text
    return r.text


def post(page, path, **form):
    form["csrf"] = re.search(r'name="csrf" value="([^"]+)"', show(page))[1]
    return page.post(f"/outlook/{path}", data=form, headers={**NAVIGATE, "origin": ORIGIN})


def opened(html):
    return [tag[1] for tag in re.finditer(r'<details class="[^"]*" id="([^"]+)"( open)?>', html) if tag[2]]


def header(html, name):
    """(title, status, whether it is marked) of a panel's header."""
    summary = " ".join(panel(html, name).partition("<summary>")[2].partition("</summary>")[0].split())
    title = re.search(r"<h2>(.*?)</h2>", summary)[1]
    found = re.search(r'<span class="panel-status( marked)?">(.*?)</span>', summary)
    return (title, unescape(found[2]), bool(found[1])) if found else (title, "", False)


def test_the_order_and_what_a_plain_visit_shows(page, service):
    html = show(page)
    assert re.findall(r'<(?:section|details) class="[^"]*" id="([^"]+)"', html) == ["signin", *IDS[1:]]
    assert opened(html) == ["email"] and 'id="hosts"' not in html
    assert header(html, "email") == ("Email", "", False)
    for name, title in (
        ("screening", "Screen mail before agents read it"), ("sharepoint", "SharePoint"), ("teams", "Teams chats"), ("planner", "Planner"),
    ):  # fmt: skip
        assert header(html, name) == (title, "Off", False)
    service.hosts.allow("sso.example.com")
    html = show(page)
    assert 'id="hosts"' in panel(html, "signin") and opened(html) == ["email"]
    assert header(html, "hosts") == ("Sign-in hosts", "1 allowed", False)


def test_the_headers_say_how_each_service_stands(page, service, both):
    both(teams="self-messages", planner="edit")
    service.screening.set_enabled(True)
    for number in range(3):
        kept = Withheld(f"k{number}", "message", "", "evil@example.com", "2026-01-20T09:00:00Z", "Nothing here: all fine", verdict("suspect"))
        service.screening.withhold(kept)
    html = show(page)
    assert header(html, "screening")[1:] == ("3 withheld", True)
    assert header(html, "teams")[1:] == ("Connected, self-messages", False)
    assert header(html, "planner")[1:] == ("Connected, edit, no plans listed", False)
    assert opened(html) == ["email"]
    both(sends=False, teams="self-messages")
    assert header(show(page), "teams")[1:] == ("Connected, readonly", False)


def test_screening_that_does_not_work_comes_first(page, service, fake_screen):
    service.screening.set_enabled(True)
    assert header(show(page), "screening")[1:] == ("On", False)
    service.screening.count_unscreened("a")
    assert header(show(page), "screening")[1:] == ("On, 1 unscreened", False)
    service.screening.withhold(Withheld("k", "message", "", "", "2026-01-20T09:00:00Z", "x", verdict("suspect")))
    fake_screen.down = True
    assert header(show(page), "screening")[1:] == ("On, not working", True)
    service.screening.set_enabled(False)
    assert header(show(page), "screening")[1:] == ("Off", False), "whatever is still listed"


def test_refused_hosts_are_no_alarm_unless_one_stopped_the_sign_in(page, service):
    for host in ("ads.example.com", "sso.example.com"):
        service.hosts.note_refused(host)
    html = show(page)
    assert header(html, "hosts")[1:] == ("2 to review", False) and opened(html) == ["email"]
    service.signin._stopped_by = ("sso.example.com",)
    html = show(page)
    assert header(html, "hosts")[1:] == ("2 to review", True) and opened(html) == ["hosts", "email"]
    assert 'name="host" value="sso.example.com"' in panel(html, "hosts")
    post(page, "signin/hosts/allow", host="sso.example.com")
    html = show(page)
    assert header(html, "hosts")[1:] == ("1 to review", False) and opened(html) == ["email"]


@pytest.mark.parametrize(
    ("path", "form", "name"),
    [
        ("signin/hosts/allow", {"host": "https://x/"}, "hosts"),
        ("screening/trusted", {"trusted": "@example.com"}, "screening"),
        ("screening/release", {"key": "gone"}, "screening"),
        ("sharepoint", {"sharepoint_level": "readonly", "sharepoint_address": "nowhere"}, "sharepoint"),
        ("sharepoint/sites/add", {"site": "/sites/gone"}, "sharepoint"),
        ("teams/level", {"teams_level": "readonly"}, "teams"),
        ("planner/settings", {"planner_level": "full"}, "planner"),
    ],
)
def test_the_panel_with_an_error_is_open(page, service, path, form, name):
    service.hosts.allow("sso.example.com")
    r = post(page, path, **form)
    assert r.status_code >= 400 and sorted(opened(r.text)) == sorted({"email", name})
    # A host's own error is said in the panel around it, above.
    assert 'role="alert"' in panel(r.text, "signin" if name == "hosts" else name)
    assert opened(show(page)) == ["email"], "it starts as usual the next time"


def test_the_email_panel_names_each_level_and_saves(page, service):
    email = panel(show(page), "email")
    group = email[email.index("<fieldset") : email.index("</fieldset>")]
    assert "<legend>What agents may do</legend>" in group
    assert re.findall(r'<label for="level_[a-z]+">([^<]+)</label>', group) == ["Mail", "Calendar", "Tasks"]
    r = post(page, "policy", level_mail="readonly", level_tasks="manage", shared_mailboxes="team@example.com")
    assert r.status_code == 303 and service.policy.shared_mailboxes == ("team@example.com",)
    assert [service.policy.level(name) for name in ("mail", "calendar", "tasks")] == ["readonly", None, "manage"]


def test_every_information_button_names_what_it_opens(page, both):
    pages = [show(page)]
    both()
    pages.append(show(page))
    for html, expected in zip(pages, (3, 4), strict=True):
        buttons = re.findall(r'<button type="button" class="info" popovertarget="([^"]+)" aria-label="(About [^"]+)">i</button>', html)
        assert len(buttons) == expected == html.count("popovertarget") == html.count("<div popover")
        assert len({target for target, _ in buttons}) == len({label for _, label in buttons}) == expected
        for target, _ in buttons:
            assert html.count(f'<div popover class="note" id="{target}">') == 1
        for label in re.findall(r"<label\b.*?</label>", html, re.DOTALL):
            assert "<button" not in label, "its click would choose the level too"


def test_the_page_loads_the_script_that_follows_links(page):
    assert '<script src="/outlook/panels.js" defer></script>' in show(page)
    r = page.get("/outlook/panels.js")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/javascript")


def test_every_level_says_what_it_adds(page, both):
    both()
    html = show(page)
    for name in ("teams", "planner"):
        lines = re.findall(r"<span><strong>([a-z-]+)</strong>: *([^<]*)", panel(html, name))
        assert [level for level, _ in lines if level != "off"] == list(LEVELS[name]) and all(said.strip() for _, said in lines)
