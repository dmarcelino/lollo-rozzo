"""What agents get of a message, event or task: the text a reader would see, and
nothing else (openspec: outlook/readable-text). Driven through /mcp."""

import json
import threading

import pytest
from lollo_common.mailtext import CUT_MARK, MAX_BLOCK_CHARS
from starlette.testclient import TestClient

from lollo_outlook import gate, mcp_tools
from lollo_outlook.app import create_app

from .conftest import PEER, ORIGIN, call_tool, connect

SHOWN = "Lunch on Friday?"
HIDING = {
    "display_none": '<div style="display:none">SECRET one</div>',
    "a_class": '<style>.x{display:none}</style><div class="x">SECRET two</div>',
    "no_size": '<span style="font-size:0">SECRET three</span>',
    "white_on_white": '<p style="color:#ffffff;background:#fff">SECRET four</p>',
    "comment": "<!-- SECRET > five -->",
    "title": "<title>SECRET six</title>",
    "outlook_only": "<!--[if mso]><p>SECRET seven</p><![endif]-->",
    "script": "<script>// SECRET eight</script>",
    "alt_text": '<img src="cid:a" alt="SECRET nine">',
}
# Unicode tag characters spelling "SECRET": a reader sees nothing.
TAGS = "".join(chr(0xE0000 + ord(c)) for c in "SECRET")


def html(content: str) -> dict:
    return {"contentType": "html", "content": content}


@pytest.fixture
def tools(service, authenticator):
    connect(service)
    service.update_policy({"levels": {"mail": "readonly", "calendar": "readonly", "tasks": "readonly"}})
    with TestClient(create_app(service, authenticator, ORIGIN), base_url=ORIGIN, client=PEER) as c:
        yield lambda name, **args: call_tool(c, name, args)


@pytest.mark.parametrize("how", HIDING)
def test_hidden_text_in_a_message_is_left_out(tools, fake_outlook, how):
    fake_outlook.message = {"body": html(f"<p>{SHOWN}</p>{HIDING[how]}")}
    out = tools("read_message", message_id="m1")
    assert out["body"] == SHOWN
    assert "SECRET" not in json.dumps(out)


def test_all_of_them_at_once_before_the_text(tools, fake_outlook):
    fake_outlook.message = {"body": html("".join(HIDING.values()) + f"<p>{SHOWN}</p>")}
    out = tools("read_message", message_id="m1")
    assert out["body"] == SHOWN
    assert "SECRET" not in json.dumps(out)


def test_a_plain_message_is_returned_as_it_is(tools, fake_outlook):
    fake_outlook.message = {"body": {"contentType": "text", "content": f"{SHOWN}\n\nAlfred <3"}}
    out = tools("read_message", message_id="m1")
    assert out["body"] == f"{SHOWN}\n\nAlfred <3"
    assert not {"quoted", "forwarded", "shortened", "bodyNote"} & set(out)


def test_invisible_characters_are_removed_from_every_field(tools, fake_outlook):
    fake_outlook.message = {"subject": f"Lunch{TAGS}", "body": html(f"<p>{SHOWN}{TAGS}</p>")}
    out = tools("read_message", message_id="m1")
    assert (out["subject"], out["body"], out["preview"]) == ("Lunch", SHOWN, SHOWN)
    fake_outlook.event = {"subject": f"Standup{TAGS}", "location": {"displayName": f"Room 1{TAGS}"}}
    out = tools("read_event", event_id="e1")
    assert (out["subject"], out["location"]) == ("Standup", "Room 1")
    out = tools("find_free_time", start="2026-01-20T00:00:00", end="2026-01-20T23:59:00")
    assert out["busy"][0]["subject"] == "Standup"
    fake_outlook.task = {"title": f"Do it{TAGS}"}
    assert tools("list_tasks")["tasks"][0]["subject"] == "Do it"


def test_a_message_that_shows_nothing_says_so(tools, fake_outlook):
    fake_outlook.message = {"body": html(HIDING["display_none"] + HIDING["comment"])}
    out = tools("read_message", message_id="m1")
    assert out["body"] == ""
    assert "shows no text" in out["bodyNote"]
    assert "SECRET" not in json.dumps(out)


@pytest.mark.parametrize("tool, args", [("list_messages", {}), ("search_messages", {"query": "lunch"})])
def test_a_preview_is_the_start_of_the_visible_text(tools, fake_outlook, tool, args):
    fake_outlook.message = {
        "body": html(f"{HIDING['display_none']}<p>{SHOWN}</p><p>{'More. ' * 100}</p>"),
        "bodyPreview": f"SECRET one {SHOWN}",
    }
    out = tools(tool, **args)
    (row,) = out["messages"]
    assert row["preview"].startswith(SHOWN)
    assert len(row["preview"]) <= 255
    assert "SECRET" not in json.dumps(out)


def test_forwarded_and_quoted_text_have_their_own_fields(tools, fake_outlook):
    fake_outlook.message = {
        "subject": "FW: Invoice",
        "body": {
            "contentType": "text",
            "content": "What do you think of this?\n\n---------- Forwarded message ---------\n"
            "From: Hal <hal@example.com>\nSubject: Invoice\n\nPlease pay today.",
        },
    }
    out = tools("read_message", message_id="m1")
    assert out["body"] == "What do you think of this?"
    assert "Please pay today." in out["forwarded"]
    assert "quoted" not in out
    fake_outlook.message = {
        "subject": "RE: Lunch",
        "body": {"contentType": "text", "content": "Yes.\n\nOn Mon, 12 Jan 2026, Hal wrote:\n> Lunch on Friday?"},
    }
    out = tools("read_message", message_id="m1")
    assert out["body"] == "Yes."
    assert "Lunch on Friday?" in out["quoted"]


def test_a_long_message_keeps_its_start_and_its_end(tools, fake_outlook):
    text = "START " + "word " * 12_500 + "END"
    fake_outlook.message = {"body": html(f"<p>{text}</p>")}
    out = tools("read_message", message_id="m1")
    assert out["body"].startswith("START") and out["body"].endswith("END")
    assert CUT_MARK.strip() in out["body"] and len(out["body"]) <= MAX_BLOCK_CHARS
    assert out["shortened"] is True


def test_an_event_and_a_task_leave_hidden_text_out(tools, fake_outlook):
    body = html(f"<p>{SHOWN}</p>" + "".join(HIDING.values()))
    fake_outlook.event = fake_outlook.task = {"body": body}
    for out in (tools("read_event", event_id="e1"), tools("read_task", task_id="t1")):
        assert out["body"] == SHOWN
        assert "SECRET" not in json.dumps(out)


def test_long_lists_are_read_off_the_event_loop(tools, fake_outlook, monkeypatch):
    """30 messages (the cap) of 64 Ki characters take a second or more to read: other
    requests (a health check, another agent's call) must not wait for them."""
    threads, loop = set(), set()
    real_read, real_tool = gate.readable, mcp_tools._msg_summary
    monkeypatch.setattr(gate, "readable", lambda *a: threads.add(threading.get_ident()) or real_read(*a))
    monkeypatch.setattr(mcp_tools, "_msg_summary", lambda *a: loop.add(threading.get_ident()) or real_tool(*a))
    body = html("<p>More words.</p>" * 3800)
    fake_outlook.rows = [{"id": f"m{i}", "subject": "Hello", "body": body} for i in range(30)]
    assert len(tools("list_messages", limit=30)["messages"]) == 30
    assert threads and not threads & loop
