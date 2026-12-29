"""Teams' settings, its section on the page and the review of the chats (openspec
teams-read-only, D4, specs teams-connection)."""

import json
import re

import httpx
import pytest
from starlette.testclient import TestClient

from lollo_outlook.app import create_app
from lollo_outlook.graph_session import NO_CHATS
from lollo_outlook.levels import (
    MAX_PRIVATE_CHATS,
    InvalidPolicy,
    Policy,
    apply_update,
    is_chat_id,
    parse_policy,
    policy_to_json,
)

from .conftest import NAVIGATE, ORIGIN, PEER, call_tool, make_jwt, session
from .teams import ALFRED, CUSTOMER, HAL, LUCIUS, TID, chat_id, graph_token, sign_in, turn_on

ME = [ALFRED, TID]
ON = {"teamsOn": True, "teamsAccount": ME, "levels": {"teams": "readonly"}}

# ── the policy ───────────────────────────────────────────────────────────────


def test_a_file_from_before_teams_loads_with_it_off():
    old = {"levels": {"mail": "send", "calendar": "readonly", "tasks": None}, "allowedRecipients": ["@example.com"]}
    policy = parse_policy(old)
    assert not policy.teams_on and policy.level("teams") is None and policy.teams_private == () and policy.teams_account is None
    assert policy.level("mail") == "send" and policy.allowed_recipients == ("@example.com",)


def test_it_is_kept_as_it_was_saved():
    policy = apply_update(Policy(), {**ON, "teamsPrivate": [chat_id("a"), chat_id("A"), chat_id("b")]})
    assert policy.teams_private == (chat_id("a"), chat_id("b"))
    loaded = policy_to_json(parse_policy(json.loads(json.dumps(policy_to_json(policy)))))
    assert loaded == policy_to_json(policy)
    assert policy.teams_allowed(ALFRED, TID) and policy.keeps_private(chat_id("B"))


@pytest.mark.parametrize(
    "raw",
    [
        {**ON, "teamsOn": "yes"},
        {**ON, "teamsOn": 1},
        {**ON, "teamsAccount": None},
        {**ON, "teamsAccount": [ALFRED]},
        {**ON, "teamsAccount": [ALFRED, ""]},
        {**ON, "teamsAccount": "ab"},
        {**ON, "levels": {"teams": "full"}},
        {**ON, "levels": {"teams": None}},
        {k: v for k, v in ON.items() if k != "teamsOn"},
    ],
)
def test_a_value_it_does_not_know_loads_as_not_allowed(raw):
    assert not parse_policy({**raw, "teamsPrivate": [chat_id("a"), "x", 5]}).teams_allowed(ALFRED, TID)


def test_a_level_counts_only_for_the_reviewed_account():
    policy = parse_policy(ON)
    assert policy.teams_allowed(ALFRED, TID)
    assert not policy.teams_allowed(HAL, TID) and not policy.teams_allowed(ALFRED, "other")
    moved = apply_update(parse_policy({**ON, "teamsPrivate": [chat_id("a")]}), {"teamsAccount": [HAL, TID], "levels": {"teams": None}})
    assert moved.teams_private == () and not moved.teams_allowed(HAL, TID)


def test_a_malformed_chat_is_dropped_on_load_and_refused_on_save():
    assert parse_policy({**ON, "teamsPrivate": ["48:notes", chat_id("a"), None]}).teams_private == (chat_id("a"),)
    for bad in (["48:notes"], [chat_id("a"), ""], "x", [5]):
        with pytest.raises(InvalidPolicy):
            apply_update(parse_policy(ON), {"teamsPrivate": bad})
    with pytest.raises(InvalidPolicy, match=str(MAX_PRIVATE_CHATS)):
        apply_update(parse_policy(ON), {"teamsPrivate": [chat_id(f"c{n}") for n in range(MAX_PRIVATE_CHATS + 1)]})
    with pytest.raises(InvalidPolicy, match="Connect Teams first"):
        apply_update(Policy(), {"levels": {"teams": "readonly"}})


def test_the_form_of_a_chats_id():
    good = ["19:a_b-c=1@unq.gbl.spaces", "19:meeting_x@thread.v2", "19:x@thread.skype"]
    bad = ["19:x@thread.tacv2", "48:notes", "19:x@thread.v2;messageid=1", "19:x@thread.v2/", "19:x/y@thread.v2", "19:@thread.v2", "19:x@thread.v2\n", "19:\u00e9@thread.v2", None, 3]
    assert all(map(is_chat_id, good)) and not any(map(is_chat_id, bad))


# ── the page ─────────────────────────────────────────────────────────────────


@pytest.fixture
def page(service, authenticator, signing_key, fake_teams):
    sign_in(service)
    with TestClient(create_app(service, authenticator, ORIGIN), base_url=ORIGIN, follow_redirects=False, client=PEER) as client:
        client.headers["cf-access-jwt-assertion"] = make_jwt(signing_key)
        # Connecting would open the sign-in browser, which there is none of here.
        service.tries = []

        def kept_sign_in():
            service.tries.append(True)
            service.teams.take(service.store.connection, [fake_teams.token])

        service.signin.connect_teams = kept_sign_in
        yield client


def show(page, path=""):
    r = page.get(f"/outlook/{path}", headers=NAVIGATE)
    assert r.status_code == 200, r.text
    return r.text


def section(page):
    html = show(page)
    return html[html.index('id="teams"') : html.index('id="screening"')]


def fields(html, name):
    return re.findall(rf'name="{name}" value="([^"]*)"', html)


def post(page, path, csrf=True, origin=ORIGIN, **form):
    html = show(page)
    form = {**({"csrf": fields(html, "csrf")[0]} if csrf else {}), **form}
    return page.post(f"/outlook/{path}", data=form, headers={**NAVIGATE, "origin": origin})


def save(page, *private, allow=False, at="teams", **over):
    """The review's form as the browser sends it, with these chats ticked."""
    html = show(page, at)
    form = {"account": fields(html, "account")[0], "shown": fields(html, "shown"), "private": list(private), **over}
    return post(page, "teams/private", **form, **({"allow": "1"} if allow else {}))


def test_the_three_states(page, service, fake_teams):
    fake_teams.chat("budget", HAL)
    html = section(page)
    assert "Connect Teams" in html and "Turn Teams off" not in html and "own limit, not Microsoft's" in html and "IT department" in html
    assert page.get("/outlook/teams", headers=NAVIGATE).status_code == 303, "there is nothing to review yet"
    assert fake_teams.requests == []
    r = post(page, "teams/connect")
    assert (r.status_code, r.headers["location"]) == (303, "/outlook/#teams") and service.tries == [True]
    html = section(page)
    assert "Review your chats" in html and "can't read any chat yet" in html
    assert "has not let agents read" in call_tool(page, "teams_list_chats", {})["error"]
    r = save(page, allow=True)
    assert (r.status_code, r.headers["location"]) == (303, "/outlook/#teams")
    assert "Agents can read your chats" in section(page) and len(call_tool(page, "teams_list_chats", {})["chats"]) == 1
    assert post(page, "teams/off").status_code == 303
    assert "Connect Teams" in section(page) and "Teams is off" in call_tool(page, "teams_list_chats", {})["error"]


def test_the_review_says_what_agents_will_see_beside_the_button(page, service, fake_teams):
    turn_on(service, fake_teams, allow=False)
    fake_teams.chat("budget", HAL)
    html = " ".join(show(page, "teams").split())
    points = html[html.index("What agents will see") : html.index("let agents read</button>")]
    for said in ("except the private ones and those with anyone from outside", "new chats", "not told", "Nothing checks the text", "paste text from outside", "taken over", "IT department has to agree"):
        assert said in points, said
    save(page, allow=True)
    assert "let agents read</button>" not in show(page, "teams")


def test_marking_one_chat_and_letting_agents_read(page, service, fake_teams):
    turn_on(service, fake_teams, allow=False)
    fake_teams.chat("open", HAL)
    private = fake_teams.chat("private", LUCIUS, at=1)
    assert save(page, private, allow=True).status_code == 303
    assert service.policy.teams_private == (private,)
    assert [c["name"] for c in call_tool(page, "teams_list_chats", {})["chats"]] == ["open"]
    html = show(page, "teams")
    assert re.search(rf'name="private" value="{re.escape(private)}" checked', html) and html.count(" checked") == 1
    assert "Left out: you keep it private." in html
    # Unticked, it is no longer private.
    r = save(page)
    assert r.headers["location"] == "/outlook/teams?saved=1" and "were saved" in show(page, "teams?saved=1")
    assert service.policy.teams_private == ()


def test_the_review_lists_every_chat_and_why_one_is_left_out(page, service, fake_teams):
    turn_on(service, fake_teams, allow=False)
    fake_teams.chat("a", HAL, topic="<script>alert(1)</script>")
    fake_teams.chat("customer", CUSTOMER, at=1)
    fake_teams.chat("one", HAL, kind="oneOnOne", topic=None, at=2)
    fake_teams.no_names = {LUCIUS}
    fake_teams.chat("unknown", LUCIUS, at=3)
    html = show(page, "teams")
    assert "&lt;script&gt;alert(1)" in html and "<script>alert" not in html
    assert "someone from outside your organization is in it" in html and "its members could not be checked" in html
    assert html.count('name="private"') == 4, "each can be marked, for when it is no longer left out"
    assert "example" not in html.replace(service.store.account, "").replace("alfred@gmail.com", ""), "no sign-in name"
    assert "PREVIEW_TEXT" not in html


def test_older_chats_and_a_tick_on_a_chat_that_is_not_shown(page, service, fake_teams):
    turn_on(service, fake_teams, allow=False)
    for number in range(60):
        fake_teams.chat(f"c{number}", HAL, at=number)
    link = re.search(r'href="/outlook/(teams\?older=[^"]+)"', show(page, "teams"))[1]
    assert "skiptoken" not in link and "Save first" in show(page, "teams")
    html = show(page, link)
    assert len(fields(html, "shown")) == 10 and "Back to recent chats" in html
    assert save(page, chat_id("c55"), at=link).status_code == 303
    # Saving another page of the list leaves it marked.
    assert save(page, chat_id("c1")).status_code == 303
    assert set(service.policy.teams_private) == {chat_id("c55"), chat_id("c1")}
    assert save(page, chat_id("c1"), chat_id("elsewhere")).status_code == 303
    assert chat_id("elsewhere") not in service.policy.teams_private
    # The link from before the change starts again.
    assert "no longer up to date" in show(page, link)
    # No agent can go on with the page's own cursor.
    service.allow_teams()
    link = re.search(r"teams\?older=([^\"]+)", show(page, "teams"))[1]
    assert "start again" in call_tool(page, "teams_list_chats", {"cursor": link})["error"]


def test_a_review_of_an_earlier_mailbox_lets_nobody_read(page, service, fake_teams):
    turn_on(service, fake_teams, allow=False)
    chat = fake_teams.chat("budget", HAL)
    html = show(page, "teams")
    stale = {"account": fields(html, "account")[0], "shown": fields(html, "shown")}
    assert ALFRED not in html and TID not in html
    service.connect(session(oid=HAL, tid=TID))
    fake_teams.token = graph_token(oid=HAL)
    assert service.teams.take(service.store.connection, [fake_teams.token]) == ""
    r = post(page, "teams/private", **stale, private=[chat], allow="1")
    assert r.status_code == 409 and "nothing was saved" in r.text
    assert service.policy.teams_private == () and not service.policy.teams_allowed(HAL, TID)


def test_a_malformed_or_missing_field_changes_nothing(page, service, fake_teams):
    turn_on(service, fake_teams, allow=False)
    fake_teams.chat("budget", HAL)
    assert save(page, "48:notes", shown=["48:notes"], allow=True).status_code == 400
    assert save(page, account="x", allow=True).status_code == 409
    assert service.policy.teams_private == () and service.policy.level("teams") is None


def test_when_microsoft_does_not_answer_nobody_can_be_let_in(page, service, fake_teams):
    turn_on(service, fake_teams, allow=False)
    fake_teams.status = [("me/chats", httpx.Response(429, headers={"retry-after": "30"}))]
    r = page.get("/outlook/teams", headers=NAVIGATE)
    # Cloudflare puts a page of its own in place of a 502 or 504.
    assert r.status_code == 503 and "30 seconds" in r.text and "let agents read</button>" not in r.text


def test_saving_the_other_levels_leaves_teams_as_it_was(page, service, fake_teams):
    turn_on(service, fake_teams, chat_id("private"))
    assert "level_teams" not in show(page)
    assert post(page, "policy", level_mail="send").status_code == 303
    assert service.policy.level("mail") == "send" and service.policy.teams_allowed(ALFRED, TID)
    assert service.policy.teams_private == (chat_id("private"),) and service.teams.token
    save(page, allow=False)
    assert service.policy.level("mail") == "send"


@pytest.mark.parametrize("path", ["teams/connect", "teams/off", "teams/private"])
def test_each_form_needs_its_token_and_this_site(page, service, fake_teams, path):
    turn_on(service, fake_teams)
    before = service.policy
    assert post(page, path, csrf=False).status_code == 403
    assert post(page, path, origin="https://example.net").status_code == 403
    assert page.get(f"/outlook/{path}", headers=NAVIGATE).status_code in (404, 405)
    assert service.policy == before and service.tries == []


def test_why_it_is_not_connected_and_what_to_do(page, service, fake_teams):
    turn_on(service, fake_teams, allow=False)
    service.graph.clear()
    service.teams.note(NO_CHATS)
    html = section(page)
    assert NO_CHATS in html.replace("&#39;", "'") and "Try again" in html and "Review your chats" not in html
    service.teams.opening(True)
    assert "Reload the page" in section(page)


def test_without_a_mailbox_it_asks_to_sign_in_first(page, service):
    service.store.disconnect()
    assert "Sign in to Outlook above first" in section(page)
    assert post(page, "teams/connect").status_code == 409 and not service.policy.teams_on


def test_no_tool_changes_what_is_allowed(page):
    r = page.post(
        "http://lollo-outlook:8000/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        headers={"accept": "application/json, text/event-stream", "mcp-protocol-version": "2025-06-18"},
    )  # fmt: skip
    names = {t["name"] for t in r.json()["result"]["tools"] if "teams" in t["name"]}
    assert names == {"teams_list_chats", "teams_read_chat", "teams_search_chats"}
