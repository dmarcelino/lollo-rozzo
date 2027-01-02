"""The client of the mail screen (lollo-mail-screen), for the services that send it
email (Gmail triggers, Outlook). The shapes are lollo_common.mailscreen's.

Bodies pass through here in memory, on their way to the screen: nothing here stores
or logs them. Logs hold the caller's reference, a reason and a status only.

It needs httpx, which its callers install themselves: lollo-common does not depend
on it, so nothing else in the package may import this module.
"""

from __future__ import annotations

import logging

import anyio
import httpx

from .mailscreen import (
    CHECK_PATH,
    STATUS_PATH,
    ScreenError,
    ScreenRequest,
    Status,
    Verdict,
    parse_response,
    parse_status,
)

log = logging.getLogger("lollo_common.screenclient")

# The screen's answers are small; anything larger is not one.
MAX_RESPONSE = 64 * 1024
# One screen call; the service gives each email 20 seconds, the queue included.
SCREEN_TIMEOUT_SECONDS = 30.0
# A page's status call.
SCREEN_STATUS_TIMEOUT_SECONDS = 3.0


class ScreenClient:
    """One caller's client of the mail screen, with that caller's token (SCREEN_TOKEN).
    Neither call raises: any error, timeout or malformed answer is None, which
    callers read as "unscreened" (check) or "unknown" (status)."""

    def __init__(self, base_url: str, token: str, client: httpx.AsyncClient | None = None):
        self._url = base_url.rstrip("/")
        self._token = token
        # The screen is on the stack network: never through a proxy, never redirected.
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(SCREEN_TIMEOUT_SECONDS), follow_redirects=False, trust_env=False
        )

    def __repr__(self) -> str:
        return f"ScreenClient(url={self._url!r})"

    @property
    def available(self) -> bool:
        """Configured: a URL and a well-formed token (Settings.from_env checked it)."""
        return bool(self._url and self._token)

    def _headers(self) -> dict[str, str]:
        return {"authorization": f"Bearer {self._token}", "content-type": "application/json"}

    async def _call(self, method: str, path: str, timeout: float, body: bytes | None = None) -> object | None:
        """The JSON answer of a 200, or None."""
        try:
            with anyio.fail_after(timeout):
                resp = await self._client.request(
                    method, self._url + path, content=body, headers=self._headers(), timeout=timeout
                )
        except Exception as e:  # network, timeout, anything: never stops mail
            log.warning("screen %s failed error=%s", path, type(e).__name__)
            return None
        if resp.status_code != 200 or len(resp.content) > MAX_RESPONSE:
            log.warning("screen %s answered status=%s", path, resp.status_code)
            return None
        try:
            return resp.json()
        except ValueError:
            log.warning("screen %s answered something unreadable", path)
            return None

    async def check(self, request: ScreenRequest) -> Verdict | None:
        """The verdict for one email, or None (unscreened)."""
        if not self.available:
            return None
        try:
            body = request.fitted().to_body()
        except ScreenError:
            log.warning("screen request not sent message=%s reason=too large", request.caller_ref)
            return None
        answer = await self._call("POST", CHECK_PATH, SCREEN_TIMEOUT_SECONDS, body)
        if answer is None:
            return None
        try:
            ref, verdict = parse_response(answer)
        except ScreenError as e:
            log.warning("screen answer refused message=%s reason=%s", request.caller_ref, e)
            return None
        if ref != request.caller_ref:
            log.warning("screen answer refused message=%s reason=another message", request.caller_ref)
            return None
        return verdict

    async def status(self) -> Status | None:
        """Whether the screen has a model, or None when it can't be asked."""
        if not self.available:
            return None
        answer = await self._call("GET", STATUS_PATH, SCREEN_STATUS_TIMEOUT_SECONDS)
        if answer is None:
            return None
        try:
            return parse_status(answer)
        except ScreenError:
            return None
