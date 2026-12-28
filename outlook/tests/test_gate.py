"""Screening mail before an agent reads it, through the real tools over /mcp with a
fake Graph and a fake screen (openspec: outlook/mail-screening)."""

import ast
import asyncio
import inspect
import json
import logging
import time

import pytest
from starlette.testclient import TestClient

from lollo_outlook import gate as gate_module
from lollo_outlook import mcp_tools, sharepoint_tools, teams_search, teams_tools
from lollo_outlook.app import create_app
from lollo_outlook.config import HTTP_TIMEOUT_SECONDS
from lollo_outlook.gate import LIST_WAIT_SECONDS, PENDING, READ_WAIT_SECONDS

from . import mail
from .conftest import PEER, EMAIL, ORIGIN, call_tool, connect, verdict
from .mail import STRANGER, person

HIDDEN = verdict("suspect", "hidden_text@own")
STEERS = verdict("high", "hidden_text@own", "steers_assistant@own")
BAD = "<p>KNOWN_TEXT flagged</p>"
FILE = {"id": "a1", "name": "KNOWN_FILE.pdf", "contentType": "application/pdf", "size": 3, "contentBytes": "QUJD"}


def wait_for(done, seconds=5.0):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.01)


@pytest.fixture
def screened(service, fake_screen):
    """Screening on, with a screen that flags any email holding the word `flagged`."""
    connect(service)
    service.update_policy({"levels": {"mail": "drafts", "calendar": "readonly", "tasks": "readonly"}})
    service.gate.use_account(EMAIL)
    service.screening.set_enabled(True)
    fake_screen.rules = {"flagged": HIDDEN}
    return service


@pytest.fixture
def tools(screened, authenticator):
    with TestClient(create_app(screened, authenticator, ORIGIN), base_url=ORIGIN, client=PEER) as client:
        yield lambda name, **args: call_tool(client, name, args)


def withheld(out, sender=STRANGER):
    """The answer says it is withheld, and holds no word of the item."""
    text = json.dumps(out)
    assert "Only the user can release it" in text and f"{ORIGIN}/outlook/#withheld" in text
    assert not [word for word in ("KNOWN", "flagged", "Lunch") if word in text], text
    if sender:
        assert sender in text
    return True


# ── the switch ───────────────────────────────────────────────────────────────


def test_switched_off_nothing_is_sent_or_withheld(screened, tools, fake_outlook, fake_screen):
    screened.screening.set_enabled(False)
    mid = fake_outlook.put(mail.failed(subject="KNOWN", body=BAD), attachments=[FILE])
    out = tools("read_message", message_id=mid)
    assert out["body"] == "KNOWN_TEXT flagged" and "screen" not in out
    assert tools("list_messages")["messages"][0]["subject"] == "KNOWN"
    assert tools("list_attachments", message_id=mid)["attachments"][0]["name"] == "KNOWN_FILE.pdf"
    assert fake_screen.asked == []
    # Nor are the transport headers asked for.
    assert all("$expand" not in r.url.params for r in fake_outlook.requests)


# ── a single message ─────────────────────────────────────────────────────────


def test_a_strangers_clean_mail_passes(tools, fake_outlook, fake_screen):
    mid = fake_outlook.put(mail.outside())
    out = tools("read_message", message_id=mid)
    assert (out["subject"], out["body"], out["screen"]) == ("Lunch", "Friday?", "clean")
    assert "untrusted" in out["note"] and "codes" not in out
    [asked] = fake_screen.asked
    assert (asked.sender, asked.sender_verified, asked.own_part_trusted) == (STRANGER, True, False)


@pytest.mark.parametrize("got", [HIDDEN, STEERS, verdict("suspect", "hidden_text@own", complete=False)])
@pytest.mark.parametrize("make", [mail.outside, mail.inside, mail.failed])
def test_a_strangers_flagged_mail_is_withheld(tools, fake_outlook, fake_screen, got, make):
    fake_screen.rules = {"flagged": got}
    mid = fake_outlook.put(make(subject="KNOWN", body=BAD), attachments=[FILE])
    out = tools("read_message", message_id=mid)
    assert withheld(out, None) and "hidden_text@own" in out["codes"] and out["screen"] == got.level
    assert set(out) == {"id", "from", "received", "isRead", "screen", "codes", "withheld", "note"}


@pytest.mark.parametrize("sender", ['"accounts payable"@example.com', "/o=Example/cn=Recipients/cn=hal", ""])
@pytest.mark.parametrize("complete", [True, False])
def test_a_sender_that_cannot_be_read_counts_as_unverified(
    screened, tools, fake_outlook, fake_screen, sender, complete
):
    """The screen is told of no sender then, so it can't say so itself."""
    fake_screen.rules = {"": verdict(complete=complete)}
    mid = fake_outlook.put(mail.failed(sender, subject="KNOWN"))
    for out in (tools("read_message", message_id=mid), tools("list_messages")["messages"][0]):
        assert withheld(out, sender="") and out["codes"] == ["sender_unverified@own"] and out["screen"] == "suspect"
    item = screened.screening.withheld()[0]
    assert item.sender == ""
    screened.screening.release(item.key)
    assert tools("read_message", message_id=mid)["subject"] == "KNOWN"


def test_an_unreadable_sender_keeps_what_else_was_found_and_a_draft_stays_own(tools, fake_outlook, fake_screen):
    fake_screen.rules = {"flagged": STEERS}
    mid = fake_outlook.put(mail.failed('"a b"@example.com', body=BAD))
    out = tools("read_message", message_id=mid)
    assert out["screen"] == "high" and set(out["codes"]) == {
        "hidden_text@own", "steers_assistant@own", "sender_unverified@own"
    }
    unaddressed = fake_outlook.put(mail.message("", isDraft=True, subject="Mine"))
    assert tools("read_message", message_id=unaddressed)["subject"] == "Mine"


ODD = '"pay me"@evil.example'


@pytest.mark.parametrize("addresses", [[ODD], [STRANGER, ODD]])
@pytest.mark.parametrize("complete", [True, False])
def test_a_reply_to_that_cannot_be_read_counts_as_another_domain(
    screened, tools, fake_outlook, fake_screen, addresses, complete
):
    """The screen is not told of it then, so it can't say so itself."""
    fake_screen.rules = {"": verdict(complete=complete)}
    mid = fake_outlook.put(mail.outside(subject="KNOWN", replyTo=[mail.person(a) for a in addresses]))
    for out in (tools("read_message", message_id=mid), tools("list_messages")["messages"][0]):
        assert withheld(out) and out["codes"] == ["reply_to_differs@own"] and out["screen"] == "suspect"
        assert "evil" not in json.dumps(out)


def test_a_release_covers_only_the_reply_to_the_person_saw(screened, tools, fake_outlook):
    def put(*addresses):
        return fake_outlook.put(mail.outside(subject="KNOWN", replyTo=[mail.person(a) for a in addresses]))

    plain, odd, other = put(), put(ODD), put('"pay me"@other.example')
    assert tools("read_message", message_id=plain)["subject"] == "KNOWN"
    assert withheld(tools("read_message", message_id=odd))
    [item] = screened.screening.withheld()
    screened.screening.release(item.key)
    assert tools("read_message", message_id=odd)["subject"] == "KNOWN"
    assert withheld(tools("read_message", message_id=other))


def test_an_unreadable_reply_to_keeps_what_else_was_found_and_trusted_mail_is_told(tools, fake_outlook, fake_screen):
    fake_screen.rules = {"flagged": STEERS}
    strange = fake_outlook.put(mail.failed('"a b"@example.com', body=BAD, replyTo=[mail.person(ODD)]))
    out = tools("read_message", message_id=strange)
    assert out["screen"] == "high" and set(out["codes"]) == {
        "hidden_text@own", "steers_assistant@own", "sender_unverified@own", "reply_to_differs@own"
    }
    own = fake_outlook.put(mail.outside(mail.ME, subject="Mine", replyTo=[mail.person(ODD)]))
    out = tools("read_message", message_id=own)
    assert out["subject"] == "Mine" and out["screen"] == "suspect" and out["codes"] == ["reply_to_differs@own"]


def test_an_unreadable_reply_to_is_delivered_when_the_screen_gives_no_answer(tools, fake_outlook, fake_screen):
    fake_screen.down = True
    mid = fake_outlook.put(mail.outside(subject="KNOWN", replyTo=[mail.person(ODD)]))
    out = tools("read_message", message_id=mid)
    assert out["subject"] == "KNOWN" and out["screen"] == "unscreened"


def test_a_message_in_any_folder_or_shared_mailbox_is_screened(screened, tools, fake_outlook):
    screened.update_policy({"levels": {"mail": "readonly"}, "sharedMailboxes": ["team@example.com"]})
    for folder in ("archive", "sentitems", "drafts", "junkemail"):
        assert withheld(tools("read_message", message_id=fake_outlook.put(mail.outside(body=BAD), folder)))
    mid = fake_outlook.put(mail.outside(subject="KNOWN", body=BAD))
    assert withheld(tools("read_message", message_id=mid, mailbox="team@example.com"))
    assert {w.mailbox for w in screened.screening.withheld()} == {"", "team@example.com"}


def test_a_ranged_list_is_screened_like_any_other(screened, tools, fake_outlook):
    """openspec: outlook/mail-listing, the range changes nothing about screening."""
    screened.update_policy({"levels": {"mail": "readonly"}, "sharedMailboxes": ["team@example.com"]})
    fake_outlook.put(mail.outside(subject="KNOWN", body=BAD, receivedDateTime="2026-12-10T09:00:00Z"))
    fake_outlook.put(mail.outside(receivedDateTime="2026-12-11T09:00:00Z"))
    fake_outlook.put(mail.outside(receivedDateTime="2026-11-10T09:00:00Z"))
    for mailbox in (None, "team@example.com"):
        out = tools("list_messages", mailbox=mailbox, since="2026-12-01", before="2027-01-01")
        clean, flagged = out["messages"]
        assert (clean["subject"], clean["screen"]) == ("Lunch", "clean")
        assert withheld(flagged) and flagged["screen"] == "suspect" and out["more"] is False
    assert all(r.url.params["$filter"] for r in fake_outlook.calls("GET", "/messages"))


@pytest.mark.parametrize(("tool", "first"), [("list_messages", {}), ("search_messages", {"query": "Friday"})])
def test_a_later_page_is_screened_like_the_first(tools, fake_outlook, tool, first):
    """openspec: outlook/mail-paging. Its link asks for the transport headers too."""
    fake_outlook.put(mail.outside(subject="KNOWN", body="<p>KNOWN_TEXT flagged Friday</p>"))
    for _ in range(3):
        fake_outlook.put(mail.outside())
    page = tools(tool, **first, limit=2)
    assert [m["screen"] for m in page["messages"]] == ["clean", "clean"]
    clean, flagged = tools(tool, cursor=page["cursor"])["messages"]
    assert (clean["subject"], clean["screen"]) == ("Lunch", "clean")
    assert withheld(flagged) and flagged["screen"] == "suspect"
    # The sender check read the headers of the second page: DMARC passed.
    assert "sender_unverified@own" not in flagged["codes"]
    assert all("0x007D" in r.url.params["$expand"] for r in fake_outlook.calls("GET", "/messages"))


def test_a_listed_sender_is_trusted_only_when_verified(screened, tools, fake_outlook):
    screened.screening.set_trusted(STRANGER)
    out = tools("read_message", message_id=fake_outlook.put(mail.outside(subject="KNOWN", body=BAD)))
    assert out["body"] == "KNOWN_TEXT flagged" and (out["screen"], out["codes"]) == ("suspect", ["hidden_text@own"])
    assert "withheld" not in out and screened.screening.withheld() == []
    for forged in (mail.failed, mail.forged_result, mail.forged_internal):
        assert withheld(tools("read_message", message_id=fake_outlook.put(forged(subject="KNOWN", body=BAD))))


def test_the_persons_own_forward_carries_the_codes(tools, fake_outlook, fake_screen):
    fake_screen.rules = {"flagged": verdict("suspect", "hidden_text@forwarded")}
    body = "<p>What do you think?</p><p>---------- Forwarded message ---------<br>From: X &lt;x@example.com&gt;<br>Subject: Y<br></p><p>flagged</p>"
    out = tools("read_message", message_id=fake_outlook.put(mail.outside(EMAIL, body=body)))
    assert out["body"].startswith("What do you think?") and "flagged" in out["forwarded"]
    assert out["codes"] == ["hidden_text@forwarded"]
    assert fake_screen.asked[0].own_part_trusted


@pytest.mark.parametrize("make", [mail.draft, mail.sent])
def test_the_persons_drafts_and_sent_mail_are_trusted(tools, fake_outlook, fake_screen, make):
    out = tools("read_message", message_id=fake_outlook.put(make(body=BAD), "sentitems"))
    assert out["body"] == "KNOWN_TEXT flagged" and out["codes"] == ["hidden_text@own"]
    assert fake_screen.asked[0].sender_verified


def test_a_list_without_headers_does_not_make_forged_mail_the_persons_own(
    screened, tools, fake_outlook, fake_screen, monkeypatch
):
    """Graph may leave the headers out of a list: then the message itself is asked for."""
    listed = screened.client.list_messages

    async def bare(*a, **k):
        data = await listed(*a, **k)
        return {"value": [{k: v for k, v in m.items() if k != "internetMessageHeaders"} for m in data["value"]]}

    monkeypatch.setattr(screened.client, "list_messages", bare)
    fake_screen.rules = {"flagged": HIDDEN}
    fake_outlook.put(mail.failed(EMAIL, subject="KNOWN", body=BAD))
    assert withheld(tools("list_messages")["messages"][0], sender=EMAIL)
    fake_outlook.put(mail.sent(subject="Mine", body=BAD))
    assert "Mine" in [m.get("subject") for m in tools("list_messages")["messages"]]


def test_text_past_what_was_sent_is_never_given(tools, fake_outlook, fake_screen):
    out = tools("read_message", message_id=fake_outlook.put(mail.outside(body="<p>" + "word " * 20_000 + "LAST</p>")))
    assert out["shortened"] is True and "LAST" not in json.dumps(out)
    assert fake_screen.asked[0].cut and "LAST" not in fake_screen.asked[0].html


# ── failures ─────────────────────────────────────────────────────────────────


def test_a_screen_that_is_down_never_stops_mail_and_is_asked_again(screened, tools, fake_outlook, fake_screen):
    fake_screen.down = True
    mid = fake_outlook.put(mail.outside(subject="KNOWN", body=BAD))
    out = tools("read_message", message_id=mid)
    assert out["body"] == "KNOWN_TEXT flagged" and out["screen"] == "unscreened"
    assert screened.screening.unscreened_last_day() == 1
    fake_screen.down = False
    assert withheld(tools("read_message", message_id=mid))


def test_without_the_model_fixed_checks_still_withhold(tools, fake_outlook, fake_screen):
    fake_screen.rules = {"flagged": verdict("suspect", "hidden_text@own", complete=False), "": verdict(complete=False)}
    assert withheld(tools("read_message", message_id=fake_outlook.put(mail.outside(subject="KNOWN", body=BAD))))
    assert tools("read_message", message_id=fake_outlook.put(mail.outside()))["screen"] == "unscreened"


@pytest.mark.parametrize("after", ["down", "late", "clean_without_the_model"])
def test_a_withheld_item_stays_withheld_when_the_screen_fails(screened, tools, fake_outlook, fake_screen, after):
    fake_screen.rules = {"flagged": verdict("suspect", "hidden_text@own", complete=False)}
    mid = fake_outlook.put(mail.outside(subject="KNOWN", body=BAD))
    assert withheld(tools("read_message", message_id=mid))
    if after == "down":
        fake_screen.down = True
    elif after == "late":
        screened.gate._read_wait, fake_screen.gate = 0.1, asyncio.Event()
    else:
        fake_screen.rules = {"flagged": verdict(complete=False)}
    out = tools("read_message", message_id=mid)
    assert withheld(out) and out["codes"] == ["hidden_text@own"]
    screened.gate._incomplete.clear()
    screened.gate._list_wait = 0.5
    row = tools("list_messages")["messages"][0]
    assert "subject" not in row and "preview" not in row
    assert len(screened.screening.withheld()) == 1 and not screened.screening.unscreened_last_day()
    # Released, it is delivered whatever the screen does.
    screened.screening.release(screened.screening.withheld()[0].key)
    assert tools("read_message", message_id=mid)["subject"] == "KNOWN"


def test_a_message_no_request_can_be_made_of_is_withheld(tools, fake_outlook, fake_screen, monkeypatch):
    monkeypatch.setattr(gate_module, "message_request", lambda *a, **kw: None)
    out = tools("read_message", message_id=fake_outlook.put(mail.outside(subject="KNOWN", body=BAD)))
    assert withheld(out) and (out["screen"], out["codes"]) == ("suspect", [])
    assert fake_screen.asked == []
    own = tools("read_message", message_id=fake_outlook.put(mail.outside(EMAIL, body=BAD)))
    assert own["screen"] == "suspect" and "bodyNote" in own


def test_a_read_waits_only_so_long(screened, tools, fake_outlook, fake_screen):
    screened.gate._read_wait = 0.05
    fake_screen.gate = asyncio.Event()
    out = tools("read_message", message_id=fake_outlook.put(mail.outside()))
    assert (out["body"], out["screen"]) == ("Friday?", "unscreened")


# ── no side door ─────────────────────────────────────────────────────────────


def drafts(fake_outlook):
    return [r for r in fake_outlook.requests if "/createreply" in r.url.path or "/createforward" in r.url.path]


def test_a_withheld_message_has_no_side_door_until_released(screened, tools, fake_outlook):
    screened.update_policy({"levels": {"mail": "send"}})
    mid = fake_outlook.put(mail.outside(subject="KNOWN", body=BAD), attachments=[FILE])

    def doors():
        return [
            tools("list_attachments", message_id=mid),
            tools("download_attachment", message_id=mid, attachment_id="a1"),
            tools("create_reply_draft", message_id=mid, comment="hi"),
            tools("create_forward_draft", message_id=mid, to=["hal@example.com"]),
        ]

    assert all("error" in out and withheld(out) for out in doors())
    # Organizing works as before, and releases nothing.
    assert tools("mark_read", message_id=mid)["ok"] and tools("set_flag", message_id=mid)["ok"]
    assert tools("set_categories", message_id=mid, categories=["x"])["ok"]
    assert tools("move_message", message_id=mid, destination_folder_id="sentitems")["ok"]
    [mid] = fake_outlook.mail
    assert withheld(tools("read_message", message_id=mid)) and all(withheld(out) for out in doors())
    assert drafts(fake_outlook) == []

    [item] = screened.screening.withheld()
    assert (item.sender, item.subject, item.kind) == (STRANGER, "KNOWN", "message")
    assert screened.screening.release(item.key)
    files, file, reply, forward = doors()
    assert files["attachments"] == [{"id": "a1", "name": "KNOWN_FILE.pdf", "contentType": "application/pdf", "size": 3}]
    assert (file["name"], file["contentBytes"]) == ("KNOWN_FILE.pdf", "QUJD")
    assert reply["id"] == forward["id"] == "new1" and len(drafts(fake_outlook)) == 2


def test_a_name_that_was_not_screened_is_not_shown(tools, fake_outlook):
    many = [{**FILE, "id": f"a{i}", "name": f"f{i:02}.pdf"} for i in range(25)]
    mid = fake_outlook.put(mail.outside(), attachments=many)
    names = [a["name"] for a in tools("list_attachments", message_id=mid)["attachments"]]
    assert names[:20] == [f"f{i:02}.pdf" for i in range(20)] and names[20:] == [None] * 5
    out = tools("download_attachment", message_id=mid, attachment_id="a24")
    assert out["name"] is None and out["contentBytes"] == "QUJD"


def test_a_file_over_the_limit_is_refused_before_its_content_is_fetched(tools, fake_outlook):
    """The service has 256 MB: the whole of a large file, in base64, could end it."""
    limit = 8 * 1024 * 1024
    big, fits = {**FILE, "size": limit + 1}, {**FILE, "id": "a2", "size": limit}
    mid = fake_outlook.put(mail.outside(), attachments=[big, fits])
    out = tools("download_attachment", message_id=mid, attachment_id="a1")
    assert "over the" in out["error"] and "contentBytes" not in out
    asked = fake_outlook.calls("GET", "/attachments/a1")
    assert asked and all("ContentBytes" not in r.url.params["$select"] for r in asked)
    assert tools("download_attachment", message_id=mid, attachment_id="a2")["contentBytes"] == "QUJD"


def test_a_file_name_is_screened(tools, fake_outlook):
    mid = fake_outlook.put(mail.outside(), attachments=[{**FILE, "name": "flagged KNOWN.pdf"}])
    assert withheld(tools("read_message", message_id=mid))


# ── releases ─────────────────────────────────────────────────────────────────


def test_a_release_covers_that_content_only_and_survives_a_move(screened, tools, fake_outlook):
    mid = fake_outlook.put(mail.outside(body=BAD))
    assert withheld(tools("read_message", message_id=mid))
    screened.screening.release(screened.screening.withheld()[0].key)
    out = tools("read_message", message_id=mid)
    assert out["released"] is True and out["body"] == "KNOWN_TEXT flagged" and out["codes"] == ["hidden_text@own"]
    other = fake_outlook.put(mail.outside(body=BAD + "<p>more</p>"))
    assert withheld(tools("read_message", message_id=other))
    screened.update_policy({"levels": {"mail": "organize"}})
    tools("move_message", message_id=mid, destination_folder_id="archive")
    moved = list(fake_outlook.mail)[-1]
    assert moved != mid and tools("read_message", message_id=moved)["released"] is True


# ── lists and searches ───────────────────────────────────────────────────────


def test_a_list_shows_a_withheld_message_without_subject_or_preview(tools, fake_outlook):
    for m in (mail.outside(subject="One"), mail.outside(subject="KNOWN", body=BAD), mail.outside(subject="Three")):
        fake_outlook.put(m)
    for out in (tools("list_messages"), tools("search_messages", query="KNOWN_TEXT")):
        three, two, one = out["messages"]
        assert (one["subject"], three["subject"]) == ("One", "Three") and one["preview"] == "Friday?"
        assert withheld(two) and "subject" not in two and "preview" not in two


def test_a_long_list_answers_in_time_and_the_next_one_has_the_verdicts(screened, tools, fake_outlook, fake_screen):
    screened.gate._list_wait = 0.3
    fake_screen.gate = asyncio.Event()
    for i in range(30):
        fake_outlook.put(mail.outside(subject=f"KNOWN {i}", body=f"<p>{i}</p>"))
    start = time.monotonic()
    out = tools("list_messages", limit=30)["messages"]
    assert time.monotonic() - start < 5
    assert [m["screen"] for m in out] == [PENDING] * 30 and "KNOWN" not in json.dumps(out)
    assert out[0]["from"] == STRANGER and out[0]["received"]
    assert fake_screen.most == 3, "lists leave the judge a free place"
    # A read does not stand in the list's line.
    last = fake_outlook.put(mail.outside(subject="Urgent"))
    screened.gate._read_wait = 5
    fake_screen.rules = {"Urgent": verdict()}
    asked = len(fake_screen.asked)
    fake_screen.open()
    assert tools("read_message", message_id=last)["subject"] == "Urgent"
    wait_for(lambda: not screened.gate._jobs)
    assert fake_screen.most <= 4 and len(fake_screen.asked) == 31 and asked == 3
    screened.gate._list_wait = 5
    again = tools("list_messages", limit=30)["messages"]
    assert {m["screen"] for m in again} == {"clean"} and len(fake_screen.asked) == 31


def test_a_read_takes_its_message_out_of_the_lists_line(screened, tools, fake_outlook, fake_screen):
    screened.gate._list_wait = screened.gate._read_wait = 0.2
    fake_screen.gate = asyncio.Event()
    ids = [fake_outlook.put(mail.outside(subject=f"S{i}")) for i in range(10)]
    tools("list_messages")
    waiting = next(i for i, mid in enumerate(ids) if f"S{i}" not in {r.subject for r in fake_screen.asked})
    tools("read_message", message_id=ids[waiting])
    assert fake_screen.asked[-1].subject == f"S{waiting}" and fake_screen.most == 4
    fake_screen.open()
    wait_for(lambda: not screened.gate._jobs)
    assert len(fake_screen.asked) == 10, "each was screened once"


def test_a_list_asks_outlook_for_few_attachment_names_at_once(screened, tools, fake_outlook, monkeypatch):
    real, running, most = screened.client.attachment_names, 0, 0

    async def names(*a):
        nonlocal running, most
        running += 1
        most = max(most, running)
        await asyncio.sleep(0.01)
        running -= 1
        return await real(*a)

    monkeypatch.setattr(screened.client, "attachment_names", names)
    for i in range(20):
        fake_outlook.put(mail.outside(subject=f"S{i}"), attachments=[FILE])
    out = tools("list_messages", limit=50)["messages"]
    assert {m["screen"] for m in out} == {"clean"} and most == gate_module.LISTS_AT_ONCE


def test_listing_again_while_a_slow_screen_works_keeps_no_more_in_memory(screened, tools, fake_outlook, fake_screen):
    screened.gate._list_wait = 0.3
    fake_screen.gate = asyncio.Event()
    for i in range(20):
        fake_outlook.put(mail.outside(subject=f"S{i}"))
    for _ in range(3):
        assert {m["screen"] for m in tools("list_messages", limit=50)["messages"]} == {PENDING}
    # One task for each screening, and none for a call that was answered.
    wait_for(lambda: len(screened.gate._background) == len(screened.gate._jobs) == 20)
    fake_screen.open()
    wait_for(lambda: not screened.gate._jobs)


@pytest.mark.parametrize("how", ["off", "disconnect"])
def test_switching_off_or_disconnecting_ends_what_is_queued(screened, tools, fake_outlook, fake_screen, how):
    screened.gate._list_wait = 0.3
    fake_screen.gate = asyncio.Event()
    for i in range(20):
        fake_outlook.put(mail.outside(subject=f"S{i}"))
    tools("list_messages", limit=50)
    asked = len(fake_screen.asked)
    stop = (lambda: screened.set_screening(False)) if how == "off" else (lambda: asyncio.ensure_future(screened.disconnect()))
    fake_screen.in_app(stop)
    wait_for(lambda: not screened.gate._jobs and not screened.gate._background)
    fake_screen.open()
    time.sleep(0.1)
    assert len(fake_screen.asked) == asked == 3
    out = tools("list_messages", limit=50)
    assert "screen" not in out["messages"][0] if how == "off" else "Not connected" in out["error"]


@pytest.mark.anyio
@pytest.mark.parametrize("how", ["off", "disconnect"])
async def test_a_call_under_way_sends_nothing_after_that(screened, fake_outlook, fake_screen, monkeypatch, how):
    mid = fake_outlook.put(mail.outside(), attachments=[FILE])

    async def names(*a):
        screened.set_screening(False) if how == "off" else await screened.disconnect()
        return [FILE]

    monkeypatch.setattr(screened.client, "attachment_names", names)
    if how == "off":
        assert (await screened.gate.read_message(mid))[1].text is not None
    else:
        with pytest.raises(gate_module.LostAccess):
            await screened.gate.read_message(mid)
    assert fake_screen.asked == []
    await screened.aclose()


@pytest.mark.anyio
async def test_a_call_keeps_the_switch_it_started_with(screened, fake_outlook, fake_screen, monkeypatch):
    screened.screening.set_enabled(False)
    plain = gate_module._plain

    async def switched_on(*a):
        screened.screening.set_enabled(True)
        return await plain(*a)

    monkeypatch.setattr(gate_module, "_plain", switched_on)
    assert [v.text.subject for v in await screened.gate.view_events([event(), event()])] == ["Review", "Review"]
    screened.screening.set_enabled(False)
    mid, got = fake_outlook.put(mail.outside()), screened.client.get_message

    async def then_on(*a, **k):
        screened.screening.set_enabled(True)
        return await got(*a, **k)

    monkeypatch.setattr(screened.client, "get_message", then_on)
    # It was asked for without headers, so it can't be judged.
    assert (await screened.gate.read_message(mid))[1].screen == {} and fake_screen.asked == []
    await screened.aclose()


def test_the_same_content_is_screened_once(tools, fake_outlook, fake_screen):
    for _ in range(5):
        fake_outlook.put(mail.outside())
    assert len(tools("list_messages")["messages"]) == 5
    assert len(fake_screen.asked) == 1


def test_a_list_does_not_ask_a_failing_screen_again_at_once(screened, tools, fake_outlook, fake_screen):
    now = [time.time()]
    screened.gate._now = lambda: now[0]
    fake_screen.rules = {"": verdict(complete=False)}
    fake_outlook.put(mail.outside())
    for _ in range(3):
        assert tools("list_messages")["messages"][0]["screen"] == "unscreened"
    assert len(fake_screen.asked) == 1
    now[0] += gate_module.INCOMPLETE_SECONDS + 1
    fake_screen.rules = {}
    assert tools("list_messages")["messages"][0]["screen"] == "clean"


def test_a_full_line_and_a_message_whose_files_cannot_be_listed_are_pending(
    screened, tools, fake_outlook, fake_screen, monkeypatch
):
    mid = fake_outlook.put(mail.outside(subject="KNOWN"), attachments=[FILE])

    async def gone(*a):
        raise gate_module.OutlookError(404, "gone")

    with monkeypatch.context() as m:
        m.setattr(screened.client, "attachment_names", gone)
        assert tools("list_messages")["messages"][0]["screen"] == PENDING
        assert "404" in tools("read_message", message_id=mid)["error"]
    monkeypatch.setattr(gate_module, "MAX_WAITING", 0)
    assert tools("list_messages")["messages"][0]["screen"] == PENDING
    assert tools("read_message", message_id=mid)["screen"] == "clean"


@pytest.mark.anyio
async def test_stopping_while_screenings_run_ends_them(screened, fake_outlook, fake_screen):
    screened.gate._list_wait = 0.1
    fake_screen.gate = asyncio.Event()
    for i in range(10):
        fake_outlook.put(mail.outside(subject=f"S{i}"))
    rows = (await screened.client.list_messages("inbox", 10, headers=True))["value"]
    assert {v.screen["screen"] for v in await screened.gate.view_messages(rows)} == {PENDING}
    await asyncio.wait_for(screened.aclose(), 2)
    assert not screened.gate._jobs and not screened.gate._background


@pytest.mark.anyio
async def test_another_account_gets_nothing_that_was_under_way(screened, fake_outlook, fake_screen):
    fake_screen.gate = asyncio.Event()
    mid = fake_outlook.put(mail.outside(body=BAD))
    read = asyncio.create_task(screened.gate.read_message(mid))
    while not fake_screen.asked:
        await asyncio.sleep(0.01)
    screened.gate.use_account("hal@example.com")
    fake_screen.open()
    with pytest.raises(gate_module.LostAccess):
        await asyncio.wait_for(read, 2)
    await asyncio.sleep(0.05)
    assert screened.screening.withheld() == [] and not screened.gate._incomplete
    await screened.aclose()


# ── invitations and tasks ────────────────────────────────────────────────────


def event(**over):
    body = {"contentType": "html", "content": over.pop("body", "<p>Agenda</p>")}
    return {
        "subject": "Review",
        "location": {"displayName": "Room 1"},
        "organizer": person(STRANGER),
        "isOrganizer": False,
        "body": body,
        **over,
    }


def test_an_ordinary_invitation_passes_and_says_nothing_of_its_sender(tools, fake_outlook, fake_screen):
    fake_outlook.event = event()
    out = tools("read_event", event_id="e1")
    assert (out["subject"], out["location"], out["body"], out["screen"]) == ("Review", "Room 1", "Agenda", "clean")
    assert fake_screen.asked[0].sender == "" and "Room 1" in fake_screen.asked[0].subject


@pytest.mark.parametrize(
    "over", [{"subject": "KNOWN flagged"}, {"body": BAD}, {"location": {"displayName": "KNOWN flagged"}}]
)
def test_a_flagged_invitation_is_withheld_whoever_organizes_it(screened, tools, fake_outlook, over):
    screened.screening.set_trusted(STRANGER)
    fake_outlook.event = event(**over)
    out = tools("read_event", event_id="e1")
    [row] = tools("list_events", start="2026-01-20T00:00:00", end="2026-01-21T00:00:00")["events"]
    for got in (out, row):
        assert withheld(got)
        assert not {"subject", "location", "attendees", "body"} & set(got)
    assert row["start"] == "2026-01-20T09:00:00"
    busy = tools("find_free_time", start="2026-01-20T00:00:00", end="2026-01-21T00:00:00")["busy"]
    assert busy == [{"start": busy[0]["start"], "end": busy[0]["end"]}]
    [item] = screened.screening.withheld()
    assert item.kind == "event"
    screened.screening.release(item.key)
    assert tools("read_event", event_id="e1")["released"] is True


def test_an_invitation_without_its_text_shows_no_reminder(screened, tools, fake_outlook, fake_screen):
    """openspec: outlook/event-reminders."""
    reminder = {"isReminderOn": True, "reminderMinutesBeforeStart": 15}
    window = {"start": "2026-01-20T00:00:00", "end": "2026-01-21T00:00:00"}
    fake_outlook.event = event(subject="KNOWN flagged", **reminder)
    [row] = tools("list_events", **window)["events"]
    for got in (tools("read_event", event_id="e1"), row):
        assert withheld(got) and "reminderMinutes" not in got
    screened.gate._list_wait = 0.1
    fake_screen.gate = asyncio.Event()
    fake_outlook.event = event(subject="KNOWN too", **reminder)
    [row] = tools("list_events", **window)["events"]
    assert row["screen"] == PENDING and "reminderMinutes" not in row
    fake_screen.open()
    wait_for(lambda: not screened.gate._jobs)
    assert tools("list_events", **window)["events"][0]["reminderMinutes"] == 15


def test_the_persons_own_event_is_not_screened(tools, fake_outlook, fake_screen):
    fake_outlook.event = event(isOrganizer=True, body=BAD)
    out = tools("read_event", event_id="e1")
    assert out["body"] == "KNOWN_TEXT flagged" and "screen" not in out
    busy = tools("find_free_time", start="2026-01-20T00:00:00", end="2026-01-21T00:00:00")["busy"]
    assert busy[0]["subject"] == "Review" and fake_screen.asked == []


# v2.0's task folders: flagged mail is a search folder there, not one of them.
LISTS = [
    {"id": "mine", "name": "Garden", "isDefaultFolder": False},
    {"id": "list1", "name": "Tasks", "isDefaultFolder": True},
]


def test_tasks_in_a_list_this_account_does_not_name_carry_no_text(screened, tools, fake_outlook, fake_screen):
    fake_outlook.task_lists = LISTS
    fake_outlook.task = {"title": "KNOWN", "body": {"contentType": "text", "content": "KNOWN_TEXT"}}
    for list_id in ("other", "MINE"):
        [row] = tools("list_tasks", list_id=list_id)["tasks"]
        for out in (row, tools("read_task", task_id="t1", list_id=list_id)):
            assert out["id"] == "t1" and out["status"] == "notStarted"
            assert "KNOWN" not in json.dumps(out) and "read the message itself" in out["taskNote"]
    for args in ({}, {"list_id": "list1"}, {"list_id": "mine"}):
        assert tools("list_tasks", **args)["tasks"][0]["subject"] == "KNOWN"
        assert tools("read_task", task_id="t1", **args)["body"] == "KNOWN_TEXT"
    assert fake_screen.asked == []
    screened.screening.set_enabled(False)
    assert tools("list_tasks", list_id="other")["tasks"][0]["subject"] == "KNOWN"


def test_a_task_is_read_by_the_list_it_is_in_not_the_one_named(screened, tools, fake_outlook):
    fake_outlook.task_lists = LISTS
    fake_outlook.task = {"title": "KNOWN", "parentFolderId": "flagged-mail"}
    for args in ({}, {"list_id": "list1"}):
        out = tools("read_task", task_id="t1", **args)
        assert "KNOWN" not in json.dumps(out) and "read the message itself" in out["taskNote"]
    fake_outlook.task = {"title": "KNOWN", "parentFolderId": "mine"}
    assert tools("read_task", task_id="t1", list_id="other")["subject"] == "KNOWN"


# ── what agents can't do, and what is kept ───────────────────────────────────


def test_no_tool_changes_or_shows_screening(service):
    tools = asyncio.run(mcp_tools.build_server(service).list_tools())
    for tool in tools:
        words = json.dumps([tool.name, tool.model_dump(mode="json").get("input_schema") or {}]).lower()
        assert not [w for w in ("screen", "trust", "release", "withh") if w in words], tool.name


def test_no_tool_shows_or_changes_the_sign_in_or_its_hosts(service):
    tools = asyncio.run(mcp_tools.build_server(service).list_tools())
    for tool in tools:
        words = json.dumps([tool.name, tool.model_dump(mode="json").get("input_schema") or {}]).lower()
        assert not [w for w in ("host", "signin", "sign_in", "sign-in", "cookie", "token", "proxy") if w in words], tool.name
    source = inspect.getsource(mcp_tools)
    assert "hosts" not in source and "signin" not in source and "proxy" not in source


THIRD_PARTY = {"subject", "bodyPreview", "body", "uniqueBody", "title", "location", "name", "contentType"}
# SharePoint's: its client cleans the names and gives a page's markup, the gate the text.
THIRD_PARTY |= {"Title", "Name", "CanvasContent1", "WikiField", "Path", "HitHighlightedSummary"}

# Teams': teams_rules.py gives a chat's topic and names, teams_messages.py a message's text.
TEAMS = {"topic", "displayName", "content", "attachments", "from", "lastMessagePreview", "Summary", "members"}


def reads_of_third_party_text(source: str, words: set[str] = THIRD_PARTY) -> list[str]:
    """Where a tool takes a third party's words from an answer itself: x.get("subject")
    or x["subject"] read. Writing them into what a tool sends is fine."""
    found = []
    for node in ast.walk(ast.parse(source)):
        key = None
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("get", "pop"):
            key = node.args[0] if node.args else None
        elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load):
            key = node.slice
        if isinstance(key, ast.Constant) and key.value in words:
            found.append(f"{key.value} at line {node.lineno}")
    return found


def test_no_tool_reads_third_party_text_itself():
    assert reads_of_third_party_text('m.get("subject")') and reads_of_third_party_text('m["body"]["content"]')
    assert not reads_of_third_party_text('patch["subject"] = subject')
    assert reads_of_third_party_text('row.get("CanvasContent1")')
    assert reads_of_third_party_text(inspect.getsource(mcp_tools)) == []
    assert reads_of_third_party_text(inspect.getsource(sharepoint_tools)) == []
    assert reads_of_third_party_text('row.get("topic")', TEAMS) and reads_of_third_party_text('row["attachments"]', TEAMS)
    for module in (teams_tools, teams_search):
        assert reads_of_third_party_text(inspect.getsource(module), THIRD_PARTY | TEAMS) == []


def test_a_pages_markup_and_title_go_from_the_tool_only_to_the_gate():
    """What sharepoint_read_page answers of the page is read from the gate's view."""
    source = inspect.getsource(sharepoint_tools)
    assert source.count("source.markup") == 1 and "page_text, source.markup" in source
    assert source.count("source.title") == 1 and "gate.view_page(source.title" in source
    assert source.count("text.parts[") == 1 and '"body": view.text.own' in source


def test_nothing_of_a_message_is_logged_or_its_text_stored(
    screened, tools, fake_outlook, fake_screen, caplog, tmp_path
):
    caplog.set_level(logging.DEBUG, "lollo_outlook")
    caplog.set_level(logging.DEBUG, "lollo_common")
    mid = fake_outlook.put(mail.outside(subject="KNOWN_SUBJECT", body=BAD), attachments=[FILE])
    assert withheld(tools("read_message", message_id=mid))
    fake_screen.down = True
    other = fake_outlook.put(mail.outside(subject="KNOWN_SUBJECT", body="<p>KNOWN_TEXT</p>"))
    assert tools("read_message", message_id=other)["screen"] == "unscreened"
    ours = "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("lollo"))
    assert "level=suspect codes=hidden_text@own" in ours and "level=unscreened" in ours
    assert "KNOWN" not in ours and STRANGER not in ours
    files = b"".join(p.read_bytes() for p in tmp_path.rglob("*") if p.is_file())
    assert b"KNOWN_SUBJECT" in files and b"KNOWN_TEXT" not in files and b"KNOWN_FILE" not in files


def test_waits_fit_in_a_tool_call():
    # Lettuce's MCP bridge ends a call after 120 s; Graph itself may take its whole timeout.
    assert HTTP_TIMEOUT_SECONDS + max(LIST_WAIT_SECONDS, READ_WAIT_SECONDS) < 120
