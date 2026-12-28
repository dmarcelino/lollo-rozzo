"""Settings, read once from the environment that compose/gmail-triggers.yml passes in."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from lollo_common.executor import EXECUTOR_TOKEN
from lollo_common.mailscreen import DEFAULT_BASE_URL, SCREEN_TOKEN

# The pages live under this path on the lollo's host, behind the tunnel route
# of the same name. The executor's API (lollo_common.executor) is outside it,
# so the tunnel never routes it.
PREFIX = "/gmail-triggers"

DEFAULT_POLL_SECONDS = 120
# The executor runs every minute; three missed runs mean it is not running.
HEARTBEAT_STALE_SECONDS = 180
# A claimed request with no result after this long was lost.
LOST_AFTER_SECONDS = 600
# Requests handed to the executor per call.
MAX_CLAIM = 20
# Google switched off or disconnected for longer than this: start again from
# now instead of replaying what arrived meanwhile.
RESUME_AFTER_SECONDS = 1800
# A pause nobody chose (the sign-in expired): all mail since the last good poll
# is caught up if Google is back within this long of it; past it, only the mail
# of this long before now, so an agent never acts on very old mail.
CATCH_UP_SECONDS = 48 * 3600
# A catch-up that searches by date starts this long before the last good poll:
# mail that arrived while that poll ran is not lost.
CATCH_UP_OVERLAP_SECONDS = 10 * 60
# Gmail unusable for this long, for a reason someone must fix: one notice. Well
# under RESUME_AFTER_SECONDS, so reconnecting at once still saves the mail.
PAUSE_NOTICE_AFTER_SECONDS = 15 * 60

DEFAULT_MAX_PER_HOUR = 6
MAX_MAX_PER_HOUR = 60
MAX_RULES = 50
MAX_RULE_NAME = 80
MAX_RULE_PROMPT = 4000
MAX_SENDERS = 50
MAX_LABELS = 20
# Subjects reach the agent as one line of at most this many characters.
MAX_SUBJECT = 120
# Emails per request; the rest wait for the next run.
MAX_LISTED_MESSAGES = 30
# Held matches kept per rule while its hourly limit is reached.
MAX_PENDING_PER_RULE = 500
# Message metadata fetched per poll. Candidates beyond this are not checked
# (not marked handled either) and are recorded as a gap the page shows.
MAX_FETCH_PER_POLL = 200
# Handled message ids are kept this long (history ids move forward anyway).
HANDLED_KEEP_SECONDS = 30 * 86400
# Run log entries kept per rule.
RUNS_KEEP_PER_RULE = 200
# On a rule anyone may set off: senders new to it whose mail may start a run in
# any 24 hours. Mail from further new senders is set aside (no run) and shown
# on the rule's page; each new sender sends the person one notice either way.
NEW_SENDERS_PER_DAY = 3

# Mail screening (the person's switch on the screening page; lollo-mail-screen).
# New inbox messages screened per poll, oldest first; the rest wait.
MAX_SCREEN_PER_POLL = 50
# Screen calls in one UTC day; past it, new mail is unscreened (and counted).
# The service has its own, usually lower, daily cap (MAIL_SCREEN_DAILY_CAP).
SCREEN_DAILY_LIMIT = 1000
# A message waits at most this long for a verdict; then it is unscreened and its runs go ahead.
SCREEN_WAIT_SECONDS = 3600
# Screen calls at once.
SCREEN_CONCURRENCY = 4
# One screen call; the service gives its judge 20 seconds.
SCREEN_TIMEOUT_SECONDS = 30.0
# The page's status call.
SCREEN_STATUS_TIMEOUT_SECONDS = 3.0
# Every screen call failing for this long sends the person one notice.
SCREEN_FAIL_NOTICE_SECONDS = 3600
# Verdicts, held mail and quarantine entries are kept this long; Gmail deletes
# Spam after 30 days.
SCREEN_KEEP_SECONDS = 30 * 86400
# Quarantine entries checked per poll for mail Gmail has deleted.
QUARANTINE_CHECKS_PER_POLL = 10
# Addresses on the trusted-sender list.
MAX_TRUSTED_SENDERS = 100


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Settings:
    team_domain: str
    audience: str
    issuer: str
    allowed_users: frozenset[str]
    public_origin: str
    # The executor's bearer token, LOLLO_EXECUTOR_TOKEN (compose passes it from stack.env).
    executor_token: str = field(repr=False)
    data_dir: str = "/data"
    creds_dir: str = "/creds"
    policy_dir: str = "/policy"
    poll_seconds: int = DEFAULT_POLL_SECONDS
    # The mail screen (SCREEN_URL, SCREEN_TOKEN). "" when SCREEN_TOKEN is
    # missing or malformed: screening is then unavailable, and the page says the
    # operator must run `lolloctl up`. Never a reason not to start.
    screen_url: str = DEFAULT_BASE_URL
    screen_token: str = field(default="", repr=False)

    @property
    def db_path(self) -> str:
        return os.path.join(self.data_dir, "triggers.db")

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
        origin = required("PUBLIC_ORIGIN").rstrip("/")
        if not origin.startswith("https://"):
            raise ConfigError("PUBLIC_ORIGIN must be https://")
        try:
            poll = int(env.get("POLL_SECONDS", "").strip() or DEFAULT_POLL_SECONDS)
        except ValueError as e:
            raise ConfigError("POLL_SECONDS must be a number of seconds") from e
        if not 30 <= poll <= 3600:
            raise ConfigError("POLL_SECONDS must be between 30 and 3600")
        token = env.get("LOLLO_EXECUTOR_TOKEN", "").strip()
        if not EXECUTOR_TOKEN.fullmatch(token):
            raise ConfigError("LOLLO_EXECUTOR_TOKEN must be 64 lowercase hex characters")
        screen_token = env.get("SCREEN_TOKEN", "").strip()
        if not SCREEN_TOKEN.fullmatch(screen_token):
            screen_token = ""
        screen_url = env.get("SCREEN_URL", "").strip().rstrip("/") or DEFAULT_BASE_URL
        parts = urlsplit(screen_url)
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.query or parts.fragment:
            # Unusable: screening is unavailable, as without a token.
            screen_url, screen_token = "", ""
        return cls(
            team_domain=team,
            audience=required("CF_ACCESS_AUD"),
            issuer=env.get("CF_ACCESS_ISSUER", "").strip() or f"https://{team}.cloudflareaccess.com",
            allowed_users=users,
            public_origin=origin,
            executor_token=token,
            data_dir=env.get("GMAIL_TRIGGERS_DATA", "").strip() or "/data",
            creds_dir=env.get("GOOGLE_CREDS_DIR", "").strip() or "/creds",
            policy_dir=env.get("GOOGLE_POLICY_DIR", "").strip() or "/policy",
            poll_seconds=poll,
            screen_url=screen_url,
            screen_token=screen_token,
        )
