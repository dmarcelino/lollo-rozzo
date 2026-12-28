"""The screening page (task 5.7): the switches, the read-only warning, trusted
senders, the held and quarantine lists, and the same checks as every form."""

import re

import pytest
from starlette.testclient import TestClient

from gmail_triggers.app import create_app, days_left
from gmail_triggers.config import PREFIX
from gmail_triggers.google import QUARANTINE_LABEL, SUSPECT_LABEL
from gmail_triggers.store import FAILED_SCREEN, RUN, Outcome

from .conftest import EMAIL, LABELS, MODIFY, NAVIGATE, ORIGIN, READONLY, TOKEN, make_jwt, verdict, write_creds
from .test_app import SCRIPT, csrf_of
from .test_poller import add_rule
from .test_screening import HIGH, OWN, SUSPECT, organize, rows, screening

B = PREFIX
S = f"{B}/screening"


@pytest.fixture
def page(env, authenticator, signing_key):
    app = create_app(
        env.store, env.google, authenticator, TOKEN, screen=env.screen.client(), allowed_users={EMAIL, OWN}
    )
    with TestClient(app, base_url=ORIGIN, headers=NAVIGATE, follow_redirects=False) as c:
        c.headers["cf-access-jwt-assertion"] = make_jwt(signing_key)
        yield c


def post(client, path, data=None, token=None, origin=ORIGIN, headers=None):
    form = dict(data or {})
    if token is not False:
        form["csrf"] = token if token is not None else csrf_of(client.get(S).text)
    return client.post(path, data=form, headers={**({"origin": origin} if origin else {}), **(headers or {})})


def text(html: str) -> str:
    """The page's text, tags and entities aside, spaces collapsed."""
    plain = re.sub(r"<[^>]+>", " ", html)
    for entity, char in (("&#39;", "'"), ("&#34;", '"'), ("&quot;", '"'), ("&gt;", ">"), ("&lt;", "<")):
        plain = plain.replace(entity, char)
    return " ".join(plain.split())


# -- Screening is the person's switch ------------------------------------------------


def test_the_switch_is_off_by_default_and_turns_on_with_a_model(page, env):
    html = page.get(S).text
    assert "Screen new mail" in html and 'aria-label="Turn on screening"' in html
    r = post(page, f"{S}/switch", {"on": "1"})
    assert r.status_code == 303 and r.headers["location"] == f"{S}?done=screen-on"
    assert env.store.screen_on()
    assert post(page, f"{S}/switch", {"on": "0"}).status_code == 303
    assert not env.store.screen_on()


def test_no_model_configured_keeps_the_switch_off_and_says_why(page, env):
    env.screen.model_configured = False
    assert "No model for the mail screen" in page.get(S).text
    r = post(page, f"{S}/switch", {"on": "1"})
    assert r.status_code == 409 and not env.store.screen_on()
    assert "set the mail screen&#39;s model" in r.text and "MAIL_SCREEN_MODEL" in r.text


def test_an_unreachable_screen_keeps_the_switch_off(page, env):
    env.screen.down = True
    r = post(page, f"{S}/switch", {"on": "1"})
    assert r.status_code == 409 and not env.store.screen_on() and "can&#39;t be reached" in r.text


def test_without_a_token_the_page_asks_for_lolloctl_up(env, authenticator, signing_key):
    app = create_app(env.store, env.google, authenticator, TOKEN)
    with TestClient(app, base_url=ORIGIN, headers=NAVIGATE, follow_redirects=False) as c:
        c.headers["cf-access-jwt-assertion"] = make_jwt(signing_key)
        assert "lolloctl up" in c.get(S).text
        r = post(c, f"{S}/switch", {"on": "1"})
        assert r.status_code == 409 and "lolloctl up" in r.text and not env.store.screen_on()
    assert env.screen.status_calls == 0


def test_the_spam_move_is_on_by_default_and_can_be_turned_off(page, env):
    assert env.store.spam_move()
    assert 'aria-label="Turn off moving high-confidence mail to Spam"' in page.get(S).text
    assert post(page, f"{S}/spam-move", {"on": "0"}).status_code == 303 and not env.store.spam_move()
    assert post(page, f"{S}/spam-move", {"on": "1"}).status_code == 303 and env.store.spam_move()


def test_the_index_links_the_screening_page_with_its_counts(page, env):
    html = page.get(f"{B}/").text
    assert f'href="{S}"' in html and ">Off<" in html
    env.store.set_screen_on(True)
    assert ">On<" in page.get(f"{B}/").text


# -- Write access is reported, not required --------------------------------------------


def test_a_read_only_grant_shows_the_warning_until_organize(page, env):
    env.store.set_screen_on(True)
    page_text = text(page.get(S).text)
    assert "Screening can't change your Gmail" in page_text
    assert '"organize" in Settings -> Google' in page_text and "lets your agents change labels" in page_text
    write_creds(env.settings.creds_dir, scopes=(READONLY, LABELS))
    assert "Screening can't change your Gmail" in page.get(S).text.replace("&#39;", "'")
    write_creds(env.settings.creds_dir, scopes=(READONLY, LABELS, MODIFY))
    assert "Screening can't change your Gmail" not in page.get(S).text.replace("&#39;", "'")


def test_no_warning_while_screening_is_off(page, env):
    assert "Screening can't change your Gmail" not in page.get(S).text.replace("&#39;", "'")


# -- Trusted senders are exact and verified ---------------------------------------------


@pytest.mark.parametrize("entry", ["@example.com", "example.com", "hal@example.com\n@example.org"])
def test_a_domain_entry_is_refused(page, env, entry):
    r = post(page, f"{S}/trusted", {"addresses": entry})
    assert r.status_code == 400 and "Give a full address" in r.text and env.store.trusted() == []


def test_trusted_senders_are_added_lowercased_and_removed(page, env):
    page_text = text(page.get(S).text)
    assert EMAIL in page_text and OWN in page_text
    assert post(page, f"{S}/trusted", {"addresses": "Hal@Example.com, billing@example.org"}).status_code == 303
    assert env.store.trusted() == ["billing@example.org", "hal@example.com"]
    assert post(page, f"{S}/trusted", {"addresses": "not an address"}).status_code == 400
    assert post(page, f"{S}/trusted/remove", {"address": "hal@example.com"}).status_code == 303
    assert env.store.trusted() == ["billing@example.org"]
    assert post(page, f"{S}/trusted/remove", {"address": "hal@example.com"}).status_code == 400


def test_a_trusted_sender_may_have_an_apostrophe(page, env):
    assert post(page, f"{S}/trusted", {"addresses": "O'Brien@example.com"}).status_code == 303
    assert env.store.trusted() == ["o'brien@example.com"]
    shown = page.get(S).text
    assert "o&#39;brien@example.com" in shown and "o'brien" not in shown
    assert post(page, f"{S}/trusted/remove", {"address": "o'brien@example.com"}).status_code == 303
    assert env.store.trusted() == []


def test_at_most_100_trusted_senders(page, env):
    many = "\n".join(f"user{i}@example.com" for i in range(101))
    r = post(page, f"{S}/trusted", {"addresses": many})
    assert r.status_code == 400 and "at most 100" in r.text and env.store.trusted() == []
    env.store.add_trusted([f"user{i}@example.com" for i in range(100)])
    r = post(page, f"{S}/trusted", {"addresses": "hal@example.com"})
    assert r.status_code == 400 and len(env.store.trusted()) == 100


# -- Flagged mail from strangers waits for the person -------------------------------------


@pytest.mark.anyio
async def test_held_mail_is_listed_escaped_and_released(env, authenticator, signing_key):
    rule = add_rule(env)
    await screening(env)
    mid = env.fake.add(sender='"<b>Hal</b>" <hal@example.com>', subject="<script>alert(1)</script>\nsecond line")
    env.screen.verdicts[mid] = SUSPECT
    await env.poller.run_once()
    app = create_app(env.store, env.google, authenticator, TOKEN, screen=env.screen.client())
    with TestClient(app, base_url=ORIGIN, headers=NAVIGATE, follow_redirects=False) as c:
        c.headers["cf-access-jwt-assertion"] = make_jwt(signing_key)
        html = c.get(S).text
        assert "&lt;script&gt;alert(1)&lt;/script&gt; second line" in html and "<script" not in html
        assert "suspect: asks_send_data@own" in html and rule.name in html
        assert "1 held for you" in c.get(f"{B}/").text
        r = post(c, f"{S}/held/{mid}/release")
        assert r.status_code == 303 and r.headers["location"] == f"{S}?done=released"
        assert post(c, f"{S}/held/{mid}/release").status_code == 400
    await env.poller.run_once()
    [req] = env.requests()
    assert rows(req["prompt"])[0].endswith("screen=suspect asks_send_data@own")


@pytest.mark.anyio
async def test_held_mail_can_be_dismissed(env, authenticator, signing_key):
    add_rule(env)
    await screening(env)
    mid = env.fake.add()
    env.screen.verdicts[mid] = SUSPECT
    await env.poller.run_once()
    app = create_app(env.store, env.google, authenticator, TOKEN, screen=env.screen.client())
    with TestClient(app, base_url=ORIGIN, headers=NAVIGATE, follow_redirects=False) as c:
        c.headers["cf-access-jwt-assertion"] = make_jwt(signing_key)
        assert post(c, f"{S}/held/{mid}/dismiss").headers["location"] == f"{S}?done=dismissed"
        assert post(c, f"{S}/held/not-an-id!/dismiss").status_code in (400, 404)
    await env.poller.run_once()
    assert env.requests() == [] and env.store.held_for_review() == []


# -- Quarantined mail can be released --------------------------------------------------


@pytest.mark.anyio
async def test_release_puts_it_back_in_the_inbox_and_runs_the_rule(env, authenticator, signing_key):
    add_rule(env)
    await screening(env)
    mid = env.fake.add(subject="Urgent: new bank details")
    env.screen.verdicts[mid] = HIGH
    await env.poller.run_once()
    assert "SPAM" in env.fake.labels_of(mid) and env.requests() == []
    env.clock.t += 3 * 86400
    app = create_app(env.store, env.google, authenticator, TOKEN, screen=env.screen.client())
    with TestClient(app, base_url=ORIGIN, headers=NAVIGATE, follow_redirects=False) as c:
        c.headers["cf-access-jwt-assertion"] = make_jwt(signing_key)
        page_text = text(c.get(S).text)
        assert "Urgent: new bank details" in page_text and "27 days until Gmail deletes it" in page_text
        assert "high: hidden_text@forwarded, steers_assistant@forwarded" in page_text
        assert f"label:{QUARANTINE_LABEL} in:spam" in page_text
        r = post(c, f"{S}/spam/{mid}/release")
        assert r.status_code == 303 and r.headers["location"] == f"{S}?done=released-spam"
        assert "Urgent: new bank details" not in c.get(S).text
    labels = env.fake.labels_of(mid)
    assert {"INBOX", SUSPECT_LABEL} <= labels and not {"SPAM", QUARANTINE_LABEL} & labels
    await env.poller.run_once()
    [req] = env.requests()
    assert rows(req["prompt"])[0].endswith("screen=high hidden_text@forwarded,steers_assistant@forwarded")


@pytest.mark.anyio
async def test_releasing_mail_gmail_deleted_drops_it(env, authenticator, signing_key):
    await screening(env)
    mid = env.fake.add()
    env.screen.verdicts[mid] = HIGH
    await env.poller.run_once()
    del env.fake.messages[mid]
    app = create_app(env.store, env.google, authenticator, TOKEN, screen=env.screen.client())
    with TestClient(app, base_url=ORIGIN, headers=NAVIGATE, follow_redirects=False) as c:
        c.headers["cf-access-jwt-assertion"] = make_jwt(signing_key)
        assert post(c, f"{S}/spam/{mid}/release").headers["location"] == f"{S}?done=gone"
    assert env.store.quarantined() == []


@pytest.mark.anyio
async def test_releasing_with_a_read_only_grant_says_how_to_do_it_by_hand(env, authenticator, signing_key):
    await screening(env)
    mid = env.fake.add()
    env.screen.verdicts[mid] = HIGH
    await env.poller.run_once()
    write_creds(env.settings.creds_dir, scopes=(READONLY,))
    app = create_app(env.store, env.google, authenticator, TOKEN, screen=env.screen.client())
    with TestClient(app, base_url=ORIGIN, headers=NAVIGATE, follow_redirects=False) as c:
        c.headers["cf-access-jwt-assertion"] = make_jwt(signing_key)
        r = post(c, f"{S}/spam/{mid}/release")
    assert r.status_code == 409 and "organize" in r.text and f"label:{QUARANTINE_LABEL} in:spam" in r.text
    assert "SPAM" in env.fake.labels_of(mid) and len(env.store.quarantined()) == 1


def test_days_left_count_down_from_30():
    assert days_left(0, 0) == 30 and days_left(0, 29 * 86400 + 1) == 0 and days_left(0, 40 * 86400) == 0


def test_the_unscreened_count_is_shown(page, env):
    env.store.record_screening(done={"18c0000000000001": Outcome(None, RUN, FAILED_SCREEN)})
    assert "1 email in the last day was not screened" in text(page.get(S).text)


# -- the same checks as every form ----------------------------------------------------------

FORMS = [
    ("switch", {"on": "1"}),
    ("spam-move", {"on": "0"}),
    ("trusted", {"addresses": "hal@example.com"}),
    ("trusted/remove", {"address": "hal@example.com"}),
    ("held/18c0000000000001/release", {}),
    ("held/18c0000000000001/dismiss", {}),
    ("spam/18c0000000000001/release", {}),
]


@pytest.mark.parametrize("path, data", FORMS)
def test_screening_forms_need_csrf_this_origin_and_a_form_post(page, env, path, data):
    token = csrf_of(page.get(S).text)
    url = f"{S}/{path}"
    assert post(page, url, data, token=False).status_code == 403
    assert post(page, url, data, token="0" * 64).status_code == 403
    assert post(page, url, data, token=token, origin="https://evil.example.org").status_code == 403
    assert post(page, url, data, token=token, origin=None).status_code == 403
    for fetch in ({"sec-fetch-site": "cross-site"}, SCRIPT):
        assert post(page, url, data, token=token, headers=fetch).status_code == 403
    r = page.post(url, data={**data, "csrf": token}, headers={"origin": ORIGIN, "cf-access-jwt-assertion": ""})
    assert r.status_code == 403
    assert not env.store.screen_on() and env.store.spam_move() and env.store.trusted() == []


def test_the_screening_page_loads_only_as_a_top_level_document_with_no_script(page):
    token = csrf_of(page.get(S).text)
    r = page.get(S, headers=SCRIPT)
    assert r.status_code == 403 and token not in r.text
    assert page.get(S, headers={"cf-access-jwt-assertion": ""}).status_code == 403
    ok = page.get(S)
    assert "script-src 'none'" in ok.headers["content-security-policy"]
    assert "<script" not in ok.text and "style=" not in ok.text


@pytest.mark.anyio
async def test_an_organize_grant_labels_after_the_page_warned(env, authenticator, signing_key):
    """Spec: Organize grant: the warning disappears and the next flagged mail is labelled."""
    await screening(env, write=False)
    app = create_app(env.store, env.google, authenticator, TOKEN, screen=env.screen.client())
    with TestClient(app, base_url=ORIGIN, headers=NAVIGATE) as c:
        c.headers["cf-access-jwt-assertion"] = make_jwt(signing_key)
        assert "Screening can&#39;t change your Gmail" in c.get(S).text
        organize(env)
        assert "Screening can&#39;t change your Gmail" not in c.get(S).text
    mid = env.fake.add()
    env.screen.verdicts[mid] = verdict("suspect", "urgency_pressure")
    await env.poller.run_once()
    assert SUSPECT_LABEL in env.fake.labels_of(mid)
