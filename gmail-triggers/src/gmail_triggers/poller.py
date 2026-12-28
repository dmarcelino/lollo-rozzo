"""The loop: every POLL_SECONDS, ask Gmail what arrived since the stored
historyId and turn matches into queued requests.

No turn is ever started from here directly: a match becomes a request row,
which the executor in the app-server fetches over the API and turns into a
one-off letta-code task.

With screening on (the person's switch), each poll first screens new inbox
mail (design D10): every new message that arrived with INBOX and without
SENT, DRAFT, SPAM or TRASH joins a queue, whether or not a rule watches it;
up to MAX_SCREEN_PER_POLL are fetched in full and sent to the mail screen,
SCREEN_CONCURRENCY at a time, oldest first; the verdict decides the Gmail
action and whether runs go ahead, wait for the person or start none
(lollo_common.mailscreen.decide). A match whose message is still queued waits
as a pending row until its verdict arrives or it has waited
SCREEN_WAIT_SECONDS. Nothing about screening ever stops mail: a failure, a
limit or a wait past the hour means "unscreened", and runs go ahead.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Protocol

import anyio
from lollo_common.mailscreen import NOT_SCREENED, Action, ScreenError, Verdict, decide, not_screened
from lollo_common.notify import NoNotifier
from lollo_common.screenclient import ScreenClient

from .config import (
    CATCH_UP_SECONDS,
    LOST_AFTER_SECONDS,
    MAX_FETCH_PER_POLL,
    MAX_SCREEN_PER_POLL,
    QUARANTINE_CHECKS_PER_POLL,
    RESUME_AFTER_SECONDS,
    SCREEN_CONCURRENCY,
    SCREEN_DAILY_LIMIT,
    SCREEN_FAIL_NOTICE_SECONDS,
    SCREEN_WAIT_SECONDS,
)
from .google import FullMessage, Gmail, Google, GoogleUnavailable, HistoryExpired, Status, WriteFailed
from .matcher import IGNORED_LABELS, Message, RuleView, is_ignored, match, parse_message
from .screening import is_trusted, screen_request, with_unreadable, write
from .store import (
    EXPIRED,
    FAILED_SCREEN,
    GAP_EXPIRED,
    GAP_PAUSED,
    HOLD,
    OVER_LIMIT,
    PAUSE_CLEARED,
    QUARANTINE,
    RUN,
    SKIPPED,
    SWITCHED_OFF,
    Held,
    Outcome,
    Store,
)
from .triggers import (
    NewSender,
    new_sender_notice,
    plan,
    review_notice,
    screen_down_notice,
    screen_new_senders,
    screen_up_notice,
)


class Sender(Protocol):
    """What the poller needs of lollo_common.notify.Notifier."""

    async def send(self, payload: object) -> bool: ...


log = logging.getLogger("gmail_triggers.poller")

# Google states that mean "switched off or broken until someone acts", as
# opposed to a passing network error, which the next poll catches up on.
PAUSED = frozenset({Status.DISABLED, Status.NOT_CONNECTED, Status.GMAIL_NOT_GRANTED, Status.RECONNECT})
# The ones the person chose in Settings -> Google (switched off, disconnected,
# Gmail not allowed). Once one has lasted RESUME_AFTER_SECONDS in a row, the
# pause counts as chosen and mail that arrived meanwhile is not replayed. A
# shorter spell (a token file caught mid-write, Disconnect then Connect to fix
# the sign-in) does not count. Otherwise (the sign-in expired) the pause is
# caught up if Google is back within CATCH_UP_SECONDS of the last good poll.
CHOSEN = frozenset({Status.DISABLED, Status.NOT_CONNECTED, Status.GMAIL_NOT_GRANTED})


@dataclass
class _Screened:
    """One message the screening stage looked at."""

    full: FullMessage | None = None  # None: Gmail no longer has it
    message: Message | None = None
    trusted: bool = False
    verdict: Verdict | None = None
    asked: bool = False  # the screen was called
    moved: bool = False  # screening moved it to Spam before, and stopped before that was kept
    skip: bool = False  # not screened: moved to Spam or Trash meanwhile, or the account's own mail
    unfetched: bool = False  # Gmail failed: stays queued for the next poll


@dataclass
class _Stage:
    """What the screening stage hands on to matching and the notices."""

    full: dict[str, FullMessage] = field(default_factory=dict)
    held: int = 0
    quarantined: int = 0
    notices: list[dict[str, str]] = field(default_factory=list)


def _with_checked(matches: dict[str, list[Message]], to_check: dict[str, list[Held]]) -> dict[str, list[Message]]:
    """The matches that run now, after the pending rows let through since they
    matched (store.to_check), oldest first: one list for the new-sender check."""
    out = {rule_id: list(msgs) for rule_id, msgs in matches.items()}
    for rule_id, items in to_check.items():
        fresh = {m.id for m in out.get(rule_id, ())}
        earlier = [Message(h.id, frozenset(), h.sender, h.subject, False) for h in items if h.id not in fresh]
        out[rule_id] = earlier + out.get(rule_id, [])
    return out


class Poller:
    def __init__(
        self,
        store: Store,
        google: Google,
        poll_seconds: int,
        notifier: Sender | None = None,
        screen: ScreenClient | None = None,
        allowed_users: Iterable[str] = (),
    ):
        self.store = store
        self.google = google
        self.poll_seconds = poll_seconds
        # New-sender and screening notices go through lollo-notifications (NOTIFY_TOKEN).
        self.notifier: Sender = notifier or NoNotifier()
        # Without a token, screening is unavailable: mail is unscreened, never stopped.
        self.screen = screen or ScreenClient("", "")
        # The person's own addresses: trusted senders when Gmail verified them (design D8).
        self.allowed_users = frozenset(a.strip().lower() for a in allowed_users if a.strip())

    async def run(self) -> None:
        while True:
            try:
                await self.run_once()
            except Exception:
                log.exception("poll failed")
            await anyio.sleep(self.poll_seconds)

    async def run_once(self) -> None:
        self.store.expire_claims(LOST_AFTER_SECONDS)
        try:
            gmail = await self.google.connect()
            await self._poll(gmail)
        except GoogleUnavailable as e:
            # Disabled, not connected or failing: poll nothing; the page says why.
            if e.status in PAUSED:
                self._note_pause(e.status)
            log.info("not polling: %s", e.status.value)

    def _note_pause(self, status: Status) -> None:
        store, now = self.store, self.store.now()
        if store.get("paused_since") is None:
            store.set(paused_since=str(now))
        since = store.get("chosen_since")
        if status not in CHOSEN:
            if since is not None:
                store.set(chosen_since=None)
        elif since is None:
            store.set(chosen_since=str(now))
        elif now - int(since) > RESUME_AFTER_SECONDS:
            store.set(pause_chosen="1")

    def _pause_was_chosen(self, now: int) -> bool:
        since = self.store.get("chosen_since")
        return self.store.get("pause_chosen") is not None or (
            since is not None and now - int(since) > RESUME_AFTER_SECONDS
        )

    async def _poll(self, gmail: Gmail) -> None:
        store, now = self.store, self.store.now()
        start = store.get("history_id")
        if not start or store.get("account") != gmail.email:
            # First run (or another account): start from now, never replay old mail.
            store.set(account=gmail.email, history_id=await gmail.profile(), last_ok=str(now), **PAUSE_CLEARED)
            return
        last_ok = int(store.get("last_ok") or now)
        limit = RESUME_AFTER_SECONDS if self._pause_was_chosen(now) else CATCH_UP_SECONDS
        if store.get("paused_since") is not None and now - last_ok > limit:
            # Back after Google was off or broken for a while: don't replay it all.
            store.restart_at(await gmail.profile(), GAP_PAUSED)
            log.warning("Google was unusable since %s; starting again from now", last_ok)
            return
        try:
            page = await gmail.history(start)
        except HistoryExpired:
            store.restart_at(await gmail.profile(), GAP_EXPIRED)
            log.warning("history expired; mail since %s was not checked", last_ok)
            return

        added = dict(page.added)
        new_ids = store.unhandled(added)
        screening = store.screen_on()
        stage = _Stage()
        if screening:
            # Commits its own transaction (the queue, verdicts, held and
            # quarantined mail) before matching reads it.
            stage = await self._screen(gmail, new_ids, added, now)
        else:
            self._screening_off()
        wanted = {lid for r in store.rules(enabled_only=True) for lid in r.label_ids}
        candidates = [m for m in new_ids if added[m] & wanted and not added[m] & IGNORED_LABELS]
        # Messages screened this poll were read in full before any Gmail change:
        # matching uses that, as it was when it arrived.
        to_fetch = [m for m in candidates if m not in stage.full]
        skipped = to_fetch[MAX_FETCH_PER_POLL:]
        if skipped:
            log.warning("%d messages matched labels; checking the first %d", len(candidates), MAX_FETCH_PER_POLL)
        unchecked = set(skipped)
        # Mail screening moved to Spam is matched as it arrived, without what the
        # move added: after a poll that stopped once screening had committed,
        # its rules are still noted on its quarantine entry for a release.
        moved = {m for m, o in store.outcomes(candidates).items() if o.outcome == QUARANTINE} if screening else set()
        ours = {"SPAM", store.get("label_quarantined") or ""}
        messages: list[Message] = []
        for mid in candidates:
            if mid in unchecked:
                continue
            raw = stage.full[mid].metadata() if mid in stage.full else await gmail.message(mid)
            if raw is None:
                continue
            try:
                # Labels it arrived with, plus any it has now.
                now_labels = set(raw["labelIds"]) - (ours if mid in moved else set())
                raw["labelIds"] = sorted(now_labels | added[mid])
                messages.append(parse_message(raw))
            except Exception:
                # One odd message must not stop every poll from here on.
                log.exception("skipped message %s", mid)

        # Read again: a rule may have been turned off or deleted during the fetches.
        rules = store.rules(enabled_only=True)
        views = [RuleView(r.id, frozenset(r.label_ids), frozenset(r.senders), r.verified_only, r.anyone) for r in rules]
        matches, awaiting, review, quarantined = match(messages, views, gmail.email), {}, [], []
        if screening:
            matches, awaiting, review, quarantined = self._by_verdict(matches)
        # Only mail that runs now meets the new-sender cap: held, quarantined or
        # waiting mail does when its verdict or the person lets it through.
        to_check = store.to_check()
        screened = screen_new_senders(store, rules, _with_checked(matches, to_check), now)
        kept = {(rule_id, m.id) for rule_id, msgs in screened.matches.items() for m in msgs}
        checked = {(rule_id, h.id): (rule_id, h.id) in kept for rule_id, items in to_check.items() for h in items}
        held, sent = plan(store, rules, screened.matches, now, screening)
        stage.held += store.record_poll(
            handled=[m for m in new_ids if m not in unchecked],
            history_id=page.history_id,
            held=held,
            sent=sent,
            skipped=len(skipped),
            seen=screened.seen,
            set_aside=screened.set_aside,
            awaiting=awaiting,
            review=review,
            quarantined=quarantined,
            checked=checked,
        )
        # After the commit: a slow or absent notifications service never holds
        # up a poll, and a notice never decides whether a run is queued.
        for notice in screened.notices:
            await self._notify(notice)
        await self._stage_notices(stage)
        await self._check_quarantine(gmail)

    async def _stage_notices(self, stage: _Stage) -> None:
        if stage.held or stage.quarantined:
            await self._send_screen_notice(review_notice(stage.held, stage.quarantined))
        for payload in stage.notices:
            await self._send_screen_notice(payload)

    # -- screening ---------------------------------------------------------------
    def _screening_off(self) -> None:
        """Switched off (or never on): what waited for the screen goes ahead unscreened."""
        self.store.drain_queue(SWITCHED_OFF)
        if self.store.get("screen_failing_since") is not None:
            self.store.set(screen_failing_since=None, screen_fail_notified=None)

    async def _screen(self, gmail: Gmail, new_ids: list[str], added: dict[str, frozenset[str]], now: int) -> _Stage:
        """The screening stage (design D10): queue, screen, act, commit."""
        store = self.store
        qualifying = [m for m in new_ids if "INBOX" in added[m] and not added[m] & IGNORED_LABELS]
        known = store.in_queue(qualifying) | set(store.outcomes(qualifying))
        new_queued = [m for m in qualifying if m not in known]
        done: dict[str, Outcome] = {}
        live: list[str] = []
        for mid, at in [*store.queued(), *((m, now) for m in new_queued)]:
            if now - at > SCREEN_WAIT_SECONDS:
                done[mid] = Outcome(None, RUN, EXPIRED)
            else:
                live.append(mid)
        day = now // 86400
        room = max(0, SCREEN_DAILY_LIMIT - store.screen_calls_today(day))
        batch, rest = live[: min(MAX_SCREEN_PER_POLL, room)], live[min(MAX_SCREEN_PER_POLL, room) :]
        if room <= MAX_SCREEN_PER_POLL:
            # Today's limit is reached with this batch: the rest is unscreened.
            done.update((mid, Outcome(None, RUN, OVER_LIMIT)) for mid in rest)
        stage = _Stage()
        results: dict[str, _Screened] = {}
        problems: list[GoogleUnavailable] = []
        if not self.screen.available:
            # No token: nothing to screen with. Bodies are not even fetched.
            done.update((mid, Outcome(None, RUN, FAILED_SCREEN)) for mid in batch)
            failures = len(batch)
        else:
            results, problems = await self._screen_batch(gmail, batch)
            failures = 0
        successes, calls, quarantined, gone = 0, 0, [], []
        listed = store.trusted()
        can_write, spam_move = gmail.can_write, store.spam_move()
        for mid in batch if self.screen.available else ():
            r = results[mid]
            if r.unfetched:
                # Left in the queue: fetched and screened next poll.
                continue
            if r.full is None or r.skip or r.message is None:
                done[mid] = Outcome(None, RUN, SKIPPED)
                if r.full is None or r.message is not None:
                    # Deleted, or in Spam or Trash by now: no longer arriving mail,
                    # so what waited for its verdict never runs.
                    gone.append(mid)
                continue
            stage.full[mid] = r.full
            calls += r.asked
            if r.verdict is None:
                failures += 1
                done[mid] = Outcome(None, QUARANTINE if r.moved else RUN, FAILED_SCREEN)
                if r.moved:
                    quarantined.append(Held(mid, r.message.sender, r.message.subject))
                log.info("screened message=%s level=unscreened", mid)
                continue
            if not_screened(r.verdict):
                pass  # says nothing about the screen's health
            elif r.verdict.complete:
                successes += 1
            else:
                failures += 1
            trusted = is_trusted(r.message, self.allowed_users, listed)
            decision = decide(r.verdict, trusted, can_write, spam_move)
            outcome = QUARANTINE if decision.action is Action.QUARANTINE else HOLD if decision.hold else RUN
            if r.moved:
                # In Spam already, whatever the screen says this time: listed for release.
                outcome = QUARANTINE
            elif decision.writes:
                kind = "quarantine" if outcome == QUARANTINE else "label"
                try:
                    await write(store, gmail, mid, kind)
                except WriteFailed as e:
                    if outcome == QUARANTINE:
                        try:
                            in_spam = e.unsure and self._moved(await gmail.labels_of(mid) or ())
                        except GoogleUnavailable as problem:
                            # Not known where it is: it stays queued, and the next poll sees.
                            problems.append(problem)
                            continue
                        if not in_spam:
                            # Still in the inbox: its runs wait for the person instead.
                            outcome = HOLD
            if outcome == QUARANTINE:
                quarantined.append(Held(mid, r.message.sender, r.message.subject))
            done[mid] = Outcome(r.verdict, outcome)
            log.info(
                "screened message=%s level=%s codes=%s complete=%s trusted=%s outcome=%s",
                mid,
                r.verdict.level,
                ",".join(f.tag() for f in r.verdict.findings) or "-",
                r.verdict.complete,
                trusted,
                outcome,
            )
        stage.held = store.record_screening(
            queued=new_queued, done=done, quarantined=quarantined, gone=gone, calls=calls, day=day
        )
        stage.quarantined = len(quarantined)
        unscreened = sum(1 for o in done.values() if o.why in (EXPIRED, OVER_LIMIT))
        if unscreened:
            log.warning("unscreened messages=%d (waited too long or over the daily limit)", unscreened)
        stage.notices = self._screen_health(successes, failures, now)
        if problems:
            # What came back is recorded and counted; the poll stops here, as
            # for any Gmail failure, and the unfetched messages wait in the queue.
            await self._stage_notices(stage)
            raise problems[0]
        return stage

    def _moved(self, label_ids: Iterable[str]) -> bool:
        """Whether a message carries what a quarantine adds: SPAM and Lollo/Quarantined."""
        return {"SPAM", self.store.get("label_quarantined") or "?"} <= set(label_ids)

    async def _screen_batch(
        self, gmail: Gmail, batch: list[str]
    ) -> tuple[dict[str, _Screened], list[GoogleUnavailable]]:
        """Fetches and screens `batch`, SCREEN_CONCURRENCY at a time, and the
        Gmail failures met on the way: a message Gmail failed to hand over is
        marked `unfetched`, the rest are screened all the same."""
        results: dict[str, _Screened] = {}
        problems: list[GoogleUnavailable] = []
        limiter = anyio.CapacityLimiter(SCREEN_CONCURRENCY)
        listed = self.store.trusted()

        async def one(mid: str) -> None:
            async with limiter:
                r = results[mid] = _Screened()
                try:
                    r.full = await gmail.message_full(mid)
                except GoogleUnavailable as e:
                    problems.append(e)
                    r.unfetched = True
                    return
                if r.full is None:
                    return
                try:
                    message = parse_message(r.full.metadata())
                except Exception as e:
                    log.warning("not screened message=%s error=%s", mid, type(e).__name__)
                    r.skip = True
                    return
                r.message = message
                r.moved = self._moved(r.full.label_ids)
                # Moved to Spam or Trash meanwhile, or the account's own mail:
                # never "arriving mail" (matcher.is_ignored).
                if r.moved:
                    pass  # by screening itself: asked again for the codes a release shows
                elif set(r.full.label_ids) & IGNORED_LABELS or is_ignored(message, gmail.email):
                    r.skip = True
                    return
                r.trusted = is_trusted(message, self.allowed_users, listed)
                try:
                    request = screen_request(r.full, message, r.trusted)
                except ScreenError as e:
                    # The message itself is out of the request's shape: held as
                    # suspect, never let through unscreened for it.
                    log.warning("not screened message=%s reason=%s level=suspect", mid, e)
                    r.verdict = NOT_SCREENED
                    return
                r.asked = True
                r.verdict = with_unreadable(await self.screen.check(request), r.full, message)

        async with anyio.create_task_group() as tg:
            for mid in batch:
                tg.start_soon(one, mid)
        return results, problems

    def _by_verdict(
        self, matches: dict[str, list[Message]]
    ) -> tuple[dict[str, list[Message]], dict[str, list[Held]], list[tuple[str, Held]], list[tuple[str, str]]]:
        """Splits matches by their message's screening: those that run now (no
        verdict needed, or one that lets them run), those waiting for the
        screen, those held for the person, and those quarantined (message id,
        rule id)."""
        ids = [m.id for msgs in matches.values() for m in msgs]
        outcomes, queued = self.store.outcomes(ids), self.store.in_queue(ids)
        runs: dict[str, list[Message]] = {}
        awaiting: dict[str, list[Held]] = {}
        review: list[tuple[str, Held]] = []
        quarantined: list[tuple[str, str]] = []
        for rule_id, msgs in matches.items():
            for m in msgs:
                o = outcomes.get(m.id)
                if o is None and m.id in queued:
                    awaiting.setdefault(rule_id, []).append(Held(m.id, m.sender, m.subject))
                elif o is not None and o.outcome == HOLD:
                    review.append((rule_id, Held(m.id, m.sender, m.subject)))
                elif o is not None and o.outcome == QUARANTINE:
                    quarantined.append((m.id, rule_id))
                else:
                    runs.setdefault(rule_id, []).append(m)
        return runs, awaiting, review, quarantined

    def _screen_health(self, successes: int, failures: int, now: int) -> list[dict[str, str]]:
        """One notice once every screening has failed for SCREEN_FAIL_NOTICE_SECONDS,
        and one when a screening works again after that notice."""
        store = self.store
        if successes:
            notified = store.get("screen_fail_notified") is not None
            if store.get("screen_failing_since") is not None or notified:
                store.set(screen_failing_since=None, screen_fail_notified=None)
            return [screen_up_notice()] if notified else []
        if not failures:
            return []
        since = store.get("screen_failing_since")
        if since is None:
            store.set(screen_failing_since=str(now))
            return []
        if store.get("screen_fail_notified") is None and now - int(since) >= SCREEN_FAIL_NOTICE_SECONDS:
            store.set(screen_fail_notified=str(now))
            return [screen_down_notice()]
        return []

    async def _send_screen_notice(self, payload: dict[str, str]) -> None:
        sent = await self.notifier.send(payload)
        # The tag and the outcome only: never a sender or a subject.
        log.info("screening notice tag=%s sent=%s", payload["tag"], sent)

    async def _check_quarantine(self, gmail: Gmail) -> None:
        """A few quarantine entries a poll, checked against Gmail: one Gmail
        deleted (Spam empties itself after 30 days) is no longer listed."""
        checked: list[str] = []
        for mid in self.store.quarantine_to_check(QUARANTINE_CHECKS_PER_POLL):
            try:
                labels = await gmail.labels_of(mid)
            except GoogleUnavailable:
                break
            if labels is None:
                self.store.forget_quarantined(mid)
                log.info("quarantine entry gone from Gmail message=%s", mid)
            else:
                checked.append(mid)
        if checked:
            self.store.quarantine_checked(checked)

    async def _notify(self, notice: NewSender) -> None:
        sent = await self.notifier.send(new_sender_notice(notice))
        # The rule id and the outcome only: never the sender's address.
        log.info("new-sender notice rule=%s set_aside=%s sent=%s", notice.rule_id, notice.set_aside, sent)
