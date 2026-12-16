"""The mail screen's request for a Graph item (design D1, D4, D8)."""

import pytest
from lollo_common.mailscreen import MAX_REQUEST_BODY, MAX_SUBJECT, MAX_TEXT, Attachment

from lollo_outlook import screening
from lollo_outlook.screening import event_request, message_request, readable, task_request


def person(address):
    return {"emailAddress": {"name": "Hal", "address": address}}


def message(**over):
    return {
        "id": "m1",
        "subject": "Lunch",
        "from": person("Hal@Example.com"),
        "replyTo": [],
        "body": {"contentType": "html", "content": "<p>Friday?</p>"},
        **over,
    }


def test_an_html_message():
    pdf = {"name": "menu.pdf", "contentType": "application/pdf"}
    req = message_request(message(replyTo=[person("other@example.com")]), [pdf])
    assert (req.sender, req.reply_to, req.subject) == ("hal@example.com", "other@example.com", "Lunch")
    assert (req.html, req.text, req.cut) == ("<p>Friday?</p>", "", False)
    assert req.attachments == (Attachment("menu.pdf", "application/pdf"),)
    assert (req.sender_verified, req.own_part_trusted) == (False, False)


def test_a_plain_message():
    req = message_request(message(body={"contentType": "Text", "content": "Friday?"}), verified=True, trusted=True)
    assert (req.html, req.text) == ("", "Friday?")
    assert (req.sender_verified, req.own_part_trusted) == (True, True)


def test_a_body_longer_than_a_request_holds_is_cut():
    req = message_request(message(body={"contentType": "html", "content": "<p>" + "a " * MAX_TEXT + "LAST</p>"}))
    assert req.cut and len(req.html) == MAX_TEXT
    out = readable(req)
    assert out.shortened and "LAST" not in out.own


def test_a_body_of_wide_characters_fits_a_request():
    req = message_request(message(body={"contentType": "text", "content": "\U0001f600" * MAX_TEXT}))
    assert req.cut and len(req.to_body()) <= MAX_REQUEST_BODY


@pytest.mark.parametrize(
    "value",
    [
        None,
        {},
        {"emailAddress": None},
        person(None),
        person("/o=org/cn=hal"),
        person("read this: a@example.com"),
        person("a" * 400 + "@example.com"),
    ],
)
def test_an_address_that_cannot_be_read_is_sent_as_none(value):
    req = message_request(message(**{"from": value, "replyTo": [value]}))
    assert (req.sender, req.reply_to) == ("", "")


def test_odd_values_make_an_empty_request_and_never_raise():
    req = message_request({"subject": 7, "body": "text", "from": "x", "replyTo": "y"}, [{"name": None}] * 30)
    assert (req.subject, req.text, req.html) == ("", "", "")
    assert len(req.attachments) == 20
    assert message_request(message(subject="x" * 5000)).subject == "x" * MAX_SUBJECT
    assert message_request(message(subject="a\ud800b")).subject == "a�b"


def test_a_message_that_makes_no_request_is_reported(monkeypatch):
    def refuse(**kw):
        raise screening.ScreenError("no")

    monkeypatch.setattr(screening, "ScreenRequest", refuse)
    req = message_request(message())
    assert req is None
    assert (readable(req).own, readable(req).note) == ("", screening.UNREADABLE)


def test_an_event_has_no_sender_and_carries_its_location():
    event = {"subject": "Standup", "organizer": person("hal@example.com"), "location": {"displayName": "Room\n1"}}
    req = event_request(event)
    assert (req.sender, req.reply_to) == ("", "")
    assert req.subject == "Standup\nLocation: Room 1"
    assert (readable(req, "Room 1").subject, readable(req, "Room 1").location) == ("Standup", "Room 1")
    event = {"subject": "s" * 2000, "location": {"displayName": "r" * 900}}
    long = event_request(event)
    assert len(long.subject) == MAX_SUBJECT and long.subject.endswith(screening.location(event))


def test_a_subject_is_what_was_sent_and_no_more():
    # Cleaning the whole subject would bring in text past what the request holds.
    req = message_request(message(subject="\U000e0041" * MAX_SUBJECT + "PAST THE LIMIT"))
    assert readable(req).subject == ""


def test_a_task():
    req = task_request({"title": "Buy milk", "body": {"contentType": "text", "content": "Two litres"}})
    assert (req.subject, req.text, readable(req).own) == ("Buy milk", "Two litres", "Two litres")


@pytest.mark.parametrize(
    ("addresses", "sent"),
    [
        (["a@evil.example", "b@evil.example"], "a@evil.example"),
        (["hal@example.com", "b@evil.example"], "b@evil.example"),
        (["x@mail.example.com", "hal@example.com", "b@evil.example"], "b@evil.example"),
        (["x@b.bank.co.example", "b@evil.co.example"], "b@evil.co.example"),
        (["not an address", "hal@example.com"], "hal@example.com"),
        ([], ""),
    ],
)
def test_of_several_reply_to_addresses_the_screen_gets_the_furthest(addresses, sent):
    sender = "hal@a.bank.co.example" if "x@b.bank.co.example" in addresses else "hal@example.com"
    reply_to = [{"emailAddress": {"address": a}} for a in addresses]
    made = message_request(message(**{"from": {"emailAddress": {"address": sender}}, "replyTo": reply_to}))
    assert made.reply_to == sent
