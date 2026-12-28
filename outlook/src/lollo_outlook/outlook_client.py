"""The Outlook REST v2.0 client (openspec outlook-rest-streamed-signin, D1).

It calls https://outlook.office.com/api/v2.0 with the bearer token Outlook on the
web sent, as outlook-access does: the token, X-AnchorMailbox and the cookies kept for
Outlook's host on every request. Parts are ported from outlook-access's
src/http/outlook-client.ts (MIT; NOTICE-outlook-access.txt).

This is the one module that knows the API. Answers come back with Graph's field
names (each key's first letter lowered, and the few shapes that differ mapped), so
the gate, screening, the sender check and the tools read what they always read:
- a message's transport headers (MAPI's PR_TRANSPORT_MESSAGE_HEADERS) become
  `internetMessageHeaders`, in the order written;
- Outlook tasks take To Do's names (`title`, `wellknownListName`, `displayName`);
- attachment types take Graph's names.

The token and the cookies go only to Outlook's API host, over HTTPS, directly:
`trust_env=False`, so no proxy ever sees them, and a next-page link to another host
is refused. An id is one segment of a path or refused (`_id`). Policy (levels, allowed
recipients, attendees) is NOT enforced here; that is the tool layer (mcp_tools.py).
"""

from __future__ import annotations

import contextlib
import contextvars
import logging
import re
import time
from collections.abc import Awaitable, Callable, Iterator
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

from .config import API_BASE, API_HOST, HTTP_TIMEOUT_SECONDS, REFRESH_WINDOW_SECONDS, Settings
from .tokens import LostAccess, Session, SessionStore, SignInAgain

log = logging.getLogger("lollo_outlook.client")

# A renewal that could not run (a sign-in under way, the sign-in browser busy or
# down) leaves the current token in use while it has at least this long left.
STILL_USABLE_SECONDS = 30

# The MAPI property that holds a message's transport headers, as outlook-access
# names extended properties.
HEADERS_PROPERTY = "String 0x007D"
HEADERS_EXPAND = f"SingleValueExtendedProperties($filter=PropertyId eq '{HEADERS_PROPERTY}')"
# Attachments asked for their names: more than a screen request holds (20).
MAX_LISTED_ATTACHMENTS = 100
# The most headers kept of one message, and the most characters of one.
MAX_HEADERS = 500
MAX_HEADER_CHARS = 16_384

# String values that are enumerations, whose case v2.0 writes otherwise than Graph.
_ENUM_KEYS = frozenset({"flagStatus", "status", "type", "importance", "showAs", "response"})
_BODY_TYPES = {"html": "HTML", "text": "Text"}
_ODATA_TYPE = re.compile(r"#Microsoft\.OutlookServices\.(\w+)")
_ID = re.compile(r"[A-Za-z0-9_=+-]+")
_HEADER_NAME = re.compile(r"[!-9;-~]+")
# Graph's well-known task list names, from v2.0's IsDefaultFolder.
DEFAULT_LIST, OTHER_LIST = "defaultList", "none"

Renewer = Callable[[int], Awaitable[None]]

# How long renewals took in this task, a tool call: the gate's waits give it back,
# so the call still ends within the bridge's 120 s.
_RENEWAL_SECONDS: contextvars.ContextVar[float] = contextvars.ContextVar("renewal_seconds", default=0.0)


def renewal_seconds() -> float:
    return _RENEWAL_SECONDS.get()


@contextlib.contextmanager
def counted_renewal() -> Iterator[None]:
    """Counts what a renewal takes, the wait for its turn included, for renewal_seconds()."""
    started = time.monotonic()
    try:
        yield
    finally:
        _RENEWAL_SECONDS.set(_RENEWAL_SECONDS.get() + time.monotonic() - started)


class OutlookError(Exception):
    """A non-success answer from the API that is not an auth failure."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class BadId(OutlookError):
    """An id from a tool's argument that can't be one of Outlook's."""

    def __init__(self) -> None:
        super().__init__(400, "that is not an id Outlook gives; use one from a list or search")


def _id(value: Any) -> str:
    """An id as one segment of a path. Outlook's are URL-safe base64, and its folder
    names (inbox, sentitems) are letters. Anything else is refused before a request:
    `../messages/x` as an event's id would reach mail under the calendar's level."""
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise BadId()
    return quote(value, safe="")


# ── Graph's names on the way in, v2.0's on the way out ──────────────────────


def _lower_first(key: str) -> str:
    return key[:1].lower() + key[1:]


def _upper_first(key: str) -> str:
    return key[:1].upper() + key[1:]


def from_api(value: Any, key: str = "") -> Any:
    """An answer of v2.0 with Graph's names: keys and enumerations lowered first."""
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            if not isinstance(k, str):
                continue
            if k == "@odata.type" and isinstance(v, str):
                out[k] = _ODATA_TYPE.sub(lambda m: f"#microsoft.graph.{_lower_first(m[1])}", v)
            elif k.startswith("@"):
                out[k] = v
            else:
                name = _lower_first(k)
                out[name] = from_api(v, name)
        return out
    if isinstance(value, list):
        return [from_api(v, key) for v in value]
    if isinstance(value, str):
        if key == "contentType" and value in _BODY_TYPES.values():
            return value.lower()
        if key in _ENUM_KEYS:
            return _lower_first(value)
    return value


def to_api(value: Any, key: str = "") -> Any:
    """A request body with Graph's names, as v2.0 takes it."""
    if isinstance(value, dict):
        return {k if k.startswith("@") else _upper_first(k): to_api(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [to_api(v, key) for v in value]
    if isinstance(value, str):
        if key == "contentType" and value.lower() in _BODY_TYPES:
            return _BODY_TYPES[value.lower()]
        if key in _ENUM_KEYS:
            return _upper_first(value)
    return value


def parse_headers(block: Any) -> list[dict[str, str]]:
    """A raw header block as `internetMessageHeaders`: [{name, value}] in the order
    written, folded lines joined. A line that is neither a header nor a continuation
    is left out; nothing raises."""
    if not isinstance(block, str):
        return []
    out: list[dict[str, str]] = []
    for line in block.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if not line.strip():
            if out:
                break  # the end of the headers
            continue
        if line[0] in " \t":
            if out and len(out[-1]["value"]) < MAX_HEADER_CHARS:
                out[-1]["value"] = (out[-1]["value"] + " " + line.strip())[:MAX_HEADER_CHARS]
            continue
        name, colon, value = line.partition(":")
        if colon and _HEADER_NAME.fullmatch(name):
            if len(out) >= MAX_HEADERS:
                break
            out.append({"name": name, "value": value.strip()[:MAX_HEADER_CHARS]})
    return out


def _with_headers(message: Any) -> Any:
    """A message whose extended properties were asked for, with its headers."""
    if not isinstance(message, dict):
        return message
    properties = message.pop("singleValueExtendedProperties", None)
    block = None
    for prop in properties if isinstance(properties, list) else []:
        if isinstance(prop, dict) and str(prop.get("propertyId", "")).lower().replace("0x00", "0x") == "string 0x7d":
            block = prop.get("value")
    return {**message, "internetMessageHeaders": parse_headers(block)}


def _task(task: Any) -> Any:
    """An Outlook task under To Do's names."""
    if isinstance(task, dict) and "subject" in task:
        task = {**task, "title": task["subject"]}
        del task["subject"]
    return task


def _task_out(task: dict[str, Any]) -> dict[str, Any]:
    return {("subject" if k == "title" else k): v for k, v in task.items()}


def _task_list(folder: Any) -> Any:
    if not isinstance(folder, dict):
        return folder
    return {
        "id": folder.get("id"),
        "displayName": folder.get("name"),
        "wellknownListName": DEFAULT_LIST if folder.get("isDefaultFolder") is True else OTHER_LIST,
    }


def _values(data: Any) -> list[Any]:
    value = data.get("value") if isinstance(data, dict) else None
    return value if isinstance(value, list) else []


def _mapped(data: Any, each: Callable[[Any], Any]) -> Any:
    if isinstance(data, dict) and isinstance(data.get("value"), list):
        return {**data, "value": [each(v) for v in data["value"]]}
    return data


def _on_api_host(url: str) -> bool:
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return parts.scheme == "https" and parts.hostname == API_HOST and parts.port in (None, 443)


def _cookie_matches(domain: str) -> bool:
    """The cookies sent with an API call: those of Outlook's own host, as outlook-access
    sends them. Microsoft's sign-in cookies stay for the sign-in browser."""
    return domain.lower().lstrip(".") == API_HOST


class OutlookClient:
    def __init__(self, settings: Settings, store: SessionStore, http: httpx.AsyncClient | None = None):
        self._settings = settings
        self._store = store
        self._renewer: Renewer | None = None
        # trust_env=False: the sidecar is never given a proxy, and the token must
        # never pass through one (outlook/README.md). Calls go straight to Microsoft.
        self._http = http or httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS, trust_env=False)

    def use_renewer(self, renewer: Renewer) -> None:
        """How a token near its end is renewed (signin.py), by connection number."""
        self._renewer = renewer

    async def aclose(self) -> None:
        await self._http.aclose()

    # -- the token ---------------------------------------------------------

    async def _renew(self, connection: int) -> Session:
        if self._renewer is None:
            raise LostAccess("the sign-in has ended; sign in again on the Outlook page")
        with counted_renewal():
            await self._renewer(connection)
        session = self._store.session
        if session is None or connection != self._store.connection:
            raise LostAccess("the connection changed; try again")
        return session

    async def _session(self) -> Session:
        session = self._store.session
        if session is None:
            raise LostAccess("not connected")
        if self._store.needs_refresh(REFRESH_WINDOW_SECONDS):
            try:
                return await self._renew(self._store.connection)
            except SignInAgain:
                raise  # Microsoft asks for the person: say so now
            except LostAccess as error:
                current = self._store.session
                if current is None or current is not session or current.expires_at - time.time() < STILL_USABLE_SECONDS:
                    raise
                log.info("the token was not renewed (%s); it is used while it lasts", error)
        return session

    # -- transport --------------------------------------------------------

    @staticmethod
    def _headers(session: Session, anchor: str | None) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {session.token}",
            "X-AnchorMailbox": anchor or session.anchor,
            "Accept": "application/json",
        }
        cookies = "; ".join(f"{c['name']}={c['value']}" for c in session.cookies if _cookie_matches(c["domain"]))
        if cookies:
            headers["Cookie"] = cookies
        return headers

    async def _send(
        self, method: str, url: str, *, params: Any = None, json: Any = None, anchor: str | None = None
    ) -> Any:
        if not _on_api_host(url):
            # The token never leaves for another host, a next-page link included.
            raise OutlookError(502, "Outlook answered with a link to another host; it was not followed")
        connection = self._store.connection
        session = await self._session()
        body = to_api(json) if json is not None else None
        response = await self._http.request(
            method, url, params=params, json=body, headers=self._headers(session, anchor)
        )
        if response.status_code == 401:
            if connection != self._store.connection:
                # A request made for one mailbox is never repeated in another.
                raise LostAccess("the connection changed; try again")
            session = await self._renew(connection)
            response = await self._http.request(
                method, url, params=params, json=body, headers=self._headers(session, anchor)
            )
            if response.status_code == 401:
                raise LostAccess("Outlook refused the saved sign-in; sign in again on the Outlook page")
        if response.status_code >= 400:
            raise OutlookError(response.status_code, _api_error(response))
        if response.status_code == 204 or not response.content:
            return None
        try:
            return from_api(response.json())
        except ValueError as error:
            raise OutlookError(502, "Outlook answered with something that is not JSON") from error

    async def _request(
        self, method: str, path: str, *, params: Any = None, json: Any = None, mailbox: str | None = None
    ) -> Any:
        anchor = f"SMTP:{mailbox}" if mailbox else None
        return await self._send(method, f"{API_BASE}{path}", params=params, json=json, anchor=anchor)

    async def _get_pages(
        self, path: str, params: dict[str, Any], cap: int, mailbox: str | None = None
    ) -> list[dict[str, Any]]:
        """Follow @odata.nextLink, on the API's host only, gathering up to `cap` items."""
        data = await self._request("GET", path, params=params, mailbox=mailbox)
        collected = list(_values(data))
        next_url = data.get("@odata.nextLink") if isinstance(data, dict) else None
        while isinstance(next_url, str) and len(collected) < cap:
            page = await self._send("GET", next_url, anchor=f"SMTP:{mailbox}" if mailbox else None)
            if not isinstance(page, dict):
                break
            collected.extend(_values(page))
            next_url = page.get("@odata.nextLink")
        return [item for item in collected[:cap] if isinstance(item, dict)]

    @staticmethod
    def _root(mailbox: str | None) -> str:
        """`/me` for the connected account, `/users/<address>` for a shared mailbox."""
        return f"/users/{quote(mailbox)}" if mailbox else "/me"

    # -- mail -------------------------------------------------------------

    async def list_folders(self, mailbox: str | None = None) -> Any:
        return await self._request("GET", f"{self._root(mailbox)}/MailFolders", params={"$top": 100}, mailbox=mailbox)

    async def list_messages(
        self,
        folder: str | None,
        top: int,
        mailbox: str | None = None,
        headers: bool = False,
        since: datetime | None = None,
        before: datetime | None = None,
    ) -> Any:
        """Newest first. `since` (kept) and `before` (left out) are aware datetimes;
        the filter is written from them alone, never from an agent's text. Exchange
        wants the property it orders by in the filter too: here it is the same one."""
        base = self._root(mailbox)
        path = f"{base}/MailFolders/{_id(folder)}/messages" if folder else f"{base}/messages"
        params: dict[str, Any] = {"$top": top, "$orderby": "ReceivedDateTime desc", **_expanded(headers)}
        bounds = [f"ReceivedDateTime ge {_odata_time(since)}"] if since else []
        bounds += [f"ReceivedDateTime lt {_odata_time(before)}"] if before else []
        if bounds:
            params["$filter"] = " and ".join(bounds)
        return _with_all_headers(await self._request("GET", path, params=params, mailbox=mailbox), headers)

    async def search_messages(
        self, query: str, top: int, mailbox: str | None = None, headers: bool = False
    ) -> Any:
        # The query is wrapped in an OData $search phrase: "<query>". A double quote
        # or backslash in it would break out of (or malform) that phrase, so drop
        # them. Everything else is treated as search words, which is the intent.
        safe = query.replace("\\", " ").replace('"', " ").strip()
        params = {"$search": f'"{safe}"', "$top": top, **_expanded(headers)}
        data = await self._request("GET", f"{self._root(mailbox)}/messages", params=params, mailbox=mailbox)
        return _with_all_headers(data, headers)

    async def next_messages(self, link: str, mailbox: str | None = None, headers: bool = False) -> Any:
        """The page of a list or search that an earlier answer's @odata.nextLink names,
        asked for as given: Microsoft says not to take such a link apart. `mailbox` and
        `headers` are what the first page was asked for with."""
        page = await self._send("GET", link, anchor=f"SMTP:{mailbox}" if mailbox else None)
        return _with_all_headers(page, headers)

    async def get_message(self, message_id: str, mailbox: str | None = None, headers: bool = False) -> Any:
        path = f"{self._root(mailbox)}/messages/{_id(message_id)}"
        message = await self._request("GET", path, params=_expanded(headers) or None, mailbox=mailbox)
        return _with_headers(message) if headers else message

    async def attachment_names(self, message_id: str, mailbox: str | None = None) -> list[dict[str, Any]]:
        """The attachments' names and types, without their content."""
        params = {"$select": "Id,Name,ContentType,Size", "$top": MAX_LISTED_ATTACHMENTS}
        path = f"{self._root(mailbox)}/messages/{_id(message_id)}/attachments"
        data = await self._request("GET", path, params=params, mailbox=mailbox)
        return [row for row in _values(data) if isinstance(row, dict)]

    async def list_attachments(self, message_id: str, mailbox: str | None = None) -> Any:
        params = {"$select": "Id,Name,ContentType,Size"}
        path = f"{self._root(mailbox)}/messages/{_id(message_id)}/attachments"
        return await self._request("GET", path, params=params, mailbox=mailbox)

    async def attachment_size(self, message_id: str, attachment_id: str, mailbox: str | None = None) -> Any:
        """One attachment's size as Outlook gives it, without its content."""
        path = f"{self._root(mailbox)}/messages/{_id(message_id)}/attachments/{_id(attachment_id)}"
        found = await self._request("GET", path, params={"$select": "Id,Name,ContentType,Size"}, mailbox=mailbox)
        return found.get("size") if isinstance(found, dict) else None

    async def get_attachment(self, message_id: str, attachment_id: str, mailbox: str | None = None) -> Any:
        path = f"{self._root(mailbox)}/messages/{_id(message_id)}/attachments/{_id(attachment_id)}"
        return await self._request("GET", path, mailbox=mailbox)

    async def patch_message(self, message_id: str, body: dict[str, Any]) -> Any:
        return await self._request("PATCH", f"/me/messages/{_id(message_id)}", json=body)

    async def move_message(self, message_id: str, destination_id: str) -> Any:
        return await self._request(
            "POST", f"/me/messages/{_id(message_id)}/move", json={"destinationId": destination_id}
        )

    async def create_draft(self, message: dict[str, Any]) -> Any:
        return await self._request("POST", "/me/messages", json=message)

    async def create_reply_draft(self, message_id: str, reply_all: bool, comment: str) -> Any:
        action = "createreplyall" if reply_all else "createreply"
        return await self._request("POST", f"/me/messages/{_id(message_id)}/{action}", json={"comment": comment})

    async def create_forward_draft(self, message_id: str, to_recipients: list[dict[str, Any]], comment: str) -> Any:
        body = {"comment": comment, "toRecipients": to_recipients}
        return await self._request("POST", f"/me/messages/{_id(message_id)}/createforward", json=body)

    async def send_draft(self, message_id: str) -> Any:
        return await self._request("POST", f"/me/messages/{_id(message_id)}/send")

    # -- calendar ---------------------------------------------------------

    async def calendar_view(self, start: str, end: str, top: int) -> Any:
        params = {"startDateTime": start, "endDateTime": end, "$top": top, "$orderby": "Start/DateTime"}
        return await self._request("GET", "/me/calendarview", params=params)

    async def calendar_view_all(self, start: str, end: str, cap: int) -> list[dict[str, Any]]:
        """Every event in the window, following paging up to `cap` (for free/busy)."""
        params = {"startDateTime": start, "endDateTime": end, "$top": 100, "$orderby": "Start/DateTime"}
        return await self._get_pages("/me/calendarview", params, cap)

    async def get_event(self, event_id: str) -> Any:
        return await self._request("GET", f"/me/events/{_id(event_id)}")

    async def create_event(self, event: dict[str, Any]) -> Any:
        return await self._request("POST", "/me/events", json=event)

    async def update_event(self, event_id: str, patch: dict[str, Any]) -> Any:
        return await self._request("PATCH", f"/me/events/{_id(event_id)}", json=patch)

    async def delete_event(self, event_id: str) -> Any:
        return await self._request("DELETE", f"/me/events/{_id(event_id)}")

    async def respond_event(self, event_id: str, response: str, comment: str) -> Any:
        # response in {accept, decline, tentativelyAccept}; v2.0's paths are lowercase.
        body = {"comment": comment, "sendResponse": True}
        return await self._request("POST", f"/me/events/{_id(event_id)}/{response.lower()}", json=body)

    # -- tasks (Outlook tasks, under To Do's names) -------------------------

    async def list_task_lists(self) -> Any:
        return _mapped(await self._request("GET", "/me/taskfolders", params={"$top": 50}), _task_list)

    async def all_task_lists(self) -> list[dict[str, Any]]:
        rows = await self._get_pages("/me/taskfolders", {"$top": 100}, 1000)
        return [_task_list(row) for row in rows]

    async def default_task_list(self) -> str:
        lists = [item for item in _values(await self.list_task_lists()) if isinstance(item, dict)]
        for item in lists:
            if item.get("wellknownListName") == DEFAULT_LIST:
                return str(item.get("id"))
        if lists:
            return str(lists[0].get("id"))
        raise OutlookError(404, "no task folder found")

    async def list_tasks(self, list_id: str, top: int) -> Any:
        data = await self._request("GET", f"/me/taskfolders/{_id(list_id)}/tasks", params={"$top": top})
        return _mapped(data, _task)

    async def get_task(self, list_id: str, task_id: str) -> Any:
        # A task's id names it in every folder.
        return _task(await self._request("GET", f"/me/tasks/{_id(task_id)}"))

    async def create_task(self, list_id: str, task: dict[str, Any]) -> Any:
        created = await self._request("POST", f"/me/taskfolders/{_id(list_id)}/tasks", json=_task_out(task))
        return _task(created)

    async def update_task(self, list_id: str, task_id: str, patch: dict[str, Any]) -> Any:
        return _task(await self._request("PATCH", f"/me/tasks/{_id(task_id)}", json=_task_out(patch)))

    async def delete_task(self, list_id: str, task_id: str) -> Any:
        return await self._request("DELETE", f"/me/tasks/{_id(task_id)}")


def _odata_time(moment: datetime) -> str:
    """An OData DateTimeOffset literal in UTC, to the second: 2026-12-01T00:00:00Z."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    m = moment.astimezone(UTC)
    # Not strftime: its %Y is not padded to four digits on every platform.
    return f"{m.year:04d}-{m.month:02d}-{m.day:02d}T{m.hour:02d}:{m.minute:02d}:{m.second:02d}Z"


def _expanded(headers: bool) -> dict[str, str]:
    return {"$expand": HEADERS_EXPAND} if headers else {}


def _with_all_headers(data: Any, headers: bool) -> Any:
    return _mapped(data, _with_headers) if headers else data


def _api_error(response: httpx.Response) -> str:
    """A short, safe message from an error body: never the token."""
    try:
        data = response.json()
        error = data.get("error") if isinstance(data, dict) else None
        if isinstance(error, dict):
            message = error.get("message") or error.get("Message")
            if isinstance(message, str) and message:
                return message[:300]
    except (ValueError, httpx.HTTPError):
        pass
    return f"Outlook returned HTTP {response.status_code}"
