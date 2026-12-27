"""A full page fits in what Lettuce passes on to an agent (openspec: outlook/mail-listing).
Its MCP bridge joins the text parts of an answer and cuts them at 30,000 characters, so
this measures that text, not the structured answer."""

import json

import pytest
from starlette.testclient import TestClient

from lollo_outlook import mcp_tools
from lollo_outlook.app import create_app

from . import mail
from .conftest import EMAIL, ORIGIN, PEER, call_raw, connect

PASSED_ON = 30_000  # MAX_TOOL_TEXT, bff/src/internal-tools/types.ts
SUBJECT = ("Minutes of the quarterly planning meeting and what we agreed " * 2)[:80]
PEOPLE = [f"person.number{i:02}@ml.example.com" for i in range(20)]
WINDOW = {"start": "2026-01-20T00:00:00", "end": "2026-01-21T00:00:00"}


def long_id(number):
    """As long as Outlook's ids for a message or event."""
    return f"AAMk{number:04}".ljust(151, "x") + "="


@pytest.fixture
def text(service, authenticator):
    """What the bridge has of a call's answer before it cuts, with screening on."""
    connect(service)
    service.update_policy({"levels": {"mail": "readonly", "calendar": "readonly", "tasks": "readonly"}})
    service.gate.use_account(EMAIL)
    service.screening.set_enabled(True)

    def call(name, **args):
        parts = call_raw(client, name, args)["content"]
        assert {part["type"] for part in parts} == {"text"}
        return "\n".join(part["text"] for part in parts)

    with TestClient(create_app(service, authenticator, ORIGIN), base_url=ORIGIN, client=PEER) as client:
        yield call


@pytest.fixture
def full_inbox(fake_outlook):
    for i in range(60):
        body = f"<p>{i} {'More words. ' * 60}</p>"
        everyone = [mail.person(a) for a in PEOPLE]
        message = mail.outside(sender=PEOPLE[0], subject=SUBJECT, body=body, toRecipients=everyone)
        fake_outlook.mail[long_id(i)] = {**message, "id": long_id(i)}
        fake_outlook.folders[long_id(i)] = "inbox"
        fake_outlook.attachments[long_id(i)] = []


@pytest.fixture
def full_window(fake_outlook):
    fake_outlook.events = [
        {
            "id": long_id(i),
            "subject": SUBJECT,
            "start": {"dateTime": "2026-01-20T09:00:00.0000000"},
            "end": {"dateTime": "2026-01-20T09:15:00.0000000"},
            "isAllDay": False,
            "location": {"displayName": "Meeting room 4, second floor"},
            "organizer": mail.person(PEOPLE[0]),
            "attendees": [mail.person(a) for a in PEOPLE],
            "isReminderOn": True,
            "reminderMinutesBeforeStart": 15,
            "body": {"contentType": "html", "content": f"<p>{i} {'More words. ' * 60}</p>"},
        }
        for i in range(60)
    ]


MAIL = pytest.mark.parametrize(
    ("tool", "args"), [("list_messages", {}), ("search_messages", {"query": "words"})], ids=["list", "search"]
)


@MAIL
def test_a_full_page_of_long_messages_is_passed_on_whole(text, full_inbox, tool, args):
    answer = text(tool, **args, limit=500)
    out = json.loads(answer)
    assert len(out["messages"]) == 30 and out["more"] is True and out["cursor"]
    for row in out["messages"]:
        assert (len(row["id"]), len(row["subject"]), row["screen"]) == (152, 80, "clean")
        assert len(row["preview"]) >= 250 and len(row["to"]) == 3 and {len(a) for a in row["to"]} == {30}
    assert len(answer) < PASSED_ON


def test_a_full_window_of_large_meetings_is_passed_on_whole(text, full_window):
    answer = text("list_events", **WINDOW, limit=500)
    events = json.loads(answer)["events"]
    assert len(events) == 30
    assert {(len(e["id"]), len(e["subject"]), e["moreAttendees"]) for e in events} == {(152, 80, 17)}
    assert len(answer) < PASSED_ON


def test_a_full_list_of_tasks_is_passed_on_whole(text, fake_outlook):
    due = {"dateTime": "2026-01-20T09:00:00.0000000", "timeZone": "UTC"}
    fake_outlook.tasks = [
        {"id": long_id(i), "subject": SUBJECT, "status": "notStarted", "dueDateTime": due} for i in range(60)
    ]
    answer = text("list_tasks", limit=500)
    tasks = json.loads(answer)["tasks"]
    assert len(tasks) == 50 and {(len(t["id"]), len(t["subject"])) for t in tasks} == {(152, 80)}
    assert len(answer) < PASSED_ON


@pytest.mark.parametrize(("name", "value"), [("MAX_MESSAGES", 50), ("MAX_LISTED_PEOPLE", None)])
def test_a_larger_page_or_every_recipient_would_be_cut(text, full_inbox, monkeypatch, name, value):
    """So the measure above notices either limit going."""
    monkeypatch.setattr(mcp_tools, name, value)
    assert len(text("list_messages", limit=500)) > PASSED_ON


def test_every_attendee_would_be_cut(text, full_window, monkeypatch):
    monkeypatch.setattr(mcp_tools, "MAX_LISTED_PEOPLE", None)
    assert len(text("list_events", **WINDOW, limit=500)) > PASSED_ON
