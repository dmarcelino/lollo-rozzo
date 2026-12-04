"""Per-site settings and kept sign-ins, on browser-data (design decision 5).

A site is a registrable domain (sites.site_of). For each site the person can
choose "keep me signed in" and "may finish checkout", and, for an identity
provider's site only, "the whole account". All are changed only by the
person's page (group 6) through the methods marked "page API" below; no MCP
tool calls them.

Kept sign-ins: when a task ends, its context's storage state (cookies, local
storage, IndexedDB) is filtered down to the kept sites a frame of the task
visited, and written as one file per site. A new task starts with the merged
files of every kept site. Nothing of any other site is ever written. Session
storage is not kept (Playwright does not capture it).

Tasks overlap, so each site has an epoch, in memory, that every save and
every forget moves on; a task records the epochs when it starts and saves a
site only if its epoch has not moved since. A task never writes back a copy
older than one another task saved, nor brings back a sign-in the person
forgot while it ran, even if they kept the site again. Tasks live in memory
too, so the epochs need not outlive the service.

A kept site never holds a denied host's cookies or storage (LOLLO_DENY_HOSTS:
every stack's Lettuce and lollo hosts and the Access team domain), even when the
person keeps that host's registrable domain: one Access sign-in must not carry
into every later task (agent-cannot-be-the-person).

Files: settings.json, and signins/<sha256 of the site>.json, all mode 0600."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from .sites import ascii_host, host_in, host_of, site_of


class SiteError(ValueError):
    pass


# The identity provider's sites: the only one lolloctl configures for Access is
# Google. A sign-in kept there signs agents in to every site that offers "Sign
# in with Google", so the Sites page asks the person to confirm it.
IDENTITY_PROVIDER_SITES = frozenset({"google.com"})


@dataclass(frozen=True)
class SignInPages:
    """What a task that loaded an identity provider's kept sign-in may still
    reach on that provider's site while the person has not permitted the whole
    account (identity_provider_verdict): its sign-in pages and the few paths
    other sites' sign-in forms need. Every other host of the site is refused."""

    # The provider's name, for the agent's tool result.
    name: str
    # Hosts allowed whole.
    hosts: frozenset[str]
    # (host, path prefix) pairs allowed.
    path_prefixes: tuple[tuple[str, str], ...]
    # The authorisation endpoints, on an allowed host: a request to one is
    # allowed only when its `scope` lists identity scopes only.
    auth_paths: frozenset[str]
    # The identity scopes: the person's identity, never their mail or files.
    identity_scopes: frozenset[str]


# Keyed by provider site, so a later provider needs data, not code
# (design decision 2 of openspec change limit-kept-google-sign-in).
#
# Not yet confirmed by a recorded sign-in through a real site (task 1.1 of that
# change): the list comes from how Google's sign-in works in general.
# - accounts.google.com: the sign-in, account chooser and consent pages, and
#   the scripts and endpoints of the "Sign in with Google" button (/gsi/).
# - www.google.com/recaptcha/: other sites' sign-in forms load it.
# - apis.google.com/js/: the static scripts of the older "Sign in with Google"
#   button (platform.js, api.js), which some sites still use. Allowed
#   provisionally, until task 1.1's recorded run shows whether it is needed.
SIGN_IN_PAGES: Mapping[str, SignInPages] = {
    "google.com": SignInPages(
        name="Google",
        hosts=frozenset({"accounts.google.com"}),
        path_prefixes=(("www.google.com", "/recaptcha/"), ("apis.google.com", "/js/")),
        auth_paths=frozenset({"/o/oauth2/auth", "/o/oauth2/v2/auth", "/signin/oauth"}),
        identity_scopes=frozenset(
            {
                "openid",
                "email",
                "profile",
                "https://www.googleapis.com/auth/userinfo.email",
                "https://www.googleapis.com/auth/userinfo.profile",
            }
        ),
    ),
}


def is_identity_provider(site: str) -> bool:
    return site in IDENTITY_PROVIDER_SITES


def identity_provider_of(url: str, sites: Iterable[str] = IDENTITY_PROVIDER_SITES) -> str:
    """The identity provider site (of `sites`) whose host `url` is on, or ""."""
    host = _url_host(url)
    if not host:
        return ""
    for site in sites:
        if host == site or host.endswith("." + site):
            return site
    return ""


def _url_host(url: str) -> str:
    try:
        host = urlsplit(url).hostname or ""
    except ValueError:
        return ""
    return ascii_host(host)


def identity_provider_verdict(
    method: str, url: str, sites: Iterable[str] = IDENTITY_PROVIDER_SITES
) -> str | None:
    """Whether a task limited to the sign-in pages of `sites` refuses this
    request: None (allowed, or not on such a site), "host" (a host or path that
    is not a sign-in page) or "scope" (an authorisation request that asks for
    more than the person's identity, or whose scopes cannot be read).

    An authorisation request is a request to one of the provider's
    authorisation endpoints (auth_paths), or any request to its hosts that
    carries a `scope` parameter. It is allowed only as a GET whose `scope`
    lists identity scopes only, without a `request_uri` in place of the
    parameters. Google's own pages further along the flow (under
    /signin/oauth/, carrying its state, not scopes) are allowed."""
    site = identity_provider_of(url, sites)
    if not site:
        return None
    pages = SIGN_IN_PAGES.get(site)
    if pages is None:
        return "host"
    host = _url_host(url)
    try:
        parts = urlsplit(url)
    except ValueError:
        return "host"
    path = parts.path or "/"
    if host not in pages.hosts and not any(
        host == h and path.startswith(prefix) for h, prefix in pages.path_prefixes
    ):
        return "host"
    query = parse_qs(parts.query, keep_blank_values=True)
    if path.rstrip("/") not in pages.auth_paths and "scope" not in query and "request_uri" not in query:
        return None
    if str(method).upper() != "GET" or "request_uri" in query:
        return "scope"
    scopes = [s for value in query.get("scope", []) for s in value.split()]
    if not scopes or any(s not in pages.identity_scopes for s in scopes):
        return "scope"
    return None


def _denied(host: str, deny_hosts: frozenset[str]) -> bool:
    """True when host is a denied host or under one."""
    host = host.lower().lstrip(".").rstrip(".")
    return any(host == d or host.endswith("." + d) for d in deny_hosts)


@dataclass(frozen=True)
class SiteSetting:
    site: str
    keep_signed_in: bool = False
    may_checkout: bool = False
    # An identity provider's site only: tasks that load its kept sign-in may use
    # the whole account, not only its sign-in pages (identity_provider_verdict).
    whole_account: bool = False
    # When a task last saved this site's sign-in (None: nothing saved).
    saved_at: float | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def normalize_site(value: str) -> str:
    """A site the person typed or picked: a host, a URL or a registrable domain."""
    if not isinstance(value, str) or not value.strip() or len(value) > 300:
        raise SiteError("a site is required")
    # Only the host is encoded (punycode), never the whole text: a URL's
    # scheme and path are not part of a name.
    if not host_in(value):
        raise SiteError("not a valid site name")
    site = site_of(value)
    if not site:
        raise SiteError("not a site that can hold a sign-in (a public suffix or an empty name)")
    return site


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _cookie_site(cookie: dict[str, Any]) -> str:
    return site_of(str(cookie.get("domain", "")).lstrip("."))


def _origin_site(origin: dict[str, Any]) -> str:
    return site_of(host_of(str(origin.get("origin", ""))))


class Sessions:
    def __init__(
        self,
        data_dir: str | Path,
        clock: Callable[[], float] = time.time,
        deny_hosts: Iterable[str] = (),
    ) -> None:
        self._dir = Path(data_dir)
        self._deny = frozenset(h.lower() for h in deny_hosts)
        self._settings_path = self._dir / "settings.json"
        self._signins = self._dir / "signins"
        self._clock = clock
        self._lock = threading.Lock()
        # site -> how many times its sign-in was saved or forgotten (see above).
        self._epochs: dict[str, int] = {}

    # ── storage ──────────────────────────────────────────────────────────

    def _load(self) -> dict[str, dict[str, Any]]:
        try:
            data = json.loads(self._settings_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        sites = data.get("sites", {}) if isinstance(data, dict) else {}
        return {k: v for k, v in sites.items() if isinstance(k, str) and isinstance(v, dict)}

    def _store(self, sites: dict[str, dict[str, Any]]) -> None:
        _write_json(self._settings_path, {"v": 1, "sites": sites})

    def _signin_path(self, site: str) -> Path:
        return self._signins / (hashlib.sha256(site.encode()).hexdigest()[:32] + ".json")

    def _setting(self, site: str, entry: dict[str, Any]) -> SiteSetting:
        saved_at = None
        path = self._signin_path(site)
        if path.exists():
            saved_at = path.stat().st_mtime
        return SiteSetting(
            site=site,
            keep_signed_in=bool(entry.get("keep_signed_in")),
            may_checkout=bool(entry.get("may_checkout")),
            whole_account=bool(entry.get("whole_account")) and is_identity_provider(site),
            saved_at=saved_at,
        )

    # ── page API (group 6): the person's choices ─────────────────────────

    def sites(self) -> list[SiteSetting]:
        """Every site with a setting, sorted by name."""
        with self._lock:
            sites = self._load()
            return [self._setting(site, sites[site]) for site in sorted(sites)]

    def setting(self, site: str) -> SiteSetting:
        site = normalize_site(site)
        with self._lock:
            return self._setting(site, self._load().get(site, {}))

    def set_keep_signed_in(self, site: str, keep: bool) -> SiteSetting:
        """Keep a site's sign-in from the next task that ends; False forgets it."""
        site = normalize_site(site)
        if not keep:
            return self.forget(site)
        return self._update(site, keep_signed_in=True)

    def set_may_checkout(self, site: str, allowed: bool) -> SiteSetting:
        return self._update(normalize_site(site), may_checkout=bool(allowed))

    def set_whole_account(self, site: str, on: bool) -> SiteSetting:
        """An identity provider's site only, and only while it is kept: tasks
        that load its kept sign-in may use the whole account. Off by default;
        not keeping or forgetting the site turns it off."""
        site = normalize_site(site)
        if not is_identity_provider(site):
            raise SiteError(f"{site} is not an identity provider: it has no whole-account setting")
        if on and not self.setting(site).keep_signed_in:
            raise SiteError(f"keep {site} signed in first: the whole account applies to a kept sign-in")
        return self._update(site, whole_account=bool(on))

    def forget(self, site: str) -> SiteSetting:
        """Delete the site's saved sign-in at once and stop keeping it. Tasks
        already open keep what they loaded until they end, and save nothing."""
        site = normalize_site(site)
        with self._lock:
            self._signin_path(site).unlink(missing_ok=True)
            self._bump(site)
        return self._update(site, keep_signed_in=False, whole_account=False)

    def forget_all(self) -> list[str]:
        """Forget every kept sign-in; returns the sites that were kept."""
        with self._lock:
            sites = self._load()
            kept = sorted(s for s, e in sites.items() if e.get("keep_signed_in"))
            for site in kept:
                self._bump(site)
            for entry in sites.values():
                entry.pop("keep_signed_in", None)
                entry.pop("whole_account", None)
            self._store({s: e for s, e in sites.items() if any(e.values())})
            if self._signins.is_dir():
                for path in self._signins.glob("*.json"):
                    path.unlink(missing_ok=True)
        return kept

    def _update(self, site: str, **changes: bool) -> SiteSetting:
        with self._lock:
            sites = self._load()
            entry = {**sites.get(site, {}), **changes}
            entry = {k: v for k, v in entry.items() if v}
            if entry:
                sites[site] = entry
            else:
                sites.pop(site, None)
            self._store(sites)
            return self._setting(site, entry)

    def _bump(self, site: str) -> None:
        self._epochs[site] = self._epochs.get(site, 0) + 1

    def _allowed_cookies(self, cookies: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
        """Cookies of no denied host. A cookie scoped to a parent domain
        (.example.com) is kept: Access sets a host-only cookie on its host."""
        return [c for c in cookies if not _denied(str(c.get("domain", "")), self._deny)]

    def _allowed_origins(self, origins: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
        return [o for o in origins if not _denied(host_of(str(o.get("origin", ""))), self._deny)]

    # ── service API ──────────────────────────────────────────────────────

    def epochs(self) -> dict[str, int]:
        """For a task starting: taken before initial_state, and given back to save."""
        with self._lock:
            return dict(self._epochs)

    def kept_sites(self) -> frozenset[str]:
        with self._lock:
            return frozenset(s for s, e in self._load().items() if e.get("keep_signed_in"))

    def may_checkout(self, host_or_url: str) -> bool:
        """For checkout recognition (group 7)."""
        site = site_of(host_or_url)
        with self._lock:
            return bool(site) and bool(self._load().get(site, {}).get("may_checkout"))

    def initial_state(self) -> tuple[dict[str, Any] | None, frozenset[str], frozenset[str]]:
        """The storage state a new task starts with (None when nothing is
        kept), the sites it holds, and those of them that are identity
        providers limited to their sign-in pages (the whole account not
        permitted; absent means not permitted)."""
        cookies: list[dict[str, Any]] = []
        origins: list[dict[str, Any]] = []
        loaded: set[str] = set()
        limited: set[str] = set()
        now = self._clock()
        with self._lock:
            entries = self._load()
        kept = sorted(s for s, e in entries.items() if e.get("keep_signed_in"))
        for site in kept:
            try:
                data = json.loads(self._signin_path(site).read_text(encoding="utf-8"))
            except FileNotFoundError, ValueError:
                continue
            # Only what belongs to the site, even if the file were tampered with,
            # and never a denied host's.
            for cookie in self._allowed_cookies(data.get("cookies", [])):
                expires = cookie.get("expires", -1)
                if _cookie_site(cookie) == site and (not expires or expires < 0 or expires > now):
                    cookies.append(cookie)
            origins.extend(o for o in self._allowed_origins(data.get("origins", [])) if _origin_site(o) == site)
            loaded.add(site)
            if is_identity_provider(site) and not entries[site].get("whole_account"):
                limited.add(site)
        if not loaded:
            return None, frozenset(), frozenset()
        return {"cookies": cookies, "origins": origins}, frozenset(loaded), frozenset(limited)

    def save(self, state: dict[str, Any], touched: Iterable[str], since: Mapping[str, int] | None = None) -> list[str]:
        """Write the kept sites among `touched` (the sites the task's frames
        visited) from a context's storage state, but not a site saved or
        forgotten after `since` (the task's epochs() at its start). Returns the
        sites written."""
        kept = self.kept_sites()
        written = []
        all_cookies = self._allowed_cookies(state.get("cookies", []))
        all_origins = self._allowed_origins(state.get("origins", []))
        for site in sorted(kept & set(touched)):
            data = {
                "v": 1,
                "site": site,
                "cookies": [c for c in all_cookies if _cookie_site(c) == site],
                "origins": [o for o in all_origins if _origin_site(o) == site],
            }
            with self._lock:
                # Forgotten while the task ran: write nothing.
                if not self._load().get(site, {}).get("keep_signed_in"):
                    continue
                # Saved by another task, or forgotten, since this one started.
                if since is not None and self._epochs.get(site, 0) != since.get(site, 0):
                    continue
                _write_json(self._signin_path(site), data)
                self._bump(site)
            written.append(site)
        return written
