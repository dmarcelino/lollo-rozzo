"""From the text an agent gives to the HTML of a Teams message (openspec teams-self-messages,
D3 to D5). Pure, and logs nothing.

The text is read as Markdown by markdown-it-py, and the tags are written here, from the
parser's tokens: the library's own HTML is never used, and a token this module doesn't know
becomes escaped text. What can come out:

| Markdown                    | Tags                                                        |
|-----------------------------|-------------------------------------------------------------|
| paragraph, line break       | p, br                                                       |
| bold, italic, strikethrough | strong, em, s                                               |
| lists, quote                | ul, ol, li, blockquote                                      |
| code                        | code, pre                                                   |
| an http or https address    | a, whose href is always exactly the text between its tags   |
| anything else               | escaped, as typed                                           |

href is the only attribute there is, so nothing can be hidden, loaded or made to notify
someone, and no link opens an address it doesn't show. A text is refused, never shortened.
"""

from __future__ import annotations

import html
import re
from collections.abc import Sequence
from typing import Any
from urllib.parse import urlsplit

from lollo_common.text import encodable, one_line, visible
from markdown_it import MarkdownIt
from markdown_it.common.normalize_url import normalizeLink
from markdown_it.rules_inline import StateInline
from markdown_it.token import Token

MAX_NAME = 80
MAX_TEXT = 8_000
MAX_HTML = 24 * 1024
# Levels of lists, their items and quotes inside one another. The parser leaves out what is deeper without a word.
MAX_NESTING = 20

RULES = (
    "code", "fence", "blockquote", "hr", "list",
    "newline", "escape", "backticks", "strikethrough", "emphasis", "link", "image", "autolink",
)  # fmt: skip


class BadText(Exception):
    """A name or a text that can't be sent; the message says why."""


# ── what a reader can't see ──────────────────────────────────────────────────

_LINE_ENDS = re.compile(r"\r\n?|[\x0b\x0c\x85\u2028\u2029]")
_CONTROLS = re.compile(r"[\x00-\x08\x0e-\x1f\x7f-\x9f]")
# Characters that show nothing, besides those `visible` takes out: soft hyphens, zero-width
# spaces, direction marks, fillers and most variation selectors. As escapes only: raw ones
# can't be seen in a review.
_UNSEEN = re.compile(
    "[\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180f\u200b\u200e\u200f\u2060-\u206f\u3164\ufe00-\ufe0d\ufeff\uffa0"
    "\ufff0-\ufffb\U0001bca0-\U0001bca3\U0001d173-\U0001d17a\U000e0080-\U000e0fff]"
)
# A joiner stays only where it changes what is seen, one at a time: between two characters
# from Arabic on, as Persian, Indic scripts and joined emoji need it. So does the mark that
# makes a sign an emoji.
_JOINERS = re.compile(
    "(?<![\u0600-\u200b\u200e-\U0010ffff])[\u200c\u200d]|[\u200c\u200d](?![\u0600-\u200b\u200e-\ufdff\ufe10-\U0010ffff])"
    "|(?<![0-9#*\u00a9\u00ae\u203c-\ufe0d\ufe10-\U0010ffff])[\ufe0e\ufe0f]"
)


def seen(text: str) -> str:
    """The text without the characters a reader can't see."""
    text = _CONTROLS.sub("", _LINE_ENDS.sub("\n", encodable(text)))
    return _JOINERS.sub("", _UNSEEN.sub("", visible(text)))


def _escape(text: str) -> str:
    # Taken out again: the parser turns "&#8203;" in a link's address into the character.
    return html.escape(seen(text))


# ── addresses ────────────────────────────────────────────────────────────────

_SCHEME = re.compile(r"(?<![0-9A-Za-z])https?\Z", re.IGNORECASE)
# Up to a space, a character no address holds, a quotation mark, dash, ellipsis or other mark of
# running text beyond ASCII, or the end of a style.
_REST = re.compile(
    r"://(?:(?!\*\*|~~)[^\s<>\"\\^`|\u00ab\u00bb\u2010-\u2027\u2030-\u205e\u3001-\u3003\u3008-\u3011\uff01\uff08\uff09\uff0c\uff1a\uff1b\uff1f])+"
)
_BRACKETS = re.compile(r"[\[\]{}]")
_ADDRESS = re.compile(r"https?://[!#-;=?-~]+", re.IGNORECASE)


def _address(text: str) -> str:
    """An http or https address in the one form that is both shown and opened: as typed, or in
    ASCII when it is not, so that a letter that only looks like another shows. "" for anything
    else."""
    try:
        address = seen(text)
        if not _ADDRESS.fullmatch(address):
            address = normalizeLink(address)
        parts = urlsplit(address)
        named = bool(parts.hostname) and parts.username != "" and (parts.port is None or parts.port > 0)
    except ValueError:
        return ""
    return address if named and _ADDRESS.fullmatch(address) else ""


def _closed(found: str) -> str:
    """Up to the first square or curly bracket without its other half: that one is the text's."""
    opened: list[tuple[str, int]] = []
    for bracket in _BRACKETS.finditer(found):
        if bracket[0] in "[{":
            opened.append((bracket[0], bracket.start()))
        elif opened and opened[-1][0] + bracket[0] in ("[]", "{}"):
            opened.pop()
        else:
            return found[: opened[0][1] if opened else bracket.start()]
    return found[: opened[0][1]] if opened else found


def _in_text(state: StateInline, silent: bool) -> bool:
    """The parser's rule for an address in the text, so that an underscore in one is no style."""
    if state.src[state.pos : state.pos + 3] != "://":
        return False
    scheme = _SCHEME.search(state.src, max(0, state.pos - 6), state.pos)
    rest = _REST.match(state.src, state.pos)
    if scheme is None or rest is None:
        return False
    found = _closed(rest[0])
    while found[-1] in ".,;:!?'*_~" or (found[-1] == ")" and found.count(")") > found.count("(")):
        found = found[:-1]
    if len(found) <= 3 or not _address(scheme[0] + found):
        return False
    if not silent:
        if not state.pending.endswith(scheme[0]):
            return False
        state.pending = state.pending[: -len(scheme[0])]
        state.push("address", "", 0).content = scheme[0] + found
    state.pos += len(found)
    return True


def _parser() -> MarkdownIt:
    parser = MarkdownIt("zero", {"maxNesting": MAX_NESTING}).enable(RULES)
    parser.inline.ruler.before("newline", "address", _in_text)
    # Every address reaches `_link` as it was given, which decides.
    parser.validateLink = lambda url: True  # type: ignore[method-assign]
    parser.normalizeLink = parser.normalizeLinkText = lambda url: url  # type: ignore[method-assign]
    return parser


_PARSER = _parser()

# ── from tokens to tags ──────────────────────────────────────────────────────

_STYLES = {
    "strong_open": "<strong>", "strong_close": "</strong>", "em_open": "<em>", "em_close": "</em>",
    "s_open": "<s>", "s_close": "</s>", "softbreak": "<br>", "hardbreak": "<br>",
}  # fmt: skip
_BLOCKS = {
    "blockquote_open": "<blockquote>", "blockquote_close": "</blockquote>", "bullet_list_open": "<ul>", "bullet_list_close": "</ul>",
}  # fmt: skip
_LANGUAGE = re.compile(r"[\w+#.-]{0,30}")
_TAG = re.compile(r"<[^<>]*>")


def _anchor(address: str, clickable: bool) -> str:
    shown = _escape(address)
    return f'<a href="{shown}">{shown}</a>' if clickable else shown


def _link(words: str, plain: str, given: str, title: Any, clickable: bool) -> str:
    """The words, then the whole address in parentheses; once when both are the same."""
    if not given:
        return f"[{words}]()"
    address = _address(given)
    if address and _address(plain) == address and not title:
        return _anchor(address, clickable)
    where = _anchor(address, clickable) if address else _escape(given)
    said = f" &quot;{_escape(' '.join(str(title).split()))}&quot;" if title else ""
    return f"{words} ({where}{said})" if words else f"{where}{said}"


def _end_of_link(tokens: Sequence[Token], at: int) -> int:
    """Where the link opened just before `at` closes: an address in <> can be among its words."""
    depth = 1
    for end in range(at, len(tokens)):
        depth += (tokens[end].type == "link_open") - (tokens[end].type == "link_close")
        if not depth:
            return end
    return len(tokens)


def _inline(tokens: Sequence[Token], clickable: bool = True) -> str:
    out, at = [], 0
    while at < len(tokens):
        token = tokens[at]
        at += 1
        if token.type in _STYLES:
            out.append(_STYLES[token.type])
        elif token.type == "code_inline":
            out.append(f"<code>{_escape(token.content)}</code>")
        elif token.type == "address":
            out.append(_anchor(_address(token.content), clickable))
        elif token.type == "image":
            out.append(_link(_escape(token.content), token.content, str(token.attrGet("src") or ""), token.attrGet("title"), clickable))
        elif token.type == "link_open":
            end = _end_of_link(tokens, at)
            words, at = tokens[at:end], end + 1
            given, plain = str(token.attrGet("href") or ""), "".join(word.content for word in words)
            if token.markup == "autolink" and not _address(given):
                out.append(_escape(f"<{plain}>"))
            else:
                # An address among the words is not one to click: only the real one is.
                out.append(_link(_inline(words, False), plain, given, token.attrGet("title"), clickable))
        else:
            out.append(_escape(token.content or token.markup))
    return "".join(out)


def _code(token: Token) -> str:
    # More than a language after the fence is text someone wrote, and is not left out.
    above = "" if _LANGUAGE.fullmatch(token.info.strip()) else f"{token.info.strip()}\n"
    return f"<pre><code>{_escape(above + token.content.rstrip(chr(10)))}</code></pre>"


def _body(text: str) -> str:
    tokens = _PARSER.parse(text)
    if any(token.nesting == 1 and token.type != "paragraph_open" and token.level >= MAX_NESTING - 1 for token in tokens):
        raise BadText("nothing was sent: the text has too many lists and quotes inside one another")
    out: list[str] = []
    # Open numbered lists: whether each is written as typed, since only one that starts at 1 can
    # be a list here. `number` is that of an item whose text is still to come.
    typed: list[bool] = []
    lists: list[bool] = []
    number = ""
    for at, token in enumerate(tokens):
        kind = token.type
        if kind in ("paragraph_open", "paragraph_close"):
            continue
        if kind == "inline":
            words = _inline(token.children or [])
            loose = not tokens[at - 1].hidden or (lists and lists[-1])
            out.append(f"<p>{number}{words}</p>" if loose else words)
            number = ""
            continue
        if number:  # the item starts with something else than text, or is empty
            out.append(f"<p>{number.rstrip()}</p>")
            number = ""
        if kind in ("bullet_list_open", "ordered_list_open"):
            lists.append(kind == "ordered_list_open" and token.attrGet("start") is not None)
        if kind == "ordered_list_open":
            typed.append(lists[-1])
            out.append("" if typed[-1] else "<ol>")
        elif kind == "ordered_list_close":
            out.append("" if typed.pop() else "</ol>")
        elif kind == "list_item_open":
            number = _escape(f"{token.info}{token.markup} ") if lists[-1] else ""
            out.append("" if lists[-1] else "<li>")
        elif kind == "list_item_close":
            out.append("" if lists[-1] else "</li>")
        elif kind in _BLOCKS:
            out.append(_BLOCKS[kind])
        elif kind in ("fence", "code_block"):
            out.append(_code(token))
        else:  # a line of dashes or stars, and whatever a later version of the parser may add
            out.append(f"<p>{_escape(token.content or token.markup)}</p>")
        if kind in ("bullet_list_close", "ordered_list_close"):
            lists.pop()
    return "".join(out)


def message(agent: Any, text: Any) -> str:
    """The whole message, its first line saying which agent it is from."""
    name = one_line(seen(agent), MAX_NAME) if isinstance(agent, str) else ""
    if not name:
        raise BadText("nothing was sent: give your own name as agent, as the user knows you")
    shown = seen(text) if isinstance(text, str) else ""
    if len(shown) > MAX_TEXT:
        raise BadText(f"nothing was sent: the text has {len(shown):,} characters, and at most {MAX_TEXT:,} fit. Shorten it or send it in parts")
    body = _body(shown)
    if not html.unescape(_TAG.sub("", body)).strip():
        raise BadText("nothing was sent: the text is empty")
    first = f"<p><em>from {_escape(name)}:</em>"
    whole = f"{first}<br>{body.removeprefix('<p>')}" if body.startswith("<p>") else f"{first}</p>{body}"
    if len(whole.encode()) > MAX_HTML:
        raise BadText(
            f"nothing was sent: with its styles and special characters the text takes more than the {MAX_HTML // 1024} KB that fit. "
            "Shorten it or send it in parts"
        )
    return whole
