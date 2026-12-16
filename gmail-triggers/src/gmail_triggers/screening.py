"""Mail screening: who counts as a trusted sender, the request one message becomes,
and the labels screening puts on mail. The poller's screening stage (poller.py) and
the screening page (app.py) use these; the mail screen's client is
lollo_common.screenclient, the shapes and the action policy lollo_common.mailscreen's.

Bodies pass through here in memory, on their way to the screen, and nowhere
else: nothing here stores or logs them. Logs hold message ids, levels, codes
and outcomes only.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable

from lollo_common.mailscreen import MAX_SUBJECT, Attachment, ScreenRequest

from .google import QUARANTINE_LABEL, SUSPECT_LABEL, FullMessage, Gmail, GoogleUnavailable, WriteFailed
from .matcher import Message, sender_address
from .store import Store

log = logging.getLogger("gmail_triggers.screening")


def is_trusted(message: Message, allowed_users: Iterable[str], listed: Iterable[str]) -> bool:
    """Design D8: the exact sender is one of the person's own addresses
    (ALLOWED_USERS) or on the page's list, and Gmail's sender check (DMARC)
    passed for it. A rule's sender list never makes a sender trusted."""
    if not message.sender or not message.verified:
        return False
    return message.sender in {a.lower() for a in allowed_users} | {a.lower() for a in listed}


def screen_request(full: FullMessage, message: Message, trusted: bool) -> ScreenRequest:
    """The request for one message (ScreenError if it can't be made). `message`
    is full.metadata() parsed: the sender as matching reads it."""
    reply_tos = [v for k, v in full.headers if k.lower() == "reply-to"]
    subjects = [v for k, v in full.headers if k.lower() == "subject"]
    return ScreenRequest(
        sender=message.sender,
        reply_to=sender_address(reply_tos[0]) if len(reply_tos) == 1 else "",
        sender_verified=message.verified,
        subject=subjects[0][:MAX_SUBJECT] if subjects else "",
        text=full.text,
        html=full.html,
        cut=full.cut,
        attachments=tuple(Attachment(name, kind) for name, kind in full.attachments),
        own_part_trusted=trusted,
        caller_ref=full.id,
    ).fitted()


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
