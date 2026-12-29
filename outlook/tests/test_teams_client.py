"""Microsoft Graph for Teams chats, and Microsoft's search: what is sent, to where, and
what an answer means (openspec teams-read-only, D3, D7, D8)."""

import asyncio
import inspect
import logging
import time

import httpx
import pytest

from lollo_outlook import teams_client, teams_search
from lollo_outlook.signin import Signin
from lollo_outlook.teams_client import MAX_BYTES, NotThere, TooLarge
from lollo_outlook.teams_pace import SlowDown, TeamsError
from lollo_outlook.teams_search import Search
from lollo_outlook.tokens import LostAccess, SignInAgain

from .conftest import RENEWED, session
from .teams import ALFRED, GRAPH, HAL, SEARCH, TID, chat_id, graph_token, sign_in, turn_on

pytestmark = pytest.mark.anyio


@pytest.fixture
def client(service, fake_teams):
    turn_on(service, fake_teams)
    fake_teams.chat("budget", HAL)
    return service.teams_client


def renewing(service, fake_teams, token=None):
    """A stand-in for a renewal in the sign-in browser: it brings the token Graph takes."""
    calls = []

    async def renew(connection, used):
        calls.append(used)
        assert service.teams.take(connection, [token or fake_teams.token]) == ""

    service.teams_client.use_renewer(renew)
    return calls


async def test_only_get_goes_to_graph_with_teams_token_alone(client, fake_teams):
    await client.chats()
    await client.chat(chat_id("budget"))
    await client.members(chat_id("budget"))
    await client.messages(chat_id("budget"), "2026-01-01T00:00:00Z")
    await client.sign_in_names([HAL])
    assert {(r.method, r.url.host) for r in fake_teams.requests} == {("GET", GRAPH)}
    for request in fake_teams.requests:
        assert request.headers["authorization"] == f"Bearer {fake_teams.token}" and "cookie" not in request.headers
    # One place builds a request, and it can't be told another method.
    source = inspect.getsource(teams_client)
    assert source.count("httpx.Request(") == 1 and source.count("self._http.send(") == 1
    assert '"GET", url' in source and not any(word in source for word in ('"POST"', '"PATCH"', '"PUT"', '"DELETE"'))


async def test_the_search_is_the_one_post_to_one_address(service, client, fake_teams):
    await service.teams_search.find("(x)", "x", 0, Search("s"))
    [request] = fake_teams.requests
    assert request.method == "POST" and str(request.url) == SEARCH
    assert request.headers["authorization"] == f"Bearer {service.store.session.token}" and "cookie" not in request.headers
    source = inspect.getsource(teams_search)
    assert source.count("httpx.Request(") == 1 and source.count("self._http.send(") == 1 and source.count("https://") == 1


def test_no_client_uses_a_proxy_or_follows_a_redirect(settings):
    from lollo_outlook.service import Service

    service = Service(settings)
    for http in (service.teams_client._http, service.teams_search._http):
        assert http.trust_env is False and http.follow_redirects is False


async def test_the_directory_is_asked_only_for_sign_in_names_of_ids(client, fake_teams):
    assert await client.sign_in_names([HAL]) == {HAL: "hal@example.com"}
    [url] = fake_teams.asked("/users?")
    assert url.endswith(f"$filter=id in ('{HAL}')&$select=id,userPrincipalName")
    for bad in ["hal@example.com", "x') or (id ne '", HAL + "'"]:
        with pytest.raises(AssertionError):
            await client.sign_in_names([bad])
    assert len(fake_teams.asked("/users?")) == 1


@pytest.mark.parametrize("bad", ["19:x@thread.v2/../../me/messages", "me", "48:notes", "19:x@thread.v2;messageid=1", ""])
async def test_an_id_that_is_no_chats_sends_nothing(client, fake_teams, bad):
    for ask in (client.chat(bad), client.members(bad), client.messages(bad), client.message(bad, "1")):
        with pytest.raises(NotThere):
            await ask
    with pytest.raises(NotThere):
        await client.message(chat_id("budget"), "1/../2")
    assert fake_teams.requests == []


async def test_a_redirect_is_not_followed(client, fake_teams):
    fake_teams.status = [("me/chats", httpx.Response(302, headers={"location": "https://example.net/"}))]
    with pytest.raises(TeamsError, match="elsewhere"):
        await client.chats()
    assert len(fake_teams.requests) == 1


async def test_pages_go_on_at_the_address_built_here(client, fake_teams):
    for number in range(60):
        fake_teams.chat(f"c{number}", HAL, at=number + 1)
    rows, following = await client.chats()
    # Graph names the list in its own way (/users/{id}/chats); the request doesn't.
    more, end = await client.chats(following)
    assert len(rows) == 50 and len(more) == 11 and end == ""
    assert all("/v1.0/me/chats?" in url for url in fake_teams.asked())


@pytest.mark.parametrize(
    "link",
    [
        "https://example.net/v1.0/me/chats?$skiptoken=1",
        "http://graph.microsoft.com/v1.0/me/chats?$skiptoken=1",
        "https://graph.microsoft.com:8443/v1.0/me/chats?$skiptoken=1",
        "https://x@graph.microsoft.com/v1.0/me/chats?$skiptoken=1",
        "https://graph.microsoft.com/v1.0/me/messages?$skiptoken=1",
        f"https://graph.microsoft.com/v1.0/users/{HAL}/chats?$skiptoken=1",
        "https://graph.microsoft.com/v1.0/me/chats/../messages?$skiptoken=1",
        "https://graph.microsoft.com/v1.0/me/chats",
        "https://[",
    ],
)
async def test_a_next_page_somewhere_else_is_refused(client, fake_teams, link):
    fake_teams.most, fake_teams.next_link = 1, link
    fake_teams.chat("other", HAL)
    with pytest.raises(TeamsError, match="somewhere else"):
        await client.chats()
    assert len(fake_teams.requests) == 1


async def test_a_chats_next_page_must_be_of_that_chat(client, fake_teams):
    chat = chat_id("budget")
    for number in range(3):
        fake_teams.say(chat, HAL, "x", number)
    fake_teams.most, fake_teams.next_link = 1, f"https://{GRAPH}/v1.0/chats/{chat_id('other')}/messages?$skiptoken=1"
    with pytest.raises(TeamsError, match="somewhere else"):
        await client.messages(chat)


async def test_the_last_messages_time_is_asked_apart_when_graph_wants_it(client, fake_teams):
    fake_teams.together = False
    for number in range(60):
        fake_teams.chat(f"c{number}", HAL, at=number + 1)
    rows, following = await client.chats()
    assert all(row["members"] and row["lastMessagePreview"]["createdDateTime"] for row in rows)
    assert len(fake_teams.requests) == 3
    more, _ = await client.chats(following)
    assert all(row["members"] and row["lastMessagePreview"] for row in more), "a further page too"
    assert len(fake_teams.requests) == 5, "it is not tried together again"


async def test_401_renews_once_and_asks_once_more(service, client, fake_teams):
    fake_teams.token = graph_token(jti="new")
    calls = renewing(service, fake_teams)
    assert (await client.chat(chat_id("budget")))["id"] == chat_id("budget")
    assert len(calls) == 1 and len(fake_teams.requests) == 2
    # A renewal that brings nothing better ends it.
    fake_teams.token = "another"
    calls = renewing(service, fake_teams, graph_token(jti="useless"))
    with pytest.raises(TeamsError, match="again"):
        await client.chat(chat_id("budget"))
    assert len(calls) == 1 and len(fake_teams.requests) == 4
    # And the next calls are answered at once, until there is another token.
    with pytest.raises(LostAccess, match="refused"):
        await client.chat(chat_id("budget"))
    assert len(calls) == 1 and len(fake_teams.requests) == 4
    assert service.status()["teams"]["state"] == "not connected" and "refused" in service.status()["teams"]["why"]
    fake_teams.token = graph_token(jti="mended")
    assert service.teams.take(service.store.connection, [fake_teams.token]) == ""
    assert (await client.chat(chat_id("budget")))["id"] and service.status()["teams"]["state"] == "connected"


async def test_an_expired_token_is_not_even_sent(service, client, fake_teams):
    service.graph._expires_at = 0
    calls = renewing(service, fake_teams)
    await client.chats()
    assert len(calls) == 1 and len(fake_teams.requests) == 1


@pytest.mark.parametrize("status", [400, 403, 404])
async def test_no_access_never_renews(service, client, fake_teams, status):
    calls = renewing(service, fake_teams)
    fake_teams.status = [("/chats/19", httpx.Response(status, json={"error": "SECRET"}))]
    with pytest.raises(NotThere) as error:
        await client.chat(chat_id("budget"))
    assert calls == [] and "SECRET" not in str(error.value) and len(fake_teams.requests) == 1


@pytest.mark.parametrize(
    ("status", "header", "said"),
    [(429, "30", "30 seconds"), (503, "9999999", "in a minute"), (429, "999999", "86400 seconds"), (429, "", "in a minute"), (503, "soon", "in a minute")],
)
async def test_slow_down_is_passed_on_and_never_repeated(client, fake_teams, status, header, said):
    fake_teams.status = [("me/chats", httpx.Response(status, headers={"retry-after": header}))]
    with pytest.raises(SlowDown, match=said):
        await client.chats()
    assert len(fake_teams.requests) == 1


class Endless(httpx.AsyncByteStream):
    taken = 0

    async def __aiter__(self):
        while True:
            self.taken += 65536
            yield b" " * 65536


async def test_a_huge_answer_is_stopped_while_it_arrives(service, client, fake_teams):
    for piece, ask in (("me/chats", client.chats), ("substrate", lambda: service.teams_search.find("x", "x", 0, Search("s")))):
        stream = Endless()
        fake_teams.status = [(piece, httpx.Response(200, stream=stream))]
        with pytest.raises(TooLarge):
            await ask()
        assert stream.taken <= MAX_BYTES + 65536


async def test_at_most_four_requests_run_at_once(service, client):
    running = most = 0

    async def handle(request):
        nonlocal running, most
        running += 1
        most = max(most, running)
        await asyncio.sleep(0.01)
        running -= 1
        return httpx.Response(200, json={"id": "x"})

    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    await asyncio.gather(*(client.chat(chat_id("budget")) for _ in range(12)))
    assert most == 4


async def test_an_answer_for_an_earlier_connection_is_not_given(service, client, fake_teams):
    answer = fake_teams._handle

    def handle(request):
        sign_in(service)  # meanwhile
        return answer(request)

    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    with pytest.raises(LostAccess):
        await client.chats()


async def test_the_search_renews_outlooks_token_only_when_it_has_expired(service, client, fake_teams):
    renewals = []

    async def renew(connection):
        renewals.append(connection)
        service.store.apply_renewal(connection, session(token=RENEWED, oid=ALFRED, tid=TID))

    service.teams_search.use_renewer(renew)
    # A refusal alone is the search's own: mail's sign-in is left as it is.
    fake_teams.search_token = "another"
    for _ in range(3):
        with pytest.raises(TeamsError, match="sign-in"):
            await service.teams_search.find("x", "x", 0, Search("s"))
    assert renewals == [] and len(fake_teams.requests) == 3
    fake_teams.search_token = RENEWED
    service.store.set(session(oid=ALFRED, tid=TID, expires_at=time.time() + 10))
    assert await service.teams_search.find("x", "x", 0, Search("s")) == ([], False, True)
    assert len(renewals) == 1 and len(fake_teams.requests) == 4


async def test_a_search_uses_outlooks_token_while_it_lasts(service, client, fake_teams):
    errors = [LostAccess("busy"), SignInAgain("sign in"), LostAccess("late")]

    async def fails(connection):
        raise errors.pop(0)

    service.teams_search.use_renewer(fails)
    service.store.set(session(oid=ALFRED, tid=TID, expires_in=200))
    assert await service.teams_search.find("x", "x", 0, Search("s")) == ([], False, True)
    with pytest.raises(SignInAgain):
        await service.teams_search.find("x", "x", 0, Search("s"))
    service.store.set(session(oid=ALFRED, tid=TID, expires_in=10))
    with pytest.raises(LostAccess, match="late"):
        await service.teams_search.find("x", "x", 0, Search("s"))


@pytest.mark.parametrize("answer", [b"", b"[]", b'{"EntitySets": 1}', b'{"EntitySets": [{"ResultSets": [{"Results": [{}, 3, {"Source": []}]}]}]}'])
async def test_a_search_answer_of_another_form_gives_no_message(service, client, fake_teams, answer):
    fake_teams.status = [("substrate", httpx.Response(200, content=answer))]
    try:
        hits = (await service.teams_search.find("x", "x", 0, Search("s"))).hits
    except TeamsError:
        hits = []
    assert not any(hits)


@pytest.mark.parametrize(
    ("start", "empty", "found", "asked"),
    [(25, 1, 5, [25, 25]), (27, 1, 3, [25, 25]), (10, 1, 15, [0, 0]), (25, 9, 0, [25, 25]), (25, 0, 5, [25]), (0, 9, 0, [0])],
)
async def test_an_empty_later_page_is_asked_for_once_more(service, client, fake_teams, start, empty, found, asked):
    chat = fake_teams.chat("budget", HAL)
    for number in range(30):
        fake_teams.hit(chat, fake_teams.say(chat, HAL, "plan", number))

    def handle(request):
        answer = fake_teams._handle(request)
        if len(fake_teams.bodies) > empty:
            return answer
        return httpx.Response(200, json={"EntitySets": [{"ResultSets": [{"Results": [], "MoreResultsAvailable": False}]}]})

    service.teams_search._http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    fake_teams.kept.add("s")
    search = Search("s")
    hits, more, whole = await service.teams_search.find("plan", "plan", start, search)
    assert len(hits) == found and more is (start == 10) and whole is (found > 0 or start == 0) and not search.remade
    assert [body["entityRequests"][0]["from"] for body in fake_teams.bodies] == asked


@pytest.mark.parametrize(
    ("answer", "code"),
    [
        (b'{"error": {"code": "BadRequest", "message": "KNOWNTEXT"}}', "BadRequest"),
        (b'{"ErrorCode": "InvalidFrom", "Message": "KNOWNTEXT"}', "InvalidFrom"),
        (b'{"error": {"code": "KNOWNTEXT is not\\nallowed"}}', "unknown"),
        (b'{"error": "KNOWNTEXT"}', "unknown"),
        (b'["KNOWNTEXT"]', "unknown"),
        (b"<p>KNOWNTEXT</p>", "unknown"),
        (b"", "unknown"),
        (b" " * 70000, "unknown"),
    ],
)
async def test_a_refused_search_logs_its_code_and_nothing_else(service, client, fake_teams, caplog, answer, code):
    caplog.set_level(logging.INFO)
    fake_teams.status = [("substrate", httpx.Response(400, content=answer))]
    with pytest.raises(TeamsError, match="HTTP 400") as refused:
        await service.teams_search.find("KNOWNTEXT", "KNOWNTEXT", 0, Search("s"))
    lines = [r.getMessage() for r in caplog.records if r.name == "lollo_outlook.teams"]
    assert lines == [f"the search was refused at row 0: HTTP 400, code {code}"]
    assert "KNOWN" not in str(refused.value)


def rows_asked(fake_teams):
    return [body["entityRequests"][0]["from"] for body in fake_teams.bodies]


@pytest.fixture
def many(service, client, fake_teams):
    """Sixty matches, and the answers to give in place of the right ones, in turn."""
    chat = fake_teams.chat("budget", HAL)
    for number in range(60):
        fake_teams.hit(chat, fake_teams.say(chat, HAL, "plan", number))
    answers = []

    def handle(request):
        right, given = fake_teams._handle(request), answers.pop(0) if answers else None
        return given or right

    service.teams_search._http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    return answers


async def test_a_search_whose_results_are_gone_is_made_again(service, fake_teams, many, caplog):
    caplog.set_level(logging.INFO)
    search = Search("KNOWNID")
    hits, more, whole = await service.teams_search.find("plan", "plan", 30, search)
    assert [hit.message for hit in hits] == [hit["ClientConversationId"].partition("messageid=")[2] for hit in fake_teams.hits[30:50]]
    assert (more, whole, search.remade) == (True, True, True) and "KNOWNID" not in repr(search) and rows_asked(fake_teams) == [25, 0, 25]
    assert {body["cvid"] for body in fake_teams.bodies} == {"KNOWNID"} and len({body["logicalId"] for body in fake_teams.bodies}) == 3
    lines = [r.getMessage() for r in caplog.records if r.name == "lollo_outlook.teams"]
    assert lines == ["the search was refused at row 25: HTTP 400, code BadRequest"]
    # Its results are there now.
    await service.teams_search.find("plan", "plan", 50, search)
    assert rows_asked(fake_teams) == [25, 0, 25, 50]


@pytest.mark.parametrize(
    ("answers", "start", "asked", "error", "said"),
    [
        ([400, None, 400], 25, [25, 0, 25], TeamsError, "HTTP 400"),
        ([400, 400], 25, [25, 0], TeamsError, "HTTP 400"),
        ([400], 0, [0], TeamsError, "HTTP 400"),
        ([400, 429], 25, [25, 0], SlowDown, "30 seconds"),
        ([400, None, 503], 25, [25, 0, 25], SlowDown, "30 seconds"),
        ([500], 25, [25], TeamsError, "HTTP 500"),
    ],
)
async def test_a_search_is_made_again_once_and_only_for_a_later_page(service, fake_teams, many, answers, start, asked, error, said):
    many[:] = [status and httpx.Response(status, headers={"retry-after": "30"}) for status in answers]
    fake_teams.kept.add("s")
    with pytest.raises(error, match=said):
        await service.teams_search.find("plan", "plan", start, Search("s"))
    assert rows_asked(fake_teams) == asked


async def test_a_page_that_is_empty_and_then_gone_is_made_again_once(service, fake_teams, many):
    fake_teams.kept.add("s")
    empty = httpx.Response(200, json={"EntitySets": [{"ResultSets": [{"Results": [], "MoreResultsAvailable": False}]}]})
    many[:] = [empty, httpx.Response(400)]
    search = Search("s")
    hits, _, whole = await service.teams_search.find("plan", "plan", 25, search)
    assert len(hits) == 25 and whole and search.remade and rows_asked(fake_teams) == [25, 25, 0, 25]


def test_the_service_gives_teams_its_own_renewal(service):
    assert service.teams_client._renewer.__func__ is Signin.renew_teams
