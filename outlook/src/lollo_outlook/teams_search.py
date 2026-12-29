"""Microsoft's own search, for Teams messages (openspec teams-read-only, D8).

The one POST of the Teams tools: a search, to one constant address, with a body that is
fixed but for the words, the dates, the sender and the row to start from. It carries the
token Outlook's page itself searches with, which is Outlook's own, and nothing else: no
cookie, no proxy, no redirect. It is a class of its own, so that teams_client.py stays
GET only.

Of an answer only each hit's chat id and message id are read. Its excerpt may come from a
chat an agent can't have, or from a part of a message that is left out.

Nothing here logs the words, an id or an answer; of a refusal, only its status and code.
The request's form is ported from msteams-mcp (MIT; NOTICE-msteams-mcp.txt).
"""

from __future__ import annotations

import json
import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, NamedTuple

import httpx

from .config import REFRESH_WINDOW_SECONDS, TEAMS_HTTP_SECONDS
from .outlook_client import STILL_USABLE_SECONDS, counted_renewal
from .teams_client import MAX_BYTES, SlowDown, TeamsError, TooLarge, wait
from .tokens import LostAccess, SessionStore, SignInAgain

log = logging.getLogger("lollo_outlook.teams")

SEARCH_URL = "https://substrate.office.com/searchservice/api/v2/query"
# Only whole pages are asked for: rows 0, 25, 50 and so on. A page from row 10 was
# probably what a real tenant answered with 400 (2026-12-29; its reason was not kept).
ROWS = 25
MAX_REFUSAL_BYTES = 65536
_FIELD = "Extension_SkypeSpaces_ConversationPost_Extension_"


@dataclass(frozen=True)
class Hit:
    chat: str
    message: str


class Rows(NamedTuple):
    """The rows of a page from the one asked for on. A row that names no message is None,
    so that rows can be counted."""

    hits: list[Hit | None]
    # Whether there may be more, from next_page() on.
    more: bool
    # False when Microsoft gave fewer rows than it said there are, asked twice.
    whole: bool = True


class _Expired(Exception):
    pass


class TeamsSearch:
    def __init__(self, store: SessionStore, http: httpx.AsyncClient | None = None):
        self._store = store
        self._renewer: Callable[[int], Awaitable[None]] | None = None
        self._http = http or httpx.AsyncClient(trust_env=False, follow_redirects=False)

    def use_renewer(self, renewer: Callable[[int], Awaitable[None]]) -> None:
        """How Outlook's token is renewed (signin.py)."""
        self._renewer = renewer

    async def aclose(self) -> None:
        await self._http.aclose()

    async def find(self, words: str, shown: str, start: int) -> Rows:
        """The rows from `start` to the end of its page. `start` is 0, or a row that an
        earlier answer said there is. `shown` is the search as Microsoft may list it in the
        person's own search history."""
        skip = start % ROWS

        async def page() -> tuple[list[Hit | None], bool]:
            return _hits(await self._once(session.token, _body(words, shown, start - skip)))

        def lacks(hits: list[Hit | None], more: bool) -> bool:
            return (more and len(hits) < ROWS) or (start > 0 and len(hits) <= skip)

        connection, session = self._store.connection, self._store.session
        if session is None:
            raise LostAccess("sign in to Outlook first")
        # Only for a token near its end. One that mail can still use may be refused by the
        # search alone, and a renewal could then mark mail's sign-in as expired.
        if self._store.needs_refresh(REFRESH_WINDOW_SECONDS):
            if self._renewer is None:
                raise LostAccess("the sign-in to Outlook has ended")
            try:
                with counted_renewal():
                    await self._renewer(connection)
            except SignInAgain:
                raise
            except LostAccess:  # it could not run, or not in time: as for mail
                if session.expires_at - time.time() < STILL_USABLE_SECONDS:
                    raise
            session = self._store.session
            if session is None or connection != self._store.connection:
                raise LostAccess("the connection changed; try again")
        try:
            hits, more = await page()
            if lacks(hits, more):
                # Now and then a later page comes back empty, as if the matches ended there,
                # and holds them a moment later (msteams-mcp, issue 125). Asked for once more.
                again = await page()
                if len(again[0]) >= len(hits):
                    hits, more = again
            return Rows(hits[skip:], more, not lacks(hits, more))
        except _Expired:
            raise TeamsError("Microsoft's search refused the sign-in; try again later") from None

    async def _once(self, token: str, body: dict[str, Any]) -> Any:
        request = httpx.Request(
            "POST",
            SEARCH_URL,
            json=body,
            headers={"authorization": f"Bearer {token}", "accept": "application/json", "accept-encoding": "identity"},
            extensions={"timeout": httpx.Timeout(TEAMS_HTTP_SECONDS).as_dict()},
        )
        try:
            response = await self._http.send(request, stream=True, follow_redirects=False)
            try:
                status = response.status_code
                if status == 401:
                    raise _Expired
                if status in (429, 503):
                    raise SlowDown(f"Microsoft's search asks to slow down; {wait(response.headers.get('retry-after', ''))}")
                if status != 200:
                    log.info("the search was refused: HTTP %s, code %s", status, await _code(response))
                    raise TeamsError(f"Microsoft's search did not take the request (HTTP {status})")
                data = bytearray()
                async for piece in response.aiter_bytes():
                    data += piece
                    if len(data) > MAX_BYTES:
                        raise TooLarge("the search's answer was too large; give other words or dates")
            finally:
                await response.aclose()
        except httpx.HTTPError as error:
            log.info("the search could not be reached: %s", type(error).__name__)
            raise TeamsError("Microsoft's search could not be reached, or did not answer in time") from None
        try:
            return json.loads(data)
        except ValueError:
            raise TeamsError("Microsoft's search answered with something that is not JSON") from None


def next_page(start: int) -> int:
    """The first row of the page after the one that holds row `start`."""
    return start - start % ROWS + ROWS


async def _code(response: httpx.Response) -> str:
    """The code of a refusal, for the log. Never its message, which may repeat the words."""
    data = bytearray()
    try:
        async for piece in response.aiter_bytes():
            data += piece
            if len(data) > MAX_REFUSAL_BYTES:
                return "unknown"
        answer = json.loads(data)
    except (httpx.HTTPError, ValueError, RecursionError):
        return "unknown"
    # Its form is not documented: these are the usual ones.
    answer = answer if isinstance(answer, dict) else {}
    inner = next((answer[key] for key in ("error", "Error") if isinstance(answer.get(key), dict)), answer)
    for key in ("code", "Code", "errorCode", "ErrorCode"):
        if re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", code := str(inner.get(key, ""))):
            return code
    return "unknown"


def _body(words: str, shown: str, start: int) -> dict[str, Any]:
    return {
        "entityRequests": [
            {
                "entityType": "Message",
                "contentSources": ["Teams"],
                "propertySet": "Optimized",
                "fields": [f"{_FIELD}FromSkypeInternalId_String", f"{_FIELD}ThreadType_String", f"{_FIELD}SkypeGroupId_String"],
                "query": {"queryString": f"{words} AND NOT (isClientSoftDeleted:TRUE)", "displayQueryString": shown},
                "from": start,
                "size": ROWS,
                "topResultsCount": 0,
            }
        ],
        "QueryAlterationOptions": {
            "EnableAlteration": True,
            "EnableSuggestion": True,
            "SupportedRecourseDisplayTypes": ["Suggestion"],
        },
        "cvid": str(uuid.uuid4()),
        "logicalId": str(uuid.uuid4()),
        "scenario": {
            "Dimensions": [
                {"DimensionName": "QueryType", "DimensionValue": "Messages"},
                {"DimensionName": "FormFactor", "DimensionValue": "general.web.reactSearch"},
            ],
            "Name": "powerbar",
        },
        "timezone": "UTC",
    }


def _list(value: Any) -> list[dict[str, Any]]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _hits(answer: Any) -> tuple[list[Hit | None], bool]:
    hits: list[Hit | None] = []
    more = None
    for entity in _list(answer.get("EntitySets")) if isinstance(answer, dict) else []:
        for results in _list(entity.get("ResultSets")):
            hits += [_hit(row.get("Source")) for row in _list(results.get("Results"))]
            if isinstance(results.get("MoreResultsAvailable"), bool):
                more = more or results["MoreResultsAvailable"]
    return hits, len(hits) >= ROWS if more is None else more


def _hit(source: Any) -> Hit | None:
    source = source if isinstance(source, dict) else {}
    conversation = str(source.get("ClientConversationId") or "")
    chat = str(source.get("ClientThreadId") or "") or conversation.partition(";")[0]
    if found := re.search(r";messageid=([0-9]{1,20})", conversation):
        return Hit(chat, found[1])
    sent = source.get("DateTimeSent") or source.get("DateTimeCreated") or source.get("DateTimeReceived")
    try:
        # A message's id is the time it was sent, in milliseconds.
        return Hit(chat, str(round(datetime.fromisoformat(str(sent)).timestamp() * 1000)))
    except (ValueError, OverflowError):
        return None
