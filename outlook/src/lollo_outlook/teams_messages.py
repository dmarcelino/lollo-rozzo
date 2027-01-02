"""From one of Graph's chat messages to what an agent may have of it (openspec
teams-read-only, D6). Pure, and logs nothing.

Text is given only when its writer is in the chat now, by the id of the sender and under
the name the list of members has, never one the message claims. Of everything else that
came with a message, only its kind is named: a forwarded message can come from a private
chat, and a card or an app's post from anywhere.

Reading one long message's markup takes some milliseconds: call `read` off the event loop.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urlsplit

from lollo_common.text import encodable, one_line, visible

from .sharepoint_pages import clean, visible_text

MAX_TEXT = 12_000
MAX_QUOTE = 2_000
MAX_MARKUP = 256 * 1024
MAX_FILE_NAME = 250
MAX_LINK = 2_000
MAX_FILES = 20

APP, FORWARD, QUOTE, CARD, PICTURE, OTHER = (
    "an app's post", "a forwarded message", "a quote", "a card", "a picture", "an attachment of another kind",
)  # fmt: skip
NOT_A_MEMBER = "a message of someone who is not in the chat now"
BLOCKED = "a message the organization's rules blocked"
UNREADABLE = "a message whose sender can't be told"

# An emoji is an element whose alt text a reader sees.
_EMOJI = re.compile(r"<emoji\b[^<>]{0,400}?\balt=\"([^\"<>&\w]{1,16})\"[^<>]{0,400}>", re.IGNORECASE)
_PICTURE = re.compile(r"<img\b", re.IGNORECASE)
# Skype's own form of a quote or a forward, inside the text.
_INLINE = re.compile(r"schema\.skype\.com/(reply|forward)", re.IGNORECASE)


@dataclass(frozen=True)
class Message:
    id: str
    time: str
    sender: str = ""
    text: str = ""
    quotes: tuple[dict[str, str], ...] = ()
    files: tuple[dict[str, str], ...] = ()
    left_out: tuple[str, ...] = ()
    cut: bool = False
    edited: bool = False
    deleted: bool = False
    # The member who wrote it, by lowercase id; "" when nothing of it is given.
    sender_id: str = field(default="", repr=False)

    @property
    def shown(self) -> str:
        """Every word an agent gets of this message, but its sender's name."""
        parts = [self.text, *(quote["text"] for quote in self.quotes), *(file["name"] for file in self.files)]
        return "\n".join(part for part in parts if part)

    def fields(self) -> dict[str, Any]:
        out: dict[str, Any] = {"id": self.id, "time": self.time}
        if self.sender:
            out["from"] = self.sender
        if self.text:
            out["text"] = self.text
        for name, value in (("quotes", self.quotes), ("files", self.files), ("leftOut", self.left_out)):
            if value:
                out[name] = list(value)
        for name, said in (("shortened", self.cut), ("edited", self.edited), ("deleted", self.deleted)):
            if said:
                out[name] = True
        return out


def read(raw: dict[str, Any], members: dict[str, str]) -> Message | None:
    """What an agent may have of a message, or None for a system event."""
    if raw.get("messageType") != "message":
        return None
    number, time = one_line(raw.get("id"), 40), one_line(raw.get("createdDateTime"), 40)
    source = _dict(raw.get("from"))
    if source.get("application"):
        return Message(number, time, left_out=(APP,))
    person = _person(source)
    if not person:
        return Message(number, time, left_out=(UNREADABLE,))
    if person not in members:
        return Message(number, time, left_out=(NOT_A_MEMBER,))
    sender = members[person]
    if raw.get("deletedDateTime"):
        return Message(number, time, sender, deleted=True, sender_id=person)
    if _blocked(raw.get("policyViolation")):
        return Message(number, time, sender, left_out=(BLOCKED,), sender_id=person)
    body = _dict(raw.get("body"))
    content = body.get("content") if isinstance(body.get("content"), str) else ""
    left_out: list[str] = []
    if str(body.get("contentType") or "").lower() == "text":
        text = clean(visible(encodable(content[:MAX_MARKUP])))
    else:
        text, inline = _text(content[:MAX_MARKUP])
        left_out += inline
        if _PICTURE.search(content):
            left_out.append(PICTURE)
    quotes, files = [], []
    cut = len(text) > MAX_TEXT or len(content) > MAX_MARKUP
    attachments = raw.get("attachments")
    for attachment in attachments if isinstance(attachments, list) else []:
        attachment = _dict(attachment)
        kind = str(attachment.get("contentType") or "").lower()
        if kind == "messagereference":
            quote = _quote(attachment.get("content"), members)
            if quote is None:
                left_out.append(QUOTE)
            else:
                quotes.append(quote[0])
                cut = cut or quote[1]
        elif kind == "reference":
            files.append(_file(attachment))
        else:
            left_out.append(_kind(kind))
    return Message(
        number,
        time,
        sender,
        text[:MAX_TEXT],
        tuple(quotes),
        tuple(files[:MAX_FILES]),
        tuple(dict.fromkeys(left_out)),
        cut=cut or len(files) > MAX_FILES,
        edited=bool(raw.get("lastEditedDateTime")),
        sender_id=person,
    )


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _person(source: dict[str, Any]) -> str:
    """The lowercase id of the person a message or a quote is from, or ""."""
    user = _dict(source.get("user")).get("id")
    return user.lower() if isinstance(user, str) else ""


def _blocked(violation: Any) -> bool:
    """Whether a rule of the organization keeps readers from the text. An action this
    doesn't know counts."""
    if violation is None:
        return False
    actions = {part.strip().lower() for part in str(_dict(violation).get("dlpAction") or "unknown").split(",")}
    return not actions <= {"none", "notifysender", "blockaccessexternal"}


def _kind(content_type: str) -> str:
    if content_type == "forwardedmessagereference":
        return FORWARD
    if content_type.startswith("image/"):
        return PICTURE
    return CARD if ".card." in content_type else OTHER


def _quote(content: Any, members: dict[str, str]) -> tuple[dict[str, str], bool] | None:
    """The quote, and whether it was shortened here."""
    try:
        said = _dict(json.loads(content)) if isinstance(content, str) else {}
    except ValueError:
        return None
    source = _dict(said.get("messageSender"))
    person = _person(source)
    if person not in members or source.get("application"):
        return None
    preview = said.get("messagePreview") if isinstance(said.get("messagePreview"), str) else ""
    text = _text(preview[:MAX_MARKUP])[0]
    return {"from": members[person], "text": text[:MAX_QUOTE]}, len(text) > MAX_QUOTE or len(preview) > MAX_MARKUP


def _file(attachment: dict[str, Any]) -> dict[str, str]:
    out = {"name": one_line(attachment.get("name"), MAX_FILE_NAME) or "(no name)"}
    link = attachment.get("contentUrl")
    if isinstance(link, str) and len(link) <= MAX_LINK and link == one_line(link, MAX_LINK):
        try:
            parts = urlsplit(link)
        except ValueError:
            return out
        if parts.scheme == "https" and parts.hostname:
            out["link"] = link
    return out


def _text(markup: str) -> tuple[str, list[str]]:
    """The text a reader sees, and what was left out of it."""
    left_out: list[str] = []
    if found := {kind.lower() for kind in _INLINE.findall(markup)}:
        markup = _without_inline(markup)
        left_out = [FORWARD if kind == "forward" else QUOTE for kind in sorted(found)]
    return visible_text(_EMOJI.sub(lambda m: m[1], markup)), left_out


class _Outside(HTMLParser):
    """The markup without Skype's quotes and forwards, which are blockquotes."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.kept: list[str] = []
        self.depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "blockquote" and (self.depth or any(_INLINE.search(value or "") for _, value in attrs)):
            self.depth += 1
        self._keep(self.get_starttag_text() or "")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        self._keep(f"</{tag}>")
        if tag == "blockquote" and self.depth:
            self.depth -= 1

    def handle_data(self, data: str) -> None:
        self._keep(data)

    def handle_entityref(self, name: str) -> None:
        self._keep(f"&{name};")

    def handle_charref(self, name: str) -> None:
        self._keep(f"&#{name};")

    def _keep(self, text: str) -> None:
        if not self.depth:
            self.kept.append(text)


def _without_inline(markup: str) -> str:
    parser = _Outside()
    parser.feed(markup)
    parser.close()
    rest = "".join(parser.kept)
    # Not in the form this knows: then none of the text is given.
    return "" if _INLINE.search(rest) else rest
