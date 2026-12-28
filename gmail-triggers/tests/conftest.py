from __future__ import annotations

import base64
import json
import os
import sqlite3
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs, unquote

import anyio
import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from lollo_common.auth import Authenticator
from lollo_common.mailscreen import CHECK_PATH, STATUS_PATH, Level, Verdict, response_json
from lollo_common.screenclient import ScreenClient

from gmail_triggers.config import Settings
from gmail_triggers.google import Google, credential_file_name
from gmail_triggers.poller import Poller
from gmail_triggers.store import Agent, Store

EMAIL = "alfred@gmail.com"
ORIGIN = "https://alfred-lollo.example.com"

# What a browser sends when a person opens a page or posts its form (Fetch
# Metadata), and when a page's own script calls fetch(); see lollo_common.auth.check_fetch.
NAVIGATE = {"sec-fetch-mode": "navigate", "sec-fetch-dest": "document", "sec-fetch-site": "same-origin"}
SCRIPT_FETCH = {"sec-fetch-mode": "cors", "sec-fetch-dest": "empty", "sec-fetch-site": "same-origin"}
# Stands in for an email's text: tests assert it never reaches request files,
# pages or logs.
BODY = "TEST_BODY_DO_NOT_FORWARD_51734"
READONLY = "https://www.googleapis.com/auth/gmail.readonly"
# Settings -> Google's "organize" level adds these.
MODIFY = "https://www.googleapis.com/auth/gmail.modify"
LABELS = "https://www.googleapis.com/auth/gmail.labels"
# The mail screen's token for Gmail triggers (SCREEN_TOKEN).
SCREEN_TOKEN = "cd" * 32
SCREEN_URL = "http://lollo-mail-screen:8000"
AGENT = "agent-11111111-2222-3333-4444-555555555555"
OTHER_AGENT = "agent-66666666-7777-8888-9999-000000000000"
# Gmail's own verdict for a sender at example.com.
PASS_EXAMPLE = (
    "mx.google.com; dkim=pass header.i=@example.com header.s=s1 header.b=abc; "
    "spf=pass (google.com: domain of hal@example.com designates 192.0.2.1 as permitted sender) "
    "smtp.mailfrom=hal@example.com; dmarc=pass (p=REJECT sp=REJECT dis=NONE) header.from=example.com"
)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class Clock:
    def __init__(self) -> None:
        self.t = 1_800_000_000.0

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def clock() -> Clock:
    return Clock()


# -- Google files -------------------------------------------------------------


def write_policy(policy_dir: str, enabled: bool = True, permissions: tuple[str, ...] = ("gmail:readonly",)) -> None:
    data = (
        {
            "enabled": True,
            "email": EMAIL,
            "clientId": "client1.apps.example.com",
            "clientSecret": "client-secret-1",
            "permissions": list(permissions),
        }
        if enabled
        else {"enabled": False, "email": None, "clientId": "", "clientSecret": "", "permissions": []}
    )
    with open(os.path.join(policy_dir, "sidecar.json"), "w") as f:
        json.dump(data, f)


def write_creds(
    creds_dir: str,
    scopes: tuple[str, ...] = (READONLY,),
    expiry: float | None = None,
    refresh_token: str = "refresh-token-1",
    token_uri: str = "https://oauth2.googleapis.com/token",
) -> str:
    path = os.path.join(creds_dir, credential_file_name(EMAIL))
    if os.path.exists(path):
        os.chmod(path, 0o644)
    exp = datetime.fromtimestamp(expiry if expiry is not None else 1_000_000_000, UTC)
    with open(path, "w") as f:
        json.dump(
            {
                "token": "file-access-token",
                "refresh_token": refresh_token,
                "token_uri": token_uri,
                "client_id": "client1.apps.example.com",
                "client_secret": "client-secret-1",
                "scopes": list(scopes),
                "expiry": exp.replace(tzinfo=None).isoformat(),
            },
            f,
        )
    os.chmod(path, 0o444)
    return path


def snapshot(directory: str) -> dict[str, tuple[bytes, int]]:
    out = {}
    for name in sorted(os.listdir(directory)):
        path = os.path.join(directory, name)
        with open(path, "rb") as f:
            out[name] = (f.read(), os.stat(path).st_mtime_ns)
    return out


# -- A fake Gmail behind httpx.MockTransport ----------------------------------


class FakeGoogle:
    def __init__(self, clock: Any = None) -> None:
        # What dates each message (make_env gives the test's clock).
        self.clock = clock or Clock()
        self.history_id = 5000
        self.records: list[dict[str, Any]] = []
        self.messages: dict[str, dict[str, Any]] = {}
        self.requests: list[httpx.Request] = []
        # History positions before this one are refused (`expired`).
        self.history_from = 0
        self.token_error: str | None = None
        self.page_size = 100
        self.access_token = "fresh-access-token"
        self.gmail_status: int | None = None
        # Raw body for gmail_status answers (None: a minimal JSON error).
        self.gmail_error_body: bytes | None = None
        # Gmail accepts the token in the creds file until a test says otherwise.
        self.file_token_valid = True
        # Called with each message id Gmail is asked for (tests change things mid-poll).
        self.on_message: Any = None
        # Called with the label of each search (mail arrives, Gmail fails meanwhile).
        self.on_search: Any = None
        self.labels = [
            {"id": "INBOX", "name": "INBOX", "type": "system"},
            {"id": "SENT", "name": "SENT", "type": "system"},
            {"id": "SPAM", "name": "SPAM", "type": "system"},
            {"id": "CATEGORY_UPDATES", "name": "CATEGORY_UPDATES", "type": "system"},
            {"id": "Label_1", "name": "Bills", "type": "user"},
            {"id": "Label_2", "name": "Travel", "type": "user"},
        ]
        # What format=full returns as each message's payload (without headers).
        self.bodies: dict[str, dict[str, Any]] = {}
        # Answer messages.modify with this status (None: apply it).
        self.modify_status: int | None = None
        self._n = 0

    @property
    def expired(self) -> bool:
        return self.history_from > 0

    @expired.setter
    def expired(self, value: bool) -> None:
        """Gmail drops its history up to now: older positions get a 404, new ones work."""
        self.history_id += 1
        self.history_from = self.history_id if value else 0

    def add(
        self,
        sender: str | tuple[str, ...] = "Hal <hal@example.com>",
        subject: str = "Invoice 42",
        labels: tuple[str, ...] = ("INBOX", "UNREAD"),
        auth: str | None = PASS_EXAMPLE,
        body: dict[str, Any] | None = None,
        reply_to: str | tuple[str, ...] = (),
        at: float | None = None,
    ) -> str:
        """A new message. `body`: its MIME payload for format=full (default: a
        multipart/alternative holding BODY as text and HTML). `sender` and
        `reply_to`: a tuple gives a header for each value, so () gives none. `at`: when it arrived
        (default: the clock's now)."""
        self._n += 1
        mid = f"18c{self._n:013x}"
        self.history_id += 7
        senders = (sender,) if isinstance(sender, str) else sender
        reply_tos = (reply_to,) if isinstance(reply_to, str) else reply_to
        headers = [{"name": "From", "value": v} for v in senders] + [{"name": "Subject", "value": subject}]
        if auth is not None:
            headers.insert(0, {"name": "Authentication-Results", "value": auth})
        headers += [{"name": "Reply-To", "value": v} for v in reply_tos]
        headers.append({"name": "X-Body-Preview", "value": BODY})
        self.bodies[mid] = body if body is not None else alternative(BODY, f"<p>{BODY}</p>")
        self.messages[mid] = {
            "id": mid,
            "threadId": mid,
            "labelIds": list(labels),
            "internalDate": str(int((self.clock() if at is None else at) * 1000)),
            "snippet": BODY,
            "payload": {"headers": headers, "body": {"data": BODY}},
        }
        self.records.append(
            {
                "id": str(self.history_id),
                "messages": [{"id": mid, "threadId": mid}],
                "messagesAdded": [{"message": {"id": mid, "threadId": mid, "labelIds": list(labels)}}],
            }
        )
        return mid

    @property
    def gmail_calls(self) -> list[httpx.Request]:
        return [r for r in self.requests if r.url.host == "gmail.googleapis.com"]

    @property
    def writes(self) -> list[httpx.Request]:
        return [r for r in self.gmail_calls if r.method != "GET"]

    def formats(self) -> list[str]:
        """The format of every message read, in order."""
        return [r.url.params.get("format", "") for r in self.gmail_calls if "/messages/" in r.url.path]

    @property
    def searches(self) -> list[httpx.Request]:
        return [r for r in self.gmail_calls if r.url.path.endswith("/messages")]

    def _search(self, params: httpx.QueryParams) -> httpx.Response:
        """messages.list: one label's mail after a time, newest first, without Spam and Trash."""
        [label] = params.get_list("labelIds")
        after = int(params["q"].removeprefix("after:"))
        if self.on_search:
            self.on_search(label)
        if self.gmail_status:
            return httpx.Response(self.gmail_status, json={"error": {"code": self.gmail_status}})
        if label not in {lb["id"] for lb in self.labels}:
            return httpx.Response(400, json={"error": {"code": 400, "message": "Invalid label"}})
        found = [
            m
            for m in self.messages.values()
            if label in m["labelIds"]
            and not {"SPAM", "TRASH"} & set(m["labelIds"])
            and int(m["internalDate"]) > after * 1000
        ]
        # Ids count up, so equal times keep their order of arrival.
        found.sort(key=lambda m: (int(m["internalDate"]), m["id"]), reverse=True)
        offset = int(params.get("pageToken") or 0)
        page = found[offset : offset + self.page_size]
        body: dict[str, Any] = {"messages": [{"id": m["id"], "threadId": m["id"]} for m in page]} if page else {}
        if offset + self.page_size < len(found):
            body["nextPageToken"] = str(offset + self.page_size)
        return httpx.Response(200, json=body)

    def label_id(self, name: str) -> str | None:
        return next((lb["id"] for lb in self.labels if lb["name"] == name), None)

    def labels_of(self, mid: str) -> set[str]:
        """A message's labels by name (system labels by id)."""
        names = {lb["id"]: lb["name"] for lb in self.labels}
        return {names.get(lid, lid) for lid in self.messages[mid]["labelIds"]}

    def _post(self, path: str, body: dict[str, Any]) -> httpx.Response:
        if path == "/labels":
            if any(lb["name"] == body["name"] for lb in self.labels):
                return httpx.Response(409, json={"error": {"code": 409}})
            lid = f"Label_{100 + len(self.labels)}"
            self.labels.append({"id": lid, "name": body["name"], "type": "user"})
            return httpx.Response(200, json={"id": lid, "name": body["name"]})
        if path.startswith("/messages/") and path.endswith("/modify"):
            if self.modify_status:
                return httpx.Response(self.modify_status, json={"error": {"code": self.modify_status}})
            mid = path.split("/")[2]
            msg = self.messages.get(mid)
            if msg is None:
                return httpx.Response(404, json={"error": {"code": 404}})
            known = {lb["id"] for lb in self.labels} | {"UNREAD", "TRASH", "DRAFT"}
            if not set(body["addLabelIds"]) | set(body["removeLabelIds"]) <= known:
                return httpx.Response(400, json={"error": {"code": 400, "message": "Invalid label"}})
            kept = [lb for lb in msg["labelIds"] if lb not in body["removeLabelIds"]]
            msg["labelIds"] = kept + [lb for lb in body["addLabelIds"] if lb not in kept]
            return httpx.Response(200, json={"id": mid, "labelIds": msg["labelIds"]})
        return httpx.Response(404, json={"error": {"code": 404}})

    @property
    def token_calls(self) -> list[httpx.Request]:
        return [r for r in self.requests if r.url.host == "oauth2.googleapis.com"]

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.host == "oauth2.googleapis.com":
            form = parse_qs(request.content.decode())
            assert form["grant_type"] == ["refresh_token"]
            if self.token_error:
                return httpx.Response(400, json={"error": self.token_error, "error_description": "Bad Request"})
            return httpx.Response(200, json={"access_token": self.access_token, "expires_in": 3599})
        assert request.url.host == "gmail.googleapis.com", request.url
        auth = request.headers.get("authorization", "")
        accepted = {f"Bearer {self.access_token}"} | ({"Bearer file-access-token"} if self.file_token_valid else set())
        if auth not in accepted:
            return httpx.Response(401, json={"error": {"code": 401}})
        if self.gmail_status:
            if self.gmail_error_body is not None:
                return httpx.Response(self.gmail_status, content=self.gmail_error_body)
            return httpx.Response(self.gmail_status, json={"error": {"code": self.gmail_status}})
        path = request.url.path.removeprefix("/gmail/v1/users/me")
        params = request.url.params
        if request.method == "POST":
            return self._post(path, json.loads(request.content))
        if path == "/profile":
            return httpx.Response(200, json={"emailAddress": EMAIL, "historyId": str(self.history_id)})
        if path == "/labels":
            return httpx.Response(200, json={"labels": self.labels})
        if path == "/history":
            start = int(params["startHistoryId"])
            if start < self.history_from:
                return httpx.Response(404, json={"error": {"code": 404}})
            assert params["historyTypes"] == "messageAdded"
            records = [r for r in self.records if int(r["id"]) > start]
            offset = int(params.get("pageToken") or 0)
            page = records[offset : offset + self.page_size]
            body: dict[str, Any] = {"historyId": str(self.history_id)}
            if page:
                body["history"] = page
            if offset + self.page_size < len(records):
                body["nextPageToken"] = str(offset + self.page_size)
            return httpx.Response(200, json=body)
        if path == "/messages":
            return self._search(params)
        if path.startswith("/messages/"):
            mid = path.rsplit("/", 1)[1]
            if self.on_message:
                self.on_message(mid)
            assert params["format"] in ("metadata", "full", "minimal")
            msg = self.messages.get(mid)
            if msg is None:
                return httpx.Response(404, json={"error": {"code": 404}})
            if params["format"] == "minimal":
                return httpx.Response(200, json={"id": mid, "labelIds": msg["labelIds"]})
            if params["format"] == "full":
                # Like Gmail: the top part's headers are the message's, its Content-Type among them.
                body = self.bodies[mid]
                payload = {**body, "headers": msg["payload"]["headers"] + body.get("headers", [])}
                return httpx.Response(
                    200,
                    headers={"content-type": "application/json"},
                    content=json.dumps(
                        {
                            "id": mid,
                            "threadId": mid,
                            "labelIds": msg["labelIds"],
                            "internalDate": msg["internalDate"],
                            "snippet": BODY,
                            "payload": payload,
                        }
                    ).encode(),
                )
            # Like Gmail with format=metadata: the snippet comes back unless
            # `fields` leaves it out; this fake ignores `fields` on purpose.
            wanted = {h.lower() for h in params.get_list("metadataHeaders")}
            headers = [h for h in msg["payload"]["headers"] if h["name"].lower() in wanted]
            # Encoded by hand: httpx's json= can't carry lone surrogates, Gmail's JSON can.
            return httpx.Response(
                200,
                headers={"content-type": "application/json"},
                content=json.dumps(
                    {
                        "id": mid,
                        "threadId": mid,
                        "labelIds": msg["labelIds"],
                        "internalDate": msg["internalDate"],
                        "snippet": msg["snippet"],
                        "payload": {"headers": headers + [{"name": "X-Body-Preview", "value": BODY}]},
                    }
                ).encode(),
            )
        return httpx.Response(404, json={"error": {"code": 404}})


def b64(text: str | bytes) -> str:
    """Gmail's body.data: base64url without padding."""
    raw = text.encode() if isinstance(text, str) else text
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def part(mime: str, text: str | bytes = "", charset: str | None = None, filename: str = "", **extra: Any) -> dict:
    headers = [{"name": "Content-Type", "value": mime + (f'; charset="{charset}"' if charset else "")}]
    body: dict[str, Any] = {"size": len(text)}
    if text:
        body["data"] = b64(text)
    return {"mimeType": mime, "filename": filename, "headers": headers, "body": body, **extra}


def multipart(mime: str, *parts: dict) -> dict:
    return {"mimeType": mime, "filename": "", "headers": [], "body": {"size": 0}, "parts": list(parts)}


def alternative(text: str, html: str) -> dict:
    return multipart("multipart/alternative", part("text/plain", text, "UTF-8"), part("text/html", html, "UTF-8"))


# -- A fake mail screen behind httpx.MockTransport ----------------------------


def verdict(level: str = "clean", *codes: str, complete: bool = True) -> Verdict:
    """A verdict with `codes` as code@part (part defaults to own)."""
    from lollo_common.mailscreen import Finding

    findings = []
    for c in codes:
        code, _, where = c.partition("@")
        findings.append(Finding(code, where or "own"))
    return Verdict(Level(level), tuple(findings), complete, "test-model")


class FakeScreen:
    """lollo-mail-screen as Gmail triggers sees it. Answers `verdicts[message
    id]`, else `default`; None answers 503. `down`: the network fails."""

    def __init__(self) -> None:
        self.checks: list[dict[str, Any]] = []
        self.status_calls = 0
        self.verdicts: dict[str, Verdict | None] = {}
        self.default: Verdict | None = verdict("clean")
        self.model_configured = True
        self.down = False

    def handler(self, request: httpx.Request) -> httpx.Response:
        assert request.url.host == "lollo-mail-screen"
        if request.headers.get("authorization") != f"Bearer {SCREEN_TOKEN}":
            return httpx.Response(401, json={"error": "unauthorized"})
        if self.down:
            raise httpx.ConnectError("down")
        if request.url.path == STATUS_PATH:
            self.status_calls += 1
            return httpx.Response(200, json={"model_configured": self.model_configured, "last_answer": None})
        assert request.url.path == CHECK_PATH and request.method == "POST"
        body = json.loads(request.content)
        self.checks.append(body)
        found = self.verdicts.get(body["caller_ref"], self.default)
        if found is None:
            return httpx.Response(503, json={"error": "down"})
        return httpx.Response(200, json=response_json(body["caller_ref"], found))

    def client(self) -> ScreenClient:
        return ScreenClient(SCREEN_URL, SCREEN_TOKEN, httpx.AsyncClient(transport=httpx.MockTransport(self.handler)))


# -- The sidecar, wired together ----------------------------------------------


TOKEN = "ab" * 32


@dataclass
class Env:
    settings: Settings
    store: Store
    google: Google
    poller: Poller
    fake: FakeGoogle
    clock: Clock
    client: httpx.AsyncClient
    screen: FakeScreen

    def write_agents(self, agents: list[tuple[str, str]] | None = None) -> None:
        agents = agents if agents is not None else [(AGENT, "lucius"), (OTHER_AGENT, "hal")]
        self.store.set_agents([Agent(i, n) for i, n in agents])

    def write_heartbeat(self, age: float = 30, letta_ok: bool = True, error: str = "") -> None:
        now = self.clock.t
        self.clock.t = now - age
        try:
            self.store.set_heartbeat(letta_ok, error)
        finally:
            self.clock.t = now

    def requests(self) -> list[dict[str, Any]]:
        """Queued requests, as the executor would get them (without claiming)."""
        db = sqlite3.connect(self.settings.db_path)
        try:
            rows = db.execute("SELECT request FROM runs WHERE request != '' ORDER BY at, rowid").fetchall()
        finally:
            db.close()
        return [json.loads(r[0]) for r in rows]

    def db_text(self) -> str:
        db = sqlite3.connect(self.settings.db_path)
        try:
            return "\n".join(db.iterdump())
        finally:
            db.close()


@pytest.fixture
def settings(tmp_path) -> Settings:
    dirs = {name: tmp_path / name for name in ("data", "creds", "policy")}
    for d in dirs.values():
        d.mkdir()
    return Settings(
        team_domain="team1",
        audience="aud1",
        issuer="https://team1.cloudflareaccess.com",
        allowed_users=frozenset({EMAIL}),
        public_origin=ORIGIN,
        executor_token=TOKEN,
        data_dir=str(dirs["data"]),
        creds_dir=str(dirs["creds"]),
        policy_dir=str(dirs["policy"]),
    )


class FakeNotifier:
    """Stands in for lollo_common.notify.Notifier: keeps every payload, and
    answers `accepted` (False: the notifications service refused or was down)."""

    def __init__(self) -> None:
        self.sent: list[dict[str, str]] = []
        self.accepted = True

    async def send(self, payload: object) -> bool:
        assert isinstance(payload, dict)
        self.sent.append(payload)
        return self.accepted


def make_env(settings: Settings, clock: Clock, fake: FakeGoogle | None = None) -> Env:
    fake = fake or FakeGoogle(clock)
    client = httpx.AsyncClient(transport=httpx.MockTransport(fake.handler))
    store = Store(settings.db_path, clock=clock)
    google = Google(settings.policy_dir, settings.creds_dir, client, clock=clock)
    screen = FakeScreen()
    poller = Poller(
        store, google, settings.poll_seconds, FakeNotifier(), screen.client(), allowed_users=settings.allowed_users
    )
    return Env(settings, store, google, poller, fake, clock, client, screen)


@pytest.fixture
def env(settings, clock) -> Env:
    write_policy(settings.policy_dir)
    write_creds(settings.creds_dir)
    return make_env(settings, clock)


# -- Access JWTs --------------------------------------------------------------


@pytest.fixture(scope="session")
def signing_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(scope="session")
def other_key():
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


def raw_get(app: Any, raw_path: str, headers: dict[str, str]) -> int:
    """The status of a GET whose path reaches the app exactly as written, dot
    segments included (httpx, like browsers, would resolve them first)."""
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "https",
        "server": ("lollo-gmail-triggers", 8000),
        "client": ("192.0.2.1", 1234),
        "root_path": "",
        "path": unquote(raw_path),
        "raw_path": raw_path.encode(),
        "query_string": b"",
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
    }
    status: list[int] = []

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        if message["type"] == "http.response.start":
            status.append(message["status"])

    anyio.run(app, scope, receive, send)
    return status[0]


@pytest.fixture
def authenticator(settings: Settings, signing_key: Any) -> Authenticator:
    public = signing_key.public_key()
    return Authenticator(settings, key_resolver=lambda token: public)
