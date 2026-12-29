"""Whether an agent may write to Planner (openspec planner-access, D2, D5, D7). Pure: what it
is given decides, and it logs nothing.

|          | creates          | changes       | assigns to   | takes off | deletes  |
|----------|------------------|---------------|--------------|-----------|----------|
| readonly | -                | -             | -            | -         | -        |
| create   | for the person   | -             | self (new)   | -         | -        |
| edit     | for the person   | own tasks     | self (new)   | -         | -        |
| manage   | for anyone listed| any task      | the list     | anyone    | -        |
| full     | for anyone listed| any task      | the list     | anyone    | any task |

All of it in listed plans only. "Own" is a task whose only assignee is the person. The task
these are given is the one read just before the write: what an agent says about a task's plan
or assignees counts for nothing. They run again right before each request is sent, on the task
as read once more (planner_writer.py), since someone may have joined it, or the person changed a
setting, meanwhile.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from .levels import PLANNER, Policy
from .planner_reader import is_own
from .recipients import AllowedRecipients
from .tokens import LostAccess, Session


class Refused(Exception):
    """The person's settings or the arguments don't allow this call."""


def permit(policy: Policy, session: Session | None, level: str) -> str:
    """The connected account's id, when the person lets agents do this."""
    if not policy.planner_on:
        raise Refused("Planner is off. The user can connect it on the Outlook page.")
    if session is None:
        raise LostAccess("Outlook is not connected")
    if not policy.planner_permits(session.oid, session.tid, level):
        raise Refused(
            f"Planner is set to {policy.level(PLANNER) or 'off'}; this needs Planner at {level}. The user can set it on "
            "the Outlook page."
        )
    return session.oid.lower()


def _listed(policy: Policy, plan: Any) -> None:
    if not isinstance(plan, str) or not policy.lists_plan(plan):
        raise Refused(
            "The user doesn't let agents write in this plan. They can add it to the plans agents may write in, on the "
            "Outlook page."
        )


def may_create(policy: Policy, session: Session | None, plan: str, for_others: bool) -> None:
    permit(policy, session, "manage" if for_others else "create")
    _listed(policy, plan)


def may_change(policy: Policy, session: Session | None, task: dict[str, Any], people_change: bool) -> None:
    me = permit(policy, session, "manage" if people_change else "edit")
    _listed(policy, task.get("planId"))
    if not is_own(task, me):
        permit(policy, session, "manage")


def may_delete(policy: Policy, session: Session | None, task: dict[str, Any]) -> None:
    permit(policy, session, "full")
    _listed(policy, task.get("planId"))


def may_assign(allowed: AllowedRecipients, addresses: Iterable[str]) -> None:
    """All of them, or nobody is added."""
    if outside := allowed.outside(addresses):
        raise Refused(
            f"Not on the list of people agents may assign tasks to: {', '.join(outside)}. Nobody was added. The user can "
            "change the list on the Outlook page; it is not the one for mail."
        )
