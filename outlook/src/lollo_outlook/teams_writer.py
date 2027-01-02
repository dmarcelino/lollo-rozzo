"""Microsoft Graph for Teams, the two writes and no other (openspec teams-self-messages, D1, D6):

    POST /chats/48:notes/messages               a message to the person
    POST /chats/48:notes/markChatUnreadForUser  that chat, unread from that message on

Both addresses are constants: `48:notes` is the person's own chat with themselves, so nothing an
agent gives can send a message anywhere else. Microsoft's reference doesn't document that id. It
was tried live once, and Microsoft can end it at any time.

The bodies are built here too. A message holds the HTML teams_format.py made and nothing else: no
mention, attachment, importance or subject. The mark names the connected account and a time. One
method sends (`_send`), with the token and the renewal of teams_client.py and in the same way:
straight to Graph over HTTPS, no proxy, no redirect followed, no cookie. Whether agents may write
is asked (`allowed`) right before each request, once it has its turn (teams_pace.py), with nothing
awaited in between. During a pause Graph asked for nothing is sent, and nothing is sent later.

| Answer to a message    | Meaning                                                     |
|------------------------|-------------------------------------------------------------|
| 2xx                    | sent                                                        |
| 401                    | not sent: renew once, send once more; then writing rests    |
| another 4xx            | not sent; a 429 with the wait Graph asked for               |
| no answer, or another  | not known; never sent again                                 |

The mark is asked for once, whatever the answer. Nothing here logs an address, an id, a name or
text.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from .config import TEAMS_HTTP_SECONDS, TEAMS_REST_SECONDS
from .graph_session import GraphAccess
from .signinhosts import GRAPH_HOST
from .teams_client import ROOT, Expired, TeamsClient
from .teams_pace import GRAPH, SlowDown, TeamsError, TeamsPace, wait
from .tokens import LostAccess, SessionStore

log = logging.getLogger("lollo_outlook.teams")

OWN_CHAT = f"https://{GRAPH_HOST}{ROOT}/chats/48:notes"
# What the pace counts both as.
OWN = "chats/48:notes"
MESSAGES = f"{OWN_CHAT}/messages"
UNREAD = f"{OWN_CHAT}/markChatUnreadForUser"
# Far more than Graph gives back for one message.
MAX_ANSWER = 256 * 1024
REFUSED_AGAIN = "Teams refused the message, also after a new sign-in; try again later"

# Raises when agents may not write to the person now.
Allowed = Callable[[], None]


class NotSent(TeamsError):
    """Microsoft refused it, and nothing was sent."""


class Unknown(TeamsError):
    """It may or may not have been sent."""


class Progress:
    """How far one tool call got, also when it is stopped there: whether a message is out and
    not answered, whether it was sent, and whether the chat was marked unread."""

    def __init__(self) -> None:
        self.waiting = False
        self.sent = False
        self.marked = False


class TeamsWriter:
    def __init__(
        self,
        client: TeamsClient,
        store: SessionStore,
        access: GraphAccess,
        pace: TeamsPace,
        http: httpx.AsyncClient | None = None,
    ):
        self._client = client
        self._store = store
        self._access = access
        self._pace = pace
        self._http = http or httpx.AsyncClient(trust_env=False, follow_redirects=False)
        # A token that Graph refused for a message just after the renewal that brought it, and
        # until when no message is tried with it: each would renew again. Reading isn't held up.
        self._useless, self._rests_until = "", 0.0

    async def aclose(self) -> None:
        await self._http.aclose()

    async def message(self, content: str, allowed: Allowed, progress: Progress) -> None:
        """Sends one message to the person and marks their own chat unread. Once it returns, the
        message was sent; `progress.marked` says whether the mark was taken."""

        used = ""

        async def once(connection: int, token: str) -> tuple[int, str, str]:
            nonlocal used
            await self._pace.turn(GRAPH, OWN)
            self._check(connection, allowed)
            if token == self._useless and time.monotonic() < self._rests_until:
                raise NotSent(REFUSED_AGAIN)
            used = token
            return connection, token, await self._message(content, token, progress)

        try:
            connection, token, read_until = await self._client.with_token(once, reading=False)
        except Expired:
            self._useless, self._rests_until = used, time.monotonic() + TEAMS_REST_SECONDS
            raise NotSent(REFUSED_AGAIN) from None
        except SlowDown as error:
            raise NotSent(str(error)) from None
        log.info("a message was sent to the person in Teams")
        if not read_until:
            return
        try:
            await self._pace.turn(GRAPH, OWN)
            self._check(connection, allowed)
        except Exception as error:  # a pause, or the person changed something: the message stays sent
            log.info("the chat was not marked unread: %s", type(error).__name__)
            return
        progress.marked = await self._mark(read_until, token)

    def _check(self, connection: int, allowed: Allowed) -> None:
        if connection != self._store.connection or not self._access.on:
            raise LostAccess("the connection changed; try again")
        allowed()

    # -- the two requests ---------------------------------------------------------

    async def _message(self, content: str, token: str, progress: Progress) -> str:
        """The moment right before the one Graph says it was sent, or "" when it doesn't say."""
        body = {"body": {"contentType": "html", "content": content}}
        progress.waiting = True
        try:
            async with self._send(MESSAGES, body, token) as response:
                _check(response, progress)
                progress.sent, progress.waiting = True, False
                return await _right_before(response)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as error:
            progress.waiting = False  # it never left
            log.info("Graph could not be reached: %s", type(error).__name__)
            raise NotSent("Teams could not be reached") from None
        except (httpx.HTTPError, httpx.InvalidURL) as error:
            log.info("Graph did not answer a message: %s", type(error).__name__)
            if progress.sent:
                return ""
            raise Unknown("Teams did not say whether it was sent") from None

    async def _mark(self, read_until: str, token: str) -> bool:
        """Everything after `read_until` counts as unread."""
        session = self._store.session
        assert session is not None
        body = {"user": {"id": session.oid, "tenantId": session.tid}, "lastMessageReadDateTime": read_until}
        try:
            async with self._send(UNREAD, body, token) as response:
                if 200 <= response.status_code < 300:
                    return True
                log.info("the chat was not marked unread: HTTP %s", response.status_code)
        except (httpx.HTTPError, httpx.InvalidURL) as error:
            log.info("the chat was not marked unread: %s", type(error).__name__)
        return False

    @asynccontextmanager
    async def _send(self, url: str, body: dict[str, Any], token: str) -> AsyncIterator[httpx.Response]:
        """The one request there is, to one of the two addresses, sent once."""
        assert url in (MESSAGES, UNREAD)
        headers = {
            "authorization": f"Bearer {token}",
            "accept": "application/json",
            "accept-encoding": "identity",
            "content-type": "application/json",
        }
        timeout = httpx.Timeout(TEAMS_HTTP_SECONDS).as_dict()
        request = httpx.Request("POST", url, headers=headers, content=json.dumps(body).encode(), extensions={"timeout": timeout})
        response = await self._http.send(request, stream=True, follow_redirects=False)
        try:
            if response.status_code in (429, 503):
                self._pace.pause(GRAPH, response.headers.get("retry-after", ""))
            yield response
        finally:
            await response.aclose()


def _check(response: httpx.Response, progress: Progress) -> None:
    """Returns when it was sent. Otherwise raises, saying whether that is known."""
    status = response.status_code
    if 200 <= status < 300:
        return
    # 408: the server gave up waiting, which says nothing about what it had already done.
    if not 400 <= status < 500 or status == 408:
        raise Unknown("Teams did not say whether it was sent")
    progress.waiting = False
    if status == 401:
        raise Expired
    if status == 429:
        raise NotSent(f"Teams asks to slow down; {wait(response.headers.get('retry-after', ''))}")
    if status == 413:
        raise NotSent("the text is too long for Teams; shorten it or send it in parts")
    if status in (400, 404):
        raise NotSent(
            "Teams did not take it. If the user never wrote to themselves in Teams, their own chat may not exist yet: they can "
            "write one message to themselves there first"
        )
    raise NotSent("Teams refused it for the user's account")


async def _right_before(response: httpx.Response) -> str:
    """Never raises for what an answer holds: the message was sent, whatever it says."""
    body = bytearray()
    async for piece in response.aiter_bytes():
        body += piece
        if len(body) > MAX_ANSWER:
            return ""
    try:
        sent = datetime.fromisoformat(json.loads(body)["createdDateTime"])
        if sent.tzinfo is None:
            return ""
        before = sent.astimezone(UTC) - timedelta(milliseconds=1)
        return before.isoformat(timespec="milliseconds").replace("+00:00", "Z")
    except (KeyError, TypeError, ValueError, OverflowError, RecursionError):
        return ""
