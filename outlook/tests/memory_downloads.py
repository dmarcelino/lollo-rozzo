"""Ten downloads of 8 MB at once, and ten Teams answers just under their limit, while mail
is read, in the container's own memory limit (openspec sharepoint-read-only, D10, and
teams-read-only, task 6.2). Not collected by pytest, whose process would share
the limit: the service runs in one process, as in production, and its clients in another.
tests/run-sidecar.sh runs it in a container of 256 MB:

    python -m tests.memory_downloads        prints one JSON line
"""

from __future__ import annotations

import asyncio
import json
import multiprocessing
import resource
import socket
import sys
import tempfile
import time

import httpx
import uvicorn

FILES = 10
SIZE = 8 * 1024 * 1024
# One page of a chat, near teams_client.MAX_BYTES (4 MB).
CHATS = 10
CHAT_MESSAGES = 50
CHAT_BYTES = 39 * 1024 * 1024 // 10


class Endless(httpx.AsyncByteStream):
    async def __aiter__(self):
        for _ in range(SIZE // 65536):
            yield b"x" * 65536
            await asyncio.sleep(0)


def serve(port: int) -> None:
    from lollo_common.auth import Authenticator

    from lollo_outlook import logs
    from lollo_outlook.app import create_app
    from lollo_outlook.config import Settings
    from lollo_outlook.service import Service

    from .conftest import EMAIL, ORIGIN, OUTLOOK_SECRET, FakeOutlook, session
    from . import teams
    from .sharepoint import FakeSharepoint, turn_on

    logs.setup()
    settings = Settings(
        team_domain="team1", audience="aud1", issuer="https://team1.cloudflareaccess.com",
        allowed_users=frozenset({EMAIL}), public_origin=ORIGIN, secret=OUTLOOK_SECRET, data_dir=tempfile.mkdtemp(),
        proxy_port=0,
    )  # fmt: skip
    fake = FakeSharepoint()
    fake.put("/sites/finance/a.bin", b"", stated=SIZE)
    answer = fake._handle

    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=Endless()) if "$value" in str(request.url) else answer(request)

    chats = teams.FakeTeams()
    chat = chats.chat("large", teams.HAL)
    for number in range(CHAT_MESSAGES):
        chats.say(chat, teams.HAL, "<p>x</p>" * (CHAT_BYTES // CHAT_MESSAGES // 8), number)
    # Encoded once: the fake must not take the memory this measures.
    large = json.dumps({"value": chats.messages[chat]}).encode()
    chats.messages[chat].clear()

    class Large(httpx.AsyncByteStream):
        async def __aiter__(self):
            for at in range(0, len(large), 65536):
                yield large[at : at + 65536]
                await asyncio.sleep(0)

    def graph(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=Large()) if "/messages" in str(request.url) else chats._handle(request)

    service = Service(
        settings,
        teams_http=httpx.AsyncClient(transport=httpx.MockTransport(graph)),
        http=httpx.AsyncClient(transport=FakeOutlook().transport()),
        sharepoint_http=httpx.AsyncClient(transport=httpx.MockTransport(handle)),
    )
    service.store.set(session(oid=teams.ALFRED, tid=teams.TID))
    turn_on(service, "/sites/finance")
    teams.turn_on(service, chats)
    app = create_app(service, Authenticator(settings, key_resolver=lambda token: None), ORIGIN)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="error")


async def call(http: httpx.AsyncClient, name: str, args: dict) -> tuple[int, bool, float]:
    """Its answer's size, whether it is an error, and how long it took. Not kept."""
    started, size, start = time.monotonic(), 0, b""
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}
    headers = {"host": "lollo-outlook:8000", "accept": "application/json, text/event-stream", "mcp-protocol-version": "2025-06-18"}
    async with http.stream("POST", "/mcp", json=body, headers=headers) as response:
        async for chunk in response.aiter_bytes():
            start = start or chunk[:2000]
            size += len(chunk)
    return size, response.status_code != 200 or b'"error' in start.replace(b'\\"', b'"'), time.monotonic() - started


async def drive(port: int) -> dict:
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=120, limits=httpx.Limits(max_connections=40)) as http:
        for _ in range(200):
            try:
                if (await http.get("/healthz")).status_code == 200:
                    break
            except httpx.TransportError:
                await asyncio.sleep(0.05)
        downloads = [asyncio.ensure_future(call(http, "sharepoint_download_file", {"file": "/sites/finance/a.bin"})) for _ in range(FILES)]
        reads = [asyncio.ensure_future(call(http, "teams_read_chat", {"chat": "19:large@thread.v2"})) for _ in range(CHATS)]
        mail = []
        while not all(d.done() for d in downloads + reads):
            mail.append(await call(http, "read_message", {"message_id": "m1"}))
            await asyncio.sleep(0.1)
        files, chats = [await d for d in downloads], [await r for r in reads]
        healthy = (await http.get("/healthz")).status_code == 200
    return {
        "files": sum(not error and size > SIZE * 4 // 3 for size, error, _ in files),
        "chats": sum(not error for _, error, _ in chats),
        "mail": sum(not error for _, error, _ in mail),
        "mail_failed": sum(error for _, error, _ in mail),
        "slowest_mail": round(max(took for _, _, took in mail), 2),
        "healthy": healthy,
    }


def main() -> int:
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    server = multiprocessing.get_context("spawn").Process(target=serve, args=(port,))
    server.start()
    try:
        got = asyncio.run(drive(port))
    finally:
        alive = server.is_alive()
        server.terminate()
        server.join()
    got |= {"alive": alive, "peak_mb": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss // 1024}
    print(json.dumps(got))
    good = got["files"] == FILES and got["chats"] == CHATS and got["mail"] > 0 and not got["mail_failed"] and got["healthy"] and alive
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
