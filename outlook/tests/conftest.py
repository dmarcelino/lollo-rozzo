from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from lollo_common.auth import Authenticator
from lollo_common.mailscreen import Finding, ScreenRequest, Verdict, parse_request, response_json
from lollo_common.screenclient import ScreenClient

from lollo_outlook.config import Settings
from lollo_outlook.service import Service

EMAIL = "alfred@gmail.com"
ORIGIN = "https://alfred-lollo.example.com"
OUTLOOK_SECRET = "0123456789abcdef0123456789abcdef"
SCREEN_TOKEN = "b" * 64
# A fake mail body that tests assert never reaches logs.
CANARY = "CANARY_OUTLOOK_5521_DO_NOT_LEAK"

NAVIGATE = {"sec-fetch-mode": "navigate", "sec-fetch-dest": "document", "sec-fetch-site": "same-origin"}
SCRIPT_FETCH = {"sec-fetch-mode": "cors", "sec-fetch-dest": "empty", "sec-fetch-site": "same-origin"}


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        team_domain="team1",
        audience="aud1",
        issuer="https://team1.cloudflareaccess.com",
        allowed_users=frozenset({EMAIL}),
        public_origin=ORIGIN,
        secret=OUTLOOK_SECRET,
        data_dir=str(tmp_path),
    )


@pytest.fixture
def signing_key() -> Any:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def make_jwt(key: Any, **over: Any) -> str:
    now = int(time.time())
    claims = {
        "aud": ["aud1"],
        "iss": "https://team1.cloudflareaccess.com",
        "email": EMAIL,
        "iat": now,
        "exp": now + 3600,
        "sub": "user-1",
    }
    claims.update(over)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": "test-key"})


@pytest.fixture
def authenticator(settings: Settings, signing_key: Any) -> Authenticator:
    public = signing_key.public_key()
    return Authenticator(settings, key_resolver=lambda token: public)


class FakeOutlook:
    """An httpx MockTransport standing in for Outlook REST v2.0 and the token
    endpoint. Records requests; answers canned JSON by method and path."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.refreshes = 0
        # The stored draft a send_draft re-reads: tests set its recipients.
        self.draft_recipients: list[str] = ["ok@ok.test"]
        # Attendees a GET /events/{id} reports (for update/delete escalation tests).
        self.event_attendees: list[str] = []
        # What a test puts in the mailbox, over the canned answers below: a
        # message (GET by id, and the one row of a list unless `rows` is set),
        # an event and a task, each a dict of Graph fields.
        self.message: dict[str, Any] = {}
        self.rows: list[dict[str, Any]] | None = None
        self.event: dict[str, Any] = {}
        self.task: dict[str, Any] = {}
        # A mailbox with messages of its own (put()), instead of the canned ones.
        self.mail: dict[str, dict[str, Any]] = {}
        self.folders: dict[str, str] = {}
        self.attachments: dict[str, list[dict[str, Any]]] = {}
        self._ids = 0
        self.task_lists = [{"id": "list1", "displayName": "Tasks", "wellknownListName": "defaultList"}]

    def put(self, message: dict[str, Any], folder: str = "inbox", attachments: list[dict[str, Any]] | None = None) -> str:
        """Deliver a message (tests/mail.py makes them), newest last; its id."""
        self._ids += 1
        mid = f"AAMk{self._ids}="
        self.mail[mid] = {**message, "id": mid, "hasAttachments": bool(attachments)}
        self.folders[mid] = folder
        self.attachments[mid] = attachments or []
        return mid

    def calls(self, method: str, end: str) -> list[httpx.Request]:
        return [r for r in self.requests if r.method == method and r.url.path.endswith(end)]

    def _mailbox(self, request: httpx.Request) -> httpx.Response | None:
        """What Graph answers for put() messages: the selected fields, or all of
        them but internetMessageHeaders; a moved message gets a new id."""
        path, method = request.url.path, request.method
        select = request.url.params.get("$select")
        root, sep, rest = path.partition("/messages")
        if not sep or (method == "POST" and not rest):
            return None

        def shown(m: dict[str, Any], always: str = "id") -> dict[str, Any]:
            if select:
                return {k: v for k, v in m.items() if k in select.split(",") or k == always}
            return {k: v for k, v in m.items() if k != "internetMessageHeaders"}

        if not rest:
            folder = root.partition("/mailFolders/")[2]
            rows = [m for mid, m in reversed(self.mail.items()) if not folder or self.folders[mid] == folder]
            return httpx.Response(200, json={"value": [shown(m) for m in rows[: int(request.url.params.get("$top", 10))]]})
        mid, _, action = rest.removeprefix("/").partition("/")
        if mid not in self.mail:
            return httpx.Response(404, json={"error": {"code": "ErrorItemNotFound", "message": "not found"}})
        if method == "GET" and not action:
            return httpx.Response(200, json=shown(self.mail[mid]))
        if method == "GET" and action == "attachments":
            return httpx.Response(200, json={"value": [shown(a) for a in self.attachments[mid]]})
        if method == "GET" and action.startswith("attachments/"):
            found = [a for a in self.attachments[mid] if a["id"] == action.partition("/")[2]]
            return httpx.Response(200, json=found[0]) if found else httpx.Response(404, json={})
        if method == "POST" and action == "move":
            moved, files = self.mail.pop(mid), self.attachments.pop(mid)
            del self.folders[mid]
            new = self.put(moved, json.loads(request.content)["destinationId"], files)
            return httpx.Response(201, json={"id": new})
        return None

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        method = request.method
        if self.mail and (answer := self._mailbox(request)) is not None:
            return answer
        if "login.microsoftonline.com" in request.url.host:
            # Token endpoint: both the connect-time redemption and later refreshes.
            self.refreshes += 1
            return httpx.Response(200, json={"access_token": "graph-access-token-xyz", "expires_in": 3600})
        if method == "GET" and path.endswith("/mailFolders"):
            return httpx.Response(200, json={"value": [{"id": "inbox", "displayName": "Inbox", "unreadItemCount": 1, "totalItemCount": 3}]})
        if method == "GET" and "/messages/" in path and not path.endswith("/attachments"):
            return httpx.Response(
                200,
                json={
                    "id": "m1",
                    "subject": "Hello",
                    "from": {"emailAddress": {"address": "sender@ok.test"}},
                    "toRecipients": [{"emailAddress": {"address": a}} for a in self.draft_recipients],
                    "body": {"contentType": "text", "content": CANARY},
                    "bodyPreview": "preview",
                    **self.message,
                },
            )
        if method == "GET" and path.endswith("/messages"):
            return httpx.Response(200, json={"value": self.rows or [{"id": "m1", "subject": "Hello", "bodyPreview": "preview", **self.message}]})
        if method == "GET" and path.endswith("/calendarView"):
            return httpx.Response(200, json={"value": [{"id": "e1", "subject": "Standup", "start": {"dateTime": "2026-01-20T09:00:00"}, "end": {"dateTime": "2026-01-20T09:15:00"}, **self.event}]})
        if method == "GET" and "/events/" in path:
            attendees = [{"emailAddress": {"address": a}} for a in self.event_attendees]
            return httpx.Response(200, json={"id": "e1", "subject": "Standup", "organizer": {"emailAddress": {"address": "boss@ok.test"}}, "attendees": attendees, **self.event})
        if method == "GET" and path.endswith("/todo/lists"):
            return httpx.Response(200, json={"value": self.task_lists})
        if method == "GET" and path.endswith("/tasks"):
            return httpx.Response(200, json={"value": [{"id": "t1", "title": "Do it", "status": "notStarted", **self.task}]})
        if method == "GET" and "/tasks/" in path:
            return httpx.Response(200, json={"id": "t1", "title": "Do it", "status": "notStarted", **self.task})
        if method == "POST" and (path.endswith("/send") or path.endswith("/move") or "/events" in path or "/createReply" in path or "/createForward" in path or path.endswith("/messages") or path.endswith("/tasks")):
            return httpx.Response(201, json={"id": "new1"})
        if method in ("PATCH", "DELETE"):
            return httpx.Response(204)
        if method == "POST":
            return httpx.Response(202, json={})
        return httpx.Response(200, json={"value": []})


def verdict(level: str = "clean", *codes: str, complete: bool = True) -> Verdict:
    """verdict("suspect", "hidden_text@own")"""
    return Verdict(level, tuple(Finding(*c.split("@")) for c in codes), complete, "judge-1" if complete else "")


class FakeScreen:
    """The mail screen behind a real ScreenClient: judges by words in the request,
    `clean` when none matches. parse_request() holds it to the real shape."""

    def __init__(self) -> None:
        self.rules: dict[str, Verdict] = {}
        self.asked: list[ScreenRequest] = []
        self.down = False
        self.model = True
        self.gate: asyncio.Event | None = None  # while set to an unset event, no answer
        self.running = self.most = 0
        self._loop: asyncio.AbstractEventLoop | None = None

    def open(self) -> None:
        """Let every answer go. The app's loop runs in another thread than the test, and
        a plain set() would not wake it while it is idle."""
        assert self.gate is not None
        self.in_app(self.gate.set)

    def in_app(self, work: Callable[[], Any]) -> None:
        """Runs something on the app's loop, as a request to the page would."""
        assert self._loop is not None
        self._loop.call_soon_threadsafe(work)

    async def _handle(self, request: httpx.Request) -> httpx.Response:
        self._loop = asyncio.get_running_loop()
        assert request.headers["authorization"] == f"Bearer {SCREEN_TOKEN}"
        if self.down:
            raise httpx.ConnectError("down")
        if request.method == "GET":
            return httpx.Response(200, json={"model_configured": self.model, "last_answer": None})
        asked = parse_request(json.loads(request.content))
        self.asked.append(asked)
        self.running += 1
        self.most = max(self.most, self.running)
        try:
            if self.gate is not None:
                await self.gate.wait()
        finally:
            self.running -= 1
        text = f"{asked.subject} {asked.text} {asked.html} {asked.attachments}"
        got = next((v for word, v in self.rules.items() if word in text), verdict())
        return httpx.Response(200, json=response_json(asked.caller_ref, got))

    def client(self) -> ScreenClient:
        http = httpx.AsyncClient(transport=httpx.MockTransport(self._handle))
        return ScreenClient("http://lollo-mail-screen:8000", SCREEN_TOKEN, http)


@pytest.fixture
def fake_screen() -> FakeScreen:
    return FakeScreen()


@pytest.fixture
def fake_outlook() -> FakeOutlook:
    return FakeOutlook()


@pytest.fixture
def service(settings: Settings, fake_outlook: FakeOutlook, fake_screen: FakeScreen) -> Service:
    http = httpx.AsyncClient(transport=fake_outlook.transport())
    return Service(settings, http=http, screen=fake_screen.client())


def call_tool(client: Any, name: str, args: dict[str, Any]) -> dict[str, Any]:
    """One MCP tool call over /mcp, as the bridge makes it, and its structured answer."""
    r = client.post(
        "http://lollo-outlook:8000/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}},
        headers={"accept": "application/json, text/event-stream", "mcp-protocol-version": "2025-06-18"},
    )
    assert r.status_code == 200, r.text
    return r.json()["result"]["structuredContent"]


def connect(service: Service, expires_in: float = 3600.0) -> None:
    """Put a usable session straight into the store (no bookmarklet, no redemption),
    with a Graph access token already set so tool calls do not refresh."""
    from lollo_outlook.tokens import Session

    service.store.set(
        Session(
            access_token="graph-access-token-xyz",
            refresh_token="refresh-token-def-123456",
            expires_at=time.time() + expires_in,
            account=EMAIL,
            client_id="office-foci-client-id",
            token_endpoint="https://login.microsoftonline.com/organizations/oauth2/v2.0/token",
            scopes=("https://graph.microsoft.com/.default",),
        )
    )
