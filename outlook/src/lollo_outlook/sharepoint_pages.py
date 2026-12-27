"""From a SharePoint page's markup to the text an agent may have, in parts (openspec
sharepoint-read-only, D9).

The text is what a reader would see, found with the code mail uses
(lollo_common.mailtext), without its cut: a policy page's middle matters. It is split at
paragraph ends into parts no longer than the mail screen's judge reads, and each part is
judged as it is given to the agent.

Pure, and logs nothing. Reading 1 MB of markup takes a few tenths of a second: call it
off the event loop.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from lollo_common.mailtext import MAX_BLOCK_CHARS, PARTS, analyse
from lollo_common.text import encodable, visible

MAX_PARTS = 20
# What SharePoint keeps in a page to know its own pieces, never shown to a reader.
# Bounded, so that it reads forward only.
_COMPONENT = re.compile(r"<div\b[^<>]{0,500}\bdata-sp-componentid\b[^<>]{0,500}>[^<]{0,1000}</div\s{0,10}>", re.IGNORECASE)


@dataclass(frozen=True)
class PageText:
    """`parts` is never empty: a page that shows no text has one empty part. `version`
    changes with the text. `cut` says the page's end is missing."""

    version: str
    parts: tuple[str, ...]
    cut: bool


def page_text(markup: str, cut: bool = False) -> PageText:
    shown = analyse("", "", _COMPONENT.sub("", encodable(markup))).shown()
    text = _clean(visible("".join(shown[part] for part in PARTS)))
    parts = split(text)
    version = hashlib.sha256(text.encode()).hexdigest()[:12]
    return PageText(version, tuple(parts[:MAX_PARTS]) or ("",), cut or len(parts) > MAX_PARTS)


def _clean(text: str) -> str:
    """Runs of spaces and of blank lines made one, as the judge's prompt does it: so it
    reads what the agent gets."""
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    return re.sub(r"\n[ \n]*\n", "\n\n", text).strip()


def split(text: str, limit: int = MAX_BLOCK_CHARS) -> list[str]:
    """The text in parts of at most `limit` characters, cut at the end of a paragraph,
    else of a line, else between words, else anywhere. Only the white space at a cut is
    left out."""
    parts = []
    while len(text) > limit:
        # Not in the first half: a short part for a better place costs a call.
        ends = (text.rfind(mark, limit // 2, limit + 1) for mark in ("\n\n", "\n", " "))
        at = next((end for end in ends if end > 0), limit)
        parts.append(text[:at].rstrip())
        text = text[at:].lstrip()
    return [*parts, text] if text else parts
