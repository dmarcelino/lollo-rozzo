"""SharePoint's client: what it sends, and what an answer means (openspec
sharepoint-read-only, D5)."""

from __future__ import annotations

import ast
import inspect
import time
from email.utils import formatdate

import httpx
import pytest

from lollo_outlook import sharepoint_client
from lollo_outlook.config import MAX_SHAREPOINT_FILE_BYTES
from lollo_outlook.sharepoint_client import NoAccess, NotFound, SharepointClient, SharepointError, TooLarge
from lollo_outlook.sharepoint_paths import read
from lollo_outlook.tokens import LostAccess

from .conftest import COOKIE, TOKEN, connect
from .sharepoint import NAMES, ONEDRIVE, SITES, fedauth, rtfa, turn_on

pytestmark = pytest.mark.anyio

FOLDER = read("/sites/finance/Shared Documents", SITES)


@pytest.fixture
def client(service):
    connect(service)
    turn_on(service, "/sites/finance")
    renewed = []

    async def renewer(host, connection, used):
        renewed.append(host)

    service.sharepoint_client.use_renewer(renewer, lambda host: False)
    service.sharepoint_client.renewed = renewed
    return service.sharepoint_client


def answering(fake, status, **headers):
    fake.status = [("GetFolder", httpx.Response(status, json={}, headers={k.replace("_", "-"): v for k, v in headers.items()}))]


@pytest.mark.parametrize(
    ("status", "location"),
    [
        (401, ""),
        (302, "https://login.microsoftonline.com/common/oauth2/authorize?x=1"),
        (302, "https://LOGIN.microsoftonline.com/x"),
        (307, "https://login.windows.net/x"),
        (302, "https://login.live.com/x"),
        (302, "/_forms/default.aspx?ReturnUrl=%2f"),
        (302, f"https://{SITES}/sites/finance/_layouts/15/Authenticate.aspx?Source=x"),
    ],
)
async def test_an_expired_session_is_renewed_once_and_asked_once_more(client, fake_sharepoint, status, location):
    answering(fake_sharepoint, status, location=location)
    with pytest.raises(SharepointError, match="again after a new sign-in"):
        await client.folder(FOLDER)
    assert client.renewed == [SITES] and len(fake_sharepoint.requests) == 2


@pytest.mark.parametrize(
    "location",
    ["https://evil.example.net/x", "http://169.254.169.254/", f"https://{ONEDRIVE}/x", f"https://{SITES}/sites/hr", "https://login.microsoftonline.com.example.net/", "https://[bad", ""],
)
async def test_another_redirect_is_an_error_and_not_followed(client, fake_sharepoint, location):
    answering(fake_sharepoint, 302, location=location)
    with pytest.raises(SharepointError, match="not followed"):
        await client.folder(FOLDER)
    assert client.renewed == [] and len(fake_sharepoint.requests) == 1


async def test_403_asks_whose_session_it_is_once(client, fake_sharepoint):
    fake_sharepoint.no_access.add("/sites/finance")
    with pytest.raises(NoAccess):
        await client.folder(FOLDER)
    assert client.renewed == [] and len(fake_sharepoint.requests) == 2
    fake_sharepoint.status = [("currentuser", httpx.Response(403, json={}))]
    with pytest.raises(SharepointError, match="again after a new sign-in"):
        await client.folder(FOLDER)
    assert client.renewed == [SITES]


async def test_not_found_and_other_errors(client, fake_sharepoint):
    answering(fake_sharepoint, 404)
    with pytest.raises(NotFound):
        await client.folder(FOLDER)
    fake_sharepoint.status = []
    with pytest.raises(NotFound, match="folder was not found"):  # 200, empty, Exists: false
        await client.folder(read("/sites/finance/Nowhere", SITES))
    answering(fake_sharepoint, 500)
    with pytest.raises(SharepointError, match="HTTP 500"):
        await client.folder(FOLDER)
    fake_sharepoint.status = [("GetFolder", httpx.Response(200, text="<html>"))]
    with pytest.raises(SharepointError, match="could not be read"):
        await client.folder(FOLDER)


@pytest.mark.parametrize("status", [429, 503])
@pytest.mark.parametrize(
    ("wait", "said"),
    [("30", "in 30 seconds"), ("", "in a few minutes"), ("soon", "in a few minutes"), ("-5", "in a few minutes"), ("999999", "in 86400 seconds")],
)
async def test_slowing_down_is_passed_on_and_not_repeated(client, fake_sharepoint, status, wait, said):
    answering(fake_sharepoint, status, retry_after=wait)
    with pytest.raises(SharepointError, match=said):
        await client.folder(FOLDER)
    assert len(fake_sharepoint.requests) == 1 and client.renewed == []


async def test_a_wait_given_as_a_date(client, fake_sharepoint):
    answering(fake_sharepoint, 429, retry_after=formatdate(time.time() + 60, usegmt=True))
    with pytest.raises(SharepointError, match=r"in (5[89]|60) seconds"):
        await client.folder(FOLDER)


# ── what goes out ────────────────────────────────────────────────────────────


async def test_a_host_gets_only_the_cookies_that_cover_it(service, client, fake_sharepoint):
    def kept(name, domain, path="/", expires=-1):
        return {"name": name, "value": f"{name}-value", "domain": domain, "path": path, "expires": expires}

    everything = [
        fedauth(SITES),
        fedauth(ONEDRIVE),
        rtfa(),
        kept("dotted", f".{SITES}"),
        kept("finance", SITES, "/sites/finance"),
        kept("hr", SITES, "/sites/hr"),
        kept("fin", SITES, "/sites/fin"),
        kept("old", SITES, expires=1),
        kept("ESTSAUTH", ".login.microsoftonline.com"),
        kept("OutlookSession", "outlook.office.com"),
        kept("other", ".other.sharepoint.com"),
    ]
    for host in NAMES:
        service.sharepoint.keep(service.store.connection, host, everything)
    fake_sharepoint.folders.add("/personal/alfred_example_com/Documents")
    await client.folder(FOLDER)
    await client.folder(read("/personal/alfred_example_com/Documents", SITES))
    sent = {r.url.host: {c.split("=")[0]: c.split("=", 1)[1] for c in r.headers["cookie"].split("; ")} for r in fake_sharepoint.requests}
    assert set(sent[SITES]) == {"FedAuth", "rtFa", "dotted", "finance"} and sent[SITES]["FedAuth"] == NAMES[SITES]
    assert set(sent[ONEDRIVE]) == {"FedAuth", "rtFa"} and sent[ONEDRIVE]["FedAuth"] == NAMES[ONEDRIVE]
    for request in fake_sharepoint.requests:
        assert TOKEN not in str(request.headers) and COOKIE not in str(request.headers)


async def test_a_cookie_an_answer_sets_is_not_sent_back(service, client, fake_sharepoint):
    fake_sharepoint.status = [("Exists", httpx.Response(200, json={"Exists": True}, headers={"set-cookie": "planted=1; Path=/"}))]
    await client.folder(FOLDER)
    assert len(fake_sharepoint.requests) == 3
    assert not [r for r in fake_sharepoint.requests if "planted" in r.headers["cookie"]]


@pytest.mark.parametrize(
    ("host", "url"),
    [
        (SITES, f"http://{SITES}/_api/web"),
        (SITES, f"https://{ONEDRIVE}/_api/web"),
        (SITES, f"https://{SITES}:8443/_api/web"),
        (SITES, f"https://a@{SITES}/_api/web"),
        ("evil.example.net", "https://evil.example.net/_api/web"),
        ("other.sharepoint.com", "https://other.sharepoint.com/_api/web"),
    ],
)
async def test_nothing_is_sent_anywhere_else(client, fake_sharepoint, host, url):
    with pytest.raises(SharepointError, match="not on the user's SharePoint"):
        async with client._send(host, url, (fedauth(SITES),)):
            pass
    assert fake_sharepoint.requests == []


async def test_nothing_is_sent_while_it_is_off_or_not_connected(service, client, fake_sharepoint):
    service.sharepoint.clear()
    with pytest.raises(LostAccess):
        await client.folder(FOLDER)
    service.update_policy({"levels": {"sharepoint": None}})
    with pytest.raises(LostAccess):
        await client.folder(FOLDER)
    assert fake_sharepoint.requests == []


def test_only_get_can_be_sent():
    """One place makes a request, and its method is written out. Any other way httpx
    has to send one fails this test."""
    tree = ast.parse(inspect.getsource(sharepoint_client))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)]
    names = [n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "") for n in calls]
    [made] = [c for c, name in zip(calls, names, strict=True) if name == "Request"]
    assert isinstance(made.args[0], ast.Constant) and made.args[0].value == "GET"
    assert names.count("send") == 1
    of_http = [
        n.attr for n in ast.walk(tree)
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Attribute) and n.value.attr == "_http"
    ]
    assert sorted(of_http) == ["aclose", "send"]


def test_the_real_client_has_no_proxy_and_follows_nothing(service, monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example.com:8888")
    http = SharepointClient(service.store, service.sharepoint)._http
    assert http.follow_redirects is False and http.trust_env is False and http._mounts == {}


# ── a file is whole or nothing ───────────────────────────────────────────────


async def test_a_file_at_the_limit_is_whole_and_one_over_stops(client, fake_sharepoint):
    path = fake_sharepoint.put("/sites/finance/Shared Documents/a.bin", bytes(range(256)) * (MAX_SHAREPOINT_FILE_BYTES // 256))
    assert await client.content(read(path, SITES)) == fake_sharepoint.files[path]["data"]
    fake_sharepoint.put(path, b"x" * (20 * 1024 * 1024), stated=1024 * 1024)
    assert (await client.about(read(path, SITES))).size == 1024 * 1024
    with pytest.raises(TooLarge, match="8 MB"):
        await client.content(read(path, SITES))
    assert fake_sharepoint.stream.taken == MAX_SHAREPOINT_FILE_BYTES // 65536 + 1, "it stops there"


async def test_an_answer_that_unpacks_is_refused(client, fake_sharepoint):
    import gzip

    path = fake_sharepoint.put("/sites/finance/a.bin")
    fake_sharepoint.status = [("$value", httpx.Response(200, headers={"content-encoding": "gzip"}, content=gzip.compress(b"x" * 10)))]
    with pytest.raises(SharepointError, match="not asked for"):
        await client.content(read(path, SITES))
    assert fake_sharepoint.requests[-1].headers["accept-encoding"] == "identity"


async def test_a_network_failure_says_so_without_the_address(client, fake_sharepoint, caplog):
    def broken(request):
        raise httpx.ConnectError(f"no route to {request.url}")

    client._http = httpx.AsyncClient(transport=httpx.MockTransport(broken))
    caplog.set_level("DEBUG", "lollo_outlook")
    with pytest.raises(SharepointError, match="could not be reached") as raised:
        await client.folder(FOLDER)
    said = str(raised.value) + "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("lollo"))
    assert SITES not in said and "finance" not in said
