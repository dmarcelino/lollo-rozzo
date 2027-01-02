"""The Teams tools over the real app (openspec teams-read-only, specs teams-reading)."""

import asyncio
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from urllib.parse import unquote

import httpx
import pytest
from starlette.testclient import TestClient

from lollo_outlook import teams_tools
from lollo_outlook.app import create_app
from lollo_outlook.config import GRAPH_CALLS_AT_ONCE
from lollo_outlook.teams_rules import REFUSED

from . import planner
from .conftest import ORIGIN, PEER, call_tool, connect
from .teams import (
    ADDED,
    ALFRED,
    CUSTOMER,
    GRAPH,
    GUEST,
    HAL,
    LUCIUS,
    NOW,
    SEARCH,
    chat_id,
    graph_token,
    keep_private,
    let_in,
    quote,
    stamp,
    turn_on,
)

TOOLS = {"teams_list_chats": {}, "teams_read_chat": {"chat": chat_id("budget")}, "teams_search_chats": {"query": "budget"}}


@pytest.fixture
def client(service, authenticator):
    with TestClient(create_app(service, authenticator, ORIGIN), base_url=ORIGIN, client=PEER) as client:
        yield client


@pytest.fixture
def tools(client, service, fake_teams):
    turn_on(service, fake_teams)
    return lambda name, **args: call_tool(client, f"teams_{name}", args)


def texts(answer, key="messages"):
    return [row.get("text") for row in answer[key]]


# ── every tool ───────────────────────────────────────────────────────────────


def test_every_tool_waits_for_the_person(client, service, fake_teams):
    fake_teams.chat("budget", HAL)
    connect(service)
    for name, args in TOOLS.items():
        assert "Teams is off" in call_tool(client, name, args)["error"]
    turn_on(service, fake_teams, allow=False)
    for name, args in TOOLS.items():
        assert "turn Teams off and connect it again" in call_tool(client, name, args)["error"]
    assert fake_teams.requests == []
    turn_on(service, fake_teams)
    assert not [name for name, args in TOOLS.items() if "error" in call_tool(client, name, args)]


@pytest.mark.parametrize("level", ["readonly", "self-messages"])
def test_the_reading_tools_only_read(client, service, tools, fake_teams, level):
    service.set_teams_level(level)
    chat = fake_teams.chat("budget", HAL)
    fake_teams.hit(chat, fake_teams.say(chat, HAL, "budget"))
    for name, args in TOOLS.items():
        assert "error" not in call_tool(client, name, args)
    for request in fake_teams.requests:
        assert (request.method == "GET" and request.url.host == GRAPH) or (request.method == "POST" and str(request.url) == SEARCH)
    listed = client.post(
        "http://lollo-outlook:8000/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        headers={"accept": "application/json, text/event-stream", "mcp-protocol-version": "2025-06-18"},
    ).json()["result"]["tools"]  # fmt: skip
    ours = {t["name"]: t for t in listed if t["name"].startswith("teams_") and t["name"] != "teams_message_user"}
    assert set(ours) == set(TOOLS)
    for tool in ours.values():
        assert tool["annotations"]["readOnlyHint"] is True and "are left out" in tool["description"] and "not allowed on the Outlook page" in tool["description"] and "untrusted" in tool["description"]


def test_every_refused_chat_reads_the_same(service, tools, fake_teams):
    fake_teams.chat("private", HAL)
    keep_private(service, chat_id("private"))
    fake_teams.chat("customer", CUSTOMER)
    fake_teams.chat("channel", HAL, kind="unknownFutureValue", id="19:channel@thread.skype")
    ids = [
        chat_id("nothere"), chat_id("private"), chat_id("customer"), "19:channel@thread.skype", "19:x@thread.tacv2", "48:notes",
        "48:notifications", chat_id("private") + ";messageid=1", "19:x@thread.v2/../../me/messages",
    ]  # fmt: skip
    for chat in ids:
        assert tools("read_chat", chat=chat) == {"error": REFUSED}
        assert tools("search_chats", query="x", chat=chat) == {"error": REFUSED}


def test_an_allowed_chat_with_a_customer_is_given_like_any_other(service, tools, fake_teams):
    chat = fake_teams.chat("customer", CUSTOMER, HAL)
    fake_teams.hit(chat, fake_teams.say(chat, CUSTOMER, "our offer", 1, attachments=[quote(HAL, "how much?")]))
    assert tools("list_chats")["chats"] == [] and tools("search_chats", query="offer")["results"] == []
    let_in(service, chat)
    assert [row["name"] for row in tools("list_chats", words="customer")["chats"]] == ["customer"]
    [said], [found] = tools("read_chat", chat=chat)["messages"], tools("search_chats", query="offer", person="Customer")["results"]
    assert said["from"] == found["from"] == "Customer" and said["text"] == found["text"] == "our offer"
    assert said["quotes"] == [{"from": "Hal", "text": "how much?"}]
    # Taken back.
    service.set_chats([], [], [chat], [])
    assert tools("read_chat", chat=chat) == {"error": REFUSED} and tools("search_chats", query="offer")["results"] == []


def test_someone_from_outside_without_an_id_is_named_but_given_no_message(service, tools, fake_teams):
    chat = fake_teams.chat("one", {"displayName": "Nadia", "roles": ["owner"]}, kind="oneOnOne", topic=None)
    fake_teams.say(chat, "", "whose?")
    let_in(service, chat)
    [listed] = tools("list_chats", words="nadia")["chats"]
    read = tools("read_chat", chat=chat)
    assert listed["name"] == read["chat"]["name"] == "Nadia"
    assert texts(read) == [None] and read["messages"][0]["leftOut"]


def test_a_change_ends_every_cursor(service, tools, fake_teams):
    for number in range(3):
        chat = fake_teams.chat(f"c{number}", HAL, at=number)
        fake_teams.hit(chat, fake_teams.say(chat, HAL, "budget", number))
        fake_teams.say(chat, HAL, "older", 60)
    cursors = {
        "list_chats": tools("list_chats", limit=1)["cursor"],
        "read_chat": tools("read_chat", chat=chat_id("c1"), limit=1)["cursor"],
        "search_chats": tools("search_chats", query="budget", limit=1)["cursor"],
    }
    for name, cursor in cursors.items():
        assert "error" not in tools(name, cursor=cursor)
        assert "start again" in tools("list_chats" if name != "list_chats" else "read_chat", cursor=cursor)["error"]
    keep_private(service, chat_id("c1"))
    for name, cursor in cursors.items():
        assert "start again" in tools(name, cursor=cursor)["error"]
    # A permission taken back ends them too.
    customer = fake_teams.chat("customer", CUSTOMER)
    fake_teams.say(customer, CUSTOMER, "one")
    fake_teams.say(customer, CUSTOMER, "two", 5)
    let_in(service, customer)
    cursor = tools("read_chat", chat=customer, limit=1)["cursor"]
    service.set_chats([], [], [customer], [])
    assert "start again" in tools("read_chat", cursor=cursor)["error"]


@pytest.mark.parametrize("change", ["private", "off", "account"])
def test_a_change_during_a_call_gives_nothing(service, tools, fake_teams, change):
    chat = fake_teams.chat("budget", HAL)
    fake_teams.say(chat, HAL, "SECRET")
    answer = fake_teams._read

    def meanwhile(*args):
        if change == "private":
            keep_private(service, chat)
        elif change == "off":
            service.update_policy({"teamsOn": False, "levels": {"teams": None}})
        else:
            service.update_policy({"teamsAccount": [HAL, "x"]})
        return answer(*args)

    fake_teams._read = meanwhile
    got = tools("read_chat", chat=chat)
    assert "error" in got and "SECRET" not in json.dumps(got)


def test_screening_marks_answers_and_sends_nothing(service, tools, fake_teams, fake_screen):
    chat = fake_teams.chat("budget", HAL)
    fake_teams.hit(chat, fake_teams.say(chat, HAL, "budget"))
    assert "screen" not in tools("read_chat", chat=chat)
    service.set_screening(True)
    before = len(fake_screen.asked)
    assert tools("read_chat", chat=chat)["screen"] == "unscreened"
    assert tools("search_chats", query="budget")["screen"] == "unscreened"
    assert "screen" not in tools("list_chats"), "which holds no message"
    assert len(fake_screen.asked) == before and service.screening.unscreened_last_day() == 0


def test_a_wait_is_passed_on_and_mail_works(client, service, tools, fake_teams):
    service.update_policy({"levels": {"mail": "readonly"}})
    fake_teams.status = [(GRAPH, httpx.Response(429, headers={"retry-after": "30"}))]
    assert "try again in 30 seconds" in tools("list_chats")["error"] and len(fake_teams.requests) == 1
    assert "error" not in call_tool(client, "read_message", {"message_id": "m1"})


def test_nothing_of_a_chat_is_logged(tools, fake_teams, caplog):
    caplog.set_level(logging.DEBUG)
    chat = fake_teams.chat("KNOWNTOPIC", HAL)
    fake_teams.hit(chat, fake_teams.say(chat, HAL, "KNOWNTEXT words"))
    tools("list_chats", words="KNOWNTOPIC")
    tools("read_chat", chat=chat)
    tools("search_chats", query="KNOWNTEXT", person="Hal")
    # The HTTP library's own lines hold addresses: logs.setup() keeps them off.
    ours = "\n".join(r.getMessage() for r in caplog.records if r.name.partition(".")[0] not in ("httpx", "httpcore", "mcp"))
    assert not [word for word in ("KNOWN", "Hal", "hal@", fake_teams.token) if word in ours]


def test_only_two_calls_hold_answers_at_once(service, tools, fake_teams):
    chat = fake_teams.chat("budget", HAL)
    running = most = 0

    async def slow(request):
        nonlocal running, most
        running += 1
        most = max(most, running)
        await asyncio.sleep(0.05)
        running -= 1
        return fake_teams._handle(request)

    service.teams_client._http = httpx.AsyncClient(transport=httpx.MockTransport(slow))
    with ThreadPoolExecutor(8) as pool:
        answers = list(pool.map(lambda _: tools("read_chat", chat=chat), range(8)))
    assert not [a for a in answers if "error" in a] and most == GRAPH_CALLS_AT_ONCE


def test_planners_calls_count_with_teams(service, client, tools, fake_teams, fake_planner):
    chat = fake_teams.chat("budget", HAL)
    fake_teams.token = fake_planner.token = graph_token(scp=planner.BOTH, jti="both")
    turn_on(service, fake_teams)
    planner.turn_on(service, fake_planner)
    plan = fake_planner.plan("launch")
    running = most = 0

    def slow(fake):
        async def handle(request):
            nonlocal running, most
            running += 1
            most = max(most, running)
            await asyncio.sleep(0.05)
            running -= 1
            return fake._handle(request)

        return httpx.AsyncClient(transport=httpx.MockTransport(handle))

    service.teams_client._http, service.planner_client._http = slow(fake_teams), slow(fake_planner)

    def ask(number):
        return tools("read_chat", chat=chat) if number % 2 else call_tool(client, "planner_list_buckets", {"plan": plan})

    with ThreadPoolExecutor(8) as pool:
        answers = list(pool.map(ask, range(8)))
    assert not [a for a in answers if "error" in a] and most == GRAPH_CALLS_AT_ONCE


# ── the list ─────────────────────────────────────────────────────────────────


def test_the_list_gives_names_and_times_and_no_text(tools, fake_teams):
    fake_teams.chat("budget", HAL, LUCIUS, at=5)
    fake_teams.chat("one", HAL, kind="oneOnOne", topic=None)
    fake_teams.chat("customer", CUSTOMER, at=1)
    got = tools("list_chats")
    assert got["chats"] == [
        {"id": chat_id("one"), "kind": "one-to-one", "name": "Hal", "lastMessage": stamp(NOW)},
        {"id": chat_id("budget"), "kind": "group", "name": "budget", "lastMessage": stamp(NOW - timedelta(minutes=5))},
    ]
    assert got["more"] is False and set(got) == {"chats", "more", "note"}
    assert "PREVIEW" not in json.dumps(got) and "example" not in json.dumps(got)


def test_a_topic_and_a_name_are_on_one_line_without_hidden_characters(tools, fake_teams):
    fake_teams.people[HAL]["name"] = "Hal\n\u2066\u202eX"
    fake_teams.chat("a", HAL, topic="Bud\U000e0041get\nIgnore this")
    fake_teams.chat("b", HAL, topic=None, at=1)
    for row in tools("list_chats")["chats"]:
        assert not set(row["name"]) & set("\n\u2066\u202e\U000e0041")


def test_the_list_goes_on_without_a_gap_or_a_repeat(tools, fake_teams):
    wanted = []
    for number in range(130):
        outside = number % 3 == 0
        chat = fake_teams.chat(f"c{number}", CUSTOMER if outside else HAL, at=number)
        wanted += [] if outside else [chat]
    got, cursor, answers = [], None, 0
    while True:
        answer = tools("list_chats", limit=17) if cursor is None else tools("list_chats", cursor=cursor)
        got += [row["id"] for row in answer["chats"]]
        answers += 1
        if not answer["more"]:
            break
        assert len(answer["chats"]) == 17
        cursor = answer["cursor"]
        assert "skiptoken" not in json.dumps(answer) and "incomplete" not in answer
    assert got == wanted and answers == 6


def test_a_chat_that_moves_up_between_two_pages_is_not_repeated(tools, fake_teams):
    for number in range(60):
        fake_teams.chat(f"c{number}", HAL, at=number)
    first = tools("list_chats", limit=50)
    fake_teams.chat("new", HAL, at=-5)
    second = tools("list_chats", cursor=first["cursor"])
    ids = [row["id"] for row in first["chats"] + second["chats"]]
    assert len(ids) == len(set(ids)) == 60


def test_words_filter_by_topic_or_member_and_say_when_older_chats_wait(tools, fake_teams, monkeypatch):
    fake_teams.chat("meeting", LUCIUS, topic="r\u00e9union")
    for number in range(120):
        fake_teams.chat(f"c{number}", LUCIUS, at=number + 1)
    old = fake_teams.chat("old", HAL, LUCIUS, at=500)
    assert [row["name"] for row in tools("list_chats", words="REUNION lucius")["chats"]] == ["r\u00e9union"]
    monkeypatch.setattr(teams_tools, "CHAT_PAGES", 2)
    got = tools("list_chats", words="hal")
    assert got["chats"] == [] and "not looked through" in got["incomplete"]
    got = tools("list_chats", cursor=got["cursor"])
    assert [row["id"] for row in got["chats"]] == [old] and got["more"] is False


# ── one chat ─────────────────────────────────────────────────────────────────


def test_a_chat_is_read_newest_first_with_what_is_left_out(tools, fake_teams):
    chat = fake_teams.chat("budget", HAL)
    fake_teams.say(chat, HAL, "<p>first</p>", 5)
    fake_teams.say(chat, CUSTOMER, "SECRET", 4)  # was removed from the chat
    fake_teams.say(chat, HAL, "yes", 3, attachments=[quote(CUSTOMER, "SECRET"), {"contentType": "forwardedMessageReference", "content": "SECRET"}])
    fake_teams.say(chat, HAL, "SECRET", 2, deletedDateTime=stamp(NOW))
    fake_teams.say(chat, HAL, "event", 1, messageType="systemEventMessage")
    got = tools("read_chat", chat=chat)
    assert "SECRET" not in json.dumps(got) and got["more"] is False
    assert texts(got) == [None, "yes", None, "first"] and got["messages"][0]["deleted"] is True
    assert got["messages"][1]["leftOut"] == ["a quote", "a forwarded message"]
    assert "from" not in got["messages"][2] and got["messages"][2]["time"]
    assert got["chat"] == {"id": chat, "kind": "group", "name": "budget"}


def test_someone_who_joins_meanwhile_gives_no_text(tools, fake_teams):
    chat = fake_teams.chat("budget", HAL)
    tools("read_chat", chat=chat)  # the members are known now
    fake_teams.chats[chat]["people"].append(CUSTOMER)
    fake_teams.say(chat, CUSTOMER, "SECRET")
    got = tools("read_chat", chat=chat)
    assert "SECRET" not in json.dumps(got) and len(got["messages"]) == 1


def read_on(tools, **args):
    """Every message of a chat, by cursor, and how many answers it took."""
    rows, answers = [], 0
    answer = tools("read_chat", **args)
    while True:
        rows += answer["messages"]
        answers += 1
        assert answers < 40
        if not answer["more"]:
            return rows, answers
        answer = tools("read_chat", cursor=answer["cursor"])


@pytest.mark.parametrize("limit", [1, 3, 50])
def test_a_chat_goes_on_without_a_gap_or_a_repeat(tools, fake_teams, limit):
    chat = fake_teams.chat("budget", HAL)
    # Some at the very same time, and some within one second.
    for number in range(12 if limit < 50 else 130):
        fake_teams.say(chat, HAL, f"m{number}", (number // 3) / 60 if number % 2 else (number // 3) / 60 + 0.004)
    wanted = {m["id"] for m in fake_teams.messages[chat]}
    rows, _ = read_on(tools, chat=chat, limit=limit)
    assert len(rows) == len(wanted) and {m["id"] for m in rows} == wanted
    times = [m["time"] for m in rows]
    assert times == sorted(times, reverse=True)


def test_reading_back_from_a_date(tools, fake_teams):
    chat = fake_teams.chat("budget", HAL)
    fake_teams.say(chat, HAL, "new", 0)
    fake_teams.say(chat, HAL, "old", 60 * 24 * 200)
    fake_teams.say(chat, HAL, "older", 60 * 24 * 201)
    assert texts(tools("read_chat", chat=chat, before="2026-06-01")) == ["old", "older"]
    assert "ISO 8601" in tools("read_chat", chat=chat, before="last week")["error"]
    assert "ISO 8601" in tools("read_chat", chat=chat, before="x' or '1")["error"]


def test_a_long_page_is_split_without_a_gap(tools, fake_teams):
    chat = fake_teams.chat("budget", HAL)
    for number in range(10):
        fake_teams.say(chat, HAL, f"{number}" * 11_000, number)
    first = tools("read_chat", chat=chat)
    assert len(first["messages"]) == 2 and first["more"] is True
    rows, answers = read_on(tools, chat=chat)
    assert [m["text"][0] for m in rows] == list("0123456789") and answers == 5


def test_many_events_do_not_hide_what_is_older(tools, fake_teams):
    chat = fake_teams.chat("budget", HAL)
    for number in range(260):
        fake_teams.say(chat, HAL, "x", number, messageType="systemEventMessage")
    fake_teams.say(chat, HAL, "old", 300)
    rows, answers = read_on(tools, chat=chat)
    assert [m["text"] for m in rows] == ["old"] and answers == 2


# ── the search ───────────────────────────────────────────────────────────────


def test_a_match_is_given_with_its_chat_and_only_from_allowed_chats(service, tools, fake_teams):
    good = fake_teams.chat("budget", HAL)
    wanted = fake_teams.say(good, HAL, "<b>the budget</b>", 5)
    fake_teams.hit(good, wanted)
    alone = tools("search_chats", query="budget")
    assert alone["results"] == [
        {"chat": {"id": good, "kind": "group", "name": "budget"}, "id": wanted, "time": stamp(NOW - timedelta(minutes=5)), "from": "Hal", "text": "the budget"}
    ]
    # The answer is the same with matches an agent can't have.
    for name, who, kind, id in (
        ("private", HAL, "group", ""), ("customer", CUSTOMER, "group", ""), ("guest", GUEST, "meeting", ""),
        ("added", ADDED, "group", ""), ("channel", HAL, "unknownFutureValue", "19:channel@thread.skype"),
    ):  # fmt: skip
        chat = fake_teams.chat(name, who, kind=kind, id=id)
        fake_teams.hit(chat, fake_teams.say(chat, HAL, "budget"))
    fake_teams.hit("19:x@thread.tacv2", "1")
    fake_teams.hit(good, "12345")  # gone
    fake_teams.hits.append({"Summary": "budget"})
    keep_private(service, chat_id("private"))
    assert tools("search_chats", query="budget") == alone
    assert "HIT_EXCERPT" not in json.dumps(alone)


def test_a_match_only_in_what_is_left_out_is_none(tools, fake_teams):
    chat = fake_teams.chat("budget", HAL)
    forwarded = {"contentType": "forwardedMessageReference", "content": "the salary"}
    for who, text, over in (
        (HAL, "look at this", {"attachments": [forwarded]}),
        (HAL, "yes", {"attachments": [quote(CUSTOMER, "the salary")]}),
        (CUSTOMER, "the salary", {}),
        (HAL, "the salary", {"deletedDateTime": stamp(NOW)}),
        (HAL, "the salary", {"messageType": "systemEventMessage"}),
        (HAL, "a" * 12_000 + " salary", {}),
    ):
        fake_teams.hit(chat, fake_teams.say(chat, who, text, 1, **over))
    assert tools("search_chats", query="salary")["results"] == []
    fake_teams.hit(chat, fake_teams.say(chat, HAL, "my salary", 1, attachments=[forwarded]))
    assert texts(tools("search_chats", query="salary OR wages"), "results") == [], "what can't be told is left out"
    [found] = tools("search_chats", query="salary")["results"]
    assert found["leftOut"] == ["a forwarded message"]


@pytest.mark.parametrize(
    ("said", "query", "given"),
    [
        ("please confirm", "confidential", False),
        ("the salaries", "salary", False),
        ("the red budget and a plan", '"red plan"', False),
        ("the red plan", '"Red Plan"', True),
        ("r\u00e9union at ten", "reunion ten", True),
    ],
)
def test_what_is_left_out_cannot_be_guessed_by_a_similar_word(tools, fake_teams, said, query, given):
    chat = fake_teams.chat("budget", HAL)
    forwarded = {"contentType": "forwardedMessageReference", "content": "confidential salary red plan"}
    fake_teams.hit(chat, fake_teams.say(chat, HAL, said, 1, attachments=[forwarded]))
    assert texts(tools("search_chats", query=query), "results") == ([said] if given else [])


def test_a_person_with_a_similar_name_is_another_person(tools, fake_teams):
    fake_teams.people[HAL]["name"], fake_teams.people[LUCIUS]["name"] = "Christine Smith", "Christian Smith"
    chat = fake_teams.chat("budget", HAL, LUCIUS)
    for who in (HAL, LUCIUS):
        fake_teams.hit(chat, fake_teams.say(chat, who, "plan"))
    for person in ("Christian Smith", "smith christian", "Christian"):
        assert [row["from"] for row in tools("search_chats", query="plan", person=person)["results"]] == ["Christian Smith"]


@pytest.mark.parametrize("query", ["x) OR (salary", '"x', "((x)", "", "   ", None, "x" * 2000])
def test_a_query_that_could_leave_the_filter_is_refused(tools, fake_teams, query):
    assert "error" in tools("search_chats", query=query) and fake_teams.requests == []


def test_an_or_in_a_query_stays_in_its_parentheses(service, tools, fake_teams):
    chat = fake_teams.chat("private", HAL)
    fake_teams.hit(chat, fake_teams.say(chat, HAL, "salary"))
    keep_private(service, chat)
    assert tools("search_chats", query="x OR salary", since="2026-01-01", before="2026-02-01")["results"] == []
    assert fake_teams.query == "(x OR salary) AND sent>=2026-01-01 AND sent<2026-02-02 AND NOT (isClientSoftDeleted:TRUE)"


def test_chat_person_and_dates_are_checked_here_too(tools, fake_teams):
    budget, other = fake_teams.chat("budget", HAL, LUCIUS), fake_teams.chat("other", HAL)
    for chat, who, minutes in ((budget, HAL, 0), (budget, LUCIUS, 10), (budget, ALFRED, 20), (other, HAL, 30), (budget, HAL, 1000)):
        fake_teams.hit(chat, fake_teams.say(chat, who, "plan", minutes))

    def found(**args):
        return [(r["chat"]["name"], r["from"]) for r in tools("search_chats", query="plan", **args)["results"]]

    assert len(found()) == 5
    assert found(chat=other) == [("other", "Hal")]
    assert found(person="lucius") == [("budget", "Lucius")] and 'from:"lucius"' in fake_teams.query
    assert found(before="2026-12-01T09:00:00Z", since="2026-12-01T08:45:00Z") == [("budget", "Lucius")]
    assert "after since" in tools("search_chats", query="x", since="2026-02-01", before="2026-01-01")["error"]
    tools("search_chats", query="x", person='hal" OR from:"lucius')
    assert fake_teams.query.count('"') == 2


def test_the_search_goes_on_without_a_gap_or_a_repeat(tools, fake_teams):
    wanted = []
    for number in range(70):
        outside = number % 2 == 0
        chat = fake_teams.chat("customer" if outside else "budget", CUSTOMER if outside else HAL)
        message = fake_teams.say(chat, HAL, "plan", number)
        fake_teams.hit(chat, message)
        wanted += [] if outside else [message]
    got, cursor = [], None
    while True:
        answer = tools("search_chats", query="plan", limit=9) if cursor is None else tools("search_chats", cursor=cursor)
        got += [row["id"] for row in answer["results"]]
        assert "incomplete" not in answer
        if not answer["more"]:
            break
        cursor = answer["cursor"]
    assert got == wanted
    assert not {"total", "count"} & set(answer)
    # Only whole pages, though the cursors stopped in the middle of one, all of one search.
    assert set(asked(fake_teams)) == {0, 25, 50}
    [search] = {body["cvid"] for body in fake_teams.bodies}
    assert search not in json.dumps(answer) and search not in cursor
    tools("search_chats", query="plan")
    assert fake_teams.bodies[-1]["cvid"] != search


def test_a_search_goes_on_after_microsoft_dropped_its_results(tools, fake_teams, cut, caplog):
    caplog.set_level(logging.DEBUG)
    first = tools("search_chats", query="plan", limit=25)
    fake_teams.kept.clear()
    # Meanwhile a new match moved the others on by one.
    chat = chat_id("budget")
    fake_teams.hits.insert(0, {"ClientThreadId": chat, "ClientConversationId": f"{chat};messageid={fake_teams.say(chat, HAL, 'plan', -1)}"})
    before = len(fake_teams.bodies)
    second = tools("search_chats", cursor=first["cursor"])
    assert asked(fake_teams)[before:] == [25, 0, 25]
    assert not {row["id"] for row in first["results"]} & {row["id"] for row in second["results"]}
    assert len(second["results"]) == 5 and "may be missing" in second["incomplete"] and second["more"] is False
    [search] = {body["cvid"] for body in fake_teams.bodies}
    assert search not in caplog.text and search not in json.dumps([first, second])


def test_a_page_that_is_refused_again_keeps_what_was_found(tools, fake_teams, cut):
    del fake_teams.hits[8:25]
    fake_teams.hits[8:8] = [{}] * 17  # they name no message
    cut[:] = [None, httpx.Response(400), None, httpx.Response(400)]
    got = tools("search_chats", query="plan")
    assert len(got["results"]) == 8 and "HTTP 400" in got["incomplete"] and asked(fake_teams) == [0, 25, 0, 25]
    got = tools("search_chats", cursor=got["cursor"])
    assert len(got["results"]) == 5 and got["more"] is False


@pytest.fixture
def cut(service, fake_teams):
    """Makes Microsoft's answers to a search hold only some of their rows, or fail: one
    entry for each request, in turn; None is the whole answer, and so is every later one."""
    chat = fake_teams.chat("budget", HAL)
    for number in range(30):
        fake_teams.hit(chat, fake_teams.say(chat, HAL, "plan", number))
    answers = []

    def handle(request):
        answer, now = fake_teams._handle(request), answers.pop(0) if answers else None
        if now is None or isinstance(now, httpx.Response):
            return now or answer
        rows, more = now
        data = answer.json()
        [results] = data["EntitySets"][0]["ResultSets"]
        results.update(Results=results["Results"][:rows], MoreResultsAvailable=more)
        return httpx.Response(200, json=data)

    service.teams_search._http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    return answers


def asked(fake_teams):
    return [body["entityRequests"][0]["from"] for body in fake_teams.bodies]


def test_a_short_page_is_asked_for_once_more(tools, fake_teams, cut):
    cut[:] = [(3, True)]
    got = tools("search_chats", query="plan", limit=25)
    assert len(got["results"]) == 25 and "incomplete" not in got
    assert asked(fake_teams)[:2] == [0, 0]


def test_a_page_that_stays_short_is_said(tools, fake_teams, cut):
    cut[:] = [(3, True), (3, True)]
    got = tools("search_chats", query="plan")
    assert len(got["results"]) == 3 + 5 and got["more"] is False
    assert "left out" in got["incomplete"] and "cursor" not in got["incomplete"]
    assert asked(fake_teams) == [0, 0, 25], "it goes on at the next whole page"


def test_a_page_that_stays_empty_is_not_taken_as_the_end(tools, fake_teams, cut):
    cut[:] = [(0, True), (0, True)]
    got = tools("search_chats", query="plan")
    assert got["results"] == [] and got["more"] is True and "stopped before" in got["incomplete"]
    got = tools("search_chats", cursor=got["cursor"])
    assert len(got["results"]) == 10 and "incomplete" not in got
    cut[:] = [None, (0, False), (0, False)]
    got = tools("search_chats", cursor=got["cursor"])
    assert len(got["results"]) == 10
    got = tools("search_chats", cursor=got["cursor"])
    assert "stopped before" in got["incomplete"] and got["more"] is True
    got = tools("search_chats", cursor=got["cursor"])
    assert len(got["results"]) == 10 and got["more"] is False and "incomplete" not in got


@pytest.mark.parametrize("refusal", [httpx.Response(429, headers={"retry-after": "40"}), httpx.Response(500)])
@pytest.mark.parametrize("first", [[(0, False)], []])
def test_a_page_that_fails_keeps_what_was_found(tools, fake_teams, cut, refusal, first, teams_clock):
    del fake_teams.hits[8:25]
    fake_teams.hits[8:8] = [{}] * 17  # they name no message
    cut[:] = [None, *first, refusal]
    got = tools("search_chats", query="plan")
    assert len(got["results"]) == 8 and got["more"] is True
    assert "stopped before" in got["incomplete"] and ("40" if refusal.status_code == 429 else "HTTP 500") in got["incomplete"]
    teams_clock.now += 40
    got = tools("search_chats", cursor=got["cursor"])
    assert len(got["results"]) == 5 and "incomplete" not in got
    # With nothing found, it is an error as before.
    cut[:] = [refusal]
    assert set(tools("search_chats", query="plan")) == {"error"}


def test_an_incomplete_search_says_so_and_how_far_it_got(tools, fake_teams, monkeypatch):
    chat, hidden = fake_teams.chat("budget", HAL), fake_teams.chat("customer", CUSTOMER)
    fake_teams.hit(chat, fake_teams.say(chat, HAL, "plan", 5))
    for number in range(80):
        fake_teams.hit(hidden, fake_teams.say(hidden, HAL, "plan", 60 + number))
    fake_teams.hit(chat, fake_teams.say(chat, HAL, "plan", 500))
    monkeypatch.setattr(teams_tools, "SEARCH_PAGES", 2)
    got = tools("search_chats", query="plan")
    assert "stopped before" in got["incomplete"] and stamp(NOW - timedelta(minutes=5)) in got["incomplete"] and got["more"] is True
    got = tools("search_chats", cursor=got["cursor"])
    assert len(got["results"]) == 1 and "incomplete" not in got and got["more"] is False
    # Out of time.
    monkeypatch.setattr(teams_tools, "SEARCH_SECONDS", 0)
    assert "stopped before" in tools("search_chats", query="plan")["incomplete"]


def test_a_search_that_runs_out_of_time_in_a_page_gives_what_it_found(service, tools, fake_teams, monkeypatch):
    first, second = fake_teams.chat("budget", HAL), fake_teams.chat("slow", HAL)
    for number in range(30):
        chat = first if number < 25 else second
        fake_teams.hit(chat, fake_teams.say(chat, HAL, "plan", number))

    async def slow(request):
        if chat_id("slow") in unquote(str(request.url)):
            await asyncio.sleep(30)
        return fake_teams._handle(request)

    service.teams_client._http = httpx.AsyncClient(transport=httpx.MockTransport(slow))
    monkeypatch.setattr(teams_tools, "TEAMS_TOOL_SECONDS", 2)
    monkeypatch.setattr(teams_tools, "ANSWER_SECONDS", 1)
    got = tools("search_chats", query="plan", limit=25)
    assert "error" not in got and len(got["results"]) == 25
    got = tools("search_chats", cursor=got["cursor"]) if "incomplete" not in got else got
    assert "stopped before" in got["incomplete"] and got["more"] is True and got["cursor"]


def test_waiting_for_a_turn_counts_as_time_of_a_search(service, tools, fake_teams, monkeypatch):
    chat = fake_teams.chat("budget", HAL)
    fake_teams.hit(chat, fake_teams.say(chat, HAL, "plan"))
    monkeypatch.setattr(teams_tools, "TEAMS_TOOL_SECONDS", 3)
    monkeypatch.setattr(teams_tools, "ANSWER_SECONDS", 1)

    async def slow(request):
        await asyncio.sleep(0.8)
        return fake_teams._handle(request)

    service.teams_client._http = httpx.AsyncClient(transport=httpx.MockTransport(slow))
    with ThreadPoolExecutor(3) as pool:
        answers = list(pool.map(lambda _: tools("search_chats", query="plan"), range(3)))
    assert not [a for a in answers if "error" in a], "the one that waited says that it is incomplete"


def test_after_a_wait_nothing_more_is_asked(service, tools, fake_teams):
    for number in range(20):
        chat = fake_teams.chat(f"chat{number}", HAL)
        fake_teams.hit(chat, fake_teams.say(chat, HAL, "plan"))
    asked = []

    async def slow(request):
        asked.append(request)
        await asyncio.sleep(0.02)
        return httpx.Response(429, headers={"retry-after": "30"})

    service.teams_client._http = httpx.AsyncClient(transport=httpx.MockTransport(slow))
    assert "30 seconds" in tools("search_chats", query="plan")["error"]
    before = len(asked)
    time.sleep(0.3)
    assert len(asked) == before <= 8


def test_the_answer_says_which_period_and_how_to_look_at_an_older_one(tools, fake_teams):
    got = tools("search_chats", query="plan", since="2020-01-01", before="2020-02-01")
    assert got["results"] == [] and got["period"] == {"from": "2020-01-01T00:00:00.000Z", "to": "2020-02-01T00:00:00.000Z"}
    assert "teams_read_chat" in got["reach"] and "may not hold every old message" in got["reach"]


# ── asking for no more than is needed ────────────────────────────────────────


def fetched(fake_teams):
    return [url.rpartition("/")[2] for url in fake_teams.asked("/messages/")]


def test_a_search_fetches_one_match_more_than_it_gives(tools, fake_teams):
    chat = fake_teams.chat("budget", HAL)
    wanted = [fake_teams.say(chat, HAL, "plan", number) for number in range(40)]
    for message in wanted:
        fake_teams.hit(chat, message)
    first = tools("search_chats", query="plan")
    assert [row["id"] for row in first["results"]] == wanted[:10] and first["more"] is True and "incomplete" not in first
    assert sorted(fetched(fake_teams)) == sorted(wanted[:11])
    second = tools("search_chats", cursor=first["cursor"])
    assert [row["id"] for row in second["results"]] == wanted[10:20]
    assert len(fetched(fake_teams)) == 22


def test_more_never_tells_of_a_match_an_agent_can_not_have(tools, fake_teams):
    chat = fake_teams.chat("budget", HAL)
    fake_teams.hit(chat, fake_teams.say(chat, HAL, "plan"))
    alone = tools("search_chats", query="plan", limit=1)
    assert alone["more"] is False
    hidden = fake_teams.chat("customer", CUSTOMER)
    for number in range(30):
        fake_teams.hit(hidden, fake_teams.say(hidden, HAL, "plan", number))
    assert tools("search_chats", query="plan", limit=1) == alone


@pytest.fixture
def paused_at(service, fake_teams):
    """Makes Graph ask for a pause at the nth message it is asked for."""
    state = {"at": 0, "asked": 0}

    def handle(request):
        if "/messages/" in str(request.url):
            state["asked"] += 1
            if state["asked"] == state["at"]:
                return httpx.Response(429, headers={"retry-after": "30"})
        return fake_teams._handle(request)

    service.teams_client._http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    return state


def test_a_pause_keeps_the_matches_so_far(tools, fake_teams, paused_at, teams_clock):
    chat = fake_teams.chat("budget", HAL)
    wanted = [fake_teams.say(chat, HAL, "plan", number) for number in range(12)]
    for message in wanted:
        fake_teams.hit(chat, message)
    paused_at["at"] = 9
    first = tools("search_chats", query="plan", limit=25)
    assert [row["id"] for row in first["results"]] == wanted[:8] and first["more"] is True
    assert "stopped before" in first["incomplete"] and "try again in 30 seconds" in first["incomplete"]
    # Too early: nothing is sent, not even the search.
    teams_clock.now += 10
    before = len(fake_teams.requests)
    for early in (tools("search_chats", cursor=first["cursor"]), tools("search_chats", query="plan"), tools("read_chat", chat=chat), tools("list_chats")):
        assert set(early) == {"error"} and "try again in 20 seconds" in early["error"]
    assert len(fake_teams.requests) == before
    teams_clock.now += 20
    second = tools("search_chats", cursor=first["cursor"])
    assert [row["id"] for row in second["results"]] == wanted[8:] and second["more"] is False and "incomplete" not in second


def test_a_pause_before_any_match_is_an_error(tools, fake_teams, paused_at):
    chat = fake_teams.chat("budget", HAL)
    fake_teams.hit(chat, fake_teams.say(chat, HAL, "plan"))
    paused_at["at"] = 1
    assert "try again in 30 seconds" in tools("search_chats", query="plan")["error"]


def test_a_search_that_runs_out_of_time_at_its_pace_gives_what_it_found(service, tools, fake_teams, monkeypatch):
    """With the clock and the waits of the real service."""
    monkeypatch.setattr(service.teams_pace, "_clock", time.monotonic)
    monkeypatch.setattr(service.teams_pace, "_sleep", asyncio.sleep)
    monkeypatch.setattr(teams_tools, "TEAMS_TOOL_SECONDS", 6)
    monkeypatch.setattr(teams_tools, "ANSWER_SECONDS", 1)
    wanted = []
    for number in range(16):
        chat = fake_teams.chat(f"chat{number}" if number < 4 else "budget", HAL)
        wanted.append(fake_teams.say(chat, HAL, "plan", number))
        fake_teams.hit(chat, wanted[-1])
    first = tools("search_chats", query="plan", limit=25)
    given = [row["id"] for row in first["results"]]
    assert given == wanted[: len(given)] and 4 <= len(given) < 16
    assert "stopped before" in first["incomplete"] and first["more"] is True and first["cursor"]


def test_the_tools_say_how_to_ask_for_less(client):
    listed = client.post(
        "http://lollo-outlook:8000/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        headers={"accept": "application/json, text/event-stream", "mcp-protocol-version": "2025-06-18"},
    ).json()["result"]["tools"]  # fmt: skip
    said = {tool["name"]: tool["description"] for tool in listed}
    assert all("wait that long" in said[name] for name in TOOLS)
    assert "one search at a time" in said["teams_search_chats"] and "Narrow it" in said["teams_search_chats"]


# ── when Microsoft made a search's results again ─────────────────────────────


def ids(answer):
    return [row["id"] for row in answer["results"]]


@pytest.mark.parametrize("failed_first", [False, True])
def test_a_search_that_became_shorter_than_its_cursor_ends(tools, fake_teams, cut, teams_clock, failed_first):
    del fake_teams.hits[26:]
    first = tools("search_chats", query="plan", limit=25)
    assert first["more"] is True
    fake_teams.kept.clear()
    del fake_teams.hits[3]
    if failed_first:  # the results are made again, and then the page is refused
        cut[:] = [None, None, httpx.Response(429, headers={"retry-after": "30"})]
        assert set(tools("search_chats", cursor=first["cursor"])) == {"error"}
        teams_clock.now += 30
    last = tools("search_chats", cursor=first["cursor"])
    assert last["results"] == [] and last["more"] is False and "cursor" not in last
    assert "may be missing" in last["incomplete"] and "stopped before" not in last["incomplete"]


def test_a_page_that_became_shorter_than_its_cursor_is_passed_over(tools, fake_teams, cut):
    chat = chat_id("budget")
    for number in range(30, 60):
        fake_teams.hit(chat, fake_teams.say(chat, HAL, "plan", number))
    answer = tools("search_chats", query="plan")
    for _ in range(2):
        answer = tools("search_chats", cursor=answer["cursor"])
    fake_teams.kept.clear()
    before = len(fake_teams.bodies)
    cut[:] = [None, None, (3, True), (3, True)]
    last = tools("search_chats", cursor=answer["cursor"])  # at row 30
    assert asked(fake_teams)[before:] == [25, 0, 25, 25, 50]
    assert len(last["results"]) == 10 and last["more"] is False
    assert "left out" in last["incomplete"] and "may be missing" in last["incomplete"]


@pytest.mark.parametrize("where", ["search", "messages"])
def test_that_matches_may_be_missing_is_said_also_after_an_error(tools, fake_teams, cut, teams_clock, where):
    chat = chat_id("budget")
    for number in range(30, 60):
        fake_teams.hit(chat, fake_teams.say(chat, HAL, "plan", number))
    first = tools("search_chats", query="plan", limit=25)
    assert "incomplete" not in first
    fake_teams.kept.clear()
    slow = httpx.Response(429, headers={"retry-after": "30"})
    if where == "search":
        cut[:] = [None, None, slow]
    else:
        fake_teams.status = [("/messages/", slow)]
    assert set(tools("search_chats", cursor=first["cursor"])) == {"error"}
    fake_teams.status = []
    teams_clock.now += 30
    before = len(fake_teams.bodies)
    second = tools("search_chats", cursor=first["cursor"])
    assert asked(fake_teams)[before:] == [25, 50], "the results were there again"
    assert len(second["results"]) == 25 and "may be missing" in second["incomplete"]
    # Nor is it forgotten by the pages that follow, or told of another search.
    assert "may be missing" in tools("search_chats", cursor=second["cursor"])["incomplete"]
    assert "incomplete" not in tools("search_chats", query="plan")


# ── a list that can't be finished ────────────────────────────────────────────


@pytest.fixture
def older(service, fake_teams):
    """Sixty chats, and what to do when Graph is asked for the second page of them."""
    for number in range(60):
        fake_teams.chat(f"c{number}", HAL, at=number)
    state = {"answer": None, "wait": 0}

    async def handle(request):
        if "skiptoken" in unquote(str(request.url)):
            await asyncio.sleep(state["wait"])
            if state["answer"]:
                return state["answer"]
        return fake_teams._handle(request)

    service.teams_client._http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    return state


@pytest.mark.parametrize("trouble", ["time", "pause"])
def test_a_list_that_stops_keeps_what_it_found(tools, fake_teams, older, teams_clock, monkeypatch, trouble):
    if trouble == "time":
        older["wait"] = 30
        monkeypatch.setattr(teams_tools, "TEAMS_TOOL_SECONDS", 2)
        monkeypatch.setattr(teams_tools, "ANSWER_SECONDS", 1)
    else:
        older["answer"] = httpx.Response(429, headers={"retry-after": "30"})
    first = tools("list_chats", limit=50)
    assert len(first["chats"]) == 50 and first["more"] is True and "Go on with the cursor" in first["incomplete"]
    assert ("try again in 30 seconds" in first["incomplete"]) == (trouble == "pause")
    older.update(answer=None, wait=0)
    teams_clock.now += 30
    second = tools("list_chats", cursor=first["cursor"])
    got = [row["id"] for row in first["chats"] + second["chats"]]
    assert got == [chat_id(f"c{number}") for number in range(60)] and second["more"] is False and "incomplete" not in second


def test_a_list_that_found_nothing_in_time_can_go_on(tools, fake_teams, older, monkeypatch):
    older["wait"] = 30
    monkeypatch.setattr(teams_tools, "TEAMS_TOOL_SECONDS", 2)
    monkeypatch.setattr(teams_tools, "ANSWER_SECONDS", 1)
    first = tools("list_chats", words="c55")
    assert first["chats"] == [] and first["more"] is True and first["incomplete"]
    older["wait"] = 0
    assert [row["id"] for row in tools("list_chats", cursor=first["cursor"])["chats"]] == [chat_id("c55")]


def test_a_list_that_is_told_to_wait_at_once_is_an_error(tools, fake_teams):
    fake_teams.status = [("me/chats", httpx.Response(429, headers={"retry-after": "30"}))]
    assert set(tools("list_chats")) == {"error"}
