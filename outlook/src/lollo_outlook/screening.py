"""From an Outlook message, event or task (in the field names outlook_client.py
gives it) to the text an agent may have
(openspec: outlook/readable-text; design D1, D8).

Each item becomes the mail screen's request (lollo_common.mailscreen), and the text
for the agent is read from that request, after its bodies were cut to what a request
may hold, with lollo_common.mailtext: what a reader would see, within the limits of
the screen's judge. So an agent never gets hidden text, nor text the screen would not
be given. Outlook's own `bodyPreview` is never used: it can hold hidden text.

Everything here comes from strangers. Nothing raises on an odd value, and nothing
logs or stores text.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from lollo_common.mailscreen import (
    ADDRESS,
    MAX_ATTACHMENT_NAME,
    MAX_ATTACHMENT_TYPE,
    MAX_ATTACHMENTS,
    MAX_SUBJECT,
    Attachment,
    Part,
    ScreenError,
    ScreenRequest,
    clip,
)
from lollo_common.mailtext import analyse, shown_blocks
from lollo_common.text import encodable, one_line, visible

# A preview in a list, as long as Outlook's own.
PREVIEW_CHARS = 255
# An event's location follows its subject in the request's one subject field.
MAX_LOCATION = 300
LOCATION_MARK = "\nLocation: "

# An address ADDRESS refuses only because the name before the "@" is too long. Nothing in
# it could hide another address, so its domain is certain.
_PLAIN_NAME = re.compile(r"[^@\s\"<>(),;:\\\[\]]+@([^@]+)")

NO_TEXT = "The markup shows no text to a reader."
UNREADABLE = "The text could not be read."


# ── from Outlook to a request ────────────────────────────────────────────────


def address(recipient: Any) -> str:
    """The address of a recipient, lowercase, or "" when there is none or it
    is not shaped like an address."""
    value = _raw_address(recipient).lower()
    return value if ADDRESS.fullmatch(value) else ""


def _raw_address(recipient: Any) -> str:
    email = recipient.get("emailAddress") if isinstance(recipient, dict) else None
    return _text(email.get("address")).strip() if isinstance(email, dict) else ""


def location(event: dict[str, Any]) -> str:
    place = event.get("location")
    return one_line(place.get("displayName") if isinstance(place, dict) else None, MAX_LOCATION)


def attachment(item: dict[str, Any]) -> Attachment:
    """An attachment's name and type, as the screen gets them."""
    return Attachment(
        _text(item.get("name"))[:MAX_ATTACHMENT_NAME], _text(item.get("contentType"))[:MAX_ATTACHMENT_TYPE]
    )


def message_request(
    message: dict[str, Any],
    attachments: Iterable[dict[str, Any]] = (),
    verified: bool = False,
    trusted: bool = False,
) -> ScreenRequest | None:
    """The request for one message, or None when the message makes one impossible."""
    sender = address(message.get("from") or message.get("sender"))
    return _request(
        subject=_text(message.get("subject")),
        body=message.get("body"),
        sender=sender,
        reply_to=read_reply_to(message.get("replyTo"), sender)[0],
        # Sorted, so that the same message makes the same request each time.
        attachments=tuple(sorted(attachment(a) for a in attachments))[:MAX_ATTACHMENTS],
        verified=verified,
        trusted=trusted,
    )


def read_reply_to(recipients: Any, sender: str) -> tuple[str, tuple[str, ...]]:
    """The one reply-to address the screen is told of, and those it can't be told of
    because they can't be read, as Outlook gave them. Of several, it is the one sharing the
    fewest domain labels with the sender, from the right: if any is at another registrable
    domain, so is this one. gmail_triggers.screening.read_reply_to picks the same way."""
    found, unread = [], []
    for recipient in recipients if isinstance(recipients, list) else []:
        if read := _reply_address(recipient):
            found.append(read)
        elif (given := _given(recipient)) is not None:
            unread.append(given)
    ours = _labels(sender)

    def nearness(to: str) -> tuple[int, int]:
        theirs, shared = _labels(to), 0
        for a, b in zip(ours, theirs, strict=False):
            if a != b:
                break
            shared += 1
        # On a tie the longer domain: "b.co.uk" is another domain than "co.uk".
        return shared, -len(theirs)

    return min(found, key=nearness, default=""), tuple(unread)


def _labels(of: str) -> list[str]:
    """An address's domain labels, from the right. Empty ones are left out, as the
    screen does: "a..com" is no further from "b.a.com" than "a.com"."""
    return [label for label in reversed(of.rpartition("@")[2].split(".")) if label]


def _reply_address(recipient: Any) -> str:
    """Like address(), but one whose name is too long for a request keeps its domain,
    which is all the screen compares."""
    if (read := address(recipient)) or not (plain := _PLAIN_NAME.fullmatch(_raw_address(recipient))):
        return read
    stand_in = f"reply-to@{plain[1]}".lower()
    return stand_in if ADDRESS.fullmatch(stand_in) else ""


def _given(recipient: Any) -> str | None:
    """What Outlook gave for a recipient: its address, else its name. None when both are
    blank: nobody is named, so there is nothing to read."""
    email = recipient.get("emailAddress") if isinstance(recipient, dict) else None
    if not isinstance(email, dict):
        return ""
    return _raw_address(recipient) or _text(email.get("name")).strip() or None


def event_request(event: dict[str, Any]) -> ScreenRequest | None:
    """The request for an event: no sender, since nothing in Outlook's answer says
    whether the organizer is who it claims to be."""
    subject, place = _text(event.get("subject")), location(event)
    if place:
        subject = subject[: MAX_SUBJECT - len(LOCATION_MARK) - len(place)] + LOCATION_MARK + place
    return _request(subject=subject, body=event.get("body"))


def task_request(task: dict[str, Any]) -> ScreenRequest | None:
    return _request(subject=_text(task.get("title")), body=task.get("body"))


def page_request(title: str, text: str) -> ScreenRequest | None:
    """The request for one part of a SharePoint page, whose text was read already."""
    return _request(subject=title, body={"contentType": "text", "content": text})


def _request(
    subject: str,
    body: Any,
    sender: str = "",
    reply_to: str = "",
    attachments: tuple[Attachment, ...] = (),
    verified: bool = False,
    trusted: bool = False,
) -> ScreenRequest | None:
    content = _text(body.get("content")) if isinstance(body, dict) else ""
    is_html = isinstance(body, dict) and _text(body.get("contentType")).lower() == "html"
    content, cut = clip(content)
    try:
        return ScreenRequest(
            sender=sender,
            reply_to=reply_to,
            sender_verified=verified,
            subject=subject[:MAX_SUBJECT],
            text="" if is_html else content,
            html=content if is_html else "",
            cut=cut,
            attachments=attachments,
            own_part_trusted=trusted,
            caller_ref="item",
        ).fitted()
    except ScreenError:
        return None


def _text(value: Any) -> str:
    return encodable(value) if isinstance(value, str) else ""


# ── from a request to what an agent reads ────────────────────────────────────


@dataclass(frozen=True)
class Readable:
    """The text of one item as a reader sees it, per part.

    - subject, location: one line each; a location only for an event;
    - shortened: there was more, left out of the middle or past the end;
    - note: why there is no text although the item has a body, or "".
    """

    subject: str = ""
    location: str = ""
    own: str = ""
    quoted: str = ""
    forwarded: str = ""
    shortened: bool = False
    note: str = ""

    def preview(self) -> str:
        text = self.own or self.forwarded or self.quoted
        return one_line(text, PREVIEW_CHARS)

    def fields(self) -> dict[str, Any]:
        """The fields a tool returns: `body` always, the others when they say something."""
        out: dict[str, Any] = {"body": self.own}
        if self.quoted:
            out["quoted"] = self.quoted
        if self.forwarded:
            out["forwarded"] = self.forwarded
        if self.shortened:
            out["shortened"] = True
        if self.note:
            out["bodyNote"] = self.note
        return out


def readable(request: ScreenRequest | None, place: str = "") -> Readable:
    """What a reader sees of the request: its subject (and `place`, the location()
    an event's request was made with), and mailtext's shown blocks, as its contract
    for a caller says. It can take tens of milliseconds for a long body."""
    if request is None:
        return Readable(note=UNREADABLE)
    subject = request.subject.removesuffix(LOCATION_MARK + place) if place else request.subject
    blocks = shown_blocks(request.subject, analyse(request.subject, request.text, request.html))
    parts = {block.part: visible(block.text).strip() for block in blocks}
    return Readable(
        subject=one_line(subject, MAX_SUBJECT),
        location=place,
        own=parts.get(Part.OWN, ""),
        quoted=parts.get(Part.QUOTED, ""),
        forwarded=parts.get(Part.FORWARDED, ""),
        shortened=request.cut or any(block.cut for block in blocks),
        note=NO_TEXT if request.html.strip() and not any(parts.values()) else "",
    )
