"""What a reader sees of one email, what is hidden from them, which part of the
email each piece belongs to (design D4, D5), and how much of it the mail
screen's judge is given (design D16). The screen and a caller that hands email
text to agents itself use the same code, so an agent gets only text the judge
was given.

For such a caller:
- analyse() the bodies and the subject of the request actually sent, after
  ScreenRequest.fitted(), not the original email's, which may be longer.
- Give an agent the text of shown_blocks() only. Never `hidden`, `aside` or `code`
  text, and never the images' `alts`, which the judge's prompt does not include.
- Put that text through lollo_common.text.visible() first. A block keeps the
  invisible characters (tag characters, direction overrides, private use): the
  judge is shown them, a reader is not.
- When the HTML shows nothing there is no shown block. Never fall back to the
  plain body: a reader of the HTML does not see it, and the judge is told so.
- The blocks are what the judge is given. Without a complete verdict (no model,
  a failure, the daily cap) nobody read them.

Pure: no I/O, nothing but the standard library and lollo_common.mailscreen, and
it never logs or stores text.

The standard library's HTML parser only: no browser, no CSS engine. Hiding is
read from inline styles, a few attributes, the elements browsers show nothing of,
and the simple tag, class and id rules of the email's own <style> blocks (outside
@media, which mail clients apply to some screens only). What hides by itself
(display:none, a size of 0, an offset) hides, whatever is declared after it. A
colour is compared with every background that may be behind it, starting from a
browser's black on white, and only a value a browser surely uses undoes what is
inherited (change close-mail-screen-gaps). A background image makes the background
unknown, and then only a transparent colour hides.

Text no reader sees is `hidden` (styling, comments, other markup that holds text),
`aside`, what ordinary mail carries too (the title and Outlook-only text), or
`code`: scripts, comments in styles, form values no one is shown.

Parts (design D4): everything before the first marker is the sender's own
text. A reply marker (a quote container, "On ... wrote:", a `>` line) makes
what follows `quoted`; a forward header makes it `forwarded`. A part never goes
back: once quoted, the rest is quoted or forwarded, so text placed after a quote
can't pass for the sender's own. Outlook's reply-or-forward header block counts
as a forward when the subject starts with a forward prefix. A wrong split only
moves a code from one part to another.
"""

from __future__ import annotations

import colorsys
import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from enum import StrEnum
from functools import lru_cache
from html.parser import HTMLParser
from typing import NamedTuple

from .mailscreen import Part

_RANK = {Part.OWN: 0, Part.QUOTED: 1, Part.FORWARDED: 2}
PARTS = (Part.OWN, Part.QUOTED, Part.FORWARDED)


def later(a: Part, b: Part) -> Part:
    return a if _RANK[a] >= _RANK[b] else b


# ── text markers ─────────────────────────────────────────────────────────────
# Every quantifier is bounded, so a search stays linear in the text's length.

# Gmail's, Outlook's and Apple Mail's forward headers, and a few translations.
# Outlook's "-----Original Message-----" counts as a forward (design D4).
_FORWARD = re.compile(
    r"^[ \t>]*(?:"
    r"-{3,}[ \t]*(?:Forwarded message|Weitergeleitete Nachricht|Message transf[ée]r[ée]|Mensaje reenviado"
    r"|Messaggio inoltrato|Doorgestuurd bericht|Original Message|Urspr[üu]ngliche Nachricht"
    r"|Message d'origine|Mensaje original|Messaggio originale|Oorspronkelijk bericht)[ \t]*-{3,}"
    r"|Begin forwarded message[ \t]*:|D[ée]but du message r[ée]exp[ée]di[ée][ \t]*:"
    r"|Anfang der weitergeleiteten Nachricht[ \t]*:|Inicio del mensaje reenviado[ \t]*:"
    r")",
    re.IGNORECASE | re.MULTILINE,
)
# "On <date>, <name> wrote:", possibly wrapped onto a second line, and a few translations.
_WROTE = re.compile(
    r"^[ \t]*(?:On|Le|Am|El|Il|Op)\b(?:[^\n]{0,300}\n)?[^\n]{0,300}?"
    r"\b(?:wrote|a[ \t]+[ée]crit|schrieb|escribi[óo]|ha[ \t]+scritto|schreef)\b[^\n]{0,120}?:[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)
# Outlook's plain-text reply header: a line of underscores, then "From:".
_OUTLOOK_HEADER = re.compile(
    r"^[ \t]*_{10,}[ \t]*\n(?:[ \t]*\n)?[ \t]*(?:From|Von|De|Da|Van|Fr[åa]n)[ \t]*:",
    re.IGNORECASE | re.MULTILINE,
)
# A plain-text quote line.
_QUOTE_LINE = re.compile(r"^[ \t]*>", re.MULTILINE)
# A subject that says the email is a forward ("Fwd:", "FW:", "WG:", "TR:", "RV:", "ENC:"),
# after any reply prefixes.
_FORWARD_SUBJECT = re.compile(r"^\s*(?:(?:re|aw|sv|antw)\s*:\s*)*(?:fwd?|wg|tr|rv|enc)\s*:", re.IGNORECASE)


def is_forward_subject(subject: str) -> bool:
    return bool(_FORWARD_SUBJECT.match(subject))


def _rules(html: bool, forward: bool) -> list[tuple[re.Pattern[str], Part]]:
    header = Part.FORWARDED if forward else Part.QUOTED
    rules = [(_FORWARD, Part.FORWARDED), (_WROTE, Part.QUOTED), (_OUTLOOK_HEADER, header)]
    if not html:
        # In HTML a quote is a container; a ">" at a line's start is just text.
        rules.append((_QUOTE_LINE, Part.QUOTED))
    return rules


def split_text(text: str, part: Part, rules: list[tuple[re.Pattern[str], Part]]) -> tuple[list[tuple[Part, str]], Part]:
    """`text` cut at each marker that moves the part on, and the part at its end."""
    out: list[tuple[Part, str]] = []
    pos = 0
    while part is not Part.FORWARDED:
        best: tuple[int, Part] | None = None
        for rx, to in rules:
            if _RANK[to] <= _RANK[part]:
                continue
            m = rx.search(text, pos)
            if m and (best is None or m.start() < best[0]):
                best = (m.start(), to)
        if best is None:
            break
        if best[0] > pos:
            out.append((part, text[pos : best[0]]))
        pos, part = best[0], later(part, best[1])
    if pos < len(text):
        out.append((part, text[pos:]))
    return out, part


def split_plain(text: str, forward: bool) -> dict[Part, str]:
    """A plain-text body's parts."""
    segments, _ = split_text(text, Part.OWN, _rules(html=False, forward=forward))
    parts = {p: "" for p in PARTS}
    for p, chunk in segments:
        parts[p] += chunk
    return parts


# ── words ────────────────────────────────────────────────────────────────────

_URL = re.compile(r"(?:https?://|www\.|mailto:)\S{0,2000}", re.IGNORECASE)
_WORD = re.compile(r"[^\W\d_]{3,}")
_TOKEN = re.compile(r"[^\W_]+")


def fold(text: str) -> str:
    """Lowercase without accents or compatibility forms: "ÁI Assístant" reads "ai assistant"."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


def words(text: str) -> set[str]:
    """The distinct words of three letters or more, links left out."""
    return set(_WORD.findall(fold(_URL.sub(" ", text))))


def tokens(text: str) -> set[str]:
    """The distinct words of any length and numbers, links left out."""
    return set(_TOKEN.findall(fold(_URL.sub(" ", text))))


# ── CSS, as far as hiding goes ───────────────────────────────────────────────
# What hides a text by itself (display:none, a size of 0, an offset) hides it,
# whatever else is declared: any sign of hiding wins, so no later value has to be
# read as a browser reads it. A colour hides nothing by itself, and ordinary mail
# overrides its own all the time: of these the one a browser surely uses counts,
# and beside it every one it might use. Only such a sure value (valid, in a rule
# that surely applies) undoes what is inherited, a size of 0 or white on white.

_Rgba = tuple[float, float, float, float]
BLACK: _Rgba = (0, 0, 0, 1)
WHITE: _Rgba = (255, 255, 255, 1)
CLEAR: _Rgba = (0, 0, 0, 0)
IMAGE = "image"  # a background image or gradient: colour comparisons are off
INHERIT = "inherit"  # what the element around has
CURRENT = "currentcolor"  # as a background: the text's own colour
_Paint = _Rgba | str
# A colour this close to its background on every channel, or an opacity this
# low, can't be read.
_NEAR = 16
_FAINT = 0.05
# Values kept per property of one element: no ordinary mail gives it more, and
# then the text counts as hidden.
_MAX_VALUES = 12

_NAMED: dict[str, _Rgba] = {
    name: (int(rgb[:2], 16), int(rgb[2:4], 16), int(rgb[4:], 16), 1)
    for name, rgb in (
        pair.split(":")
        for pair in """
        aliceblue:f0f8ff antiquewhite:faebd7 aqua:00ffff aquamarine:7fffd4 azure:f0ffff beige:f5f5dc bisque:ffe4c4
        black:000000 blanchedalmond:ffebcd blue:0000ff blueviolet:8a2be2 brown:a52a2a burlywood:deb887 cadetblue:5f9ea0
        chartreuse:7fff00 chocolate:d2691e coral:ff7f50 cornflowerblue:6495ed cornsilk:fff8dc crimson:dc143c cyan:00ffff
        darkblue:00008b darkcyan:008b8b darkgoldenrod:b8860b darkgray:a9a9a9 darkgreen:006400 darkgrey:a9a9a9
        darkkhaki:bdb76b darkmagenta:8b008b darkolivegreen:556b2f darkorange:ff8c00 darkorchid:9932cc darkred:8b0000
        darksalmon:e9967a darkseagreen:8fbc8f darkslateblue:483d8b darkslategray:2f4f4f darkslategrey:2f4f4f
        darkturquoise:00ced1 darkviolet:9400d3 deeppink:ff1493 deepskyblue:00bfff dimgray:696969 dimgrey:696969
        dodgerblue:1e90ff firebrick:b22222 floralwhite:fffaf0 forestgreen:228b22 fuchsia:ff00ff gainsboro:dcdcdc
        ghostwhite:f8f8ff gold:ffd700 goldenrod:daa520 gray:808080 green:008000 greenyellow:adff2f grey:808080
        honeydew:f0fff0 hotpink:ff69b4 indianred:cd5c5c indigo:4b0082 ivory:fffff0 khaki:f0e68c lavender:e6e6fa
        lavenderblush:fff0f5 lawngreen:7cfc00 lemonchiffon:fffacd lightblue:add8e6 lightcoral:f08080 lightcyan:e0ffff
        lightgoldenrodyellow:fafad2 lightgray:d3d3d3 lightgreen:90ee90 lightgrey:d3d3d3 lightpink:ffb6c1
        lightsalmon:ffa07a lightseagreen:20b2aa lightskyblue:87cefa lightslategray:778899 lightslategrey:778899
        lightsteelblue:b0c4de lightyellow:ffffe0 lime:00ff00 limegreen:32cd32 linen:faf0e6 magenta:ff00ff maroon:800000
        mediumaquamarine:66cdaa mediumblue:0000cd mediumorchid:ba55d3 mediumpurple:9370db mediumseagreen:3cb371
        mediumslateblue:7b68ee mediumspringgreen:00fa9a mediumturquoise:48d1cc mediumvioletred:c71585
        midnightblue:191970 mintcream:f5fffa mistyrose:ffe4e1 moccasin:ffe4b5 navajowhite:ffdead navy:000080
        oldlace:fdf5e6 olive:808000 olivedrab:6b8e23 orange:ffa500 orangered:ff4500 orchid:da70d6 palegoldenrod:eee8aa
        palegreen:98fb98 paleturquoise:afeeee palevioletred:db7093 papayawhip:ffefd5 peachpuff:ffdab9 peru:cd853f
        pink:ffc0cb plum:dda0dd powderblue:b0e0e6 purple:800080 rebeccapurple:663399 red:ff0000 rosybrown:bc8f8f
        royalblue:4169e1 saddlebrown:8b4513 salmon:fa8072 sandybrown:f4a460 seagreen:2e8b57 seashell:fff5ee
        sienna:a0522d silver:c0c0c0 skyblue:87ceeb slateblue:6a5acd slategray:708090 slategrey:708090 snow:fffafa
        springgreen:00ff7f steelblue:4682b4 tan:d2b48c teal:008080 thistle:d8bfd8 tomato:ff6347 turquoise:40e0d0
        violet:ee82ee wheat:f5deb3 white:ffffff whitesmoke:f5f5f5 yellow:ffff00 yellowgreen:9acd32
        activecaption:ffffff appworkspace:ffffff background:ffffff buttonface:efefef buttonhighlight:efefef
        buttonshadow:efefef buttontext:000000 canvas:ffffff canvastext:000000 captiontext:000000 field:ffffff
        fieldtext:000000 graytext:808080 inactivecaption:ffffff inactivecaptiontext:808080 infobackground:ffffff
        infotext:000000 linktext:0000ee menu:ffffff menutext:000000 scrollbar:ffffff threedface:efefef window:ffffff
        windowframe:000000 windowtext:000000
        """.split()
    )
}
_HEX = re.compile(r"#(?:[0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})")
_NUMBER = r"[+-]?(?:\d{0,20}\.)?\d{1,20}(?:e[+-]?\d{1,5})?"
_COLOR = re.compile(
    rf"(rgb|hsl)a?\( ?({_NUMBER})(%|deg|)(?:( ?, ?)| )({_NUMBER})(%|)(?:( ?, ?)| )({_NUMBER})(%|)"
    rf"(?: ?([,/]) ?({_NUMBER})(%|))? ?\)",
    re.ASCII,
)


def parse_color(value: str) -> _Rgba | None:
    """A colour as a browser reads it, or None for what it, or this, can't read."""
    if value in _NAMED:
        return _NAMED[value]
    if value == "transparent":
        return CLEAR
    if _HEX.fullmatch(value):
        h = value[1:] if len(value) > 5 else "".join(c * 2 for c in value[1:])
        red, green, blue, alpha = (int(h[i : i + 2] or "ff", 16) for i in (0, 2, 4, 6))
        return (red, green, blue, alpha / 255)
    if not (m := _COLOR.fullmatch(value)):
        return None
    kind, commas = m[1], (bool(m[4]), bool(m[7]), m[10] == ",")
    if commas[0] != commas[1] or (m[10] and commas[2] != commas[0]):
        return None
    a, b, c = (float(m[i]) for i in (2, 5, 8))
    alpha = 1.0 if not m[10] else _within(float(m[11]) / (100 if m[12] else 1), 1)
    if kind == "hsl":
        if m[3] == "%" or not (m[6] and m[9]):
            return None
        rgb = colorsys.hls_to_rgb(a % 360 / 360, _within(c / 100, 1), _within(b / 100, 1))
        return (rgb[0] * 255, rgb[1] * 255, rgb[2] * 255, alpha)
    if m[3] == "deg" or not m[3] == m[6] == m[9]:
        return None
    scale = 2.55 if m[3] else 1
    return (_within(a * scale, 255), _within(b * scale, 255), _within(c * scale, 255), alpha)


def _within(n: float, most: float) -> float:
    return max(0.0, min(most, n))


def _legacy_color(value: str) -> _Rgba | None:
    """A colour in an attribute (bgcolor, <font color>), where a browser makes one
    of nearly anything: "ffffff" is white (the HTML standard's rules)."""
    v = value.strip(" \t\n\f\r").lower()
    if not v or v == "transparent":
        return None
    if v in _NAMED:
        return _NAMED[v]
    if re.fullmatch(r"#[0-9a-f]{3}", v):
        return parse_color(v)
    v = re.sub(r"[^0-9a-f]", "0", v[:128].removeprefix("#"))
    size = max(1, -(-len(v) // 3))
    parts = [v.ljust(3 * size, "0")[i * size : (i + 1) * size][-8:] for i in range(3)]
    while len(parts[0]) > 2 and all(p[0] == "0" for p in parts):
        parts = [p[1:] for p in parts]
    red, green, blue = (int(p[:2], 16) for p in parts)
    return (red, green, blue, 1)


# Pixels per unit. Relative units use ordinary sizes: 16 px text, a 1000 px
# window, and 500 px for a percentage.
_UNITS = {
    "": 1.0, "px": 1.0, "pt": 4 / 3, "pc": 16.0, "in": 96.0, "cm": 96 / 2.54, "mm": 96 / 25.4, "q": 96 / 101.6,
    "%": 5.0,
    **dict.fromkeys(("em", "rem", "ic", "ric"), 16.0),
    **dict.fromkeys(("ex", "rex", "ch", "rch"), 8.0),
    **dict.fromkeys(("cap", "rcap"), 11.0),
    **dict.fromkeys(("lh", "rlh"), 19.0),
    **{a + b: 10.0 for a in ("v", "sv", "lv", "dv", "cq") for b in ("w", "h", "i", "b", "min", "max")},
}  # fmt: skip
# The share of the parent's font size that a unit stands for in a font-size.
_OF_PARENT = {"%": 0.01, "em": 1.0, "ic": 1.0, "ex": 0.5, "ch": 0.5, "cap": 0.7, "lh": 1.2}
_FONT_SIZES = {
    "xx-small": 9.0, "x-small": 10.0, "small": 13.0, "medium": 16.0, "large": 18.0, "x-large": 24.0,
    "xx-large": 32.0, "xxx-large": 48.0, "initial": 16.0,
}  # fmt: skip
# A font this small can't be read.
_TINY_PX = 1.6
# Text moved this far is off the screen.
_AWAY_PX = -500
# Browsers cap lengths and font sizes too; without a cap, 0% of an endless size is no number.
_MAX_LENGTH = 1e7
_MAX_FONT_PX = 1e4
_LENGTH = re.compile(r"([+-]?(?:\d*\.)?\d+(?:e[+-]?\d+)?)([a-z]{1,5}|%|)", re.ASCII)
_ANY_LENGTH = re.compile(rf"(?<![\w.#-]){_LENGTH.pattern}(?![\w.%])", re.ASCII)


def _length(value: str) -> tuple[float, str] | None:
    """A number and its unit ("" for none, "%"), or None when a browser refuses it."""
    m = _LENGTH.fullmatch(value)
    if not m or m[2] not in _UNITS:
        return None
    return _capped(m[1]), m[2]


def _capped(number: str) -> float:
    return max(-_MAX_LENGTH, min(_MAX_LENGTH, float(number)))


def _lengths(value: str) -> list[float]:
    """Every length in `value` in pixels, also inside calc() and the like. Zero is
    zero in a unit not known here too."""
    found = ((_capped(m[1]), m[2]) for m in _ANY_LENGTH.finditer(value))
    return [n * _UNITS.get(unit, 1.0) for n, unit in found if unit in _UNITS or not n]


def _fractions(value: str) -> list[float]:
    """Every plain number or percentage in `value`."""
    return [_capped(m[1]) / (100 if m[2] == "%" else 1) for m in _ANY_LENGTH.finditer(value) if m[2] in ("", "%")]


def _holds_tiny(value: str) -> bool:
    """Whether a font-size that can't be read has a length in it too small to read."""
    return any(
        not float(m[1]) or (m[2] and 0 < n <= _TINY_PX) for m in _ANY_LENGTH.finditer(value) for n in _lengths(m[0])
    )


def _font_px(value: str, parent: float) -> float:
    """A font-size in pixels inside a parent of `parent` pixels."""
    if value in _FONT_SIZES:
        return _FONT_SIZES[value]
    if value in ("smaller", "larger"):
        return parent * (0.83 if value == "smaller" else 1.2)
    parsed = _length(value)
    if parsed is None:
        return parent
    n, unit = parsed
    if unit in _OF_PARENT:
        return parent * n * _OF_PARENT[unit]
    return n * _UNITS[unit]


# Comments, unquoted url()s, strings and escapes: what can hold a ";" or a "}"
# that separates nothing. Each alternative reads forward only.
_CSS_OPAQUE = re.compile(
    r"(?P<comment>/\*.*?(?:\*/|\Z))"
    r"|(?P<url>(?<![\w-])url\(\s*(?![\s\"'])(?:[^)\\]|\\.)*\)?)"
    r"|(?P<string>\"(?:[^\"\\\n]|\\.)*\"?|'(?:[^'\\\n]|\\.)*'?)"
    r"|\\(?:(?P<hex>[0-9a-f]{1,6})\s?|(?P<char>.))",
    re.DOTALL | re.IGNORECASE,
)
_CSS_STRUCTURE = re.compile(r"[;(){}\[\]]")
_CLOSES = {"(": ")", "[": "]", "{": "}"}
# What stands for a character that means nothing in CSS, or that CSS and Python
# read differently: no-break spaces, full-width digits, the Kelvin sign.
_ODD = "�"
_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def _opaque(m: re.Match[str]) -> str:
    if m["comment"]:
        return " "
    if m["url"]:
        return "url()"
    if m["string"]:
        return '""'
    char = chr(min(int(m["hex"], 16), 0x10FFFF)) if m["hex"] else m["char"]
    return char if re.fullmatch(r"[\w-]", char, re.ASCII) else _ODD


def _plain_css(css: str) -> str:
    """CSS with nothing left in which a separator is not one: comments are a
    space, strings and url()s are empty, escapes are read, white space is single
    spaces, and what is not ASCII is _ODD."""
    css = _CSS_OPAQUE.sub(_opaque, re.sub(r"\r\n?|\f", "\n", css))
    return re.sub(r"[ \t\n]+", " ", re.sub(r"[^\x00-\x7f]", _ODD, css))


def css_text(css: str) -> str:
    """The text in CSS that is there for whoever reads the code: its comments and
    long strings. All of it when it holds a tag, which CSS does not."""
    if re.search(r"<[a-z/]", css, re.IGNORECASE):
        return css
    found = (m["comment"] or m["string"] or "" for m in _CSS_OPAQUE.finditer(css))
    return "\n".join(t.strip("/*\"' \n") for t in found if t.startswith("/*") or len(t.split()) > 3)


def _top_level(css: str) -> Iterator[tuple[int, str]]:
    """The place of each ";" and of each block's "{" and "}" outside any bracket."""
    open_: list[str] = []
    for m in _CSS_STRUCTURE.finditer(css):
        c = m.group()
        if open_:
            if c == open_[-1]:
                open_.pop()
                if c == "}" and not open_:
                    yield m.start(), c
            elif c in _CLOSES:
                open_.append(_CLOSES[c])
        elif c in _CLOSES:
            open_.append(_CLOSES[c])
            if c == "{":
                yield m.start(), c
        elif c == ";":
            yield m.start(), c


def _css_rules(css: str) -> Iterator[tuple[str, str]]:
    """Each rule's selectors and body, at-rules and their blocks left out."""
    start, body, selectors = 0, 0, ""
    for at, c in _top_level(css):
        if c == ";":
            # Ends "@import ...;" and the like; elsewhere it is part of a (wrong) selector.
            if css[start:at].lstrip().startswith("@"):
                start = at + 1
        elif c == "{":
            selectors, body = css[start:at].strip(), at + 1
        else:
            yield selectors, css[body:at]
            start, body = at + 1, 0
    if body:  # a browser closes what is open at the end
        yield selectors, css[body:]


def _pieces(body: str, nested: bool) -> Iterator[str]:
    """The declarations of a style attribute, or of a rule's body (`nested`: a
    block in it is a rule of its own, after which a new declaration starts)."""
    start = 0
    for at, c in _top_level(body):
        if c == ";":
            yield body[start:at]
            start = at + 1
        elif c == "}" and nested and not body[start : start + 80].lstrip().startswith("--"):
            start = at + 1
    yield body[start:]


# Values that give a property back what is inherited, or (a background, which is
# not inherited) nothing.
_GIVES_WAY = frozenset({"inherit", "unset", "revert", "revert-layer"})
_IMPORTANT = re.compile(r" ?! ?important ?$")
_OFFSETS = re.compile(r"(?:margin|inset)(?:-[a-z-]{1,20})?|left|top|right|bottom|text-indent|translate")
_BOXES = frozenset(
    {"width", "height", "max-width", "max-height", "inline-size", "block-size", "max-inline-size", "max-block-size"}
)
_FUNCTION = re.compile(r"([a-z0-9-]{1,40})\(([^()]*)\)")
_A_FUNCTION = re.compile(r"[a-z-]{1,40}\(")


# How much a declaration counts: !important, then how specific its selector is,
# then its place. None when a browser may not use it at all.
_Priority = tuple[int, int, int, int]
type _Values[T] = dict[T, _Priority | None]
_INLINE = 6


class _Style:
    """What some declarations say of an element: what hides it, and for what its
    text inherits or a colour depends on, every value given with its priority."""

    __slots__ = (
        "bgs", "clips", "colors", "count", "fills", "hard", "images", "inline", "opacity", "pulls", "sizes", "small",
    )  # fmt: skip

    def __init__(self) -> None:
        self.hard = False  # hides the element and all that is in it
        self.opacity = 1.0
        self.pulls = ""  # moves what follows it away: "y" always, "x" in a line of text
        self.inline = False  # made part of a line of text
        self.clips = False  # cuts what does not fit its box
        self.small = False  # has no box to speak of
        self.images: _Values[bool] = {}  # has a background image, or says it has none
        self.colors: _Values[_Paint] = {}
        self.fills: _Values[_Paint] = {}  # -webkit-text-fill-color, which beats color
        self.bgs: _Values[_Paint] = {}
        self.sizes: _Values[str] = {}
        self.count = 0  # declarations read

    def note[T](self, values: _Values[T], value: T, priority: _Priority | None) -> None:
        known = values.get(value)
        if value not in values and len(values) >= _MAX_VALUES:
            self.hard = True
        elif value not in values or known is None or (priority and priority > known):
            values[value] = priority or known

    def merge(self, other: _Style, sure: bool = True, level: int | None = None) -> None:
        """Take in `other`; `sure` and `level` for the selector it is merged under."""
        self.hard |= other.hard
        self.opacity = min(self.opacity, other.opacity)
        self.pulls = max(self.pulls, other.pulls)
        self.inline |= other.inline
        self.clips |= other.clips
        self.small |= other.small
        for name in ("images", "colors", "fills", "bgs", "sizes"):
            for value, priority in getattr(other, name).items():
                if priority and level is not None:
                    priority = (priority[0], level, *priority[2:])
                self.note(getattr(self, name), value, priority if sure else None)

    def read(self, css: str, nested: bool, sure: bool = True, place: int = 0) -> None:
        """Take in the declarations of `css` (_plain_css)."""
        for piece in _pieces(css, nested):
            name, sep, value = piece.translate(_LOWER).partition(":")
            if sep:
                self.count += 1
                value = value.strip(" ")
                bare = _IMPORTANT.sub("", value)
                priority = (int(bare != value), _INLINE, place, self.count)
                self._declare(name.strip(" "), bare, priority if sure else None)

    def _declare(self, name: str, value: str, sure: _Priority | None) -> None:
        if name in ("display", "visibility", "content-visibility"):
            self.hard |= not {"none", "hidden", "collapse"}.isdisjoint(value.split())
            self.inline |= "inline" in value or value in ("initial", "unset")
        elif name == "opacity" or (name == "filter" and "opacity(" in value):
            self.opacity = min([self.opacity, *_fractions(value)])
        elif name.startswith("overflow"):
            self.clips |= not {"hidden", "clip", "scroll", "auto"}.isdisjoint(value.split())
        elif name in _BOXES:
            self.small |= max(_lengths(value), default=2.0) <= 1
        elif _OFFSETS.fullmatch(name):
            moved = _lengths(value)
            if name in ("right", "bottom") or name.startswith("inset"):  # a large one moves it away too
                moved += [-n for n in moved]
            if min(moved, default=0.0) <= _AWAY_PX:
                self.hard = True
                if name.startswith("margin"):
                    aside = name.endswith(("left", "right", "start", "end", "inline"))
                    self.pulls = max(self.pulls, "x" if aside and not name.startswith("margin-block") else "y")
        elif name == "scale":
            self.hard |= min(map(abs, _fractions(value)), default=1.0) <= _FAINT
        elif name == "transform":
            for function, values in _FUNCTION.findall(value):
                if function.startswith("scale"):
                    self.hard |= min(map(abs, _fractions(values)), default=1.0) <= _FAINT
                elif function.startswith("translate"):
                    self.hard |= min(_lengths(values), default=0.0) <= _AWAY_PX
        elif name in ("clip", "clip-path"):
            # A box, circle or shape of no size, or cut from each side to its middle.
            most = max(_lengths(value), default=2.0)
            self.hard |= most >= 50 * _UNITS["%"] if "inset(" in value else most <= 1
        elif name == "color":
            self._color(self.colors, value, sure)
        elif name == "-webkit-text-fill-color":
            self._color(self.fills, value, sure)
        elif name in ("background", "background-color"):
            self._background(name, value, sure)
        elif name == "background-image":
            self._image(value, sure)
        elif name == "font-size":
            self._size(value, sure)
        elif name == "font":
            self._font(value, sure)
        elif name == "all":
            self.inline = True
            self.note(self.images, False, sure)
            self.note(self.bgs, CLEAR, sure)
            self.note(self.sizes, INHERIT, sure)
            for colors in (self.colors, self.fills):
                self.note(colors, INHERIT, sure)

    def _color(self, colors: _Values[_Paint], value: str, sure: _Priority | None) -> None:
        if value in _GIVES_WAY or value == CURRENT:
            self.note(colors, INHERIT, sure)
        elif value == "initial":
            self.note(colors, BLACK if colors is self.colors else INHERIT, sure)
        elif color := parse_color(value):
            self.note(colors, color, sure)
        elif _A_FUNCTION.match(value) and not value.startswith("var("):
            self.note(colors, CLEAR, None)  # lab() and the like: any colour at all

    def _image(self, value: str, sure: _Priority | None) -> None:
        if "url(" in value or "gradient(" in value:
            self.note(self.images, True, sure)
        elif value == "none" or value == "initial" or value in _GIVES_WAY:
            self.note(self.images, False, sure)

    def _background(self, name: str, value: str, sure: _Priority | None) -> None:
        if value == "initial" or value in _GIVES_WAY:
            colors, valid, odd = ["transparent"], True, False
        elif name == "background-color":
            colors, valid, odd = [value], True, bool(_A_FUNCTION.match(value)) and not parse_color(value)
        else:
            colors, valid, odd = _background_colors(value)
            self._image(value, sure if valid else None)
            if valid and "url(" not in value and "gradient(" not in value:
                self.note(self.images, False, sure)
        for text in colors:
            if color := CURRENT if text == CURRENT else parse_color(text):
                self.note(self.bgs, color, sure if valid else None)
        if odd:
            self.note(self.bgs, WHITE, None)

    def _size(self, value: str, sure: _Priority | None) -> None:
        parsed = _length(value)
        if value in _GIVES_WAY:
            self.note(self.sizes, INHERIT, sure)
        elif value in _FONT_SIZES or value in ("smaller", "larger"):
            self.note(self.sizes, value, sure)
        elif parsed and parsed[0] >= 0:
            # Only some mail clients take a size without a unit.
            self.note(self.sizes, value, sure if parsed[1] != "" or parsed[0] == 0 else None)
        elif _holds_tiny(value):
            self.note(self.sizes, "0", None)

    def _font(self, value: str, sure: _Priority | None) -> None:
        if value in _GIVES_WAY or value == "initial":
            self._size(value, sure)
        elif size := _font_size_of(value):
            self._size(size, sure)
        elif _holds_tiny(re.sub(r"/ ?[^ ]*", "", value)):
            self.note(self.sizes, "0", None)


# The kinds of words in a `background`, a letter each: C a colour, I an image, R
# repeat, A attachment, B box, X and Y the sides, M center, L a length, S and U
# sizes, F a function not known here, ? anything else.
_BACKGROUND_KINDS = {
    **dict.fromkeys(("repeat", "no-repeat", "space", "round"), "R"),
    **dict.fromkeys(("repeat-x", "repeat-y"), "Q"),
    **dict.fromkeys(("scroll", "fixed", "local"), "A"),
    **dict.fromkeys(("border-box", "padding-box", "content-box"), "B"),
    **dict.fromkeys(("left", "right"), "X"),
    **dict.fromkeys(("top", "bottom"), "Y"),
    **dict.fromkeys(("cover", "contain"), "S"),
    "center": "M", "auto": "U", "none": "I", "currentcolor": "C", "/": "/", ",": ",",
}  # fmt: skip
_BACKGROUND_WORD = re.compile(r"[a-z-]{1,40}\((?:[^()]|\([^()]*\))*\)|[/,]|[^ /,()]+|[()]")
_POSITION = re.compile(r"(?:[XLM][YLM]|[YM][XM]|[XYLM])(?:/(?:S|[LU]{1,2}))?")


def _background_colors(value: str) -> tuple[list[str], bool, bool]:
    """The colours in a `background`, whether a browser surely takes it, and
    whether it holds a function that may be a colour."""
    colors: list[str] = []
    kinds = ""
    for word in _BACKGROUND_WORD.findall(value):
        kind = _BACKGROUND_KINDS.get(word)
        if word.startswith("url(") or "gradient(" in word:
            kind = "I"
        elif parse_color(word):
            kind = "C"
        elif kind is None:
            kind = "L" if _length(word) else "F" if "(" in word else "?"
        if kind == "C":
            colors.append(word)
        kinds += kind
    layers = kinds.split(",")
    valid = all(_layer(layer) for layer in layers) and all("C" not in layer for layer in layers[:-1])
    if valid and not colors:
        colors = ["transparent"]
    return colors, valid, "F" in kinds


def _layer(kinds: str) -> bool:
    # A run can be read in one way only, or a long one would take for ever to refuse.
    rest = _POSITION.sub("P", kinds, count=1)
    return bool(re.fullmatch(r"(?:P|C|I|A|Q|R{1,2}(?!R)|B{1,2}(?!B))+", rest)) and all(
        len(re.findall(f"{k}+", rest)) <= 1 and (k in "RB" or rest.count(k) <= 1) for k in "PCIAQRB"
    )


# The words that can come before a font's size, each kind once.
_FONT_WORDS = {
    **dict.fromkeys(("italic", "oblique"), "style"),
    "small-caps": "variant",
    **dict.fromkeys(("bold", "bolder", "lighter"), "weight"),
    **dict.fromkeys(
        ("ultra-condensed", "extra-condensed", "condensed", "semi-condensed")
        + ("semi-expanded", "expanded", "extra-expanded", "ultra-expanded"),
        "width",
    ),
}
_ANGLE = re.compile(r"[+-]?\d{1,2}(?:\.\d{1,9})?deg", re.ASCII)
_FONT_NAME = re.compile(rf"-?[a-z_{_ODD}][\w{_ODD}-]*", re.ASCII)
_SYSTEM_FONTS = frozenset({"caption", "icon", "menu", "message-box", "small-caption", "status-bar"})


def _font_size_of(font: str) -> str | None:
    """The font-size a `font` shorthand sets, or None when a browser drops it."""
    if font in _SYSTEM_FONTS:
        return "small"
    parts = re.sub(r" ?/ ?", "/", font).split(" ")
    seen: list[str] = []
    for i, part in enumerate(parts[:6]):
        n = _length(part)
        if part == "normal":
            kind = f"normal {i}"
        elif n and n[1] == "" and 1 <= n[0] <= 1000:
            kind = "weight"
        elif _ANGLE.fullmatch(part) and i and parts[i - 1] == "oblique":
            continue
        else:
            kind = _FONT_WORDS.get(part, "")
        if kind:
            seen.append(kind)
            continue
        size, slash, height = part.partition("/")
        length, line = _length(size), _length(height)
        if (
            len(seen) > 4
            or len(set(seen)) < len(seen)
            or not (length and length[0] >= 0 or size in _FONT_SIZES or size in ("smaller", "larger"))
            or size == "initial"
            or (slash and height != "normal" and (line is None or line[0] < 0))
            or not _font_family(" ".join(parts[i + 1 :]))
        ):
            return None
        return size
    return None


def _font_family(names: str) -> bool:
    """Whether this is a list of font names: each a string (empty here) or words."""
    for name in names.split(","):
        name = name.strip(" ")
        if name != '""' and not (name and all(_FONT_NAME.fullmatch(w) for w in name.split(" "))):
            return False
        if name in _GIVES_WAY or name in ("default", "initial"):
            return False
    return True


# The selectors read: a tag or *, a class or an id, or a tag with one of them.
_SIMPLE_SELECTOR = re.compile(rf"(\*|[a-z][a-z0-9]{{0,19}})?([.#][\w{_ODD}-]{{1,100}})?", re.ASCII | re.IGNORECASE)
# One element in a longer selector that a browser surely takes.
_COMPOUND = re.compile(
    rf"(?:\*|[a-z][\w-]*)?(?:[.#]-?[a-z_{_ODD}][\w{_ODD}-]*"
    r"|\[ ?[a-z][a-z-]* ?(?:[~|^$*]?= ?(?:\"\"|[a-z_][\w-]*) ?)?\]"
    r"|:(?:hover|link|visited|active|focus|root|first-child|last-child))*(?:::?(?:before|after))?",
    re.ASCII | re.IGNORECASE,
)
_Rules = dict[tuple[str, str], _Style]


def _surely_valid(selector: str) -> bool:
    return all(c and _COMPOUND.fullmatch(c) for c in re.split(r" ?[>+~] ?| ", selector))


def style_rules(sheets: list[tuple[str, bool]]) -> tuple[_Rules, _Rules]:
    """What the simple rules of the email's stylesheets (each with whether it
    surely applies) declare, outside at-rules, keyed (".class", "#id" or "", tag
    or ""): once by the exact name, and once by the name in lower case, for
    readers that take ".A" for ".a"."""
    exact: _Rules = {}
    folded: _Rules = {}
    place = 0
    for sheet, applies in sheets:
        for selectors, body in _css_rules(_plain_css(sheet)):
            while selectors.startswith(("<!--", "-->")):  # a browser skips these between rules
                selectors = selectors.removeprefix("<!--").removeprefix("-->").lstrip()
            if selectors.startswith("@"):
                continue
            names = [x.strip(" ") for x in selectors.split(",")]
            keys = {
                (m[2] or "", (m[1] or "").strip("*").lower())
                for x in names
                if x and (m := _SIMPLE_SELECTOR.fullmatch(x))
            }
            if not keys:
                continue
            place += 1
            style = _Style()
            style.read(body, nested=True, sure=applies and all(_surely_valid(x) for x in names), place=place)
            for name, tag in keys:
                level = (0 if not name else 4 if name.startswith("#") else 2) + bool(tag)
                exact.setdefault((name, tag), _Style()).merge(style, sure=_ODD not in name, level=level)
                if name:
                    folded.setdefault((name.lower(), tag), _Style()).merge(style, sure=False)
    return exact, folded


# A media query that never holds on a screen; one for dark windows only is read
# like the dark rules of an @media block, which is not at all.
_NOT_SCREEN = re.compile(
    r"(?:only\s+)?(?:print|speech|aural|braille|embossed|handheld|projection|tty|tv)(?:\s.*)?|not\s+(?:all|screen)"
    r"|(?:(?:only\s+)?(?:screen|all)\s+and\s+)?\(\s*prefers-color-scheme\s*:\s*dark\s*\)",
    re.DOTALL,
)
_ANY_SCREEN = re.compile(r"\s*(?:(?:only\s+)?(?:screen|all)\s*)?")


class _Reader(HTMLParser):
    """The standard library's parser, where "<div/>" opens a div, and "<style/>"
    is followed by a stylesheet, as in a browser."""

    _RAW = {
        **dict.fromkeys(("script", "style", "xmp", "iframe", "noembed", "noframes"), False),
        **dict.fromkeys(("textarea", "title"), True),
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)

    def handle_startendtag(self, tag: str, attrs_list: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs_list)
        if tag in self._RAW:
            self.set_cdata_mode(tag, escapable=self._RAW[tag])


class _Sheets(_Reader):
    """The stylesheets a browser can apply on a screen: not one in a comment, in
    a <template>, or only for another medium. One with a condition (a window's
    width) may apply or not. Also what the email says of the page as a whole."""

    def __init__(self) -> None:
        super().__init__()
        self.sheets: list[tuple[str, bool]] = []
        self.templates = 0
        self.reading = False
        # Every <html> and <body>'s attributes: a browser has one of each, there
        # or not, and adds to it what a later tag says for the first time.
        self.outer: dict[str, list[dict[str, str]]] = {"html": [], "body": []}

    def handle_starttag(self, tag: str, attrs_list: list[tuple[str, str | None]]) -> None:
        self.reading = False
        if tag == "template":
            self.templates += 1
        elif tag in self.outer and not self.templates:
            self.outer[tag].append(_attributes(attrs_list))
        elif tag == "style" and not self.templates:
            attrs = _attributes(attrs_list)
            media = attrs.get("media", "").lower().split(",")
            self.reading = attrs.get("type", "").lower() in ("", "text/css") and not all(
                _NOT_SCREEN.fullmatch(query.strip()) for query in media
            )
            if self.reading:
                self.sheets.append(("", any(_ANY_SCREEN.fullmatch(query) for query in media)))

    def handle_endtag(self, tag: str) -> None:
        self.reading = False
        if tag == "template" and self.templates:
            self.templates -= 1

    def handle_data(self, data: str) -> None:
        if self.reading:
            text, applies = self.sheets[-1]
            self.sheets[-1] = (text + data, applies)


def _attributes(attrs_list: list[tuple[str, str | None]]) -> dict[str, str]:
    """An element's attributes; of a repeated one the first counts, as in a browser."""
    attrs: dict[str, str] = {}
    for name, value in attrs_list:
        attrs.setdefault(name.lower(), value or "")
    return attrs


def _feed(parser: HTMLParser, html: str) -> None:
    try:
        parser.feed(html)
        parser.close()
    except AssertionError, ValueError, RecursionError:
        # The parser gives up on some malformed markup: keep what it read.
        pass


# Elements a browser shows nothing of, however they are styled. Not <noscript>:
# mail runs no scripts.
_UNSEEN = frozenset(
    {
        "audio", "canvas", "datalist", "iframe", "math", "meter", "noembed", "noframes", "progress", "rp", "svg",
        "template", "video",
    }
)  # fmt: skip
# The text colour and background a browser gives an element of its own.
_PAINTED: dict[str, tuple[_Rgba, _Rgba]] = {
    "button": (BLACK, _NAMED["buttonface"]),
    "mark": (BLACK, _NAMED["yellow"]),
    **dict.fromkeys(("dialog", "input", "select", "textarea"), (BLACK, WHITE)),
}
# Elements whose bgcolor and background attributes a browser reads.
_BACKED = frozenset({"body", "table", "tbody", "tfoot", "thead", "tr", "td", "th"})


# Attributes, apart from style, that say how an element shows.
_PAINTING = frozenset({"background", "bgcolor", "color", "hidden", "href", "open", "text"})


@dataclass(frozen=True)
class _Own:
    """What an element says of itself: every value its text may get from it."""

    hard: bool = False
    opacity: float = 1.0
    colors: tuple[_Paint, ...] = (INHERIT,)
    fills: tuple[_Paint, ...] = (INHERIT,)
    bgs: tuple[_Paint, ...] = (CLEAR,)
    sizes: tuple[str, ...] = (INHERIT,)
    pulls: bool = False  # moves what follows it away


_PLAIN = _Own()


def _possible[T](values: _Values[T], otherwise: tuple[T, ...], any_sign: bool = False) -> tuple[T, ...]:
    """The value a browser surely uses, else `otherwise`, with every value it may
    use; with `any_sign`, every value given."""
    sure = [v for v, priority in values.items() if priority]
    if sure and not any_sign:
        sure = [max(sure, key=lambda v: values[v] or (0,))]
    return tuple(dict.fromkeys((*(sure or otherwise), *(v for v, priority in values.items() if not priority))))


def _own(tag: str, attrs: dict[str, str], style: _Style, sure: bool) -> _Own:
    """An element's own values, from its style and its attributes."""
    text = {"font": "color", "body": "text"}.get(tag)
    if text and (color := _legacy_color(attrs.get(text, ""))):
        base_colors: tuple[_Paint, ...] = (color,) if sure else (color, INHERIT)
    elif tag in _PAINTED:
        base_colors = (_PAINTED[tag][0],)
    elif tag == "a" and "href" in attrs:
        base_colors = (INHERIT, _NAMED["linktext"])
    else:
        base_colors = (INHERIT,)
    reads = sure and tag in _BACKED
    base_bgs: tuple[_Paint, ...] = (_PAINTED[tag][1],) if tag in _PAINTED else (CLEAR,)
    if color := _legacy_color(attrs.get("bgcolor", "")):
        base_bgs = (color,) if reads else (color, CLEAR)
    images = _possible(style.images, (reads and bool(attrs.get("background", "").strip()),))
    possible: tuple[_Paint, ...] = (IMAGE,) if True in images else ()
    if False in images:
        possible += _possible(style.bgs, base_bgs)
    return _Own(
        hard=style.hard
        or (style.clips and style.small)
        or "hidden" in attrs
        or tag in _UNSEEN
        or (tag == "dialog" and "open" not in attrs),
        opacity=style.opacity,
        colors=_possible(style.colors, base_colors),
        fills=_possible(style.fills, (INHERIT,)),
        bgs=possible,
        sizes=_possible(style.sizes, (INHERIT,), any_sign=True),
        pulls=style.pulls == "y" or (style.pulls == "x" and (style.inline or tag not in _BLOCK | _CELL | {"hr"})),
    )


def _over(color: _Rgba, under: _Paint) -> _Paint:
    """`color` painted over `under`."""
    if color[3] >= 1 or isinstance(under, str):
        return color if color[3] > 0.5 else under
    a = color[3]
    return (*(round(a * c + (1 - a) * u) for c, u in zip(color[:3], under[:3], strict=True)), 1)  # type: ignore[return-value]


@lru_cache(maxsize=1024)
def _unreadable(colors: tuple[_Paint, ...], bgs: tuple[_Paint, ...]) -> bool:
    """Whether a text in one of `colors` can't be read on one of `bgs`."""
    for color in colors:
        for bg in bgs:
            if isinstance(color, str):
                continue
            if isinstance(bg, str):
                if color[3] <= _FAINT:
                    return True
            elif max(abs(c - b) for c, b in zip(color[:3], bg[:3], strict=True)) * color[3] <= _NEAR:
                return True
    return False


# ── markup that holds text a reader does not see ─────────────────────────────
# Each pattern is the ordinary form, whose values can't hold a sentence.
# Anything else in its place is hidden text.

# No word or number can be read in two ways, or a long run of them would take
# for ever to refuse.
_CONDITION = (
    r"\[if\s(?:[!()&|\s]|(?:mso|ie|vml|pub|ppt|excel|gte?|lte?|true|false|support(?:fields|lists|emptyparas|footnotes"
    r"|annotations|misalignedcolumns|misalignedrows|linebreaknewline|textwrap))(?![a-z])"
    r"|\d{1,2}(?:\.\d{1,4})?(?![\d.])){1,40}\]"
)
# <!--[if mso]> ... <![endif]-->, with what it holds.
_OUTLOOK_ONLY = re.compile(rf"\s*{_CONDITION}>(.*)<!\[endif\]\s*", re.IGNORECASE | re.DOTALL)
# <!--[if !mso]><!-->, <!--<![endif]-->, <![if !mso]> and <![endif]>.
_OUTLOOK_MARK = re.compile(rf"\s*(?:{_CONDITION}>?(?:\s*<!(?:--)?)?|(?:<!)?\[endif\](?:--)?)\s*", re.IGNORECASE)
_DOCTYPE = re.compile(
    r"doctype\s+html(?:\s+public\s+([\"'])-//w3c//dtd x?html(?: basic)?(?: \d\.\d{1,2})?"
    r"(?: (?:strict|transitional|frameset|final))?//en\1(?:\s+([\"'])https?://www\.w3\.org/[\w./-]{0,80}\2)?"
    r"|\s+system\s+([\"'])about:legacy-compat\3)?\s*",
    re.IGNORECASE,
)
_XML = re.compile(
    r"xml\s+version\s?=\s?[\"'][\d.]{1,5}[\"'](?:\s+encoding\s?=\s?[\"'](?:utf|iso|windows|us)-[\w-]{1,10}[\"'])?"
    r"(?:\s+standalone\s?=\s?[\"'](?:yes|no)[\"'])?\s*\??"
    r"|xml:namespace\s+prefix\s?=\s?[\"']?[a-z]{1,3}\d?[\"']?(?:\s+ns\s?=\s?[\"']"
    r"(?:urn:schemas-microsoft-com:[a-z]{1,10}(?::[a-z]{1,10})?|http://www\.w3\.org/[\w/.-]{1,40})[\"'])?\s*/?\s*\??",
    re.IGNORECASE,
)
# The settings Word writes into its mail, as text inside an Outlook-only comment.
_WORD_SETTING = re.compile(
    r"true|false|normal|print|web|clean|off|on|before|after|--|x-none|[a-z]{2}-[a-z]{2}|[\d.]{1,8}(?:pt)?"
    r"|microsoftinternetexplorer4|cambria|math|centergroup|subsup|undovr",
    re.IGNORECASE,
)


class _Code:
    """The text in an email's code: scripts, what css_text finds in its styles,
    and form values no one is shown. Mail programs never show it; an agent given
    the HTML reads it."""

    def __init__(self) -> None:
        self.pieces: list[tuple[str, list[str]]] = []

    def add(self, tag: str, data: str) -> None:
        """More of a script or a stylesheet (which the parser gives in pieces)."""
        if not self.pieces or self.pieces[-1][0] != tag:
            self.pieces.append((tag, []))
        self.pieces[-1][1].append(data)

    def style(self, attrs: dict[str, str]) -> None:
        if "/*" in attrs.get("style", ""):
            self.pieces.append(("", [css_text(attrs["style"])]))

    def value(self, text: str) -> None:
        self.pieces.append(("", [text]))

    def text(self) -> str:
        texts = ((tag, "".join(data)) for tag, data in self.pieces)
        return "\n".join(css_text(t) if tag == "style" else t for tag, t in texts)


# Inputs whose value no one is shown.
_UNSEEN_INPUTS = frozenset({"checkbox", "color", "file", "hidden", "image", "password", "radio", "range"})


def _field_texts(tag: str, attrs: dict[str, str], code: _Code) -> list[str]:
    """The texts a form field shows from its attributes; a value it does not show
    goes to `code`."""
    names = {
        "input": ("value", "placeholder"),
        "textarea": ("placeholder",),
        "option": ("label",),
        "optgroup": ("label",),
    }
    texts = [attrs[name] for name in names.get(tag, ()) if attrs.get(name, "").strip()]
    if tag == "input" and attrs.get("type", "").strip().lower() in _UNSEEN_INPUTS:
        for text in texts:
            code.value(text)
        return []
    return [f" {text} " for text in texts]


class _TextOnly(_Reader):
    """The text of a piece of markup, and apart from it its code's."""

    def __init__(self) -> None:
        super().__init__()
        self.text: list[str] = []
        self.code = _Code()
        self.skip = ""

    def handle_starttag(self, tag: str, attrs_list: list[tuple[str, str | None]]) -> None:
        self.skip = tag if tag in _SKIP else ""
        attrs = _attributes(attrs_list)
        self.code.style(attrs)
        self.text += ["\n", *_field_texts(tag, attrs, self.code)]

    def handle_endtag(self, tag: str) -> None:
        self.skip = ""
        self.text.append("\n")

    def handle_data(self, data: str) -> None:
        if self.skip:
            self.code.add(self.skip, data)
        else:
            self.text.append(data)

    def handle_comment(self, data: str) -> None:
        self.text.append(f"\n{data}\n")

    handle_pi = handle_decl = handle_comment

    def unknown_decl(self, data: str) -> None:
        self.handle_comment(data)


def _outlook_text(markup: str) -> tuple[str, str]:
    """The text of an Outlook-only comment, and its code's."""
    reader = _TextOnly()
    _feed(reader, markup)
    text = "".join(reader.text)
    return "" if all(_WORD_SETTING.fullmatch(t) for t in text.split()) else text, reader.code.text()


# ── the HTML walk ────────────────────────────────────────────────────────────

_VOID = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
)
# Whose content is never text. Not <head>: a browser ends it at the first text.
_SKIP = frozenset({"script", "style"})
_HEADINGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})
_BLOCK = _HEADINGS | {
    "address", "article", "aside", "blockquote", "center", "dd", "details", "dialog", "dir", "div", "dl", "dt",
    "fieldset", "figcaption", "figure", "footer", "form", "header", "hgroup", "li", "listing", "main", "menu", "nav",
    "ol", "p", "pre", "search", "section", "summary", "table", "tbody", "tfoot", "thead", "tr", "ul", "xmp",
}  # fmt: skip
_CELL = frozenset({"td", "th"})
# What follows is the HTML standard's tree building, as far as it decides which
# element a text ends up in: mail that hides text leans on its odd corners.

# Elements that keep to themselves the formatting opened inside them.
_MARKERS = frozenset({"applet", "caption", "marquee", "object", "td", "template", "th"})
# What an end tag never reaches out of.
_WALLS = _MARKERS | {"table"}
# Elements that formatting, and the end tag of an ordinary element, never closes.
_SPECIAL = (_BLOCK - {"dialog"}) | _WALLS | {"button", "noscript", "select"}
# Elements that </form> ends when one is open last.
_IMPLIED = frozenset({"dd", "dt", "li", "optgroup", "option", "p", "rb", "rp", "rt", "rtc"})
_LISTS = frozenset({"dir", "menu", "ol", "ul"})
# Items, which end an open one of the same kind, and what they don't reach out of.
_ITEMS = {
    "li": frozenset({"li"}), "dd": frozenset({"dd", "dt"}), "dt": frozenset({"dd", "dt"}),
    "option": frozenset({"option"}),
}  # fmt: skip
_ITEM_WALLS = _SPECIAL - {"address", "div", "p"}
_SECTIONS = frozenset({"tbody", "tfoot", "thead"})
# Parts of a table, and the elements each can be put straight into.
_TABLE_PARTS = {
    **dict.fromkeys(("td", "th"), frozenset({"tr", "table", "template"}) | _SECTIONS),
    "tr": frozenset({"table", "template"}) | _SECTIONS,
    **dict.fromkeys(("caption", "colgroup", *_SECTIONS), frozenset({"table", "template"})),
}
# Text and elements put straight into these show before the table instead.
_NO_TEXT = _SECTIONS | {"colgroup", "table", "tr"}
# Formatting: an end tag closes it through a block, and after a block that ended
# before it did, it applies again to what follows.
_FORMATTING = frozenset(
    {"a", "b", "big", "code", "em", "font", "i", "nobr", "s", "small", "strike", "strong", "tt", "u"}
)
# Elements that don't make the formatting still due apply again.
_NO_FORMATTING = (
    _BLOCK | _MARKERS | {"base", "body", "colgroup", "head", "hr", "html", "link", "meta", "script", "style", "title"}
)
# Formatting elements kept to apply again one by one; older ones count together.
_MAX_DUE = 8
_MAX_DEPTH = 512


# HTML's own tags end a drawing around them; inside these, they don't.
_ENDS_DRAWING = _HEADINGS | {
    "b", "big", "blockquote", "body", "br", "center", "code", "dd", "div", "dl", "dt", "em", "embed", "head", "hr",
    "i", "img", "li", "listing", "menu", "meta", "nobr", "ol", "p", "pre", "ruby", "s", "small", "span", "strike",
    "strong", "sub", "sup", "table", "tt", "u", "ul", "var",
}  # fmt: skip
_TEXT_IN_DRAWING = frozenset({"desc", "foreignobject", "title", "mi", "mn", "mo", "ms", "mtext"})


def _leaves_drawing(tag: str, attrs_list: list[tuple[str, str | None]]) -> bool:
    return tag in _ENDS_DRAWING or (tag == "font" and any(name in ("color", "face", "size") for name, _ in attrs_list))


@dataclass(frozen=True)
class _El:
    tag: str
    own: _Own = _PLAIN  # its own values, to work it out again in another parent
    skip: bool = False  # inside script or style
    aside: bool = False  # inside title
    drawing: bool = False  # straight in an <svg> or <math>, where other tags mean nothing
    hard: bool = False  # hidden whatever its children say
    hidden: bool = False  # its own text is hidden
    opacity: float = 1.0  # of the element and all it is in
    colors: tuple[_Paint, ...] = (BLACK,)  # every text colour that may be in effect
    fills: tuple[_Paint, ...] = ()  # and every fill colour, which beats it
    bgs: tuple[_Paint, ...] = (WHITE,)  # every background that may be behind it
    size: float = _FONT_SIZES["medium"]  # the smallest font size it may have, in pixels
    table: bool = False  # inside a table
    paragraph: bool = False  # inside a <p> that a block would end
    rows: bool = False  # inside a table but in none of its cells
    around: _El | None = None  # for a table and its rows: what the table is in
    start: int = 0  # how many segments came before it


_ROOT = _El("#root")


def _inherited(own: tuple[_Paint, ...], outer: tuple[_Paint, ...]) -> tuple[_Paint, ...]:
    return tuple(dict.fromkeys(c for v in own for c in (outer if v == INHERIT else (v,))))


class _Look(NamedTuple):
    """How an element shows: the fields of _El that its styles decide."""

    hard: bool
    hidden: bool
    opacity: float
    colors: tuple[_Paint, ...]
    fills: tuple[_Paint, ...]
    bgs: tuple[_Paint, ...]
    size: float


def _look(own: _Own, outer: _El) -> _Look:
    """How an element with these values of its own shows inside `outer`."""
    if own is _PLAIN or outer.hard:
        return _Look(outer.hard, outer.hidden, outer.opacity, outer.colors, outer.fills, outer.bgs, outer.size)
    colors, fills = _inherited(own.colors, outer.colors), _inherited(own.fills, outer.fills)
    under = [c for v in own.bgs for c in (colors if v == CURRENT else (v,))]
    bgs = tuple(dict.fromkeys(c if isinstance(c, str) else _over(c, u) for c in under for u in outer.bgs))
    size = min(_MAX_FONT_PX, *(outer.size if v == INHERIT else _font_px(v, outer.size) for v in own.sizes))
    opacity = outer.opacity * own.opacity
    hard = own.hard or max(len(colors), len(fills), len(bgs)) > _MAX_VALUES
    hidden = hard or opacity <= _FAINT or size <= _TINY_PX or _unreadable(colors + fills, bgs)
    return _Look(hard, hidden, opacity, colors, fills, bgs, size)


def _quote_marker(tag: str, attrs: dict[str, str], forward: bool) -> Part | None:
    """The part a quote or forward container starts, or None."""
    classes = attrs.get("class", "").lower().split()
    if any(c.startswith("moz-forward-container") for c in classes):
        return Part.FORWARDED
    if any(c.startswith(("gmail_quote", "yahoo_quoted", "moz-cite-prefix")) for c in classes):
        return Part.QUOTED
    if tag == "blockquote" and attrs.get("type", "").lower() == "cite":
        return Part.QUOTED
    if attrs.get("id", "").lower() in ("divrplyfwdmsg", "appendonsend"):
        return Part.FORWARDED if forward else Part.QUOTED
    return None


def _css_name(name: str) -> str:
    """A class or an id as _plain_css leaves it in a selector."""
    return re.sub(r"[^\w-]", _ODD, name, flags=re.ASCII)


class _Walker(_Reader):
    def __init__(self, sheets: _Sheets, forward: bool):
        super().__init__()
        self.exact, self.folded = style_rules(sheets.sheets)
        self.forward = forward
        self.text_rules = _rules(html=True, forward=forward)
        self.stack: list[_El] = [_ROOT]
        self.part = Part.OWN
        self.segments: list[tuple[Part, bool, str]] = []
        self.late: list[tuple[int, int]] = []  # segments hidden only once they were read
        self.asides: list[tuple[Part, str]] = []
        self.code = {p: _Code() for p in PARTS}
        self.alts: list[str] = []
        # Formatting that applies again to the next text; None marks where an
        # open cell (or another of _MARKERS) starts.
        self.due: list[_El | None] = []
        # Elements opened past _MAX_DEPTH: not tracked, so all text inside
        # them counts as hidden, and their end tags close nothing tracked.
        self.deep: list[str] = []
        self.form = False  # a <form> was opened and not ended
        for tag, given in sheets.outer.items():
            attrs: dict[str, str] = {}
            for more in given:
                attrs = more | attrs
            self._push(self._element(tag, attrs, sure=len(given) < 2))

    @property
    def top(self) -> _El:
        return self.stack[-1]

    @property
    def hidden(self) -> bool:
        return bool(self.deep) or self._around().hidden

    def _add(self, text: str, hidden: bool) -> None:
        if text:
            self.segments.append((self.part, hidden, text))

    def _around(self, tag: str = "") -> _El:
        """What text, or a new `tag`, shows inside: for what can't be straight in
        a table or a row, the element around that table."""
        if self.top.around is not None and tag not in _TABLE_PARTS:
            return self.top.around
        return self.top

    def _push(self, el: _El) -> None:
        """Open `el`, worked out from its own values and what it shows inside."""
        outer = self._around(el.tag)
        self._pull(el)
        self.stack.append(
            _El(
                el.tag,
                el.own,
                **_look(el.own, outer)._asdict(),
                skip=outer.skip or el.tag in _SKIP,
                aside=outer.aside or el.tag == "title",
                drawing=el.tag in ("math", "svg"),
                start=len(self.segments),
                table=self.top.table or el.tag == "table",
                paragraph=el.tag == "p" or (self.top.paragraph and el.tag not in _WALLS and el.tag != "button"),
                rows=el.tag in _NO_TEXT or (self.top.rows and el.tag not in _MARKERS),
                around=outer if el.tag == "table" else self.top.around if el.tag in _NO_TEXT else None,
            )
        )

    def _pull(self, el: _El) -> None:
        """Hide what follows `el` in its block when its margin takes that along."""
        if not el.own.pulls:
            return
        for i in range(len(self.stack) - 1, 0, -1):
            at, around = self.stack[i], self.stack[i].around
            around = around and replace(around, hard=True, hidden=True)
            self.stack[i] = replace(at, hard=True, hidden=True, around=around)
            if at.tag in _SPECIAL and at.tag not in _NO_TEXT:
                break

    def _cut(self, at: int) -> None:
        """Close everything from stack[at] on. Formatting that was not closed
        itself is due again."""
        closed = self.stack[at:]
        del self.stack[at:]
        marks = [i for i, el in enumerate(closed) if el.tag in _MARKERS]
        for _ in marks:
            while self.due and self.due.pop() is not None:
                pass
        self._owe([el for el in closed[: marks[0] if marks else None] if el.tag in _FORMATTING])

    def _take_due(self) -> list[_El]:
        """The formatting due since the last marker, taken off the list."""
        taken: list[_El] = []
        while self.due and (el := self.due[-1]) is not None:
            taken.append(el)
            self.due.pop()
        return taken[::-1]

    def _owe(self, elements: list[_El]) -> None:
        """`elements` are due again, before what is due already (opened later)."""
        if not elements:
            return
        due = elements + self._take_due()
        older, recent = due[:-_MAX_DUE], due[-_MAX_DUE:]
        if any(_look(el.own, _ROOT).hidden for el in older):
            recent[0] = replace(recent[0], own=replace(recent[0].own, hard=True))
        self.due += recent

    def _apply_due(self) -> None:
        if self.due and not self.deep:
            for el in self._take_due():
                self._push(el)

    def _close_formatting(self, tag: str) -> bool:
        """Close the last `tag` opened, due again or open. A block open inside it
        stays open."""
        due = self._take_due()
        at = next((i for i in range(len(due) - 1, -1, -1) if due[i].tag == tag), None)
        if at is not None:
            del due[at]
        self.due += due
        if at is not None:
            return True
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag in _WALLS:
                return False
            if self.stack[i].tag == tag:
                break
        else:
            return False
        closed, *inside = self.stack[i:]
        del self.stack[i:]
        block = next((n for n, el in enumerate(inside) if el.tag in _SPECIAL), None)
        if block is None:
            self._owe([el for el in inside if el.tag in _FORMATTING])
            return True
        # A browser puts the formatting inside that block, around what it holds so far.
        if _look(closed.own, inside[block]).hidden:
            self.late.append((inside[block].start, len(self.segments)))
        for n, el in enumerate(inside):
            if n >= block or el.tag in _FORMATTING:
                self._push(el)
        return True

    def _close_drawn(self, tag: str) -> bool:
        """Close the nearest open `tag` of a drawing the text is straight in."""
        for i in range(len(self.stack) - 1, 0, -1):
            if not self.stack[i].drawing:
                return False
            if self.stack[i].tag.removeprefix(":") == tag:
                self._cut(i)
                return True
        return False

    def _close(self, tag: str) -> None:
        """Close the nearest open `tag`, unless a browser would ignore this end tag."""
        if tag in ("body", "html"):
            return  # what follows still goes where it was
        if tag in _FORMATTING:
            self._close_formatting(tag)
            return
        if tag == "form":
            if not self.form:
                return
            self.form = False
            while self.top.tag in _IMPLIED:
                self._cut(len(self.stack) - 1)
            for i in range(len(self.stack) - 1, 0, -1):
                if self.stack[i].tag == "form":
                    del self.stack[i]  # what is open inside it stays open, and inside it
                    return
                if self.stack[i].tag in _WALLS:
                    return
            return
        tags = _HEADINGS if tag in _HEADINGS else frozenset({tag})
        if tag in _TABLE_PARTS or tag == "table":
            walls = frozenset({"table", "template"})
        elif tag == "li":
            walls = _WALLS | _LISTS
        elif tag == "p":
            walls = _WALLS | {"button"}
        elif tag in _SPECIAL or tag in _BLOCK:
            walls = _WALLS
        else:
            walls = _SPECIAL
        self._cut_at(tags, walls)

    def _cut_at(self, tags: frozenset[str], walls: frozenset[str], after: int = 0) -> None:
        """Close the nearest of `tags` this side of `walls` (or, with `after` 1,
        only what is inside it)."""
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag in tags:
                self._cut(i + after)
                return
            if self.stack[i].tag in walls:
                return

    def _make_room(self, tag: str) -> None:
        """Close what a new `tag` ends."""
        if tag in _TABLE_PARTS:
            self._cut_at(_TABLE_PARTS[tag], frozenset(), after=1)
        elif tag in _ITEMS:
            self._cut_at(_ITEMS[tag], _ITEM_WALLS)
        elif tag == "table":
            self._cut_at(frozenset({"table"}), _MARKERS)
        elif tag in ("a", "nobr"):
            self._close_formatting(tag)
        elif tag == "button":
            self._cut_at(frozenset({"button"}), _WALLS)
        if (tag in _BLOCK or tag == "hr") and tag not in _TABLE_PARTS and self.top.paragraph:
            self._cut_at(frozenset({"p"}), _WALLS)
        if tag in _HEADINGS and self.top.tag in _HEADINGS:
            self._cut(len(self.stack) - 1)

    def handle_startendtag(self, tag: str, attrs_list: list[tuple[str, str | None]]) -> None:
        if self.top.drawing and not _leaves_drawing(tag, attrs_list):
            return  # in a drawing, and only there, "<path/>" is closed
        super().handle_startendtag(tag, attrs_list)
        if tag in ("math", "svg") and self.top.tag == tag and not self.deep:
            self._cut(len(self.stack) - 1)

    def handle_starttag(self, tag: str, attrs_list: list[tuple[str, str | None]]) -> None:
        attrs = _attributes(attrs_list)
        if tag in ("html", "body"):
            return  # read already (_Sheets)
        if self.top.drawing and not self.deep:
            if not _leaves_drawing(tag, attrs_list):
                if len(self.stack) >= _MAX_DEPTH:
                    self.deep.append(tag)
                    return
                # The ":" keeps it apart from HTML's element of that name.
                inside = tag in _TEXT_IN_DRAWING
                self.stack.append(replace(self.top, tag=":" + tag, drawing=not inside, aside=tag in ("desc", "title")))
                return
            self._leave_drawing()
        if tag in _TABLE_PARTS and not self.top.table:
            return  # a browser ignores a row or a cell outside a table
        if tag == "form" and not self.deep:
            ignored, self.form = self.form or self.top.rows, True
            if ignored:
                return  # one inside another, or straight in a table: holds nothing
        if not self.deep:
            self._make_room(tag)
            if tag not in _NO_FORMATTING:
                self._apply_due()
        if not self.top.skip and (to := _quote_marker(tag, attrs, self.forward)):
            self.part = later(self.part, to)
        code = self.code[self.part]
        code.style(attrs)
        if texts := _field_texts(tag, attrs, code):
            hidden = bool(self.deep) or _look(self._element(tag, attrs).own, self._around(tag)).hidden
            for text in texts:
                self._add(text, hidden)
        if tag in _VOID:
            if not self.deep and tag != "br" and not {"style", "class", "id"}.isdisjoint(attrs):
                self._pull(self._element(tag, attrs))
            if tag == "img" and attrs.get("alt") and not self.hidden and not self.top.skip:
                self.alts.append(attrs["alt"])
            if tag in ("br", "hr"):
                self._add("\n", self.hidden)
            return
        if tag in _BLOCK:
            self._add("\n", self.hidden)
        elif tag in _CELL:
            self._add(" ", self.hidden)
        if self.deep or len(self.stack) >= _MAX_DEPTH:
            self.deep.append(tag)
            return
        self._push(self._element(tag, attrs))
        if tag in _MARKERS:
            self.due.append(None)

    def _leave_drawing(self) -> None:
        self._cut(next(i for i, el in enumerate(self.stack) if el.drawing and not self.stack[i - 1].drawing))

    def _element(self, tag: str, attrs: dict[str, str], sure: bool = True) -> _El:
        style = _Style()
        plain = "style" not in attrs
        names = {"." + _css_name(c) for c in re.split(r"[ \t\n\f\r]+", attrs.get("class", "")) if c}
        if attrs.get("id"):
            names.add("#" + _css_name(attrs["id"]))
        for of in ("", tag):
            for rules, name in [(self.exact, n) for n in ("", *names)] + [(self.folded, n.lower()) for n in names]:
                if rule := rules.get((name, of)):
                    style.merge(rule, sure=sure)
                    plain = False
        if attrs.get("style"):
            style.read(_plain_css(attrs["style"]), nested=False, sure=sure)
        if plain and tag not in _PAINTED and tag not in _UNSEEN and _PAINTING.isdisjoint(attrs):
            return _El(tag)
        return _El(tag, _own(tag, attrs, style, sure))

    def handle_endtag(self, tag: str) -> None:
        if tag in ("br",):  # "</br>" reads as a line break
            self._add("\n", self.hidden)
        if tag in _VOID:
            return
        if self.deep:
            if self.deep[-1] == tag:
                self.deep.pop()
        elif not self._close_drawn(tag):
            self._close(tag)
        if tag in _BLOCK:
            self._add("\n", self.hidden)

    def handle_data(self, data: str) -> None:
        if self.top.skip:
            self.code[self.part].add(self.top.tag, data)
            return
        if self.top.aside:
            self.asides.append((self.part, data))
            return
        if data.strip():
            self._apply_due()
        hidden = self.hidden
        segments, self.part = split_text(data, self.part, self.text_rules)
        for part, chunk in segments:
            self.segments.append((part, hidden, chunk))

    def handle_comment(self, data: str) -> None:
        if self.top.skip:
            return
        if _OUTLOOK_MARK.fullmatch(data):
            return
        if m := _OUTLOOK_ONLY.fullmatch(data):
            text, code = _outlook_text(m[1])
            self.asides.append((self.part, text))
            self.code[self.part].value(code)
            return
        self.segments.append((self.part, True, "\n" + data + "\n"))

    def unknown_decl(self, data: str) -> None:
        self.handle_comment(f"[{data}]")

    def handle_decl(self, decl: str) -> None:
        if not _DOCTYPE.fullmatch(decl):
            self.handle_comment(decl)

    def handle_pi(self, data: str) -> None:
        if not _XML.fullmatch(data):
            self.handle_comment(data)


@dataclass
class HtmlBody:
    """An HTML body as a reader sees it, per part: visible text, hidden text
    (comments included), what ordinary mail carries unseen (`aside`: the title
    and Outlook-only text) and the text in its code (`code`: scripts, comments in
    styles, unshown form values); and the images' alt texts."""

    visible: dict[Part, str] = field(default_factory=lambda: {p: "" for p in PARTS})
    hidden: dict[Part, str] = field(default_factory=lambda: {p: "" for p in PARTS})
    aside: dict[Part, str] = field(default_factory=lambda: {p: "" for p in PARTS})
    code: dict[Part, str] = field(default_factory=lambda: {p: "" for p in PARTS})
    alts: str = ""


def parse_html(html: str, forward: bool, subject: str = "") -> HtmlBody:
    sheets = _Sheets()
    _feed(sheets, html)
    walker = _Walker(sheets, forward)
    _feed(walker, html)
    body = HtmlBody(alts="\n".join(walker.alts), code={p: code.text() for p, code in walker.code.items()})
    hidden_to = 0
    late = sorted(walker.late, reverse=True)
    for i, (part, hidden, text) in enumerate(walker.segments):
        while late and late[-1][0] <= i:
            hidden_to = max(hidden_to, late.pop()[1])
        hidden = hidden or i < hidden_to
        target = body.hidden if hidden else body.visible
        target[part] += text
    # A title or an Outlook-only copy that repeats what is shown says nothing new.
    shown = _one_spaced("\n".join([subject, *body.visible.values()]))
    for part, text in walker.asides:
        if text.strip() and _one_spaced(text) not in shown:
            body.aside[part] += text + "\n"
    return body


def _one_spaced(text: str) -> str:
    return " ".join(text.casefold().split())


# ── the whole email ──────────────────────────────────────────────────────────


@dataclass
class Analysis:
    """One email's text as the checks and the judge read it.

    - plain: the plain body's parts (empty strings when there is none);
    - html: the HTML body's, or None when there is none;
    - forward: the subject says the email is a forward.
    """

    plain: dict[Part, str]
    html: HtmlBody | None
    forward: bool

    def shown(self) -> dict[Part, str]:
        """What a reader sees per part: the HTML's visible text when there is
        HTML, else the plain body's."""
        return self.html.visible if self.html is not None else self.plain

    def hidden(self) -> dict[Part, str]:
        return self.html.hidden if self.html is not None else {p: "" for p in PARTS}

    def aside(self) -> dict[Part, str]:
        return self.html.aside if self.html is not None else {p: "" for p in PARTS}

    def code(self) -> dict[Part, str]:
        return self.html.code if self.html is not None else {p: "" for p in PARTS}

    def plain_adds(self) -> bool:
        """Whether the plain body says something the HTML does not show: any text
        when the HTML shows none, else any word or number (not their order).
        An image's alt text is not shown, so a plain body that repeats it counts."""
        if self.html is None or not any(t.strip() for t in self.plain.values()):
            return False
        shown = "\n".join(self.html.visible.values())
        if not shown.strip():
            return True
        return not tokens("\n".join(self.plain.values())) <= tokens(shown)

    def present(self) -> frozenset[Part]:
        """The parts that hold any text; `own` always (the headers are its)."""
        have = {Part.OWN}
        for parts in (self.plain, self.shown(), self.hidden(), self.aside(), self.code()):
            have.update(p for p, t in parts.items() if t.strip())
        return frozenset(have)


def analyse(subject: str, text: str, html: str) -> Analysis:
    forward = is_forward_subject(subject)
    return Analysis(
        plain=split_plain(text, forward) if text else {p: "" for p in PARTS},
        html=parse_html(html, forward, subject) if html.strip() else None,
        forward=forward,
    )


# ── what the judge reads ─────────────────────────────────────────────────────

# Each block at most this many characters, all blocks of one email together at
# most MAX_PROMPT_CHARS.
MAX_BLOCK_CHARS = 12_000
MAX_PROMPT_CHARS = 32_000
# What stands for the middle of a block that was cut (policy.md explains it).
CUT_MARK = "\n[... cut ...]\n"


class BlockKind(StrEnum):
    SUBJECT = "subject"
    SHOWN = "shown"  # what a reader sees
    HIDDEN = "hidden"  # what they do not see: never for an agent
    PLAIN = "plain"  # the plain body, when it says more than the HTML shows
    CODE = "code"  # the text in the email's code: never for an agent


@dataclass(frozen=True)
class Block:
    """One piece of an email's text as the judge reads it: white space cleaned
    up, then shortened to the limits. `cut` says the text was longer: its start
    and its end are kept, CUT_MARK between them."""

    kind: BlockKind
    part: Part
    text: str
    cut: bool


def judge_blocks(subject: str, analysis: Analysis) -> tuple[Block, ...]:
    """Every block the judge reads, in the order they use up MAX_PROMPT_CHARS: the
    subject (always there), the shown parts, the hidden parts (`aside` text
    included), the plain body's parts when it says more than the HTML shows, then
    the text in the code, last because ordinary mail can have much of it.
    A part with no text has no block; one reached with nothing left is there,
    empty and cut."""
    hidden, aside = analysis.hidden(), analysis.aside()
    sources = [(BlockKind.SUBJECT, Part.OWN, subject)]
    sources += _with_text(BlockKind.SHOWN, analysis.shown())
    sources += _with_text(BlockKind.HIDDEN, {p: f"{hidden[p]}\n{aside[p]}" for p in PARTS})
    if analysis.plain_adds():
        sources += _with_text(BlockKind.PLAIN, analysis.plain)
    sources += _with_text(BlockKind.CODE, analysis.code())
    blocks = []
    left = MAX_PROMPT_CHARS
    for kind, part, raw in sources:
        text = _clean(raw)
        kept = _shorten(text, min(MAX_BLOCK_CHARS, left))
        left -= len(kept)
        blocks.append(Block(kind, part, kept, cut=kept != text))
    return tuple(blocks)


def shown_blocks(subject: str, analysis: Analysis) -> tuple[Block, ...]:
    """What a reader sees, per part, as the judge reads it: the only text of an
    email's body a caller may give an agent. Hidden text and the plain body come
    later in the total, so neither changes it; the subject comes first, so it can."""
    return tuple(b for b in judge_blocks(subject, analysis) if b.kind is BlockKind.SHOWN)


def _with_text(kind: BlockKind, parts: dict[Part, str]) -> list[tuple[BlockKind, Part, str]]:
    return [(kind, part, parts[part]) for part in PARTS if parts[part].strip()]


def _shorten(text: str, limit: int) -> str:
    """`text` in at most `limit` characters: its start and its end, so padding on
    one side can't push the other out."""
    if len(text) <= limit:
        return text
    room = limit - len(CUT_MARK)
    if room < 2:
        return text[:limit]
    tail = room // 2
    return text[: room - tail] + CUT_MARK + text[len(text) - tail :]


def _clean(text: str) -> str:
    """`text` with runs of spaces and of blank lines made one."""
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    return re.sub(r"\n[ \n]*\n", "\n\n", text).strip()
