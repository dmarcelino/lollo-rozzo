"""The sign-in browser's only way out: an HTTP CONNECT proxy on port 8888
(openspec outlook-rest-streamed-signin, D4).

- It serves only the `outlook-signin` network (guard.SigninNetwork), and nothing
  until that network is known.
- It takes CONNECT to port 443 of a host on Microsoft's list or the person's
  (signinhosts.py), and nothing else: no plain HTTP, no other port, no IP literal.
- It resolves the name itself and refuses it if any address is not a public one
  (private, loopback, link-local, CGNAT, metadata, multicast, reserved), then
  connects to an address it checked: IPv4 ones first, each in turn, as a Compose
  network has no IPv6 route unless it is turned on.
- It never opens the TLS it carries, and logs the host and the verdict, never more.
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import socket
from collections.abc import Awaitable, Callable

from .guard import SigninNetwork, ip
from .signinhosts import HOST, SigninHosts, normalize

log = logging.getLogger("lollo_outlook.proxy")

PORT = 8888
MAX_HEAD = 8192
HEAD_SECONDS = 10.0
CONNECT_SECONDS = 10.0
ATTEMPT_SECONDS = 4.0
IDLE_SECONDS = 300.0
CHUNK = 65536

Resolver = Callable[[str], Awaitable[list[str]]]


async def resolve(host: str) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    return sorted({str(info[4][0]) for info in infos})


def public(address: str) -> bool:
    found = ip(address)
    if found is None:
        return False
    if found.version == 4 and found in ipaddress.ip_network("100.64.0.0/10"):
        return False
    return found.is_global and not (found.is_multicast or found.is_reserved or found.is_link_local)


class Refused(Exception):
    def __init__(self, status: int, why: str, host: str = ""):
        super().__init__(why)
        self.status = status
        self.host = host


class SigninProxy:
    def __init__(
        self,
        network: SigninNetwork,
        hosts: SigninHosts,
        resolver: Resolver = resolve,
        opener: Callable[[str, int], Awaitable[tuple[asyncio.StreamReader, asyncio.StreamWriter]]] | None = None,
    ):
        self._network = network
        self._hosts = hosts
        self._resolve = resolver
        self._open = opener or (lambda host, port: asyncio.open_connection(host, port))
        self._server: asyncio.Server | None = None

    async def start(self, host: str = "0.0.0.0", port: int = PORT) -> None:
        self._server = await asyncio.start_server(self.handle, host, port, limit=MAX_HEAD)

    async def close(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()

    def admits(self, peer: str, local: str | None) -> bool:
        """Whether a connection comes from the sign-in network."""
        address = ip(peer)
        if address is None:
            return False
        if not self._network.known and not self._network.detect():
            return False
        return self._network.contains(address, ip(local))

    async def target(self, head: bytes) -> tuple[str, list[str]]:
        """The host and the checked addresses a request head may reach (IPv4 first),
        or Refused."""
        try:
            line = head.split(b"\r\n", 1)[0].decode("ascii")
        except UnicodeDecodeError:
            raise Refused(400, "unreadable") from None
        parts = line.split(" ")
        if len(parts) != 3 or parts[0] != "CONNECT" or not parts[2].startswith("HTTP/1."):
            raise Refused(405, "not CONNECT")
        name, _, port = parts[1].rpartition(":")
        host = normalize(name)
        if port != "443" or not HOST.fullmatch(host):
            raise Refused(403, "not a host on port 443", host if HOST.fullmatch(host) else "")
        if not self._hosts.allows(host):
            raise Refused(403, "not allowed", host)
        try:
            addresses = await self._resolve(host)
        except OSError:
            raise Refused(502, "does not resolve", host) from None
        if not addresses or not all(public(a) for a in addresses):
            raise Refused(403, "resolves to a private address", host)
        return host, sorted(addresses, key=lambda a: (":" in a, a))

    async def _connect(self, addresses: list[str]) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        """A connection to the first checked address that answers."""
        failure: BaseException = OSError("no address")
        for address in addresses:
            try:
                return await asyncio.wait_for(self._open(address, 443), ATTEMPT_SECONDS)
            except (OSError, TimeoutError) as error:
                failure = error
        raise failure

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer, local = writer.get_extra_info("peername"), writer.get_extra_info("sockname")
        try:
            if not self.admits(peer[0] if peer else "", local[0] if local else None):
                log.warning("refused a proxy connection from outside the sign-in network")
                return
            try:
                head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), HEAD_SECONDS)
            except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, TimeoutError):
                return
            try:
                host, addresses = await self.target(head)
                up_reader, up_writer = await asyncio.wait_for(self._connect(addresses), CONNECT_SECONDS)
            except Refused as refused:
                if refused.host and refused.status == 403:
                    self._hosts.note_refused(refused.host)
                log.info("proxy refused %s: %s", refused.host or "a request", refused)
                writer.write(f"HTTP/1.1 {refused.status} Refused\r\nContent-Length: 0\r\n\r\n".encode())
                await writer.drain()
                return
            except (OSError, TimeoutError):
                log.info("proxy could not reach %s", host)
                writer.write(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n")
                await writer.drain()
                return
            log.info("proxy allowed %s", host)
            writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            await writer.drain()
            await self._pump(reader, writer, up_reader, up_writer)
        except (ConnectionError, OSError):
            pass
        finally:
            writer.close()

    @staticmethod
    async def _pump(
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        up_reader: asyncio.StreamReader,
        up_writer: asyncio.StreamWriter,
    ) -> None:
        async def copy(src: asyncio.StreamReader, dst: asyncio.StreamWriter) -> None:
            try:
                while data := await asyncio.wait_for(src.read(CHUNK), IDLE_SECONDS):
                    dst.write(data)
                    await dst.drain()
            except (ConnectionError, OSError, TimeoutError):
                pass
            finally:
                if dst.can_write_eof():
                    try:
                        dst.write_eof()
                    except OSError:
                        pass

        try:
            await asyncio.gather(copy(reader, up_writer), copy(up_reader, writer))
        finally:
            up_writer.close()
