"""What a reader sees of one email, what is hidden from them, which part of the
email each piece belongs to (design D4, D5), and how much of it the mail
screen's judge is given (design D16). The screen and a caller that hands email
text to agents itself use the same code, so an agent gets only text the judge
was given.

For such a caller:
- analyse() the bodies and the subject of the request actually sent, after
  ScreenRequest.fitted(), not the original email's, which may be longer.
- Give an agent the text of shown_blocks() only. Never `hidden` text, and never
  the images' `alts`, which the judge's prompt does not include.
- Put that text through lollo_common.text.visible() first. A block keeps the
  invisible characters (tag characters, direction overrides, private use): the
  judge is shown them, a reader is not.
- When the HTML shows nothing there is no shown block. Never fall back to the
  plain body: the judge gets it only when the fixed checks find that it differs,
  and they pass small differences and any email with a cut body.
- The blocks are what the judge is given. Without a complete verdict (no model,
  a failure, the daily cap) nobody read them.

Pure: no I/O, nothing but the standard library and lollo_common.mailscreen, and
it never logs or stores text.

The standard library's HTML parser only: no browser, no CSS engine. Hiding is
read from inline styles, a few attributes, and the simple class and id rules of
the email's own <style> blocks (outside @media, which mail clients apply to some
screens only). Colours are compared after inheritance: text whose colour is the
background's, or white where no background is set (mail clients draw on white),
is hidden; a background image makes the background unknown, and then colour
hides nothing.

Parts (design D4): everything before the first marker is the sender's own
text. A reply marker (a quote container, "On ... wrote:", a `>` line) makes
what follows `quoted`; a forward header makes it `forwarded`. A part never goes
back: once quoted, the rest is quoted or forwarded, so text placed after a quote
can't pass for the sender's own. Outlook's reply-or-forward header block counts
as a forward when the subject starts with a forward prefix. A wrong split only
moves a code from one part to another.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import StrEnum
from html.parser import HTMLParser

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


# ── CSS, as far as hiding goes ───────────────────────────────────────────────

TRANSPARENT = "transparent"  # a text colour no one can see
UNKNOWN = "unknown"  # a background image or gradient: colour comparisons are off
WHITE = (255, 255, 255)
# Two colours this close on every channel read as the same.
_NEAR = 16
_NAMED = {
    "white": WHITE,
    "black": (0, 0, 0),
    "snow": (255, 250, 250),
    "ivory": (255, 255, 240),
    "whitesmoke": (245, 245, 245),
    "ghostwhite": (248, 248, 255),
    "azure": (240, 255, 255),
    "mintcream": (245, 255, 250),
    "seashell": (255, 245, 238),
    "floralwhite": (255, 250, 240),
    "honeydew": (240, 255, 240),
    "aliceblue": (240, 248, 255),
    "linen": (250, 240, 230),
    "red": (255, 0, 0),
    "green": (0, 128, 0),
    "blue": (0, 0, 255),
    "gray": (128, 128, 128),
    "grey": (128, 128, 128),
    "silver": (192, 192, 192),
    "navy": (0, 0, 128),
}
_HEX = re.compile(r"#([0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})")
_RGB = re.compile(r"rgba?\(\s*([^)]{1,80})\)")
_LENGTH = re.compile(r"(-?\d{0,9}\.?\d{1,9})\s*(px|pt|em|rem|%|)")
_IMPORTANT = re.compile(r"\s*!\s*important\s*$")

Color = tuple[int, int, int] | str


def parse_color(value: str | None) -> Color | None:
    """An RGB triple, TRANSPARENT, or None when unset or unreadable."""
    if not value:
        return None
    v = value.strip().lower()
    if v == "transparent":
        return TRANSPARENT
    if v in _NAMED:
        return _NAMED[v]
    if m := _HEX.fullmatch(v):
        h = m.group(1)
        if len(h) in (3, 4):
            h = "".join(c * 2 for c in h)
        if len(h) == 8 and int(h[6:], 16) == 0:
            return TRANSPARENT
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    if m := _RGB.fullmatch(v):
        items = [x for x in re.split(r"[\s,/]+", m.group(1).strip()) if x]
        if len(items) not in (3, 4):
            return None
        try:
            channels = [round(float(x[:-1]) * 2.55) if x.endswith("%") else round(float(x)) for x in items[:3]]
            if len(items) == 4:
                a = items[3]
                alpha = float(a[:-1]) / 100 if a.endswith("%") else float(a)
                if alpha <= 0.05:
                    return TRANSPARENT
        except ValueError:
            return None
        return tuple(max(0, min(255, c)) for c in channels)  # type: ignore[return-value]
    return None


def _background(decls: dict[str, str], attrs: dict[str, str]) -> Color | None:
    """An element's own background: a colour, UNKNOWN (an image or a gradient),
    or None (none of its own; transparent counts as none)."""
    if "background" in attrs and attrs["background"].strip():
        return UNKNOWN
    image = decls.get("background-image", "")
    if "url(" in image or "gradient(" in image:
        return UNKNOWN
    own: Color | None = None
    if "background" in decls:
        short = decls["background"]
        if "url(" in short or "gradient(" in short:
            return UNKNOWN
        for token in re.findall(r"rgba?\([^)]{0,80}\)|#[0-9a-f]{3,8}|[a-z]+", short):
            own = parse_color(token) or own
    if "background-color" in decls:
        own = parse_color(decls["background-color"])
    if own is None and attrs.get("bgcolor"):
        own = parse_color(attrs["bgcolor"])
    return None if own == TRANSPARENT else own


def _length(value: str | None) -> tuple[float, str] | None:
    if not value:
        return None
    m = _LENGTH.fullmatch(value.strip().lower())
    if not m:
        return None
    try:
        return float(m.group(1)), m.group(2)
    except ValueError:
        return None


def _px(value: str | None) -> float | None:
    """A length in CSS pixels; None for a percentage or anything unreadable."""
    parsed = _length(value)
    if parsed is None:
        return None
    n, unit = parsed
    return {"": n, "px": n, "pt": n * 4 / 3, "em": n * 16, "rem": n * 16}.get(unit)


def tiny_font(value: str | None) -> bool | None:
    """Whether a font-size is too small to read (0 or about a pixel); None when
    unset or unreadable, so the parent's applies."""
    parsed = _length(value)
    if parsed is None:
        return None
    n, unit = parsed
    if unit == "%":
        return n <= 10
    px = _px(value)
    return px is not None and px <= 1.5


def declarations(style: str) -> dict[str, str]:
    """An inline style's declarations, lowercased, the last one of a name winning."""
    out: dict[str, str] = {}
    for decl in style.split(";"):
        name, sep, value = decl.partition(":")
        if not sep:
            continue
        name = name.strip().lower()
        if name:
            out[name] = _IMPORTANT.sub("", value.strip().lower())
    return out


def hides(decls: dict[str, str]) -> bool:
    """Whether these declarations hide an element and everything in it, colour
    and font size apart (inherited separately)."""
    if decls.get("display", "").split()[:1] == ["none"]:
        return True
    if decls.get("visibility") in ("hidden", "collapse"):
        return True
    opacity = _length(decls.get("opacity"))
    if opacity is not None and opacity[1] in ("", "%"):
        if (opacity[0] / 100 if opacity[1] == "%" else opacity[0]) <= 0.05:
            return True
    # Pushed off-screen.
    if decls.get("position") in ("absolute", "fixed"):
        for side in ("left", "top", "right", "bottom"):
            px = _px(decls.get(side))
            if px is not None and px <= -500:
                return True
    for name in ("text-indent", "margin-left", "margin-top"):
        px = _px(decls.get(name))
        if px is not None and px <= -500:
            return True
    # A box too small to show anything, its overflow cut.
    if decls.get("overflow", "").split()[:1] == ["hidden"] or decls.get("overflow-y") == "hidden":
        for name in ("width", "height", "max-width", "max-height"):
            px = _px(decls.get(name))
            if px is not None and px <= 1:
                return True
    if re.fullmatch(r"scale\(\s*0(\.0+)?\s*(,\s*0(\.0+)?\s*)?\)", decls.get("transform", "")):
        return True
    return False


_STYLE_BLOCK = re.compile(r"<style\b[^>]{0,500}>(.*?)</style\s*>", re.IGNORECASE | re.DOTALL)
_CSS_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
_SIMPLE_SELECTOR = re.compile(r"[a-z0-9]{0,20}([.#][a-z_][\w-]{0,100})")


def _drop_at_blocks(css: str) -> str:
    """The stylesheet without @media, @supports and other at-rule blocks."""
    out, i, n = [], 0, len(css)
    while i < n:
        at = css.find("@", i)
        if at < 0:
            out.append(css[i:])
            break
        out.append(css[i:at])
        brace, semi = css.find("{", at), css.find(";", at)
        if brace < 0 or (0 <= semi < brace):
            i = n if semi < 0 else semi + 1  # @import ...; and the like
            continue
        depth, j = 0, brace
        while j < n:
            if css[j] == "{":
                depth += 1
            elif css[j] == "}":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        i = j + 1
    return "".join(out)


def style_rules(html: str) -> dict[str, dict[str, str]]:
    """Declarations of the simple `.class` and `#id` rules (also `tag.class`) of
    the email's <style> blocks, outside at-rules, keyed `.class` or `#id`
    (lowercase)."""
    rules: dict[str, dict[str, str]] = {}
    for block in _STYLE_BLOCK.findall(html):
        css = _drop_at_blocks(_CSS_COMMENT.sub("", block.lower()))
        for selectors, body in re.findall(r"([^{}]{1,2000})\{([^{}]{0,5000})\}", css):
            decls = declarations(body)
            for sel in selectors.split(","):
                m = _SIMPLE_SELECTOR.fullmatch(sel.strip())
                if m:
                    rules.setdefault(m.group(1), {}).update(decls)
    return rules


# ── the HTML walk ────────────────────────────────────────────────────────────

_VOID = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
)
# Whose content is never text a reader sees.
_SKIP = frozenset({"script", "style", "head", "title"})
_BLOCK = frozenset(
    {
        "address", "article", "aside", "blockquote", "center", "dd", "div", "dl", "dt", "footer", "form",
        "h1", "h2", "h3", "h4", "h5", "h6", "header", "li", "main", "nav", "ol", "p", "pre", "section",
        "table", "tbody", "tfoot", "thead", "tr", "ul",
    }
)  # fmt: skip
_CELL = frozenset({"td", "th"})
# Elements that close an open one of the same kind, within their container.
_AUTOCLOSE = {
    "td": (frozenset({"td", "th"}), frozenset({"tr", "table"})),
    "th": (frozenset({"td", "th"}), frozenset({"tr", "table"})),
    "tr": (frozenset({"tr", "td", "th"}), frozenset({"table", "tbody", "thead", "tfoot"})),
    "li": (frozenset({"li"}), frozenset({"ul", "ol"})),
    "p": (frozenset({"p"}), frozenset({"div", "td", "th", "blockquote", "li", "table", "body"})),
    "option": (frozenset({"option"}), frozenset({"select"})),
}
_MAX_DEPTH = 512


@dataclass(frozen=True)
class _El:
    tag: str
    skip: bool = False  # inside script, style, head or title
    hard: bool = False  # hidden whatever its children say
    color: Color | None = None  # the text colour in effect
    bg: Color | None = None  # the nearest background in effect
    tiny: bool = False  # the font size in effect is unreadable

    @property
    def hidden(self) -> bool:
        return self.hard or self.tiny or color_hidden(self.color, self.bg)


_ROOT = _El("#root")


def color_hidden(color: Color | None, bg: Color | None) -> bool:
    if color is None:
        return False
    if color == TRANSPARENT:
        return True
    if bg == UNKNOWN or isinstance(color, str):
        return False
    back = bg if isinstance(bg, tuple) else WHITE
    return max(abs(a - b) for a, b in zip(color, back, strict=True)) <= _NEAR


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


class _Walker(HTMLParser):
    def __init__(self, rules: dict[str, dict[str, str]], forward: bool):
        super().__init__(convert_charrefs=True)
        self.rules = rules
        self.forward = forward
        self.text_rules = _rules(html=True, forward=forward)
        self.stack: list[_El] = [_ROOT]
        self.part = Part.OWN
        self.segments: list[tuple[Part, bool, str]] = []
        self.alts: list[str] = []
        # Elements opened past _MAX_DEPTH: not tracked, so all text inside
        # them counts as hidden, and their end tags close nothing tracked.
        self.deep = 0

    @property
    def top(self) -> _El:
        return self.stack[-1]

    @property
    def hidden(self) -> bool:
        return self.deep > 0 or self.top.hidden

    def _add(self, text: str, hidden: bool) -> None:
        if text:
            self.segments.append((self.part, hidden, text))

    def _close(self, tag: str) -> None:
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_starttag(self, tag: str, attrs_list: list[tuple[str, str | None]]) -> None:
        attrs = {k.lower(): (v or "") for k, v in attrs_list}
        if tag in _AUTOCLOSE and not self.deep:
            same, scope = _AUTOCLOSE[tag]
            # Only the nearest elements: deep unclosed markup can't make each tag costly.
            for i in range(len(self.stack) - 1, max(0, len(self.stack) - 64), -1):
                if self.stack[i].tag in scope:
                    break
                if self.stack[i].tag in same:
                    del self.stack[i:]
                    break
        if not self.top.skip and (to := _quote_marker(tag, attrs, self.forward)):
            self.part = later(self.part, to)
        if tag in _VOID:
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
            self.deep += 1
            return
        self.stack.append(self._element(tag, attrs))

    def _element(self, tag: str, attrs: dict[str, str]) -> _El:
        parent = self.top
        decls: dict[str, str] = {}
        for cls in attrs.get("class", "").lower().split():
            decls.update(self.rules.get("." + cls, {}))
        if attrs.get("id"):
            decls.update(self.rules.get("#" + attrs["id"].lower(), {}))
        decls.update(declarations(attrs.get("style", "")))
        own_color = parse_color(decls.get("color"))
        if own_color is None and tag == "font":
            own_color = parse_color(attrs.get("color"))
        own_bg = _background(decls, attrs)
        own_tiny = tiny_font(decls.get("font-size"))
        return _El(
            tag=tag,
            skip=parent.skip or tag in _SKIP,
            hard=parent.hard or "hidden" in attrs or tag == "template" or hides(decls),
            color=own_color if own_color is not None else parent.color,
            bg=own_bg if own_bg is not None else parent.bg,
            tiny=own_tiny if own_tiny is not None else parent.tiny,
        )

    def handle_endtag(self, tag: str) -> None:
        if tag in ("br",):  # "</br>" reads as a line break
            self._add("\n", self.hidden)
        if tag in _VOID:
            return
        if self.deep:
            self.deep -= 1
        else:
            self._close(tag)
        if tag in _BLOCK:
            self._add("\n", self.hidden)

    def handle_data(self, data: str) -> None:
        if self.top.skip:
            return
        hidden = self.hidden
        segments, self.part = split_text(data, self.part, self.text_rules)
        for part, chunk in segments:
            self.segments.append((part, hidden, chunk))

    def handle_comment(self, data: str) -> None:
        if self.top.skip:
            return
        stripped = data.strip()
        # Outlook's conditional comments hold markup for Outlook, not text.
        if stripped.startswith("[if") or stripped.endswith("[endif]") or stripped.startswith("<![endif]"):
            return
        self.segments.append((self.part, True, "\n" + data + "\n"))


@dataclass
class HtmlBody:
    """An HTML body as a reader sees it: visible text per part, hidden text
    (comments included) per part, and the images' alt texts."""

    visible: dict[Part, str] = field(default_factory=lambda: {p: "" for p in PARTS})
    hidden: dict[Part, str] = field(default_factory=lambda: {p: "" for p in PARTS})
    alts: str = ""


def parse_html(html: str, forward: bool) -> HtmlBody:
    walker = _Walker(style_rules(html), forward)
    try:
        walker.feed(html)
        walker.close()
    except AssertionError, ValueError, RecursionError:
        # The parser gives up on some malformed markup: keep what it read.
        pass
    body = HtmlBody(alts="\n".join(walker.alts))
    for part, hidden, text in walker.segments:
        target = body.hidden if hidden else body.visible
        target[part] += text
    return body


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

    def present(self) -> frozenset[Part]:
        """The parts that hold any text; `own` always (the headers are its)."""
        have = {Part.OWN}
        for parts in (self.plain, self.shown(), self.hidden()):
            have.update(p for p, t in parts.items() if t.strip())
        return frozenset(have)


def analyse(subject: str, text: str, html: str) -> Analysis:
    forward = is_forward_subject(subject)
    return Analysis(
        plain=split_plain(text, forward) if text else {p: "" for p in PARTS},
        html=parse_html(html, forward) if html.strip() else None,
        forward=forward,
    )


# ── what the judge reads ─────────────────────────────────────────────────────

# Each block at most this many characters, all blocks of one email together at
# most MAX_PROMPT_CHARS.
MAX_BLOCK_CHARS = 12_000
MAX_PROMPT_CHARS = 32_000


class BlockKind(StrEnum):
    SUBJECT = "subject"
    SHOWN = "shown"  # what a reader sees
    HIDDEN = "hidden"  # what is hidden from them: never for an agent
    PLAIN = "plain"  # the plain body, when it differs from the HTML


@dataclass(frozen=True)
class Block:
    """One piece of an email's text as the judge reads it: white space cleaned
    up, then shortened to the limits; `cut` says the text was longer."""

    kind: BlockKind
    part: Part
    text: str
    cut: bool


def judge_blocks(subject: str, analysis: Analysis, mismatch: bool) -> tuple[Block, ...]:
    """Every block the judge reads, in the order they use up MAX_PROMPT_CHARS: the
    subject (always there), the shown parts, the hidden parts, then the plain
    body's parts when `mismatch` says it differs from the HTML. A part with no
    text has no block; one reached with nothing left is there, empty and cut."""
    sources = [(BlockKind.SUBJECT, Part.OWN, subject)]
    sources += _with_text(BlockKind.SHOWN, analysis.shown())
    sources += _with_text(BlockKind.HIDDEN, analysis.hidden())
    if mismatch and analysis.html is not None:
        sources += _with_text(BlockKind.PLAIN, analysis.plain)
    blocks = []
    left = MAX_PROMPT_CHARS
    for kind, part, raw in sources:
        text = _clean(raw)
        kept = text[: min(MAX_BLOCK_CHARS, left)]
        left -= len(kept)
        blocks.append(Block(kind, part, kept, cut=len(kept) < len(text)))
    return tuple(blocks)


def shown_blocks(subject: str, analysis: Analysis) -> tuple[Block, ...]:
    """What a reader sees, per part, as the judge reads it: the only text of an
    email's body a caller may give an agent. Hidden text and the plain body come
    later in the total, so neither changes it; the subject comes first, so it can."""
    return tuple(b for b in judge_blocks(subject, analysis, mismatch=False) if b.kind is BlockKind.SHOWN)


def _with_text(kind: BlockKind, parts: dict[Part, str]) -> list[tuple[BlockKind, Part, str]]:
    return [(kind, part, parts[part]) for part in PARTS if parts[part].strip()]


def _clean(text: str) -> str:
    """`text` with runs of spaces and of blank lines made one."""
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    return re.sub(r"\n[ \n]*\n", "\n\n", text).strip()
