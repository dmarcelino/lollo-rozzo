"""From Planner's tasks to what an agent may have of them (openspec planner-access, D10).
Pure, but for `PlannerNames`, which asks for the names a task holds only the ids of. Logs
nothing.

Everything a colleague wrote is given as a reader would see it: on one line for a title, a
bucket or a name, and through lollo_common.mailtext when a description holds markup.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any
from urllib.parse import unquote, urlsplit

from lollo_common.text import encodable, one_line, visible

from .config import MAX_ANSWER_CHARS
from .levels import is_planner_id
from .paging import answer_size
from .planner_client import NAMES_AT_ONCE, NotThere, PlannerClient
from .sharepoint_pages import clean, visible_text
from .teams_client import is_user_id, together

MAX_TITLE = 255
MAX_NAME = 120
MAX_DESCRIPTION = 12_000
MAX_MARKUP = 256 * 1024
MAX_CHECKLIST = 100
MAX_LINKS = 20
MAX_LINK = 2_000
# How many assignees a list shows of a task; one read alone shows them all.
SHOWN_ASSIGNEES = 10
# How long a plan's title and buckets, and a person's name, are kept in memory.
PLAN_SECONDS = 300
NAME_SECONDS = 86_400
MAX_KEPT = 2_000
BUCKET_PAGES = 5

SOMEONE = "someone else"
THE_USER = "the user"
# What Planner shows for its numbers.
PRIORITIES = ((1, "urgent"), (4, "important"), (7, "medium"), (10, "low"))
# Each "<", with the tag or comment it opens, if any. Bounded, so that it reads forward only.
_OPENS = re.compile(r"<(?:!--|/?([a-zA-Z][a-zA-Z0-9]*)([\s/][^<>]{0,1000})?>)?")
_CLOSES = re.compile(r"</([a-zA-Z][a-zA-Z0-9]*)")
# HTML's elements: "<hal@example.com>" and "<https://example.com>" are none, but text.
_ELEMENTS = frozenset(
    """a abbr acronym address applet area article aside audio b base basefont bdi bdo big blink blockquote body br button
    canvas caption center cite code col colgroup data datalist dd del details dfn dialog dir div dl dt em embed fieldset
    figcaption figure font footer form frame frameset h1 h2 h3 h4 h5 h6 head header hgroup hr html i iframe img input ins kbd
    label legend li link main map mark marquee math menu meta meter nav nobr noembed noframes noscript object ol optgroup
    option output p param picture plaintext pre progress q rp rt ruby s samp script search section select slot small source
    span strike strong style sub summary sup svg table tbody td template textarea tfoot th thead time title tr track tt u ul
    var video wbr xmp""".split()
)
# Those people also write as a word to fill in, as in "<title>": a tag only with attributes,
# or when it is closed somewhere.
_WORDS = frozenset(
    """address area article base body button caption data details dir form frame header input label legend link main map mark
    menu object option output param picture plaintext progress search section select source summary table template textarea
    time title track var video xmp""".split()
)


@dataclass(frozen=True)
class Plan:
    """What a task's plan and bucket are called; "" for what can't be read."""

    title: str
    buckets: dict[str, str]


def assignees(task: dict[str, Any]) -> tuple[str, ...]:
    """Who a task is assigned to, by lowercase id: whatever stands there counts as someone,
    also when it is no id this knows."""
    found = task.get("assignments")
    if not isinstance(found, dict):
        return ()
    return tuple(dict.fromkeys(str(key).lower() for key in found if not str(key).startswith("@")))


def is_own(task: dict[str, Any], me: str) -> bool:
    """Whether the person is the task's only assignee: who created it doesn't matter."""
    return assignees(task) == (me.lower(),)


def progress(value: Any) -> str:
    if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
        return "not started"
    return "completed" if value >= 100 else "in progress"


def priority(value: Any) -> str | None:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        return None
    return next((name for most, name in PRIORITIES if value <= most), None)


def title_of(row: dict[str, Any], key: str = "title") -> str:
    return one_line(row.get(key), MAX_TITLE) or "(no title)"


def _time(value: Any) -> str | None:
    return one_line(value, 40) or None


def shown_as(task: dict[str, Any], names: dict[str, str], me: str) -> dict[str, str]:
    """What each assignee is called in an answer, by id."""
    return {who: names.get(who) or (THE_USER if who == me.lower() else SOMEONE) for who in assignees(task)}


def summary(
    task: dict[str, Any], plan: Plan | None, names: dict[str, str], me: str, listed: bool, most: int | None = SHOWN_ASSIGNEES
) -> dict[str, Any]:
    """A task as a list gives it. `plan` is None when the plan could not be read."""
    people = assignees(task)
    shown = list(shown_as(task, names, me).values())
    bucket = plan.buckets.get(str(task.get("bucketId"))) if plan else None
    out: dict[str, Any] = {
        "id": one_line(task.get("id"), 40),
        "title": title_of(task),
        "plan": {"id": one_line(task.get("planId"), 40), "title": plan.title if plan else None},
        "bucket": bucket,
        "progress": progress(task.get("percentComplete")),
        "priority": priority(task.get("priority")),
        "start": _time(task.get("startDateTime")),
        "due": _time(task.get("dueDateTime")),
        "completed": _time(task.get("completedDateTime")),
        "assignees": shown[:most],
        "assignedToUser": me.lower() in people,
        "usersOwn": is_own(task, me),
        "planListedForWriting": listed,
    }
    if most is not None and len(shown) > most:
        out["moreAssignees"] = len(shown) - most
    return {key: value for key, value in out.items() if value is not None}


def details(raw: dict[str, Any], room: int = MAX_ANSWER_CHARS) -> dict[str, Any]:
    """A task's description, checklist and links, as far as they fit in `room`, and how much
    was left out. Reading long markup takes some milliseconds: call it off the event loop."""
    text, cut = _description(raw.get("description"))
    while (size := answer_size({"description": text})) > room:
        text, cut = text[: len(text) * room // size], True
    out: dict[str, Any] = {"description": text}
    if cut:
        out["shortened"] = True
    room -= size
    items = _entries(raw.get("checklist"))
    items.sort(key=lambda item: str(item[1].get("orderHint") or ""))  # as Planner orders them
    checklist = [{"id": one_line(key, 60), "title": title_of(item), "done": item.get("isChecked") is True} for key, item in items]
    links = [link for key, value in _entries(raw.get("references")) if (link := _link(key, value))]
    for name, left, rows, most in (
        ("checklist", "moreChecklistItems", checklist, MAX_CHECKLIST), ("links", "moreLinks", links, MAX_LINKS)
    ):  # fmt: skip
        fits = 0
        while fits < min(len(rows), most) and (size := answer_size(rows[fits])) <= room:
            room -= size
            fits += 1
        if fits:
            out[name] = rows[:fits]
        if len(rows) > fits:
            out[left] = len(rows) - fits
    return out


def _entries(value: Any) -> list[tuple[str, dict[str, Any]]]:
    return [(key, item) for key, item in value.items() if isinstance(item, dict)] if isinstance(value, dict) else []


def _description(value: Any) -> tuple[str, bool]:
    """The description's visible text, and whether it was shortened. Graph gives it as plain
    text; when it holds markup all the same, it is read as a page would show it, with its
    line breaks kept."""
    if not isinstance(value, str):
        return "", False
    text = encodable(value[:MAX_MARKUP])
    html = _markup(text)
    text = visible_text(re.sub(r"\r\n?|\n", "<br>", html)) if html else clean(visible(text))
    return text[:MAX_DESCRIPTION], len(text) > MAX_DESCRIPTION or len(value) > MAX_MARKUP


def _markup(text: str) -> str:
    """The text as HTML, with every "<" that opens no tag of HTML's written as text; "" when
    none does, and it is no HTML."""
    closed = {name.lower() for name in _CLOSES.findall(text)}
    comments, found = "-->" in text, False

    def one(opens: re.Match[str]) -> str:
        nonlocal found
        name, more = (opens[1] or "").lower(), opens[2]
        is_tag = name in _ELEMENTS and (more is not None or name not in _WORDS or name in closed)
        if is_tag or (opens[0] == "<!--" and comments):
            found = True
            return opens[0]
        return "&lt;" + opens[0][1:]

    html = _OPENS.sub(one, text)
    return html if found else ""


def _link(key: str, value: dict[str, Any]) -> dict[str, str] | None:
    """A link of a task. Graph writes its address as a name, with some characters encoded."""
    address = unquote(key)
    name = one_line(value.get("alias"), MAX_TITLE)
    out = {"name": name or "(no name)"}
    if len(address) <= MAX_LINK and address == one_line(address, MAX_LINK):
        try:
            parts = urlsplit(address)
        except ValueError:
            parts = urlsplit("")
        if parts.scheme in ("http", "https") and parts.hostname:
            out["link"] = address
    return out if name or "link" in out else None


class PlannerNames:
    """What plans, buckets and people are called: kept in memory for a while, since a task
    holds only their ids."""

    def __init__(self, client: PlannerClient, clock: Callable[[], float] = time.monotonic):
        self._client = client
        self._clock = clock
        # By id, the oldest first: when it expires, and what was found.
        self._plans: dict[str, tuple[float, Plan]] = {}
        self._people: dict[str, tuple[float, str]] = {}
        self._clears = 0

    def clear(self) -> None:
        self._clears += 1
        self._plans.clear()
        self._people.clear()

    async def plan(self, plan: str) -> Plan | None:
        """A plan's title and buckets; None when the account can't read it."""
        now = self._clock()
        if (kept := self._plans.get(plan)) and kept[0] > now:
            return kept[1]
        if not is_planner_id(plan):
            return None
        clears = self._clears
        try:
            row, buckets = await together(self._client.plan(plan), self.buckets(plan))
        except NotThere:
            return None
        found = Plan(title_of(row), dict(buckets))
        if clears == self._clears:
            _keep(self._plans, plan, (now + PLAN_SECONDS, found))
        return found

    async def buckets(self, plan: str) -> list[tuple[str, str]]:
        """The id and name of each of a plan's buckets."""
        found, following = [], ""
        for _ in range(BUCKET_PAGES):
            rows, following = await self._client.buckets(plan, following)
            found += [(str(row.get("id")), title_of(row, "name")) for row in rows]
            if not following:
                break
        return found

    async def people(self, wanted: Iterable[str]) -> dict[str, str]:
        """The names of these people, by lowercase id, of whom the directory gives one."""
        now, clears = self._clock(), self._clears
        ids = [person for person in dict.fromkeys(wanted) if is_user_id(person)]
        found = {person: kept[1] for person in ids if (kept := self._people.get(person)) and kept[0] > now}
        missing = [person for person in ids if person not in found]
        asked = await together(
            *(self._some(missing[at : at + NAMES_AT_ONCE]) for at in range(0, len(missing), NAMES_AT_ONCE))
        )
        for names in asked:
            for person, name in names.items():
                if person in missing and (shown := one_line(name, MAX_NAME)):
                    found[person] = shown
                    if clears == self._clears:
                        _keep(self._people, person, (now + NAME_SECONDS, shown))
        return found

    async def _some(self, people: list[str]) -> dict[str, str]:
        try:
            return await self._client.names(people)
        except NotThere:
            return {}  # they are shown as someone else


def _keep[T](kept: dict[str, T], key: str, value: T) -> None:
    kept.pop(key, None)
    while len(kept) >= MAX_KEPT:
        del kept[next(iter(kept))]
    kept[key] = value
