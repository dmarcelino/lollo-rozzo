"""An event's reminder, through the real tools over /mcp (openspec:
outlook/event-reminders). The levels are in test_enforcement.py, a withheld
invitation in test_gate.py."""

import asyncio
import json

import pytest
from starlette.testclient import TestClient

from lollo_outlook.app import create_app
from lollo_outlook.mcp_tools import BadArgument, _reminder, build_server

from .conftest import ORIGIN, PEER, call_tool, connect

SLOT = {"subject": "Dentist", "start": "2026-01-20T09:00:00", "end": "2026-01-20T09:30:00"}
REFUSED = {"error": 'reminder must be 0 to 40320 minutes or "off" (whole minutes before the start)'}


@pytest.fixture
def tools(service, authenticator):
    connect(service)
    service.update_policy({"levels": {"calendar": "self-events"}})
    with TestClient(create_app(service, authenticator, ORIGIN), base_url=ORIGIN, client=PEER) as client:
        yield lambda name, **args: call_tool(client, name, args)


def sent(fake_outlook, method, end):
    """The body of the one request of this kind Outlook got, in v2.0's names."""
    [request] = fake_outlook.calls(method, end)
    return json.loads(request.content)


# ── seeing it ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("fields", "shown"),
    [
        ({"isReminderOn": True, "reminderMinutesBeforeStart": 15}, 15),
        ({"isReminderOn": True, "reminderMinutesBeforeStart": 0}, 0),
        ({"isReminderOn": False, "reminderMinutesBeforeStart": 15}, None),
        # The person can set one in Outlook that the tools would refuse.
        ({"isReminderOn": True, "reminderMinutesBeforeStart": 50000}, 50000),
    ],
)
def test_an_event_shows_its_reminder(tools, fake_outlook, fields, shown):
    fake_outlook.event = fields
    read = tools("read_event", event_id="e1")
    [listed] = tools("list_events", start="2026-01-20T00:00:00", end="2026-01-21T00:00:00")["events"]
    for out in (read, listed):
        assert "reminderMinutes" in out and out["reminderMinutes"] == shown


# ── the values ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("value", "fields"),
    [
        (None, {}),
        ("", {}),
        ("off", {"isReminderOn": False}),
        *[(v, {"isReminderOn": True, "reminderMinutesBeforeStart": n}) for v, n in [
            (0, 0), ("0", 0), (30, 30), ("30", 30), (30.0, 30), (40320, 40320), ("40320", 40320)
        ]],
    ],
)
def test_a_reminder_that_can_be_used(value, fields):
    got = _reminder(value)
    assert got == fields and not any(isinstance(v, float) for v in got.values())


@pytest.mark.parametrize(
    "value",
    [-1, 40321, "-10", "40321", "9" * 5000, "tomorrow", "30 minutes", "on", "²", 30.5, float("inf"), float("nan"),
     True, False, "true", [30], {}, []],
)
def test_a_reminder_that_cannot(value):
    with pytest.raises(BadArgument, match='^reminder must be 0 to 40320 minutes or "off" '):
        _reminder(value)


# ── creating ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("args", "fields"),
    [
        ({"reminder": 30}, {"IsReminderOn": True, "ReminderMinutesBeforeStart": 30}),
        ({"reminder": "30"}, {"IsReminderOn": True, "ReminderMinutesBeforeStart": 30}),
        ({"reminder": "off"}, {"IsReminderOn": False}),
        ({"reminder": ""}, {}),
        ({}, {}),
    ],
)
def test_creating_an_event(tools, fake_outlook, args, fields):
    assert tools("create_event", **SLOT, **args)["created"] is True
    body = sent(fake_outlook, "POST", "/events")
    assert body["Subject"] == "Dentist"
    assert {k: v for k, v in body.items() if "Reminder" in k} == fields


@pytest.mark.parametrize("reminder", [-10, 50000, "tomorrow", True, False, 30.5])
def test_a_bad_reminder_never_reaches_outlook(tools, fake_outlook, reminder):
    assert tools("create_event", **SLOT, reminder=reminder) == REFUSED
    assert tools("update_event", event_id="e1", reminder=reminder) == REFUSED
    # Nor does a valid field beside it.
    assert tools("update_event", event_id="e1", subject="New", reminder=reminder) == REFUSED
    assert not fake_outlook.requests


# ── changing ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("args", "patch"),
    [
        ({"reminder": 60}, {"IsReminderOn": True, "ReminderMinutesBeforeStart": 60}),
        ({"reminder": "off"}, {"IsReminderOn": False}),
        ({"reminder": 0, "subject": "New"}, {"IsReminderOn": True, "ReminderMinutesBeforeStart": 0, "Subject": "New"}),
        ({"start": "2026-01-20T10:00:00"}, {"Start": {"DateTime": "2026-01-20T10:00:00", "TimeZone": "UTC"}}),
    ],
)
def test_updating_an_event_changes_only_what_is_given(tools, fake_outlook, args, patch):
    assert tools("update_event", event_id="e1", **args) == {"ok": True}
    assert sent(fake_outlook, "PATCH", "/events/e1") == patch


def test_an_empty_reminder_alone_is_no_update(tools, fake_outlook):
    assert tools("update_event", event_id="e1", reminder="") == {"error": "nothing to update"}
    assert not fake_outlook.calls("PATCH", "/events/e1")


# ── what the tools say ───────────────────────────────────────────────────────


def test_the_descriptions(service):
    said = {t.name: t.description for t in asyncio.run(build_server(service).list_tools())}
    for name in ("list_events", "read_event"):
        assert "reminderMinutes" in said[name] and "null when the reminder is off" in said[name], name
    for name in ("create_event", "update_event"):
        assert '0 to 40320' in said[name] and '"off"' in said[name], name
    assert "only the occurrence you name changes, never the series" in said["update_event"]
    assert "may send its attendees an update" in said["update_event"]
