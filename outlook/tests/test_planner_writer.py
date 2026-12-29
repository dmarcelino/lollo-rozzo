"""The four writes to Microsoft Graph for Planner, and what an answer means (openspec
planner-access, D6, D8)."""

import inspect

import httpx
import pytest

from lollo_outlook import planner_client, planner_rules, planner_write_tools, planner_writer
from lollo_outlook.planner_client import NotThere, PlannerError
from lollo_outlook.planner_writer import Changed, NotWritten, Progress, Unknown, etag_of
from lollo_outlook.tokens import LostAccess

from .planner import turn_on
from .teams import ALFRED, GRAPH, HAL
from .test_planner_client import renewing

pytestmark = pytest.mark.anyio

ETAG = 'W/"v1"'


def yes(now):
    pass


@pytest.fixture
def plan(service, fake_planner):
    turn_on(service, fake_planner, level="full")
    return fake_planner.plan("launch")


@pytest.fixture
def poster(fake_planner, plan):
    return fake_planner.task(plan, "poster", ALFRED)


def writes(writer, plan, task, allowed=yes, progress=None):
    """Each of the four, to be awaited."""
    progress = progress or Progress()
    return (
        lambda: writer.create(plan, {"title": "x"}, allowed, progress),
        lambda: writer.change(task, ETAG, {"title": "x"}, allowed, progress),
        lambda: writer.change_details(task, ETAG, {"description": "x"}, allowed, progress),
        lambda: writer.delete(task, ETAG, allowed, progress),
    )


async def test_four_writes_and_no_other_go_to_graph(service, fake_planner, plan, poster):
    writer, row = service.planner_writer, fake_planner.tasks[poster]
    new = await writer.create(plan, {"title": "Flyer"}, yes, Progress())
    row = dict(row)
    await writer.change(poster, etag_of(row), {"title": "Sign"}, yes, Progress())
    await writer.change_details(poster, etag_of(fake_planner.details[poster]), {"description": "Big"}, yes, Progress())
    await writer.delete(poster, etag_of(fake_planner.tasks[poster]), yes, Progress())
    assert new in fake_planner.tasks and poster not in fake_planner.tasks
    assert [(method, path) for method, path, *_ in fake_planner.wrote] == [
        ("POST", ""), ("PATCH", f"/{poster}"), ("PATCH", f"/{poster}/details"), ("DELETE", f"/{poster}"),
    ]  # fmt: skip
    for request in fake_planner.requests:
        assert request.url.host == GRAPH and request.headers["authorization"] == f"Bearer {fake_planner.token}"
    # One place builds a request and one sends it, only these methods are named, and no other module sends.
    source = inspect.getsource(planner_writer)
    assert source.count("httpx.Request(") == 1 and source.count("self._http.send(") == 1
    assert source.count("self._write(") == 4 and '"PUT"' not in source and "_http.request" not in source
    assert not any("httpx" in inspect.getsource(module) for module in (planner_rules, planner_write_tools))
    assert "planner_writer" not in inspect.getsource(planner_client).split('"""')[2]


def test_it_uses_no_proxy_and_follows_no_redirect(settings):
    from lollo_outlook.service import Service

    http = Service(settings).planner_writer._http
    assert http.trust_env is False and http.follow_redirects is False


async def test_no_body_holds_a_plan_or_a_field_it_does_not_know(service, fake_planner, plan, poster):
    writer = service.planner_writer
    for fields in ({"planId": plan}, {"title": "x", "planId": plan}, {"createdBy": {}}, {"details": {}}, {}):
        with pytest.raises(ValueError):
            await writer.change(poster, ETAG, fields, yes, Progress())
        with pytest.raises(ValueError):
            await writer.change_details(poster, ETAG, fields, yes, Progress())
        with pytest.raises(ValueError):
            await writer.create(plan, fields, yes, Progress())
    assert fake_planner.wrote == []


@pytest.mark.parametrize("bad", ["../users", "", None, "x" * 27 + "/"])
async def test_an_id_that_is_a_path_sends_nothing(service, fake_planner, plan, bad):
    for write in writes(service.planner_writer, bad, bad):
        with pytest.raises(NotThere):
            await write()
    assert fake_planner.requests == []


@pytest.mark.parametrize("bad", [None, "", "*", 'W/"a"\r\nx: y', 'W/"a b"', 5])
def test_only_a_version_graph_gave_is_sent(bad):
    with pytest.raises(NotWritten):
        etag_of({"@odata.etag": bad})
    assert etag_of({"@odata.etag": 'W/"JzEtVGFzaw=="'}) == 'W/"JzEtVGFzaw=="'


@pytest.mark.parametrize("error", [httpx.ReadTimeout, httpx.WriteError, httpx.RemoteProtocolError, 500, 502, 503, 302, 418])
@pytest.mark.parametrize("which", range(4))
async def test_a_write_without_an_answer_is_sent_once(service, fake_planner, plan, poster, error, which):
    renewals, progress = renewing(service, fake_planner), Progress()
    fake_planner.write_status = [httpx.Response(error) if isinstance(error, int) else error("SECRET")]
    with pytest.raises(Unknown) as raised:
        await writes(service.planner_writer, plan, poster, yes, progress)[which]()
    assert len(fake_planner.wrote) == 1 and renewals == [] and progress.waiting and "SECRET" not in str(raised.value)


@pytest.mark.parametrize("answer", [b"", b"[]", b'{"id": "../users"}', b"x" * (4 * 2**20 + 1)])
async def test_a_create_whose_answer_gives_no_id_is_not_known(service, fake_planner, plan, answer):
    fake_planner.write_status = [httpx.Response(201, content=answer)]
    progress = Progress()
    with pytest.raises(Unknown):
        await service.planner_writer.create(plan, {"title": "x"}, yes, progress)
    assert progress.waiting and len(fake_planner.wrote) == 1


@pytest.mark.parametrize(
    ("status", "kind"), [(400, NotWritten), (403, NotWritten), (404, NotWritten), (409, Changed), (412, Changed), (429, NotWritten)]
)
@pytest.mark.parametrize("which", range(4))
async def test_what_was_refused_is_not_sent_again(service, fake_planner, plan, poster, status, kind, which):
    progress = Progress()
    fake_planner.write_status = [httpx.Response(status, json={"error": {"message": "SECRET"}}, headers={"retry-after": "7"})]
    with pytest.raises(kind) as raised:
        await writes(service.planner_writer, plan, poster, yes, progress)[which]()
    assert len(fake_planner.wrote) == 1 and not progress.waiting and "SECRET" not in str(raised.value)


async def test_a_write_that_never_left_is_known_not_to_have_happened(service, fake_planner, plan):
    fake_planner.write_status = [httpx.ConnectError("x")]
    progress = Progress()
    with pytest.raises(NotWritten):
        await service.planner_writer.create(plan, {"title": "x"}, yes, progress)
    assert not progress.waiting


@pytest.mark.parametrize("which", range(4))
async def test_one_answered_401_is_sent_at_most_twice(service, fake_planner, plan, poster, which):
    renewals = renewing(service, fake_planner)
    fake_planner.write_status = [httpx.Response(401), httpx.Response(401)]
    with pytest.raises(PlannerError, match="refused the request again"):
        await writes(service.planner_writer, plan, poster)[which]()
    assert len(fake_planner.wrote) == 2 and len(renewals) == 1


async def test_an_expired_token_is_renewed_and_the_write_made(service, fake_planner, plan):
    renewals = renewing(service, fake_planner)
    fake_planner.write_status = [httpx.Response(401)]
    assert await service.planner_writer.create(plan, {"title": "x"}, yes, Progress()) in fake_planner.tasks
    assert len(renewals) == 1 and len(fake_planner.wrote) == 2


async def test_a_token_about_to_expire_is_renewed_before_the_write(service, fake_planner, plan):
    renewals = renewing(service, fake_planner)
    service.planner.refused(service.planner.token)
    await service.planner_writer.create(plan, {"title": "x"}, yes, Progress())
    assert len(renewals) == 1 and len(fake_planner.wrote) == 1


async def test_it_asks_again_whether_it_may_before_each_request(service, fake_planner, plan):
    asked = []

    def allowed(now):
        asked.append(now)
        if len(asked) == 2:
            raise LostAccess("no longer")

    renewing(service, fake_planner)
    fake_planner.write_status = [httpx.Response(401)]
    with pytest.raises(LostAccess, match="no longer"):
        await service.planner_writer.create(plan, {"title": "x"}, allowed, Progress())
    assert len(fake_planner.wrote) == 1


@pytest.mark.parametrize("which", [1, 2, 3])
async def test_the_task_is_read_right_before_each_write_also_a_repeated_one(service, fake_planner, plan, poster, which):
    """What is asked about is the task as it is then, after the renewal too."""
    seen, renewals = [], renewing(service, fake_planner)
    fake_planner.write_status = [httpx.Response(401)]
    await writes(service.planner_writer, plan, poster, seen.append)[which]()
    assert [now["id"] for now in seen] == [poster] * 2 and len(renewals) == 1
    assert [request.method for request in fake_planner.requests] == ["GET", fake_planner.wrote[0][0]] * 2


@pytest.mark.parametrize("which", [1, 3])
async def test_a_task_that_changed_since_it_was_read_is_left_alone(service, fake_planner, plan, poster, which):
    fake_planner.change(poster, assignments={ALFRED: {}, HAL: {}})  # which Microsoft itself lets pass for another field
    with pytest.raises(Changed):
        await writes(service.planner_writer, plan, poster)[which]()
    assert fake_planner.wrote == []


async def test_a_task_that_is_gone_is_not_written_to(service, fake_planner, plan, poster):
    del fake_planner.tasks[poster]
    for write in writes(service.planner_writer, plan, poster)[1:]:
        with pytest.raises(NotWritten):
            await write()
    assert fake_planner.wrote == []
