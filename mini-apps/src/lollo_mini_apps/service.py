"""The rules of Mini Apps, apart from the web: who may do what with an app
(mini-apps/sharing), who asks for access (mini-apps/access-requests), its data
(mini-apps/data), its versions, migrations, previews and restores
(mini-apps/versions), and what agents may do (mini-apps/agent-tools).

Owners are the stack's person (ALLOWED_USERS); everyone else holds a grant
per app, or nothing. Agents never reach a record, a grant or a snapshot."""

from __future__ import annotations

import json
import re
import secrets
from dataclasses import dataclass, replace
from typing import Any

from lollo_common.text import one_line

from .config import (
    DAY,
    DECLINE_DAYS,
    LIBRARIES,
    MAX_AGENT_NAME,
    MAX_APP_DATA_BYTES,
    MAX_APP_NAME,
    MAX_APPS,
    MAX_DESCRIPTION,
    MAX_EACH_PER_PERSON,
    MAX_EACH_RECORDS,
    MAX_GRANTS,
    MAX_LIST,
    MAX_NOTE,
    MAX_PENDING_REQUESTS,
    MAX_RECORD_BYTES,
    MAX_RECORD_DEPTH,
    MAX_VERSION_BYTES,
    NOTICE_INTERVAL,
    REQUEST_DAYS,
    SNAPSHOTS_KEPT,
    Settings,
)
from .lint import warnings as lint_warnings
from .steps import NAME, StepError, apply, describe, validate
from .store import LIVE, PREVIEW, App, Record, Request, Store, Version

APP_ID = re.compile(r"[a-z0-9]{12}")
RECORD_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
EMAIL = re.compile(r"[^@\s,;<>\"']{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,63}")
# shared: one set for the app. mine: each person's own, private to them. each:
# each person's own, read by everyone with access and written only by its author.
SCOPES = ("shared", "mine", "each")
ROLES = ("viewer", "editor")
_ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789"


def _with_hint(message: str, found: list[str]) -> str:
    """A save's message, with one sentence more when the save gave warnings."""
    if not found:
        return message
    n = len(found)
    return f"{message} {n} warning{'s' if n > 1 else ''}: fix them, check the scripts with the mini-apps skill's check-app.mjs and save again."


class Problem(Exception):
    """A refusal with the HTTP status the web layer answers it with. `kind`:
    denied, missing, conflict, limit, invalid."""

    status = 400
    kind = "invalid"

    def __init__(self, message: str):
        super().__init__(message)


class Denied(Problem):
    status = 403
    kind = "denied"


class Missing(Problem):
    status = 404
    kind = "missing"


class Conflict(Problem):
    """A write on an old revision: `current` is the record as it is now (None:
    it no longer exists)."""

    status = 409
    kind = "conflict"

    def __init__(self, message: str, current: Record | None = None):
        super().__init__(message)
        self.current = current


class Limit(Problem):
    status = 413
    kind = "limit"


@dataclass(frozen=True)
class View:
    """What a person gets of an app: their role, the version they run and the
    space its data lives in."""

    app: App
    role: str
    version: int
    space: str

    @property
    def draft(self) -> bool:
        return self.version != self.app.published

    @property
    def preview(self) -> bool:
        return self.space == PREVIEW


def _new_id(n: int = 12) -> str:
    return "".join(secrets.choice(_ALPHABET) for _ in range(n))


def _depth(v: Any, limit: int) -> bool:
    """True when `v` nests no deeper than `limit`."""
    stack = [(v, 1)]
    while stack:
        cur, d = stack.pop()
        if d > limit:
            return False
        if isinstance(cur, dict):
            stack.extend((x, d + 1) for x in cur.values())
        elif isinstance(cur, list):
            stack.extend((x, d + 1) for x in cur)
    return True


def clean_email(text: Any) -> str:
    if not isinstance(text, str):
        raise Problem("enter an email address")
    email = text.strip().lower()
    if not EMAIL.fullmatch(email):
        raise Problem("that is not an email address")
    return email


class Service:
    def __init__(self, store: Store, settings: Settings):
        self.store = store
        self.settings = settings

    # -- who ---------------------------------------------------------------------
    def is_owner(self, email: str) -> bool:
        return email in self.settings.owners

    def url(self, app_id: str) -> str:
        return f"{self.settings.public_origin}/a/{app_id}/"

    def manage_url(self, app_id: str) -> str:
        """The app's page, where its owner publishes, shares, restores and deletes it:
        on the lollo host, behind the stack's own Access policy."""
        return f"{self.settings.owner_origin}/mini-apps/a/{app_id}"

    def app(self, app_id: str) -> App:
        a = self.store.app(app_id) if APP_ID.fullmatch(app_id or "") else None
        if a is None:
            raise Missing("there is no app with that id")
        return a

    def role(self, app_id: str, email: str) -> str | None:
        if self.is_owner(email):
            return "owner"
        return self.store.grant_role(app_id, email)

    def view(self, app_id: str, email: str) -> View:
        """The person's view of the app, or Denied without saying whether the app
        exists (mini-apps/sharing)."""
        a = self.store.app(app_id) if APP_ID.fullmatch(app_id or "") else None
        role = self.role(app_id, email) if a else None
        if a is None or role is None:
            raise Denied("you have no access to this app")
        if role != "owner":
            return View(a, role, a.published, LIVE)
        v = self.store.version(a.id, a.current)
        assert v is not None
        if v.position == a.position:
            return View(a, role, a.current, LIVE)
        self._ensure_preview(a)
        return View(a, role, a.current, PREVIEW)

    def _owner(self, app_id: str, email: str) -> App:
        a = self.app(app_id) if self.is_owner(email) else None
        if a is None:
            raise Denied("only the app's owner can do this")
        return a

    # -- agents (MCP) ----------------------------------------------------------------
    def _clean_code(self, html: Any, libraries: Any) -> tuple[str, list[str]]:
        if not isinstance(html, str) or not html.strip():
            raise Problem("html must be the app's whole HTML file")
        if "\x00" in html:
            raise Problem("html must not contain NUL characters")
        if len(html.encode()) > MAX_VERSION_BYTES:
            raise Limit(f"the HTML file is over the version size limit of {MAX_VERSION_BYTES // 1024} KiB")
        libs = libraries or []
        if not isinstance(libs, list) or any(not isinstance(x, str) or x not in LIBRARIES for x in libs):
            raise Problem(f"libraries must be a list of: {', '.join(LIBRARIES)}")
        return html, sorted(set(libs), key=list(LIBRARIES).index)

    @staticmethod
    def _text(value: Any, limit: int, what: str, required: bool = False) -> str:
        if value is None:
            value = ""
        if not isinstance(value, str):
            raise Problem(f"{what} must be text")
        text = one_line(value, limit)
        if required and not text:
            raise Problem(f"{what} is required")
        return text

    def create_app(
        self, name: Any, html: Any, libraries: Any = None, description: Any = None, agent: Any = None, note: Any = None
    ) -> dict[str, Any]:
        name_t = self._text(name, MAX_APP_NAME, "name", required=True)
        desc_t = self._text(description, MAX_DESCRIPTION, "description")
        agent_t = self._text(agent, MAX_AGENT_NAME, "agent")
        note_t = self._text(note, MAX_NOTE, "note")
        code, libs = self._clean_code(html, libraries)
        found = lint_warnings(code, libs)
        with self.store.tx():
            if self.store.count_apps() >= MAX_APPS:
                raise Limit(f"this stack has reached its limit of {MAX_APPS} apps; the person can delete one first")
            app_id = _new_id()
            while self.store.app(app_id) is not None:
                app_id = _new_id()
            self.store.add_app(app_id, name_t, desc_t)
            n = self.store.add_version(app_id, code, libs, [], 0, agent_t, note_t)
            self.store.set_app(app_id, current=n, published=n, position=0)
        return {
            "app_id": app_id,
            "version": n,
            "url": self.url(app_id),
            "manage_url": self.manage_url(app_id),
            "live": True,
            "message": _with_hint(
                "Created. Give the person the URL; only they can open it until they share it, on the app's page "
                "(manage_url).",
                found,
            ),
            "warnings": found,
        }

    def save_version(
        self,
        app_id: Any,
        html: Any,
        libraries: Any = None,
        steps: Any = None,
        name: Any = None,
        description: Any = None,
        agent: Any = None,
        note: Any = None,
    ) -> dict[str, Any]:
        a = self.app(app_id if isinstance(app_id, str) else "")
        code, libs = self._clean_code(html, libraries)
        found = lint_warnings(code, libs)
        try:
            clean_steps = validate(steps)
        except StepError as e:
            raise Problem(str(e)) from e
        fields: dict[str, Any] = {}
        if name is not None:
            fields["name"] = self._text(name, MAX_APP_NAME, "name", required=True)
        if description is not None:
            fields["description"] = self._text(description, MAX_DESCRIPTION, "description")
        agent_t = self._text(agent, MAX_AGENT_NAME, "agent")
        note_t = self._text(note, MAX_NOTE, "note")
        with self.store.tx():
            prev = self.store.version(a.id, a.current)
            assert prev is not None
            # A new shape gets a position never used before (store.next_position).
            position = self.store.next_position(a.id) if clean_steps else prev.position
            n = self.store.add_version(a.id, code, libs, clean_steps, position, agent_t, note_t)
            if fields:
                self.store.set_app(a.id, **fields)
            self.store.set_app(a.id, current=n)
            shared = bool(self.store.grants(a.id))
            if not shared:
                try:
                    self._go_live(a.id, n)
                except StepError as e:
                    raise Problem(f"the migration steps cannot apply to the app's data: {e}") from e
            else:
                self.store.drop_preview(a.id)
        if shared:
            message = (
                "Saved as a draft: the owner sees it now, and the people the app is shared with keep the "
                "published version until the owner publishes this one on the app's page (manage_url)."
            )
        else:
            message = "Saved and live: the app is not shared, so this version is what the owner sees now."
        return {
            "app_id": a.id,
            "version": n,
            "url": self.url(a.id),
            "manage_url": self.manage_url(a.id),
            "live": not shared,
            "message": _with_hint(message, found),
            "warnings": found,
        }

    def get_app(self, app_id: Any, version: Any = None) -> dict[str, Any]:
        a = self.app(app_id if isinstance(app_id, str) else "")
        n = a.current if version is None else version
        if not isinstance(n, int) or isinstance(n, bool):
            raise Problem("version must be a number")
        v = self.store.version(a.id, n, html=True)
        if v is None:
            raise Missing(f"the app has no version {n}")
        return {
            "app_id": a.id,
            "name": a.name,
            "description": a.description,
            "url": self.url(a.id),
            "manage_url": self.manage_url(a.id),
            "version": v.n,
            "current": a.current,
            "published": a.published,
            "html": v.html,
            "libraries": v.libraries,
            "steps": v.steps,
            "note": v.note,
        }

    def list_apps(self) -> list[dict[str, Any]]:
        return [
            {
                "app_id": a.id,
                "name": a.name,
                "description": a.description,
                "url": self.url(a.id),
                "manage_url": self.manage_url(a.id),
                "current": a.current,
                "published": a.published,
                "draft_waiting": a.current != a.published,
            }
            for a in self.store.apps()
        ]

    def list_versions(self, app_id: Any) -> list[dict[str, Any]]:
        a = self.app(app_id if isinstance(app_id, str) else "")
        return [
            {
                "version": v.n,
                "saved": v.created,
                "agent": v.agent,
                "note": v.note,
                "steps": len(v.steps),
                "published": v.n == a.published,
                "restored_from": v.restored_from,
            }
            for v in self.store.versions(a.id)
        ]

    # -- going live ----------------------------------------------------------------
    @staticmethod
    def _why(err: StepError) -> str:
        """Why steps cannot apply, for the owner: with whose entry stopped them,
        since any viewer can add one, and the way out."""
        if err.author is None:
            return str(err)
        return (
            f"{err}. It is an entry of {err.author}: ask your agent for a version that allows for it, or use "
            "Remove entries on the app's Manage page"
        )

    def _go_live(self, app_id: str, n: int, reason: str | None = None) -> None:
        """Version n becomes the published one: every step of the versions since
        the published one applies to all live data, after a snapshot, all or
        nothing (StepError leaves everything as it was, inside the caller's
        transaction)."""
        with self.store.tx():
            a = self.store.app(app_id)
            assert a is not None
            target = self.store.version(app_id, n)
            assert target is not None
            between = self.store.versions_between(app_id, a.published, n)
            steps = [s for v in between for s in v.steps]
            if steps:
                self.store.add_snapshot(
                    app_id, a.position, reason or f"before version {n} went live", SNAPSHOTS_KEPT
                )
                old = self.store.rows(app_id, LIVE)
                new = apply(steps, old)
                size = sum(len(json.dumps(r.value, ensure_ascii=False).encode()) for r in new)
                if size > MAX_APP_DATA_BYTES:
                    raise StepError("the data would pass the app's data limit")
                self.store.replace_space(app_id, LIVE, new, keep_revs=self.store.revs(app_id, LIVE))
            self.store.set_app(app_id, published=n, position=target.position)
            self.store.drop_preview(app_id)

    def _ensure_preview(self, a: App) -> None:
        """The owner's migrated copy for the draft `a.current`: shared data, every
        person's `each` and the owners' own `mine`, with every step since the published version applied."""
        if self.store.preview(a.id) == a.current:
            return
        with self.store.tx():
            self.store.drop_preview(a.id)
            steps = [s for v in self.store.versions_between(a.id, a.published, a.current) for s in v.steps]
            rows = self.store.rows(a.id, LIVE, people=self.settings.owners)
            try:
                new = apply(steps, rows)
            except StepError as e:
                raise Conflict(f"this draft's migration steps cannot apply to the app's data: {self._why(e)}") from e
            for r in new:
                r.changed = True
            self.store.replace_space(a.id, PREVIEW, new)
            self.store.set_preview(a.id, a.current)

    def publish_plan(self, app_id: str, email: str) -> dict[str, Any]:
        a = self._owner(app_id, email)
        between = self.store.versions_between(a.id, a.published, a.current)
        return {
            "app": a,
            "version": a.current,
            "waiting": a.current != a.published,
            "steps": [describe(s) for v in between for s in v.steps],
            "people": self.store.people_with_data(a.id),
            "grants": len(self.store.grants(a.id)),
        }

    def publish(self, app_id: str, email: str, version: int) -> None:
        """Publishes `version`, which must still be the newest: a version saved
        after the page showed this one is not published unseen."""
        a = self._owner(app_id, email)
        if version != a.current:
            raise Conflict("a newer version was saved since this page was shown; check it, then publish again")
        if version == a.published:
            return
        try:
            self._go_live(a.id, version)
        except StepError as e:
            why = self._why(e)
            raise Conflict(f"nothing changed: the migration steps cannot apply to the app's data: {why}") from e

    # -- restore -------------------------------------------------------------------
    def restore_plan(self, app_id: str, email: str, n: int) -> dict[str, Any]:
        a = self._owner(app_id, email)
        v = self.store.version(a.id, n)
        if v is None:
            raise Missing(f"the app has no version {n}")
        if v.position == a.position:
            return {"kind": "keep", "version": n}
        snap = self.store.latest_snapshot_at(a.id, v.position)
        if snap is None:
            return {
                "kind": "refused",
                "version": n,
                "reason": f"Version {n} needs the app's data as it was before a later migration, and that "
                f"snapshot is no longer kept (only the last {SNAPSHOTS_KEPT} are).",
            }
        return {
            "kind": "snapshot",
            "version": n,
            "snapshot": snap.id,
            "date": snap.created,
            "people": max(snap.people, self.store.people_with_data(a.id)),
        }

    def restore(self, app_id: str, email: str, n: int, snapshot: int | None) -> int:
        """Restores version n as a new published version; `snapshot` is the one
        the page showed (None when it said the data stays). Returns the new
        version's number."""
        plan = self.restore_plan(app_id, email, n)
        if plan["kind"] == "refused":
            raise Conflict(plan["reason"])
        if plan.get("snapshot") != snapshot:
            raise Conflict("the app changed since this page was shown; check what restoring does now")
        a = self.app(app_id)
        v = self.store.version(a.id, n, html=True)
        assert v is not None
        with self.store.tx():
            if plan["kind"] == "snapshot":
                rows = self.store.snapshot_rows(plan["snapshot"])
                self.store.add_snapshot(a.id, a.position, f"before restoring version {n}", SNAPSHOTS_KEPT)
                self.store.replace_space(a.id, LIVE, rows)
            new = self.store.add_version(
                a.id, v.html, v.libraries, [], v.position, v.agent, f"restored from version {n}", restored_from=n
            )
            self.store.set_app(a.id, current=new, published=new, position=v.position)
            self.store.drop_preview(a.id)
        return new

    # -- sharing -------------------------------------------------------------------
    def grants(self, app_id: str, email: str) -> list[tuple[str, str]]:
        a = self._owner(app_id, email)
        return self.store.grants(a.id)

    def share(self, app_id: str, email: str, target: Any, role: Any) -> str:
        a = self._owner(app_id, email)
        who = clean_email(target)
        if role not in ROLES:
            raise Problem("choose viewer or editor")
        if self.is_owner(who):
            raise Problem("that address already owns every app of this stack")
        with self.store.tx():
            existing = self.store.grants(a.id)
            if who not in {e for e, _ in existing} and len(existing) >= MAX_GRANTS:
                raise Limit(f"an app can be shared with at most {MAX_GRANTS} people")
            self.store.set_grant(a.id, who, role)
            # Shared by hand or by approving: a request of theirs waits no more.
            self.store.drop_request(a.id, who)
        return who

    # -- access requests -----------------------------------------------------------------
    def _request_cutoffs(self) -> tuple[float, float]:
        """Pending requests made before the first, and refusals before the second, are forgotten."""
        now = self.store.now()
        return now - REQUEST_DAYS * DAY, now - DECLINE_DAYS * DAY

    def request_access(self, app_id: str, email: str) -> tuple[bool, dict[str, str] | None]:
        """A signed-in person asks for access: (stored, the notice to send or None).
        Nothing is stored for an app that does not exist, an owner, a person who
        already has a grant or a request, one declined in the last DECLINE_DAYS,
        or an app with MAX_PENDING_REQUESTS waiting. The person gets the same
        answer whatever happens here (app.request); `email` comes from their token,
        never from the form. One notice per app per NOTICE_INTERVAL at most."""
        pending_since, declined_since = self._request_cutoffs()
        with self.store.tx():
            self.store.prune_requests(pending_since, declined_since)
            a = self.store.app(app_id) if APP_ID.fullmatch(app_id or "") else None
            # An address share() would refuse could never be approved: not stored.
            if not EMAIL.fullmatch(email) or a is None:
                return False, None
            if self.role(a.id, email) is not None or self.store.request_for(a.id, email) is not None:
                return False, None
            if len(self.store.pending_requests(pending_since, a.id)) >= MAX_PENDING_REQUESTS:
                return False, None
            self.store.add_request(a.id, email)
            last = self.store.last_notice(a.id)
            if last is not None and self.store.now() - last < NOTICE_INTERVAL:
                return True, None
            self.store.set_notice(a.id)
        return True, {
            "title": "Access request",
            "body": f'{email} asks to use "{a.name}"',
            "url": "/mini-apps/requests",
            "tag": f"mini-apps-request-{a.id}",
        }

    def requests(self, email: str) -> list[tuple[Request, App]]:
        """Every pending request, oldest first, for the owner's requests page."""
        if not self.is_owner(email):
            raise Denied("only the stack's owners can see access requests")
        return self.store.pending_requests(self._request_cutoffs()[0])

    def pending_counts(self, email: str) -> dict[str, int]:
        if not self.is_owner(email):
            raise Denied("only the stack's owners can see access requests")
        return self.store.pending_counts(self._request_cutoffs()[0])

    def _pending(self, request_id: Any, email: str) -> Request:
        if not self.is_owner(email):
            raise Denied("only the stack's owners can answer access requests")
        r = self.store.request(request_id) if isinstance(request_id, int) else None
        if r is None or r.state != "pending" or r.created < self._request_cutoffs()[0]:
            raise Missing("this request is no longer waiting")
        return r

    def approve_request(self, request_id: Any, email: str, role: Any) -> Request:
        """Shares the app with the requester in the role the owner chose; the
        request goes. Refused, with the request kept, at the grant limit."""
        with self.store.tx():
            r = self._pending(request_id, email)
            self.share(r.app, email, r.email, role)
        return r

    def decline_request(self, request_id: Any, email: str) -> Request:
        """The requester is not told, and can't ask again for DECLINE_DAYS."""
        with self.store.tx():
            r = self._pending(request_id, email)
            self.store.decline_request(r.id)
        return r

    def unshare(self, app_id: str, email: str, target: Any) -> None:
        a = self._owner(app_id, email)
        self.store.remove_grant(a.id, clean_email(target))

    def delete(self, app_id: str, email: str) -> None:
        a = self._owner(app_id, email)
        self.store.delete_app(a.id)

    # -- one person's entries (`each`) ------------------------------------------------
    def entries(self, app_id: str, email: str) -> list[tuple[str, int]]:
        """Who has `each` records in the app's live data, and how many."""
        a = self._owner(app_id, email)
        return self.store.people_in(a.id, "each")

    def entries_of(self, app_id: str, email: str, target: Any) -> tuple[str, int]:
        """One person of that list: their email and how many `each` records they
        have. Missing when they have none, so the confirmation never offers to
        remove nothing."""
        who = target.strip().lower() if isinstance(target, str) else ""
        n = dict(self.entries(app_id, email)).get(who)
        if n is None:
            raise Missing("this person has no entries in the app")
        return who, n

    def remove_entries(self, app_id: str, email: str, target: Any) -> None:
        """Removes every `each` record of one person, from the live data and a
        draft's preview copy. No snapshot is taken: the page confirms first."""
        with self.store.tx():
            who, _ = self.entries_of(app_id, email, target)
            self.store.delete_person(app_id, "each", who)

    def export(self, app_id: str, email: str) -> dict[str, Any]:
        """The live data an owner may read: `shared`, every person's `each` with
        its author, and the owner's own `mine`."""
        a = self._owner(app_id, email)
        out: dict[str, Any] = {"app": a.name, "app_id": a.id, "shared": {}, "each": {}, "mine": {}}
        for r in self.store.rows(a.id, LIVE, people=frozenset({email})):
            by = {"by": r.person} if r.scope == "each" else {}
            out[r.scope].setdefault(r.collection, []).append({"id": r.id, **by, "value": r.value})
        return out

    # -- data (the SDK, through the shell) --------------------------------------------
    @staticmethod
    def _where(scope: Any, collection: Any) -> tuple[str, str]:
        if scope not in SCOPES:
            raise Problem(f"unknown scope; the scopes are: {', '.join(SCOPES)}")
        if not isinstance(collection, str) or not NAME.fullmatch(collection):
            raise Problem("a collection name is letters, digits, _ and -, starting with a letter or _")
        return scope, collection

    def _writable(self, view: View, scope: str) -> None:
        """Only `shared` depends on the role: `mine` and `each` are always the caller's
        own records, since the row's person is the caller's email (put, delete_record)."""
        if scope == "shared" and view.role == "viewer":
            raise Denied("viewers cannot change this app's shared data")

    def list(self, view: View, email: str, scope: Any, collection: Any) -> list[Record]:
        s, c = self._where(scope, collection)
        if s == "each":  # the one read across people
            return self.store.records_across(view.app.id, view.space, s, c, MAX_LIST)
        recs = self.store.records(view.app.id, view.space, s, "" if s == "shared" else email, c)
        return recs[:MAX_LIST]

    @staticmethod
    def _by(scope: str, email: str, r: Record | None) -> Record | None:
        """The caller's own record, with its author when the scope shows one."""
        return replace(r, by=email) if r is not None and scope == "each" else r

    def get(self, view: View, email: str, scope: Any, collection: Any, rid: Any) -> Record | None:
        s, c = self._where(scope, collection)
        if not isinstance(rid, str) or not RECORD_ID.fullmatch(rid):
            raise Problem("a record id is 1 to 64 letters, digits, _ and -")
        return self._by(s, email, self.store.record(view.app.id, view.space, s, "" if s == "shared" else email, c, rid))

    def put(self, view: View, email: str, scope: Any, collection: Any, rid: Any, value: Any, rev: Any) -> Record:
        s, c = self._where(scope, collection)
        self._writable(view, s)
        if rid is not None and (not isinstance(rid, str) or not RECORD_ID.fullmatch(rid)):
            raise Problem("a record id is 1 to 64 letters, digits, _ and -")
        if rev is not None and (not isinstance(rev, int) or isinstance(rev, bool)):
            raise Problem("rev must be the record's revision number")
        try:
            text = json.dumps(value, ensure_ascii=False, allow_nan=False)
            size = len(text.encode())
        except UnicodeEncodeError as e:
            # What slice() leaves of an emoji it cut in two.
            raise Problem("the value holds half a character; cut text between whole characters") from e
        except (TypeError, ValueError) as e:
            raise Problem("the value must be plain JSON") from e
        if size > MAX_RECORD_BYTES:
            raise Limit(f"a record is limited to {MAX_RECORD_BYTES // 1024} KiB")
        if not _depth(value, MAX_RECORD_DEPTH):
            raise Limit(f"a record nests at most {MAX_RECORD_DEPTH} levels deep")
        person = "" if s == "shared" else email
        app_id, space = view.app.id, view.space
        with self.store.tx():
            if rid is None:
                rid = _new_id()
                while self.store.record(app_id, space, s, person, c, rid) is not None:
                    rid = _new_id()
            current = self.store.record(app_id, space, s, person, c, rid)
            if (current.rev if current else None) != rev:
                raise Conflict("this record changed since it was read", self._by(s, email, current))
            old = self.store.record_size(app_id, space, s, person, c, rid)
            if self.store.data_size(app_id, space) - old + size > MAX_APP_DATA_BYTES:
                raise Limit(f"this app has reached its data limit of {MAX_APP_DATA_BYTES // (1024 * 1024)} MiB")
            if (
                s == "each"
                and current is None
                and self.store.person_count(app_id, space, s, person) >= MAX_EACH_RECORDS
            ):
                raise Limit(f"you have reached this app's limit of {MAX_EACH_RECORDS} entries per person")
            # A migration may have taken the person past the limit: shortening an entry stays possible.
            grows = size > old
            if (
                s == "each"
                and grows
                and self.store.person_size(app_id, space, s, person) - old + size > MAX_EACH_PER_PERSON
            ):
                kib = MAX_EACH_PER_PERSON // 1024
                raise Limit(f"you have reached this app's limit of {kib} KiB of entries per person")
            new_rev = self.store.next_rev(app_id)
            self.store.write_record(app_id, space, s, person, c, rid, text, new_rev)
        return Record(rid, new_rev, json.loads(text), email if s == "each" else None)

    def delete_record(self, view: View, email: str, scope: Any, collection: Any, rid: Any, rev: Any) -> None:
        s, c = self._where(scope, collection)
        self._writable(view, s)
        if not isinstance(rid, str) or not RECORD_ID.fullmatch(rid):
            raise Problem("a record id is 1 to 64 letters, digits, _ and -")
        person = "" if s == "shared" else email
        with self.store.tx():
            current = self.store.record(view.app.id, view.space, s, person, c, rid)
            if current is None or current.rev != rev:
                raise Conflict("this record changed since it was read", self._by(s, email, current))
            self.store.delete_record(view.app.id, view.space, s, person, c, rid)

    def version_info(self, app_id: str) -> list[Version]:
        return self.store.versions(app_id)
