"""The sign-in browser's cases, run inside a running container by tests/run.sh
(`docker exec ... pytest`), with the hardening compose/outlook.yml gives it and no
network. A fake Outlook over HTTPS, with a test CA trusted only here, stands behind
a CONNECT proxy on loopback that plays lollo-outlook's."""

from __future__ import annotations

import datetime
import json
import os
import pathlib
import socket
import ssl
import subprocess
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from websockets.exceptions import InvalidStatus
from websockets.sync.client import ClientConnection, connect

SECRET = os.environ["OUTLOOK_SIGNIN_SECRET"]
BASE = "ws://127.0.0.1:9000"
HOST = "outlook.office.com"
HTTPS_PORT = 8443
PAGE_TOKEN = "Bearer page-token-for-the-test"
WORKER_TOKEN = "Bearer worker-token-for-the-test"

PAGE = f"""<!doctype html><title>Outlook</title><p>mail</p>
<script>
navigator.serviceWorker.register('/sw.js');
fetch('/api/v2.0/me/messages', {{headers: {{Authorization: '{PAGE_TOKEN}'}}}});
</script>"""
WORKER = f"""self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (e) => e.waitUntil(
  fetch('/api/v2.0/me/mailfolders', {{headers: {{Authorization: '{WORKER_TOKEN}'}}}})));"""


# ── the fake Outlook ─────────────────────────────────────────────────────────


def _cert(name: x509.Name, key: Any, issuer: x509.Name, issuer_key: Any, ca: bool) -> x509.Certificate:
    now = datetime.datetime.now(datetime.UTC)
    builder = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
    )
    if ca:
        builder = builder.add_extension(
            x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True
        )
    else:
        builder = builder.add_extension(x509.SubjectAlternativeName([x509.DNSName(HOST)]), critical=False)
    return builder.sign(issuer_key, hashes.SHA256())


@pytest.fixture(scope="session")
def outlook(tmp_path_factory) -> Iterator[None]:
    """The fake Outlook on 127.0.0.1:8443, its CA in Chromium's NSS store, and a
    CONNECT proxy on 127.0.0.1:8888 that sends every tunnel there."""
    where = tmp_path_factory.mktemp("pki")
    ca_key, key = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "lollo test CA")])
    ca = _cert(ca_name, ca_key, ca_name, ca_key, True)
    leaf = _cert(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, HOST)]), key, ca_name, ca_key, False)
    (where / "ca.pem").write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    (where / "leaf.pem").write_bytes(leaf.public_bytes(serialization.Encoding.PEM))
    (where / "key.pem").write_bytes(
        key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )
    nssdb = pathlib.Path(os.environ["HOME"]) / ".pki" / "nssdb"
    nssdb.mkdir(parents=True, exist_ok=True)
    subprocess.run(["certutil", "-d", f"sql:{nssdb}", "-N", "--empty-password"], check=True)
    subprocess.run(["certutil", "-d", f"sql:{nssdb}", "-A", "-n", "lollo-test", "-t", "C,,", "-i", str(where / "ca.pem")], check=True)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path.startswith("/mail/"):
                self._send("text/html", PAGE)
            elif self.path == "/sw.js":
                self._send("text/javascript", WORKER)
            else:
                self._send("application/json", "{}")

        def _send(self, kind: str, body: str) -> None:
            data = body.encode()
            self.send_response(200)
            self.send_header("content-type", kind)
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args: Any) -> None:
            pass

    https = ThreadingHTTPServer(("127.0.0.1", HTTPS_PORT), Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(where / "leaf.pem", where / "key.pem")
    https.socket = context.wrap_socket(https.socket, server_side=True)
    threading.Thread(target=https.serve_forever, daemon=True).start()

    proxy = socket.create_server(("127.0.0.1", 8888))
    threading.Thread(target=_proxy, args=(proxy,), daemon=True).start()
    yield
    https.shutdown()
    proxy.close()


def _proxy(server: socket.socket) -> None:
    while True:
        try:
            client, _ = server.accept()
        except OSError:
            return
        threading.Thread(target=_tunnel, args=(client,), daemon=True).start()


def _tunnel(client: socket.socket) -> None:
    head = b""
    while b"\r\n\r\n" not in head:
        chunk = client.recv(4096)
        if not chunk:
            client.close()
            return
        head += chunk
    if not head.startswith(f"CONNECT {HOST}:443 ".encode()):
        client.sendall(b"HTTP/1.1 403 Forbidden\r\n\r\n")
        client.close()
        return
    upstream = socket.create_connection(("127.0.0.1", HTTPS_PORT))
    client.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")

    def pump(a: socket.socket, b: socket.socket) -> None:
        try:
            while data := a.recv(65536):
                b.sendall(data)
        except OSError:
            pass
        finally:
            for s in (a, b):
                try:
                    s.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    threading.Thread(target=pump, args=(upstream, client), daemon=True).start()
    pump(client, upstream)


# ── a small DevTools client ──────────────────────────────────────────────────


class DevTools:
    def __init__(self, ws: ClientConnection):
        self.ws = ws
        self.events: list[dict[str, Any]] = []
        self._id = 0

    def __enter__(self) -> DevTools:
        self.ws.__enter__()
        return self

    def __exit__(self, *exc: Any) -> None:
        self.ws.__exit__(*exc)

    def send(self, method: str, params: dict[str, Any] | None = None, session: str | None = None) -> int:
        self._id += 1
        message: dict[str, Any] = {"id": self._id, "method": method, "params": params or {}}
        if session:
            message["sessionId"] = session
        self.ws.send(json.dumps(message))
        return self._id

    def call(self, method: str, params: dict[str, Any] | None = None, session: str | None = None) -> dict[str, Any]:
        wanted = self.send(method, params, session)
        while True:
            message = self.next(30)
            if message.get("id") == wanted:
                assert "error" not in message, message
                return message.get("result", {})

    def next(self, timeout: float) -> dict[str, Any]:
        message = json.loads(self.ws.recv(timeout))
        if "method" in message:
            self.events.append(message)
            self._attach(message)
        return message

    def _attach(self, event: dict[str, Any]) -> None:
        """Pages, popups and service workers, before they run (as signin.py does)."""
        if event["method"] != "Target.attachedToTarget":
            return
        session = event["params"]["sessionId"]
        kind = event["params"]["targetInfo"]["type"]
        self.send("Network.enable", session=session)
        if kind == "page":
            self.send("Page.enable", session=session)
            self.send("Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": True, "flatten": True}, session)
        self.send("Runtime.runIfWaitingForDebugger", session=session)

    def wait(self, check, timeout: float = 30.0) -> Any:
        end = time.monotonic() + timeout
        for event in self.events:
            if found := check(event):
                return found
        while time.monotonic() < end:
            try:
                message = self.next(max(0.1, end - time.monotonic()))
            except TimeoutError:
                break
            if "method" in message and (found := check(message)):
                return found
        raise AssertionError("timed out")

    def page(self) -> str:
        """The session of the page Chromium started with."""
        self.call("Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": True, "flatten": True})
        return self.wait(
            lambda e: e["method"] == "Target.attachedToTarget"
            and e["params"]["targetInfo"]["type"] == "page"
            and e["params"]["sessionId"]
        )


def open_browser(purpose: str = "signin") -> DevTools:
    return DevTools(connect(f"{BASE}/{SECRET}?for={purpose}", max_size=None, open_timeout=30))


def chromium_pids() -> list[int]:
    pids = []
    for proc in pathlib.Path("/proc").iterdir():
        if proc.name.isdigit():
            try:
                if "chromium" in (proc / "cmdline").read_bytes().decode(errors="replace"):
                    pids.append(int(proc.name))
            except OSError:
                pass
    return pids


def profiles() -> list[str]:
    return [p.name for p in pathlib.Path(os.environ["HOME"]).glob("profile-*")]


def gone(timeout: float = 10.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if not chromium_pids() and not profiles():
            return True
        time.sleep(0.2)
    return False


# ── the cases ────────────────────────────────────────────────────────────────


def test_no_chromium_while_idle():
    assert chromium_pids() == [] and profiles() == []


@pytest.mark.parametrize("path", ["", "/", "/wrong", f"/{SECRET[:-1]}", f"/{SECRET}x"])
def test_a_wrong_secret_is_refused(path):
    with pytest.raises(InvalidStatus) as refused:
        with connect(f"{BASE}{path}", open_timeout=10):
            pass
    assert refused.value.response.status_code == 404
    assert chromium_pids() == []


def test_a_page_cannot_connect():
    with pytest.raises(InvalidStatus):
        with connect(f"{BASE}/{SECRET}", origin="https://outlook.office.com", open_timeout=10):
            pass


def test_one_connection_at_a_time_and_everything_ends_with_it():
    with open_browser():
        assert chromium_pids() and len(profiles()) == 1
        with pytest.raises(InvalidStatus) as refused:
            with connect(f"{BASE}/{SECRET}", open_timeout=10):
                pass
        assert refused.value.response.status_code == 409
    assert gone(), "Chromium or its profile outlived the connection"


def test_renderers_are_sandboxed():
    with open_browser() as browser:
        session = browser.page()
        browser.call("Page.navigate", {"url": "data:text/html,<p>renderer</p>"}, session)
        time.sleep(1)
        renderers = []
        for pid in chromium_pids():
            # Chromium rewrites its process title, so the arguments are one string.
            if b"--type=renderer" in pathlib.Path(f"/proc/{pid}/cmdline").read_bytes():
                status = dict(
                    line.split(":\t", 1) for line in pathlib.Path(f"/proc/{pid}/status").read_text().splitlines() if ":\t" in line
                )
                renderers.append(status)
        assert renderers, "no renderer found"
        for status in renderers:
            assert status["Seccomp"].strip() == "2", "seccomp-BPF filter off"
            assert status["NoNewPrivs"].strip() == "1"
            assert len(status["NSpid"].split()) > 1, "not in a PID namespace of its own"
            assert status["CapEff"].strip() == "0000000000000000"
    assert gone()


def test_the_user_agent_is_a_desktop_chromes():
    with open_browser() as browser:
        session = browser.page()
        agent = browser.call("Runtime.evaluate", {"expression": "navigator.userAgent", "returnByValue": True}, session)
        value = agent["result"]["value"]
        assert "HeadlessChrome" not in value and "Chrome/" in value
    assert gone()


def test_the_token_is_seen_from_the_page_and_its_service_worker(outlook):
    with open_browser() as browser:
        session = browser.page()
        browser.call("Page.navigate", {"url": f"https://{HOST}/mail/"}, session)

        def bearer(event: dict[str, Any]) -> str | None:
            if event["method"] != "Network.requestWillBeSentExtraInfo":
                return None
            headers = {k.lower(): v for k, v in event["params"]["headers"].items()}
            return headers.get("authorization")

        seen: set[str] = set()
        end = time.monotonic() + 45
        while seen != {PAGE_TOKEN, WORKER_TOKEN} and time.monotonic() < end:
            if found := browser.wait(lambda e: (t := bearer(e)) and t not in seen and t, timeout=end - time.monotonic()):
                seen.add(found)
        assert seen == {PAGE_TOKEN, WORKER_TOKEN}
        kinds = {e["params"]["targetInfo"]["type"] for e in browser.events if e["method"] == "Target.attachedToTarget"}
        assert "service_worker" in kinds
    assert gone()


def test_a_renewal_ends_at_its_cap():
    # The cap of a renewal is 50 s; this checks the connection is closed for it,
    # as the cap is the supervisor's and not the client's.
    started = time.monotonic()
    with open_browser("renew") as browser, pytest.raises(Exception):
        while True:
            browser.ws.recv(70)
    assert 45 < time.monotonic() - started < 65
    assert gone()
