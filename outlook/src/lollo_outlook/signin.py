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
answered at once; calls that need one at the same time share it. Nothing here logs
a token, a cookie, a URL's path or what the person types.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import logging
import re
import time
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urlsplit

from websockets.asyncio.client import ClientConnection
from websockets.asyncio.client import connect as ws_connect
from websockets.exceptions import InvalidStatus, WebSocketException

from .signinhosts import SigninHosts, under
from .tokens import ConnectError, LostAccess, Session, SessionStore, SignInAgain, session_from_capture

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
HOLD_POLL_SECONDS = 2.0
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


def bearer(headers: Any) -> str:
    if not isinstance(headers, dict):
        return ""
    for key, value in headers.items():
        if isinstance(key, str) and key.lower() == "authorization" and isinstance(value, str):
            if m := re.fullmatch(r"Bearer\s+(\S+)", value.strip(), re.I):
                return m[1]
    return ""


def kept_cookie(domain: str, allowed: list[str]) -> bool:
    d = domain.lower().lstrip(".")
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
        # Page sessions, the newest last: a popup is shown until it closes.
        self.pages: list[str] = []
        self.targets: dict[str, str] = {}
        self.urls: dict[str, str] = {}
        self._requests: dict[tuple[str | None, str], str] = {}
        self._bearers: dict[tuple[str | None, str], str] = {}
        self.changed = asyncio.Event()
        self.ended = False
        browser.listen(self._on_event)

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

    def off_site(self) -> str:
        """The host of the page shown when it is neither Outlook's nor Microsoft's own
        sign-in (a company's sign-in site, say), else ''."""
        parts = urlsplit(self.url)
        host = (parts.hostname or "").lower()
        if parts.scheme not in ("http", "https") or not host or host in OUTLOOK_HOSTS or SIGNIN_URL.search(self.url):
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

    async def session(self, token: str) -> Session:
        """The token and the kept cookies as a Session; ConnectError when the token is
        not a usable Outlook one."""
        cookies = (await self.browser.call("Storage.getCookies")).get("cookies") or []
        allowed = self._hosts.allowed()
        kept = [c for c in cookies if isinstance(c, dict) and kept_cookie(str(c.get("domain") or ""), allowed)]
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
        self._lock = asyncio.Lock()
        self._renewal: tuple[int, asyncio.Task[None]] | None = None
        self.run: Run | None = None
        self._task: asyncio.Task[None] | None = None
        self.outcome = ""  # what the last sign-in ended with, for the page
        self.agent = ""
        # The connection whose renewal Microsoft refused (it asked for the person):
        # later calls answer at once instead of starting Chromium again each time.
        self.expired: int | None = None
        # The connection whose last renewal ran out of time, and when a call may start
        # the next one. It stays until a renewal succeeds, for the page.
        self._late: tuple[int, float] | None = None

    @property
    def available(self) -> bool:
        return bool(self._secret)

    @property
    def signing_in(self) -> bool:
        return self.run is not None and self.run.purpose == "signin" and not self.run.ended

    @property
    def renewing(self) -> bool:
        return self._renewal is not None and not self._renewal[1].done()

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
            await run.start()
            return run
        except BaseException:
            await browser.close()
            raise

    # -- sign-in, with the person --------------------------------------------

    async def begin(self) -> Run:
        """Start a sign-in for the page; SigninError when one can't start. A renewal
        under way is waited for."""
        if not self.available:
            raise SigninError("The sign-in browser isn't set up on this stack yet. Ask whoever runs your Lettuce to run lolloctl up.")
        if self.signing_in:
            assert self.run is not None
            return self.run
        try:
            await asyncio.wait_for(self._lock.acquire(), RENEW_SECONDS + 10)
        except TimeoutError:
            raise SigninError("Outlook is busy; try again in a minute.") from None
        try:
            self._hosts.forget_refused()
            run = await self._start("signin")
        except BaseException:
            self._lock.release()
            raise
        self.run = run
        self.outcome = ""
        self._task = asyncio.create_task(self._sign_in(run))
        # Cleanup runs however the task ends, even cancelled before it started.
        self._task.add_done_callback(lambda task: self._after_sign_in(run, task))
        log.info("a sign-in started")
        return run

    async def _sign_in(self, run: Run) -> None:
        until = time.monotonic() + SIGNIN_SECONDS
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
        self._lock.release()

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
                    raise SigninError(refused_host(off_site))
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

    # -- renewal, without the person -----------------------------------------

    async def renew(self, connection: int) -> None:
        """Renew the token of `connection`, sharing a renewal under way. LostAccess
        when it can't: the person signs in again."""
        if self.signing_in:
            raise LostAccess(SIGNING_IN)
        if self.expired == connection:
            raise SignInAgain(SIGN_IN_AGAIN)
        if self._late is not None and self._late[0] == connection and time.monotonic() < self._late[1]:
            raise LostAccess(RENEWAL_LATE)
        if self._renewal is None or self._renewal[0] != connection or self._renewal[1].done():
            self._renewal = (connection, asyncio.create_task(self._renew_within(connection)))
        task = self._renewal[1]
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            if task.cancelled():  # a Disconnect ended it, not this call
                raise LostAccess("not connected") from None
            raise

    async def _renew_within(self, connection: int) -> None:
        started = time.monotonic()
        try:
            await asyncio.wait_for(self._renew(connection), RENEW_TOTAL_SECONDS)
            self._late = None
        except TimeoutError:
            # Nobody refused: Microsoft, the network or the browser was slow or away.
            now = time.monotonic()
            log.info("a renewal ran out of time after %ds; the next in %ds", now - started, RENEW_RETRY_SECONDS)
            self._late = (connection, now + RENEW_RETRY_SECONDS)
            raise LostAccess(RENEWAL_LATE) from None
        except SignInAgain:
            self.expired = connection
            raise

    async def _renew(self, connection: int) -> None:
        session = self._store.session
        if session is None or connection != self._store.connection:
            raise LostAccess("the connection changed; try again")
        if not self.available:
            raise LostAccess(NOT_RUNNING)
        if self._lock.locked():
            raise LostAccess(SIGNING_IN)
        async with self._lock:
            started = time.monotonic()
            try:
                run = await self._start("renew")
            except SigninError as error:
                raise LostAccess(str(error)) from None
            self.run = run
            try:
                await run.browser.call("Storage.setCookies", {"cookies": _settable(session.cookies)})
                renewed = await self._capture(run, time.monotonic() + RENEW_SECONDS, hold=False)
            except SigninError as error:
                log.info("a renewal ended: %s", error)
                if str(error) == SIGN_IN_AGAIN:
                    raise SignInAgain(SIGN_IN_AGAIN) from None
                raise LostAccess(str(error)) from None
            finally:
                run.ended = True
                await run.browser.close()
                self.run = None
            self._store.apply_renewal(connection, renewed)
            log.info("the token was renewed in %ds", time.monotonic() - started)

    async def stop(self) -> None:
        """End a sign-in or renewal under way (Disconnect, or the service stopping)."""
        await self.cancel()
        if self._renewal is not None and not self._renewal[1].done():
            self._renewal[1].cancel()
            try:
                await self._renewal[1]
            except (asyncio.CancelledError, LostAccess):
                pass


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
