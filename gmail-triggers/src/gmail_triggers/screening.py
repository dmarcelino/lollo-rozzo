"""Mail screening: the client of the mail screen (lollo-mail-screen), who counts as
a trusted sender, the request one message becomes, and the labels screening
puts on mail. The poller's screening stage (poller.py) and the screening page
(app.py) use these; the shapes and the action policy are lollo_common.mailscreen's.

Bodies pass through here in memory, on their way to the screen, and nowhere
else: nothing here stores or logs them. Logs hold message ids, levels, codes
and outcomes only.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence
from dataclasses import replace

import anyio
import httpx
from lollo_common.mailscreen import (
    CHECK_PATH,
    MAX_SUBJECT,
    STATUS_PATH,
    Attachment,
    Finding,
    Level,
    Part,
    ScreenError,
    ScreenRequest,
    Status,
    Verdict,
    parse_response,
    parse_status,
)

from .config import SCREEN_STATUS_TIMEOUT_SECONDS, SCREEN_TIMEOUT_SECONDS
from .google import QUARANTINE_LABEL, SUSPECT_LABEL, FullMessage, Gmail, GoogleUnavailable, WriteFailed
from .matcher import MAX_ADDRESS_HEADER, Message, addresses
from .store import Store

log = logging.getLogger("gmail_triggers.screening")

# The screen's answers are small; anything larger is not one.
MAX_RESPONSE = 64 * 1024


class ScreenClient:
    """Gmail triggers' client of the mail screen, with its own token (SCREEN_TOKEN).
    Neither call raises: any error, timeout or malformed answer is None, which
    callers read as "unscreened" (check) or "unknown" (status)."""

    def __init__(self, base_url: str, token: str, client: httpx.AsyncClient | None = None):
        self._url = base_url.rstrip("/")
        self._token = token
        # The screen is on the stack network: never through a proxy, never redirected.
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(SCREEN_TIMEOUT_SECONDS), follow_redirects=False, trust_env=False
        )

    def __repr__(self) -> str:
        return f"ScreenClient(url={self._url!r})"

    @property
    def available(self) -> bool:
        """Configured: a URL and a well-formed token (Settings.from_env checked it)."""
        return bool(self._url and self._token)

    def _headers(self) -> dict[str, str]:
        return {"authorization": f"Bearer {self._token}", "content-type": "application/json"}

    async def _call(self, method: str, path: str, timeout: float, body: bytes | None = None) -> object | None:
        """The JSON answer of a 200, or None."""
        try:
            with anyio.fail_after(timeout):
                resp = await self._client.request(
                    method, self._url + path, content=body, headers=self._headers(), timeout=timeout
                )
        except Exception as e:  # network, timeout, anything: never stops mail
            log.warning("screen %s failed error=%s", path, type(e).__name__)
            return None
        if resp.status_code != 200 or len(resp.content) > MAX_RESPONSE:
            log.warning("screen %s answered status=%s", path, resp.status_code)
            return None
        try:
            return resp.json()
        except ValueError:
            log.warning("screen %s answered something unreadable", path)
            return None

    async def check(self, request: ScreenRequest) -> Verdict | None:
        """The verdict for one email, or None (unscreened)."""
        if not self.available:
            return None
        try:
            body = request.fitted().to_body()
        except ScreenError:
            log.warning("screen request not sent message=%s reason=too large", request.caller_ref)
            return None
        answer = await self._call("POST", CHECK_PATH, SCREEN_TIMEOUT_SECONDS, body)
        if answer is None:
            return None
        try:
            ref, verdict = parse_response(answer)
        except ScreenError as e:
            log.warning("screen answer refused message=%s reason=%s", request.caller_ref, e)
            return None
        if ref != request.caller_ref:
            log.warning("screen answer refused message=%s reason=another message", request.caller_ref)
            return None
        return verdict

    async def status(self) -> Status | None:
        """Whether the screen has a model, or None when it can't be asked."""
        if not self.available:
            return None
        answer = await self._call("GET", STATUS_PATH, SCREEN_STATUS_TIMEOUT_SECONDS)
        if answer is None:
            return None
        try:
            return parse_status(answer)
        except ScreenError:
            return None


def is_trusted(message: Message, allowed_users: Iterable[str], listed: Iterable[str]) -> bool:
    """Design D8: the exact sender is one of the person's own addresses
    (ALLOWED_USERS) or on the page's list, and Gmail's sender check (DMARC)
    passed for it. A rule's sender list never makes a sender trusted."""
    if not message.sender or not message.verified:
        return False
    return message.sender in {a.lower() for a in allowed_users} | {a.lower() for a in listed}


def _labels(address: str) -> list[str]:
    """The labels of an address's domain, from the right. Empty ones are left
    out, as the screen does: "a..com" is no further from "b.a.com" than "a.com"."""
    return [label for label in reversed(address.rpartition("@")[2].split(".")) if label]


def read_reply_to(headers: Sequence[tuple[str, str]], sender: str) -> tuple[str, bool]:
    """The one reply-to address the screen is told of, and whether every address
    could be read. Of several, in one header or more, it is the one sharing the
    fewest domain labels with the sender, counted from the right: if any is at
    another registrable domain, so is this one, and the screen sees it."""
    values = [v.strip() for k, v in headers if k.lower() == "reply-to"]
    if sum(map(len, values)) > MAX_ADDRESS_HEADER:
        return "", False
    found = [a for v in values for a in addresses(v)]
    ours = _labels(sender)

    def nearness(address: str) -> tuple[int, int]:
        theirs, n = _labels(address), 0
        for a, b in zip(ours, theirs, strict=False):
            if a != b:
                break
            n += 1
        # On a tie the longer domain: "b.co.uk" is another domain than "co.uk".
        return n, -len(theirs)

    return min(filter(None, found), key=nearness, default=""), all(found)


def screen_request(full: FullMessage, message: Message, trusted: bool) -> ScreenRequest:
    """The request for one message (ScreenError if it can't be made). `message`
    is full.metadata() parsed: the sender as matching reads it."""
    reply_to, _ = read_reply_to(full.headers, message.sender)
    subjects = [v for k, v in full.headers if k.lower() == "subject"]
    return ScreenRequest(
        sender=message.sender,
        reply_to=reply_to,
        sender_verified=message.verified,
        subject=subjects[0][:MAX_SUBJECT] if subjects else "",
        text=full.text,
        html=full.html,
        cut=full.cut,
        attachments=tuple(Attachment(name, kind) for name, kind in full.attachments),
        own_part_trusted=trusted,
        caller_ref=full.id,
    ).fitted()


def with_unreadable(verdict: Verdict | None, full: FullMessage, message: Message) -> Verdict | None:
    """The screen's answer, with the codes it can't give because an address it
    would check could not be read. They are weak codes, so they make a clean
    verdict suspect and never high, as the screen's own would. No answer stays
    no answer."""
    if verdict is None:
        return None
    codes = []
    if not read_reply_to(full.headers, message.sender)[1]:
        codes.append(Finding("reply_to_differs", Part.OWN))
    if not message.sender:
        codes.append(Finding("sender_unverified", Part.OWN))
    if not codes:
        return verdict
    level = verdict.level if verdict.level.at_least(Level.SUSPECT) else Level.SUSPECT
    return replace(verdict, level=level, findings=(*verdict.findings, *codes))


# -- the labels ---------------------------------------------------------------
_STATE_KEYS = {SUSPECT_LABEL: "label_suspect", QUARANTINE_LABEL: "label_quarantined"}


async def label_ids(store: Store, gmail: Gmail, refresh: bool = False) -> dict[str, str]:
    """The ids of Lollo/Suspect and Lollo/Quarantined, kept in the store per
    account; found again by name, or created, when unknown or `refresh`."""
    known = None
    if not refresh and store.get("labels_account") == gmail.email:
        known = {name: store.get(key) or "" for name, key in _STATE_KEYS.items()}
    try:
        labels = await gmail.ensure_labels(known)
    except GoogleUnavailable as e:
        raise WriteFailed("labels could not be read") from e
    if labels != known:
        store.set(labels_account=gmail.email, **{key: labels[name] for name, key in _STATE_KEYS.items()})
    return labels


async def write(store: Store, gmail: Gmail, message_id: str, action: str) -> bool:
    """`action` (label, quarantine or release) on one message; False if Gmail no
    longer has it, WriteFailed if it didn't happen. A label Gmail no longer
    knows (renamed or deleted: 400) is found again or made, once."""
    for attempt in (0, 1):
        labels = await label_ids(store, gmail, refresh=attempt > 0)
        try:
            done = await getattr(gmail, action)(message_id, labels)
        except WriteFailed as e:
            if e.status_code == 400 and attempt == 0:
                continue
            log.warning("gmail write message=%s action=%s failed=%s", message_id, action, e)
            raise
        log.info("gmail write message=%s action=%s done=%s", message_id, action, done)
        return done
    raise WriteFailed("unreachable")  # pragma: no cover
