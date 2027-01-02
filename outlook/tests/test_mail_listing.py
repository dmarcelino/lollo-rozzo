"""Listing a folder by when its mail was received, through the real tools over /mcp
(openspec: outlook/mail-listing). Screening is off here; test_gate.py lists a range
with it on."""

import asyncio
import json
from datetime import UTC, datetime, timedelta

import pytest
from starlette.testclient import TestClient

from lollo_outlook.app import create_app

from . import mail
from .conftest import ORIGIN, PEER, call_tool, connect

SHARED = "team@example.com"


@pytest.fixture
def tools(service, authenticator):
    connect(service)
    service.update_policy({"levels": {"mail": "readonly"}, "sharedMailboxes": [SHARED]})
    with TestClient(create_app(service, authenticator, ORIGIN), base_url=ORIGIN, client=PEER) as client:
        yield lambda name, **args: call_tool(client, name, args)


def deliver(fake_outlook, *times):
    """A message received at each time (ISO 8601), in the order given."""
    for when in times:
        fake_outlook.put(mail.outside(subject=f"At {when}", receivedDateTime=when))


def received(out):
    return [m["received"] for m in out["messages"]]


def every_second(count, start="2026-12-01T09:00:00"):
    first = datetime.fromisoformat(start).replace(tzinfo=UTC)
    return [(first + timedelta(seconds=i)).strftime("%Y-%m-%dT%H:%M:%SZ") for i in range(count)]


def service_tools(service):
    from lollo_outlook.mcp_tools import build_server

    return asyncio.run(build_server(service).list_tools())


def listed(fake_outlook):
    return fake_outlook.calls("GET", "/messages")


# ── the limit ────────────────────────────────────────────────────────────────


def test_a_limit_above_the_cap_gets_the_newest_30(tools, fake_outlook):
    times = every_second(300)
    deliver(fake_outlook, *times)
    out = tools("list_messages", limit=500)
    assert received(out) == times[::-1][:30] and out["more"] is True
    assert listed(fake_outlook)[-1].url.params["$top"] == "30"


def test_a_limit_below_one_gets_one_and_none_given_gets_20(tools, fake_outlook):
    deliver(fake_outlook, *every_second(30))
    assert len(tools("list_messages", limit=0)["messages"]) == 1
    assert len(tools("list_messages")["messages"]) == 20


# ── the range ────────────────────────────────────────────────────────────────


def test_a_month(tools, fake_outlook):
    deliver(
        fake_outlook,
        "2026-11-30T23:59:59Z",
        "2026-12-01T00:00:00Z",
        "2026-12-15T12:00:00Z",
        "2026-12-31T23:59:59Z",
        "2027-01-01T00:00:00Z",
    )
    out = tools("list_messages", since="2026-12-01", before="2027-01-01")
    assert received(out) == ["2026-12-31T23:59:59Z", "2026-12-15T12:00:00Z", "2026-12-01T00:00:00Z"]
    assert out["more"] is False
    assert listed(fake_outlook)[-1].url.params["$filter"] == (
        "ReceivedDateTime ge 2026-12-01T00:00:00Z and ReceivedDateTime lt 2027-01-01T00:00:00Z"
    )


def test_only_before(tools, fake_outlook):
    deliver(
        fake_outlook, "2026-12-20T08:00:00Z", "2026-12-22T23:59:59Z", "2026-12-23T00:00:00Z", "2026-12-24T07:00:00Z"
    )
    out = tools("list_messages", before="2026-12-23T00:00:00Z")
    assert received(out) == ["2026-12-22T23:59:59Z", "2026-12-20T08:00:00Z"]
    assert listed(fake_outlook)[-1].url.params["$filter"] == "ReceivedDateTime lt 2026-12-23T00:00:00Z"


def test_only_since(tools, fake_outlook):
    deliver(fake_outlook, "2026-12-09T23:59:59Z", "2026-12-10T00:00:00Z", "2026-12-11T00:00:00Z")
    out = tools("list_messages", since="2026-12-10")
    assert received(out) == ["2026-12-11T00:00:00Z", "2026-12-10T00:00:00Z"]


def test_an_offset_is_read_at_that_offset(tools, fake_outlook):
    deliver(fake_outlook, "2026-11-30T22:59:59Z", "2026-11-30T23:00:00Z", "2026-12-01T00:00:00Z")
    out = tools("list_messages", since="2026-12-01T00:00:00+01:00")
    assert received(out) == ["2026-12-01T00:00:00Z", "2026-11-30T23:00:00Z"]
    assert listed(fake_outlook)[-1].url.params["$filter"] == "ReceivedDateTime ge 2026-11-30T23:00:00Z"


def test_a_value_without_an_offset_is_utc(tools, fake_outlook):
    tools("list_messages", since="2026-12-01T09:30:00", before="2026-12-01T18:00")
    assert listed(fake_outlook)[-1].url.params["$filter"] == (
        "ReceivedDateTime ge 2026-12-01T09:30:00Z and ReceivedDateTime lt 2026-12-01T18:00:00Z"
    )


def test_a_fraction_of_a_second_keeps_the_same_messages(tools, fake_outlook):
    """Received times are whole seconds: 10:00:00.5 is rounded up on both ends."""
    deliver(fake_outlook, "2026-12-01T10:00:00Z", "2026-12-01T10:00:01Z", "2026-12-01T10:00:02Z")
    out = tools("list_messages", since="2026-12-01T10:00:00.5Z", before="2026-12-01T10:00:01.5Z")
    assert received(out) == ["2026-12-01T10:00:01Z"]


def test_a_shared_mailbox(tools, fake_outlook):
    deliver(fake_outlook, "2026-11-30T12:00:00Z", "2026-12-02T12:00:00Z")
    out = tools("list_messages", mailbox=SHARED, since="2026-12-01")
    assert received(out) == ["2026-12-02T12:00:00Z"]
    [request] = listed(fake_outlook)
    assert request.url.raw_path.startswith(b"/api/v2.0/users/team%40example.com/MailFolders/inbox/messages?")
    assert request.url.params["$filter"] == "ReceivedDateTime ge 2026-12-01T00:00:00Z"


def test_empty_values_are_no_range(tools, fake_outlook):
    deliver(fake_outlook, "2026-12-01T10:00:00Z")
    assert len(tools("list_messages", since="", before="")["messages"]) == 1
    assert "$filter" not in listed(fake_outlook)[-1].url.params


# ── refusals ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("args", "named"),
    [
        ({"since": "last week"}, "since"),
        ({"before": "yesterday"}, "before"),
        ({"since": "2026-12-01", "before": "2026-13-01"}, "before"),
        ({"since": "2026-12-01T25:00:00Z"}, "since"),
        ({"since": "2026-12-01') or true or ('"}, "since"),
        ({"before": "0001-01-01T00:00:00+01:00"}, "before"),
    ],
)
def test_a_value_that_is_not_a_date_is_refused_before_outlook(tools, fake_outlook, args, named):
    out = tools("list_messages", **args)
    expected = f"{named} must be an ISO 8601 date or date-time, such as 2026-12-01 or 2026-12-01T09:00:00Z"
    assert out == {"error": expected}
    assert not fake_outlook.requests


@pytest.mark.parametrize(
    ("since", "before"),
    [("2026-12-10", "2026-12-01"), ("2026-12-01", "2026-12-01T00:00:00Z"), ("2026-12-01T01:00:00+01:00", "2026-12-01")],
)
def test_an_empty_range_is_refused_before_outlook(tools, fake_outlook, since, before):
    assert tools("list_messages", since=since, before=before) == {"error": "before must be after since"}
    assert not fake_outlook.requests


# ── more ─────────────────────────────────────────────────────────────────────


def test_more_than_the_limit(tools, fake_outlook):
    deliver(fake_outlook, *every_second(30))
    out = tools("list_messages", since="2026-12-01", limit=20)
    assert len(out["messages"]) == 20 and out["more"] is True
    # Outlook's next link stays in the sidecar.
    assert "skip" not in json.dumps(out) and "nextLink" not in json.dumps(out)


def test_all_of_them(tools, fake_outlook):
    deliver(fake_outlook, *every_second(12))
    out = tools("list_messages", since="2026-12-01", limit=20)
    assert len(out["messages"]) == 12 and out["more"] is False


def test_going_further_back(tools, fake_outlook):
    times = every_second(30)
    deliver(fake_outlook, *times)
    first = tools("list_messages", since="2026-12-01", limit=20)
    assert first["more"] is True
    oldest = first["messages"][-1]["received"]
    then = tools("list_messages", since="2026-12-01", before=oldest, limit=20)
    assert received(then) == times[::-1][20:] and then["more"] is False
    assert received(first) + received(then) == times[::-1]


def test_a_page_that_ends_inside_a_second_loses_nothing(tools, fake_outlook, service):
    """A bulk send puts 50 messages in one second: the cursor goes on inside it, so the
    description no longer tells agents to list that second again."""
    description = next(t for t in service_tools(service) if t.name == "list_messages").description
    assert "cursor" in description and "second" not in description
    deliver(fake_outlook, *["2026-12-01T09:00:00Z"] * 50)
    first = tools("list_messages", limit=30)
    then = tools("list_messages", cursor=first["cursor"])
    assert len(first["messages"]) == 30 and len(then["messages"]) == 20 and then["more"] is False
    assert len({m["id"] for m in first["messages"] + then["messages"]}) == 50


def test_a_list_without_a_range_says_more_too(tools, fake_outlook):
    deliver(fake_outlook, *every_second(3))
    assert tools("list_messages", limit=2)["more"] is True
    assert tools("list_messages", limit=3)["more"] is False


# ── recipients ───────────────────────────────────────────────────────────────

LISTS = pytest.mark.parametrize(
    ("tool", "args"), [("list_messages", {}), ("search_messages", {"query": "hi"})], ids=["list", "search"]
)


def people(count):
    return [f"person{i}@example.com" for i in range(count)]


@LISTS
def test_a_list_shows_three_recipients_and_how_many_more(tools, fake_outlook, tool, args):
    many = people(200)
    sent_to = {"toRecipients": [mail.person(a) for a in many], "ccRecipients": [mail.person("cc@example.com")]}
    mid = fake_outlook.put(mail.outside(**sent_to))
    [row] = tools(tool, **args)["messages"]
    assert row["to"] == many[:3] and row["moreRecipients"] == 197
    read = tools("read_message", message_id=mid)
    assert read["to"] == many and read["cc"] == ["cc@example.com"] and "moreRecipients" not in read


@LISTS
def test_three_recipients_or_fewer_are_all_there(tools, fake_outlook, tool, args):
    for count in (0, 1, 3):
        fake_outlook.put(mail.outside(toRecipients=[mail.person(a) for a in people(count)]))
    rows = tools(tool, **args)["messages"]
    assert [row["to"] for row in rows] == [people(3), people(1), []]
    assert not [row for row in rows if "moreRecipients" in row]


def test_an_event_list_shows_three_attendees_and_how_many_more(tools, service, fake_outlook):
    service.update_policy({"levels": {"calendar": "readonly"}})
    window = {"start": "2026-01-20T00:00:00", "end": "2026-01-21T00:00:00"}
    for count, more in ((20, 17), (3, None)):
        fake_outlook.event = {"attendees": [mail.person(a) for a in people(count)]}
        [event] = tools("list_events", **window)["events"]
        assert event["attendees"] == people(3) and event.get("moreAttendees") == more
        assert ("moreAttendees" in event) == (more is not None)
        read = tools("read_event", event_id="e1")
        assert read["attendees"] == people(count) and "moreAttendees" not in read


@pytest.mark.parametrize(
    ("name", "words"),
    [
        ("list_messages", ("at most 3", "moreRecipients", "read_message", "<= 30")),
        ("search_messages", ("at most 3", "moreRecipients", "read_message", "<= 30")),
        ("list_events", ("at most 3", "moreAttendees", "read_event", "<= 30", "shorter window")),
        ("list_tasks", ("<= 50", "there may be more")),
        ("list_folders", ("top level", "search_messages")),
    ],
)
def test_the_descriptions_say_what_a_list_leaves_out(service, name, words):
    description = next(t for t in service_tools(service) if t.name == name).description
    assert not [word for word in words if word not in description]


@pytest.mark.parametrize("name", ["list_events", "read_event", "list_tasks", "read_task"])
def test_the_descriptions_say_which_time_zone_the_times_are_in(service, name):
    assert "in UTC" in next(t for t in service_tools(service) if t.name == name).description


# ── access ───────────────────────────────────────────────────────────────────


def test_mail_off_refuses_a_ranged_list(tools, service, fake_outlook):
    service.update_policy({"levels": {"mail": None}})
    for args in ({}, {"since": "2026-12-01", "before": "2027-01-01"}, {"since": "last week"}):
        out = tools("list_messages", **args)
        assert "this needs mail:readonly" in out["error"], args
    assert not fake_outlook.requests


def test_a_ranged_list_of_an_unlisted_shared_mailbox_is_refused(tools, fake_outlook):
    out = tools("list_messages", mailbox="other@example.com", since="2026-12-01")
    assert "not a listed shared mailbox" in out["error"] and not fake_outlook.requests
