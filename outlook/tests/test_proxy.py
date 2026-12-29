"""The sign-in browser's way out, and the guard that keeps it off the app
(openspec outlook-rest-streamed-signin, D4)."""

import asyncio
import ipaddress
import json
import logging
import socket

import pytest
from starlette.testclient import TestClient

from lollo_outlook.app import create_app
from lollo_outlook.guard import SigninNetwork
from lollo_outlook.signinhosts import HostError, SigninHosts
from lollo_outlook.signinproxy import Refused, SigninProxy, public

from .conftest import NAVIGATE, ORIGIN, PEER, SIGNIN_NETWORK, make_jwt

pytestmark = pytest.mark.anyio

BROWSER = "172.30.0.3"
AGENT = PEER[0]


def network():
    return SigninNetwork(ipaddress.ip_network(SIGNIN_NETWORK), "lollo-outlook-signin")


def make_proxy(tmp_path, answers=None, net=None):
    hosts = SigninHosts(str(tmp_path / "signin-hosts.json"))
    opened = []

    async def resolver(host):
        found = (answers or {}).get(host, ["20.190.160.1"])
        if isinstance(found, Exception):
            raise found
        return found

    async def opener(address, port):
        opened.append((address, port))
        upstream_r = asyncio.StreamReader()
        upstream_r.feed_data(b"hello from microsoft")
        upstream_r.feed_eof()
        return upstream_r, Sink()

    return SigninProxy(net or network(), hosts, resolver, opener), hosts, opened


class Sink:
    def __init__(self):
        self.data = b""
        self.closed = False

    def write(self, data):
        self.data += data

    async def drain(self):
        pass

    def can_write_eof(self):
        return False

    def close(self):
        self.closed = True

    def get_extra_info(self, name):
        return None


class Client(Sink):
    def __init__(self, peer, local="172.30.0.2"):
        super().__init__()
        self._extra = {"peername": (peer, 40000), "sockname": (local, 8888)}

    def get_extra_info(self, name):
        return self._extra.get(name)


async def through(proxy, head, peer=BROWSER, local="172.30.0.2"):
    reader = asyncio.StreamReader()
    reader.feed_data(head)
    reader.feed_eof()
    client = Client(peer, local)
    await proxy.handle(reader, client)
    return client.data


async def test_a_microsoft_host_on_443_is_tunnelled(tmp_path):
    proxy, _, opened = make_proxy(tmp_path)
    answer = await through(proxy, b"CONNECT login.microsoftonline.com:443 HTTP/1.1\r\nHost: x\r\n\r\n")
    assert answer.startswith(b"HTTP/1.1 200 ") and answer.endswith(b"hello from microsoft")
    # To the address it checked, never a name the browser gave.
    assert opened == [("20.190.160.1", 443)]


@pytest.mark.parametrize(
    ("head", "status"),
    [
        (b"GET http://login.microsoftonline.com/ HTTP/1.1\r\n\r\n", b"405"),
        (b"CONNECT login.microsoftonline.com:80 HTTP/1.1\r\n\r\n", b"403"),
        (b"CONNECT login.microsoftonline.com:8443 HTTP/1.1\r\n\r\n", b"403"),
        (b"CONNECT 20.190.160.1:443 HTTP/1.1\r\n\r\n", b"403"),
        (b"CONNECT [::1]:443 HTTP/1.1\r\n\r\n", b"403"),
        (b"CONNECT tracker.example.com:443 HTTP/1.1\r\n\r\n", b"403"),
        (b"CONNECT login.microsoftonline.com.evil.example.com:443 HTTP/1.1\r\n\r\n", b"403"),
        (b"CONNECT lollo-outlook:443 HTTP/1.1\r\n\r\n", b"403"),
        (b"CONNECT lollo-outlook:8000 HTTP/1.1\r\n\r\n", b"403"),
        (b"\xff\xfe\r\n\r\n", b"400"),
    ],
)
async def test_everything_else_is_refused(tmp_path, head, status):
    proxy, _, opened = make_proxy(tmp_path)
    assert (await through(proxy, head)).startswith(b"HTTP/1.1 " + status) and opened == []


@pytest.mark.parametrize(
    "addresses",
    [["10.0.0.1"], ["127.0.0.1"], ["169.254.169.254"], ["100.64.0.1"], ["172.30.0.2"], ["20.190.160.1", "192.168.1.1"], ["::1"], ["fd00::1"], []],
)
async def test_an_allowed_name_that_resolves_to_a_private_address_is_refused(tmp_path, addresses):
    proxy, _, opened = make_proxy(tmp_path, {"login.microsoftonline.com": addresses})
    answer = await through(proxy, b"CONNECT login.microsoftonline.com:443 HTTP/1.1\r\n\r\n")
    assert answer.startswith(b"HTTP/1.1 403") and opened == []


async def test_a_name_that_does_not_resolve_is_a_bad_gateway(tmp_path):
    proxy, _, opened = make_proxy(tmp_path, {"login.microsoftonline.com": OSError("no")})
    assert (await through(proxy, b"CONNECT login.microsoftonline.com:443 HTTP/1.1\r\n\r\n")).startswith(b"HTTP/1.1 502")


async def test_a_peer_outside_the_sign_in_network_gets_nothing(tmp_path):
    proxy, _, opened = make_proxy(tmp_path)
    for peer, local in ((AGENT, "172.18.0.2"), ("127.0.0.1", "127.0.0.1"), ("not-an-ip", None)):
        assert await through(proxy, b"CONNECT login.microsoftonline.com:443 HTTP/1.1\r\n\r\n", peer, local) == b""
    assert opened == []


async def test_before_the_network_is_known_nothing_is_served(tmp_path):
    def unknown(host):
        raise OSError("no such host yet")

    proxy, _, opened = make_proxy(tmp_path, net=SigninNetwork(None, "lollo-outlook-signin", resolve=unknown))
    assert await through(proxy, b"CONNECT login.microsoftonline.com:443 HTTP/1.1\r\n\r\n") == b""
    assert opened == []


async def test_a_refused_host_is_listed_until_the_person_allows_it(tmp_path, caplog):
    caplog.set_level(logging.INFO, "lollo_outlook")
    proxy, hosts, opened = make_proxy(tmp_path)
    await through(proxy, b"CONNECT sso.example.com:443 HTTP/1.1\r\n\r\n")
    assert hosts.refused() == ["sso.example.com"]
    hosts.allow("SSO.example.com.")
    assert hosts.refused() == [] and hosts.allowed() == ["sso.example.com"]
    assert (await through(proxy, b"CONNECT sso.example.com:443 HTTP/1.1\r\n\r\n")).startswith(b"HTTP/1.1 200")
    assert SigninHosts(str(tmp_path / "signin-hosts.json")).allowed() == ["sso.example.com"]
    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert "sso.example.com" in logged and "HTTP/1.1" not in logged


def test_the_persons_list_takes_host_names_only(tmp_path):
    hosts = SigninHosts(str(tmp_path / "h.json"))
    for bad in ("", "https://sso.example.com", "sso", "10.0.0.1", "a b.example.com", "*.example.com"):
        with pytest.raises(HostError):
            hosts.allow(bad)
    assert hosts.allow("login.microsoftonline.com") == "login.microsoftonline.com" and hosts.allowed() == []
    hosts.allow("sso.example.com")
    assert hosts.remove("sso.example.com") and not hosts.remove("sso.example.com")
    (tmp_path / "bad.json").write_text("{not json")
    assert SigninHosts(str(tmp_path / "bad.json")).allowed() == []


def test_public_addresses():
    assert public("20.190.160.1") and public("2603:1036::1")
    for address in ("10.1.2.3", "172.16.0.1", "192.168.0.1", "127.0.0.1", "169.254.169.254", "100.64.0.1", "0.0.0.0", "224.0.0.1", "::1", "fe80::1", "fd00::1", "x"):
        assert not public(address), address


# ── the app refuses the sign-in network ──────────────────────────────────────


@pytest.mark.parametrize("path", ["/mcp", "/outlook/", "/outlook/signin/ws", "/healthz"])
def test_the_app_refuses_the_sign_in_network(service, authenticator, signing_key, path):
    app = create_app(service, authenticator, ORIGIN)
    with TestClient(app, base_url=ORIGIN, client=(BROWSER, 40000)) as c:
        r = c.get(path, headers={**NAVIGATE, "cf-access-jwt-assertion": make_jwt(signing_key)})
        assert r.status_code == 403 and json.loads(r.text) == {"error": "refused"}


def test_the_app_serves_nothing_but_loopback_while_the_browser_runs_on_an_unknown_network(service, authenticator):
    # The browser's name resolves, but the network can't be worked out.
    service.signin_network = SigninNetwork(
        None, "lollo-outlook-signin", resolve=lambda h: ["172.30.0.3"], interfaces=lambda: [], route_source=lambda a: "172.30.0.2"
    )
    with TestClient(create_app(service, authenticator, ORIGIN), base_url=ORIGIN, client=PEER) as c:
        assert c.get("/healthz").status_code == 503
    with TestClient(create_app(service, authenticator, ORIGIN), base_url=ORIGIN, client=("127.0.0.1", 1)) as c:
        assert c.get("/healthz").status_code == 200


def test_the_app_serves_while_the_sign_in_browser_is_not_running(service, authenticator):
    # Docker's DNS has no name for a container that is not running: Outlook keeps
    # working where the sign-in browser can't start.
    def gone(host):
        raise socket.gaierror(socket.EAI_NONAME, "not known")

    service.signin_network = SigninNetwork(None, "lollo-outlook-signin", resolve=gone)
    with TestClient(create_app(service, authenticator, ORIGIN), base_url=ORIGIN, client=PEER) as c:
        assert c.get("/healthz").status_code == 200
    # The proxy still serves nobody: it serves only the sign-in network.
    assert not SigninProxy(service.signin_network, service.hosts).admits(PEER[0], None)


async def test_ipv4_addresses_are_tried_first_and_each_in_turn(tmp_path):
    proxy, _, opened = make_proxy(tmp_path, {"login.microsoftonline.com": ["2603:1036::1", "40.126.0.1", "20.190.160.1"]})
    failing = proxy._open

    async def opener(address, port):
        if address == "20.190.160.1":
            opened.append((address, port))
            raise OSError("unreachable")
        return await failing(address, port)

    proxy._open = opener
    answer = await through(proxy, b"CONNECT login.microsoftonline.com:443 HTTP/1.1\r\nHost: x\r\n\r\n")
    assert answer.startswith(b"HTTP/1.1 200 ")
    assert opened == [("20.190.160.1", 443), ("40.126.0.1", 443)]


def test_detection_learns_the_network_from_the_browsers_address():
    net = SigninNetwork(
        None,
        "lollo-outlook-signin",
        resolve=lambda host: ["172.30.0.3"],
        route_source=lambda address: "172.30.0.2",
        interfaces=lambda: [("172.18.0.4", "255.255.0.0"), ("172.30.0.2", "255.255.255.0")],
    )
    assert net.detect() and net.contains(ipaddress.ip_address("172.30.0.9"))
    assert not net.contains(ipaddress.ip_address("172.18.0.5"))
    assert net.contains(ipaddress.ip_address("172.18.0.5"), ipaddress.ip_address("172.30.0.2"))


def test_refused_is_an_exception_with_a_status():
    assert Refused(403, "x", "h").status == 403


async def test_sharepoint_is_reached_only_by_the_persons_two_names_while_it_is_on(tmp_path):
    proxy, hosts, opened = make_proxy(tmp_path)

    async def tunnelled(host):
        return (await through(proxy, f"CONNECT {host}:443 HTTP/1.1\r\n\r\n".encode())).startswith(b"HTTP/1.1 200")

    mine = ("example.sharepoint.com", "example-my.sharepoint.com")
    others = (
        "other.sharepoint.com",
        "other-my.sharepoint.com",
        "example-admin.sharepoint.com",
        "a.example.sharepoint.com",
        "sharepoint.com",
        "example.sharepoint.com.example.net",
    )
    for host in mine + others:
        assert not await tunnelled(host), host
    hosts.use_sharepoint(mine)
    for host in mine:
        assert await tunnelled(host), host
    for host in others:
        assert not await tunnelled(host), host
    # Neither by hand, nor from a file written when that was possible.
    for host in ("other.sharepoint.com", "example.sharepoint.com"):
        with pytest.raises(HostError, match="its own section"):
            hosts.allow(host)
    assert not [h for h in hosts.refused() if h.endswith("sharepoint.com")], "which the page would offer to allow"
    (tmp_path / "signin-hosts.json").write_text(json.dumps({"allowed": ["other.sharepoint.com"]}))
    assert not SigninHosts(str(tmp_path / "signin-hosts.json")).allows("other.sharepoint.com")
    hosts.use_sharepoint(())
    for host in mine:
        assert not await tunnelled(host), host


def test_the_service_opens_the_way_only_while_sharepoint_is_on(service, settings):
    from lollo_outlook.service import Service

    on = {"levels": {"sharepoint": "readonly"}, "sharepointAddress": "example.sharepoint.com"}
    assert not service.hosts.allows("example.sharepoint.com")
    service.update_policy(on)
    assert service.hosts.allows("example.sharepoint.com") and service.hosts.allows("example-my.sharepoint.com")
    assert Service(settings).hosts.allows("example.sharepoint.com"), "after a restart too"
    service.update_policy({"levels": {"sharepoint": None}})
    assert not service.hosts.allows("example.sharepoint.com")


async def test_graph_is_reached_by_its_exact_name_only_while_teams_is_on(tmp_path):
    proxy, hosts, _ = make_proxy(tmp_path)

    async def tunnelled(host):
        return (await through(proxy, f"CONNECT {host}:443 HTTP/1.1\r\n\r\n".encode())).startswith(b"HTTP/1.1 200")

    graph = "graph.microsoft.com"
    others = ("x.graph.microsoft.com", "graph.microsoft.com.example.net", "teams.microsoft.com", "api.spaces.skype.com")
    for host in (graph, *others):
        assert not await tunnelled(host), host
    assert graph not in hosts.refused(), "which the page would offer to allow"
    with pytest.raises(HostError, match="Teams and Planner alone"):
        hosts.allow(graph)
    hosts.use_graph(True)
    assert await tunnelled(graph)
    for host in others:
        assert not await tunnelled(host), host
    # Nor from a file, or by a wider name allowed by hand.
    (tmp_path / "signin-hosts.json").write_text(json.dumps({"allowed": [graph, "x.graph.microsoft.com"]}))
    again = SigninHosts(str(tmp_path / "signin-hosts.json"))
    assert not again.allows(graph) and not again.allows("x.graph.microsoft.com")
    hosts.use_graph(False)
    assert not await tunnelled(graph)
