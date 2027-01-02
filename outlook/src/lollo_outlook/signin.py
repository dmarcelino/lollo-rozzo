"""Sign-in and renewal in the sign-in browser, over the DevTools protocol
(openspec outlook-rest-streamed-signin, D5).

`lollo-outlook-signin` starts Chromium for each connection (outlook/signin/). Both
flows attach to every page, popup and worker before it runs, and watch the requests
they send. The first `Authorization: Bearer` sent to one of Outlook's API prefixes
(or their `.mcas.ms` form) whose claims name an Outlook audience and an account is
the token; the browser's Microsoft cookies are taken with it, and Chromium is closed.
The capture rules are ported from outlook-access's src/auth/browser-capture.ts (MIT;
NOTICE-outlook-access.txt), which learned them on real tenants.

- A **sign-in** is the person's, on the Outlook page through the stream (stream.py).
  It ends on the token, on Cancel, or after 10 minutes, and never navigates while
  a sign-in form is on screen.
- A **renewal** has no person: it sets the kept cookies, refuses images, media and
  fonts, and opens Outlook. It stops as soon as a sign-in form shows, or after
  50 seconds in all, and then the person must sign in again.

One at a time. A tool call that needs a renewal while the person is signing in is
answered at once; one that needs it while another service is renewed waits its turn;
calls that need the same one share it.

With SharePoint on (openspec sharepoint-read-only, D4), a sign-in goes on to open the
person's two SharePoint hosts once Outlook is stored, and SharePoint has renewals of its
own. What it got is confirmed and kept by the `SharePoint` this is given
(sharepoint_session.py). Each service has its own mark for "Microsoft asked for the
person", so one never takes the other down.

With Teams or Planner on (openspec teams-read-only, D1, D2, planner-access, D1), the
Microsoft Graph token that the same Outlook page sends is kept too, one for both
(graph_session.py). It comes later than Outlook's, so mail never waits for it: a renewal for
mail keeps one only if it was there already, and Teams and Planner have renewals of their
own, which keep Outlook's token on the way.

Nothing here logs a token, a cookie, a URL's path or what the person types.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import logging
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from typing import Any, Protocol
from urllib.parse import urlsplit

from websockets.asyncio.client import ClientConnection
from websockets.asyncio.client import connect as ws_connect
from websockets.exceptions import InvalidStatus, WebSocketException

from .config import TEAMS_REST_SECONDS
from .signinhosts import GRAPH_HOST, SHAREPOINT_DOMAINS, SigninHosts, under
from .tokens import (
    ConnectError,
    LostAccess,
    Session,
    SessionStore,
    SignInAgain,
    is_sign_in_cookie,
    session_from_capture,
)

log = logging.getLogger("lollo_outlook.signin")

SIGNIN_SECONDS = 600.0
RENEW_SECONDS = 35.0
# A renewal ends within this, whatever it waits for: with the gate's waits given
# back (outlook_client.renewal_seconds) and one API call, a tool call stays within
# the bridge's 120 s.
RENEW_TOTAL_SECONDS = 50.0
# After a renewal that ran out of time, how long until a call may start another:
# each may take RENEW_TOTAL_SECONDS, and an outage ends without the person.
RENEW_RETRY_SECONDS = 300.0
CALL_SECONDS = 15.0
# How long a page may say nothing before the next of MAIL_URLS is tried.
SETTLE_SECONDS = 6.0
AFTER_SIGNIN_SECONDS = 8.0
# A sign-in at SharePoint's step whose picture nobody has open for this long gives way to
# a renewal mail needs. Longer than the page takes to load, or to load again.
UNWATCHED_SECONDS = 30.0
HOLD_POLL_SECONDS = 2.0
# How often a renewal looks whether its turn has come, and SharePoint's step whether the
# page is back.
TURN_POLL_SECONDS = 0.1
STEP_POLL_SECONDS = 0.5
# How long a sign-in waits for Graph's token once Outlook is stored. It came 13 s after
# Outlook's on a real tenant.
TEAMS_STEP_SECONDS = 30.0
MAX_GRAPH_TOKENS = 20
MAX_MESSAGE = 32 * 2**20
MAX_TRACKED = 2000

# Where Outlook on the web is opened, in turn: a tenant behind Defender for Cloud
# Apps serves it from "<host>.mcas.ms" (outlook-access, browser-capture.ts).
MAIL_URLS = (
    "https://outlook.office.com/mail/",
    "https://outlook.office365.com.mcas.ms/mail/",
    "https://outlook.office.com.mcas.ms/mail/",
    "https://outlook.cloud.microsoft/mail/",
)
API_PREFIXES = (
    "https://outlook.office.com/api/v2.0/",
    "https://outlook.office.com/ows/",
    "https://outlook.office365.com/api/v2.0/",
    "https://outlook.office365.com/ows/",
    "https://outlook.cloud.microsoft/api/v2.0/",
    "https://outlook.cloud.microsoft/ows/",
    "https://outlook.cloud.microsoft/owa/",
)
# The cookies kept with the token: Outlook's and Microsoft's sign-in hosts
# (outlook-access's COOKIE_DOMAIN_SUFFIXES), and the hosts the person allowed.
COOKIE_DOMAINS = (
    "office.com",
    "outlook.office.com",
    "outlook.office365.com",
    "cloud.microsoft",
    "outlook.cloud.microsoft",
    "login.microsoftonline.com",
    "microsoftonline.com",
)
SIGNIN_URL = re.compile(r"login\.microsoftonline\.com|login\.live\.com|/signin|certificate-checker", re.I)
SIGNIN_FORM = (
    "document.querySelector('input[type=password], input[name=loginfmt], input[type=email], "
    "[data-test-id=\"accountTile\"]') !== null"
)
# What a renewal does not load: a page with no one looking needs no pictures.
SKIPPED = ("Image", "Media", "Font")

NOT_RUNNING = (
    "The sign-in browser is not running. It does not start where Chromium's sandbox can't run: ask whoever "
    "runs your Lettuce to check lolloctl status."
)
SIGNING_IN = "The person is signing in to Outlook on the Outlook page; try again in a few minutes."
SIGN_IN_AGAIN = "The saved sign-in has expired; sign in again on the Outlook page."
RENEWAL_LATE = (
    "The saved sign-in could not be renewed in time. It is tried again after a few minutes; if this goes on, sign in "
    "again on the Outlook page."
)
BUSY = "The sign-in browser is busy; try again in a minute."
# What the lock is held for: the person's sign-in, or the renewal of a service.
PERSON, OUTLOOK, SHAREPOINT, TEAMS, PLANNER = "person", "outlook", "sharepoint", "teams", "planner"
TEAMS_AGAIN = "Microsoft asks for you: sign in to Outlook again on the Outlook page to read Teams chats."
TEAMS_CANCELLED = "The sign-in ended before Teams was connected."
PLANNER_AGAIN = "Microsoft asks for you: sign in to Outlook again on the Outlook page to use Planner."
PLANNER_CANCELLED = "The sign-in ended before Planner was connected."
AGAIN = {TEAMS: TEAMS_AGAIN, PLANNER: PLANNER_AGAIN}
CANCELLED = {TEAMS: TEAMS_CANCELLED, PLANNER: PLANNER_CANCELLED}
# SharePoint, as the page and the tools say it. The page opened on each host is the one
# sharepoint-access opens (MIT; NOTICE-sharepoint-access.txt).
SHAREPOINT_START = "https://{host}/_layouts/15/sharepoint.aspx"
SHAREPOINT_COOKIE = "FedAuth"
SHAREPOINT_AGAIN = "Microsoft asks for you: sign in to SharePoint on the Outlook page."
SHAREPOINT_SLOW = "SharePoint did not open in time."
SHAREPOINT_ELSEWHERE = "SharePoint did not open: Microsoft showed another page."
SHAREPOINT_CANCELLED = "The sign-in to SharePoint was cancelled."
SHAREPOINT_LEFT = "The sign-in to SharePoint ended: nobody had it open, and your mail needed the sign-in browser."
SHAREPOINT_DEFENDER = (
    "Your company opens SharePoint through Microsoft Defender for Cloud Apps, which isn't supported here."
)
# Microsoft's apps, where an account without SharePoint or OneDrive may end up: no
# sign-in page, so nothing there is waited for.
MICROSOFT_APPS = ("office.com", "office365.com", "office.net", "cloud.microsoft", "static.microsoft")
# The supervisor answers 409 while it is still stopping the last run's Chromium
# (up to 10 s after its SIGKILL): opening is retried for this long.
BUSY_SECONDS = 15.0
BUSY_POLL_SECONDS = 0.5
# The hosts Outlook on the web itself is served from: a sign-in page anywhere else
# (a company's own sign-in site) is never navigated away from.
OUTLOOK_HOSTS = frozenset(urlsplit(url).hostname for url in MAIL_URLS) | {"outlook.office365.com"}


def is_api(url: str) -> bool:
    """A request whose bearer is Outlook's token (outlook-access's isTargetUrlNode)."""
    if url.startswith(API_PREFIXES):
        return True
    lower = url.lower()
    try:
        host = urlsplit(lower).hostname or ""
    except ValueError:
        return False
    if host.endswith(".mcas.ms"):
        return ("outlook" in host or "office" in host) and ("/api/" in lower or "/ows/" in lower)
    return False


def is_graph(url: str) -> bool:
    return url.startswith(f"https://{GRAPH_HOST}/")


def bearer(headers: Any) -> str:
    if not isinstance(headers, dict):
        return ""
    for key, value in headers.items():
        if isinstance(key, str) and key.lower() == "authorization" and isinstance(value, str):
            if m := re.fullmatch(r"Bearer\s+(\S+)", value.strip(), re.I):
                return m[1]
    return ""


def kept_cookie(domain: str, allowed: list[str]) -> bool:
    """The cookies kept in session.enc: never SharePoint's, which have a file of their own."""
    d = domain.lower().lstrip(".")
    if under(d, SHAREPOINT_DOMAINS):
        return False
    return under(d, COOKIE_DOMAINS) or under(d, allowed)


def user_agent_metadata(agent: str) -> dict[str, Any]:
    """Client hints that agree with the user agent the supervisor gave Chromium."""
    major = (re.search(r"Chrome/(\d+)", agent) or [None, "140"])[1]
    return {
        "brands": [{"brand": "Chromium", "version": major}, {"brand": "Not=A?Brand", "version": "24"}],
        "fullVersionList": [{"brand": "Chromium", "version": f"{major}.0.0.0"}],
        "platform": "Linux",
        "platformVersion": "",
        "architecture": "x86",
        "model": "",
        "mobile": False,
    }


def refused_host(host: str) -> str:
    return (
        f"Your sign-in went to {host}, which the sign-in browser may not reach yet. If it is your company's "
        "sign-in site, allow it below, then sign in again."
    )


class SigninError(Exception):
    """A sign-in or renewal that ended without a token; the message is for the person."""


class RefusedHost(SigninError):
    """A sign-in that went to a host the sign-in browser may not reach."""

    def __init__(self, host: str):
        super().__init__(refused_host(host))
        self.host = host


class RanOut(LostAccess):
    """A renewal that had all its time and got nothing: nobody refused, so it is no
    SignInAgain. Each service says what that means for it."""


class NeedsPerson(SigninError):
    """Microsoft asked for the person, or answered as someone else: trying again
    without them does not help."""


class NoToken(SigninError):
    """Outlook's page sent no token that opens what was asked for: asking again soon finds
    none either."""


class GraphService(Protocol):
    """Teams' or Planner's side of the Graph token (graph_session.py)."""

    @property
    def name(self) -> str: ...

    @property
    def label(self) -> str: ...

    @property
    def on(self) -> bool: ...

    @property
    def token(self) -> str: ...

    @property
    def why(self) -> str: ...

    def opening(self, opening: bool) -> None: ...

    def note(self, why: str) -> None: ...


class Graph(Protocol):
    """The Graph token Teams and Planner share (graph_session.py)."""

    @property
    def services(self) -> tuple[GraphService, ...]: ...

    def take(self, connection: int, tokens: list[str], first: str = "") -> dict[str, str]:
        """Keep the one of these tokens that opens the connected services. By service: "",
        or why it isn't opened."""


class SharePoint(Protocol):
    """What SharePoint's step needs from the rest (sharepoint_session.py)."""

    @property
    def hosts(self) -> tuple[str, ...]:
        """The person's two hosts, the sites' first; none while SharePoint is off."""

    def cookies(self, host: str) -> tuple[dict[str, Any], ...] | None: ...

    async def confirm(self, host: str, cookies: list[dict[str, Any]]) -> None:
        """SigninError unless the host answers these cookies as the connected account."""

    def keep(self, connection: int, host: str, cookies: list[dict[str, Any]]) -> None:
        """Store them; LostAccess when the connection or the hosts changed meanwhile."""

    def opening(self, hosts: tuple[str, ...]) -> None: ...

    def note(self, host: str, why: str) -> None: ...


class Browser:
    """One DevTools connection through the supervisor: one Chromium."""

    def __init__(self, ws: ClientConnection):
        self._ws = ws
        self._ids = itertools.count(1)
        self._waiting: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._listeners: list[Callable[[str, dict[str, Any], str | None], None]] = []
        self.closed: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        self._reader = asyncio.create_task(self._read())

    @classmethod
    async def open(cls, url: str, secret: str, purpose: str) -> Browser:
        until = time.monotonic() + BUSY_SECONDS
        while True:
            try:
                ws = await ws_connect(
                    f"{url}/{secret}?for={purpose}",
                    max_size=MAX_MESSAGE,
                    compression=None,
                    proxy=None,
                    open_timeout=CALL_SECONDS,
                    ping_interval=None,
                )
            except InvalidStatus as error:
                if error.response.status_code != 409:
                    log.warning("the sign-in browser answered %d", error.response.status_code)
                    raise SigninError(NOT_RUNNING) from None
                if time.monotonic() >= until:
                    raise SigninError(BUSY) from None
                await asyncio.sleep(BUSY_POLL_SECONDS)  # still stopping the last Chromium
                continue
            except (OSError, TimeoutError, WebSocketException) as error:
                log.warning("the sign-in browser could not be reached (%s)", type(error).__name__)
                raise SigninError(NOT_RUNNING) from None
            return cls(ws)

    def listen(self, listener: Callable[[str, dict[str, Any], str | None], None]) -> Callable[[], None]:
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener) if listener in self._listeners else None

    async def _read(self) -> None:
        try:
            async for raw in self._ws:
                try:
                    message = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(message, dict):
                    continue
                if "id" in message:
                    waiting = self._waiting.pop(message["id"], None)
                    if waiting is not None and not waiting.done():
                        waiting.set_result(message)
                elif isinstance(message.get("method"), str):
                    params = message.get("params") if isinstance(message.get("params"), dict) else {}
                    session = message.get("sessionId") if isinstance(message.get("sessionId"), str) else None
                    for listener in list(self._listeners):
                        try:
                            listener(message["method"], params, session)
                        except Exception:  # a listener's bug must not stop the others
                            log.exception("a DevTools listener failed")
        except WebSocketException:
            pass
        finally:
            for waiting in self._waiting.values():
                if not waiting.done():
                    waiting.set_exception(SigninError("The sign-in browser closed."))
            self._waiting.clear()
            if not self.closed.done():
                self.closed.set_result(None)

    def send(self, method: str, params: dict[str, Any] | None = None, session: str | None = None) -> asyncio.Future[dict[str, Any]]:
        """Send a command; the future holds its answer."""
        number = next(self._ids)
        future: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        if self.closed.done():
            future.add_done_callback(lambda f: f.cancelled() or f.exception())
            future.set_exception(SigninError("The sign-in browser closed."))
            return future
        # A command whose answer nobody awaits must not warn when the browser closed.
        future.add_done_callback(lambda f: f.cancelled() or f.exception())
        self._waiting[number] = future
        message: dict[str, Any] = {"id": number, "method": method, "params": params or {}}
        if session:
            message["sessionId"] = session
        task = asyncio.ensure_future(self._ws.send(json.dumps(message)))
        task.add_done_callback(lambda t: t.cancelled() or t.exception())
        return future

    async def call(self, method: str, params: dict[str, Any] | None = None, session: str | None = None) -> dict[str, Any]:
        try:
            answer = await asyncio.wait_for(self.send(method, params, session), CALL_SECONDS)
        except TimeoutError:
            # Not a TimeoutError to the callers: there it means Microsoft gave no token.
            raise SigninError("The sign-in browser did not answer; try again in a minute.") from None
        if "error" in answer:
            raise SigninError(f"The sign-in browser refused {method}.")
        result = answer.get("result")
        return result if isinstance(result, dict) else {}

    async def close(self) -> None:
        await self._ws.close()
        self._reader.cancel()
        if not self.closed.done():
            self.closed.set_result(None)


class Run:
    """One sign-in or renewal: the browser, the pages it shows, and the token."""

    def __init__(self, browser: Browser, purpose: str, hosts: SigninHosts, agent: str):
        self.browser = browser
        self.purpose = purpose
        self._hosts = hosts
        self._agent = agent
        self.token: asyncio.Future[str] = asyncio.get_running_loop().create_future()
        # The bearers sent to Microsoft Graph, while Teams or Planner is on: which of them
        # opens what is graph_session.py's to say.
        self.watch_graph = False
        self.graph: list[str] = []
        self.graph_seen = asyncio.Event()
        # Page sessions, the newest last: a popup is shown until it closes.
        self.pages: list[str] = []
        self.targets: dict[str, str] = {}
        self.urls: dict[str, str] = {}
        self._requests: dict[tuple[str | None, str], str] = {}
        self._bearers: dict[tuple[str | None, str], str] = {}
        self.changed = asyncio.Event()
        self.ended = False
        # The hosts of the service being opened: another host is a sign-in page.
        self.home: frozenset[str] = OUTLOOK_HOSTS
        self._viewers = 0
        self._left = time.monotonic()  # when the last viewer left; until one came, the start
        browser.listen(self._on_event)

    @contextmanager
    def watched(self) -> Iterator[None]:
        """While someone has the picture open (stream.py)."""
        self._viewers += 1
        try:
            yield
        finally:
            self._viewers -= 1
            self._left = time.monotonic()

    def unwatched_for(self) -> float:
        """For how many seconds nobody has had the picture open."""
        return 0.0 if self._viewers else time.monotonic() - self._left

    @property
    def page(self) -> str | None:
        return self.pages[-1] if self.pages else None

    @property
    def url(self) -> str:
        return self.urls.get(self.page or "", "")

    async def start(self) -> None:
        """Attach to every target before it runs."""
        await self.browser.call(
            "Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": True, "flatten": True}
        )
        if self.purpose == "signin":
            # No file leaves the browser, and none is asked for.
            await self.browser.call("Browser.setDownloadBehavior", {"behavior": "deny"})

    def _on_event(self, method: str, params: dict[str, Any], session: str | None) -> None:
        if method == "Target.attachedToTarget":
            asyncio.ensure_future(self._attached(params))
        elif method == "Target.detachedFromTarget":
            sid = params.get("sessionId")
            if sid in self.pages:
                self.pages.remove(sid)
                self.changed.set()
            self.targets.pop(str(sid), None)
        elif method == "Network.requestWillBeSent":
            request = params.get("request") if isinstance(params.get("request"), dict) else {}
            key = (session, str(params.get("requestId")))
            url = str(request.get("url") or "")
            if len(self._requests) < MAX_TRACKED:
                self._requests[key] = url
            self._consider(url, bearer(request.get("headers")))
            if key in self._bearers:
                self._consider(url, self._bearers.pop(key))
        elif method == "Network.requestWillBeSentExtraInfo":
            # The headers as sent, a service worker's included; the URL came, or
            # will come, with requestWillBeSent.
            key = (session, str(params.get("requestId")))
            token = bearer(params.get("headers"))
            if not token:
                return
            if key in self._requests:
                self._consider(self._requests[key], token)
            elif len(self._bearers) < MAX_TRACKED:
                self._bearers[key] = token
        elif method == "Page.frameNavigated":
            frame = params.get("frame") if isinstance(params.get("frame"), dict) else {}
            if session and not frame.get("parentId") and isinstance(frame.get("url"), str):
                # An error page (a host the proxy refused) is known by the address it failed.
                unreachable = frame.get("unreachableUrl")
                self.urls[session] = unreachable if isinstance(unreachable, str) and unreachable else frame["url"]
                self.changed.set()
        elif method == "Fetch.requestPaused" and session:
            self.browser.send("Fetch.failRequest", {"requestId": params.get("requestId"), "errorReason": "BlockedByClient"}, session)
        elif method == "Page.javascriptDialogOpening" and session:
            self.browser.send("Page.handleJavaScriptDialog", {"accept": False}, session)
        elif method == "Page.fileChooserOpened" and session:
            # Nothing is picked: the chooser is closed with no file.
            self.browser.send("Page.handleFileChooser", {"action": "cancel"}, session)

    async def _attached(self, params: dict[str, Any]) -> None:
        sid = params.get("sessionId")
        info = params.get("targetInfo") if isinstance(params.get("targetInfo"), dict) else {}
        kind = str(info.get("type") or "")
        if not isinstance(sid, str):
            return
        self.targets[sid] = kind
        send = self.browser.send
        try:
            send("Network.enable", {}, sid)
            if kind in ("page", "iframe"):
                send("Network.setUserAgentOverride", {"userAgent": self._agent, "userAgentMetadata": user_agent_metadata(self._agent)}, sid)
                send("Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": True, "flatten": True}, sid)
            if kind == "page":
                send("Page.enable", {}, sid)
                if self.purpose == "renew":
                    send("Fetch.enable", {"patterns": [{"resourceType": t} for t in SKIPPED]}, sid)
                else:
                    send("Page.setInterceptFileChooserDialog", {"enabled": True}, sid)
                self.pages.append(sid)
                if isinstance(info.get("url"), str):
                    self.urls[sid] = info["url"]
                self.changed.set()
            await send("Runtime.runIfWaitingForDebugger", {}, sid)
        except SigninError:
            pass

    def _consider(self, url: str, token: str) -> None:
        if token and self.watch_graph and is_graph(url):
            if token not in self.graph and len(self.graph) < MAX_GRAPH_TOKENS:
                self.graph.append(token)
                self.graph_seen.set()
            return
        if not token or self.token.done() or not is_api(url):
            return
        self.token.set_result(token)

    async def wait_page(self) -> str:
        end = time.monotonic() + CALL_SECONDS
        while self.page is None:
            if time.monotonic() > end:
                raise SigninError("The sign-in browser opened no page.")
            self.changed.clear()
            try:
                await asyncio.wait_for(self.changed.wait(), max(0.1, end - time.monotonic()))
            except TimeoutError:
                pass
        return self.page

    async def navigate(self, url: str) -> None:
        page = await self.wait_page()
        await self.browser.call("Page.navigate", {"url": url}, page)

    def leave_for(self, home: frozenset[str]) -> None:
        """The next navigation opens another service: what the page showed says nothing
        about it."""
        self.home = home
        if self.page is not None:
            self.urls[self.page] = ""

    def at_home(self) -> bool:
        """Whether the page shown is one of the service being opened."""
        try:
            host = urlsplit(self.url).hostname
        except ValueError:
            return False
        return host in self.home and not SIGNIN_URL.search(self.url)

    def off_site(self) -> str:
        """The host of the page shown when it is neither the service's being opened nor
        Microsoft's own sign-in (a company's sign-in site, say), else ''."""
        parts = urlsplit(self.url)
        host = (parts.hostname or "").lower()
        if parts.scheme not in ("http", "https") or not host or host in self.home or SIGNIN_URL.search(self.url):
            return ""
        return host

    async def on_sign_in(self) -> bool:
        """Whether a sign-in form is on screen: by address, then by the page itself."""
        if SIGNIN_URL.search(self.url):
            return True
        page = self.page
        if page is None:
            return False
        try:
            answer = await self.browser.call("Runtime.evaluate", {"expression": SIGNIN_FORM, "returnByValue": True}, page)
        except (SigninError, TimeoutError):
            return False
        return (answer.get("result") or {}).get("value") is True

    async def cookies(self) -> list[dict[str, Any]]:
        """Every cookie the browser holds."""
        cookies = (await self.browser.call("Storage.getCookies")).get("cookies") or []
        return [c for c in cookies if isinstance(c, dict)]

    async def session(self, token: str) -> Session:
        """The token and the kept cookies as a Session; ConnectError when the token is
        not a usable Outlook one."""
        allowed = self._hosts.allowed()
        kept = [c for c in await self.cookies() if kept_cookie(str(c.get("domain") or ""), allowed)]
        return session_from_capture(token, kept)

    async def next_token(self, until: float) -> str:
        """The next token seen before `until` (monotonic); TimeoutError otherwise."""
        token = await asyncio.wait_for(asyncio.shield(self.token), max(0.01, until - time.monotonic()))
        return token

    def refuse_token(self) -> None:
        """The token seen was not usable: watch for the next."""
        self.token = asyncio.get_running_loop().create_future()


Opener = Callable[[str], Awaitable[Browser]]


class Signin:
    """Sign-in and renewal, one at a time."""

    def __init__(
        self,
        url: str,
        secret: str,
        store: SessionStore,
        hosts: SigninHosts,
        on_connected: Callable[[Session], None],
        opener: Opener | None = None,
    ):
        self._store = store
        self._hosts = hosts
        self._on_connected = on_connected
        self._secret = secret
        self._open = opener or (lambda purpose: Browser.open(url, secret, purpose))
        self._sharepoint: SharePoint | None = None
        self._graph: Graph | None = None
        # By service, Teams or Planner: until when no renewal is tried for it (monotonic).
        self._graph_rest: dict[str, float] = {}
        # One Chromium: whoever drives it holds the lock, and _holder says for what.
        self._lock = asyncio.Lock()
        self._holder = ""
        self._person_waits = False
        # Per service, the renewal under way: its connection, the host it is for
        # (SharePoint's has two) and its task.
        self._renewals: dict[str, tuple[int, str, asyncio.Task[None]]] = {}
        self.run: Run | None = None
        self._task: asyncio.Task[None] | None = None
        self.outcome = ""  # what the last sign-in ended with, for the page
        self._stopped_by: tuple[str, ...] = ()  # the refused hosts that stopped it
        self._step = OUTLOOK  # which service a sign-in is opening
        self.agent = ""
        # The connection whose renewal Microsoft refused (it asked for the person), for
        # Outlook and for each SharePoint host: later calls answer at once instead of
        # starting Chromium again each time.
        self._refused: dict[str, int] = {}
        # The connection whose last Outlook renewal ran out of time, and when a call may
        # start the next one. It stays until a renewal succeeds, for the page.
        self._late: tuple[int, float] | None = None

    @property
    def step(self) -> str:
        """Which service the sign-in under way is opening."""
        return self._step if self.signing_in else ""

    def use_sharepoint(self, sharepoint: SharePoint) -> None:
        self._sharepoint = sharepoint

    def use_graph(self, graph: Graph) -> None:
        self._graph = graph

    def _graph_on(self) -> list[GraphService]:
        """Of Teams and Planner, the ones the person connected."""
        return [service for service in self._graph.services if service.on] if self._graph is not None else []

    def _graph_service(self, name: str) -> GraphService:
        assert self._graph is not None
        return next(service for service in self._graph.services if service.name == name)

    @property
    def expired(self) -> int | None:
        """The connection whose Outlook renewal Microsoft refused."""
        return self._refused.get(OUTLOOK)

    def asks_person(self, host: str) -> bool:
        """Whether Microsoft refused to renew this SharePoint host, or Teams or Planner,
        without the person."""
        return self._refused.get(host) == self._store.connection

    @property
    def available(self) -> bool:
        return bool(self._secret)

    @property
    def signing_in(self) -> bool:
        return self.run is not None and self.run.purpose == "signin" and not self.run.ended

    def problem(self, connection: int) -> str:
        """Why the kept sign-in of `connection` does not renew the token, for the page."""
        if self.expired == connection:
            return SIGN_IN_AGAIN
        return RENEWAL_LATE if self._late is not None and self._late[0] == connection else ""

    async def _start(self, purpose: str) -> Run:
        browser = await self._open(purpose)
        try:
            if not self.agent:
                self.agent = str((await browser.call("Browser.getVersion")).get("userAgent") or "")
            run = Run(browser, purpose, self._hosts, self.agent)
            run.watch_graph = bool(self._graph_on())
            await run.start()
            return run
        except BaseException:
            await browser.close()
            raise

    # -- sign-in, with the person --------------------------------------------

    async def begin(self, service: str = OUTLOOK) -> Run:
        """Start a sign-in for the page; SigninError when one can't start. A renewal
        under way is waited for. For SharePoint alone it starts from the kept sign-in."""
        if not self.available:
            raise SigninError("The sign-in browser isn't set up on this stack yet. Ask whoever runs your Lettuce to run lolloctl up.")
        if self.signing_in:
            assert self.run is not None
            return self.run
        if service == SHAREPOINT and self._store.session is None:
            raise SigninError("Sign in to Outlook first.")
        self._person_waits = True
        try:
            await asyncio.wait_for(self._lock.acquire(), RENEW_SECONDS + 10)
        except TimeoutError:
            raise SigninError("Outlook is busy; try again in a minute.") from None
        finally:
            self._person_waits = False
        self._holder = PERSON
        try:
            self._hosts.forget_refused()
            run = await self._start("signin")
            if service == SHAREPOINT:
                try:
                    await self._use_kept_sign_in(run)
                except BaseException:
                    await run.browser.close()
                    raise
        except BaseException:
            self._release()
            raise
        self.run = run
        self.outcome = ""
        self._stopped_by = ()
        self._step = service
        self._task = asyncio.create_task(self._sign_in(run, service))
        # Cleanup runs however the task ends, even cancelled before it started.
        self._task.add_done_callback(lambda task: self._after_sign_in(run, task))
        log.info("a sign-in started")
        return run

    @property
    def stopped_by(self) -> str:
        """The host that stopped the last sign-in, or a part of it, while it is still
        refused; "" for none. Many are refused in a sign-in that works."""
        refused = self._hosts.refused()
        return next((host for host in self._stopped_by if host in refused), "")

    def _release(self) -> None:
        self._holder = ""
        self._lock.release()

    async def _sign_in(self, run: Run, service: str) -> None:
        until = time.monotonic() + SIGNIN_SECONDS
        if service == OUTLOOK:
            await self._sign_in_outlook(run, until)
        else:
            self.outcome = "connected"  # SharePoint's own words are on its hosts
        if self.outcome == "connected" and service == OUTLOOK:
            await self._sign_in_graph(run, until)  # from the page that is open
        if self.outcome == "connected":
            await self._sign_in_sharepoint(run, until)

    async def _sign_in_outlook(self, run: Run, until: float) -> None:
        try:
            session = await self._capture(run, until, hold=True)
            self._on_connected(session)
            self.outcome = "connected"
            log.info("a sign-in connected an Outlook account")
        except TimeoutError:
            self.outcome = "timeout"
            log.info("a sign-in ended after %d minutes without reaching Outlook", SIGNIN_SECONDS // 60)
        except SigninError as error:
            self.outcome = str(error)
            self._stopped_by = (error.host,) if isinstance(error, RefusedHost) else ()
            log.info("a sign-in ended: %s", error)

    def _after_sign_in(self, run: Run, task: asyncio.Task[None]) -> None:
        if task.cancelled():
            self.outcome = "cancelled"
            log.info("a sign-in was cancelled")
        elif task.exception() is not None:
            self.outcome = "The sign-in failed."
            log.error("a sign-in failed: %s", type(task.exception()).__name__)
        run.ended = True
        run.changed.set()
        asyncio.ensure_future(run.browser.close())
        self._release()

    async def cancel(self) -> None:
        if self._task is not None and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            await asyncio.sleep(0)  # the done callback

    async def _capture(self, run: Run, until: float, hold: bool) -> Session:
        """Open Outlook in turn at each of MAIL_URLS until a usable token is seen.
        With hold (a sign-in), wait while a sign-in form is on screen; without (a
        renewal), stop there."""
        for url in MAIL_URLS:
            if run.token.done():
                break
            try:
                await run.navigate(url)
            except (SigninError, TimeoutError):
                pass
            settle = min(until, time.monotonic() + SETTLE_SECONDS)
            if session := await self._token_by(run, settle):
                return session
            held = False
            while (off_site := run.off_site()) or await run.on_sign_in():
                if not hold:
                    raise SigninError(SIGN_IN_AGAIN)
                if off_site and off_site in self._hosts.refused():
                    raise RefusedHost(off_site)
                # A sign-in form, or a company's own sign-in site (whose second
                # factor may show no form at all): never navigated away from.
                held = True
                if session := await self._token_by(run, min(until, time.monotonic() + HOLD_POLL_SECONDS)):
                    return session
                if time.monotonic() >= until:
                    raise TimeoutError
            if held and (session := await self._token_by(run, min(until, time.monotonic() + AFTER_SIGNIN_SECONDS))):
                return session
            if time.monotonic() >= until:
                raise TimeoutError
        # Every address was tried: wait on the page that is open for what is left.
        while time.monotonic() < until:
            if session := await self._token_by(run, until):
                return session
        raise TimeoutError

    async def _token_by(self, run: Run, until: float) -> Session | None:
        """A usable session from a token seen before `until`, or None."""
        while time.monotonic() < until:
            if run.browser.closed.done():
                raise SigninError("The sign-in browser closed.")
            try:
                token = await run.next_token(until)
            except TimeoutError:
                return None
            try:
                return await run.session(token)
            except ConnectError as error:
                log.info("a captured token was not used: %s", error)
                run.refuse_token()
        return None

    # -- Teams and Planner, from Outlook's page --------------------------------

    async def _sign_in_graph(self, run: Run, until: float) -> None:
        """Teams' and Planner's step of a sign-in: wait a little for the token Outlook's page
        sends to Graph. Whatever happens here, Outlook stays as it is."""
        on = self._graph_on()
        if not on or self._store.session is None:
            return
        self._step = TEAMS  # one step for both: the page knows which are on
        lacking = {service.name: "" for service in on}
        for service in on:
            self._graph_rest.pop(service.name, None)
            service.opening(True)
        why: dict[str, str] = {}
        try:
            step = min(until, time.monotonic() + TEAMS_STEP_SECONDS)
            await self._graph_token(run, self._store.connection, step, lacking, True)
        except asyncio.CancelledError:
            why = CANCELLED
            raise
        except NoToken:
            why = dict(lacking)
        except (SigninError, LostAccess) as error:
            why = dict.fromkeys(lacking, str(error))
        except Exception as error:  # a bug here must not read as Outlook's
            log.error("the step for Microsoft Graph of a sign-in failed: %s", type(error).__name__)
            why = {service.name: f"The sign-in to {service.label} failed." for service in on}
        finally:
            for service in on:
                service.opening(False)
                if service.name in lacking and service.on and why.get(service.name):
                    service.note(why[service.name])

    async def _graph_token(self, run: Run, connection: int, until: float, lacking: dict[str, str], hold: bool) -> None:
        """Wait until the page sent a token that opens each service in `lacking`, and it is
        kept. `lacking` loses each one that is open, and has why for the others. Without hold
        (a renewal), Outlook's token is kept on the way, and a sign-in form ends it."""
        settle = time.monotonic() + SETTLE_SECONDS
        first = self._graph_service(next(iter(lacking)))
        outlook, looked, kept = hold, -1, False
        while True:
            for name in [name for name in lacking if not self._graph_service(name).on]:
                del lacking[name]
                if not lacking and not kept:
                    raise LostAccess(f"{self._graph_service(name).label} was turned off")
            if run.browser.closed.done():
                raise SigninError("The sign-in browser closed.")
            if not outlook and run.token.done():
                outlook = await self._keep_outlook(run, connection)
            if len(run.graph) != looked:
                looked = len(run.graph)
                for name, why in self._take_graph(connection, run.graph, first.name).items():
                    if why and name in lacking:
                        lacking[name] = why
                    elif not why:
                        lacking.pop(name, None)
                        kept = True
            now = time.monotonic()
            if kept and (not lacking or now >= until):
                await self._keep_sign_in(run, connection)
            if not lacking:
                return
            if now >= until:
                raise NoToken(next(iter(lacking.values())))
            # Once Outlook's token came, the page is Outlook's own.
            if not outlook and now >= settle and (run.off_site() or await run.on_sign_in()):
                raise NeedsPerson(AGAIN[first.name])
            run.graph_seen.clear()
            try:
                await asyncio.wait_for(run.graph_seen.wait(), min(STEP_POLL_SECONDS, max(0.01, until - now)))
            except TimeoutError:
                pass

    def _take_graph(self, connection: int, tokens: list[str], first: str = "") -> dict[str, str]:
        """Keep the best of these tokens, and forget what kept its services from renewing."""
        assert self._graph is not None
        whys = self._graph.take(connection, tokens, first)
        for name, why in whys.items():
            if not why:
                self._graph_rest.pop(name, None)
                self._refused.pop(name, None)
        return whys

    async def _keep_outlook(self, run: Run, connection: int) -> bool:
        """Store the Outlook token a renewal for Teams or Planner saw: a mail call that waits for its
        own turn goes on with it."""
        try:
            renewed = await run.session(run.token.result())
        except ConnectError:
            run.refuse_token()
            return False
        self._store.apply_renewal(connection, renewed)
        if self.expired == connection:
            del self._refused[OUTLOOK]
        self._late = None
        return True

    async def _keep_sign_in(self, run: Run, connection: int) -> None:
        """The sign-in cookies Microsoft refreshed until now. The service is connected
        already, so a browser that closes meanwhile takes nothing back."""
        session = self._store.session
        if session is None:
            return
        try:
            self._store.refresh_sign_in(connection, session.oid, session.tid, await run.cookies())
        except SigninError:
            log.info("the sign-in cookies could not be read after the token for Microsoft Graph")

    # -- SharePoint, after Outlook or alone -----------------------------------

    async def _use_kept_sign_in(self, run: Run) -> None:
        """Microsoft's sign-in cookies, and never SharePoint's own old ones, so that a
        SharePoint cookie seen afterwards is a new one."""
        session = self._store.session
        kept = tuple(c for c in session.cookies if is_sign_in_cookie(c)) if session else ()
        await run.browser.call("Storage.setCookies", {"cookies": _settable(kept)})

    async def _sign_in_sharepoint(self, run: Run, until: float) -> None:
        """SharePoint's step of a sign-in. Whatever happens here, Outlook stays as it is.
        Nothing is stored before the step is over, so that Cancel stores nothing."""
        sharepoint, session = self._sharepoint, self._store.session
        hosts = sharepoint.hosts if sharepoint is not None else ()
        if sharepoint is None or session is None or not hosts:
            return
        connection = self._store.connection
        self._step = SHAREPOINT
        sharepoint.opening(hosts)
        got: list[tuple[str, list[dict[str, Any]]]] = []
        failed: dict[str, SigninError] = {}
        try:
            await self._open_hosts(
                run, hosts, until, True, SigninError(SHAREPOINT_SLOW), lambda h, c: got.append((h, c)), failed
            )
            for host, cookies in got:
                try:
                    self._keep(connection, session, host, cookies)
                except LostAccess as error:
                    failed[host] = SigninError(str(error))
        except asyncio.CancelledError:
            for host in hosts:
                failed[host] = SigninError(SHAREPOINT_CANCELLED)
            raise
        except Exception as error:  # a bug here must not read as Outlook's
            log.error("SharePoint's sign-in failed: %s", type(error).__name__)
            for host in hosts:
                failed.setdefault(host, SigninError("The sign-in to SharePoint failed."))
        finally:
            sharepoint.opening(())
            for host, error in failed.items():
                sharepoint.note(host, str(error))
            self._stopped_by = tuple(error.host for error in failed.values() if isinstance(error, RefusedHost))
            log.info("a sign-in connected %d of %d SharePoint hosts", len(hosts) - len(failed), len(hosts))

    def _keep(self, connection: int, session: Session, host: str, cookies: list[dict[str, Any]]) -> None:
        """Store what a host gave, and the sign-in cookies it refreshed, for the
        connection and the account the run started from."""
        assert self._sharepoint is not None
        self._sharepoint.keep(connection, host, cookies)
        self._refused.pop(host, None)
        self._store.refresh_sign_in(connection, session.oid, session.tid, cookies)

    async def _open_hosts(
        self,
        run: Run,
        hosts: tuple[str, ...],
        until: float,
        hold: bool,
        slow: SigninError,
        got: Callable[[str, list[dict[str, Any]]], None],
        failed: dict[str, SigninError],
    ) -> None:
        """Open each host in turn. `got` gets a host and the browser's cookies once the
        host answered them as the connected account; `failed` why another did not. `slow`
        is what running out of time means."""
        assert self._sharepoint is not None
        for host in hosts:
            try:
                cookies = await self._host_cookies(run, host, until, hold)
                await self._sharepoint.confirm(host, cookies)
                got(host, cookies)
            except TimeoutError:
                # The first host may have used up the second one's time.
                failed[host] = slow if host == hosts[0] else SigninError(str(slow))
            except SigninError as error:
                failed[host] = error
            except LostAccess as error:
                failed[host] = SigninError(str(error))

    async def _host_cookies(self, run: Run, host: str, until: float, hold: bool) -> list[dict[str, Any]]:
        """The browser's cookies once the page is back on the host with its session cookie.
        With hold (a sign-in) a form is waited for; without (a renewal) it ends there."""
        run.leave_for(frozenset({host}))
        try:
            await run.navigate(SHAREPOINT_START.format(host=host))
        except SigninError:
            pass  # the page says what came of it
        settle = time.monotonic() + SETTLE_SECONDS
        quiet = 0.0  # since when the page is neither SharePoint's nor a sign-in
        while True:
            if run.browser.closed.done():
                raise SigninError("The sign-in browser closed.")
            if run.at_home():
                cookies = await run.cookies()
                if any(c.get("name") == SHAREPOINT_COOKIE and covers(str(c.get("domain") or ""), host) for c in cookies):
                    return cookies
            now = time.monotonic()
            if now >= until:
                raise TimeoutError
            # Microsoft signs in through pages of its own that send themselves on: a form
            # is one only if it stays.
            if now >= settle:
                off_site = run.off_site()
                if off_site == f"{host}.mcas.ms":  # not a sign-in page: nothing there to wait for
                    raise SigninError(SHAREPOINT_DEFENDER)
                if (off_site and not under(off_site, MICROSOFT_APPS)) or await run.on_sign_in():
                    if not hold:
                        raise NeedsPerson(SHAREPOINT_AGAIN)
                    if off_site and off_site in self._hosts.refused():
                        raise RefusedHost(off_site)
                    quiet = 0.0
                else:
                    quiet = quiet or now
                    if now - quiet >= AFTER_SIGNIN_SECONDS:
                        raise SigninError(SHAREPOINT_ELSEWHERE)
            await asyncio.sleep(min(STEP_POLL_SECONDS, max(0.01, until - now)))

    # -- renewal, without the person -----------------------------------------

    async def _in_turn(
        self,
        service: str,
        work: Callable[[float, bool], Awaitable[None]],
        done: Callable[[], bool] = lambda: False,
    ) -> None:
        """Run a renewal once the browser is free, all within RENEW_TOTAL_SECONDS. The
        person's sign-in is not waited for: LostAccess at once. `work` gets when it must
        end (monotonic), and whether waiting took a part of its time: then running out
        of it says nothing about the work itself, and is "busy", not RanOut. `done` says that another run
        did this work meanwhile."""
        end = time.monotonic() + RENEW_TOTAL_SECONDS
        waited = False
        while True:
            if self.signing_in or self._person_waits or self._holder == PERSON:
                raise LostAccess(SIGNING_IN)
            if not self._lock.locked():
                break
            if time.monotonic() >= end:
                raise LostAccess(BUSY)
            waited = True
            await asyncio.sleep(TURN_POLL_SECONDS)
            if done():
                return
        async with self._lock:
            self._holder = service
            try:
                await asyncio.wait_for(work(end, waited), max(0.01, end - time.monotonic()))
            except TimeoutError:
                raise (LostAccess(BUSY) if waited else RanOut()) from None
            finally:
                self._holder = ""

    async def _shared(self, task: asyncio.Task[None]) -> None:
        """Wait for a renewal other calls may wait for too."""
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            if task.cancelled():  # a Disconnect ended it, not this call
                raise LostAccess("not connected") from None
            raise

    def _under_way(self, service: str, connection: int) -> tuple[str, asyncio.Task[None]] | None:
        """The renewal of this service and connection that is running, and its host."""
        found = self._renewals.get(service)
        if found is None or found[0] != connection or found[2].done():
            return None
        return found[1], found[2]

    def _begin_renewal(self, service: str, connection: int, host: str, work: Awaitable[None]) -> asyncio.Task[None]:
        task = asyncio.ensure_future(work)
        task.add_done_callback(lambda t: t.cancelled() or t.exception())  # seen, also when no call waits
        self._renewals[service] = (connection, host, task)
        return task

    async def renew(self, connection: int) -> None:
        """Renew the token of `connection`, sharing a renewal under way. LostAccess
        when it can't: the person signs in again."""
        if self.signing_in:
            if self.expired == connection or self._rests(connection) or not self._left_open():
                raise LostAccess(SIGNING_IN)
            await self._end_left_open()
        if self.expired == connection:
            raise SignInAgain(SIGN_IN_AGAIN)
        if self._rests(connection):
            raise LostAccess(RENEWAL_LATE)
        running = self._under_way(OUTLOOK, connection)
        task = running[1] if running else self._begin_renewal(OUTLOOK, connection, "", self._renew_outlook(connection))
        await self._shared(task)

    def _rests(self, connection: int) -> bool:
        """Whether Outlook's last renewal ran out of time a moment ago."""
        return self._late is not None and self._late[0] == connection and time.monotonic() < self._late[1]

    def _left_open(self) -> bool:
        """Whether the sign-in under way is only SharePoint's by now, and nobody looks at it."""
        return self._step == SHAREPOINT and self.run is not None and self.run.unwatched_for() >= UNWATCHED_SECONDS

    async def _end_left_open(self) -> None:
        log.info("a sign-in to SharePoint that nobody watched gave way to Outlook")
        await self.cancel()
        for host in self._sharepoint.hosts if self._sharepoint is not None else ():
            self._sharepoint.note(host, SHAREPOINT_LEFT)

    async def _renew_outlook(self, connection: int) -> None:
        started = time.monotonic()
        before = self._store.session.token if self._store.session else ""

        def done() -> bool:  # a renewal for Teams or Planner keeps Outlook's token as soon as it is there
            session = self._store.session
            return connection == self._store.connection and session is not None and session.token != before

        try:
            await self._in_turn(OUTLOOK, lambda end, waited: self._renew(connection, end, waited), done)
            self._late = None
        except RanOut:
            # Nobody refused: Microsoft, the network or the browser was slow or away.
            now = time.monotonic()
            log.info("a renewal ran out of time after %ds; the next in %ds", now - started, RENEW_RETRY_SECONDS)
            self._late = (connection, now + RENEW_RETRY_SECONDS)
            raise LostAccess(RENEWAL_LATE) from None
        except SignInAgain:
            self._refused[OUTLOOK] = connection
            raise

    async def _renew(self, connection: int, end: float, waited: bool) -> None:
        session = self._store.session
        if session is None or connection != self._store.connection:
            raise LostAccess("the connection changed; try again")
        if not self.available:
            raise LostAccess(NOT_RUNNING)
        started = time.monotonic()
        async with self._renewal_run() as run:
            until, short = _until(end)
            try:
                await run.browser.call("Storage.setCookies", {"cookies": _settable(session.cookies)})
                renewed = await self._capture(run, until, hold=False)
            except TimeoutError:
                if waited and short:
                    raise LostAccess(BUSY) from None
                raise RanOut from None
            except SigninError as error:
                log.info("a renewal ended: %s", error)
                if str(error) == SIGN_IN_AGAIN:
                    raise SignInAgain(SIGN_IN_AGAIN) from None
                raise LostAccess(str(error)) from None
        self._store.apply_renewal(connection, renewed)
        if self._graph is not None and run.graph:
            self._take_graph(connection, run.graph)
        log.info("the token was renewed in %ds", time.monotonic() - started)

    @asynccontextmanager
    async def _renewal_run(self) -> AsyncIterator[Run]:
        """A browser for one renewal, closed at its end."""
        try:
            run = await self._start("renew")
        except SigninError as error:
            raise LostAccess(str(error)) from None
        self.run = run
        try:
            yield run
        finally:
            run.ended = True
            await run.browser.close()
            self.run = None

    async def renew_sharepoint(self, host: str, connection: int, used: Any) -> None:
        """Renew SharePoint for a call that `host` refused with the cookies `used`,
        sharing a renewal under way. LostAccess when it can't."""
        assert self._sharepoint is not None
        while self._sharepoint.cookies(host) is used:
            if self.signing_in:
                raise LostAccess(SIGNING_IN)
            if self._refused.get(host) == connection:
                raise SignInAgain(SHAREPOINT_AGAIN)
            running = self._under_way(SHAREPOINT, connection)
            if running is None or running[0] == host:
                task = running[1] if running else self._begin_renewal(
                    SHAREPOINT, connection, host, self._renew_hosts(connection, host)
                )
                await self._shared(task)
                return
            try:
                await self._shared(running[1])  # the other host's, which may renew this one too
            except LostAccess:
                pass

    def connect_sharepoint(self) -> None:
        """Try to connect every SharePoint host with the kept sign-in, in the background:
        the person just turned SharePoint on."""
        if self._sharepoint is not None and self._store.session is not None and self._sharepoint.hosts:
            connection = self._store.connection
            self._sharepoint.opening(self._sharepoint.hosts)
            self._begin_renewal(SHAREPOINT, connection, "", self._renew_hosts(connection, ""))

    async def _renew_hosts(self, connection: int, needed: str) -> None:
        """Renew the host a call needs, then the other one if it is connected; without
        `needed`, connect them all."""
        sharepoint = self._sharepoint
        assert sharepoint is not None
        others = [h for h in sharepoint.hosts if h != needed and (not needed or sharepoint.cookies(h) is not None)]
        hosts = (needed, *others) if needed else tuple(others)
        kept: list[str] = []
        failed: dict[str, SigninError] = {}
        late: LostAccess | None = None
        sharepoint.opening(hosts)
        try:
            await self._in_turn(
                SHAREPOINT, lambda end, waited: self._renew_each(connection, hosts, end, waited, kept, failed)
            )
        except LostAccess as error:
            late = error
        finally:
            sharepoint.opening(())
        for host in hosts:
            if host in kept:
                continue
            if host not in failed and isinstance(late, RanOut):  # the cap of it all
                failed[host] = (NeedsPerson if host == hosts[0] else SigninError)(SHAREPOINT_SLOW)
            elif host not in failed:
                failed[host] = SigninError(str(late or SHAREPOINT_SLOW))
            # The other host's kept session may still hold: a call that needs it finds out.
            if host == needed or sharepoint.cookies(host) is None:
                if isinstance(failed[host], NeedsPerson):
                    self._refused[host] = connection
                sharepoint.note(host, str(failed[host]))
        log.info("SharePoint was renewed for %d of %d hosts", len(kept), len(hosts))
        if needed and needed not in kept:
            error = failed[needed]
            raise (SignInAgain if isinstance(error, NeedsPerson) else LostAccess)(str(error))

    async def _renew_each(
        self,
        connection: int,
        hosts: tuple[str, ...],
        end: float,
        waited: bool,
        kept: list[str],
        failed: dict[str, SigninError],
    ) -> None:
        session = self._store.session
        if session is None or connection != self._store.connection:
            raise LostAccess("the connection changed; try again")
        if not self.available:
            raise LostAccess(NOT_RUNNING)

        def got(host: str, cookies: list[dict[str, Any]]) -> None:
            self._keep(connection, session, host, cookies)
            kept.append(host)

        async with self._renewal_run() as run:
            until, short = _until(end)
            slow = SigninError(BUSY) if waited and short else NeedsPerson(SHAREPOINT_SLOW)
            try:
                await self._use_kept_sign_in(run)
            except SigninError as error:
                raise LostAccess(str(error)) from None
            await self._open_hosts(run, hosts, until, False, slow, got, failed)

    async def renew_teams(self, connection: int, used: str) -> None:
        """Renew Teams for a call whose token `used` has expired, sharing a renewal under
        way. LostAccess when it can't."""
        await self._renew_for(TEAMS, connection, used)

    async def renew_planner(self, connection: int, used: str) -> None:
        """The same for Planner."""
        await self._renew_for(PLANNER, connection, used)

    async def _renew_for(self, name: str, connection: int, used: str) -> None:
        service = self._graph_service(name)
        if not service.on:  # turned off while a call for it was running
            raise LostAccess(f"{service.label} is off")
        if service.token != used:
            return
        if self.signing_in:
            raise LostAccess(SIGNING_IN)
        if self._refused.get(name) == connection:
            raise SignInAgain(AGAIN[name])
        running = self._under_way(name, connection)
        if running is None and time.monotonic() < self._graph_rest.get(name, 0.0):
            raise LostAccess(service.why or f"Outlook's page gave no access to {service.label}; try again later")
        task = running[1] if running else self._begin_renewal(name, connection, "", self._renew_service(service, connection))
        await self._shared(task)

    def connect_teams(self) -> None:
        """Try to connect Teams with the kept sign-in, in the background: the person just
        turned it on, or asked to try again."""
        self._connect_graph(TEAMS)

    def connect_planner(self) -> None:
        """The same for Planner."""
        self._connect_graph(PLANNER)

    def graph_works(self, name: str) -> None:
        """The shared token already opens this service, which the person just connected: what
        an earlier renewal of its own ended with no longer counts."""
        self._graph_rest.pop(name, None)
        self._refused.pop(name, None)

    def _connect_graph(self, name: str) -> None:
        if self._graph is None or self._store.session is None or not (service := self._graph_service(name)).on:
            return
        connection = self._store.connection
        self.graph_works(name)
        if self._under_way(name, connection) is None:
            service.opening(True)
            self._begin_renewal(name, connection, "", self._renew_service(service, connection))

    async def _renew_service(self, service: GraphService, connection: int) -> None:
        started, before = time.monotonic(), service.token

        def done() -> bool:  # a renewal for the other of the two brings the token of both
            return bool(service.token) and service.token != before

        service.opening(True)
        try:
            await self._in_turn(
                service.name, lambda end, waited: self._renew_graph(service.name, connection, end, waited), done
            )
            log.info("%s was renewed in %ds", service.label, time.monotonic() - started)
        except (SigninError, LostAccess) as error:
            if isinstance(error, RanOut):  # the cap of it all
                error = NoToken("Outlook's page did not open in time.")
            log.info("a renewal for %s ended: %s", service.label, error)
            if connection == self._store.connection and service.on:
                service.note(str(error))
                if isinstance(error, NeedsPerson):
                    self._refused[service.name] = connection
                elif isinstance(error, NoToken):
                    self._graph_rest[service.name] = time.monotonic() + TEAMS_REST_SECONDS
            raise (SignInAgain if isinstance(error, NeedsPerson) else LostAccess)(str(error)) from None
        finally:
            service.opening(False)

    async def _renew_graph(self, name: str, connection: int, end: float, waited: bool) -> None:
        session = self._store.session
        if session is None or connection != self._store.connection:
            raise LostAccess("the connection changed; try again")
        if not self.available:
            raise LostAccess(NOT_RUNNING)
        async with self._renewal_run() as run:
            until, short = _until(end)
            await run.browser.call("Storage.setCookies", {"cookies": _settable(session.cookies)})
            try:
                await run.navigate(MAIL_URLS[0])
            except SigninError:
                pass  # the page says what came of it
            try:
                await self._graph_token(run, connection, until, {name: ""}, False)
            except NoToken:
                if waited and short:
                    raise LostAccess(BUSY) from None
                raise

    async def stop(self) -> None:
        """End a sign-in or renewal under way (Disconnect, or the service stopping)."""
        await self.cancel()
        for service in list(self._renewals):
            await self._stop_renewal(service)

    async def stop_sharepoint(self) -> None:
        """End what opens SharePoint: its renewal, or a sign-in that is at its step."""
        if self.signing_in and self._step == SHAREPOINT:
            await self.cancel()
        await self._stop_renewal(SHAREPOINT)

    async def stop_teams(self) -> None:
        """End a renewal for Teams. A sign-in at its step sees that Teams is off, and goes
        on."""
        await self._stop_renewal(TEAMS)

    async def stop_planner(self) -> None:
        """The same for Planner."""
        await self._stop_renewal(PLANNER)

    async def _stop_renewal(self, service: str) -> None:
        _, _, task = self._renewals.pop(service, (0, "", None))
        if task is None or task.done():
            return
        task.cancel()
        try:
            await task
        except (asyncio.CancelledError, LostAccess):
            pass


def covers(domain: str, host: str) -> bool:
    """Whether a cookie of `domain` is sent to `host`, as a browser decides: a domain with
    a leading dot covers the names under it, one without only itself."""
    domain = domain.lower()
    if domain.startswith("."):
        return host == domain[1:] or host.endswith(domain)
    return host == domain


def _until(end: float) -> tuple[float, bool]:
    """When a renewal that starts now stops looking, and whether `end` made that sooner."""
    full = time.monotonic() + RENEW_SECONDS
    return min(full, end), end < full


def _settable(cookies: tuple[dict[str, Any], ...]) -> list[dict[str, Any]]:
    """The kept cookies as Storage.setCookies takes them."""
    out = []
    for cookie in cookies:
        item = {k: cookie[k] for k in ("name", "value", "domain", "path", "httpOnly", "secure") if k in cookie}
        if isinstance(cookie.get("expires"), (int, float)) and cookie["expires"] > 0:
            item["expires"] = cookie["expires"]
        if cookie.get("sameSite") in ("Strict", "Lax", "None"):
            item["sameSite"] = cookie["sameSite"]
        out.append(item)
    return out
