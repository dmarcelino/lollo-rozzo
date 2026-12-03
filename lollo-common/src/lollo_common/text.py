"""Text from outside (email headers, the executor) made safe to store and show."""

from __future__ import annotations

import re
from typing import Any

CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]+")
# Lone surrogates survive JSON decoding ("\ud800") but can't be encoded as
# UTF-8: SQLite and json.dumps(ensure_ascii=False) would raise on them.
_SURROGATE = re.compile(r"[\ud800-\udfff]")

# Characters a reader can't see but a model reads, or that reorder what the
# reader sees: tag characters, bidirectional embeddings, overrides and
# isolates, private-use characters and noncharacters. The joiners (U+200C,
# U+200D) and direction marks (U+200E, U+200F, U+061C) that Persian, Indic,
# Hebrew and Arabic text need are not in the set. Written as escapes only:
# raw bidirectional characters in source are unreadable in review.
_NONCHARACTERS = "".join(
    f"{chr(plane * 0x10000 + 0xFFFE)}{chr(plane * 0x10000 + 0xFFFF)}" for plane in range(17)
)
INVISIBLE = re.compile(
    "["
    "\U000e0000-\U000e007f"  # tag characters
    "\u202a-\u202e"  # embeddings and overrides
    "\u2066-\u2069"  # isolates
    "\ue000-\uf8ff\U000f0000-\U0010ffff"  # private use (planes 15 and 16 whole)
    "\ufdd0-\ufdef" + re.escape(_NONCHARACTERS) + "]"
)
# The emoji tag sequences whose tags are kept: the three subdivision flags
# Unicode recommends (England, Scotland, Wales), each the black flag, five
# tag letters, then the cancel tag. Only these: a pattern for any run of tag
# letters would let a flag carry hidden text of any length.
_TAG_A = 0xE0061  # TAG LATIN SMALL LETTER A
_FLAGS = ("gbeng", "gbsct", "gbwls")
_FLAG = "|".join(
    "\U0001f3f4" + "".join(chr(_TAG_A + ord(c) - ord("a")) for c in code) + "\U000e007f" for code in _FLAGS
)
_DROP = re.compile(f"({_FLAG})|{INVISIBLE.pattern}")


def encodable(text: str) -> str:
    return _SURROGATE.sub("\ufffd", text)

def visible(text: str) -> str:
    """`text` without the characters in `INVISIBLE`, emoji flag sequences kept."""
    return _DROP.sub(lambda m: m.group(1) or "", text)


def one_line(text: Any, limit: int) -> str:
    """Control characters and newlines become spaces, invisible characters go;
    at most `limit` characters."""
    if not isinstance(text, str):
        return ""
    flat = " ".join(visible(CONTROL.sub(" ", encodable(text))).split())
    if len(flat) <= limit:
        return flat
    # A cut through a flag sequence would leave its tags without the cancel tag.
    return visible(flat[: limit - 3]).rstrip() + "..."
