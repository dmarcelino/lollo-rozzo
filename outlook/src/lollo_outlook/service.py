"""The façade the app and the MCP tools share: the connected session, the stored
policy, and the Outlook client. Policy is enforced in mcp_tools.py, which holds the
per-tool level and recipient rules; this module holds state and persists it."""

from __future__ import annotations

import ipaddress
import json
import logging
import os
from typing import Any

from lollo_common.screenclient import ScreenClient

from .config import PREFIX, SIGNIN_HOST, Settings
from .gate import Gate
from .guard import SigninNetwork
from .levels import Policy, apply_update, parse_policy, policy_to_json, serving
from .outlook_client import OutlookClient
from .paging import PageStore
from .recipients import AllowedRecipients
from .screenstore import ScreenStore
from .signin import SIGN_IN_AGAIN, Signin
from .signinhosts import SigninHosts
from .signinproxy import SigninProxy
from .tokens import Session, SessionStore

log = logging.getLogger("lollo_outlook.service")

# How the last sign-in ended, as the page says it. Another outcome is the sign-in's
# own message (signin.py), shown as it is.
OUTCOMES = {
    "": "",
    "connected": "",
    "cancelled": "",
    "timeout": "The sign-in ended after 10 minutes without reaching Outlook. Sign in again to try once more.",
}


class Service:
    def __init__(self, settings: Settings, http: Any | None = None, screen: ScreenClient | None = None):
        self._settings = settings
        self.store = SessionStore(settings)
        self.client = OutlookClient(settings, self.store, http)
        # The next pages of mail lists and searches, by the cursor an agent has.
        self.pages = PageStore()
        self._policy = self._load_policy()
        self.screen = screen or ScreenClient(settings.screen_url, settings.screen_token)
        self.screening = ScreenStore(settings.screening_path)
        self.gate = Gate(
            self.client,
            self.screen,
            self.screening,
            lambda: self.store.account,
            settings.allowed_users,
            f"{settings.public_origin}{PREFIX}/#withheld",
        )
        if self.store.account:
            self.gate.use_account(self.store.account)
        # The sign-in browser: its network, its proxy, the hosts it may reach, and
        # the sign-in and renewal that drive it.
        explicit = ipaddress.ip_network(settings.signin_network, strict=False) if settings.signin_network else None
        self.signin_network = SigninNetwork(explicit, SIGNIN_HOST)
        self.hosts = SigninHosts(settings.hosts_path)
        self.proxy = SigninProxy(self.signin_network, self.hosts)
        self.signin = Signin(settings.signin_url, settings.signin_secret, self.store, self.hosts, self.connect)
        self.client.use_renewer(self.signin.renew)

    async def start(self) -> None:
        """What runs beside the app: the sign-in browser's proxy."""
        await self.proxy.start(port=self._settings.proxy_port)

    # -- policy -----------------------------------------------------------

    def _load_policy(self) -> Policy:
        try:
            with open(self._settings.policy_path, encoding="utf-8") as handle:
                return parse_policy(json.load(handle))
        except FileNotFoundError:
            return Policy()
        except (OSError, ValueError) as error:
            log.warning("policy file unreadable (%s); starting with none", type(error).__name__)
            return Policy()

    def _save_policy(self, policy: Policy) -> None:
        tmp = f"{self._settings.policy_path}.tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(policy_to_json(policy), handle, indent=2)
        os.replace(tmp, self._settings.policy_path)

    @property
    def policy(self) -> Policy:
        return self._policy

    def update_policy(self, body: Any) -> Policy:
        self._policy = apply_update(self._policy, body)
        self._save_policy(self._policy)
        return self._policy

    def allowed_recipients(self) -> AllowedRecipients:
        """The guard for sends and invitations: the list plus the connected account."""
        return AllowedRecipients(self._policy.allowed_recipients, self.store.account)

    # -- session ----------------------------------------------------------

    def connect(self, session: Session) -> None:
        """Keep the session a sign-in on the page ended with (signin.py)."""
        self.store.set(session)
        self.pages.clear()
        self.gate.use_account(session.account)

    async def disconnect(self) -> None:
        """Delete the sign-in, and end a sign-in or renewal under way."""
        await self.signin.stop()
        self.store.disconnect()
        self.pages.clear()
        self.gate.disconnect()

    # -- screening --------------------------------------------------------

    def set_screening(self, on: bool) -> None:
        if on != self.screening.enabled:
            self.pages.clear()  # their links ask for the headers, or don't, as it was before
        self.screening.set_enabled(on)
        if not on:
            self.gate.end_screening()

    def status(self) -> dict[str, Any]:
        """What the /outlook/ page shows: connection and policy, never the token."""
        session = self.store.session
        return {
            "connected": session is not None,
            "account": session.account if session else None,
            "serving": session is not None and serving(self._policy),
            "signin": {
                "available": self.signin.available,
                "signing_in": self.signin.signing_in,
                "message": self._signin_message(),
                "refused": self.hosts.refused(),
                "allowed": self.hosts.allowed(),
            },
            "policy": policy_to_json(self._policy),
        }

    def _signin_message(self) -> str:
        """How the last sign-in ended, or that the kept sign-in can't renew the token."""
        if self.store.session is not None and self.signin.expired == self.store.connection:
            return SIGN_IN_AGAIN
        return OUTCOMES.get(self.signin.outcome, self.signin.outcome)

    async def aclose(self) -> None:
        await self.signin.stop()
        await self.proxy.close()
        await self.gate.aclose()
        await self.client.aclose()
        self.screening.close()
