"""The save warnings (mini-apps/agent-tools: saves report code that cannot work in the sandbox)."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from lollo_mini_apps import lint

# The skill's worked example. `tests/run-sidecar.sh mini-apps` mounts
# agent-skills/mini-apps/ at /agent-skills/mini-apps, which is this path inside
# the test image; from a clone it is the repository's own folder.
EXAMPLE = Path(__file__).resolve().parents[2] / "agent-skills" / "mini-apps" / "examples" / "rsvp.html"

HEAD = "<!doctype html><html><head><title>t</title></head><body>"
TAIL = "</body></html>"


def page(body: str, head: str = HEAD) -> str:
    return head + body + TAIL


def script(code: str) -> str:
    return page(f"<script>{code}</script>")


def test_a_clean_file_gives_no_warnings():
    html = script(
        'const s = lollo.store("shared"); const m = lollo.store(\'mine\'); const e = lollo.store("each");'
        "document.getElementById('x').textContent = 'ok';"
        "function confirm (x) { return x; } store.confirm(1); myalert(); this.prompt(); async function fetch(){}"
        "obj.fetch(); const url = 'data:image/png;base64,AA'; const svg = 'http://www.w3.org/2000/svg';"
    ) + '<img src="data:image/png;base64,AA"><a href="#top">top</a><p>Chart.js is not used here.</p>'
    assert lint.warnings(html, []) == []


@pytest.mark.parametrize(
    "code",
    ["alert('x')", "confirm ('sure?')", "window.prompt('name')", "if(!confirm('Apagar?'))return;"],
)
def test_dialogs(code):
    assert lint.warnings(script(code), []) == [lint.SAY_DIALOGS]


def test_dialogs_in_an_event_handler_attribute():
    assert lint.warnings(page('<button onclick="alert(1)">x</button>'), []) == [lint.SAY_DIALOGS]


@pytest.mark.parametrize(
    "code",
    [
        "fetch('/api')",
        "window.fetch(u)",
        "new XMLHttpRequest()",
        "new WebSocket('wss://x')",
        "new  EventSource(u)",
        "navigator.sendBeacon(u, d)",
    ],
)
def test_network(code):
    assert lint.warnings(script(code), []) == [lint.SAY_NETWORK]


@pytest.mark.parametrize(
    "html",
    [
        page('<script src="https://cdn.example.com/lib.js"></script>'),
        page("<img src=//cdn.example.com/a.png>"),
        page('<a href="http://example.com/">site</a>'),
        page("<style>body{background:url('https://example.com/bg.png')}</style>"),
        page("<style>@import 'x.css';</style>"),
        script("img.src = 'https://example.com/a.png'"),
    ],
)
def test_outside_addresses(html):
    assert lint.warnings(html, []) == [lint.SAY_OUTSIDE]


@pytest.mark.parametrize(
    "html",
    [
        page('<a href="mailto:hal@example.com">Hal</a>'),
        page("<a href='mailto:hal@example.com'>Hal</a>"),
        page("<a href=mailto:hal@example.com>Hal</a>"),
        page('<A HREF = "MAILTO:hal@example.com">Hal</A>'),
        script('html`<a href=${"mailto:" + person.email}>${person.email}</a>`'),
        script("html`<a href=${`mailto:${email}`}>write</a>`"),
        script("a.href = 'mailto:' + email"),
        page('<a href="mailto:hal@example.com">Hal</a><a href="mailto:lucius@example.com">Lucius</a>'),
    ],
)
def test_mailto_links(html):
    assert lint.warnings(html, []) == [lint.SAY_MAILTO]


def test_an_address_as_text_gives_no_warning():
    html = page("<p>Write to hal@example.com (no mailto: link here)</p><script>const kind = 'mailto:';</script>")
    assert lint.warnings(html, []) == []


def test_iframe():
    assert lint.warnings(page("<IFRAME></iframe>"), []) == [lint.SAY_IFRAME]


@pytest.mark.parametrize("code", ["localStorage.getItem('a')", "sessionStorage.x = 1", "document.cookie"])
def test_storage(code):
    assert lint.warnings(script(code), []) == [lint.SAY_STORAGE]


def test_no_title():
    html = "<!doctype html><html><head></head><body><p>hi</p></body></html>"
    assert lint.warnings(html, []) == [lint.SAY_TITLE]


def test_libraries_used_without_being_named():
    preact = script("const {html, render} = htmPreact;")
    chart = script("new Chart(ctx, cfg); Chart.register();")
    assert lint.warnings(preact, []) == [lint.SAY_PREACT]
    assert lint.warnings(preact, ["preact"]) == []
    assert lint.warnings(chart, ["preact"]) == [lint.SAY_CHART]
    assert lint.warnings(chart, ["chart"]) == []


def test_an_unknown_scope_is_named():
    out = lint.warnings(script('lollo.store("everyone").list("a"); lollo.store(`everyone`);'), [])
    assert out == [
        'lollo.store("everyone") names a scope that does not exist: the scopes are "shared", "mine" and "each".'
    ]


def test_a_computed_scope_is_not_checked():
    assert lint.warnings(script("const name = 'x'; lollo.store(name);"), []) == []


def test_scope_names_are_cut_cleaned_and_limited():
    long = "a" * 80
    code = f'lollo.store("{long}"); lollo.store("b\u202e"); lollo.store("c"); lollo.store("d")'
    out = lint.warnings(script(code), [])
    assert len(out) == 1
    named = out[0]
    assert "a" * 40 not in named and "..." in named
    assert "\u202e" not in named and 'lollo.store("b")' in named  # cleaned of the override
    assert "and others" in named and 'lollo.store("d")' not in named


def test_a_repeated_problem_gives_one_warning():
    assert lint.warnings(script("alert(1); alert(2); confirm(3);"), []) == [lint.SAY_DIALOGS]


def test_warnings_come_in_a_fixed_order():
    html = (
        "<html><head></head><body><iframe></iframe>"
        "<script>lollo.store('x'); localStorage; fetch(u); alert(1); htmPreact</script>"
    )
    out = lint.warnings(html, [])
    assert out[:6] == [
        lint.SAY_DIALOGS,
        lint.SAY_NETWORK,
        lint.SAY_IFRAME,
        lint.SAY_STORAGE,
        lint.SAY_TITLE,
        lint.SAY_PREACT,
    ]
    assert out[6].startswith('lollo.store("x")')


def test_the_skills_example_gives_no_warnings():
    # mini-apps/agent-tools: the skill's worked example, saved unchanged, gives none.
    assert lint.warnings(EXAMPLE.read_text(encoding="utf-8"), []) == []


def test_prose_and_markup_give_no_code_warnings():
    html = page(
        "<p>Tap to confirm (you can change it later). Nothing is kept in localStorage; "
        "no fetch (ever), no alert( either.</p><style>.alert { color: red }</style>"
        '<script type="application/json">{"q": "confirm(1)", "store": "localStorage"}</script>'
    )
    assert lint.warnings(html, []) == []


@pytest.mark.parametrize(
    "code",
    [
        "const ui = { confirm(q) { return q; } }; ui.confirm('Delete?');",
        "class Dialog { prompt(text, fallback = f(1)) { return text; } }",
        "const api = { async fetch(path) { return path; } };",
        "function* confirm(x) { yield x; }",
        "const o = { alert(m = ')') { return m; } };",
    ],
)
def test_the_apps_own_methods_are_not_the_browsers(code):
    assert lint.warnings(script(code), []) == []


@pytest.mark.parametrize("code", ["if (confirm('Sure?')) { go(); }", "confirm(x)\n;{ y(); }", "alert(f(a, (b)))"])
def test_a_call_is_still_a_call(code):
    assert lint.warnings(script(code), []) == [lint.SAY_DIALOGS]


def test_a_module_script_and_a_handler_are_code():
    assert lint.warnings(page('<script type="module">fetch("/x")</script>'), []) == [lint.SAY_NETWORK]
    assert lint.warnings(page("<div onclick='localStorage.x = 1'></div>"), []) == [lint.SAY_STORAGE]


@pytest.mark.parametrize(
    "html",
    [
        "href=" + " " * 100_000,
        "href=${" + " " * 100_000,
        "src=" + " " * 100_000,
        "url(" + " " * 100_000,
        "<script>" * 12_500,
        "<script " * 12_500,
    ],
    ids=["href", "href-template", "src", "url", "unclosed-scripts", "unclosed-tags"],
)
def test_hostile_text_does_not_hold_up_the_service(html):
    """The check runs in the event loop: a pattern that backtracks would stop every
    app and page while it runs. Linear patterns need about 10 ms here, quadratic
    ones from 2 s to over a minute."""
    start = time.perf_counter()
    lint.warnings(html, [])
    assert time.perf_counter() - start < 1


def test_an_unfinished_script_is_not_code():
    assert lint.warnings(page("<script>confirm(1)"), []) == []
    assert lint.warnings(page("<script>confirm(1)</script><script>fetch(1)"), []) == [lint.SAY_DIALOGS]
