"""Planner's settings and its section on the page (openspec planner-access, D2, D4, D5,
specs planner-connection)."""

import html as markup
import json
import re

import httpx
import pytest
from starlette.testclient import TestClient

from lollo_outlook.app import UNKNOWN_PLAN, create_app
from lollo_outlook.graph_session import NO_PLANS
from lollo_outlook.levels import (
    LEVELS,
    MAX_PLANS,
    InvalidPolicy,
    Policy,
    apply_update,
    is_planner_id,
    parse_policy,
    plan_of_link,
    policy_to_json,
)
from lollo_outlook.recipients import AllowedRecipients

from .conftest import NAVIGATE, ORIGIN, PEER, call_tool, in_view, make_jwt, panel, session
from .planner import PLANS_ONLY, planner_id, turn_on
from .teams import ALFRED, HAL, TID, graph_token, sign_in

ME = [ALFRED, TID]
ON = {"plannerOn": True, "plannerAccount": ME, "levels": {"planner": "manage"}}
LISTS = {"plannerPlans": [planner_id("launch")], "plannerAssignees": ["hal@example.com"]}

# ── the policy ───────────────────────────────────────────────────────────────


def test_a_file_from_before_planner_loads_with_it_off():
    old = {"levels": {"mail": "send", "teams": "readonly"}, "allowedRecipients": ["@example.com"], "teamsOn": True, "teamsAccount": ME}
    policy = parse_policy(old)
    assert not policy.planner_on and policy.level("planner") is None and policy.planner_account is None
    assert policy.planner_plans == () and policy.planner_assignees == ()
    assert policy.level("mail") == "send" and policy.allowed_recipients == ("@example.com",) and policy.teams_allowed(ALFRED, TID)


def test_it_is_kept_as_it_was_saved():
    plans = [planner_id("b"), planner_id("a"), planner_id("b")]
    policy = apply_update(Policy(), {**ON, "plannerPlans": plans, "plannerAssignees": ["Hal@example.com", "@example.org", ""]})
    assert policy.planner_plans == (planner_id("b"), planner_id("a"))
    assert policy.planner_assignees == ("hal@example.com", "@example.org")
    assert parse_policy(json.loads(json.dumps(policy_to_json(policy)))) == parse_policy(policy_to_json(policy))
    assert policy_to_json(parse_policy(policy_to_json(policy))) == policy_to_json(policy)


def test_each_level_holds_the_ones_below_it():
    order = ("readonly", "create", "edit", "manage", "full")
    assert LEVELS["planner"] == order
    for have, level in enumerate(order):
        policy = apply_update(Policy(), {**ON, "levels": {"planner": level}})
        assert [policy.planner_permits(ALFRED, TID, needed) for needed in order] == [at <= have for at in range(5)]
    assert not Policy().planner_permits(ALFRED, TID, "readonly")


@pytest.mark.parametrize(
    "raw",
    [
        {**ON, "plannerOn": "yes"},
        {**ON, "plannerOn": 1},
        {**ON, "plannerAccount": None},
        {**ON, "plannerAccount": [ALFRED]},
        {**ON, "plannerAccount": [ALFRED, ""]},
        {**ON, "levels": {"planner": "owner"}},
        {**ON, "levels": {"planner": True}},
        {**ON, "levels": {}},
    ],
)
def test_anything_not_known_loads_as_off(raw):
    policy = parse_policy(raw)
    assert policy.level("planner") is None and not policy.planner_permits(ALFRED, TID, "readonly")


def test_the_level_and_the_lists_are_one_accounts():
    policy = parse_policy({**ON, **LISTS})
    assert policy.planner_permits(ALFRED, TID, "manage")
    assert not policy.planner_permits(HAL, TID, "readonly") and not policy.planner_permits(ALFRED, "other", "readonly")
    moved = apply_update(policy, {"plannerAccount": [HAL, TID], "plannerOn": False, "levels": {"planner": None}})
    assert not moved.planner_on and moved.planner_plans == () and moved.planner_assignees == ()
    # A list without the account it is for is nobody's.
    lost = parse_policy({**ON, **LISTS, "plannerAccount": None})
    assert lost.planner_plans == () and lost.planner_assignees == ()
    # Off and on again for the same account, both are as they were.
    off = apply_update(policy, {"plannerOn": False, "levels": {"planner": None}})
    assert off.planner_plans == policy.planner_plans and off.planner_assignees == policy.planner_assignees


def test_a_malformed_entry_is_dropped_on_load_and_refused_on_save():
    good = planner_id("a")
    loaded = parse_policy({**ON, "plannerPlans": ["../users", good, None, 5], "plannerAssignees": ["a@b.test, c@d.test", "@example.com", 3]})
    assert loaded.planner_plans == (good,) and loaded.planner_assignees == ("@example.com",)
    assert parse_policy({**ON, "plannerPlans": good, "plannerAssignees": "@example.com"}).planner_assignees == ()
    for bad in (["../users"], [good, ""], good, [5]):
        with pytest.raises(InvalidPolicy, match="plan ids"):
            apply_update(parse_policy(ON), {"plannerPlans": bad})
    for bad in (["Hal <hal@example.com>"], ["hal"], "hal@example.com", [5]):
        with pytest.raises(InvalidPolicy):
            apply_update(parse_policy(ON), {"plannerAssignees": bad})
    many = [planner_id(f"p{n}") for n in range(MAX_PLANS + 1)]
    with pytest.raises(InvalidPolicy, match=str(MAX_PLANS)):
        apply_update(parse_policy(ON), {"plannerPlans": many})
    assert len(parse_policy({**ON, "plannerPlans": many}).planner_plans) == MAX_PLANS


def test_a_level_needs_planner_connected():
    with pytest.raises(InvalidPolicy, match="Connect Planner first"):
        apply_update(Policy(), {"levels": {"planner": "readonly"}})
    with pytest.raises(InvalidPolicy, match="Sign in to Outlook first"):
        apply_update(Policy(), {"plannerOn": True})


def test_the_form_of_a_plans_id():
    good = ["aB3-_" + "x" * 23, "0" * 28]
    bad = ["x" * 27, "x" * 29, "../users" + "x" * 20, "x" * 27 + "/", "x" * 27 + "\n", "\u00e9" * 28, "", None, 3]
    assert all(map(is_planner_id, good)) and not any(map(is_planner_id, bad))
    assert not Policy(planner_plans=("x" * 28,)).lists_plan("X" * 28), "its case counts"


def test_an_empty_assignee_list_allows_nobody_and_mails_everybody():
    mail = AllowedRecipients([], "alfred@example.com")
    planner = AllowedRecipients([], "alfred@example.com", empty_allows_all=False)
    assert mail.outside(["hal@example.com"]) == []
    assert planner.outside(["hal@example.com", "Alfred@example.com"]) == ["hal@example.com"]
    listed = AllowedRecipients(["@example.com"], "alfred@example.com", empty_allows_all=False)
    assert listed.outside(["hal@example.com", "hal@example.net", ""]) == ["hal@example.net", "a recipient without an address"]


# ── a plan's link ────────────────────────────────────────────────────────────

PLAN = planner_id("launch")


@pytest.mark.parametrize(
    "link",
    [
        f"https://planner.cloud.microsoft/webui/plan/{PLAN}/view/board?tid={TID}",
        f"https://planner.cloud.microsoft/{TID}/en-US/Home/Planner/#/plantaskboard?groupId=x&planId={PLAN}",
        f"  https://tasks.office.com/example.com/Home/PlanViews/{PLAN}?Type=PlanLink&Channel=Link \n",
        f"https://tasks.office.com/example.com/en-US/Home/Planner/?planId={PLAN}",
    ],
)
def test_the_plan_of_a_link(link):
    assert plan_of_link(link) == PLAN


@pytest.mark.parametrize(
    "link",
    [
        f"https://example.net/webui/plan/{PLAN}",
        f"https://planner.cloud.microsoft.example.net/webui/plan/{PLAN}",
        f"https://planner.cloud.microsoft@example.net/webui/plan/{PLAN}",
        f"https://alfred@planner.cloud.microsoft/webui/plan/{PLAN}",
        f"https://planner.cloud.microsoft:8443/webui/plan/{PLAN}",
        f"http://planner.cloud.microsoft/webui/plan/{PLAN}",
        f"https://planner.cloud.microsoft/webui/task/{PLAN}",
        "https://planner.cloud.microsoft/webui/plan/../users",
        f"https://planner.cloud.microsoft/?planId={PLAN}&planId={planner_id('other')}",
        "https://[", PLAN, "", None, 5,
    ],
)  # fmt: skip
def test_any_other_link_names_no_plan(link):
    assert plan_of_link(link) == ""


# ── the page ─────────────────────────────────────────────────────────────────


@pytest.fixture
def page(service, authenticator, signing_key, fake_planner):
    sign_in(service)
    with TestClient(create_app(service, authenticator, ORIGIN), base_url=ORIGIN, follow_redirects=False, client=PEER) as client:
        client.headers["cf-access-jwt-assertion"] = make_jwt(signing_key)
        # Connecting would open the sign-in browser, which there is none of here.
        service.tries = []

        def kept_sign_in():
            service.tries.append(True)
            service.planner.take(service.store.connection, [fake_planner.token])

        service.signin.connect_planner = kept_sign_in
        yield client


def show(page, path=""):
    r = page.get(f"/outlook/{path}", headers=NAVIGATE)
    assert r.status_code == 200, r.text
    return r.text


def section(page):
    return " ".join(panel(show(page), "planner").split())


def fields(html, name):
    return re.findall(rf'name="{name}" value="([^"]*)"', html)


def post(page, path, csrf=True, origin=ORIGIN, **form):
    form = {**({"csrf": fields(show(page), "csrf")[0]} if csrf else {}), **form}
    return page.post(f"/outlook/{path}", data=form, headers={**NAVIGATE, "origin": origin})


def choose(page, *listed, at="planner", path="planner/plans", **over):
    """The form of the plans as the browser sends it, with these ticked."""
    html = show(page, at)
    form = {"account": fields(html, "account")[0], "shown": fields(html, "shown"), "listed": list(listed), **over}
    return post(page, path, **form)


def save(page, **form):
    """The form of the level and the assignees as the browser sends it."""
    html = section(page)
    return post(page, "planner/settings", **{"account": fields(html, "account")[0], **form})


def test_a_form_shown_for_another_mailbox_saves_nothing(page, service, fake_planner):
    turn_on(service, fake_planner, level=None)
    shown = fields(section(page), "account")[0]
    assert ALFRED not in shown
    service.connect(session(oid=HAL, tid=TID))
    service.update_policy({"plannerOn": True, "plannerAccount": [HAL, TID]})
    before = service.policy
    for account in (shown, "", "x"):
        r = save(page, planner_level="full", planner_assignees="@example.com", account=account)
        assert r.status_code == 409 and "Another mailbox" in r.text and service.policy == before


def test_the_states_of_the_section(page, service, fake_planner):
    launch = fake_planner.plan("launch", "Launch")
    html = section(page)
    assert "Connect Planner" in html and "planner_level" not in html and "IT department" in html
    assert page.get("/outlook/planner", headers=NAVIGATE).status_code == 303 and fake_planner.requests == []
    r = post(page, "planner/connect")
    assert (r.status_code, r.headers["location"]) == (303, "/outlook/#planner") and service.tries == [True]
    html = section(page)
    assert "Planner is <strong>connected</strong>" in html and 'name="planner_level" value="" checked' in html
    assert "You list no plan, so agents can't write in any" in html
    assert "Planner is set to off" in call_tool(page, "planner_list_plans", {})["error"]
    assert save(page, planner_level="readonly", planner_assignees="").status_code == 303
    assert call_tool(page, "planner_list_plans", {})["plans"][0]["id"] == launch
    assert post(page, "planner/off").status_code == 303
    assert "Connect Planner" in section(page) and "Planner is off" in call_tool(page, "planner_list_plans", {})["error"]


def test_the_section_says_what_agents_read_and_what_cannot_be_undone(page, service, fake_planner):
    turn_on(service, fake_planner, level=None)
    html = markup.unescape(section(page))
    assert "Before you set a level" not in html
    points = html[html.index("<legend>What agents may do") : html.index("Save Planner</button>")]
    for said in (
        "every plan your account can open", "Nothing checks the text of plans for instructions meant for agents",
        "Everyone in the plan sees them", "under your name", "needs your IT department's agreement", "own, not Microsoft's",
        "Premium plans can't be used", "a task assigned to nobody is not",
        "Only <code>full</code> lets agents delete", "A deleted task can't be recovered", "can't be brought back either",
        "only assignee, also when a colleague created it", "Leave empty for nobody but you", "where empty means no restriction",
    ):  # fmt: skip
        assert said in points, said
    # What decides a choice is in the level's line, in view.
    points = in_view(points)
    choices = {level: points[points.index(f'value="{level}"') :].split("</label>")[0] for level in LEVELS["planner"]}
    assert [level for level, text in choices.items() if "Can't be undone" in text] == ["full"] and "for good" in choices["full"]
    assert "every plan your account can open" in choices["readonly"] and "not only the ones you list" in choices["readonly"]
    assert "for nobody or for you" in choices["create"] and "under your name" in choices["create"]
    assert "overwrite" in choices["edit"] and "tasks assigned only to you" in choices["edit"] and "for good" in choices["edit"]
    assert "overwrite" in choices["manage"] and "colleagues'" in choices["manage"]


def test_the_level_and_the_assignees_are_saved_together(page, service, fake_planner):
    turn_on(service, fake_planner, PLAN)
    r = save(page, planner_level="manage", planner_assignees="hal@example.com\r\n@example.org\r\n")
    assert r.status_code == 303 and service.policy.level("planner") == "manage"
    assert service.policy.planner_assignees == ("hal@example.com", "@example.org") and service.policy.planner_plans == (PLAN,)
    assert service.policy.allowed_recipients == ()
    html = section(page)
    assert 'value="manage" checked' in html and "hal@example.com @example.org</textarea>" in html
    # What is refused changes nothing, and what was typed stays.
    before = service.policy
    for level, people in (("manage", "Hal <hal@example.com>"), ("all", "hal@example.com")):
        r = save(page, planner_level=level, planner_assignees=people)
        assert r.status_code == 400 and "Nothing was changed" in r.text and service.policy == before
        assert people.replace("<", "&lt;").replace(">", "&gt;") in r.text


def test_plans_are_ticked_and_unticked(page, service, fake_planner):
    launch, other = fake_planner.plan("launch", "<script>alert(1)</script> & <b>bold</b>"), fake_planner.plan("other", "Other")
    turn_on(service, fake_planner)
    html = show(page, "planner")
    assert "&lt;script&gt;alert(1)&lt;/script&gt; &amp; &lt;b&gt;bold" in html and "<script>alert" not in html
    assert ALFRED not in html and TID not in html and " checked" not in html
    r = choose(page, launch)
    assert (r.status_code, r.headers["location"]) == (303, "/outlook/planner?saved=1")
    assert "was saved" in show(page, "planner?saved=1") and service.policy.planner_plans == (launch,)
    assert "You list 1 plan." in section(page)
    assert re.search(rf'name="listed" value="{launch}" checked', show(page, "planner"))
    assert choose(page, other).status_code == 303 and service.policy.planner_plans == (other,)
    # A plan that was not shown is not listed by a tick alone.
    assert choose(page, planner_id("elsewhere")).status_code == 303
    assert planner_id("elsewhere") not in service.policy.planner_plans


def test_a_listed_plan_that_is_not_in_microsofts_list(page, service, fake_planner):
    hidden, gone = fake_planner.plan("hidden", "Hidden"), planner_id("gone")
    fake_planner.unlisted = {hidden}
    turn_on(service, fake_planner, hidden, gone)
    html = show(page, "planner")
    assert "Hidden" in html and UNKNOWN_PLAN in html.replace("&#39;", "'") and html.count(" checked") == 2
    # So that it can be taken off.
    assert choose(page, hidden).status_code == 303 and service.policy.planner_plans == (hidden,)


def test_more_plans_come_in_pages(page, service, fake_planner):
    for number in range(150):
        fake_planner.plan(f"p{number}")
    turn_on(service, fake_planner)
    html = show(page, "planner")
    link = re.search(r'href="/outlook/(planner\?further=[^"]+)"', html)[1]
    assert "skiptoken" not in link and "Save first" in html and len(fields(html, "shown")) == 100
    more = show(page, link)
    assert len(fields(more, "shown")) == 50 and "Back to the start" in more
    assert choose(page, planner_id("p120"), at=link).status_code == 303
    # Saving the first page leaves the other page's tick: listed plans are always shown first.
    assert choose(page, planner_id("p1"), planner_id("p120")).status_code == 303
    assert set(service.policy.planner_plans) == {planner_id("p1"), planner_id("p120")}
    assert "no longer up to date" in show(page, link)
    # At most 50.
    r = choose(page, *(planner_id(f"p{number}") for number in range(51)))
    assert r.status_code == 400 and "Nothing was saved" in r.text and len(service.policy.planner_plans) == 2


def test_a_plan_is_added_by_its_link(page, service, fake_planner):
    hidden = fake_planner.plan("hidden", "Hidden")
    fake_planner.unlisted = {hidden}
    turn_on(service, fake_planner, PLAN)
    fake_planner.plan("launch")

    def add(link):
        return choose(page, at="planner", path="planner/plans/add", link=link)

    assert add(f"https://planner.cloud.microsoft/webui/plan/{hidden}/view/board").status_code == 303
    assert service.policy.planner_plans == (PLAN, hidden)
    before = service.policy
    fake_planner.requests.clear()
    r = add(f"https://example.net/webui/plan/{hidden}?<b>")
    assert r.status_code == 400 and "not a link to a plan" in r.text and "?&lt;b&gt;" in r.text
    assert not any("example.net" in url for url in fake_planner.asked()), "a link is never opened"
    r = add(f"https://planner.cloud.microsoft/webui/plan/{planner_id('nothere')}")
    assert r.status_code == 400 and "let your account read it" in r.text and "SECRET" not in r.text
    fake_planner.status = [("/planner/plans/", httpx.Response(429, json={}))]
    assert add(f"https://planner.cloud.microsoft/webui/plan/{planner_id('later')}").status_code == 503
    assert service.policy == before


def test_a_form_of_an_earlier_mailbox_saves_nothing(page, service, fake_planner):
    launch = fake_planner.plan("launch")
    turn_on(service, fake_planner)
    account = fields(show(page, "planner"), "account")[0]
    service.connect(session(oid=HAL, tid=TID))
    service.update_policy({"plannerOn": True, "plannerAccount": [HAL, TID]})
    service._use_graph()
    fake_planner.token = graph_token(oid=HAL, scp=PLANS_ONLY)
    assert service.planner.take(service.store.connection, [fake_planner.token]) == ""
    r = post(page, "planner/plans", account=account, shown=[launch], listed=[launch])
    assert r.status_code == 409 and "nothing was saved" in r.text
    r = post(page, "planner/plans/add", account=account, link=f"https://planner.cloud.microsoft/webui/plan/{launch}")
    assert r.status_code == 409 and service.policy.planner_plans == ()


def test_when_microsoft_does_not_answer_the_page_says_so(page, service, fake_planner):
    turn_on(service, fake_planner, PLAN)
    fake_planner.status = [("/planner/", httpx.Response(429, headers={"retry-after": "30"}))]
    r = page.get("/outlook/planner", headers=NAVIGATE)
    # Cloudflare puts a page of its own in place of a 502 or 504.
    assert r.status_code == 503 and "30 seconds" in r.text and "Save plans" not in r.text


def test_saving_the_other_levels_leaves_planner_as_it_was(page, service, fake_planner):
    turn_on(service, fake_planner, PLAN, level="edit", assignees=("@example.com",))
    assert "level_planner" not in show(page)
    before = service.policy
    assert post(page, "policy", level_mail="send").status_code == 303
    after = service.policy
    assert after.level("mail") == "send" and after.level("planner") == "edit" and service.planner.token
    assert (after.planner_plans, after.planner_assignees) == (before.planner_plans, before.planner_assignees)


@pytest.mark.parametrize("path", ["connect", "off", "settings", "plans", "plans/add"])
def test_each_form_needs_its_token_and_this_site(page, service, fake_planner, path):
    turn_on(service, fake_planner, PLAN)
    before = service.policy
    assert post(page, f"planner/{path}", csrf=False).status_code == 403
    assert post(page, f"planner/{path}", origin="https://example.net").status_code == 403
    assert page.get(f"/outlook/planner/{path}", headers=NAVIGATE).status_code in (404, 405)
    assert service.policy == before and service.tries == []


def test_why_it_is_not_connected_and_what_to_do(page, service, fake_planner):
    turn_on(service, fake_planner)
    service.graph.clear()
    service.planner.note(NO_PLANS)
    html = section(page)
    assert NO_PLANS in html and "Try again" in html and "Choose plans" not in html
    service.planner.opening(True)
    assert "Reload the page" in section(page)


def test_without_a_mailbox_it_asks_to_sign_in_first(page, service):
    service.store.disconnect()
    assert "Sign in to Outlook above first" in section(page)
    assert post(page, "planner/connect").status_code == 409 and not service.policy.planner_on
