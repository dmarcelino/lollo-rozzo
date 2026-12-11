"""Settings, read once from the environment compose/mini-apps.yml passes in, and
the service's fixed limits."""

from __future__ import annotations

import os
from dataclasses import dataclass


class ConfigError(Exception):
    pass


# How agents address the service on the stack network (compose/mini-apps.yml);
# /mcp accepts this host alone, and no Origin.
INTERNAL_NAME = "lollo-mini-apps"

# -- limits (mini-apps/data, mini-apps/versions, mini-apps/agent-tools) ----------
# One version's HTML. An MCP call carries it JSON-escaped, under the lollo
# default body cap of 1 MiB (lollo_common.limits), which /mcp keeps. JSON at most
# doubles quotes, backslashes and newlines, so even HTML made mostly of them
# (768 KiB escaped) leaves room for the call's other arguments. The cap can
# still win over this limit: control characters escape to six bytes each, and
# a client that escapes every non-ASCII character triples it; such a call gets
# a bare 413 before the service sees it, instead of this limit's message.
MAX_VERSION_BYTES = 384 * 1024
MAX_APPS = 50
MAX_GRANTS = 50
# Every live record of one app, counted as stored JSON.
MAX_APP_DATA_BYTES = 20 * 1024 * 1024
MAX_RECORD_BYTES = 256 * 1024
MAX_RECORD_DEPTH = 32
SNAPSHOTS_KEPT = 10
MAX_STEPS = 50
# Names an app's code uses for collections and fields.
MAX_NAME = 64
MAX_APP_NAME = 80
MAX_DESCRIPTION = 300
MAX_AGENT_NAME = 80
MAX_NOTE = 300
# Records a list returns at most; the SDK's list is for small apps.
MAX_LIST = 5000

# The libraries a version may name, and the file each one is in under LIBS_DIR,
# with the global it defines (mini-apps/README.md, the skill).
LIBRARIES = {
    "preact": ("htm-preact-standalone.umd.js", "htmPreact"),
    "chart": ("chart.umd.min.js", "Chart"),
}


@dataclass(frozen=True)
class Settings:
    team_domain: str
    audience: str
    issuer: str
    # The stack's person: every address here owns every app (mini-apps/sharing).
    allowed_users: frozenset[str]
    public_origin: str
    data_dir: str = "/data"
    libs_dir: str = "/app/libs"

    @property
    def db_path(self) -> str:
        return os.path.join(self.data_dir, "mini-apps.db")

    @property
    def owners(self) -> frozenset[str]:
        return self.allowed_users

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> Settings:
        env = dict(os.environ if env is None else env)

        def required(key: str) -> str:
            value = env.get(key, "").strip()
            if not value:
                raise ConfigError(f"{key} is required")
            return value

        team = required("CF_ACCESS_TEAM_DOMAIN")
        users = frozenset(u.strip().lower() for u in required("ALLOWED_USERS").split(",") if u.strip())
        if not users:
            raise ConfigError("ALLOWED_USERS is required")
        origin = required("PUBLIC_ORIGIN").rstrip("/")
        if not origin.startswith("https://"):
            raise ConfigError("PUBLIC_ORIGIN must be https://")
        return cls(
            team_domain=team,
            audience=required("CF_ACCESS_AUD"),
            issuer=env.get("CF_ACCESS_ISSUER", "").strip() or f"https://{team}.cloudflareaccess.com",
            allowed_users=users,
            public_origin=origin,
            data_dir=env.get("MINI_APPS_DATA", "").strip() or "/data",
            libs_dir=env.get("MINI_APPS_LIBS", "").strip() or "/app/libs",
        )
