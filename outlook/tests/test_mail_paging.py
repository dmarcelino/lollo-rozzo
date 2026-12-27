"""Going through a mail list or search page by page, through the real tools over /mcp
(openspec: outlook/mail-paging). Screening is off here but for the switch itself;
test_gate.py screens later pages."""

import asyncio
import json
import logging

import pytest
from starlette.testclient import TestClient

from lollo_outlook.app import create_app
from lollo_outlook.paging import KEEP_SECONDS

from . import mail
from .conftest import ORIGIN, PEER, call_tool, connect, session
from .test_mail_listing import SHARED, deliver, every_second, listed, received, service_tools

REFUSED = {"error": "this cursor is not known or no longer valid; start again without it"}
WORD = "Friday"
BOTH = pytest.mark.parametrize(
    ("tool", "first"), [("list_messages", {}), ("search_messages", {"query": WORD})], ids=["list", "search"]
)


@pytest.fixture
def tools(service, authenticator):
    connect(service)
    service.update_policy({"levels": {"mail": "readonly"}, "sharedMailboxes": [SHARED]})
    with TestClient(create_app(service, authenticator, ORIGIN), base_url=ORIGIN, client=PEER) as client:
        yield lambda name, **args: call_tool(client, name, args)


def ids(out):
    return [m["id"] for m in out["messages"]]


def refused_unasked(fake_outlook, call):
    """What a call answers that must not reach Outlook."""
    before = len(fake_outlook.requests)
    out = call()
    assert "messages" not in out and len(fake_outlook.requests) == before, out
    return out


# ── more and cursor ──────────────────────────────────────────────────────────


@BOTH
def test_more_carries_a_cursor(tools, fake_outlook, tool, first):
    deliver(fake_outlook, *every_second(30))
    out = tools(tool, **first, limit=20)
    assert len(out["messages"]) == 20 and out["more"] is True and out["cursor"]


@BOTH
def test_nothing_more_carries_none(tools, fake_outlook, tool, first):
    deliver(fake_outlook, *every_second(12))
    out = tools(tool, **first, limit=20)
    assert len(out["messages"]) == 12 and out["more"] is False and "cursor" not in out


def test_a_range_carries_a_cursor_for_the_rest_of_the_range(tools, fake_outlook):
    times = every_second(30)
    deliver(fake_outlook, "2026-11-30T09:00:00Z", *times)
    first = tools("list_messages", since="2026-12-01", limit=20)
    assert first["more"] is True
    then = tools("list_messages", cursor=first["cursor"])
    assert received(first) + received(then) == times[::-1] and then["more"] is False


# ── the next page ────────────────────────────────────────────────────────────


@BOTH
def test_to_the_end(tools, fake_outlook, tool, first):
    times = every_second(250)
    deliver(fake_outlook, *times)
    pages = [tools(tool, **first, limit=100)]
    while pages[-1]["more"]:
        pages.append(tools(tool, cursor=pages[-1]["cursor"]))
    assert [len(p["messages"]) for p in pages] == [100, 100, 50]
    assert [t for p in pages for t in received(p)] == times[::-1]
    assert len({i for p in pages for i in ids(p)}) == 250
    assert "cursor" not in pages[-1]


def test_a_search_goes_on_as_the_same_search(tools, fake_outlook):
    deliver(fake_outlook, *every_second(5))
    first = tools("search_messages", query=WORD, limit=3)
    then = tools("search_messages", cursor=first["cursor"])
    assert len(first["messages"]) == 3 and len(then["messages"]) == 2 and then["more"] is False
    asked, asked_next = (dict(r.url.params) for r in listed(fake_outlook))
    assert asked["$search"] == f'"{WORD}"' and asked_next == {**asked, "$skip": "3"}


def test_a_folder_goes_on_in_the_same_folder(tools, fake_outlook):
    for folder in ("archive", "inbox"):
        for when in every_second(3):
            fake_outlook.put(mail.outside(subject=folder, receivedDateTime=when), folder)
    first = tools("list_messages", folder="archive", limit=2)
    then = tools("list_messages", cursor=first["cursor"])
    assert [m["subject"] for m in first["messages"] + then["messages"]] == ["archive"] * 3


@BOTH
def test_a_shared_mailbox_with_only_the_cursor(tools, fake_outlook, tool, first):
    deliver(fake_outlook, *every_second(3))
    page = tools(tool, **first, mailbox=SHARED, limit=2)
    then = tools(tool, cursor=page["cursor"])
    assert len(then["messages"]) == 1
    request = listed(fake_outlook)[-1]
    assert request.url.raw_path.startswith(b"/api/v2.0/users/team%40example.com/")
    assert request.headers["x-anchormailbox"] == f"SMTP:{SHARED}"


@BOTH
def test_a_cursor_given_twice_asks_for_the_same_page(tools, fake_outlook, tool, first):
    deliver(fake_outlook, *every_second(6))
    cursor = tools(tool, **first, limit=2)["cursor"]
    once, again = tools(tool, cursor=cursor), tools(tool, cursor=cursor)
    assert ids(once) == ids(again) and once["more"] is again["more"] is True
    assert listed(fake_outlook)[-1].url == listed(fake_outlook)[-2].url
    # Also once the page after it was read.
    tools(tool, cursor=once["cursor"])
    assert ids(tools(tool, cursor=cursor)) == ids(once)


@BOTH
def test_a_page_may_be_short_or_empty_with_more_to_come(tools, fake_outlook, tool, first):
    deliver(fake_outlook, *every_second(3))
    link = "https://outlook.office.com/api/v2.0/me/messages?$top=2&$skip={}"
    fake_outlook.next_link = link.format(50)
    page = tools(tool, **first, limit=2)
    fake_outlook.next_link = link.format(1)
    empty = tools(tool, cursor=page["cursor"])
    assert empty["messages"] == [] and empty["more"] is True
    assert len(tools(tool, cursor=empty["cursor"])["messages"]) == 2


# ── the end ──────────────────────────────────────────────────────────────────


@BOTH
def test_a_link_already_followed_ends_the_paging(tools, fake_outlook, tool, first):
    deliver(fake_outlook, *every_second(6))
    page = tools(tool, **first, limit=2)
    second = tools(tool, cursor=page["cursor"])
    fake_outlook.next_link = str(listed(fake_outlook)[-1].url)  # the page that was just followed
    third = tools(tool, cursor=second["cursor"])
    assert len(third["messages"]) == 2 and third["more"] is False and "cursor" not in third


def test_a_page_that_links_to_itself_ends_the_paging(tools, fake_outlook):
    deliver(fake_outlook, *every_second(6))
    page = tools("list_messages", limit=2)
    fake_outlook.next_link = str(listed(fake_outlook)[-1].url.copy_set_param("$skip", 2))
    out = tools("list_messages", cursor=page["cursor"])
    assert out["more"] is False and "cursor" not in out


def test_a_link_back_to_the_start_ends_one_round_later(tools, fake_outlook):
    """As reported to Microsoft: the last page links to the first instead of to none. The
    first call had no link, so that page comes twice, and its link was followed before."""
    deliver(fake_outlook, *every_second(4))
    first = tools("list_messages", limit=2)
    fake_outlook.next_link = str(listed(fake_outlook)[-1].url)
    last = tools("list_messages", cursor=first["cursor"])
    assert last["more"] is True
    again = tools("list_messages", cursor=last["cursor"])
    assert ids(again) == ids(first) and again["more"] is False and "cursor" not in again


# ── the other arguments ──────────────────────────────────────────────────────


REPEATED = [
    ("list_messages", {"limit": 2}, {"folder": "inbox", "limit": 2, "mailbox": "", "since": "", "before": None}),
    (
        "list_messages",
        {"folder": "inbox", "limit": 2, "mailbox": SHARED, "since": "2026-12-01", "before": "2027-01-01"},
        {"mailbox": " Team@Example.com", "since": "2026-12-01T00:00:00Z", "before": "2027-01-01T01:00:00+01:00"},
    ),
    ("search_messages", {"query": WORD, "limit": 2}, {"query": f" {WORD} ", "limit": 2, "mailbox": None}),
    ("search_messages", {"query": WORD, "limit": 2, "mailbox": SHARED}, {"query": "", "mailbox": SHARED}),
]


@pytest.mark.parametrize(("tool", "first", "again"), REPEATED)
def test_the_same_arguments_may_be_repeated(tools, fake_outlook, tool, first, again):
    deliver(fake_outlook, *every_second(3))
    cursor = tools(tool, **first)["cursor"]
    for args in (first, again):
        out = tools(tool, **args, cursor=cursor)
        assert len(out["messages"]) == 1 and out["more"] is False, args


def test_a_limit_is_repeated_as_it_was_read(tools, fake_outlook):
    deliver(fake_outlook, *every_second(120))
    cursor = tools("list_messages")["cursor"]
    assert len(tools("list_messages", limit=20, cursor=cursor)["messages"]) == 20
    cursor = tools("list_messages", limit=500)["cursor"]
    for limit in (500, 100):
        assert len(tools("list_messages", limit=limit, cursor=cursor)["messages"]) == 20


OTHER = [
    ("list_messages", {"folder": "archive"}, "folder"),
    ("list_messages", {"limit": 3}, "limit"),
    ("list_messages", {"limit": 20}, "limit"),
    ("list_messages", {"mailbox": SHARED}, "mailbox"),
    ("list_messages", {"since": "2026-12-02"}, "since"),
    ("list_messages", {"since": "last week"}, "since"),
    ("list_messages", {"before": "2027-01-01"}, "before"),
    ("search_messages", {"query": "Monday"}, "query"),
    ("search_messages", {"query": WORD, "limit": 3}, "limit"),
    ("search_messages", {"mailbox": SHARED}, "mailbox"),
]


@pytest.mark.parametrize(("tool", "other", "named"), OTHER)
def test_another_value_is_refused_by_name(tools, fake_outlook, tool, other, named):
    deliver(fake_outlook, *every_second(3))
    first = {"since": "2026-12-01"} if tool == "list_messages" else {"query": WORD}
    cursor = tools(tool, **first, limit=2)["cursor"]
    out = refused_unasked(fake_outlook, lambda: tools(tool, **other, cursor=cursor))
    assert out["error"].startswith(f"{named} ")
    # The cursor still holds for its own call.
    assert len(tools(tool, cursor=cursor)["messages"]) == 1


@pytest.mark.parametrize("args", [{}, {"query": ""}, {"query": "  "}, {"cursor": ""}, {"limit": 5, "mailbox": SHARED}])
def test_a_search_needs_a_query_or_a_cursor(tools, fake_outlook, args):
    out = refused_unasked(fake_outlook, lambda: tools("search_messages", **args))
    assert "query" in out["error"] and "cursor" in out["error"]


# ── a cursor that no longer holds ────────────────────────────────────────────


@BOTH
def test_a_made_up_cursor(tools, fake_outlook, tool, first):
    deliver(fake_outlook, *every_second(3))
    tools(tool, **first, limit=2)
    for cursor in ("AAAAAAAAAAAAAAAAAAAAAA", "https://outlook.office.com/api/v2.0/me/messages?$skip=2"):
        assert refused_unasked(fake_outlook, lambda: tools(tool, cursor=cursor)) == REFUSED  # noqa: B023


def test_the_other_tools_cursor(tools, fake_outlook):
    deliver(fake_outlook, *every_second(3))
    of_list = tools("list_messages", limit=2)["cursor"]
    of_search = tools("search_messages", query=WORD, limit=2)["cursor"]
    assert refused_unasked(fake_outlook, lambda: tools("list_messages", cursor=of_search)) == REFUSED
    assert refused_unasked(fake_outlook, lambda: tools("search_messages", cursor=of_list)) == REFUSED


@BOTH
def test_an_expired_cursor(tools, service, fake_outlook, tool, first):
    deliver(fake_outlook, *every_second(3))
    now = [1000.0]
    service.pages._clock = lambda: now[0]
    cursor = tools(tool, **first, limit=2)["cursor"]
    now[0] += KEEP_SECONDS
    assert refused_unasked(fake_outlook, lambda: tools(tool, cursor=cursor)) == REFUSED


OTHER_ACCOUNT = {"account": "hal@example.com", "oid": "oid-2"}


async def signs_out_and_in(service):
    await service.disconnect()
    service.connect(session())


async def signs_in_as_another(service):
    service.connect(session(**OTHER_ACCOUNT))


async def signs_in_past_the_store_being_cleared(service):
    """The connection number alone refuses it too."""
    service.store.set(session(**OTHER_ACCOUNT))


async def switches_screening_on(service):
    service.set_screening(True)


async def switches_screening_on_and_off(service):
    service.set_screening(True)
    service.set_screening(False)


async def switches_past_the_store_being_cleared(service):
    service.screening.set_enabled(True)


@BOTH
@pytest.mark.parametrize(
    "person",
    [
        signs_out_and_in,
        signs_in_as_another,
        signs_in_past_the_store_being_cleared,
        switches_screening_on,
        switches_screening_on_and_off,
        switches_past_the_store_being_cleared,
    ],
)
def test_a_cursor_from_before(tools, service, fake_outlook, tool, first, person):
    deliver(fake_outlook, *every_second(3))
    cursor = tools(tool, **first, limit=2)["cursor"]
    asyncio.run(person(service))
    assert refused_unasked(fake_outlook, lambda: tools(tool, cursor=cursor)) == REFUSED


@BOTH
def test_a_cursor_after_a_disconnect(tools, service, fake_outlook, tool, first):
    deliver(fake_outlook, *every_second(3))
    cursor = tools(tool, **first, limit=2)["cursor"]
    asyncio.run(service.disconnect())
    assert refused_unasked(fake_outlook, lambda: tools(tool, cursor=cursor)) == REFUSED


@BOTH
def test_a_page_got_while_the_person_signs_in_again_gives_no_way_on(
    tools, service, fake_outlook, monkeypatch, tool, first
):
    """The link is the earlier account's: it must not be kept as the new one's."""
    deliver(fake_outlook, *every_second(3))
    view = service.gate.view_messages

    async def meanwhile(*args):
        service.connect(session(**OTHER_ACCOUNT))
        return await view(*args)

    monkeypatch.setattr(service.gate, "view_messages", meanwhile)
    out = tools(tool, **first, limit=2)
    assert len(service.pages) == 0
    assert refused_unasked(fake_outlook, lambda: tools(tool, cursor=out["cursor"])) == REFUSED


# ── each page is a first call to the policy ──────────────────────────────────


@BOTH
def test_mail_switched_off_between_pages(tools, service, fake_outlook, tool, first):
    deliver(fake_outlook, *every_second(3))
    cursor = tools(tool, **first, limit=2)["cursor"]
    service.update_policy({"levels": {"mail": None}})
    for held in (cursor, "made up"):
        out = refused_unasked(fake_outlook, lambda: tools(tool, cursor=held))  # noqa: B023
        assert out == refused_unasked(fake_outlook, lambda: tools(tool, **first))
        assert "this needs mail:readonly" in out["error"]


@BOTH
def test_a_shared_mailbox_taken_off_the_list_between_pages(tools, service, fake_outlook, tool, first):
    deliver(fake_outlook, *every_second(3))
    cursor = tools(tool, **first, mailbox=SHARED, limit=2)["cursor"]
    service.update_policy({"sharedMailboxes": []})
    for args in ({}, {"mailbox": SHARED}):
        out = refused_unasked(fake_outlook, lambda: tools(tool, cursor=cursor, **args))  # noqa: B023
        assert "not a listed shared mailbox" in out["error"]


# ── the link stays in the service ────────────────────────────────────────────


def test_nothing_shows_or_keeps_a_link(tools, fake_outlook, caplog, tmp_path):
    caplog.set_level(logging.DEBUG, "lollo_outlook")
    caplog.set_level(logging.DEBUG, "lollo_common")
    for when in every_second(5):
        fake_outlook.put(mail.outside(subject="Lunch", body="<p>KNOWNWORD</p>", receivedDateTime=when))
    first = tools("search_messages", query="KNOWNWORD", mailbox=SHARED, limit=2)
    then = tools("search_messages", cursor=first["cursor"])
    refused = tools("search_messages", query="other", cursor=then["cursor"])
    link = str(listed(fake_outlook)[-1].url)
    assert "KNOWNWORD" in link and "skip" in link
    for out in (first, then):
        assert not [w for w in ("knownword", "team", "example", "skip", "https") if w in out["cursor"].lower()]
        assert set(out) == {"note", "messages", "more", "cursor"}
    for out in (first, then, refused):
        assert not [w for w in ("skip", "nextLink", "outlook.office.com", SHARED) if w in json.dumps(out)]
    ours = "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("lollo"))
    files = b"".join(p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()).decode("utf-8", "replace")
    assert files
    for word in ("KNOWNWORD", "skip", "outlook.office.com/api", first["cursor"], then["cursor"]):
        assert word not in ours and word not in files, word


# ── what agents are told ─────────────────────────────────────────────────────


@pytest.mark.parametrize("name", ["list_messages", "search_messages"])
def test_the_descriptions_say_how_to_go_on(service, name):
    tool = next(t for t in service_tools(service) if t.name == name)
    for words in ("more is true", "cursor", "alone or with the same arguments", "start again", "twice or be missed"):
        assert words in tool.description, words
    schema = tool.model_dump(mode="json")["input_schema"]
    assert not schema.get("required") and "cursor" in schema["properties"]
    assert schema["properties"]["limit"].get("default") is None
