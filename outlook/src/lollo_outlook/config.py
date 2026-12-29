"""Settings, read once from the environment compose/outlook.yml passes in."""

from __future__ import annotations

import ipaddress
import os
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from lollo_common.mailscreen import DEFAULT_BASE_URL, SCREEN_TOKEN

# The pages live under this path on the lollo host, behind the tunnel route of
# the same name, and agents reach the MCP endpoint at http://lollo-outlook:8000/mcp.
PREFIX = "/outlook"

# Outlook REST v2.0 is the API this talks to, with the bearer token Outlook on the
# web sends to it, taken in the sign-in browser (signin.py), as outlook-access does.
# Microsoft announced its retirement for March 2024; docs/outlook.md says so.
API_HOST = "outlook.office.com"
API_BASE = f"https://{API_HOST}/api/v2.0"

# The sign-in browser (compose/outlook.yml) and the secret it is driven with.
SIGNIN_URL = "ws://lollo-outlook-signin:9000"
SIGNIN_HOST = "lollo-outlook-signin"
SIGNIN_SECRET = re.compile(r"[A-Za-z0-9_-]{43,}")

# Renew the token at the call that needs it once it has less than this left.
REFRESH_WINDOW_SECONDS = 300
# A call waits at most this long for the MCP bridge (bff/src/mcp-bridge/client.ts
# gives a tool call 120 s).
HTTP_TIMEOUT_SECONDS = 45
# An attachment larger than this is described, not returned inline.
MAX_ATTACHMENT_BYTES = 8 * 1024 * 1024
# SharePoint (openspec sharepoint-read-only). One request; a whole tool call, which ends
# before `letta mcp call` gives up on it at 60 s (the bridge would wait 120 s), so that the
# agent gets a reason; a renewal it started goes on, for the next call; a file, delivered whole or not at all.
SHAREPOINT_HTTP_SECONDS = 30
SHAREPOINT_TOOL_SECONDS = 55
MAX_SHAREPOINT_FILE_BYTES = 8 * 1024 * 1024
# Teams (openspec teams-read-only): one request, and a whole tool call, as SharePoint's.
TEAMS_HTTP_SECONDS = 30
TEAMS_TOOL_SECONDS = 55
# Planner (openspec planner-access), the same.
PLANNER_HTTP_SECONDS = 30
PLANNER_TOOL_SECONDS = 55
# Calls of Teams' and Planner's tools at once, both counted together, the others wait: each
# may hold an answer of 4 MB, read into several times that, and the container has 256 MB for
# mail and SharePoint too.
GRAPH_CALLS_AT_ONCE = 2
# After a renewal that brought no token Teams or Planner takes, how long calls don't try
# another.
TEAMS_REST_SECONDS = 600.0
# The most items a list tool returns in one call, and the most recipients or attendees
# it shows of each. Lettuce's MCP bridge passes on the first 30,000 characters of an
# answer (MAX_TOOL_TEXT, bff/src/internal-tools/types.ts) and cuts the rest, the cursor
# at the end first: a full page has to fit. tests/test_answer_size.py measures it.
MAX_MESSAGES = 30
MAX_EVENTS = 30
MAX_TASKS = 50
MAX_LISTED_PEOPLE = 3
# Teams', Planner's and SharePoint's lists are filled up to this size instead (paging.answer_size):
# their rows differ too much for a number of them. The rest is for what goes around them.
MAX_ANSWER_CHARS = 27_000


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Settings:
    team_domain: str
    audience: str
    issuer: str
    allowed_users: frozenset[str]
    public_origin: str
    # Encrypts the stored session at rest; generated once per stack by lolloctl,
    # held only in the environment, never written to the data volume.
    secret: str
    data_dir: str
    # The mail screen (compose/mail-screen.yml): its URL and this service's own
    # token. Either one empty means screening is unavailable, as when they are
    # missing or malformed: mail still works, and the page says why.
    screen_url: str = ""
    screen_token: str = field(default="", repr=False)
    # The sign-in browser (outlook/signin/): its address and the secret only it and
    # this service hold. An empty secret means sign-in is unavailable: the page says
    # to run lolloctl up.
    signin_secret: str = field(default="", repr=False)
    signin_url: str = SIGNIN_URL
    # The sign-in network, when set; otherwise detected from the browser's address.
    signin_network: str = ""
    # The sign-in browser's proxy (signinproxy.py); 0 picks a free port, for tests.
    proxy_port: int = 8888

    @property
    def token_path(self) -> str:
        return os.path.join(self.data_dir, "session.enc")

    @property
    def sharepoint_path(self) -> str:
        return os.path.join(self.data_dir, "sharepoint.enc")

    @property
    def teams_path(self) -> str:
        return os.path.join(self.data_dir, "teams.enc")

    @property
    def policy_path(self) -> str:
        return os.path.join(self.data_dir, "policy.json")

    @property
    def screening_path(self) -> str:
        return os.path.join(self.data_dir, "screening.db")

    @property
    def hosts_path(self) -> str:
        return os.path.join(self.data_dir, "signin-hosts.json")

    @property
    def salt_path(self) -> str:
        return os.path.join(self.data_dir, "salt")

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> Settings:
        env = dict(os.environ if env is None else env)

        def required(key: str) -> str:
            value = env.get(key, "").strip()
            if not value:
                raise ConfigError(f"{key} is required")
            return value

        secret = required("OUTLOOK_SECRET")
        if len(secret) < 32:
            raise ConfigError("OUTLOOK_SECRET is too short")
        allowed = frozenset(
            part.strip().lower() for part in env.get("ALLOWED_USERS", "").split(",") if part.strip()
        )
        if not allowed:
            raise ConfigError("ALLOWED_USERS is required")
        team = required("CF_ACCESS_TEAM_DOMAIN")
        screen_token = env.get("SCREEN_TOKEN", "").strip()
        screen_url = env.get("SCREEN_URL", "").strip().rstrip("/") or DEFAULT_BASE_URL
        if not SCREEN_TOKEN.fullmatch(screen_token) or not _usable_url(screen_url):
            screen_url = screen_token = ""
        signin_secret = env.get("OUTLOOK_SIGNIN_SECRET", "").strip()
        if not SIGNIN_SECRET.fullmatch(signin_secret):
            signin_secret = ""
        signin_network = env.get("OUTLOOK_SIGNIN_NETWORK_CIDR", "").strip()
        if signin_network:
            try:
                ipaddress.ip_network(signin_network, strict=False)
            except ValueError as error:
                raise ConfigError("OUTLOOK_SIGNIN_NETWORK_CIDR is not a network") from error
        return cls(
            team_domain=team,
            audience=required("CF_ACCESS_AUD"),
            # Empty in every stack.env today: the team domain's issuer, as the
            # other lollo services do.
            issuer=env.get("CF_ACCESS_ISSUER", "").strip() or f"https://{team}.cloudflareaccess.com",
            allowed_users=allowed,
            public_origin=required("PUBLIC_ORIGIN"),
            secret=secret,
            data_dir=env.get("OUTLOOK_DATA_DIR", "/data").strip() or "/data",
            screen_url=screen_url,
            screen_token=screen_token,
            signin_secret=signin_secret,
            signin_network=signin_network,
        )


def _usable_url(url: str) -> bool:
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and bool(parts.hostname) and not parts.query and not parts.fragment
