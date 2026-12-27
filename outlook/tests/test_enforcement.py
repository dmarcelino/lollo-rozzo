"""Policy enforcement, driven through the real ASGI app over /mcp (as the bridge
would), so the test exercises the actual tool handlers, not a shortcut."""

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


def test_lists_are_capped_at_100(client, fake_outlook):
    """openspec: outlook/mail-listing, a limit above the cap; defaults stay as they were."""
    _, service = client
    connect(service)
    service.update_policy({"levels": {"mail": "readonly", "calendar": "readonly", "tasks": "readonly"}})
    window = {"start": "2026-01-20T00:00:00", "end": "2026-01-21T00:00:00"}
    for name, args, end, default in [
        ("list_messages", {}, "/messages", "20"),
        ("search_messages", {"query": "hi"}, "/messages", "20"),
        ("list_events", window, "/calendarview", "25"),
        ("list_tasks", {}, "/tasks", "25"),
    ]:
        assert "error" not in call(client, name, {**args, "limit": 150}), name
        assert fake_outlook.calls("GET", end)[-1].url.params["$top"] == "100", name
        call(client, name, args)
        assert fake_outlook.calls("GET", end)[-1].url.params["$top"] == default, name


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
