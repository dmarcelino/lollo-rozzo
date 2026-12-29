"""The tool that writes to the person in Teams, through the real app (openspec
teams-self-messages, spec teams-self-messages)."""

import asyncio
import logging
import time

import httpx
import pytest
from starlette.testclient import TestClient

from lollo_outlook import teams_write_tools
from lollo_outlook.app import create_app
from lollo_outlook.teams_rules import REFUSED

from .conftest import ORIGIN, PEER, call_raw, call_tool, connect
from .teams import HAL, OWN_MESSAGES, OWN_UNREAD, chat_id, graph_token, turn_on
from .test_teams_client import renewing

TOOL = "teams_message_user"
SENT = {"ok": True, "message": "Sent to the user's own chat in Teams."}


@pytest.fixture
def client(service, authenticator):
    with TestClient(create_app(service, authenticator, ORIGIN), base_url=ORIGIN, client=PEER) as client:
        yield client


@pytest.fixture
def send(client, service, fake_teams):
    turn_on(service, fake_teams, level="self-messages")
    return lambda text="Hi", agent="Lucius": call_tool(client, TOOL, {"agent": agent, "text": text})


# -- sending and the level ------------------------------------------------------------


def test_an_alert_reaches_the_person_and_shows_as_unread(send, fake_teams):
    assert send("Remember to buy the **milk**") == SENT, "nothing of the chat, not even an id"
    whole = "<p><em>from Lucius:</em><br>Remember to buy the <strong>milk</strong></p>"
    assert [m["body"]["content"] for m in fake_teams.own] == [whole] == fake_teams.unread
    # A second one before the person read the first.
    assert send("And bread") == SENT
    assert len(fake_teams.own) == 2 and "And bread" in fake_teams.unread[-1]


def test_below_the_level_nothing_is_sent(client, service, fake_teams):
    given = {"agent": "Lucius", "text": "Hi"}
    connect(service)
    assert "Teams is off" in call_tool(client, TOOL, given)["error"]
    turn_on(service, fake_teams)
    error = call_tool(client, TOOL, given)["error"]
    assert "set to readonly" in error and "needs Teams at self-messages" in error and "Outlook page" in error and "Nothing was sent" in error
    turn_on(service, fake_teams, allow=False)
    assert "needs Teams at self-messages" in call_tool(client, TOOL, given)["error"]
    turn_on(service, fake_teams, level="self-messages")
    assert call_tool(client, TOOL, given) == SENT
    # Back to reading: the next one is refused, and reading goes on.
    service.set_teams_level("readonly")
    assert "error" in call_tool(client, TOOL, given) and "error" not in call_tool(client, "teams_list_chats", {})
    service.store.disconnect()
    assert "error" in call_tool(client, TOOL, given)
    assert len(fake_teams.own) == 1


def test_the_level_is_lowered_while_the_call_waits_for_a_token(service, send, fake_teams):
    async def renew(connection, used):
        service.set_teams_level("readonly")
        service.teams.take(connection, [fake_teams.token])

    service.teams_client.use_renewer(renew)
    service.teams.refused(service.teams.token)
    assert "needs Teams at self-messages" in send()["error"] and fake_teams.requests == []


def test_a_token_that_only_reads_sends_nothing_and_renews_nothing(service, client, send, fake_teams):
    fake_teams.token = graph_token(scp="Chat.Read")
    service.graph.clear()  # one that can send isn't given up for it
    turn_on(service, fake_teams, level="self-messages")
    renewals = renewing(service, fake_teams)
    fake_teams.chat("budget", HAL)
    assert "gives no access to write in Teams" in send()["error"] and fake_teams.requests == [] == renewals
    assert len(call_tool(client, "teams_list_chats", {})["chats"]) == 1
    # Nor one that a renewal brought.
    service.teams._session.take(service.store.connection, [graph_token()])
    service.graph.clear()
    service.teams.use(True)
    assert "gives no access to write in Teams" in send()["error"] and len(renewals) == 1 and fake_teams.wrote == []


# -- to nobody else ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "extra", [{"to": "hal@example.com"}, {"chat": chat_id("budget")}, {"chat_id": "48:notes"}, {"recipient": None}, {"importance": "urgent"}]
)
def test_an_argument_it_does_not_know_is_refused(client, send, fake_teams, extra):
    result = call_raw(client, TOOL, {"agent": "Lucius", "text": "Hi", **extra})
    assert result["isError"] and "writes only to the user" in result["content"][0]["text"] and "nothing was sent" in result["content"][0]["text"]
    assert fake_teams.requests == []


def test_whatever_is_given_goes_to_the_persons_own_chat(send, fake_teams):
    for given in ("hal@example.com", chat_id("budget"), "/chats/19:x@thread.v2/messages", "../../me/sendMail", "https://example.com", '<at id="0">Hal</at>'):
        assert send(given, given) == SENT
    assert {url for url, _ in fake_teams.wrote} == {OWN_MESSAGES, OWN_UNREAD} and len(fake_teams.own) == 6


def test_what_it_can_not_send_is_refused(client, send, fake_teams):
    for name in ("", "  ", "\u200b\n"):
        assert "your own name" in send(agent=name)["error"]
    assert "text is empty" in send(" \u200b")["error"]
    assert "at most 8,000" in send("x" * 8001)["error"] and "24 KB" in send("&" * 8000)["error"]
    for missing in ({"agent": "Lucius"}, {"text": "Hi"}, {"agent": None, "text": "Hi"}, {"agent": "Lucius", "text": ["Hi"]}):
        assert call_raw(client, TOOL, missing)["isError"]
    assert fake_teams.requests == []


def test_the_persons_own_chat_stays_closed_to_reading(client, send, fake_teams):
    assert send("KNOWNTEXT") == SENT
    fake_teams.chats["48:notes"] = {**fake_teams.chats[fake_teams.chat("budget", HAL)], "topic": "notes", "people": []}
    fake_teams.messages["48:notes"] = []
    fake_teams.hit("48:notes", fake_teams.say("48:notes", HAL, "KNOWNTEXT"))
    assert call_tool(client, "teams_read_chat", {"chat": "48:notes"}) == {"error": REFUSED}
    assert call_tool(client, "teams_read_chat", {"chat": chat_id("nothere")}) == {"error": REFUSED}
    assert [c["name"] for c in call_tool(client, "teams_list_chats", {})["chats"]] == ["budget"]
    assert call_tool(client, "teams_search_chats", {"query": "KNOWNTEXT"})["results"] == []
    assert not [r for r in fake_teams.requests if r.method == "GET" and "48:notes" in str(r.url)]


def test_what_the_tool_says_of_itself(client):
    listed = client.post(
        "http://lollo-outlook:8000/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        headers={"accept": "application/json, text/event-stream", "mcp-protocol-version": "2025-06-18"},
    ).json()["result"]["tools"]  # fmt: skip
    [tool] = [t for t in listed if t["name"] == TOOL]
    assert set(tool["inputSchema"]["properties"]) == {"agent", "text"} == set(tool["inputSchema"]["required"])
    assert tool["inputSchema"]["additionalProperties"] is False
    assert tool["annotations"]["readOnlyHint"] is False and tool["annotations"]["destructiveHint"] is False
    for said in (
        "reaches only the user", "which nothing checks", "bold, italic, strikethrough", "alert", "draft the user can copy",
        "don't send it again", "not known", "at self-messages",
    ):  # fmt: skip
        assert said in tool["description"], said


# -- what is known of it ------------------------------------------------------------------


def test_the_mark_fails(send, fake_teams):
    for given in (httpx.Response(403), httpx.Response(500), httpx.ReadTimeout("x")):
        fake_teams.write_status = [None, given]
        answer = send()
        assert answer["ok"] is True and "was sent" in answer["message"]
        assert "may not show as unread" in answer["message"] and "Don't send it again" in answer["message"]
    assert len(fake_teams.own) == 3


@pytest.mark.parametrize("given", [httpx.ReadTimeout("x"), httpx.Response(500), httpx.Response(503, headers={"retry-after": "5"})])
def test_no_answer_is_not_known_and_not_repeated(send, fake_teams, given):
    fake_teams.write_status = [given]
    error = send()["error"]
    assert "not known whether the message was sent" in error and "Don't send it again" in error and "user can look" in error
    assert len(fake_teams.wrote) == 1


def test_an_expired_token_is_renewed(service, send, fake_teams):
    renewals = renewing(service, fake_teams)
    fake_teams.write_status = [httpx.Response(401)]
    assert send() == SENT and len(renewals) == 1 and len(fake_teams.own) == 1


def test_a_renewal_that_fails_says_that_nothing_was_sent(service, send, fake_teams):
    service.teams_client.use_renewer(None)
    fake_teams.write_status = [httpx.Response(401)]
    error = send()["error"]
    assert "can't be reached" in error and "Nothing was sent" in error


def test_too_many_messages(send, fake_teams):
    fake_teams.write_status = [httpx.Response(429, headers={"retry-after": "30"})]
    error = send()["error"]
    assert "try again in 30 seconds" in error and "Nothing was sent" in error and len(fake_teams.wrote) == 1


def test_a_chat_that_may_not_exist_yet(send, fake_teams):
    fake_teams.write_status = [httpx.Response(404)]
    assert "write one message to themselves" in send()["error"]


@pytest.mark.parametrize(
    ("slow", "said", "key"),
    [("renewal", "Nothing was sent", "error"), (OWN_MESSAGES, "not known whether", "error"), (OWN_UNREAD, "may not show as unread", "message")],
)
def test_a_call_that_runs_out_of_time(service, send, fake_teams, monkeypatch, slow, said, key):
    """Before the first request, during it, and once the message was sent."""
    monkeypatch.setattr(teams_write_tools, "TEAMS_TOOL_SECONDS", 0.3)

    async def renew(connection, used):
        await asyncio.sleep(5)

    if slow == "renewal":
        service.teams_client.use_renewer(renew)
        service.teams.refused(service.teams.token)

    async def handle(request):
        if str(request.url) == slow:
            await asyncio.sleep(5)
        return fake_teams._handle(request)

    service.teams_writer._http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    started = time.monotonic()
    assert said in send()[key] and time.monotonic() - started < 3
    assert len(fake_teams.own) == (slow == OWN_UNREAD)


def test_it_waits_for_its_turn_with_the_other_calls(service, client, send, fake_teams, monkeypatch):
    monkeypatch.setattr(teams_write_tools, "TEAMS_TOOL_SECONDS", 0.3)
    service.graph_turn = asyncio.Semaphore(0)
    assert "Nothing was sent" in send()["error"] and fake_teams.requests == []


# -- logs --------------------------------------------------------------------------------


def test_nothing_of_a_message_is_logged(service, client, send, fake_teams, caplog):
    caplog.set_level(logging.DEBUG)
    renewing(service, fake_teams)
    for given in (
        [], [httpx.Response(401)], [httpx.Response(403, json={"error": "KNOWN"})], [httpx.Response(500, text="KNOWN")],
        [httpx.ReadTimeout("KNOWN")], [None, httpx.Response(403, text="KNOWN")], [None, httpx.ReadTimeout("KNOWN")],
        [httpx.Response(201, json={"id": "KNOWNID", "createdDateTime": "KNOWN"})],
    ):  # fmt: skip
        fake_teams.write_status = list(given)
        send("KNOWNTEXT **words**", "KNOWNNAME")
    send("KNOWNTEXT" * 1000, "KNOWNNAME")
    send("KNOWNTEXT", "")
    call_raw(client, TOOL, {"agent": "KNOWNNAME", "text": "KNOWNTEXT", "KNOWNKEY": "KNOWN"})
    call_raw(client, TOOL, {"agent": ["KNOWNNAME"], "text": "KNOWNTEXT"})
    service.set_teams_level("readonly")
    send("KNOWNTEXT", "KNOWNNAME")
    ids = [message["id"] for message in fake_teams.own]
    assert len(ids) == 4
    # The HTTP library's own lines hold addresses: logs.setup() keeps them off.
    said = "\n".join(r.getMessage() + str(r.exc_info or "") for r in caplog.records if not r.name.startswith(("httpx", "httpcore")))
    assert "a message was sent to the person" in said
    assert not [word for word in ("KNOWN", "Lucius", "48:notes", fake_teams.token, *ids) if word in said]
