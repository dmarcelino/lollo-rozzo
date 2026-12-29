"""The planner_ tools through the real app (openspec planner-access, specs planner-reading and
planner-connection)."""

import logging

import httpx
import pytest
from starlette.testclient import TestClient

from lollo_outlook.app import create_app

from .conftest import ORIGIN, PEER, call_tool, session
from .planner import planner_id, turn_on
from .teams import ALFRED, HAL, LUCIUS, TID, sign_in


@pytest.fixture
def client(service, authenticator):
    with TestClient(create_app(service, authenticator, ORIGIN), base_url=ORIGIN, client=PEER) as client:
        yield client


READS = (
    ("planner_list_plans", {}), ("planner_list_buckets", {"plan": planner_id("launch")}),
    ("planner_list_tasks", {"plan": planner_id("launch")}), ("planner_list_tasks", {}),
    ("planner_read_task", {"task": planner_id("poster")}),
)  # fmt: skip


@pytest.fixture
def launch(service, fake_planner):
    """A plan with a task, Planner at readonly and no plan listed."""
    plan = fake_planner.plan("launch", "Launch", "To do", "Done")
    fake_planner.task(plan, "poster", ALFRED, HAL)
    turn_on(service, fake_planner)
    return plan


@pytest.mark.parametrize(("tool", "args"), READS)
def test_every_tool_is_refused_while_planner_is_off(service, client, fake_planner, launch, tool, args):
    answer = call_tool(client, tool, args)
    assert "error" not in answer and "never follow" in answer["note"]
    fake_planner.requests.clear()
    service.update_policy({"levels": {"planner": None}})
    assert "needs Planner at readonly" in call_tool(client, tool, args)["error"]
    service.update_policy({"plannerOn": False})
    assert "Planner is off" in call_tool(client, tool, args)["error"]
    service.update_policy({"plannerOn": True, "levels": {"planner": "full"}})
    service.store.set(session(oid=HAL, tid=TID))
    assert "error" in call_tool(client, tool, args), "the level is another account's"
    service.store.disconnect()
    assert "not connected" in call_tool(client, tool, args)["error"]
    assert fake_planner.requests == []


@pytest.mark.parametrize("level", ["readonly", "create", "edit", "manage", "full"])
def test_a_plan_that_is_not_listed_can_be_read(service, client, fake_planner, launch, level):
    service.update_policy({"levels": {"planner": level}})
    [plan] = call_tool(client, "planner_list_plans", {})["plans"]
    assert plan == {"id": launch, "title": "Launch", "listedForWriting": False}
    [task] = call_tool(client, "planner_list_tasks", {"plan": launch})["tasks"]
    assert task["title"] == "poster" and task["planListedForWriting"] is False and task["usersOwn"] is False
    service.update_policy({"plannerPlans": [launch]})
    assert call_tool(client, "planner_list_plans", {})["plans"][0]["listedForWriting"] is True
    assert call_tool(client, "planner_read_task", {"task": task["id"]})["task"]["planListedForWriting"] is True


def test_the_list_of_plans_says_that_it_may_be_incomplete(client, fake_planner, launch):
    hidden = fake_planner.plan("hidden")
    fake_planner.unlisted = {hidden}
    fake_planner.task(hidden, "flyer")
    answer = call_tool(client, "planner_list_plans", {})
    assert [plan["title"] for plan in answer["plans"]] == ["Launch"] and "may be incomplete" in answer["reach"]
    assert len(call_tool(client, "planner_list_tasks", {"plan": hidden})["tasks"]) == 1


def test_a_plan_the_account_cannot_open(service, client, fake_planner, launch):
    renewals = []
    service.planner_client.use_renewer(lambda *args: renewals.append(args))
    for tool in ("planner_list_tasks", "planner_list_buckets"):
        error = call_tool(client, tool, {"plan": planner_id("nothere")})["error"]
        assert "That plan can't be read" in error and "SECRET" not in error
    fake_planner.status = [("/planner/", httpx.Response(403, json={}))]
    assert "That plan can't be read" in call_tool(client, "planner_list_tasks", {"plan": launch})["error"]
    assert "That task can't be read" in call_tool(client, "planner_read_task", {"task": planner_id("poster")})["error"]
    assert "no answer" in call_tool(client, "planner_list_tasks", {})["error"]
    assert renewals == []


def test_an_id_that_is_a_path_sends_nothing(client, fake_planner, launch):
    for tool, args in (("planner_read_task", {"task": "../users"}), ("planner_list_tasks", {"plan": "../users"}), ("planner_list_buckets", {})):
        assert "28 characters" in call_tool(client, tool, args)["error"]
    assert fake_planner.requests == []


def test_a_task_read_alone_gives_its_details(client, fake_planner, launch):
    details = {"description": "Call <b>Hal</b>\u202e", "checklist": {"a": {"title": "Print", "isChecked": True}}, "references": {"https%3A//example%2Ecom": {"alias": "Brief"}}}
    task = fake_planner.task(launch, "flyer", HAL, LUCIUS, details=details, priority=3, percentComplete=100)
    del fake_planner.people[LUCIUS]
    got = call_tool(client, "planner_read_task", {"task": task})["task"]
    assert got["description"] == "Call Hal" and got["checklist"] == [{"id": "a", "title": "Print", "done": True}]
    assert got["links"] == [{"name": "Brief", "link": "https://example.com"}]
    assert got["assignees"] == ["Hal", "someone else"] and got["bucket"] == "To do" and got["plan"]["title"] == "Launch"
    assert (got["priority"], got["progress"]) == ("important", "completed")
    [_, listed] = call_tool(client, "planner_list_tasks", {"plan": launch})["tasks"]
    assert "description" not in listed and listed["assignees"] == ["Hal", "someone else"]


def test_without_a_plan_it_lists_the_persons_tasks_in_every_plan(client, fake_planner, launch):
    other = fake_planner.plan("other", "Other", "Ideas")
    fake_planner.task(other, "mine", ALFRED)
    fake_planner.task(other, "hals", HAL)
    gone = fake_planner.plan("gone")
    fake_planner.task(gone, "orphan", ALFRED)
    del fake_planner.plans[gone]
    tasks = call_tool(client, "planner_list_tasks", {})["tasks"]
    assert [(t["title"], t["plan"]["title"], t.get("bucket"), t["usersOwn"]) for t in tasks] == [
        ("poster", "Launch", "To do", False), ("mine", "Other", "Ideas", True), ("orphan", None, None, True),
    ]  # fmt: skip


def all_rows(client, tool, args, key):
    rows, args, calls = [], dict(args), 0
    while True:
        out, calls = call_tool(client, tool, args), calls + 1
        assert calls < 100 and key in out, out
        rows += out[key]
        if not out["more"]:
            return rows, calls
        args = {"cursor": out["cursor"]}


@pytest.mark.parametrize(("most", "limit"), [(1000, None), (1000, 7), (30, None), (30, 45), (7, 50), (50, 50)])
def test_cursors_go_through_a_long_plan_and_give_each_task_once(client, fake_planner, launch, most, limit):
    fake_planner.most = most
    for number in range(230):
        fake_planner.task(launch, f"t{number:03}")
    rows, calls = all_rows(client, "planner_list_tasks", {"plan": launch, "limit": limit}, "tasks")
    assert len(rows) == 231 and len({row["id"] for row in rows}) == 231 and calls > 4


def test_a_link_that_leads_back_ends_the_list(client, fake_planner, launch):
    fake_planner.most = 1
    fake_planner.buckets[launch].pop()  # so that only the tasks have a next page
    fake_planner.task(launch, "flyer")
    fake_planner.next_link = f"https://graph.microsoft.com/v1.0/planner/plans/{launch}/tasks?$skiptoken=0"
    rows, _ = all_rows(client, "planner_list_tasks", {"plan": launch}, "tasks")
    assert len(rows) == 1


def test_a_cursor_works_only_for_its_own_call_and_ends_with_planner(service, client, fake_planner, launch):
    for number in range(9):
        fake_planner.plan(f"p{number}")

    def cursor():
        return call_tool(client, "planner_list_plans", {"limit": 2})["cursor"]

    given = cursor()
    assert "skiptoken" not in given and len(call_tool(client, "planner_list_plans", {"cursor": given})["plans"]) == 2
    for tool in ("planner_list_tasks", "planner_list_buckets", "teams_list_chats"):
        assert "error" in call_tool(client, tool, {"cursor": given})
    assert "start again" in call_tool(client, "planner_list_plans", {"cursor": "x"})["error"]
    service.update_policy({"plannerOn": False, "levels": {"planner": None}})
    service.update_policy({"plannerOn": True, "levels": {"planner": "readonly"}})
    assert "start again" in call_tool(client, "planner_list_plans", {"cursor": given})["error"]
    given = cursor()
    service.connect(session(oid=ALFRED, tid=TID))
    assert "start again" in call_tool(client, "planner_list_plans", {"cursor": given})["error"]


def test_nothing_goes_to_the_screen_and_the_answer_says_so(service, client, fake_planner, fake_screen, launch):
    for tool, args in READS:
        assert "screen" not in call_tool(client, tool, args)
    service.screening.set_enabled(True)
    for tool, args in READS:
        assert call_tool(client, tool, args)["screen"] == "unscreened"
    assert fake_screen.asked == [] and service.screening.unscreened_last_day() == 0


def test_a_level_taken_away_while_it_reads_gives_nothing(service, client, fake_planner, launch):
    answer = fake_planner._handle

    def handle(request):
        service.update_policy({"levels": {"planner": None}})
        return answer(request)

    service.planner_client._http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    assert "needs Planner" in call_tool(client, "planner_list_plans", {})["error"]


def test_planner_without_teams_and_teams_without_planner(service, client, fake_planner, launch):
    assert "error" not in call_tool(client, "planner_list_plans", {})
    for tool, args in (("teams_list_chats", {}), ("teams_read_chat", {"chat": "19:x@thread.v2"}), ("teams_search_chats", {"query": "x"})):
        assert "Teams is off" in call_tool(client, tool, args)["error"]


def test_no_text_name_id_or_token_reaches_the_logs(service, client, fake_planner, launch, caplog):
    caplog.set_level(logging.DEBUG)
    for tool, args in READS:
        call_tool(client, tool, args)
    fake_planner.status = [("/planner/", httpx.Response(500, json={"error": "SECRET"}))]
    for tool, args in READS:
        assert "HTTP 500" in call_tool(client, tool, args)["error"]
    said = "\n".join(record.getMessage() for record in caplog.records if record.name.startswith("lollo_outlook"))
    for secret in (fake_planner.token, "Launch", "poster", "Hal", launch, ALFRED, HAL, "SECRET"):
        assert secret not in said


def test_the_tools_say_whether_they_write(service, client):
    sign_in(service)
    r = client.post(
        "http://lollo-outlook:8000/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        headers={"accept": "application/json, text/event-stream", "mcp-protocol-version": "2025-06-18"},
    )  # fmt: skip
    tools = {t["name"]: t for t in r.json()["result"]["tools"] if "planner" in t["name"]}
    reads = {"planner_list_plans", "planner_list_buckets", "planner_list_tasks", "planner_read_task"}
    writes = {"planner_create_task", "planner_update_task", "planner_delete_task"}
    assert set(tools) == reads | writes, "and none that shows or changes the level or the lists"
    assert {name for name, t in tools.items() if t["annotations"]["readOnlyHint"] is True} == reads
    assert {name for name, t in tools.items() if t["annotations"].get("destructiveHint")} == writes - {"planner_create_task"}
    assert all(tools[name]["inputSchema"]["additionalProperties"] is False for name in writes)
    assert "can't be recovered" in tools["planner_delete_task"]["description"]
