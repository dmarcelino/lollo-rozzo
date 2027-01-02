"""The cursors a mail list or search, or a SharePoint search, gives for its next page
(openspec outlook-mail-cursor-paging, sharepoint-read-only D8).

Outlook answers a page with a link to the next one, which holds the query, the range
and the mailbox. An agent gets a random id instead, and the link stays here: in memory
only, for an hour at most, never logged. A cursor continues the call it came from, for
the tool, the connection and the screening switch it was made with. SharePoint has no
link: its next page is a row to start from, kept here so that no agent chooses one.
"""

from __future__ import annotations

import json
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

# An agent's turn with an approval in it fits in an hour.
KEEP_SECONDS = 3600
MAX_CURSORS = 200


def answer_size(row: dict[str, Any]) -> int:
    """How much of an answer's text one row of its list takes, counted as Lettuce counts
    it: indented JSON, in UTF-16 units."""
    text = json.dumps({"rows": [row]}, ensure_ascii=False, indent=2)
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


@dataclass(frozen=True)
class Page:
    """The next page of a list or search. What it was asked for stays out of its repr,
    so that no log or traceback can show it."""

    link: str = field(repr=False)
    tool: str
    connection: int
    # Whether the link asks for the transport headers, as it does with screening on.
    headers: bool
    # The first call's arguments, as the tool read them.
    call: dict[str, Any] = field(repr=False)
    # The links followed to get here.
    followed: frozenset[str] = field(default=frozenset(), repr=False)
    # SharePoint, and a search in Teams: the row to go on from, instead of a link.
    start: int = 0


class PageStore:
    def __init__(self, clock: Callable[[], float] = time.time):
        self._clock = clock
        # By cursor, the oldest first: when it expires, and the page.
        self._kept: dict[str, tuple[float, Page]] = {}
        # Counts clear(), so that a call under way during one keeps nothing after it.
        self.clears = 0

    def __len__(self) -> int:
        return len(self._kept)

    def keep(self, page: Page, clears: int) -> str:
        """A cursor for `page`. `clears` is the count when the call that got it began: if
        it has changed, the page is not kept, and its cursor is refused like any other
        that no longer holds."""
        cursor = secrets.token_urlsafe(16)
        self._drop_expired()
        if clears == self.clears:
            while len(self._kept) >= MAX_CURSORS:
                del self._kept[next(iter(self._kept))]
            self._kept[cursor] = (self._clock() + KEEP_SECONDS, page)
        return cursor

    def find(self, cursor: str, tool: str, connection: int, headers: bool) -> Page | None:
        """The page a cursor stands for, as often as it is asked for; None, without a
        reason, when it doesn't hold for this tool, connection and headers choice."""
        self._drop_expired()
        _, page = self._kept.get(cursor, (0.0, None))
        if page is None or (page.tool, page.connection, page.headers) != (tool, connection, headers):
            return None
        return page

    def clear(self) -> None:
        self.clears += 1
        self._kept.clear()

    def _drop_expired(self) -> None:
        now = self._clock()
        for cursor in [c for c, (expires, _) in self._kept.items() if expires <= now]:
            del self._kept[cursor]
