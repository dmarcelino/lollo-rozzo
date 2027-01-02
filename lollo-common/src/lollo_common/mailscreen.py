"""What the mail screen (lollo-mail-screen) and its callers (Gmail triggers) agree
on: the request and verdict shapes at /screen/v1/, the reason codes, the level
rules and what a caller does with a verdict.

Pure: no I/O, no clock, nothing but the standard library and lollo_common.text,
so both sides import the same definitions and a code added on one side cannot
be misread on the other.

- A request (ScreenRequest) is one email made neutral: addresses, whether
  Gmail's sender check passed, the subject, the decoded plain and HTML bodies
  (each at most MAX_TEXT characters, `cut` when shortened), attachment names
  and types, whether the email's own part is the person's (own_part_trusted)
  and an opaque caller_ref the service only echoes.
- A verdict (Verdict) is a level, reason codes each tagged with the part of the
  email it concerns, whether the model judge answered (complete) and the
  model's name. It never holds text taken from the email: every code is from a
  fixed set, and that is checked on both sides.
- No verdict at all (the screen down, late, over a limit, or screening off) is
  `None` everywhere here: `decide`, `row_tag` and `short_tag` take
  `Verdict | None`, and None reads as "unscreened". There is no sentinel
  verdict, so an unscreened mail can't be mistaken for a clean one.

Errors are ScreenError, whose message is a short reason that never quotes the
input.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Any, NamedTuple

from .text import encodable, one_line

# ── the API ──────────────────────────────────────────────────────────────────

SCREEN_PREFIX = "/screen/v1"
CHECK_PATH = f"{SCREEN_PREFIX}/check"
STATUS_PATH = f"{SCREEN_PREFIX}/status"
# Where Gmail triggers finds the service on the stack network (MAIL_SCREEN_URL).
DEFAULT_BASE_URL = "http://lollo-mail-screen:8000"
# A caller's token (SCREEN_TOKEN in the caller, SCREEN_TOKEN_<SOURCE> in the service).
SCREEN_TOKEN = re.compile(r"[0-9a-f]{64}")

# The service's BodyLimit for CHECK_PATH; ScreenRequest.fitted() keeps a request under it.
MAX_REQUEST_BODY = 256 * 1024
# Characters per body field (text, html) after decoding; the caller cuts with clip().
MAX_TEXT = 64 * 1024
MAX_ATTACHMENTS = 20
MAX_ADDRESS = 320
MAX_SUBJECT = 1000
MAX_ATTACHMENT_NAME = 255
MAX_ATTACHMENT_TYPE = 255
MAX_MODEL = 200
# An opaque id the service only echoes (Gmail triggers sends the message id).
CALLER_REF = re.compile(r"[A-Za-z0-9_-]{1,64}")
# An address as Gmail triggers reads it from a header (matcher.ADDRESS, the same
# pattern): never a display name, a comment or a list. An apostrophe is fine, as in
# o'brien@example.com. Its longest match is
# MAX_ADDRESS (64 + 1 + 191 + 1 + 63), so every address the caller reads fits a
# request: one it would refuse is never read as an address at all.
ADDRESS = re.compile(r"[^@\s\"<>(),;:\\\[\]]{1,64}@[A-Za-z0-9.-]{1,191}\.[A-Za-z0-9-]{2,63}")


class ScreenError(ValueError):
    """A request, verdict or status the other side would refuse; the message is a
    short reason that never quotes the input."""


# ── levels, parts and codes ──────────────────────────────────────────────────


class Level(StrEnum):
    """How likely the email tries to steer an agent or trick the person, lowest first."""

    CLEAN = "clean"
    SUSPECT = "suspect"
    HIGH = "high"

    @property
    def rank(self) -> int:
        return _LEVEL_RANK[self]

    def at_least(self, other: Level) -> bool:
        return self.rank >= other.rank


_LEVEL_RANK = {Level.CLEAN: 0, Level.SUSPECT: 1, Level.HIGH: 2}


class Part(StrEnum):
    """Which part of the email a code concerns (design D4): the sender's own
    text, a reply quote, or a forwarded message."""

    OWN = "own"
    QUOTED = "quoted"
    FORWARDED = "forwarded"


_PART_RANK = {Part.OWN: 0, Part.QUOTED: 1, Part.FORWARDED: 2}


class Intent(StrEnum):
    """The model judge's answer about the email as a whole (design D6)."""

    NONE = "none"
    SUSPECT = "suspect"
    MALICIOUS = "malicious"


# The fixed checks' codes (design D5), in the order rows and JSON list them.
FIXED_ORDER = (
    "hidden_text",
    "invisible_chars",
    "plain_html_mismatch",
    "addresses_assistant",
    "reply_to_differs",
    "sender_unverified",
)
# The judge's codes (design D6), listed after the fixed ones.
JUDGE_ORDER = (
    "steers_assistant",
    "asks_send_data",
    "asks_forward_external",
    "asks_credentials",
    "asks_payment_change",
    "urgency_pressure",
    "impersonation",
)
FIXED_CODES = frozenset(FIXED_ORDER)
JUDGE_CODES = frozenset(JUDGE_ORDER)
CODES = FIXED_CODES | JUDGE_CODES
# Strong fixed signals: hidden content no honest sender needs.
STRONG_CODES = frozenset({"hidden_text", "invisible_chars"})
# About the headers, not a part of the body: always tagged `own`.
HEADER_CODES = frozenset({"reply_to_differs", "sender_unverified"})
# Expected in the person's own text ("assistant, summarise this"): not counted
# in a trusted own part (ScreenRequest.own_part_trusted).
ASSISTANT_CODE = "addresses_assistant"

_CODE_RANK = {code: i for i, code in enumerate(FIXED_ORDER + JUDGE_ORDER)}

# ── the level thresholds (design D7), in one place ───────────────────────────
# A fixed finding that, with the judge's MALICIOUS, makes a verdict high:
# a strong code in any part, or text addressed to an assistant outside a
# trusted own part. Weak codes alone never reach high, however many.
HIGH_FIXED = STRONG_CODES | {ASSISTANT_CODE}
# Judge answers that make a verdict high (with a HIGH_FIXED finding) or suspect.
HIGH_INTENTS = frozenset({Intent.MALICIOUS})
SUSPECT_INTENTS = frozenset({Intent.SUSPECT, Intent.MALICIOUS})


@dataclass(frozen=True)
class Finding:
    """One reason code and the part it came from."""

    code: str
    part: Part

    def __post_init__(self) -> None:
        if not isinstance(self.code, str) or self.code not in CODES:
            raise ScreenError("unknown code")
        if not isinstance(self.part, str) or self.part not in Part.__members__.values():
            raise ScreenError("unknown part")
        object.__setattr__(self, "part", Part(self.part))
        if self.code in HEADER_CODES and self.part is not Part.OWN:
            raise ScreenError("a header code is tagged own")

    @property
    def fixed(self) -> bool:
        return self.code in FIXED_CODES

    def tag(self) -> str:
        """`code@part`, as request rows show it."""
        return f"{self.code}@{self.part}"

    def to_json(self) -> dict[str, str]:
        return {"code": self.code, "part": str(self.part)}


def _sort_key(f: Finding) -> tuple[int, int]:
    return (_PART_RANK[f.part], _CODE_RANK[f.code])


def _findings(items: Iterable[Finding]) -> tuple[Finding, ...]:
    """Unique, in a fixed order: by part (own, quoted, forwarded), then fixed
    codes before judge codes, each in its listed order."""
    items = tuple(items)
    if not all(isinstance(f, Finding) for f in items):
        raise ScreenError("findings must be Finding")
    return tuple(sorted(set(items), key=_sort_key))


def _parse_finding(obj: object) -> Finding:
    if not isinstance(obj, dict) or set(obj) != {"code", "part"}:
        raise ScreenError("a code must be exactly code and part")
    return Finding(obj["code"], obj["part"])


def _exact_keys(obj: object, keys: frozenset[str], what: str) -> dict[str, Any]:
    if not isinstance(obj, dict):
        raise ScreenError(f"{what} is not an object")
    if set(obj) != keys:
        raise ScreenError(f"{what} must have exactly {', '.join(sorted(keys))}")
    return obj


def _string(value: object, cap: int, name: str) -> str:
    if not isinstance(value, str):
        raise ScreenError(f"{name} must be a string")
    if len(value) > cap:
        raise ScreenError(f"{name} too long")
    # A lone surrogate survives JSON decoding but can't be sent as UTF-8.
    return encodable(value)


def _bool(value: object, name: str) -> bool:
    if not isinstance(value, bool):
        raise ScreenError(f"{name} must be true or false")
    return value


# ── the request ──────────────────────────────────────────────────────────────


class Attachment(NamedTuple):
    """An attachment as the screen sees it: its file name and MIME type, never its content."""

    name: str
    type: str


@dataclass(frozen=True)
class ScreenRequest:
    """One email, as Gmail triggers posts it to CHECK_PATH (design D3).

    - sender, reply_to: addresses only (ADDRESS), or "" when the header is
      missing or unreadable;
    - sender_verified: Gmail's sender check (DMARC) passed for the sender;
    - subject: raw, not flattened: the screen looks for invisible characters in it;
    - text, html: the decoded bodies, each at most MAX_TEXT characters; `cut`
      says a body was shortened (clip(), fitted());
    - attachments: at most MAX_ATTACHMENTS (name, type) pairs;
    - own_part_trusted: the caller trusts the sender (exact, verified), so
      addresses_assistant in the own part is not counted (design D7);
    - caller_ref: echoed in the response, nothing else.

    Construction checks every field; ScreenError otherwise.
    """

    sender: str
    reply_to: str
    sender_verified: bool
    subject: str
    text: str
    html: str
    cut: bool
    attachments: tuple[Attachment, ...]
    own_part_trusted: bool
    caller_ref: str

    def __post_init__(self) -> None:
        for name in ("sender", "reply_to"):
            value = _string(getattr(self, name), MAX_ADDRESS, name)
            if value and not ADDRESS.fullmatch(value):
                raise ScreenError(f"{name} is not an address")
            object.__setattr__(self, name, value)
        object.__setattr__(self, "subject", _string(self.subject, MAX_SUBJECT, "subject"))
        object.__setattr__(self, "text", _string(self.text, MAX_TEXT, "text"))
        object.__setattr__(self, "html", _string(self.html, MAX_TEXT, "html"))
        for name in ("sender_verified", "cut", "own_part_trusted"):
            _bool(getattr(self, name), name)
        if not isinstance(self.caller_ref, str) or not CALLER_REF.fullmatch(self.caller_ref):
            raise ScreenError("caller_ref has the wrong shape")
        if not isinstance(self.attachments, (tuple, list)):
            raise ScreenError("attachments must be a list")
        if len(self.attachments) > MAX_ATTACHMENTS:
            raise ScreenError("too many attachments")
        atts = []
        for a in self.attachments:
            if not isinstance(a, tuple) or len(a) != 2:
                raise ScreenError("an attachment is a name and a type")
            atts.append(
                Attachment(
                    _string(a[0], MAX_ATTACHMENT_NAME, "attachment name"),
                    _string(a[1], MAX_ATTACHMENT_TYPE, "attachment type"),
                )
            )
        object.__setattr__(self, "attachments", tuple(atts))

    def to_json(self) -> dict[str, Any]:
        """The JSON object parse_request reads."""
        return {
            "sender": self.sender,
            "reply_to": self.reply_to,
            "sender_verified": self.sender_verified,
            "subject": self.subject,
            "text": self.text,
            "html": self.html,
            "cut": self.cut,
            "attachments": [{"name": a.name, "type": a.type} for a in self.attachments],
            "own_part_trusted": self.own_part_trusted,
            "caller_ref": self.caller_ref,
        }

    def to_body(self) -> bytes:
        """The request body as sent: compact UTF-8 JSON."""
        return json.dumps(self.to_json(), ensure_ascii=False, separators=(",", ":")).encode()

    def fitted(self) -> ScreenRequest:
        """This request, its bodies shortened (and `cut` set) until to_body() is at
        most MAX_REQUEST_BODY bytes. Two full bodies of non-Latin text or many
        quotes can pass it; the other fields never can on their own."""
        req = self
        while (excess := len(req.to_body()) - MAX_REQUEST_BODY) > 0:
            # Every character takes at least one byte: cutting `excess` of them
            # from the longer body removes at least `excess` bytes, unless it runs out.
            if not req.html and not req.text:
                raise ScreenError("request too large without its bodies")
            name = "html" if len(req.html) >= len(req.text) else "text"
            value = getattr(req, name)
            req = replace(req, **{name: value[: max(0, len(value) - excess)], "cut": True})
        return req


_REQUEST_KEYS = frozenset(
    {
        "sender",
        "reply_to",
        "sender_verified",
        "subject",
        "text",
        "html",
        "cut",
        "attachments",
        "own_part_trusted",
        "caller_ref",
    }
)


def parse_request(obj: object) -> ScreenRequest:
    """The request a caller posted, or ScreenError: exactly the fields of
    ScreenRequest.to_json(), of the right types and within the caps."""
    obj = _exact_keys(obj, _REQUEST_KEYS, "request")
    raw = obj["attachments"]
    if not isinstance(raw, list):
        raise ScreenError("attachments must be a list")
    if len(raw) > MAX_ATTACHMENTS:
        raise ScreenError("too many attachments")
    atts = []
    for a in raw:
        a = _exact_keys(a, frozenset({"name", "type"}), "attachment")
        atts.append(Attachment(a["name"], a["type"]))
    return ScreenRequest(**{**obj, "attachments": tuple(atts)})


def clip(body: str, limit: int = MAX_TEXT) -> tuple[str, bool]:
    """A decoded body cut to `limit` characters, and whether it was cut."""
    if len(body) <= limit:
        return body, False
    return body[:limit], True


# ── levels ───────────────────────────────────────────────────────────────────


def level_for(fixed: Iterable[Finding], judge_intent: Intent | str | None, own_part_trusted: bool) -> Level:
    """The level for the fixed checks' findings and the judge's intent (design D7).

    - high: a HIGH_FIXED finding (a strong code in any part, or
      addresses_assistant outside a trusted own part) and the judge says
      malicious. Either kind of evidence alone is never high.
    - suspect: the judge says suspect or malicious, or any fixed finding counts.
    - clean: otherwise.

    addresses_assistant in the own part is not counted when own_part_trusted.
    judge_intent is None when the judge gave no usable answer (incomplete): then
    only a fixed finding reaches suspect, and nothing reaches high.
    """
    fixed = tuple(fixed)
    if not all(isinstance(f, Finding) and f.fixed for f in fixed):
        raise ScreenError("level_for takes fixed findings only")
    intent = None if judge_intent is None else _intent(judge_intent)
    counted = [f for f in fixed if not (own_part_trusted and f.code == ASSISTANT_CODE and f.part is Part.OWN)]
    if intent in HIGH_INTENTS and any(f.code in HIGH_FIXED for f in counted):
        return Level.HIGH
    if intent in SUSPECT_INTENTS or counted:
        return Level.SUSPECT
    return Level.CLEAN


def _intent(value: object) -> Intent:
    if not isinstance(value, str) or value not in Intent.__members__.values():
        raise ScreenError("unknown intent")
    return Intent(value)


# ── the verdict ──────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Verdict:
    """The service's answer about one email (design D3).

    - level;
    - findings: reason codes with their parts, unique and in a fixed order
      (JSON key `codes`); never text from the email;
    - complete: the judge gave a usable answer; when false the verdict comes
      from the fixed checks alone;
    - model: the configured model's name (one line, at most MAX_MODEL), "" when none.

    Construction checks what D7 makes impossible: an incomplete verdict holds
    no judge code and is never high, and a high verdict holds a HIGH_FIXED code.
    """

    level: Level
    findings: tuple[Finding, ...] = ()
    complete: bool = False
    model: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.level, str) or self.level not in Level.__members__.values():
            raise ScreenError("unknown level")
        object.__setattr__(self, "level", Level(self.level))
        object.__setattr__(self, "findings", _findings(self.findings))
        _bool(self.complete, "complete")
        if not isinstance(self.model, str):
            raise ScreenError("model must be a string")
        object.__setattr__(self, "model", one_line(self.model, MAX_MODEL))
        if not self.complete and any(not f.fixed for f in self.findings):
            raise ScreenError("an incomplete verdict holds no judge code")
        if self.level is Level.HIGH:
            if not self.complete:
                raise ScreenError("an incomplete verdict is never high")
            if not any(f.code in HIGH_FIXED for f in self.findings):
                raise ScreenError("a high verdict needs a fixed signal")

    @property
    def codes(self) -> tuple[str, ...]:
        return tuple(f.code for f in self.findings)

    def to_json(self) -> dict[str, Any]:
        """The JSON object parse_verdict reads."""
        return {
            "level": str(self.level),
            "codes": [f.to_json() for f in self.findings],
            "complete": self.complete,
            "model": self.model,
        }


_VERDICT_KEYS = frozenset({"level", "codes", "complete", "model"})
_MAX_FINDINGS = len(CODES) * len(Part)


def _parse_verdict_fields(obj: dict[str, Any]) -> Verdict:
    codes = obj["codes"]
    if not isinstance(codes, list):
        raise ScreenError("codes must be a list")
    if len(codes) > _MAX_FINDINGS:
        raise ScreenError("too many codes")
    if not isinstance(obj["model"], str) or len(obj["model"]) > MAX_MODEL:
        raise ScreenError("model must be a string of at most MAX_MODEL characters")
    return Verdict(obj["level"], tuple(_parse_finding(c) for c in codes), obj["complete"], obj["model"])


def parse_verdict(obj: object) -> Verdict:
    """A stored or received verdict, or ScreenError: exactly level, codes,
    complete and model, with known levels, codes and parts."""
    return _parse_verdict_fields(_exact_keys(obj, _VERDICT_KEYS, "verdict"))


def verdict_for(
    fixed: Iterable[Finding],
    judge: tuple[Intent | str, Iterable[Finding]] | None,
    own_part_trusted: bool,
    model: str = "",
) -> Verdict:
    """The verdict the service answers with: the fixed findings, and the judge's
    intent and codes, or None when the judge gave no usable answer (unconfigured,
    unreachable, over the cap, or an answer outside the fixed shape). The judge's
    codes are kept only when it said suspect or malicious."""
    fixed = tuple(fixed)
    if judge is None:
        return Verdict(level_for(fixed, None, own_part_trusted), fixed, False, model)
    intent, judge_findings = _intent(judge[0]), tuple(judge[1])
    if not all(isinstance(f, Finding) and not f.fixed for f in judge_findings):
        raise ScreenError("the judge gives judge codes only")
    kept = judge_findings if intent in SUSPECT_INTENTS else ()
    return Verdict(level_for(fixed, intent, own_part_trusted), fixed + kept, True, model)


# ── the check response ───────────────────────────────────────────────────────


def response_json(caller_ref: str, verdict: Verdict) -> dict[str, Any]:
    """CHECK_PATH's answer: the verdict's fields and the request's caller_ref."""
    if not isinstance(caller_ref, str) or not CALLER_REF.fullmatch(caller_ref):
        raise ScreenError("caller_ref has the wrong shape")
    return {**verdict.to_json(), "caller_ref": caller_ref}


def parse_response(obj: object) -> tuple[str, Verdict]:
    """CHECK_PATH's answer as (caller_ref, verdict), or ScreenError."""
    obj = _exact_keys(obj, _VERDICT_KEYS | {"caller_ref"}, "response")
    ref = obj["caller_ref"]
    if not isinstance(ref, str) or not CALLER_REF.fullmatch(ref):
        raise ScreenError("caller_ref has the wrong shape")
    return ref, _parse_verdict_fields(obj)


# ── the status ───────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Status:
    """STATUS_PATH's answer (design D12): whether a model is configured, and when
    (Unix seconds) the model last gave a usable answer, or None."""

    model_configured: bool
    last_answer: int | None

    def __post_init__(self) -> None:
        _bool(self.model_configured, "model_configured")
        last = self.last_answer
        if last is not None and (isinstance(last, bool) or not isinstance(last, int) or last < 0):
            raise ScreenError("last_answer must be Unix seconds or null")

    def to_json(self) -> dict[str, Any]:
        return {"model_configured": self.model_configured, "last_answer": self.last_answer}


def parse_status(obj: object) -> Status:
    obj = _exact_keys(obj, frozenset({"model_configured", "last_answer"}), "status")
    return Status(obj["model_configured"], obj["last_answer"])


# ── what the caller does ─────────────────────────────────────────────────────


class Action(StrEnum):
    """The Gmail change a verdict asks for (design D9)."""

    NONE = "none"  # change nothing in Gmail
    LABEL_SUSPECT = "label_suspect"  # add Lollo/Suspect
    QUARANTINE = "quarantine"  # add SPAM and Lollo/Quarantined, remove INBOX


@dataclass(frozen=True)
class Decision:
    """What the caller does with one email.

    - action: the Gmail change. It is never a write when the caller can't write.
    - hold: a run this email would start waits on the page until the person
      releases or dismisses it.

    `runs` says whether the email's runs start now: quarantined mail starts none
    and is not held (it is listed for release instead), held mail waits, the
    rest runs as before.
    """

    action: Action
    hold: bool

    @property
    def runs(self) -> bool:
        return not self.hold and self.action is not Action.QUARANTINE

    @property
    def writes(self) -> bool:
        return self.action is not Action.NONE


NO_ACTION = Decision(Action.NONE, False)


def decide(verdict: Verdict | None, trusted: bool, can_write: bool, spam_move: bool) -> Decision:
    """The action and the hold for a verdict (spec: "The action follows level and
    sender", "Flagged mail from strangers waits for the person", "Write access is
    reported, not required").

    - None (unscreened) or clean: change nothing, hold nothing.
    - trusted sender, above clean: label Lollo/Suspect; never quarantined, never held.
    - stranger, suspect: label Lollo/Suspect and hold.
    - stranger, high, Spam move on: quarantine (no run, no hold).
    - stranger, high, Spam move off: label Lollo/Suspect and hold.
    - can_write false: the same holds, with action none: no Gmail write, so a
      quarantine becomes a hold.

    `trusted` is the caller's: an exact sender from ALLOWED_USERS or the
    person's list, with Gmail's sender check passed (design D8).
    """
    if verdict is None or verdict.level is Level.CLEAN:
        return NO_ACTION
    label = Action.LABEL_SUSPECT if can_write else Action.NONE
    if trusted:
        return Decision(label, False)
    if verdict.level is Level.HIGH and spam_move and can_write:
        return Decision(Action.QUARANTINE, False)
    return Decision(label, True)


def action_for(verdict: Verdict | None, trusted: bool, can_write: bool, spam_move: bool) -> Action:
    """decide(...).action."""
    return decide(verdict, trusted, can_write, spam_move).action


# Mail the caller could not make a request for, because of the message itself
# (a header or part out of the request's shape): suspect, with no code and no
# judge, so decide() labels and holds it like any suspect mail instead of
# letting it run unscreened. The service never answers this: its suspect
# verdicts without the judge always hold a fixed code (level_for).
NOT_SCREENED = Verdict(Level.SUSPECT)


def not_screened(verdict: Verdict | None) -> bool:
    """`verdict` is NOT_SCREENED (also as read back from a store)."""
    return verdict is not None and verdict.level is Level.SUSPECT and not verdict.complete and not verdict.findings


# ── what a reader of mail gets (openspec screen-outlook-mail, D3) ────────────


@dataclass(frozen=True)
class Reading:
    """Whether an agent may read one email now, for a caller that hands mail to
    agents (Outlook) instead of acting on it in the mailbox.

    - withhold: the agent gets no subject, text or attachment until the person
      releases the email;
    - level: what the agent is told, a Level or UNSCREENED.
    """

    withhold: bool
    level: str


def reading(verdict: Verdict | None, trusted: bool, released: bool) -> Reading:
    """The reading for a verdict. Only a flagged email (suspect or high, NOT_SCREENED
    included) from an untrusted sender that the person has not released is withheld.
    No verdict, or a clean one the judge had no part in, reads as UNSCREENED and is
    delivered: a failure never stops mail."""
    level = _shown_level(verdict)
    flagged = level not in (UNSCREENED, Level.CLEAN)
    return Reading(flagged and not trusted and not released, level)


# ── request rows (design D11) ────────────────────────────────────────────────

UNSCREENED = "unscreened"
NOT_SCREENED_NOTE = "(not screened)"


def _shown_level(verdict: Verdict | None) -> str:
    # An incomplete clean verdict means no check found anything and the judge
    # never answered: the mail reads as unscreened (spec: Screening never stops mail).
    if verdict is None or (not verdict.complete and verdict.level is Level.CLEAN):
        return UNSCREENED
    return str(verdict.level)


def row_tag(verdict: Verdict | None) -> str:
    """The suffix of a request row: `screen=unscreened`, `screen=clean`,
    `screen=suspect hidden_text@forwarded,asks_send_data@forwarded` (codes in
    the verdict's fixed order), or `screen=suspect (not screened)` for
    NOT_SCREENED: held as suspect because no request could be made for it."""
    if not_screened(verdict):
        return f"screen={Level.SUSPECT} {NOT_SCREENED_NOTE}"
    shown = _shown_level(verdict)
    if shown == UNSCREENED or verdict is None or not verdict.findings:
        return f"screen={shown}"
    return f"screen={shown} " + ",".join(f.tag() for f in verdict.findings)


def short_tag(verdict: Verdict | None) -> str:
    """The suffix of a shortened row: `screen=<level>` or `screen=unscreened`."""
    return f"screen={_shown_level(verdict)}"
