from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime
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
from lollo_outlook.teams_pace import TeamsPace

EMAIL = "alfred@gmail.com"
ORIGIN = "https://alfred-lollo.example.com"
OUTLOOK_SECRET = "0123456789abcdef0123456789abcdef"
SCREEN_TOKEN = "b" * 64
# A fake mail body that tests assert never reaches logs.
CANARY = "CANARY_OUTLOOK_5521_DO_NOT_LEAK"

# An agent's address on the stack network: the app's guard serves it. The sign-in
# browser's network is SIGNIN_NETWORK.
PEER = ("172.18.0.5", 50000)
SIGNIN_NETWORK = "172.30.0.0/24"
SIGNIN_SECRET = "s" * 43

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
        signin_secret=SIGNIN_SECRET,
        signin_network=SIGNIN_NETWORK,
        proxy_port=0,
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


def _pascal(value, key=""):
    """What v2.0 writes for a Graph-named value: keys and enumerations raised first,
    body types in capitals, attachment types under OutlookServices."""
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if k == "@odata.type" and isinstance(v, str):
                out[k] = v.replace("#microsoft.graph.f", "#Microsoft.OutlookServices.F").replace(
                    "#microsoft.graph.i", "#Microsoft.OutlookServices.I").replace("#microsoft.graph.r", "#Microsoft.OutlookServices.R")
            elif k.startswith("@"):
                out[k] = v
            else:
                out[k[:1].upper() + k[1:]] = _pascal(v, k)
        return out
    if isinstance(value, list):
        return [_pascal(v, key) for v in value]
    if isinstance(value, str) and key == "contentType" and value in ("html", "text"):
        return {"html": "HTML", "text": "Text"}[value]
    if isinstance(value, str) and key in ("status", "flagStatus", "type", "response"):
        return value[:1].upper() + value[1:]
    return value


def _camel(value):
    """A request body v2.0 got, back under Graph's names, for the fake's own checks."""
    if isinstance(value, dict):
        return {(k if k.startswith("@") else k[:1].lower() + k[1:]): _camel(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_camel(v) for v in value]
    return value


def header_block(headers: list[dict[str, str]]) -> str:
    """A message's transport headers as Exchange keeps them: one raw block."""
    return "".join(f"{h['name']}: {h['value']}\r\n" for h in headers)


API = "/api/v2.0"
TOKEN = "outlook-token-abc-1234567890"
RENEWED = "outlook-token-renewed-1234567890"
COOKIE = "outlook-cookie-def-1234567890"


def _received(message: dict[str, Any]) -> datetime:
    return datetime.fromisoformat(message.get("receivedDateTime") or "2026-01-20T09:00:00Z").astimezone(UTC)


# The one shape of $filter the sidecar sends: a range on ReceivedDateTime.
_RANGE_TERM = re.compile(r"ReceivedDateTime (ge|lt) (\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z)")


def _received_matches(message: dict[str, Any], query: str) -> bool:
    """Whether a message is in a $filter's range, as Exchange reads it; anything
    else in a filter fails the test that sent it."""
    if not query:
        return True
    terms = query.split(" and ")
    found = [_RANGE_TERM.fullmatch(term) for term in terms]
    assert all(found) and len(terms) <= 2, query
    when = _received(message)
    for match in found:
        bound = datetime.fromisoformat(match[2])
        if (match[1] == "ge" and when < bound) or (match[1] == "lt" and when >= bound):
            return False
    return True


class FakeOutlook:
    """An httpx MockTransport standing in for Outlook REST v2.0. Tests hold their
    mail under Graph's names (tests/mail.py); on the wire it speaks v2.0: its paths,
    PascalCase keys, and the transport headers only as the extended property
    `String 0x007D`, when it is expanded. Records requests."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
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
        self.events: list[dict[str, Any]] | None = None  # a whole window, instead of the one
        self.task: dict[str, Any] = {}
        self.tasks: list[dict[str, Any]] | None = None  # a whole list, instead of the one
        # A mailbox with messages of its own (put()), instead of the canned ones.
        self.mail: dict[str, dict[str, Any]] = {}
        self.folders: dict[str, str] = {}
        self.attachments: dict[str, list[dict[str, Any]]] = {}
        self._ids = 0
        # v2.0's task folders.
        self.task_lists = [{"id": "list1", "name": "Tasks", "isDefaultFolder": True}]
        # A next-page link the next list answer carries, or None.
        self.next_link: str | None = None
        # Renewals the service fixture's stand-in for the sign-in browser made.
        self.renewals = 0
        # Answers to give before the canned ones, by (method, path end): a status.
        self.status: dict[tuple[str, str], int] = {}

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

    @staticmethod
    def _on_wire(message: dict[str, Any], request: httpx.Request) -> dict[str, Any]:
        """A message as v2.0 sends it: no Graph header list; the raw block when the
        transport headers were expanded and the message has any."""
        shown = {k: v for k, v in message.items() if k != "internetMessageHeaders"}
        out = _pascal(shown)
        if "0x007D" in request.url.params.get("$expand", ""):
            headers = message.get("internetMessageHeaders") or []
            out["SingleValueExtendedProperties"] = (
                [{"PropertyId": "String 0x7d", "Value": header_block(headers)}] if headers else []
            )
        return out

    def _list(self, rows: list[dict[str, Any]], request: httpx.Request) -> httpx.Response:
        body: dict[str, Any] = {"value": rows}
        if self.next_link:
            body["@odata.nextLink"], self.next_link = self.next_link, None
        return httpx.Response(200, json=body)

    def _mailbox(self, request: httpx.Request) -> httpx.Response | None:
        """What v2.0 answers for put() messages; a moved message gets a new id."""
        path, method = request.url.path, request.method
        root, sep, rest = path.partition("/messages")
        if not sep or (method == "POST" and not rest):
            return None
        if not rest:
            folder = root.partition("/MailFolders/")[2]
            rows = [m for mid, m in reversed(self.mail.items()) if not folder or self.folders[mid] == folder]
            rows = [m for m in rows if _received_matches(m, request.url.params.get("$filter", ""))]
            if request.url.params.get("$orderby") == "ReceivedDateTime desc":
                rows.sort(key=_received, reverse=True)
            top, skip = int(request.url.params.get("$top", 10)), int(request.url.params.get("$skip", 0))
            if len(rows) > skip + top and not self.next_link:
                # As v2.0 does when there is more: this request, from the next row on.
                self.next_link = str(request.url.copy_set_param("$skip", skip + top))
            return self._list([self._on_wire(m, request) for m in rows[skip : skip + top]], request)
        mid, _, action = rest.removeprefix("/").partition("/")
        if mid not in self.mail:
            return httpx.Response(404, json={"error": {"code": "ErrorItemNotFound", "message": "not found"}})
        if method == "GET" and not action:
            return httpx.Response(200, json=self._on_wire(self.mail[mid], request))
        if method == "GET" and action == "attachments":
            return httpx.Response(200, json={"value": [_pascal({k: v for k, v in a.items() if k != "contentBytes"}) for a in self.attachments[mid]]})
        if method == "GET" and action.startswith("attachments/"):
            found = [a for a in self.attachments[mid] if a["id"] == action.partition("/")[2]]
            wanted = request.url.params.get("$select")
            found = [_pascal(a) for a in found]
            if found and wanted:
                found = [{k: v for k, v in found[0].items() if k in wanted.split(",")}]
            return httpx.Response(200, json=found[0]) if found else httpx.Response(404, json={})
        if method == "POST" and action == "move":
            moved, files = self.mail.pop(mid), self.attachments.pop(mid)
            del self.folders[mid]
            new = self.put(moved, _camel(json.loads(request.content))["destinationId"], files)
            return httpx.Response(201, json={"Id": new})
        return None

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        assert request.url.host == "outlook.office.com" and request.url.scheme == "https", request.url
        assert request.url.path.startswith(API), request.url.path
        path = request.url.path.removeprefix(API)
        method = request.method
        for (m, end), status in self.status.items():
            if m == method and path.endswith(end):
                return httpx.Response(status, json={"error": {"code": "Fake", "message": f"fake {status}"}})
        if self.mail and (answer := self._mailbox(request)) is not None:
            return answer
        if method == "GET" and path.endswith("/MailFolders"):
            return self._list([_pascal({"id": "inbox", "displayName": "Inbox", "unreadItemCount": 1, "totalItemCount": 3})], request)
        if method == "GET" and "/messages/" in path and not path.endswith("/attachments"):
            message = {
                "id": "m1",
                "subject": "Hello",
                "from": {"emailAddress": {"address": "sender@ok.test"}},
                "toRecipients": [{"emailAddress": {"address": a}} for a in self.draft_recipients],
                "body": {"contentType": "text", "content": CANARY},
                "bodyPreview": "preview",
                **self.message,
            }
            return httpx.Response(200, json=self._on_wire(message, request))
        if method == "GET" and path.endswith("/messages"):
            rows = self.rows or [{"id": "m1", "subject": "Hello", "bodyPreview": "preview", **self.message}]
            return self._list([self._on_wire(r, request) for r in rows], request)
        if method == "GET" and path.endswith("/calendarview"):
            event = {"id": "e1", "subject": "Standup", "start": {"dateTime": "2026-01-20T09:00:00"}, "end": {"dateTime": "2026-01-20T09:15:00"}, **self.event}
            window = [event] if self.events is None else self.events[: int(request.url.params["$top"])]
            return self._list([_pascal(e) for e in window], request)
        if method == "GET" and "/events/" in path:
            attendees = [{"emailAddress": {"address": a}} for a in self.event_attendees]
            event = {"id": "e1", "subject": "Standup", "organizer": {"emailAddress": {"address": "boss@ok.test"}}, "attendees": attendees, **self.event}
            return httpx.Response(200, json=_pascal(event))
        if method == "GET" and path.endswith("/taskfolders"):
            return self._list([_pascal(f) for f in self.task_lists], request)
        task = {"id": "t1", "subject": "Do it", "status": "notStarted", **self.task}
        if "title" in task:
            task["subject"] = task.pop("title")
        if method == "GET" and path.endswith("/tasks"):
            tasks = [task] if self.tasks is None else self.tasks[: int(request.url.params["$top"])]
            return self._list([_pascal(t) for t in tasks], request)
        if method == "GET" and "/tasks/" in path:
            return httpx.Response(200, json=_pascal(task))
        if method == "POST" and (path.endswith("/send") or path.endswith("/move") or "/events" in path or "/createreply" in path or "/createforward" in path or path.endswith("/messages") or path.endswith("/tasks")):
            return httpx.Response(201, json={"Id": "new1"})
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
def fake_sharepoint() -> Any:
    from .sharepoint import FakeSharepoint

    return FakeSharepoint()


@pytest.fixture
def fake_teams() -> Any:
    from .teams import FakeTeams

    return FakeTeams()


@pytest.fixture
def teams_clock() -> Any:
    from .teams import Clock

    return Clock()


@pytest.fixture
def fake_planner() -> Any:
    from .planner import FakePlanner

    return FakePlanner()


@pytest.fixture
def service(
    settings: Settings,
    fake_outlook: FakeOutlook,
    fake_screen: FakeScreen,
    fake_sharepoint: Any,
    fake_teams: Any,
    fake_planner: Any,
    teams_clock: Any,
) -> Service:
    http = httpx.AsyncClient(transport=fake_outlook.transport())
    sharepoint = httpx.AsyncClient(transport=fake_sharepoint.transport())
    teams = httpx.AsyncClient(transport=fake_teams.transport())
    planner = httpx.AsyncClient(transport=fake_planner.transport())
    svc = Service(
        settings, http=http, screen=fake_screen.client(), sharepoint_http=sharepoint, teams_http=teams, planner_http=planner,
        teams_pace=TeamsPace(teams_clock, teams_clock.sleep),
    )  # fmt: skip

    async def renew(connection: int) -> None:
        # What a renewal in the sign-in browser ends with: a new token, the same account.
        fake_outlook.renewals += 1
        svc.store.apply_renewal(connection, session(token=RENEWED))

    svc.client.use_renewer(renew)
    return svc


def panel(html: str, name: str) -> str:
    """One panel of the page, from its own tag to its end; it fails when there is none.
    A panel may hold others of its kind."""
    [start] = [found.start() for found in re.finditer(rf'<(?:section|details|div)\b[^>]*\bid="{name}"', html)]
    kind = html[start + 1 :].split(maxsplit=1)[0]
    depth = 0
    for tag in re.finditer(rf"<(/?){kind}\b", html[start:]):
        depth += -1 if tag[1] else 1
        if depth == 0:
            return html[start : start + tag.start()]
    raise AssertionError(f"the panel {name} has no end")


def in_view(html: str) -> str:
    """The page's text without what is behind an (i)."""
    return " ".join(re.sub(r"<div popover\b.*?</div>", "", html, flags=re.DOTALL).split())


def call_raw(client: Any, name: str, args: dict[str, Any]) -> dict[str, Any]:
    """One MCP tool call over /mcp, as the bridge makes it, and its whole result."""
    r = client.post(
        "http://lollo-outlook:8000/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}},
        headers={"accept": "application/json, text/event-stream", "mcp-protocol-version": "2025-06-18"},
    )
    assert r.status_code == 200, r.text
    return r.json()["result"]


def call_tool(client: Any, name: str, args: dict[str, Any]) -> dict[str, Any]:
    """The structured answer of a tool call."""
    return call_raw(client, name, args)["structuredContent"]


def session(expires_in: float = 3600.0, **over: Any) -> Any:
    """A session as a sign-in leaves it: an Outlook token and a cookie for its host."""
    from lollo_outlook.tokens import Session

    fields = {
        "token": TOKEN,
        "expires_at": time.time() + expires_in,
        "account": EMAIL,
        "oid": "oid-1",
        "tid": "tid-1",
        "audience": "https://outlook.office.com",
        "scopes": ("Mail.ReadWrite", "Calendars.ReadWrite", "Tasks.ReadWrite"),
        "cookies": (
            {"name": "OutlookSession", "value": COOKIE, "domain": "outlook.office.com", "path": "/", "expires": -1.0, "httpOnly": True, "secure": True},
            {"name": "ESTSAUTHPERSISTENT", "value": "sign-in-cookie-ghi-1234567890", "domain": ".login.microsoftonline.com", "path": "/", "expires": time.time() + 86400, "httpOnly": True, "secure": True, "sameSite": "None"},
        ),
    }
    fields.update(over)
    return Session(**fields)


def connect(service: Service, expires_in: float = 3600.0) -> None:
    """Put a usable session straight into the store, as a sign-in would."""
    service.store.set(session(expires_in))


def outlook_token(**over: Any) -> str:
    """A token as Outlook on the web sends it: a JWT for Outlook's audience. The
    sidecar reads its claims without checking the signature."""
    claims = {
        "aud": "https://outlook.office.com",
        "oid": "oid-1",
        "tid": "tid-1",
        "upn": EMAIL,
        "scp": "Mail.ReadWrite Calendars.ReadWrite Tasks.ReadWrite",
        "exp": int(time.time()) + 3600,
        **over,
    }
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, "not-microsofts-key-0123456789abcdef", algorithm="HS256")
