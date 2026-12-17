"""Settings, read once from the environment that compose/mail-screen.yml passes in."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from lollo_common.executor import SOURCE
from lollo_common.mailscreen import MAX_MODEL, SCREEN_TOKEN

# This service's own name: no caller may take it.
OWN_SOURCE = "mail-screen"
# Each caller's token comes from SCREEN_TOKEN_<SOURCE>: SCREEN_TOKEN_GMAIL_TRIGGERS
# is Gmail triggers' (source gmail-triggers).
TOKEN_ENV = "SCREEN_TOKEN_"
# Model calls per caller per UTC day; past it, verdicts come from the fixed checks alone.
DEFAULT_DAILY_CAP = 500
MAX_DAILY_CAP = 1_000_000
# The judge (design D6): one call's whole budget, fallbacks included, and how
# many calls run at once.
JUDGE_TIMEOUT_SECONDS = 20.0
JUDGE_CONCURRENCY = 4
JUDGE_MAX_TOKENS = 200

_CONTROL = re.compile(r"[\x00-\x20\x7f-\x9f]")


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Settings:
    # Source name to its token; a source without a token cannot call.
    tokens: dict[str, str] = field(default_factory=dict, repr=False)
    # The OpenAI-compatible base URL ("" when none), e.g. http://host.docker.internal:8000/v1.
    url: str = ""
    model: str = ""
    api_key: str = field(default="", repr=False)
    daily_cap: int = DEFAULT_DAILY_CAP

    @property
    def model_configured(self) -> bool:
        return bool(self.url and self.model)

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> Settings:
        env = dict(os.environ if env is None else env)
        return cls(
            tokens=read_tokens(env),
            url=read_url(env.get("MAIL_SCREEN_URL", "")),
            model=read_model(env.get("MAIL_SCREEN_MODEL", "")),
            api_key=read_key(env.get("MAIL_SCREEN_API_KEY", "")),
            daily_cap=read_cap(env.get("MAIL_SCREEN_DAILY_CAP", "")),
        )


def read_tokens(env: dict[str, str]) -> dict[str, str]:
    """The callers' tokens, by source name. An empty value means that source
    cannot call; a malformed or shared token stops the service, since it could
    not say who called."""
    tokens: dict[str, str] = {}
    for key in sorted(env):
        if not key.startswith(TOKEN_ENV):
            continue
        value = env[key].strip()
        if not value:
            continue
        source = key.removeprefix(TOKEN_ENV).lower().replace("_", "-")
        if not SOURCE.fullmatch(source):
            raise ConfigError(f"{key} does not name a caller")
        if source == OWN_SOURCE:
            raise ConfigError(f"{key}: {OWN_SOURCE} is this service's own name, not a caller's")
        if not SCREEN_TOKEN.fullmatch(value):
            raise ConfigError(f"{key} must be 64 lowercase hex characters (lolloctl up makes it)")
        if value in tokens.values():
            raise ConfigError(f"{key} is the same as another caller's token; each caller needs its own")
        tokens[source] = value
    return tokens


def read_url(value: str) -> str:
    """The model's base URL without a trailing slash, or "" when unset."""
    value = value.strip()
    if not value:
        return ""
    parts = urlsplit(value)
    if (
        parts.scheme not in ("http", "https")
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
        or parts.query
        or parts.fragment
        or _CONTROL.search(value)
    ):
        # The message never repeats the value: it could hold a key.
        raise ConfigError(
            "MAIL_SCREEN_URL must be an http(s) base URL with no credentials, query or fragment, "
            "e.g. http://host.docker.internal:8000/v1"
        )
    return value.rstrip("/")


def read_model(value: str) -> str:
    value = value.strip()
    if len(value) > MAX_MODEL or _CONTROL.search(value):
        raise ConfigError(f"MAIL_SCREEN_MODEL must be one word of at most {MAX_MODEL} characters")
    return value


def read_key(value: str) -> str:
    value = value.strip()
    if _CONTROL.search(value):
        raise ConfigError("MAIL_SCREEN_API_KEY must be one line without spaces")
    return value


def read_cap(value: str) -> int:
    value = value.strip()
    if not value:
        return DEFAULT_DAILY_CAP
    if not value.isdigit() or int(value) > MAX_DAILY_CAP:
        raise ConfigError(f"MAIL_SCREEN_DAILY_CAP must be a whole number from 0 to {MAX_DAILY_CAP}")
    return int(value)
