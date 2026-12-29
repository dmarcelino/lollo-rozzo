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
from .planner import turn_on as planner_on
from .sharepoint import turn_on as sharepoint_on
from .teams import HAL, LUCIUS, TID, person, quote, turn_on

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


# ── Teams (openspec teams-read-only): every answer is filled by its size ─────


@pytest.fixture
def teams_text(service, text, fake_teams):
    turn_on(service, fake_teams)
    return text


LINK = "https://example.sharepoint.com/sites/planning/Shared%20Documents/" + "x" * 150


def talk(fake_teams, count, words):
    chat = fake_teams.chat("budget", HAL, LUCIUS, topic=SUBJECT)
    files = [{"contentType": "reference", "name": "minutes.docx", "contentUrl": LINK}] * 2
    for number in range(count):
        text = f"<p>plan {number} \"quoted\"</p>" + "<p>Some more words.</p>" * words
        fake_teams.hit(chat, fake_teams.say(chat, HAL, text, number, attachments=[*files, quote(LUCIUS, "A line.\n" * 20)]))
    return chat


def all_pages(teams_text, tool, args, key):
    """Every page's rows, each page passed on whole and saying how to go on."""
    rows, args = [], dict(args)
    for _ in range(80):
        answer = teams_text(tool, **args)
        assert len(answer) < PASSED_ON
        out = json.loads(answer)
        assert out[key] or not out["more"], "every page goes on"
        rows += [row["id"] for row in out[key]]
        if not out["more"]:
            return rows
        args = {"cursor": out["cursor"]}
    raise AssertionError("it never ends")


@pytest.mark.parametrize("words", [0, 40, 640])
def test_every_page_of_a_chat_is_passed_on_whole(teams_text, fake_teams, words):
    chat = talk(fake_teams, 60, words)
    rows = all_pages(teams_text, "teams_read_chat", {"chat": chat}, "messages")
    assert len(rows) == len(set(rows)) == 60


@pytest.mark.parametrize("words", [0, 40, 640])
def test_every_page_of_a_search_is_passed_on_whole(teams_text, fake_teams, words):
    talk(fake_teams, 60, words)
    rows = all_pages(teams_text, "teams_search_chats", {"query": "plan", "limit": 25}, "results")
    assert len(rows) == len(set(rows)) == 60


def test_every_page_of_chats_is_passed_on_whole(teams_text, fake_teams):
    people = [person(number) for number in range(100, 112)]
    for number, who in enumerate(people):
        fake_teams.people[who] = {"name": f"{number} " + "Long Name " * 9, "tid": TID, "upn": f"p{number}@example.com", "roles": []}
    for number in range(80):
        fake_teams.chat("x" * 60 + str(number), *people, topic=None, at=number)
    rows = all_pages(teams_text, "teams_list_chats", {"limit": 50}, "chats")
    assert len(rows) == len(set(rows)) == 80


# ── Planner (openspec planner-access) ─────────────────────────────────────────


@pytest.mark.parametrize("long", [False, True])
def test_every_page_of_planners_lists_is_passed_on_whole(service, text, fake_planner, long):
    planner_on(service, fake_planner)
    people = [person(number) for number in range(100, 120 if long else 101)]
    fake_planner.people.update({who: f"{number} " + "Long Name " * (11 if long else 1) for number, who in enumerate(people)})
    title = 'A "quoted" title ' * (15 if long else 1)
    plan = fake_planner.plan("launch", title, *(f"{number} {title}"[:250] for number in range(1, 80)))
    for number in range(120):
        fake_planner.task(plan, f"t{number}", *people, title=title, dueDateTime="2026-12-01T09:00:00Z")
        fake_planner.plan(f"p{number}", title)
    for tool, args, key, count in (
        ("planner_list_tasks", {"plan": plan}, "tasks", 120), ("planner_list_buckets", {"plan": plan}, "buckets", 79),
        ("planner_list_plans", {}, "plans", 121),
    ):  # fmt: skip
        rows = all_pages(text, tool, args, key)
        assert len(rows) == len(set(rows)) == count


def test_a_task_of_the_longest_kind_is_passed_on_whole(service, text, fake_planner):
    planner_on(service, fake_planner)
    people = [person(number) for number in range(100, 120)]
    fake_planner.people.update({who: f"{number} " + "Long Name " * 11 for number, who in enumerate(people)})
    details = {
        "description": 'Some "quoted" words.\n' * 2_000,
        "checklist": {str(number): {"title": f"{number} " + "Do this " * 12, "isChecked": False} for number in range(100)},
        "references": {f"https%3A//example%2Ecom/{number}/" + "x" * 1_900: {"alias": "The brief " * 20} for number in range(20)},
    }
    task = fake_planner.task(fake_planner.plan("launch"), "poster", *people, details=details, title="Long " * 50)
    answer = text("planner_read_task", task=task)
    out = json.loads(answer)
    assert len(answer) < PASSED_ON and out["task"]["shortened"] is True and out["note"]


# ── SharePoint (openspec sharepoint-read-only) ───────────────────────────────

DOCS = "/sites/finance/Shared Documents"
NAMES = [f"{number} {'Minutes of the quarterly meeting ' * 3}.docx" for number in range(200)]


def test_a_full_folder_is_passed_on_whole_and_says_that_it_was_cut(service, text, fake_sharepoint):
    sharepoint_on(service, "/sites/finance")
    fake_sharepoint.folders.add(DOCS)
    for name in NAMES:
        fake_sharepoint.put(f"{DOCS}/{name}")
    answer = text("sharepoint_list_folder", folder=DOCS)
    out = json.loads(answer)
    assert len(answer) < PASSED_ON and len(out["files"]) > 40 and out["cut"] is True


def test_every_page_of_a_sharepoint_search_is_passed_on_whole(service, text, fake_sharepoint):
    sharepoint_on(service, "/sites/finance")
    for name in NAMES:
        fake_sharepoint.result(f"https://example.sharepoint.com{DOCS}/{name}", name)
    names, args = [], {"query": "minutes", "limit": 50}
    while True:
        answer = text("sharepoint_search", **args)
        assert len(answer) < PASSED_ON
        out = json.loads(answer)
        names += [row["name"] for row in out["results"]]
        if not out["more"]:
            break
        args = {"cursor": out["cursor"]}
    assert len(names) == len(set(names)) == 200
