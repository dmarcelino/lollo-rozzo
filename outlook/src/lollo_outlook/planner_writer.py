"""Microsoft Graph for Planner, the four writes and no other (openspec planner-access, D6, D8):

    POST   /planner/tasks               a new task
    PATCH  /planner/tasks/{id}          a task's own fields and assignees
    PATCH  /planner/tasks/{id}/details  its description and checklist
    DELETE /planner/tasks/{id}          gone for good

One method sends (`_send`), with the token and the renewal of planner_client.py and in the same
way: straight to Graph over HTTPS, no proxy, no redirect followed, no cookie. A body holds only
fields named here. Only a new task's holds a plan, so no task can be moved to another.

Whether a write is allowed is planner_rules.py's. Right before each write to a task that exists,
a repeated one included, the task is read once more and `allowed` asked about it as it is then,
with nothing awaited before the request. A task that changed since the tool first read it is
left alone. This matters because the ETag alone doesn't stop everything: Microsoft accepts an
old one when the newer change was to another field, the assignees for one. What is left is the
moment between that last read and Microsoft's own. What an answer means:

| Answer               | Meaning                                                        |
|----------------------|----------------------------------------------------------------|
| 2xx                  | written                                                        |
| 401                  | nothing written: renew once, send once more                    |
| 409, 412             | nothing written: the task changed since it was read            |
| 400, 403, 404, 429   | nothing written                                                |
| no answer, or another| not known; never sent again                                    |

Nothing here logs an address, an id, a name or text.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from .config import PLANNER_HTTP_SECONDS
from .graph_session import GraphAccess
from .levels import is_planner_id
from .planner_client import MAX_BYTES, Expired, NotThere, PlannerClient, PlannerError, path_of
from .signinhosts import GRAPH_HOST
from .teams_client import ROOT
from .teams_pace import wait
from .tokens import LostAccess, SessionStore

log = logging.getLogger("lollo_outlook.planner")

TASKS = "/planner/tasks"
TASK_FIELDS = frozenset({"title", "bucketId", "startDateTime", "dueDateTime", "priority", "percentComplete", "assignments"})
DETAILS_FIELDS = frozenset({"description", "checklist"})
_ETAG = re.compile(r'(?:W/)?"[\x21\x23-\x7e]{1,1000}"')

# Given the task as it is now, or {} for a new one; raises when it may not be written.
Allowed = Callable[[dict[str, Any]], None]
GONE = "Planner no longer has it, or does not let the user's account write there"
CHANGED = "the task changed after it was read"


# A task just created may take a moment to be there for the next request.
NEW_TRIES = 3
NEW_WAIT = 1.0


async def once_there[T](read: Callable[[], Awaitable[T]]) -> T:
    """What `read` gives of a task just created, tried again while Graph doesn't have it."""
    for _ in range(NEW_TRIES - 1):
        try:
            return await read()
        except NotThere:
            await asyncio.sleep(NEW_WAIT)
    return await read()


class NotWritten(PlannerError):
    """Microsoft refused it, and nothing was written."""


class Changed(NotWritten):
    """The task is no longer as it was when it was read and checked."""


class Unknown(PlannerError):
    """It may or may not have been written."""


class Progress:
    """How far one tool call got: whether a write was sent and is not answered, also when the
    call is stopped there, what has been written, and what of the task was still to come."""

    def __init__(self) -> None:
        self.waiting = False
        self.done: dict[str, Any] = {}
        self.left = ""


def etag_of(row: dict[str, Any]) -> str:
    """The version Graph gave with a task or its details."""
    etag = row.get("@odata.etag")
    if not isinstance(etag, str) or not _ETAG.fullmatch(etag):
        raise NotWritten("Planner gave no version of the task to change")
    return etag


class PlannerWriter:
    def __init__(self, client: PlannerClient, store: SessionStore, access: GraphAccess, http: httpx.AsyncClient | None = None):
        self._client = client
        self._store = store
        self._access = access
        self._http = http or httpx.AsyncClient(trust_env=False, follow_redirects=False)

    async def aclose(self) -> None:
        await self._http.aclose()

    # -- the four writes ----------------------------------------------------------

    async def create(self, plan: str, fields: dict[str, Any], allowed: Allowed, progress: Progress) -> str:
        """The new task's id."""
        path_of("plans", plan)  # an id, or it raises
        body = {"planId": plan, **_only(fields, TASK_FIELDS)}
        task = await self._write("POST", TASKS, body, "", allowed, progress, "")
        assert task is not None
        return task

    async def change(self, task: str, etag: str, fields: dict[str, Any], allowed: Allowed, progress: Progress) -> None:
        await self._write("PATCH", path_of("tasks", task), _only(fields, TASK_FIELDS), etag, allowed, progress, task)

    async def change_details(
        self, task: str, etag: str, fields: dict[str, Any], allowed: Allowed, progress: Progress, new: bool = False
    ) -> None:
        """`etag` is that of the details, which have one of their own. `new`: this call just
        created the task."""
        path = path_of("tasks", task, "/details")
        await self._write("PATCH", path, _only(fields, DETAILS_FIELDS), etag, allowed, progress, task, own_etag=False, new=new)

    async def delete(self, task: str, etag: str, allowed: Allowed, progress: Progress) -> None:
        await self._write("DELETE", path_of("tasks", task), None, etag, allowed, progress, task)

    # -- sending --------------------------------------------------------------------

    async def _write(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None,
        etag: str,
        allowed: Allowed,
        progress: Progress,
        task: str,
        own_etag: bool = True,
        new: bool = False,
    ) -> str | None:
        """`task` is the one to read before, "" for a new one. With `own_etag`, `etag` is that
        task's, and another one now means that it changed."""
        assert method == "POST" or (etag and task)

        async def once(connection: int, token: str) -> str | None:
            now: dict[str, Any] = {}
            if task:

                async def read() -> dict[str, Any]:
                    return await self._client.task_with(connection, token, task)

                try:
                    now = await (once_there(read) if new else read())
                except NotThere:
                    raise NotWritten(GONE) from None
                if own_etag and etag_of(now) != etag:
                    raise Changed(CHANGED)
            allowed(now)
            if connection != self._store.connection or not self._access.on:
                raise LostAccess("the connection changed; try again")
            return await self._send(method, path, body, etag, token, progress)

        written = await self._client.with_token(once)
        log.info("Planner was written to")
        return written

    async def _send(
        self, method: str, path: str, body: dict[str, Any] | None, etag: str, token: str, progress: Progress
    ) -> str | None:
        """The one request there is, sent once. `progress.waiting` stays true while it is not
        known whether Microsoft did it."""
        headers = {"authorization": f"Bearer {token}", "accept": "application/json", "accept-encoding": "identity"}
        if etag:
            headers["if-match"] = etag
        content = None
        if body is not None:
            headers["content-type"] = "application/json"
            content = json.dumps(body).encode()
        request = httpx.Request(
            method,
            f"https://{GRAPH_HOST}{ROOT}{path}",
            headers=headers,
            content=content,
            extensions={"timeout": httpx.Timeout(PLANNER_HTTP_SECONDS).as_dict()},
        )
        progress.waiting = True
        try:
            response = await self._http.send(request, stream=True, follow_redirects=False)
            try:
                if _written(response, progress):
                    task = await _new_id(response) if method == "POST" else None
                    progress.waiting = False
                    return task
            finally:
                await response.aclose()
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as error:
            progress.waiting = False  # it never left
            log.info("Graph could not be reached: %s", type(error).__name__)
            raise NotWritten("Planner could not be reached") from None
        except (httpx.HTTPError, httpx.InvalidURL) as error:
            log.info("Graph did not answer a write: %s", type(error).__name__)
        raise Unknown("Planner did not say whether it was written")


def _only(fields: dict[str, Any], known: frozenset[str]) -> dict[str, Any]:
    if not fields or not fields.keys() <= known:
        raise ValueError("a write holds only fields named here")
    return fields


def _written(response: httpx.Response, progress: Progress) -> bool:
    """True when it was; False when that is not known. Raises when it was not."""
    status = response.status_code
    if 200 <= status < 300:
        return True
    if status not in (400, 401, 403, 404, 409, 412, 429):
        return False
    progress.waiting = False
    if status == 401:
        raise Expired
    if status in (409, 412):
        raise Changed(CHANGED)
    if status == 429:
        raise NotWritten(f"Planner asks to slow down; {wait(response.headers.get('retry-after', ''))}")
    if status == 404:
        raise NotWritten(GONE)
    raise NotWritten("Planner refused it: the user's account may not do this there, or a limit of the plan is reached")


async def _new_id(response: httpx.Response) -> str:
    """The id of the task just created. Without one it exists all the same, unknown."""
    body = bytearray()
    async for piece in response.aiter_bytes():
        body += piece
        if len(body) > MAX_BYTES:
            raise Unknown("Planner's answer was too large to read")
    try:
        task = json.loads(body).get("id")
    except (ValueError, AttributeError):
        task = None
    if not is_planner_id(task):
        raise Unknown("Planner's answer held no id")
    return task
