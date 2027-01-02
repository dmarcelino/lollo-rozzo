"""SQLite in /data (the named volume mini-apps-data, mounted by this service
alone): apps, their versions, grants, records, snapshots, preview copies and
access requests.

Records live in a `space`: `live`, what everyone uses, or `preview`, the
owner's migrated copy while a draft with migration steps waits to be
published (mini-apps/versions). Revisions come from one counter per app, so a
record's revision never repeats, across restores included."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import zlib
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from .steps import Row

LIVE = "live"
PREVIEW = "preview"

SCHEMA = """
CREATE TABLE IF NOT EXISTS apps (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  description TEXT NOT NULL,
  created REAL NOT NULL,
  current INTEGER NOT NULL,
  published INTEGER NOT NULL,
  position INTEGER NOT NULL,
  rev INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS versions (
  app TEXT NOT NULL,
  n INTEGER NOT NULL,
  html TEXT NOT NULL,
  libraries TEXT NOT NULL,
  steps TEXT NOT NULL,
  position INTEGER NOT NULL,
  agent TEXT NOT NULL,
  note TEXT NOT NULL,
  created REAL NOT NULL,
  restored_from INTEGER,
  PRIMARY KEY (app, n)
);
CREATE TABLE IF NOT EXISTS grants (
  app TEXT NOT NULL,
  email TEXT NOT NULL,
  role TEXT NOT NULL CHECK (role IN ('viewer', 'editor')),
  created REAL NOT NULL,
  PRIMARY KEY (app, email)
);
CREATE TABLE IF NOT EXISTS records (
  app TEXT NOT NULL,
  space TEXT NOT NULL,
  scope TEXT NOT NULL,
  person TEXT NOT NULL,
  collection TEXT NOT NULL,
  id TEXT NOT NULL,
  rev INTEGER NOT NULL,
  value TEXT NOT NULL,
  size INTEGER NOT NULL,
  PRIMARY KEY (app, space, scope, person, collection, id)
);
CREATE TABLE IF NOT EXISTS snapshots (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  app TEXT NOT NULL,
  created REAL NOT NULL,
  position INTEGER NOT NULL,
  reason TEXT NOT NULL,
  people INTEGER NOT NULL,
  data BLOB NOT NULL
);
CREATE INDEX IF NOT EXISTS snapshots_app ON snapshots (app, id);
CREATE TABLE IF NOT EXISTS previews (
  app TEXT PRIMARY KEY,
  version INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS requests (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  app TEXT NOT NULL,
  email TEXT NOT NULL,
  state TEXT NOT NULL CHECK (state IN ('pending', 'declined')),
  created REAL NOT NULL,
  decided REAL,
  UNIQUE (app, email)
);
CREATE TABLE IF NOT EXISTS request_notices (
  app TEXT PRIMARY KEY,
  sent REAL NOT NULL
);
"""


@dataclass(frozen=True)
class App:
    id: str
    name: str
    description: str
    created: float
    current: int
    published: int
    position: int


@dataclass(frozen=True)
class Version:
    app: str
    n: int
    libraries: list[str]
    steps: list[dict[str, Any]]
    position: int
    agent: str
    note: str
    created: float
    restored_from: int | None
    html: str = ""


@dataclass(frozen=True)
class Record:
    """`by` is the author's email, set on `each` records only, from the row's
    person: never from the app."""

    id: str
    rev: int
    value: Any
    by: str | None = None


@dataclass(frozen=True)
class Request:
    """An access request: `pending` until the owner decides; a declined one is
    kept for a while so the person can't ask again at once."""

    id: int
    app: str
    email: str
    state: str
    created: float
    decided: float | None


@dataclass(frozen=True)
class Snapshot:
    id: int
    app: str
    created: float
    position: int
    reason: str
    people: int


class Store:
    def __init__(self, path: str, clock: Callable[[], float] = time.time):
        self.now = clock
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL" if path != ":memory:" else "PRAGMA journal_mode=MEMORY")
        self._db.execute("PRAGMA foreign_keys=ON")
        self._db.executescript(SCHEMA)
        self._lock = threading.RLock()
        self._depth = 0

    @contextmanager
    def tx(self) -> Iterator[None]:
        """One transaction, all or nothing; nested calls join the outer one."""
        with self._lock:
            outer = self._depth == 0
            if outer:
                self._db.execute("BEGIN IMMEDIATE")
            self._depth += 1
            try:
                yield
            except BaseException:
                self._depth -= 1
                if outer:
                    self._db.execute("ROLLBACK")
                raise
            self._depth -= 1
            if outer:
                self._db.execute("COMMIT")

    def _q(self, sql: str, args: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    def _x(self, sql: str, args: tuple[Any, ...] = ()) -> int:
        with self._lock:
            return self._db.execute(sql, args).rowcount

    # -- apps --------------------------------------------------------------------
    def add_app(self, app_id: str, name: str, description: str) -> None:
        self._x(
            "INSERT INTO apps (id, name, description, created, current, published, position) VALUES (?, ?, ?, ?, 0, 0, 0)",
            (app_id, name, description, self.now()),
        )

    def app(self, app_id: str) -> App | None:
        rows = self._q("SELECT * FROM apps WHERE id = ?", (app_id,))
        return _app(rows[0]) if rows else None

    def apps(self) -> list[App]:
        return [_app(r) for r in self._q("SELECT * FROM apps ORDER BY created DESC, id")]

    def count_apps(self) -> int:
        return self._q("SELECT count(*) AS n FROM apps")[0]["n"]

    def set_app(self, app_id: str, **fields: Any) -> None:
        allowed = {"name", "description", "current", "published", "position"}
        assert set(fields) <= allowed
        sets = ", ".join(f"{k} = ?" for k in fields)
        self._x(f"UPDATE apps SET {sets} WHERE id = ?", (*fields.values(), app_id))

    def delete_app(self, app_id: str) -> None:
        with self.tx():
            for table, key in (
                ("requests", "app"),
                ("request_notices", "app"),
                ("records", "app"),
                ("snapshots", "app"),
                ("previews", "app"),
                ("grants", "app"),
                ("versions", "app"),
                ("apps", "id"),
            ):
                self._x(f"DELETE FROM {table} WHERE {key} = ?", (app_id,))

    def next_rev(self, app_id: str) -> int:
        with self.tx():
            self._x("UPDATE apps SET rev = rev + 1 WHERE id = ?", (app_id,))
            return self._q("SELECT rev FROM apps WHERE id = ?", (app_id,))[0]["rev"]

    # -- versions ------------------------------------------------------------------
    def add_version(
        self,
        app_id: str,
        html: str,
        libraries: list[str],
        steps: list[dict[str, Any]],
        position: int,
        agent: str,
        note: str,
        restored_from: int | None = None,
    ) -> int:
        with self.tx():
            n = self._q("SELECT coalesce(max(n), 0) + 1 AS n FROM versions WHERE app = ?", (app_id,))[0]["n"]
            self._x(
                "INSERT INTO versions (app, n, html, libraries, steps, position, agent, note, created, restored_from) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    app_id,
                    n,
                    html,
                    json.dumps(libraries),
                    json.dumps(steps),
                    position,
                    agent,
                    note,
                    self.now(),
                    restored_from,
                ),
            )
            return n

    def version(self, app_id: str, n: int, html: bool = False) -> Version | None:
        rows = self._q("SELECT * FROM versions WHERE app = ? AND n = ?", (app_id, n))
        return _version(rows[0], html) if rows else None

    def versions(self, app_id: str) -> list[Version]:
        return [_version(r, False) for r in self._q("SELECT * FROM versions WHERE app = ? ORDER BY n DESC", (app_id,))]

    def next_position(self, app_id: str) -> int:
        """A data position no version of the app has had yet. Positions name a
        shape of the data, so one is never reused: after a restore, a new
        migration must not share a number with the one the restore undid."""
        return self._q("SELECT coalesce(max(position), 0) + 1 AS n FROM versions WHERE app = ?", (app_id,))[0]["n"]

    def versions_between(self, app_id: str, after: int, upto: int) -> list[Version]:
        """Versions after `after` up to and including `upto`, oldest first."""
        rows = self._q("SELECT * FROM versions WHERE app = ? AND n > ? AND n <= ? ORDER BY n", (app_id, after, upto))
        return [_version(r, False) for r in rows]

    # -- grants --------------------------------------------------------------------
    def grants(self, app_id: str) -> list[tuple[str, str]]:
        return [(r["email"], r["role"]) for r in self._q("SELECT * FROM grants WHERE app = ? ORDER BY email", (app_id,))]

    def grant_role(self, app_id: str, email: str) -> str | None:
        rows = self._q("SELECT role FROM grants WHERE app = ? AND email = ?", (app_id, email))
        return rows[0]["role"] if rows else None

    def set_grant(self, app_id: str, email: str, role: str) -> None:
        self._x(
            "INSERT INTO grants (app, email, role, created) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (app, email) DO UPDATE SET role = excluded.role",
            (app_id, email, role, self.now()),
        )

    def remove_grant(self, app_id: str, email: str) -> bool:
        return self._x("DELETE FROM grants WHERE app = ? AND email = ?", (app_id, email)) > 0

    # -- access requests -------------------------------------------------------------
    def prune_requests(self, pending_before: float, declined_before: float) -> None:
        """Forgets pending requests made before `pending_before` and refusals made
        before `declined_before`."""
        self._x(
            "DELETE FROM requests WHERE (state = 'pending' AND created < ?) OR (state = 'declined' AND decided < ?)",
            (pending_before, declined_before),
        )

    def request_for(self, app_id: str, email: str) -> Request | None:
        rows = self._q("SELECT * FROM requests WHERE app = ? AND email = ?", (app_id, email))
        return _request(rows[0]) if rows else None

    def request(self, request_id: int) -> Request | None:
        rows = self._q("SELECT * FROM requests WHERE id = ?", (request_id,))
        return _request(rows[0]) if rows else None

    def add_request(self, app_id: str, email: str) -> None:
        self._x(
            "INSERT INTO requests (app, email, state, created) VALUES (?, ?, 'pending', ?)",
            (app_id, email, self.now()),
        )

    def decline_request(self, request_id: int) -> None:
        self._x("UPDATE requests SET state = 'declined', decided = ? WHERE id = ?", (self.now(), request_id))

    def drop_request(self, app_id: str, email: str) -> None:
        self._x("DELETE FROM requests WHERE app = ? AND email = ?", (app_id, email))

    def pending_requests(self, since: float, app_id: str | None = None) -> list[tuple[Request, App]]:
        """Pending requests made since `since`, oldest first, with their app."""
        sql = (
            "SELECT apps.*, requests.id AS rid, requests.email AS remail, requests.state AS rstate, "
            "requests.created AS rcreated, requests.decided AS rdecided FROM requests "
            "JOIN apps ON apps.id = requests.app WHERE requests.state = 'pending' AND requests.created >= ?"
        )
        args: tuple[Any, ...] = (since,)
        if app_id is not None:
            sql += " AND requests.app = ?"
            args += (app_id,)
        rows = self._q(sql + " ORDER BY requests.created, requests.id", args)
        return [
            (Request(r["rid"], r["id"], r["remail"], r["rstate"], r["rcreated"], r["rdecided"]), _app(r)) for r in rows
        ]

    def pending_counts(self, since: float) -> dict[str, int]:
        rows = self._q(
            "SELECT app, count(*) AS n FROM requests WHERE state = 'pending' AND created >= ? GROUP BY app", (since,)
        )
        return {r["app"]: r["n"] for r in rows}

    def last_notice(self, app_id: str) -> float | None:
        rows = self._q("SELECT sent FROM request_notices WHERE app = ?", (app_id,))
        return rows[0]["sent"] if rows else None

    def set_notice(self, app_id: str) -> None:
        self._x(
            "INSERT INTO request_notices (app, sent) VALUES (?, ?) ON CONFLICT (app) DO UPDATE SET sent = excluded.sent",
            (app_id, self.now()),
        )

    def apps_shared_with(self, email: str) -> list[tuple[App, str]]:
        rows = self._q(
            "SELECT apps.*, grants.role AS role FROM apps JOIN grants ON grants.app = apps.id "
            "WHERE grants.email = ? ORDER BY apps.name, apps.id",
            (email,),
        )
        return [(_app(r), r["role"]) for r in rows]

    # -- records -------------------------------------------------------------------
    def records(self, app_id: str, space: str, scope: str, person: str, collection: str) -> list[Record]:
        rows = self._q(
            "SELECT id, rev, value FROM records WHERE app = ? AND space = ? AND scope = ? AND person = ? "
            "AND collection = ? ORDER BY id",
            (app_id, space, scope, person, collection),
        )
        return [Record(r["id"], r["rev"], json.loads(r["value"])) for r in rows]

    def records_across(self, app_id: str, space: str, scope: str, collection: str, limit: int) -> list[Record]:
        """Every person's records in the collection, each with `by`, its person, by id,
        then person. Past `limit`, each person's first records go in before anyone's
        later ones, so nobody can push the others' off the list by adding many."""
        rows = self._q(
            "SELECT person, id, rev, value FROM (SELECT person, id, rev, value, "
            "row_number() OVER (PARTITION BY person ORDER BY id) AS nth FROM records "
            "WHERE app = ? AND space = ? AND scope = ? AND collection = ? ORDER BY nth, id, person LIMIT ?) "
            "ORDER BY id, person",
            (app_id, space, scope, collection, limit),
        )
        return [Record(r["id"], r["rev"], json.loads(r["value"]), r["person"]) for r in rows]

    def record(self, app_id: str, space: str, scope: str, person: str, collection: str, rid: str) -> Record | None:
        rows = self._q(
            "SELECT id, rev, value FROM records WHERE app = ? AND space = ? AND scope = ? AND person = ? "
            "AND collection = ? AND id = ?",
            (app_id, space, scope, person, collection, rid),
        )
        return Record(rows[0]["id"], rows[0]["rev"], json.loads(rows[0]["value"])) if rows else None

    def write_record(
        self, app_id: str, space: str, scope: str, person: str, collection: str, rid: str, text: str, rev: int
    ) -> None:
        self._x(
            "INSERT INTO records (app, space, scope, person, collection, id, rev, value, size) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (app, space, scope, person, collection, id) "
            "DO UPDATE SET rev = excluded.rev, value = excluded.value, size = excluded.size",
            (app_id, space, scope, person, collection, rid, rev, text, len(text.encode())),
        )

    def delete_record(self, app_id: str, space: str, scope: str, person: str, collection: str, rid: str) -> None:
        self._x(
            "DELETE FROM records WHERE app = ? AND space = ? AND scope = ? AND person = ? AND collection = ? AND id = ?",
            (app_id, space, scope, person, collection, rid),
        )

    def data_size(self, app_id: str, space: str) -> int:
        return self._q("SELECT coalesce(sum(size), 0) AS n FROM records WHERE app = ? AND space = ?", (app_id, space))[
            0
        ]["n"]

    def person_size(self, app_id: str, space: str, scope: str, person: str) -> int:
        """The stored size of one person's records in the scope, in every collection."""
        return self._q(
            "SELECT coalesce(sum(size), 0) AS n FROM records WHERE app = ? AND space = ? AND scope = ? AND person = ?",
            (app_id, space, scope, person),
        )[0]["n"]

    def person_count(self, app_id: str, space: str, scope: str, person: str) -> int:
        """How many records the person has in the scope, in every collection."""
        return self._q(
            "SELECT count(*) AS n FROM records WHERE app = ? AND space = ? AND scope = ? AND person = ?",
            (app_id, space, scope, person),
        )[0]["n"]

    def people_in(self, app_id: str, scope: str) -> list[tuple[str, int]]:
        """Who has live records in the scope, and how many, by email."""
        rows = self._q(
            "SELECT person, count(*) AS n FROM records WHERE app = ? AND space = ? AND scope = ? "
            "GROUP BY person ORDER BY person",
            (app_id, LIVE, scope),
        )
        return [(r["person"], r["n"]) for r in rows]

    def delete_person(self, app_id: str, scope: str, person: str) -> None:
        """Removes the person's records in the scope, from every space."""
        self._x("DELETE FROM records WHERE app = ? AND scope = ? AND person = ?", (app_id, scope, person))

    def record_size(self, app_id: str, space: str, scope: str, person: str, collection: str, rid: str) -> int:
        rows = self._q(
            "SELECT size FROM records WHERE app = ? AND space = ? AND scope = ? AND person = ? AND collection = ? "
            "AND id = ?",
            (app_id, space, scope, person, collection, rid),
        )
        return rows[0]["size"] if rows else 0

    def rows(self, app_id: str, space: str, people: frozenset[str] | None = None) -> list[Row]:
        """Every record of the space; with `people`, `shared` and `each`, which
        everyone with access reads, and only those people's `mine`."""
        rows = self._q(
            "SELECT scope, person, collection, id, value FROM records WHERE app = ? AND space = ? "
            "ORDER BY scope, person, collection, id",
            (app_id, space),
        )
        out = [Row(r["scope"], r["person"], r["collection"], r["id"], json.loads(r["value"])) for r in rows]
        if people is not None:
            out = [r for r in out if r.scope != "mine" or r.person in people]
        return out

    def replace_space(self, app_id: str, space: str, rows: list[Row], keep_revs: dict[tuple[str, ...], int] | None = None) -> None:
        """The space becomes exactly `rows`. A row keeps its revision when it is
        unchanged and `keep_revs` knows it; every other row gets a new one."""
        with self.tx():
            self._x("DELETE FROM records WHERE app = ? AND space = ?", (app_id, space))
            for r in rows:
                key = (r.scope, r.person, r.collection, r.id)
                rev = (keep_revs or {}).get(key) if not r.changed else None
                if rev is None:
                    rev = self.next_rev(app_id)
                self.write_record(
                    app_id, space, r.scope, r.person, r.collection, r.id, json.dumps(r.value, ensure_ascii=False), rev
                )

    def revs(self, app_id: str, space: str) -> dict[tuple[str, ...], int]:
        rows = self._q("SELECT scope, person, collection, id, rev FROM records WHERE app = ? AND space = ?", (app_id, space))
        return {(r["scope"], r["person"], r["collection"], r["id"]): r["rev"] for r in rows}

    def people_with_data(self, app_id: str) -> int:
        """How many people have records of their own (`mine` or `each`) in the app's live data."""
        return self._q(
            "SELECT count(DISTINCT person) AS n FROM records WHERE app = ? AND space = ? AND scope IN ('mine', 'each')",
            (app_id, LIVE),
        )[0]["n"]

    # -- snapshots -----------------------------------------------------------------
    def add_snapshot(self, app_id: str, position: int, reason: str, keep: int) -> int:
        """Keeps the app's live records as they are now; the oldest snapshots
        beyond `keep` go."""
        with self.tx():
            rows = self.rows(app_id, LIVE)
            data = zlib.compress(
                json.dumps([[r.scope, r.person, r.collection, r.id, r.value] for r in rows], ensure_ascii=False).encode()
            )
            people = len({r.person for r in rows if r.scope != "shared"})
            with self._lock:
                cur = self._db.execute(
                    "INSERT INTO snapshots (app, created, position, reason, people, data) VALUES (?, ?, ?, ?, ?, ?)",
                    (app_id, self.now(), position, reason, people, data),
                )
                sid = int(cur.lastrowid or 0)
            self._x(
                "DELETE FROM snapshots WHERE app = ? AND id NOT IN "
                "(SELECT id FROM snapshots WHERE app = ? ORDER BY id DESC LIMIT ?)",
                (app_id, app_id, keep),
            )
            return sid

    def snapshots(self, app_id: str) -> list[Snapshot]:
        rows = self._q(
            "SELECT id, app, created, position, reason, people FROM snapshots WHERE app = ? ORDER BY id DESC", (app_id,)
        )
        return [Snapshot(r["id"], r["app"], r["created"], r["position"], r["reason"], r["people"]) for r in rows]

    def latest_snapshot_at(self, app_id: str, position: int) -> Snapshot | None:
        for s in self.snapshots(app_id):
            if s.position == position:
                return s
        return None

    def snapshot_rows(self, sid: int) -> list[Row]:
        rows = self._q("SELECT data FROM snapshots WHERE id = ?", (sid,))
        if not rows:
            return []
        return [Row(s, p, c, i, v, changed=True) for s, p, c, i, v in json.loads(zlib.decompress(rows[0]["data"]))]

    # -- previews ------------------------------------------------------------------
    def preview(self, app_id: str) -> int | None:
        rows = self._q("SELECT version FROM previews WHERE app = ?", (app_id,))
        return rows[0]["version"] if rows else None

    def set_preview(self, app_id: str, version: int) -> None:
        self._x(
            "INSERT INTO previews (app, version) VALUES (?, ?) ON CONFLICT (app) DO UPDATE SET version = excluded.version",
            (app_id, version),
        )

    def drop_preview(self, app_id: str) -> None:
        with self.tx():
            self._x("DELETE FROM previews WHERE app = ?", (app_id,))
            self._x("DELETE FROM records WHERE app = ? AND space = ?", (app_id, PREVIEW))


def _request(r: sqlite3.Row) -> Request:
    return Request(r["id"], r["app"], r["email"], r["state"], r["created"], r["decided"])


def _app(r: sqlite3.Row) -> App:
    return App(r["id"], r["name"], r["description"], r["created"], r["current"], r["published"], r["position"])


def _version(r: sqlite3.Row, html: bool) -> Version:
    return Version(
        app=r["app"],
        n=r["n"],
        libraries=json.loads(r["libraries"]),
        steps=json.loads(r["steps"]),
        position=r["position"],
        agent=r["agent"],
        note=r["note"],
        created=r["created"],
        restored_from=r["restored_from"],
        html=r["html"] if html else "",
    )
