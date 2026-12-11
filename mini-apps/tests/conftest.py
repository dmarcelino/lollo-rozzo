from __future__ import annotations

import time
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from lollo_common.auth import Authenticator

from lollo_mini_apps.config import Settings
from lollo_mini_apps.service import Service
from lollo_mini_apps.store import Store

OWNER = "alfred@gmail.com"
EDITOR = "hal@example.com"
VIEWER = "lucius@example.com"
STRANGER = "stranger@example.com"
ORIGIN = "https://alfred-apps.example.com"
# The lollo host, where the owner pages are, under /mini-apps/.
OWNER_ORIGIN = "https://alfred-lollo.example.com"
T0 = 1_800_000_000.0

PAGE_HTML = "<!doctype html><html><head><title>t</title></head><body><p>hi</p></body></html>"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class Clock:
    def __init__(self) -> None:
        self.t = T0

    def __call__(self) -> float:
        self.t += 1
        return self.t


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        team_domain="team1",
        audience="aud-apps",
        issuer="https://team1.cloudflareaccess.com",
        allowed_users=frozenset({OWNER}),
        public_origin=ORIGIN,
        owner_audience="aud-lollo",
        owner_origin=OWNER_ORIGIN,
        data_dir=str(tmp_path),
        libs_dir=str(tmp_path / "libs"),
    )


@pytest.fixture
def store(settings: Settings) -> Store:
    return Store(settings.db_path, clock=Clock())


@pytest.fixture
def service(store: Store, settings: Settings) -> Service:
    return Service(store, settings)


def new_app(service: Service, **kw: Any) -> str:
    args = {"name": "Shopping list", "html": PAGE_HTML, "libraries": ["preact"]}
    args.update(kw)
    return service.create_app(**args)["app_id"]


def shared_app(service: Service) -> str:
    app_id = new_app(service)
    service.share(app_id, OWNER, EDITOR, "editor")
    service.share(app_id, OWNER, VIEWER, "viewer")
    return app_id


@pytest.fixture(scope="session")
def signing_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def make_jwt(key: Any, **over: Any) -> str:
    now = int(time.time())
    claims = {
        "aud": ["aud-apps"],
        "iss": "https://team1.cloudflareaccess.com",
        "email": OWNER,
        "iat": now,
        "exp": now + 3600,
        "sub": "user-1",
    }
    claims.update(over)
    return jwt.encode(
        {k: v for k, v in claims.items() if v is not None}, key, algorithm="RS256", headers={"kid": "test-key"}
    )


@pytest.fixture
def authenticator(settings: Settings, signing_key: Any) -> Authenticator:
    public = signing_key.public_key()
    return Authenticator(settings, key_resolver=lambda token: public, any_email=True)


@pytest.fixture
def owner_authenticator(settings: Settings, signing_key: Any) -> Authenticator:
    """The owner listener's, as __main__ builds it: the lollo's audience, ALLOWED_USERS only."""
    public = signing_key.public_key()
    return Authenticator(settings.owner_access, key_resolver=lambda token: public)
