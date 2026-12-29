"""How Planner connects and is renewed, the token it shares with Teams, and what keeps both
apart from mail (openspec planner-access, D1, specs planner-connection), against the fake
Outlook page of test_teams_signin.py."""

from __future__ import annotations

import asyncio
import logging
import os
import time

import pytest

from lollo_outlook.graph_session import (
    NO_CHATS,
    NO_PLANS,
    NOT_BOTH,
    PLANNER_NO_TOKEN,
    PLANNER_OTHER_ACCOUNT,
    GraphSession,
)
from lollo_outlook.levels import InvalidPolicy
from lollo_outlook.service import Service
from lollo_outlook.signin import PLANNER, PLANNER_AGAIN, PLANNER_CANCELLED, TEAMS
from lollo_outlook.tokens import LostAccess

from . import test_teams_signin as teams_signin
from .conftest import EMAIL, session
from .planner import BOTH, PLANS_ONLY, planner_id
from .planner import turn_on as planner_on
from .teams import ALFRED, GRAPH, HAL, OTHER_TID, TID, chat_id, graph_token, sign_in
from .teams import turn_on as teams_on
from .test_sharepoint_signin import until
from .test_signin import finished

pytestmark = pytest.mark.anyio
# The fake sign-in browser and the sign-in that drives it, as Teams' tests have them.
browsers, signin = teams_signin.browsers, teams_signin.signin


@pytest.fixture
def plan(fake_planner):
    return {"at": {}, "graph": [fake_planner.token], "delay": 0.1, "outlook": {"jti": "a"}}


def state(service, name="planner"):
    one = service.status()[name]
    return one["state"], one["why"]


async def connected(service, expect="connected"):
    await service.connect_planner()
    await until(lambda: state(service)[0] != "connecting")
    assert state(service)[0] == expect


def both(service, fake_teams, fake_planner, scopes=BOTH):
    """Teams and Planner on, with one token of these permissions."""
    token = fake_teams.token = fake_planner.token = graph_token(scp=scopes, jti="both")
    sign_in(service)
    service.update_policy({"teamsOn": True, "teamsAccount": [ALFRED, TID], "plannerOn": True, "plannerAccount": [ALFRED, TID]})
    service._use_graph()
    service.graph.take(service.store.connection, [token])
    service.update_policy({"levels": {"planner": "readonly", "teams": "readonly"}})
    fake_teams.chat("budget", HAL)
    fake_planner.plan("launch")
    return token


async def works(service, name):
    try:
        if name == "teams":
            return bool((await service.teams_client.chat(chat_id("budget")))["id"])
        return bool((await service.planner_client.plan(planner_id("launch")))["id"])
    except LostAccess:
        return False


# ── connecting ───────────────────────────────────────────────────────────────


async def test_the_kept_sign_in_connects_planner_and_gives_it_no_level(service, signin, browsers, settings, fake_planner):
    sign_in(service)
    await service.connect_planner()
    assert state(service)[0] == "connecting" and service.hosts.allows(GRAPH)
    await until(lambda: state(service)[0] != "connecting")
    [fake] = browsers
    assert fake.purpose == "renew" and fake.closed.done() and state(service) == ("connected", "")
    assert service.planner.token == fake_planner.token and os.path.exists(settings.teams_path)
    assert service.policy.level("planner") is None and service.teams.token == "" and not service.policy.teams_on


@pytest.mark.parametrize("scopes", ["Group.ReadWrite.All", "tasks.readwrite User.Read"])
async def test_either_permission_opens_it(service, signin, plan, scopes):
    plan["graph"] = [graph_token(scp=scopes)]
    sign_in(service)
    await connected(service)


@pytest.mark.parametrize(
    ("over", "why"),
    [
        ({"scp": "User.Read Group.Read.All Tasks.Read Chat.Read"}, NO_PLANS),
        ({"scp": None}, NO_PLANS),
        ({"scp": PLANS_ONLY, "oid": HAL}, PLANNER_OTHER_ACCOUNT),
        ({"scp": PLANS_ONLY, "tid": OTHER_TID}, PLANNER_OTHER_ACCOUNT),
        ({"scp": PLANS_ONLY, "aud": "https://outlook.office.com"}, PLANNER_NO_TOKEN),
        ({"scp": PLANS_ONLY, "exp": 5}, PLANNER_NO_TOKEN),
    ],
)
async def test_any_other_token_is_dropped_and_said(service, signin, settings, plan, over, why):
    plan["graph"] = [graph_token(**over)]
    sign_in(service)
    await connected(service, "not connected")
    assert state(service) == ("not connected", why)
    assert service.graph.token == "" and not os.path.exists(settings.teams_path)
    assert service.store.account == EMAIL and signin.expired != service.store.connection


async def test_teams_token_connects_planner_without_the_browser(service, signin, browsers, fake_teams):
    fake_teams.token = graph_token(scp=BOTH)
    teams_on(service, fake_teams)
    await service.connect_planner()
    assert state(service) == ("connected", "") and browsers == [] and service.planner.token == fake_teams.token
    # And the other way round.
    await service.turn_off_teams()
    await service.connect_teams()
    assert state(service, "teams") == ("connected", "") and browsers == []


@pytest.mark.parametrize("name", ["teams", "planner"])
async def test_a_token_that_opens_it_ends_an_earlier_refusal(service, signin, browsers, fake_teams, name):
    """Microsoft asked for the person when this one was renewed; since then the other one's
    renewal brought a token that opens both."""
    fake_teams.token = graph_token(scp=BOTH)
    teams_on(service, fake_teams)
    await service.connect_planner()
    signin._refused[name] = service.store.connection
    assert state(service, name)[0] == "not connected"
    await getattr(service, f"turn_off_{name}")()
    await getattr(service, f"connect_{name}")()
    assert state(service, name) == ("connected", "") and not signin.asks_person(name) and browsers == []


async def test_a_teams_token_that_does_not_open_planner_leaves_teams_alone(service, signin, browsers, plan, fake_teams):
    teams_on(service, fake_teams)
    fake_teams.chat("budget", HAL)
    plan["graph"] = [graph_token(jti="again")]
    await connected(service, "not connected")
    assert state(service) == ("not connected", NO_PLANS) and state(service, "teams") == ("connected", "")
    assert len(browsers) == 1 and service.teams.token
    # One that opens Planner alone doesn't take Teams' away.
    plan["graph"] = [graph_token(scp=PLANS_ONLY)]
    kept = service.teams.token
    await connected(service, "not connected")
    assert state(service) == ("not connected", NOT_BOTH) and state(service, "teams")[0] == "connected"
    assert service.teams.token == kept


async def test_microsoft_asking_for_the_person_and_a_sign_in_that_mends_it(service, signin, browsers, plan, fake_planner):
    sign_in(service)
    plan["at"] = {"outlook": "form"}
    await connected(service, "not connected")
    assert state(service) == ("not connected", PLANNER_AGAIN) and signin.asks_person(PLANNER)
    assert signin.expired != service.store.connection and service.store.account == EMAIL
    with pytest.raises(LostAccess, match="Microsoft asks for you"):
        await service.planner_client.plans()
    assert len(browsers) == 1, "it is answered at once"
    plan["at"] = {}
    await signin.begin()
    assert await finished(signin) == "connected" and state(service) == ("connected", "")


async def test_without_a_mailbox_it_does_not_connect(service, signin):
    with pytest.raises(InvalidPolicy, match="Sign in to Outlook first"):
        await service.connect_planner()
    assert not service.policy.planner_on


async def test_a_sign_in_connects_both_and_waits_for_a_token_of_both(service, signin, browsers, plan):
    service.update_policy({"teamsOn": True, "teamsAccount": [ALFRED, TID], "plannerOn": True, "plannerAccount": [ALFRED, TID]})
    service._use_graph()
    plan["graph"] = [graph_token(jti="chats"), graph_token(scp=BOTH, jti="both")]
    steps = set()
    await signin.begin()
    while signin.signing_in:
        steps.add(signin.step)
        await asyncio.sleep(0.005)
    assert state(service) == ("connected", "") == state(service, "teams") and service.planner.token == plan["graph"][1]
    assert steps <= {"outlook", TEAMS, ""} and len(browsers) == 1


@pytest.mark.parametrize("how", ["late", "cancel"])
async def test_a_sign_in_that_opens_only_one_says_why_of_the_other(service, signin, plan, how, monkeypatch):
    service.update_policy({"teamsOn": True, "teamsAccount": [ALFRED, TID], "plannerOn": True, "plannerAccount": [ALFRED, TID]})
    service._use_graph()
    plan["graph"] = [graph_token(jti="chats")]
    if how == "cancel":
        monkeypatch.setattr("lollo_outlook.signin.TEAMS_STEP_SECONDS", 30)
    await signin.begin()
    if how == "cancel":
        await until(lambda: service.teams.token)
        await signin.cancel()
    else:
        assert await finished(signin) == "connected"
    assert state(service, "teams") == ("connected", "") and service.store.account == EMAIL
    assert state(service) == ("not connected", PLANNER_CANCELLED if how == "cancel" else NO_PLANS)


# ── one token for two ────────────────────────────────────────────────────────


@pytest.mark.parametrize(("teams", "planner"), [(True, True), (True, False), (False, True), (False, False)])
@pytest.mark.parametrize("scopes", [BOTH, "Chat.Read", PLANS_ONLY, "User.Read"])
async def test_the_token_is_kept_only_while_it_opens_what_is_on(service, settings, teams, planner, scopes):
    sign_in(service)
    account = [ALFRED, TID]
    service.update_policy({"teamsOn": teams, "teamsAccount": account, "plannerOn": planner, "plannerAccount": account})
    service._use_graph()
    token = graph_token(scp=scopes)
    service.graph.take(service.store.connection, [token])
    chats, plans = teams and "Chat" in scopes, planner and "Group" in scopes
    assert (service.teams.token, service.planner.token) == (token if chats else "", token if plans else "")
    assert os.path.exists(settings.teams_path) is (chats or plans) is bool(service.graph.token)
    assert service.hosts.allows(GRAPH) is (teams or planner)
    if teams and planner and chats != plans:
        name, why = ("planner", NO_PLANS) if chats else ("teams", NO_CHATS)
        assert state(service, name) == ("not connected", why)
    # It is the same after a restart.
    again = Service(settings)
    assert (again.teams.token, again.planner.token) == (service.teams.token, service.planner.token)


async def test_turning_one_off_leaves_the_other_and_the_last_deletes_the_token(service, signin, browsers, settings, fake_teams, fake_planner):
    token = both(service, fake_teams, fake_planner)
    await service.turn_off_teams()
    assert await works(service, "planner") and not await works(service, "teams") and browsers == []
    assert service.graph.token == token and service.hosts.allows(GRAPH) and service.policy.level("planner") == "readonly"
    clears = service.planner_pages.clears
    await service.turn_off_planner()
    assert service.graph.token == "" and not os.path.exists(settings.teams_path) and not service.hosts.allows(GRAPH)
    assert service.planner_pages.clears > clears and service.store.account == EMAIL
    assert not await works(service, "planner") and browsers == [], "nothing is asked of Microsoft while it is off"


async def test_a_token_only_the_one_turned_off_could_use_goes(service, settings, fake_teams, fake_planner):
    both(service, fake_teams, fake_planner, "Chat.Read")
    await service.turn_off_teams()
    assert service.policy.planner_on and service.graph.token == "" and not os.path.exists(settings.teams_path)


async def test_a_file_from_before_planner_keeps_teams_connected(service, settings, fake_teams):
    """The file is as it was: the same name, label and fields."""
    import json

    from lollo_outlook import crypto

    teams_on(service, fake_teams)
    raw = {"token": fake_teams.token, "expires_at": time.time() + 999, "oid": ALFRED, "tid": TID}
    with open(settings.teams_path, "wb") as handle:
        handle.write(crypto.seal(service.store.key, json.dumps(raw).encode(), b"lollo-outlook-teams-v1"))
    again = Service(settings)
    assert again.teams.token == fake_teams.token and again.status()["teams"]["allowed"] is True
    assert again.status()["planner"] == {"on": False, "state": "not connected", "why": "", "level": "", "plans": 0}
    kept = json.loads(crypto.open_sealed(service.store.key, open(settings.teams_path, "rb").read(), b"lollo-outlook-teams-v1"))
    assert set(kept) == set(raw)


async def test_another_accounts_file_is_deleted_on_load(service, settings, fake_teams, fake_planner):
    both(service, fake_teams, fake_planner)
    service.store.set(session(oid=HAL, tid=TID))
    assert GraphSession(settings, service.store, ["teams", "planner"]).token == ""
    assert not os.path.exists(settings.teams_path)


async def test_the_token_that_opens_most_is_taken_and_then_the_one_that_lasts(service, fake_teams, fake_planner):
    both(service, fake_teams, fake_planner)
    service.graph._expires_at = 0
    now = int(time.time())
    tokens = [graph_token(scp=s, exp=now + e, jti=j) for s, e, j in ((BOTH, 100, "a"), (BOTH, 200, "b"), ("Chat.Read", 900, "c"), (PLANS_ONLY, 900, "d"))]
    assert set(service.graph.take(service.store.connection, tokens).values()) == {""} and service.graph.token == tokens[1]
    # One that opens less never takes the place of one that works.
    assert service.teams.take(service.store.connection, [tokens[2]]) != "" and service.graph.token == tokens[1]
    # Once it no longer does, the one a service needs goes first.
    service.graph._expires_at = 0
    assert service.planner.take(service.store.connection, tokens[2:]) == "" and service.graph.token == tokens[3]
    assert state(service, "teams")[0] == "not connected"


# ── renewals ─────────────────────────────────────────────────────────────────


async def test_one_renewal_serves_both(service, signin, browsers, plan, fake_teams, fake_planner):
    both(service, fake_teams, fake_planner)
    service.graph._expires_at = 0
    fake_teams.token = fake_planner.token = graph_token(scp=BOTH, jti="new")
    plan["graph"] = [fake_teams.token]
    assert await asyncio.gather(works(service, "teams"), works(service, "planner"), works(service, "planner")) == [True] * 3
    assert len(browsers) == 1


async def test_without_a_graph_token_mail_works_and_planner_says_why(service, signin, browsers, plan, fake_planner):
    planner_on(service, fake_planner)
    service.graph._expires_at = 0
    plan["graph"] = []
    for _ in range(2):
        with pytest.raises(LostAccess, match="gave no access to Planner in time"):
            await service.planner_client.plans()
    assert len(browsers) == 1, "the second call is answered at once"
    assert state(service) == ("not connected", PLANNER_NO_TOKEN)
    assert service.store.session.expires_at > time.time() + 7000 and signin.expired != service.store.connection
    await service.client.list_folders()


async def test_a_renewal_that_brings_chats_alone_rests_planner_alone(service, signin, browsers, plan, fake_teams, fake_planner):
    both(service, fake_teams, fake_planner)
    service.graph._expires_at = 0
    fake_teams.token = graph_token(jti="chats")
    plan["graph"] = [fake_teams.token]
    assert await works(service, "teams") and state(service, "teams") == ("connected", "")
    assert state(service) == ("not connected", NO_PLANS)
    assert not await works(service, "planner") and not await works(service, "planner")
    assert len(browsers) == 2 and await works(service, "teams"), "and Teams goes on"


async def test_mail_never_waits_for_planner(service, signin, browsers, plan, fake_planner):
    planner_on(service, fake_planner)
    kept, plan["delay"] = service.planner.token, 5
    started = time.monotonic()
    await signin.renew(service.store.connection)
    assert time.monotonic() - started < 0.5 and browsers[0].closed.done() and service.planner.token == kept


async def test_turning_planner_off_ends_its_renewal_and_keeps_its_lists(service, signin, browsers, plan, fake_planner, monkeypatch):
    planner_on(service, fake_planner, planner_id("launch"), level="manage", assignees=("@example.com",))
    monkeypatch.setattr("lollo_outlook.signin.RENEW_SECONDS", 30)
    plan["graph"] = []
    signin.connect_planner()
    await until(lambda: browsers)
    await service.turn_off_planner()
    assert browsers[0].closed.done() and not signin._lock.locked() and service.graph.token == ""
    plan["graph"] = [fake_planner.token]
    await connected(service)
    policy = service.policy
    assert policy.level("planner") is None, "the person sets the level again"
    assert policy.planner_plans == (planner_id("launch"),) and policy.planner_assignees == ("@example.com",)


# ── whose it is ──────────────────────────────────────────────────────────────


async def test_another_mailbox_turns_planner_off_and_empties_both_lists(service, signin, settings, plan, fake_planner):
    planner_on(service, fake_planner, planner_id("launch"), level="manage", assignees=("@example.com",))
    plan["outlook"], plan["graph"] = {"oid": HAL, "upn": "hal@example.com"}, [graph_token(oid=HAL, scp=PLANS_ONLY)]
    await signin.begin()
    assert await finished(signin) == "connected" and service.store.session.oid == HAL
    policy = service.policy
    assert not policy.planner_on and policy.level("planner") is None and policy.planner_plans == () == policy.planner_assignees
    assert service.graph.token == "" and not os.path.exists(settings.teams_path) and not service.hosts.allows(GRAPH)
    await connected(service)
    assert service.policy.planner_account == (HAL, TID)


async def test_the_same_mailbox_again_changes_nothing(service, fake_planner):
    planner_on(service, fake_planner, planner_id("launch"), level="edit")
    before = service.policy
    service.connect(session(token="another-token-1234567890", oid=ALFRED, tid=TID))
    assert service.policy == before and state(service) == ("connected", "")


async def test_disconnecting_deletes_the_token(service, signin, settings, fake_teams, fake_planner):
    both(service, fake_teams, fake_planner)
    await service.disconnect()
    assert service.graph.token == "" and not os.path.exists(settings.teams_path)


async def test_no_token_is_ever_logged(service, signin, plan, fake_planner, caplog):
    caplog.set_level(logging.DEBUG)
    planner_on(service, fake_planner)
    service.graph._expires_at = 0
    fake_planner.token = graph_token(scp=PLANS_ONLY, jti="new")
    plan["graph"] = [graph_token(scp="User.Read"), fake_planner.token]
    await service.planner_client.plans()
    said = "\n".join(r.getMessage() for r in caplog.records)
    for secret in (*plan["graph"], ALFRED, TID):
        assert secret not in said
