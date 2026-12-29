"""The two writes to Microsoft Graph for Teams, and what an answer means (openspec
teams-self-messages, D1, D6)."""

import inspect
import time

import httpx
import pytest

from lollo_outlook import teams_client, teams_format, teams_tools, teams_write_tools, teams_writer
from lollo_outlook.teams_writer import MAX_ANSWER, NotSent, Progress, Unknown
from lollo_outlook.tokens import LostAccess

from .conftest import session
from .teams import ALFRED, GRAPH, HAL, OWN_MESSAGES, OWN_UNREAD, TID, graph_token, turn_on
from .test_teams_client import renewing

pytestmark = pytest.mark.anyio

HTML = "<p><em>from Lucius:</em><br>Hi</p>"


def yes():
    pass


@pytest.fixture
def writer(service, fake_teams):
    turn_on(service, fake_teams, level="self-messages")
    return service.teams_writer


def state(progress):
    return progress.sent, progress.marked, progress.waiting


async def test_two_requests_to_two_constant_addresses_and_no_other(writer, fake_teams):
    progress = Progress()
    await writer.message(HTML, yes, progress)
    assert fake_teams.wrote == [
        (OWN_MESSAGES, {"body": {"contentType": "html", "content": HTML}}),
        (OWN_UNREAD, {"user": {"id": ALFRED, "tenantId": TID}, "lastMessageReadDateTime": "2026-12-01T09:00:59.999Z"}),
    ]
    assert state(progress) == (True, True, False)
    for request in fake_teams.requests:
        assert request.method == "POST" and request.url.host == GRAPH and "cookie" not in request.headers
        assert request.headers["authorization"] == f"Bearer {fake_teams.token}"
    assert (teams_writer.MESSAGES, teams_writer.UNREAD) == (OWN_MESSAGES, OWN_UNREAD)
    # One place builds a request and one sends it, to an address no argument reaches.
    source = inspect.getsource(teams_writer)
    assert source.count("httpx.Request(") == 1 and source.count("self._http.send(") == 1 and source.count("https://") == 1
    assert source.count("self._send(") == 2 and "self._send(MESSAGES," in source and "self._send(UNREAD," in source
    assert not any(word in source for word in ('"PATCH"', '"PUT"', '"DELETE"', "_http.post", "_http.request", "_http.stream"))
    assert list(inspect.signature(writer.message).parameters) == ["content", "allowed", "progress"]
    # Nothing else that writes to Teams sends, and the reading client doesn't know the writer.
    assert not any("httpx" in inspect.getsource(module) for module in (teams_format, teams_tools, teams_write_tools))
    assert "teams_writer" not in inspect.getsource(teams_client).split('"""')[2]


async def test_it_can_send_to_no_other_address(writer, fake_teams):
    for url in ("https://graph.microsoft.com/v1.0/chats/19:x@thread.v2/messages", OWN_MESSAGES + "/1", "https://example.com"):
        with pytest.raises(AssertionError):
            async with writer._send(url, {}, "t"):
                pass
    assert fake_teams.requests == []


def test_it_uses_no_proxy_and_follows_no_redirect(settings):
    from lollo_outlook.service import Service

    http = Service(settings).teams_writer._http
    assert http.trust_env is False and http.follow_redirects is False


@pytest.mark.parametrize(
    "error", [httpx.ReadTimeout, httpx.WriteError, httpx.RemoteProtocolError, 500, 502, 503, 504, 302, 307, 408]
)
async def test_a_message_without_an_answer_is_sent_once(service, writer, fake_teams, error):
    renewals, progress = renewing(service, fake_teams), Progress()
    redirect = {"location": "https://example.com/SECRET"}
    fake_teams.write_status = [httpx.Response(error, headers=redirect) if isinstance(error, int) else error("SECRET")]
    with pytest.raises(Unknown) as raised:
        await writer.message(HTML, yes, progress)
    assert len(fake_teams.requests) == 1 and renewals == [] and state(progress) == (False, False, True)
    assert "SECRET" not in str(raised.value)


@pytest.mark.parametrize("status", [400, 402, 403, 404, 405, 409, 413, 429])
async def test_what_was_refused_is_not_sent_again(service, writer, fake_teams, status):
    renewals, progress = renewing(service, fake_teams), Progress()
    fake_teams.write_status = [httpx.Response(status, json={"error": {"message": "SECRET"}}, headers={"retry-after": "30"})]
    with pytest.raises(NotSent) as raised:
        await writer.message(HTML, yes, progress)
    assert len(fake_teams.requests) == 1 and renewals == [] and state(progress) == (False, False, False)
    assert "SECRET" not in str(raised.value) and ("30 seconds" in str(raised.value)) == (status == 429)
    assert ("write one message to themselves" in str(raised.value)) == (status in (400, 404))


@pytest.mark.parametrize("error", [httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout])
async def test_a_message_that_never_left_is_known_not_to_be_sent(writer, fake_teams, error):
    fake_teams.write_status, progress = [error("x")], Progress()
    with pytest.raises(NotSent):
        await writer.message(HTML, yes, progress)
    assert state(progress) == (False, False, False)


async def test_401_renews_once_and_sends_once_more(service, writer, fake_teams):
    renewals, progress = renewing(service, fake_teams), Progress()
    fake_teams.write_status = [httpx.Response(401)]
    await writer.message(HTML, yes, progress)
    assert [url for url, _ in fake_teams.wrote] == [OWN_MESSAGES, OWN_MESSAGES, OWN_UNREAD]
    assert len(renewals) == 1 and len(fake_teams.own) == 1 and state(progress) == (True, True, False)


async def test_401_twice_ends_it(service, writer, fake_teams):
    renewals, progress = renewing(service, fake_teams), Progress()
    fake_teams.write_status = [httpx.Response(401), httpx.Response(401)]
    with pytest.raises(NotSent, match="also after a new sign-in"):
        await writer.message(HTML, yes, progress)
    assert len(fake_teams.wrote) == 2 and len(renewals) == 1 and state(progress) == (False, False, False)


async def test_a_refused_message_never_holds_up_reading(service, writer, fake_teams, monkeypatch):
    """Graph may refuse the token for writing alone."""
    renewals = renewing(service, fake_teams)
    fake_teams.chat("budget", HAL)
    fake_teams.write_status = [httpx.Response(401), httpx.Response(401)]
    with pytest.raises(NotSent):
        await writer.message(HTML, yes, Progress())
    assert service.teams.works and (await service.teams_client.chats())[0]
    # Nor is there a renewal, and a request, for every further message.
    with pytest.raises(NotSent, match="also after a new sign-in"):
        await writer.message(HTML, yes, Progress())
    assert len(fake_teams.wrote) == 2 and len(renewals) == 1
    # The rest ends, or another token comes.
    monkeypatch.setattr(writer, "_rests_until", 0.0)
    await writer.message(HTML, yes, Progress())
    assert len(fake_teams.own) == 1


async def test_a_message_refused_right_after_a_renewal_rests_too(service, writer, fake_teams):
    renewals = renewing(service, fake_teams)
    service.teams.refused(service.teams.token)
    fake_teams.write_status = [httpx.Response(401)]
    with pytest.raises(NotSent):
        await writer.message(HTML, yes, Progress())
    assert len(fake_teams.wrote) == 1 == len(renewals) and service.teams.works


async def test_a_token_about_to_expire_is_renewed_before(service, writer, fake_teams):
    renewals = renewing(service, fake_teams)
    service.teams.refused(service.teams.token)
    await writer.message(HTML, yes, Progress())
    assert len(renewals) == 1 and len(fake_teams.wrote) == 2


async def test_it_asks_whether_it_may_right_before_each_request(service, writer, fake_teams):
    renewing(service, fake_teams)

    def until(times):
        left = [times]

        def allowed():
            left[0] -= 1
            if left[0] < 0:
                raise LostAccess("no longer")

        return allowed

    with pytest.raises(LostAccess, match="no longer"):
        await writer.message(HTML, until(0), Progress())
    assert fake_teams.requests == []
    fake_teams.write_status = [httpx.Response(401)]
    with pytest.raises(LostAccess, match="no longer"):
        await writer.message(HTML, until(1), Progress())
    assert len(fake_teams.wrote) == 1 and fake_teams.own == []
    # Lowered between the two: it stays sent, and nothing more is asked of Teams.
    progress = Progress()
    await writer.message(HTML, until(1), progress)
    assert len(fake_teams.own) == 1 and state(progress) == (True, False, False) and fake_teams.wrote[-1][0] == OWN_MESSAGES


async def test_another_mailbox_connected_meanwhile_gets_nothing(service, writer, fake_teams):
    def renewed_as_other():
        service.connect(session(oid=HAL, tid=TID))

    async def renew(connection, used):
        renewed_as_other()

    service.teams_client.use_renewer(renew)
    service.teams.refused(service.teams.token)
    with pytest.raises(LostAccess):
        await writer.message(HTML, yes, Progress())
    assert fake_teams.requests == []


async def test_a_mailbox_connected_after_the_message_is_not_marked(service, writer, fake_teams):
    fake_teams.before_write = lambda url: service.connect(session(oid=HAL, tid=TID))
    progress = Progress()
    await writer.message(HTML, yes, progress)
    assert [url for url, _ in fake_teams.wrote] == [OWN_MESSAGES] and state(progress) == (True, False, False)


@pytest.mark.parametrize("given", [401, 400, 403, 404, 429, 500, 302, httpx.ReadTimeout("x"), httpx.ConnectError("x")])
async def test_the_mark_is_asked_for_once(service, writer, fake_teams, given):
    renewals, progress = renewing(service, fake_teams), Progress()
    fake_teams.write_status = [None, httpx.Response(given) if isinstance(given, int) else given]
    await writer.message(HTML, yes, progress)
    assert [url for url, _ in fake_teams.wrote] == [OWN_MESSAGES, OWN_UNREAD] and renewals == []
    assert state(progress) == (True, False, False) and service.teams.works, "and the token is still taken as good"


@pytest.mark.parametrize(
    "answer",
    [b"", b"[]", b"x", b'{"createdDateTime": null}', b'{"createdDateTime": "2026-12-01T09:00:00"}', b"0001-01-01", b'{"createdDateTime": "0001-01-01T00:00:00Z"}', b"[" * 200_000, b" " * (MAX_ANSWER + 1)],
)
async def test_a_message_whose_answer_gives_no_time_is_sent_and_not_marked(writer, fake_teams, answer):
    fake_teams.write_status, progress = [httpx.Response(201, content=answer)], Progress()
    await writer.message(HTML, yes, progress)
    assert state(progress) == (True, False, False) and len(fake_teams.wrote) == 1


class Broken(httpx.AsyncByteStream):
    async def __aiter__(self):
        yield b"{"
        raise httpx.ReadError("x")


async def test_an_answer_that_breaks_off_after_it_said_sent(writer, fake_teams):
    fake_teams.write_status, progress = [httpx.Response(201, stream=Broken())], Progress()
    await writer.message(HTML, yes, progress)
    assert state(progress) == (True, False, False)


async def test_a_token_that_may_only_send_can_not_mark(service, fake_teams):
    """Graph then refuses the mark, and the message stays sent."""
    fake_teams.token = graph_token(scp="Chat.Read ChatMessage.Send")
    turn_on(service, fake_teams, level="self-messages")
    assert not service.teams.only_reads
    fake_teams.write_status, progress = [None, httpx.Response(403)], Progress()
    await service.teams_writer.message(HTML, yes, progress)
    assert state(progress) == (True, False, False)


# -- which token is kept ---------------------------------------------------------------


READS, WRITES = {"scp": "Chat.Read"}, {"scp": "Chat.ReadWrite"}


@pytest.mark.parametrize("last", [False, True])
def test_a_token_that_can_send_is_kept_before_one_that_lasts_longer(service, writer, last):
    now = int(time.time())
    service.teams.refused(service.teams.token)
    given = [graph_token(**WRITES, exp=now + 3000), graph_token(**READS, exp=now + 3600)]
    assert service.teams.take(service.store.connection, given[::-1] if last else given) == ""
    assert service.teams.token == given[0] and not service.teams.only_reads
    # It isn't given up for one that only reads, and that is no trouble for the page.
    assert service.teams.take(service.store.connection, given[1:]) == ""
    assert service.teams.token == given[0] and service.teams.works
    # Once it expired, reading goes on with the other.
    service.teams.refused(given[0])
    assert service.teams.take(service.store.connection, given[1:]) == ""
    assert service.teams.token == given[1] and service.teams.only_reads


def test_a_service_more_counts_before_sending(service, writer):
    service.planner.use(True)
    both = graph_token(scp="Chat.Read Tasks.ReadWrite Group.Read.All")
    assert service.teams.take(service.store.connection, [both, graph_token(**WRITES)]) == ""
    assert service.teams.token == both and service.planner.token == both
