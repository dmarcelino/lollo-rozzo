"""How fast Teams is asked, and the pauses Microsoft asks for (openspec teams-request-pacing)."""

import asyncio
import logging
import time
from collections import Counter

import httpx
import pytest

from lollo_outlook.teams_client import NotThere
from lollo_outlook.teams_pace import GRAPH, SEARCH, SlowDown, TeamsPace
from lollo_outlook.teams_search import Search
from lollo_outlook.teams_writer import NotSent, Progress

from .teams import HAL, OWN_MESSAGES, OWN_UNREAD, Clock, chat_id, turn_on

pytestmark = pytest.mark.anyio


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def pace(clock):
    return TeamsPace(clock, clock.sleep)


async def times(pace, clock, *asked):
    """When each request of these chats went out."""
    out = []

    async def one(chat):
        await pace.turn(GRAPH, chat)
        out.append((clock.now, chat))

    await asyncio.gather(*(one(chat) for chat in asked))
    return out


def most_in_a_second(moments):
    return max(sum(at <= other < at + 1 for other in moments) for at in moments)


async def test_one_request_a_second_for_a_chat(pace, clock):
    started = clock.now
    went = await times(pace, clock, *["a"] * 5)
    assert [at - started for at, _ in went] == [0, 1, 2, 3, 4]


async def test_four_requests_a_second_in_all(pace, clock):
    started = clock.now
    went = await times(pace, clock, *(f"chat{n}" for n in range(6)), *[""] * 6)
    assert most_in_a_second([at for at, _ in went]) == 4 and clock.now - started == 2
    went = await times(pace, clock, *("abc" * 5))
    assert most_in_a_second([at for at, _ in went]) <= 4
    for chat in "abc":
        assert most_in_a_second([at for at, asked in went if asked == chat]) == 1


async def test_a_few_requests_are_not_slowed(pace, clock):
    started = clock.now
    await times(pace, clock, "a", "b", "", "")
    assert clock.now == started


async def test_a_search_counts_too(pace, clock):
    started = clock.now
    for _ in range(4):
        await pace.turn(SEARCH)
    await pace.turn(GRAPH, "a")
    assert clock.now - started == 1


@pytest.mark.parametrize(
    ("header", "seconds"), [("30", 30), ("999999", 86_400), ("", 60), ("0", 60), ("soon", 60), ("9999999", 60), ("-5", 60)]
)
async def test_a_pause_lasts_as_long_as_microsoft_asked(pace, clock, header, seconds):
    assert isinstance(pace.pause(GRAPH, header), SlowDown)
    clock.now += seconds - 10
    with pytest.raises(SlowDown, match="try again in 10 seconds"):
        await pace.turn(GRAPH, "a")
    with pytest.raises(SlowDown):
        pace.check(GRAPH)
    # The other service was not the one that asked.
    pace.check(SEARCH)
    await pace.turn(SEARCH)
    clock.now += 10
    pace.check(GRAPH)
    await pace.turn(GRAPH, "a")


async def test_a_second_pause_never_shortens_the_first(pace, clock):
    pace.pause(GRAPH, "100")
    pace.pause(GRAPH, "5")
    clock.now += 50
    with pytest.raises(SlowDown, match="50 seconds"):
        pace.check(GRAPH)


async def test_what_waits_for_its_turn_is_not_sent_once_a_pause_began(pace, clock):
    await pace.turn(GRAPH, "a")
    waiting = asyncio.ensure_future(pace.turn(GRAPH, "a"))
    await asyncio.sleep(0)
    pace.pause(GRAPH, "30")
    with pytest.raises(SlowDown):
        await waiting


async def test_a_pause_is_logged_with_who_asked_and_after_how_much(pace, clock, caplog):
    caplog.set_level(logging.INFO)
    await pace.turn(GRAPH, "KNOWNOLD")
    clock.now += 61
    for number in range(3):
        await pace.turn(GRAPH, f"KNOWN{number}")
    await pace.turn(SEARCH)
    pace.pause(GRAPH, "30")
    pace.pause(SEARCH, "KNOWN")
    assert [r.getMessage() for r in caplog.records if r.name == "lollo_outlook.teams"] == [
        "Teams asked for a pause of 30 seconds; its requests in the last minute: 3",
        "Microsoft's search asked for a pause of 60 seconds; its requests in the last minute: 1",
    ]


async def test_the_real_clock():
    pace, started = TeamsPace(), time.monotonic()
    await pace.turn(GRAPH, "a")
    await pace.turn(GRAPH, "a")
    assert 0.99 <= time.monotonic() - started < 3


# ── where it is used ─────────────────────────────────────────────────────────


@pytest.fixture
def on(service, fake_teams):
    turn_on(service, fake_teams, level="self-messages")
    fake_teams.chat("budget", HAL)
    return service


async def test_every_request_to_teams_waits_for_its_turn(on, fake_teams, teams_clock):
    sent, chat = [], fake_teams.chat("budget", HAL)
    number = fake_teams.say(chat, HAL, "x")

    def handle(request):
        sent.append((teams_clock.now, "budget" in str(request.url)))
        return fake_teams._handle(request)

    for part in (on.teams_client, on.teams_search, on.teams_writer):
        part._http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    client = on.teams_client
    await asyncio.gather(
        client.chats(), client.chats(), client.chat(chat), client.members(chat), client.messages(chat), client.message(chat, number),
        client.sign_in_names([HAL]), on.teams_search.find("x", "x", 0, Search()), on.teams_writer.message("<p>x</p>", lambda: None, Progress()),
    )  # fmt: skip
    assert len(sent) == 10 and most_in_a_second([at for at, _ in sent]) <= 4
    assert most_in_a_second([at for at, of_chat in sent if of_chat]) == 1
    # A chat's id counts as one however it is written.
    before = teams_clock.now = teams_clock.now + 5
    await client.chat(chat)
    with pytest.raises(NotThere):  # to the fake it is another
        await client.chat(chat.replace("budget", "BUDGET"))
    assert teams_clock.now - before >= 1


@pytest.mark.parametrize("status", [429, 503])
async def test_after_graph_asked_for_a_pause_nothing_is_sent_to_it(on, fake_teams, teams_clock, status):
    fake_teams.status = [("me/chats", httpx.Response(status, headers={"retry-after": "30"}))]
    with pytest.raises(SlowDown, match="30 seconds"):
        await on.teams_client.chats()
    fake_teams.status = []
    teams_clock.now += 10
    renewals = []

    async def renew(connection, used):
        renewals.append(used)

    on.teams_client.use_renewer(renew)
    on.teams.refused(on.teams.token)  # nor is a new token fetched for what can't be sent
    client = on.teams_client
    for ask in (client.chats(), client.chat(chat_id("budget")), client.sign_in_names([HAL])):
        with pytest.raises(SlowDown, match="20 seconds"):
            await ask
    with pytest.raises(NotSent, match="20 seconds"):
        await on.teams_writer.message("<p>x</p>", lambda: None, Progress())
    assert len(fake_teams.requests) == 1 and renewals == []
    await on.teams_search.find("x", "x", 0, Search())
    assert on.teams.take(on.store.connection, [fake_teams.token]) == ""
    teams_clock.now += 20
    await client.chats()
    assert len(fake_teams.requests) == 3


@pytest.mark.parametrize("status", [429, 503])
async def test_after_the_search_asked_for_a_pause_reading_goes_on(on, fake_teams, teams_clock, status):
    fake_teams.status = [("substrate", httpx.Response(status, headers={"retry-after": "30"}))]
    for left in ("30", "20"):
        with pytest.raises(SlowDown, match=f"{left} seconds"):
            await on.teams_search.find("x", "x", 0, Search())
        teams_clock.now += 10
    assert len(fake_teams.requests) == 1
    await on.teams_client.chats()


@pytest.mark.parametrize("status", [429, 503])
async def test_a_write_that_was_told_to_wait_pauses_reading_too(on, fake_teams, status):
    fake_teams.write_status = [httpx.Response(status, headers={"retry-after": "30"})]
    with pytest.raises(Exception):  # noqa: B017  (which one is test_teams_writer.py's)
        await on.teams_writer.message("<p>x</p>", lambda: None, Progress())
    with pytest.raises(SlowDown, match="30 seconds"):
        await on.teams_client.chats()


async def test_a_pause_between_a_message_and_its_mark(on, fake_teams, teams_clock):
    fake_teams.before_write = lambda url: on.teams_pace.pause(GRAPH, "30")
    progress = Progress()
    await on.teams_writer.message("<p>x</p>", lambda: None, progress)
    assert (progress.sent, progress.marked) == (True, False)
    assert [url for url, _ in fake_teams.wrote] == [OWN_MESSAGES]


async def test_what_is_allowed_is_checked_after_the_wait_for_a_turn(on, fake_teams, teams_clock):
    """The person may change it meanwhile."""
    asked = Counter()

    def allowed():
        asked[teams_clock.now] += 1

    await on.teams_writer.message("<p>x</p>", allowed, Progress())
    [first, second] = sorted(asked)
    assert second - first >= 1 and [url for url, _ in fake_teams.wrote] == [OWN_MESSAGES, OWN_UNREAD]


def test_the_service_has_one_pace(service, settings):
    from lollo_outlook.service import Service

    for each in (service, Service(settings)):
        assert each.teams_client._pace is each.teams_search._pace is each.teams_writer._pace is each.teams_pace
    assert Service(settings).teams_pace._clock is time.monotonic
