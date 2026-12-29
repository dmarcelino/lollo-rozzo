"""Microsoft Graph for Planner: what is sent, to where, and what an answer means (openspec
planner-access, D6)."""

import asyncio
import inspect

import httpx
import pytest

from lollo_outlook import planner_client, planner_reader, planner_tools
from lollo_outlook.planner_client import MAX_BYTES, NotThere, PlannerError, SlowDown, TooLarge
from lollo_outlook.signin import Signin
from lollo_outlook.tokens import LostAccess

from .planner import PLANS_ONLY, planner_id, turn_on
from .teams import ALFRED, GRAPH, HAL, graph_token, sign_in

pytestmark = pytest.mark.anyio


@pytest.fixture
def client(service, fake_planner):
    turn_on(service, fake_planner)
    fake_planner.task(fake_planner.plan("launch"), "poster", ALFRED)
    return service.planner_client


def renewing(service, fake, token=None):
    """A stand-in for a renewal in the sign-in browser: it brings the token Graph takes."""
    calls = []

    async def renew(connection, used):
        calls.append(used)
        assert service.planner.take(connection, [token or fake.token]) == ""

    service.planner_client.use_renewer(renew)
    return calls


async def test_only_get_goes_to_graph_with_its_token_alone(client, fake_planner):
    launch, poster = planner_id("launch"), planner_id("poster")
    await asyncio.gather(
        client.plans(), client.my_tasks(), client.plan(launch), client.buckets(launch), client.tasks(launch),
        client.task(poster), client.details(poster), client.names([HAL]), client.find("hal@example.com"),
    )  # fmt: skip
    assert {(r.method, r.url.host) for r in fake_planner.requests} == {("GET", GRAPH)} and len(fake_planner.requests) == 9
    for request in fake_planner.requests:
        assert request.headers["authorization"] == f"Bearer {fake_planner.token}" and "cookie" not in request.headers
    # One place builds a request, and it can't be told another method. No other module sends.
    source = inspect.getsource(planner_client)
    assert source.count("httpx.Request(") == 1 and source.count("self._http.send(") == 1 and '"GET", url' in source
    for word in ('"POST"', '"PATCH"', '"PUT"', '"DELETE"', "_http.post", "_http.request", "_http.stream"):
        assert word not in source
    assert not any("httpx" in inspect.getsource(module) for module in (planner_reader, planner_tools))


def test_it_uses_no_proxy_and_follows_no_redirect(settings):
    from lollo_outlook.service import Service

    http = Service(settings).planner_client._http
    assert http.trust_env is False and http.follow_redirects is False


def test_the_service_gives_planner_its_own_renewal(service):
    assert service.planner_client._renewer.__func__ is Signin.renew_planner


@pytest.mark.parametrize("bad", ["../users", "../users" + "x" * 20, "me", "", "x" * 27 + "/", "x" * 28 + "?a", None, 5])
async def test_an_id_that_is_a_path_sends_nothing(client, fake_planner, bad):
    for ask in (client.plan(bad), client.buckets(bad), client.tasks(bad), client.task(bad), client.details(bad)):
        with pytest.raises(NotThere):
            await ask
    assert fake_planner.requests == []


async def test_the_directory_is_asked_only_for_names_of_ids(client, fake_planner):
    assert await client.names([HAL]) == {HAL: "Hal"}
    [url] = fake_planner.asked("/users?")
    assert url.endswith(f"$filter=id in ('{HAL}')&$select=id,displayName")
    for bad in ["hal@example.com", "x') or (id ne '", HAL + "'"]:
        with pytest.raises(AssertionError):
            await client.names([bad])
    assert len(fake_planner.asked("/users?")) == 1


async def test_a_redirect_is_not_followed(client, fake_planner):
    fake_planner.status = [("me/planner", httpx.Response(302, headers={"location": "https://example.net/"}))]
    with pytest.raises(PlannerError, match="elsewhere"):
        await client.plans()
    assert len(fake_planner.requests) == 1


async def test_pages_go_on_at_the_address_built_here(client, fake_planner):
    fake_planner.most = 2
    for number in range(4):
        fake_planner.plan(f"p{number}")
    rows, following = await client.plans()
    # Graph names the list in its own way (/users/{id}/planner/plans); the request doesn't.
    more, _ = await client.plans(following)
    assert len(rows) == len(more) == 2 and all("/v1.0/me/planner/plans" in url for url in fake_planner.asked())


@pytest.mark.parametrize(
    "link",
    [
        "https://example.net/v1.0/me/planner/plans?$skiptoken=1",
        "http://graph.microsoft.com/v1.0/me/planner/plans?$skiptoken=1",
        "https://graph.microsoft.com:8443/v1.0/me/planner/plans?$skiptoken=1",
        "https://x@graph.microsoft.com/v1.0/me/planner/plans?$skiptoken=1",
        "https://graph.microsoft.com/v1.0/me/planner/tasks?$skiptoken=1",
        "https://graph.microsoft.com/v1.0/me/messages?$skiptoken=1",
        f"https://graph.microsoft.com/v1.0/users/{HAL}/planner/plans?$skiptoken=1",
        "https://graph.microsoft.com/v1.0/me/planner/plans/../tasks?$skiptoken=1",
        "https://graph.microsoft.com/v1.0/me/planner/plans",
        "https://[",
    ],
)
async def test_a_next_page_somewhere_else_is_refused(client, fake_planner, link):
    fake_planner.most, fake_planner.next_link = 1, link
    fake_planner.plan("other")
    with pytest.raises(PlannerError, match="somewhere else"):
        await client.plans()
    assert len(fake_planner.requests) == 1


async def test_a_plans_next_page_must_be_of_that_plan(client, fake_planner):
    fake_planner.task(planner_id("launch"), "flyer")
    fake_planner.most = 1
    fake_planner.next_link = f"https://{GRAPH}/v1.0/planner/plans/{planner_id('other')}/tasks?$skiptoken=1"
    with pytest.raises(PlannerError, match="somewhere else"):
        await client.tasks(planner_id("launch"))


async def test_401_renews_once_and_asks_once_more(service, client, fake_planner):
    fake_planner.token = graph_token(scp=PLANS_ONLY, jti="new")
    calls = renewing(service, fake_planner)
    assert (await client.plan(planner_id("launch")))["title"] == "launch"
    assert len(calls) == 1 and len(fake_planner.requests) == 2
    # A renewal that brings nothing better ends it, and the next calls are answered at once.
    fake_planner.token = "another"
    calls = renewing(service, fake_planner, graph_token(scp=PLANS_ONLY, jti="useless"))
    with pytest.raises(PlannerError, match="again"):
        await client.plans()
    with pytest.raises(LostAccess, match="refused"):
        await client.plans()
    assert len(calls) == 1 and len(fake_planner.requests) == 4
    planner = service.status()["planner"]
    assert planner["state"] == "not connected" and "refused" in planner["why"]


async def test_an_expired_token_is_not_even_sent(service, client, fake_planner):
    service.graph._expires_at = 0
    calls = renewing(service, fake_planner)
    await client.plans()
    assert len(calls) == 1 and len(fake_planner.requests) == 1


@pytest.mark.parametrize("status", [400, 403, 404])
async def test_no_access_never_renews(service, client, fake_planner, status):
    calls = renewing(service, fake_planner)
    fake_planner.status = [("/planner/plans/", httpx.Response(status, json={"error": "SECRET"}))]
    with pytest.raises(NotThere) as error:
        await client.plan(planner_id("launch"))
    assert calls == [] and "SECRET" not in str(error.value) and len(fake_planner.requests) == 1


@pytest.mark.parametrize(("status", "header", "said"), [(429, "30", "30 seconds"), (503, "", "in a minute"), (429, "soon", "in a minute")])
async def test_slow_down_is_passed_on_and_never_repeated(client, fake_planner, status, header, said):
    fake_planner.status = [("me/planner", httpx.Response(status, headers={"retry-after": header}))]
    with pytest.raises(SlowDown, match=said):
        await client.plans()
    assert len(fake_planner.requests) == 1


class Endless(httpx.AsyncByteStream):
    taken = 0

    async def __aiter__(self):
        while True:
            self.taken += 65536
            yield b" " * 65536


async def test_a_huge_answer_is_stopped_while_it_arrives(client, fake_planner):
    stream = Endless()
    fake_planner.status = [("me/planner", httpx.Response(200, stream=stream))]
    with pytest.raises(TooLarge):
        await client.plans()
    assert stream.taken <= MAX_BYTES + 65536


@pytest.mark.parametrize("answer", [b"[]", b"3", b'{"value": 1}', b'{"value": [1, null]}'])
async def test_an_answer_of_another_form_gives_nothing(client, fake_planner, answer):
    fake_planner.status = [("me/planner", httpx.Response(200, content=answer))]
    assert await client.plans() == ([], "")
    fake_planner.status = [("me/planner", httpx.Response(200, content=b"<html>"))]
    with pytest.raises(PlannerError, match="not JSON"):
        await client.plans()


async def test_at_most_four_requests_run_at_once(client):
    running = most = 0

    async def handle(request):
        nonlocal running, most
        running += 1
        most = max(most, running)
        await asyncio.sleep(0.01)
        running -= 1
        return httpx.Response(200, json={"id": "x"})

    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    await asyncio.gather(*(client.plan(planner_id("launch")) for _ in range(12)))
    assert most == 4


async def test_an_answer_for_an_earlier_connection_is_not_given(service, client, fake_planner):
    answer = fake_planner._handle

    def handle(request):
        sign_in(service)  # meanwhile
        return answer(request)

    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    with pytest.raises(LostAccess):
        await client.plans()
