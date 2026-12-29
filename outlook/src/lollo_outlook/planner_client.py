"""Microsoft Graph for Planner, read only (openspec planner-access, D6).

One method sends (`_send`), and it sends GET, to addresses built here and to no other: the
person's plans and the tasks assigned to them, one plan with its buckets and tasks, one task
with its details, the names of people whose ids are given, and the ids of the people with one
exact address. It goes straight to Graph over HTTPS: no proxy, no redirect followed, no cookie,
and only the token Outlook's page itself uses there. An answer is counted while it arrives and
stopped above MAX_BYTES. What writes is planner_writer.py, which uses this class only for the
token (`with_token`). What an answer means:

| Answer       | Meaning                                                    |
|--------------|------------------------------------------------------------|
| 401          | expired: renew once, ask once more; then rest               |
| 400, 403, 404| not there, or not for this person; never renews            |
| 429, 503     | an error with the wait Graph asked for; never repeated     |
| a redirect   | an error, not followed                                     |

Which plans agents may write in says nothing here: they read every plan the account can open
(D4). Nothing here logs an address, an id, a name or text.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import quote, urlencode

import httpx

from .config import PLANNER_HTTP_SECONDS, TEAMS_REST_SECONDS
from .graph_session import EXPIRY_WINDOW_SECONDS, GraphAccess
from .levels import is_planner_id
from .outlook_client import counted_renewal
from .recipients import recipient_entry
from .signinhosts import GRAPH_HOST
from .teams_client import ROOT, is_user_id, next_query
from .teams_pace import wait
from .tokens import LostAccess, SessionStore

log = logging.getLogger("lollo_outlook.planner")

MAX_BYTES = 4 * 1024 * 1024
AT_ONCE = 4
# Ids in one question about names, as for Teams.
NAMES_AT_ONCE = 15
REFUSED_AGAIN = "Microsoft refused the access to Planner that Outlook's page gave."

Renewer = Callable[[int, str], Awaitable[None]]
Rows = tuple[list[dict[str, Any]], str]


class PlannerError(Exception):
    """An answer that is not what was asked for; the message is for the agent."""


class NotThere(PlannerError):
    """400, 403 or 404: not there, or not for this account."""


class SlowDown(PlannerError):
    pass


class TooLarge(PlannerError):
    pass


class Expired(Exception):
    """401: Graph no longer takes the token, and did nothing."""


def path_of(kind: str, item: str, end: str = "") -> str:
    """The path of one plan or task: an id is one segment of it, and never more."""
    if not is_planner_id(item):
        raise NotThere("not an id")
    return f"/planner/{kind}/{item}{end}"


class PlannerClient:
    def __init__(self, store: SessionStore, access: GraphAccess, http: httpx.AsyncClient | None = None):
        self._store = store
        self._access = access
        self._renewer: Renewer | None = None
        # As for Outlook: never a proxy, and a redirect is never followed.
        self._http = http or httpx.AsyncClient(trust_env=False, follow_redirects=False)
        self._turn = asyncio.Semaphore(AT_ONCE)
        # A token that Graph refused just after the renewal that brought it, and until when
        # calls don't renew again: each would hold the sign-in browser, and mail with it.
        self._useless, self._rests_until = "", 0.0

    def use_renewer(self, renewer: Renewer) -> None:
        self._renewer = renewer

    async def aclose(self) -> None:
        await self._http.aclose()

    # -- sending ------------------------------------------------------------

    @asynccontextmanager
    async def _send(self, path: str, query: str, token: str) -> AsyncIterator[httpx.Response]:
        """The one request there is, built here so that nothing a client adds goes with it."""
        headers = {"authorization": f"Bearer {token}", "accept": "application/json", "accept-encoding": "identity"}
        timeout = httpx.Timeout(PLANNER_HTTP_SECONDS).as_dict()
        url = f"https://{GRAPH_HOST}{ROOT}{path}" + (f"?{query}" if query else "")
        request = httpx.Request("GET", url, headers=headers, extensions={"timeout": timeout})
        try:
            response = await self._http.send(request, stream=True, follow_redirects=False)
            try:
                yield response
            finally:
                await response.aclose()
        except (httpx.HTTPError, httpx.InvalidURL) as error:
            log.info("Graph could not be reached: %s", type(error).__name__)
            raise PlannerError("Planner could not be reached, or did not answer in time") from None

    async def _once(self, path: str, query: str, token: str) -> dict[str, Any]:
        async with self._send(path, query, token) as response:
            _check(response)
            body = bytearray()
            async for piece in response.aiter_bytes():
                body += piece
                if len(body) > MAX_BYTES:
                    raise TooLarge("Planner's answer was too large to read")
        try:
            data = json.loads(body)
        except ValueError:
            raise PlannerError("Planner answered with something that is not JSON") from None
        return data if isinstance(data, dict) else {}

    async def _answer(self, connection: int, path: str, query: str, token: str) -> dict[str, Any]:
        """An answer for one connection is never given to a later one."""
        async with self._turn:
            data = await self._once(path, query, token)
        if connection != self._store.connection or not self._access.on:
            raise LostAccess("the connection changed; try again")
        return data

    async def _get(self, path: str, query: str = "") -> dict[str, Any]:
        return await self.with_token(lambda connection, token: self._answer(connection, path, query, token))

    async def with_token[T](self, ask: Callable[[int, str], Awaitable[T]]) -> T:
        """What `ask` gives with the kept token. It is renewed first when it is about to
        expire, and once when `ask` raises Expired, after which `ask` runs a second and last
        time. planner_writer.py sends through this too."""
        connection, token = self._store.connection, self._access.token
        if self._store.session is None:
            raise LostAccess("sign in to Outlook first")
        if token and not self._access.expired(EXPIRY_WINDOW_SECONDS):
            try:
                return await ask(connection, token)
            except Expired:
                self._access.refused(token)
        if token and token == self._useless and time.monotonic() < self._rests_until:
            raise LostAccess(REFUSED_AGAIN)
        if self._renewer is None:
            raise LostAccess(self._access.why or "it has not been signed in to")
        with counted_renewal():
            await self._renewer(connection, token)
        token = self._access.token
        if not token or connection != self._store.connection:
            why = self._access.why if connection == self._store.connection else ""
            raise LostAccess(why or "the connection changed; try again")
        try:
            return await ask(connection, token)
        except Expired:
            self._useless, self._rests_until = token, time.monotonic() + TEAMS_REST_SECONDS
            self._access.refused(token, REFUSED_AGAIN)
            raise PlannerError("Planner refused the request again after a new sign-in; try again later") from None

    async def _page(self, path: str, following: str, *also: str) -> Rows:
        """A page of a list, and the query of the next one ("" at the end). The next page is
        asked for at this same address: `also` holds other ways Graph may write it."""
        data = await self._get(path, following)
        query = next_query(data, (path, *also))
        if query is None:
            raise PlannerError("Planner answered with a link to somewhere else; it was not followed")
        value = data.get("value")
        return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else [], query

    def _mine(self, what: str) -> str:
        """How Graph may write the person's own list, by their id."""
        session = self._store.session
        return f"/users/{session.oid}/planner/{what}" if session else ""

    # -- what is asked ---------------------------------------------------------

    async def plans(self, following: str = "") -> Rows:
        return await self._page("/me/planner/plans", following, self._mine("plans"))

    async def my_tasks(self, following: str = "") -> Rows:
        """The tasks assigned to the person, in any plan."""
        return await self._page("/me/planner/tasks", following, self._mine("tasks"))

    async def plan(self, plan: str) -> dict[str, Any]:
        return await self._get(path_of("plans", plan))

    async def buckets(self, plan: str, following: str = "") -> Rows:
        return await self._page(path_of("plans", plan, "/buckets"), following)

    async def tasks(self, plan: str, following: str = "") -> Rows:
        return await self._page(path_of("plans", plan, "/tasks"), following)

    async def task(self, task: str) -> dict[str, Any]:
        return await self._get(path_of("tasks", task))

    async def task_with(self, connection: int, token: str, task: str) -> dict[str, Any]:
        """The same with a token `with_token` gave, for the read right before a write."""
        return await self._answer(connection, path_of("tasks", task), "", token)

    async def details(self, task: str) -> dict[str, Any]:
        """A task's description, checklist and links, which Graph keeps apart."""
        return await self._get(path_of("tasks", task, "/details"))

    async def names(self, people: list[str]) -> dict[str, str]:
        """The name of each of these people the directory knows, by lowercase id."""
        assert len(people) <= NAMES_AT_ONCE and all(is_user_id(person) for person in people)
        ids = ",".join(f"'{person}'" for person in people)
        params = {"$filter": f"id in ({ids})", "$select": "id,displayName"}
        rows, _ = await self._page("/users", urlencode(params, quote_via=quote, safe="$,'()"))
        return {
            row["id"].lower(): row["displayName"]
            for row in rows
            if isinstance(row.get("id"), str) and isinstance(row.get("displayName"), str)
        }

    async def find(self, address: str) -> list[str]:
        """The ids of the people whose mail address or sign-in name is exactly this one, a
        bare address: more than one when the directory knows several."""
        assert "'" not in address and recipient_entry(address) == address and address[0] != "@"
        params = {
            "$filter": f"mail eq '{address}' or userPrincipalName eq '{address}'",
            "$select": "id,mail,userPrincipalName",
        }
        rows, following = await self._page("/users", urlencode(params, quote_via=quote, safe="$,'"))
        if following:
            raise PlannerError("the directory gave too many people for one address")
        return list(
            dict.fromkeys(
                row["id"].lower()
                for row in rows
                if is_user_id(row.get("id"))
                and address in (str(row.get("mail")).lower(), str(row.get("userPrincipalName")).lower())
            )
        )


def _check(response: httpx.Response) -> None:
    status = response.status_code
    if status == 200:
        return
    if status == 401:
        raise Expired
    if status in (400, 403, 404):
        raise NotThere("not there")
    if status in (429, 503):
        raise SlowDown(f"Planner asks to slow down; {wait(response.headers.get('retry-after', ''))}")
    if 300 <= status < 400:
        raise PlannerError("Planner sent the request elsewhere, which is not followed")
    raise PlannerError(f"Planner error (HTTP {status})")
