"""SharePoint's step of a sign-in, its renewal and its session (openspec
sharepoint-read-only, D2-D4), against the fake DevTools peer of test_signin.py and a fake
SharePoint."""

from __future__ import annotations

import asyncio
import logging
import os
import time

import pytest

from lollo_outlook import crypto, logs
from lollo_outlook import signin as signin_module
from lollo_outlook.config import SHAREPOINT_TOOL_SECONDS
from lollo_outlook.outlook_client import renewal_seconds
from lollo_outlook.service import Service
from lollo_outlook.sharepoint_paths import read
from lollo_outlook.sharepoint_session import OTHER_ACCOUNT, SharepointSession
from lollo_outlook.signin import BUSY, SHAREPOINT_AGAIN, SHAREPOINT_CANCELLED, Signin
from lollo_outlook.tokens import LostAccess

from .conftest import COOKIE, EMAIL, TOKEN, connect, outlook_token, session
from .sharepoint import NAMES, ONEDRIVE, SITES, fedauth, rtfa, turn_on
from .test_signin import COOKIES, FakeChromium, finished

pytestmark = pytest.mark.anyio

LOGIN = "https://login.microsoftonline.com/common/oauth2/authorize"
FOLDER = "/sites/finance/Shared Documents"
FRESH = "sign-in-cookie-new-1234567890"  # in test_signin.COOKIES


class Chromium(FakeChromium):
    """Plays both services: Outlook's page calls its API, and a SharePoint host comes
    back with FedAuth. `at` says otherwise, by host: "form" shows Microsoft's sign-in,
    "stuck" never comes back, a host's name is a page elsewhere."""

    def __init__(self, purpose: str, at: dict[str, str] | None = None, fresh: dict[str, str] | None = None):
        super().__init__(purpose)
        self.at = at or {}
        self.fresh = fresh or NAMES
        self.cookies = list(COOKIES)
        self.on_navigate = self.go

    def shows(self, url: str, delay: float = 0.01) -> None:
        self.later("Page.frameNavigated", {"frame": {"id": "f", "url": url}}, "p1", delay)

    def go(self, url: str) -> None:
        host = url.split("/")[2]
        if host not in NAMES:
            if self.at.get("outlook") == "form":
                self.shows(LOGIN)
            elif self.at.get("outlook") != "stuck":
                self.page_request("https://outlook.office.com/api/v2.0/me", outlook_token(exp=int(time.time()) + 7200))
            return
        what = self.at.get(host)
        if what is None:
            self.arrive(host)
        elif what == "form":
            self.shows(LOGIN)
        elif what != "stuck":
            self.shows(f"https://{what}/")

    def arrive(self, host: str) -> None:
        self.cookies = [*self.cookies, fedauth(host, self.fresh[host]), rtfa()]
        self.shows(f"https://{host}/_layouts/15/sharepoint.aspx")

    def opened(self) -> list[str]:
        return [p["url"].split("/")[2] for p, _ in self.methods("Page.navigate")]


@pytest.fixture
def browsers():
    return []


@pytest.fixture
def signin(service, browsers, monkeypatch):
    monkeypatch.setattr(signin_module, "SETTLE_SECONDS", 0.15)
    monkeypatch.setattr(signin_module, "HOLD_POLL_SECONDS", 0.05)
    monkeypatch.setattr(signin_module, "STEP_POLL_SECONDS", 0.02)
    monkeypatch.setattr(signin_module, "TURN_POLL_SECONDS", 0.02)
    monkeypatch.setattr(signin_module, "AFTER_SIGNIN_SECONDS", 0.2)

    async def opener(purpose):
        fake = Chromium(purpose, signin.at, signin.fresh)
        browsers.append(fake)
        return fake

    signin = Signin("ws://lollo-outlook-signin:9000", "s" * 43, service.store, service.hosts, service.connect, opener)
    signin.at, signin.fresh = {}, None
    service.use_signin(signin)
    return signin


def states(service):
    return {h["host"]: (h["state"], h["why"]) for h in service.status()["sharepoint"]["hosts"]}


async def listing(service, path=FOLDER):
    return await service.sharepoint_client.folder(read(path, SITES))


async def until(done, seconds=5.0):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "timed out"
        await asyncio.sleep(0.01)


def expire(fake_sharepoint, *hosts):
    """The kept sessions end; what a renewal brings is taken."""
    fresh = {}
    for host in hosts or NAMES:
        fresh[host] = f"renewed-{NAMES[host]}"
        fake_sharepoint.valid[host] = {fresh[host]}
    return {**NAMES, **fresh}


# ── a sign-in: Outlook first, then SharePoint ────────────────────────────────


async def test_a_sign_in_connects_outlook_first_then_both_hosts(service, signin, browsers, fake_sharepoint):
    turn_on(service, "/sites/finance", connected=False)
    at_outlook = []
    whoami = service.sharepoint_client.whoami

    async def asked(host, cookies):
        at_outlook.append(service.store.account)
        return await whoami(host, cookies)

    service.sharepoint.use_whoami(asked)
    await signin.begin()
    assert await finished(signin) == "connected"
    [fake] = browsers
    assert fake.opened()[1:] == [SITES, ONEDRIVE] and fake.closed.done()
    assert at_outlook == [EMAIL, EMAIL], "Outlook is stored before SharePoint is opened"
    assert states(service) == {SITES: ("connected", ""), ONEDRIVE: ("connected", "")}
    # Each host keeps its own cookies and what covers it, never the sign-in cookies.
    for host in NAMES:
        kept = {(c["name"], c["domain"]) for c in service.sharepoint.cookies(host)}
        assert kept == {("FedAuth", host), ("rtFa", ".sharepoint.com")}
    assert not [c for c in service.store.session.cookies if "sharepoint" in c["domain"]]
    assert len(fake_sharepoint.asked("currentuser")) == 2


async def test_without_sharepoint_a_sign_in_opens_only_outlook(service, signin, browsers, fake_sharepoint):
    await signin.begin()
    assert await finished(signin) == "connected"
    assert not set(browsers[0].opened()) & set(NAMES) and fake_sharepoint.requests == []


async def test_a_refused_sharepoint_leaves_outlook_connected(service, signin, monkeypatch):
    turn_on(service, "/sites/finance", connected=False)
    signin.at = {SITES: "www.office.com", ONEDRIVE: "www.office.com"}
    await signin.begin()
    assert await finished(signin) == "connected" and service.store.account == EMAIL
    for state, why in states(service).values():
        assert state == "not connected" and "another page" in why
    assert service.status()["signin"]["message"] == ""


async def test_cancel_during_sharepoints_step_ends_only_that(service, signin, browsers, settings):
    turn_on(service, "/sites/finance", connected=False)
    signin.at = {ONEDRIVE: "form"}  # the first host is in by then
    await signin.begin()
    await until(lambda: browsers and ONEDRIVE in browsers[0].opened())
    assert signin.step == "sharepoint" and states(service)[SITES][0] == "connecting"
    await signin.cancel()
    assert service.store.account == EMAIL and not signin.signing_in and not signin._lock.locked()
    assert service.sharepoint.cookies(SITES) is None and not os.path.exists(settings.sharepoint_path)
    assert states(service)[SITES] == ("not connected", SHAREPOINT_CANCELLED)
    assert service.status()["signin"]["message"] == ""


async def test_a_form_in_sharepoints_step_is_held_for_the_person(service, signin, browsers):
    turn_on(service, "/sites/finance", connected=False)
    signin.at = {SITES: "form"}
    await signin.begin()
    await until(lambda: browsers and SITES in browsers[0].opened())
    await asyncio.sleep(0.6)
    assert signin.signing_in and browsers[0].opened().count(SITES) == 1
    browsers[0].arrive(SITES)
    await finished(signin)
    assert states(service)[SITES] == ("connected", "")


async def test_a_step_that_never_comes_back_ends_with_the_sign_ins_time(service, signin, monkeypatch):
    monkeypatch.setattr(signin_module, "SIGNIN_SECONDS", 1.0)
    monkeypatch.setattr(signin_module, "AFTER_SIGNIN_SECONDS", 30)
    turn_on(service, "/sites/finance", connected=False)
    signin.at = {SITES: "form"}
    await signin.begin()
    await finished(signin)
    assert service.store.account == EMAIL and "in time" in states(service)[SITES][1]


async def test_a_refused_host_that_stops_sharepoint_is_given(service, signin, browsers):
    turn_on(service, "/sites/finance", connected=False)
    signin.at = {SITES: "sso.example.com", ONEDRIVE: "form"}
    await signin.begin()
    service.hosts.note_refused("sso.example.com")
    await until(lambda: browsers and ONEDRIVE in browsers[0].opened())
    assert service.status()["signin"]["stopped_by"] == "", "it is not over yet"
    await asyncio.sleep(0.1)  # its form is on screen by then
    browsers[0].arrive(ONEDRIVE)
    await finished(signin)
    assert "sso.example.com" in states(service)[SITES][1] and states(service)[ONEDRIVE] == ("connected", "")
    assert service.status()["signin"]["stopped_by"] == "sso.example.com"
    service.hosts.allow("sso.example.com")
    assert service.status()["signin"]["stopped_by"] == ""


@pytest.mark.parametrize("person", [True, False])
async def test_sharepoint_behind_defender_for_cloud_apps_is_refused_at_once(service, signin, person):
    signin.at = {host: f"{host}.mcas.ms" for host in NAMES}
    turn_on(service, "/sites/finance", connected=False)
    if person:
        await signin.begin()
        assert await finished(signin, 3) == "connected", "not held as a company's sign-in page"
    else:
        connect(service)
        signin.connect_sharepoint()
        await until(lambda: states(service)[ONEDRIVE][0] == "not connected", 3)
    assert set(states(service).values()) == {("not connected", signin_module.SHAREPOINT_DEFENDER)}


async def test_another_account_is_not_stored(service, signin, fake_sharepoint, settings):
    turn_on(service, "/sites/finance", connected=False)
    fake_sharepoint.account = "hal@example.com"
    await signin.begin()
    assert await finished(signin) == "connected"
    assert set(states(service).values()) == {("not connected", OTHER_ACCOUNT)}
    assert service.sharepoint.cookies(SITES) is None and not os.path.exists(settings.sharepoint_path)


LISTED = ("/sites/gone", "/sites/hr", "/sites/finance", "/personal/alfred_example_com")


async def test_a_person_who_may_not_open_the_root_site_connects_by_a_listed_one(service, signin, fake_sharepoint):
    fake_sharepoint.no_access |= {"", "/sites/hr"}
    turn_on(service, *LISTED, connected=False)
    await signin.begin()
    assert await finished(signin) == "connected"
    assert states(service) == {SITES: ("connected", ""), ONEDRIVE: ("connected", "")}
    webs = [url.split("://")[1].partition("/_api/")[0] for url in fake_sharepoint.asked("currentuser")]
    # The root first, then each listed site of that host until one answers.
    assert webs == [SITES, *(SITES + s for s in LISTED[:3]), ONEDRIVE, ONEDRIVE + LISTED[3]]


async def test_a_listed_sites_answer_must_name_the_connected_account_too(service, signin, fake_sharepoint, settings):
    fake_sharepoint.no_access.add("")
    fake_sharepoint.account = "hal@example.com"
    turn_on(service, *LISTED, connected=False)
    await signin.begin()
    await finished(signin)
    assert set(states(service).values()) == {("not connected", OTHER_ACCOUNT)}
    assert not os.path.exists(settings.sharepoint_path)


@pytest.mark.parametrize("sites", [(), ("/sites/hr",)])
async def test_an_account_refused_everywhere_is_told_what_to_do(service, signin, fake_sharepoint, sites):
    fake_sharepoint.no_access |= {"", "/sites/hr"}
    turn_on(service, *sites, connected=False)
    await signin.begin()
    await finished(signin)
    state, why = states(service)[SITES]
    assert state == "not connected" and "a site you listed" in why


async def test_only_so_many_listed_sites_are_asked(service, signin, fake_sharepoint):
    fake_sharepoint.no_access.add("")
    turn_on(service, *(f"/sites/gone{i}" for i in range(30)), connected=False)
    await signin.begin()
    await finished(signin)
    assert len([u for u in fake_sharepoint.asked("currentuser") if f"{SITES}/" in u]) == 11


async def test_an_account_without_onedrive_has_its_sites(service, signin, fake_sharepoint):
    turn_on(service, "/sites/finance", "/personal/alfred_example_com", connected=False)
    signin.at = {ONEDRIVE: "www.office.com"}
    await signin.begin()
    await finished(signin)
    assert states(service)[SITES] == ("connected", "") and states(service)[ONEDRIVE][0] == "not connected"
    assert await listing(service) == ([], [], False)
    with pytest.raises(LostAccess):
        await listing(service, "/personal/alfred_example_com/Documents")
    assert not [r for r in fake_sharepoint.requests if r.url.host == ONEDRIVE]


# ── turned on, with the kept sign-in ─────────────────────────────────────────


async def test_turning_it_on_connects_with_the_kept_sign_in(service, signin, browsers):
    connect(service)
    await service.update_sharepoint(True, SITES, ["/sites/finance"])
    assert states(service) == {SITES: ("connecting", ""), ONEDRIVE: ("connecting", "")}
    await until(lambda: states(service)[ONEDRIVE][0] == "connected")
    [fake] = browsers
    assert fake.purpose == "renew" and states(service)[SITES][0] == "connected"
    # Only Microsoft's sign-in cookies went in, so that a FedAuth seen is a new one.
    [(given, _)] = fake.methods("Storage.setCookies")
    assert [c["name"] for c in given["cookies"]] == ["ESTSAUTHPERSISTENT"]


async def test_microsoft_asking_for_the_person_stops_it_and_a_streamed_run_connects(service, signin, browsers):
    connect(service)
    signin.at = {SITES: "form", ONEDRIVE: "form"}
    await service.update_sharepoint(True, SITES, ["/sites/finance"])
    await until(lambda: states(service)[SITES][0] == "not connected")
    assert set(states(service).values()) == {("not connected", SHAREPOINT_AGAIN)}
    assert service.store.account == EMAIL and signin.expired != service.store.connection
    # The person signs in to SharePoint alone.
    signin.at = {}
    run = await signin.begin("sharepoint")
    assert run.purpose == "signin" and signin.step == "sharepoint"
    await finished(signin)
    assert states(service) == {SITES: ("connected", ""), ONEDRIVE: ("connected", "")}
    assert browsers[-1].opened() == [SITES, ONEDRIVE]
    assert service.store.session.token == TOKEN, "Outlook's own is as it was"


async def test_turning_it_off_ends_a_run_and_deletes_the_cookies(service, signin, browsers, settings, fake_outlook):
    connect(service)
    signin.at = {ONEDRIVE: "stuck"}
    await service.update_sharepoint(True, SITES, ["/sites/finance"])
    await until(lambda: service.sharepoint.cookies(SITES) is not None)
    assert os.path.exists(settings.sharepoint_path)
    await service.update_sharepoint(False, SITES, ["/sites/finance"])
    assert browsers[0].closed.done() and not signin._lock.locked()
    assert service.sharepoint.cookies(SITES) is None and not os.path.exists(settings.sharepoint_path)
    assert service.policy.sharepoint_sites == ("/sites/finance",)
    await service.client.list_folders()
    assert fake_outlook.requests


@pytest.mark.parametrize("change", ["off", "address"])
async def test_the_persons_run_at_sharepoints_step_ends_with_it(service, signin, browsers, change):
    turn_on(service, "/sites/finance", connected=False)
    signin.at = {SITES: "form"}
    await signin.begin()
    await until(lambda: signin.step == "sharepoint")
    if change == "off":
        await service.update_sharepoint(False, SITES, [])
        assert not service.sharepoint.hosts
    else:
        await service.update_sharepoint(True, "other.sharepoint.com", [])
        assert service.sharepoint.hosts == ("other.sharepoint.com", "other-my.sharepoint.com")
    assert browsers[0].closed.done() and service.store.account == EMAIL
    await signin.stop()


async def test_changing_the_address_or_disconnecting_deletes_the_session(service, signin, settings):
    signin.at = {SITES: "stuck"}
    connect(service)
    turn_on(service, "/sites/finance")
    assert os.path.exists(settings.sharepoint_path)
    await service.update_sharepoint(True, "other.sharepoint.com", ["/sites/finance"])
    assert not os.path.exists(settings.sharepoint_path) and service.policy.sharepoint_sites == ()
    turn_on(service, "/sites/finance")
    await service.disconnect()
    assert not os.path.exists(settings.sharepoint_path) and service.sharepoint.cookies(SITES) is None
    assert service.store.session is None and not signin._lock.locked()


# ── renewal at the call that needs it ────────────────────────────────────────


async def test_an_expired_session_is_renewed_in_the_same_call(service, signin, browsers, fake_sharepoint, settings):
    connect(service)
    turn_on(service, "/sites/finance")
    signin.fresh = expire(fake_sharepoint)
    fake_sharepoint.put(f"{FOLDER}/a.docx")
    _, files, _ = await listing(service)
    assert [f.name for f in files] == ["a.docx"]
    [fake] = browsers
    assert fake.purpose == "renew" and fake.opened() == [SITES, ONEDRIVE]
    assert renewal_seconds() > 0, "which the gate takes off its waits"
    # Microsoft's refreshed sign-in cookies are kept, and Outlook's stay (D3).
    assert {c["name"]: c["value"] for c in service.store.session.cookies} == {"OutlookSession": COOKIE, "ESTSAUTHPERSISTENT": FRESH}
    # After a restart the renewed session is there.
    again = Service(settings)
    assert again.sharepoint.cookies(SITES) == service.sharepoint.cookies(SITES)
    await listing(service)
    assert len(browsers) == 1


async def test_the_host_a_call_needs_goes_first(service, signin, browsers, fake_sharepoint):
    connect(service)
    turn_on(service, "/personal/alfred_example_com")
    signin.fresh = expire(fake_sharepoint)
    fake_sharepoint.folders.add("/personal/alfred_example_com/Documents")
    await listing(service, "/personal/alfred_example_com/Documents")
    assert browsers[0].opened() == [ONEDRIVE, SITES]


async def test_calls_share_a_renewal(service, signin, browsers, fake_sharepoint):
    connect(service)
    turn_on(service, "/sites/finance", "/personal/alfred_example_com")
    signin.fresh = expire(fake_sharepoint)
    fake_sharepoint.folders.add("/personal/alfred_example_com/Documents")
    await asyncio.gather(listing(service), listing(service), listing(service, "/personal/alfred_example_com/Documents"))
    assert len(browsers) == 1


async def test_one_host_failing_leaves_the_other(service, signin, fake_sharepoint):
    connect(service)
    turn_on(service, "/sites/finance")
    signin.fresh = expire(fake_sharepoint, SITES)
    signin.at = {ONEDRIVE: "form"}
    await listing(service)
    # OneDrive's own session still holds, so it is used.
    assert set(states(service).values()) == {("connected", "")}
    fake_sharepoint.folders.add("/personal/alfred_example_com/Documents")
    assert await listing(service, "/personal/alfred_example_com/Documents") == ([], [], False)


async def test_a_renewed_session_that_is_refused_is_an_error_not_a_loop(service, signin, browsers, fake_sharepoint):
    connect(service)
    turn_on(service, "/sites/finance")
    fake_sharepoint.status = [("GetFolder", fake_sharepoint.expired_answer)]
    from lollo_outlook.sharepoint_client import SharepointError

    with pytest.raises(SharepointError, match="again after a new sign-in"):
        await listing(service)
    assert len(browsers) == 1 and len(fake_sharepoint.asked("GetFolder")) == 2


async def test_no_permission_renews_nothing(service, signin, browsers, fake_sharepoint):
    from lollo_outlook.sharepoint_client import NoAccess

    connect(service)
    turn_on(service, "/sites/finance")
    fake_sharepoint.no_access.add("/sites/finance")
    with pytest.raises(NoAccess, match="no access"):
        await listing(service)
    assert browsers == [] and len(fake_sharepoint.asked("currentuser")) == 1


async def test_no_permission_renews_nothing_without_the_root_site_either(service, signin, browsers, fake_sharepoint):
    from lollo_outlook.sharepoint_client import NoAccess

    connect(service)
    turn_on(service, "/sites/hr", "/sites/finance")
    fake_sharepoint.no_access |= {"", "/sites/hr"}
    with pytest.raises(NoAccess, match="no access"):
        await listing(service, "/sites/hr/Shared Documents")
    assert browsers == []


async def test_a_403_of_a_session_the_host_does_not_know_is_renewed(service, signin, browsers, fake_sharepoint):
    import httpx

    connect(service)
    turn_on(service, "/sites/finance")
    signin.fresh = expire(fake_sharepoint)
    fake_sharepoint.expired_answer = httpx.Response(403, json={})
    await listing(service)
    assert len(browsers) == 1


# ── apart from Outlook ───────────────────────────────────────────────────────


async def test_sharepoint_needing_the_person_leaves_mail_alone(service, signin, browsers, fake_sharepoint, fake_outlook):
    connect(service, expires_in=10)
    turn_on(service, "/sites/finance")
    expire(fake_sharepoint)
    signin.at = {SITES: "form", ONEDRIVE: "form"}
    with pytest.raises(LostAccess, match="asks for you"):
        await listing(service)
    assert states(service)[SITES] == ("not connected", SHAREPOINT_AGAIN)
    # Later calls say so at once: no browser, and no request with a session that is over.
    asked, started = len(fake_sharepoint.requests), time.monotonic()
    with pytest.raises(LostAccess, match="asks for you"):
        await listing(service)
    assert len(browsers) == 1 and len(fake_sharepoint.requests) == asked and time.monotonic() - started < 0.5
    # Mail works, its renewal included.
    await service.client.list_folders()
    assert len(browsers) == 2 and fake_outlook.requests and service.status()["signin"]["message"] == ""
    # A sign-in ends it: a new connection.
    signin.at = {}
    await signin.begin()
    await finished(signin)
    assert states(service)[SITES] == ("connected", "")


async def test_outlook_needing_the_person_leaves_sharepoint_alone(service, signin, browsers, fake_sharepoint):
    connect(service, expires_in=10)
    turn_on(service, "/sites/finance")
    signin.at = {"outlook": "form"}
    with pytest.raises(LostAccess, match="sign in again"):
        await service.client.list_folders()
    assert signin.expired == service.store.connection
    signin.fresh = expire(fake_sharepoint)
    await listing(service)
    assert len(browsers) == 2


async def test_outlook_waits_its_turn_behind_sharepoint(service, signin, browsers, fake_sharepoint, fake_outlook):
    connect(service, expires_in=10)
    turn_on(service, "/sites/finance")
    signin.fresh = expire(fake_sharepoint)
    signin.at = {SITES: "stuck"}
    folder = asyncio.ensure_future(listing(service))
    await until(lambda: browsers and browsers[0].opened())
    mail = asyncio.ensure_future(service.client.list_folders())
    await asyncio.sleep(0.2)
    assert not mail.done() and len(browsers) == 1, "one Chromium at a time"
    browsers[0].arrive(SITES)
    await mail
    await folder
    assert len(browsers) == 2 and service.store.session.token != TOKEN and fake_outlook.requests


async def test_a_turn_that_does_not_come_is_busy_not_a_refusal(service, signin, browsers, fake_sharepoint, monkeypatch):
    connect(service, expires_in=10)
    turn_on(service, "/sites/finance")
    expire(fake_sharepoint)
    signin.at = {SITES: "stuck"}
    monkeypatch.setattr(signin_module, "AFTER_SIGNIN_SECONDS", 30)
    folder = asyncio.ensure_future(listing(service))
    await until(lambda: browsers and browsers[0].opened())
    monkeypatch.setattr(signin_module, "RENEW_TOTAL_SECONDS", 0.4)
    started = time.monotonic()
    with pytest.raises(LostAccess) as raised:
        await service.client.list_folders()
    assert str(raised.value) == BUSY and 0.3 < time.monotonic() - started < 2
    assert signin.expired != service.store.connection, "Microsoft refused nothing"
    await signin.stop()
    with pytest.raises(LostAccess):
        await folder


async def test_another_account_meanwhile_gets_nothing_of_a_renewal(service, signin, browsers, fake_sharepoint, settings):
    connect(service)
    turn_on(service, "/sites/finance")
    signin.fresh = expire(fake_sharepoint)
    signin.at = {SITES: "stuck"}
    call = asyncio.ensure_future(listing(service))
    await until(lambda: browsers and browsers[0].opened())
    service.connect(session(account="hal@example.com", oid="oid-2"))
    fake_sharepoint.account = EMAIL
    browsers[0].arrive(SITES)
    with pytest.raises(LostAccess):
        await call
    assert service.sharepoint.cookies(SITES) is None and not os.path.exists(settings.sharepoint_path)
    assert FRESH not in {c["value"] for c in service.store.session.cookies}


async def test_a_call_while_the_person_signs_in_is_answered_at_once(service, signin, fake_sharepoint):
    connect(service)
    turn_on(service, "/sites/finance")
    expire(fake_sharepoint)
    signin.at = {"outlook": "stuck"}
    await signin.begin()
    started = time.monotonic()
    with pytest.raises(LostAccess, match="sign"):
        await listing(service)
    assert time.monotonic() - started < 0.5
    await signin.cancel()


async def left_open(service, signin, monkeypatch, expires_in=10):
    """A sign-in to SharePoint alone whose form nobody fills in."""
    monkeypatch.setattr(signin_module, "UNWATCHED_SECONDS", 0.2)
    connect(service, expires_in=expires_in)
    turn_on(service, "/sites/finance", connected=False)
    signin.at = {SITES: "form"}
    return await signin.begin("sharepoint")


async def test_a_sharepoint_sign_in_nobody_watches_gives_way_to_mail(service, signin, browsers, monkeypatch, fake_outlook):
    await left_open(service, signin, monkeypatch)
    with pytest.raises(LostAccess, match="signing in"):
        await service.client.list_folders()  # the page may still be loading
    await asyncio.sleep(0.25)
    await asyncio.gather(service.client.list_folders(), service.client.list_folders())
    assert fake_outlook.requests and [b.purpose for b in browsers] == ["signin", "renew"]
    assert browsers[0].closed.done() and not signin.signing_in and not signin._lock.locked()
    assert states(service)[SITES] == ("not connected", signin_module.SHAREPOINT_LEFT)


async def test_a_sharepoint_sign_in_someone_watches_is_left_alone(service, signin, browsers, monkeypatch):
    run = await left_open(service, signin, monkeypatch)
    with run.watched():
        await asyncio.sleep(0.25)
        with pytest.raises(LostAccess, match="signing in"):
            await service.client.list_folders()
    # And for as long after, which a reload of the page takes.
    with pytest.raises(LostAccess, match="signing in"):
        await service.client.list_folders()
    assert signin.signing_in and len(browsers) == 1
    await signin.cancel()


async def test_an_outlook_sign_in_never_gives_way(service, signin, browsers, monkeypatch):
    monkeypatch.setattr(signin_module, "UNWATCHED_SECONDS", 0.0)
    connect(service, expires_in=10)
    signin.at = {"outlook": "form"}
    await signin.begin()
    with pytest.raises(LostAccess, match="signing in"):
        await service.client.list_folders()
    assert signin.signing_in and len(browsers) == 1
    await signin.cancel()


async def test_nothing_is_ended_for_a_renewal_that_cannot_work(service, signin, browsers, monkeypatch):
    await left_open(service, signin, monkeypatch)
    signin._refused["outlook"] = service.store.connection
    await asyncio.sleep(0.25)
    with pytest.raises(LostAccess):
        await service.client.list_folders()
    assert signin.signing_in and len(browsers) == 1
    await signin.cancel()


def test_a_call_with_a_renewal_fits_in_the_bridges_time():
    assert signin_module.RENEW_TOTAL_SECONDS < SHAREPOINT_TOOL_SECONDS < 60


# ── the sealed session ───────────────────────────────────────────────────────


def test_the_session_is_sealed_and_belongs_to_one_account(service, settings):
    connect(service)
    turn_on(service, "/sites/finance")
    blob = open(settings.sharepoint_path, "rb").read()
    for value in (*NAMES.values(), "rtfa-canary", SITES, "oid-1"):
        assert value.encode() not in blob
    with pytest.raises(crypto.CryptoError):  # the kinds of file don't open as each other
        crypto.open_sealed(service.store.key, blob)
    hosts = (SITES, ONEDRIVE)
    assert SharepointSession(settings, service.store, hosts).cookies(SITES) == service.sharepoint.cookies(SITES)
    # The same account signs in again: it stays. Another one: it is deleted on load.
    service.connect(session())
    assert service.sharepoint.cookies(SITES) is not None
    service.store.set(session(account="hal@example.com", oid="oid-2"))
    assert SharepointSession(settings, service.store, hosts).cookies(SITES) is None
    assert not os.path.exists(settings.sharepoint_path)


def test_a_file_that_cannot_be_read_or_is_not_wanted_is_deleted(service, settings):
    connect(service)
    turn_on(service, "/sites/finance")
    assert SharepointSession(settings, service.store, ()).cookies(SITES) is None
    assert not os.path.exists(settings.sharepoint_path)
    open(settings.sharepoint_path, "wb").write(b"x" * 100)
    assert SharepointSession(settings, service.store, (SITES,)).cookies(SITES) is None
    assert not os.path.exists(settings.sharepoint_path)


def test_connecting_another_mailbox_deletes_the_earlier_ones(service, settings):
    connect(service)
    turn_on(service, "/sites/finance")
    service.connect(session(account="hal@example.com", oid="oid-2"))
    assert service.sharepoint.cookies(SITES) is None and not os.path.exists(settings.sharepoint_path)


async def test_no_secret_of_either_reaches_the_volume_or_the_logs(service, signin, fake_sharepoint, settings, caplog):
    logs.setup()
    logging.getLogger().addHandler(caplog.handler)
    caplog.handler.addFilter(logs.SECRET_FILTER)
    caplog.set_level(logging.DEBUG)
    connect(service, expires_in=10)
    turn_on(service, "/sites/finance")
    signin.fresh = expire(fake_sharepoint)
    await service.client.list_folders()
    await listing(service)
    token = service.store.session.token
    secrets = [token, TOKEN, COOKIE, FRESH, "rtfa-canary-1234567890", *NAMES.values(), *signin.fresh.values(), "s" * 43]
    # Said on purpose, both sessions' current values are scrubbed.
    logging.getLogger("lollo_outlook.test").info("%s", " ".join([token, FRESH, *signin.fresh.values()]))
    logged = "\n".join(caplog.handler.format(r) for r in caplog.records)
    assert "[REDACTED]" in logged
    for name in os.listdir(settings.data_dir):
        data = open(os.path.join(settings.data_dir, name), "rb").read()
        assert not [s for s in secrets if s.encode() in data], name
    assert not [s for s in secrets if s in logged]


# ── each rule by itself, also where another one gives the same answer ─────────


def test_no_sharepoint_cookie_is_kept_with_outlooks_even_for_an_allowed_host():
    for domain in (SITES, f".{ONEDRIVE}", ".sharepoint.com", "Other.SharePoint.com"):
        assert not signin_module.kept_cookie(domain, [SITES, ONEDRIVE, "sharepoint.com", "other.sharepoint.com"])
    assert signin_module.kept_cookie(".login.microsoftonline.com", [])


def test_a_hosts_cookies_are_only_those_sharepoint_set():
    from lollo_outlook.sharepoint_session import host_cookies

    other = [{**fedauth(SITES), "domain": domain} for domain in (".com", "login.microsoftonline.com", "outlook.office.com", ONEDRIVE)]
    assert [c["domain"] for c in host_cookies(SITES, [*other, fedauth(SITES)])] == [fedauth(SITES)["domain"]]
