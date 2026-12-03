import json
import logging
import sqlite3
from collections import Counter

import anyio
import pytest
from lollo_common import notify
from lollo_common.notify import Notifier

from lollo_vault.config import (
    ERASE_GRACE_SECONDS,
    HANDLE_TTL_SECONDS,
    MAX_HANDLES,
    MAX_PENDING,
    MAX_WAIT_SECONDS,
    NOTICE_RETRY_FOR_SECONDS,
    NOTICE_RETRY_MAX_SECONDS,
    REQUEST_TTL_SECONDS,
)
from lollo_vault.service import Service
from lollo_vault.vault import Vault, VaultError

from .conftest import (
    CARD,
    EMAIL,
    FAST_KDF,
    NOTIFY_TOKEN,
    ORIGIN,
    PASSPHRASE,
    PHONE,
    SECRET,
    STREET,
    FakeTransport,
    Sleeper,
    add_address,
    add_card,
    make_service,
    with_service,
)

pytestmark = pytest.mark.anyio

# Text delivery puts values in the conversation; it needs a reason.
AS_TEXT = {"delivery": "text", "reason": "compare it with the address on the invoice"}


async def test_list_secrets_shows_public_details_never_private_values(settings, vault):
    add_address(vault)
    add_card(vault)
    listed = make_service(settings, vault).list_secrets()
    text = json.dumps(listed)
    for needle in (STREET, CARD, SECRET, "Lisboa", '123"'):
        assert needle not in text
    card = next(s for s in listed["secrets"] if s["name"] == "Visa")
    assert card["type"] == "Card"
    assert card["details"] == {"Cardholder name": "Alfred Test", "Brand": "Visa"}
    assert [f["key"] for f in card["private_fields"]] == ["number", "exp_month", "exp_year", "code", "notes"]
    assert all(f["needs_approval"] for f in card["private_fields"])
    address = next(s for s in listed["secrets"] if s["name"] == "Home address")
    assert address["details"] == {"First name": "Alfred", "Last name": "Test", "Country": "Portugal"}
    assert address["use_for"] == "deliveries" and address["type"] == "Identity"
    assert [f["key"] for f in address["private_fields"]] == ["phone", "address1", "city", "postal_code"]


async def test_locked_vault_refuses_and_asks_to_unlock(settings, vault):
    add_address(vault)
    vault.lock()
    transport = FakeTransport()
    service = make_service(settings, vault, transport)

    async def flow():
        return service.list_secrets(), await service.request_secret("x", "delivery")

    a, b = await with_service(service, flow)
    assert a["locked"] and b["locked"]
    # Push may be off, so the agent is told to post the link rather than that the user knows.
    assert service.url("") in b["message"] and "notified" not in b["message"]
    # One unlock notice, not one per call, opening the vault.
    assert transport.taken == [
        {
            "title": "Locked",
            "body": "An agent wants to use your vault. Unlock it to continue.",
            "url": "/vault/",
            "tag": "vault-locked",
        }
    ]


async def test_approval_flow_shares_only_ticked_fields_once(settings, vault, caplog):
    caplog.set_level(logging.DEBUG)
    card = add_card(vault)
    transport = FakeTransport()
    service = make_service(settings, vault, transport)

    async def flow():
        # no fields: all private ones
        sub = await service.request_secret(card, "Pay for the train", **AS_TEXT)
        assert sub["status"] == "pending" and sub["approve_url"] == f"{ORIGIN}/vault/r/{sub['id']}"
        assert sub["approve_url"] in sub["message"] and "notified" not in sub["message"]
        req = service.request(sub["id"])
        assert req.fields == ("number", "exp_month", "exp_year", "code", "notes")
        assert req.details == {"Cardholder name": "Alfred Test", "Brand": "Visa"}
        assert req.reason == AS_TEXT["reason"]
        assert (await service.get_result(sub["id"]))["status"] == "pending"
        service.decide(sub["id"], True, ["number", "code"], EMAIL)
        return await service.get_result(sub["id"]), await service.get_result(sub["id"])

    first, second = await with_service(service, flow)
    assert first["status"] == "done" and first["values"] == {"number": CARD, "code": "123"}
    assert first["withheld"] == ["Expiration month", "Expiration year", "Notes"]
    assert "values" not in second
    sent = transport.sent()
    assert "Visa" in sent and CARD not in sent and "4242" not in sent
    rid = first["id"]
    # The notice opens the request's own page.
    assert transport.taken == [
        {
            "title": "Approve sharing",
            "body": "Visa: Number, Expiration month, Expiration year, Security code, Notes",
            "url": f"/vault/r/{rid}",
            "tag": f"vault-request-{rid}",
        }
    ]
    assert CARD not in caplog.text and SECRET not in caplog.text
    shared = next(e for e in vault.audit_log() if e.action == "shared on approval")
    assert shared.detail.endswith(f"Reason to read them: {AS_TEXT['reason']}")


async def test_a_pending_answer_tells_the_agent_to_keep_waiting(settings, vault):
    # Nothing wakes an agent whose turn ended with nothing running: the user's
    # approval lands, and the agent never collects it.
    service = make_service(settings, vault, FakeTransport())

    async def flow():
        sub = await service.request_secret(add_card(vault), "Pay for the train")
        return sub, await service.get_result(sub["id"])

    sub, still = await with_service(service, flow)
    command = f"python3 /root/.letta/skills/using-vault-secrets/vault-wait {sub['id']}"
    for answer in (sub, still):
        message = answer["message"]
        # The command to run, ready to copy, in a field and in the message.
        assert answer["wait_command"] == command and command in message
        assert "add the ids of your other pending requests to it" in message
        assert "Run only one, with every pending request's id" in message
        assert "Don't start it for each request" in message
        # An agent that asked again later started no wait; one stopped its wait to end its turn.
        assert "even if this is the only request, or one you make again later" in message
        assert "Don't stop it: its notification starts your next turn" in message
        # Small models sent the link as a text-only response, which ended the turn before the wait
        # started: three short steps come first, the tool call first, then the reasons.
        assert "a response with no tool call ends your turn" in message.lower()
        assert "in the same response as your next tool call" in message
        assert f"1. Call Bash with run_in_background: true and the command {command} (add" in message
        assert f"{answer['approve_url']} 3. End your turn and leave the command running." in message
        # The command is the first field to act on.
        assert list(answer)[:4] == ["id", "status", "wait_command", "approve_url"]
        # The fallback without a shell.
        assert f"get_result with this id and wait_seconds {MAX_WAIT_SECONDS}" in message
        assert "until" in message and "end your turn" in message
    # The link and why the user needs it from the agent: agents that went on
    # working after a request never showed it to the user.
    assert sub["message"].startswith("Waiting for the user's approval. Next, in this order: 1. Call Bash")
    assert f"2. In the same response, or after it, give the user this link: {sub['approve_url']}" in sub["message"]
    assert still["message"].startswith("Still waiting for the user's approval. Next, in this order: 1. Call Bash")
    assert "2. If you haven't given the user this link yet, do it in the same response" in still["message"]


async def test_no_wait_command_once_answered(settings, vault, clock):
    card = add_card(vault)
    service = make_service(settings, vault)

    async def flow():
        done = await service.request_secret(card, "Pay", ["number"])
        denied = await service.request_secret(card, "Pay", ["number"])
        expired = await service.request_secret(card, "Pay", ["number"])
        service.decide(done["id"], True, ["number"], EMAIL)
        service.decide(denied["id"], False, [], EMAIL)
        clock.t += REQUEST_TTL_SECONDS + 1
        return [await service.get_result(r["id"]) for r in (done, denied, expired)] + [await service.get_result("nope")]

    answers = await with_service(service, flow)
    assert [a["status"] for a in answers] == ["done", "denied", "expired", "unknown"]
    assert not any("wait_command" in a for a in answers)


async def test_get_result_can_report_without_collecting(settings, vault, caplog):
    """vault-wait peeks while other requests still wait, so no handle's few
    minutes start before the agent can use it."""
    caplog.set_level(logging.DEBUG)
    card = add_card(vault)
    service = make_service(settings, vault)

    async def flow():
        sub = await service.request_secret(card, "Pay for the train", ["number"])
        pending = await service.get_result(sub["id"], collect=False)
        service.decide(sub["id"], True, ["number"], EMAIL)
        peeks = [await service.get_result(sub["id"], collect=False) for _ in range(2)]
        handles_before = dict(service._handles)
        return sub, pending, peeks, handles_before, await service.get_result(sub["id"])

    sub, pending, peeks, handles_before, collected = await with_service(service, flow)
    assert pending["status"] == "pending" and pending["wait_command"].endswith(sub["id"])
    for peek in peeks:
        assert peek == {"id": sub["id"], "status": "done"}
    assert handles_before == {}  # nothing issued while peeking
    assert collected["status"] == "done" and collected["handle"] and CARD not in json.dumps(collected)
    assert CARD not in json.dumps(peeks) and CARD not in caplog.text


async def test_public_fields_are_not_requested(settings, vault):
    card = add_card(vault)
    service = make_service(settings, vault)
    res = await with_service(service, lambda: service.request_secret(card, "x", ["brand", "number"]))
    assert res["status"] == "refused" and "already in list_secrets" in res["error"]


async def test_deny_and_expiry(settings, vault, clock):
    secret = add_address(vault)
    service = make_service(settings, vault)

    async def flow():
        a = await service.request_secret(secret, "x")
        service.decide(a["id"], False, [], EMAIL)
        b = await service.request_secret(secret, "y")
        clock.t += REQUEST_TTL_SECONDS + 1
        with pytest.raises(VaultError):
            service.decide(b["id"], True, ["city"], EMAIL)
        return await service.get_result(a["id"]), await service.get_result(b["id"])

    a, b = await with_service(service, flow)
    assert a["status"] == "denied" and b["status"] == "expired"


async def test_cannot_approve_twice_or_add_fields(settings, vault):
    card = add_card(vault)
    service = make_service(settings, vault)

    async def flow():
        sub = await service.request_secret(card, "x", ["number"])
        with pytest.raises(VaultError):
            service.decide(sub["id"], True, ["notes"], EMAIL)  # not requested: nothing left to share
        service.decide(sub["id"], True, ["number", "notes"], EMAIL)
        with pytest.raises(VaultError):
            service.decide(sub["id"], True, ["number"], EMAIL)
        return await service.get_result(sub["id"])

    assert (await with_service(service, flow))["placeholders"] == {"{{VAULT_NUMBER}}": "Number"}


async def test_shared_values_come_with_the_rules_for_using_them(settings, vault):
    # Asked to "check" an address, an agent pasted it back into the chat. The
    # rules arrive with the values, so they are in front of the agent when it
    # uses them, whether the user approved or the secret is shared without asking.
    auto = add_address(vault, share_mode="auto")
    card = add_card(vault)
    service = make_service(settings, vault)

    async def flow():
        direct = await service.request_secret(auto, "Check my delivery address", ["address1"], **AS_TEXT)
        sub = await service.request_secret(card, "Pay for the train", ["number"], **AS_TEXT)
        service.decide(sub["id"], True, ["number"], EMAIL)
        return direct, await service.get_result(sub["id"])

    direct, approved = await with_service(service, flow)
    for res, purpose, value in ((direct, "Check my delivery address", STREET), (approved, "Pay for the train", CARD)):
        rules = res["rules"]
        assert purpose in rules and value not in rules
        assert "never repeat" in rules.lower() and "your reply" in rules
        assert "lookup" in rules and "service" in rules
        assert "say what you checked" in rules


async def test_address_fields_shared_without_asking(settings, vault):
    secret = add_address(vault, share_mode="auto")
    transport = FakeTransport()
    service = make_service(settings, vault, transport)
    listed = service.list_secrets()["secrets"][0]["private_fields"]
    assert {f["key"]: f["needs_approval"] for f in listed} == {
        "phone": True,
        "address1": False,
        "city": False,
        "postal_code": False,
    }
    fields = ["address1", "city"]
    res = await with_service(service, lambda: service.request_secret(secret, "delivery form", fields, **AS_TEXT))
    assert res["status"] == "done" and res["secret"] == "Home address"
    assert res["values"] == {"address1": STREET, "city": "Lisboa"}
    assert vault.audit_log()[0].action == "shared without asking"
    assert STREET not in transport.sent() and "Lisboa" not in transport.sent()
    # Told after the fact, with a link to the history.
    assert transport.taken == [
        {
            "title": "Shared with an agent",
            "body": "Home address: Address 1, City / Town",
            "url": "/vault/audit",
            "tag": f"vault-shared-{secret}",
        }
    ]


async def test_a_field_that_always_asks_sends_the_whole_request_for_approval(settings, vault):
    secret = add_address(vault, share_mode="auto")
    service = make_service(settings, vault)

    async def flow():
        mixed = await service.request_secret(secret, "delivery form", ["city", "phone"])
        alone = await service.request_secret(secret, "delivery form", ["phone"])
        return mixed, alone

    mixed, alone = await with_service(service, flow)
    assert mixed["status"] == alone["status"] == "pending"
    assert PHONE not in json.dumps([mixed, alone])


async def test_placeholders_are_the_default_and_text_needs_a_reason(settings, vault):
    card = add_card(vault)
    service = make_service(settings, vault)

    async def flow():
        default = await service.request_secret(card, "Pay for the train", ["number"])
        no_reason = await service.request_secret(card, "Pay for the train", ["number"], delivery="text")
        blank = await service.request_secret(card, "Pay", ["number"], delivery="text", reason="  ")
        too_long = await service.request_secret(card, "Pay", ["number"], delivery="text", reason="x" * 501)
        return default, no_reason, blank, too_long

    default, *refused = await with_service(service, flow)
    assert service.request(default["id"]).delivery == "placeholders"
    for res in refused:
        assert res["status"] == "refused" and "placeholders" in res["error"] and "reason" in res["error"]
        assert "AI provider" in res["error"]


@pytest.mark.parametrize(
    "args,error",
    [
        (("nope", "x"), "no secret"),
        (("SECRET", "x", ["iban"]), "private fields"),
        (("SECRET", ""), "say what"),
        (("SECRET", "x" * 600), "say what"),
    ],
)
async def test_bad_requests_refused(settings, vault, args, error):
    secret = add_address(vault)
    service = make_service(settings, vault)
    args = tuple(secret if a == "SECRET" else a for a in args)
    res = await with_service(service, lambda: service.request_secret(*args))
    assert res["status"] == "refused" and error in res["error"]


async def test_pending_cap(settings, vault):
    secret = add_address(vault)
    service = make_service(settings, vault)

    async def flow():
        for _ in range(MAX_PENDING):
            assert (await service.request_secret(secret, "x"))["status"] == "pending"
        return await service.request_secret(secret, "x")

    assert (await with_service(service, flow))["status"] == "refused"


async def test_long_poll_returns_on_decision(settings, vault):
    secret = add_address(vault)
    service = make_service(settings, vault)

    async def flow():
        sub = await service.request_secret(secret, "x")

        async def answer():
            await anyio.sleep(0.2)
            service.decide(sub["id"], True, ["city"], EMAIL)

        async with anyio.create_task_group() as tg:
            tg.start_soon(answer)
            with anyio.fail_after(5):
                return await service.get_result(sub["id"], wait_seconds=10)

    assert (await with_service(service, flow))["status"] == "done"


async def test_deleted_secret_cannot_be_shared(settings, vault):
    secret = add_address(vault)
    service = make_service(settings, vault)

    async def flow():
        sub = await service.request_secret(secret, "x")
        vault.delete_secret(secret)
        with pytest.raises(VaultError):
            service.decide(sub["id"], True, ["city"], EMAIL)

    await with_service(service, flow)


async def test_restart_forgets_requests(settings, vault, vault_path, clock):
    from lollo_vault.vault import Vault

    from .conftest import FAST_KDF

    secret = add_address(vault)
    service = make_service(settings, vault)
    sub = await with_service(service, lambda: service.request_secret(secret, "x"))
    fresh = Vault(vault_path, clock=clock, kdf=FAST_KDF)
    fresh.unlock(PASSPHRASE)
    assert (await make_service(settings, fresh).get_result(sub["id"]))["status"] == "unknown"


# ── placeholders: a one-time handle instead of the values ────────────────────

ADDRESS_FIELDS = ["address1", "city", "postal_code"]


async def test_placeholders_return_a_handle_never_values(settings, vault, caplog):
    caplog.set_level(logging.DEBUG)
    card = add_card(vault)
    service = make_service(settings, vault)

    async def flow():
        sub = await service.request_secret(card, "Pay for the train", ["number", "notes"])
        assert service.request(sub["id"]).delivery == "placeholders"
        service.decide(sub["id"], True, ["number"], EMAIL)
        return await service.get_result(sub["id"]), await service.get_result(sub["id"])

    first, second = await with_service(service, flow)
    assert first["status"] == "done" and first["secret"] == "Visa" and "values" not in first
    assert first["placeholders"] == {"{{VAULT_NUMBER}}": "Number"} and first["withheld"] == ["Notes"]
    assert first["expires_in"] == HANDLE_TTL_SECONDS
    assert first["handle"] in first["run"] and "vault-run" in first["run"] and "$VAULT_NUMBER" in first["run"]
    assert first["handle"] in first["fill"] and "vault-fill <template> <output>" in first["fill"]
    assert "never open the filled file" in first["message"].lower()
    # The MCP-arguments recipe, and that a failed command still uses the handle up.
    message = first["message"]
    assert "vault-fill" in message and "--args-file -" in message and "never $VAULT_" in message
    assert f"{first['handle']} -- bash -c 'set -o pipefail; " in message  # the pipe inside vault-run
    assert "even if its command fails" in message
    assert CARD not in json.dumps(first) and SECRET not in json.dumps(first)
    assert "handle" not in second and "values" not in second

    redeemed = service.redeem([first["handle"]])
    assert redeemed == (200, {"secrets": ["Visa"], "env": {"VAULT_NUMBER": CARD}})
    assert service.redeem([first["handle"]])[0] == 410  # single use: "already used"
    assert any(e.action == "given to a command" for e in vault.audit_log())
    assert CARD not in caplog.text and first["handle"] not in caplog.text


async def test_handle_expires(settings, vault, clock):
    secret = add_address(vault, share_mode="auto")
    service = make_service(settings, vault)
    res = await with_service(service, lambda: service.request_secret(secret, "delivery form", ADDRESS_FIELDS))
    clock.t += HANDLE_TTL_SECONDS + 1
    assert service.redeem([res["handle"]])[0] == 404


async def test_placeholders_without_asking_return_a_handle_at_once(settings, vault):
    secret = add_address(vault, share_mode="auto")
    service = make_service(settings, vault)
    res = await with_service(service, lambda: service.request_secret(secret, "delivery form", ADDRESS_FIELDS))
    assert res["status"] == "done"
    assert res["placeholders"] == {
        "{{VAULT_ADDRESS1}}": "Address 1",
        "{{VAULT_CITY}}": "City / Town",
        "{{VAULT_POSTAL_CODE}}": "Zip / Postal code",
    }
    assert STREET not in json.dumps(res)
    env = {"VAULT_ADDRESS1": STREET, "VAULT_CITY": "Lisboa", "VAULT_POSTAL_CODE": "1000-001"}
    assert service.redeem([res["handle"]]) == (200, {"secrets": ["Home address"], "env": env})


async def test_an_alias_prefixes_the_names(settings, vault):
    secret = add_address(vault, share_mode="auto")
    service = make_service(settings, vault)
    res = await with_service(service, lambda: service.request_secret(secret, "letter", ["city"], alias="home"))
    assert res["placeholders"] == {"{{VAULT_HOME_CITY}}": "City / Town"}
    assert service.redeem([res["handle"]])[1]["env"] == {"VAULT_HOME_CITY": "Lisboa"}


@pytest.mark.parametrize("bad", ["1home", "home-address", "a" * 21, "my home"])
async def test_bad_alias_refused(settings, vault, bad):
    secret = add_address(vault, share_mode="auto")
    service = make_service(settings, vault)
    res = await with_service(service, lambda: service.request_secret(secret, "x", ["city"], alias=bad))
    assert res["status"] == "refused" and "alias" in res["error"]


@pytest.mark.parametrize("bad", ["", "env", "file", None, 1])
async def test_unknown_delivery_refused(settings, vault, bad):
    secret = add_address(vault)
    service = make_service(settings, vault)
    res = await with_service(service, lambda: service.request_secret(secret, "x", delivery=bad))
    assert res["status"] == "refused" and "delivery" in res["error"]


@pytest.mark.parametrize(
    "bad,status",
    [(["nope"], 404), ("nope", 400), ([], 400), (None, 400), ([42], 400), (["a", "a"], 400), (["h"] * 11, 400)],
)
async def test_redeem_unknown_or_malformed_handles(settings, vault, bad, status):
    assert make_service(settings, vault).redeem(bad)[0] == status


async def test_redeem_is_all_or_nothing(settings, vault):
    """A refused redeem uses up no handle, so the user's approvals are not wasted."""
    secret = add_address(vault, share_mode="auto")
    service = make_service(settings, vault)

    async def flow():
        plain = (await service.request_secret(secret, "letter", ["city"]))["handle"]
        same = (await service.request_secret(secret, "letter", ["city"]))["handle"]
        home = (await service.request_secret(secret, "letter", ["city"], alias="home"))["handle"]
        return plain, same, home

    plain, same, home = await with_service(service, flow)
    assert service.redeem([plain, "stale"])[0] == 404
    clash = service.redeem([plain, same])
    assert clash[0] == 409 and "VAULT_CITY" in clash[1]["error"] and "alias" in clash[1]["error"]
    taken = service.redeem([home], ["VAULT_HOME_CITY"])
    assert taken[0] == 409 and "already set" in taken[1]["error"] and "Lisboa" not in json.dumps(taken)
    assert not any(e.action == "given to a command" for e in vault.audit_log())
    status, body = service.redeem([plain, home], ["VAULT_OTHER"])
    assert status == 200 and body["env"] == {"VAULT_CITY": "Lisboa", "VAULT_HOME_CITY": "Lisboa"}
    assert body["secrets"] == ["Home address", "Home address"]
    assert [e.action for e in vault.audit_log()].count("given to a command") == 2
    assert service.redeem([same])[0] == 200


async def test_redeem_is_audited_with_the_purpose(settings, vault):
    secret = add_address(vault, share_mode="auto")
    service = make_service(settings, vault)
    res = await with_service(service, lambda: service.request_secret(secret, "delivery form", ["city"]))
    service.redeem([res["handle"]])
    entry = next(e for e in vault.audit_log() if e.action == "given to a command")
    assert entry.detail == "Home address: City / Town. Purpose: delivery form"


async def test_a_spent_handle_says_it_was_used(settings, vault, clock, caplog):
    """A command that fails after vault-run took the values still used the handle
    up: the agent is told so, not that it expired."""
    caplog.set_level(logging.DEBUG)
    secret = add_address(vault, share_mode="auto")
    service = make_service(settings, vault)
    res = await with_service(service, lambda: service.request_secret(secret, "letter", ["address1"]))
    handle = res["handle"]
    assert service.redeem([handle])[0] == 200
    status, body = service.redeem([handle])
    assert status == 410 and "already used" in body["error"] and "even if its command failed" in body["error"]
    assert "others" not in body["error"]
    # The record holds the id and why, never the values.
    assert STREET not in repr(service._spent) and STREET not in caplog.text
    clock.t += HANDLE_TTL_SECONDS + 1
    status, body = service.redeem([handle])
    assert status == 404 and "unknown or expired" in body["error"] and "already used" in body["error"]
    assert service._spent == {}


async def test_a_made_up_or_expired_handle_is_unknown(settings, vault, clock):
    secret = add_address(vault, share_mode="auto")
    service = make_service(settings, vault)
    res = await with_service(service, lambda: service.request_secret(secret, "letter", ["city"]))
    status, body = service.redeem(["made-up"])
    assert status == 404 and "unknown or expired" in body["error"]
    clock.t += HANDLE_TTL_SECONDS + 1
    assert service.redeem([res["handle"]])[0] == 404 and service._spent == {}


async def test_a_spent_handle_among_others_uses_up_none(settings, vault):
    secret = add_address(vault, share_mode="auto")
    service = make_service(settings, vault)

    async def flow():
        spent = (await service.request_secret(secret, "letter", ["city"], alias="home"))["handle"]
        fresh = (await service.request_secret(secret, "letter", ["city"], alias="work"))["handle"]
        return spent, fresh

    spent, fresh = await with_service(service, flow)
    assert service.redeem([spent])[0] == 200
    status, body = service.redeem([spent, fresh])
    assert status == 410 and "already used" in body["error"] and "others are still valid" in body["error"]
    assert service.redeem([fresh])[0] == 200
    # Both refused: neither is said to be valid.
    status, body = service.redeem([spent, fresh])
    assert status == 410 and "1 more of these handles" in body["error"] and "still valid" not in body["error"]


async def test_lock_forgets_handles_and_uncollected_values(settings, vault):
    auto = add_address(vault, share_mode="auto")
    card = add_card(vault)
    service = make_service(settings, vault)

    async def flow():
        handle = (await service.request_secret(auto, "delivery form", ["city"]))["handle"]
        sub = await service.request_secret(card, "Pay for the train", ["number"], **AS_TEXT)
        service.decide(sub["id"], True, ["number"], EMAIL)
        vault.lock()
        locked = service.redeem([handle]), await service.get_result(sub["id"])
        vault.unlock(PASSPHRASE)
        return locked, service.redeem([handle]), await service.get_result(sub["id"])

    (redeemed, result), after_unlock, result_after_unlock = await with_service(service, flow)
    for status, body in (redeemed, after_unlock):
        assert status == 410 and "locked" in body["error"] and "expired" not in body["error"]
    for res in (result, result_after_unlock):
        assert res["status"] == "expired" and "locked" in res["note"] and "values" not in res
    assert CARD not in json.dumps([result, result_after_unlock])


async def test_unused_handles_are_capped(settings, vault):
    secret = add_address(vault, share_mode="auto")
    service = make_service(settings, vault)

    async def flow():
        for _ in range(MAX_HANDLES):
            assert (await service.request_secret(secret, "x", ["city"]))["status"] == "done"
        refused = await service.request_secret(secret, "x", ["city"])
        text = await service.request_secret(secret, "x", ["city"], **AS_TEXT)  # text delivery is not capped
        return refused, text

    refused, text = await with_service(service, flow)
    assert refused["status"] == "refused" and "handles" in refused["error"]
    assert text["status"] == "done"


def taken(transport: FakeTransport, key: str = "title") -> Counter[str]:
    """What the notifications service took; each notice is sent from its own task."""
    return Counter(p[key] for p in transport.taken)


def audit_actions(vault) -> list[tuple[str, str]]:
    # Actor and action are plaintext, so this reads them while locked or erased.
    return [(r["actor"], r["action"]) for r in vault._q("SELECT actor, action FROM audit ORDER BY rowid")]


async def settle(service) -> None:
    """Lets the overdue erase's notice loop run until the service takes it."""
    for _ in range(10_000):
        if not service._erase_held:
            return
        await anyio.sleep(0)
    raise AssertionError("the overdue notice is still waiting")


async def test_scheduled_erase_is_announced_and_runs_when_due(settings, vault, clock):
    add_card(vault)
    vault.lock()
    transport = FakeTransport()
    service = make_service(settings, vault, transport)

    async def flow():
        at = await service.schedule_erase(EMAIL)
        assert await service.schedule_erase(EMAIL) == at  # already scheduled: no second notice
        assert service.erase_if_due() is False
        scheduled = audit_actions(vault)
        clock.t = at
        assert service.erase_if_due() is True
        return scheduled

    actions = await with_service(service, flow)
    assert actions[-1] == (EMAIL, "scheduled an erase")
    # The vault hands each notice over once; the service tells every device.
    assert taken(transport) == {"Erase scheduled": 1, "Erased": 1}
    assert {p["url"] for p in transport.taken} == {"/vault/"}
    assert audit_actions(vault) == [(EMAIL, "erased the vault (scheduled 24 hours earlier)")]
    assert not vault.is_setup()
    for needle in (CARD, SECRET, "Visa"):
        assert needle not in transport.sent()


async def test_an_erase_is_scheduled_only_once_its_notice_is_taken(settings, vault):
    vault.lock()
    transport = FakeTransport(up=False)  # lollo-notifications is not running
    service = make_service(settings, vault, transport)
    before = audit_actions(vault)

    assert await with_service(service, lambda: service.schedule_erase(EMAIL)) is None
    assert len(transport.tried) == 1 and transport.taken == []
    assert vault.pending_erase() is None and service.pending_erase() is None
    assert audit_actions(vault) == before  # no schedule recorded

    # The service is back: acceptance is enough, whether or not a device is enrolled.
    transport.up = True
    at = await with_service(service, lambda: service.schedule_erase(EMAIL))
    assert at is not None and vault.pending_erase() == (at, EMAIL)
    assert audit_actions(vault)[-1] == (EMAIL, "scheduled an erase")
    assert taken(transport, "tag") == {"vault-erase-scheduled": 1}


async def test_an_erase_whose_notice_is_not_taken_in_time_is_not_scheduled(settings, vault, monkeypatch):
    vault.lock()
    monkeypatch.setattr(notify, "ACCEPT_TIMEOUT", 0.05)

    async def hangs(url, body, headers, timeout):
        await anyio.sleep(3600)

    service = Service(vault, Notifier("vault", NOTIFY_TOKEN, transport=hangs), ORIGIN)
    assert await with_service(service, lambda: service.schedule_erase(EMAIL)) is None
    assert vault.pending_erase() is None


async def test_an_erase_is_refused_before_any_notice_when_it_cannot_be_scheduled(settings, vault):
    transport = FakeTransport()
    service = make_service(settings, vault, transport)  # the vault is unlocked
    with pytest.raises(VaultError, match="unlocked"):
        await service.schedule_erase(EMAIL)
    assert transport.tried == []


async def test_an_erase_unlocked_while_its_notice_waits_is_not_scheduled(settings, vault):
    vault.lock()

    def unlock_meanwhile() -> bool:
        # Someone unlocks while the "scheduled" notice is on its way; unlocking
        # does not wait for the erase request.
        if not vault.is_unlocked():
            assert vault.unlock(PASSPHRASE) is False  # nothing stored yet to cancel
        return True

    transport = FakeTransport(up=unlock_meanwhile)
    service = make_service(settings, vault, transport)
    before = audit_actions(vault)

    async def flow():
        # The person gets the error they get today for an unlocked vault.
        with pytest.raises(VaultError, match="unlocked"):
            await service.schedule_erase(EMAIL)

    await with_service(service, flow)
    assert vault.pending_erase() is None and vault.is_unlocked()
    assert audit_actions(vault) == before  # no schedule recorded
    # Devices told of the erase hear that it will not happen.
    assert taken(transport, "tag") == {"vault-erase-scheduled": 1, "vault-erase-cancelled": 1}
    cancelled = next(p for p in transport.taken if p["tag"] == "vault-erase-cancelled")
    assert cancelled["title"] == "Erase cancelled"
    assert cancelled["body"] == "The vault was unlocked before the erase was scheduled. Nothing will be deleted."


async def test_two_erase_requests_at_once_send_one_notice(settings, vault):
    vault.lock()

    class Held(FakeTransport):
        """Holds each notice until `gate` is set, so both requests are in flight."""

        def __init__(self) -> None:
            super().__init__()
            self.gate = anyio.Event()

        async def __call__(self, url, body, headers, timeout):
            await self.gate.wait()
            return await super().__call__(url, body, headers, timeout)

    transport = Held()
    service = make_service(settings, vault, transport)
    answers: list[int | None] = []

    async def ask() -> None:
        answers.append(await service.schedule_erase(EMAIL))

    async def flow():
        async with anyio.create_task_group() as tg:
            tg.start_soon(ask)
            tg.start_soon(ask)
            for _ in range(20):
                await anyio.sleep(0)
            transport.gate.set()

    await with_service(service, flow)
    at = vault.pending_erase()[0]
    assert answers == [at, at]
    assert len(transport.tried) == 1 and taken(transport, "tag") == {"vault-erase-scheduled": 1}
    assert [a for _, a in audit_actions(vault)].count("scheduled an erase") == 1


async def test_cancelled_erase_is_announced(settings, vault):
    vault.lock()
    transport = FakeTransport()
    service = make_service(settings, vault, transport)

    async def flow():
        await service.schedule_erase(EMAIL)
        assert service.cancel_erase(EMAIL) is True
        assert service.cancel_erase(EMAIL) is False  # nothing left to cancel: no notice
        await service.schedule_erase(EMAIL)
        assert vault.unlock(PASSPHRASE) is True
        service.erase_cancelled(EMAIL, by_unlock=True)

    await with_service(service, flow)
    assert taken(transport) == {"Erase scheduled": 2, "Erase cancelled": 2}
    cancelled = sorted(b for b in taken(transport, "body") if "erase" in b and "Nothing was deleted" in b)
    assert len(cancelled) == 2 and "unlocked the vault" in cancelled[1] and "unlocked" not in cancelled[0]
    assert [a for _, a in audit_actions(vault)][-4:] == [
        "scheduled an erase",
        "cancelled the scheduled erase",
        "scheduled an erase",
        "cancelled the scheduled erase by unlocking",
    ]


async def test_each_erase_notice_has_its_own_tag(settings, vault, clock):
    # One tag would let a later notice silently replace one still on screen.
    vault.lock()
    transport = FakeTransport()
    service = make_service(settings, vault, transport)

    async def flow():
        await service.schedule_erase(EMAIL)
        service.cancel_erase(EMAIL)
        clock.t = await service.schedule_erase(EMAIL)
        service.erase_if_due()

    await with_service(service, flow)
    assert taken(transport, "tag") == {"vault-erase-scheduled": 2, "vault-erase-cancelled": 1, "vault-erase-done": 1}


async def test_a_failed_erase_is_logged_and_retried(settings, vault, clock, monkeypatch, caplog):
    vault.lock()
    transport = FakeTransport()
    service = make_service(settings, vault, transport)

    def broken():
        raise sqlite3.OperationalError("database or disk is full")

    async def flow():
        clock.t = await service.schedule_erase(EMAIL)
        monkeypatch.setattr(vault, "reset", broken)
        assert service.erase_if_due() is False  # housekeeping goes on
        monkeypatch.undo()
        return service.erase_if_due()

    assert await with_service(service, flow) is True
    assert "erase failed" in caplog.text and "OperationalError" in caplog.text
    assert taken(transport) == {"Erase scheduled": 1, "Erased": 1}


def overdue(vault, vault_path, clock) -> tuple[Vault, int]:
    """A vault restarted four hours after its erase came due."""
    vault.lock()
    at, _ = vault.schedule_erase(EMAIL)
    clock.t = at + 4 * 3600
    return Vault(vault_path, clock=clock, kdf=FAST_KDF), int(clock.t)


async def test_an_erase_due_during_downtime_waits_an_hour_and_says_so(settings, vault, vault_path, clock):
    restarted_vault, restarted = overdue(vault, vault_path, clock)
    transport = FakeTransport()
    service = make_service(settings, restarted_vault, transport, Sleeper(clock))

    async def flow():
        service.announce_overdue_erase()
        await settle(service)
        assert service.pending_erase() == (restarted + ERASE_GRACE_SECONDS, EMAIL)
        assert service.erase_if_due() is False
        clock.t = restarted + ERASE_GRACE_SECONDS - 1
        assert service.erase_if_due() is False
        clock.t += 1
        return service.erase_if_due()

    assert await with_service(service, flow) is True
    assert taken(transport) == {"Erase in 1 hour": 1, "Erased": 1}
    assert taken(transport, "tag") == {"vault-erase-restart": 1, "vault-erase-done": 1}


async def test_the_grace_after_a_restart_counts_from_its_notice(settings, vault, vault_path, clock):
    # The vault restarts past the erase's time; lollo-notifications comes up 20 minutes later.
    restarted_vault, restarted = overdue(vault, vault_path, clock)
    transport = FakeTransport(up=lambda: clock.t >= restarted + 20 * 60)
    sleeper = Sleeper(clock)
    service = make_service(settings, restarted_vault, transport, sleeper)

    async def flow():
        service.announce_overdue_erase()
        # Until the notice is taken, the erase is always at least the grace away.
        assert service.pending_erase() == (restarted + ERASE_GRACE_SECONDS, EMAIL)
        await settle(service)
        accepted = int(clock.t)
        assert accepted >= restarted + 20 * 60
        assert service.pending_erase() == (accepted + ERASE_GRACE_SECONDS, EMAIL)
        clock.t = restarted + ERASE_GRACE_SECONDS  # the old rule's time: too soon now
        assert service.erase_if_due() is False
        clock.t = accepted + ERASE_GRACE_SECONDS - 1
        assert service.erase_if_due() is False
        clock.t += 1
        return service.erase_if_due()

    assert await with_service(service, flow) is True
    assert len(transport.tried) > 2 and taken(transport, "tag")["vault-erase-restart"] == 1
    # Tries 5 s apart at first, then at most a minute.
    assert sleeper.waits[:4] == [5, 10, 20, 40] and max(sleeper.waits) == 60


async def test_an_overdue_erase_cannot_run_while_its_notice_waits(settings, vault, vault_path, clock):
    restarted_vault, restarted = overdue(vault, vault_path, clock)
    tries: list[bool] = []

    def up() -> bool:
        tries.append(service.erase_if_due())  # what housekeeping would do meanwhile
        return clock.t >= restarted + 3 * 3600  # down for three hours, past the old grace

    transport = FakeTransport(up=up)
    service = make_service(settings, restarted_vault, transport, Sleeper(clock))

    async def flow():
        service.announce_overdue_erase()
        await settle(service)

    await with_service(service, flow)
    assert len(tries) > 100 and not any(tries)
    assert restarted_vault.is_setup()
    assert service.pending_erase() == (int(clock.t) + ERASE_GRACE_SECONDS, EMAIL)


async def test_an_overdue_notice_stops_once_the_erase_is_cancelled(settings, vault, vault_path, clock):
    restarted_vault, restarted = overdue(vault, vault_path, clock)
    transport = FakeTransport(up=lambda: clock.t >= restarted + 600)
    service = make_service(settings, restarted_vault, transport, Sleeper(clock))

    async def flow():
        service.announce_overdue_erase()
        await anyio.sleep(0)
        assert service.cancel_erase(EMAIL) is True  # at once, whatever the service
        assert service.pending_erase() is None
        await settle(service)

    await with_service(service, flow)
    assert "vault-erase-restart" not in taken(transport, "tag")
    assert taken(transport, "tag") == {"vault-erase-cancelled": 1}


async def test_cancel_while_the_service_is_down(settings, vault, clock):
    vault.lock()
    transport = FakeTransport()
    service = make_service(settings, vault, transport, Sleeper(clock))

    async def flow():
        await service.schedule_erase(EMAIL)
        back = clock.t + 10 * 60
        transport.up = lambda: clock.t >= back
        assert service.cancel_erase(EMAIL) is True  # at once
        assert vault.pending_erase() is None
        return back

    back = await with_service(service, flow)
    # The notice went out once the service took it.
    assert clock.t >= back
    assert taken(transport, "tag") == {"vault-erase-scheduled": 1, "vault-erase-cancelled": 1}


async def test_a_due_erase_runs_while_the_service_is_down(settings, vault, clock):
    vault.lock()
    transport = FakeTransport()
    service = make_service(settings, vault, transport, Sleeper(clock))

    async def flow():
        clock.t = await service.schedule_erase(EMAIL)
        back = clock.t + 10 * 60
        transport.up = lambda: clock.t >= back
        assert service.erase_if_due() is True and not vault.is_setup()

    await with_service(service, flow)
    assert taken(transport, "tag") == {"vault-erase-scheduled": 1, "vault-erase-done": 1}


async def test_a_later_notice_is_dropped_after_an_hour_of_tries(settings, vault, clock, caplog):
    vault.lock()
    transport = FakeTransport()
    service = make_service(settings, vault, transport, Sleeper(clock))

    async def flow():
        await service.schedule_erase(EMAIL)
        transport.up = False
        start = clock.t
        assert service.cancel_erase(EMAIL) is True
        return start

    start = await with_service(service, flow)
    assert start + NOTICE_RETRY_FOR_SECONDS - NOTICE_RETRY_MAX_SECONDS <= clock.t <= start + NOTICE_RETRY_FOR_SECONDS
    assert "vault-erase-cancelled" not in taken(transport, "tag")
    assert "notification dropped after retries tag=vault-erase-cancelled" in caplog.text


async def test_no_restart_notice_for_an_erase_far_away(settings, vault):
    vault.lock()
    vault.schedule_erase(EMAIL)
    transport = FakeTransport()
    service = make_service(settings, vault, transport)

    async def flow():
        service.announce_overdue_erase()

    await with_service(service, flow)
    assert transport.tried == []


# -- The person's own Google login is never shared with agents ---------------------------

PEOPLE = ("alfred@gmail.com", "hal@example.com")


def login(uris: str = "", username: str = "", notes: str = "", custom=None):
    from lollo_vault.vault import build_fields

    values = {"username": username, "password": SECRET, "uris": uris, "notes": notes}
    return build_fields("login", {k: v for k, v in values.items() if v}, custom)


def own(kind, fields) -> bool:
    from lollo_vault.kinds import normal_users, own_identity_login

    return own_identity_login(kind, fields, normal_users(PEOPLE))


@pytest.mark.parametrize(
    "uris,username",
    [
        ("https://accounts.google.com/", "Alfred@Gmail.com"),  # the person's Gmail login
        ("https://mail.google.com/", "a.l.f.r.e.d+work@googlemail.com"),  # Gmail ignores dots and + suffixes
        ("gmail.com", "alfred@gmail.com"),
        ("https://www.youtube.com/", "alfred@gmail.com"),
        ("https://www.google.co.uk/", "alfred@gmail.com"),
        ("https://google.com.br/", "hal@example.com"),
        ("https://myaccount.google.com/", "hal+google@example.com"),  # a subdomain, a + suffix
        ("https://shop.test/\nhttps://accounts.google.com/", "hal@example.com"),  # any website Google's
        ("https://accounts.google.com/", "alfred"),  # Google reads a bare name as a Gmail address
        ("https://accounts.google.com/", ""),  # a Google login without a username
        ("", "hal@example.com"),  # the person's address with no website
    ],
)
def test_the_persons_own_google_login_is_recognised(uris, username):
    assert own("login", login(uris, username))


@pytest.mark.parametrize(
    "uris,username",
    [
        ("https://shop.test/", "alfred@gmail.com"),  # the person's address on another site
        ("https://notgoogle.com/", "alfred@gmail.com"),  # not Google-family
        ("https://google.example.org/", "alfred@gmail.com"),
        ("https://google.com.evil.test/", "alfred@gmail.com"),
        ("https://accounts.google.com/", "lucius@example.com"),  # another account: warned about, not refused
        ("", "lucius@example.com"),
        ("https://shop.test/", ""),
    ],
)
def test_other_logins_are_not_the_persons_own(uris, username):
    assert not own("login", login(uris, username))


def test_adding_a_website_that_is_not_googles_makes_it_shareable_again():
    assert own("login", login("", "hal@example.com"))
    assert not own("login", login("https://shop.test/", "hal@example.com"))


def test_a_password_only_login_is_not_refused():
    """No website and no username: an API key or a Wi-Fi password, not a sign-in (kept shareable)."""
    assert not own("login", login("", ""))


def test_google_family_hosts():
    from lollo_vault.kinds import google_family

    for host in ("google.com", "accounts.google.com", "google.co.uk", "google.com.br", "mail.google.de"):
        assert google_family(host), host
    for host in ("gmail.com", "googlemail.com", "youtube.com", "m.youtube.com"):
        assert google_family(host), host
    for host in ("notgoogle.com", "google.example.org", "google.evil.io", "example.com", "youtube.com.evil.test"):
        assert not google_family(host), host


def test_notes_and_custom_fields_holding_the_google_password_are_recognised():
    from lollo_vault.vault import build_fields

    note = build_fields("secure_note", {"notes": f"accounts.google.com\nalfred@gmail.com / {SECRET}"})
    assert own("secure_note", note)
    custom = login("https://shop.test/", "x", custom=[("Recovery", "google.com: Hal@Example.com", False)])
    assert own("login", custom)
    split = login("", "", notes="Google: https://myaccount.google.com", custom=[("Who", "alfred@gmail.com", False)])
    assert own("login", split)
    identity = build_fields("identity", {"first_name": "Alfred", "notes": "gmail.com sign-in for A.lfred@gmail.com"})
    assert own("identity", identity)


def test_notes_that_only_mention_an_address_are_not_refused():
    """The person's Gmail address in a shop login's notes is not a Google sign-in."""
    from lollo_vault.vault import build_fields

    assert not own("login", login("https://shop.test/", "x", notes="Account email: alfred@gmail.com"))
    assert not own("login", login("https://shop.test/", "x", notes="alfred@gmail.com, copy to hal2@gmail.com"))
    assert not own("secure_note", build_fields("secure_note", {"notes": "accounts.google.com for lucius@example.com"}))
    # Public fields don't count as notes: an identity's email is its own field.
    assert not own("identity", build_fields("identity", {"email": "alfred@gmail.com", "notes": "google.com"}))


async def test_a_request_for_the_persons_google_login_is_refused_before_asking(settings, vault, caplog):
    caplog.set_level(logging.INFO)
    secret = vault.add_secret("login", "Google", "", login("https://accounts.google.com/", EMAIL), "ask")
    transport = FakeTransport()
    service = make_service(settings, vault, transport)
    res = await with_service(service, lambda: service.request_secret(secret, "sign in to Gmail", ["password"]))
    assert res["status"] == "refused" and "id" not in res
    assert "own Google sign-in" in res["error"] and "hand-off" in res["error"] and "request_handoff" in res["error"]
    assert SECRET not in json.dumps(res) and EMAIL not in res["error"]
    assert service.pending() == [] and transport.tried == []
    [entry] = vault.audit_log()
    assert entry.actor == "agent" and entry.action == "refused: the person's own Google sign-in"
    assert entry.detail == "Google. Purpose: sign in to Gmail"
    assert SECRET not in caplog.text


async def test_without_asking_does_not_share_the_persons_own_google_sign_in(settings, vault):
    from lollo_vault.vault import build_fields

    note = build_fields("secure_note", {"notes": f"accounts.google.com\n{EMAIL}\n{SECRET}"})
    secret = vault.add_secret("secure_note", "Google recovery", "", note, "auto")
    transport = FakeTransport()
    service = make_service(settings, vault, transport)
    res = await with_service(service, lambda: service.request_secret(secret, "read it", ["notes"], **AS_TEXT))
    assert res["status"] == "refused" and "values" not in res and SECRET not in json.dumps(res)
    assert transport.tried == [] and service.pending() == []
    assert [e.action for e in vault.audit_log()] == ["refused: the person's own Google sign-in"]
    # The same note without the Google host is shared without asking, as before.
    other = vault.add_secret("secure_note", "Wi-Fi", "", build_fields("secure_note", {"notes": SECRET}), "auto")
    res = await with_service(service, lambda: service.request_secret(other, "join", ["notes"], **AS_TEXT))
    assert res["status"] == "done"
