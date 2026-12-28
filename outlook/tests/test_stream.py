"""The sign-in stream and the page's sign-in (openspec outlook-rest-streamed-signin,
D6): the WebSocket's checks, the closed input set, and what reaches the browser."""

from __future__ import annotations

import base64
import json
import logging
import re
import time

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocket, WebSocketDisconnect

from lollo_outlook import signin as signin_module
from lollo_outlook.app import create_app
from lollo_outlook.signin import Signin
from lollo_outlook.stream import MAX_TEXT, BadInput, Tickets, command

from .conftest import EMAIL, NAVIGATE, ORIGIN, PEER, SCRIPT_FETCH, make_jwt, outlook_token
from .test_signin import FakeChromium

JPEG = b"\xff\xd8\xff\xe0fake-jpeg"
CANARY = "CANARY_PASSWORD_7731"


# ── the closed set ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("message", "method", "check"),
    [
        ({"t": "pointer", "kind": "down", "x": 10, "y": 20.5, "button": "left", "clicks": 1, "mods": 0}, "Input.dispatchMouseEvent", {"type": "mousePressed", "x": 10.0, "y": 20.5, "button": "left", "clickCount": 1}),
        ({"t": "pointer", "kind": "move", "x": 1280, "y": 900, "button": "none", "clicks": 0, "mods": 8}, "Input.dispatchMouseEvent", {"type": "mouseMoved", "modifiers": 8}),
        ({"t": "wheel", "x": 1, "y": 1, "dx": 0, "dy": -120, "mods": 0}, "Input.dispatchMouseEvent", {"type": "mouseWheel", "deltaY": -120.0}),
        ({"t": "key", "kind": "down", "key": "a", "code": "KeyA", "mods": 0}, "Input.dispatchKeyEvent", {"type": "keyDown", "text": "a", "windowsVirtualKeyCode": 65}),
        ({"t": "key", "kind": "down", "key": "é", "code": "", "mods": 8}, "Input.dispatchKeyEvent", {"type": "keyDown", "text": "é"}),
        ({"t": "key", "kind": "down", "key": "a", "code": "KeyA", "mods": 2}, "Input.dispatchKeyEvent", {"type": "rawKeyDown"}),
        ({"t": "key", "kind": "down", "key": "Enter", "code": "Enter", "mods": 0}, "Input.dispatchKeyEvent", {"type": "keyDown", "text": "\r", "windowsVirtualKeyCode": 13}),
        ({"t": "key", "kind": "down", "key": "Backspace", "code": "Backspace", "mods": 0}, "Input.dispatchKeyEvent", {"type": "rawKeyDown", "windowsVirtualKeyCode": 8}),
        ({"t": "key", "kind": "up", "key": "Tab", "code": "Tab", "mods": 0}, "Input.dispatchKeyEvent", {"type": "keyUp"}),
        ({"t": "text", "text": "pässwörd 1!"}, "Input.insertText", {"text": "pässwörd 1!"}),
        ({"t": "text", "text": "x" * MAX_TEXT}, "Input.insertText", {}),
        ({"t": "viewport", "width": 390, "height": 600}, "Emulation.setDeviceMetricsOverride", {"width": 390, "height": 600, "mobile": False}),
    ],
)
def test_each_input_in_range_becomes_one_command(message, method, check):
    got_method, params = command(json.dumps(message), 1280, 900)
    assert got_method == method
    assert {k: params[k] for k in check} == check


@pytest.mark.parametrize(
    "message",
    [
        {"t": "pointer", "kind": "down", "x": 1281, "y": 0, "button": "left", "clicks": 1, "mods": 0},
        {"t": "pointer", "kind": "down", "x": -1, "y": 0, "button": "left", "clicks": 1, "mods": 0},
        {"t": "pointer", "kind": "down", "x": 1, "y": 0, "button": "back", "clicks": 1, "mods": 0},
        {"t": "pointer", "kind": "drag", "x": 1, "y": 0, "button": "left", "clicks": 1, "mods": 0},
        {"t": "pointer", "kind": "down", "x": 1, "y": 0, "button": "left", "clicks": 4, "mods": 0},
        {"t": "pointer", "kind": "down", "x": True, "y": 0, "button": "left", "clicks": 1, "mods": 0},
        {"t": "pointer", "kind": "down", "x": 1, "y": 0, "button": "left", "clicks": 1, "mods": 16},
        {"t": "wheel", "x": 1, "y": 1, "dx": 0, "dy": 5000, "mods": 0},
        {"t": "key", "kind": "down", "key": "F12", "code": "F12", "mods": 0},
        {"t": "key", "kind": "down", "key": "\u0007", "code": "", "mods": 0},
        {"t": "key", "kind": "down", "key": "ab", "code": "", "mods": 0},
        {"t": "key", "kind": "press", "key": "a", "code": "KeyA", "mods": 0},
        {"t": "text", "text": ""},
        {"t": "text", "text": "x" * (MAX_TEXT + 1)},
        {"t": "text", "text": "bell\u0007"},
        {"t": "viewport", "width": 4000, "height": 600},
        {"t": "viewport", "width": 100, "height": 600},
        {"t": "navigate", "url": "https://evil.example.com"},
        {"t": "eval", "expression": "1"},
        {"method": "Runtime.evaluate", "params": {"expression": "1"}},
        [],
        "text",
    ],
)
def test_anything_else_is_refused(message):
    with pytest.raises(BadInput):
        command(json.dumps(message), 1280, 900)


def test_line_breaks_and_tabs_in_pasted_text_are_dropped():
    assert command(json.dumps({"t": "text", "text": "p\u00e4ss 1!\r\n"}), 1280, 900) == ("Input.insertText", {"text": "p\u00e4ss 1!"})
    assert command(json.dumps({"t": "text", "text": "a\tb"}), 1280, 900) == ("Input.insertText", {"text": "ab"})
    assert command(json.dumps({"t": "text", "text": "\n"}), 1280, 900) is None


def test_a_binary_or_long_message_is_refused():
    for raw in (b"{}", "{" + " " * 5000 + "}", "not json"):
        with pytest.raises(BadInput):
            command(raw, 1280, 900)


def test_a_ticket_is_single_use_short_lived_and_the_persons_own():
    now = [0.0]
    tickets = Tickets(clock=lambda: now[0], ttl=60)
    one = tickets.issue(EMAIL)
    assert not tickets.redeem(one, "hal@example.com") and not tickets.redeem(one, EMAIL)
    two = tickets.issue(EMAIL)
    now[0] = 61
    assert not tickets.redeem(two, EMAIL)
    three = tickets.issue(EMAIL)
    assert tickets.redeem(three, EMAIL) and not tickets.redeem(three, EMAIL) and not tickets.redeem("", EMAIL)


# ── the page and the WebSocket ───────────────────────────────────────────────


@pytest.fixture
def browsers():
    return []


@pytest.fixture
def page(service, authenticator, signing_key, browsers, monkeypatch):
    monkeypatch.setattr(signin_module, "SETTLE_SECONDS", 0.3)

    async def opener(purpose):
        fake = FakeChromium(purpose)
        browsers.append(fake)
        return fake

    service.signin = Signin("ws://x:9000", "s" * 43, service.store, service.hosts, service.connect, opener)
    with TestClient(create_app(service, authenticator, ORIGIN), base_url=ORIGIN, follow_redirects=False, client=PEER) as client:
        client.headers["cf-access-jwt-assertion"] = make_jwt(signing_key)
        yield client


def csrf(page):
    return re.search(r'name="csrf" value="([^"]+)"', page.get("/outlook/", headers=NAVIGATE).text)[1]


def post(page, path, **form):
    form.setdefault("csrf", csrf(page))
    return page.post(f"/outlook{path}", data=form, headers={**NAVIGATE, "origin": ORIGIN})


def ticket(page):
    token = csrf(page)
    return page.post("/outlook/signin/ticket", content="{}", headers={**SCRIPT_FETCH, "origin": ORIGIN, "content-type": "application/json", "x-csrf-token": token})


def ws_headers(signing_key, origin=ORIGIN, **claims):
    return {"origin": origin, "cf-access-jwt-assertion": make_jwt(signing_key, **claims)}


def on_loop(page, work, *args):
    """Run what the browser does on the app's own loop, where Chromium's events arrive."""
    page.portal.call(lambda: work(*args))


def wait_for(done, seconds=3.0):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.02)


def test_the_page_offers_a_sign_in_and_starts_one(page, service, browsers):
    html = page.get("/outlook/", headers=NAVIGATE).text
    assert "Sign in to Outlook" in html and "bookmarklet" not in html.lower()
    r = post(page, "/signin/start")
    assert (r.status_code, r.headers["location"]) == (303, "/outlook/#signin")
    html = page.get("/outlook/", headers=NAVIGATE).text
    assert 'id="signin-screen"' in html and "Cancel" in html and "Check the address" in html
    assert service.signin.signing_in and browsers[0].purpose == "signin"
    assert post(page, "/signin/cancel").status_code == 303
    wait_for(lambda: not service.signin.signing_in)
    assert "Sign in to Outlook" in page.get("/outlook/", headers=NAVIGATE).text


def test_without_the_secret_the_page_says_to_run_lolloctl_up(page, service):
    service.signin._secret = ""
    html = page.get("/outlook/", headers=NAVIGATE).text
    assert "lolloctl up" in html and "Sign in to Outlook</button>" not in html
    assert post(page, "/signin/start").status_code == 409


def test_a_connected_person_can_sign_in_again(page, service):
    from .conftest import connect

    connect(service)
    html = page.get("/outlook/", headers=NAVIGATE).text
    assert "Connected as <strong>alfred@gmail.com</strong>" in html and "Sign in again" in html and "Disconnect" in html


def test_the_stream_shows_the_page_and_takes_input(page, service, browsers, signing_key, caplog):
    caplog.set_level(logging.DEBUG, "lollo_outlook")
    post(page, "/signin/start")
    wait_for(lambda: browsers and browsers[0].methods("Page.navigate"))
    fake = browsers[0]
    granted = ticket(page).json()
    assert granted["path"] == "/outlook/signin/ws"
    with page.websocket_connect(f"/outlook/signin/ws?ticket={granted['ticket']}", headers=ws_headers(signing_key)) as ws:
        address = json.loads(ws.receive_text())
        assert address == {"type": "address", "url": "https://outlook.office.com/mail/"}
        wait_for(lambda: fake.methods("Page.startScreencast"))
        [(started, session)] = fake.methods("Page.startScreencast")
        assert (started["format"], started["quality"], started["maxWidth"], session) == ("jpeg", 60, 1280, "p1")
        on_loop(page, fake.emit, "Page.screencastFrame", {"data": base64.b64encode(JPEG).decode(), "sessionId": 7, "metadata": {}}, "p1")
        assert ws.receive_bytes() == JPEG
        wait_for(lambda: fake.methods("Page.screencastFrameAck"))
        assert fake.methods("Page.screencastFrameAck")[0][0] == {"sessionId": 7}
        ws.send_text(json.dumps({"t": "viewport", "width": 390, "height": 600}))
        ws.send_text(json.dumps({"t": "text", "text": CANARY}))
        ws.send_text(json.dumps({"t": "key", "kind": "down", "key": "Enter", "code": "Enter", "mods": 0}))
        wait_for(lambda: fake.methods("Input.dispatchKeyEvent"))
        [(inserted, where)] = fake.methods("Input.insertText")
        assert inserted == {"text": CANARY} and where == "p1"
        assert fake.methods("Emulation.setDeviceMetricsOverride")[-1][0]["width"] == 390
        assert fake.methods("Page.startScreencast")[-1][0]["maxWidth"] == 390
        # A popup is shown until it closes.
        on_loop(page, fake.emit, "Target.attachedToTarget", {"sessionId": "p2", "targetInfo": {"type": "page", "url": "https://login.microsoftonline.com/x"}})
        assert json.loads(ws.receive_text()) == {"type": "address", "url": "https://login.microsoftonline.com/x"}
        ws.send_text(json.dumps({"t": "pointer", "kind": "down", "x": 5, "y": 5, "button": "left", "clicks": 1, "mods": 0}))
        wait_for(lambda: fake.methods("Input.dispatchMouseEvent"))
        assert fake.methods("Input.dispatchMouseEvent")[0][1] == "p2"
        # Outlook calls its API: the sign-in ends, and the viewer is told.
        on_loop(page, fake.page_request, "https://outlook.office.com/api/v2.0/me", outlook_token())
        while (message := json.loads(ws.receive_text()))["type"] != "end":
            pass
        assert message == {"type": "end", "outcome": "connected"}
    assert service.store.account == EMAIL
    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert CANARY not in logged


def test_the_viewer_is_told_when_sharepoint_opens(page, service, browsers, signing_key):
    from .sharepoint import SITES, turn_on

    turn_on(service, "/sites/finance", connected=False)
    service.use_signin(service.signin)
    post(page, "/signin/start")
    wait_for(lambda: browsers and browsers[0].methods("Page.navigate"))
    html = page.get("/outlook/", headers=NAVIGATE).text
    # Both texts are on the page, SharePoint's hidden until its step.
    assert '<span data-step="outlook teams">Outlook</span><span data-step="sharepoint" hidden>SharePoint</span>' in html
    assert '<p class="muted" data-step="sharepoint" hidden>Outlook is connected.' in html
    assert '<p class="muted" data-step="teams" hidden>Outlook is connected. Now Teams connects by itself' in html
    granted = ticket(page).json()
    with page.websocket_connect(f"/outlook/signin/ws?ticket={granted['ticket']}", headers=ws_headers(signing_key)) as ws:
        run = service.signin.run
        wait_for(lambda: run.unwatched_for() == 0)
        browsers[0].on_navigate = lambda url: browsers[0].shows_form() if SITES in url else None
        browsers[0].shows_form = lambda: setattr(browsers[0], "form", True)
        on_loop(page, browsers[0].page_request, "https://outlook.office.com/api/v2.0/me", outlook_token())
        while (message := json.loads(ws.receive_text()))["type"] != "step":
            pass
        assert message == {"type": "step", "step": "sharepoint"} and service.signin.step == "sharepoint"
        html = page.get("/outlook/", headers=NAVIGATE).text
        assert '<span data-step="outlook teams" hidden>Outlook</span><span data-step="sharepoint">SharePoint</span>' in html
    wait_for(lambda: run.unwatched_for() > 0)
    post(page, "/signin/cancel")
    wait_for(lambda: not service.signin.signing_in)


def test_input_after_the_end_reaches_no_browser(page, service, browsers, signing_key):
    post(page, "/signin/start")
    wait_for(lambda: browsers and browsers[0].methods("Page.navigate"))
    fake = browsers[0]
    granted = ticket(page).json()
    with page.websocket_connect(f"/outlook/signin/ws?ticket={granted['ticket']}", headers=ws_headers(signing_key)) as ws:
        ws.receive_text()
        post(page, "/signin/cancel")
        while (message := json.loads(ws.receive_text()))["type"] != "end":
            pass
        assert message["outcome"] == "cancelled"
        try:
            ws.send_text(json.dumps({"t": "text", "text": CANARY}))
        except WebSocketDisconnect:
            pass
    assert not fake.methods("Input.insertText")


def test_a_message_outside_the_set_closes_the_stream(page, service, browsers, signing_key):
    post(page, "/signin/start")
    wait_for(lambda: browsers and browsers[0].methods("Page.navigate"))
    granted = ticket(page).json()
    with page.websocket_connect(f"/outlook/signin/ws?ticket={granted['ticket']}", headers=ws_headers(signing_key)) as ws:
        ws.receive_text()
        ws.send_text(json.dumps({"t": "navigate", "url": "https://evil.example.com"}))
        with pytest.raises(WebSocketDisconnect):
            while True:
                ws.receive_text()
    assert not browsers[0].methods("Runtime.evaluate") or all(
        "evil" not in json.dumps(p) for p, _ in browsers[0].methods("Runtime.evaluate")
    )
    # The sign-in itself goes on; the page can show it again.
    assert service.signin.signing_in and ticket(page).status_code == 200


@pytest.mark.parametrize(
    "case",
    ["another site", "no origin", "lettuce's token", "no ticket", "a used ticket", "a made-up ticket", "fetch metadata"],
)
def test_the_stream_is_refused_from_anywhere_but_the_page(page, service, browsers, signing_key, case):
    post(page, "/signin/start")
    wait_for(lambda: browsers and browsers[0].methods("Page.navigate"))
    granted = ticket(page).json()["ticket"]
    headers = ws_headers(signing_key)
    url = f"/outlook/signin/ws?ticket={granted}"
    if case == "another site":
        headers["origin"] = "https://evil.example.com"
    elif case == "no origin":
        del headers["origin"]
    elif case == "lettuce's token":
        headers = ws_headers(signing_key, aud=["lettuce-aud"])
    elif case == "no ticket":
        url = "/outlook/signin/ws"
    elif case == "a used ticket":
        with page.websocket_connect(url, headers=ws_headers(signing_key)) as ws:
            ws.receive_text()
    elif case == "a made-up ticket":
        url = "/outlook/signin/ws?ticket=" + "a" * 43
    elif case == "fetch metadata":
        headers["sec-fetch-site"] = "cross-site"
    with pytest.raises(WebSocketDisconnect) as closed, page.websocket_connect(url, headers=headers) as ws:
        ws.receive_text()
    assert closed.value.code == 1008


def test_one_viewer_at_a_time(page, service, browsers, signing_key):
    post(page, "/signin/start")
    wait_for(lambda: browsers and browsers[0].methods("Page.navigate"))
    first = ticket(page).json()["ticket"]
    with page.websocket_connect(f"/outlook/signin/ws?ticket={first}", headers=ws_headers(signing_key)) as ws:
        ws.receive_text()
        assert ticket(page).status_code == 409
    wait_for(lambda: ticket(page).status_code == 200)


def test_a_viewer_gone_while_the_stream_opens_does_not_block_the_next(page, service, browsers, signing_key, monkeypatch):
    post(page, "/signin/start")
    wait_for(lambda: browsers and browsers[0].methods("Page.navigate"))

    async def gone(self, *args, **kwargs):
        raise RuntimeError("the browser went away")

    with monkeypatch.context() as during:
        during.setattr(WebSocket, "accept", gone)
        with pytest.raises((WebSocketDisconnect, RuntimeError)):
            first = ticket(page).json()["ticket"]
            with page.websocket_connect(f"/outlook/signin/ws?ticket={first}", headers=ws_headers(signing_key)):
                pass
    assert ticket(page).status_code == 200


def test_no_ticket_without_a_sign_in(page):
    assert ticket(page).status_code == 409


def test_a_refused_host_is_shown_and_allowed_on_the_page(page, service, settings):
    service.hosts.note_refused("sso.example.com")
    html = page.get("/outlook/", headers=NAVIGATE).text
    assert "<code>sso.example.com</code> was refused." in html
    assert post(page, "/signin/hosts/allow", host="sso.example.com").headers["location"] == "/outlook/#hosts"
    assert service.hosts.allowed() == ["sso.example.com"]
    assert "Hosts you allowed" in page.get("/outlook/", headers=NAVIGATE).text
    r = post(page, "/signin/hosts/allow", host="https://evil.example.com/x")
    assert r.status_code == 400 and "not a host name" in r.text
    post(page, "/signin/hosts/remove", host="sso.example.com")
    assert service.hosts.allowed() == []
    # The forms need their token and the page's origin.
    r = page.post("/outlook/signin/hosts/allow", data={"host": "x.example.com"}, headers={**NAVIGATE, "origin": ORIGIN})
    assert r.status_code == 403 and service.hosts.allowed() == []
