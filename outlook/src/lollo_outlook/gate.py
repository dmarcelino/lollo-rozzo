"""The one way from an Outlook item to what an agent may have (openspec
screen-outlook-mail, D2-D8). Every tool that returns a subject, text or an
attachment, or makes a draft from a message, goes through here.

With screening off, a view is the item's visible text (screening.py), and nothing is
sent anywhere. With it on, the mail screen (lollo-mail-screen) judges the item first,
and a stranger's flagged item is withheld until the person releases it on the page.
This is detection, never a boundary: an email written to pass the checks passes.

- What was decided is kept by content, not by id: a moved message has a new id and
  the same key, so a move neither releases a message nor loses a release.
- A read waits for its verdict; a list waits a while and then says `pending` for the
  rest, whose screening goes on.
- The same content is screened once, however many calls ask for it.

Logs hold the start of a key, a level and codes: never a sender, a subject or text.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Iterable
from contextlib import AsyncExitStack
from dataclasses import dataclass, field, replace
from typing import Any

import httpx
from anyio import to_thread
from lollo_common.mailscreen import (
    MAX_SUBJECT,
    NOT_SCREENED,
    UNSCREENED,
    Attachment,
    Finding,
    Level,
    Part,
    ScreenRequest,
    Verdict,
    reading,
)
from lollo_common.screenclient import SCREEN_TIMEOUT_SECONDS, ScreenClient
from lollo_common.text import one_line

from .outlook_client import OutlookClient, OutlookError, renewal_seconds
from .screening import (
    NO_TEXT,
    Readable,
    address,
    event_request,
    location,
    message_request,
    page_request,
    read_reply_to,
    readable,
    task_request,
)
from .screenstore import ScreenStore, Withheld
from .senders import is_own, is_trusted, is_verified
from .tokens import LostAccess

log = logging.getLogger("lollo_outlook.gate")

# Requests to the screen at once: as many as its judge takes, so ours don't spend the
# judge's 20 seconds in its queue. Lists leave one free, so a read never waits for them.
SCREEN_AT_ONCE = 4
LISTS_AT_ONCE = 3
# Requests a list makes to Outlook of its own at once. Exchange takes about four for one
# mailbox and refuses the rest, so one is left for the other tools.
LIST_OUTLOOK_AT_ONCE = 3
# A read waits this long in all, then gets the text `unscreened`.
READ_WAIT_SECONDS = SCREEN_TIMEOUT_SECONDS
# A list waits this long in all; Lettuce's MCP bridge ends a tool call after 120 s.
LIST_WAIT_SECONDS = 60.0
# Items waiting for the screen. Past it a list's items stay `pending` unasked.
MAX_WAITING = 200
# An answer without the judge, or none, is used again by lists for this long.
INCOMPLETE_SECONDS = 300.0
MAX_INCOMPLETE = 1000

PENDING = "pending"
TASK_NOTE = "Made from a flagged email: read the message itself for its subject and text."
PENDING_NOTE = "Still being screened. List again in a minute, or read the message."


class Withholding(Exception):
    """A tool asked for something of a withheld item; `fields` is the answer."""

    def __init__(self, fields: dict[str, Any]):
        super().__init__("withheld")
        self.fields = fields


class _Busy(Exception):
    """No verdict in a list's time: too many items wait, or this one still does."""


@dataclass(frozen=True)
class View:
    """One item as an agent may have it.

    - text: what a reader would see, or None when the item is withheld or pending;
    - sender: the sender's or organizer's address, the only words of a withheld one;
    - screen: the fields a tool adds about the screening; none with it off;
    - attachments: the files whose name and type were screened with it, or None with
      screening off, when every name may be given.
    """

    text: Readable | None
    sender: str = ""
    screen: dict[str, Any] = field(default_factory=dict)
    attachments: frozenset[Attachment] | None = None


@dataclass(frozen=True)
class _Item:
    """An item ready to be judged. request is None when the item makes one impossible."""

    kind: str
    mailbox: str
    sender: str
    date: str
    subject: str
    place: str
    key: str
    trusted: bool
    request: ScreenRequest | None
    account: str | None
    # Reply-to addresses that can't be read, so the request doesn't hold them.
    unread: tuple[str, ...] = ()

    @property
    def verdict_key(self) -> str:
        # The level depends on whether the own part is the person's.
        return f"{self.key}{'+' if self.trusted else '-'}"


class _Job:
    """One screening: its result, which every call asking for the same content awaits."""

    def __init__(self, request: ScreenRequest):
        self.request = request
        self.result: asyncio.Future[Verdict | None] = asyncio.get_running_loop().create_future()
        self.task: asyncio.Task[None] | None = None
        self.started = False


class Gate:
    def __init__(
        self,
        client: OutlookClient,
        screen: ScreenClient,
        store: ScreenStore,
        account: Callable[[], str | None],
        allowed_users: Iterable[str],
        page: str,
        now: Callable[[], float] = time.time,
        read_wait: float = READ_WAIT_SECONDS,
        list_wait: float = LIST_WAIT_SECONDS,
    ):
        self._client = client
        self._screen = screen
        self._store = store
        self._account = account
        self._allowed = frozenset(allowed_users)
        self._page = page
        self._now = now
        self._read_wait = read_wait
        self._list_wait = list_wait
        self._any = asyncio.Semaphore(SCREEN_AT_ONCE)
        self._lists = asyncio.Semaphore(LISTS_AT_ONCE)
        self._outlook = asyncio.Semaphore(LIST_OUTLOOK_AT_ONCE)
        self._jobs: dict[str, _Job] = {}
        self._incomplete: OrderedDict[str, tuple[float, Verdict | None]] = OrderedDict()
        self._background: set[asyncio.Task[Any]] = set()

    @property
    def on(self) -> bool:
        return self._store.enabled

    # -- messages ---------------------------------------------------------

    async def read_message(self, message_id: str, mailbox: str | None = None) -> tuple[dict[str, Any], View] | None:
        """A message and its view, or None when Outlook has none."""
        on = self.on  # as it was when the headers were asked for, or not
        message = await self._client.get_message(message_id, mailbox, headers=on)
        if not isinstance(message, dict):
            return None
        if not on:
            return message, await _plain(message, message_request, _no_place)
        item, verdict = await self._judge_message(message, mailbox)
        return message, await self._view(item, verdict)

    async def open_message(self, message_id: str, mailbox: str | None = None) -> View:
        """The view of a message a tool is about to use; Withholding when an agent may
        not have it. With screening off it asks Outlook nothing."""
        if not self.on:
            return View(Readable())
        found = await self.read_message(message_id, mailbox)
        if found is None:
            raise OutlookError(404, "message not found")
        message, view = found
        if view.text is None:
            raise Withholding({"id": message.get("id"), "from": view.sender or None, **view.screen})
        return view

    async def view_messages(
        self, messages: list[dict[str, Any]], mailbox: str | None = None, on: bool = True
    ) -> list[View]:
        """The views of a list's messages, in its order, within the list's time. `on`
        is the switch as it was when Outlook was asked for them, with headers or without."""
        if not on:
            return [await _plain(m, message_request, _no_place) for m in messages]
        return await self._view_all(messages, lambda m, until: self._judge_message(m, mailbox, until), _message_sender)

    async def _judge_message(
        self, message: dict[str, Any], mailbox: str | None, until: float | None = None
    ) -> tuple[_Item, Verdict | None]:
        account, listed = self._account(), self._store.trusted()
        message_id = str(message.get("id"))
        files: list[dict[str, Any]] = []
        # is_own takes the lack of delivery headers for the person's own sent copy. A
        # list may just have left them out, so then the message itself is asked for.
        bare = (
            until is not None
            and not message.get("internetMessageHeaders")
            and message.get("isDraft") is not True
            and bool(account)
            and _message_sender(message) == (account or "").lower()
        )
        if bare or message.get("hasAttachments"):
            async with AsyncExitStack() as held:
                if until is not None:
                    await held.enter_async_context(self._outlook)
                    if _left(until) <= 0:
                        raise _Busy
                if bare:
                    full = await self._client.get_message(message_id, mailbox, headers=True)
                    if not isinstance(full, dict):
                        raise OutlookError(404, "message not found")
                    message = {**message, "internetMessageHeaders": full.get("internetMessageHeaders")}
                if message.get("hasAttachments"):
                    files = await self._client.attachment_names(message_id, mailbox)

        def prepare() -> _Item:
            own = is_own(message, account)
            trusted = is_trusted(message, account, self._allowed, listed)
            request = message_request(message, files, verified=own or is_verified(message), trusted=trusted)
            date = message.get("receivedDateTime")
            sender = _message_sender(message)
            _, unread = read_reply_to(message.get("replyTo"), sender)
            return _item("message", message, request, mailbox or "", sender, date, trusted, account, unread=unread)

        return await self._judge(await to_thread.run_sync(prepare), until)

    # -- events -----------------------------------------------------------

    async def view_event(self, event: dict[str, Any]) -> View:
        if not self._screened_event(event):
            return await _plain(event, event_request, location)
        return await self._view(*await self._judge_event(event))

    async def view_events(self, events: list[dict[str, Any]]) -> list[View]:
        # Asked once: the person may turn the switch while this runs.
        screened = [self._screened_event(e) for e in events]
        views = iter(
            await self._view_all([e for e, s in zip(events, screened, strict=True) if s], self._judge_event, _organizer)
        )
        return [
            next(views) if s else await _plain(e, event_request, location)
            for e, s in zip(events, screened, strict=True)
        ]

    def busy_subject(self, event: dict[str, Any]) -> str:
        """The subject of a busy block: none for an event that would be screened."""
        return "" if self._screened_event(event) else one_line(event.get("subject"), MAX_SUBJECT)

    def _screened_event(self, event: dict[str, Any]) -> bool:
        return self.on and event.get("isOrganizer") is not True

    async def _judge_event(self, event: dict[str, Any], until: float | None = None) -> tuple[_Item, Verdict | None]:
        account = self._account()

        def prepare() -> _Item:
            start = event.get("start")
            date = start.get("dateTime") if isinstance(start, dict) else None
            request, place = event_request(event), location(event)
            return _item("event", event, request, "", _organizer(event), date, False, account, place)

        return await self._judge(await to_thread.run_sync(prepare), until)

    # -- tasks ------------------------------------------------------------

    async def has_mail_text(self, list_id: str) -> bool:
        """Whether a task list's titles and text may come from an email: the list
        Outlook fills from flagged mail, where a withheld subject would come out (D9).
        A list this account doesn't name is taken for one. False with screening off."""
        if not self.on:
            return False
        for item in await self._client.all_task_lists():
            if item.get("id") == list_id:
                return item.get("wellknownListName") not in ("none", "defaultList")
        return True

    async def view_task(self, task: dict[str, Any], from_mail: bool) -> View:
        if from_mail:
            return View(None, "", {"taskNote": TASK_NOTE})
        return await _plain(task, task_request, _no_place)

    # -- SharePoint pages -------------------------------------------------

    async def view_page(self, title: str, text: str, path: str, label: str, date: str) -> View:
        """One part of a page, judged as a stranger's: nothing in SharePoint's answer
        makes an author trusted. `text` is what a reader sees of it (sharepoint_pages.py),
        so the screen reads exactly what the agent gets. The person's list names the page
        by its title, `label` (which part) and path."""
        read = Readable(subject=title, own=text, note="" if text else NO_TEXT)
        if not self.on:
            return View(read)
        request = page_request(title, text)
        raw = {"subject": title, "body": text}
        item = _item("page", raw, request, path, "", date, False, self._account())
        view = await self._view(*await self._judge(replace(item, subject=f"{item.subject}{label}"), None))
        return view if view.text is None else replace(view, text=read)

    # -- from a verdict to a view -----------------------------------------

    async def _view_all(
        self,
        items: list[dict[str, Any]],
        judge: Callable[[dict[str, Any], float], Awaitable[tuple[_Item, Verdict | None]]],
        sender: Callable[[dict[str, Any]], str],
    ) -> list[View]:
        # A renewal earlier in this tool call took part of the bridge's 120 s.
        wait = max(0.0, self._list_wait - renewal_seconds())
        until = asyncio.get_running_loop().time() + wait
        tasks = [self._spawn(judge(item, until)) for item in items]
        if tasks:
            await asyncio.wait(tasks, timeout=wait)
        views = []
        for item, task in zip(items, tasks, strict=True):
            if task.cancelled():
                raise LostAccess("the connection changed")
            try:
                # Out of time: its screening goes on, and the next call finds its verdict.
                judged = task.result() if task.done() else None
            except (_Busy, OutlookError, httpx.HTTPError):
                judged = None
            if judged is None:
                views.append(View(None, sender(item), {"screen": PENDING, "screenNote": PENDING_NOTE}))
            else:
                views.append(await self._view(*judged))
        return views

    async def _view(self, item: _Item, verdict: Verdict | None) -> View:
        if item.account != self._account():
            raise LostAccess("another account was connected")
        released = self._store.released(item.key)
        if verdict is not None:
            verdict = _with_unreadable(verdict, item)
        got = reading(verdict, item.trusted, released)
        if got.level == UNSCREENED and not item.trusted and not released:
            # No answer now takes nothing back: what was withheld waits for the person.
            if (earlier := self._store.withheld_verdict(item.key)) is not None:
                verdict, got = earlier, reading(earlier, False, False)
        out: dict[str, Any] = {"screen": str(got.level)}
        flagged = got.level not in (UNSCREENED, Level.CLEAN)
        if flagged and verdict is not None:
            out["codes"] = [finding.tag() for finding in verdict.findings]
        if got.withhold and verdict is not None:
            self._store.withhold(
                Withheld(item.key, item.kind, item.mailbox, item.sender, item.date, item.subject, verdict)
            )
            out["withheld"] = f"Withheld as a possible attack. Only the user can release it, at {self._page}"
            return View(None, item.sender, out)
        if flagged and released and not item.trusted:
            out["released"] = True
        if not released:
            self._store.not_withheld(item.key)
        if got.level == UNSCREENED:
            self._store.count_unscreened(item.key)
        text = await to_thread.run_sync(lambda: readable(item.request, item.place))
        return View(text, item.sender, out, frozenset(item.request.attachments if item.request else ()))

    # -- asking the screen ------------------------------------------------

    async def _judge(self, item: _Item, until: float | None) -> tuple[_Item, Verdict | None]:
        """The item and its verdict: the stored one, or the screen's answer. None is
        "unscreened". `until` is when a list must answer: past it _Busy, while the
        screening goes on. None is a read, which goes before the lists."""
        urgent = until is None
        if item.account != self._account():
            raise LostAccess("the connection changed")
        if item.request is None:
            log.warning("no request could be made item=%s", item.key[:32])
            return item, NOT_SCREENED
        key = item.verdict_key
        if (stored := self._store.verdict(key)) is not None:
            return item, stored
        if not self.on:
            return item, None  # turned off since the call began: nothing more is sent
        # A read asks again, so that the text is screened once the model is back.
        if not urgent and key in self._incomplete:
            at, verdict = self._incomplete[key]
            if self._now() - at < INCOMPLETE_SECONDS:
                return item, verdict
        job = self._jobs.get(key)
        if job is None:
            if not urgent and len(self._jobs) >= MAX_WAITING:
                raise _Busy
            job = self._jobs[key] = _Job(item.request)
            job.task = self._spawn(self._run(key, job, urgent))
        elif urgent and not job.started and job.task is not None:
            # A list put it at the end of the line; a read takes it out.
            job.task.cancel()
            job.task = self._spawn(self._run(key, job, urgent))
        done, _ = await asyncio.wait({job.result}, timeout=max(0.0, self._read_wait - renewal_seconds()) if until is None else max(0.0, _left(until)))
        if not done and not urgent:
            raise _Busy
        return item, job.result.result() if done else None

    async def _run(self, key: str, job: _Job, urgent: bool) -> None:
        async with AsyncExitStack() as held:
            if not urgent:
                await held.enter_async_context(self._lists)
            await held.enter_async_context(self._any)
            job.started = True
            verdict = await self._screen.check(job.request)
        if self._jobs.get(key) is not job:
            return  # another account was connected meanwhile
        del self._jobs[key]
        job.result.set_result(verdict)
        if verdict is not None and verdict.complete:
            self._store.save_verdict(key, verdict)
            self._incomplete.pop(key, None)
        else:
            self._incomplete[key] = (self._now(), verdict)
            self._incomplete.move_to_end(key)
            while len(self._incomplete) > MAX_INCOMPLETE:
                self._incomplete.popitem(last=False)
        codes = ",".join(f.tag() for f in verdict.findings) if verdict else ""
        level = reading(verdict, True, False).level
        log.info("screened item=%s level=%s codes=%s", job.request.caller_ref, level, codes or "-")

    def _spawn(self, work: Awaitable[Any]) -> asyncio.Task[Any]:
        """A task that may outlive the call that started it."""
        task = asyncio.ensure_future(work)
        self._background.add(task)
        task.add_done_callback(self._finished)
        return task

    def _finished(self, task: asyncio.Task[Any]) -> None:
        self._background.discard(task)
        if not task.cancelled() and (error := task.exception()) is not None:
            if not isinstance(error, (_Busy, OutlookError, LostAccess, httpx.HTTPError)):
                log.error("screening failed error=%s", type(error).__name__)

    # -- the account and the end ------------------------------------------

    def use_account(self, account: str) -> None:
        """Another account: nothing of the earlier one stays, or arrives late."""
        if self._store.use_account(account):
            self._stop("another account was connected")
            self._incomplete.clear()

    def end_screening(self) -> None:
        """The person turned screening off: nothing queued goes to the model any more,
        and the calls that wait get their items as they would with the switch off."""
        for job in self._jobs.values():
            if not job.result.done():
                job.result.set_result(None)
            if job.task is not None:
                job.task.cancel()
        self._jobs.clear()

    def disconnect(self) -> None:
        self._stop("disconnected")

    def _stop(self, reason: str) -> None:
        for job in self._jobs.values():
            if not job.result.done():
                job.result.set_exception(LostAccess(reason))
                job.result.exception()  # seen, also when no call is waiting
        self._jobs.clear()
        for task in self._background:
            task.cancel()

    async def aclose(self) -> None:
        tasks = list(self._background)
        self._stop("the service is stopping")
        await asyncio.gather(*tasks, return_exceptions=True)


# ── helpers ──────────────────────────────────────────────────────────────────


def _with_unreadable(verdict: Verdict, item: _Item) -> Verdict:
    """The screen's verdict, with the codes it can't give because it was not told of an
    address that can't be read. They are weak codes, so they make a clean verdict suspect
    and never high, as the screen's own would."""
    codes = []
    if item.unread:
        codes.append(Finding("reply_to_differs", Part.OWN))
    if item.kind == "message" and not item.sender and not item.trusted:
        codes.append(Finding("sender_unverified", Part.OWN))
    if not codes:
        return verdict
    level = Level.SUSPECT if verdict.level is Level.CLEAN else verdict.level
    return replace(verdict, level=level, findings=(*verdict.findings, *codes))


def _left(until: float) -> float:
    return until - asyncio.get_running_loop().time()


def _no_place(_: dict[str, Any]) -> str:
    return ""


def _message_sender(message: dict[str, Any]) -> str:
    return address(message.get("from") or message.get("sender"))


def _organizer(event: dict[str, Any]) -> str:
    return address(event.get("organizer"))


async def _plain(
    item: dict[str, Any],
    request: Callable[[dict[str, Any]], ScreenRequest | None],
    place: Callable[[dict[str, Any]], str],
) -> View:
    """The view of an item that isn't screened: its visible text. Reading long markup
    takes tens of milliseconds, so never on the event loop."""
    return View(await to_thread.run_sync(lambda: readable(request(item), place(item))))


def _item(
    kind: str,
    raw: dict[str, Any],
    request: ScreenRequest | None,
    mailbox: str,
    sender: str,
    date: Any,
    trusted: bool,
    account: str | None,
    place: str = "",
    unread: tuple[str, ...] = (),
) -> _Item:
    key = content_key(request, raw, unread, page=kind == "page")
    if request is not None:
        request = replace(request, caller_ref=key[:32])
    return _Item(
        kind=kind,
        mailbox=mailbox,
        sender=sender,
        date=date if isinstance(date, str) else "",
        subject=one_line(request.subject if request else raw.get("subject"), MAX_SUBJECT),
        place=place,
        key=key,
        trusted=trusted,
        request=request,
        account=account,
        unread=unread,
    )


def content_key(
    request: ScreenRequest | None, raw: dict[str, Any], unread: tuple[str, ...] = (), page: bool = False
) -> str:
    """The SHA-256 of what the screen is asked about, whoever asks and whatever the
    item's id: sender, its check, subject, bodies, attachments. Of the raw fields when
    no request could be made. With the reply-to addresses that can't be read, so that a
    release covers only those the message had. A SharePoint page's differs from that of
    an email with the same text, so releasing one never releases the other."""
    if request is None:
        content: Any = [raw.get(name) for name in ("from", "organizer", "subject", "body")]
    else:
        content = request.to_json()
        del content["caller_ref"], content["own_part_trusted"]
    if unread:
        content = [content, unread]
    if page:
        content = [content, "page"]
    return hashlib.sha256(json.dumps(content, sort_keys=True, default=str).encode()).hexdigest()
