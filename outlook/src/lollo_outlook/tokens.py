"""The connected Outlook session: the bearer token Outlook on the web sent to its
API, the sign-in browser's Microsoft cookies, and who it belongs to, sealed at rest
on the data volume (openspec outlook-rest-streamed-signin, D2).

signin.py takes the token and the cookies in the sign-in browser and hands them
here; `session_from_capture` checks them into a Session. The token's claims are read
without checking its signature: it is Microsoft's token for Microsoft's API, and the
sidecar only needs its expiry and whose it is. The HTTP calls live in
outlook_client.py and signin.py; this module only holds and persists state.
"""

from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass, replace
from typing import Any
from urllib.parse import urlsplit

import jwt

from . import crypto, logs
from .signinhosts import under

log = logging.getLogger("lollo_outlook.tokens")

# What an Outlook token names as its audience: Outlook's hosts, or Exchange Online's
# resource id.
OUTLOOK_AUDIENCES = frozenset(
    {
        "outlook.office.com",
        "outlook.office365.com",
        "outlook.cloud.microsoft",
        "00000002-0000-0ff1-ce00-000000000000",
    }
)
# A cookie as the sign-in browser gets and sets it (Chromium's DevTools protocol).
COOKIE_FIELDS = ("name", "value", "domain", "path", "expires", "httpOnly", "secure", "sameSite")
SAME_SITE = ("Strict", "Lax", "None")
# Microsoft's own sign-in: the cookies that can sign in to any of its services, which a
# renewal of one service may refresh for all of them.
SIGN_IN_DOMAINS = ("microsoftonline.com",)
MAX_COOKIES = 300
MAX_COOKIE_BYTES = 8192


class ConnectError(ValueError):
    """What the sign-in browser captured is not a usable Outlook session."""


class LostAccess(Exception):
    """The session is gone or can't be renewed: the person must sign in again."""


class SignInAgain(LostAccess):
    """Microsoft asks for the person: the kept sign-in can't renew the token. Unlike
    a renewal that could not run (a sign-in under way, the browser busy or down),
    trying again does not help."""


@dataclass(frozen=True)
class Session:
    token: str
    expires_at: float
    account: str
    oid: str
    tid: str
    audience: str
    scopes: tuple[str, ...]
    cookies: tuple[dict[str, Any], ...]

    @property
    def anchor(self) -> str:
        """What Outlook's X-AnchorMailbox header names for the account's own mailbox."""
        return f"PUID:{self.oid}@{self.tid}"

    def secrets(self) -> list[str]:
        """The values logs must never hold."""
        return [self.token, *(str(c.get("value") or "") for c in self.cookies)]

    def to_json(self) -> dict[str, Any]:
        return {
            "token": self.token,
            "expires_at": self.expires_at,
            "account": self.account,
            "oid": self.oid,
            "tid": self.tid,
            "audience": self.audience,
            "scopes": list(self.scopes),
            "cookies": [dict(c) for c in self.cookies],
        }

    @classmethod
    def from_json(cls, raw: dict[str, Any]) -> Session:
        return cls(
            token=str(raw["token"]),
            expires_at=float(raw.get("expires_at") or 0),
            account=str(raw["account"]),
            oid=str(raw["oid"]),
            tid=str(raw["tid"]),
            audience=str(raw.get("audience") or ""),
            scopes=tuple(str(s) for s in raw.get("scopes") or []),
            cookies=tuple(clean_cookies(raw.get("cookies") or [])),
        )


def _audience(value: Any) -> str:
    """The token's audience when it is Outlook's, else ""."""
    for aud in value if isinstance(value, list) else [value]:
        text = str(aud or "").strip().lower().rstrip("/")
        host = urlsplit(text).hostname if "://" in text else text
        if host in OUTLOOK_AUDIENCES:
            return text
    return ""


def claims_of(token: str) -> dict[str, Any]:
    """The JWT's claims, unchecked; ConnectError when it is not a JWT."""
    if token.count(".") != 2:
        raise ConnectError("the captured header holds no token")
    try:
        claims = jwt.decode(token, options={"verify_signature": False})
    except jwt.PyJWTError as error:
        raise ConnectError("the captured token could not be read") from error
    if not isinstance(claims, dict):
        raise ConnectError("the captured token could not be read")
    return claims


def clean_cookies(cookies: Any) -> list[dict[str, Any]]:
    """The cookies in the shape they are kept and set again: only the known fields,
    each of its type; a cookie that is not shaped so is dropped."""
    out: list[dict[str, Any]] = []
    for cookie in cookies if isinstance(cookies, list) else []:
        if not isinstance(cookie, dict):
            continue
        name, value, domain = cookie.get("name"), cookie.get("value"), cookie.get("domain")
        if not (isinstance(name, str) and name and isinstance(value, str) and isinstance(domain, str) and domain):
            continue
        if len(name) + len(value) > MAX_COOKIE_BYTES:
            continue
        kept: dict[str, Any] = {
            "name": name,
            "value": value,
            "domain": domain.lower(),
            "path": cookie.get("path") if isinstance(cookie.get("path"), str) and cookie.get("path") else "/",
            "expires": float(cookie["expires"]) if isinstance(cookie.get("expires"), (int, float)) else -1.0,
            "httpOnly": cookie.get("httpOnly") is True,
            "secure": cookie.get("secure") is True,
        }
        if cookie.get("sameSite") in SAME_SITE:
            kept["sameSite"] = cookie["sameSite"]
        out.append(kept)
    return out[:MAX_COOKIES]


def is_sign_in_cookie(cookie: dict[str, Any]) -> bool:
    """A cookie of Microsoft's sign-in, not of a service or a company's own site."""
    return under(str(cookie.get("domain") or "").lower().lstrip("."), SIGN_IN_DOMAINS)


def session_from_capture(token: str, cookies: Any, now: float | None = None) -> Session:
    """Check a captured bearer token and the browser's cookies into a Session. Fails
    closed: a token that is not Outlook's, has expired, or names no account is refused."""
    token = token.strip()
    claims = claims_of(token)
    audience = _audience(claims.get("aud"))
    if not audience:
        raise ConnectError("the captured token is not for Outlook")
    oid, tid = str(claims.get("oid") or claims.get("puid") or ""), str(claims.get("tid") or "")
    if not oid or not tid:
        raise ConnectError("the captured token names no account")
    account = ""
    for key in ("upn", "preferred_username", "unique_name", "email"):
        value = str(claims.get(key) or "").strip().lower()
        if "@" in value:
            account = value
            break
    if not account:
        raise ConnectError("the captured token names no address")
    try:
        expires_at = float(claims.get("exp") or 0)
    except (TypeError, ValueError):
        expires_at = 0.0
    if expires_at <= (time.time() if now is None else now):
        raise ConnectError("the captured token has expired")
    scopes = tuple(str(claims.get("scp") or "").split())
    return Session(token, expires_at, account, oid, tid, audience, scopes, tuple(clean_cookies(cookies)))


class SessionStore:
    """Holds the current Session in memory and sealed on disk."""

    def __init__(self, settings: Any):
        self._path = settings.token_path
        self._key = crypto.derive_key(settings.secret, crypto.load_or_create_salt(settings.salt_path))
        self._session: Session | None = self._load()
        # Counts connects and disconnects, so that an answer asked for on one
        # connection is never used on a later one.
        self._connection = 0
        self._protect()

    def _load(self) -> Session | None:
        try:
            with open(self._path, "rb") as handle:
                blob = handle.read()
        except FileNotFoundError:
            return None
        try:
            raw = json.loads(crypto.open_sealed(self._key, blob))
            return Session.from_json(raw)
        except (crypto.CryptoError, ValueError, KeyError, TypeError) as error:
            # A session we cannot read, one of the Graph version's included, is a
            # session we do not have, and nothing should keep it.
            log.warning("stored session unreadable (%s); treating as disconnected", type(error).__name__)
            self._remove()
            return None

    def _save(self, session: Session) -> None:
        blob = crypto.seal(self._key, json.dumps(session.to_json()).encode("utf-8"))
        tmp = f"{self._path}.tmp"
        with open(tmp, "wb") as handle:
            handle.write(blob)
        os.replace(tmp, self._path)

    def _remove(self) -> None:
        for path in (self._path, f"{self._path}.tmp"):
            try:
                os.remove(path)
            except FileNotFoundError:
                pass

    def _protect(self) -> None:
        logs.SECRET_FILTER.protect("outlook", self._session.secrets() if self._session else [])

    @property
    def key(self) -> bytes:
        """What seals the session: SharePoint's is sealed with it too."""
        return self._key

    @property
    def session(self) -> Session | None:
        return self._session

    @property
    def account(self) -> str | None:
        return self._session.account if self._session else None

    @property
    def connection(self) -> int:
        """Which connection this is: another number after every connect or disconnect."""
        return self._connection

    def set(self, session: Session) -> None:
        """Store and persist a session the person just signed in with."""
        self._connection += 1
        self._session = session
        self._save(session)
        self._protect()
        log.info("connected an Outlook account")

    def disconnect(self) -> None:
        self._connection += 1
        self._session = None
        self._remove()
        self._protect()

    def apply_renewal(self, connection: int, renewed: Session) -> Session:
        """Store what a renewal got for `connection`. The person may have disconnected
        or signed in again while it ran: then it is dropped. A renewal that came back
        as another account is refused, never stored under this one's name."""
        if self._session is None:
            raise LostAccess("not connected")
        if connection != self._connection:
            raise LostAccess("the connection changed; try again")
        if (renewed.oid, renewed.tid) != (self._session.oid, self._session.tid):
            raise LostAccess("the sign-in came back as another account; sign in again on the Outlook page")
        self._session = renewed
        self._save(renewed)
        self._protect()
        return renewed

    def refresh_sign_in(self, connection: int, oid: str, tid: str, cookies: Any) -> bool:
        """Keep the sign-in cookies another service's sign-in or renewal ended with, for
        later renewals of either service: only Microsoft's sign-in cookies change, never
        Outlook's token or cookies. False, and nothing stored, when the connection is no
        longer the one it started from, is another account's, or none came back."""
        session = self._session
        if session is None or connection != self._connection or (oid, tid) != (session.oid, session.tid):
            return False
        fresh = [c for c in clean_cookies(cookies) if is_sign_in_cookie(c)]
        if not fresh:
            return False
        kept = [c for c in session.cookies if not is_sign_in_cookie(c)]
        self._session = replace(session, cookies=tuple([*kept, *fresh][:MAX_COOKIES]))
        self._save(self._session)
        self._protect()
        return True

    def needs_refresh(self, window_seconds: int, now: float | None = None) -> bool:
        if self._session is None:
            return False
        now = time.time() if now is None else now
        return self._session.expires_at - now <= window_seconds
