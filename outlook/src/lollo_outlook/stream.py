"""The sign-in stream: the person sees the sign-in browser's page and types into
it, from the Outlook page (openspec outlook-rest-streamed-signin, D6).

The page fetches a single-use ticket with its form token, then opens
/outlook/signin/ws?ticket=... The WebSocket needs the lollo's Access token, the
page's Origin and that ticket, and only one is open at a time.

- **Out:** the page's picture as JPEG frames (Page.startScreencast, quality 60,
  at most the viewer's size and 1280x900), each acknowledged after it was sent, so
  a slow phone gets fewer frames instead of a queue; and, as JSON text, the address
  of the page shown, which service is being opened once that is SharePoint, a note
  when a dialog was dismissed, and how the sign-in ended.
- **In:** a closed set of JSON messages, each checked for type and range: pointer,
  wheel, key, text and viewport size. Anything else closes the stream. Input goes
  only to a sign-in under way, never to a renewal.

Keys and text are never logged, and frames are never kept.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import secrets
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from .signin import OUTLOOK, Run, SigninError

log = logging.getLogger("lollo_outlook.stream")

TICKET_TTL_SECONDS = 60.0
MAX_WIDTH, MAX_HEIGHT = 1280, 900
MIN_WIDTH, MIN_HEIGHT = 320, 320
JPEG_QUALITY = 60
MAX_TEXT = 1000
MAX_MESSAGE = 4096
POLL_SECONDS = 0.2
# Modifiers as DevTools counts them: Alt 1, Ctrl 2, Meta 4, Shift 8.
MAX_MODIFIERS = 15
BUTTONS = ("none", "left", "middle", "right")
# Keys that are not a character, with the code Windows gives them (what DevTools
# needs for a key to act), and the text some of them type.
SPECIAL_KEYS: dict[str, tuple[int, str]] = {
    "Enter": (13, "\r"),
    "Tab": (9, ""),
    "Backspace": (8, ""),
    "Delete": (46, ""),
    "Escape": (27, ""),
    "ArrowLeft": (37, ""),
    "ArrowUp": (38, ""),
    "ArrowRight": (39, ""),
    "ArrowDown": (40, ""),
    "Home": (36, ""),
    "End": (35, ""),
    "PageUp": (33, ""),
    "PageDown": (34, ""),
    " ": (32, " "),
}


class BadInput(Exception):
    """A message outside the closed set: the stream closes."""


@dataclass
class Ticket:
    email: str
    expires: float


class Tickets:
    """Single-use, short-lived tickets for the stream's WebSocket."""

    def __init__(self, clock: Callable[[], float] = time.monotonic, ttl: float = TICKET_TTL_SECONDS) -> None:
        self._clock = clock
        self._ttl = ttl
        self._items: dict[str, Ticket] = {}

    def issue(self, email: str) -> str:
        now = self._clock()
        for key in [k for k, t in self._items.items() if t.expires < now]:
            del self._items[key]
        token = secrets.token_urlsafe(32)
        self._items[token] = Ticket(email, now + self._ttl)
        return token

    def redeem(self, token: str, email: str) -> bool:
        ticket = self._items.pop(token, None) if token else None
        return ticket is not None and ticket.expires >= self._clock() and ticket.email == email


# ── input: the closed set ────────────────────────────────────────────────────


def _int(message: dict[str, Any], key: str, low: int, high: int) -> int:
    value = message.get(key)
    if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
        raise BadInput(key)
    return value


def _number(message: dict[str, Any], key: str, low: float, high: float) -> float:
    value = message.get(key)
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not low <= value <= high:
        raise BadInput(key)
    return float(value)


def _choice(message: dict[str, Any], key: str, choices: tuple[str, ...]) -> str:
    value = message.get(key)
    if value not in choices:
        raise BadInput(key)
    return str(value)


def _short(message: dict[str, Any], key: str, limit: int) -> str:
    value = message.get(key, "")
    if not isinstance(value, str) or len(value) > limit:
        raise BadInput(key)
    return value


def command(raw: str | bytes, width: int, height: int) -> tuple[str, dict[str, Any]] | None:
    """The DevTools command one message from the page asks for, None for text that
    was only line breaks or tabs; BadInput when it is not one of the closed set."""
    if isinstance(raw, bytes) or len(raw) > MAX_MESSAGE:
        raise BadInput("size")
    try:
        message = json.loads(raw)
    except ValueError:
        raise BadInput("json") from None
    if not isinstance(message, dict):
        raise BadInput("shape")
    kind = message.get("t")
    if kind == "pointer":
        action = _choice(message, "kind", ("move", "down", "up"))
        params = {
            "type": {"move": "mouseMoved", "down": "mousePressed", "up": "mouseReleased"}[action],
            "x": _number(message, "x", 0, width),
            "y": _number(message, "y", 0, height),
            "button": _choice(message, "button", BUTTONS),
            "clickCount": _int(message, "clicks", 0, 3),
            "modifiers": _int(message, "mods", 0, MAX_MODIFIERS),
        }
        return "Input.dispatchMouseEvent", params
    if kind == "wheel":
        return "Input.dispatchMouseEvent", {
            "type": "mouseWheel",
            "x": _number(message, "x", 0, width),
            "y": _number(message, "y", 0, height),
            "deltaX": _number(message, "dx", -2000, 2000),
            "deltaY": _number(message, "dy", -2000, 2000),
            "modifiers": _int(message, "mods", 0, MAX_MODIFIERS),
        }
    if kind == "key":
        action = _choice(message, "kind", ("down", "up"))
        key = _short(message, "key", 16)
        code = _short(message, "code", 32)
        mods = _int(message, "mods", 0, MAX_MODIFIERS)
        if key in SPECIAL_KEYS:
            keycode, text = SPECIAL_KEYS[key]
        elif len(key) == 1 and key.isprintable():
            keycode, text = (ord(key.upper()) if key.isascii() and key.isalnum() else 0), key
        else:
            raise BadInput("key")
        params: dict[str, Any] = {"key": key, "code": code, "modifiers": mods, "windowsVirtualKeyCode": keycode}
        if action == "up":
            params["type"] = "keyUp"
        elif text and not mods & 6:  # Ctrl or Meta: a shortcut, not a character
            params.update(type="keyDown", text=text, unmodifiedText=text)
        else:
            params["type"] = "rawKeyDown"
        return "Input.dispatchKeyEvent", params
    if kind == "text":
        text = _short(message, "text", MAX_TEXT)
        if not text:
            raise BadInput("text")
        # A password pasted with its line break: the break and any tab are dropped,
        # never typed (Enter and Tab are keys of their own).
        text = text.replace("\r", "").replace("\n", "").replace("\t", "")
        if not text:
            return None
        if not all(ch.isprintable() for ch in text):
            raise BadInput("text")
        return "Input.insertText", {"text": text}
    if kind == "viewport":
        return "Emulation.setDeviceMetricsOverride", {
            "width": _int(message, "width", MIN_WIDTH, MAX_WIDTH),
            "height": _int(message, "height", MIN_HEIGHT, MAX_HEIGHT),
            "deviceScaleFactor": 1,
            "mobile": False,
        }
    raise BadInput("type")


# ── the relay ────────────────────────────────────────────────────────────────


class Stream:
    """One viewer of one sign-in."""

    def __init__(
        self,
        run: Run,
        outcome: Callable[[], str],
        step: Callable[[], str],
        receive: Callable[[], Awaitable[str | bytes | None]],
        send_text: Callable[[str], Awaitable[None]],
        send_bytes: Callable[[bytes], Awaitable[None]],
    ):
        self._run = run
        self._outcome = outcome
        self._step = step
        self._receive = receive
        self._send_text = send_text
        self._send_bytes = send_bytes
        self._page: str | None = None
        self._url = ""
        self.width, self.height = MAX_WIDTH, MAX_HEIGHT
        self._frames: asyncio.Queue[tuple[str, int, bytes]] = asyncio.Queue(maxsize=2)

    def _on_event(self, method: str, params: dict[str, Any], session: str | None) -> None:
        if method == "Page.screencastFrame" and session == self._page:
            try:
                frame = base64.b64decode(str(params.get("data") or ""), validate=True)
            except ValueError:
                return
            ack = params.get("sessionId")
            if isinstance(ack, int) and not self._frames.full():
                self._frames.put_nowait((session, ack, frame))
        elif method == "Page.javascriptDialogOpening":
            asyncio.ensure_future(self._note("The page opened a dialog; it was closed."))
        elif method == "Page.fileChooserOpened":
            asyncio.ensure_future(self._note("The page asked for a file; no file is sent from here."))

    async def _note(self, text: str) -> None:
        try:
            await self._send_text(json.dumps({"type": "note", "text": text}))
        except Exception:  # the viewer left
            pass

    async def run(self) -> None:
        with self._run.watched():
            await self._relay()

    async def _relay(self) -> None:
        stop_listening = self._run.browser.listen(self._on_event)
        tasks = [
            asyncio.ensure_future(self._frames_out()),
            asyncio.ensure_future(self._watch()),
            asyncio.ensure_future(self._input()),
        ]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                if not task.cancelled() and isinstance(task.exception(), BadInput):
                    log.info("the stream closed: a message outside the closed set")
        finally:
            stop_listening()
            for task in tasks:
                task.cancel()
            if self._page and not self._run.ended:
                self._run.browser.send("Page.stopScreencast", {}, self._page)

    async def _frames_out(self) -> None:
        while True:
            session, ack, frame = await self._frames.get()
            await self._send_bytes(frame)
            self._run.browser.send("Page.screencastFrameAck", {"sessionId": ack}, session)

    def _start_screencast(self) -> None:
        if self._page is None:
            return
        self._run.browser.send(
            "Page.startScreencast",
            {"format": "jpeg", "quality": JPEG_QUALITY, "maxWidth": self.width, "maxHeight": self.height},
            self._page,
        )

    async def _watch(self) -> None:
        """Follow the page shown (a popup until it closes), its address, the service being
        opened, and the end."""
        shown = OUTLOOK
        while True:
            if self._run.ended:
                await self._send_text(json.dumps({"type": "end", "outcome": self._outcome()}))
                return
            page = self._run.page
            if page != self._page:
                if self._page in self._run.pages:
                    self._run.browser.send("Page.stopScreencast", {}, self._page)
                self._page = page
                self._url = ""
                if page is not None:
                    self._run.browser.send(
                        "Emulation.setDeviceMetricsOverride",
                        {"width": self.width, "height": self.height, "deviceScaleFactor": 1, "mobile": False},
                        page,
                    )
                self._start_screencast()
            step = self._step()
            if step and step != shown:
                shown = step
                await self._send_text(json.dumps({"type": "step", "step": step}))
            url = self._run.url
            if url != self._url:
                self._url = url
                await self._send_text(json.dumps({"type": "address", "url": url[:2048]}))
            await asyncio.sleep(POLL_SECONDS)

    async def _input(self) -> None:
        while True:
            raw = await self._receive()
            if raw is None:
                return
            asked = command(raw, self.width, self.height)
            if asked is None:
                continue
            method, params = asked
            if self._run.ended or self._run.purpose != "signin" or self._page is None:
                return  # nothing reaches a browser once the sign-in is over
            try:
                self._run.browser.send(method, params, self._page)
            except SigninError:
                return
            if method == "Emulation.setDeviceMetricsOverride":
                # The picture follows the viewer's size.
                self.width, self.height = params["width"], params["height"]
                self._run.browser.send("Page.stopScreencast", {}, self._page)
                self._start_screencast()
