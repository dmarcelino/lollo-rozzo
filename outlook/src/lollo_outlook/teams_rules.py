"""Which chats an agent may have, and who is in them (openspec teams-read-only, D5).

The one gate every Teams tool goes through, and the page's list of chats. A chat is given
only when all of this holds, checked anew each time:

1. its id has the form of a chat's (levels.is_chat_id), before anything is asked;
2. the person does not keep it private;
3. Graph gives it as a one-to-one, group or meeting chat;
4. every member is a user of the person's tenant without a guest role. A field that is
   missing or not known counts as someone from outside;
5. Microsoft's directory gives every member a sign-in name without #EXT#: an outside
   account that was added to the tenant can pass 4. No answer counts as from outside.

A chat that fails 4 or 5 is given when the person let agents read that one on the page, and
then only with every member read: the messages of the others would be missing.

Every refusal says the same, so that no agent learns whether a chat exists. Members are
kept for a few minutes, what the directory said of a person for a day, both in memory
only, and never the sign-in name itself.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from lollo_common.text import one_line

from .levels import Policy, is_chat_id
from .teams_client import NAMES_AT_ONCE, NotThere, TeamsClient, is_user_id, together
from .teams_pace import SlowDown, TeamsError
from .tokens import SessionStore

log = logging.getLogger("lollo_outlook.teams")

KINDS = {"oneonone": "one-to-one", "group": "group", "meeting": "meeting"}
MEMBERS_SECONDS = 300
NAMES_SECONDS = 86_400
MAX_KEPT_CHATS = 500
MAX_KEPT_PEOPLE = 5000
# A list of chats holds at most this many members of each: at this many, all are asked for.
LISTED_MEMBERS = 25
MAX_NAME = 120
MAX_TOPIC = 250
REFUSED = (
    "That chat can't be read. It does not exist, or it is one that is left out: a chat the user keeps private, one "
    "with someone from outside the organization that the user has not allowed on the Outlook page, or a channel."
)
# Why a chat is left out, for the person's own page and never for an agent.
OUTSIDE, UNKNOWN, OTHER_KIND, PRIVATE = "outside", "unknown", "kind", "private"


class Refused(Exception):
    """The person's settings, the rules or the arguments don't allow this call."""


@dataclass(frozen=True)
class Chat:
    """A chat an agent may have. `members` are names by lowercase user id. `others` are the
    names of members without one, whose messages can't be told to be theirs."""

    id: str
    kind: str
    topic: str
    members: dict[str, str]
    last: str = ""
    others: tuple[str, ...] = ()


@dataclass(frozen=True)
class _Facts:
    """What Graph said of a chat, before the directory was asked."""

    id: str
    kind: str
    topic: str
    members: tuple[tuple[str, str], ...]  # user id, name
    left_out: str  # OUTSIDE, UNKNOWN or OTHER_KIND, or ""
    whole: bool = True  # whether every member is here


@dataclass(frozen=True)
class Reviewed:
    """A chat as the person's page shows it: why agents can't have it, or "", or why they
    could not if the person had not allowed it (`allowed`)."""

    id: str
    topic: str
    names: tuple[str, ...]
    kind: str
    last: str
    why: str
    allowed: bool = False


def last_message(row: dict[str, Any]) -> str:
    preview = row.get("lastMessagePreview")
    when = preview.get("createdDateTime") if isinstance(preview, dict) else None
    return one_line(when, 40)


def _facts(row: dict[str, Any], members: list[dict[str, Any]], tid: str, whole: bool = True) -> _Facts:
    kind = KINDS.get(str(row.get("chatType") or "").lower(), "")
    people, outside = [], False
    for member in members:
        roles, user = member.get("roles"), member.get("userId")
        inside = (
            is_user_id(user)
            and str(member.get("tenantId") or "").lower() == tid.lower()
            and isinstance(roles, list)
            and all(isinstance(role, str) and role.lower() in ("owner", "member") for role in roles)
        )
        outside = outside or not inside
        name = one_line(member.get("displayName"), MAX_NAME) or "(no name)"
        people.append((str(user or "").lower(), name))
    left_out = OTHER_KIND if not kind else OUTSIDE if outside else "" if members else UNKNOWN
    return _Facts(str(row.get("id")), kind, one_line(row.get("topic"), MAX_TOPIC), tuple(people), left_out, whole)


class ChatRules:
    def __init__(
        self,
        client: TeamsClient,
        store: SessionStore,
        policy: Callable[[], Policy],
        clock: Callable[[], float] = time.monotonic,
    ):
        self._client = client
        self._store = store
        self._policy = policy
        self._clock = clock
        # By lowercase chat id and by lowercase user id, the oldest first: when it
        # expires, and what was found (for a person, whether they are from outside).
        self._chats: dict[str, tuple[float, _Facts]] = {}
        self._people: dict[str, tuple[float, bool]] = {}

    def clear(self) -> None:
        self._chats.clear()
        self._people.clear()

    # -- for the tools ----------------------------------------------------------

    async def chat(self, given: Any) -> Chat:
        """The chat an agent named, or Refused, with the same words whatever the reason."""
        if not is_chat_id(given) or self._policy().keeps_private(given):
            raise Refused(REFUSED)
        facts = self._kept(given)
        if facts is None:
            try:
                row = await self._client.chat(given)
            except NotThere:
                raise Refused(REFUSED) from None
            # Graph may take an id in another form: what it answers for is what counts.
            if str(row.get("id") or "").lower() != given.lower():
                raise Refused(REFUSED)
            facts = await self._read(row)
        await self._look_up([facts])
        # Asked again: the person may have marked it meanwhile.
        if not self._open(facts) or self._policy().keeps_private(given):
            raise Refused(REFUSED)
        return _chat(facts, "")

    async def allowed(self, rows: list[dict[str, Any]]) -> list[Chat | None]:
        """For each row of a list of chats, the chat, or None when an agent can't have it."""
        found = await self._all(rows)
        return [
            _chat(facts, last_message(row)) if facts is not None and self._open(facts) else None
            for facts, row in zip(found, rows, strict=True)
        ]

    # -- for the person's page ---------------------------------------------------

    async def review(self, rows: list[dict[str, Any]]) -> list[Reviewed]:
        """Every chat of a list, for the person."""
        out = []
        for facts, row in zip(await self._all(rows), rows, strict=True):
            chat = str(row.get("id") or "")
            if facts is None:  # private, or no chat at all: nothing was asked about it
                members = _rows(row.get("members"))
                facts = _facts(row, members, self._tid())
                why = PRIVATE if self._policy().keeps_private(chat) else OTHER_KIND
            else:
                why = self._why(facts)
            me = self._oid()
            names = tuple(name for person, name in facts.members if person != me)
            allowed = self._policy().allows_outside(chat)
            out.append(Reviewed(chat, facts.topic, names, facts.kind, last_message(row), why, allowed))
        return out

    # -- one place decides ---------------------------------------------------------

    def _tid(self) -> str:
        return self._store.session.tid if self._store.session else ""

    def _oid(self) -> str:
        return self._store.session.oid.lower() if self._store.session else ""

    def _open(self, facts: _Facts) -> bool:
        """Whether an agent may have this chat, once its members were looked up."""
        why = self._why(facts)
        if why in (OUTSIDE, UNKNOWN):
            return facts.whole and bool(facts.members) and self._policy().allows_outside(facts.id)
        return not why

    def _why(self, facts: _Facts) -> str:
        """Why an agent can't have this chat unless the person allowed it, or ""."""
        if facts.left_out:
            return facts.left_out
        said = [self._outside(person) for person, _ in facts.members]
        if True in said:
            return OUTSIDE
        return UNKNOWN if None in said else ""

    def _outside(self, person: str) -> bool | None:
        expires, outside = self._people.get(person, (0.0, None))
        return outside if expires > self._clock() else None

    def _kept(self, chat: str) -> _Facts | None:
        expires, facts = self._chats.get(chat.lower(), (0.0, None))
        if facts is None or expires <= self._clock():
            return None
        # Allowed since some of its members were read: now all of them are needed.
        return facts if facts.whole or not self._policy().allows_outside(chat) else None

    async def _all(self, rows: list[dict[str, Any]]) -> list[_Facts | None]:
        """What is known of each row's chat, its members looked up; None for one that is
        private or no chat, which nothing is asked about."""
        policy = self._policy()

        async def one(row: dict[str, Any]) -> _Facts | None:
            chat = row.get("id")
            if not is_chat_id(chat) or policy.keeps_private(chat):
                return None
            return await self._read(row)

        found = await together(*(one(row) for row in rows))
        await self._look_up([facts for facts in found if facts is not None])
        return found

    async def _read(self, row: dict[str, Any]) -> _Facts:
        """The chat's facts, all its members read when the row may not hold every one."""
        chat, members = str(row["id"]), _rows(row.get("members"))
        whole = 0 < len(members) < LISTED_MEMBERS
        facts = _facts(row, members, self._tid(), whole)
        # One person from outside is enough to leave a chat out: the others need not be known.
        # In one the person allowed, all are.
        if facts.kind and not whole and (facts.left_out != OUTSIDE or self._policy().allows_outside(chat)):
            kept = self._kept(chat)
            if kept is not None:
                return kept
            try:
                facts = _facts(row, await self._client.members(chat), self._tid())
            except SlowDown:
                raise
            except TeamsError:
                return _facts(row, [], self._tid())  # not known, and not kept
        _keep(self._chats, chat.lower(), (self._clock() + MEMBERS_SECONDS, facts), MAX_KEPT_CHATS)
        return facts

    async def _look_up(self, chats: Iterable[_Facts]) -> None:
        """Ask the directory for the members it was not asked for in the last day. One it
        gives no name for stays unknown, and is asked for again at the next call."""
        people = {person for facts in chats if not facts.left_out for person, _ in facts.members}
        missing = sorted(person for person in people if self._outside(person) is None)
        if not missing:
            return
        batches = [missing[at : at + NAMES_AT_ONCE] for at in range(0, len(missing), NAMES_AT_ONCE)]

        async def ask(batch: list[str]) -> None:
            try:
                answer = await self._client.sign_in_names(batch)
            except SlowDown:
                raise
            except TeamsError as error:
                log.info("the directory did not answer for %d people (%s)", len(batch), type(error).__name__)
                return
            # Kept as each comes: when a later one fails, the next call asks for less.
            for person, name in answer.items():
                if person in people and name.strip():
                    known = (self._clock() + NAMES_SECONDS, "#EXT#" in name.upper())
                    _keep(self._people, person, known, MAX_KEPT_PEOPLE)

        await together(*(ask(batch) for batch in batches))


def _chat(facts: _Facts, last: str) -> Chat:
    others = tuple(name for person, name in facts.members if not person)
    return Chat(facts.id, facts.kind, facts.topic, {person: name for person, name in facts.members if person}, last, others)


def _rows(value: Any) -> list[dict[str, Any]]:
    """The members of a row; a member that is no object counts, as one that is not known."""
    return [row if isinstance(row, dict) else {} for row in value] if isinstance(value, list) else []


def _keep[T](kept: dict[str, T], key: str, value: T, most: int) -> None:
    kept.pop(key, None)
    while len(kept) >= most:
        del kept[next(iter(kept))]
    kept[key] = value
