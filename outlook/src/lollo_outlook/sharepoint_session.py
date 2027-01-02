"""SharePoint's session (openspec sharepoint-read-only, D2): the cookies each of the
person's two hosts set, sealed in /data/sharepoint.enc, apart from Outlook's.

It belongs to the account of the connected mailbox: the file names that account, and one
of another account is deleted when it is read. Each host is connected on its own. What
signin.py got in the sign-in browser is confirmed here before it is stored: SharePoint
itself must say that the session is the connected account's.

Nothing here logs a cookie, a host or an address.
"""

from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import Awaitable, Callable
from typing import Any

from . import crypto, logs
from .signin import NeedsPerson, covers
from .signinhosts import SHAREPOINT_DOMAINS, under
from .tokens import LostAccess, SessionStore, clean_cookies

log = logging.getLogger("lollo_outlook.sharepoint")

KIND = b"lollo-outlook-sharepoint-v1"
OTHER_ACCOUNT = "SharePoint came back as another account than the connected mailbox."
# How SharePoint names a work account: claims, then its address.
_LOGIN = re.compile(r"i:0#\.f\|membership\|([^|]+)", re.IGNORECASE)

Cookies = tuple[dict[str, Any], ...]


def host_cookies(host: str, cookies: Any) -> Cookies:
    """Those of the browser's cookies that a browser would send to this host, and that
    SharePoint set: never Microsoft's sign-in cookies."""
    return tuple(
        c for c in clean_cookies(cookies)
        if under(c["domain"].lstrip("."), SHAREPOINT_DOMAINS) and covers(c["domain"], host)
    )


class SharepointSession:
    def __init__(self, settings: Any, store: SessionStore, hosts: tuple[str, ...] = ()):
        self._path = settings.sharepoint_path
        self._store = store
        self._hosts = hosts
        self._whoami: Callable[[str, Cookies], Awaitable[str]] | None = None
        self._opening: frozenset[str] = frozenset()
        self._why: dict[str, str] = {}
        self._cookies: dict[str, Cookies] = self._load()
        self._protect()

    def use_whoami(self, whoami: Callable[[str, Cookies], Awaitable[str]]) -> None:
        """How a host is asked whose session these cookies are (sharepoint_client.py)."""
        self._whoami = whoami

    # -- the file ----------------------------------------------------------

    def _load(self) -> dict[str, Cookies]:
        try:
            with open(self._path, "rb") as handle:
                blob = handle.read()
        except FileNotFoundError:
            return {}
        session = self._store.session
        try:
            raw = json.loads(crypto.open_sealed(self._store.key, blob, KIND))
            if session is not None and (raw["oid"], raw["tid"]) == (session.oid, session.tid):
                kept = {h: host_cookies(h, raw["hosts"][h]) for h in self._hosts if h in raw["hosts"]}
                if kept:
                    return kept
        except (crypto.CryptoError, ValueError, KeyError, TypeError) as error:
            log.warning("stored SharePoint session unreadable (%s)", type(error).__name__)
        self._remove()  # unreadable, another account's, or SharePoint is off
        return {}

    def _save(self) -> None:
        session = self._store.session
        if session is None or not self._cookies:
            self._remove()
            return
        raw = {"oid": session.oid, "tid": session.tid, "hosts": {h: list(c) for h, c in self._cookies.items()}}
        tmp = f"{self._path}.tmp"
        with open(tmp, "wb") as handle:
            handle.write(crypto.seal(self._store.key, json.dumps(raw).encode("utf-8"), KIND))
        os.replace(tmp, self._path)

    def _remove(self) -> None:
        for path in (self._path, f"{self._path}.tmp"):
            try:
                os.remove(path)
            except FileNotFoundError:
                pass

    def _protect(self) -> None:
        values = [str(c["value"]) for cookies in self._cookies.values() for c in cookies]
        logs.SECRET_FILTER.protect("sharepoint", values)

    # -- what signin.py needs (signin.SharePoint) ---------------------------

    @property
    def hosts(self) -> tuple[str, ...]:
        return self._hosts

    def cookies(self, host: str) -> Cookies | None:
        """The host's cookies; None when it isn't connected."""
        return self._cookies.get(host)

    async def confirm(self, host: str, cookies: list[dict[str, Any]]) -> None:
        assert self._whoami is not None
        found = _LOGIN.fullmatch(await self._whoami(host, host_cookies(host, cookies)))
        if not found or found[1].strip().lower() != self._store.account:
            log.info("SharePoint answered as another account")
            raise NeedsPerson(OTHER_ACCOUNT)

    def keep(self, connection: int, host: str, cookies: list[dict[str, Any]]) -> None:
        if connection != self._store.connection or self._store.session is None or host not in self._hosts:
            raise LostAccess("the connection changed; try again")
        self._cookies[host] = host_cookies(host, cookies)
        self._why.pop(host, None)
        self._save()
        self._protect()

    def opening(self, hosts: tuple[str, ...]) -> None:
        self._opening = frozenset(hosts)

    def note(self, host: str, why: str) -> None:
        """Why the last attempt did not connect the host, for the page."""
        if host in self._hosts:
            self._why[host] = why

    # -- the rest of the service --------------------------------------------

    def use_hosts(self, hosts: tuple[str, ...]) -> None:
        """The person's hosts from now on: none when SharePoint was turned off. Others
        than before end the session."""
        if hosts != self._hosts:
            self._hosts = hosts
            self.clear()

    def use_account(self) -> None:
        """Another connection: the same account's session stays, another's goes."""
        if self._cookies:
            self._cookies = self._load()
            self._protect()
        self._why.clear()

    def clear(self) -> None:
        self._cookies = {}
        self._why.clear()
        self._opening = frozenset()
        self._remove()
        self._protect()

    def is_opening(self, host: str) -> bool:
        return host in self._opening

    def why(self, host: str) -> str:
        return self._why.get(host, "")
