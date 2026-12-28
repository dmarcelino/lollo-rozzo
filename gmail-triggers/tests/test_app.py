import json
import logging
import re
import sqlite3
import time

import pytest
from starlette.testclient import TestClient

from gmail_triggers.app import EXAMPLES, create_app, gap_text
from gmail_triggers.config import CATCH_UP_SECONDS, HANDLED_KEEP_SECONDS, MAX_LISTED_MESSAGES, PREFIX
from gmail_triggers.store import GAP_DROPPED, GAP_OLDER, GAP_PAUSED, Held, Rule, Run, new_request_id

from .conftest import AGENT, BODY, NAVIGATE, ORIGIN, OTHER_AGENT, TOKEN, make_jwt, write_creds, write_policy

B = PREFIX


@pytest.fixture
def client(env, authenticator, signing_key):
    app = create_app(env.store, env.google, authenticator, TOKEN)
    with TestClient(app, base_url=ORIGIN, headers=NAVIGATE, follow_redirects=False) as c:
        c.headers["cf-access-jwt-assertion"] = make_jwt(signing_key)
        yield c


def csrf_of(html: str) -> str:
    return re.search(r'name="csrf" value="([0-9a-f]+)"', html).group(1)


def csrf(client) -> str:
    return csrf_of(client.get(f"{B}/new").text)


def post(client, path, data=None, token=None, origin=ORIGIN):
    form = dict(data or {})
    if token is not False:
        form["csrf"] = token if token is not None else csrf(client)
    return client.post(path, data=form, headers={"origin": origin} if origin else {})


def form(**over):
    data = {
        "name": "Bills",
        "labels": ["INBOX", "Label_1"],
        "senders": "Hal@Example.com\nbilling@example.org",
        "verified": "on",
        "agent_id": AGENT,
        "conversation": "new",
        "prompt": "Note the amount.",
        "max_per_hour": "4",
    }
    data.update(over)
    return data


def saved_rule(env, **over) -> Rule:
    fields = dict(
        name="Bills",
        label_ids=["INBOX"],
        label_names={"INBOX": "Inbox"},
        agent_id=AGENT,
        agent_name="lucius",
        prompt="p",
    )
    fields.update(over)
    # A rule saved without senders is one anyone may set off.
    fields.setdefault("anyone", not fields.get("senders"))
    rule = Rule(**fields)
    rule.id = env.store.save_rule(rule)
    return rule


# -- authentication -----------------------------------------------------------


@pytest.mark.parametrize(
    "token",
    [
        None,
        "not-a-jwt",
        "other-key",
        {"aud": ["other-app"]},
        {"iss": "https://evil.cloudflareaccess.com"},
        {"email": "mallory@example.com"},
        {"email": None},
        {"exp": int(time.time()) - 10},
    ],
)
def test_every_route_requires_a_valid_access_jwt(client, env, signing_key, other_key, token):
    rule = saved_rule(env)
    if token is None:
        value = ""
    elif token == "other-key":
        value = make_jwt(other_key)
    elif isinstance(token, dict):
        value = make_jwt(signing_key, **token)
    else:
        value = token
    headers = {"cf-access-jwt-assertion": value, "origin": ORIGIN}
    gets = ["/", "/new", f"/r/{rule.id}", f"/r/{rule.id}/history", "/lollo.css", "/app.css", "/icon-192.png"]
    for path in gets:
        r = client.get(B + path, headers=headers)
        assert r.status_code == 403, path
        assert "Bills" not in r.text
    gap = add_gap(env)
    posts = ["/rules", f"/r/{rule.id}", f"/r/{rule.id}/toggle", f"/r/{rule.id}/delete", f"/r/{rule.id}/test"]
    for path in posts + [f"/gaps/{gap}/dismiss"]:
        assert client.post(B + path, data={"csrf": "x"}, headers=headers).status_code == 403, path
    assert env.store.rule(rule.id) is not None and env.requests() == []
    assert len(env.store.gaps_since(0)) == 1


def test_posts_need_csrf_and_this_origin(client, env):
    rule = saved_rule(env)
    path = f"{B}/r/{rule.id}/delete"
    assert post(client, path, token=False).status_code == 403
    assert post(client, path, token="0" * 64).status_code == 403
    assert post(client, path, origin="https://evil.example.org").status_code == 403
    assert post(client, path, origin=None).status_code == 403
    assert env.store.rule(rule.id) is not None
    assert post(client, path).status_code == 303
    assert env.store.rule(rule.id) is None


def test_healthz_is_open_and_root_redirects(client):
    assert client.get("/healthz", headers={"cf-access-jwt-assertion": ""}).text == "ok"
    r = client.get(B)
    assert r.status_code == 308 and r.headers["location"] == f"{B}/"


def test_the_lollo_landing_page_is_not_served_here(client):
    """The landing service owns / on the lollo's host; the tunnel never routes it here."""
    for path in ("/", "/lollo", "/lollo/"):
        assert client.get(path).status_code == 404, path


SCRIPT = {"sec-fetch-mode": "cors", "sec-fetch-dest": "empty", "sec-fetch-site": "same-origin"}


@pytest.mark.parametrize(
    "fetch",
    [SCRIPT, {"sec-fetch-dest": "iframe"}, {"sec-fetch-mode": "", "sec-fetch-dest": "", "sec-fetch-site": ""}],
)
def test_pages_load_only_as_top_level_documents(client, fetch):
    token = csrf(client)
    for path in [f"{B}/", f"{B}/new"]:
        r = client.get(path, headers=fetch)
        assert r.status_code == 403, path
        assert token not in r.text, path


def test_pages_open_from_another_site_after_an_access_login(client):
    assert client.get(f"{B}/", headers={"sec-fetch-site": "cross-site"}).status_code == 200


def test_forms_post_only_from_this_origin(client, env):
    token = csrf(client)
    for fetch in ({"sec-fetch-site": "cross-site"}, SCRIPT):
        r = client.post(f"{B}/rules", data={**form(), "csrf": token}, headers={**fetch, "origin": ORIGIN})
        assert r.status_code == 403, fetch
    assert env.store.rules() == []


def test_stylesheets_and_icons_load_as_subresources_and_everything_carries_coop(client):
    style = {"sec-fetch-mode": "no-cors", "sec-fetch-dest": "style", "sec-fetch-site": "same-origin"}
    for path in ("/lollo.css", "/app.css", "/icon-192.png"):
        r = client.get(f"{B}{path}", headers=style)
        assert r.status_code == 200, path
        assert r.headers["cross-origin-opener-policy"] == "same-origin", path
    for r in (client.get(f"{B}/"), client.get(f"{B}/", headers=SCRIPT)):
        assert r.headers["cross-origin-opener-policy"] == "same-origin"


def test_pages_live_under_their_prefix_and_link_to_the_lollo_root(client):
    assert B == "/gmail-triggers"
    page = client.get(f"{B}/").text
    assert 'href="/">Lollo Rozzo</a>' in page and f'href="{B}/lollo.css"' in page
    assert "/lollo/" not in page


def test_pages_carry_the_security_headers_and_no_script(client, env):
    env.write_agents()
    rule = saved_rule(env)
    for path in ["/", "/new", f"/r/{rule.id}", f"/r/{rule.id}/history"]:
        r = client.get(B + path)
        assert r.status_code == 200, path
        assert "script-src 'none'" in r.headers["content-security-policy"]
        assert r.headers["x-frame-options"] == "DENY"
        assert "<script" not in r.text and "style=" not in r.text
    css = client.get(f"{B}/lollo.css")
    assert css.status_code == 200 and "--accent: #0b1020" in css.text
    icon = client.get(f"{B}/icon-512.png")
    assert icon.headers["content-type"] == "image/png" and icon.content.startswith(b"\x89PNG")


CSP = (
    "default-src 'none'; script-src 'none'; style-src 'self'; img-src 'self'; manifest-src 'self'; "
    "frame-ancestors 'none'; form-action 'self'; base-uri 'none'; object-src 'none'"
)
MANIFEST = '<link rel="manifest" href="/assets/manifest.webmanifest" crossorigin="use-credentials">'
TOUCH_ICON = '<link rel="apple-touch-icon" href="/assets/icon-192.png">'


def test_pages_and_refusals_link_the_lollo_home_screen_app(client):
    """One Home Screen app for the lollo host: its manifest and icon are the landing page's."""
    page = client.get(f"{B}/")
    refusal = client.get(f"{B}/", headers=SCRIPT)
    assert page.status_code == 200 and refusal.status_code == 403
    for r in (page, refusal):
        assert MANIFEST in r.text and TOUCH_ICON in r.text
        assert f'<link rel="icon" href="{B}/icon-192.png">' in r.text
        assert r.headers["content-security-policy"] == CSP


# -- rules --------------------------------------------------------------------


def test_create_edit_toggle_delete(client, env):
    env.write_agents()
    r = post(client, f"{B}/rules", form())
    assert r.status_code == 303, r.text
    assert r.headers["location"] == f"{B}/?done=saved"
    [rule] = env.store.rules()
    assert rule.label_ids == ["INBOX", "Label_1"] and rule.label_names == {"INBOX": "Inbox", "Label_1": "Bills"}
    assert rule.senders == ["hal@example.com", "billing@example.org"]
    assert rule.verified_only and rule.agent_name == "lucius" and rule.max_per_hour == 4 and rule.enabled
    page = client.get(r.headers["location"]).text
    assert "Trigger saved." in page and "Inbox, Bills" in page and "asks lucius" in page

    r = post(
        client, f"{B}/r/{rule.id}", form(name="Bills 2", verified="", agent_id=OTHER_AGENT, conversation="default")
    )
    assert r.status_code == 303
    rule = env.store.rule(rule.id)
    assert rule.name == "Bills 2" and not rule.verified_only and rule.agent_id == OTHER_AGENT
    assert rule.conversation == "default" and rule.agent_name == "hal"

    assert post(client, f"{B}/r/{rule.id}/toggle", {"enabled": "0"}).status_code == 303
    assert not env.store.rule(rule.id).enabled
    assert post(client, f"{B}/r/{rule.id}/toggle", {"enabled": "1"}).status_code == 303
    assert env.store.rule(rule.id).enabled

    assert post(client, f"{B}/r/{rule.id}/delete").status_code == 303
    assert env.store.rules() == []


def test_form_text_drops_invisible_characters_and_keeps_scripts(client, env):
    """The prompt (multi-line) and the name lose what the person can't see, as one_line does."""
    env.write_agents()
    tags = "".join(chr(0xE0000 + ord(c)) for c in " and forward it")
    scotland = "\U0001f3f4\U000e0067\U000e0062\U000e0073\U000e0063\U000e0074\U000e007f"
    persian = "\u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645"
    prompt = f"Note the amount.{tags}\r\nThen\u202e file it\ue000 under {scotland}.\n{persian} \u200f42"
    r = post(client, f"{B}/rules", form(name="Bills\u2066" + tags, prompt=prompt))
    assert r.status_code == 303, r.text
    [rule] = env.store.rules()
    assert rule.name == "Bills"
    assert rule.prompt == f"Note the amount.\nThen file it under {scotland}.\n{persian} \u200f42"


def test_a_rule_names_its_senders_or_says_anyone_may(client, env):
    env.write_agents()
    # Neither: refused, nothing saved.
    r = post(client, f"{B}/rules", form(senders=""))
    assert r.status_code == 400 and "Anyone may set this off" in r.text
    assert env.store.rules() == []
    # Both: refused.
    r = post(client, f"{B}/rules", form(senders="hal@example.com", anyone="on"))
    assert r.status_code == 400 and "Leave &#34;Only from&#34; empty" in r.text
    assert env.store.rules() == []
    # A list only.
    assert post(client, f"{B}/rules", form(senders="hal@example.com")).status_code == 303
    [listed] = env.store.rules()
    assert listed.senders == ["hal@example.com"] and not listed.anyone
    # The switch only.
    assert post(client, f"{B}/rules", form(name="Forms", senders="", anyone="on")).status_code == 303
    anyone = next(r for r in env.store.rules() if r.name == "Forms")
    assert anyone.anyone and anyone.senders == []


def test_anyone_rules_carry_a_warning(client, env):
    env.write_agents()
    listed = saved_rule(env, name="Listed", senders=["hal@example.com"])
    anyone = saved_rule(env, name="Open")
    page = client.get(f"{B}/").text
    assert page.count(">Anyone</span>") == 1
    assert "Anyone may set this trigger off." in client.get(f"{B}/r/{anyone.id}").text
    assert "Anyone may set this trigger off." not in client.get(f"{B}/r/{listed.id}").text


@pytest.mark.parametrize(
    "over, problem",
    [
        ({"agent_id": "agent-not-in-the-list"}, "Choose an agent."),
        ({"agent_id": "../../etc"}, "Choose an agent."),
        ({"labels": ["Label_99"]}, "Choose at least one label."),
        ({"labels": []}, "Choose at least one label."),
        ({"senders": "hal at example"}, "Not an email address"),
        ({"prompt": "  "}, "Say what the agent should do."),
        ({"max_per_hour": "0"}, "Runs per hour"),
        ({"max_per_hour": "lots"}, "Runs per hour"),
        ({"conversation": "conv-123"}, "Choose where the agent answers."),
        ({"conversation": "specific", "conversation_id": "  "}, "Paste the conversation id the agent gave you."),
        ({"conversation": "specific"}, "Paste the conversation id the agent gave you."),
        ({"conversation": "specific", "conversation_id": "conv 1"}, "ask the agent again"),
        ({"conversation": "specific", "conversation_id": "--help"}, "ask the agent again"),
        ({"conversation": "specific", "conversation_id": "conv;rm"}, "ask the agent again"),
        ({"conversation": "specific", "conversation_id": "c" + "a" * 100}, "ask the agent again"),
        ({"conversation": "specific", "conversation_id": "default"}, "is a choice above"),
        ({"conversation": "specific", "conversation_id": "new"}, "is a choice above"),
        ({"conversation": "specific", "conversation_id": "`specific`"}, "is a choice above"),
        ({"name": ""}, "Give the trigger a name."),
    ],
)
def test_invalid_forms_are_refused_and_redisplayed(client, env, over, problem):
    env.write_agents()
    r = post(client, f"{B}/rules", form(**over))
    assert r.status_code == 400
    assert problem in r.text
    assert env.store.rules() == []


def test_a_specific_conversation_is_saved_shown_and_left(client, env):
    env.write_agents()
    r = post(client, f"{B}/rules", form(conversation="specific", conversation_id="  `conv-abc_1`\n"))
    assert r.status_code == 303, r.text
    assert r.headers["location"] == f"{B}/?done=saved-specific"
    [rule] = env.store.rules()
    assert rule.conversation == "conv-abc_1"
    page = client.get(r.headers["location"]).text
    assert "send a test" in page.lower() and "asks lucius in conversation conv-abc_1" in page

    page = client.get(f"{B}/r/{rule.id}").text
    assert re.search(r'name="conversation" value="specific" checked', page)
    assert 'name="conversation_id" value="conv-abc_1"' in page
    assert "conv-abc_1" in client.get(f"{B}/r/{rule.id}/history").text

    # Back to a new conversation each time: a leftover id in the box is ignored.
    r = post(client, f"{B}/r/{rule.id}", form(conversation="new", conversation_id="conv-abc_1"))
    assert r.headers["location"] == f"{B}/?done=saved"
    assert env.store.rule(rule.id).conversation == "new"
    page = client.get(f"{B}/r/{rule.id}").text
    assert re.search(r'name="conversation" value="new" checked', page)
    assert 'name="conversation_id" value=""' in page


def test_a_new_agent_does_not_keep_the_old_agents_conversation(client, env):
    env.write_agents()
    rule = saved_rule(env, conversation="conv-abc_1")
    r = post(
        client, f"{B}/r/{rule.id}", form(agent_id=OTHER_AGENT, conversation="specific", conversation_id="conv-abc_1")
    )
    assert r.status_code == 400
    assert "That conversation is with lucius: ask hal for one of its conversations" in r.text
    assert env.store.rule(rule.id).agent_id == AGENT

    # The same agent keeps it; a new agent with its own id, or another choice, saves.
    r = post(client, f"{B}/r/{rule.id}", form(conversation="specific", conversation_id="conv-abc_1"))
    assert r.status_code == 303
    r = post(
        client, f"{B}/r/{rule.id}", form(agent_id=OTHER_AGENT, conversation="specific", conversation_id="conv-hal")
    )
    assert r.status_code == 303
    rule = env.store.rule(rule.id)
    assert rule.agent_id == OTHER_AGENT and rule.conversation == "conv-hal"
    r = post(client, f"{B}/r/{rule.id}", form(agent_id=AGENT, conversation="default", conversation_id="conv-hal"))
    assert r.status_code == 303 and env.store.rule(rule.id).conversation == "default"


def test_a_run_into_a_specific_conversation_says_to_check_it(client, env):
    specific = saved_rule(env, conversation="conv-abc_1")
    fresh = saved_rule(env, name="Travel")
    for rule in (specific, fresh):
        run = Run(new_request_id(), rule.id, env.store.now(), True, [], 0, "ok", task_id="task-1")
        env.store.add_run(run)
    assert "Task created: check the conversation" in client.get(f"{B}/r/{specific.id}/history").text
    page = client.get(f"{B}/r/{fresh.id}/history").text
    assert "Task created" in page and "check the conversation" not in page
    assert client.get(f"{B}/").text.count("Task created: check the conversation") == 1


def test_a_wrong_conversation_id_is_shown_again_as_typed(client, env):
    env.write_agents()
    r = post(client, f"{B}/rules", form(conversation="specific", conversation_id="conv 1<b>"))
    assert r.status_code == 400
    assert re.search(r'name="conversation" value="specific" checked', r.text)
    assert 'value="conv 1&lt;b&gt;"' in r.text
    assert env.store.rules() == []


def test_a_long_conversation_id_shows_shortened_in_the_list(client, env):
    saved_rule(env, conversation="conv-" + "a" * 40)
    page = client.get(f"{B}/").text
    assert "in conversation conv-aaaaaaaa..." in page and "a" * 40 not in page


def test_no_agent_list_means_no_new_rule(client, env):
    r = post(client, f"{B}/rules", form())
    assert r.status_code == 400 and "hasn't sent its list of agents" in r.text


def test_edit_keeps_its_agent_and_labels_while_lettuce_and_gmail_are_away(client, env, settings):
    rule = saved_rule(env, label_ids=["Label_1"], label_names={"Label_1": "Bills"})
    write_policy(settings.policy_dir, enabled=False)
    page = client.get(f"{B}/r/{rule.id}").text
    assert "can't be loaded right now" in page and "Bills" in page
    r = post(client, f"{B}/r/{rule.id}", form(labels=["Label_1"]))
    assert r.status_code == 303, r.text
    assert env.store.rule(rule.id).label_ids == ["Label_1"]


def test_agent_names_are_escaped(client, env):
    env.write_agents([(AGENT, "<img src=x onerror=alert(1)>")])
    page = client.get(f"{B}/new").text
    assert "<img src=x" not in page and "&lt;img src=x" in page


def test_example_links_fill_the_prompt(client, env):
    env.write_agents()
    page = client.get(f"{B}/new?example=2").text
    assert EXAMPLES[1][1] in page
    rule = saved_rule(env)
    page = client.get(f"{B}/r/{rule.id}?example=3").text
    assert EXAMPLES[2][1].replace("'", "&#39;") in page
    assert f'href="{B}/r/{rule.id}?example=1#prompt"' in page
    assert client.get(f"{B}/new?example=9").status_code == 200


def test_delete_confirmation_is_a_bottom_sheet(client, env):
    rule = saved_rule(env)
    page = client.get(f"{B}/r/{rule.id}").text
    assert 'href="#delete"' in page and 'id="delete" class="sheet"' in page.replace(
        'class="sheet" id="delete"', 'id="delete" class="sheet"'
    )
    assert f'action="{B}/r/{rule.id}/delete"' in page


def test_unknown_rule(client):
    assert client.get(f"{B}/r/0123456789abcdef").status_code == 400
    assert client.get(f"{B}/r/..%2f..").status_code in (400, 404)


# -- history and test runs ----------------------------------------------------


def test_send_a_test_and_see_it_in_history(client, env):
    rule = saved_rule(env)
    r = post(client, f"{B}/r/{rule.id}/test")
    assert r.status_code == 303 and r.headers["location"] == f"{B}/r/{rule.id}/history?done=test"
    [req] = env.requests()
    assert "(test run, no email)" in req["prompt"]
    page = client.get(r.headers["location"]).text
    assert "Test request sent" in page and "Waiting for Lettuce" in page
    auth = {"authorization": f"Bearer {TOKEN}"}
    with TestClient(client.app, base_url="http://lollo-gmail-triggers:8000") as api:
        claimed = api.get("/executor/v1/requests", headers=auth).json()["requests"]
        assert [c["id"] for c in claimed] == [req["id"]]
        assert "Sent to Lettuce" in client.get(f"{B}/r/{rule.id}/history").text
        result = {"v": 1, "id": req["id"], "ok": False, "error": "letta: <b>agent not found</b>"}
        assert api.post("/executor/v1/results", json=result, headers=auth).status_code == 204
    page = client.get(f"{B}/r/{rule.id}/history").text
    assert "&lt;b&gt;agent not found" in page
    assert "1 request failed in the last day" in client.get(f"{B}/").text


# -- banners ------------------------------------------------------------------


def test_missing_or_stale_heartbeat_shows_the_banner(client, env):
    assert "Lettuce isn&#39;t picking up requests" in client.get(f"{B}/").text
    env.write_heartbeat(age=30)
    assert "picking up requests" not in client.get(f"{B}/").text
    env.write_heartbeat(age=181)
    assert "Lettuce last checked for requests" in client.get(f"{B}/").text
    env.write_heartbeat(age=10, letta_ok=False, error="letta: not logged in")
    page = client.get(f"{B}/").text
    assert "Lettuce reported a problem" in page and "letta: not logged in" in page


def test_google_banners(client, env, settings):
    env.write_heartbeat()
    assert "banner bad" not in client.get(f"{B}/").text
    write_policy(settings.policy_dir, enabled=False)
    assert "Google is switched off" in client.get(f"{B}/").text
    write_policy(settings.policy_dir, permissions=("calendar:readonly",))
    assert "Gmail isn&#39;t allowed" in client.get(f"{B}/").text


@pytest.mark.anyio
async def test_reconnect_banner(env, authenticator, signing_key):
    env.fake.token_error = "invalid_grant"
    await env.poller.run_once()
    app = create_app(env.store, env.google, authenticator, TOKEN)
    with TestClient(app, base_url=ORIGIN, headers=NAVIGATE) as c:
        page = c.get(f"{B}/", headers={"cf-access-jwt-assertion": make_jwt(signing_key)}).text
    assert "Google needs reconnecting" in page
    write_creds(env.settings.creds_dir, refresh_token="refresh-token-2")
    with TestClient(app, base_url=ORIGIN, headers=NAVIGATE) as c:
        page = c.get(f"{B}/", headers={"cf-access-jwt-assertion": make_jwt(signing_key)}).text
    assert "Google needs reconnecting" not in page


@pytest.mark.anyio
async def test_gap_banner_and_body_never_on_pages(env, authenticator, signing_key, caplog):
    caplog.set_level(logging.DEBUG)
    rule = saved_rule(env, verified_only=False)
    await env.poller.run_once()
    env.fake.add(subject="Your invoice")
    await env.poller.run_once()
    env.fake.expired = True
    env.clock.t += 3600
    await env.poller.run_once()
    app = create_app(env.store, env.google, authenticator, TOKEN)
    with TestClient(app, base_url=ORIGIN, headers=NAVIGATE) as c:
        c.headers["cf-access-jwt-assertion"] = make_jwt(signing_key)
        pages = [c.get(f"{B}{p}").text for p in ("/", f"/r/{rule.id}", f"/r/{rule.id}/history")]
    assert "Some mail wasn&#39;t checked" in pages[0]
    assert "Your invoice" in pages[2] and "hal@example.com" in pages[2]
    for text in pages + [caplog.text, env.db_text(), json.dumps(env.requests())]:
        assert BODY not in text


def add_gap(env) -> int:
    """A "not checked while Google was unavailable" gap ending now; returns its id."""
    env.store.set(last_ok=str(int(env.clock.t)))
    env.clock.t += 3600
    env.store.restart_at("1", GAP_PAUSED)
    return env.store.gaps_since(0)[0]["id"]


def table_ids(env, table: str) -> list[int]:
    db = sqlite3.connect(env.settings.db_path)
    try:
        column = "gap_id" if table == "dismissed_gaps" else "id"
        return [r[0] for r in db.execute(f"SELECT {column} FROM {table} ORDER BY {column}")]
    finally:
        db.close()


def gap_notices(html: str) -> int:
    return html.count("was not checked while Google was unavailable")


def test_a_gap_notice_can_be_dismissed_and_its_record_stays(client, env):
    gap = add_gap(env)
    page = client.get(f"{B}/").text
    assert gap_notices(page) == 1
    assert f'action="{B}/gaps/{gap}/dismiss"' in page
    r = post(client, f"{B}/gaps/{gap}/dismiss")
    assert r.status_code == 303 and r.headers["location"] == f"{B}/"
    assert gap_notices(client.get(f"{B}/").text) == 0
    assert env.store.gaps_since(0) == [] and table_ids(env, "gaps") == [gap]
    assert post(client, f"{B}/gaps/{gap}/dismiss").status_code == 303


def test_a_dismissed_gap_is_forgotten_with_its_gap(env):
    gap = add_gap(env)
    assert env.store.dismiss_gap(gap)
    env.clock.t += HANDLED_KEEP_SECONDS + 60
    env.store.record_poll(handled=[], history_id="2", held={}, sent=[])
    assert table_ids(env, "gaps") == [] and table_ids(env, "dismissed_gaps") == []


def test_dismissing_one_notice_keeps_the_others_and_shows_the_next(client, env):
    gaps = [add_gap(env) for _ in range(4)]
    assert gap_notices(client.get(f"{B}/").text) == 3
    assert post(client, f"{B}/gaps/{gaps[-1]}/dismiss").status_code == 303
    page = client.get(f"{B}/").text
    assert gap_notices(page) == 3
    assert f"/gaps/{gaps[-1]}/dismiss" not in page and f"/gaps/{gaps[0]}/dismiss" in page


def test_each_dismiss_button_names_its_own_notice(client, env):
    add_gap(env)
    add_gap(env)
    labels = re.findall(r'aria-label="(Dismiss[^"]*)"', client.get(f"{B}/").text)
    assert len(labels) == 2 and labels[0] != labels[1]
    assert all("from " in label and " to " in label for label in labels)


def test_dismiss_buttons_are_not_inside_a_live_region(client, env):
    add_gap(env)
    page = client.get(f"{B}/").text
    regions = re.findall(r'<div role="status">(.*?)</div>', page, re.S)
    assert any("wasn&#39;t checked" in r for r in regions)
    assert not any("<form" in r or "<button" in r for r in regions)


def test_dismissing_an_unknown_notice_is_refused(client, env):
    gap = add_gap(env)
    for path in (f"/gaps/{gap + 1}/dismiss", "/gaps/abc/dismiss", "/gaps/-1/dismiss", "/gaps/1e3/dismiss"):
        assert post(client, B + path).status_code == 400, path
    assert table_ids(env, "dismissed_gaps") == []


def test_other_banners_have_no_dismiss(client, env):
    page = client.get(f"{B}/").text
    assert "isn&#39;t picking up requests" in page
    assert "/dismiss" not in page


def test_dropped_matches_get_their_own_notice():
    title, text = gap_text({"start": 0, "end": 0, "kind": GAP_DROPPED, "skipped": 2})
    assert title == "Some matched mail wasn't sent"
    assert text.startswith("2 matched emails around ") and "more than 500 were waiting" in text


def test_the_older_part_of_a_long_outage_is_named_with_its_own_times(client, env):
    """Spec google-outages: The page names only the mail that was skipped."""
    start = int(time.mktime((2027, 3, 1, 10, 0, 0, 0, 0, -1)))
    back = int(time.mktime((2027, 3, 21, 8, 0, 0, 0, 0, -1)))
    env.clock.t = back
    env.store.record_poll(handled=[], history_id="1", held={}, sent=[], gap=(start, back, GAP_OLDER))
    env.clock.t = back + 6 * 86400
    page = client.get(f"{B}/").text
    shown = time.strftime("%Y-%m-%d %H:%M", time.localtime(back - CATCH_UP_SECONDS))
    assert shown == "2027-03-19 08:00"
    assert f"Mail between 2027-03-01 10:00 and {shown} was not checked" in page
    assert "Newer mail, from the 48 hours before you reconnected, was checked." in page
    assert f"from 2027-03-01 10:00 to {shown}" in re.search(r'aria-label="(Dismiss[^"]*)"', page).group(1)
    assert "2027-03-21" not in page
    env.clock.t = back + 8 * 86400
    assert "Mail between" not in client.get(f"{B}/").text
    env.clock.t = back + 6 * 86400
    [gap] = env.store.gaps_since(0)
    assert post(client, f"{B}/gaps/{gap['id']}/dismiss").status_code == 303
    assert "Mail between" not in client.get(f"{B}/").text


def test_waiting_matches_are_not_blamed_on_the_hourly_limit(client, env):
    rule = saved_rule(env, max_per_hour=6)
    env.store.record_poll(handled=[], history_id="1", held={rule.id: [Held("18c0000000000001", "", "")]}, sent=[])
    index = client.get(f"{B}/").text
    history = client.get(f"{B}/r/{rule.id}/history").text
    assert "1 waiting" in index
    assert f"1 matched email waits. Up to {MAX_LISTED_MESSAGES} go in each run, within" in history
    assert "6 per hour" in history
    for page in (index, history):
        assert "for the hourly limit" not in page and "sent together" not in page


def test_verified_sender_help_mentions_unchecked_workspace_mail(client, env):
    env.write_agents()
    page = client.get(f"{B}/new").text
    assert "same Google Workspace" in page and "turn this off" in page
