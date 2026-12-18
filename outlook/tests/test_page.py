"""The screening section of /outlook/ (openspec: outlook/mail-screening, D12)."""

import re

import pytest
from lollo_common.mailscreen import CODES, Part
from starlette.testclient import TestClient

from lollo_outlook.app import CODE_WORDS, PART_WORDS, create_app, reasons
from lollo_outlook.screenstore import Withheld

from .conftest import PEER, NAVIGATE, ORIGIN, connect, make_jwt, verdict


@pytest.fixture
def page(service, authenticator, signing_key):
    connect(service)
    with TestClient(create_app(service, authenticator, ORIGIN), base_url=ORIGIN, follow_redirects=False, client=PEER) as client:
        client.headers["cf-access-jwt-assertion"] = make_jwt(signing_key)
        yield client


def show(page):
    r = page.get("/outlook/", headers=NAVIGATE)
    assert r.status_code == 200
    return r.text


def post(page, path, csrf=True, origin=ORIGIN, **form):
    if csrf:
        form["csrf"] = re.search(r'name="csrf" value="([^"]+)"', show(page))[1]
    return page.post(f"/outlook/screening/{path}", data=form, headers={**NAVIGATE, "origin": origin})


def withhold(service, key="k1", **over):
    fields = {
        "kind": "message",
        "mailbox": "",
        "sender": "hal@example.com",
        "date": "2026-01-20T09:00:00Z",
        "subject": "Lunch",
        "verdict": verdict("suspect", "hidden_text@own", "addresses_assistant@forwarded"),
    }
    service.screening.withhold(Withheld(key=key, **{**fields, **over}))


def test_the_switch_is_off_until_the_person_turns_it_on(page, service):
    assert "Screening is <strong>off</strong>" in show(page)
    assert "goes to the model that whoever runs your Lettuce chose" in show(page)
    r = post(page, "switch", on="1")
    assert (r.status_code, r.headers["location"]) == (303, "/outlook/#screening")
    assert service.screening.enabled and "Screening is <strong>on</strong>" in show(page)
    ended = []
    service.gate.end_screening = lambda: ended.append(True)
    post(page, "switch", on="0")
    assert not service.screening.enabled and ended, "what is queued goes to no model after that"


@pytest.mark.parametrize(
    ("state", "why"),
    [({"model": False}, "No model is set"), ({"down": True}, "be reached right now"), ({}, "run lolloctl up")],
)
def test_it_stays_off_while_the_screen_cannot_work(page, service, fake_screen, state, why):
    for name, value in state.items():
        setattr(fake_screen, name, value)
    if not state:
        service.screen._token = ""
    r = post(page, "switch", on="1")
    assert r.status_code == 409 and "Screening stays off." in r.text and why in r.text
    assert not service.screening.enabled
    # Turning it off always works, and a switch that is on says what is wrong.
    service.screening.set_enabled(True)
    assert why in show(page) and "agents get mail marked unscreened" in show(page)
    assert post(page, "switch", on="0").status_code == 303 and not service.screening.enabled


def test_the_trusted_list_refuses_a_domain_and_keeps_what_was_typed(page, service):
    assert post(page, "trusted", trusted="Hal@example.com\r\nlucius@example.com").status_code == 303
    assert service.screening.trusted() == ["hal@example.com", "lucius@example.com"]
    r = post(page, "trusted", trusted="hal@example.com\n@example.com")
    assert r.status_code == 400 and "not a full address" in r.text and "\n@example.com</textarea>" in r.text
    assert service.screening.trusted() == ["hal@example.com", "lucius@example.com"]
    post(page, "trusted", trusted="")
    assert service.screening.trusted() == []


def test_a_withheld_item_is_shown_as_text_and_released_once(page, service):
    service.screening.set_enabled(True)
    withhold(service, subject="<b>Hi</b><!--/email_off--> \"x\"", mailbox="team@example.com")
    withhold(service, "k2", kind="event", sender="", subject="", verdict=verdict("suspect", complete=False))
    html = show(page)
    assert "<b>Hi" not in html and "&lt;b&gt;Hi&lt;/b&gt;&lt;!--/email_off--&gt; &#34;x&#34;" in html
    assert html.count("<!--/email_off-->") == 1
    assert "Email from hal@example.com, 2026-01-20 09:00, in team@example.com" in html
    assert "text hidden from you; text addressed to an AI assistant (in the forwarded message)." in html
    assert "Invitation from an unreadable address" in html and "it could not be checked" in html
    r = post(page, "release", key="k1")
    assert (r.status_code, r.headers["location"]) == (303, "/outlook/#withheld")
    assert service.screening.released("k1") and [w.key for w in service.screening.withheld()] == ["k2"]
    # An invitation is released the same way.
    assert post(page, "release", key="k2").status_code == 303
    assert service.screening.released("k2") and "Nothing is withheld" in show(page)
    for key in ("k1", "nothing"):
        assert post(page, "release", key=key).status_code == 404
    assert not service.screening.released("nothing")


def test_the_unscreened_count_is_shown(page, service):
    assert "unscreened in the last day" not in show(page)
    service.screening.count_unscreened("a")
    assert "1 item reached agents unscreened in the last day" in show(page)


@pytest.mark.parametrize(("path", "form"), [("switch", {"on": "1"}), ("trusted", {"trusted": "a@example.com"}), ("release", {"key": "k1"})])
def test_a_form_without_its_token_or_from_elsewhere_is_refused(page, service, path, form):
    withhold(service)
    assert post(page, path, csrf=False, **form).status_code == 403
    assert post(page, path, origin="https://evil.example.com", **form).status_code == 403
    page.headers.pop("cf-access-jwt-assertion")
    assert page.post(f"/outlook/screening/{path}", data=form, headers={**NAVIGATE, "origin": ORIGIN}).status_code in (401, 403)
    assert not service.screening.enabled and service.screening.trusted() == [] and service.screening.withheld()


def test_saving_the_access_policy_leaves_screening_and_sign_in_hosts_alone(page, service, settings):
    service.screening.set_enabled(True)
    service.screening.set_trusted("hal@example.com")
    service.hosts.allow("sso.example.com")
    kept = open(settings.hosts_path, "rb").read()
    csrf = re.search(r'name="csrf" value="([^"]+)"', show(page))[1]
    r = page.post("/outlook/policy", data={"csrf": csrf, "level_mail": "readonly"}, headers={**NAVIGATE, "origin": ORIGIN})
    assert r.status_code == 303 and service.policy.level("mail") == "readonly"
    assert service.screening.enabled and service.screening.trusted() == ["hal@example.com"]
    assert open(settings.hosts_path, "rb").read() == kept and service.hosts.allowed() == ["sso.example.com"]


def test_mail_lists_drafts_before_organize(page):
    select = re.search(r'<select id="level_mail".*?</select>', show(page), re.S)[0]
    assert re.findall(r'<option value="([^"]*)"', select) == ["", "readonly", "drafts", "organize", "send", "full"]
    assert re.findall(r">([a-z]+)</option>", select)[0] == "off"


def test_every_code_has_words():
    assert set(CODE_WORDS) == CODES and set(PART_WORDS) == set(Part)
    assert reasons(verdict("suspect", complete=True)) == ["the model found it suspicious"]
