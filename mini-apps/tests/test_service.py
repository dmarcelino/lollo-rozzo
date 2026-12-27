"""The rules without the web: mini-apps/data, mini-apps/sharing and
mini-apps/versions and mini-apps/access-requests, scenario by scenario."""

from __future__ import annotations

import pytest
from conftest import EDITOR, OWNER, PAGE_HTML, STRANGER, VIEWER, new_app, shared_app

from lollo_mini_apps import config, lint
from lollo_mini_apps.service import Conflict, Denied, Limit, Missing, Problem, Service
from lollo_mini_apps.store import LIVE, PREVIEW


def put(service: Service, app_id: str, email: str, scope: str, coll: str, rid, value, rev=None):
    return service.put(service.view(app_id, email), email, scope, coll, rid, value, rev)


def listed(service: Service, app_id: str, email: str, scope: str, coll: str):
    return {r.id: r.value for r in service.list(service.view(app_id, email), email, scope, coll)}


# -- data ------------------------------------------------------------------------
def test_unknown_scope_is_refused_naming_the_scopes(service):
    app_id = new_app(service)
    with pytest.raises(Problem, match="shared, mine"):
        put(service, app_id, OWNER, "submissions", "items", "a", {"x": 1})
    assert listed(service, app_id, OWNER, "shared", "items") == {}


def test_personal_data_is_private_to_its_person(service):
    app_id = shared_app(service)
    put(service, app_id, OWNER, "mine", "prefs", "p1", {"who": "owner"})
    put(service, app_id, EDITOR, "mine", "prefs", "p1", {"who": "editor"})
    assert listed(service, app_id, OWNER, "mine", "prefs") == {"p1": {"who": "owner"}}
    assert listed(service, app_id, EDITOR, "mine", "prefs") == {"p1": {"who": "editor"}}


def test_export_holds_shared_and_the_owners_own_mine_only(service):
    app_id = shared_app(service)
    put(service, app_id, OWNER, "shared", "items", "milk", {"done": False})
    put(service, app_id, OWNER, "mine", "prefs", "p", {"me": True})
    put(service, app_id, EDITOR, "mine", "prefs", "p", {"secret": "editor's"})
    out = service.export(app_id, OWNER)
    assert out["shared"] == {"items": [{"id": "milk", "value": {"done": False}}]}
    assert out["mine"] == {"prefs": [{"id": "p", "value": {"me": True}}]}
    assert "editor's" not in str(out)
    with pytest.raises(Denied):
        service.export(app_id, EDITOR)


def test_two_editors_on_one_record_the_second_gets_a_conflict(service):
    app_id = shared_app(service)
    first = put(service, app_id, OWNER, "shared", "items", "7", {"n": 1})
    second = put(service, app_id, EDITOR, "shared", "items", "7", {"n": 2}, rev=first.rev)
    with pytest.raises(Conflict) as e:
        put(service, app_id, OWNER, "shared", "items", "7", {"n": 3}, rev=first.rev)
    assert e.value.current is not None and e.value.current.value == {"n": 2} and e.value.current.rev == second.rev
    assert listed(service, app_id, OWNER, "shared", "items") == {"7": {"n": 2}}


def test_creating_a_record_that_exists_or_deleting_with_an_old_rev_conflicts(service):
    app_id = new_app(service)
    r = put(service, app_id, OWNER, "shared", "items", "a", {"n": 1})
    with pytest.raises(Conflict):
        put(service, app_id, OWNER, "shared", "items", "a", {"n": 2})
    view = service.view(app_id, OWNER)
    with pytest.raises(Conflict):
        service.delete_record(view, OWNER, "shared", "items", "a", r.rev - 1)
    service.delete_record(view, OWNER, "shared", "items", "a", r.rev)
    assert listed(service, app_id, OWNER, "shared", "items") == {}


def test_a_new_record_without_an_id_gets_one(service):
    app_id = new_app(service)
    r = put(service, app_id, OWNER, "shared", "items", None, {"n": 1})
    assert len(r.id) == 12 and r.rev >= 1


def test_revisions_never_repeat(service):
    app_id = new_app(service)
    revs = set()
    for i in range(5):
        r = put(service, app_id, OWNER, "shared", "items", f"r{i}", {"i": i})
        revs.add(r.rev)
    assert len(revs) == 5


def test_record_size_and_depth_limits(service):
    app_id = new_app(service)
    with pytest.raises(Limit, match="KiB"):
        put(service, app_id, OWNER, "shared", "items", "big", "x" * (config.MAX_RECORD_BYTES + 1))
    deep: object = 1
    for _ in range(config.MAX_RECORD_DEPTH + 1):
        deep = [deep]
    with pytest.raises(Limit, match="levels"):
        put(service, app_id, OWNER, "shared", "items", "deep", deep)


def test_half_an_emoji_is_refused_not_an_error(service):
    app_id = new_app(service)
    for value in ("\ud83d", {"text": "cut \ud83d"}, {"\ud83d": 1}):
        with pytest.raises(Problem, match="character"):
            put(service, app_id, OWNER, "shared", "items", "a", value)
    assert listed(service, app_id, OWNER, "shared", "items") == {}
    assert put(service, app_id, OWNER, "shared", "items", "a", "\U0001f600").value == "\U0001f600"


def test_the_app_data_limit_refuses_writes_and_reads_keep_working(service, monkeypatch):
    import lollo_mini_apps.service as svc

    monkeypatch.setattr(svc, "MAX_APP_DATA_BYTES", 100)
    app_id = new_app(service)
    put(service, app_id, OWNER, "shared", "items", "a", "x" * 60)
    with pytest.raises(Limit, match="data limit"):
        put(service, app_id, OWNER, "shared", "items", "b", "y" * 60)
    assert listed(service, app_id, OWNER, "shared", "items") == {"a": "x" * 60}


def test_values_must_be_plain_json(service):
    app_id = new_app(service)
    with pytest.raises(Problem):
        put(service, app_id, OWNER, "shared", "items", "a", float("nan"))
    with pytest.raises(Problem):
        put(service, app_id, OWNER, "shared", "bad name!", "a", 1)


# -- sharing -----------------------------------------------------------------------
def test_a_new_app_is_private(service):
    app_id = new_app(service)
    service.view(app_id, OWNER)
    for who in (EDITOR, STRANGER):
        with pytest.raises(Denied):
            service.view(app_id, who)


def test_a_grant_opens_one_app_only_and_hides_the_others(service):
    a = new_app(service)
    b = new_app(service, name="Other")
    service.share(a, OWNER, VIEWER, "viewer")
    assert service.view(a, VIEWER).role == "viewer"
    with pytest.raises(Denied) as e1:
        service.view(b, VIEWER)
    with pytest.raises(Denied) as e2:
        service.view("zzzzzzzzzzzz", VIEWER)
    assert str(e1.value) == str(e2.value)


def test_a_viewer_reads_shared_and_writes_only_their_own(service):
    app_id = shared_app(service)
    put(service, app_id, OWNER, "shared", "items", "milk", {"done": False})
    assert listed(service, app_id, VIEWER, "shared", "items") == {"milk": {"done": False}}
    with pytest.raises(Denied):
        put(service, app_id, VIEWER, "shared", "items", "eggs", {"done": False})
    assert listed(service, app_id, OWNER, "shared", "items") == {"milk": {"done": False}}
    put(service, app_id, VIEWER, "mine", "ticks", "milk", True)


def test_an_editor_writes_shared_but_cannot_share_or_delete(service):
    app_id = shared_app(service)
    put(service, app_id, EDITOR, "shared", "items", "eggs", {"done": False})
    with pytest.raises(Denied):
        service.share(app_id, EDITOR, STRANGER, "viewer")
    with pytest.raises(Denied):
        service.delete(app_id, EDITOR)
    with pytest.raises(Denied):
        service.publish(app_id, EDITOR, 1)


def test_revoking_ends_access_at_the_next_request(service):
    app_id = shared_app(service)
    service.unshare(app_id, OWNER, EDITOR)
    with pytest.raises(Denied):
        service.view(app_id, EDITOR)


def test_owners_follow_allowed_users(store, settings):
    from dataclasses import replace

    app_id = new_app(Service(store, settings))
    service = Service(store, replace(settings, allowed_users=frozenset({"alfred.two@gmail.com"})))
    with pytest.raises(Denied):
        service.view(app_id, OWNER)
    assert service.view(app_id, "alfred.two@gmail.com").role == "owner"


def test_emails_are_compared_lower_cased_and_exactly(service):
    app_id = new_app(service)
    assert service.share(app_id, OWNER, " Hal@Example.COM ", "editor") == EDITOR
    assert service.view(app_id, EDITOR).role == "editor"
    with pytest.raises(Denied):
        service.view(app_id, "h.al@example.com")
    with pytest.raises(Problem):
        service.share(app_id, OWNER, "not an email", "viewer")
    with pytest.raises(Problem):
        service.share(app_id, OWNER, EDITOR, "owner")
    with pytest.raises(Problem):
        service.share(app_id, OWNER, OWNER, "viewer")


def test_grant_limit(service, monkeypatch):
    import lollo_mini_apps.service as svc

    monkeypatch.setattr(svc, "MAX_GRANTS", 2)
    app_id = shared_app(service)
    with pytest.raises(Limit):
        service.share(app_id, OWNER, STRANGER, "viewer")
    service.share(app_id, OWNER, EDITOR, "viewer")  # a change of role is not a new grant


def test_deleting_an_app_removes_everything_and_says_no_access(service, store):
    app_id = shared_app(service)
    put(service, app_id, EDITOR, "mine", "p", "a", 1)
    put(service, app_id, VIEWER, "mine", "p", "a", 1)
    put(service, app_id, OWNER, "mine", "p", "a", 1)
    assert store.people_with_data(app_id) == 3
    service.delete(app_id, OWNER)
    with pytest.raises(Denied):
        service.view(app_id, OWNER)
    with pytest.raises(Missing):
        service.get_app(app_id)
    assert store.rows(app_id, LIVE) == [] and store.grants(app_id) == [] and store.snapshots(app_id) == []


# -- versions ----------------------------------------------------------------------
RENAME = [{"op": "rename_field", "collection": "products", "from": "price", "to": "cost"}]


def test_history_only_grows(service, store):
    app_id = new_app(service)
    service.save_version(app_id, PAGE_HTML + "<!-- 2 -->")
    service.save_version(app_id, PAGE_HTML + "<!-- 3 -->")
    assert [v["version"] for v in service.list_versions(app_id)] == [3, 2, 1]
    assert service.get_app(app_id, 2)["html"].endswith("<!-- 2 -->")


def test_a_private_app_goes_live_on_save(service):
    app_id = new_app(service)
    out = service.save_version(app_id, PAGE_HTML)
    assert out["live"] is True and out["version"] == 2
    v = service.view(app_id, OWNER)
    assert v.version == 2 and not v.draft


def test_saves_report_code_that_cannot_work_but_keep_it(service):
    # mini-apps/agent-tools: saves report code that cannot work in the sandbox.
    created = service.create_app("Poll", PAGE_HTML, ["preact"])
    assert created["warnings"] == [] and "warning" not in created["message"]
    bad = PAGE_HTML.replace("<p>hi</p>", "<script>if (!confirm('sure?')) alert('no');</script>")
    with_warnings = service.create_app("Poll 2", bad)
    assert with_warnings["warnings"] == [lint.SAY_DIALOGS]
    assert "1 warning: fix them, check the scripts with the mini-apps skill's check-app.mjs" in with_warnings["message"]
    app_id = with_warnings["app_id"]
    assert service.get_app(app_id)["html"] == bad  # saved as given
    saved = service.save_version(app_id, bad.replace("<title>t</title>", ""))
    assert saved["version"] == 2 and saved["warnings"] == [lint.SAY_DIALOGS, lint.SAY_TITLE]
    assert "2 warnings:" in saved["message"]
    assert service.save_version(app_id, PAGE_HTML)["warnings"] == []


def test_a_refused_save_gives_no_warnings(service):
    app_id = new_app(service)
    bad = PAGE_HTML.replace("<p>hi</p>", "<script>alert(1)</script>")
    with pytest.raises(Problem) as refused:
        service.save_version(app_id, bad, libraries=["jquery"])
    assert "sandbox" not in str(refused.value)
    assert [v["version"] for v in service.list_versions(app_id)] == [1]


def test_a_shared_app_waits_for_the_owner_to_publish(service):
    app_id = shared_app(service)
    out = service.save_version(app_id, PAGE_HTML)
    assert out["live"] is False and "draft" in out["message"]
    assert service.view(app_id, OWNER).version == 2 and service.view(app_id, OWNER).draft
    assert service.view(app_id, EDITOR).version == 1
    service.publish(app_id, OWNER, 2)
    assert service.view(app_id, EDITOR).version == 2


def test_publish_refuses_a_version_the_page_did_not_show(service):
    app_id = shared_app(service)
    service.save_version(app_id, PAGE_HTML)
    service.save_version(app_id, PAGE_HTML)
    with pytest.raises(Conflict, match="newer version"):
        service.publish(app_id, OWNER, 2)
    assert service.view(app_id, EDITOR).version == 1


def test_unknown_or_malformed_steps_are_refused_and_nothing_is_saved(service):
    app_id = new_app(service)
    deep: object = 1
    for _ in range(config.MAX_RECORD_DEPTH):
        deep = [deep]
    for steps in (
        [{"op": "run_script", "code": "x"}],
        [{"op": "rename_field", "collection": "a"}],
        "x",
        # a default nests one level down in a record, past the record depth limit
        [{"op": "set_default", "collection": "a", "field": "f", "value": deep}],
    ):
        with pytest.raises(Problem):
            service.save_version(app_id, PAGE_HTML, steps=steps)
    assert len(service.list_versions(app_id)) == 1


def test_unknown_libraries_and_large_files_are_refused(service):
    app_id = new_app(service)
    with pytest.raises(Problem, match="preact, chart"):
        service.save_version(app_id, PAGE_HTML, libraries=["jquery"])
    with pytest.raises(Limit, match="KiB"):
        service.save_version(app_id, "x" * (config.MAX_VERSION_BYTES + 1))
    assert len(service.list_versions(app_id)) == 1


def test_app_limit(service, monkeypatch):
    import lollo_mini_apps.service as svc

    monkeypatch.setattr(svc, "MAX_APPS", 1)
    new_app(service)
    with pytest.raises(Limit, match="limit"):
        new_app(service)


def test_publishing_renames_a_field_everywhere_after_a_snapshot(service, store):
    app_id = shared_app(service)
    put(service, app_id, OWNER, "shared", "products", "p1", {"price": 3})
    put(service, app_id, EDITOR, "mine", "products", "p2", {"price": 5})
    put(service, app_id, VIEWER, "mine", "products", "p3", {"price": 7, "x": 1})
    service.save_version(app_id, PAGE_HTML, steps=RENAME)
    plan = service.publish_plan(app_id, OWNER)
    assert plan["steps"] == ["Renames the field price to cost in every record of products."]
    service.publish(app_id, OWNER, 2)
    assert len(store.snapshots(app_id)) == 1
    values = [(r.person, r.value) for r in store.rows(app_id, LIVE)]
    assert all("price" not in v and "cost" in v for _, v in values)
    assert listed(service, app_id, VIEWER, "mine", "products") == {"p3": {"cost": 7, "x": 1}}


def test_a_failing_step_changes_nothing(service, store):
    app_id = shared_app(service)
    put(service, app_id, OWNER, "shared", "products", "p1", {"price": 3, "cost": 1})
    service.save_version(app_id, PAGE_HTML, steps=RENAME)
    with pytest.raises(Conflict, match="both price and cost"):
        service.publish(app_id, OWNER, 2)
    assert store.app(app_id).published == 1
    assert listed(service, app_id, EDITOR, "shared", "products") == {"p1": {"price": 3, "cost": 1}}


def test_a_failing_step_on_a_private_app_refuses_the_save(service):
    app_id = new_app(service)
    put(service, app_id, OWNER, "shared", "products", "p1", {"price": 3, "cost": 1})
    with pytest.raises(Problem, match="cannot apply"):
        service.save_version(app_id, PAGE_HTML, steps=RENAME)
    assert len(service.list_versions(app_id)) == 1


def test_all_steps_since_the_published_version_apply_in_order(service, store):
    app_id = shared_app(service)
    put(service, app_id, OWNER, "shared", "tasks", "t", {"status": "open"})
    service.save_version(app_id, PAGE_HTML, steps=[{"op": "rename_collection", "from": "tasks", "to": "todos"}])
    service.save_version(
        app_id, PAGE_HTML, steps=[{"op": "map_values", "collection": "todos", "field": "status", "map": {"open": "todo"}}]
    )
    service.publish(app_id, OWNER, 3)
    assert listed(service, app_id, EDITOR, "shared", "todos") == {"t": {"status": "todo"}}
    assert store.app(app_id).position == 2


def test_unchanged_records_keep_their_revision_through_a_migration(service):
    app_id = shared_app(service)
    a = put(service, app_id, OWNER, "shared", "products", "a", {"price": 1})
    b = put(service, app_id, OWNER, "shared", "other", "b", {"z": 1})
    service.save_version(app_id, PAGE_HTML, steps=RENAME)
    service.publish(app_id, OWNER, 2)
    view = service.view(app_id, OWNER)
    assert service.get(view, OWNER, "shared", "other", "b").rev == b.rev
    assert service.get(view, OWNER, "shared", "products", "a").rev != a.rev


def test_snapshots_are_pruned_to_the_limit(service, store, monkeypatch):
    import lollo_mini_apps.service as svc

    monkeypatch.setattr(svc, "SNAPSHOTS_KEPT", 3)
    app_id = new_app(service)
    for i in range(5):
        service.save_version(app_id, PAGE_HTML, steps=[{"op": "drop_collection", "collection": f"c{i}"}])
    snaps = store.snapshots(app_id)
    assert len(snaps) == 3 and [s.position for s in snaps] == [4, 3, 2]


# -- previews ------------------------------------------------------------------------
def test_a_draft_with_steps_runs_on_a_writable_preview_copy(service, store):
    app_id = shared_app(service)
    put(service, app_id, OWNER, "shared", "products", "p1", {"price": 3})
    put(service, app_id, EDITOR, "mine", "products", "e", {"price": 9})
    service.save_version(app_id, PAGE_HTML, steps=RENAME)
    view = service.view(app_id, OWNER)
    assert view.preview and view.space == PREVIEW
    assert listed(service, app_id, OWNER, "shared", "products") == {"p1": {"cost": 3}}
    put(service, app_id, OWNER, "shared", "products", "p2", {"cost": 4})
    # the published data is unchanged, and the editor's own data stays out of the copy
    assert listed(service, app_id, EDITOR, "shared", "products") == {"p1": {"price": 3}}
    assert all(r.person != EDITOR for r in store.rows(app_id, PREVIEW))
    service.publish(app_id, OWNER, 2)
    assert listed(service, app_id, OWNER, "shared", "products") == {"p1": {"cost": 3}}
    assert store.rows(app_id, PREVIEW) == []


def test_a_new_save_throws_the_preview_away(service, store):
    app_id = shared_app(service)
    service.save_version(app_id, PAGE_HTML, steps=RENAME)
    put(service, app_id, OWNER, "shared", "products", "tmp", {"cost": 1})
    service.save_version(app_id, PAGE_HTML)
    assert listed(service, app_id, OWNER, "shared", "products") == {}


def test_a_draft_without_steps_runs_on_live_data(service):
    app_id = shared_app(service)
    service.save_version(app_id, PAGE_HTML)
    view = service.view(app_id, OWNER)
    assert view.draft and not view.preview


# -- restore -------------------------------------------------------------------------
def test_restore_keeps_data_when_its_shape_is_unchanged(service):
    app_id = new_app(service, html=PAGE_HTML + "<!-- v1 -->")
    service.save_version(app_id, PAGE_HTML + "<!-- v2 -->")
    put(service, app_id, OWNER, "shared", "items", "a", 1)
    assert service.restore_plan(app_id, OWNER, 1)["kind"] == "keep"
    n = service.restore(app_id, OWNER, 1, None)
    assert n == 3
    assert service.get_app(app_id)["html"].endswith("<!-- v1 -->")
    assert listed(service, app_id, OWNER, "shared", "items") == {"a": 1}


def test_restore_across_a_migration_puts_back_the_snapshot_and_keeps_today(service, store):
    app_id = shared_app(service)
    put(service, app_id, OWNER, "shared", "products", "p1", {"price": 3})
    service.save_version(app_id, PAGE_HTML, steps=RENAME)
    service.publish(app_id, OWNER, 2)
    put(service, app_id, EDITOR, "shared", "products", "p2", {"cost": 8})
    plan = service.restore_plan(app_id, OWNER, 1)
    assert plan["kind"] == "snapshot"
    n = service.restore(app_id, OWNER, 1, plan["snapshot"])
    assert listed(service, app_id, EDITOR, "shared", "products") == {"p1": {"price": 3}}
    assert store.app(app_id).published == n and store.version(app_id, n).restored_from == 1
    # today's data was kept: restoring version 2 brings it back
    plan2 = service.restore_plan(app_id, OWNER, 2)
    assert plan2["kind"] == "snapshot"
    service.restore(app_id, OWNER, 2, plan2["snapshot"])
    assert listed(service, app_id, EDITOR, "shared", "products") == {"p1": {"cost": 3}, "p2": {"cost": 8}}


def test_a_migration_after_a_restore_never_shares_a_position_with_the_undone_one(service, store):
    app_id = new_app(service)
    put(service, app_id, OWNER, "shared", "products", "p1", {"price": 3})
    service.save_version(app_id, PAGE_HTML, steps=RENAME)  # v2: price -> cost
    plan = service.restore_plan(app_id, OWNER, 1)
    service.restore(app_id, OWNER, 1, plan["snapshot"])  # v3: back to price
    service.save_version(  # v4: another shape
        app_id, PAGE_HTML, steps=[{"op": "rename_field", "collection": "products", "from": "price", "to": "amount"}]
    )
    assert store.version(app_id, 4).position != store.version(app_id, 2).position
    # restoring v2 puts back the data in v2's shape, not v4's
    plan2 = service.restore_plan(app_id, OWNER, 2)
    assert plan2["kind"] == "snapshot"
    service.restore(app_id, OWNER, 2, plan2["snapshot"])
    assert listed(service, app_id, OWNER, "shared", "products") == {"p1": {"cost": 3}}


def test_restore_refuses_when_the_page_showed_another_plan(service):
    app_id = new_app(service)
    service.save_version(app_id, PAGE_HTML, steps=RENAME)
    plan = service.restore_plan(app_id, OWNER, 1)
    with pytest.raises(Conflict):
        service.restore(app_id, OWNER, 1, None)
    service.restore(app_id, OWNER, 1, plan["snapshot"])


def test_restore_is_refused_when_the_snapshot_was_pruned(service, monkeypatch):
    import lollo_mini_apps.service as svc

    monkeypatch.setattr(svc, "SNAPSHOTS_KEPT", 1)
    app_id = new_app(service)
    service.save_version(app_id, PAGE_HTML, steps=RENAME)
    service.save_version(app_id, PAGE_HTML, steps=[{"op": "drop_field", "collection": "products", "field": "x"}])
    plan = service.restore_plan(app_id, OWNER, 1)
    assert plan["kind"] == "refused" and "no longer kept" in plan["reason"]
    with pytest.raises(Conflict, match="no longer kept"):
        service.restore(app_id, OWNER, 1, None)


def test_only_owners_restore(service):
    app_id = shared_app(service)
    with pytest.raises(Denied):
        service.restore_plan(app_id, EDITOR, 1)


# -- agents ------------------------------------------------------------------------
def test_agent_results_carry_the_url_and_text_is_cleaned(service):
    out = service.create_app(name="Shop‮ping\U000e0041", html=PAGE_HTML, agent="Ag⁦ent")
    assert out["url"] == f"https://alfred-apps.example.com/a/{out['app_id']}/"
    assert service.list_apps()[0]["name"] == "Shopping"
    assert service.list_versions(out["app_id"])[0]["agent"] == "Agent"


# -- access requests (mini-apps/access-requests) ---------------------------------------
def later(store, days: float) -> None:
    store.now.t += days * config.DAY


def test_a_request_is_stored_once_and_notifies_the_owner(service, store):
    a = new_app(service, name="Budget")
    stored, notice = service.request_access(a, STRANGER)
    assert stored is True
    assert notice == {
        "title": "Access request",
        "body": f'{STRANGER} asks to use "Budget"',
        "url": "/mini-apps/requests",
        "tag": f"mini-apps-request-{a}",
    }
    assert service.request_access(a, STRANGER) == (False, None)
    [(r, app)] = service.requests(OWNER)
    assert r.email == STRANGER and app.id == a and service.pending_counts(OWNER) == {a: 1}


def test_requests_for_unknown_apps_owners_and_people_with_access_are_not_stored(service, store):
    a = shared_app(service)
    for app_id, who in (("zzzzzzzzzzzz", STRANGER), ("../../etc", STRANGER), (a, OWNER), (a, VIEWER), (a, EDITOR)):
        assert service.request_access(app_id, who) == (False, None)
    assert service.requests(OWNER) == []


def test_a_request_from_an_address_sharing_would_refuse_is_not_stored(service):
    # It could never be approved (share() checks the address), so it would wait for nothing.
    a = new_app(service)
    assert service.request_access(a, "no-at-sign.example.com") == (False, None)
    assert service.requests(OWNER) == []


def test_one_notice_per_app_per_hour(service, store):
    a, b = new_app(service), new_app(service)
    assert service.request_access(a, STRANGER)[1] is not None
    assert service.request_access(a, "other@example.com") == (True, None)
    assert service.request_access(b, "other@example.com")[1] is not None
    store.now.t += config.NOTICE_INTERVAL
    assert service.request_access(a, "third@example.com")[1] is not None
    assert len(service.requests(OWNER)) == 4


def test_an_app_holds_at_most_its_limit_of_pending_requests(service, monkeypatch):
    import lollo_mini_apps.service as svc

    monkeypatch.setattr(svc, "MAX_PENDING_REQUESTS", 2)
    a = new_app(service)
    assert service.request_access(a, "one@example.com")[0] and service.request_access(a, "two@example.com")[0]
    assert service.request_access(a, "three@example.com") == (False, None)
    assert service.request_access(new_app(service), "three@example.com")[0]


def test_pending_requests_expire_and_may_be_made_again(service, store):
    a = new_app(service)
    service.request_access(a, STRANGER)
    later(store, config.REQUEST_DAYS)
    assert service.requests(OWNER) == [] and service.pending_counts(OWNER) == {}
    assert service.request_access(a, STRANGER)[0] is True


def test_approving_grants_the_chosen_role_and_removes_the_request(service):
    a = new_app(service)
    service.request_access(a, STRANGER)
    [(r, _)] = service.requests(OWNER)
    with pytest.raises(Problem):
        service.approve_request(r.id, OWNER, "owner")
    with pytest.raises(Denied):
        service.approve_request(r.id, EDITOR, "editor")
    service.approve_request(r.id, OWNER, "editor")
    assert service.view(a, STRANGER).role == "editor"
    assert service.requests(OWNER) == []
    with pytest.raises(Missing):
        service.approve_request(r.id, OWNER, "viewer")


def test_approving_at_the_grant_limit_is_refused_and_keeps_the_request(service, monkeypatch):
    import lollo_mini_apps.service as svc

    a = shared_app(service)
    service.request_access(a, STRANGER)
    [(r, _)] = service.requests(OWNER)
    monkeypatch.setattr(svc, "MAX_GRANTS", 2)
    with pytest.raises(Limit):
        service.approve_request(r.id, OWNER, "viewer")
    assert len(service.requests(OWNER)) == 1


def test_a_declined_person_cannot_ask_again_for_thirty_days(service, store):
    a = new_app(service)
    service.request_access(a, STRANGER)
    [(r, _)] = service.requests(OWNER)
    service.decline_request(r.id, OWNER)
    assert service.requests(OWNER) == []
    later(store, config.DECLINE_DAYS - 1)
    assert service.request_access(a, STRANGER) == (False, None)
    later(store, 1)
    assert service.request_access(a, STRANGER)[0] is True


def test_sharing_by_hand_removes_a_waiting_request(service):
    a = new_app(service)
    service.request_access(a, STRANGER)
    service.share(a, OWNER, STRANGER, "viewer")
    assert service.requests(OWNER) == []


def test_deleting_an_app_deletes_its_requests(service, store):
    a = new_app(service)
    service.request_access(a, STRANGER)
    service.delete(a, OWNER)
    assert store._q("SELECT count(*) AS n FROM requests")[0]["n"] == 0
    assert store._q("SELECT count(*) AS n FROM request_notices")[0]["n"] == 0


def test_agent_results_carry_the_manage_url_on_the_lollo_host(service, settings):
    out = service.create_app(name="S", html=PAGE_HTML)
    page = f"{settings.owner_origin}/mini-apps/a/{out['app_id']}"
    assert out["manage_url"] == page
    assert service.save_version(out["app_id"], PAGE_HTML)["manage_url"] == page
    assert service.get_app(out["app_id"])["manage_url"] == page
    assert service.list_apps()[0]["manage_url"] == page
