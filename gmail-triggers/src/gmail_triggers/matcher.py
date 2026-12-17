"""Which rules a batch of new messages sets off. Pure: no I/O, no clock.

Everything here reads untrusted email headers. Only the parsed sender address,
the subject line and Gmail's own verdict on the sender are used.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from email.utils import getaddresses, parseaddr

from lollo_common.text import CONTROL, encodable, one_line

from .config import MAX_SUBJECT

# Never "arriving mail": the account's own sent mail and drafts (an agent
# replying must not set off its own trigger again), and mail in Spam or Trash,
# whatever other labels it carries.
IGNORED_LABELS = frozenset({"SENT", "DRAFT", "SPAM", "TRASH"})
# Gmail's own Authentication-Results carry this authserv-id.
GOOGLE_AUTHSERV_ID = "mx.google.com"
# The same pattern as lollo_common.mailscreen.ADDRESS, whose longest match is its
# MAX_ADDRESS: a sender or Reply-To read here always fits a screen request.
ADDRESS = re.compile(r"[^@\s\"<>(),;:\\\[\]]{1,64}@[A-Za-z0-9.-]{1,191}\.[A-Za-z0-9-]{2,63}")
# Characters of a From, or of an email's Reply-To headers together, that are read;
# longer ones count as unreadable. Python's parser reads a long group
# ("g:a@b.example,...") in quadratic time: seconds for a few hundred KB, with
# every other check waiting.
MAX_ADDRESS_HEADER = 8 * 1024
# A reply-to ADDRESS refuses only because the name before the "@" is too long.
# Nothing in it could hide another address, so its domain is certain.
_PLAIN_NAME = re.compile(r"[^@\s\"<>(),;:\\\[\]]+@([^@]+)")
# The name such an address gets: the screen compares its domain only.
STAND_IN = "reply-to"


@dataclass(frozen=True)
class Message:
    id: str
    label_ids: frozenset[str]
    sender: str  # the parsed From address, lowercased; "" when unparseable
    subject: str  # one line, at most MAX_SUBJECT characters
    verified: bool  # Gmail's DMARC check passed for the sender's domain


@dataclass(frozen=True)
class RuleView:
    """What matching needs from a rule."""

    id: str
    label_ids: frozenset[str]
    senders: frozenset[str]
    verified_only: bool
    # Any sender may set it off: the person turned the switch on.
    anyone: bool = False


def _plain(header: str) -> str:
    return CONTROL.sub(" ", encodable(header))


def _address(parsed: str) -> str:
    addr = parsed.strip().lower()
    return addr if ADDRESS.fullmatch(addr) else ""


def sender_address(from_header: str) -> str:
    """The one address in a header, or "" when it holds none, several, or one
    ADDRESS doesn't read, or is longer than MAX_ADDRESS_HEADER."""
    if len(from_header) > MAX_ADDRESS_HEADER:
        return ""
    try:
        _, addr = parseaddr(_plain(from_header))
    except RecursionError:  # the parser calls itself for each nested group ("a:b:c:")
        return ""
    return _address(addr)


def _reply_address(parsed: str) -> str:
    """Like _address, but an address whose name is too long keeps its domain."""
    if (addr := _address(parsed)) or not (plain := _PLAIN_NAME.fullmatch(parsed.strip())):
        return addr
    return _address(f"{STAND_IN}@{plain[1]}")


def addresses(header: str) -> list[str]:
    """Every address in a Reply-To, with "" when part of it can't be read.
    Nothing for a blank header. The caller limits the length (MAX_ADDRESS_HEADER)."""
    plain = _plain(header).strip()
    if not plain:
        return []
    try:
        # One address first: the parser refuses some ordinary headers as a list
        # (a comma in a comment, say).
        parts = [parseaddr(plain)]
        if not parts[0][1]:
            parts = getaddresses([plain])
        seen = sum((name + addr).count("@") for name, addr in parts)
        if not any(addr for _, addr in parts):
            # Refused whole, often for a stray comma. The lenient parser reads
            # it, but can lose an address or take one for a name or a comment.
            parts = getaddresses([plain], strict=False)
            seen = sum(addr.count("@") for _, addr in parts)
    except RecursionError:
        return [""]
    found = [_reply_address(addr) for _, addr in parts if addr]
    # An "@" missing from what was read is an address the parser lost; an empty
    # part without one (",,") is harmless.
    return found if found and seen == plain.count("@") else [*found, ""]


def _header(headers: Sequence[tuple[str, str]], name: str) -> list[str]:
    return [v for k, v in headers if k.lower() == name.lower()]


def dmarc_verified(auth_results: Sequence[str], sender: str) -> bool:
    """True when Gmail's Authentication-Results says dmarc=pass for the sender's domain.

    Only the topmost header counts, and only when Gmail wrote it: anything
    below it came with the message and may be forged."""
    if not auth_results or "@" not in sender:
        return False
    first = auth_results[0]
    authserv, _, rest = first.partition(";")
    if authserv.strip().lower() != GOOGLE_AUTHSERV_ID:
        return False
    domain = sender.rsplit("@", 1)[1]
    for clause in rest.split(";"):
        clause = re.sub(r"\([^)]*\)", " ", clause).strip().lower()
        if not clause.startswith("dmarc="):
            continue
        tokens = clause.split()
        if tokens[0] != "dmarc=pass":
            return False
        froms = [t.removeprefix("header.from=") for t in tokens if t.startswith("header.from=")]
        return froms == [domain]
    return False


def parse_message(raw: dict) -> Message:
    """From google.Gmail.message()'s trimmed dict."""
    headers = raw.get("headers") or []
    froms = _header(headers, "From")
    sender = sender_address(froms[0]) if len(froms) == 1 else ""
    subjects = _header(headers, "Subject")
    return Message(
        id=raw["id"],
        label_ids=frozenset(raw.get("labelIds") or ()),
        sender=sender,
        subject=one_line(subjects[0], MAX_SUBJECT) if subjects else "",
        verified=bool(sender) and dmarc_verified(_header(headers, "Authentication-Results"), sender),
    )


def is_ignored(message: Message, own_address: str) -> bool:
    return bool(message.label_ids & IGNORED_LABELS) or (bool(own_address) and message.sender == own_address.lower())


def rule_matches(rule: RuleView, message: Message) -> bool:
    if not rule.label_ids & message.label_ids:
        return False
    # No senders and no "anyone" switch: the form never saves such a rule, and
    # one found anyway (an edited database) matches nothing.
    if not rule.senders and not rule.anyone:
        return False
    if rule.senders and message.sender not in rule.senders:
        return False
    return not rule.verified_only or message.verified


def match(messages: Iterable[Message], rules: Iterable[RuleView], own_address: str) -> dict[str, list[Message]]:
    """rule id -> its messages, in arrival order. Rules are expected to be the enabled ones."""
    rules = list(rules)
    out: dict[str, list[Message]] = {}
    for message in messages:
        if is_ignored(message, own_address):
            continue
        for rule in rules:
            if rule_matches(rule, message):
                out.setdefault(rule.id, []).append(message)
    return out
