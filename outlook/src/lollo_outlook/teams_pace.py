"""How fast Microsoft is asked for Teams, and the pauses it asks for (openspec
teams-request-pacing).

One TeamsPace for the service. teams_client.py, teams_search.py and teams_writer.py await
`turn` right before each request, and call `pause` when the answer is a 429 or 503. However
many calls agents make, at most one request in any second goes out for one chat, which is
Microsoft's limit for messages, and at most A_SECOND for all of Teams. During a pause nothing
goes out to the service that asked for it: Microsoft counts what it refuses too.

It is kept in memory only. Its log line holds the service, the wait and a count.
"""

from __future__ import annotations

import asyncio
import logging
import math
import re
import time
from collections import deque
from collections.abc import Awaitable, Callable

log = logging.getLogger("lollo_outlook.teams")

# The two services, as an agent and the log read them. Each has limits, and so pauses, of its own.
GRAPH, SEARCH = "Teams", "Microsoft's search"
A_SECOND = 4
COUNTED_SECONDS = 60
# When Microsoft doesn't say how long to wait, and the most that is taken from it.
UNSAID_SECONDS = 60
MAX_WAIT_SECONDS = 86_400


class TeamsError(Exception):
    """An answer that is not what was asked for; the message is for the agent."""


class SlowDown(TeamsError):
    pass


class TeamsPace:
    def __init__(self, clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], Awaitable[None]] = asyncio.sleep):
        self._clock = clock
        self._sleep = sleep
        # The requests of the last minute, the oldest first: when, and to which service.
        self._sent: deque[tuple[float, str]] = deque()
        # When each chat was last asked for, while that still counts.
        self._chats: dict[str, float] = {}
        self._until: dict[str, float] = {}

    def check(self, *services: str) -> None:
        """Raises SlowDown while one of these services (or any, when none is named) is paused."""
        for service in services or (GRAPH, SEARCH):
            left = self._until.get(service, 0.0) - self._clock()
            if left > 0:
                raise SlowDown(
                    f"{service} asked for a pause, and is asked nothing until it is over; try again in {math.ceil(left)} seconds"
                )

    async def turn(self, service: str, chat: str = "") -> None:
        """Returns when a request may go out, and counts it: it has to be sent right after.
        `chat` is what it asks for, if that is one chat."""
        while True:
            self.check(service)
            now = self._clock()
            free = self._chats[chat] + 1 if chat in self._chats else now
            if len(self._sent) >= A_SECOND:
                free = max(free, self._sent[-A_SECOND][0] + 1)
            if free <= now:
                break
            await self._sleep(free - now)
        self._sent.append((now, service))
        self._forget(now)
        if chat:
            self._chats[chat] = now

    def pause(self, service: str, retry_after: str) -> SlowDown:
        """Microsoft answered 429 or 503 with this Retry-After. Gives the error for the agent."""
        now, seconds = self._clock(), _seconds(retry_after) or UNSAID_SECONDS
        self._forget(now)
        self._until[service] = max(self._until.get(service, 0.0), now + seconds)
        count = sum(asked == service for _, asked in self._sent)
        log.info("%s asked for a pause of %d seconds; its requests in the last minute: %d", service, seconds, count)
        return SlowDown(f"{service} asks to slow down; {wait(retry_after)}")

    def _forget(self, now: float) -> None:
        while self._sent and self._sent[0][0] <= now - COUNTED_SECONDS:
            self._sent.popleft()
        self._chats = {chat: at for chat, at in self._chats.items() if at + 1 > now}


def _seconds(retry_after: str) -> int:
    """The wait Microsoft gave, or 0 when it gave none that can be read."""
    return min(int(retry_after), MAX_WAIT_SECONDS) if re.fullmatch(r"[0-9]{1,6}", retry_after.strip()) else 0


def wait(retry_after: str) -> str:
    seconds = _seconds(retry_after)
    return f"try again in {seconds} seconds" if seconds else "try again in a minute"
