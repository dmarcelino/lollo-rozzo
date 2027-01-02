"""Which chats an agent may have (openspec teams-read-only, D5)."""

import asyncio
import logging

import httpx
import pytest

from lollo_outlook.teams_pace import SlowDown
from lollo_outlook.teams_rules import (
    MEMBERS_SECONDS,
    NAMES_SECONDS,
    OUTSIDE,
    PRIVATE,
    REFUSED,
    UNKNOWN,
    ChatRules,
    Refused,
)

from .teams import ADDED, ALFRED, CUSTOMER, GUEST, HAL, LUCIUS, TID, chat_id, keep_private, let_in, person, turn_on

pytestmark = pytest.mark.anyio


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def rules(service, fake_teams, clock):
    turn_on(service, fake_teams)
    return ChatRules(service.teams_client, service.store, lambda: service.policy, clock)


async def refused(rules, chat):
    with pytest.raises(Refused) as error:
        await rules.chat(chat)
    assert str(error.value) == REFUSED, "every refusal reads the same"
    return True


async def listed(service, rules):
    rows, _ = await service.teams_client.chats()
    return [chat.id if chat else None for chat in await rules.allowed(rows)]


@pytest.mark.parametrize("kind", ["oneOnOne", "group", "meeting"])
async def test_a_chat_of_colleagues_is_allowed(rules, fake_teams, kind):
    chat = await rules.chat(fake_teams.chat("budget", HAL, LUCIUS, kind=kind))
    assert chat.members == {ALFRED: "Alfred", HAL: "Hal", LUCIUS: "Lucius"} and chat.topic == "budget"


NO_TENANT = {"displayName": "X", "userId": person(50), "roles": ["owner"]}
NO_ROLES = {"displayName": "X", "userId": person(50), "tenantId": TID}
NEW_ROLE = {"displayName": "X", "userId": person(50), "tenantId": TID, "roles": ["owner", "visitor"]}
NO_ID = {"displayName": "X", "tenantId": TID, "roles": []}


@pytest.mark.parametrize("who", [CUSTOMER, GUEST, ADDED, NO_TENANT, NO_ROLES, NEW_ROLE, NO_ID, {}])
async def test_a_chat_with_someone_from_outside_is_left_out(service, rules, fake_teams, who):
    if isinstance(who, dict) and who.get("userId"):
        fake_teams.people[who["userId"]] = {"upn": "x@example.com"}
    chat = fake_teams.chat("budget", HAL, who)
    assert await refused(rules, chat) and await listed(service, rules) == [None]
    # Until the person allows that chat, and not another one.
    let_in(service, chat_id("other"))
    assert await refused(rules, chat) and await listed(service, rules) == [None]
    let_in(service, chat)
    members = (await rules.chat(chat)).members
    assert HAL in members and "" not in members and await listed(service, rules) == [chat]
    service.set_chats([], [], [chat], [])
    assert await refused(rules, chat) and await listed(service, rules) == [None]


@pytest.mark.parametrize("mark", ["#EXT#", "#ext#", "#Ext#"])
async def test_the_directory_shows_an_outside_account_in_any_case(rules, fake_teams, mark):
    fake_teams.people[HAL]["upn"] = f"hal_example.net{mark}@example.onmicrosoft.com"
    assert await refused(rules, fake_teams.chat("budget", HAL))


async def test_a_chat_whose_members_could_not_be_checked_can_be_allowed(service, rules, fake_teams):
    chat = fake_teams.chat("budget", HAL)
    fake_teams.no_names = {HAL}
    assert await refused(rules, chat)
    let_in(service, chat)
    assert (await rules.chat(chat)).members[HAL] == "Hal"


@pytest.mark.parametrize("how", ["missing", "empty", "blank", "none", "refused"])
async def test_a_failed_lookup_leaves_out_and_is_asked_again(rules, fake_teams, how):
    chat = fake_teams.chat("budget", HAL)
    if how == "missing":
        fake_teams.no_names = {HAL}
    elif how == "refused":
        fake_teams.status = [("/users?", httpx.Response(403, json={}))]
    else:
        fake_teams.people[HAL]["upn"] = {"empty": "", "blank": " ", "none": None}[how]
    assert await refused(rules, chat)
    fake_teams.no_names, fake_teams.status = set(), []
    fake_teams.people[HAL]["upn"] = "hal@example.com"
    assert (await rules.chat(chat)).id == chat
    asked = len(fake_teams.asked("/users?"))
    assert asked == 2
    await rules.chat(chat)
    assert len(fake_teams.asked("/users?")) == asked, "then it is known for a day"


async def test_people_are_looked_up_again_after_a_day_and_members_after_minutes(rules, fake_teams, clock):
    chat = fake_teams.chat("budget", HAL)
    await rules.chat(chat)
    await rules.chat(chat)
    assert len(fake_teams.asked("/chats/19")) == 1
    clock.now += 301
    fake_teams.chats[chat]["people"].append(CUSTOMER)
    assert await refused(rules, chat)
    assert len(fake_teams.asked("/users?")) == 1
    fake_teams.chats[chat]["people"].remove(CUSTOMER)
    fake_teams.people[HAL]["upn"] = "hal#EXT#@example.com"
    clock.now += NAMES_SECONDS
    assert await refused(rules, chat)


async def test_a_kept_sign_in_name_is_only_yes_or_no(rules, fake_teams):
    await rules.chat(fake_teams.chat("budget", HAL))
    assert {outside for _, outside in rules._people.values()} == {False}
    assert "hal@example.com" not in repr(vars(rules)["_people"]) + repr(vars(rules)["_chats"])


async def test_every_id_that_is_no_chats_is_refused_unasked(rules, fake_teams):
    for bad in [
        "48:notifications", "48:notes", "19:abc@thread.tacv2", "19:abc@thread.v2;messageid=1", "19:abc@thread.v2%2F..",
        "19:x@thread.v2/../../me/messages", "19:x@thread.v2\n", " 19:x@thread.v2", "", None, 5, ["19:x@thread.v2"],
    ]:  # fmt: skip
        assert await refused(rules, bad)
    assert fake_teams.requests == []


async def test_what_graph_does_not_give_is_refused_the_same(rules, fake_teams):
    assert await refused(rules, chat_id("nothere"))
    # A channel under an older id, and an answer for another chat.
    assert await refused(rules, fake_teams.chat("old", HAL, kind="unknownFutureValue", id="19:old@thread.skype"))
    chat = fake_teams.chat("budget", HAL)
    fake_teams.status = [("/chats/19:budget", httpx.Response(200, json={**fake_teams._row(chat, ["members"]), "id": chat_id("x")}))]
    assert await refused(rules, chat)


async def test_a_private_chat_is_refused_unasked_in_any_case_of_its_letters(service, rules, fake_teams):
    chat = fake_teams.chat("Budget", HAL)
    await rules.chat(chat)
    asked = len(fake_teams.requests)
    keep_private(service, chat)
    assert await refused(rules, chat) and await refused(rules, chat.replace("Budget", "bUDGET"))
    assert len(fake_teams.requests) == asked
    assert await listed(service, rules) == [None]
    assert not fake_teams.asked("/members"), "nor its members"


async def test_a_private_chat_stays_refused_when_it_is_allowed(service, rules, fake_teams):
    chat = fake_teams.chat("Customer", CUSTOMER)
    let_in(service, chat)
    await rules.chat(chat)
    keep_private(service, chat.lower())
    assert await refused(rules, chat) and await listed(service, rules) == [None] and service.policy.teams_outside == ()
    service.set_chats([chat], [], [], [])
    assert await refused(rules, chat), "private took the permission away"


async def test_a_permission_does_not_open_what_is_no_chat(service, rules, fake_teams):
    channel = fake_teams.chat("old", HAL, kind="unknownFutureValue", id="19:old@thread.skype")
    let_in(service, channel, chat_id("nothere"))
    assert await refused(rules, channel) and await refused(rules, chat_id("nothere"))
    assert await listed(service, rules) == [None]


async def test_a_permission_taken_back_while_the_chat_is_checked_counts(service, rules, fake_teams):
    chat = fake_teams.chat("customer", HAL, CUSTOMER)
    let_in(service, chat)
    row = fake_teams._row

    def meanwhile(*args):
        service.set_chats([], [], [chat], [])
        return row(*args)

    fake_teams._row = meanwhile
    assert await refused(rules, chat)


async def test_someone_from_outside_who_joins_closes_a_chat_until_it_is_allowed(service, rules, fake_teams, clock):
    chat = fake_teams.chat("budget", HAL)
    await rules.chat(chat)
    fake_teams.chats[chat]["people"].append(CUSTOMER)
    clock.now += MEMBERS_SECONDS
    assert await refused(rules, chat)
    let_in(service, chat)
    assert CUSTOMER in (await rules.chat(chat)).members


async def test_a_chat_marked_private_while_it_is_checked_is_refused(service, rules, fake_teams):
    chat = fake_teams.chat("budget", HAL)
    names = fake_teams._names

    def meanwhile(query):
        keep_private(service, chat)
        return names(query)

    fake_teams._names = meanwhile
    assert await refused(rules, chat)


async def test_the_people_of_a_private_chat_are_not_looked_up(service, fake_teams):
    turn_on(service, fake_teams, chat_id("private"))
    fake_teams.chat("private", LUCIUS)
    fake_teams.chat("open", HAL)
    assert await listed(service, service.teams_rules) == [None, chat_id("open")]
    [url] = fake_teams.asked("/users?")
    assert HAL in url and LUCIUS not in url


def many(fake_teams, count):
    for number in range(100, 100 + count):
        fake_teams.people[person(number)] = {"name": f"P{number}", "tid": TID, "upn": f"p{number}@example.com", "roles": []}
    return [person(number) for number in range(100, 100 + count)]


async def test_the_26th_member_counts(service, rules, fake_teams):
    good = fake_teams.chat("good", *many(fake_teams, 40))
    bad = fake_teams.chat("bad", *many(fake_teams, 30), CUSTOMER, at=1)
    assert await listed(service, rules) == [good, None]
    assert len(fake_teams.asked("/members")) == 2
    assert len((await rules.chat(good)).members) == 41 and await refused(rules, bad)
    assert len(fake_teams.asked("/members")) == 2, "they are known for some minutes"
    # 15 at a time.
    assert all(url.count("aaaaaaaa-") <= 15 for url in fake_teams.asked("/users?"))


async def test_every_member_of_a_large_allowed_chat_is_known(service, rules, fake_teams):
    chat = fake_teams.chat("large", CUSTOMER, *many(fake_teams, 40))
    # Closed, its first 25 are enough to know why, and are what is kept.
    assert await refused(rules, chat) and not fake_teams.asked("/members")
    let_in(service, chat)
    assert len((await rules.chat(chat)).members) == 42
    fake_teams.status = [("/members", httpx.Response(500))]
    assert await listed(service, rules) == [chat], "they are known for some minutes"


async def test_an_allowed_chat_whose_members_cannot_be_read_stays_closed(service, rules, fake_teams):
    chat = fake_teams.chat("large", CUSTOMER, *many(fake_teams, 40))
    let_in(service, chat)
    fake_teams.status = [("/members", httpx.Response(500))]
    assert await refused(rules, chat) and await listed(service, rules) == [None]


@pytest.mark.parametrize("answer", [httpx.Response(403), httpx.Response(500), httpx.Response(200, json={"value": []}), httpx.Response(200, json={"value": [None]})])
async def test_members_that_cannot_be_read_leave_the_chat_out(service, rules, fake_teams, answer):
    chat = fake_teams.chat("large", *many(fake_teams, 30))
    fake_teams.status = [("/members", answer)]
    assert await refused(rules, chat) and await listed(service, rules) == [None]
    [seen] = await rules.review((await service.teams_client.chats())[0])
    assert seen.why == UNKNOWN


async def test_a_request_to_slow_down_ends_the_call(service, rules, fake_teams):
    fake_teams.chat("budget", HAL)
    fake_teams.status = [("/users?", httpx.Response(429, headers={"retry-after": "30"}))]
    with pytest.raises(SlowDown, match="30"):
        await listed(service, rules)


async def test_names_that_came_before_a_wait_are_kept(service, rules, fake_teams, teams_clock):
    people = [person(number) for number in range(100, 190)]
    for who in people:
        fake_teams.people[who] = {"name": "Someone", "tid": TID, "upn": "someone@example.com", "roles": []}
    for at in range(0, 90, 15):
        fake_teams.chat(f"chat{at}", *people[at : at + 15])
    asked, wait = [], True

    async def handle(request):
        if "/users" in request.url.path:
            asked.append(request)
            if wait and len(asked) == 5:
                return httpx.Response(429, headers={"retry-after": "30"})
        return fake_teams._handle(request)

    service.teams_client._http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    with pytest.raises(SlowDown):
        await listed(service, rules)
    first, wait = len(asked), False
    teams_clock.now += 30
    assert None not in await listed(service, rules)
    assert len(asked) - first <= 7 - 4, "the four that were answered are not asked again"


async def test_a_wait_ends_the_other_requests(service, rules, fake_teams):
    for number in range(20):
        fake_teams.chat(f"chat{number}", *(HAL for _ in range(24)))  # their members are read apart
    rows, _ = await service.teams_client.chats()
    asked = []

    async def handle(request):
        asked.append(request)
        await asyncio.sleep(0.01)
        return httpx.Response(429, headers={"retry-after": "30"})

    service.teams_client._http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    with pytest.raises(SlowDown):
        await rules.allowed(rows)
    before = len(asked)
    await asyncio.sleep(0.2)
    assert len(asked) == before <= 8


async def test_the_persons_list_says_why_and_logs_nobody(service, rules, fake_teams, caplog):
    caplog.set_level(logging.DEBUG)
    turn_on(service, fake_teams, chat_id("private"))
    fake_teams.chat("open", HAL, topic=None)
    fake_teams.chat("private", LUCIUS, at=1)
    fake_teams.chat("customer", CUSTOMER, at=2)
    fake_teams.chat("added", ADDED, at=3)
    fake_teams.no_names = {GUEST}
    fake_teams.people[GUEST]["roles"] = []
    fake_teams.chat("unknown", GUEST, at=4)
    let_in(service, chat_id("added"))
    seen = await rules.review((await service.teams_client.chats())[0])
    assert [c.topic for c in seen if c.allowed] == ["added"]
    assert [(c.topic, c.why) for c in seen] == [("", ""), ("private", PRIVATE), ("customer", OUTSIDE), ("added", OUTSIDE), ("unknown", UNKNOWN)]
    assert seen[0].names == ("Hal",) and seen[0].last.startswith("2026-12-01T09:00")
    ours = "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("lollo"))
    assert "example" not in ours and "Hal" not in ours and "19:" not in ours


async def test_another_connection_or_turning_off_forgets_people(service, fake_teams):
    turn_on(service, fake_teams)
    chat = fake_teams.chat("budget", HAL)
    await service.teams_rules.chat(chat)
    assert service.teams_rules._people and service.teams_rules._chats
    await service.turn_off_teams()
    assert not service.teams_rules._people and not service.teams_rules._chats
