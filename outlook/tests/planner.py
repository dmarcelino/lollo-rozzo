"""A fake Microsoft Planner for the tests (openspec planner-access), and helpers. It answers
as Graph's documentation says, and fails the test that sends what the sidecar must never
send: another method, host, scheme or path, a write but the four there are, or one without its
ETag. Every name, id, plan and task here is made up."""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import unquote

import httpx

from .teams import ALFRED, GRAPH, HAL, LUCIUS, TID, graph_token, sign_in

BOTH = "Chat.Read Group.ReadWrite.All User.Read"
PLANS_ONLY = "Group.ReadWrite.All User.Read"


def planner_id(name: str) -> str:
    """An id of the form Planner's have, that can be told apart in a failure."""
    assert len(name) <= 28
    return name.ljust(28, "_")


class FakePlanner:
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.token = graph_token(scp=PLANS_ONLY, jti="planner-canary")
        self.people = {ALFRED: "Alfred", HAL: "Hal", LUCIUS: "Lucius"}
        self.plans: dict[str, dict[str, Any]] = {}
        self.unlisted: set[str] = set()  # plans Microsoft's own list leaves out
        self.buckets: dict[str, list[dict[str, Any]]] = {}
        self.tasks: dict[str, dict[str, Any]] = {}
        self.details: dict[str, dict[str, Any]] = {}
        self.status: list[tuple[str, httpx.Response]] = []  # answers by a piece of the address
        self.next_link: str | None = None  # in place of the right one
        self.most = 100  # rows in one answer
        self.addresses = {HAL: ["hal@example.com"], LUCIUS: ["lucius@example.com"]}  # in the directory
        self.wrote: list[tuple[str, str, Any, str | None]] = []  # method, end of the path, body, ETag
        self.before_write: Any = None  # called before a write is looked at
        self.write_status: list[Any] = []  # answers, or errors to raise, for the next writes
        self.versions = 0
        self.changes: list[tuple[int, str, frozenset[str]]] = []  # version, task or its details, fields

    # -- what a test puts in ---------------------------------------------------

    def plan(self, name: str, title: str | None = None, *buckets: str) -> str:
        plan = planner_id(name)
        self.plans[plan] = {"id": plan, "title": name if title is None else title}
        self.buckets[plan] = [{"id": planner_id(f"{name}-b{n}"), "name": b, "planId": plan} for n, b in enumerate(buckets or ("To do",))]
        return plan

    def task(self, plan: str, name: str, *people: str, details: dict[str, Any] | None = None, **over: Any) -> str:
        task = planner_id(name)
        self.tasks[task] = {
            "@odata.etag": self.version(),
            "id": task,
            "planId": plan,
            "bucketId": self.buckets[plan][0]["id"],
            "title": name,
            "percentComplete": 0,
            "priority": 5,
            "startDateTime": None,
            "dueDateTime": None,
            "completedDateTime": None,
            "assignments": {who: {"@odata.type": "#microsoft.graph.plannerAssignment", "orderHint": "x"} for who in people},
            "createdBy": {"user": {"id": ALFRED}},
            **over,
        }
        self.details[task] = {"@odata.etag": self.version(), "id": task, "description": "", "checklist": {}, "references": {}, **(details or {})}
        return task

    def version(self) -> str:
        self.versions += 1
        return f'W/"v{self.versions}"'

    def change(self, task: str, **over: Any) -> None:
        """Someone else changes a task."""
        self._changed(self.tasks[task], task, over)

    def change_details(self, task: str, **over: Any) -> None:
        self._changed(self.details[task], f"{task}/details", over)

    def _changed(self, row: dict[str, Any], what: str, fields: dict[str, Any]) -> None:
        row.update(fields, **{"@odata.etag": self.version()})
        self.changes.append((self.versions, what, frozenset(fields)))

    def _conflicts(self, etag: str, what: str, fields: set[str] | None) -> bool:
        """Whether Planner refuses this old version. As one real tenant answered: a delete, or
        a change of a field that changed since; a change of another field is accepted."""
        since = int(etag.strip('W/"v'))
        return any(at > since and one == what and (fields is None or fields & changed) for at, one, changed in self.changes)

    # -- what it answers ---------------------------------------------------------

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def asked(self, piece: str = "") -> list[str]:
        return [unquote(str(r.url)) for r in self.requests if piece in unquote(str(r.url))]

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        assert request.url.scheme == "https" and request.url.host == GRAPH, request.url
        assert "cookie" not in request.headers
        if request.method != "GET":
            return self._write(request)
        assert not request.content and "if-match" not in request.headers
        for piece, response in self.status:
            if piece in unquote(str(request.url)):
                return response
        if request.headers["authorization"] != f"Bearer {self.token}":
            return httpx.Response(401, json={})
        path, query = request.url.raw_path.decode().partition("?")[0], request.url.params
        assert path.startswith("/v1.0/")
        parts = path.removeprefix("/v1.0/").split("/")
        if parts == ["users"]:
            return self._names(query)
        assert set(query) <= {"$skiptoken"}, "Planner takes no other query"
        if parts == ["me", "planner", "plans"]:
            return self._page([p for i, p in self.plans.items() if i not in self.unlisted], query, f"/users/{ALFRED}/planner/plans")
        if parts == ["me", "planner", "tasks"]:
            return self._page([t for t in self.tasks.values() if ALFRED in t["assignments"]], query, "/me/planner/tasks")
        assert parts[0] == "planner" and len(parts) in (3, 4), path
        kind, item, rest = parts[1], parts[2], parts[3:]
        if kind == "plans" and item in self.plans:
            if not rest:
                return httpx.Response(200, json=self.plans[item])
            assert rest[0] in ("buckets", "tasks")
            rows = self.buckets[item] if rest == ["buckets"] else [t for t in self.tasks.values() if t["planId"] == item]
            return self._page(rows, query, path.removeprefix("/v1.0"))
        if kind == "tasks" and item in self.tasks:
            assert rest in ([], ["details"])
            return httpx.Response(200, json=self.details[item] if rest else self.tasks[item])
        return httpx.Response(404, json={"error": {"message": "SECRET"}})

    def _page(self, rows: list[Any], query: httpx.QueryParams, path: str) -> httpx.Response:
        start = int(query.get("$skiptoken", 0))
        data: dict[str, Any] = {"value": rows[start : start + self.most]}
        if start + self.most < len(rows):
            data["@odata.nextLink"] = self.next_link or f"https://{GRAPH}/v1.0{path}?$skiptoken={start + self.most}"
        return httpx.Response(200, json=data)

    def _write(self, request: httpx.Request) -> httpx.Response:
        path, etag = request.url.raw_path.decode().removeprefix("/v1.0/planner/tasks"), request.headers.get("if-match")
        assert request.url.raw_path.startswith(b"/v1.0/planner/tasks") and "?" not in path
        body = json.loads(request.content) if request.content else None
        self.wrote.append((request.method, path, body, etag))
        if self.before_write:
            self.before_write()
        if self.write_status and (given := self.write_status.pop(0)) is not None:
            if isinstance(given, Exception):
                raise given
            return given
        if request.headers["authorization"] != f"Bearer {self.token}":
            return httpx.Response(401, json={})
        if request.method == "POST":
            assert path == "" and etag is None and body["planId"] in self.plans
            name = f"new{len(self.tasks)}"
            fields = {key: value for key, value in body.items() if key not in ("planId", "assignments")}
            task = self.task(body["planId"], name, *body.get("assignments", {}), **fields)
            return httpx.Response(201, json=self.tasks[task])
        _, task, *rest = path.split("/")
        assert request.method in ("PATCH", "DELETE") and rest in ([], ["details"]) and etag
        if task not in self.tasks:
            return httpx.Response(404, json={})
        row = self.details[task] if rest else self.tasks[task]
        what = f"{task}/details" if rest else task
        if self._conflicts(etag, what, None if body is None else set(body)):
            return httpx.Response(409, json={"error": {"message": "SECRET"}})
        if request.method == "DELETE":
            assert body is None and not rest
            del self.tasks[task], self.details[task]
            return httpx.Response(204)
        assert "planId" not in body
        for key, value in body.items():
            if key in ("assignments", "checklist"):
                for one, new in value.items():
                    if new is None:
                        del row[key][one]
                    else:
                        row[key][one] = {**row[key].get(one, {}), **new}
            else:
                row[key] = value
        self._changed(row, what, {key: row[key] for key in body})
        return httpx.Response(204)

    def _found(self, query: httpx.QueryParams) -> httpx.Response:
        asked = re.fullmatch(r"mail eq '([^']+)' or userPrincipalName eq '([^']+)'", query["$filter"])
        assert asked and asked[1] == asked[2], query["$filter"]
        people = [i for i, known in self.addresses.items() if asked[1] in known]
        return httpx.Response(200, json={"value": [{"id": i, "mail": asked[1].title(), "userPrincipalName": None} for i in people]})

    def _names(self, query: httpx.QueryParams) -> httpx.Response:
        assert set(query) == {"$filter", "$select"}
        if query["$select"] == "id,mail,userPrincipalName":
            return self._found(query)
        assert query["$select"] == "id,displayName"
        found = re.fullmatch(r"id in \(('[0-9a-f-]{36}'(?:,'[0-9a-f-]{36}')*)\)", query["$filter"])
        assert found, query["$filter"]
        ids = [part.strip("'") for part in found[1].split(",")]
        assert len(ids) <= 15
        return httpx.Response(200, json={"value": [{"id": i, "displayName": self.people[i]} for i in ids if i in self.people]})


def turn_on(service: Any, fake: FakePlanner, *plans: str, level: str | None = "readonly", assignees: tuple[str, ...] = ()) -> None:
    """Outlook and Planner connected, at this level and with these plans listed."""
    if service.store.session is None or service.store.session.oid != ALFRED:
        sign_in(service)
    service.update_policy({"plannerOn": True, "plannerAccount": [ALFRED, TID]})
    service._use_graph()
    assert service.planner.take(service.store.connection, [fake.token]) == ""
    service.update_policy({"levels": {"planner": level}, "plannerPlans": list(plans), "plannerAssignees": list(assignees)})
