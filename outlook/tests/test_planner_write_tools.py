"""The tools that write to Planner through the real app (openspec planner-access, spec
planner-writing)."""

import asyncio
import logging

import httpx
import pytest
from starlette.testclient import TestClient

from lollo_outlook import planner_write_tools, planner_writer
from lollo_outlook.app import create_app

from .conftest import EMAIL, ORIGIN, PEER, call_raw, call_tool
from .planner import planner_id, turn_on
from .teams import ALFRED, HAL, LUCIUS

CREATE, UPDATE, DELETE = "planner_create_task", "planner_update_task", "planner_delete_task"
HALS, LUCIUSS = "hal@example.com", "lucius@example.com"


@pytest.fixture
def client(service, authenticator):
    with TestClient(create_app(service, authenticator, ORIGIN), base_url=ORIGIN, client=PEER) as client:
        yield client


@pytest.fixture
def plan(service, fake_planner, monkeypatch):
    """A listed plan, with Planner at full; a test sets the level it needs."""
    monkeypatch.setattr(planner_writer, "NEW_WAIT", 0)
    plan = fake_planner.plan("launch", "Launch", "To do", "Done")
    turn_on(service, fake_planner, plan, level="full")
    return plan


@pytest.fixture
def at(service):
    def at(level, *assignees):
        service.update_policy({"levels": {"planner": level}, "plannerAssignees": list(assignees)})

    return at


def people(fake, task):
    return set(fake.tasks[task]["assignments"])


def joins_after(service, fake, task, reads):
    """Hal is added to the task once it has been read this many times."""
    answer, left = fake._handle, [reads]

    def handle(request):
        response = answer(request)
        if request.method == "GET" and request.url.path.endswith(f"/tasks/{task}"):
            left[0] -= 1
            if left[0] == 0:
                fake.change(task, assignments={ALFRED: {}, HAL: {}})
        return response

    for one in (service.planner_client, service.planner_writer):
        one._http = httpx.AsyncClient(transport=httpx.MockTransport(handle))


# -- the level and the list -----------------------------------------------------


def test_a_tool_above_the_level_writes_nothing(client, fake_planner, plan, at):
    task = fake_planner.task(plan, "poster", ALFRED)
    for level, tool, args, needs in (
        ("readonly", CREATE, {"plan": plan, "title": "x"}, "create"),
        ("create", UPDATE, {"task": task, "title": "x"}, "edit"),
        ("edit", UPDATE, {"task": task, "assign": ["me"]}, "manage"),
        ("edit", UPDATE, {"task": task, "unassign": ["Alfred"]}, "manage"),
        ("manage", DELETE, {"task": task, "title": "poster"}, "full"),
    ):
        at(level)
        error = call_tool(client, tool, args)["error"]
        assert f"needs Planner at {needs}" in error and "Outlook page" in error
    assert fake_planner.wrote == []


def test_a_plan_that_is_not_listed(service, client, fake_planner, plan):
    task = fake_planner.task(plan, "poster", ALFRED)
    service.update_policy({"plannerPlans": []})
    for tool, args in ((CREATE, {"plan": plan, "title": "x"}), (UPDATE, {"task": task, "title": "x"}), (DELETE, {"task": task, "title": "poster"})):
        assert "plans agents may write in, on the Outlook page" in call_tool(client, tool, args)["error"]
    assert fake_planner.wrote == [] and "error" not in call_tool(client, "planner_read_task", {"task": task})


def test_a_setting_changed_while_it_reads_stops_the_write(service, client, fake_planner, plan):
    task = fake_planner.task(plan, "poster", ALFRED)
    ask = service.planner_client.details

    async def details(wanted):
        service.update_policy({"plannerPlans": []})
        return await ask(wanted)

    service.planner_client.details = details
    assert "plans agents may write in" in call_tool(client, UPDATE, {"task": task, "description": "x"})["error"]
    assert fake_planner.wrote == []


# -- creating -------------------------------------------------------------------


def test_create_makes_a_task_for_nobody_or_for_the_person(client, fake_planner, plan, at):
    at("create")
    out = call_tool(client, CREATE, {"plan": plan, "title": " Print\nflyers "})
    task = out["task"]["id"]
    assert out == {"ok": True, "task": {"id": task, "title": "Print flyers"}} and people(fake_planner, task) == set()
    for who in ("me", EMAIL.upper()):
        assert people(fake_planner, call_tool(client, CREATE, {"plan": plan, "title": "x", "assign": [who]})["task"]["id"]) == {ALFRED}


def test_create_with_everything(client, fake_planner, plan, at):
    at("create")
    bucket = fake_planner.buckets[plan][1]["id"]
    args = {
        "plan": plan, "title": "Print", "bucket": bucket, "start": "2026-12-01", "due": "2026-12-31", "priority": "important",
        "description": "Two\nlines", "checklist": ["Paper", "Ink"],
    }  # fmt: skip
    task = call_tool(client, CREATE, args)["task"]["id"]
    assert fake_planner.wrote[0][2] == {
        "planId": plan, "title": "Print", "bucketId": bucket, "startDateTime": "2026-12-01T10:00:00Z",
        "dueDateTime": "2026-12-31T10:00:00Z", "priority": 3,
    }  # fmt: skip
    got = call_tool(client, "planner_read_task", {"task": task})["task"]
    assert got["description"] == "Two\nlines" and [item["title"] for item in got["checklist"]] == ["Paper", "Ink"]


@pytest.mark.parametrize("level", ["create", "edit"])
def test_a_task_for_a_colleague_needs_manage(client, fake_planner, plan, at, level):
    at(level, HALS)
    assert "needs Planner at manage" in call_tool(client, CREATE, {"plan": plan, "title": "x", "assign": ["me", HALS]})["error"]
    assert fake_planner.requests == []
    at("manage", HALS)
    task = call_tool(client, CREATE, {"plan": plan, "title": "x", "assign": ["me", HALS]})["task"]["id"]
    assert people(fake_planner, task) == {ALFRED, HAL}


def test_a_bucket_of_another_plan_is_refused(client, fake_planner, plan):
    other = fake_planner.buckets[fake_planner.plan("other")][0]["id"]
    task = fake_planner.task(plan, "poster", ALFRED)
    for tool, args in ((CREATE, {"plan": plan, "title": "x", "bucket": other}), (UPDATE, {"task": task, "bucket": other})):
        assert "not one of this plan's" in call_tool(client, tool, args)["error"]
    assert fake_planner.wrote == []


@pytest.mark.parametrize("given", [httpx.Response(403), httpx.ReadTimeout("x")])
def test_a_task_whose_description_fails_is_named(client, fake_planner, plan, given):
    fake_planner.write_status = [None, given]
    out = call_tool(client, CREATE, {"plan": plan, "title": "x", "description": "y"})
    assert out["task"]["id"] in fake_planner.tasks and "don't create it again" in out["error"] and "ok" not in out
    assert ("not known whether its description" if isinstance(given, Exception) else "Its description was not written") in out["error"]


def test_the_details_of_a_new_task_may_take_a_moment(service, client, fake_planner, plan):
    fake_planner.status = [("/details", httpx.Response(404))]
    out = call_tool(client, CREATE, {"plan": plan, "title": "x", "description": "y"})
    assert "Its description was not written" in out["error"] and len(fake_planner.asked("/details")) == 3


def test_a_new_task_that_is_not_there_at_once_gets_its_description(service, client, fake_planner, plan):
    """Its details may be there before the task itself is."""
    answer, missing = fake_planner._handle, [2]

    def handle(request):
        if request.method == "GET" and request.url.path.rsplit("/", 1)[-1] in fake_planner.tasks and missing[0]:
            missing[0] -= 1
            return httpx.Response(404)
        return answer(request)

    service.planner_client._http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    task = call_tool(client, CREATE, {"plan": plan, "title": "x", "description": "y"})["task"]["id"]
    assert fake_planner.details[task]["description"] == "y" and missing == [0]


def test_a_create_without_an_answer_is_not_repeated(client, fake_planner, plan):
    fake_planner.write_status = [httpx.ReadTimeout("x")]
    error = call_tool(client, CREATE, {"plan": plan, "title": "x"})["error"]
    assert "not known whether the task was created" in error and "planner_list_tasks" in error and len(fake_planner.wrote) == 1


def test_a_call_stopped_while_a_write_is_out_says_that_it_does_not_know(service, client, fake_planner, plan, monkeypatch):
    monkeypatch.setattr(planner_write_tools, "PLANNER_TOOL_SECONDS", 0.3)
    reads = fake_planner._handle

    async def handle(request):
        if request.method != "GET":
            await asyncio.sleep(5)
        return reads(request)

    service.planner_writer._http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    assert "not known whether the task was created" in call_tool(client, CREATE, {"plan": plan, "title": "x"})["error"]
    task = fake_planner.task(plan, "poster", ALFRED)
    assert "not known whether the task was deleted" in call_tool(client, DELETE, {"task": task, "title": "poster"})["error"]


def test_a_renewal_that_fails_says_that_nothing_was_created(service, client, fake_planner, plan):
    service.planner_client.use_renewer(None)
    fake_planner.write_status = [httpx.Response(401)]
    error = call_tool(client, CREATE, {"plan": plan, "title": "x"})["error"]
    assert "can't be reached" in error and "Nothing was created" in error


# -- changing -------------------------------------------------------------------


def test_edit_changes_the_persons_own_task(client, fake_planner, plan, at):
    at("edit")
    task = fake_planner.task(plan, "poster", ALFRED, dueDateTime="2026-12-01T10:00:00Z", createdBy={"user": {"id": HAL}})
    out = call_tool(client, UPDATE, {"task": task, "progress": "completed", "due": "", "priority": "low"})
    assert out == {"ok": True, "changed": ["due", "priority", "progress"]}
    row = fake_planner.tasks[task]
    assert (row["percentComplete"], row["dueDateTime"], row["priority"], row["title"]) == (100, None, 9, "poster")


@pytest.mark.parametrize("who", [(), (ALFRED, HAL), (HAL,)])
def test_edit_covers_no_other_task(client, fake_planner, plan, at, who):
    task = fake_planner.task(plan, "poster", *who)
    at("edit")
    for change in ({"title": "x"}, {"description": "x"}):
        assert "needs Planner at manage" in call_tool(client, UPDATE, {"task": task, **change})["error"]
    assert fake_planner.wrote == []
    at("manage")
    assert call_tool(client, UPDATE, {"task": task, "title": "x", "description": "y"})["changed"] == ["title", "description"]


def test_a_task_an_agent_created_for_nobody_is_not_its_to_edit(client, fake_planner, plan, at):
    at("edit")
    task = call_tool(client, CREATE, {"plan": plan, "title": "x"})["task"]["id"]
    assert "needs Planner at manage" in call_tool(client, UPDATE, {"task": task, "title": "y"})["error"]


def test_someone_joins_the_task_meanwhile(service, client, fake_planner, plan, at):
    """After the first read: the task is read again right before the write."""
    at("edit")
    task = fake_planner.task(plan, "poster", ALFRED)
    joins_after(service, fake_planner, task, reads=1)
    error = call_tool(client, UPDATE, {"task": task, "title": "x"})["error"]
    assert "changed after it was read" in error and "Nothing was changed" in error
    assert fake_planner.wrote == [] and fake_planner.tasks[task]["title"] == "poster"


def test_someone_joins_before_the_description_is_written(service, client, fake_planner, plan, at):
    at("edit")
    task = fake_planner.task(plan, "poster", ALFRED)
    joins_after(service, fake_planner, task, reads=1)
    assert "needs Planner at manage" in call_tool(client, UPDATE, {"task": task, "description": "x"})["error"]
    assert fake_planner.wrote == []


def test_the_gap_that_is_left(client, fake_planner, plan, at):
    """Someone who joins between the last read and the write doesn't stop a change of another
    field (accepted, D7), but a change of the same field and a delete are refused."""
    task = fake_planner.task(plan, "poster", ALFRED)
    fake_planner.before_write = lambda: fake_planner.change(task, assignments={ALFRED: {}, HAL: {}})
    at("edit")
    assert call_tool(client, UPDATE, {"task": task, "title": "x"})["changed"] == ["title"]
    at("full")
    assert "changed after it was read" in call_tool(client, DELETE, {"task": task, "title": "x"})["error"]
    fake_planner.before_write = lambda: fake_planner.change(task, title="Hal's")
    error = call_tool(client, UPDATE, {"task": task, "title": "y"})["error"]
    assert "changed after it was read" in error and "SECRET" not in error and fake_planner.tasks[task]["title"] == "Hal's"


def test_the_details_changed_meanwhile(client, fake_planner, plan):
    task = fake_planner.task(plan, "poster", ALFRED)
    fake_planner.before_write = lambda: fake_planner.change_details(task, description="Hal's")
    out = call_tool(client, UPDATE, {"task": task, "title": "x", "description": "y"})
    assert out["changed"] == ["title"] and "Its description was not written" in out["error"]
    out = call_tool(client, UPDATE, {"task": task, "description": "y"})
    assert "changed" not in out and "Nothing was changed" in out["error"]


def test_the_checklist_is_changed_entry_by_entry(client, fake_planner, plan):
    items = {"a": {"title": "Paper", "isChecked": False, "orderHint": "5"}, "b": {"title": "Ink", "isChecked": False, "orderHint": "7"}}
    task = fake_planner.task(plan, "poster", ALFRED, details={"checklist": items})
    call_tool(client, UPDATE, {"task": task, "set_checklist": [{"id": "a", "done": True}], "remove_checklist": ["b"], "add_checklist": ["Glue", "Tape"]})
    got = call_tool(client, "planner_read_task", {"task": task})["task"]["checklist"]
    assert [(item["title"], item["done"]) for item in got] == [("Paper", True), ("Glue", False), ("Tape", False)]
    fake_planner.wrote.clear()
    for bad in (
        {"set_checklist": [{"id": "z", "done": True}]}, {"set_checklist": [{"id": "a"}]}, {"remove_checklist": ["b"]},
        {"set_checklist": [{"id": "a", "done": True, "planId": plan}]}, {"set_checklist": [{"id": "a", "title": "x"}], "remove_checklist": ["a"]},
        {"set_checklist": [{"id": "a", "title": "x"}, {"id": "a", "done": True}]}, {"add_checklist": ["x"] * 18}, {"add_checklist": [" "]}, {"set_checklist": [{"id": "a", "done": "yes"}]},
    ):  # fmt: skip
        assert "error" in call_tool(client, UPDATE, {"task": task, **bad}), bad
    assert fake_planner.wrote == []


@pytest.mark.parametrize(
    "bad", [{}, {"title": ""}, {"title": "x" * 256}, {"title": "x" * 252 + " " + "y" * 200}, {"due": "tomorrow"}, {"due": "2026-02-30"}, {"start": "2026-12-02", "due": "2026-12-01"},
            {"priority": "5"}, {"progress": "half"}, {"bucket": "To do"}, {"description": "x" * 12_001}]
)  # fmt: skip
def test_what_it_can_not_use_is_refused(client, fake_planner, plan, bad):
    task = fake_planner.task(plan, "poster", ALFRED)
    assert "Nothing was changed" in call_tool(client, UPDATE, {"task": task, **bad})["error"]
    assert fake_planner.wrote == []


def test_a_field_the_tools_do_not_know_is_refused(client, fake_planner, plan):
    other, task = fake_planner.plan("other"), fake_planner.task(plan, "poster", ALFRED)
    for tool, args in (
        (UPDATE, {"task": task, "title": "x", "plan": other}), (UPDATE, {"task": task, "title": "x", "planId": other}),
        (CREATE, {"plan": plan, "title": "x", "labels": ["red"]}), (DELETE, {"task": task, "title": "poster", "force": True}),
    ):  # fmt: skip
        assert call_raw(client, tool, args)["isError"] is True
    assert fake_planner.wrote == [] and fake_planner.tasks[task]["planId"] == plan


# -- people ---------------------------------------------------------------------


def test_a_listed_colleague_is_added_and_the_others_stay(client, fake_planner, plan, at):
    at("manage", "@example.com")
    task = fake_planner.task(plan, "poster", LUCIUS)
    assert call_tool(client, UPDATE, {"task": task, "assign": [HALS, "Me"]}) == {"ok": True, "changed": ["assignees"]}
    assert people(fake_planner, task) == {ALFRED, HAL, LUCIUS}
    assert set(fake_planner.wrote[0][2]["assignments"]) == {HAL, ALFRED}


def test_one_who_is_not_listed_stops_all(service, client, fake_planner, plan, at):
    at("manage", HALS)
    service.update_policy({"allowedRecipients": [LUCIUSS]})  # mail's list doesn't count
    task = fake_planner.task(plan, "poster")
    fake_planner.requests.clear()
    for tool, args in ((UPDATE, {"task": task}), (CREATE, {"plan": plan, "title": "x"})):
        error = call_tool(client, tool, {**args, "assign": [HALS, LUCIUSS]})["error"]
        assert LUCIUSS in error and HALS not in error
    assert fake_planner.requests == [], "the directory is not asked either"


@pytest.mark.parametrize("known", [{}, {HAL: [HALS], LUCIUS: [HALS]}])
def test_an_address_has_to_be_one_person(client, fake_planner, plan, at, known):
    at("manage", HALS)
    fake_planner.addresses = known
    task = fake_planner.task(plan, "poster")
    error = call_tool(client, UPDATE, {"task": task, "assign": [HALS]})["error"]
    assert ("more than one person" if known else "nobody") in error and fake_planner.wrote == []


@pytest.mark.parametrize("bad", ["@example.com", "Hal", "", "Hal <hal@example.com>", "a@example.com,b@example.com", "x'or'@example.com"])
def test_an_assignee_is_a_bare_address(client, fake_planner, plan, at, bad):
    at("manage", "@example.com")
    assert "not an email address" in call_tool(client, CREATE, {"plan": plan, "title": "x", "assign": [bad]})["error"]
    assert fake_planner.requests == []


def test_a_task_is_handed_over_in_one_write(client, fake_planner, plan, at):
    at("manage", HALS)
    for name in ("Lucius", LUCIUSS):  # not on the list, and taking off is allowed all the same
        task = fake_planner.task(plan, "poster", LUCIUS)
        fake_planner.wrote.clear()
        assert "error" not in call_tool(client, UPDATE, {"task": task, "assign": [HALS], "unassign": [name]})
        assert people(fake_planner, task) == {HAL} and len(fake_planner.wrote) == 1


def test_an_id_is_taken_off_as_the_task_writes_it(client, fake_planner, plan):
    task = fake_planner.task(plan, "poster", HAL.upper())
    assert "error" not in call_tool(client, UPDATE, {"task": task, "unassign": [HALS]})
    assert fake_planner.wrote[0][2] == {"assignments": {HAL.upper(): None}} and people(fake_planner, task) == set()


def test_who_to_take_off_has_to_be_clear(client, fake_planner, plan, at):
    at("manage", HALS)
    task = fake_planner.task(plan, "poster", HAL, LUCIUS)
    for bad in ({"unassign": ["me"]}, {"unassign": ["Hally"]}, {"assign": [HALS], "unassign": ["Hal"]}):
        assert "error" in call_tool(client, UPDATE, {"task": task, **bad})
    assert fake_planner.wrote == []


def test_two_with_one_name_are_told_apart_by_address(client, fake_planner, plan):
    fake_planner.people[LUCIUS] = "Hal"
    task = fake_planner.task(plan, "poster", HAL, LUCIUS)
    assert "more than one Hal" in call_tool(client, UPDATE, {"task": task, "unassign": ["Hal"]})["error"]
    assert "error" not in call_tool(client, UPDATE, {"task": task, "unassign": [HALS]})
    assert people(fake_planner, task) == {LUCIUS}


def test_adding_someone_who_is_there_writes_nothing(client, fake_planner, plan):
    task = fake_planner.task(plan, "poster", ALFRED)
    assert "already so" in call_tool(client, UPDATE, {"task": task, "assign": ["me"]})["error"]
    assert fake_planner.wrote == []


# -- deleting -------------------------------------------------------------------


@pytest.mark.parametrize("who", [(), (ALFRED,), (HAL, LUCIUS)])
def test_full_deletes_any_task_in_a_listed_plan(client, fake_planner, plan, who):
    task = fake_planner.task(plan, "poster", *who)
    assert call_tool(client, DELETE, {"task": task, "title": "poster"}) == {"ok": True, "deleted": {"id": task, "title": "poster"}}
    assert task not in fake_planner.tasks


def test_the_id_and_the_title_have_to_match(client, fake_planner, plan):
    poster, flyer = fake_planner.task(plan, "poster", ALFRED), fake_planner.task(plan, "flyer", ALFRED)
    for title in ("flyer", "", "Poster"):
        assert "not of the same task" in call_tool(client, DELETE, {"task": poster, "title": title})["error"]
    assert "Nothing was deleted" in call_tool(client, DELETE, {"task": planner_id("gone"), "title": "x"})["error"]
    assert {poster, flyer} <= set(fake_planner.tasks) and fake_planner.wrote == []


def test_a_task_that_changed_is_not_deleted(client, fake_planner, plan):
    task = fake_planner.task(plan, "poster", ALFRED)
    fake_planner.before_write = lambda: fake_planner.change(task, title="Now something else")
    assert "changed after it was read" in call_tool(client, DELETE, {"task": task, "title": "poster"})["error"]
    assert task in fake_planner.tasks


@pytest.mark.parametrize("level", ["readonly", "create", "edit", "manage"])
def test_no_order_of_calls_below_full_deletes(client, fake_planner, plan, at, level):
    """Also after an agent at manage made a shared task the person's own."""
    at(level, "@example.com")
    task = fake_planner.task(plan, "poster", ALFRED, HAL)
    call_tool(client, UPDATE, {"task": task, "unassign": ["Hal"]})
    call_tool(client, UPDATE, {"task": task, "progress": "completed"})
    call_tool(client, CREATE, {"plan": plan, "title": "x", "assign": ["me"]})
    for one in list(fake_planner.tasks):
        assert "needs Planner at full" in call_tool(client, DELETE, {"task": one, "title": fake_planner.tasks[one]["title"]})["error"]
    assert (people(fake_planner, task) == {ALFRED}) is (level == "manage")
    assert "DELETE" not in {method for method, *_ in fake_planner.wrote}


# -- logs -----------------------------------------------------------------------


def test_nothing_of_a_write_reaches_the_logs(client, fake_planner, plan, caplog):
    caplog.set_level(logging.DEBUG)
    task = call_tool(client, CREATE, {"plan": plan, "title": "Canary", "description": "Canary", "assign": ["me"]})["task"]["id"]
    for given in (None, httpx.Response(500, json={"error": "Canary"}), httpx.ReadTimeout("Canary"), httpx.Response(412)):
        fake_planner.write_status = [given]
        call_tool(client, UPDATE, {"task": task, "title": "Canary"})
    call_tool(client, UPDATE, {"task": task, "unassign": ["Canary"]})
    call_raw(client, UPDATE, {"task": task, "planId": "Canary"})
    call_tool(client, DELETE, {"task": task, "title": "Canary"})
    said = "\n".join(record.getMessage() for record in caplog.records if not record.name.startswith(("httpx", "httpcore")))
    for secret in (fake_planner.token, "Canary", plan, task, ALFRED):
        assert secret not in said
