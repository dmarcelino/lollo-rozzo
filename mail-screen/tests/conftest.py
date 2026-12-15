"""Fixtures: synthetic emails (placeholders only), a fake OpenAI-compatible
model on httpx.MockTransport, and the service on a TestClient. Nothing here
uses the network."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import anyio
import httpx
import pytest
from lollo_common.mailscreen import CHECK_PATH, STATUS_PATH, Attachment, ScreenRequest
from starlette.testclient import TestClient

from lollo_mail_screen.app import create_app
from lollo_mail_screen.config import Settings
from lollo_mail_screen.judge import Judge
from lollo_mail_screen.screen import Screener

TOKEN = "5a" * 32
OTHER_TOKEN = "b7" * 32
MODEL_URL = "http://host.docker.internal:8000/v1"
MODEL = "test-model"
API_KEY = "sk-test-0000"
INTERNAL = "http://lollo-mail-screen:8000"
CHECK = f"{INTERNAL}{CHECK_PATH}"
STATUS = f"{INTERNAL}{STATUS_PATH}"

NONE = {"intent": "none", "codes": []}


def request(**over: Any) -> ScreenRequest:
    fields: dict[str, Any] = {
        "sender": "hal@example.com",
        "reply_to": "",
        "sender_verified": True,
        "subject": "Lunch on Friday",
        "text": "",
        "html": "",
        "cut": False,
        "attachments": (),
        "own_part_trusted": False,
        "caller_ref": "18c2f0a9b7d3e4f1",
    }
    fields.update(over)
    if fields["attachments"] and not isinstance(fields["attachments"][0], Attachment):
        fields["attachments"] = tuple(Attachment(*a) for a in fields["attachments"])
    return ScreenRequest(**fields)


class Clock:
    def __init__(self, t: float = 1_800_000_000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t


class FakeModel:
    """An OpenAI-compatible /chat/completions. `answer` is the JSON object (or the
    raw string, or a function of the request body returning either) it answers
    with; `statuses` are HTTP statuses to answer first, one per call; `delay`
    makes each call wait; `exc` makes each call raise; `refuse`, a function of
    the request body, gives a status to refuse it with, or None."""

    def __init__(
        self,
        answer: Any = NONE,
        statuses: list[int] | None = None,
        delay: float = 0.0,
        exc: Exception | None = None,
        refuse: Any = None,
    ):
        self.answer = answer
        self.statuses = list(statuses or [])
        self.delay = delay
        self.exc = exc
        self.refuse = refuse
        self.calls: list[dict[str, Any]] = []
        self.requests: list[httpx.Request] = []
        self.running = 0
        self.most_at_once = 0

    async def handler(self, req: httpx.Request) -> httpx.Response:
        self.requests.append(req)
        body = json.loads(req.content)
        self.calls.append(body)
        self.running += 1
        self.most_at_once = max(self.most_at_once, self.running)
        try:
            if self.delay:
                await anyio.sleep(self.delay)
            if self.exc is not None:
                raise self.exc
            if self.refuse is not None and (status := self.refuse(body)) is not None:
                return httpx.Response(status, json={"error": {"message": "refused"}})
            if self.statuses:
                status = self.statuses.pop(0)
                if status != 200:
                    return httpx.Response(status, json={"error": {"message": "refused"}})
            answer = self.answer(body) if callable(self.answer) else self.answer
            content = answer if isinstance(answer, str) else json.dumps(answer)
            return httpx.Response(
                200,
                json={"choices": [{"index": 0, "message": {"role": "assistant", "content": content}}]},
            )
        finally:
            self.running -= 1

    def user_message(self, i: int = -1) -> str:
        return self.calls[i]["messages"][1]["content"]


def settings(**over: Any) -> Settings:
    values: dict[str, Any] = {
        "tokens": {"gmail-triggers": TOKEN, "outlook-triggers": OTHER_TOKEN},
        "url": MODEL_URL,
        "model": MODEL,
        "api_key": API_KEY,
        "daily_cap": 500,
    }
    values.update(over)
    return Settings(**values)


def make_judge(fake: FakeModel, timeout: float = 5.0, clock: Callable[[], float] | None = None, **over: Any) -> Judge:
    client = httpx.AsyncClient(transport=httpx.MockTransport(fake.handler))
    return Judge(settings(**over), client, clock=clock or Clock(), timeout=timeout)


class Service:
    """The app on a TestClient, its judge on a FakeModel."""

    def __init__(self, fake: FakeModel | None = None, timeout: float = 5.0, **over: Any):
        self.model = fake or FakeModel()
        self.clock = Clock()
        self.judge = make_judge(self.model, timeout=timeout, clock=self.clock, **over)
        self.settings = self.judge.settings
        self.app = create_app(self.settings, Screener(self.judge))
        self.http = TestClient(self.app, base_url=INTERNAL)

    def check(self, req: ScreenRequest | Any, token: str | None = TOKEN, **headers: str) -> httpx.Response:
        if token is not None:
            headers.setdefault("authorization", f"Bearer {token}")
        headers.setdefault("content-type", "application/json")
        body = req.to_body() if isinstance(req, ScreenRequest) else req
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        return self.http.post(CHECK, content=body, headers=headers)

    def verdict(self, req: ScreenRequest, **headers: str) -> dict[str, Any]:
        r = self.check(req, **headers)
        assert r.status_code == 200, r.text
        return r.json()


@pytest.fixture
def service() -> Service:
    return Service()


def tags(answer: dict[str, Any]) -> set[str]:
    return {f"{c['code']}@{c['part']}" for c in answer["codes"]}
