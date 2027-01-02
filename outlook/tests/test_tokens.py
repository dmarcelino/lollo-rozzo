import json
import logging
import time

import jwt
import pytest

from lollo_outlook import crypto, logs
from lollo_outlook.tokens import ConnectError, SessionStore, clean_cookies, session_from_capture

from .conftest import COOKIE, EMAIL, TOKEN, session

COOKIES = [
    {"name": "OutlookSession", "value": COOKIE, "domain": "outlook.office.com", "path": "/", "expires": -1, "httpOnly": True, "secure": True, "sameSite": "None", "size": 40, "priority": "Medium"},
    {"name": "ESTSAUTHPERSISTENT", "value": "sign-in-cookie-ghi-1234567890", "domain": ".login.microsoftonline.com"},
]


def token(**over):
    claims = {
        "aud": "https://outlook.office.com",
        "oid": "oid-1",
        "tid": "tid-1",
        "upn": "Alfred@Gmail.com",
        "scp": "Mail.ReadWrite Calendars.ReadWrite",
        "exp": int(time.time()) + 3600,
        **over,
    }
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, "not-microsofts-key-0123456789abcdef", algorithm="HS256")


def test_a_capture_becomes_a_session():
    got = session_from_capture(token(), COOKIES)
    assert (got.account, got.oid, got.tid, got.anchor) == (EMAIL, "oid-1", "tid-1", "PUID:oid-1@tid-1")
    assert got.scopes == ("Mail.ReadWrite", "Calendars.ReadWrite")
    # Only the fields a cookie is set again with.
    assert got.cookies[0] == {"name": "OutlookSession", "value": COOKIE, "domain": "outlook.office.com", "path": "/", "expires": -1.0, "httpOnly": True, "secure": True, "sameSite": "None"}
    assert got.cookies[1]["path"] == "/" and "sameSite" not in got.cookies[1]


@pytest.mark.parametrize("aud", ["https://outlook.office365.com/", "00000002-0000-0ff1-ce00-000000000000", ["x", "outlook.cloud.microsoft"]])
def test_outlooks_audiences_are_taken(aud):
    assert session_from_capture(token(aud=aud), []).account == EMAIL


@pytest.mark.parametrize(
    "over",
    [
        {"aud": "https://graph.microsoft.com"},
        {"aud": "https://outlook.office.com.evil.example.com"},
        {"aud": None},
        {"exp": int(time.time()) - 1},
        {"exp": None},
        {"oid": None},
        {"tid": None},
        {"upn": None},
        {"upn": "not-an-address"},
    ],
)
def test_a_capture_that_is_not_a_usable_outlook_token_is_refused(over):
    with pytest.raises(ConnectError):
        session_from_capture(token(**over), COOKIES)


@pytest.mark.parametrize("raw", ["", "abc", "a.b.c", "Bearer x.y"])
def test_something_that_is_no_token_is_refused(raw):
    with pytest.raises(ConnectError):
        session_from_capture(raw, COOKIES)


def test_odd_cookies_are_dropped():
    odd = [None, 3, {"name": "", "value": "x", "domain": "a"}, {"name": "a", "value": 1, "domain": "a"}, {"name": "a", "value": "x" * 9000, "domain": "a"}, {"name": "a", "value": "x"}]
    assert clean_cookies(odd) == [] and clean_cookies("x") == []


def test_store_round_trip(settings):
    store = SessionStore(settings)
    assert store.session is None
    store.set(session())
    assert store.account == EMAIL
    # A fresh store from the same settings reads the sealed session back.
    reloaded = SessionStore(settings)
    assert reloaded.session == store.session
    reloaded.disconnect()
    assert SessionStore(settings).session is None


def test_no_file_on_the_volume_holds_the_token_a_cookie_or_the_address(settings):
    import pathlib

    SessionStore(settings).set(session())
    files = [p for p in pathlib.Path(settings.data_dir).rglob("*") if p.is_file()]
    assert files
    for path in files:
        raw = path.read_bytes()
        for secret in [*session().secrets(), EMAIL, "oid-1"]:
            assert secret.encode() not in raw, path.name


def test_wrong_secret_cannot_read(settings):
    SessionStore(settings).set(session())
    other = settings.__class__(
        team_domain=settings.team_domain,
        audience=settings.audience,
        issuer=settings.issuer,
        allowed_users=settings.allowed_users,
        public_origin=settings.public_origin,
        secret="a-totally-different-secret-value-32xx",
        data_dir=settings.data_dir,
    )
    # A different secret cannot read it: it loads as disconnected, never as someone
    # else's token.
    assert SessionStore(other).session is None


def test_a_session_of_the_graph_version_is_not_used_and_is_removed(settings, monkeypatch):
    key = crypto.derive_key(settings.secret, crypto.load_or_create_salt(settings.salt_path))
    monkeypatch.setattr(crypto, "_AAD", b"lollo-outlook-session-v1")
    old = {"access_token": "a", "refresh_token": "r" * 20, "account": EMAIL, "client_id": "c", "token_endpoint": "https://x"}
    with open(settings.token_path, "wb") as handle:
        handle.write(crypto.seal(key, json.dumps(old).encode()))
    monkeypatch.undo()
    assert SessionStore(settings).session is None
    with pytest.raises(FileNotFoundError):
        open(settings.token_path, "rb")


def test_needs_refresh(settings):
    store = SessionStore(settings)
    store.set(session(expires_at=10_000_000_000))
    assert not store.needs_refresh(300, now=0)
    assert store.needs_refresh(300, now=10_000_000_000)


def test_logs_filter_scrubs_the_token_and_the_cookies(settings):
    logs.setup()
    store = SessionStore(settings)
    store.set(session())
    logger = logging.getLogger("lollo_outlook.test")
    for secret in (TOKEN, COOKIE, "sign-in-cookie-ghi-1234567890"):
        record = logger.makeRecord("x", logging.INFO, __file__, 1, f"token is {secret}", None, None)
        assert logs.SECRET_FILTER.filter(record) is True
        assert secret not in record.getMessage() and "[REDACTED]" in record.getMessage()


def test_two_sessions_are_scrubbed_apart():
    kept = logs.SecretFilter()

    def scrubbed(text):
        record = logging.getLogger("x").makeRecord("x", logging.INFO, __file__, 1, text, None, None)
        kept.filter(record)
        return "[REDACTED]" in record.getMessage() and text.split()[-1] not in record.getMessage()

    kept.protect("outlook", ["outlook-value-1234567890"])
    kept.protect("sharepoint", ["sharepoint-value-1234567890"])
    kept.protect("outlook", ["outlook-value-new-1234567890"])
    assert scrubbed("got outlook-value-new-1234567890") and scrubbed("got sharepoint-value-1234567890")
    # What was replaced is a secret no more, and ending one leaves the other.
    kept.protect("outlook", [])
    assert not scrubbed("got outlook-value-new-1234567890") and scrubbed("got sharepoint-value-1234567890")


# ── the sign-in cookies another service refreshed ────────────────────────────

FRESH = [
    {"name": "ESTSAUTHPERSISTENT", "value": "sign-in-cookie-fresh-1234567890", "domain": ".login.microsoftonline.com"},
    {"name": "OutlookSession", "value": "not-outlooks-business-1234567890", "domain": "outlook.office.com"},
    {"name": "FedAuth", "value": "fedauth-1234567890", "domain": "example.sharepoint.com"},
]


def test_only_microsofts_sign_in_cookies_are_refreshed(settings):
    store = SessionStore(settings)
    store.set(session())
    before = store.session
    assert store.refresh_sign_in(store.connection, "oid-1", "tid-1", FRESH)
    after = SessionStore(settings).session  # as written, too
    assert after == store.session
    assert {c["name"]: c["value"] for c in after.cookies} == {
        "OutlookSession": COOKIE,
        "ESTSAUTHPERSISTENT": "sign-in-cookie-fresh-1234567890",
    }
    assert (after.token, after.expires_at, after.account) == (before.token, before.expires_at, before.account)


def test_nothing_is_refreshed_for_another_connection_account_or_without_cookies(settings):
    store = SessionStore(settings)
    store.set(session())
    started, before = store.connection, store.session
    assert not store.refresh_sign_in(started, "oid-2", "tid-1", FRESH)
    assert not store.refresh_sign_in(started, "oid-1", "tid-1", FRESH[1:])
    assert store.session == before
    store.set(session(account="hal@example.com", oid="oid-2"))
    assert not store.refresh_sign_in(started, "oid-1", "tid-1", FRESH)
    store.disconnect()
    assert not store.refresh_sign_in(store.connection, "oid-1", "tid-1", FRESH) and store.session is None
