"""The web layer: pages per role, the frame-only document, the shell's API, the
owner's forms, the audience, the MCP endpoint (mini-apps/isolation,
mini-apps/sharing, mini-apps/agent-tools)."""

from __future__ import annotations

import json
import re
from typing import Any

import anyio
import pytest
from conftest import EDITOR, ORIGIN, OWNER, PAGE_HTML, STRANGER, VIEWER, make_jwt, new_app, shared_app
from lollo_common.auth import Authenticator, AuthError
from starlette.testclient import TestClient

from lollo_mini_apps import config
from lollo_mini_apps.app import create_app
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


@pytest.fixture
def client(service: Service, authenticator: Authenticator, libs: Libraries):
    with TestClient(create_app(service, authenticator, libs), base_url=ORIGIN) as c:
        yield c


class As:
    """Requests as one signed-in person."""

    def __init__(self, client: TestClient, key: Any, authenticator: Authenticator, email: str, **claims: Any):
        self.c = client
        self.email = email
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
        return self.c.post(path, headers=self.h(FORM), data=body, follow_redirects=False)

    def call(self, app_id: str, call: str, headers: dict[str, str] | None = None, **args: Any):
        hdrs = self.h({**FETCH, "x-lollo-csrf": self.csrf, **(headers or {})})
        return self.c.post(f"/a/{app_id}/api", headers=hdrs, content=json.dumps({"call": call, "args": args}))


@pytest.fixture
def people(client, signing_key, authenticator):
    return {e: As(client, signing_key, authenticator, e) for e in (OWNER, EDITOR, VIEWER, STRANGER)}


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
def test_owner_sees_every_app_and_its_state(people, service):
    a = shared_app(service)
    service.save_version(a, PAGE_HTML)
    new_app(service, name="Private one")
    r = people[OWNER].page("/")
    assert r.status_code == 200
    assert "Shopping list" in r.text and "Private one" in r.text
    assert "shared with 2" in r.text and "draft to publish" in r.text and "private" in r.text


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


def test_no_access_names_nothing(people, service):
    a = new_app(service, name="Secret plans")
    r1 = people[STRANGER].page(f"/a/{a}/")
    r2 = people[STRANGER].page("/a/zzzzzzzzzzzz/")
    assert r1.status_code == r2.status_code == 403
    assert "Secret plans" not in r1.text
    assert re.sub(r"\s+", " ", r1.text) == re.sub(r"\s+", " ", r2.text)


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
    assert r.status_code == 400 and "shared, mine" in r.json()["error"]["message"]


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
def test_owner_shares_and_revokes_on_the_page(people, service):
    a = new_app(service)
    r = people[OWNER].form(f"/a/{a}/share", {"email": EDITOR, "role": "editor"})
    assert r.status_code == 303
    assert people[EDITOR].page(f"/a/{a}/").status_code == 200
    page = people[OWNER].page(f"/a/{a}/manage").text
    assert EDITOR in page and "editor" in page
    people[OWNER].form(f"/a/{a}/unshare", {"email": EDITOR})
    assert people[EDITOR].page(f"/a/{a}/").status_code == 403


def test_forms_need_the_owner_the_token_and_the_origin(people, service, client):
    a = shared_app(service)
    assert people[EDITOR].form(f"/a/{a}/share", {"email": STRANGER, "role": "viewer"}).status_code == 403
    assert people[EDITOR].page(f"/a/{a}/manage").status_code == 403
    assert people[OWNER].form(f"/a/{a}/share", {"email": STRANGER, "role": "viewer"}, csrf="x").status_code == 403
    owner = people[OWNER]
    r = client.post(
        f"/a/{a}/share",
        headers=owner.h({**FORM, "origin": "https://evil.example.com"}),
        data={"csrf": owner.csrf, "email": STRANGER, "role": "viewer"},
    )
    assert r.status_code == 403
    assert service.store.grant_role(a, STRANGER) is None


def test_publish_page_lists_the_steps_and_publishes(people, service):
    a = shared_app(service)
    service.save_version(
        a, PAGE_HTML, steps=[{"op": "drop_field", "collection": "products", "field": "legacy_code"}]
    )
    page = people[OWNER].page(f"/a/{a}/manage").text
    assert "Removes the field legacy_code from every record of products." in page
    assert "Publish version 2" in page
    assert people[OWNER].form(f"/a/{a}/publish", {"version": "2"}).status_code == 303
    assert "version 2" in people[VIEWER].page(f"/a/{a}/").text


def test_restore_page_warns_then_restores(people, service):
    a = shared_app(service)
    people[EDITOR].call(a, "put", scope="mine", collection="p", id="x", value={"price": 1}, rev=None)
    service.save_version(a, PAGE_HTML, steps=[{"op": "rename_field", "collection": "p", "from": "price", "to": "cost"}])
    people[OWNER].form(f"/a/{a}/publish", {"version": "2"})
    page = people[OWNER].page(f"/a/{a}/restore/1").text
    assert "puts back the data from" in page and "1 person" in page
    snap = re.search(r'name="snapshot" value="(\d+)"', page).group(1)
    assert people[OWNER].form(f"/a/{a}/restore/1", {"snapshot": snap}).status_code == 303
    rec = people[EDITOR].call(a, "get", scope="mine", collection="p", id="x").json()["result"]
    assert rec["value"] == {"price": 1}


def test_delete_says_how_many_people_have_data_then_deletes(people, service):
    a = shared_app(service)
    people[VIEWER].call(a, "put", scope="mine", collection="p", id="x", value=1, rev=None)
    page = people[OWNER].page(f"/a/{a}/delete").text
    assert "1 person has their own data in it" in page and "2 people lose access" in page
    assert people[OWNER].form(f"/a/{a}/delete").status_code == 303
    assert people[OWNER].page(f"/a/{a}/").status_code == 403


def test_export_downloads_shared_and_the_owners_own(people, service):
    a = shared_app(service)
    people[OWNER].call(a, "put", scope="shared", collection="items", id="milk", value=1, rev=None)
    people[EDITOR].call(a, "put", scope="mine", collection="p", id="x", value="editor-private", rev=None)
    r = people[OWNER].form(f"/a/{a}/export")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    assert r.json()["shared"] == {"items": [{"id": "milk", "value": 1}]} and "editor-private" not in r.text


def test_agent_text_is_escaped(people, service):
    a = new_app(service, name="<script>alert(1)</script>", agent="<b>bot</b>")
    for path in ("/", f"/a/{a}/", f"/a/{a}/manage"):
        text = people[OWNER].page(path).text
        assert "<script>alert(1)" not in text
    assert "&lt;b&gt;bot&lt;/b&gt;" in people[OWNER].page(f"/a/{a}/manage").text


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


def test_tools_create_save_and_read(client, people):
    out = tool(client, "app_create", name="Shopping", html=PAGE_HTML, libraries=["preact"], agent="Helper")
    assert out["url"] == f"{ORIGIN}/a/{out['app_id']}/" and out["live"] is True
    a = out["app_id"]
    people[OWNER].form(f"/a/{a}/share", {"email": VIEWER, "role": "viewer"})
    saved = tool(client, "app_save_version", app_id=a, html=PAGE_HTML + "<!-- 2 -->")
    assert saved["live"] is False and "publishes" in saved["message"]
    got = tool(client, "app_get", app_id=a)
    assert got["version"] == 2 and got["published"] == 1 and got["html"].endswith("<!-- 2 -->")
    assert "grants" not in json.dumps(got) and VIEWER not in json.dumps(got)
    assert tool(client, "app_list")["apps"][0]["draft_waiting"] is True
    assert [v["version"] for v in tool(client, "app_versions", app_id=a)["versions"]] == [2, 1]


def test_refused_saves_say_why(client):
    a = tool(client, "app_create", name="S", html=PAGE_HTML)["app_id"]
    assert "KiB" in tool(client, "app_save_version", app_id=a, html="x" * (600 * 1024))["error"]
    assert "rename_field" in tool(client, "app_save_version", app_id=a, html=PAGE_HTML, steps=[{"op": "run_script"}])[
        "error"
    ]
    assert "preact, chart" in tool(client, "app_save_version", app_id=a, html=PAGE_HTML, libraries=["jquery"])["error"]
