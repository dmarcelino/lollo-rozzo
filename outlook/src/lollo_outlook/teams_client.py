"""Microsoft Graph for Teams chats, read only (openspec teams-read-only, D7).

One method sends (`_send`), and it sends GET, to addresses built here and to no other:
the person's chats, one chat with its members or messages, and the sign-in names of
people whose ids are given. It goes straight to Graph over HTTPS: no proxy, no redirect
followed, no cookie, and only the token Outlook's page itself uses there. An answer is
counted while it arrives and stopped above MAX_BYTES. What an answer means:

| Answer       | Meaning                                                    |
|--------------|------------------------------------------------------------|
| 401          | expired: renew once, ask once more; then rest               |
| 400, 403, 404| not there, or not for this person; never renews            |
| 429, 503     | an error with the wait Graph asked for; never repeated     |
| a redirect   | an error, not followed                                     |

Each request waits for its turn, and none goes out during a pause Graph asked for (teams_pace.py).

Which chats an agent may have is NOT decided here (teams_rules.py), nor what of a message
(teams_messages.py). What writes to the person is teams_writer.py, which uses this class only
for the token (`with_token`). Nothing here logs an address, an id, a name or text.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit

import httpx

from .config import TEAMS_HTTP_SECONDS, TEAMS_REST_SECONDS
from .graph_session import EXPIRY_WINDOW_SECONDS, GraphAccess
from .levels import is_chat_id
from .outlook_client import counted_renewal
from .signinhosts import GRAPH_HOST
from .teams_pace import GRAPH, TeamsError, TeamsPace
from .tokens import LostAccess, SessionStore

log = logging.getLogger("lollo_outlook.teams")

ROOT = "/v1.0"
MAX_BYTES = 4 * 1024 * 1024
AT_ONCE = 4
# What Graph gives at most of chats and of messages in one answer.
PAGE = 50
# Members past these many pages: such a chat's are not all known, and so it is left out.
MAX_MEMBER_PAGES = 40
# Ids in one question about sign-in names, as a real tenant answered them.
NAMES_AT_ONCE = 15
REFUSED_AGAIN = "Microsoft refused the access to Teams that Outlook's page gave."
NEWEST_FIRST = "lastMessagePreview/createdDateTime desc"

_USER_ID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
_MESSAGE_ID = re.compile(r"[0-9]{1,20}")

Renewer = Callable[[int, str], Awaitable[None]]


class NotThere(TeamsError):
    """400, 403 or 404: the same to an agent, which must not learn which."""


class TooLarge(TeamsError):
    pass


class Expired(Exception):
    """401: Graph no longer takes the token, and did nothing."""


async def together[T](*work: Awaitable[T]) -> list[T]:
    """The result of each, or the first error, once all the others have ended: after a
    request to slow down nothing goes on asking, nor holds an answer in memory."""
    tasks = [asyncio.ensure_future(one) for one in work]
    try:
        return await asyncio.gather(*tasks)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


def is_user_id(value: Any) -> bool:
    return isinstance(value, str) and _USER_ID.fullmatch(value) is not None


def is_message_id(value: Any) -> bool:
    return isinstance(value, str) and _MESSAGE_ID.fullmatch(value) is not None


def _chat_path(chat: str, end: str = "") -> str:
    if not is_chat_id(chat):
        raise NotThere("not a chat")
    return f"/chats/{quote(chat, safe='')}{end}"


def _chat_of(path: str) -> str:
    """The chat a request is for, as the pace counts it. The list of chats counts as one: Graph
    allows one request a second for it too."""
    _, kind, *rest = path.lower().split("/")
    return f"{kind}/{rest[0]}" if kind in ("chats", "me") else ""


class TeamsClient:
    def __init__(self, store: SessionStore, session: GraphAccess, pace: TeamsPace, http: httpx.AsyncClient | None = None):
        self._store = store
        self._session = session
        self._pace = pace
        self._renewer: Renewer | None = None
        # As for Outlook: never a proxy, and a redirect is never followed.
        self._http = http or httpx.AsyncClient(trust_env=False, follow_redirects=False)
        self._turn = asyncio.Semaphore(AT_ONCE)
        # Whether Graph gives a chat's members and last message in one answer. Its
        # documentation doesn't say; when it refuses, they are asked for apart.
        self._together = True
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
        await self._pace.turn(GRAPH, _chat_of(path))
        headers = {"authorization": f"Bearer {token}", "accept": "application/json", "accept-encoding": "identity"}
        timeout = httpx.Timeout(TEAMS_HTTP_SECONDS).as_dict()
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
            raise TeamsError("Teams could not be reached, or did not answer in time") from None

    async def _once(self, path: str, query: str, token: str) -> dict[str, Any]:
        async with self._send(path, query, token) as response:
            if response.status_code in (429, 503):
                raise self._pace.pause(GRAPH, response.headers.get("retry-after", ""))
            _check(response)
            body = bytearray()
            async for piece in response.aiter_bytes():
                body += piece
                if len(body) > MAX_BYTES:
                    raise TooLarge("Teams' answer was too large; ask for less")
        try:
            data = json.loads(body)
        except ValueError:
            raise TeamsError("Teams answered with something that is not JSON") from None
        return data if isinstance(data, dict) else {}

    async def _answer(self, connection: int, path: str, query: str, token: str) -> dict[str, Any]:
        """An answer for one connection is never given to a later one."""
        async with self._turn:
            data = await self._once(path, query, token)
        if connection != self._store.connection or not self._session.on:
            raise LostAccess("the connection changed; try again")
        return data

    async def _get(self, path: str, query: str = "") -> dict[str, Any]:
        return await self.with_token(lambda connection, token: self._answer(connection, path, query, token))

    async def with_token[T](self, ask: Callable[[int, str], Awaitable[T]], reading: bool = True) -> T:
        """What `ask` gives with the kept token. It is renewed first when it is about to
        expire, and once when `ask` raises Expired, after which `ask` runs a second and last
        time. teams_writer.py sends through this too, not `reading`: when its message is refused
        even then, it gets the Expired itself, since Graph may still take the token for reading."""
        connection, token = self._store.connection, self._session.token
        if self._store.session is None:
            raise LostAccess("sign in to Outlook first")
        self._pace.check(GRAPH)  # before a token is renewed for nothing
        if token and not self._session.expired(EXPIRY_WINDOW_SECONDS):
            try:
                return await ask(connection, token)
            except Expired:
                self._session.refused(token)
        if token and token == self._useless and time.monotonic() < self._rests_until:
            raise LostAccess(REFUSED_AGAIN)
        if self._renewer is None:
            raise LostAccess(self._session.why or "it has not been signed in to")
        with counted_renewal():
            await self._renewer(connection, token)
        token = self._session.token
        if not token or connection != self._store.connection:
            why = self._session.why if connection == self._store.connection else ""
            raise LostAccess(why or "the connection changed; try again")
        try:
            return await ask(connection, token)
        except Expired:
            if not reading:
                raise
            self._useless, self._rests_until = token, time.monotonic() + TEAMS_REST_SECONDS
            self._session.refused(token, REFUSED_AGAIN)
            raise TeamsError("Teams refused the request again after a new sign-in; try again later") from None

    # -- what is asked ---------------------------------------------------------

    async def chats(self, following: str = "") -> tuple[list[dict[str, Any]], str]:
        """A page of the person's chats, the latest message first, with their members and
        their last message, and how to ask for the next page ("" at the end)."""
        path = "/me/chats"
        first = {"$top": str(PAGE), "$orderby": NEWEST_FIRST}
        if self._together:
            try:
                return self._chats(await self._get(path, following or _query({**first, "$expand": "members,lastMessagePreview"})))
            except NotThere:
                if following:
                    raise
                self._together = False
        data = await self._get(path, following or _query({**first, "$expand": "members"}))
        rows, more = self._chats(data)
        # The same page again for the times: matched by id, so a change between the two
        # costs a time, never puts one at the wrong chat.
        again = dict(parse_qsl(following)) if following else first
        try:
            other, _ = self._chats(await self._get(path, _query({**again, "$expand": "lastMessagePreview"})))
        except NotThere:
            other = []
        last = {row.get("id"): row.get("lastMessagePreview") for row in other}
        return [{**row, "lastMessagePreview": last.get(row.get("id"))} for row in rows], more

    def _chats(self, data: dict[str, Any]) -> tuple[list[dict[str, Any]], str]:
        session = self._store.session
        mine = f"/users/{session.oid}/chats" if session else ""
        return _values(data), _following(data, ("/me/chats", "/chats", mine))

    async def chat(self, chat: str) -> dict[str, Any]:
        return await self._get(_chat_path(chat), _query({"$expand": "members"}))

    async def members(self, chat: str) -> list[dict[str, Any]]:
        """Every member of a chat, or TeamsError: never a part of them."""
        path, query, rows = _chat_path(chat, "/members"), "", []
        for _ in range(MAX_MEMBER_PAGES):
            data = await self._get(path, query)
            rows += _values(data)
            if len(_values(data)) != len(data.get("value") or [None]):
                raise TeamsError("a member could not be read")
            query = _following(data, (path,))
            if not query:
                return rows
        raise TeamsError("the chat has too many members")

    async def messages(self, chat: str, before: str = "", following: str = "") -> tuple[list[dict[str, Any]], str]:
        """A page of a chat's messages, the newest first, from before a time in UTC."""
        path = _chat_path(chat, "/messages")
        params = {"$top": str(PAGE), "$orderby": "createdDateTime desc"}
        if before:
            params["$filter"] = f"createdDateTime lt {before}"
        data = await self._get(path, following or _query(params))
        return _values(data), _following(data, (path,))

    async def message(self, chat: str, message: str) -> dict[str, Any]:
        if not is_message_id(message):
            raise NotThere("not a message")
        return await self._get(_chat_path(chat, f"/messages/{message}"))

    async def sign_in_names(self, people: list[str]) -> dict[str, str]:
        """The sign-in name of each of these people the directory knows, by lowercase id."""
        assert len(people) <= NAMES_AT_ONCE and all(is_user_id(person) for person in people)
        ids = ",".join(f"'{person}'" for person in people)
        data = await self._get("/users", _query({"$filter": f"id in ({ids})", "$select": "id,userPrincipalName"}))
        return {
            row["id"].lower(): row["userPrincipalName"]
            for row in _values(data)
            if isinstance(row.get("id"), str) and isinstance(row.get("userPrincipalName"), str)
        }


# ── what an answer means ─────────────────────────────────────────────────────


def _check(response: httpx.Response) -> None:
    status = response.status_code
    if status == 200:
        return
    if status == 401:
        raise Expired
    if status in (400, 403, 404):
        raise NotThere("not there")
    if 300 <= status < 400:
        raise TeamsError("Teams sent the request elsewhere, which is not followed")
    raise TeamsError(f"Teams error (HTTP {status})")


def _query(params: dict[str, str]) -> str:
    return urlencode(params, quote_via=quote, safe="$,'()/:")


def _values(data: dict[str, Any]) -> list[dict[str, Any]]:
    value = data.get("value")
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def _following(data: dict[str, Any], paths: tuple[str, ...]) -> str:
    query = next_query(data, paths)
    if query is None:
        raise TeamsError("Teams answered with a link to somewhere else; it was not followed")
    return query


def next_query(data: dict[str, Any], paths: tuple[str, ...]) -> str | None:
    """The query of Graph's link to the next page, or "" without one. The link itself is
    never asked for: the query goes back to the address this came from. None for one that
    names another host, or another thing than `paths` (which Graph may write in its own
    way): the caller refuses it (Planner's client too)."""
    link = data.get("@odata.nextLink")
    if not isinstance(link, str) or not link:
        return ""
    try:
        parts = urlsplit(link)
    except ValueError:
        parts = urlsplit("")
    allowed = {unquote(f"{ROOT}{path}").lower() for path in paths if path}
    if parts.scheme != "https" or parts.netloc.lower() != GRAPH_HOST or unquote(parts.path).lower() not in allowed or not parts.query:
        return None
    return parts.query
