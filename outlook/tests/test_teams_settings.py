"""Teams' settings, its section on the page and the person's list of chats (openspec
teams-read-only, D4, specs teams-connection)."""

import json
import re

import httpx
import pytest
from starlette.testclient import TestClient

from lollo_outlook.app import create_app
from lollo_outlook.graph_session import NO_CHATS
from lollo_outlook.levels import (
    LEVELS,
    MAX_OUTSIDE_CHATS,
    MAX_PRIVATE_CHATS,
    InvalidPolicy,
    Policy,
    apply_update,
    is_chat_id,
    parse_policy,
    policy_to_json,
)

from .conftest import NAVIGATE, ORIGIN, PEER, call_tool, in_view, make_jwt, panel, session
from .teams import ALFRED, CUSTOMER, HAL, LUCIUS, TID, chat_id, graph_token, let_in, sign_in, turn_on

ME = [ALFRED, TID]
ON = {"teamsOn": True, "teamsAccount": ME, "levels": {"teams": "readonly"}}

# ── the policy ───────────────────────────────────────────────────────────────


def test_a_file_from_before_teams_loads_with_it_off():
    old = {"levels": {"mail": "send", "calendar": "readonly", "tasks": None}, "allowedRecipients": ["@example.com"]}
    policy = parse_policy(old)
    assert not policy.teams_on and policy.level("teams") is None and policy.teams_private == () == policy.teams_outside and policy.teams_account is None
    assert policy.level("mail") == "send" and policy.allowed_recipients == ("@example.com",)


def test_it_is_kept_as_it_was_saved():
    chats = {"teamsPrivate": [chat_id("a"), chat_id("A"), chat_id("b")], "teamsOutside": [chat_id("c"), chat_id("C")]}
    policy = apply_update(Policy(), {**ON, **chats})
    assert policy.teams_private == (chat_id("a"), chat_id("b")) and policy.teams_outside == (chat_id("c"),)
    loaded = policy_to_json(parse_policy(json.loads(json.dumps(policy_to_json(policy)))))
    assert loaded == policy_to_json(policy)
    assert policy.teams_allowed(ALFRED, TID) and policy.keeps_private(chat_id("B"))
    assert policy.allows_outside(chat_id("C")) and not policy.allows_outside(chat_id("a"))


def test_private_wins_over_allowed():
    both = {**ON, "teamsPrivate": [chat_id("A")], "teamsOutside": [chat_id("a"), chat_id("b")]}
    for policy in (parse_policy(both), apply_update(Policy(), both)):
        assert policy.teams_outside == (chat_id("b"),) and not policy.allows_outside(chat_id("a"))
    later = apply_update(parse_policy({**ON, "teamsOutside": [chat_id("a")]}), {"teamsPrivate": [chat_id("A")]})
    assert later.teams_outside == ()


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
        {**ON, "levels": {"teams": "self_messages"}},
        {k: v for k, v in ON.items() if k != "teamsOn"},
    ],
)
def test_a_value_it_does_not_know_loads_as_not_allowed(raw):
    assert not parse_policy({**raw, "teamsPrivate": [chat_id("a"), "x", 5]}).teams_allowed(ALFRED, TID)


def test_a_level_counts_only_for_the_account_it_was_connected_for():
    policy = parse_policy(ON)
    assert policy.teams_allowed(ALFRED, TID)
    assert not policy.teams_allowed(HAL, TID) and not policy.teams_allowed(ALFRED, "other")
    chats = {"teamsPrivate": [chat_id("a")], "teamsOutside": [chat_id("b")]}
    moved = apply_update(parse_policy({**ON, **chats}), {"teamsAccount": [HAL, TID], "levels": {"teams": None}})
    assert moved.teams_private == () == moved.teams_outside and not moved.teams_allowed(HAL, TID)


def test_a_malformed_chat_is_dropped_on_load_and_refused_on_save():
    given = ["48:notes", chat_id("a"), None]
    assert parse_policy({**ON, "teamsPrivate": given}).teams_private == (chat_id("a"),)
    assert parse_policy({**ON, "teamsOutside": given}).teams_outside == (chat_id("a"),)
    assert parse_policy({**ON, "teamsOutside": chat_id("a")}).teams_outside == ()
    for key, most in (("teamsPrivate", MAX_PRIVATE_CHATS), ("teamsOutside", MAX_OUTSIDE_CHATS)):
        for bad in (["48:notes"], [chat_id("a"), ""], "x", [5]):
            with pytest.raises(InvalidPolicy):
                apply_update(parse_policy(ON), {key: bad})
        with pytest.raises(InvalidPolicy, match=str(most)):
            apply_update(parse_policy(ON), {key: [chat_id(f"c{n}") for n in range(most + 1)]})
    with pytest.raises(InvalidPolicy, match="Connect Teams first"):
        apply_update(Policy(), {"levels": {"teams": "readonly"}})


def test_the_form_of_a_chats_id():
    good = ["19:a_b-c=1@unq.gbl.spaces", "19:meeting_x@thread.v2", "19:x@thread.skype"]
    bad = ["19:x@thread.tacv2", "48:notes", "19:x@thread.v2;messageid=1", "19:x@thread.v2/", "19:x/y@thread.v2", "19:@thread.v2", "19:x@thread.v2\n", "19:\u00e9@thread.v2", None, 3]
    assert all(map(is_chat_id, good)) and not any(map(is_chat_id, bad))


def test_self_messages_adds_writing_to_reading():
    assert LEVELS["teams"] == ("readonly", "self-messages")
    reads, writes = (apply_update(parse_policy(ON), {"levels": {"teams": level}}) for level in LEVELS["teams"])
    assert reads.teams_allowed(ALFRED, TID) and not reads.teams_writes(ALFRED, TID)
    assert writes.teams_allowed(ALFRED, TID) and writes.teams_writes(ALFRED, TID)
    assert not writes.teams_writes(HAL, TID) and not writes.teams_writes(ALFRED, "other")
    assert parse_policy(policy_to_json(writes)) == writes
    # A file of before this level keeps what it had, and one an earlier build left closed stays so.
    assert parse_policy(ON).level("teams") == "readonly"
    closed = parse_policy({**ON, "levels": {"teams": None}})
    assert not closed.teams_allowed(ALFRED, TID) and not closed.teams_writes(ALFRED, TID)
    assert not parse_policy({**ON, "teamsOn": False, "levels": {"teams": "self-messages"}}).teams_writes(ALFRED, TID)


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
    return panel(show(page), "teams")


def fields(html, name):
    return re.findall(rf'name="{name}" value="([^"]*)"', html)


def post(page, path, csrf=True, origin=ORIGIN, **form):
    html = show(page)
    form = {**({"csrf": fields(html, "csrf")[0]} if csrf else {}), **form}
    if path == "teams/connect" and (marks := fields(section(page), "account")):
        form.setdefault("account", marks[0])
    return page.post(f"/outlook/{path}", data=form, headers={**NAVIGATE, "origin": origin})


def save(page, *private, allowed=(), at="teams", **over):
    """The form of the list of chats as the browser sends it, with these chats ticked."""
    html = show(page, at)
    form = {"account": fields(html, "account")[0], "shown": fields(html, "shown"), "offered": fields(html, "offered")}
    return post(page, "teams/chats", **{**form, "private": list(private), "allowed": list(allowed), **over})


def test_connecting_lets_agents_read_and_turning_off_ends_it(page, service, fake_teams):
    fake_teams.chat("budget", HAL)
    customer = fake_teams.chat("customer", CUSTOMER)
    html = section(page)
    assert "Connect Teams" in html and "Turn Teams off" not in html and "own, not Microsoft's" in html and "IT department" in html
    assert page.get("/outlook/teams", headers=NAVIGATE).status_code == 303, "there are no chats to show yet"
    assert fake_teams.requests == []
    r = post(page, "teams/connect")
    assert (r.status_code, r.headers["location"]) == (303, "/outlook/#teams") and service.tries == [True]
    html = section(page)
    assert "Agents can read your chats with colleagues" in html and "Choose chats" in html and "<strong>can't read" not in html
    assert [c["name"] for c in call_tool(page, "teams_list_chats", {})["chats"]] == ["budget"], "and no chat with a customer"
    assert "error" in call_tool(page, "teams_read_chat", {"chat": customer})
    assert post(page, "teams/off").status_code == 303
    assert "Connect Teams" in section(page) and "Teams is off" in call_tool(page, "teams_list_chats", {})["error"]


def test_what_agents_will_see_is_said_beside_the_button_that_connects(page):
    html = " ".join(section(page).split())
    assert "Before you connect" in in_view(html)
    points = in_view(html)[in_view(html).index("Before you connect") : in_view(html).index("Connect Teams</button>")]
    for said in (
        "all your chats with colleagues", "new ones included", "outside your organization stays closed until you allow it",
        "not told", "Nothing checks chats", "paste text from outside", "taken over", "IT department has to agree",
    ):  # fmt: skip
        assert said in points, said


def test_teams_connected_before_that_let_agents_read_stays_closed(page, service, fake_teams):
    turn_on(service, fake_teams, allow=False)
    fake_teams.chat("budget", HAL)
    for path in ("", "teams"):
        said = " ".join(show(page, path).split())
        assert "<strong>can't read</strong> any chat" in said and "off and connect it again" in said
    # Neither saving a choice nor trying again lets them in.
    save(page)
    assert post(page, "teams/connect", account=service.teams_connect_id()).status_code == 303
    assert not service.policy.teams_allowed(ALFRED, TID)
    assert "connect it again" in call_tool(page, "teams_list_chats", {})["error"]
    post(page, "teams/off")
    post(page, "teams/connect")
    assert len(call_tool(page, "teams_list_chats", {})["chats"]) == 1


def test_keeping_one_chat_private(page, service, fake_teams):
    turn_on(service, fake_teams)
    fake_teams.chat("open", HAL)
    private = fake_teams.chat("private", LUCIUS, at=1)
    assert save(page, private).status_code == 303
    assert service.policy.teams_private == (private,)
    assert [c["name"] for c in call_tool(page, "teams_list_chats", {})["chats"]] == ["open"]
    html = show(page, "teams")
    assert re.search(rf'name="private" value="{re.escape(private)}" checked', html) and html.count(" checked") == 1
    assert "Closed to agents: you keep it private." in html
    # Unticked, it is no longer private.
    r = save(page)
    assert r.headers["location"] == "/outlook/teams?saved=1" and "were saved" in show(page, "teams?saved=1")
    assert service.policy.teams_private == ()


def test_the_list_shows_every_chat_and_why_one_is_closed(page, service, fake_teams):
    turn_on(service, fake_teams)
    fake_teams.chat("a", HAL, topic="<script>alert(1)</script>")
    customer = fake_teams.chat("customer", CUSTOMER, at=1)
    fake_teams.chat("one", HAL, kind="oneOnOne", topic=None, at=2)
    fake_teams.no_names = {LUCIUS}
    unknown = fake_teams.chat("unknown", LUCIUS, at=3)
    channel = fake_teams.chat("channel", HAL, kind="unknownFutureValue", id="19:channel@thread.skype", at=4)
    html = show(page, "teams")
    assert "&lt;script&gt;alert(1)" in html and "<script>alert" not in html
    assert "someone from outside your organization is in it" in html and "its members could not be checked" in html
    assert html.count('name="private"') == 5, "each can be marked, for when it would open by itself"
    assert fields(html, "offered") == [customer, unknown] and channel not in fields(html, "allowed")
    assert html.count("Nothing checks what people from") == 3, "beside each choice, and once above"
    assert "example" not in html.replace(service.store.account, "").replace("alfred@gmail.com", ""), "no sign-in name"
    assert "PREVIEW_TEXT" not in html


def test_allowing_one_chat_with_a_customer(page, service, fake_teams):
    turn_on(service, fake_teams)
    first, second = fake_teams.chat("first", CUSTOMER), fake_teams.chat("second", CUSTOMER, at=1)
    assert save(page, allowed=[first]).status_code == 303
    assert service.policy.teams_outside == (first,)
    assert [c["name"] for c in call_tool(page, "teams_list_chats", {})["chats"]] == ["first"]
    html = show(page, "teams")
    assert "Allowed by you, although someone from outside" in html and html.count(" checked") == 1
    assert "allow 1 with people from outside" in " ".join(section(page).split())
    # With only colleagues left in it, it can still be taken back.
    fake_teams.chats[first]["people"].remove(CUSTOMER)
    service.teams_rules.clear()
    html = show(page, "teams")
    assert fields(html, "offered") == [first, second]
    # Its box is then about people who join, and says what closes the chat.
    assert "Keep it open if someone from outside joins" in html and "To close it, keep it private" in html
    assert html.count("Let agents read this chat") == 1
    save(page)
    assert service.policy.teams_outside == ()
    # Private wins, and one the page did not offer is not allowed.
    save(page, second, allowed=[first, second, chat_id("elsewhere")])
    assert service.policy.teams_private == (second,) and service.policy.teams_outside == ()


def test_older_chats_and_a_tick_on_a_chat_that_is_not_shown(page, service, fake_teams):
    turn_on(service, fake_teams)
    let_in(service, chat_id("other"))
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
    assert service.policy.teams_outside == (chat_id("other"),), "nor is a permission lost that was not shown"
    # No agent can go on with the page's own cursor.
    link = re.search(r"teams\?older=([^\"]+)", show(page, "teams"))[1]
    assert "start again" in call_tool(page, "teams_list_chats", {"cursor": link})["error"]


def test_a_page_of_an_earlier_mailbox_connects_nothing(page, service, fake_teams):
    sign_in(service)
    [stale] = fields(section(page), "account")
    service.connect(session(oid=HAL, tid=TID))
    fake_teams.token = graph_token(oid=HAL)
    for account in (stale, "", "x"):
        r = post(page, "teams/connect", account=account)
        assert r.status_code == 409 and "Another mailbox was connected meanwhile" in r.text
    assert service.tries == [] and not service.policy.teams_on
    assert post(page, "teams/connect").status_code == 303 and service.policy.teams_allowed(HAL, TID)


def test_an_older_page_does_not_bring_a_permission_back(page, service, fake_teams):
    turn_on(service, fake_teams)
    customer, other = fake_teams.chat("customer", CUSTOMER), fake_teams.chat("other", HAL, at=1)
    let_in(service, customer)
    old = fields(show(page, "teams"), "account")[0]
    assert save(page).status_code == 303 and service.policy.teams_outside == ()
    r = save(page, other, allowed=[customer], account=old)
    assert r.status_code == 409 and "your choices were changed on another page" in r.text
    assert service.policy.teams_outside == () == service.policy.teams_private


def test_a_list_of_an_earlier_mailbox_changes_nothing(page, service, fake_teams):
    turn_on(service, fake_teams)
    chat = fake_teams.chat("budget", CUSTOMER)
    html = show(page, "teams")
    stale = {"account": fields(html, "account")[0], "shown": fields(html, "shown"), "offered": fields(html, "offered")}
    assert ALFRED not in html and TID not in html
    service.connect(session(oid=HAL, tid=TID))
    assert not service.policy.teams_on and "Connect Teams" in section(page)
    fake_teams.token = graph_token(oid=HAL)
    post(page, "teams/connect")
    for ticks in ({"private": [chat]}, {"allowed": [chat]}):
        r = post(page, "teams/chats", **stale, **ticks)
        assert r.status_code == 409 and "nothing was saved" in r.text
    assert service.policy.teams_private == () == service.policy.teams_outside


def test_a_malformed_or_missing_field_changes_nothing(page, service, fake_teams):
    turn_on(service, fake_teams)
    fake_teams.chat("budget", HAL)
    assert save(page, "48:notes", shown=["48:notes"]).status_code == 400
    assert save(page, offered=["48:notes"], allowed=["48:notes"]).status_code == 400
    assert save(page, account="x").status_code == 409
    assert service.policy.teams_private == () == service.policy.teams_outside


def test_when_microsoft_does_not_answer_the_page_says_so(page, service, fake_teams):
    turn_on(service, fake_teams)
    fake_teams.status = [("me/chats", httpx.Response(429, headers={"retry-after": "30"}))]
    r = page.get("/outlook/teams", headers=NAVIGATE)
    # Cloudflare puts a page of its own in place of a 502 or 504.
    assert r.status_code == 503 and "30 seconds" in r.text and ">Save</button>" not in r.text


def test_saving_the_other_levels_leaves_teams_as_it_was(page, service, fake_teams):
    turn_on(service, fake_teams, chat_id("private"))
    assert "level_teams" not in show(page)
    assert post(page, "policy", level_mail="send").status_code == 303
    assert service.policy.level("mail") == "send" and service.policy.teams_allowed(ALFRED, TID)
    assert service.policy.teams_private == (chat_id("private"),) and service.teams.token
    save(page)
    assert service.policy.level("mail") == "send"


@pytest.mark.parametrize("path", ["teams/connect", "teams/off", "teams/chats", "teams/level"])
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
    assert NO_CHATS in html.replace("&#39;", "'") and "Try again" in html and "Choose chats" not in html
    service.teams.opening(True)
    assert "Reload the page" in section(page)


def test_without_a_mailbox_it_asks_to_sign_in_first(page, service):
    service.store.disconnect()
    assert "Sign in to Outlook above first" in section(page)
    assert post(page, "teams/connect").status_code == 409 and not service.policy.teams_on


# ── the level ────────────────────────────────────────────────────────────────


def level_form(page):
    html = section(page)
    return html[html.index('action="/outlook/teams/level"') :] if "/outlook/teams/level" in html else ""


def set_level(page, level, **over):
    return post(page, "teams/level", **{"account": fields(level_form(page), "account")[0], "teams_level": level, **over})


def checked(page):
    return re.findall(r'name="teams_level" value="([^"]+)" checked', level_form(page))


def test_the_page_says_what_self_messages_adds(page, service, fake_teams):
    assert level_form(page) == "", "nothing to set before Teams is connected"
    post(page, "teams/connect")
    assert checked(page) == ["readonly"]
    said = " ".join(level_form(page).split())
    points = " ".join(panel(show(page), "self-messages-points").split())
    for point in (
        "Agents can write in that chat and to nobody else, and can't read it", "keeps or reviews these messages as yours",
        "the name the agent gives itself; nothing checks that name", "shows as unread, but don't count on a notification",
    ):  # fmt: skip
        assert point in points and point in said, point
    # What decides the choice is in the level's own line, and the rest is read out with it.
    line = in_view(said)[in_view(said).index('value="self-messages"') :].split("</label>")[0]
    assert "in your own chat with yourself" in line and "Teams shows these messages <strong>as your own</strong>" in line
    assert 'aria-describedby="self-messages-points"' in line
    assert "gives no access to write" not in said
    whole = " ".join(section(page).split())
    assert "nor write to anyone but you" in whole and "never write" not in whole and "Read-only is" not in whole


@pytest.mark.parametrize("state", ["off", "connecting", "connected", "not connected", "closed", "only reads"])
def test_every_state_says_whose_limits_these_are(page, service, fake_teams, state):
    if state == "only reads":
        fake_teams.token = graph_token(scp="Chat.Read")
    if state != "off":
        turn_on(service, fake_teams, allow=state != "closed", level="self-messages")
    if state in ("connecting", "not connected"):
        service.graph.clear()
        service.teams.opening(state == "connecting")
    html = section(page)
    limits = " ".join(panel(html, "teams-limits").split())
    for point in (
        "never react or delete, nor write to anyone but you, and only if you allow that", "Channels are always left out",
        "this service's own, not Microsoft's", "such as write to other people", "Nothing checks the text of chats",
        "ask your IT department first",
    ):  # fmt: skip
        assert point in limits, point
    assert html.count('popovertarget="teams-limits"') == 1 and "IT department first" not in in_view(html)
    assert ("Agents can read your chats with colleagues" in in_view(html)) is (state in ("connected", "only reads"))
    assert ("<strong>can't read</strong> any chat" in in_view(html)) is (state == "closed")
    assert ("gives no access to write" in in_view(html)) is (state == "only reads")
    assert ("Before you connect" in html) is (state == "off")


def test_the_person_sets_the_level_and_takes_it_back(page, service, fake_teams):
    turn_on(service, fake_teams)
    r = set_level(page, "self-messages")
    assert (r.status_code, r.headers["location"]) == (303, "/outlook/#teams")
    assert service.policy.teams_writes(ALFRED, TID) and checked(page) == ["self-messages"]
    # Choosing chats, and the other levels, leave it.
    chat = fake_teams.chat("budget", HAL)
    save(page, chat)
    post(page, "policy", level_mail="send")
    assert service.policy.level("teams") == "self-messages" and service.policy.keeps_private(chat)
    set_level(page, "readonly")
    assert service.policy.level("teams") == "readonly" and service.policy.keeps_private(chat)


def test_connecting_again_gives_readonly(page, service, fake_teams):
    turn_on(service, fake_teams, level="self-messages")
    post(page, "teams/off")
    assert service.policy.level("teams") is None and level_form(page) == ""
    post(page, "teams/connect")
    assert service.policy.level("teams") == "readonly" and "self-messages" in level_form(page)
    # Trying again while it is on changes nothing.
    set_level(page, "self-messages")
    post(page, "teams/connect", account=service.teams_connect_id())
    assert service.policy.level("teams") == "self-messages"


def test_an_old_page_sets_no_level(page, service, fake_teams):
    turn_on(service, fake_teams)
    [stale] = fields(level_form(page), "account")
    assert set_level(page, "self-messages").status_code == 303 and set_level(page, "readonly").status_code == 303
    set_level(page, "self-messages")
    r = set_level(page, "readonly", account=stale)
    assert r.status_code == 409 and "nothing was saved" in r.text and 'value="self-messages" checked' in r.text
    assert service.policy.level("teams") == "self-messages"
    # Nor one of another mailbox, at the same level.
    set_level(page, "readonly")
    service.connect(session(oid=HAL, tid=TID))
    fake_teams.token = graph_token(oid=HAL)
    post(page, "teams/connect")
    r = post(page, "teams/level", account=stale, teams_level="self-messages")
    assert r.status_code == 409 and "Another mailbox was connected" in r.text
    assert service.policy.level("teams") == "readonly"


@pytest.mark.parametrize("level", ["", "full", "off", None])
def test_a_level_there_is_not_changes_nothing(page, service, fake_teams, level):
    turn_on(service, fake_teams, level="self-messages")
    r = set_level(page, level) if level is not None else post(page, "teams/level", account=service.teams_level_id())
    assert r.status_code == 400 and "Nothing was changed" in r.text and service.policy.level("teams") == "self-messages"


def test_the_level_opens_no_stack_an_earlier_build_left_closed(page, service, fake_teams):
    turn_on(service, fake_teams, allow=False)
    assert level_form(page) == ""
    for level in LEVELS["teams"]:
        assert post(page, "teams/level", account=service.teams_level_id(), teams_level=level).status_code == 400
    assert service.policy.level("teams") is None


@pytest.mark.parametrize(("scopes", "sends"), [("Chat.Read", False), ("Chat.Read ChatMessage.Send", True), ("Chat.ReadWrite", True)])
def test_the_page_says_when_the_account_can_not_send(page, service, fake_teams, scopes, sends):
    fake_teams.token = graph_token(scp=scopes)
    turn_on(service, fake_teams, level="self-messages")
    assert ("This account gives no access to write in Teams" in " ".join(level_form(page).split())) is not sends


def test_no_tool_changes_what_is_allowed(page):
    r = page.post(
        "http://lollo-outlook:8000/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        headers={"accept": "application/json, text/event-stream", "mcp-protocol-version": "2025-06-18"},
    )  # fmt: skip
    names = {t["name"] for t in r.json()["result"]["tools"] if "teams" in t["name"]}
    assert names == {"teams_list_chats", "teams_read_chat", "teams_search_chats", "teams_message_user"}
