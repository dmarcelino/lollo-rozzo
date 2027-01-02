"""SQLite in /data: rules, poll state, handled message ids, held matches, the run
log (which doubles as the executor's request queue), gaps in history, what
the executor last reported (agents, heartbeat), and screening's queue,
verdicts, held and quarantined mail and trusted senders. /data is mounted in
this sidecar only, so agents can't add, change or read rules.

Nothing here holds an email's body: a verdict is a level and codes from a
fixed set (lollo_common.mailscreen), and held and quarantined mail keeps only
its id, sender and one-line subject, like a held match."""

from __future__ import annotations

import json
import re
import sqlite3
import time
import uuid
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from lollo_common.executor import AgentAsks
from lollo_common.mailscreen import ScreenError, Verdict, parse_verdict

from .config import (
    HANDLED_KEEP_SECONDS,
    MAX_PENDING_PER_RULE,
    MAX_TRUSTED_SENDERS,
    RUNS_KEEP_PER_RULE,
    SCREEN_KEEP_SECONDS,
)

RULE_ID = re.compile(r"[0-9a-f]{16}")

SCHEMA = """
CREATE TABLE IF NOT EXISTS rules (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  enabled INTEGER NOT NULL,
  label_ids TEXT NOT NULL,
  label_names TEXT NOT NULL,
  senders TEXT NOT NULL,
  verified_only INTEGER NOT NULL,
  agent_id TEXT NOT NULL,
  agent_name TEXT NOT NULL,
  conversation TEXT NOT NULL,
  prompt TEXT NOT NULL,
  max_per_hour INTEGER NOT NULL,
  created INTEGER NOT NULL,
  updated INTEGER NOT NULL,
  -- 1: any sender may set it off (the person turned the switch on); its
  -- senders list is then empty. Added by _migrate on older stores.
  anyone INTEGER NOT NULL DEFAULT 0,
  -- Mail from new senders over NEW_SENDERS_PER_DAY, set aside without a run.
  set_aside INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS handled (message_id TEXT PRIMARY KEY, at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS pending (
  rule_id TEXT NOT NULL,
  message_id TEXT NOT NULL,
  sender TEXT NOT NULL,
  subject TEXT NOT NULL,
  at INTEGER NOT NULL,
  -- 1: matched while its message waited for the screen; not sent until its
  -- verdict (or the wait's end) says it runs. 2: let through since (by its
  -- verdict, or released by the person), and goes to the next poll's
  -- new-sender check before it may be sent. Added by _migrate on older stores.
  awaiting INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (rule_id, message_id)
);
CREATE TABLE IF NOT EXISTS runs (
  id TEXT PRIMARY KEY,
  rule_id TEXT NOT NULL,
  at INTEGER NOT NULL,
  test INTEGER NOT NULL,
  messages TEXT NOT NULL,
  total INTEGER NOT NULL,
  status TEXT NOT NULL,
  task_id TEXT NOT NULL DEFAULT '',
  error TEXT NOT NULL DEFAULT '',
  done_at INTEGER,
  -- The request the executor fetches (JSON), cleared once it is claimed.
  request TEXT NOT NULL DEFAULT '',
  claimed_at INTEGER
);
CREATE INDEX IF NOT EXISTS runs_by_status ON runs (status, at);
CREATE INDEX IF NOT EXISTS runs_by_rule ON runs (rule_id, at);
CREATE TABLE IF NOT EXISTS gaps (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  start INTEGER NOT NULL,
  end INTEGER NOT NULL,
  kind TEXT NOT NULL,
  skipped INTEGER NOT NULL DEFAULT 0
);
-- Gaps the person dismissed: kept in gaps, hidden from the page.
CREATE TABLE IF NOT EXISTS dismissed_gaps (gap_id INTEGER PRIMARY KEY, at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS agents (id TEXT PRIMARY KEY, name TEXT NOT NULL, pos INTEGER NOT NULL);
-- Screening (the poller's screening stage). New inbox messages waiting for the screen.
CREATE TABLE IF NOT EXISTS screen_queue (message_id TEXT PRIMARY KEY, queued_at INTEGER NOT NULL);
-- One row per message that left the queue. level NULL: unscreened, and `why`
-- says why (failed, expired, limit: counted on the page; skipped, off: not).
-- codes: JSON [{code, part}] from the fixed set. outcome: what its runs do
-- (run, hold, quarantine).
CREATE TABLE IF NOT EXISTS verdicts (
  message_id TEXT PRIMARY KEY,
  level TEXT,
  codes TEXT NOT NULL,
  complete INTEGER NOT NULL,
  outcome TEXT NOT NULL,
  why TEXT NOT NULL DEFAULT '',
  at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS verdicts_by_at ON verdicts (at);
-- Flagged mail from strangers whose runs wait for the person (rule_ids: JSON list).
CREATE TABLE IF NOT EXISTS held_review (
  message_id TEXT PRIMARY KEY,
  rule_ids TEXT NOT NULL,
  sender TEXT NOT NULL,
  subject TEXT NOT NULL,
  at INTEGER NOT NULL
);
-- Mail moved to Spam, with the rules it matched; listed until released, gone
-- from Gmail, or SCREEN_KEEP_SECONDS old.
CREATE TABLE IF NOT EXISTS quarantine (
  message_id TEXT PRIMARY KEY,
  rule_ids TEXT NOT NULL,
  sender TEXT NOT NULL,
  subject TEXT NOT NULL,
  at INTEGER NOT NULL,
  released_at INTEGER,
  checked_at INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS trusted_senders (address TEXT PRIMARY KEY, added_at INTEGER NOT NULL);
"""

# The senders each "anyone" rule has seen (one notice each). ran_at: when its
# mail was first let through to a run, which is what the NEW_SENDERS_PER_DAY
# cap counts; 0 for a sender seeded from the run log at the upgrade (known, and
# not counted); NULL while all its mail was set aside, so it is still new to
# the cap and its next mail is let through only if there is room.
RULE_SENDERS = """
CREATE TABLE rule_senders (
  rule_id TEXT NOT NULL,
  sender TEXT NOT NULL,
  first_seen INTEGER NOT NULL,
  ran_at INTEGER,
  PRIMARY KEY (rule_id, sender)
);
"""

# queued: waiting for the executor; claimed: handed to it, waiting for its result.
QUEUED, CLAIMED, OK, FAILED, LOST = "queued", "claimed", "ok", "failed", "lost"
# Gap kinds: Gmail's history expired; Google was unusable for a while; too many
# at once; matches dropped because too many were waiting; the part of a long
# sign-in outage that was not caught up. That last one ends CATCH_UP_SECONDS
# before its `end`, which is when Gmail was read again, as for the others: the
# page shows a gap for a while after its `end`.
GAP_EXPIRED, GAP_PAUSED, GAP_SKIPPED, GAP_DROPPED, GAP_OLDER = "expired", "paused", "skipped", "dropped", "older"
# State keys of a pause (see poller.py), all cleared once Gmail is read again.
# pause_notified: the notifications service accepted this pause's notice.
PAUSE_CLEARED: dict[str, str | None] = {
    "paused_since": None,
    "pause_chosen": None,
    "chosen_since": None,
    "pause_notified": None,
}
# pending.awaiting: sendable; waiting for the screen; to pass the new-sender check.
SENDABLE, AWAITING, TO_CHECK = 0, 1, 2
# What a screened message's runs do (verdicts.outcome).
RUN, HOLD, QUARANTINE = "run", "hold", "quarantine"
# Why a message is unscreened (verdicts.why). The first three count on the page.
FAILED_SCREEN, EXPIRED, OVER_LIMIT, SKIPPED, SWITCHED_OFF = "failed", "expired", "limit", "skipped", "off"
UNSCREENED_COUNTED = (FAILED_SCREEN, EXPIRED, OVER_LIMIT)


@dataclass
class Rule:
    name: str
    label_ids: list[str]
    agent_id: str
    prompt: str
    label_names: dict[str, str] = field(default_factory=dict)
    senders: list[str] = field(default_factory=list)
    verified_only: bool = True
    agent_name: str = ""
    conversation: str = "new"
    max_per_hour: int = 6
    enabled: bool = True
    # Any sender may set it off: the person's explicit choice, with no senders listed.
    anyone: bool = False
    id: str = ""
    created: int = 0
    updated: int = 0
    # Mail from new senders over the daily cap, set aside (read only).
    set_aside: int = 0

    def label_display(self) -> list[str]:
        return [self.label_names.get(lid, lid) for lid in self.label_ids]


@dataclass(frozen=True)
class Held:
    """One message waiting for its rule's next allowed run (or about to be sent).

    `verdict` and `tagged` are filled in when a request is built (triggers.plan):
    a tagged row carries the screen's verdict, or `unscreened` when verdict is None."""

    id: str
    sender: str
    subject: str
    verdict: Verdict | None = field(default=None, compare=False)
    tagged: bool = field(default=False, compare=False)


@dataclass(frozen=True)
class Outcome:
    """A message that left the screening queue: its verdict (None: unscreened,
    `why` says why) and what its runs do (RUN, HOLD, QUARANTINE)."""

    verdict: Verdict | None
    outcome: str = RUN
    why: str = ""


@dataclass(frozen=True)
class Flagged:
    """A held or quarantined message as the screening page lists it."""

    id: str
    rule_ids: list[str]
    sender: str
    subject: str
    at: int
    verdict: Verdict | None


@dataclass
class Run:
    id: str
    rule_id: str
    at: int
    test: bool
    messages: list[dict[str, str]]
    total: int
    status: str
    task_id: str = ""
    error: str = ""
    done_at: int | None = None
    request: dict[str, Any] | None = None


@dataclass(frozen=True)
class Agent:
    id: str
    name: str


@dataclass(frozen=True)
class Heartbeat:
    at: int
    letta_ok: bool
    error: str


def new_request_id() -> str:
    return uuid.uuid4().hex


class Store:
    def __init__(self, path: str, clock: Callable[[], float] = time.time):
        self._clock = clock
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL" if path != ":memory:" else "PRAGMA journal_mode=MEMORY")
        self._db.executescript(SCHEMA)
        self._migrate()

    def _migrate(self) -> None:
        """Brings a store from before "anyone" rules up to date, once, each step
        in the transaction that adds its column or table: a rule saved with no
        senders becomes an "anyone" rule (it kept matching any sender), and each
        rule's senders in its run log count as seen, so the upgrade sends no
        burst of new-sender notices."""
        columns = {r["name"] for r in self._db.execute("PRAGMA table_info(rules)")}
        # sqlite3 opens no transaction of its own before ALTER or CREATE: one
        # explicit transaction keeps a column and its update together.
        self._db.execute("BEGIN IMMEDIATE")
        with self._db:
            if "anyone" not in columns:
                self._db.execute("ALTER TABLE rules ADD COLUMN anyone INTEGER NOT NULL DEFAULT 0")
                self._db.execute("UPDATE rules SET anyone = 1 WHERE senders = '[]'")
            if "set_aside" not in columns:
                self._db.execute("ALTER TABLE rules ADD COLUMN set_aside INTEGER NOT NULL DEFAULT 0")
            if "awaiting" not in {r["name"] for r in self._db.execute("PRAGMA table_info(pending)")}:
                self._db.execute("ALTER TABLE pending ADD COLUMN awaiting INTEGER NOT NULL DEFAULT 0")
            exists = self._db.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'rule_senders'"
            ).fetchone()
            if exists is None:
                self._db.execute(RULE_SENDERS)
                seen: dict[tuple[str, str], int] = {}
                for row in self._db.execute("SELECT rule_id, at, messages FROM runs WHERE test = 0"):
                    for m in json.loads(row["messages"]):
                        sender = m.get("sender") or ""
                        if sender:
                            key = (row["rule_id"], sender)
                            seen[key] = min(seen.get(key, row["at"]), row["at"])
                self._db.executemany(
                    "INSERT INTO rule_senders (rule_id, sender, first_seen, ran_at) VALUES (?, ?, ?, 0)",
                    [(r, s, at) for (r, s), at in seen.items()],
                )

    def now(self) -> int:
        return int(self._clock())

    # -- rules ----------------------------------------------------------------
    @staticmethod
    def _rule(row: sqlite3.Row) -> Rule:
        return Rule(
            id=row["id"],
            name=row["name"],
            enabled=bool(row["enabled"]),
            label_ids=json.loads(row["label_ids"]),
            label_names=json.loads(row["label_names"]),
            senders=json.loads(row["senders"]),
            verified_only=bool(row["verified_only"]),
            agent_id=row["agent_id"],
            agent_name=row["agent_name"],
            conversation=row["conversation"],
            prompt=row["prompt"],
            max_per_hour=row["max_per_hour"],
            anyone=bool(row["anyone"]),
            created=row["created"],
            updated=row["updated"],
            set_aside=row["set_aside"],
        )

    def rules(self, enabled_only: bool = False) -> list[Rule]:
        sql = "SELECT * FROM rules" + (" WHERE enabled = 1" if enabled_only else "") + " ORDER BY created, rowid"
        return [self._rule(r) for r in self._db.execute(sql)]

    def rule(self, rule_id: str) -> Rule | None:
        if not RULE_ID.fullmatch(rule_id):
            return None
        row = self._db.execute("SELECT * FROM rules WHERE id = ?", (rule_id,)).fetchone()
        return self._rule(row) if row else None

    def save_rule(self, rule: Rule) -> str:
        """Inserts (no id) or updates (id) a validated rule; returns its id."""
        now = self.now()
        values = (
            rule.name,
            int(rule.enabled),
            json.dumps(rule.label_ids),
            json.dumps(rule.label_names),
            json.dumps(rule.senders),
            int(rule.verified_only),
            rule.agent_id,
            rule.agent_name,
            rule.conversation,
            rule.prompt,
            rule.max_per_hour,
            int(rule.anyone),
        )
        with self._db:
            if rule.id:
                self._db.execute(
                    "UPDATE rules SET name=?, enabled=?, label_ids=?, label_names=?, senders=?, verified_only=?, "
                    "agent_id=?, agent_name=?, conversation=?, prompt=?, max_per_hour=?, anyone=?, updated=? "
                    "WHERE id=?",
                    (*values, now, rule.id),
                )
                if not rule.enabled:
                    self._db.execute("DELETE FROM pending WHERE rule_id = ?", (rule.id,))
                return rule.id
            rule_id = uuid.uuid4().hex[:16]
            self._db.execute(
                "INSERT INTO rules (name, enabled, label_ids, label_names, senders, verified_only, agent_id, "
                "agent_name, conversation, prompt, max_per_hour, anyone, created, updated, id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (*values, now, now, rule_id),
            )
            return rule_id

    def set_enabled(self, rule_id: str, enabled: bool) -> None:
        with self._db:
            self._db.execute("UPDATE rules SET enabled=?, updated=? WHERE id=?", (int(enabled), self.now(), rule_id))
            if not enabled:
                # Turned off: held matches are dropped, not sent when it comes back on.
                self._db.execute("DELETE FROM pending WHERE rule_id = ?", (rule_id,))

    def delete_rule(self, rule_id: str) -> None:
        with self._db:
            for table, col in (
                ("rules", "id"),
                ("pending", "rule_id"),
                ("runs", "rule_id"),
                ("rule_senders", "rule_id"),
            ):
                self._db.execute(f"DELETE FROM {table} WHERE {col} = ?", (rule_id,))

    def count_rules(self) -> int:
        return self._db.execute("SELECT COUNT(*) FROM rules").fetchone()[0]

    # -- state ----------------------------------------------------------------
    def get(self, key: str) -> str | None:
        row = self._db.execute("SELECT value FROM state WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None

    def set(self, **values: str | None) -> None:
        with self._db:
            self._set(values)

    def _set(self, values: dict[str, str | None]) -> None:
        for key, value in values.items():
            if value is None:
                self._db.execute("DELETE FROM state WHERE key = ?", (key,))
            else:
                self._db.execute(
                    "INSERT INTO state (key, value) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (key, value),
                )

    # -- handled messages -----------------------------------------------------
    def unhandled(self, message_ids: Iterable[str]) -> list[str]:
        ids = list(dict.fromkeys(message_ids))
        known: set[str] = set()
        for i in range(0, len(ids), 500):
            chunk = ids[i : i + 500]
            marks = ",".join("?" * len(chunk))
            known.update(
                r[0] for r in self._db.execute(f"SELECT message_id FROM handled WHERE message_id IN ({marks})", chunk)
            )
        return [m for m in ids if m not in known]

    # -- held matches ---------------------------------------------------------
    def pending(self, rule_id: str) -> list[Held]:
        """The rule's held matches that may be sent: not those waiting for the screen."""
        rows = self._db.execute(
            "SELECT message_id, sender, subject FROM pending WHERE rule_id = ? AND awaiting = 0 ORDER BY at, rowid",
            (rule_id,),
        )
        return [Held(r[0], r[1], r[2]) for r in rows]

    def awaiting(self, rule_id: str) -> list[Held]:
        """The rule's matches waiting for the screen."""
        rows = self._db.execute(
            "SELECT message_id, sender, subject FROM pending WHERE rule_id = ? AND awaiting = 1 ORDER BY at, rowid",
            (rule_id,),
        )
        return [Held(r[0], r[1], r[2]) for r in rows]

    def to_check(self) -> dict[str, list[Held]]:
        """rule id -> its matches let through since they matched (by a verdict, or
        released by the person), which meet the new-sender check before they
        may be sent (Poller._poll, record_poll's `checked`)."""
        out: dict[str, list[Held]] = {}
        for r in self._db.execute(
            "SELECT rule_id, message_id, sender, subject FROM pending WHERE awaiting = ? ORDER BY at, rowid",
            (TO_CHECK,),
        ):
            out.setdefault(r[0], []).append(Held(r[1], r[2], r[3]))
        return out

    def pending_counts(self) -> dict[str, int]:
        return {r[0]: r[1] for r in self._db.execute("SELECT rule_id, COUNT(*) FROM pending GROUP BY rule_id")}

    # -- senders seen by "anyone" rules ----------------------------------------
    def seen_senders(self, rule_id: str, senders: Iterable[str]) -> dict[str, bool]:
        """Those of `senders` the rule has seen before, each with whether its
        mail has started a run (or it was seeded at the upgrade): False while
        all its mail was set aside."""
        wanted = list(dict.fromkeys(s for s in senders if s))
        seen: dict[str, bool] = {}
        for i in range(0, len(wanted), 500):
            chunk = wanted[i : i + 500]
            marks = ",".join("?" * len(chunk))
            seen.update(
                (r[0], r[1] is not None)
                for r in self._db.execute(
                    f"SELECT sender, ran_at FROM rule_senders WHERE rule_id = ? AND sender IN ({marks})",
                    (rule_id, *chunk),
                )
            )
        return seen

    def known_senders(self, rule_id: str, senders: Iterable[str]) -> set[str]:
        """Those of `senders` whose mail the rule lets through: seen, and run
        (or seeded) once."""
        return {s for s, ran in self.seen_senders(rule_id, senders).items() if ran}

    def new_senders_ran_since(self, rule_id: str, since: int) -> int:
        """How many senders new to the rule were let through to a run after `since`."""
        return self._db.execute(
            "SELECT COUNT(*) FROM rule_senders WHERE rule_id = ? AND ran_at > ?", (rule_id, since)
        ).fetchone()[0]

    # -- runs -----------------------------------------------------------------
    @staticmethod
    def _run(row: sqlite3.Row) -> Run:
        return Run(
            id=row["id"],
            rule_id=row["rule_id"],
            at=row["at"],
            test=bool(row["test"]),
            messages=json.loads(row["messages"]),
            total=row["total"],
            status=row["status"],
            task_id=row["task_id"],
            error=row["error"],
            done_at=row["done_at"],
        )

    def runs_since(self, rule_id: str, since: int) -> int:
        return self._db.execute(
            "SELECT COUNT(*) FROM runs WHERE rule_id = ? AND test = 0 AND at > ?", (rule_id, since)
        ).fetchone()[0]

    def runs(self, rule_id: str, limit: int = 100) -> list[Run]:
        rows = self._db.execute(
            "SELECT * FROM runs WHERE rule_id = ? ORDER BY at DESC, rowid DESC LIMIT ?", (rule_id, limit)
        )
        return [self._run(r) for r in rows]

    def last_runs(self) -> dict[str, Run]:
        rows = self._db.execute(
            "SELECT * FROM runs r WHERE rowid = (SELECT rowid FROM runs WHERE rule_id = r.rule_id "
            "ORDER BY at DESC, rowid DESC LIMIT 1)"
        )
        return {r["rule_id"]: self._run(r) for r in rows}

    def run(self, run_id: str) -> Run | None:
        row = self._db.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        return self._run(row) if row else None

    def failures_since(self, since: int) -> int:
        return self._db.execute(
            "SELECT COUNT(*) FROM runs WHERE status IN (?, ?) AND at > ?", (FAILED, LOST, since)
        ).fetchone()[0]

    def add_run(self, run: Run) -> None:
        with self._db:
            self._insert_run(run)

    def _insert_run(self, run: Run) -> None:
        self._db.execute(
            "INSERT INTO runs (id, rule_id, at, test, messages, total, status, task_id, error, done_at, request) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                run.id,
                run.rule_id,
                run.at,
                int(run.test),
                json.dumps(run.messages),
                run.total,
                run.status,
                run.task_id,
                run.error,
                run.done_at,
                json.dumps(run.request) if run.request else "",
            ),
        )

    # -- the executor's queue -------------------------------------------------
    def claim(self, limit: int) -> list[dict[str, Any]]:
        """The oldest waiting requests, marked claimed: each is handed out once at
        most, since a duplicate turn is worse than a lost one."""
        now = self.now()
        with self._db:
            rows = self._db.execute(
                "SELECT id, request FROM runs WHERE status = ? AND request != '' ORDER BY at, rowid LIMIT ?",
                (QUEUED, limit),
            ).fetchall()
            self._db.executemany(
                "UPDATE runs SET status = ?, claimed_at = ?, request = '' WHERE id = ? AND status = ?",
                [(CLAIMED, now, r["id"], QUEUED) for r in rows],
            )
        return [json.loads(r["request"]) for r in rows]

    def finish_run(self, run_id: str, ok: bool, task_id: str = "", error: str = "") -> bool:
        """Records a claimed run's outcome; False when there was no such claimed run.

        A run marked lost still takes its result: a claim of many requests can
        outlast LOST_AFTER_SECONDS when letta is slow, and the task did run.
        """
        with self._db:
            cur = self._db.execute(
                "UPDATE runs SET status=?, task_id=?, error=?, done_at=? WHERE id=? AND status IN (?, ?)",
                (OK if ok else FAILED, task_id, error, self.now(), run_id, CLAIMED, LOST),
            )
            return cur.rowcount == 1

    def expire_claims(self, after: int) -> None:
        """Claimed runs with no result for `after` seconds are lost."""
        now = self.now()
        with self._db:
            self._db.execute(
                "UPDATE runs SET status=?, error=?, done_at=? WHERE status=? AND claimed_at < ?",
                (LOST, "Lettuce took the request but never reported back.", now, CLAIMED, now - after),
            )

    # -- what the executor reports ---------------------------------------------
    def set_agents(self, agents: Sequence[Agent]) -> None:
        with self._db:
            self._db.execute("DELETE FROM agents")
            self._db.executemany(
                "INSERT OR IGNORE INTO agents (id, name, pos) VALUES (?, ?, ?)",
                [(a.id, a.name, i) for i, a in enumerate(agents)],
            )
            self._set_agent_asks(self._agent_asks().listed(self.now()))

    def ask_for_agents(self) -> None:
        """The trigger form was shown: the executor should send a fresh list."""
        with self._db:
            self._set_agent_asks(self._agent_asks().ask())

    def agents_wanted(self) -> bool:
        """Read by the executor before it lists the agents."""
        with self._db:
            asks = self._agent_asks().read()
            self._set_agent_asks(asks)
        return asks.wanted(self.now())

    def _agent_asks(self) -> AgentAsks:
        at = self.get("agents_at")
        counts = (int(self.get(key) or 0) for key in ("agents_asks", "agents_seen", "agents_answered"))
        return AgentAsks(*counts, listed_at=None if at is None else int(at))

    def _set_agent_asks(self, asks: AgentAsks) -> None:
        self._set(
            {
                "agents_asks": str(asks.asks),
                "agents_seen": str(asks.seen),
                "agents_answered": str(asks.answered),
                "agents_at": None if asks.listed_at is None else str(int(asks.listed_at)),
            }
        )

    def agents(self) -> list[Agent] | None:
        """Sorted by name; None until the executor has sent a list."""
        if self.get("agents_at") is None:
            return None
        rows = self._db.execute("SELECT id, name FROM agents ORDER BY lower(name), id")
        return [Agent(r[0], r[1]) for r in rows]

    def set_heartbeat(self, letta_ok: bool, error: str) -> None:
        with self._db:
            self._set(
                {"heartbeat_at": str(self.now()), "heartbeat_ok": "1" if letta_ok else "0", "heartbeat_error": error}
            )

    def heartbeat(self) -> Heartbeat | None:
        at = self.get("heartbeat_at")
        if at is None:
            return None
        return Heartbeat(int(at), self.get("heartbeat_ok") == "1", self.get("heartbeat_error") or "")

    # -- one poll, committed together -----------------------------------------
    def record_poll(
        self,
        *,
        handled: Sequence[str],
        history_id: str,
        held: dict[str, Sequence[Held]],
        sent: Sequence[Run],
        skipped: int = 0,
        skipped_since: int | None = None,
        seen: Sequence[tuple[str, str, bool]] = (),
        set_aside: dict[str, int] | None = None,
        awaiting: dict[str, Sequence[Held]] | None = None,
        review: Sequence[tuple[str, Held]] = (),
        quarantined: Sequence[tuple[str, str]] = (),
        checked: dict[tuple[str, str], bool] | None = None,
        gap: tuple[int, int, str] | None = None,
    ) -> int:
        """Marks messages handled, moves the history position, takes the sent
        matches out of the queue, holds matches over the limit, queues the runs
        for the executor, records messages left unchecked, the senders new to
        "anyone" rules (`seen`: rule id, sender, whether it ran) and the mail set
        aside per rule, and a `gap` (start, end, kind), in one transaction: after
        a crash, either all of it happened or none of it. `skipped_since`: the
        messages left unchecked arrived from then on (a catch-up), not just now.

        With screening: `awaiting` (rule id -> matches waiting for the screen)
        are held as pending rows that are not sent yet, `review` (rule id, match)
        are held for the person, and `quarantined` (message id, rule id) are
        noted on the quarantine entry for a release. `checked` ((rule id,
        message id) -> let through) settles the to_check() rows: one let through
        becomes sendable unless it was just sent, one set aside goes. Returns
        how many messages were newly held for the person."""
        now = self.now()
        new_review = 0
        with self._db:
            # A sender set aside before keeps its first_seen, and gets its
            # ran_at the first time its mail is let through.
            self._db.executemany(
                "INSERT INTO rule_senders (rule_id, sender, first_seen, ran_at) VALUES (?, ?, ?, ?)"
                " ON CONFLICT (rule_id, sender) DO UPDATE SET ran_at = excluded.ran_at"
                " WHERE rule_senders.ran_at IS NULL",
                [(rule_id, sender, now, now if ran else None) for rule_id, sender, ran in seen if sender],
            )
            for rule_id, n in (set_aside or {}).items():
                self._db.execute("UPDATE rules SET set_aside = set_aside + ? WHERE id = ?", (n, rule_id))
            self._db.executemany(
                "INSERT OR IGNORE INTO handled (message_id, at) VALUES (?, ?)", [(m, now) for m in handled]
            )
            # Before holding: the cap below must not count what was just sent.
            for run in sent:
                self._db.executemany(
                    "DELETE FROM pending WHERE rule_id = ? AND message_id = ?",
                    [(run.rule_id, m["id"]) for m in run.messages],
                )
            dropped = 0
            for rule_id, items in held.items():
                self._db.executemany(
                    "INSERT OR IGNORE INTO pending (rule_id, message_id, sender, subject, at) VALUES (?, ?, ?, ?, ?)",
                    [(rule_id, h.id, h.sender, h.subject, now) for h in items],
                )
                # Oldest kept: a flood past the cap is dropped, not queued forever.
                dropped += self._db.execute(
                    "DELETE FROM pending WHERE rule_id = ? AND rowid NOT IN "
                    "(SELECT rowid FROM pending WHERE rule_id = ? ORDER BY at, rowid LIMIT ?)",
                    (rule_id, rule_id, MAX_PENDING_PER_RULE),
                ).rowcount
            for run in sent:
                self._insert_run(run)
            for (rule_id, message_id), through in (checked or {}).items():
                if through:
                    self._db.execute(
                        "UPDATE pending SET awaiting = ? WHERE rule_id = ? AND message_id = ? AND awaiting = ?",
                        (SENDABLE, rule_id, message_id, TO_CHECK),
                    )
                else:
                    self._db.execute(
                        "DELETE FROM pending WHERE rule_id = ? AND message_id = ? AND awaiting = ?",
                        (rule_id, message_id, TO_CHECK),
                    )
            for rule_id, items in (awaiting or {}).items():
                self._db.executemany(
                    "INSERT OR IGNORE INTO pending (rule_id, message_id, sender, subject, at, awaiting) "
                    "VALUES (?, ?, ?, ?, ?, 1)",
                    [(rule_id, h.id, h.sender, h.subject, now) for h in items],
                )
            for rule_id, item in review:
                new_review += self._add_review(item.id, rule_id, item.sender, item.subject, now)
            for message_id, rule_id in quarantined:
                self._add_quarantine_rule(message_id, rule_id)
            if gap is not None:
                # With how many of the newer messages were left unchecked too.
                self._db.execute("INSERT INTO gaps (start, end, kind, skipped) VALUES (?, ?, ?, ?)", (*gap, skipped))
            if skipped:
                self._db.execute(
                    "INSERT INTO gaps (start, end, kind, skipped) VALUES (?, ?, ?, ?)",
                    (now if skipped_since is None else skipped_since, now, GAP_SKIPPED, skipped),
                )
            if dropped:
                self._db.execute(
                    "INSERT INTO gaps (start, end, kind, skipped) VALUES (?, ?, ?, ?)", (now, now, GAP_DROPPED, dropped)
                )
            self._set({"history_id": history_id, "last_ok": str(now), **PAUSE_CLEARED})
            self._prune(now)
        return new_review

    def _prune(self, now: int) -> None:
        self._db.execute("DELETE FROM handled WHERE at < ?", (now - HANDLED_KEEP_SECONDS,))
        old = now - SCREEN_KEEP_SECONDS
        for table in ("verdicts", "held_review", "quarantine"):
            self._db.execute(f"DELETE FROM {table} WHERE at < ?", (old,))
        self._db.execute(
            "DELETE FROM dismissed_gaps WHERE gap_id IN (SELECT id FROM gaps WHERE end < ?)",
            (now - HANDLED_KEEP_SECONDS,),
        )
        self._db.execute("DELETE FROM gaps WHERE end < ?", (now - HANDLED_KEEP_SECONDS,))
        self._db.execute(
            "DELETE FROM runs WHERE rowid IN (SELECT rowid FROM (SELECT rowid, ROW_NUMBER() OVER "
            "(PARTITION BY rule_id ORDER BY at DESC, rowid DESC) AS n FROM runs) WHERE n > ?)",
            (RUNS_KEEP_PER_RULE,),
        )

    # -- gaps -----------------------------------------------------------------
    def restart_at(self, history_id: str, kind: str) -> None:
        """Starts again from `history_id` (now), recording mail since the last
        good poll as not checked."""
        now = self.now()
        last_ok = int(self.get("last_ok") or now)
        with self._db:
            self._db.execute("INSERT INTO gaps (start, end, kind) VALUES (?, ?, ?)", (last_ok, now, kind))
            # checked_from: a later catch-up never reaches back into this gap.
            self._set({"history_id": history_id, "last_ok": str(now), "checked_from": str(now), **PAUSE_CLEARED})

    def gaps_since(self, since: int) -> list[dict[str, Any]]:
        """Gaps that ended after `since` and were not dismissed, newest first."""
        rows = self._db.execute(
            "SELECT id, start, end, kind, skipped FROM gaps WHERE end > ? "
            "AND id NOT IN (SELECT gap_id FROM dismissed_gaps) ORDER BY end DESC, id DESC",
            (since,),
        )
        return [{"id": r[0], "start": r[1], "end": r[2], "kind": r[3], "skipped": r[4]} for r in rows]

    def dismiss_gap(self, gap_id: int) -> bool:
        """Hides a gap from the page; False if there is no such gap."""
        with self._db:
            if self._db.execute("SELECT 1 FROM gaps WHERE id = ?", (gap_id,)).fetchone() is None:
                return False
            self._db.execute("INSERT OR IGNORE INTO dismissed_gaps (gap_id, at) VALUES (?, ?)", (gap_id, self.now()))
        return True

    # -- screening --------------------------------------------------------------
    def screen_on(self) -> bool:
        """The person's switch; off until they turn it on."""
        return self.get("screen_on") == "1"

    def set_screen_on(self, on: bool) -> None:
        self.set(screen_on="1" if on else None)

    def spam_move(self) -> bool:
        """The Spam-move switch; on until the person turns it off."""
        return self.get("spam_move") != "0"

    def set_spam_move(self, on: bool) -> None:
        self.set(spam_move=None if on else "0")

    def queued(self) -> list[tuple[str, int]]:
        """The screening queue, oldest first: (message id, queued at)."""
        return [
            (r[0], r[1])
            for r in self._db.execute("SELECT message_id, queued_at FROM screen_queue ORDER BY queued_at, rowid")
        ]

    def queue_for_screening(self, message_ids: Sequence[str]) -> None:
        with self._db:
            self._db.executemany(
                "INSERT OR IGNORE INTO screen_queue (message_id, queued_at) VALUES (?, ?)",
                [(m, self.now()) for m in message_ids],
            )

    def _in(self, sql: str, ids: Iterable[str], *args: Any) -> list[sqlite3.Row]:
        """Rows of `sql`, whose last placeholder is a list of `ids`, 500 at a time."""
        ids = list(dict.fromkeys(ids))
        rows: list[sqlite3.Row] = []
        for i in range(0, len(ids), 500):
            chunk = ids[i : i + 500]
            rows += self._db.execute(sql.replace("(?*)", "(" + ",".join("?" * len(chunk)) + ")"), (*args, *chunk))
        return rows

    def in_queue(self, message_ids: Iterable[str]) -> set[str]:
        return {r[0] for r in self._in("SELECT message_id FROM screen_queue WHERE message_id IN (?*)", message_ids)}

    @staticmethod
    def _verdict(row: sqlite3.Row) -> Verdict | None:
        if row["level"] is None:
            return None
        try:
            return parse_verdict(
                {
                    "level": row["level"],
                    "codes": json.loads(row["codes"]),
                    "complete": bool(row["complete"]),
                    "model": "",
                }
            )
        except ScreenError, ValueError:
            return None

    def outcomes(self, message_ids: Iterable[str]) -> dict[str, Outcome]:
        """Those of `message_ids` that left the screening queue, with their outcome."""
        rows = self._in("SELECT * FROM verdicts WHERE message_id IN (?*)", message_ids)
        return {r["message_id"]: Outcome(self._verdict(r), r["outcome"], r["why"]) for r in rows}

    def verdicts(self, message_ids: Iterable[str]) -> dict[str, Verdict | None]:
        return {mid: o.verdict for mid, o in self.outcomes(message_ids).items()}

    def screen_calls_today(self, day: int) -> int:
        """Screen calls made on UTC day `day` (Unix time // 86400)."""
        return int(self.get("screen_calls") or 0) if self.get("screen_day") == str(day) else 0

    def record_screening(
        self,
        *,
        done: dict[str, Outcome] | None = None,
        quarantined: Sequence[Held] = (),
        gone: Sequence[str] = (),
        calls: int = 0,
        day: int = 0,
    ) -> int:
        """One screening stage, in one transaction: takes the
        `done` messages out of the queue with their outcome, adds quarantine
        entries, counts `calls` against day `day`, and settles the matches that
        waited for these messages (run: sendable; hold: held for the person;
        quarantine: noted on the entry). Matches waiting for a message in
        `gone` are dropped. Returns how many messages were newly held for the
        person."""
        now = self.now()
        done = done or {}
        new_review = 0
        with self._db:
            self._db.executemany("DELETE FROM screen_queue WHERE message_id = ?", [(m,) for m in done])
            self._db.executemany(
                "INSERT OR REPLACE INTO verdicts (message_id, level, codes, complete, outcome, why, at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        mid,
                        None if o.verdict is None else str(o.verdict.level),
                        json.dumps([] if o.verdict is None else [f.to_json() for f in o.verdict.findings]),
                        int(o.verdict is not None and o.verdict.complete),
                        o.outcome,
                        o.why,
                        now,
                    )
                    for mid, o in done.items()
                ],
            )
            self._db.executemany(
                "INSERT OR IGNORE INTO quarantine (message_id, rule_ids, sender, subject, at) "
                "VALUES (?, '[]', ?, ?, ?)",
                [(h.id, h.sender, h.subject, now) for h in quarantined],
            )
            if calls:
                count = self.screen_calls_today(day) + calls
                self._set({"screen_day": str(day), "screen_calls": str(count)})
            self._db.executemany("DELETE FROM pending WHERE message_id = ? AND awaiting = 1", [(m,) for m in gone])
            rows = self._db.execute(
                "SELECT p.rule_id, p.message_id, p.sender, p.subject, v.outcome FROM pending p "
                "JOIN verdicts v ON v.message_id = p.message_id WHERE p.awaiting = 1"
            ).fetchall()
            for r in rows:
                if r["outcome"] == RUN:
                    # Runs now: past the new-sender check first, like any match that runs.
                    self._db.execute(
                        "UPDATE pending SET awaiting = ? WHERE rule_id = ? AND message_id = ?",
                        (TO_CHECK, r["rule_id"], r["message_id"]),
                    )
                    continue
                self._db.execute(
                    "DELETE FROM pending WHERE rule_id = ? AND message_id = ?", (r["rule_id"], r["message_id"])
                )
                if r["outcome"] == HOLD:
                    new_review += self._add_review(r["message_id"], r["rule_id"], r["sender"], r["subject"], now)
                else:
                    self._add_quarantine_rule(r["message_id"], r["rule_id"])
        return new_review

    def _add_review(self, message_id: str, rule_id: str, sender: str, subject: str, now: int) -> int:
        """Holds a message's run for the person; 1 when the message is newly held."""
        row = self._db.execute("SELECT rule_ids FROM held_review WHERE message_id = ?", (message_id,)).fetchone()
        if row is None:
            self._db.execute(
                "INSERT INTO held_review (message_id, rule_ids, sender, subject, at) VALUES (?, ?, ?, ?, ?)",
                (message_id, json.dumps([rule_id]), sender, subject, now),
            )
            return 1
        rule_ids = json.loads(row[0])
        if rule_id not in rule_ids:
            self._db.execute(
                "UPDATE held_review SET rule_ids = ? WHERE message_id = ?",
                (json.dumps([*rule_ids, rule_id]), message_id),
            )
        return 0

    def _add_quarantine_rule(self, message_id: str, rule_id: str) -> None:
        row = self._db.execute("SELECT rule_ids FROM quarantine WHERE message_id = ?", (message_id,)).fetchone()
        if row is not None and rule_id not in (rule_ids := json.loads(row[0])):
            self._db.execute(
                "UPDATE quarantine SET rule_ids = ? WHERE message_id = ?",
                (json.dumps([*rule_ids, rule_id]), message_id),
            )

    def drain_queue(self, why: str) -> None:
        """Every queued message leaves the queue unscreened (`why`), and the
        matches waiting for them become sendable: screening was switched off."""
        ids = [m for m, _ in self.queued()]
        if ids:
            self.record_screening(done={m: Outcome(None, RUN, why) for m in ids})

    def unscreened_since(self, since: int) -> int:
        """Messages left unscreened since `since` because the screen failed, they
        waited too long or a limit was reached, or whose verdict came from the
        fixed checks alone and found nothing (shown as unscreened to agents too)."""
        marks = ",".join("?" * len(UNSCREENED_COUNTED))
        return self._db.execute(
            f"SELECT COUNT(*) FROM verdicts WHERE at > ? AND ((level IS NULL AND why IN ({marks})) "
            "OR (level = 'clean' AND complete = 0))",
            (since, *UNSCREENED_COUNTED),
        ).fetchone()[0]

    def _flagged(self, table: str, where: str = "") -> list[Flagged]:
        rows = self._db.execute(
            f"SELECT t.message_id, t.rule_ids, t.sender, t.subject, t.at, v.level, v.codes, v.complete, "
            f"v.outcome, v.why FROM {table} t LEFT JOIN verdicts v ON v.message_id = t.message_id "
            f"{where} ORDER BY t.at DESC, t.rowid DESC"
        ).fetchall()
        return [
            Flagged(
                r["message_id"],
                json.loads(r["rule_ids"]),
                r["sender"],
                r["subject"],
                r["at"],
                None if r["outcome"] is None else self._verdict(r),
            )
            for r in rows
        ]

    def held_for_review(self) -> list[Flagged]:
        """Held mail, newest first."""
        return self._flagged("held_review")

    def quarantined(self) -> list[Flagged]:
        """Mail in Spam not yet released, newest first."""
        return self._flagged("quarantine", "WHERE t.released_at IS NULL")

    def _queue_runs(self, message_id: str, rule_ids: Sequence[str], sender: str, subject: str) -> None:
        """Puts a released message's matches back as pending rows of the rules
        that still exist and are on; the next poll checks them against each
        "anyone" rule's new senders, like any match that runs, and sends them
        within each rule's hourly limit. Without a readable sender they skip
        that check, which would always set them aside: the person saw this
        email and let it through."""
        now = self.now()
        state = TO_CHECK if sender else SENDABLE
        for rule_id in rule_ids:
            rule = self.rule(rule_id)
            if rule is not None and rule.enabled:
                self._db.execute(
                    "INSERT OR IGNORE INTO pending (rule_id, message_id, sender, subject, at, awaiting) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (rule_id, message_id, sender, subject, now, state),
                )

    def release_held(self, message_id: str) -> bool:
        """The person let held mail through; False if it isn't held."""
        with self._db:
            row = self._db.execute("SELECT * FROM held_review WHERE message_id = ?", (message_id,)).fetchone()
            if row is None:
                return False
            self._queue_runs(message_id, json.loads(row["rule_ids"]), row["sender"], row["subject"])
            self._db.execute("DELETE FROM held_review WHERE message_id = ?", (message_id,))
        return True

    def dismiss_held(self, message_id: str) -> bool:
        """The person dropped held mail's runs; False if it isn't held."""
        with self._db:
            return self._db.execute("DELETE FROM held_review WHERE message_id = ?", (message_id,)).rowcount == 1

    def quarantine_entry(self, message_id: str) -> Flagged | None:
        return next((f for f in self.quarantined() if f.id == message_id), None)

    def released(self, message_id: str) -> bool:
        """Gmail took the mail out of Spam: its runs are queued, the entry is no
        longer listed. False if there was no such entry."""
        with self._db:
            row = self._db.execute(
                "SELECT * FROM quarantine WHERE message_id = ? AND released_at IS NULL", (message_id,)
            ).fetchone()
            if row is None:
                return False
            self._queue_runs(message_id, json.loads(row["rule_ids"]), row["sender"], row["subject"])
            self._db.execute("UPDATE quarantine SET released_at = ? WHERE message_id = ?", (self.now(), message_id))
        return True

    def forget_quarantined(self, message_id: str) -> None:
        """Gmail no longer has the mail: the entry goes."""
        with self._db:
            self._db.execute("DELETE FROM quarantine WHERE message_id = ?", (message_id,))

    def quarantine_unhandled(self) -> list[str]:
        """Listed entries of a poll that stopped once screening had committed,
        before their rules were noted."""
        rows = self._db.execute(
            "SELECT message_id FROM quarantine WHERE released_at IS NULL "
            "AND message_id NOT IN (SELECT message_id FROM handled) ORDER BY at, rowid"
        )
        return [r[0] for r in rows]

    def quarantine_to_check(self, limit: int) -> list[str]:
        """Listed entries least recently checked against Gmail."""
        rows = self._db.execute(
            "SELECT message_id FROM quarantine WHERE released_at IS NULL ORDER BY checked_at, at LIMIT ?", (limit,)
        )
        return [r[0] for r in rows]

    def quarantine_checked(self, message_ids: Sequence[str]) -> None:
        with self._db:
            now = self.now()
            self._db.executemany(
                "UPDATE quarantine SET checked_at = ? WHERE message_id = ?", [(now, m) for m in message_ids]
            )

    def trusted(self) -> list[str]:
        return [r[0] for r in self._db.execute("SELECT address FROM trusted_senders ORDER BY address")]

    def add_trusted(self, addresses: Sequence[str]) -> bool:
        """Adds checked addresses; False (nothing added) when the list would hold
        more than MAX_TRUSTED_SENDERS."""
        with self._db:
            have = set(self.trusted())
            new = [a for a in dict.fromkeys(addresses) if a not in have]
            if len(have) + len(new) > MAX_TRUSTED_SENDERS:
                return False
            now = self.now()
            self._db.executemany(
                "INSERT INTO trusted_senders (address, added_at) VALUES (?, ?)", [(a, now) for a in new]
            )
        return True

    def remove_trusted(self, address: str) -> bool:
        with self._db:
            return self._db.execute("DELETE FROM trusted_senders WHERE address = ?", (address,)).rowcount == 1
