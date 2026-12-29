"""Who may write what to Planner (openspec planner-access, D2, D3, D5, D7)."""

import itertools
from dataclasses import replace

import pytest

from lollo_outlook.levels import Policy
from lollo_outlook.planner_rules import Refused, may_assign, may_change, may_create, may_delete
from lollo_outlook.recipients import AllowedRecipients
from lollo_outlook.tokens import LostAccess

from .conftest import session
from .planner import planner_id
from .teams import ALFRED, HAL, TID

LISTED, OTHER = planner_id("listed"), planner_id("other")
LEVELS = (None, "readonly", "create", "edit", "manage", "full")
TASKS = {"unassigned": (), "own": (ALFRED,), "shared": (ALFRED, HAL), "a colleague's": (HAL,)}
ME = session(oid=ALFRED, tid=TID)


def policy(level):
    base = Policy(planner_on=True, planner_account=(ALFRED, TID), planner_plans=(LISTED,))
    return replace(base, levels={**base.levels, "planner": level})


def runs(check, *args):
    try:
        check(*args)
    except Refused:
        return False
    return True


@pytest.mark.parametrize(("level", "kind", "plan"), itertools.product(LEVELS, TASKS, (LISTED, OTHER)))
def test_every_level_against_every_write_and_task(level, kind, plan):
    task = {"planId": plan, "assignments": {who: {} for who in TASKS[kind]}}
    at, listed = LEVELS.index(level), plan == LISTED
    manages = listed and at >= LEVELS.index("manage")
    assert runs(may_create, policy(level), ME, plan, False) is (listed and at >= LEVELS.index("create"))
    assert runs(may_create, policy(level), ME, plan, True) is manages
    assert runs(may_change, policy(level), ME, task, False) is (manages or (listed and level == "edit" and kind == "own"))
    assert runs(may_change, policy(level), ME, task, True) is manages
    assert runs(may_delete, policy(level), ME, task) is (listed and level == "full")


def test_a_refusal_names_the_level_or_the_list():
    shared = {"planId": LISTED, "assignments": {ALFRED: {}, HAL: {}}}
    with pytest.raises(Refused, match="needs Planner at manage"):
        may_change(policy("edit"), ME, shared, False)
    with pytest.raises(Refused, match="needs Planner at full"):
        may_delete(policy("manage"), ME, shared)
    for plan in (OTHER, None, "", [LISTED]):
        with pytest.raises(Refused, match="plans agents may write in, on the Outlook page"):
            may_change(policy("full"), ME, {**shared, "planId": plan}, False)


def test_another_account_and_a_service_that_is_off():
    with pytest.raises(Refused):
        may_create(policy("full"), session(oid=HAL, tid=TID), LISTED, False)
    with pytest.raises(Refused, match="Planner is off"):
        may_create(replace(policy("full"), planner_on=False), ME, LISTED, False)
    with pytest.raises(LostAccess):
        may_create(policy("full"), None, LISTED, False)


def test_what_stands_for_an_assignee_counts_as_someone():
    task = {"planId": LISTED, "assignments": {ALFRED.upper(): {}, "not an id": {}}}
    assert not runs(may_change, policy("edit"), ME, task, False)
    assert runs(may_change, policy("edit"), ME, {**task, "assignments": {ALFRED.upper(): {}}}, False)


def test_an_empty_list_allows_nobody():
    with pytest.raises(Refused, match="hal@example.com"):
        may_assign(AllowedRecipients([], "alfred@example.com", empty_allows_all=False), ["hal@example.com"])
    with pytest.raises(Refused, match="lucius@example.org. Nobody was added"):
        may_assign(AllowedRecipients(["@example.com"], None, empty_allows_all=False), ["hal@example.com", "lucius@example.org"])
