"""A fake Microsoft Graph and Microsoft search for the Teams tests (openspec
teams-read-only), and helpers. Graph answers as its documentation says and as the probe of
design.md saw. It fails the test that sends what the sidecar must never send: another
method, host, scheme or path, or a write but a message to the person's own chat and its mark. Every name, id and message here is made up."""

from __future__ import annotations

import asyncio
import json
import re
import time
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import unquote

import httpx
import jwt

from .conftest import EMAIL, TOKEN, session

GRAPH = "graph.microsoft.com"
SEARCH = "https://substrate.office.com/searchservice/api/v2/query"
OWN_MESSAGES = "https://graph.microsoft.com/v1.0/chats/48:notes/messages"
OWN_UNREAD = "https://graph.microsoft.com/v1.0/chats/48:notes/markChatUnreadForUser"
TID = "11111111-1111-4111-8111-111111111111"
OTHER_TID = "22222222-2222-4222-8222-222222222222"


# The reason inside a refusal; a real one is some levels deeper, and followed by a trace.
STALE = {
    "code": "LocalShardSearch.Core.Exceptions.ErrorExecuteSearchStaleDataException",
    "message": "Please reissue the query with skip = 0. The specified skip is '25', but the results are stale.",
}


def person(number: int) -> str:
    return f"aaaaaaaa-0000-4000-8000-{number:012d}"


ALFRED, HAL, LUCIUS, CUSTOMER, GUEST, ADDED = (person(n) for n in range(1, 7))
NOW = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


def graph_token(**over: Any) -> str:
    """A token as Outlook's page sends it to Graph."""
    claims = {
        "aud": "https://graph.microsoft.com",
        "oid": ALFRED,
        "tid": TID,
        "scp": "Chat.Read Chat.ReadWrite User.Read",
        "exp": int(time.time()) + 86400,
        "jti": "graph-canary",
        **over,
    }
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, "not-microsofts-key-0123456789abcdef", algorithm="HS256")


def chat_id(name: str) -> str:
    return f"19:{name}@thread.v2"


def stamp(when: datetime) -> str:
    return when.isoformat(timespec="milliseconds").replace("+00:00", "Z")


class Clock:
    """A clock for TeamsPace that only waiting moves on, so that no test waits for the pace."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        until = self.now + seconds
        await asyncio.sleep(0)
        self.now = max(self.now, until)


class FakeTeams:
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.token = graph_token()
        self.search_token = TOKEN
        # id: name, tenant, sign-in name, roles in a chat.
        self.people: dict[str, dict[str, Any]] = {}
        for who, name, tid, upn, roles in (
            (ALFRED, "Alfred", TID, EMAIL, ["owner"]),
            (HAL, "Hal", TID, "hal@example.com", ["owner"]),
            (LUCIUS, "Lucius", TID, "lucius@example.com", []),
            (CUSTOMER, "Customer", OTHER_TID, "customer@example.net", ["owner"]),
            (GUEST, "Guest", TID, "guest@example.com", ["guest"]),
            (ADDED, "Added", TID, "added_example.net#EXT#@example.onmicrosoft.com", ["owner"]),
        ):
            self.people[who] = {"name": name, "tid": tid, "upn": upn, "roles": roles}
        self.chats: dict[str, dict[str, Any]] = {}
        self.messages: dict[str, list[dict[str, Any]]] = {}
        self.hits: list[dict[str, Any]] = []
        self.bodies: list[dict[str, Any]] = []
        self.kept: set[str] = set()  # the searches whose results it still has, by cvid
        self.no_names: set[str] = set()  # people the directory gives nothing for
        self.together = True  # whether two $expand work in one request
        self.status: list[tuple[str, httpx.Response]] = []  # answers by a piece of the address
        self.next_link: str | None = None  # in place of the right one
        self.most = 50
        # The person's own chat: what was sent there, and up to when Teams counts it as read.
        self.own: list[dict[str, Any]] = []
        self.own_read = NOW
        self.wrote: list[tuple[str, dict[str, Any]]] = []  # address and body of every write asked for
        self.before_write: Any = None  # called before a write is looked at
        self.write_status: list[Any] = []  # answers, or errors to raise, for the next writes; None for the usual

    # -- what a test puts in ---------------------------------------------------

    def chat(self, name: str, *people: str, kind: str = "group", topic: str | None = "", at: int = 0, id: str = "") -> str:
        """A chat of Alfred with these people. `at`: minutes before NOW of its last message."""
        chat = id or chat_id(name)
        topic = name if topic == "" else topic
        self.chats[chat] = {"type": kind, "topic": topic, "people": [ALFRED, *people], "last": NOW - timedelta(minutes=at)}
        self.messages.setdefault(chat, [])
        return chat

    def say(self, chat: str, who: str, text: str, minutes: float = 0, **over: Any) -> str:
        """A message, `minutes` before NOW; its id is its time, as in Teams."""
        when = NOW - timedelta(minutes=minutes)
        number = str(round(when.timestamp() * 1000))
        while any(m["id"] == number for m in self.messages[chat]):
            number = str(int(number) + 1)
        self.messages[chat].append(message(who, text, id=number, createdDateTime=stamp(when), **over))
        return number

    def hit(self, chat: str, number: str, summary: str = "HIT_EXCERPT") -> None:
        self.hits.append({"ClientConversationId": f"{chat};messageid={number}", "ClientThreadId": chat, "Summary": summary})

    # -- what it answers ---------------------------------------------------------

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def asked(self, piece: str = "") -> list[str]:
        return [unquote(str(r.url)) for r in self.requests if piece in unquote(str(r.url))]

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        assert "cookie" not in request.headers and request.url.scheme == "https"
        for piece, response in self.status:
            if piece in unquote(str(request.url)):
                return response
        if request.method == "POST":
            return self._write(request) if request.url.host == GRAPH else self._search(request)
        assert request.method == "GET" and request.url.host == GRAPH, request.url
        if request.headers["authorization"] != f"Bearer {self.token}":
            return httpx.Response(401, json={})
        path, query = request.url.raw_path.decode().partition("?")[0], request.url.params
        assert path.startswith("/v1.0/")
        parts = [unquote(p) for p in path.removeprefix("/v1.0/").split("/")]
        if parts == ["me", "chats"]:
            return self._list(query)
        if parts == ["users"]:
            return self._names(query)
        assert parts[0] == "chats" and len(parts) in (2, 3, 4), path
        chat = self.chats.get(parts[1])
        if chat is None:
            return httpx.Response(404, json={})
        if len(parts) == 2:
            assert dict(query) == {"$expand": "members"}
            return httpx.Response(200, json=self._row(parts[1], ["members"]))
        if parts[2:] == ["members"]:
            return httpx.Response(200, json={"value": self._members(chat)})
        assert parts[2] == "messages"
        if len(parts) == 4:
            found = [m for m in self.messages[parts[1]] if m["id"] == parts[3]]
            return httpx.Response(200, json=found[0]) if found else httpx.Response(404, json={})
        return self._read(parts[1], query)

    def _write(self, request: httpx.Request) -> httpx.Response:
        body, url = json.loads(request.content), str(request.url)
        assert url in (OWN_MESSAGES, OWN_UNREAD) and request.headers["content-type"] == "application/json", url
        if self.before_write:
            self.before_write(url)
        self.wrote.append((url, body))
        given = self.write_status.pop(0) if self.write_status else None
        if isinstance(given, Exception):
            raise given
        if given is not None:
            return given
        if request.headers["authorization"] != f"Bearer {self.token}":
            return httpx.Response(401, json={})
        if url == OWN_UNREAD:
            assert set(body) == {"user", "lastMessageReadDateTime"} and body["user"] == {"id": ALFRED, "tenantId": TID}
            self.own_read = datetime.fromisoformat(body["lastMessageReadDateTime"])
            return httpx.Response(204)
        assert set(body) == {"body"} and set(body["body"]) == {"contentType", "content"} and body["body"]["contentType"] == "html"
        when = NOW + timedelta(minutes=len(self.own) + 1)
        sent = {"id": f"19990000{len(self.own)}", "chatId": "48:notes", "createdDateTime": stamp(when), "body": body["body"]}
        self.own.append(sent)
        return httpx.Response(201, json=sent)

    @property
    def unread(self) -> list[str]:
        """The messages of the person's own chat that Teams shows as unread."""
        return [m["body"]["content"] for m in self.own if datetime.fromisoformat(m["createdDateTime"]) > self.own_read]

    def _members(self, chat: dict[str, Any]) -> list[dict[str, Any]]:
        rows = []
        for who in chat["people"]:
            if isinstance(who, dict):  # a member as a test wants it on the wire
                rows.append(who)
                continue
            one = self.people[who]
            rows.append({"displayName": one["name"], "userId": who, "tenantId": one["tid"], "roles": one["roles"], "email": one["upn"]})
        return rows

    def _row(self, chat: str, expand: list[str]) -> dict[str, Any]:
        one = self.chats[chat]
        row = {"id": chat, "chatType": one["type"], "topic": one["topic"]}
        if "members" in expand:
            row["members"] = self._members(one)[:25]
        if "lastMessagePreview" in expand:
            row["lastMessagePreview"] = {"createdDateTime": stamp(one["last"]), "body": {"content": "PREVIEW_TEXT"}}
        return row

    def _page(self, rows: list[Any], query: httpx.QueryParams, path: str) -> httpx.Response:
        start, top = int(query.get("$skiptoken", 0)), int(query["$top"])
        assert top <= 50
        top = min(top, self.most)
        data: dict[str, Any] = {"value": rows[start : start + top]}
        if start + top < len(rows):
            data["@odata.nextLink"] = self.next_link or f"https://{GRAPH}/v1.0{path}?{query.set('$skiptoken', start + top)}"
        return httpx.Response(200, json=data)

    def _list(self, query: httpx.QueryParams) -> httpx.Response:
        assert query["$orderby"] == "lastMessagePreview/createdDateTime desc"
        expand = query["$expand"].split(",")
        if len(expand) > 1 and not self.together:
            return httpx.Response(400, json={})
        order = sorted(self.chats, key=lambda c: self.chats[c]["last"], reverse=True)
        return self._page([self._row(c, expand) for c in order], query, f"/users/{ALFRED}/chats")

    def _read(self, chat: str, query: httpx.QueryParams) -> httpx.Response:
        assert query["$orderby"] == "createdDateTime desc"
        rows = sorted(self.messages[chat], key=lambda m: m["createdDateTime"], reverse=True)
        if "$filter" in query:
            found = re.fullmatch(r"createdDateTime lt (\S+Z)", query["$filter"])
            assert found, query["$filter"]
            bound = datetime.fromisoformat(found[1])
            rows = [m for m in rows if datetime.fromisoformat(m["createdDateTime"]) < bound]
        return self._page(rows, query, f"/chats/{chat}/messages")

    def _names(self, query: httpx.QueryParams) -> httpx.Response:
        assert set(query) == {"$filter", "$select"} and query["$select"] == "id,userPrincipalName"
        found = re.fullmatch(r"id in \(('[0-9a-f-]{36}'(?:,'[0-9a-f-]{36}')*)\)", query["$filter"])
        assert found, query["$filter"]
        ids = [part.strip("'") for part in found[1].split(",")]
        assert len(ids) <= 15
        rows = [{"id": i, "userPrincipalName": self.people[i]["upn"]} for i in ids if i in self.people and i not in self.no_names]
        return httpx.Response(200, json={"value": rows})

    def _search(self, request: httpx.Request) -> httpx.Response:
        assert str(request.url) == SEARCH
        if request.headers["authorization"] != f"Bearer {self.search_token}":
            return httpx.Response(401, json={})
        body = json.loads(request.content)
        self.bodies.append(body)
        [asked] = body["entityRequests"]
        start, size = asked["from"], asked["size"]
        if not start:
            self.kept.add(body["cvid"])
        elif body["cvid"] not in self.kept:  # as a real one answered
            return httpx.Response(400, json={"error": {"code": "BadRequest", "message": "An exception occurred", "details": [STALE]}})
        rows = [{"Source": hit} for hit in self.hits[start : start + size]]
        more = start + size < len(self.hits)
        return httpx.Response(200, json={"EntitySets": [{"ResultSets": [{"Results": rows, "MoreResultsAvailable": more}]}]})

    @property
    def query(self) -> str:
        return self.bodies[-1]["entityRequests"][0]["query"]["queryString"]


def message(who: str, text: str, **over: Any) -> dict[str, Any]:
    """A message as Graph gives it. The name it carries is never the one to show."""
    raw = {
        "id": "1",
        "messageType": "message",
        "createdDateTime": stamp(NOW),
        "lastEditedDateTime": None,
        "deletedDateTime": None,
        "from": {"application": None, "device": None, "user": {"id": who, "displayName": "CLAIMED_NAME", "userIdentityType": "aadUser"}},
        "body": {"contentType": "html", "content": text},
        "attachments": [],
        "policyViolation": None,
    }
    return {**raw, **over}


def quote(who: str, text: str) -> dict[str, Any]:
    said = {
        "messageId": "1",
        "messagePreview": text,
        "messageSender": {"application": None, "device": None, "user": {"id": who, "displayName": "CLAIMED_NAME"}},
    }
    return {"id": "1", "contentType": "messageReference", "content": json.dumps(said)}


def sign_in(service: Any, **over: Any) -> None:
    """The mailbox connected, with ids of the form Graph has."""
    service.store.set(session(**{"oid": ALFRED, "tid": TID, **over}))


def turn_on(service: Any, fake: FakeTeams, *private: str, allow: bool = True, level: str = "readonly") -> None:
    """Outlook and Teams connected. `allow=False`: as an earlier build left it, whose page
    said that connecting let no agent read."""
    if service.store.session is None or service.store.session.oid != ALFRED:
        sign_in(service)
    service.update_policy(
        {
            "teamsOn": True,
            "teamsAccount": [ALFRED, TID],
            "teamsPrivate": list(private),
            "levels": {"teams": level if allow else None},
        }
    )
    service._use_teams()
    assert service.teams.take(service.store.connection, [fake.token]) == ""


def keep_private(service: Any, *chats: str) -> None:
    service.set_chats(list(chats), list(chats), [], [])


def let_in(service: Any, *chats: str) -> None:
    """The person allows these chats although people from outside are in them."""
    service.set_chats([], [], list(chats), list(chats))
