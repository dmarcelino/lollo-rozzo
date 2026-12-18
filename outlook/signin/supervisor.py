"""lollo-outlook-signin's supervisor (outlook/signin/README.md; openspec
outlook-rest-streamed-signin, D3).

It does nothing until lollo-outlook connects at ws://<this>:9000/<secret>. Then it
starts Chromium's headless shell with fixed options, its sandbox on, a new profile
under /tmp and the DevTools protocol on a pipe, relays DevTools messages between
that pipe and the WebSocket, and when the connection closes or its cap ends, kills
Chromium and deletes the profile. One connection at a time; no Chromium while idle.

At start it runs Chromium once, to find its version for the user agent and to
fail early: Chromium's sandbox refused here is exit 3, as the browser engine's
launcher (browser/engine/launcher.mjs), whose refusals these are.

Exit codes: 2 refused to start (an argument, the environment, the secret or the
proxy), 3 Chromium's sandbox failed, 1 Chromium did not start for another reason,
0 stopped by SIGTERM or SIGINT. Never logs the secret, a path or a DevTools message.
"""

from __future__ import annotations

import asyncio
import collections
import fcntl
import hmac
import json
import logging
import os
import re
import shutil
import signal
import sys
import tempfile
import time
from urllib.parse import parse_qs, urlsplit

from websockets.asyncio.server import ServerConnection, serve
from websockets.exceptions import ConnectionClosed
from websockets.http11 import Request, Response

NAME = "lollo-outlook-signin"
SECRET_VAR = "OUTLOOK_SIGNIN_SECRET"
PROXY_VAR = "OUTLOOK_SIGNIN_PROXY"
CHROMIUM = "/usr/lib/chromium/chromium-headless-shell"
PORT = 9000
# --no-sandbox, --disable-setuid-sandbox, --disable-namespace-sandbox,
# --disable-seccomp-filter-sandbox, NO_SANDBOX=1 and the like.
SANDBOX_OFF = re.compile(r"no[-_]?sandbox|disable[-_][a-z_-]*sandbox", re.I)
# What Chromium writes when it cannot set up its sandbox (namespaces or
# seccomp-BPF refused by the host or the container's seccomp profile).
# A zygote line counts only when fatal: zygote_host_impl_linux.cc also logs
# harmless warnings (a renderer's OOM score it could not adjust).
SANDBOX_FAILED = re.compile(
    r"no usable sandbox|FATAL:zygote|sandbox_host_linux|namespace_sandbox|credentials\.cc|setuid_sandbox"
    r"|Failed to move to new namespace",
    re.I,
)
SECRET_RE = re.compile(r"[A-Za-z0-9_-]{43,}")
PROXY_RE = re.compile(r"http://[A-Za-z0-9.-]+:[0-9]{1,5}")
# How long Chromium may run for one connection, by what it is for: a sign-in
# with the person, or a renewal without them (D5).
CAPS = {"signin": 600.0, "renew": 50.0}
START_SECONDS = 30.0
# DevTools messages from lollo-outlook; Chromium's to it (screencast frames, cookies)
# are bounded by the reader's limit.
MAX_IN = 4 * 2**20
MAX_OUT = 32 * 2**20
# Lines of Chromium's output kept, only to tell a sandbox failure; never logged
# except a line that says so.
KEPT_LINES = 200

log = logging.getLogger(NAME)


def die(code: int, message: str) -> None:
    print(f"{NAME}: {message}", file=sys.stderr, flush=True)
    sys.exit(code)


def check_start(argv: list[str], env: dict[str, str]) -> tuple[str, str]:
    """The secret and the proxy, or exit 2."""
    for arg in argv:
        if SANDBOX_OFF.search(arg):
            die(2, "refusing to start: an argument would turn off Chromium's sandbox")
    for key, value in env.items():
        if SANDBOX_OFF.search(key) or (key != SECRET_VAR and SANDBOX_OFF.search(value or "")):
            die(2, f"refusing to start: the environment variable {key} would turn off Chromium's sandbox")
    if argv:
        die(2, "refusing to start: the supervisor takes no arguments, its launch options are fixed")
    secret = env.get(SECRET_VAR, "")
    if not SECRET_RE.fullmatch(secret):
        die(2, f"{SECRET_VAR} must be at least 43 characters of A-Z, a-z, 0-9, _ and -")
    proxy = env.get(PROXY_VAR, "")
    if not PROXY_RE.fullmatch(proxy):
        die(2, f"{PROXY_VAR} must be http://<host>:<port> (lollo-outlook's proxy)")
    return secret, proxy


def user_agent(product: str) -> str:
    """A desktop Chrome's user agent for Chromium's version: Microsoft may refuse
    one that says HeadlessChrome."""
    major = re.search(r"/(\d+)\.", product)
    return (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
        f"Chrome/{major[1] if major else '140'}.0.0.0 Safari/537.36"
    )


def chromium_args(profile: str, proxy: str, agent: str | None) -> list[str]:
    """The fixed options: the sandbox on (nothing turns it off), DevTools on the pipe,
    everything through lollo-outlook's proxy, loopback included."""
    args = [
        "--remote-debugging-pipe",
        f"--user-data-dir={profile}",
        f"--proxy-server={proxy}",
        "--proxy-bypass-list=<-loopback>",
        "--disable-quic",
        "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
        "--disable-extensions",
        "--disable-background-networking",
        "--disable-component-update",
        "--disable-default-apps",
        "--disable-sync",
        "--no-first-run",
        "--no-default-browser-check",
        "--password-store=basic",
        "--mute-audio",
        "--hide-scrollbars",
        "--disable-features=Translate,MediaRouter,OptimizationHints,AutofillServerCommunication",
        "--window-size=1280,900",
    ]
    if agent:
        args.append(f"--user-agent={agent}")
    return [*args, "about:blank"]


def _high(fd: int) -> int:
    """A copy of fd above the ones a child's file actions write, so no action
    overwrites the source of a later one."""
    copy = fcntl.fcntl(fd, fcntl.F_DUPFD_CLOEXEC, 100)
    os.close(fd)
    return copy


class Chromium:
    """One Chromium, its pipe and its profile."""

    def __init__(self, proxy: str, agent: str | None):
        self.profile = tempfile.mkdtemp(prefix="profile-", dir=os.environ.get("HOME", "/tmp"))
        self.lines: collections.deque[str] = collections.deque(maxlen=KEPT_LINES)
        self.answered = False  # whether Chromium sent anything over DevTools
        to_r, to_w = os.pipe()
        from_r, from_w = os.pipe()
        err_r, err_w = os.pipe()
        to_r, from_w, err_w = _high(to_r), _high(from_w), _high(err_w)
        devnull = _high(os.open(os.devnull, os.O_RDONLY))
        # Only what Chromium needs: never the secret.
        env = {"HOME": os.environ.get("HOME", "/tmp"), "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}
        if os.environ.get("TZ"):
            env["TZ"] = os.environ["TZ"]
        try:
            self.pid = os.posix_spawn(
                CHROMIUM,
                [CHROMIUM, *chromium_args(self.profile, proxy, agent)],
                env,
                file_actions=[
                    (os.POSIX_SPAWN_DUP2, devnull, 0),
                    (os.POSIX_SPAWN_DUP2, err_w, 1),
                    (os.POSIX_SPAWN_DUP2, err_w, 2),
                    (os.POSIX_SPAWN_DUP2, to_r, 3),
                    (os.POSIX_SPAWN_DUP2, from_w, 4),
                ],
                setpgroup=0,
            )
        finally:
            for fd in (to_r, from_w, err_w, devnull):
                os.close(fd)
        self._to, self._from, self._err = to_w, from_r, err_r
        self.exited: asyncio.Future[int] = asyncio.get_running_loop().create_future()
        self.reader = asyncio.StreamReader(limit=MAX_OUT)
        self._writer: asyncio.StreamWriter | None = None
        self._tasks: list[asyncio.Task[None]] = []

    async def open(self) -> None:
        loop = asyncio.get_running_loop()
        await loop.connect_read_pipe(lambda: asyncio.StreamReaderProtocol(self.reader), os.fdopen(self._from, "rb", 0))
        transport, protocol = await loop.connect_write_pipe(
            asyncio.streams.FlowControlMixin, os.fdopen(self._to, "wb", 0)
        )
        self._writer = asyncio.StreamWriter(transport, protocol, None, loop)
        err = asyncio.StreamReader()
        await loop.connect_read_pipe(lambda: asyncio.StreamReaderProtocol(err), os.fdopen(self._err, "rb", 0))
        self._tasks.append(asyncio.create_task(self._keep_lines(err)))
        pidfd = os.pidfd_open(self.pid)

        def gone() -> None:
            loop.remove_reader(pidfd)
            os.close(pidfd)
            _, status = os.waitpid(self.pid, 0)
            if not self.exited.done():
                self.exited.set_result(os.waitstatus_to_exitcode(status))

        loop.add_reader(pidfd, gone)

    async def _keep_lines(self, err: asyncio.StreamReader) -> None:
        while line := await err.readline():
            self.lines.append(line[:500].decode("utf-8", "replace"))

    def sandbox_failed(self) -> list[str]:
        return [line.strip() for line in self.lines if SANDBOX_FAILED.search(line)]

    def send(self, message: str) -> None:
        assert self._writer is not None
        self._writer.write(message.encode("utf-8") + b"\0")

    async def drain(self) -> None:
        assert self._writer is not None
        await self._writer.drain()

    async def recv(self) -> str:
        """The next DevTools message; EOFError when Chromium closed the pipe."""
        try:
            data = await self.reader.readuntil(b"\0")
        except asyncio.IncompleteReadError as error:
            raise EOFError from error
        self.answered = True
        return data[:-1].decode("utf-8", "replace")

    async def stop(self) -> None:
        """Kill Chromium and every process it started, and delete the profile."""
        if not self.exited.done():
            try:
                os.killpg(self.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(asyncio.shield(self.exited), 10)
            except TimeoutError:
                log.warning("Chromium did not end after SIGKILL")
        if self._writer is not None:
            self._writer.close()
        for task in self._tasks:
            task.cancel()
        shutil.rmtree(self.profile, ignore_errors=True)


async def version(proxy: str) -> str:
    """Chromium's product string, from a first run; exits 3 when its sandbox fails
    and 1 when it does not start."""
    chrome = Chromium(proxy, None)
    try:
        await chrome.open()
        chrome.send(json.dumps({"id": 1, "method": "Browser.getVersion"}))
        await chrome.drain()

        async def answer() -> str:
            while True:
                reply = json.loads(await chrome.recv())
                if reply.get("id") == 1:
                    return str(reply.get("result", {}).get("product", ""))

        reply = asyncio.ensure_future(answer())
        done, _ = await asyncio.wait({reply, chrome.exited}, timeout=START_SECONDS, return_when=asyncio.FIRST_COMPLETED)
        if reply in done and not reply.exception():
            return reply.result()
        reply.cancel()
        await asyncio.sleep(0.5)  # the rest of what it wrote
        if failed := chrome.sandbox_failed():
            print(f"{NAME}: Chromium's sandbox failed", file=sys.stderr)
            for line in failed[:20]:
                print(f"{NAME}:   {line}", file=sys.stderr)
            sys.exit(3)
        die(1, "Chromium did not start")
        raise AssertionError
    finally:
        await chrome.stop()


class Supervisor:
    def __init__(self, secret: str, proxy: str, agent: str):
        self._path = f"/{secret}"
        self._proxy = proxy
        self._agent = agent
        self._busy = asyncio.Lock()

    def check(self, connection: ServerConnection, request: Request) -> Response | None:
        path = urlsplit(request.path).path
        if path == "/healthz":
            return connection.respond(200, "ok\n")
        # No page may use this: lollo-outlook sends no Origin.
        if "origin" in request.headers or not hmac.compare_digest(path.encode(), self._path.encode()):
            log.info("refused a connection")
            return connection.respond(404, "not found\n")
        if self._busy.locked():
            log.info("refused a second connection")
            return connection.respond(409, "busy\n")
        return None

    async def handle(self, ws: ServerConnection) -> None:
        if self._busy.locked():
            await ws.close(1013, "busy")
            return
        async with self._busy:
            purpose = (parse_qs(urlsplit(ws.request.path).query).get("for") or ["signin"])[0]
            cap = CAPS.get(purpose, CAPS["renew"])
            started = time.monotonic()
            chrome = Chromium(self._proxy, self._agent)
            log.info("started Chromium for a %s", "sign-in" if purpose == "signin" else "renewal")
            try:
                await chrome.open()
                await asyncio.wait_for(self._relay(ws, chrome), cap)
            except TimeoutError:
                log.info("the cap of %ds ended the connection", cap)
            finally:
                await chrome.stop()
                await ws.close()
                log.info("stopped Chromium after %ds; its profile is deleted", time.monotonic() - started)
            # Only a Chromium that never answered failed its sandbox: one that did
            # ran sandboxed, whatever it logged.
            if not chrome.answered and chrome.sandbox_failed():
                die(3, "Chromium's sandbox failed")

    async def _relay(self, ws: ServerConnection, chrome: Chromium) -> None:
        async def inbound() -> None:
            async for message in ws:
                text = message.decode("utf-8", "replace") if isinstance(message, bytes) else message
                if "\0" in text:
                    return
                chrome.send(text)
                await chrome.drain()

        async def outbound() -> None:
            try:
                while True:
                    await ws.send(await chrome.recv())
            except EOFError:
                return

        tasks = {asyncio.ensure_future(inbound()), asyncio.ensure_future(outbound()), chrome.exited}
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        except ConnectionClosed:
            pass
        finally:
            for task in tasks:
                if task is not chrome.exited:
                    task.cancel()


async def main() -> None:
    secret, proxy = check_start(sys.argv[1:], dict(os.environ))
    product = await version(proxy)
    supervisor = Supervisor(secret, proxy, user_agent(product))
    del secret
    stop = asyncio.get_running_loop().create_future()
    for sig in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(sig, lambda: stop.done() or stop.set_result(None))
    async with serve(
        supervisor.handle,
        "0.0.0.0",
        PORT,
        process_request=supervisor.check,
        max_size=MAX_IN,
        compression=None,
        server_header=None,
    ):
        print(f"{NAME}: ready with Chromium's sandbox on ({product.split('/')[-1]}); waiting on port {PORT}", flush=True)
        await stop


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format=f"{NAME}: %(message)s", stream=sys.stdout)
    logging.getLogger("websockets").setLevel(logging.WARNING)
    asyncio.run(main())
