"""The web layer: pages per role, the frame-only document, the shell's API, the
owner's pages on the lollo host, access requests, the audiences, the MCP
endpoint (mini-apps/isolation, mini-apps/sharing, mini-apps/access-requests,
mini-apps/agent-tools)."""

from __future__ import annotations

import json
import re
from typing import Any

import anyio
import pytest
from conftest import EDITOR, ORIGIN, OWNER, OWNER_ORIGIN, PAGE_HTML, STRANGER, VIEWER, make_jwt, new_app, shared_app
from lollo_common.auth import Authenticator, AuthError
from starlette.testclient import TestClient

from lollo_mini_apps import config, lint
from lollo_mini_apps.app import create_app, create_owner_app
from lollo_mini_apps.document import Libraries, build
from lollo_mini_apps.service import Service

PAGE = {"sec-fetch-mode": "navigate", "sec-fetch-dest": "document", "sec-fetch-site": "none"}
FORM = {"sec-fetch-mode": "navigate", "sec-fetch-dest": "document", "sec-fetch-site": "same-origin", "origin": ORIGIN}
FRAME = {"sec-fetch-mode": "navigate", "sec-fetch-dest": "iframe", "sec-fetch-site": "same-origin"}
FETCH = {"sec-fetch-mode": "cors", "sec-fetch-dest": "empty", "sec-fetch-site": "same-origin", "origin": ORIGIN}


@pytest.fixture
def libs(settings) -> Libraries:
    import os

    os.makedirs(settings.libs_dir, exist_ok=True)
    with open(os.path.join(settings.libs_dir, "htm-preact-standalone.umd.js"), "w") as f:
        f.write("window.htmPreact={};/*PREACT*/")
    with open(os.path.join(settings.libs_dir, "chart.umd.min.js"), "w") as f:
        f.write("window.Chart=function(){};/*CHART*/")
    return Libraries(settings.libs_dir)


class Sent:
    """Records the notices the service hands to lollo-notifications."""

    def __init__(self) -> None:
        self.notices: list[Any] = []

    async def send(self, payload: object) -> bool:
        self.notices.append(payload)
        return True


@pytest.fixture
def sent() -> Sent:
    return Sent()


@pytest.fixture
def client(service: Service, authenticator: Authenticator, libs: Libraries, sent: Sent):
    with TestClient(create_app(service, authenticator, libs, sent), base_url=ORIGIN) as c:
        yield c


@pytest.fixture
def owner_client(service: Service, owner_authenticator: Authenticator):
    with TestClient(create_owner_app(service, owner_authenticator), base_url=OWNER_ORIGIN) as c:
        yield c


class As:
    """Requests as one signed-in person."""

    def __init__(
        self, client: TestClient, key: Any, authenticator: Authenticator, email: str, origin: str = ORIGIN, **claims: Any
    ):
        self.c = client
        self.email = email
        self.origin = origin
        self.jwt = make_jwt(key, email=email, **claims)
        self.csrf = authenticator.csrf_token(email)

    def h(self, extra: dict[str, str]) -> dict[str, str]:
        return {"cf-access-jwt-assertion": self.jwt, **extra}

    def page(self, path: str, **kw: Any):
        return self.c.get(path, headers=self.h(PAGE), follow_redirects=False, **kw)

    def frame(self, path: str):
        return self.c.get(path, headers=self.h(FRAME), follow_redirects=False)

    def form(self, path: str, data: dict[str, str] | None = None, csrf: str | None = None):
        body = {"csrf": self.csrf if csrf is None else csrf, **(data or {})}
        return self.c.post(path, headers=self.h({**FORM, "origin": self.origin}), data=body, follow_redirects=False)

    def call(self, app_id: str, call: str, headers: dict[str, str] | None = None, **args: Any):
        hdrs = self.h({**FETCH, "x-lollo-csrf": self.csrf, **(headers or {})})
        return self.c.post(f"/a/{app_id}/api", headers=hdrs, content=json.dumps({"call": call, "args": args}))


@pytest.fixture
def people(client, signing_key, authenticator):
    return {e: As(client, signing_key, authenticator, e) for e in (OWNER, EDITOR, VIEWER, STRANGER)}


@pytest.fixture
def lollo(owner_client, signing_key, owner_authenticator):
    """People on the lollo host, with its audience: the owner pages under /mini-apps/."""
    return {
        e: As(owner_client, signing_key, owner_authenticator, e, origin=OWNER_ORIGIN, aud=["aud-lollo"])
        for e in (OWNER, EDITOR)
    }


# -- sign-in ----------------------------------------------------------------------
def test_any_email_is_admitted_only_when_asked(settings, signing_key):
    public = signing_key.public_key()
    token = make_jwt(signing_key, email=STRANGER)
    open_auth = Authenticator(settings, key_resolver=lambda t: public, any_email=True)
    closed = Authenticator(settings, key_resolver=lambda t: public)

    async def run():
        assert await open_auth.email({"cf-access-jwt-assertion": token}) == STRANGER
        with pytest.raises(AuthError, match="may not use this stack"):
            await closed.email({"cf-access-jwt-assertion": token})

    anyio.run(run)


def test_another_audience_is_refused(client, signing_key, authenticator, service):
    lollo = As(client, signing_key, authenticator, OWNER, aud=["aud-lollo"])
    assert lollo.page("/").status_code == 403
    assert client.get("/", headers=PAGE).status_code == 403


# -- the area ---------------------------------------------------------------------
def test_owner_sees_every_app_and_its_state(people, lollo, service):
    a = shared_app(service)
    service.save_version(a, PAGE_HTML)
    p = new_app(service, name="Private one")
    r = people[OWNER].page("/")
    assert r.status_code == 200
    assert "Shopping list" in r.text and "Private one" in r.text and "draft to publish" in r.text
    # Managing is on the lollo host, never on the apps host.
    assert f'href="{OWNER_ORIGIN}/mini-apps/"' in r.text and "/manage" not in r.text
    r = lollo[OWNER].page("/mini-apps/")
    assert r.status_code == 200
    assert "shared with 2" in r.text and "draft to publish" in r.text and "private" in r.text
    assert f'href="/mini-apps/a/{p}"' in r.text and f'href="{ORIGIN}/a/{p}/"' in r.text
    assert 'href="/mini-apps/static/app.css"' in r.text


def test_an_invitee_sees_only_their_apps_and_a_stranger_none(people, service):
    a = new_app(service, name="Groceries")
    new_app(service, name="Budget")
    service.share(a, OWNER, VIEWER, "viewer")
    r = people[VIEWER].page("/")
    assert "Groceries" in r.text and "Budget" not in r.text and "Shared with you" in r.text
    r = people[STRANGER].page("/")
    assert r.status_code == 200 and "Groceries" not in r.text and "Nothing has been shared" in r.text


# -- the shell and the document --------------------------------------------------------
def test_the_shell_frames_the_app_with_a_sandbox_and_labels_it(people, service):
    a = shared_app(service)
    service.save_version(a, PAGE_HTML)
    r = people[OWNER].page(f"/a/{a}/")
    assert r.status_code == 200
    assert "script-src 'self'" in r.headers["content-security-policy"]
    assert 'sandbox="allow-scripts allow-forms"' in r.text
    # shell.js gives the frame its src once it counts the frame's loads
    assert f'data-src="/a/{a}/doc"' in r.text and ' src="/a/' not in r.text
    assert "made by an agent" in r.text and "version 2" in r.text and "draft, not published" in r.text
    r = people[EDITOR].page(f"/a/{a}/")
    assert "version 1" in r.text and "draft" not in r.text and "Manage" not in r.text


def test_the_document_has_the_sandbox_policy_and_inlined_scripts(people, service):
    a = new_app(service, libraries=["chart"])
    r = people[OWNER].frame(f"/a/{a}/doc")
    assert r.status_code == 200
    csp = r.headers["content-security-policy"]
    assert csp.startswith("sandbox allow-scripts allow-forms;")
    assert "allow-same-origin" not in csp and "allow-popups" not in csp and "allow-top-navigation" not in csp
    assert "connect-src 'none'" in csp and "form-action 'none'" in csp and f"frame-ancestors {ORIGIN}" in csp
    assert "script-src 'unsafe-inline';" in csp and "http" not in csp.replace(ORIGIN, "")
    assert "window.lollo" in r.text and "/*CHART*/" in r.text and "/*PREACT*/" not in r.text
    assert r.text.index("window.lollo") > r.text.index("<head>") and r.text.index("window.lollo") < r.text.index("<title>")
    assert r.headers["referrer-policy"] == "no-referrer"


def test_the_document_is_served_as_built(people, service):
    # no-transform: Cloudflare's Email Address Obfuscation would otherwise replace the address, and the
    # document's policy blocks the script that restores it.
    text = "<p>Questions: hal@example.com</p>"
    a = new_app(service, html=PAGE_HTML.replace("<p>hi</p>", text))
    r = people[OWNER].frame(f"/a/{a}/doc")
    assert r.status_code == 200 and text in r.text
    assert {d.strip() for d in r.headers["cache-control"].split(",")} == {"no-store", "no-transform"}


def test_a_direct_visit_to_the_document_goes_to_the_shell(people, service):
    a = new_app(service)
    r = people[OWNER].page(f"/a/{a}/doc")
    assert r.status_code == 303 and r.headers["location"] == f"/a/{a}/"
    r = people[OWNER].c.get(
        f"/a/{a}/doc",
        headers=people[OWNER].h({"sec-fetch-mode": "no-cors", "sec-fetch-dest": "script", "sec-fetch-site": "same-origin"}),
    )
    assert r.status_code == 403 and "<p>hi</p>" not in r.text
    r = people[OWNER].c.get(
        f"/a/{a}/doc", headers=people[OWNER].h({**FRAME, "sec-fetch-site": "cross-site"})
    )
    assert r.status_code == 403


def test_each_person_gets_their_version_of_the_document(people, service):
    a = shared_app(service)
    service.save_version(a, PAGE_HTML.replace("hi", "draft two"))
    assert "draft two" in people[OWNER].frame(f"/a/{a}/doc").text
    assert "draft two" not in people[VIEWER].frame(f"/a/{a}/doc").text
    assert people[STRANGER].frame(f"/a/{a}/doc").status_code == 403


@pytest.mark.parametrize(
    "html,expect",
    [
        ("<html><head><title>x</title></head></html>", "<html><head><script>"),
        ("<!DOCTYPE html><HTML lang=en><body>x</body></HTML>", "<HTML lang=en><head><script>"),
        ("<p>bare</p>", "<!doctype html><head><script>"),
    ],
)
def test_scripts_go_where_a_head_starts(libs, html, expect):
    assert expect in build(html, [], libs)


def test_libraries_that_would_break_an_inline_script_are_refused(settings, libs):
    import os

    with open(os.path.join(settings.libs_dir, "chart.umd.min.js"), "w") as f:
        f.write("var s='</script>';")
    with pytest.raises(ValueError, match="chart"):
        Libraries(settings.libs_dir)


# -- the shell's API ----------------------------------------------------------------------
def test_the_api_round_trips_data_with_roles(people, service):
    a = shared_app(service)
    who = people[VIEWER].call(a, "whoami").json()["result"]
    assert who == {"email": VIEWER, "role": "viewer", "version": 1, "draft": False, "preview": False}
    r = people[EDITOR].call(a, "put", scope="shared", collection="items", id=None, value={"n": "milk"}, rev=None)
    assert r.status_code == 200
    rec = r.json()["result"]
    listed = people[VIEWER].call(a, "list", scope="shared", collection="items").json()["result"]
    assert listed == [rec]
    r = people[VIEWER].call(a, "put", scope="shared", collection="items", id="x", value=1, rev=None)
    assert r.status_code == 403 and r.json()["error"]["kind"] == "denied"
    r = people[OWNER].call(a, "put", scope="shared", collection="items", id=rec["id"], value={"n": "eggs"}, rev=0)
    assert r.status_code == 409 and r.json()["error"]["current"] == rec
    assert people[OWNER].call(a, "delete", scope="shared", collection="items", id=rec["id"], rev=rec["rev"]).json() == {
        "result": None
    }
    r = people[OWNER].call(a, "list", scope="submissions", collection="items")
    assert r.status_code == 400 and "shared, mine, each" in r.json()["error"]["message"]


def test_the_api_stamps_entries_with_the_signed_in_person(people, service, caplog):
    a = shared_app(service)
    with caplog.at_level("DEBUG"):
        r = people[VIEWER].call(
            a, "put", scope="each", collection="answers", id="me", value={"by": OWNER, "n": "secret-value"}, rev=None,
            by=OWNER, person=OWNER, email=OWNER,
        )
        assert r.status_code == 200
        rec = r.json()["result"]
        assert rec["by"] == VIEWER and rec["value"]["by"] == OWNER
        people[EDITOR].call(a, "put", scope="each", collection="answers", id="me", value=2, rev=None)
        listed = people[OWNER].call(a, "list", scope="each", collection="answers", by=OWNER).json()["result"]
        assert [(x["id"], x["by"]) for x in listed] == [("me", EDITOR), ("me", VIEWER)]
        # Nobody reads or deletes another's by naming them.
        got = people[EDITOR].call(a, "get", scope="each", collection="answers", id="me", by=VIEWER).json()["result"]
        assert got["by"] == EDITOR
        r = people[OWNER].call(a, "delete", scope="each", collection="answers", id="me", rev=rec["rev"], by=VIEWER)
        assert r.status_code == 409 and r.json()["error"]["current"] is None
        r = people[EDITOR].call(a, "put", scope="each", collection="answers", id="me", value=3, rev=0)
        assert r.status_code == 409 and r.json()["error"]["current"]["by"] == EDITOR
        assert people[VIEWER].call(a, "delete", scope="each", collection="answers", id="me", rev=rec["rev"]).json() == {
            "result": None
        }
        for scope in ("shared", "mine"):
            r = people[EDITOR].call(a, "put", scope=scope, collection="answers", id="me", value=1, rev=None)
            assert set(r.json()["result"]) == {"id", "rev", "value"}
            [one] = people[EDITOR].call(a, "list", scope=scope, collection="answers").json()["result"]
            assert set(one) == {"id", "rev", "value"}
    # Logs carry no author, address or value.
    for text in (OWNER, EDITOR, VIEWER, "secret-value"):
        assert text not in caplog.text


def test_the_api_takes_calls_only_from_the_shells_script(people, service):
    a = new_app(service)
    owner = people[OWNER]
    assert owner.call(a, "whoami", headers={"x-lollo-csrf": "nope"}).status_code == 403
    assert owner.call(a, "whoami", headers={"sec-fetch-site": "cross-site"}).status_code == 403
    assert owner.call(a, "whoami", headers={"origin": "null"}).status_code == 403
    assert owner.call(a, "whoami", headers={"sec-fetch-dest": "iframe"}).status_code == 403
    assert people[STRANGER].call(a, "whoami").status_code == 403
    r = owner.c.post(f"/a/{a}/api", headers=owner.h({**FETCH, "x-lollo-csrf": owner.csrf}), content=b"[1]")
    assert r.status_code == 400
    assert owner.call(a, "eval").status_code == 400


def test_bodies_over_the_cap_are_refused(people, service):
    a = new_app(service)
    owner = people[OWNER]
    big = json.dumps({"call": "put", "args": {"value": "x" * (1024 * 1024)}})
    r = owner.c.post(f"/a/{a}/api", headers=owner.h({**FETCH, "x-lollo-csrf": owner.csrf}), content=big)
    assert r.status_code == 413


# -- the owner's pages ------------------------------------------------------------------
def test_owner_shares_and_revokes_on_the_page(people, lollo, service):
    a = new_app(service)
    r = lollo[OWNER].form(f"/mini-apps/a/{a}/share", {"email": EDITOR, "role": "editor"})
    assert r.status_code == 303
    assert people[EDITOR].page(f"/a/{a}/").status_code == 200
    page = lollo[OWNER].page(f"/mini-apps/a/{a}").text
    assert EDITOR in page and "editor" in page
    lollo[OWNER].form(f"/mini-apps/a/{a}/unshare", {"email": EDITOR})
    assert people[EDITOR].page(f"/a/{a}/").status_code == 403


def test_forms_need_the_owner_the_token_and_the_origin(lollo, service, owner_client):
    a = shared_app(service)
    assert lollo[EDITOR].form(f"/mini-apps/a/{a}/share", {"email": STRANGER, "role": "viewer"}).status_code == 403
    assert lollo[EDITOR].page(f"/mini-apps/a/{a}").status_code == 403
    assert lollo[OWNER].form(f"/mini-apps/a/{a}/share", {"email": STRANGER, "role": "viewer"}, csrf="x").status_code == 403
    owner = lollo[OWNER]
    r = owner_client.post(
        f"/mini-apps/a/{a}/share",
        headers=owner.h({**FORM, "origin": "https://evil.example.com"}),
        data={"csrf": owner.csrf, "email": STRANGER, "role": "viewer"},
    )
    assert r.status_code == 403
    assert service.store.grant_role(a, STRANGER) is None


def test_publish_page_lists_the_steps_and_publishes(people, lollo, service):
    a = shared_app(service)
    service.save_version(
        a, PAGE_HTML, steps=[{"op": "drop_field", "collection": "products", "field": "legacy_code"}]
    )
    page = lollo[OWNER].page(f"/mini-apps/a/{a}").text
    assert "Removes the field legacy_code from every record of products." in page
    assert "Publish version 2" in page
    assert lollo[OWNER].form(f"/mini-apps/a/{a}/publish", {"version": "2"}).status_code == 303
    assert "version 2" in people[VIEWER].page(f"/a/{a}/").text


def test_restore_page_warns_then_restores(people, lollo, service):
    a = shared_app(service)
    people[EDITOR].call(a, "put", scope="mine", collection="p", id="x", value={"price": 1}, rev=None)
    service.save_version(a, PAGE_HTML, steps=[{"op": "rename_field", "collection": "p", "from": "price", "to": "cost"}])
    lollo[OWNER].form(f"/mini-apps/a/{a}/publish", {"version": "2"})
    page = lollo[OWNER].page(f"/mini-apps/a/{a}/restore/1").text
    assert "puts back the data from" in page and "1 person" in page
    snap = re.search(r'name="snapshot" value="(\d+)"', page).group(1)
    assert lollo[OWNER].form(f"/mini-apps/a/{a}/restore/1", {"snapshot": snap}).status_code == 303
    rec = people[EDITOR].call(a, "get", scope="mine", collection="p", id="x").json()["result"]
    assert rec["value"] == {"price": 1}


def test_delete_says_how_many_people_have_data_then_deletes(people, lollo, service):
    a = shared_app(service)
    people[VIEWER].call(a, "put", scope="mine", collection="p", id="x", value=1, rev=None)
    page = lollo[OWNER].page(f"/mini-apps/a/{a}/delete").text
    assert "1 person has their own data in it" in page and "2 people lose access" in page
    assert lollo[OWNER].form(f"/mini-apps/a/{a}/delete").status_code == 303
    assert people[OWNER].page(f"/a/{a}/").status_code == 403


def test_delete_counts_people_with_only_entries(people, lollo, service):
    a = shared_app(service)
    for who in (EDITOR, VIEWER):
        people[who].call(a, "put", scope="each", collection="answers", id="me", value=1, rev=None)
    page = lollo[OWNER].page(f"/mini-apps/a/{a}/delete").text
    assert "2 people have their own data in it" in page


def test_the_sharing_section_says_addresses_show(lollo, service):
    page = lollo[OWNER].page(f"/mini-apps/a/{new_app(service)}").text
    sharing = page[page.index("<h2>Sharing</h2>") : page.index("<h2>Versions</h2>")]
    assert "may see the email address of every person who writes to it" in sharing
    assert "Remove entries" not in page  # nobody has any


def test_owner_removes_one_persons_entries_after_a_confirmation(people, lollo, service, caplog):
    a = shared_app(service)
    for who, n in ((EDITOR, 1), (VIEWER, 2)):
        for i in range(n):
            people[who].call(a, "put", scope="each", collection="answers", id=f"r{i}", value=1, rev=None)
    # Revoking keeps the entries, and the page still offers to remove them.
    lollo[OWNER].form(f"/mini-apps/a/{a}/unshare", {"email": VIEWER})
    page = lollo[OWNER].page(f"/mini-apps/a/{a}").text
    assert "1 entry" in page and "2 entries" in page
    link = f"/mini-apps/a/{a}/entries?person={VIEWER.replace('@', '%40')}"
    assert f'href="{link}"' in page
    with caplog.at_level("DEBUG", logger="lollo_mini_apps"):
        confirm = lollo[OWNER].page(link).text
        assert f"2 entries by {VIEWER}" in confirm and f'name="person" value="{VIEWER}"' in confirm
        assert len(people[EDITOR].call(a, "list", scope="each", collection="answers").json()["result"]) == 3
        r = lollo[OWNER].form(f"/mini-apps/a/{a}/entries", {"person": VIEWER})
    assert r.status_code == 303 and r.headers["location"] == f"/mini-apps/a/{a}?done=entries-removed"
    assert "Entries removed." in lollo[OWNER].page(r.headers["location"]).text
    left = people[EDITOR].call(a, "list", scope="each", collection="answers").json()["result"]
    assert [x["by"] for x in left] == [EDITOR]
    assert f"entries removed app={a}" in caplog.text and VIEWER not in caplog.text
    # Nothing left to remove: neither page nor form pretends there is.
    assert lollo[OWNER].page(link).status_code == 404
    assert lollo[OWNER].form(f"/mini-apps/a/{a}/entries", {"person": VIEWER}).status_code == 404
    assert lollo[OWNER].page(f"/mini-apps/a/{a}/entries").status_code == 404


def test_removing_entries_needs_the_owner_the_token_and_the_origin(people, lollo, service, owner_client):
    a = shared_app(service)
    people[VIEWER].call(a, "put", scope="each", collection="answers", id="me", value=1, rev=None)
    owner, path, body = lollo[OWNER], f"/mini-apps/a/{a}/entries", {"person": VIEWER}
    assert lollo[EDITOR].form(path, body).status_code == 403
    assert lollo[EDITOR].page(f"{path}?person={VIEWER}").status_code == 403
    assert owner.form(path, body, csrf="x").status_code == 403
    evil = {"origin": "https://evil.example.com"}
    for bad in (evil, {"sec-fetch-site": "cross-site"}, {"sec-fetch-site": "same-site"}):
        r = owner_client.post(
            path, headers=owner.h({**FORM, "origin": OWNER_ORIGIN, **bad}), data={"csrf": owner.csrf, **body}
        )
        assert r.status_code == 403, bad
    # The apps host, where anyone signs in, has no such route.
    for p in (f"/a/{a}/entries", path):
        assert people[OWNER].page(f"{p}?person={VIEWER}").status_code in (404, 405)
        assert people[OWNER].form(p, body).status_code in (404, 405)
    assert service.entries(a, OWNER) == [(VIEWER, 1)]


def test_export_downloads_shared_and_the_owners_own(people, lollo, service):
    a = shared_app(service)
    people[OWNER].call(a, "put", scope="shared", collection="items", id="milk", value=1, rev=None)
    people[EDITOR].call(a, "put", scope="mine", collection="p", id="x", value="editor-private", rev=None)
    r = lollo[OWNER].form(f"/mini-apps/a/{a}/export")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    assert r.json()["shared"] == {"items": [{"id": "milk", "value": 1}]} and "editor-private" not in r.text


def test_agent_text_is_escaped(people, lollo, service):
    a = new_app(service, name="<script>alert(1)</script>", agent="<b>bot</b>")
    for who, path in ((people, "/"), (people, f"/a/{a}/"), (lollo, f"/mini-apps/a/{a}"), (lollo, "/mini-apps/")):
        text = who[OWNER].page(path).text
        assert "<script>alert(1)" not in text
    assert "&lt;b&gt;bot&lt;/b&gt;" in lollo[OWNER].page(f"/mini-apps/a/{a}").text


def test_static_files_need_a_sign_in(people, client):
    assert client.get("/static/shell.js").status_code == 403
    assert people[OWNER].c.get("/static/shell.js", headers={"cf-access-jwt-assertion": people[OWNER].jwt}).status_code == 200


# -- MCP ----------------------------------------------------------------------------
MCP_HEADERS = {"accept": "application/json, text/event-stream", "content-type": "application/json"}


def mcp(client: TestClient, method: str, params: dict[str, Any], host: str = "lollo-mini-apps:8000", **extra: str):
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    return client.post(f"http://{host}/mcp", headers={**MCP_HEADERS, **extra}, content=json.dumps(body))


def tool(client: TestClient, tool_name: str, **args: Any) -> dict[str, Any]:
    r = mcp(client, "tools/call", {"name": tool_name, "arguments": args})
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    return result.get("structuredContent") or json.loads(result["content"][0]["text"])


def test_the_tools_are_code_only(client):
    r = mcp(client, "tools/list", {})
    names = sorted(t["name"] for t in r.json()["result"]["tools"])
    assert names == ["app_create", "app_get", "app_list", "app_save_version", "app_versions"]


def test_no_tool_shows_or_removes_entries(client, people, service):
    a = shared_app(service)
    people[VIEWER].call(a, "put", scope="each", collection="answers", id="me", value="viewer's answer", rev=None)
    for name, args in (("app_list", {}), ("app_get", {"app_id": a}), ("app_versions", {"app_id": a})):
        text = json.dumps(tool(client, name, **args))
        assert VIEWER not in text and "answer" not in text and '"by"' not in text, name
    assert service.entries(a, OWNER) == [(VIEWER, 1)]


def test_mcp_refuses_the_tunnels_host_and_browsers(client):
    assert mcp(client, "tools/list", {}, host="alfred-apps.example.com").status_code >= 400
    assert mcp(client, "tools/list", {}, origin=ORIGIN).status_code >= 400


def test_a_version_at_the_limit_fits_the_body_cap_even_escaped(client):
    # Quotes double when JSON-escaped: the worst ordinary HTML does. A file at
    # the limit still reaches the service, and one byte more gets its message,
    # never a bare 413 from the body cap (config.MAX_VERSION_BYTES).
    head = "<!doctype html><html><head><title>q</title></head><body><p>"
    tail = "</p></body></html>"
    fill = config.MAX_VERSION_BYTES - len(head) - len(tail)
    html = head + '"' * fill + tail
    assert len(html.encode()) == config.MAX_VERSION_BYTES
    out = tool(client, "app_create", name="Quotes", html=html, note="n" * 2000)
    assert "app_id" in out, out
    over = tool(client, "app_save_version", app_id=out["app_id"], html=head + '"' * (fill + 1) + tail)
    assert "version size limit" in over["error"]


def test_tools_create_save_and_read(client, lollo):
    out = tool(client, "app_create", name="Shopping", html=PAGE_HTML, libraries=["preact"], agent="Helper")
    assert out["url"] == f"{ORIGIN}/a/{out['app_id']}/" and out["live"] is True
    assert out["manage_url"] == f"{OWNER_ORIGIN}/mini-apps/a/{out['app_id']}"
    a = out["app_id"]
    lollo[OWNER].form(f"/mini-apps/a/{a}/share", {"email": VIEWER, "role": "viewer"})
    saved = tool(client, "app_save_version", app_id=a, html=PAGE_HTML + "<!-- 2 -->")
    assert saved["live"] is False and "publishes" in saved["message"]
    got = tool(client, "app_get", app_id=a)
    assert got["version"] == 2 and got["published"] == 1 and got["html"].endswith("<!-- 2 -->")
    assert "grants" not in json.dumps(got) and VIEWER not in json.dumps(got)
    assert tool(client, "app_list")["apps"][0]["draft_waiting"] is True
    assert [v["version"] for v in tool(client, "app_versions", app_id=a)["versions"]] == [2, 1]


def test_tools_return_warnings_that_are_never_kept(client, lollo, caplog):
    # mini-apps/agent-tools: warnings are told, never kept.
    bad = PAGE_HTML.replace("<p>hi</p>", "<script>confirm('Apagar tudo?'); fetch('/x')</script>")
    with caplog.at_level("DEBUG"):
        out = tool(client, "app_create", name="Poll", html=bad)
        assert out["warnings"] == [lint.SAY_DIALOGS, lint.SAY_NETWORK]
        saved = tool(client, "app_save_version", app_id=out["app_id"], html=bad)
        assert saved["warnings"] == out["warnings"] and "2 warnings" in saved["message"]
        assert tool(client, "app_save_version", app_id=out["app_id"], html=PAGE_HTML)["warnings"] == []
    for text in ("sandbox", "no network", "Apagar", "confirm(", "fetch("):
        assert text not in caplog.text
    page = lollo[OWNER].page(f"/mini-apps/a/{out['app_id']}").text
    assert "sandbox" not in page and "no network" not in page


def test_refused_saves_say_why(client):
    a = tool(client, "app_create", name="S", html=PAGE_HTML)["app_id"]
    assert "KiB" in tool(client, "app_save_version", app_id=a, html="x" * (600 * 1024))["error"]
    assert "rename_field" in tool(client, "app_save_version", app_id=a, html=PAGE_HTML, steps=[{"op": "run_script"}])[
        "error"
    ]
    assert "preact, chart" in tool(client, "app_save_version", app_id=a, html=PAGE_HTML, libraries=["jquery"])["error"]


# -- two listeners: the owner pages on the lollo host (mini-apps/isolation) ----------------
def test_the_owner_pages_take_only_the_lollos_audience_and_people(lollo, owner_client, signing_key, owner_authenticator, service):
    a = new_app(service)
    assert lollo[OWNER].page("/mini-apps/").status_code == 200
    # A token for the apps host, where anyone signs in, never opens them.
    apps_token = As(owner_client, signing_key, owner_authenticator, OWNER, origin=OWNER_ORIGIN)
    assert apps_token.page("/mini-apps/").status_code == 403
    assert apps_token.page(f"/mini-apps/a/{a}").status_code == 403
    # Only ALLOWED_USERS, even with the lollo's audience.
    assert lollo[EDITOR].page("/mini-apps/").status_code == 403
    assert lollo[EDITOR].page("/mini-apps/requests").status_code == 403


def test_the_owner_listener_serves_no_app_and_no_tools(lollo, owner_client, service):
    a = new_app(service)
    for path in (f"/a/{a}/", f"/a/{a}/doc", "/", f"/mini-apps/a/{a}/doc", "/static/shell.js"):
        assert lollo[OWNER].page(path).status_code == 404, path
    assert mcp(owner_client, "tools/list", {}).status_code == 404


def test_the_apps_host_has_no_owner_pages(people, service):
    a = new_app(service)
    for path in (f"/a/{a}/manage", "/mini-apps/", f"/mini-apps/a/{a}", "/requests"):
        assert people[OWNER].page(path).status_code in (404, 405), path
    assert people[OWNER].form(f"/a/{a}/share", {"email": STRANGER, "role": "viewer"}).status_code in (404, 405)
    assert service.store.grant_role(a, STRANGER) is None


def test_the_shells_manage_link_opens_the_apps_page_on_the_lollo_host(people, service):
    a = new_app(service)
    assert f'href="{OWNER_ORIGIN}/mini-apps/a/{a}"' in people[OWNER].page(f"/a/{a}/").text


def test_only_the_owner_pages_link_to_the_lollo_page(people, lollo, service):
    link = '<a class="topbar-note" href="/">Lollo Rozzo</a>'
    a = new_app(service)
    for path, status in (("", 200), (f"a/{a}", 200), ("requests", 200), ("a/zzzzzzzzzzzz", 404)):
        r = lollo[OWNER].page(f"/mini-apps/{path}")
        assert r.status_code == status and r.text.count(link) == 1, path
    # On the apps host "/" is the list of apps, and most people there can't open the lollo host.
    for who, path, status in (
        (OWNER, "/", 200),
        (OWNER, f"/a/{a}/", 200),
        (STRANGER, "/", 200),
        (STRANGER, f"/a/{a}/", 403),
    ):
        r = people[who].page(path)
        assert r.status_code == status and "topbar-note" not in r.text, (who, path)


def test_settings_refuse_one_audience_or_origin_for_both_listeners():
    env = {
        "CF_ACCESS_TEAM_DOMAIN": "team1",
        "CF_ACCESS_AUD": "aud-apps",
        "OWNER_ACCESS_AUD": "aud-lollo",
        "ALLOWED_USERS": OWNER,
        "PUBLIC_ORIGIN": ORIGIN,
        "OWNER_ORIGIN": OWNER_ORIGIN,
    }
    assert config.Settings.from_env(env).owner_access.audience == "aud-lollo"
    for key, value in (("OWNER_ACCESS_AUD", "aud-apps"), ("OWNER_ORIGIN", ORIGIN), ("OWNER_ACCESS_AUD", "")):
        with pytest.raises(config.ConfigError):
            config.Settings.from_env({**env, key: value})


# -- access requests (mini-apps/access-requests) --------------------------------------
def answer(r) -> tuple[int, str, dict[str, str]]:
    headers = {k: v for k, v in r.headers.items() if k not in ("date", "content-length")}
    return r.status_code, r.text, headers


def test_no_access_offers_the_button_the_same_for_a_real_and_an_unknown_app(people, service):
    a = new_app(service, name="Secret plans")
    r1 = people[STRANGER].page(f"/a/{a}/")
    r2 = people[STRANGER].page("/a/zzzzzzzzzzzz/")
    assert answer(r1) == answer(r2)
    assert r1.status_code == 403 and "Request access" in r1.text and 'action="request"' in r1.text
    assert a not in r1.text and "Secret plans" not in r1.text
    # The start page names no app, and offers no button.
    assert "Request access" not in people[STRANGER].page("/").text


def test_a_request_answers_the_same_whatever_happens_and_notifies_after(people, service, sent):
    a = new_app(service, name="Budget")
    stranger = people[STRANGER]
    first = stranger.form(f"/a/{a}/request")
    assert first.status_code == 200 and "Request sent" in first.text
    assert sent.notices == [
        {
            "title": "Access request",
            "body": f'{STRANGER} asks to use "Budget"',
            "url": "/mini-apps/requests",
            "tag": f"mini-apps-request-{a}",
        }
    ]
    again = stranger.form(f"/a/{a}/request")
    unknown = stranger.form("/a/zzzzzzzzzzzz/request")
    assert answer(first) == answer(again) == answer(unknown)
    assert len(sent.notices) == 1
    [(r, _)] = service.requests(OWNER)
    assert r.email == STRANGER


def test_a_request_takes_the_email_from_the_token_never_the_form(people, service):
    a = new_app(service)
    people[STRANGER].form(f"/a/{a}/request", {"email": "victim@example.com"})
    assert [r.email for r, _ in service.requests(OWNER)] == [STRANGER]


def test_a_request_needs_the_token_and_the_origin(people, service, client, sent):
    a = new_app(service)
    stranger = people[STRANGER]
    assert stranger.form(f"/a/{a}/request", csrf="x").status_code == 403
    r = client.post(
        f"/a/{a}/request",
        headers=stranger.h({**FORM, "origin": "https://evil.example.com"}),
        data={"csrf": stranger.csrf},
    )
    assert r.status_code == 403
    assert service.requests(OWNER) == [] and sent.notices == []


def test_the_owner_answers_requests_on_the_lollo_host(people, lollo, service):
    a = new_app(service, name="Budget")
    people[STRANGER].form(f"/a/{a}/request")
    people[EDITOR].form(f"/a/{a}/request")
    assert "2 access requests wait" in lollo[OWNER].page("/mini-apps/").text
    assert "2 asking" in lollo[OWNER].page("/mini-apps/").text
    assert "2 people ask to use this app" in lollo[OWNER].page(f"/mini-apps/a/{a}").text
    page = lollo[OWNER].page("/mini-apps/requests").text
    assert STRANGER in page and EDITOR in page and "Budget" in page
    # The whole body is in Cloudflare's email_off region, so no address is obfuscated.
    start, end = page.index("<!--email_off-->"), page.index("<!--/email_off-->")
    assert start < page.index(STRANGER) < end and start < page.index(f"Signed in as {OWNER}") < end
    ids = re.findall(r'action="/mini-apps/requests/(\d+)/approve"', page)
    assert len(ids) == 2
    r = lollo[OWNER].form(f"/mini-apps/requests/{ids[0]}/approve", {"role": "editor"})
    assert r.status_code == 303 and r.headers["location"] == "/mini-apps/requests?done=approved"
    assert lollo[OWNER].form(f"/mini-apps/requests/{ids[1]}/decline").status_code == 303
    assert people[STRANGER].page(f"/a/{a}/").status_code == 200
    assert service.view(a, STRANGER).role == "editor"
    assert people[EDITOR].page(f"/a/{a}/").status_code == 403
    assert "No one is waiting" in lollo[OWNER].page("/mini-apps/requests").text
    # An answered request can't be answered again.
    assert lollo[OWNER].form(f"/mini-apps/requests/{ids[0]}/approve", {"role": "viewer"}).status_code == 404


def test_request_logs_carry_the_app_and_the_outcome_never_the_email(people, lollo, service, caplog):
    a = new_app(service)
    with caplog.at_level("INFO", logger="lollo_mini_apps"):
        people[STRANGER].form(f"/a/{a}/request")
        people[STRANGER].form("/a/zzzzzzzzzzzz/request")
        [(r, _)] = service.requests(OWNER)
        lollo[OWNER].form(f"/mini-apps/requests/{r.id}/decline")
    text = caplog.text
    assert f"app={a} outcome=stored" in text and "outcome=dropped" in text and "request declined" in text
    assert STRANGER not in text


def test_a_request_is_kept_when_the_notifications_service_is_down(service, authenticator, libs, signing_key):
    from lollo_common.notify import Notifier

    async def down(url: str, body: bytes, headers: Any, timeout: float) -> int:
        raise ConnectionRefusedError

    notifier = Notifier("mini-apps", "e5" * 32, transport=down)
    with TestClient(create_app(service, authenticator, libs, notifier), base_url=ORIGIN) as c:
        a = new_app(service)
        r = As(c, signing_key, authenticator, STRANGER).form(f"/a/{a}/request")
    assert r.status_code == 200 and "Request sent" in r.text
    assert [req.email for req, _ in service.requests(OWNER)] == [STRANGER]
