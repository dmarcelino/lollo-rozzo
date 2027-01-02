"""Warnings for code that cannot work in an app's sandbox (mini-apps/agent-tools).

A text check of the version's HTML, run after a save is accepted: it never
refuses a save, and its sentences go only into the tool's result, never to the
store, a page or the logs. Each kind of problem gives one fixed sentence, in a
fixed order, however often it occurs; only an unknown `lollo.store` scope name,
cut short and cleaned, is quoted back, because naming it helps the agent fix it.
Patterns are narrow on purpose: a warning the agent learns to ignore helps no
one (design: mini-apps-agent-feedback, decision 1). Checks on code read only the
page's JavaScript (`code_of`); addresses, frames and the title read the whole
page. The check runs inside the service's event loop on text an agent wrote, so
every pattern takes linear time: no two `\\s*` with only optional parts between
them, and no scan to the end of the page that can start again from each tag."""

from __future__ import annotations

import re
from collections.abc import Sequence

from lollo_common.text import one_line

# Not part of a longer name or a method call (`x.confirm(`), but `window.alert(` counts.
_GLOBAL = r"(?<![\w$.])(?:window\s*\.\s*)?"

DIALOGS = re.compile(_GLOBAL + r"(?:alert|confirm|prompt)\s*\(")
NETWORK = re.compile(
    _GLOBAL + r"fetch\s*\(|\bXMLHttpRequest\b|\bnew\s+(?:WebSocket|EventSource)\b|\bsendBeacon\s*\("
)
OUTSIDE = re.compile(
    r"\b(?:src|href)\s*=\s*(?:[\"']\s*)?(?:https?:)?//|\burl\(\s*(?:[\"']\s*)?(?:https?:)?//|@import\b",
    re.IGNORECASE,
)
# In markup, an htm template (`href=${"mailto:" + x}`) or a script (`a.href = "mailto:..."`).
MAILTO = re.compile(r"\bhref\s*=\s*(?:\$\{\s*)?(?:[\"'`]\s*)?mailto:", re.IGNORECASE)
IFRAME = re.compile(r"<iframe\b", re.IGNORECASE)
STORAGE = re.compile(r"\b(?:localStorage|sessionStorage)\b|\bdocument\s*\.\s*cookie\b")
TITLE = re.compile(r"<title\b", re.IGNORECASE)
PREACT = re.compile(r"\bhtmPreact\b")
CHART = re.compile(r"\bnew\s+Chart\s*\(|\bChart\s*\.\s*(?:register|defaults|getChart|registry)\b")
SCOPE = re.compile(r"\blollo\s*\.\s*store\s*\(\s*([\"'`])(.*?)\1", re.DOTALL)

SCOPES = ("shared", "mine", "each")
MAX_SCOPE_NAME = 32
MAX_SCOPES_NAMED = 3

SAY_DIALOGS = (
    "alert(), confirm() and prompt() do nothing in an app's sandbox (confirm returns false), so the person never "
    "sees the message or the question: show it in the page instead."
)
SAY_NETWORK = (
    "An app has no network: fetch, XMLHttpRequest, WebSocket, EventSource and sendBeacon are blocked. Keep data "
    "with lollo.store(...)."
)
SAY_OUTSIDE = (
    "The file names an outside address (in src, href, url() or @import): outside files never load, and following "
    "a link closes the app. Put scripts and styles inline, use the preact or chart library, and draw images or use "
    "data: URLs."
)
SAY_MAILTO = "A mailto: link opens no email, and following one closes the app: show the address as text the person can select."
SAY_IFRAME = "<iframe> is blocked in an app: draw that content in the page instead."
SAY_STORAGE = (
    'localStorage, sessionStorage and document.cookie throw in an app\'s sandbox: keep data with lollo.store("mine") '
    'or lollo.store("shared").'
)
SAY_TITLE = "The file has no <title>: add one in <head>."
SAY_PREACT = 'The code uses htmPreact but libraries does not name "preact": add "preact" to libraries.'
SAY_CHART = 'The code uses Chart but libraries does not name "chart": add "chart" to libraries.'


# An unfinished tag or element takes the rest of the page, with an empty body: it never runs.
SCRIPT = re.compile(r"<script\b([^>]*)(?:>(?:(.*?)</script\s*>|.*)|\Z)", re.IGNORECASE | re.DOTALL)
SCRIPT_TYPE = re.compile(r"(?<![\w-])type\s*=\s*[\"']?\s*([^\"'\s>]*)", re.IGNORECASE)
HANDLER = re.compile(r"\son[a-z]+\s*=\s*(?:\"([^\"]*)\"|'([^']*)')", re.IGNORECASE)
JS_TYPES = ("", "module", "text/javascript", "application/javascript", "text/ecmascript", "application/ecmascript")
_FUNCTION = re.compile(r"\bfunction\s*\*?\s*$")
_SCAN = 500


def code_of(html: str) -> str:
    """The page's JavaScript: the bodies of its JavaScript `<script>` elements
    (not JSON or templates) and its `on*` attribute values. Text, styles and
    other markup are left out, so prose that mentions `confirm (...)` or
    `localStorage` gives no warning."""
    parts: list[str] = []
    for attrs, body in SCRIPT.findall(html):
        kind = SCRIPT_TYPE.search(attrs)
        if (kind.group(1).lower() if kind else "") in JS_TYPES:
            parts.append(body)
    parts += [a or b for a, b in HANDLER.findall(html)]
    return "\n;\n".join(parts)


def _defines(code: str, start: int, open_paren: int) -> bool:
    """True when the name matched at `start` is being defined, not called:
    `function confirm(...)`, or a method `confirm(...) {` in an object or class."""
    if _FUNCTION.search(code, max(0, start - 20), start):
        return True
    depth, i, quote = 1, open_paren + 1, ""
    end = min(len(code), open_paren + _SCAN)
    while i < end and depth:
        c = code[i]
        if quote:
            if c == "\\":
                i += 1
            elif c == quote:
                quote = ""
        elif c in "\"'`":
            quote = c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        i += 1
    if depth:
        return False
    rest = code[i : i + 40].lstrip()
    return rest.startswith("{")


def _calls(pattern: re.Pattern[str], code: str) -> bool:
    """True when `pattern` matches a call somewhere, not only definitions of
    the app's own function or method of that name."""
    for m in pattern.finditer(code):
        paren = code.rfind("(", m.start(), m.end())
        if paren < 0 or not _defines(code, m.start(), paren):
            return True
    return False


def _scope_warning(code: str) -> str | None:
    unknown: list[str] = []
    for m in SCOPE.finditer(code):
        name = m.group(2)
        if name in SCOPES:
            continue
        shown = one_line(name, MAX_SCOPE_NAME)
        if shown not in unknown:
            unknown.append(shown)
    if not unknown:
        return None
    named = ", ".join(f'lollo.store("{n}")' for n in unknown[:MAX_SCOPES_NAMED])
    more = " and others" if len(unknown) > MAX_SCOPES_NAMED else ""
    return f'{named}{more} names a scope that does not exist: the scopes are "shared", "mine" and "each".'


def warnings(html: str, libraries: Sequence[str]) -> list[str]:
    """One sentence per kind of problem found in `html`, in a fixed order; [] when none."""
    out: list[str] = []
    code = code_of(html)
    if _calls(DIALOGS, code):
        out.append(SAY_DIALOGS)
    if _calls(NETWORK, code):
        out.append(SAY_NETWORK)
    if OUTSIDE.search(html):
        out.append(SAY_OUTSIDE)
    if MAILTO.search(html):
        out.append(SAY_MAILTO)
    if IFRAME.search(html):
        out.append(SAY_IFRAME)
    if STORAGE.search(code):
        out.append(SAY_STORAGE)
    if not TITLE.search(html):
        out.append(SAY_TITLE)
    if PREACT.search(code) and "preact" not in libraries:
        out.append(SAY_PREACT)
    if CHART.search(code) and "chart" not in libraries:
        out.append(SAY_CHART)
    scope = _scope_warning(code)
    if scope:
        out.append(scope)
    return out
