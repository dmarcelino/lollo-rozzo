"""SharePoint's classic REST API, read only (openspec sharepoint-read-only, D5, D8-D10).

One method sends (`_send`), and it sends GET: a write would also need a request digest,
which only a POST gives. A request goes straight to one of the person's two hosts over
HTTPS: no proxy, no redirect followed, and only the cookies whose own domain and path
cover the address. What an answer means is D5's table:

| Answer                                              | Meaning                             |
|-----------------------------------------------------|-------------------------------------|
| 401, or a redirect to a sign-in page                | expired: renew once, ask once more  |
| any other redirect                                  | an error, not followed              |
| 403                                                 | no access; expired when the host does not know the session either |
| 404, or Exists: false                               | not found                           |
| 429, 503                                            | an error with SharePoint's wait     |

What it returns is ready for a tool: names on one line without invisible characters,
paths as SharePoint gave them. Whether a site is listed is NOT decided here; that is the
tool layer (sharepoint_tools.py). Nothing here logs an address, a name or text.

The API's forms and the sign-in pages are ported from sharepoint-access (MIT;
NOTICE-sharepoint-access.txt).
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import quote, urljoin, urlsplit

import httpx
from lollo_common.text import one_line

from .config import MAX_SHAREPOINT_FILE_BYTES, SHAREPOINT_HTTP_SECONDS
from .levels import site_of
from .outlook_client import counted_renewal
from .sharepoint_paths import Place, document_url, file_url, folder_url, host_of, web_url
from .sharepoint_session import Cookies, SharepointSession
from .signin import SHAREPOINT_AGAIN, SigninError, covers
from .signinhosts import under
from .tokens import LostAccess, SessionStore, SignInAgain

log = logging.getLogger("lollo_outlook.sharepoint")

# Where Microsoft asks for a sign-in, and SharePoint's own pages that lead there.
SIGN_IN_HOSTS = ("microsoftonline.com", "login.microsoft.com", "login.windows.net", "login.live.com")
SIGN_IN_PATHS = ("/_forms/default.aspx", "/_layouts/15/authenticate.aspx")

MAX_NAME = 400
# An answer of names and numbers, and one page's content as SharePoint sends it: JSON,
# which writes some characters as six.
MAX_JSON_BYTES = 4 * 1024 * 1024
MAX_PAGE_CHARS = 1024 * 1024
# Folders and files a listing gives of each, libraries of a site.
MAX_ENTRIES = 200
MAX_WAIT_SECONDS = 86_400
# Pages read at once: each may hold MAX_JSON_BYTES.
PAGES_AT_ONCE = 2
MAX_WEBS = 1000  # libraries of lower sites remembered
MAX_SITES_ASKED = 10  # listed sites asked whose session it is, when the root site refuses
REFUSED_EVERYWHERE = (
    "SharePoint did not accept the sign-in, or your account may open neither your company's main site nor "
    "a site you listed. List a site you can open first, then sign in to SharePoint again."
)
_FIELD = re.compile(rb'"(?:CanvasContent1|WikiField)"\s*:\s*"')

Renewer = Callable[[str, int, Any], Awaitable[None]]


class SharepointError(Exception):
    """An answer that is not what was asked for; the message is for the agent."""


class NotFound(SharepointError):
    pass


class NoAccess(SharepointError):
    pass


class TooLarge(SharepointError):
    pass


class _BadRequest(SharepointError):
    """400: also a list without the field asked for."""


class _Expired(Exception):
    """The host does not take the session any more."""


@dataclass(frozen=True)
class Entry:
    """A file, a folder, a library or a search result: its name cleaned, its path not."""

    name: str
    path: str
    size: int | None = None
    modified: str = ""


@dataclass(frozen=True)
class PageSource:
    title: str
    modified: str
    markup: str
    cut: bool  # the page's end is missing


@dataclass(frozen=True)
class Hit:
    """A search result on the person's hosts, not yet checked against the list."""

    host: str
    entry: Entry


class SharepointClient:
    def __init__(
        self,
        store: SessionStore,
        session: SharepointSession,
        http: httpx.AsyncClient | None = None,
        sites: Callable[[], tuple[str, ...]] = tuple,
    ):
        self._store = store
        self._sites = sites  # the person's list, as it is when it is asked
        self._session = session
        self._renewer: Renewer | None = None
        self._asks_person: Callable[[str], bool] = lambda host: False
        # As for Outlook: never a proxy, and a redirect is never followed.
        self._http = http or httpx.AsyncClient(trust_env=False, follow_redirects=False)
        self._pages = asyncio.Semaphore(PAGES_AT_ONCE)
        # The site below a listed one that a library was listed from, by the library's
        # host and path: the path alone does not say, and only that site has its files.
        self._webs: dict[tuple[str, str], str] = {}

    def use_renewer(self, renewer: Renewer, asks_person: Callable[[str], bool]) -> None:
        """How an expired host is renewed (signin.py), and whether Microsoft already said
        that only the person can."""
        self._renewer = renewer
        self._asks_person = asks_person

    async def aclose(self) -> None:
        await self._http.aclose()

    # -- sending ------------------------------------------------------------

    @asynccontextmanager
    async def _send(self, host: str, url: str, cookies: Cookies) -> AsyncIterator[httpx.Response]:
        """The one request there is. Built here and not by the client, so that nothing a
        client adds or remembers (its cookies) goes with it."""
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.netloc != host or host not in self._session.hosts:
            raise SharepointError("that address is not on the user's SharePoint")
        headers = {
            "accept": "application/json;odata=nometadata",
            # So that what is counted while it arrives is what is kept.
            "accept-encoding": "identity",
            "cookie": "; ".join(f"{c['name']}={c['value']}" for c in cookies if _covers(c, host, parts.path)),
        }
        timeout = httpx.Timeout(SHAREPOINT_HTTP_SECONDS).as_dict()
        request = httpx.Request("GET", url, headers=headers, extensions={"timeout": timeout})
        try:
            response = await self._http.send(request, stream=True, follow_redirects=False)
            try:
                yield response
            finally:
                await response.aclose()
        except (httpx.HTTPError, httpx.InvalidURL) as error:
            log.info("SharePoint could not be reached: %s", type(error).__name__)
            raise SharepointError("SharePoint could not be reached, or did not answer in time") from None

    async def _once(self, host: str, url: str, cookies: Cookies, limit: int, cut: bool = False) -> tuple[bytes, bool]:
        """One request's body, and whether it was longer than `limit`: TooLarge then,
        unless `cut` says its start is enough."""
        async with self._send(host, url, cookies) as response:
            status = response.status_code
            if status != 403:
                _check(host, url, response)
                return await _body(response, limit, cut)
        if await self._knows(host, cookies):
            raise NoAccess("the user has no access to this in SharePoint")
        raise _Expired

    async def _knows(self, host: str, cookies: Cookies) -> bool:
        """Whether the host still takes the session, after a 403."""
        try:
            return await self._login_name(host, cookies) is not None
        except _Expired:
            return False

    async def whoami(self, host: str, cookies: Cookies) -> str:
        """The login name SharePoint knows these cookies as (sharepoint_session.py)."""
        try:
            name = await self._login_name(host, cookies)
        except _Expired:
            raise SigninError("SharePoint did not accept the new sign-in.") from None
        except SharepointError as error:
            raise SigninError(f"SharePoint could not say whose sign-in this is: {error}.") from None
        if name is None:
            raise SigninError(REFUSED_EVERYWHERE)
        return name

    async def _login_name(self, host: str, cookies: Cookies) -> str | None:
        """Whose session the host says this is. A 403 may be a session it doesn't know, or
        a person who may not open that site: so not only the host's root site is asked, but
        then the person's listed ones, until one answers. None when all refuse."""
        listed = [site for site in self._sites() if host_of(site, self._session.hosts[0]) == host]
        for web in ("", *listed[:MAX_SITES_ASKED]):
            url = f"{web_url(host, web)}/currentuser?$select=LoginName"
            async with self._send(host, url, cookies) as response:
                if response.status_code == 403 or (web and response.status_code == 404):
                    continue
                _check(host, url, response)
                body, _ = await _body(response, MAX_JSON_BYTES)
            return _text(_json(body).get("LoginName"))
        return None

    async def _get(self, host: str, url: str, limit: int = MAX_JSON_BYTES, cut: bool = False) -> tuple[bytes, bool]:
        """A request with the kept session: renewed once when the host says it expired."""
        connection, cookies = self._store.connection, self._session.cookies(host)
        if cookies is None:
            raise LostAccess(self._session.why(host) or "it has not been signed in to")
        if self._asks_person(host):
            raise SignInAgain(SHAREPOINT_AGAIN)
        try:
            return await self._once(host, url, cookies, limit, cut)
        except _Expired:
            pass
        if self._renewer is None:
            raise SignInAgain(SHAREPOINT_AGAIN)
        with counted_renewal():
            await self._renewer(host, connection, cookies)
        cookies = self._session.cookies(host)
        if cookies is None or connection != self._store.connection:
            raise LostAccess("the connection changed; try again")
        try:
            return await self._once(host, url, cookies, limit, cut)
        except _Expired:
            raise SharepointError("SharePoint refused the request again after a new sign-in; try again later") from None

    async def _data(self, host: str, url: str) -> dict[str, Any]:
        return _json((await self._get(host, url))[0])

    # -- sites, libraries, folders --------------------------------------------

    async def site_title(self, host: str, site: str) -> str:
        return one_line((await self._data(host, f"{web_url(host, site)}?$select=Title")).get("Title"), MAX_NAME)

    async def libraries(self, host: str, site: str) -> tuple[list[Entry], bool]:
        """A site's document libraries that people see, and whether there are more."""
        data = await self._data(
            host,
            f"{web_url(host, site)}/lists?$select=Title,BaseType,Hidden,IsCatalog,LastItemModifiedDate,"
            "RootFolder/ServerRelativeUrl&$expand=RootFolder"
            f"&$filter=Hidden%20eq%20false%20and%20BaseType%20eq%201&$top={MAX_ENTRIES + 1}",
        )
        rows = _values(data)
        found = [
            Entry(one_line(row.get("Title"), MAX_NAME), path, None, _date(row.get("LastItemModifiedDate")))
            for row in rows
            # Asked for above, and checked here too.
            if row.get("Hidden") is False and row.get("BaseType") == 1 and row.get("IsCatalog") is not True
            if (path := _text(_dict(row.get("RootFolder")).get("ServerRelativeUrl")))
        ]
        if site != site_of(site):
            for entry in found[:MAX_ENTRIES]:
                if entry.path.lower().startswith(site.lower() + "/"):
                    self._webs.pop((host, entry.path.lower()), None)  # to the end: the oldest go first
                    self._webs[host, entry.path.lower()] = site
            while len(self._webs) > MAX_WEBS:
                del self._webs[next(iter(self._webs))]
        return found[:MAX_ENTRIES], len(rows) > MAX_ENTRIES

    def _web(self, place: Place) -> str:
        """The site a path is asked on: the one its library was listed from, else what
        the path says. Only which site is asked, never what may be read."""
        library = place.path.lower() if place.web == place.site else ""
        while library:
            if web := self._webs.get((place.host, library)):
                return web
            library = library.rpartition("/")[0]
        return place.web

    async def folder(self, place: Place) -> tuple[list[Entry], list[Entry], bool]:
        """A folder's subfolders and files, and whether either list was cut."""
        base = folder_url(place.host, self._web(place), place.path)
        # First: SharePoint lists a folder that does not exist as empty.
        if (await self._data(place.host, f"{base}?$select=Exists")).get("Exists") is not True:
            raise NotFound("the folder was not found")
        top = f"$top={MAX_ENTRIES + 1}"
        folders = _values(
            await self._data(place.host, f"{base}/Folders?$select=Name,ServerRelativeUrl,TimeLastModified&{top}")
        )
        files = _values(
            await self._data(place.host, f"{base}/Files?$select=Name,ServerRelativeUrl,Length,TimeLastModified&{top}")
        )
        cut = len(folders) > MAX_ENTRIES or len(files) > MAX_ENTRIES
        return [_entry(f) for f in folders[:MAX_ENTRIES]], [_entry(f) for f in files[:MAX_ENTRIES]], cut

    # -- one file ---------------------------------------------------------------

    async def path_of(self, place: Place) -> str:
        """The path of a document known by its id."""
        url = f"{document_url(place.host, place.web, place.document)}?$select=ServerRelativeUrl"
        path = _text((await self._data(place.host, url)).get("ServerRelativeUrl"))
        if not path:
            raise NotFound("the document was not found")
        return path

    async def about(self, place: Place) -> Entry:
        data = await self._data(
            place.host,
            f"{file_url(place.host, self._web(place), place.path)}?$select=Exists,Name,ServerRelativeUrl,Length,TimeLastModified",
        )
        if data.get("Exists") is False or not _text(data.get("ServerRelativeUrl")):
            raise NotFound("the document was not found")
        return _entry(data)

    async def content(self, place: Place) -> bytes:
        """A file's bytes, all of them or TooLarge, whatever size SharePoint stated."""
        url = f"{file_url(place.host, self._web(place), place.path)}/$value"
        return (await self._get(place.host, url, MAX_SHAREPOINT_FILE_BYTES))[0]

    async def page(self, place: Place) -> PageSource:
        """A page's title and its content's markup, at most MAX_PAGE_CHARS of it."""
        about = await self.about(place)
        item = f"{file_url(place.host, self._web(place), place.path)}/ListItemAllFields"
        async with self._pages:
            title = one_line(_text((await self._data(place.host, f"{item}?$select=Title")).get("Title")), MAX_NAME)
            markup, cut = "", False
            # A modern page's content, else a wiki page's. A library that has no such
            # field answers 400.
            for name in ("CanvasContent1", "WikiField"):
                try:
                    body, long = await self._get(place.host, f"{item}?$select={name}", cut=True)
                except _BadRequest:
                    continue
                markup, cut = _field(body, name, long)
                if markup.strip():
                    break
        return PageSource(title or about.name, about.modified, markup[:MAX_PAGE_CHARS], cut or len(markup) > MAX_PAGE_CHARS)

    # -- search ------------------------------------------------------------------

    async def search(self, host: str, query: str, start: int, rows: int) -> tuple[list[Hit | None], bool]:
        """One page of results from row `start`, and whether SharePoint may have more.
        A row that is on neither host is None, so that rows can be counted."""
        text = quote(query.replace("'", "''"), safe="")
        data = await self._data(
            host,
            f"https://{host}/_api/search/query?querytext=%27{text}%27"
            "&selectproperties=%27Title,Path,Size,LastModifiedTime%27"
            f"&startrow={start}&rowlimit={rows}&trimduplicates=false&enablequeryrules=false",
        )
        table = data
        for key in ("PrimaryQueryResult", "RelevantResults", "Table"):
            table = _dict(table.get(key))
        found = table.get("Rows")
        hits = [self._hit(_cells(row)) for row in found if isinstance(row, dict)] if isinstance(found, list) else []
        return hits, len(hits) >= rows

    def _hit(self, cells: dict[str, str]) -> Hit | None:
        # A result's address holds its path as it is, not percent-encoded.
        scheme, _, rest = cells.get("Path", "").partition("://")
        host, slash, path = rest.partition("/")
        if scheme.lower() != "https" or host.lower() not in self._session.hosts or not slash:
            return None
        path = "/" + path
        name = one_line(cells.get("Title"), MAX_NAME) or one_line(path.rpartition("/")[2], MAX_NAME)
        return Hit(host.lower(), Entry(name, path, _number(cells.get("Size")), _date(cells.get("LastModifiedTime"))))


# ── what an answer means ─────────────────────────────────────────────────────


def _check(host: str, url: str, response: httpx.Response) -> None:
    """Raises for every answer but a success; 403 is the caller's."""
    status = response.status_code
    if status == 401 or (300 <= status < 400 and _is_sign_in(host, url, response.headers.get("location", ""))):
        raise _Expired
    if 300 <= status < 400:
        raise SharepointError("SharePoint sent the request elsewhere, which is not followed")
    if status == 404:
        raise NotFound("it was not found in SharePoint")
    if status in (429, 503):
        raise SharepointError(f"SharePoint asks to slow down; {_wait(response.headers.get('retry-after', ''))}")
    if status == 400:
        raise _BadRequest("SharePoint did not understand the request (HTTP 400)")
    if status != 200:
        raise SharepointError(f"SharePoint error (HTTP {status})")


def _is_sign_in(host: str, url: str, location: str) -> bool:
    try:
        to = urlsplit(urljoin(url, location))
        name = (to.hostname or "").lower()
    except ValueError:
        return False
    return under(name, SIGN_IN_HOSTS) or (name == host and to.path.lower().endswith(SIGN_IN_PATHS))


def _wait(retry_after: str) -> str:
    seconds = 0.0
    if re.fullmatch(r"[0-9]{1,6}", retry_after.strip()):
        seconds = int(retry_after)
    else:
        try:
            seconds = parsedate_to_datetime(retry_after).timestamp() - time.time()
        except (ValueError, TypeError, OverflowError):
            pass
    if seconds <= 0:
        return "try again in a few minutes"
    return f"try again in {min(MAX_WAIT_SECONDS, round(seconds))} seconds"


async def _body(response: httpx.Response, limit: int, cut: bool = False) -> tuple[bytes, bool]:
    if response.headers.get("content-encoding", "identity").lower() != "identity":
        raise SharepointError("SharePoint's answer was in a form that was not asked for")
    length = response.headers.get("content-length", "")
    if not cut and length.isascii() and length.isdigit() and int(length) > limit:
        raise TooLarge(_too_large(limit))
    got = bytearray()
    async for chunk in response.aiter_bytes():
        room = limit - len(got)
        if len(chunk) > room:
            if not cut:
                raise TooLarge(_too_large(limit))
            got += chunk[:room]
            return bytes(got), True
        got += chunk
    return bytes(got), False


def _too_large(limit: int) -> str:
    return f"it is larger than the {limit // (1024 * 1024)} MB limit"


def _covers(cookie: dict[str, Any], host: str, path: str) -> bool:
    """Whether a browser would send the cookie with this address."""
    expires = cookie.get("expires")
    if isinstance(expires, (int, float)) and 0 < expires <= time.time():
        return False
    own = str(cookie.get("path") or "/")
    return covers(str(cookie["domain"]), host) and (
        path == own or path.startswith(own if own.endswith("/") else own + "/")
    )


# ── reading its JSON ─────────────────────────────────────────────────────────


def _json(body: bytes) -> dict[str, Any]:
    try:
        data = json.loads(body)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise SharepointError("SharePoint's answer could not be read")
    return data


def _field(body: bytes, name: str, long: bool) -> tuple[str, bool]:
    """The one text field an answer was asked for. Of an answer that was cut, as much of
    it as arrived."""
    if not long:
        return _text(_json(body).get(name)), False
    start = _FIELD.search(body)
    text = body[start.end() :].decode("utf-8", "ignore") if start else ""
    # The cut may have gone through an escape, which is at most 12 characters (a pair).
    for end in range(len(text), max(-1, len(text) - 13), -1):
        try:
            return json.loads(f'"{text[:end]}"'), True
        except ValueError:
            continue
    raise SharepointError("SharePoint's answer could not be read")


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _values(data: dict[str, Any]) -> list[dict[str, Any]]:
    rows = data.get("value")
    if not isinstance(rows, list):
        raise SharepointError("SharePoint's answer could not be read")
    return [row for row in rows if isinstance(row, dict)]


def _number(value: Any) -> int | None:
    """A size: SharePoint writes a file's as text."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    return int(value) if isinstance(value, str) and re.fullmatch(r"[0-9]{1,18}", value) else None


def _date(value: Any) -> str:
    return one_line(value, 40)


def _entry(row: dict[str, Any]) -> Entry:
    path = _text(row.get("ServerRelativeUrl"))
    name = one_line(row.get("Name"), MAX_NAME) or one_line(path.rpartition("/")[2], MAX_NAME)
    return Entry(name, path, _number(row.get("Length")), _date(row.get("TimeLastModified")))


def _cells(row: dict[str, Any]) -> dict[str, str]:
    cells = row.get("Cells")
    return {
        cell["Key"]: _text(cell.get("Value"))
        for cell in (cells if isinstance(cells, list) else [])
        if isinstance(cell, dict) and isinstance(cell.get("Key"), str)
    }
