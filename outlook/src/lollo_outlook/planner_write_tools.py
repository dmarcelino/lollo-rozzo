"""The MCP tools that write to Microsoft Planner (openspec planner-access, D7 to D9): create a
task, change one, delete one.

Each reads the task from Microsoft, asks planner_rules.py, and writes through
planner_writer.py, which reads the task and asks the same rules again right before it sends. A write that got no
answer is never repeated: the tool says that it doesn't know, and how to look.

An argument these tools don't know is refused, where the SDK would leave it out without a
word: an agent that gives a plan with a change must not think that it moved the task.
"""

from __future__ import annotations

import asyncio
import re
import uuid
from collections.abc import Awaitable, Callable, Iterable
from datetime import date
from typing import Any

from lollo_common.text import encodable, one_line
from mcp.server.mcpserver.tools import Tool
from mcp.types import ToolAnnotations
from pydantic import ConfigDict, model_validator

from .config import PLANNER_TOOL_SECONDS
from .planner_client import NotThere, PlannerError
from .planner_reader import MAX_DESCRIPTION, MAX_TITLE, assignees, shown_as, title_of
from .planner_rules import Refused, may_assign, may_change, may_create, may_delete, permit
from .planner_tools import CANT_READ, planner_id, problem
from .planner_writer import Changed, Progress, Unknown, etag_of, once_there
from .recipients import recipient_entry
from .service import Service
from .teams_client import together
from .tokens import LostAccess

ME = "me"
# As Planner itself sets them, and what a reader shows for them (planner_reader.py).
PRIORITY = {"urgent": 1, "important": 3, "medium": 5, "low": 9}
PROGRESS = {"not started": 0, "in progress": 50, "completed": 100}
# Microsoft's own limits for one task.
MAX_ITEMS = 20
MAX_PEOPLE = 20

_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")

VISIBLE = "Everyone in the plan sees it, under the user's name. "
FIELDS = (
    "start and due: days as YYYY-MM-DD. priority: urgent, important, medium or low. bucket: an id from "
    "planner_list_buckets, of the same plan. "
)
PEOPLE = (
    'assign: a list of email addresses, or "me" for the user. Anyone but the user needs Planner at manage and has to be on '
    "the user's list of people agents may assign tasks to. "
)
UNKNOWN = "Microsoft gave no answer, so it is not known whether {what}. Look before you try again: {look}."


def _title(value: Any) -> str:
    # Measured whole: one_line's own cut can end up short enough to pass for a title.
    title = one_line(value, len(value) + 1) if isinstance(value, str) else ""
    if not title:
        raise Refused("a task needs a title")
    if len(title) > MAX_TITLE:
        raise Refused(f"that title is too long: at most {MAX_TITLE} characters")
    return title


def _description(value: str) -> str:
    text = encodable(value)
    if len(text) > MAX_DESCRIPTION:  # what a reader gives back, so that nothing is lost in a change
        raise Refused(f"that description is too long: at most {MAX_DESCRIPTION} characters")
    return text


def _named(what: str, value: Any, known: dict[str, int]) -> int:
    found = known.get(value.strip().lower()) if isinstance(value, str) else None
    if found is None:
        raise Refused(f"{what} is one of: {', '.join(known)}")
    return found


def _day(what: str, value: str) -> str | None:
    """A day as Planner's own page writes it, at 10:00 UTC, so that it is the same day almost
    everywhere; None for "", which takes it away."""
    value = value.strip()
    if not value:
        return None
    try:
        if not _DAY.fullmatch(value):
            raise ValueError
        date.fromisoformat(value)
    except ValueError:
        raise Refused(f"{what} is a day such as 2026-12-31") from None
    return f"{value}T10:00:00Z"


def _fields(
    title: str | None, bucket: str | None, start: str | None, due: str | None, priority: str | None, progress: str | None
) -> dict[str, Any]:
    """A task's own fields, of those that were given."""
    out: dict[str, Any] = {}
    if title is not None:
        out["title"] = _title(title)
    if bucket is not None:
        out["bucketId"] = planner_id("bucket", bucket)
    if start is not None:
        out["startDateTime"] = _day("start", start)
    if due is not None:
        out["dueDateTime"] = _day("due", due)
    if out.get("startDateTime") and out.get("dueDateTime") and out["startDateTime"] > out["dueDateTime"]:
        raise Refused("start is after due")
    if priority is not None:
        out["priority"] = _named("priority", priority, PRIORITY)
    if progress is not None:
        out["percentComplete"] = _named("progress", progress, PROGRESS)
    return out


def _new_items(titles: list[str], last: str = "") -> dict[str, Any]:
    """New checklist entries, in order, after the one whose order hint is `last`: a hint is
    the one before it, a space, the one after it (none), and an exclamation mark."""
    out: dict[str, Any] = {}
    for title in titles:
        last = f"{last} !"
        out[str(uuid.uuid4())] = {
            "@odata.type": "microsoft.graph.plannerChecklistItem", "title": _title(title), "isChecked": False, "orderHint": last
        }  # fmt: skip
    if len(out) > MAX_ITEMS:
        raise Refused(f"a checklist has at most {MAX_ITEMS} entries")
    return out


def _addresses(values: Iterable[str], own: str | None) -> list[str]:
    """Bare addresses, lowercase and each once, with "me" for the person's own."""
    out = []
    for value in values:
        address = value.strip().lower()
        if address == ME or (own and address == own.lower()):
            address = ME
        elif address.startswith("@") or recipient_entry(address) != address:
            raise Refused(f"not an email address: {one_line(value, 80)}")
        out.append(address)
    return list(dict.fromkeys(out))


def _assignments(add: Iterable[str], remove: Iterable[str] = ()) -> dict[str, Any]:
    new = {"@odata.type": "#microsoft.graph.plannerAssignment", "orderHint": " !"}
    return {**dict.fromkeys(remove), **{person: dict(new) for person in add}}


def strict(tool: Tool, refusal: str = "") -> Tool:
    """The same tool, refusing arguments it doesn't have: with `refusal`, in those words. What
    was given is never repeated in the answer."""
    known = set(tool.fn_metadata.arg_model.model_fields)

    class Arguments(tool.fn_metadata.arg_model):  # type: ignore[name-defined,misc]
        model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

        @model_validator(mode="before")
        @classmethod
        def _only_known(cls, given: Any) -> Any:
            if refusal and isinstance(given, dict) and not given.keys() <= known:
                raise ValueError(refusal)
            return given

    Arguments.__name__ = tool.fn_metadata.arg_model.__name__
    tool.fn_metadata.arg_model = Arguments
    tool.parameters = Arguments.model_json_schema(by_alias=True)
    return tool


def planner_write_tools(service: Service) -> list[Tool]:
    client, writer, names = service.planner_client, service.planner_writer, service.planner_names

    def check(level: str) -> str:
        return permit(service.policy, service.store.session, level)

    async def answer(
        level: str, what: str, look: str, work: Callable[[str, Progress], Awaitable[None]]
    ) -> dict[str, Any]:
        """What was written, and what went wrong if anything did. `what` was to happen."""
        progress, error = Progress(), None
        try:
            me = check(level)
            async with asyncio.timeout(PLANNER_TOOL_SECONDS), service.graph_turn:
                await work(me, progress)
        except (Refused, PlannerError, LostAccess, TimeoutError) as raised:
            error = raised
        if error is None:
            return {"ok": True, **progress.done}
        left = progress.left
        if progress.waiting or isinstance(error, Unknown):
            whether = f"its {left} was written too" if left else f"the task was {what}"
            said = UNKNOWN.format(what=whether, look=look)
        else:
            why = str(problem(error)["error"]).rstrip(".")
            if isinstance(error, Changed):
                why = "The task changed after it was read, so the change was refused. Read it again before you decide what to do"
            said = f"{why}. " + (f"Its {left} was not written." if left else f"Nothing was {what}.")
        if left:
            again = ", so don't create it again" if what == "created" else ""
            said = f"The task was {what}{again}. {said}"
        return {**progress.done, "error": said}

    async def of_plan(plan: str, bucket: str | None) -> None:
        """A bucket has to be one of the plan's own."""
        if bucket is None:
            return
        try:
            known = await names.buckets(plan)
        except NotThere:
            raise Refused(CANT_READ.format(what="plan")) from None
        if bucket not in (one for one, _ in known):
            raise Refused("that bucket is not one of this plan's; planner_list_buckets gives them")

    def on_the_list(addresses: list[str]) -> None:
        may_assign(service.allowed_assignees(), [address for address in addresses if address != ME])

    async def found(addresses: list[str], me: str) -> list[str]:
        """The one person of each address."""

        async def one(address: str) -> str:
            if address == ME:
                return me
            try:
                people = await client.find(address)
            except NotThere:
                people = []
            if len(people) != 1:
                raise Refused(
                    f"the directory has {'more than one person' if people else 'nobody'} with exactly the address {address}, "
                    "so nobody was added or taken off"
                )
            return people[0]

        return list(dict.fromkeys(await together(*(one(address) for address in addresses))))

    async def read(task: str) -> dict[str, Any]:
        try:
            return await client.task(task)
        except NotThere:
            raise Refused(CANT_READ.format(what="task")) from None

    # -- creating ---------------------------------------------------------------------

    async def planner_create_task(
        plan: str,
        title: str,
        bucket: str | None = None,
        start: str | None = None,
        due: str | None = None,
        priority: str | None = None,
        description: str | None = None,
        checklist: list[str] | None = None,
        assign: list[str] | None = None,
    ) -> dict[str, Any]:
        async def work(me: str, progress: Progress) -> None:
            where = planner_id("plan", plan)
            fields = _fields(title, bucket or None, start or None, due or None, priority or None, None)
            details: dict[str, Any] = {}
            if description:
                details["description"] = _description(description)
            if checklist:
                details["checklist"] = _new_items(checklist)
            people = _addresses(assign or [], service.store.account)
            if len(people) > MAX_PEOPLE:
                raise Refused(f"a task has at most {MAX_PEOPLE} assignees")

            def allowed(now: dict[str, Any]) -> None:
                may_create(service.policy, service.store.session, where, any(one != ME for one in people))
                on_the_list(people)

            allowed({})
            await of_plan(where, bucket or None)
            if people:
                fields["assignments"] = _assignments(await found(people, me))
            task = await writer.create(where, fields, allowed, progress)
            progress.done = {"task": {"id": task, "title": fields["title"]}}
            if details:
                progress.left = " and ".join(details)
                # Still the task this call made, whoever it is for: `create` covers all of it.
                etag = etag_of(await once_there(lambda: client.details(task)))
                await writer.change_details(task, etag, details, allowed, progress, new=True)

        return await answer("create", "created", "planner_list_tasks lists the plan's tasks, planner_read_task one of them", work)

    # -- changing ---------------------------------------------------------------------

    async def planner_update_task(
        task: str,
        title: str | None = None,
        bucket: str | None = None,
        start: str | None = None,
        due: str | None = None,
        priority: str | None = None,
        progress: str | None = None,
        description: str | None = None,
        add_checklist: list[str] | None = None,
        set_checklist: list[dict[str, Any]] | None = None,
        remove_checklist: list[str] | None = None,
        assign: list[str] | None = None,
        unassign: list[str] | None = None,
    ) -> dict[str, Any]:
        async def work(me: str, state: Progress) -> None:
            wanted = planner_id("task", task)
            fields = _fields(title, bucket, start, due, priority, progress)
            text = None if description is None else _description(description)
            in_details = text is not None or bool(add_checklist or set_checklist or remove_checklist)
            people = _addresses(assign or [], service.store.account)
            whom = bool(people or unassign)
            if not fields and not in_details and not whom:
                raise Refused("nothing to change was given")
            check("manage" if whom else "edit")
            on_the_list(people)
            row = await read(wanted)

            def allowed(now: dict[str, Any]) -> None:
                may_change(service.policy, service.store.session, now, whom)
                on_the_list(people)

            allowed(row)
            await of_plan(row["planId"], bucket)
            if whom:
                if change := await staffed(row, me, people, unassign or []):
                    fields["assignments"] = change
            details: dict[str, Any] = {}
            if in_details:
                try:
                    now = await client.details(wanted)
                except NotThere:
                    raise Refused(CANT_READ.format(what="task")) from None
                details = _checklist(now, add_checklist or [], set_checklist or [], remove_checklist or [])
                if text is not None:
                    details["description"] = text
            if not fields and not details:
                raise Refused("the task is already so")
            changed = [_SAID[key] for key in fields]
            if fields:
                if details:
                    etag_of(now)  # a version to change is there, before anything is written
                await writer.change(wanted, etag_of(row), fields, allowed, state)
                state.done = {"changed": changed}
            if details:
                if fields:
                    state.left = " and ".join(details)
                await writer.change_details(wanted, etag_of(now), details, allowed, state)
                state.done = {"changed": [*changed, *details]}

        return await answer("edit", "changed", "planner_read_task gives the task as it is", work)

    async def staffed(row: dict[str, Any], me: str, people: list[str], unassign: list[str]) -> dict[str, Any]:
        """The change of a task's assignees, all of it in one write."""
        now = assignees(row)
        called = shown_as(row, await names.people(now), me) if unassign else {}
        off: list[str] = []
        for value in unassign:
            same = [who for who in now if called[who] == value.strip()]
            if len(same) > 1:
                raise Refused(f"the task has more than one {one_line(value, 80)}; give an email address")
            off += same or await found(_addresses([value], service.store.account), me)
        add = await found(people, me)
        if strangers := [who for who in off if who not in now]:
            raise Refused(f"{len(strangers)} of the people to take off are not assigned to the task; nobody was added or taken off")
        if set(off) & set(add):
            raise Refused("the same person is to be added and taken off")
        new = [who for who in add if who not in now]
        if len(now) - len(set(off)) + len(new) > MAX_PEOPLE:
            raise Refused(f"a task has at most {MAX_PEOPLE} assignees")
        as_given = {str(who).lower(): who for who in row["assignments"]} if off else {}
        return _assignments(new, [as_given[who] for who in off])

    # -- deleting ---------------------------------------------------------------------

    async def planner_delete_task(task: str, title: str) -> dict[str, Any]:
        async def work(me: str, progress: Progress) -> None:
            row = await read(planner_id("task", task))

            def allowed(now: dict[str, Any]) -> None:
                may_delete(service.policy, service.store.session, now)
                if one_line(title, MAX_TITLE) != title_of(now):
                    raise Refused("that id and that title are not of the same task; planner_read_task gives a task's title")

            allowed(row)
            await writer.delete(task, etag_of(row), allowed, progress)
            progress.done = {"deleted": {"id": task, "title": title_of(row)}}

        return await answer("full", "deleted", "planner_read_task can't read a task that is gone", work)

    def tool(fn: Callable[..., Any], title: str, description: str, destructive: bool) -> Tool:
        hints = ToolAnnotations(title=title, read_only_hint=False, destructive_hint=destructive, open_world_hint=True)
        return strict(Tool.from_function(fn, description=description, annotations=hints))

    return [
        tool(
            planner_create_task,
            "Create a Planner task",
            "Create a task in a Microsoft Planner plan the user listed for writing. Needs Planner at create. Without assign it is "
            "nobody's. " + VISIBLE + FIELDS + PEOPLE + f"checklist: up to {MAX_ITEMS} entries. Gives the new task's id. If the answer "
            "says that the task exists without its description, don't create it again.",
            False,
        ),
        tool(
            planner_update_task,
            "Change a Planner task",
            "Change a Microsoft Planner task in a plan the user listed for writing; only what is given changes. Needs Planner at edit "
            "for the user's own tasks (they are the only assignee), and at manage for any other task and to assign or take off "
            "people. What is overwritten can't be brought back: read the task first. " + VISIBLE + FIELDS + 'An empty start or due '
            "takes it away. progress: not started, in progress or completed. description replaces the whole text. add_checklist: "
            "titles of new entries. set_checklist: entries as {id, title, done}, with the id from planner_read_task and what "
            "changes. remove_checklist: ids. " + PEOPLE + "unassign: email addresses, or names exactly as planner_read_task gives "
            "them. A task can't be moved to another plan.",
            True,
        ),
        tool(
            planner_delete_task,
            "Delete a Planner task",
            "Delete one Microsoft Planner task for good: a deleted task can't be recovered. Needs Planner "
            "at full, and a plan the user listed for writing. title: the task's title exactly as planner_read_task gives it; when it "
            "is not that task's, nothing is deleted.",
            True,
        ),
    ]


_SAID = {
    "title": "title", "bucketId": "bucket", "startDateTime": "start", "dueDateTime": "due", "priority": "priority",
    "percentComplete": "progress", "assignments": "assignees",
}  # fmt: skip


def _checklist(now: dict[str, Any], add: list[str], change: list[dict[str, Any]], remove: list[str]) -> dict[str, Any]:
    """The change of a task's checklist, against the entries it has."""
    raw = now.get("checklist")
    known = {key: item for key, item in raw.items() if isinstance(item, dict)} if isinstance(raw, dict) else {}
    out: dict[str, Any] = {}
    for entry in change:
        if not entry.keys() <= {"id", "title", "done"} or not isinstance(entry.get("done", False), bool):
            raise Refused("an entry of set_checklist holds id, and title or done (true or false), and nothing else")
        new: dict[str, Any] = {}
        if "title" in entry:
            new["title"] = _title(entry["title"])
        if "done" in entry:
            new["isChecked"] = entry["done"]
        if not new:
            raise Refused("an entry of set_checklist needs a title or done")
        key = entry.get("id")
        if not isinstance(key, str) or key not in known:
            raise Refused("the checklist has no entry with that id; planner_read_task gives them")
        if key in out:
            raise Refused("set_checklist names the same entry twice; give all of its changes at once")
        out[key] = {"@odata.type": "microsoft.graph.plannerChecklistItem", **new}
    for key in remove:
        if key not in known:
            raise Refused("the checklist has no entry with that id; planner_read_task gives them")
        if key in out:
            raise Refused("the same checklist entry is to be changed and removed")
        out[key] = None
    last = max((str(item.get("orderHint") or "") for item in known.values()), default="")
    out |= _new_items(add, last)
    if len(known) - len(set(remove)) + len(add) > MAX_ITEMS:
        raise Refused(f"a checklist has at most {MAX_ITEMS} entries")
    return {"checklist": out} if out else {}
