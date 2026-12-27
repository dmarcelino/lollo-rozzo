"""What screening keeps (openspec screen-outlook-mail, D7), in /data/screening.db:
the person's switch and trusted senders, verdicts, withheld items, releases and which
deliveries went unscreened.

Never an email's text. A withheld item keeps its sender, date and one-line subject,
since the person could not choose what to release without them. Keys are SHA-256
hashes of the content (gate.py). All but the switch and the trusted list belongs to
one connected account, and is deleted when another one is connected.

An unreadable file stops the service: starting without it would turn the person's
switch off without a word.
"""

from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass

from lollo_common.mailscreen import ADDRESS, MAX_SUBJECT, ScreenError, Verdict, parse_verdict
from lollo_common.text import one_line

DAY = 86400
KEEP_SECONDS = 30 * DAY
MAX_VERDICTS = 5000
MAX_WITHHELD = 500
MAX_RELEASES = 5000
MAX_UNSCREENED = 5000
MAX_TRUSTED = 200

_SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS trusted (address TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS verdicts (key TEXT PRIMARY KEY, verdict TEXT NOT NULL, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS withheld (
  key TEXT PRIMARY KEY, kind TEXT NOT NULL, mailbox TEXT NOT NULL, sender TEXT NOT NULL,
  date TEXT NOT NULL, subject TEXT NOT NULL, verdict TEXT NOT NULL, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS releases (key TEXT PRIMARY KEY, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS unscreened (key TEXT PRIMARY KEY, at REAL NOT NULL);
"""


class TrustedError(ValueError):
    """An entry the trusted list refuses; the message says why, for the page."""


@dataclass(frozen=True)
class Withheld:
    """One item the page lists. kind is "message", "event" or "page" (a part of a
    SharePoint page); mailbox is a shared mailbox's address, or "" for the person's own,
    or a page's path; date is Outlook's or SharePoint's."""

    key: str
    kind: str
    mailbox: str
    sender: str
    date: str
    subject: str
    verdict: Verdict


class ScreenStore:
    def __init__(self, path: str, now: Callable[[], float] = time.time):
        self._now = now
        self._db = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        # A deleted subject is overwritten, not left in a free page.
        self._db.execute("PRAGMA secure_delete = ON")
        self._db.executescript(_SCHEMA)

    def close(self) -> None:
        self._db.close()

    # -- settings ---------------------------------------------------------

    def _setting(self, name: str) -> str:
        row = self._db.execute("SELECT value FROM settings WHERE name = ?", (name,)).fetchone()
        return row[0] if row else ""

    def _set(self, name: str, value: str) -> None:
        self._db.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (name, value))

    @property
    def enabled(self) -> bool:
        return self._setting("enabled") == "1"

    def set_enabled(self, on: bool) -> None:
        self._set("enabled", "1" if on else "0")

    def use_account(self, account: str) -> bool:
        """Ties what is kept to this account; True when it was another's and is gone."""
        before = self._setting("account")
        if before == account:
            return False
        self._db.execute("BEGIN")
        for table in ("verdicts", "withheld", "releases", "unscreened"):
            self._db.execute(f"DELETE FROM {table}")
        self._set("account", account)
        self._db.execute("COMMIT")
        return bool(before)

    # -- trusted senders --------------------------------------------------

    def trusted(self) -> list[str]:
        return [row[0] for row in self._db.execute("SELECT address FROM trusted ORDER BY address")]

    def set_trusted(self, text: str) -> list[str]:
        """Replaces the list with the addresses in `text`, separated by commas, spaces
        or lines. All or nothing: TrustedError names what is wrong."""
        entries = sorted({e.lower() for e in text.replace(",", " ").replace(";", " ").split()})
        for entry in entries:
            if not ADDRESS.fullmatch(entry) or "*" in entry:
                raise TrustedError(
                    f"{one_line(entry, 80)} is not a full address. Trusted senders are exact addresses, "
                    "such as hal@example.com, never a whole domain."
                )
        if len(entries) > MAX_TRUSTED:
            raise TrustedError(f"The list holds at most {MAX_TRUSTED} addresses.")
        self._db.execute("BEGIN")
        self._db.execute("DELETE FROM trusted")
        self._db.executemany("INSERT INTO trusted VALUES (?)", [(e,) for e in entries])
        self._db.execute("COMMIT")
        return entries

    # -- verdicts ---------------------------------------------------------

    def verdict(self, key: str) -> Verdict | None:
        row = self._db.execute(
            "SELECT verdict FROM verdicts WHERE key = ? AND at > ?", (key, self._now() - KEEP_SECONDS)
        ).fetchone()
        return _verdict(row[0]) if row else None

    def save_verdict(self, key: str, verdict: Verdict) -> None:
        """A complete verdict only: one the judge had no part in is asked for again."""
        if not verdict.complete:
            raise ValueError("only a complete verdict is stored")
        self._put("verdicts", MAX_VERDICTS, (key, json.dumps(verdict.to_json()), self._now()))

    # -- withheld items and releases --------------------------------------

    def withhold(self, item: Withheld) -> None:
        """Lists the item on the page, or says that an agent met it again."""
        row = (
            item.key,
            item.kind,
            item.mailbox,
            item.sender,
            one_line(item.date, 40),
            one_line(item.subject, MAX_SUBJECT),
            json.dumps(item.verdict.to_json()),
            self._now(),
        )
        self._put("withheld", MAX_WITHHELD, row)

    def withheld(self) -> list[Withheld]:
        """The items waiting for the person, the newest mail first."""
        rows = self._db.execute(
            "SELECT key, kind, mailbox, sender, date, subject, verdict FROM withheld WHERE at > ? "
            "ORDER BY date DESC, key",
            (self._now() - KEEP_SECONDS,),
        )
        return [Withheld(*row[:6], verdict) for row in rows if (verdict := _verdict(row[6]))]

    def withheld_verdict(self, key: str) -> Verdict | None:
        """Why the item is on the person's list, or None when it isn't."""
        row = self._db.execute(
            "SELECT verdict FROM withheld WHERE key = ? AND at > ?", (key, self._now() - KEEP_SECONDS)
        ).fetchone()
        return _verdict(row[0]) if row else None

    def not_withheld(self, key: str) -> None:
        self._db.execute("DELETE FROM withheld WHERE key = ?", (key,))

    def release(self, key: str) -> bool:
        """The person releases a listed item; False when it isn't listed (any more)."""
        if not self._db.execute("SELECT 1 FROM withheld WHERE key = ?", (key,)).fetchone():
            return False
        self._put("releases", MAX_RELEASES, (key, self._now()))
        self.not_withheld(key)
        return True

    def released(self, key: str) -> bool:
        return self._db.execute("SELECT 1 FROM releases WHERE key = ?", (key,)).fetchone() is not None

    # -- deliveries without a verdict -------------------------------------

    def count_unscreened(self, key: str) -> None:
        self._put("unscreened", MAX_UNSCREENED, (key, self._now()))

    def unscreened_last_day(self) -> int:
        """How many different items agents got unscreened in the last day."""
        return self._db.execute("SELECT count(*) FROM unscreened WHERE at > ?", (self._now() - DAY,)).fetchone()[0]

    # ---------------------------------------------------------------------

    def _put(self, table: str, limit: int, row: tuple) -> None:
        """Stores a row and drops what is too old or over the table's limit, oldest first."""
        keep = {"verdicts": KEEP_SECONDS, "withheld": KEEP_SECONDS, "unscreened": DAY}.get(table)
        marks = ", ".join("?" * len(row))
        self._db.execute("BEGIN")
        self._db.execute(f"INSERT OR REPLACE INTO {table} VALUES ({marks})", row)
        if keep is not None:
            self._db.execute(f"DELETE FROM {table} WHERE at <= ?", (self._now() - keep,))
        self._db.execute(
            f"DELETE FROM {table} WHERE key IN "
            f"(SELECT key FROM {table} ORDER BY at DESC, rowid DESC LIMIT -1 OFFSET ?)",
            (limit,),
        )
        self._db.execute("COMMIT")


def _verdict(text: str) -> Verdict | None:
    try:
        return parse_verdict(json.loads(text))
    except (ScreenError, ValueError):
        return None
