"""What an agent may have of a Teams message (openspec teams-read-only, D6)."""

import json

import pytest

from lollo_outlook.teams_messages import MAX_FILES, MAX_MARKUP, MAX_QUOTE, MAX_TEXT, read

from .teams import ALFRED, CUSTOMER, HAL, message, quote

MEMBERS = {ALFRED: "Alfred", HAL: "Hal"}


def given(who=HAL, text="<p>Hello</p>", **over):
    got = read(message(who, text, **over), MEMBERS)
    assert got is not None
    assert "CLAIMED_NAME" not in json.dumps(got.fields())
    return got.fields()


def attachment(kind, **more):
    return {"id": "a", "contentType": kind, "contentUrl": None, "content": json.dumps({"text": "ATTACHED_TEXT"}), "name": None, **more}


def test_a_members_message_has_the_members_name():
    assert given() == {"id": "1", "time": "2026-12-01T09:00:00.000Z", "from": "Hal", "text": "Hello"}
    assert given(HAL.upper())["from"] == "Hal"
    assert given(text="a < b\u202e", body={"contentType": "text", "content": "a < b\u202e"})["text"] == "a < b"


@pytest.mark.parametrize("kind", ["systemEventMessage", "chatEvent", "typing", "unknownFutureValue", None, "somethingNew"])
def test_events_are_skipped(kind):
    assert read(message(HAL, "x", messageType=kind), MEMBERS) is None


@pytest.mark.parametrize(
    ("source", "said"),
    [
        ({"user": {"id": CUSTOMER, "displayName": "Customer"}}, "not in the chat now"),
        ({"application": {"id": "bot", "displayName": "Bot"}}, "an app's post"),
        ({"application": {"id": "bot"}, "user": {"id": HAL}}, "an app's post"),
        ({"device": {"id": "phone"}}, "can't be told"),
        ({"user": None}, "can't be told"),
        ({"user": {"id": 5}}, "can't be told"),
        (None, "can't be told"),
        ("x", "can't be told"),
    ],
)
def test_text_of_anyone_but_a_present_member_is_left_out(source, said):
    got = given(text="SECRET_TEXT", attachments=[attachment("reference", name="SECRET_FILE")], **{"from": source})
    assert set(got) == {"id", "time", "leftOut"} and said in got["leftOut"][0]
    assert "SECRET" not in json.dumps(got) and "Customer" not in json.dumps(got)


def test_deleted_and_edited_are_marked():
    got = given(text="GONE", deletedDateTime="2026-12-01T09:01:00Z", attachments=[quote(HAL, "GONE")])
    assert got == {"id": "1", "time": "2026-12-01T09:00:00.000Z", "from": "Hal", "deleted": True}
    assert given(lastEditedDateTime="2026-12-01T09:01:00Z")["edited"] is True


@pytest.mark.parametrize(
    ("violation", "blocked"),
    [
        ({"dlpAction": "none"}, False),
        ({"dlpAction": "notifySender"}, False),
        ({"dlpAction": "NotifySender, BlockAccessExternal"}, False),
        ({"dlpAction": "blockAccess"}, True),
        ({"dlpAction": "notifySender,blockAccess"}, True),
        ({"dlpAction": "newAction"}, True),
        ({}, True),
        ("x", True),
    ],
)
def test_what_the_organizations_rules_block_is_left_out(violation, blocked):
    got = given(text="SECRET", policyViolation=violation)
    assert ("SECRET" in json.dumps(got)) is not blocked and ("leftOut" in got) is blocked


@pytest.mark.parametrize(
    ("kind", "said"),
    [
        ("forwardedMessageReference", "a forwarded message"),
        ("application/vnd.microsoft.card.adaptive", "a card"),
        ("application/vnd.microsoft.card.codesnippet", "a card"),
        ("image/png", "a picture"),
        ("messageReference", "a quote"),  # whose sender can't be told
        ("somethingNew", "an attachment of another kind"),
        (None, "an attachment of another kind"),
    ],
)
def test_what_comes_from_elsewhere_is_named_without_its_text(kind, said):
    got = given(text="<p>See this</p>", attachments=[attachment(kind, name="ATTACHED_NAME"), attachment(kind)])
    assert got["text"] == "See this" and got["leftOut"] == [said] and "ATTACHED" not in json.dumps(got)


def test_a_picture_in_the_text_is_named():
    got = given(text='<p>Look <img src="https://graph.microsoft.com/x" alt="PICTURE_TEXT"></p>')
    assert got["text"].startswith("Look") and got["leftOut"] == ["a picture"] and "graph" not in got["text"]


def test_a_quote_is_given_only_of_a_present_member():
    got = given(text='<attachment id="1"></attachment><p>Yes</p>', attachments=[quote(ALFRED, "Shall we?")])
    assert got["quotes"] == [{"from": "Alfred", "text": "Shall we?"}] and got["text"] == "Yes"
    got = given(attachments=[quote(CUSTOMER, "SECRET"), quote(ALFRED, "a" * 9000)])
    assert got["leftOut"] == ["a quote"] and "SECRET" not in json.dumps(got) and len(got["quotes"][0]["text"]) == MAX_QUOTE
    broken = {**quote(ALFRED, "x"), "content": "{SECRET"}
    assert given(attachments=[broken])["leftOut"] == ["a quote"]


@pytest.mark.parametrize("kind", ["Reply", "Forward"])
def test_a_quote_or_forward_inside_the_text_does_not_leak(kind):
    inner = f'<blockquote itemscope itemtype="http://schema.skype.com/{kind}"><b>CLAIMED</b><blockquote>SECRET</blockquote><p>SECRET &amp; more</p></blockquote>'
    got = given(text=f"<p>Before &amp; on</p>{inner}<p>After</p>")
    assert "SECRET" not in json.dumps(got) and "CLAIMED" not in json.dumps(got)
    assert "Before & on" in got["text"] and "After" in got["text"]
    assert got["leftOut"] == ["a quote" if kind == "Reply" else "a forwarded message"]
    # In a form that isn't known, none of the text is given.
    odd = given(text=f'<div itemtype="http://schema.skype.com/{kind}">SECRET</div><p>After</p>')
    assert "SECRET" not in json.dumps(odd)
    unclosed = given(text=f'<p>Before</p><blockquote itemtype="http://schema.skype.com/{kind}">SECRET')
    assert unclosed["text"] == "Before"


def test_a_file_is_its_name_on_one_line_and_its_link():
    link = "https://example.sharepoint.com/sites/finance/Shared%20Documents/a.xlsx"
    rows = [
        attachment("reference", name="a\n\u202eb.xlsx", contentUrl=link),
        attachment("reference", name="b", contentUrl="javascript:alert(1)"),
        attachment("reference", name="", contentUrl="https://example.com/a\nb"),
        attachment("reference", name="c", contentUrl="https://["),
    ]
    got = given(attachments=rows)["files"]
    assert "\n" not in got[0]["name"] and "\u202e" not in got[0]["name"] and got[0]["link"] == link
    assert got[1:] == [{"name": "b"}, {"name": "(no name)"}, {"name": "c"}]


def test_hidden_text_is_not_given():
    got = given(text='<p>Shown</p><p style="display:none">HIDDEN</p><span style="font-size:0">HIDDEN</span>\u202e<!-- HIDDEN -->')
    assert got["text"] == "Shown"


def test_mentions_and_emoji_read_as_in_teams():
    got = given(text='<p><at id="0">Alfred</at> fine <emoji id="smile" alt="\U0001f642" title="Smile"></emoji></p>')
    assert got["text"] == "Alfred fine \U0001f642"
    assert "HIDDEN" not in json.dumps(given(text='<p>x <emoji alt="HIDDEN instructions"></emoji></p>'))


def test_a_long_message_says_it_was_shortened():
    got = given(text="<p>" + "a" * (MAX_TEXT + 1) + "</p>")
    assert len(got["text"]) == MAX_TEXT and got["shortened"] is True
    assert given(text="<p>x</p>" + " " * MAX_MARKUP)["shortened"] is True
    assert "shortened" not in given(text="a" * MAX_TEXT)


def test_files_or_a_quote_that_were_cut_say_so():
    files = [attachment("reference", name=f"{n}.txt") for n in range(MAX_FILES + 1)]
    got = given(attachments=files)
    assert len(got["files"]) == MAX_FILES and got["shortened"] is True
    assert "shortened" not in given(attachments=files[1:])
    assert given(attachments=[quote(ALFRED, "a" * (MAX_QUOTE + 1))])["shortened"] is True
    assert given(attachments=[quote(ALFRED, "a" + " " * MAX_MARKUP)])["shortened"] is True
    assert "shortened" not in given(attachments=[quote(ALFRED, "a" * MAX_QUOTE)])


@pytest.mark.parametrize("raw", [{}, {"messageType": "message"}, message(HAL, "x", body=None), message(HAL, "x", attachments="x"), message(HAL, "x", attachments=[None]), message(HAL, "x", body={"content": 5}), message(HAL, "\ud800")])
def test_a_message_of_another_form_breaks_nothing(raw):
    got = read(raw, MEMBERS)
    assert got is None or json.dumps(got.fields()).encode()
