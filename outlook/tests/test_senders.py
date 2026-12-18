"""Exchange's sender check and who is trusted (openspec screen-outlook-mail, D5), on
the documented headers of tests/mail.py. Not checked on a real mailbox: task 8.1."""

import pytest

from lollo_outlook.senders import is_own, is_trusted, is_verified

from . import mail
from .mail import COLLEAGUE, ME, STRANGER, headers, message, results

RECEIVED = mail.RECEIVED


def with_result(value: str, *more, sender: str = STRANGER):
    return message(sender, internetMessageHeaders=headers(("Authentication-Results", value), RECEIVED, *more))


PASS = results("pass", "pass", "example.com")[1]


@pytest.mark.parametrize("make", [mail.outside, mail.inside])
def test_a_genuine_sender_is_verified(make):
    assert is_verified(make())


@pytest.mark.parametrize("make", [mail.failed, mail.forged_result, mail.forged_internal, mail.other_tenant])
def test_a_forged_or_unvouched_sender_is_not(make):
    assert not is_verified(make())


@pytest.mark.parametrize(
    "value",
    [
        "",
        "mx.example.com; " + PASS,  # another server's
        PASS.replace("dmarc=pass", "dmarc=bestguesspass"),
        PASS.replace("compauth=pass", "compauth=softpass"),
        PASS.replace("compauth=pass reason=100", ""),
        PASS.replace("header.from=example.com", "header.from=example.org"),
        PASS.replace("header.from=example.com", "header.from=sub.example.com"),
        PASS + " dmarc=pass",  # said twice
        PASS.replace("dmarc=pass", "dmarc=fail") + "; dmarc=pass",
        PASS.replace("(signature was verified)", "(signature"),
        PASS.replace("dmarc=pass action=none", "(dmarc=pass action=none)"),
    ],
)
def test_a_result_that_is_not_a_plain_pass_does_not_count(value):
    assert is_verified(with_result(PASS))
    assert not is_verified(with_result(value))


def test_nested_comments_hide_nothing_and_add_nothing():
    assert is_verified(with_result(PASS.replace("(signature was verified)", "(a (dmarc=fail) b)")))
    assert not is_verified(with_result(PASS.replace("dmarc=pass", "dmarc=fail (a (dmarc=pass) b)")))


def test_inside_mail_whose_check_failed_is_not_verified():
    bad = results("fail", "fail", "gmail.com", "601")
    assert not is_verified(message(COLLEAGUE, internetMessageHeaders=headers(mail.INTERNAL, bad, RECEIVED)))
    assert is_verified(message(COLLEAGUE, internetMessageHeaders=headers(mail.INTERNAL, RECEIVED)))


def test_without_headers_or_a_sender_nothing_is_verified():
    assert not is_verified(message(STRANGER))
    assert not is_verified({**mail.outside(), "from": None, "sender": None})
    assert not is_verified({**mail.outside(), "internetMessageHeaders": [{"name": 1}, "x", None]})
    assert not is_verified({"internetMessageHeaders": "dmarc=pass"})


def test_own_text_is_a_draft_or_a_sent_copy():
    assert is_own(mail.draft(), ME) and is_own(mail.sent(), ME)
    assert not is_own(mail.sent(), "other@example.com") and not is_own(mail.sent(), None)
    # Claims to be the person, but was delivered.
    assert not is_own(mail.failed(ME), ME)
    assert not is_own(mail.outside(), ME)


def test_trusted_is_exact_and_verified():
    for sender, allowed, listed in ((ME, [], []), (STRANGER, [STRANGER.upper()], []), (STRANGER, [], [STRANGER])):
        assert is_trusted(mail.outside(sender), ME, allowed, listed)
        assert not is_trusted(mail.failed(sender), ME, allowed, listed)
        assert not is_trusted(mail.forged_result(sender), ME, allowed, listed)
    assert not is_trusted(mail.outside(), ME, [], [])
    assert not is_trusted(mail.outside(), ME, [], ["al@example.com", "@example.com", "example.com"])
    # A colleague is a stranger until listed.
    assert not is_trusted(mail.inside(), ME, [], [])
    assert is_trusted(mail.inside(), ME, [], [COLLEAGUE])


# ── as v2.0 gives the headers: one raw block (outlook_client.parse_headers) ──


def as_block(msg, fold: bool = False):
    """The message as the client hands it on after reading v2.0's `String 0x007D`."""
    from lollo_outlook.outlook_client import parse_headers

    from .conftest import header_block

    block = header_block(msg["internetMessageHeaders"])
    if fold:  # Exchange folds long lines before a space
        block = block.replace("; ", ";\r\n\t")
    return {**msg, "internetMessageHeaders": parse_headers(block)}


@pytest.mark.parametrize("fold", [False, True])
@pytest.mark.parametrize(
    ("make", "verified"),
    [
        (mail.outside, True),
        (mail.inside, True),
        (mail.failed, False),
        (mail.forged_result, False),
        (mail.forged_internal, False),
        (mail.other_tenant, False),
    ],
)
def test_the_same_verdicts_from_a_raw_header_block(make, verified, fold):
    assert is_verified(as_block(make(), fold)) is verified


def test_a_message_without_the_header_property_is_not_verified():
    from lollo_outlook.outlook_client import _with_headers

    bare = {k: v for k, v in mail.outside().items() if k != "internetMessageHeaders"}
    got = _with_headers({**bare, "singleValueExtendedProperties": []})
    assert got["internetMessageHeaders"] == [] and not is_verified(got)
    assert not is_verified(_with_headers(bare))
