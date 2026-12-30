"""Sign-in and renewal over DevTools, against a fake peer that plays what Chromium
would send (openspec outlook-rest-streamed-signin, D5)."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

import pytest

from lollo_outlook import signin as signin_module
from lollo_outlook.config import HTTP_TIMEOUT_SECONDS
from lollo_outlook.signin import MAIL_URLS, RENEWAL_LATE, SIGN_IN_AGAIN, SIGNING_IN, Signin, SigninError, is_api
from lollo_outlook.tokens import LostAccess

from .conftest import EMAIL, connect, outlook_token, session

pytestmark = pytest.mark.anyio

AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36"
COOKIES = [
    {"name": "OutlookSession", "value": "outlook-cookie-new-1234567890", "domain": "outlook.office.com", "path": "/", "expires": -1, "httpOnly": True, "secure": True},
    {"name": "ESTSAUTHPERSISTENT", "value": "sign-in-cookie-new-1234567890", "domain": ".login.microsoftonline.com", "path": "/", "expires": 2e9, "secure": True, "sameSite": "None"},
    {"name": "track", "value": "tracker-cookie-1234567890", "domain": ".tracker.example.com", "path": "/"},
]


class FakeChromium:
    """What lollo-outlook sees over the supervisor's WebSocket. `on_navigate`
    plays what a navigation brings; `form` says whether a sign-in form shows."""

    def __init__(self, purpose: str):
        self.purpose = purpose
        self.calls: list[tuple[str, dict[str, Any], str | None]] = []
        self._listeners: list[Any] = []
        self.closed: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        self.on_navigate = lambda url: None
        self.form = False
        self.cookies = COOKIES

    def listen(self, listener):
        self._listeners.append(listener)
        return lambda: None

    def emit(self, method: str, params: dict[str, Any], session: str | None = None) -> None:
        for listener in list(self._listeners):
            listener(method, params, session)

    def later(self, method: str, params: dict[str, Any], session: str | None = None, delay: float = 0.0) -> None:
        asyncio.get_running_loop().call_later(delay, self.emit, method, params, session)

    def _answer(self, method: str, params: dict[str, Any], session: str | None) -> dict[str, Any]:
        if method == "Browser.getVersion":
            return {"userAgent": AGENT}
        if method == "Target.setAutoAttach" and session is None:
            self.later("Target.attachedToTarget", {"sessionId": "p1", "targetInfo": {"type": "page", "url": "about:blank"}})
        if method == "Page.navigate":
            self.later("Page.frameNavigated", {"frame": {"id": "f", "url": params["url"]}}, session)
            asyncio.get_running_loop().call_soon(self.on_navigate, params["url"])
        if method == "Runtime.evaluate":
            return {"result": {"type": "boolean", "value": self.form}}
        if method == "Storage.getCookies":
            return {"cookies": self.cookies}
        return {}

    def send(self, method, params=None, session=None):
        self.calls.append((method, params or {}, session))
        future = asyncio.get_running_loop().create_future()
        if self.closed.done():
            future.set_exception(SigninError("closed"))
        else:
            future.set_result({"id": 0, "result": self._answer(method, params or {}, session)})
        return future

    async def call(self, method, params=None, session=None):
        return (await self.send(method, params, session))["result"]

    async def close(self):
        if not self.closed.done():
            self.closed.set_result(None)

    def methods(self, name: str) -> list[tuple[dict[str, Any], str | None]]:
        return [(p, s) for m, p, s in self.calls if m == name]

    # What Outlook on the web does once it is loaded.
    def page_request(self, url: str, token: str, session: str = "p1", delay: float = 0.01) -> None:
        self.later(
            "Network.requestWillBeSent",
            {"requestId": "r1", "request": {"url": url, "headers": {"Authorization": f"Bearer {token}"}}},
            session,
            delay,
        )

    def worker_request(self, url: str, token: str, delay: float = 0.01) -> None:
        # A service worker's: the headers as sent come first, without the URL.
        self.later("Target.attachedToTarget", {"sessionId": "w1", "targetInfo": {"type": "service_worker", "url": "https://outlook.office.com/sw.js"}}, None, delay)
        self.later("Network.requestWillBeSentExtraInfo", {"requestId": "r9", "headers": {"authorization": f"Bearer {token}"}}, "w1", delay * 2)
        self.later("Network.requestWillBeSent", {"requestId": "r9", "request": {"url": url, "headers": {}}}, "w1", delay * 3)


@pytest.fixture
def browsers():
    return []


@pytest.fixture
def signin(service, browsers, monkeypatch):
    """The service with its sign-in driven by FakeChromium; `prepare` is called on
    each new browser."""
    monkeypatch.setattr(signin_module, "SETTLE_SECONDS", 0.3)
    monkeypatch.setattr(signin_module, "HOLD_POLL_SECONDS", 0.05)
    monkeypatch.setattr(signin_module, "AFTER_SIGNIN_SECONDS", 0.2)

    async def opener(purpose):
        fake = FakeChromium(purpose)
        signin.prepare(fake)
        browsers.append(fake)
        return fake

    signin = Signin("ws://lollo-outlook-signin:9000", "s" * 43, service.store, service.hosts, service.connect, opener)
    signin.prepare = lambda fake: None
    service.signin = signin
    service.client.use_renewer(signin.renew)
    return signin


async def finished(signin: Signin, seconds: float = 5.0) -> str:
    end = time.monotonic() + seconds
    while signin.signing_in and time.monotonic() < end:
        await asyncio.sleep(0.02)
    await asyncio.sleep(0.01)
    return signin.outcome


# ── capture ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("url", "api"),
    [
        ("https://outlook.office.com/api/v2.0/me/messages", True),
        ("https://outlook.office365.com/ows/beta/x", True),
        ("https://outlook.cloud.microsoft/owa/service.svc", True),
        ("https://outlook.office365.com.mcas.ms/api/v2.0/me", True),
        ("https://outlook.office.com/mail/", False),
        ("https://graph.microsoft.com/v1.0/me", False),
        ("https://evil.example.com/api/v2.0/me?outlook.office.com", False),
        ("https://evil.mcas.ms/api/x", False),
    ],
)
def test_which_requests_carry_outlooks_token(url, api):
    assert is_api(url) is api


async def test_a_sign_in_takes_the_token_from_a_page_request(service, signin, browsers):
    signin.prepare = lambda fake: setattr(fake, "on_navigate", lambda url: fake.page_request("https://outlook.office.com/api/v2.0/me/messages", outlook_token()))
    await signin.begin()
    assert await finished(signin) == "connected"
    [fake] = browsers
    assert service.store.account == EMAIL and service.store.session.oid == "oid-1"
    # Only Microsoft's cookies are kept; the browser is closed.
    assert {c["name"] for c in service.store.session.cookies} == {"OutlookSession", "ESTSAUTHPERSISTENT"}
    assert fake.closed.done()
    [(navigated, _)] = fake.methods("Page.navigate")
    assert navigated["url"] == MAIL_URLS[0]
    # Each target ran only once it was watched, and looks like a desktop Chrome.
    assert fake.methods("Runtime.runIfWaitingForDebugger") and fake.methods("Browser.setDownloadBehavior")
    [(override, _)] = fake.methods("Network.setUserAgentOverride")
    assert override["userAgentMetadata"]["brands"][0] == {"brand": "Chromium", "version": "156"}


async def test_a_sign_in_takes_the_token_from_a_service_worker(service, signin):
    signin.prepare = lambda fake: setattr(fake, "on_navigate", lambda url: fake.worker_request("https://outlook.office.com/api/v2.0/me/mailfolders", outlook_token()))
    await signin.begin()
    assert await finished(signin) == "connected" and service.store.account == EMAIL


async def test_an_mcas_tenant_is_tried_in_turn(service, signin, browsers):
    def mcas(fake):
        fake.on_navigate = lambda url: ".mcas.ms" in url and fake.page_request(
            "https://outlook.office365.com.mcas.ms/api/v2.0/me", outlook_token()
        )

    signin.prepare = mcas
    await signin.begin()
    assert await finished(signin) == "connected"
    assert [p["url"] for p, _ in browsers[0].methods("Page.navigate")] == list(MAIL_URLS[:2])


async def test_a_token_that_is_not_usable_is_passed_over(service, signin, caplog):
    caplog.set_level(logging.INFO, "lollo_outlook")
    bad, good = outlook_token(oid=None), outlook_token()

    def two(fake):
        def go(url):
            fake.page_request("https://outlook.office.com/api/v2.0/me", bad)
            fake.later(
                "Network.requestWillBeSent",
                {"requestId": "r2", "request": {"url": "https://outlook.office.com/api/v2.0/me", "headers": {"authorization": f"Bearer {good}"}}},
                "p1",
                0.1,
            )

        fake.on_navigate = go

    signin.prepare = two
    await signin.begin()
    assert await finished(signin) == "connected"
    assert service.store.session.token == good
    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert "names no account" in logged and bad not in logged and good not in logged


async def test_nothing_navigates_while_a_sign_in_form_is_on_screen(service, signin, browsers):
    def form(fake):
        fake.form = True
        fake.on_navigate = lambda url: fake.later("Page.frameNavigated", {"frame": {"id": "f", "url": "https://login.microsoftonline.com/common/oauth2/authorize"}}, "p1", 0.01)

    signin.prepare = form
    await signin.begin()
    await asyncio.sleep(1.0)
    [fake] = browsers
    assert len(fake.methods("Page.navigate")) == 1 and signin.signing_in
    # The person finishes; Outlook loads and calls its API.
    fake.form = False
    fake.later("Page.frameNavigated", {"frame": {"id": "f", "url": "https://outlook.office.com/mail/"}}, "p1")
    fake.page_request("https://outlook.office.com/api/v2.0/me", outlook_token())
    assert await finished(signin) == "connected"
    assert len(fake.methods("Page.navigate")) == 1


async def test_a_sign_in_ends_after_its_cap(service, signin, monkeypatch):
    monkeypatch.setattr(signin_module, "SIGNIN_SECONDS", 1.5)
    await signin.begin()
    assert await finished(signin) == "timeout" and service.store.session is None


async def test_cancel_and_disconnect_end_a_sign_in(service, signin, browsers):
    await signin.begin()
    await signin.cancel()
    assert signin.outcome == "cancelled" and browsers[0].closed.done() and not signin.signing_in
    await signin.begin()
    await service.disconnect()
    assert browsers[1].closed.done() and not signin.signing_in and service.store.session is None


async def test_without_the_browser_a_sign_in_says_why(service, signin):
    async def down(purpose):
        raise SigninError(signin_module.NOT_RUNNING)

    signin._open = down
    with pytest.raises(SigninError, match="sandbox"):
        await signin.begin()
    assert not signin._lock.locked()


# ── renewal ──────────────────────────────────────────────────────────────────


def renews(fake):
    fake.on_navigate = lambda url: fake.page_request("https://outlook.office.com/api/v2.0/me", outlook_token(exp=int(time.time()) + 7200))


async def test_a_renewal_before_a_read(service, signin, browsers, fake_outlook):
    connect(service, expires_in=10)
    old = service.store.session
    signin.prepare = renews
    await service.client.list_folders()
    [fake] = browsers
    assert fake.purpose == "renew" and fake.closed.done()
    # The kept cookies were set first, and no picture is loaded.
    [(set_cookies, _)] = fake.methods("Storage.setCookies")
    assert {c["name"] for c in set_cookies["cookies"]} == {c["name"] for c in old.cookies}
    [(fetch, _)] = fake.methods("Fetch.enable")
    assert {p["resourceType"] for p in fetch["patterns"]} == {"Image", "Media", "Font"}
    session = service.store.session
    assert session.token != old.token and session.expires_at > time.time() + 3600
    assert fake_outlook.requests[-1].headers["authorization"] == f"Bearer {session.token}"


async def test_two_calls_share_one_renewal(service, signin, browsers):
    connect(service, expires_in=10)
    signin.prepare = renews
    await asyncio.gather(service.client.list_folders(), service.client.list_folders())
    assert len(browsers) == 1


async def test_a_sign_in_form_ends_a_renewal_at_once(service, signin, browsers):
    connect(service, expires_in=10)

    def expired(fake):
        fake.on_navigate = lambda url: fake.later("Page.frameNavigated", {"frame": {"id": "f", "url": "https://login.microsoftonline.com/common/login"}}, "p1", 0.01)

    signin.prepare = expired
    started = time.monotonic()
    with pytest.raises(LostAccess, match="sign in again"):
        await service.client.list_folders()
    assert time.monotonic() - started < 2 and len(browsers[0].methods("Page.navigate")) == 1
    assert browsers[0].closed.done() and not signin._lock.locked()


async def test_a_renewal_that_finds_nothing_ends_at_its_cap(service, signin, monkeypatch):
    monkeypatch.setattr(signin_module, "RENEW_SECONDS", 0.5)
    monkeypatch.setattr(signin_module, "SETTLE_SECONDS", 0.1)
    connect(service, expires_in=10)
    with pytest.raises(LostAccess, match="sign in again"):
        await service.client.list_folders()


async def test_a_slow_renewal_ends_at_its_total_cap(service, signin, monkeypatch):
    monkeypatch.setattr(signin_module, "RENEW_TOTAL_SECONDS", 0.5)
    connect(service, expires_in=10)

    async def stuck(purpose):
        await asyncio.sleep(30)

    signin._open = stuck
    started = time.monotonic()
    with pytest.raises(LostAccess, match="sign in again"):
        await service.client.list_folders()
    assert time.monotonic() - started < 2


def test_a_tool_call_with_a_renewal_fits_in_the_bridges_time():
    # The gate gives back what a renewal took (outlook_client.renewal_seconds), so a
    # call is at most the renewal's cap and one API call past the gate's own waits.
    assert signin_module.RENEW_TOTAL_SECONDS + HTTP_TIMEOUT_SECONDS < 120


async def test_a_call_during_a_sign_in_is_answered_at_once(service, signin):
    connect(service, expires_in=10)
    await signin.begin()
    started = time.monotonic()
    with pytest.raises(LostAccess) as raised:
        await service.client.list_folders()
    assert str(raised.value) == SIGNING_IN and time.monotonic() - started < 1
    await signin.cancel()


async def test_a_disconnect_during_a_renewal_stores_nothing(service, signin, settings):
    connect(service, expires_in=10)
    gate = asyncio.Event()

    def slow(fake):
        async def later():
            await gate.wait()
            fake.page_request("https://outlook.office.com/api/v2.0/me", outlook_token())

        fake.on_navigate = lambda url: asyncio.ensure_future(later())

    signin.prepare = slow
    call = asyncio.ensure_future(service.client.list_folders())
    await asyncio.sleep(0.2)
    await service.disconnect()
    gate.set()
    with pytest.raises(LostAccess):
        await call
    from lollo_outlook.tokens import SessionStore

    assert service.store.session is None and SessionStore(settings).session is None


async def test_a_renewal_as_another_account_is_refused(service, signin):
    connect(service, expires_in=10)
    signin.prepare = lambda fake: setattr(fake, "on_navigate", lambda url: fake.page_request("https://outlook.office.com/api/v2.0/me", outlook_token(oid="oid-2", upn="hal@example.com")))
    with pytest.raises(LostAccess, match="another account"):
        await service.client.list_folders()
    assert service.store.account == EMAIL


async def test_nothing_secret_is_logged(service, signin, caplog):
    caplog.set_level(logging.DEBUG, "lollo_outlook")
    token = outlook_token()
    signin.prepare = lambda fake: setattr(fake, "on_navigate", lambda url: fake.page_request("https://outlook.office.com/api/v2.0/me/messages?x=CANARY_PATH", token))
    await signin.begin()
    assert await finished(signin) == "connected"
    logged = "\n".join(r.getMessage() for r in caplog.records)
    for secret in (token, "outlook-cookie-new", "sign-in-cookie-new", "CANARY_PATH", "s" * 43):
        assert secret not in logged


def test_the_service_fixture_session_helper_is_usable():
    assert session().anchor == "PUID:oid-1@tid-1"


# ── what the review found ────────────────────────────────────────────────────


async def test_a_live_token_is_used_while_a_sign_in_keeps_the_renewal_from_running(service, signin, fake_outlook):
    # Four minutes left: the renewal can't run during the person's sign-in, so the
    # current token serves the call.
    connect(service, expires_in=240)
    token = service.store.session.token
    await signin.begin()
    await service.client.list_folders()
    assert fake_outlook.requests[-1].headers["authorization"] == f"Bearer {token}"
    await signin.cancel()


async def test_a_refused_renewal_is_remembered_until_the_person_signs_in(service, signin, browsers):
    connect(service, expires_in=240)

    def expired(fake):
        fake.on_navigate = lambda url: fake.later("Page.frameNavigated", {"frame": {"id": "f", "url": "https://login.microsoftonline.com/common/login"}}, "p1", 0.01)

    signin.prepare = expired
    # Microsoft asks for the person: the call says so, though the token has time left.
    with pytest.raises(LostAccess, match="sign in again"):
        await service.client.list_folders()
    assert service.status()["signin"]["message"] == SIGN_IN_AGAIN
    # The next calls answer at once, without starting Chromium again.
    started = time.monotonic()
    with pytest.raises(LostAccess, match="sign in again"):
        await service.client.list_folders()
    assert len(browsers) == 1 and time.monotonic() - started < 0.5
    # A new sign-in is a new connection: renewals run again.
    connect(service, expires_in=3600)
    assert service.status()["signin"]["message"] == ""


def runs_out(monkeypatch, signin, cap):
    """A renewal that ends at one of its two caps: no token in time, or a browser that won't open."""
    monkeypatch.setattr(signin_module, cap, 0.3)
    monkeypatch.setattr(signin_module, "SETTLE_SECONDS", 0.05)
    tries = []

    async def stuck(purpose):
        tries.append(purpose)
        await asyncio.sleep(30)

    working = signin._open

    async def silent_page(purpose):
        tries.append(purpose)
        return await working(purpose)

    signin._open = stuck if cap == "RENEW_TOTAL_SECONDS" else silent_page
    return tries, working


CAPS = pytest.mark.parametrize("cap", ["RENEW_SECONDS", "RENEW_TOTAL_SECONDS"])


@CAPS
async def test_a_renewal_that_ran_out_of_time_is_tried_again_after_a_wait(service, signin, monkeypatch, cap):
    monkeypatch.setattr(signin_module, "RENEW_RETRY_SECONDS", 1.0)
    connect(service, expires_in=10)
    tries, working = runs_out(monkeypatch, signin, cap)
    with pytest.raises(LostAccess, match="sign in again"):
        await service.client.list_folders()
    assert service.status()["signin"]["message"] == RENEWAL_LATE and signin.expired is None
    # Within the wait a call answers at once, without starting Chromium.
    started = time.monotonic()
    with pytest.raises(LostAccess, match="sign in again"):
        await service.client.list_folders()
    assert len(tries) == 1 and time.monotonic() - started < 0.2
    # After it, the next call tries again; the person does nothing.
    await asyncio.sleep(1.0)
    monkeypatch.setattr(signin_module, cap, 5.0)
    signin._open, signin.prepare = working, renews
    old = service.store.session.token
    await service.client.list_folders()
    assert service.store.session.token != old and service.status()["signin"]["message"] == ""


@CAPS
async def test_the_token_is_used_while_it_lasts_after_a_renewal_ran_out_of_time(service, signin, monkeypatch, fake_outlook, cap):
    connect(service, expires_in=240)
    token = service.store.session.token
    tries, _ = runs_out(monkeypatch, signin, cap)
    for _ in range(3):
        await service.client.list_folders()
        assert fake_outlook.requests[-1].headers["authorization"] == f"Bearer {token}"
    assert len(tries) == 1


async def test_a_new_sign_in_ends_the_wait(service, signin, monkeypatch):
    connect(service, expires_in=10)
    _, working = runs_out(monkeypatch, signin, "RENEW_TOTAL_SECONDS")
    with pytest.raises(LostAccess):
        await service.client.list_folders()
    connect(service, expires_in=10)  # the person signed in again: a new connection
    assert service.status()["signin"]["message"] == ""
    monkeypatch.setattr(signin_module, "RENEW_TOTAL_SECONDS", 5.0)
    signin._open, signin.prepare = working, renews
    await service.client.list_folders()


def test_the_wait_after_a_renewal_that_ran_out_of_time_is_five_minutes():
    assert signin_module.RENEW_RETRY_SECONDS == 300


async def test_a_company_sign_in_page_is_never_navigated_away_from(service, signin, browsers):
    # An identity provider's second factor shows no password or email field.
    def idp(fake):
        fake.on_navigate = lambda url: fake.later("Page.frameNavigated", {"frame": {"id": "f", "url": "https://sso.example.com/mfa/push"}}, "p1", 0.01)

    signin.prepare = idp
    await signin.begin()
    await asyncio.sleep(1.5)
    [fake] = browsers
    assert len(fake.methods("Page.navigate")) == 1 and signin.signing_in
    fake.later("Page.frameNavigated", {"frame": {"id": "f", "url": "https://outlook.office.com/mail/"}}, "p1")
    fake.page_request("https://outlook.office.com/api/v2.0/me", outlook_token())
    assert await finished(signin) == "connected"


async def test_a_sign_in_on_a_refused_host_ends_and_says_so(service, signin, browsers):
    def refused(fake):
        def go(url):
            service.hosts.note_refused("sso.example.com")
            fake.later("Page.frameNavigated", {"frame": {"id": "f", "url": "chrome-error://chromewebdata/", "unreachableUrl": "https://sso.example.com/login"}}, "p1", 0.01)

        fake.on_navigate = go

    signin.prepare = refused
    await signin.begin()
    outcome = await finished(signin)
    assert "sso.example.com" in outcome and "allow it below" in outcome
    status = service.status()["signin"]
    assert status["refused"] == ["sso.example.com"] and status["stopped_by"] == "sso.example.com"
    # A new sign-in ends it at once, and so would allowing the host.
    signin.prepare = lambda fake: None
    await signin.begin()
    assert service.status()["signin"]["stopped_by"] == ""
    await signin.cancel()
    signin.prepare = refused
    await signin.begin()
    await finished(signin)
    assert service.status()["signin"]["stopped_by"] == "sso.example.com"
    service.hosts.allow("sso.example.com")
    assert service.status()["signin"]["stopped_by"] == ""


async def test_a_sign_in_that_works_is_stopped_by_no_refused_host(service, signin):
    def prepare(fake):
        def go(url):
            for host in ("ads.example.com", "cdn.example.net"):
                service.hosts.note_refused(host)
            fake.page_request("https://outlook.office.com/api/v2.0/me", outlook_token())

        fake.on_navigate = go

    signin.prepare = prepare
    await signin.begin()
    assert await finished(signin) == "connected"
    status = service.status()["signin"]
    assert len(status["refused"]) == 2 and status["stopped_by"] == ""


async def test_opening_waits_while_the_supervisor_is_still_stopping_the_last_chromium(monkeypatch):
    from websockets.asyncio.server import serve
    from websockets.datastructures import Headers
    from websockets.http11 import Response

    from lollo_outlook.signin import Browser

    monkeypatch.setattr(signin_module, "BUSY_POLL_SECONDS", 0.05)
    answers = iter([409, 409])

    def busy(connection, request):
        status = next(answers, None)
        return Response(status, "busy", Headers()) if status else None

    async def handler(ws):
        await ws.wait_closed()

    async with serve(handler, "127.0.0.1", 0, process_request=busy) as server:
        port = server.sockets[0].getsockname()[1]
        browser = await Browser.open(f"ws://127.0.0.1:{port}", "s" * 43, "renew")
        await browser.close()
        # Busy for longer than BUSY_SECONDS: said as busy, never as not running.
        monkeypatch.setattr(signin_module, "BUSY_SECONDS", 0.2)
        answers = iter([409] * 100)
        with pytest.raises(SigninError, match="busy"):
            await Browser.open(f"ws://127.0.0.1:{port}", "s" * 43, "renew")


class SilentSocket:
    """A sign-in browser that took the connection and answers nothing, as on a host under load."""

    def __init__(self):
        self._gone = asyncio.Event()

    async def send(self, message):
        pass

    async def close(self):
        self._gone.set()

    async def __aiter__(self):
        await self._gone.wait()
        return
        yield


async def silent(purpose):
    return signin_module.Browser(SilentSocket())


async def test_a_browser_that_does_not_answer_is_no_refusal_by_microsoft(service, signin, monkeypatch, fake_outlook):
    """The token is used while it lasts, and the next call tries a renewal again."""
    monkeypatch.setattr(signin_module, "CALL_SECONDS", 0.05)
    connect(service, expires_in=120)
    working, signin._open = signin._open, silent
    await service.client.list_folders()
    assert signin.expired != service.store.connection and not signin._lock.locked()
    signin._open, signin.prepare = working, renews
    old = service.store.session.token
    await service.client.list_folders()
    assert service.store.session.token != old


async def test_a_sign_in_the_browser_does_not_answer_says_so(signin, monkeypatch):
    monkeypatch.setattr(signin_module, "CALL_SECONDS", 0.05)
    signin._open = silent
    with pytest.raises(SigninError, match="did not answer"):
        await signin.begin()
    assert not signin.signing_in and not signin._lock.locked()
