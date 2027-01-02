"""Google: the connection made in Settings -> Google, and the few Gmail calls the
poller, the form and the screening page need.

The BFF writes two files on volumes this sidecar mounts read-only
(upstream bff/src/google/settings.ts):
  /policy/sidecar.json      on/off, the account, workspace-mcp's --permissions
  /creds/<account>.json     the OAuth token, in google-auth's credential format
Settings -> Google stays the single switch: when sidecar.json says disabled,
nothing here calls Google. The access token is refreshed in memory only;
workspace-mcp owns the file and rewrites it.

With screening off, only metadata is ever requested (ids, labels, arrival times,
From, Subject, Authentication-Results), never bodies or snippets. With screening on (the
person's switch), message_full() also reads a new inbox message's decoded
text and HTML, capped, and its attachments' names and types, only to send
them to the mail screen: nothing here stores or logs them, and FullMessage's
repr leaves them out.

Writes are the screen's labels and the Spam move (messages.modify,
labels.create), and only with a write scope: gmail.modify or full access,
which Settings -> Google grants at its "organize" level. gmail.labels alone
can create labels but not put them on a message, so it does not count. A
failed write raises WriteFailed and never changes the poller's state: mail
stays where it is.
"""

from __future__ import annotations

import base64
import binascii
import email.message
import hashlib
import json
import logging
import os
import re
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from urllib.parse import quote

import httpx
from lollo_common.mailscreen import MAX_ATTACHMENT_NAME, MAX_ATTACHMENT_TYPE, MAX_ATTACHMENTS, MAX_TEXT

log = logging.getLogger("gmail_triggers.google")

GMAIL_API = "https://gmail.googleapis.com/gmail/v1/users/me"
DEFAULT_TOKEN_URI = "https://oauth2.googleapis.com/token"
# The refresh token is only ever sent to Google.
TOKEN_URIS = frozenset({DEFAULT_TOKEN_URI, "https://accounts.google.com/o/oauth2/token"})
_G = "https://www.googleapis.com/auth/"
# Any of these lets the poller read history and metadata.
GMAIL_SCOPES = frozenset({f"{_G}gmail.readonly", f"{_G}gmail.modify", "https://mail.google.com/"})
# Any of these lets screening label mail and move it to Spam (messages.modify).
WRITE_SCOPES = frozenset({f"{_G}gmail.modify", "https://mail.google.com/"})
METADATA_HEADERS = ("From", "Subject", "Authentication-Results")
# What message_full keeps of the headers: Reply-To for the screen's reply_to.
SCREEN_HEADERS = (*METADATA_HEADERS, "Reply-To")
# The labels screening puts on mail, found by name or created (ensure_labels).
SUSPECT_LABEL = "Lollo/Suspect"
QUARANTINE_LABEL = "Lollo/Quarantined"
SCREEN_LABELS = (SUSPECT_LABEL, QUARANTINE_LABEL)
# A message's MIME tree, walked by message_full: deeper or more parts are left out (cut).
MAX_MIME_DEPTH = 20
MAX_MIME_PARTS = 500
MAX_FILE = 64 * 1024
# Refresh this long before Google's expiry.
TOKEN_MARGIN_SECONDS = 60
MAX_HISTORY_PAGES = 50

# Gmail's reasons (error.errors[].reason or error.status) for a passing limit,
# as opposed to a missing permission. Any 429 is a limit too.
RATE_REASONS = frozenset(
    {"rateLimitExceeded", "userRateLimitExceeded", "dailyLimitExceeded", "quotaExceeded", "RESOURCE_EXHAUSTED"}
)

MESSAGE_ID = re.compile(r"[A-Za-z0-9]{1,64}")
LABEL_ID = re.compile(r"[A-Za-z0-9_-]{1,100}")
HISTORY_ID = re.compile(r"[0-9]{1,30}")
INTERNAL_DATE = re.compile(r"[0-9]{1,16}")


class Status(StrEnum):
    OK = "ok"
    NOT_CONNECTED = "not_connected"
    DISABLED = "disabled"
    GMAIL_NOT_GRANTED = "gmail_not_granted"
    RECONNECT = "reconnect"
    ERROR = "error"


class GoogleUnavailable(Exception):
    def __init__(self, status: Status, detail: str = ""):
        super().__init__(detail or status.value)
        self.status = status
        self.detail = detail

    def reason(self) -> str:
        """For the log: the fixed text in `detail`, and what kind of network error
        it was, by its class name alone (its message could hold a URL)."""
        cause = self.__cause__
        kind = f" ({type(cause).__name__})" if isinstance(cause, httpx.HTTPError) else ""
        return (self.detail or "-") + kind


class HistoryExpired(Exception):
    """Gmail no longer has history from the stored historyId (HTTP 404)."""


class WriteFailed(Exception):
    """A Gmail change that did not happen, as far as is known. `status_code` is
    Gmail's answer, 0 when there was none (no write scope, the network). `unsure`:
    it was sent and Gmail may have made it all the same. Never marks Google as
    unavailable: a failed write leaves mail where it is."""

    def __init__(self, reason: str, status_code: int = 0, unsure: bool = False):
        super().__init__(reason)
        self.status_code = status_code
        self.unsure = unsure or status_code >= 500


@dataclass(frozen=True)
class Policy:
    email: str
    client_id: str
    client_secret: str
    permissions: tuple[str, ...]


@dataclass(frozen=True)
class Creds:
    token: str
    expiry: float | None
    refresh_token: str
    token_uri: str
    client_id: str
    client_secret: str
    scopes: frozenset[str]

    @property
    def key(self) -> str:
        """Identifies this grant without keeping the refresh token around as a key."""
        return hashlib.sha256(self.refresh_token.encode()).hexdigest()


@dataclass(frozen=True)
class Label:
    id: str
    name: str
    type: str


@dataclass(frozen=True)
class FullMessage:
    """One message as the screen needs it. The bodies are decoded and capped at
    MAX_TEXT characters each (`cut` when anything was left out) and are never
    in the repr, so an exception or a log line can't carry them."""

    id: str
    label_ids: list[str]
    # SCREEN_HEADERS only, as (name, value).
    headers: list[tuple[str, str]]
    text: str = field(repr=False)
    html: str = field(repr=False)
    cut: bool
    # (file name, MIME type), at most MAX_ATTACHMENTS; never content.
    attachments: tuple[tuple[str, str], ...]
    # When Gmail got it, in milliseconds; None when Gmail gave no usable date.
    internal_date: int | None = None

    def metadata(self) -> dict[str, Any]:
        """The dict Gmail.message() returns, for matcher.parse_message."""
        return {
            "id": self.id,
            "labelIds": list(self.label_ids),
            "internalDate": self.internal_date,
            "headers": list(self.headers),
        }


@dataclass(frozen=True)
class HistoryPage:
    # (message id, label ids when added), oldest first, each id once.
    added: list[tuple[str, frozenset[str]]]
    # Where the next poll starts.
    history_id: str
    complete: bool


@dataclass(frozen=True)
class Arrived:
    """What Gmail.arrived_since found: for each label, message ids newest first,
    as Gmail lists them."""

    by_label: dict[str, list[str]]

    @property
    def added(self) -> list[tuple[str, frozenset[str]]]:
        """(message id, the labels it was found under), like HistoryPage.added:
        inbox messages first, oldest first, then each other label's."""
        labels: dict[str, set[str]] = {}
        for label in sorted(self.by_label, key=lambda lb: lb != "INBOX"):
            for mid in reversed(self.by_label[label]):
                labels.setdefault(mid, set()).add(label)
        return [(mid, frozenset(found)) for mid, found in labels.items()]


def credential_file_name(email: str) -> str:
    """workspace-mcp's file name for an account (upstream credentialFileName)."""
    return quote(email, safe="@._-") + ".json"


def _read_json(path: str) -> Any:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        with os.fdopen(fd, "rb") as f:
            fd = -1
            data = f.read(MAX_FILE + 1)
    finally:
        if fd >= 0:
            os.close(fd)
    if len(data) > MAX_FILE:
        raise ValueError("file too large")
    return json.loads(data)


def read_policy(policy_dir: str) -> Policy:
    try:
        raw = _read_json(os.path.join(policy_dir, "sidecar.json"))
    except FileNotFoundError as e:
        raise GoogleUnavailable(Status.NOT_CONNECTED) from e
    except (OSError, ValueError) as e:
        raise GoogleUnavailable(Status.NOT_CONNECTED, "Settings -> Google could not be read") from e
    if not isinstance(raw, dict) or raw.get("enabled") is not True:
        raise GoogleUnavailable(Status.DISABLED)
    email, perms = raw.get("email"), raw.get("permissions")
    if not isinstance(email, str) or "@" not in email or not isinstance(perms, list):
        raise GoogleUnavailable(Status.NOT_CONNECTED)
    permissions = tuple(p for p in perms if isinstance(p, str))
    if not any(p.startswith("gmail:") for p in permissions):
        raise GoogleUnavailable(Status.GMAIL_NOT_GRANTED)
    return Policy(
        email=email.strip().lower(),
        client_id=str(raw.get("clientId") or ""),
        client_secret=str(raw.get("clientSecret") or ""),
        permissions=permissions,
    )


def _parse_expiry(value: Any) -> float | None:
    # google-auth writes naive UTC ISO ("2026-01-01T10:00:00.123456").
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.removesuffix("Z"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.timestamp()


def read_creds(creds_dir: str, policy: Policy) -> Creds:
    path = os.path.join(creds_dir, credential_file_name(policy.email))
    try:
        raw = _read_json(path)
    except FileNotFoundError as e:
        raise GoogleUnavailable(Status.NOT_CONNECTED) from e
    except (OSError, ValueError) as e:
        raise GoogleUnavailable(Status.NOT_CONNECTED, "the Google token could not be read") from e
    if not isinstance(raw, dict) or not isinstance(raw.get("refresh_token"), str) or not raw["refresh_token"]:
        raise GoogleUnavailable(Status.NOT_CONNECTED)
    scopes = raw.get("scopes")
    scope_set = frozenset(s for s in scopes if isinstance(s, str)) if isinstance(scopes, list) else frozenset()
    if not scope_set & GMAIL_SCOPES:
        raise GoogleUnavailable(Status.GMAIL_NOT_GRANTED)
    token = raw.get("token")
    return Creds(
        token=token if isinstance(token, str) else "",
        expiry=_parse_expiry(raw.get("expiry")),
        refresh_token=raw["refresh_token"],
        token_uri=str(raw.get("token_uri") or DEFAULT_TOKEN_URI),
        client_id=str(raw.get("client_id") or policy.client_id),
        client_secret=str(raw.get("client_secret") or policy.client_secret),
        scopes=scope_set,
    )


def _charset(headers: Sequence[tuple[str, str]]) -> str:
    """The part's charset from its Content-Type, or utf-8."""
    for name, value in headers:
        if name.lower() == "content-type":
            msg = email.message.Message()
            try:
                msg["Content-Type"] = value
                return msg.get_content_charset() or "utf-8"
            except Exception:
                return "utf-8"
    return "utf-8"


def _decode_body(data: str, charset: str, room: int) -> tuple[str, bool]:
    """A part's body.data (base64url, padded or not) as text in its charset,
    bad bytes replaced, decoding no more than `room` characters' worth; and
    whether anything was left out."""
    # Every character is at most 4 bytes, and every 3 bytes 4 base64 characters.
    limit = ((room * 4 + 2) // 3 + 1) * 4
    data = "".join(data.split())
    cut = len(data) > limit
    data = data[:limit]
    try:
        raw = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
    except (binascii.Error, ValueError):
        return "", False
    try:
        text = raw.decode(charset, "replace")
    except (LookupError, TypeError, ValueError):
        # An unknown charset, a codec that isn't a text encoding, or one that
        # raises whatever the error handler (idna, undefined: UnicodeError).
        text = raw.decode("utf-8", "replace")
    if len(text) > room:
        text, cut = text[:room], True
    return text, cut


def _headers(part: Mapping[str, Any]) -> list[tuple[str, str]]:
    items = part.get("headers")
    return [
        (h["name"], h["value"])
        for h in (items if isinstance(items, list) else [])
        if isinstance(h, dict) and isinstance(h.get("name"), str) and isinstance(h.get("value"), str)
    ]


# An attached message (message/rfc822) is someone else's mail: its bodies go to
# the screen behind the markers the screen reads as the start of a forward
# (Gmail's forward line; Thunderbird's forward container), never as the
# sender's own text.
FORWARD_TEXT = "---------- Forwarded message ---------\n"
FORWARD_HTML_START = '<div class="moz-forward-container">'
FORWARD_HTML_END = "</div>"


class _Bodies:
    """What a MIME walk collects: text/plain and text/html bodies (each within
    MAX_TEXT), attachment names and types, and whether anything was left out.
    The bodies of an attached message come after a forward marker; a marker
    goes in whole, with its body's first characters, or not at all."""

    def __init__(self) -> None:
        self.text: list[str] = []
        self.html: list[str] = []
        self.room = {"text": MAX_TEXT, "html": MAX_TEXT}
        self.attachments: list[tuple[str, str]] = []
        self.cut = False
        self.parts = 0
        # The marker the next body of each kind starts with: set on entering an
        # attached message, cleared once written.
        self.marker = {"text": "", "html": ""}

    def walk(self, part: object, depth: int = 0) -> None:
        if not isinstance(part, dict):
            return
        self.parts += 1
        if depth > MAX_MIME_DEPTH or self.parts > MAX_MIME_PARTS:
            self.cut = True
            return
        mime = str(part.get("mimeType") or "").lower()
        children = part.get("parts")
        if isinstance(children, list) and children:
            # multipart/*, and an attached message Gmail has opened up.
            attached = mime == "message/rfc822"
            outer = self.marker
            if attached:
                self.marker = {"text": FORWARD_TEXT, "html": FORWARD_HTML_START}
            for child in children:
                self.walk(child, depth + 1)
            if attached:
                if not self.marker["html"]:
                    # Its HTML began with the container: closed here, in the room kept for it.
                    self.html.append(FORWARD_HTML_END)
                self.marker = outer
            return
        headers = _headers(part)
        filename = part.get("filename") if isinstance(part.get("filename"), str) else ""
        disposition = next((v for k, v in headers if k.lower() == "content-disposition"), "")
        if filename or disposition.strip().lower().startswith("attachment") or not mime.startswith("text/"):
            if mime.startswith("multipart/"):
                return
            if len(self.attachments) < MAX_ATTACHMENTS:
                self.attachments.append((filename[:MAX_ATTACHMENT_NAME], mime[:MAX_ATTACHMENT_TYPE]))
            else:
                self.cut = True
            return
        kind = {"text/plain": "text", "text/html": "html"}.get(mime)
        body = part.get("body")
        data = body.get("data") if isinstance(body, dict) else None
        if kind is None or not isinstance(data, str) or not data:
            return
        joined = getattr(self, kind)
        lead = ("\n" if joined else "") + self.marker[kind]
        close = FORWARD_HTML_END if kind == "html" and self.marker[kind] else ""
        room = self.room[kind] - len(lead) - len(close)
        if room <= 0:
            self.cut = True
            return
        text, cut = _decode_body(data, _charset(headers), room)
        joined.append(lead + text)
        self.room[kind] -= len(lead) + len(text) + len(close)
        self.marker[kind] = ""
        self.cut = self.cut or cut


def _internal_date(data: Mapping[str, Any]) -> int | None:
    """A message's internalDate (milliseconds, a string in Gmail's JSON)."""
    value = str(data.get("internalDate", ""))
    return int(value) if INTERNAL_DATE.fullmatch(value) else None


def _rate_limited(resp: httpx.Response) -> bool:
    try:
        error = resp.json().get("error")
    except (ValueError, AttributeError):
        return False
    if not isinstance(error, dict):
        return False
    reasons = {error.get("status")}
    items = error.get("errors")
    for item in items if isinstance(items, list) else []:
        if isinstance(item, dict):
            reasons.add(item.get("reason"))
    return bool(reasons & RATE_REASONS)


@dataclass
class _Token:
    value: str
    expires_at: float
    key: str


class Google:
    def __init__(
        self, policy_dir: str, creds_dir: str, client: httpx.AsyncClient, clock: Callable[[], float] = time.time
    ):
        self._policy_dir = policy_dir
        self._creds_dir = creds_dir
        self._client = client
        self._clock = clock
        self._token: _Token | None = None
        # The last network outcome; local problems are read fresh by status().
        self._status = Status.OK
        self._detail = ""
        self._failed_key: str | None = None

    def _fail(self, status: Status, detail: str = "", key: str | None = None) -> GoogleUnavailable:
        self._status, self._detail, self._failed_key = status, detail, key
        return GoogleUnavailable(status, detail)

    def status(self) -> tuple[Status, str]:
        """For the page: what is wrong now, without calling Google."""
        try:
            policy = read_policy(self._policy_dir)
            creds = read_creds(self._creds_dir, policy)
        except GoogleUnavailable as e:
            return e.status, e.detail
        if self._status == Status.RECONNECT and self._failed_key != creds.key:
            # Reconnected in Settings since the refresh failed.
            return Status.OK, ""
        return self._status, self._detail

    def can_write(self) -> bool | None:
        """For the page, without calling Google: whether the stored token allows
        labels and the Spam move; None when Gmail can't be used at all."""
        try:
            creds = read_creds(self._creds_dir, read_policy(self._policy_dir))
        except GoogleUnavailable:
            return None
        return bool(creds.scopes & WRITE_SCOPES)

    async def connect(self) -> Gmail:
        """Reads the policy and token afresh; raises GoogleUnavailable when Gmail can't be used."""
        try:
            policy = read_policy(self._policy_dir)
            creds = read_creds(self._creds_dir, policy)
        except GoogleUnavailable as e:
            self._token = None
            raise self._fail(e.status, e.detail) from e
        gmail = Gmail(self, policy.email, creds)
        await self.access_token(creds)
        self._status, self._detail, self._failed_key = Status.OK, "", None
        return gmail

    async def access_token(self, creds: Creds, force: bool = False, mark: bool = True) -> str:
        """The access token, refreshed when due. A failure raises GoogleUnavailable,
        and also becomes the status the page shows unless `mark` is False (a
        write's refresh: WriteFailed never marks Google unavailable)."""

        def fail(status: Status, detail: str = "", key: str | None = None) -> GoogleUnavailable:
            return self._fail(status, detail, key) if mark else GoogleUnavailable(status, detail)

        now = self._clock()
        cached = self._token
        if not force and cached and cached.key == creds.key and cached.expires_at > now + TOKEN_MARGIN_SECONDS:
            return cached.value
        if not force and creds.token and creds.expiry and creds.expiry > now + TOKEN_MARGIN_SECONDS:
            # workspace-mcp keeps the file's token fresh; use it while it lasts.
            self._token = _Token(creds.token, creds.expiry, creds.key)
            return creds.token
        if creds.token_uri not in TOKEN_URIS:
            raise fail(Status.ERROR, "the Google token names an unknown token address")
        try:
            resp = await self._client.post(
                creds.token_uri,
                data={
                    "grant_type": "refresh_token",
                    "refresh_token": creds.refresh_token,
                    "client_id": creds.client_id,
                    "client_secret": creds.client_secret,
                },
            )
        except httpx.HTTPError as e:
            raise fail(Status.ERROR, "could not reach Google") from e
        try:
            body = resp.json()
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            body = {}
        if resp.status_code != 200:
            code = body.get("error")
            code = code if isinstance(code, str) and re.fullmatch(r"[a-z_]{1,40}", code) else str(resp.status_code)
            if code == "invalid_grant":
                raise fail(Status.RECONNECT, key=creds.key)
            raise fail(Status.ERROR, f"Google refused to refresh the token ({code})")
        value, expires_in = body.get("access_token"), body.get("expires_in")
        if not isinstance(value, str) or not value:
            raise fail(Status.ERROR, "Google sent no access token")
        lifetime = expires_in if isinstance(expires_in, int) and expires_in > 0 else 3600
        self._token = _Token(value, now + lifetime, creds.key)
        return value


class Gmail:
    """One poll's (or one page view's) view of the account."""

    def __init__(self, google: Google, email: str, creds: Creds):
        self._google = google
        self.email = email
        self._creds = creds

    @property
    def can_write(self) -> bool:
        """The token allows labels and the Spam move (WRITE_SCOPES)."""
        return bool(self._creds.scopes & WRITE_SCOPES)

    async def _send(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
        mark: bool = True,
    ) -> httpx.Response:
        """One Gmail call with the access token, refreshed and tried once more on a 401.
        Raises httpx.HTTPError when Gmail can't be reached, GoogleUnavailable when
        the token can't be refreshed (marking Google unavailable unless `mark` is False)."""
        google = self._google
        for attempt in (0, 1):
            token = await google.access_token(self._creds, force=attempt > 0, mark=mark)
            resp = await google._client.request(
                method, GMAIL_API + path, params=params, json=body, headers={"authorization": f"Bearer {token}"}
            )
            if resp.status_code == 401 and attempt == 0:
                continue
            break
        return resp

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
        """GET a Gmail resource. None for 404; GoogleUnavailable for anything else that failed."""
        google = self._google
        try:
            resp = await self._send("GET", path, params)
        except httpx.HTTPError as e:
            raise google._fail(Status.ERROR, "could not reach Gmail") from e
        if resp.status_code == 404:
            return None
        if resp.status_code == 429 or (resp.status_code == 403 and _rate_limited(resp)):
            # Over a rate or quota limit: passes by itself, never a pause.
            raise google._fail(Status.ERROR, "Gmail asked to slow down")
        if resp.status_code == 403:
            raise google._fail(Status.GMAIL_NOT_GRANTED)
        if resp.status_code != 200:
            raise google._fail(Status.ERROR, f"Gmail answered {resp.status_code}")
        try:
            data = resp.json()
        except ValueError as e:
            raise google._fail(Status.ERROR, "Gmail sent something unreadable") from e
        if not isinstance(data, dict):
            raise google._fail(Status.ERROR, "Gmail sent something unreadable")
        return data

    async def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any] | None:
        """POST a change to Gmail. None for 404 (the message is gone); WriteFailed
        for anything else that failed, Google's state untouched. Every write goes
        through here, and only with a write scope."""
        if not self.can_write:
            raise WriteFailed("no write scope")
        try:
            resp = await self._send("POST", path, body=body, mark=False)
        except httpx.HTTPError as e:
            raise WriteFailed("could not reach Gmail", unsure=True) from e
        except GoogleUnavailable as e:
            # The token's refresh failed: the write didn't happen, nothing more.
            raise WriteFailed("the Google token could not be refreshed") from e
        if resp.status_code == 404:
            return None
        if resp.status_code == 429 or (resp.status_code == 403 and _rate_limited(resp)):
            raise WriteFailed("Gmail asked to slow down", resp.status_code)
        if resp.status_code != 200:
            raise WriteFailed(f"Gmail answered {resp.status_code}", resp.status_code)
        try:
            data = resp.json()
        except ValueError:
            data = {}
        return data if isinstance(data, dict) else {}

    async def profile(self) -> str:
        """The mailbox's current historyId."""
        data = await self._get("/profile")
        history_id = str((data or {}).get("historyId", ""))
        if not HISTORY_ID.fullmatch(history_id):
            raise self._google._fail(Status.ERROR, "Gmail sent no history position")
        return history_id

    async def history(self, start: str) -> HistoryPage:
        added: dict[str, set[str]] = {}
        page_token: str | None = None
        last_record = start
        for _ in range(MAX_HISTORY_PAGES):
            params: dict[str, Any] = {"startHistoryId": start, "historyTypes": "messageAdded", "maxResults": 500}
            if page_token:
                params["pageToken"] = page_token
            data = await self._get("/history", params)
            if data is None:
                raise HistoryExpired()
            records = data.get("history")
            for record in records if isinstance(records, list) else []:
                if not isinstance(record, dict):
                    continue
                rid = str(record.get("id", ""))
                if HISTORY_ID.fullmatch(rid):
                    last_record = rid
                for item in record.get("messagesAdded") or []:
                    msg = item.get("message") if isinstance(item, dict) else None
                    if not isinstance(msg, dict) or not MESSAGE_ID.fullmatch(str(msg.get("id", ""))):
                        continue
                    labels = msg.get("labelIds")
                    valid = (
                        {lb for lb in labels if isinstance(lb, str) and LABEL_ID.fullmatch(lb)}
                        if isinstance(labels, list)
                        else set()
                    )
                    added.setdefault(msg["id"], set()).update(valid)
            page_token = data.get("nextPageToken") if isinstance(data.get("nextPageToken"), str) else None
            if not page_token:
                history_id = str(data.get("historyId", ""))
                if not HISTORY_ID.fullmatch(history_id):
                    history_id = last_record
                return HistoryPage([(k, frozenset(v)) for k, v in added.items()], history_id, True)
        # Too much at once: continue after the last record next poll.
        return HistoryPage([(k, frozenset(v)) for k, v in added.items()], last_record, False)

    async def arrived_since(self, label_ids: Iterable[str], since: int) -> Arrived:
        """The messages under each label that arrived after `since` (Unix time),
        found by a search: for when history can't say. Gmail leaves Spam and
        Trash out. The labels are the messages' current ones. INBOX is searched
        last: mail that arrives meanwhile is then never found under another
        label and missed in the inbox, where screening looks for it."""
        by_label: dict[str, list[str]] = {}
        for label in sorted(set(label_ids), key=lambda lb: (lb == "INBOX", lb)):
            found: dict[str, None] = {}
            page_token: str | None = None
            for _ in range(MAX_HISTORY_PAGES):
                params: dict[str, Any] = {
                    "labelIds": label,
                    "q": f"after:{since}",
                    "maxResults": 500,
                    "fields": "messages/id,nextPageToken",
                }
                if page_token:
                    params["pageToken"] = page_token
                # None (404): the label is gone, and nothing is under it.
                data = await self._get("/messages", params) or {}
                items = data.get("messages")
                for item in items if isinstance(items, list) else []:
                    mid = item.get("id") if isinstance(item, dict) else None
                    if isinstance(mid, str) and MESSAGE_ID.fullmatch(mid):
                        found[mid] = None
                page_token = data.get("nextPageToken") if isinstance(data.get("nextPageToken"), str) else None
                if not page_token:
                    break
            else:
                log.warning("search stopped after %d pages; older mail was not found", MAX_HISTORY_PAGES)
            by_label[label] = list(found)
        return Arrived(by_label)

    async def message(self, message_id: str) -> dict[str, Any] | None:
        """Labels, arrival time and the three metadata headers of one message; None if it is gone.
        `fields` keeps everything else (snippet included) out of the response."""
        if not MESSAGE_ID.fullmatch(message_id):
            return None
        data = await self._get(
            f"/messages/{message_id}",
            {
                "format": "metadata",
                "metadataHeaders": list(METADATA_HEADERS),
                "fields": "id,labelIds,internalDate,payload/headers",
            },
        )
        if data is None:
            return None
        labels = data.get("labelIds")
        headers = (data.get("payload") or {}).get("headers") if isinstance(data.get("payload"), dict) else None
        wanted = {h.lower() for h in METADATA_HEADERS}
        return {
            "id": message_id,
            "labelIds": [lb for lb in labels if isinstance(lb, str) and LABEL_ID.fullmatch(lb)]
            if isinstance(labels, list)
            else [],
            "internalDate": _internal_date(data),
            "headers": [
                (h["name"], h["value"])
                for h in (headers if isinstance(headers, list) else [])
                if isinstance(h, dict)
                and isinstance(h.get("name"), str)
                and isinstance(h.get("value"), str)
                and h["name"].lower() in wanted
            ],
        }

    async def labels(self) -> list[Label]:
        data = await self._get("/labels") or {}
        out = []
        for item in data.get("labels") or []:
            if not isinstance(item, dict):
                continue
            lid, name = item.get("id"), item.get("name")
            if isinstance(lid, str) and LABEL_ID.fullmatch(lid) and isinstance(name, str) and name.strip():
                out.append(Label(lid, name.strip()[:200], str(item.get("type") or "user")))
        return out

    async def message_full(self, message_id: str) -> FullMessage | None:
        """One message for the screen (format=full): labels, arrival time, SCREEN_HEADERS, the
        decoded text/plain and text/html bodies (MIME parts walked, base64url
        decoded in each part's charset with bad bytes replaced, each capped at
        MAX_TEXT characters), and attachment names and types. None if it is gone.
        Called only with screening on; the bodies go to the screen and nowhere else."""
        if not MESSAGE_ID.fullmatch(message_id):
            return None
        data = await self._get(
            f"/messages/{message_id}", {"format": "full", "fields": "id,labelIds,internalDate,payload"}
        )
        if data is None:
            return None
        payload = data.get("payload") if isinstance(data.get("payload"), dict) else {}
        labels = data.get("labelIds")
        wanted = {h.lower() for h in SCREEN_HEADERS}
        bodies = _Bodies()
        bodies.walk(payload)
        return FullMessage(
            id=message_id,
            label_ids=[lb for lb in labels if isinstance(lb, str) and LABEL_ID.fullmatch(lb)]
            if isinstance(labels, list)
            else [],
            headers=[(k, v) for k, v in _headers(payload) if k.lower() in wanted],
            text="".join(bodies.text),
            html="".join(bodies.html),
            cut=bodies.cut,
            attachments=tuple(bodies.attachments),
            internal_date=_internal_date(data),
        )

    async def labels_of(self, message_id: str) -> list[str] | None:
        """A message's labels (format=minimal), or None if Gmail no longer has it."""
        if not MESSAGE_ID.fullmatch(message_id):
            return None
        data = await self._get(f"/messages/{message_id}", {"format": "minimal", "fields": "id,labelIds"})
        if data is None:
            return None
        labels = data.get("labelIds")
        if not isinstance(labels, list):
            return []
        return [lb for lb in labels if isinstance(lb, str) and LABEL_ID.fullmatch(lb)]

    async def ensure_labels(self, known: Mapping[str, str] | None = None) -> dict[str, str]:
        """The ids of SCREEN_LABELS: `known` when it holds both, else found by
        name in Gmail's labels, else created. WriteFailed without a write scope
        or when a label can't be made."""
        if known and all(LABEL_ID.fullmatch(str(known.get(name, ""))) for name in SCREEN_LABELS):
            return {name: known[name] for name in SCREEN_LABELS}
        if not self.can_write:
            raise WriteFailed("no write scope")
        for attempt in (0, 1):
            found = {lb.name: lb.id for lb in await self.labels() if lb.name in SCREEN_LABELS}
            try:
                for name in SCREEN_LABELS:
                    if name not in found:
                        shown = {"labelListVisibility": "labelShow", "messageListVisibility": "show"}
                        made = await self._post("/labels", {"name": name, **shown})
                        lid = (made or {}).get("id")
                        if not isinstance(lid, str) or not LABEL_ID.fullmatch(lid):
                            raise WriteFailed("Gmail made no label")
                        found[name] = lid
                return found
            except WriteFailed as e:
                # 409: made meanwhile (by another poll or by hand): find it again.
                if e.status_code != 409 or attempt:
                    raise
        raise WriteFailed("labels could not be made")  # pragma: no cover

    async def modify(self, message_id: str, add: Sequence[str], remove: Sequence[str]) -> bool:
        """Adds and removes labels on one message; False if Gmail no longer has
        it. WriteFailed otherwise (400: a label id Gmail doesn't know)."""
        if not MESSAGE_ID.fullmatch(message_id):
            return False
        done = await self._post(
            f"/messages/{message_id}/modify", {"addLabelIds": list(add), "removeLabelIds": list(remove)}
        )
        return done is not None

    async def label(self, message_id: str, labels: Mapping[str, str]) -> bool:
        """Adds Lollo/Suspect (`labels` from ensure_labels)."""
        return await self.modify(message_id, [labels[SUSPECT_LABEL]], [])

    async def quarantine(self, message_id: str, labels: Mapping[str, str]) -> bool:
        """Adds SPAM and Lollo/Quarantined, removes INBOX."""
        return await self.modify(message_id, ["SPAM", labels[QUARANTINE_LABEL]], ["INBOX"])

    async def release(self, message_id: str, labels: Mapping[str, str]) -> bool:
        """Undoes quarantine(): back in the inbox, Lollo/Quarantined swapped for Lollo/Suspect."""
        return await self.modify(message_id, ["INBOX", labels[SUSPECT_LABEL]], ["SPAM", labels[QUARANTINE_LABEL]])
