"""The sign-in browser's network, and the guard in front of every route
(openspec outlook-rest-streamed-signin, D4). Ported from lollo_browser/guard.py.

Nothing on the `outlook-signin` network gets an answer from the app: a page in the
sign-in browser must not reach /mcp or the Outlook page. A request is refused when
its peer address is in that network, or when it arrived on this container's own
address there. The network is OUTLOOK_SIGNIN_NETWORK_CIDR when set, and otherwise
detected: the address the browser's name resolves to, the local address that routes
to it, and that interface's netmask. While the browser's name does not resolve, the
browser is not running and the network has no other member (`check_stack` holds
that), so the app serves as usual: Outlook keeps working where the sign-in browser
can't start. When the name resolves but the network still can't be worked out, only
loopback is served.

The proxy (signinproxy.py) asks the same object the other way round: it serves
only that network.
"""

from __future__ import annotations

import fcntl
import ipaddress
import json
import logging
import socket
import struct
from collections.abc import Callable, Iterable

from starlette.types import ASGIApp, Receive, Scope, Send

log = logging.getLogger("lollo_outlook.guard")

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network

_SIOCGIFADDR = 0x8915
_SIOCGIFNETMASK = 0x891B


def ip(value: object) -> IPAddress | None:
    try:
        address = ipaddress.ip_address(str(value))
    except ValueError:
        return None
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        return address.ipv4_mapped
    return address


def resolve(host: str) -> list[str]:
    return sorted({info[4][0] for info in socket.getaddrinfo(host, None, socket.AF_INET, socket.SOCK_STREAM)})


def route_source(address: str) -> str:
    """The local address the kernel picks to reach address (no packet is sent)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect((address, 9))
        return s.getsockname()[0]


def ipv4_interfaces() -> Iterable[tuple[str, str]]:
    """(address, netmask) of every IPv4 interface (Linux ioctls)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        for _, name in socket.if_nameindex():
            req = struct.pack("256s", name.encode()[:15])
            try:
                addr = socket.inet_ntoa(fcntl.ioctl(s.fileno(), _SIOCGIFADDR, req)[20:24])
                mask = socket.inet_ntoa(fcntl.ioctl(s.fileno(), _SIOCGIFNETMASK, req)[20:24])
            except OSError:
                continue
            yield addr, mask


class SigninNetwork:
    """Which addresses belong to the sign-in browser's network."""

    def __init__(
        self,
        explicit: IPNetwork | None,
        browser_host: str,
        resolve: Callable[[str], list[str]] = resolve,
        route_source: Callable[[str], str] = route_source,
        interfaces: Callable[[], Iterable[tuple[str, str]]] = ipv4_interfaces,
    ) -> None:
        self.networks: set[IPNetwork] = {explicit} if explicit else set()
        self.local: set[IPAddress] = set()
        # The browser's name did not resolve at the last try: it is not running.
        self.absent = False
        self._auto = explicit is None
        self._host = browser_host
        self._resolve = resolve
        self._route_source = route_source
        self._interfaces = interfaces

    @property
    def known(self) -> bool:
        return bool(self.networks)

    def detect(self) -> bool:
        """Learn the network from the browser's address. Returns whether it is known."""
        if not self._auto:
            return True
        try:
            try:
                addresses = self._resolve(self._host)
            except socket.gaierror:
                addresses = []
            self.absent = not addresses
            masks = dict(self._interfaces())
            for browser_ip in addresses:
                local = self._route_source(browser_ip)
                if local not in masks or local == browser_ip:
                    continue
                network = ipaddress.ip_network(f"{local}/{masks[local]}", strict=False)
                if ipaddress.ip_address(browser_ip) in network and network.prefixlen > 0:
                    if network not in self.networks:
                        log.info("sign-in network detected: %s", network)
                    self.networks.add(network)
                    self.local.add(ipaddress.ip_address(local))
        except OSError as e:
            log.info("sign-in network not detected yet: %s", e.strerror or type(e).__name__)
        return self.known

    def contains(self, peer: IPAddress, local: IPAddress | None = None) -> bool:
        """Whether a connection came from the sign-in network (by its peer, or by the
        local address it arrived on)."""
        if local is not None and local in self.local:
            return True
        return any(peer.version == n.version and peer in n for n in self.networks)


async def _refuse(send: Send, status: int, message: str) -> None:
    body = json.dumps({"error": message}).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
                (b"cache-control", b"no-store"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


class Guard:
    """Refuses every request from the sign-in network, and every request from
    anywhere but loopback while the sign-in browser runs and its network is not
    known."""

    def __init__(self, app: ASGIApp, network: SigninNetwork) -> None:
        self.app = app
        self.network = network

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        reason = self.refusal(scope)
        if reason is not None:
            status, message = reason
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
            else:
                await _refuse(send, status, message)
            return
        await self.app(scope, receive, send)

    def refusal(self, scope: Scope) -> tuple[int, str] | None:
        peer = ip((scope.get("client") or ("",))[0])
        local = ip((scope.get("server") or ("",))[0])
        if peer is None:
            return 403, "refused"
        if peer.is_loopback:
            return None
        if not self.network.known and not self.network.detect():
            if self.network.absent:
                return None  # no browser, so nothing else on its network
            return 503, "starting: the sign-in network is not known yet"
        if self.network.contains(peer, local):
            log.warning("refused a request from the sign-in network")
            return 403, "refused"
        return None
