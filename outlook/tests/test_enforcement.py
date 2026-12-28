"""Policy enforcement, driven through the real ASGI app over /mcp (as the bridge
would), so the test exercises the actual tool handlers, not a shortcut."""

import json

import pytest
from starlette.testclient import TestClient

from lollo_outlook.app import create_app

from . import mail
from .conftest import PEER, ORIGIN, connect

MCP = "http://lollo-outlook:8000/mcp"


@pytest.fixture
def client(service, authenticator, signing_key):
    app = create_app(service, authenticator, ORIGIN)
    with TestClient(app, base_url=ORIGIN, client=PEER) as c:
        yield c, service


def call(client, name, args):
    c, _ = client
    r = c.post(
        MCP,
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}},
        headers={
            "accept": "application/json, text/event-stream",
            "mcp-protocol-version": "2025-06-18",
            "cf-access-jwt-assertion": "",
        },
    )
    assert r.status_code == 200, r.text
    return r.json()["result"]["structuredContent"]


def test_not_connected_is_reported(client):
    _, service = client
    service.update_policy({"levels": {"mail": "readonly"}})
    out = call(client, "search_messages", {"query": "hi"})
    assert "Not connected" in out.get("error", "")


def test_readonly_blocks_send(client):
    c, service = client
    connect(service)
    service.update_policy({"levels": {"mail": "readonly"}})
    assert "messages" in call(client, "search_messages", {"query": "hi"})
    out = call(client, "send_draft", {"message_id": "m1"})
    assert "mail:send" in out.get("error", "")


ORGANIZE = [
    ("move_message", {"destination_folder_id": "archive"}),
    ("mark_read", {}),
    ("set_flag", {}),
    ("set_categories", {"categories": ["Blue"]}),
]


def test_drafts_writes_drafts_but_does_not_organize(client, fake_outlook):
    _, service = client
    connect(service)
    service.update_policy({"levels": {"mail": "drafts"}})
    mid = fake_outlook.put(mail.message())
    assert "error" not in call(client, "create_reply_draft", {"message_id": mid, "comment": "hi"})
    for name, args in ORGANIZE:
        out = call(client, name, {"message_id": mid, **args})
        assert "mail:organize" in out.get("error", ""), name
    assert not fake_outlook.calls("POST", "/move") and not fake_outlook.calls("PATCH", mid)


def test_organize_includes_drafts_but_does_not_send(client, fake_outlook):
    _, service = client
    connect(service)
    service.update_policy({"levels": {"mail": "organize"}})
    mid = fake_outlook.put(mail.message())
    assert "error" not in call(client, "create_forward_draft", {"message_id": mid, "to": ["hal@example.com"]})
    assert call(client, "set_flag", {"message_id": mid}) == {"ok": True}
    out = call(client, "send_draft", {"message_id": "m1"})
    assert "mail:send" in out.get("error", "")
    assert not fake_outlook.calls("POST", "/send")


def test_send_runs_the_levels_below_it(client, fake_outlook):
    _, service = client
    connect(service)
    service.update_policy({"levels": {"mail": "send"}})
    mid = fake_outlook.put(mail.message())
    assert "error" not in call(client, "read_message", {"message_id": mid})
    assert "error" not in call(client, "create_draft", {"subject": "s", "body": "b", "to": "hal@example.com"})
    assert call(client, "move_message", {"message_id": mid, "destination_folder_id": "archive"}) == {"ok": True}


def test_send_checks_allowed_recipients(client, fake_outlook):
    c, service = client
    connect(service)
    service.update_policy({"levels": {"mail": "send"}, "allowedRecipients": ["@ok.test"]})
    # The stored draft is addressed off-list -> refused.
    fake_outlook.draft_recipients = ["stranger@evil.test"]
    out = call(client, "send_draft", {"message_id": "m1"})
    assert "allowed recipients" in out.get("error", "").lower()
    # On-list -> sent.
    fake_outlook.draft_recipients = ["friend@ok.test"]
    assert call(client, "send_draft", {"message_id": "m1"}).get("sent") is True


def test_self_events_forbids_attendees(client):
    c, service = client
    connect(service)
    service.update_policy({"levels": {"calendar": "self-events"}})
    blocked = call(client, "create_event", {"subject": "x", "start": "2026-01-20T09:00:00", "end": "2026-01-20T09:30:00", "attendees": ["a@ok.test"]})
    assert "calendar:full" in blocked.get("error", "")
    # No attendees -> allowed at self-events.
    ok = call(client, "create_event", {"subject": "x", "start": "2026-01-20T09:00:00", "end": "2026-01-20T09:30:00"})
    assert ok.get("created") is True


def test_self_events_cannot_update_a_meeting_that_has_attendees(client, fake_outlook):
    c, service = client
    connect(service)
    service.update_policy({"levels": {"calendar": "self-events"}})
    # An event with no attendees: a self-events reschedule is allowed.
    fake_outlook.event_attendees = []
    assert call(client, "update_event", {"event_id": "e1", "start": "2026-01-20T10:00:00"}).get("ok") is True
    # The same event once it has attendees: updating it would notify them -> needs full.
    fake_outlook.event_attendees = ["guest@ok.test"]
    out = call(client, "update_event", {"event_id": "e1", "start": "2026-01-20T10:00:00"})
    assert "calendar:full" in out.get("error", "")


SLOT = {"subject": "x", "start": "2026-01-20T09:00:00", "end": "2026-01-20T09:30:00"}


@pytest.mark.parametrize("reminder", [30, "off", 50000])
def test_readonly_refuses_a_reminder(client, fake_outlook, reminder):
    """openspec: outlook/event-reminders. A bad value hears of the level first too."""
    _, service = client
    connect(service)
    service.update_policy({"levels": {"calendar": "readonly"}})
    for name, args in (("create_event", SLOT), ("update_event", {"event_id": "e1"})):
        out = call(client, name, {**args, "reminder": reminder})
        assert "calendar:self-events" in out.get("error", ""), name
    assert not fake_outlook.requests


def test_self_events_sets_a_reminder_only_without_attendees(client, fake_outlook):
    _, service = client
    connect(service)
    service.update_policy({"levels": {"calendar": "self-events"}})
    assert call(client, "update_event", {"event_id": "e1", "reminder": 30}) == {"ok": True}
    assert len(fake_outlook.calls("PATCH", "/events/e1")) == 1
    fake_outlook.event_attendees = ["guest@ok.test"]
    for reminder in (30, "off"):
        out = call(client, "update_event", {"event_id": "e1", "reminder": reminder})
        assert "calendar:full" in out.get("error", "")
    assert len(fake_outlook.calls("PATCH", "/events/e1")) == 1


def test_full_sets_a_meetings_reminder(client, fake_outlook):
    _, service = client
    connect(service)
    service.update_policy({"levels": {"calendar": "full"}})
    fake_outlook.event_attendees = ["guest@ok.test"]
    assert call(client, "update_event", {"event_id": "e1", "reminder": 30}) == {"ok": True}
    [request] = fake_outlook.calls("PATCH", "/events/e1")
    assert json.loads(request.content) == {"IsReminderOn": True, "ReminderMinutesBeforeStart": 30}


def test_find_free_time_returns_gaps(client):
    c, service = client
    connect(service)
    service.update_policy({"levels": {"calendar": "readonly"}})
    out = call(client, "find_free_time", {"start": "2026-01-20T00:00:00", "end": "2026-01-20T23:59:00", "minutes": 30})
    assert "free" in out and isinstance(out["free"], list) and out["free"]
    assert "busy" in out


def test_search_sanitises_quotes(client, fake_outlook):
    c, service = client
    connect(service)
    service.update_policy({"levels": {"mail": "readonly"}})
    call(client, "search_messages", {"query": 'a" OR subject:x'})
    search = [r for r in fake_outlook.requests if r.url.path.endswith("/messages") and "$search" in r.url.params]
    assert search, "no search request recorded"
    value = search[-1].url.params["$search"]
    # Wrapped in one phrase, with the injected quote removed (not broken out of).
    assert value.startswith('"') and value.endswith('"')
    assert value.count('"') == 2


def test_full_calendar_checks_invitees(client):
    c, service = client
    connect(service)
    service.update_policy({"levels": {"calendar": "full"}, "allowedRecipients": ["@ok.test"]})
    blocked = call(client, "create_event", {"subject": "x", "start": "2026-01-20T09:00:00", "end": "2026-01-20T09:30:00", "attendees": ["a@evil.test"]})
    assert "allowed recipients" in blocked.get("error", "").lower()
    ok = call(client, "create_event", {"subject": "x", "start": "2026-01-20T09:00:00", "end": "2026-01-20T09:30:00", "attendees": ["a@ok.test"]})
    assert ok.get("created") is True


def test_each_list_has_its_cap(client, fake_outlook):
    """openspec: outlook/mail-listing, a limit above the cap; defaults stay as they were."""
    _, service = client
    connect(service)
    service.update_policy({"levels": {"mail": "readonly", "calendar": "readonly", "tasks": "readonly"}})
    window = {"start": "2026-01-20T00:00:00", "end": "2026-01-21T00:00:00"}
    for name, args, end, default, cap in [
        ("list_messages", {}, "/messages", "20", "30"),
        ("search_messages", {"query": "hi"}, "/messages", "20", "30"),
        ("list_events", window, "/calendarview", "25", "30"),
        ("list_tasks", {}, "/tasks", "25", "50"),
    ]:
        assert "error" not in call(client, name, {**args, "limit": 150}), name
        assert fake_outlook.calls("GET", end)[-1].url.params["$top"] == cap, name
        call(client, name, args)
        assert fake_outlook.calls("GET", end)[-1].url.params["$top"] == default, name
    # Free time reads the whole window, whatever a list may hold.
    call(client, "find_free_time", window)
    assert fake_outlook.calls("GET", "/calendarview")[-1].url.params["$top"] == "100"


def test_shared_mailbox_must_be_listed(client):
    c, service = client
    connect(service)
    service.update_policy({"levels": {"mail": "readonly"}, "sharedMailboxes": ["team@ok.test"]})
    assert "messages" in call(client, "search_messages", {"query": "hi", "mailbox": "team@ok.test"})
    out = call(client, "search_messages", {"query": "hi", "mailbox": "other@x.test"})
    assert "shared mailbox" in out.get("error", "").lower()


def test_tasks_manage_required_to_create(client):
    c, service = client
    connect(service)
    service.update_policy({"levels": {"tasks": "readonly"}})
    assert "tasks" in call(client, "list_tasks", {})
    out = call(client, "create_task", {"title": "do it"})
    assert "tasks:manage" in out.get("error", "")


def test_mail_body_not_logged(client, caplog):
    import logging

    c, service = client
    connect(service)
    service.update_policy({"levels": {"mail": "readonly"}})
    with caplog.at_level(logging.INFO):
        out = call(client, "read_message", {"message_id": "m1"})
    # The agent receives the body, but the server never logs it.
    assert "CANARY_OUTLOOK_5521_DO_NOT_LEAK" in out.get("body", "")
    assert "CANARY_OUTLOOK_5521_DO_NOT_LEAK" not in caplog.text


def test_mcp_refuses_a_large_body(client):
    c, _ = client
    big = b"{" + b" " * (2 * 1024 * 1024) + b"}"
    headers = {"accept": "application/json, text/event-stream", "content-type": "application/json"}
    assert c.post(MCP, content=big, headers=headers).status_code == 413


# ── an id names one item, and nothing else ───────────────────────────────────

ELSEWHERE = [
    "../messages/AAMk1=",
    "../../users/boss@example.com/MailFolders/inbox",
    "..",
    ".",
    "",
    "a/b",
    "..\\messages\\AAMk1=",
    "%2e%2e",
    "AAMk1=?$expand=x",
]
BY_ID = [
    ("read_message", {"message_id": None}),
    ("list_attachments", {"message_id": None}),
    ("download_attachment", {"message_id": "m1", "attachment_id": None}),
    ("move_message", {"message_id": None, "destination_folder_id": "archive"}),
    ("mark_read", {"message_id": None}),
    ("create_reply_draft", {"message_id": None, "comment": "hi"}),
    ("create_forward_draft", {"message_id": None, "to": ["a@ok.test"]}),
    ("send_draft", {"message_id": None}),
    ("read_event", {"event_id": None}),
    ("update_event", {"event_id": None, "subject": "x"}),
    ("delete_event", {"event_id": None}),
    ("respond_to_invite", {"event_id": None, "response": "accept"}),
    ("read_task", {"task_id": None, "list_id": "list1"}),
    ("delete_task", {"task_id": None, "list_id": "list1"}),
    ("list_tasks", {"list_id": None}),
    ("list_messages", {"folder": None}),
]


@pytest.mark.parametrize(("name", "args"), BY_ID, ids=[name for name, _ in BY_ID])
def test_an_id_that_leads_elsewhere_is_refused_before_outlook(client, fake_outlook, name, args):
    _, service = client
    connect(service)
    service.update_policy({"levels": {"mail": "send", "calendar": "full", "tasks": "manage"}})
    for bad in ELSEWHERE:
        if bad == "" and name in ("list_messages", "list_tasks"):
            continue  # left out: the inbox, the default list
        fake_outlook.requests.clear()
        out = call(client, name, {k: bad if v is None else v for k, v in args.items()})
        assert "not an id" in out.get("error", ""), (bad, out)
        # download_attachment may read its message first; nothing goes to the bad id.
        assert all(r.url.path.startswith("/api/v2.0/me/messages/m1") for r in fake_outlook.requests), bad


def test_calendar_alone_reaches_no_mail(client, fake_outlook):
    _, service = client
    connect(service)
    service.update_policy({"levels": {"calendar": "self-events"}})
    mid = fake_outlook.put(mail.message())
    for name in ("read_event", "delete_event"):
        assert "error" in call(client, name, {"event_id": f"../messages/{mid}"})
    assert not fake_outlook.requests


# ── everyone a change reaches is on the list ─────────────────────────────────


def test_an_events_own_attendees_are_checked_too(client, fake_outlook):
    """DESIGN.md: the list covers every address Outlook would notify."""
    _, service = client
    connect(service)
    service.update_policy({"levels": {"calendar": "full"}, "allowedRecipients": ["@ok.test"]})
    changes = [
        ("update_event", {"event_id": "e1", "body": "private"}),
        ("update_event", {"event_id": "e1", "attendees": ["friend@ok.test"]}),
        ("update_event", {"event_id": "e1", "attendees": []}),
        ("delete_event", {"event_id": "e1"}),
    ]
    fake_outlook.event_attendees = ["friend@ok.test", "stranger@evil.test"]
    for name, args in changes:
        assert "stranger@evil.test" in call(client, name, args).get("error", ""), (name, args)
    assert not fake_outlook.calls("PATCH", "e1") and not fake_outlook.calls("DELETE", "e1")
    fake_outlook.event_attendees = ["friend@ok.test"]
    for name, args in changes:
        assert call(client, name, args) == {"ok": True}, (name, args)


def test_an_attendee_a_list_leaves_out_is_checked_too(client, fake_outlook):
    """openspec: outlook/mail-listing. A list shows three; the check covers everyone."""
    _, service = client
    connect(service)
    service.update_policy({"levels": {"calendar": "full"}, "allowedRecipients": ["@ok.test"]})
    people = ["a@ok.test", "b@ok.test", "c@ok.test", "stranger@evil.test"]
    fake_outlook.event_attendees = people
    fake_outlook.event = {"attendees": [mail.person(a) for a in people]}
    [event] = call(client, "list_events", DAY)["events"]
    assert event["attendees"] == people[:3] and event["moreAttendees"] == 1
    for name, args in (("update_event", {"subject": "x"}), ("delete_event", {})):
        assert "stranger@evil.test" in call(client, name, {"event_id": "e1", **args}).get("error", ""), name
    assert not fake_outlook.calls("PATCH", "e1") and not fake_outlook.calls("DELETE", "e1")


def test_people_outlook_gives_no_address_for_are_not_skipped(client, fake_outlook):
    _, service = client
    connect(service)
    service.update_policy({"levels": {"mail": "send", "calendar": "full"}, "allowedRecipients": ["@ok.test"]})
    nobody = {"emailAddress": {"name": "The whole team"}}
    fake_outlook.message = {"toRecipients": [{"emailAddress": {"address": "a@ok.test"}}, nobody]}
    fake_outlook.event = {"organizer": nobody, "attendees": [nobody]}
    for name, args in [
        ("send_draft", {"message_id": "m1"}),
        ("respond_to_invite", {"event_id": "e1", "response": "accept"}),
        ("update_event", {"event_id": "e1", "subject": "x"}),
        ("delete_event", {"event_id": "e1"}),
    ]:
        assert "without an address" in call(client, name, args).get("error", ""), name
    assert all(r.method == "GET" for r in fake_outlook.requests)
    # Such an attendee makes it a meeting at self-events too, and without a list all may go.
    service.update_policy({"levels": {"calendar": "self-events"}, "allowedRecipients": []})
    assert "calendar:full" in call(client, "delete_event", {"event_id": "e1"}).get("error", "")
    service.update_policy({"levels": {"mail": "send", "calendar": "full"}})
    assert call(client, "send_draft", {"message_id": "m1"}).get("sent") is True


def test_two_addresses_in_one_are_refused(client, fake_outlook):
    _, service = client
    connect(service)
    service.update_policy({"levels": {"calendar": "full"}, "allowedRecipients": ["@ok.test"]})
    window = {"start": "2026-01-20T09:00:00", "end": "2026-01-20T09:30:00"}
    out = call(client, "create_event", {"subject": "x", **window, "attendees": ["a@evil.test;b@ok.test"]})
    assert "allowed recipients" in out.get("error", "") and not fake_outlook.requests


# ── free time ────────────────────────────────────────────────────────────────

DAY = {"start": "2026-01-20T00:00:00", "end": "2026-01-20T23:00:00"}


def test_find_free_time_takes_an_offset(client, fake_outlook):
    _, service = client
    connect(service)
    service.update_policy({"levels": {"calendar": "readonly"}})
    out = call(client, "find_free_time", {"start": "2026-01-20T09:00:00+01:00", "end": "2026-01-20T11:00:00+01:00"})
    # The event is at 09:00 to 09:15 UTC.
    assert out["free"] == [
        {"start": "2026-01-20T08:00:00", "end": "2026-01-20T09:00:00"},
        {"start": "2026-01-20T09:15:00", "end": "2026-01-20T10:00:00"},
    ]
    asked = fake_outlook.calls("GET", "/calendarview")[-1].url.params
    assert (asked["startDateTime"], asked["endDateTime"]) == ("2026-01-20T08:00:00", "2026-01-20T10:00:00")


@pytest.mark.parametrize("over", [{"showAs": "Free"}, {"showAs": "Busy", "isCancelled": True}])
def test_an_event_that_takes_no_time_is_not_busy(client, fake_outlook, over):
    _, service = client
    connect(service)
    service.update_policy({"levels": {"calendar": "readonly"}})
    fake_outlook.event = over
    out = call(client, "find_free_time", DAY)
    assert out["busy"] == [] and out["free"] == [DAY]


@pytest.mark.parametrize("shown", ["Busy", "Tentative", "Oof", "WorkingElsewhere", "Unknown"])
def test_every_other_event_is_busy(client, fake_outlook, shown):
    _, service = client
    connect(service)
    service.update_policy({"levels": {"calendar": "readonly"}})
    fake_outlook.event = {"showAs": shown}
    assert len(call(client, "find_free_time", DAY)["busy"]) == 1
