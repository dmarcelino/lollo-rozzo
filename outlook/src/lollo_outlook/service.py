"""The façade the app and the MCP tools share: the connected session, the stored
policy, and the Outlook client. Policy is enforced in mcp_tools.py, which holds the
per-tool level and recipient rules; this module holds state and persists it."""

from __future__ import annotations

import ipaddress
import json
import logging
import os
from collections import OrderedDict
from typing import Any

from lollo_common.screenclient import ScreenClient

from .config import PREFIX, SIGNIN_HOST, Settings
from .gate import Gate
from .guard import SigninNetwork
from .levels import SHAREPOINT, Policy, apply_update, parse_policy, policy_to_json, serving, site_entry
from .outlook_client import OutlookClient
from .paging import PageStore
from .recipients import AllowedRecipients
from .screenstore import ScreenStore
from .sharepoint_client import SharepointClient
from .sharepoint_session import SharepointSession
from .signin import SHAREPOINT_AGAIN, SIGN_IN_AGAIN, Signin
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


# Sites agents asked for that aren't listed, shown on the page.
MAX_REFUSED_SITES = 20


class Service:
    def __init__(
        self,
        settings: Settings,
        http: Any | None = None,
        screen: ScreenClient | None = None,
        sharepoint_http: Any | None = None,
    ):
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
        # SharePoint, with a session, a client and cursors of its own, so that nothing
        # that goes wrong there reaches mail.
        self.sharepoint = SharepointSession(settings, self.store, self._policy.sharepoint_hosts)
        self.sharepoint_client = SharepointClient(
            self.store, self.sharepoint, sharepoint_http, lambda: self._policy.sharepoint_sites
        )
        self.sharepoint.use_whoami(self.sharepoint_client.whoami)
        self.sharepoint_pages = PageStore()
        self._refused_sites: OrderedDict[str, str] = OrderedDict()
        self.hosts.use_sharepoint(self._policy.sharepoint_hosts)
        self.use_signin(self.signin)

    def use_signin(self, signin: Signin) -> None:
        """What drives the sign-in browser, for both services."""
        self.signin = signin
        self.client.use_renewer(signin.renew)
        signin.use_sharepoint(self.sharepoint)
        self.sharepoint_client.use_renewer(signin.renew_sharepoint, signin.asks_person)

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
        self.sharepoint_pages.clear()
        # Other hosts than before, or none, end the session here and now: a run that is
        # still opening one finds nothing to store it for.
        self.hosts.use_sharepoint(self._policy.sharepoint_hosts)
        self.sharepoint.use_hosts(self._policy.sharepoint_hosts)
        return self._policy

    async def update_sharepoint(self, on: bool, address: str, sites: list[str]) -> Policy:
        """SharePoint's own settings. Turning it off or another address deletes its
        session and ends what opens it; turning it on tries the kept sign-in first."""
        before = self._policy.sharepoint_hosts
        levels = {SHAREPOINT: "readonly" if on else None}
        policy = self.update_policy({"levels": levels, "sharepointAddress": address, "sharepointSites": sites})
        if policy.sharepoint_hosts != before:
            self._refused_sites.clear()
            await self.signin.stop_sharepoint()
            self.signin.connect_sharepoint()
        return policy

    def add_site(self, site: str) -> Policy:
        """Add one site to the list: one an agent asked for."""
        return self.update_policy({"sharepointSites": [*self._policy.sharepoint_sites, site]})

    def note_refused_site(self, site: str) -> None:
        """An agent asked for a site that isn't listed. Anyone who mails a link can make
        one appear, so the page only offers it."""
        if entry := site_entry(site):
            self._refused_sites[entry.lower()] = entry
            self._refused_sites.move_to_end(entry.lower())
            while len(self._refused_sites) > MAX_REFUSED_SITES:
                self._refused_sites.popitem(last=False)

    def refused_sites(self) -> list[str]:
        return [site for site in reversed(self._refused_sites.values()) if not self._policy.lists_site(site)]

    def allowed_recipients(self) -> AllowedRecipients:
        """The guard for sends and invitations: the list plus the connected account."""
        return AllowedRecipients(self._policy.allowed_recipients, self.store.account)

    # -- session ----------------------------------------------------------

    def connect(self, session: Session) -> None:
        """Keep the session a sign-in on the page ended with (signin.py)."""
        self.store.set(session)
        self.sharepoint.use_account()
        self.pages.clear()
        self.sharepoint_pages.clear()
        self.gate.use_account(session.account)

    async def disconnect(self) -> None:
        """Delete the sign-in, and end a sign-in or renewal under way."""
        await self.signin.stop()
        self.sharepoint.clear()
        self.store.disconnect()
        self.pages.clear()
        self.sharepoint_pages.clear()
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
                "step": self.signin.step,
                "message": self._signin_message(),
                "refused": self.hosts.refused(),
                "allowed": self.hosts.allowed(),
            },
            "sharepoint": self._sharepoint_status(),
            "policy": policy_to_json(self._policy),
        }

    def _sharepoint_status(self) -> dict[str, Any]:
        """Each of the person's SharePoint hosts: connected, connecting or not, and why."""
        hosts = []
        for host, what in zip(self.sharepoint.hosts, ("Sites", "OneDrive"), strict=False):
            asks = self.store.session is not None and self.signin.asks_person(host)
            connected = self.sharepoint.cookies(host) is not None and not asks
            state = "connecting" if self.sharepoint.is_opening(host) else "connected" if connected else "not connected"
            why = self.sharepoint.why(host) or (SHAREPOINT_AGAIN if asks else "")
            hosts.append({"what": what, "host": host, "state": state, "why": "" if state != "not connected" else why})
        return {
            "on": bool(self.sharepoint.hosts),
            "hosts": hosts,
            "refused_sites": self.refused_sites(),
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
        await self.sharepoint_client.aclose()
        self.screening.close()
