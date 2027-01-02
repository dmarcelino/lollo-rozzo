"""The Microsoft Graph token Outlook's own page sends, shared by Teams and Planner
(openspec teams-read-only, D1, D3, and planner-access, D1), sealed in /data/teams.enc, apart
from the other sessions. The file keeps the name and the label it had when only Teams used it,
so a Teams connected before Planner came stays connected.

There is one token for both. It is kept while it opens a service the person connected, and
deleted when it opens none. A token is taken only when its claims name Graph as the audience,
the connected mailbox's account and tenant, and a permission a connected service needs. Nothing
is asked for: no token is redeemed, and one that says anything else is dropped. The file names
its account, and one of another account is deleted when it is read.

`GraphAccess` is one service's side of it: whether the person connected it, the token when it
opens that service, and why it doesn't. A service that is off, or that the token doesn't open,
sees no token.

Nothing here logs a token, an account or a tenant.
"""

from __future__ import annotations

import json
import logging
import os
import time
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from . import crypto, logs
from .levels import PLANNER, TEAMS
from .tokens import ConnectError, SessionStore, claims_of

log = logging.getLogger("lollo_outlook.graph")

KIND = b"lollo-outlook-teams-v1"
GRAPH_AUDIENCES = ("https://graph.microsoft.com", "00000003-0000-0000-c000-000000000000")
# A token with less than this left is renewed before it is used.
EXPIRY_WINDOW_SECONDS = 60

OTHER_ACCOUNT = "Teams came back as another account than the connected mailbox."
NO_CHATS = "Your account's sign-in to Outlook gives no access to chats."
NO_TOKEN = "Outlook's page gave no access to Teams in time."
PLANNER_OTHER_ACCOUNT = "Planner came back as another account than the connected mailbox."
NO_PLANS = "This account gives no access to Planner."
PLANNER_NO_TOKEN = "Outlook's page gave no access to Planner in time."
NO_SENDING = "This account gives no access to write in Teams."
NOT_BOTH = "Outlook's page gave no access that opens both Teams and Planner."


# What sending a chat message takes, one of them. Never asked for: without it, agents only read.
SENDS = frozenset({"chatmessage.send", "chat.readwrite"})


@dataclass(frozen=True)
class Needs:
    """What a service needs of the token: one of these permissions. And how it says that
    there is none."""

    name: str
    label: str
    scopes: frozenset[str]
    no_access: str
    no_token: str
    other_account: str


NEEDS = (
    Needs(TEAMS, "Teams", frozenset({"chat.read", "chat.readwrite"}), NO_CHATS, NO_TOKEN, OTHER_ACCOUNT),
    Needs(
        PLANNER,
        "Planner",
        frozenset({"group.readwrite.all", "tasks.readwrite"}),
        NO_PLANS,
        PLANNER_NO_TOKEN,
        PLANNER_OTHER_ACCOUNT,
    ),
)


def _expiry_of(claims: dict[str, Any]) -> float:
    try:
        return float(claims.get("exp") or 0)
    except (TypeError, ValueError):
        return 0.0


def _scopes_of(claims: dict[str, Any]) -> frozenset[str]:
    return frozenset(str(claims.get("scp") or "").lower().split())


class GraphSession:
    """The one token. `on` names the services the person connected."""

    def __init__(self, settings: Any, store: SessionStore, on: Iterable[str] = ()):
        self._path = settings.teams_path
        self._store = store
        connected = set(on)
        self.teams, self.planner = self.services = tuple(GraphAccess(self, needs, needs.name in connected) for needs in NEEDS)
        self._token, self._expires_at, self._scopes = "", 0.0, frozenset[str]()
        self._load()

    # -- the file ----------------------------------------------------------

    def _load(self) -> None:
        self._token, self._expires_at, self._scopes = "", 0.0, frozenset()
        try:
            with open(self._path, "rb") as handle:
                blob = handle.read()
        except FileNotFoundError:
            self._protect()
            return
        session = self._store.session
        try:
            raw = json.loads(crypto.open_sealed(self._store.key, blob, KIND))
            if session is not None and (raw["oid"], raw["tid"]) == (session.oid, session.tid):
                token = str(raw["token"])
                self._token, self._expires_at, self._scopes = token, float(raw["expires_at"]), _scopes_of(claims_of(token))
        except (crypto.CryptoError, ConnectError, ValueError, KeyError, TypeError) as error:
            log.warning("stored Microsoft Graph session unreadable (%s)", type(error).__name__)
        self._protect()
        self._drop_unused()  # unreadable, another account's, or for a service that is off

    def _save(self, oid: str, tid: str) -> None:
        raw = {"token": self._token, "expires_at": self._expires_at, "oid": oid, "tid": tid}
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
        logs.SECRET_FILTER.protect("graph", [self._token])

    def _drop_unused(self) -> None:
        """Deletes a token that opens no connected service."""
        if not self._token or not self._opened():
            self._token, self._expires_at, self._scopes = "", 0.0, frozenset()
            self._remove()
            self._protect()

    # -- what it opens -------------------------------------------------------

    def opens(self, access: GraphAccess) -> bool:
        return access.on and bool(self._scopes & access.needs.scopes)

    @property
    def sends(self) -> bool:
        """Whether the kept token may send a chat message."""
        return bool(self._scopes & SENDS)

    def _opened(self) -> frozenset[str]:
        return frozenset(access.name for access in self.services if self.opens(access))

    @property
    def token(self) -> str:
        return self._token

    def expired(self, window_seconds: float = 0) -> bool:
        return self._expires_at - time.time() <= window_seconds

    def take(self, connection: int, tokens: Iterable[str], first: str = "") -> dict[str, str]:
        """Keep the token among these that opens most of the connected services, `first`
        before another, then one that may send a chat message while Teams is on, then the one
        that lasts longest. By service: "" when the token kept now opens it, else why not. A
        token that still works is never given up for one that opens less, so that connecting
        one service can't disconnect the other, nor for one that opens the same but can't send."""
        whys = {access.name: access.needs.no_token for access in self.services}
        on = [access for access in self.services if access.on]
        session = self._store.session
        if not on or session is None or connection != self._store.connection:
            return whys
        held = frozenset[str]() if self.expired(EXPIRY_WINDOW_SECONDS) else self._opened()
        held_sends = bool(held) and self.teams.on and self.sends
        best: tuple[tuple[int, bool, bool, float], str, frozenset[str]] | None = None
        for token in tokens:
            try:
                claims = claims_of(token)
            except ConnectError:
                continue
            if str(claims.get("aud") or "").lower().rstrip("/") not in GRAPH_AUDIENCES:
                continue
            if (claims.get("oid"), claims.get("tid")) != (session.oid, session.tid):
                whys.update({access.name: access.needs.other_account for access in on})
                continue
            scopes, expires_at = _scopes_of(claims), _expiry_of(claims)
            opens = frozenset(access.name for access in on if scopes & access.needs.scopes)
            for access in on:
                if access.name not in opens and whys[access.name] == access.needs.no_token:
                    whys[access.name] = access.needs.no_access
            if not opens or expires_at <= time.time():
                continue
            if not held <= opens:
                whys.update(dict.fromkeys(opens - held, NOT_BOTH))
                continue
            sends = self.teams.on and bool(scopes & SENDS)
            if held_sends and not sends and opens == held:
                whys.update(dict.fromkeys(held, ""))
                continue
            rank = (len(opens), first in opens, sends, expires_at)
            if best is None or rank > best[0]:
                best = rank, token, scopes
        if best is None:
            return whys
        (*_, self._expires_at), self._token, self._scopes = best
        # Before it is written: an error while writing must not log it.
        self._protect()
        self._save(session.oid, session.tid)
        for access in on:
            if self.opens(access):
                whys[access.name] = ""
            access.note(whys[access.name])
        log.info("a Microsoft Graph token was kept")
        return whys

    def refused(self, token: str) -> bool:
        """Microsoft no longer takes this token, whatever its own time says."""
        if not token or token != self._token:
            return False
        self._expires_at = 0.0
        return True

    # -- the rest of the service --------------------------------------------

    def use_account(self) -> None:
        """Another connection: the same account's token stays, another's goes."""
        if self._token:
            self._load()
        for access in self.services:
            access.note("")

    def clear(self) -> None:
        """Deletes the token, whoever used it."""
        self._token, self._expires_at, self._scopes = "", 0.0, frozenset()
        for access in self.services:
            access.reset()
        self._remove()
        self._protect()


class GraphAccess:
    """One service's side of the token: what signin.py, its client and the page need."""

    def __init__(self, session: GraphSession, needs: Needs, on: bool):
        self._session = session
        self.needs = needs
        self._on = on
        self._why = ""
        self._opening = False

    @property
    def name(self) -> str:
        return self.needs.name

    @property
    def label(self) -> str:
        return self.needs.label

    @property
    def on(self) -> bool:
        """Whether the person connected this service."""
        return self._on

    @property
    def token(self) -> str:
        """The kept token, or "" when it doesn't open this service."""
        return self._session.token if self._session.opens(self) else ""

    @property
    def only_reads(self) -> bool:
        """Whether there is a token for this service that may not send a chat message."""
        return bool(self.token) and not self._session.sends

    @property
    def why(self) -> str:
        return self._why

    @property
    def is_opening(self) -> bool:
        return self._opening

    @property
    def works(self) -> bool:
        """Whether there is a token for this service that nothing is known against."""
        return bool(self.token) and not self._why and not self.expired(EXPIRY_WINDOW_SECONDS)

    def take(self, connection: int, tokens: Iterable[str]) -> str:
        """Keep a token for this service, if one of these is: "", or why none was."""
        return self._session.take(connection, tokens, self.name)[self.name]

    def opening(self, opening: bool) -> None:
        self._opening = opening

    def note(self, why: str) -> None:
        """Why this service isn't connected, for the page and the tools."""
        self._why = why

    def refused(self, token: str, why: str = "") -> None:
        """Microsoft no longer takes this token, whatever its own time says."""
        if self._session.refused(token):
            self._why = why or self._why

    def expired(self, window_seconds: float = 0) -> bool:
        return self._session.expired(window_seconds)

    def use(self, on: bool) -> None:
        """Turned on or off by the person. The token goes here and now when nothing else
        uses it."""
        self._on = on
        if not on:
            self.reset()
        self._session._drop_unused()

    def reset(self) -> None:
        self._why = ""
        self._opening = False
