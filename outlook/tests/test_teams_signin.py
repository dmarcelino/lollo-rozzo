"""How Teams connects and is renewed, and what keeps it apart from mail and SharePoint
(openspec teams-read-only, D1-D3, specs teams-connection), against the fake DevTools peer
of test_signin.py."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time

import pytest

from lollo_outlook import crypto, logs
from lollo_outlook import signin as signin_module
from lollo_outlook.config import TEAMS_TOOL_SECONDS
from lollo_outlook.graph_session import KIND, NO_CHATS, NO_TOKEN, OTHER_ACCOUNT, GraphSession
from lollo_outlook.service import Service
from lollo_outlook.signin import BUSY, RENEWAL_LATE, TEAMS, TEAMS_AGAIN, TEAMS_CANCELLED, Signin
from lollo_outlook.teams_client import TeamsError
from lollo_outlook.tokens import LostAccess

from .conftest import EMAIL, outlook_token, session
from .sharepoint import NAMES, SITES
from .sharepoint import turn_on as sharepoint_on
from .teams import ALFRED, GRAPH, HAL, OTHER_TID, TID, chat_id, graph_token, let_in, sign_in, turn_on
from .test_sharepoint_signin import LOGIN, Chromium, until
from .test_signin import finished

pytestmark = pytest.mark.anyio

ME = f"https://{GRAPH}/v1.0/me"


class Page(Chromium):
    """Outlook's page as the probe saw it: its API first, Graph some time later. `graph`
    lists the tokens it sends there; `outlook` is the account it is signed in as."""

    def __init__(self, purpose, plan):
        super().__init__(purpose, plan["at"])
        self.plan = plan

    def go(self, url):
        host = url.split("/")[2]
        if host in NAMES or self.at.get("outlook"):
            super().go(url)
        else:
            if self.plan["outlook"]:
                token = outlook_token(**{"oid": ALFRED, "tid": TID, "exp": int(time.time()) + 7200, **self.plan["outlook"]})
                self.page_request("https://outlook.office.com/api/v2.0/me", token)
            for number, token in enumerate(self.plan["graph"]):
                self.later("Network.requestWillBeSent", request(token), "p1", self.plan["delay"] + number / 100)


def request(token, url=ME):
    return {"request": {"url": url, "headers": {"Authorization": f"Bearer {token}"}}}


@pytest.fixture
def browsers():
    return []


@pytest.fixture
def plan(fake_teams):
    return {"at": {}, "graph": [fake_teams.token], "delay": 0.1, "outlook": {"jti": "a"}}


@pytest.fixture
def signin(service, browsers, plan, monkeypatch):
    for name, value in (
        ("SETTLE_SECONDS", 0.3), ("HOLD_POLL_SECONDS", 0.05), ("STEP_POLL_SECONDS", 0.02), ("TURN_POLL_SECONDS", 0.02),
        ("AFTER_SIGNIN_SECONDS", 0.3), ("TEAMS_STEP_SECONDS", 0.6), ("RENEW_SECONDS", 1.0),
    ):  # fmt: skip
        assert hasattr(signin_module, name), name
        monkeypatch.setattr(signin_module, name, value)

    async def opener(purpose):
        browsers.append(Page(purpose, plan))
        return browsers[-1]

    signin = Signin("ws://lollo-outlook-signin:9000", "s" * 43, service.store, service.hosts, service.connect, opener)
    service.use_signin(signin)
    return signin


def state(service):
    teams = service.status()["teams"]
    return teams["state"], teams["why"]


async def connected(service, expect="connected"):
    await service.connect_teams()
    assert state(service)[0] == "connecting"
    await until(lambda: state(service)[0] != "connecting")
    assert state(service)[0] == expect


# ── which token ──────────────────────────────────────────────────────────────


async def test_the_kept_sign_in_connects_teams_and_lets_agents_read(service, signin, browsers, settings, fake_teams):
    sign_in(service)
    await connected(service)
    [fake] = browsers
    assert fake.purpose == "renew" and fake.closed.done()
    assert service.teams.token == fake_teams.token and state(service) == ("connected", "")
    assert service.status()["teams"]["allowed"] is True
    assert os.path.exists(settings.teams_path)


@pytest.mark.parametrize("aud", ["https://graph.microsoft.com/", "00000003-0000-0000-c000-000000000000"])
async def test_graph_may_be_named_in_either_way(service, signin, fake_teams, plan, aud):
    plan["graph"] = [graph_token(aud=aud, scp="User.Read chat.readwrite")]
    sign_in(service)
    await connected(service)


@pytest.mark.parametrize(
    ("over", "why"),
    [
        ({"scp": "User.Read ChatMessage.Send Chat.ReadBasic"}, NO_CHATS),
        ({"scp": None}, NO_CHATS),
        ({"oid": HAL}, OTHER_ACCOUNT),
        ({"tid": OTHER_TID}, OTHER_ACCOUNT),
        ({"aud": "https://outlook.office.com"}, NO_TOKEN),
        ({"aud": "https://graph.microsoft.com.example.net"}, NO_TOKEN),
        ({"exp": 5}, NO_TOKEN),
    ],
)
async def test_any_other_token_is_dropped_and_said(service, signin, settings, plan, over, why):
    plan["graph"] = [graph_token(**over), "not-a-token"]
    sign_in(service)
    await connected(service, "not connected")
    assert state(service) == ("not connected", why)
    assert service.teams.token == "" and not os.path.exists(settings.teams_path)
    assert service.store.account == EMAIL and signin.expired != service.store.connection


async def test_a_token_that_reads_chats_is_waited_for_behind_one_that_does_not(service, signin, fake_teams, plan):
    plan["graph"] = [graph_token(scp="User.Read"), graph_token(oid=HAL), fake_teams.token]
    sign_in(service)
    await connected(service)
    assert service.teams.token == fake_teams.token


async def test_only_graphs_exact_address_is_looked_at(service, signin, plan, monkeypatch, fake_teams):
    plan["graph"] = []
    original = Page.go

    def go(self, url):
        original(self, url)
        for address in (f"https://{GRAPH}.example.net/v1.0/me", f"http://{GRAPH}/v1.0/me", f"https://x.{GRAPH}/v1.0/me"):
            self.later("Network.requestWillBeSent", request(fake_teams.token, address), "p1", 0.05)

    monkeypatch.setattr(Page, "go", go)
    sign_in(service)
    await connected(service, "not connected")


async def test_while_teams_is_off_no_graph_token_is_kept(service, signin, browsers, settings):
    await signin.begin()
    assert await finished(signin) == "connected"
    assert service.teams.token == "" and not os.path.exists(settings.teams_path)
    assert not service.hosts.allows(GRAPH)
    sign_in(service)
    service.teams.take(service.store.connection, [graph_token()])
    assert service.teams.token == ""


# ── a sign-in ────────────────────────────────────────────────────────────────


async def test_a_sign_in_connects_outlook_then_teams_then_sharepoint(service, signin, browsers, fake_sharepoint):
    service.update_policy({"teamsOn": True, "teamsAccount": [ALFRED, TID]})
    service._use_teams()
    sharepoint_on(service, "/sites/finance", connected=False)
    steps = []
    await signin.begin()
    while signin.signing_in:
        if not steps or steps[-1] != signin.step:
            steps.append(signin.step)
        await asyncio.sleep(0.005)
    assert state(service) == ("connected", "") and service.sharepoint.cookies(SITES)
    order = [s for s in steps if s in ("outlook", "teams", "sharepoint")]
    assert order == ["outlook", "teams", "sharepoint"] or order == ["teams", "sharepoint"], steps
    assert len(browsers) == 1


async def test_a_sign_in_without_graphs_token_says_so_and_outlook_stays(service, signin, plan):
    plan["graph"] = []
    service.update_policy({"teamsOn": True, "teamsAccount": [ALFRED, TID]})
    service._use_teams()
    await signin.begin()
    assert await finished(signin) == "connected"
    assert state(service) == ("not connected", NO_TOKEN) and service.store.account == EMAIL
    assert service.status()["signin"]["message"] == ""


@pytest.mark.parametrize("how", ["cancel", "off"])
async def test_leaving_teams_step_keeps_outlook(service, signin, plan, monkeypatch, how):
    monkeypatch.setattr(signin_module, "TEAMS_STEP_SECONDS", 30)
    plan["graph"] = []
    service.update_policy({"teamsOn": True, "teamsAccount": [ALFRED, TID]})
    service._use_teams()
    await signin.begin()
    await until(lambda: signin.step == TEAMS)
    if how == "cancel":
        await signin.cancel()
        assert state(service) == ("not connected", TEAMS_CANCELLED)
    else:
        await service.turn_off_teams()
        await finished(signin)
    assert service.store.account == EMAIL and not signin.signing_in and not signin._lock.locked()


# ── a renewal at the call that needs it ──────────────────────────────────────


async def expired(service, fake_teams):
    turn_on(service, fake_teams)
    fake_teams.chat("budget", HAL)
    service.graph._expires_at = 0
    fake_teams.token = graph_token(jti="new")


async def test_an_expired_token_is_renewed_in_the_same_call(service, signin, browsers, plan, fake_teams):
    await expired(service, fake_teams)
    plan["graph"] = [fake_teams.token]
    results = await asyncio.gather(*(service.teams_client.chat(chat_id("budget")) for _ in range(3)))
    assert all(r["id"] == chat_id("budget") for r in results) and len(browsers) == 1, "they share it"
    # Outlook's token came on the way, and the sign-in's cookies are fresh.
    assert service.store.session.expires_at > time.time() + 7000


async def test_no_access_to_a_chat_starts_no_renewal(service, signin, browsers, fake_teams):
    turn_on(service, fake_teams)
    with pytest.raises(TeamsError):
        await service.teams_client.chat(chat_id("nothere"))
    assert browsers == []


async def test_no_token_in_time_is_teams_alone_and_not_tried_at_every_call(service, signin, browsers, plan, fake_teams):
    await expired(service, fake_teams)
    plan["graph"] = []
    for _ in range(2):
        with pytest.raises(LostAccess, match="gave no access to Teams"):
            await service.teams_client.chat(chat_id("budget"))
    assert len(browsers) == 1, "the second call is answered at once"
    assert state(service)[0] == "not connected" and "gave no access to Teams" in state(service)[1], "and the page says why"
    assert service.store.session.expires_at > time.time() + 7000 and signin.expired != service.store.connection
    # The person's "Try again" does try, and a sign-in too.
    plan["graph"] = [fake_teams.token]
    await connected(service)
    assert len(browsers) == 2 and (await service.teams_client.chat(chat_id("budget")))["id"]


async def test_microsoft_asking_for_the_person_marks_teams_alone(service, signin, browsers, plan, fake_teams):
    await expired(service, fake_teams)
    plan["at"] = {"outlook": "form"}
    for _ in range(2):
        with pytest.raises(LostAccess, match="Microsoft asks for you"):
            await service.teams_client.chat(chat_id("budget"))
    assert len(browsers) == 1 and state(service) == ("not connected", TEAMS_AGAIN)
    assert signin.expired != service.store.connection and service.store.account == EMAIL
    # A sign-in on the page mends it.
    plan["at"], plan["graph"] = {}, [fake_teams.token]
    await signin.begin()
    assert await finished(signin) == "connected" and state(service) == ("connected", "")


async def test_a_form_that_passes_by_itself_is_no_refusal(service, signin, plan, fake_teams, monkeypatch):
    await expired(service, fake_teams)
    plan["graph"] = [fake_teams.token]
    original = Page.go

    def go(self, url):
        self.shows(LOGIN)
        asyncio.get_running_loop().call_later(0.1, original, self, url)

    monkeypatch.setattr(Page, "go", go)
    assert (await service.teams_client.chat(chat_id("budget")))["id"]


async def test_mail_never_waits_for_teams(service, signin, browsers, plan, fake_teams):
    turn_on(service, fake_teams)
    kept = service.teams.token
    plan["delay"] = 5
    started = time.monotonic()
    await signin.renew(service.store.connection)
    assert time.monotonic() - started < 0.5 and browsers[0].closed.done()
    assert service.teams.token == kept


async def test_a_mail_renewal_keeps_a_teams_token_that_was_there_already(service, signin, plan, fake_teams, monkeypatch):
    turn_on(service, fake_teams)
    plan["graph"], plan["delay"] = [graph_token(jti="fresh", exp=int(time.time()) + 90_000)], 0

    def go(self, url):  # Graph's first, for once
        self.later("Network.requestWillBeSent", request(plan["graph"][0]), "p1", 0.01)
        self.page_request("https://outlook.office.com/api/v2.0/me", outlook_token(oid=ALFRED, tid=TID, exp=int(time.time()) + 7200))

    monkeypatch.setattr(Page, "go", go)
    monkeypatch.setattr(Page, "page_request", lambda self, url, token: self.later("Network.requestWillBeSent", request(token, url), "p1", 0.05))
    await signin.renew(service.store.connection)
    assert service.teams.token == plan["graph"][0]


async def test_mail_that_waits_behind_a_teams_renewal_goes_on_with_outlooks_token(service, signin, browsers, plan, fake_teams):
    await expired(service, fake_teams)
    plan["delay"], plan["graph"] = 0.8, [fake_teams.token]
    chat = asyncio.ensure_future(service.teams_client.chat(chat_id("budget")))
    await until(lambda: browsers)
    started = time.monotonic()
    await signin.renew(service.store.connection)
    assert time.monotonic() - started < 0.5 and not chat.done()
    assert (await chat)["id"] and len(browsers) == 1, "without a browser of its own"


async def test_a_refused_mail_renewal_leaves_teams_as_it_is(service, signin, plan, fake_teams):
    turn_on(service, fake_teams)
    fake_teams.chat("budget", HAL)
    plan["at"] = {"outlook": "form"}
    with pytest.raises(LostAccess):
        await signin.renew(service.store.connection)
    assert signin.expired == service.store.connection and not signin.asks_person(TEAMS)
    assert (await service.teams_client.chat(chat_id("budget")))["id"]


async def test_a_call_that_cannot_get_the_browser_says_busy(service, signin, browsers, fake_teams, monkeypatch):
    await expired(service, fake_teams)
    monkeypatch.setattr(signin_module, "RENEW_TOTAL_SECONDS", 0.3)
    async with signin._lock:
        with pytest.raises(LostAccess, match=BUSY[:20]):
            await service.teams_client.chat(chat_id("budget"))
    assert browsers == [] and not signin.asks_person(TEAMS)


async def test_the_three_services_renew_in_turn(service, signin, browsers, plan, fake_teams, fake_sharepoint):
    await expired(service, fake_teams)
    sharepoint_on(service, "/sites/finance")
    plan["graph"] = [fake_teams.token]
    fake_sharepoint.valid[SITES] = {"other"}
    before = fake_sharepoint.valid[SITES]
    sites = asyncio.ensure_future(signin.renew_sharepoint(service.store.connection, SITES, service.sharepoint.cookies(SITES)))
    chats = asyncio.ensure_future(service.teams_client.chat(chat_id("budget")))
    mail = asyncio.ensure_future(signin.renew(service.store.connection))
    done = await asyncio.gather(sites, chats, mail, return_exceptions=True)
    assert done[1]["id"] and done[2] is None and before
    assert not signin._lock.locked() and all(b.closed.done() for b in browsers)
    assert state(service) == ("connected", "")


def test_a_call_answers_within_the_bridges_time():
    assert TEAMS_TOOL_SECONDS < 60


# ── its file ─────────────────────────────────────────────────────────────────


async def test_the_token_is_sealed_and_lives_through_a_restart(service, settings, fake_teams):
    turn_on(service, fake_teams)
    blob = open(settings.teams_path, "rb").read()
    assert fake_teams.token.encode() not in blob and ALFRED.encode() not in blob
    again = Service(settings)
    assert again.teams.token == fake_teams.token and again.status()["teams"]["allowed"] is True
    assert again.hosts.allows(GRAPH)
    # A label of its own: it opens as no other session's file.
    with pytest.raises(crypto.CryptoError):
        crypto.open_sealed(service.store.key, blob, b"lollo-outlook-sharepoint-v1")


@pytest.mark.parametrize("what", ["account", "off", "garbage", "kind"])
async def test_a_file_that_does_not_belong_is_deleted_on_load(service, settings, fake_teams, what):
    turn_on(service, fake_teams)
    raw = {"token": "t" * 40, "expires_at": time.time() + 99, "oid": HAL if what == "account" else ALFRED, "tid": TID}
    data = b"garbage" if what == "garbage" else crypto.seal(service.store.key, json.dumps(raw).encode(), b"other" if what == "kind" else KIND)
    open(settings.teams_path, "wb").write(data)
    assert GraphSession(settings, service.store, ["teams"] if what != "off" else []).token == ""
    assert not os.path.exists(settings.teams_path)


async def test_turning_off_ends_a_renewal_and_keeps_both_lists(service, signin, browsers, settings, plan, fake_teams, monkeypatch):
    turn_on(service, fake_teams, chat_id("private"))
    let_in(service, chat_id("customer"))
    monkeypatch.setattr(signin_module, "RENEW_SECONDS", 30)
    plan["graph"] = []
    service.signin.connect_teams()
    await until(lambda: browsers)
    cursor = service.teams_pages.clears
    await service.turn_off_teams()
    assert browsers[0].closed.done() and not signin._lock.locked()
    assert service.teams.token == "" and not os.path.exists(settings.teams_path) and service.teams_pages.clears > cursor
    assert not service.hosts.allows(GRAPH) and service.store.account == EMAIL
    assert service.policy.teams_private == (chat_id("private"),)
    # On again: the lists are as they were, and agents can read again.
    plan["graph"] = [fake_teams.token]
    await connected(service)
    assert service.policy.teams_private == (chat_id("private"),) and service.policy.teams_outside == (chat_id("customer"),)
    assert service.status()["teams"]["allowed"] is True


async def test_disconnecting_deletes_the_token(service, signin, settings, fake_teams):
    turn_on(service, fake_teams)
    await service.disconnect()
    assert service.teams.token == "" and not os.path.exists(settings.teams_path)
    assert service.status()["teams"]["allowed"] is False


async def test_another_mailbox_turns_teams_off_and_empties_both_lists(service, signin, settings, fake_teams, plan):
    turn_on(service, fake_teams, chat_id("private"))
    let_in(service, chat_id("customer"))
    assert service.status()["teams"]["allowed"] is True
    plan["outlook"], plan["graph"] = {"oid": HAL, "upn": "hal@example.com"}, [graph_token(oid=HAL)]
    await signin.begin()
    assert await finished(signin) == "connected" and service.store.session.oid == HAL
    teams = service.status()["teams"]
    assert (teams["on"], teams["allowed"], teams["private"], teams["outside"]) == (False, False, 0, 0)
    assert service.graph.token == "" and not os.path.exists(settings.teams_path) and not service.hosts.allows(GRAPH)
    await connected(service)
    assert service.policy.teams_account == (HAL, TID) and service.status()["teams"]["allowed"] is True


async def test_the_same_mailbox_again_changes_nothing(service, fake_teams):
    turn_on(service, fake_teams, chat_id("private"))
    service.connect(session(token="another-token-1234567890", oid=ALFRED, tid=TID))
    teams = service.status()["teams"]
    assert teams["allowed"] is True and teams["private"] == 1 and teams["state"] == "connected"


async def test_no_session_is_ever_logged(service, signin, plan, fake_teams, caplog):
    caplog.set_level(logging.DEBUG)
    await expired(service, fake_teams)
    plan["graph"] = [graph_token(scp="User.Read"), fake_teams.token]
    await service.teams_client.chat(chat_id("budget"))
    said = "\n".join(r.getMessage() for r in caplog.records)
    for secret in (fake_teams.token, plan["graph"][0], ALFRED, TID, service.store.session.token):
        assert secret not in said
    # And a mistake would be scrubbed, with every other session's as before.
    record = logging.LogRecord("x", logging.INFO, "f", 1, "%s %s", (service.teams.token, service.store.session.token), None)
    logs.SECRET_FILTER.filter(record)
    assert "eyJ" not in record.getMessage()


async def test_a_teams_renewal_ends_the_wait_after_a_late_mail_renewal(service, signin, browsers, plan, fake_teams, monkeypatch):
    await expired(service, fake_teams)
    connection = service.store.connection
    monkeypatch.setattr(signin_module, "RENEW_TOTAL_SECONDS", 0.2)
    working = signin._open

    async def stuck(purpose):
        await asyncio.sleep(30)

    signin._open = stuck
    for _ in range(2):
        with pytest.raises(LostAccess, match="could not be renewed in time"):
            await signin.renew(connection)
    assert signin.problem(connection) == RENEWAL_LATE and signin.expired is None
    # Teams' own renewal may still run, and stores Outlook's token on the way.
    monkeypatch.setattr(signin_module, "RENEW_TOTAL_SECONDS", 5.0)
    signin._open, plan["graph"] = working, [fake_teams.token]
    assert (await service.teams_client.chat(chat_id("budget")))["id"] and len(browsers) == 1
    assert signin.problem(connection) == ""
    await signin.renew(connection)


async def test_a_mail_renewal_that_only_waited_is_not_late(service, signin, monkeypatch):
    sign_in(service)
    monkeypatch.setattr(signin_module, "RENEW_TOTAL_SECONDS", 0.3)
    async with signin._lock:
        with pytest.raises(LostAccess, match=BUSY[:20]):
            await signin.renew(service.store.connection)
    assert signin.problem(service.store.connection) == ""
