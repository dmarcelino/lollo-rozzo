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
# One person's `each` records in one app, counted the same way: viewers write
# them, so one person must not be able to use up the app's limit for everyone.
MAX_EACH_PER_PERSON = 256 * 1024
# And how many they may have there, in every collection together: the size alone
# would let one person store hundreds of thousands of tiny records, all of which
# a preview, a migration, a snapshot and an export load.
MAX_EACH_RECORDS = 1000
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

# -- access requests (mini-apps/access-requests) ---------------------------------
# Pending requests one app holds at most; more are dropped, answered the same.
MAX_PENDING_REQUESTS = 20
# A pending request is forgotten after this; the person may then ask again.
REQUEST_DAYS = 14
# A declined person can't make a request for the app for this long.
DECLINE_DAYS = 30
# At most one notice per app in this many seconds; the rest wait on the page.
NOTICE_INTERVAL = 3600
DAY = 86400

# The libraries a version may name, and the file each one is in under LIBS_DIR,
# with the global it defines (mini-apps/README.md, the skill).
LIBRARIES = {
    "preact": ("htm-preact-standalone.umd.js", "htmPreact"),
    "chart": ("chart.umd.min.js", "Chart"),
}


@dataclass(frozen=True)
class Access:
    """One listener's Access application and origin, as lollo_common.auth reads it."""

    team_domain: str
    audience: str
    issuer: str
    allowed_users: frozenset[str]
    public_origin: str


@dataclass(frozen=True)
class Settings:
    team_domain: str
    # The apps host's Access application (CF_APPS_AUD) and origin: the apps listener's.
    audience: str
    issuer: str
    # The stack's person: every address here owns every app (mini-apps/sharing).
    allowed_users: frozenset[str]
    public_origin: str
    # The lollo host's (CF_LOLLO_AUD, LOLLO_ORIGIN): the owner listener's, for
    # the owner pages under /mini-apps/, which only ALLOWED_USERS may open.
    owner_audience: str
    owner_origin: str
    data_dir: str = "/data"
    libs_dir: str = "/app/libs"

    @property
    def owner_access(self) -> Access:
        return Access(self.team_domain, self.owner_audience, self.issuer, self.allowed_users, self.owner_origin)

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
        owner_origin = required("OWNER_ORIGIN").rstrip("/")
        if not owner_origin.startswith("https://"):
            raise ConfigError("OWNER_ORIGIN must be https://")
        audience, owner_audience = required("CF_ACCESS_AUD"), required("OWNER_ACCESS_AUD")
        # One audience for both would let a token from the apps host, where
        # anyone signs in, open the owner pages.
        if audience == owner_audience or origin == owner_origin:
            raise ConfigError("the owner pages need the lollo's Access application and host, not the apps host's")
        return cls(
            team_domain=team,
            audience=audience,
            issuer=env.get("CF_ACCESS_ISSUER", "").strip() or f"https://{team}.cloudflareaccess.com",
            allowed_users=users,
            public_origin=origin,
            owner_audience=owner_audience,
            owner_origin=owner_origin,
            data_dir=env.get("MINI_APPS_DATA", "").strip() or "/data",
            libs_dir=env.get("MINI_APPS_LIBS", "").strip() or "/app/libs",
        )
