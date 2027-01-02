"""A page's visible text in parts (openspec sharepoint-read-only, D9)."""

import time

import pytest

from lollo_outlook.sharepoint_pages import MAX_PARTS, page_text, split

CONTROL = '<div data-sp-canvascontrol="" data-sp-canvasdataversion="1.0" data-sp-controldata="{&quot;id&quot;:&quot;SETTING&quot;}">'


def web_part(shown):
    """A web part as SharePoint keeps one in CanvasContent1."""
    return (
        f'{CONTROL}<div data-sp-webpart="" data-sp-webpartdataversion="1.4" data-sp-webpartdata="{{&quot;t&quot;:&quot;SETTING&quot;}}">'
        '<div data-sp-componentid="">c70391ea-0b10-4ee9-b2b4-006d3fcad0cd</div>'
        f'<div data-sp-htmlproperties=""><div data-sp-prop-name="title" data-sp-searchableplaintext="true">{shown}</div></div></div></div>'
    )


def text_part(html):
    return f'{CONTROL}<div data-sp-rte="">{html}</div></div>'


def test_what_a_reader_sees_and_nothing_else():
    got = page_text(
        "<div>"
        + text_part("<h2>Leave</h2><p>Ask  your\u202e manager.</p><!-- HIDDEN comment -->")
        + web_part("Quick links")
        + text_part('<p style="display:none">HIDDEN styled</p><p style="color:#fff">HIDDEN white</p><p>Then book it.</p>')
        + "<script>HIDDEN()</script><style>.HIDDEN{}</style></div>"
    )
    [text] = got.parts
    assert "HIDDEN" not in text and "SETTING" not in text and "c70391ea" not in text and "\u202e" not in text
    assert [line for line in text.split("\n") if line] == ["Leave", "Ask your manager.", "Quick links", "Then book it."]
    assert not got.cut


def test_the_parts_of_a_long_page_join_to_all_of_it():
    paragraphs = [f"Paragraph {i}: " + "word " * 60 + "end." for i in range(120)]
    got = page_text("".join(f"<p>{p}</p>" for p in paragraphs))
    whole = "\n\n".join(got.parts)
    assert len(whole) > 38_000 and len(got.parts) == 4 and not got.cut
    assert max(map(len, got.parts)) <= 12_000
    assert whole.split() == " ".join(paragraphs).split(), "every word, in order"
    # Cut only at the end of a paragraph.
    assert all(part.startswith("Paragraph") and part.endswith("end.") for part in got.parts)


@pytest.mark.parametrize(
    "text",
    ["a" * 50, "word " * 30, "line one\nline two\n" * 9, "\n\n".join(["p" * 7] * 12), "x" * 10, "", "\u00e9\U0001f600 " * 20],
)
def test_no_cut_loses_anything_but_white_space(text):
    parts = split(text.strip(), 10)
    assert "".join("".join(parts).split()) == "".join(text.split())
    assert all(0 < len(p) <= 10 for p in parts)


def test_an_empty_page_has_one_empty_part():
    for markup in ("", "<div></div>", text_part("<p>\u200b</p>".replace("\u200b", " ")), '<p hidden>HIDDEN</p>'):
        assert page_text(markup).parts == ("",)


def test_the_version_changes_with_the_text_only():
    one = page_text("<p>Plan</p>")
    assert page_text("<div><p>Plan</p><!-- x --></div>").version == one.version
    assert page_text("<p>Plan B</p>").version != one.version


def test_a_page_past_its_parts_says_its_end_is_missing():
    got = page_text("<p>" + "word " * 60_000 + "</p>")
    assert len(got.parts) == MAX_PARTS and got.cut
    assert page_text("<p>x</p>", cut=True).cut


@pytest.mark.parametrize("bad", ["<div" * 260_000, "<div data-sp-componentid " * 40_000, "<div data-sp-componentid>x" * 40_000, "<div data-sp-componentid>" + "x" * 1_000_000])
def test_a_page_made_to_be_slow_is_not(bad):
    started = time.monotonic()
    page_text(bad[: 1024 * 1024])
    assert time.monotonic() - started < 10
