"""From an agent's text to the HTML of a Teams message (openspec teams-self-messages, D3 to
D5, spec teams-self-messages)."""

import random
import re
import time
from html.parser import HTMLParser

import pytest

from lollo_outlook import teams_format
from lollo_outlook.teams_format import MAX_HTML, MAX_TEXT, BadText, message, seen

FIRST = "<p><em>from Lucius:</em>"
TAGS = {"p", "br", "strong", "em", "s", "ul", "ol", "li", "blockquote", "code", "pre", "a"}


def link(address):
    return f'<a href="{address}">{address}</a>'


def of(text):
    """The message's HTML after its first line; a paragraph starts right below the name."""
    whole = message("Lucius", text)
    assert whole.startswith(FIRST)
    rest = whole.removeprefix(FIRST)
    return "<p>" + rest.removeprefix("<br>") if rest.startswith("<br>") else rest.removeprefix("</p>")


class Reader(HTMLParser):
    """What a strict reader makes of a message: it fails on any tag, attribute or nesting that
    must not be there, and keeps the text and where each link leads."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.open, self.text, self.links = [], "", []

    def handle_starttag(self, tag, attrs):
        assert tag in TAGS and [name for name, _ in attrs] == (["href"] if tag == "a" else []), (tag, attrs)
        if tag == "br":
            self.text += "\n"
            return
        assert not (tag == "a" and "a" in self.open)
        self.open.append(tag)
        if tag == "a":
            self.links.append([attrs[0][1], ""])

    def handle_endtag(self, tag):
        assert self.open.pop() == tag

    def handle_data(self, data):
        self.text += data
        if "a" in self.open:
            self.links[-1][1] += data

    def handle_comment(self, data):
        raise AssertionError(data)

    handle_decl = handle_pi = unknown_decl = handle_comment


def read(markup):
    reader = Reader()
    reader.feed(markup)
    reader.close()
    assert reader.open == []
    for address, shown in reader.links:
        assert address == shown and re.fullmatch(r"https?://[!-~]+", address, re.IGNORECASE)
    return reader


# -- styles -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "markup"),
    [
        ("Remember to buy the **milk**", "<p>Remember to buy the <strong>milk</strong></p>"),
        ("*a* _b_ __c__ ~~d~~ ***e***", "<p><em>a</em> <em>b</em> <strong>c</strong> <s>d</s> <em><strong>e</strong></em></p>"),
        ("one\ntwo\n\nthree", "<p>one<br>two</p><p>three</p>"),
        ("one\r\ntwo\u2028three", "<p>one<br>two<br>three</p>"),
        ("Hi\n\n- a\n- b **c**\n  - d", "<p>Hi</p><ul><li>a</li><li>b <strong>c</strong><ul><li>d</li></ul></li></ul>"),
        ("1. a\n2. b", "<ol><li>a</li><li>b</li></ol>"),
        ("- a\n\n- b", "<ul><li><p>a</p></li><li><p>b</p></li></ul>"),
        ("> a\n> b", "<blockquote><p>a<br>b</p></blockquote>"),
        ("run `rm *x*` now", "<p>run <code>rm *x*</code> now</p>"),
        ("```python\nif a < b:\n    *go*\n```", "<pre><code>if a &lt; b:\n    *go*</code></pre>"),
        ("    four spaces", "<pre><code>four spaces</code></pre>"),
        ("snake_case_name 2 * 3 * 4", "<p>snake_case_name 2 * 3 * 4</p>"),
        (r"\*not bold\*", "<p>*not bold*</p>"),
    ],
)
def test_each_style(text, markup):
    assert of(text) == markup
    read(message("Lucius", text))


@pytest.mark.parametrize(
    ("text", "markup"),
    [
        ("# Title", "<p># Title</p>"),
        ("Title\n===", "<p>Title<br>===</p>"),
        ("a\n\n---\n\nb", "<p>a</p><p>---</p><p>b</p>"),
        ("| a | b |\n|---|---|", "<p>| a | b |<br>|---|---|</p>"),
        ("- [ ] milk", "<ul><li>[ ] milk</li></ul>"),
        ("a &amp; b &#8203; &copy;", "<p>a &amp;amp; b &amp;#8203; &amp;copy;</p>"),
        ("[a][1] and [b]\n\n[1]: x", "<p>[a][1] and [b]</p><p>[1]: x</p>"),
        ("[]()", "<p>[]()</p>"),
        ("~~~ bring the papers\nx\n~~~", "<pre><code>bring the papers\nx</code></pre>"),
        # A list can't start at another number here, so its numbers are written out.
        ("3. c\n4. d", "<p>3. c</p><p>4. d</p>"),
        ("2026. A good year", "<p>2026. A good year</p>"),
        ("3. ```\n   x\n   ```\n4.\n5. - y", "<p>3.</p><pre><code>x</code></pre><p>4.</p><p>5.</p><ul><li>y</li></ul>"),
    ],
)
def test_anything_else_is_shown_as_typed(text, markup):
    assert of(text) == markup
    read(message("Lucius", text))


@pytest.mark.parametrize(
    "typed",
    [
        '<span style="font-size:0">hidden</span>', '<img src="https://example.com/x">'.replace("https://example.com/x", "x"),
        "<script>alert(1)</script>", "<!-- hidden -->", '<at id="0">Hal</at>', "@Hal", "<b>x</b>", "<div>\nx\n</div>", "&lt;b&gt;",
    ],
)  # fmt: skip
def test_html_and_mentions_are_text(typed):
    reader = read(message("Lucius", typed))
    assert reader.text == f"from Lucius:\n{typed}" and not reader.links


# -- the first line ------------------------------------------------------------------


def test_the_first_line_says_who_it_is_from():
    assert message("Lucius", "Hi") == "<p><em>from Lucius:</em><br>Hi</p>"
    assert message("Lucius", "- a") == "<p><em>from Lucius:</em></p><ul><li>a</li></ul>"


@pytest.mark.parametrize(
    ("name", "shown"),
    [
        ("<b>Lucius</b>", "&lt;b&gt;Lucius&lt;/b&gt;"), ("**Lucius**", "**Lucius**"), ("Lucius\nand **me**", "Lucius and **me**"), ("  Lucius  ", "Lucius"),
        ("L\u200buci\u202eus", "Lucius"), ("[Lucius](https://example.com)", "[Lucius](https://example.com)"), ("x" * 80, "x" * 80),
        ("x" * 81, "x" * 77 + "..."),
    ],
)  # fmt: skip
def test_a_name_is_one_line_as_typed(name, shown):
    assert message(name, "Hi") == f"<p><em>from {shown}:</em><br>Hi</p>"


@pytest.mark.parametrize("name", ["", "   ", "\n", "\u200b\u200d\u2060", "\u202e", None, 5])
def test_a_name_is_needed(name):
    with pytest.raises(BadText, match="your own name"):
        message(name, "Hi")


# -- links ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "markup"),
    [
        ("[invoice](https://example.com/x)", f"invoice ({link('https://example.com/x')})"),
        ("[**in**voice](http://example.com)", f"<strong>in</strong>voice ({link('http://example.com')})"),
        ("[https://example.com](https://example.org/x)", f"https://example.com ({link('https://example.org/x')})"),
        ("[https://example.com/x](https://example.com/x)", link("https://example.com/x")),
        ("<https://example.com/x>", link("https://example.com/x")),
        ("[](https://example.com)", link("https://example.com")),
        ('[a](https://example.com "said &amp; done")', f"a ({link('https://example.com')} &quot;said &amp; done&quot;)"),
        ("![cat](https://example.com/c.png)", f"cat ({link('https://example.com/c.png')})"),
        ("[![cat](https://example.com/c)](https://example.org)", f"cat (https://example.com/c) ({link('https://example.org')})"),
        ("see https://example.com/a?b=1&c=2.", f"see {link('https://example.com/a?b=1&amp;c=2')}."),
        ("https://example.com/__init__.py", link("https://example.com/__init__.py")),
        ("(https://example.com/a_(b)), then", f"({link('https://example.com/a_(b)')}), then"),
        ("**https://example.com/x**: y", f"<strong>{link('https://example.com/x')}</strong>: y"),
        ("“https://example.com”", f"“{link('https://example.com')}”"),
        ("[see https://example.com](https://example.org)", f"see https://example.com ({link('https://example.org')})"),
        ("[a <https://example.com>](https://example.org) b", f"a https://example.com ({link('https://example.org')}) b"),
        ("[<hal@example.com>](https://example.org)", f"&lt;hal@example.com&gt; ({link('https://example.org')})"),
        ("`https://example.com`", "<code>https://example.com</code>"),
        ("https://hal@example.com:/?#", link("https://hal@example.com:/?#")),
        # A dash or an ellipsis right behind it is the text's, never part of another host.
        ("https://example.com\u2014see the log", f"{link('https://example.com')}\u2014see the log"),
        ("https://example.com\u2013 https://example.com/x\u2026", f"{link('https://example.com')}\u2013 {link('https://example.com/x')}\u2026"),
        # Brackets are the address's when both halves are in it.
        ("https://example.com/t?f[status]=open&p=2.", f"{link('https://example.com/t?f[status]=open&amp;p=2')}."),
        ("https://example.com/{id}/x", link("https://example.com/{id}/x")),
        ("[https://example.com/a]", f"[{link('https://example.com/a')}]"),
        ("{https://example.com/a[1]}", f"{{{link('https://example.com/a[1]')}}}"),
        ("https://example.com/a[1", f"{link('https://example.com/a')}[1"),
        ("https://example.com/a[{]}", f"{link('https://example.com/a')}[{{]}}"),
        ("[see https://example.com/a[1] now](https://example.org)", f"see https://example.com/a[1] now ({link('https://example.org')})"),
        ("[https://example.com/a[1]](https://example.org)", f"https://example.com/a[1] ({link('https://example.org')})"),
        # In the one form that is shown and opened: a letter that only looks like another shows.
        ("https://ex\u0430mple.com/é", link("https://xn--exmple-4nf.com/%C3%A9")),
        ("[a](https://example.com/&#8238;x)", f"a ({link('https://example.com/x')})"),
    ],
)
def test_a_link_shows_the_address_it_opens(text, markup):
    assert of(text) == f"<p>{markup}</p>"
    read(message("Lucius", text))


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("[open](javascript:alert(1))", "open (javascript:alert(1))"), ("[open](file:///x)", "open (file:///x)"),
        ("[open](data:text/html,x)", "open (data:text/html,x)"), ("[open](/x)", "open (/x)"), ("[open](//example.com)", "open (//example.com)"),
        ("[open](mailto:hal@example.com)", "open (mailto:hal@example.com)"), ("<hal@example.com>", "<hal@example.com>"),
        ("<javascript:alert(1)>", "<javascript:alert(1)>"), ("[open](https://)", "open (https://)"), ("xhttps://example.com", "xhttps://example.com"),
        ("https://", "https://"), ("http://@Hal#", "http://@Hal#"), ("http://example.com:99999", "http://example.com:99999"), ("ftp://example.com", "ftp://example.com"),
        ("[open](https:example.com)", "open (https:example.com)"), ("[open](&#106;avascript:x)", "open (javascript:x)"),
    ],
)  # fmt: skip
def test_no_other_address_is_a_link(text, shown):
    reader = read(message("Lucius", text))
    assert reader.links == [] and reader.text == f"from Lucius:\n{shown}"


# -- what can't be seen --------------------------------------------------------------


def test_characters_that_can_not_be_seen_are_taken_out():
    hidden = "\u200b\u200c\u200d\u200e\u200f\u202a\u202e\u2060\u2066\ufeff\u00ad\u3164\U000e0041\U000e0101\ue000\x00\x07\x85"
    assert of(f"a{hidden.replace(chr(0x85), '')}b") == "<p>ab</p>"
    assert of("milk\u202eklim\u202c") == "<p>milkklim</p>"
    # What changes how a text looks stays: joined emoji, Persian, a flag, a keycap. One at a time.
    for kept in ("\U0001f469\u200d\U0001f4bb", "\u2764\ufe0f\u200d\U0001f525", "\u0645\u06cc\u200c\u062e", "1\ufe0f\u20e3",
                 "\U0001f3f4\U000e0067\U000e0062\U000e0065\U000e006e\U000e0067\U000e007f"):  # fmt: skip
        assert seen(kept) == kept
    assert seen("\u0645\u200c\u200d\u200c\u062e") == "\u0645\u062e" and seen("a\ufe0f\ufe0eb") == "ab"
    assert seen("\u2764\ufe0f\ufe0e\ufe0f") == "\u2764\ufe0f" and seen("\ud800") == "\ufffd"


# -- limits ---------------------------------------------------------------------------


@pytest.mark.parametrize("text", ["", " \n ", "\u200b\u2060", "> ", "- ", "```\n```", None, 5])
def test_an_empty_text_is_refused(text):
    with pytest.raises(BadText, match="empty"):
        message("Lucius", text)


def test_a_text_too_long_is_refused_and_never_cut():
    assert read(message("Lucius", "x" * MAX_TEXT)).text.endswith("x" * MAX_TEXT)
    with pytest.raises(BadText, match="8,001 characters, and at most 8,000"):
        message("Lucius", "x" * (MAX_TEXT + 1))
    assert message("Lucius", "x" * MAX_TEXT + "\u200b" * 50), "what can't be seen doesn't count"
    most = (MAX_HTML - len(message("Lucius", "x")) + 1) // 5
    assert len(message("Lucius", "&" * most)) <= MAX_HTML
    with pytest.raises(BadText, match="24 KB"):
        message("Lucius", "&" * (most + 1))


def test_what_is_nested_too_deep_is_refused_not_left_out():
    """The parser leaves out what is past its limit without a word."""
    assert "deep" in message("Lucius", "> " * 19 + "deep")
    assert "deep" in message("Lucius", "- " * 9 + "deep")
    for mark, first in (("> ", 20), ("- ", 10), ("1. > ", 7)):
        for depth in (first, first + 1, 40):
            with pytest.raises(BadText, match="inside one another"):
                message("Lucius", mark * depth + "deep")
    # Just below, whatever the mix, every word is there or the text is refused.
    for depth in range(1, 25):
        for mark in ("> - ", "- > ", "1. - ", "> > - "):
            try:
                assert "deep" in message("Lucius", mark * depth + "deep")
            except BadText:
                assert depth > 4


@pytest.mark.parametrize(
    "piece", ["*a ", "[", "![[", ">", "[a](", "_a__b", "**a *b ", "<", "- ", "`" * 3, "http://", "[http://a", "http://a[", "http://{", "http://a[]", "~~a~", "\\", "(((", "|", "&#x"]
)
def test_no_text_takes_long(piece):
    started = time.monotonic()
    try:
        read(message("Lucius", (piece * MAX_TEXT)[:MAX_TEXT]))
    except BadText:
        pass
    assert time.monotonic() - started < 2


# -- whatever an agent sends -------------------------------------------------------------

PIECES = [
    "**", "*", "_", "__", "~~", "`", "```", "\n", "\n\n", "    ", "- ", "1. ", "3. ", "> ", "# ", "---", "| ", "[", "](", ")", "![", "<", ">", '"',
    "https://example.com", "http://", "https://example.org/a_b", "javascript:", "://", " two words ", " ", "\\", "&amp;", "&#8203;", "&", "\u200d", "\u202e",
    '<a href="x">', "</p>", "<at id='0'>", "\U0001f469", "é", "\u0645", "\t", "(", " @Hal ", "~~~", "\ufe0f", "]", ":", "=", "\r",
]  # fmt: skip


def test_nothing_but_the_known_tags_comes_out_of_any_text():
    chance, sent = random.Random(20261229), 0
    for _ in range(4000):
        text = "".join(chance.choices(PIECES, k=chance.randint(1, 40)))
        name = "".join(chance.choices(PIECES, k=3))
        try:
            markup = message(name, text)
        except BadText:
            continue
        sent += 1
        reader = read(markup)
        assert markup.startswith("<p><em>from ") and reader.text == seen(reader.text)
        # What an agent typed is there to be read. A word of its own after a code block's fence would
        # be its language, and only that is left out.
        assert reader.text.count("two words") >= text.count("two words") and reader.text.count("@Hal") >= text.count("@Hal"), text
    assert sent > 3000


def test_a_token_it_does_not_know_is_text(monkeypatch):
    """An update of the parser can add nothing but text."""
    monkeypatch.setattr(teams_format, "_PARSER", teams_format.MarkdownIt("commonmark", {"html": True}))
    for text in ("# <b>x</b>", "<div onclick='x'>y</div>", "a <i>b</i>"):
        read(message("Lucius", text))
