"""Teams' session (openspec teams-read-only, D1, D3): the Microsoft Graph token Outlook's
own page sends, sealed in /data/teams.enc, apart from the other sessions.

A token is taken only when its claims name Graph as the audience, the connected mailbox's
account and tenant, and a permission to read chats. Nothing is asked for: no token is
redeemed, and one that says anything else is dropped. The file names its account, and one
of another account is deleted when it is read.

Nothing here logs a token, an account or a tenant.
"""

from __future__ import annotations

import json
import logging
import os
import time
from collections.abc import Iterable
from typing import Any

from . import crypto, logs
from .tokens import ConnectError, SessionStore, claims_of

log = logging.getLogger("lollo_outlook.teams")

KIND = b"lollo-outlook-teams-v1"
GRAPH_AUDIENCES = ("https://graph.microsoft.com", "00000003-0000-0000-c000-000000000000")
READS_CHATS = ("chat.read", "chat.readwrite")
OTHER_ACCOUNT = "Teams came back as another account than the connected mailbox."
NO_CHATS = "Your account's sign-in to Outlook gives no access to chats."
NO_TOKEN = "Outlook's page gave no access to Teams in time."


def expiry_of(claims: dict[str, Any]) -> float:
    try:
        return float(claims.get("exp") or 0)
    except (TypeError, ValueError):
        return 0.0


class TeamsSession:
    def __init__(self, settings: Any, store: SessionStore, on: bool = False):
        self._path = settings.teams_path
        self._store = store
        self._on = on
        self._why = ""
        self._opening = False
        self._token, self._expires_at = self._load()
        self._protect()

    # -- the file ----------------------------------------------------------

    def _load(self) -> tuple[str, float]:
        try:
            with open(self._path, "rb") as handle:
                blob = handle.read()
        except FileNotFoundError:
            return "", 0.0
        session = self._store.session
        try:
            raw = json.loads(crypto.open_sealed(self._store.key, blob, KIND))
            if self._on and session is not None and (raw["oid"], raw["tid"]) == (session.oid, session.tid):
                return str(raw["token"]), float(raw["expires_at"])
        except (crypto.CryptoError, ValueError, KeyError, TypeError) as error:
            log.warning("stored Teams session unreadable (%s)", type(error).__name__)
        self._remove()  # unreadable, another account's, or Teams is off
        return "", 0.0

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
        logs.SECRET_FILTER.protect("teams", [self._token])

    # -- what signin.py needs (signin.Teams) --------------------------------

    @property
    def on(self) -> bool:
        return self._on

    @property
    def token(self) -> str:
        """The kept token, or "" when Teams isn't connected."""
        return self._token

    def take(self, connection: int, tokens: Iterable[str]) -> str:
        """Keep the token among these that reads the connected account's chats and lasts
        longest. "" when one was kept, else why none was."""
        session = self._store.session
        if not self._on or session is None or connection != self._store.connection:
            return NO_TOKEN
        best, why = ("", 0.0), NO_TOKEN
        for token in tokens:
            try:
                claims = claims_of(token)
            except ConnectError:
                continue
            if str(claims.get("aud") or "").lower().rstrip("/") not in GRAPH_AUDIENCES:
                continue
            if (claims.get("oid"), claims.get("tid")) != (session.oid, session.tid):
                why = OTHER_ACCOUNT
            elif not {s.lower() for s in str(claims.get("scp") or "").split()} & set(READS_CHATS):
                why = NO_CHATS if why == NO_TOKEN else why
            elif (expires_at := expiry_of(claims)) > max(time.time(), best[1]):
                best = token, expires_at
        if not best[0]:
            return why
        self._token, self._expires_at = best
        self._why = ""
        # Before it is written: an error while writing must not log it.
        self._protect()
        self._save(session.oid, session.tid)
        log.info("Teams was connected")
        return ""

    def opening(self, opening: bool) -> None:
        self._opening = opening

    def note(self, why: str) -> None:
        """Why the last attempt did not connect Teams, for the page and the tools."""
        self._why = why

    def refused(self, token: str, why: str = "") -> None:
        """Microsoft no longer takes this token, whatever its own time says."""
        if token == self._token:
            self._expires_at = 0.0
            self._why = why or self._why

    # -- the rest of the service --------------------------------------------

    def expired(self, window_seconds: float = 0) -> bool:
        return self._expires_at - time.time() <= window_seconds

    def use(self, on: bool) -> None:
        """Turned on or off by the person. Off ends the session here and now."""
        self._on = on
        if not on:
            self.clear()

    def use_account(self) -> None:
        """Another connection: the same account's token stays, another's goes."""
        if self._token:
            self._token, self._expires_at = self._load()
            self._protect()
        self._why = ""

    def clear(self) -> None:
        self._token, self._expires_at = "", 0.0
        self._why = ""
        self._opening = False
        self._remove()
        self._protect()

    @property
    def is_opening(self) -> bool:
        return self._opening

    @property
    def why(self) -> str:
        return self._why
