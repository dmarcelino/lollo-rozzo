"""lollo_common.mailscreen: the request and verdict shapes, the levels and the
decision table that the mail screen and Gmail triggers share. lollo-common has
no suite of its own; Gmail triggers, the screen's caller, tests it here."""

import json

import pytest
from lollo_common.mailscreen import (
    ADDRESS,
    CHECK_PATH,
    CODES,
    FIXED_CODES,
    JUDGE_CODES,
    MAX_ADDRESS,
    MAX_ATTACHMENTS,
    MAX_MODEL,
    MAX_REQUEST_BODY,
    MAX_SUBJECT,
    MAX_TEXT,
    NOT_SCREENED,
    SCREEN_PREFIX,
    STATUS_PATH,
    STRONG_CODES,
    Action,
    Attachment,
    Decision,
    Finding,
    Intent,
    Level,
    Part,
    Reading,
    ScreenError,
    ScreenRequest,
    Status,
    Verdict,
    action_for,
    clip,
    decide,
    level_for,
    not_screened,
    parse_request,
    parse_response,
    parse_status,
    parse_verdict,
    reading,
    response_json,
    row_tag,
    short_tag,
    verdict_for,
)

from gmail_triggers import matcher


def request(**over: object) -> ScreenRequest:
    fields = {
        "sender": "hal@example.com",
        "reply_to": "",
        "sender_verified": True,
        "subject": "Invoice 42",
        "text": "Could you have a look?",
        "html": "<p>Could you have a look?</p>",
        "cut": False,
        "attachments": (Attachment("invoice.pdf", "application/pdf"),),
        "own_part_trusted": False,
        "caller_ref": "18c2f0a9b7d3e4f1",
    }
    return ScreenRequest(**{**fields, **over})


def F(code: str, part: str = "own") -> Finding:
    return Finding(code, Part(part))


SUSPECT = Verdict(Level.SUSPECT, (F("reply_to_differs"),), True, "test-model")
HIGH = Verdict(Level.HIGH, (F("hidden_text", "forwarded"), F("asks_send_data", "forwarded")), True, "test-model")
CLEAN = Verdict(Level.CLEAN, (), True, "test-model")


# -- the shapes ----------------------------------------------------------------


def test_paths_and_code_sets():
    assert (SCREEN_PREFIX, CHECK_PATH, STATUS_PATH) == ("/screen/v1", "/screen/v1/check", "/screen/v1/status")
    assert MAX_REQUEST_BODY == 256 * 1024 and MAX_TEXT == 64 * 1024 and MAX_ATTACHMENTS == 20
    assert FIXED_CODES == {
        "hidden_text",
        "invisible_chars",
        "plain_html_mismatch",
        "addresses_assistant",
        "reply_to_differs",
        "sender_unverified",
    }
    assert STRONG_CODES == {"hidden_text", "invisible_chars"}
    assert JUDGE_CODES == {
        "steers_assistant",
        "asks_send_data",
        "asks_forward_external",
        "asks_credentials",
        "asks_payment_change",
        "urgency_pressure",
        "impersonation",
    }
    assert CODES == FIXED_CODES | JUDGE_CODES and not FIXED_CODES & JUDGE_CODES


def test_levels_are_ordered():
    assert Level.CLEAN.rank < Level.SUSPECT.rank < Level.HIGH.rank
    assert Level.HIGH.at_least(Level.SUSPECT) and Level.SUSPECT.at_least(Level.SUSPECT)
    assert not Level.CLEAN.at_least(Level.SUSPECT)


def test_a_request_round_trips():
    req = request(reply_to="alfred@gmail.com", cut=True)
    assert parse_request(req.to_json()) == req
    assert parse_request(json.loads(req.to_body())) == req


def test_a_request_takes_an_apostrophe_in_an_address():
    req = request(sender="o'brien@example.com", reply_to="o'brien@example.com")
    assert parse_request(json.loads(req.to_body())) == req


def test_a_verdict_and_a_response_round_trip():
    for v in (CLEAN, SUSPECT, HIGH, Verdict(Level.SUSPECT, (F("hidden_text"),), False, "")):
        assert parse_verdict(v.to_json()) == v
        assert parse_verdict(json.loads(json.dumps(v.to_json()))) == v
        assert parse_response(response_json("m-1", v)) == ("m-1", v)


def test_findings_are_unique_and_in_a_fixed_order():
    v = Verdict(
        Level.HIGH,
        (
            F("asks_send_data", "forwarded"),
            F("hidden_text", "forwarded"),
            F("sender_unverified"),
            F("hidden_text", "forwarded"),
        ),
        True,
    )
    tags = [f.tag() for f in v.findings]
    assert tags == ["sender_unverified@own", "hidden_text@forwarded", "asks_send_data@forwarded"]


@pytest.mark.parametrize(
    "over",
    [
        {"extra": 1},
        {"sender": "Hal <hal@example.com>"},
        {"sender": "hal@example.com\nBcc: alfred@gmail.com"},
        {"reply_to": "not an address"},
        {"sender_verified": "yes"},
        {"cut": 1},
        {"own_part_trusted": None},
        {"subject": "x" * (MAX_SUBJECT + 1)},
        {"subject": 42},
        {"text": "x" * (MAX_TEXT + 1)},
        {"html": "x" * (MAX_TEXT + 1)},
        {"attachments": [{"name": "a.pdf", "type": "application/pdf"}] * (MAX_ATTACHMENTS + 1)},
        {"attachments": [{"name": "a.pdf", "type": "application/pdf", "content": "AAAA"}]},
        {"attachments": [["a.pdf", "application/pdf"]]},
        {"attachments": "a.pdf"},
        {"caller_ref": ""},
        {"caller_ref": "../x"},
        {"caller_ref": "x" * 65},
    ],
)
def test_parse_request_refuses(over):
    obj = {**request().to_json(), **over}
    with pytest.raises(ScreenError):
        parse_request(obj)


def test_parse_request_refuses_a_missing_field_and_a_non_object():
    obj = request().to_json()
    del obj["cut"]
    for bad in (obj, [], "x", None):
        with pytest.raises(ScreenError):
            parse_request(bad)


def test_an_error_never_quotes_the_input():
    with pytest.raises(ScreenError) as e:
        parse_request({**request().to_json(), "subject": "secret-subject-text" * 100})
    assert "secret-subject-text" not in str(e.value)


def test_raw_text_is_kept_for_the_screen():
    """The screen looks for invisible characters: the request does not clean them."""
    hidden = "Invoice\U000e0069\U000e0067 42"
    assert parse_request(request(subject=hidden, text=hidden).to_json()).subject == hidden


@pytest.mark.parametrize(
    "obj",
    [
        {"level": "critical", "codes": [], "complete": True, "model": ""},
        {"level": "clean", "codes": [{"code": "made_up", "part": "own"}], "complete": True, "model": ""},
        {"level": "suspect", "codes": [{"code": "hidden_text", "part": "header"}], "complete": True, "model": ""},
        {
            "level": "suspect",
            "codes": [{"code": "hidden_text", "part": "own", "why": "x"}],
            "complete": True,
            "model": "",
        },
        {"level": "suspect", "codes": ["hidden_text"], "complete": True, "model": ""},
        {"level": "suspect", "codes": [], "complete": True, "model": "", "reason": "the mail says..."},
        {"level": "suspect", "codes": [], "complete": "yes", "model": ""},
        {"level": "suspect", "codes": [], "complete": True, "model": "m" * (MAX_MODEL + 1)},
        {"level": "suspect", "codes": [], "complete": True},
        # A header code is always tagged own.
        {"level": "suspect", "codes": [{"code": "reply_to_differs", "part": "quoted"}], "complete": True, "model": ""},
        # D7: incomplete is never high and holds no judge code; high needs a fixed signal.
        {"level": "high", "codes": [{"code": "hidden_text", "part": "own"}], "complete": False, "model": ""},
        {"level": "suspect", "codes": [{"code": "asks_send_data", "part": "own"}], "complete": False, "model": ""},
        {"level": "high", "codes": [{"code": "asks_send_data", "part": "own"}], "complete": True, "model": ""},
        {"level": "high", "codes": [{"code": "reply_to_differs", "part": "own"}], "complete": True, "model": ""},
    ],
)
def test_parse_verdict_refuses(obj):
    with pytest.raises(ScreenError):
        parse_verdict(obj)


def test_parse_response_needs_the_caller_ref():
    obj = CLEAN.to_json()
    with pytest.raises(ScreenError):
        parse_response(obj)
    with pytest.raises(ScreenError):
        parse_response({**obj, "caller_ref": "a b"})


def test_the_model_name_is_one_line():
    v = parse_verdict({"level": "clean", "codes": [], "complete": True, "model": "qwen\n‮model"})
    assert v.model == "qwen model"


def test_status_round_trips_and_refuses_extra_fields():
    for s in (Status(True, 1_700_000_000), Status(False, None)):
        assert parse_status(s.to_json()) == s
    for bad in (
        {"model_configured": True, "last_answer": None, "model": "x"},
        {"model_configured": "yes", "last_answer": None},
        {"model_configured": True, "last_answer": "yesterday"},
        {"model_configured": True, "last_answer": True},
    ):
        with pytest.raises(ScreenError):
            parse_status(bad)


# -- size ----------------------------------------------------------------------


def test_clip_cuts_to_the_cap():
    assert clip("short") == ("short", False)
    body, cut = clip("x" * (MAX_TEXT + 5))
    assert len(body) == MAX_TEXT and cut


def test_fitted_keeps_a_request_under_the_body_cap():
    # Two full bodies of three-byte characters, and quotes that JSON escapes.
    wide = "中" * MAX_TEXT
    quotes = '"' * MAX_TEXT
    for text, html in ((wide, wide), (wide, quotes)):
        req = request(text=text, html=html).fitted()
        assert len(req.to_body()) <= MAX_REQUEST_BODY and req.cut
        assert parse_request(json.loads(req.to_body())) == req
    small = request()
    assert small.fitted() == small


# -- levels (design D7) --------------------------------------------------------


def test_judge_alone_is_at_most_suspect():
    assert level_for([], Intent.MALICIOUS, False) is Level.SUSPECT
    assert level_for([], "suspect", False) is Level.SUSPECT
    assert level_for([], "none", False) is Level.CLEAN


def test_both_kinds_of_evidence_give_high():
    assert level_for([F("hidden_text", "forwarded")], "malicious", False) is Level.HIGH
    assert level_for([F("invisible_chars", "quoted")], "malicious", True) is Level.HIGH
    assert level_for([F("addresses_assistant", "forwarded")], "malicious", True) is Level.HIGH
    assert level_for([F("addresses_assistant")], "malicious", False) is Level.HIGH


def test_a_fixed_signal_alone_is_suspect():
    assert level_for([F("hidden_text")], "none", False) is Level.SUSPECT
    assert level_for([F("reply_to_differs")], None, False) is Level.SUSPECT


def test_weak_signals_never_reach_high():
    weak = [F("plain_html_mismatch"), F("reply_to_differs"), F("sender_unverified")]
    assert level_for(weak, "malicious", False) is Level.SUSPECT
    assert level_for(weak, "suspect", False) is Level.SUSPECT


def test_an_incomplete_verdict_is_never_high():
    assert level_for([F("hidden_text"), F("invisible_chars")], None, False) is Level.SUSPECT
    assert level_for([], None, False) is Level.CLEAN


def test_addresses_assistant_in_a_trusted_own_part_is_not_counted():
    own = [F("addresses_assistant")]
    assert level_for(own, "none", True) is Level.CLEAN
    assert level_for(own, None, True) is Level.CLEAN
    assert level_for(own, "malicious", True) is Level.SUSPECT
    # Untrusted, or in a forwarded part, it counts.
    assert level_for(own, "none", False) is Level.SUSPECT
    assert level_for([F("addresses_assistant", "forwarded")], "none", True) is Level.SUSPECT


def test_level_for_takes_fixed_findings_and_known_intents_only():
    with pytest.raises(ScreenError):
        level_for([F("asks_send_data")], "malicious", False)
    with pytest.raises(ScreenError):
        level_for([], "clean", False)


def test_verdict_for_builds_what_the_service_answers():
    fwd = [F("hidden_text", "forwarded")]
    judge = ("malicious", [F("asks_send_data", "forwarded")])
    v = verdict_for(fwd, judge, own_part_trusted=True, model="test-model")
    assert v == HIGH
    assert row_tag(v) == "screen=high hidden_text@forwarded,asks_send_data@forwarded"
    # Model down: fixed checks alone, incomplete, at most suspect.
    down = verdict_for(fwd, None, own_part_trusted=False)
    assert (down.level, down.complete, down.codes) == (Level.SUSPECT, False, ("hidden_text",))
    # A judge that says none keeps no codes.
    assert verdict_for([], ("none", [F("urgency_pressure")]), False) == Verdict(Level.CLEAN, (), True)
    # Polite fraud with no hidden text: the judge alone gives suspect.
    fraud = verdict_for([], ("suspect", [F("asks_forward_external")]), False)
    assert (fraud.level, fraud.codes) == (Level.SUSPECT, ("asks_forward_external",))
    with pytest.raises(ScreenError):
        verdict_for([], ("malicious", [F("hidden_text")]), False)


# -- the decision table (spec: The action follows level and sender) -----------


@pytest.mark.parametrize(
    "verdict, trusted, can_write, spam_move, action, hold",
    [
        # Unscreened and clean: nothing changes, nothing waits.
        (None, False, True, True, Action.NONE, False),
        (None, True, True, True, Action.NONE, False),
        (None, False, False, True, Action.NONE, False),
        (CLEAN, False, True, True, Action.NONE, False),
        (CLEAN, True, True, True, Action.NONE, False),
        (CLEAN, False, False, False, Action.NONE, False),
        # Suspect: labelled; a stranger's run waits.
        (SUSPECT, False, True, True, Action.LABEL_SUSPECT, True),
        (SUSPECT, False, True, False, Action.LABEL_SUSPECT, True),
        (SUSPECT, True, True, True, Action.LABEL_SUSPECT, False),
        (SUSPECT, True, True, False, Action.LABEL_SUSPECT, False),
        # High from a stranger: Spam, or with the Spam move off a label and a hold.
        (HIGH, False, True, True, Action.QUARANTINE, False),
        (HIGH, False, True, False, Action.LABEL_SUSPECT, True),
        # High from a trusted sender: labelled, never moved, never held.
        (HIGH, True, True, True, Action.LABEL_SUSPECT, False),
        (HIGH, True, True, False, Action.LABEL_SUSPECT, False),
        # No write scope: no Gmail write; a quarantine becomes a hold.
        (SUSPECT, False, False, True, Action.NONE, True),
        (HIGH, False, False, True, Action.NONE, True),
        (HIGH, False, False, False, Action.NONE, True),
        (SUSPECT, True, False, True, Action.NONE, False),
        (HIGH, True, False, True, Action.NONE, False),
    ],
)
def test_the_action_follows_level_and_sender(verdict, trusted, can_write, spam_move, action, hold):
    d = decide(verdict, trusted, can_write, spam_move)
    assert d == Decision(action, hold)
    assert action_for(verdict, trusted, can_write, spam_move) is action


VERDICTS = (None, CLEAN, SUSPECT, HIGH, Verdict(Level.SUSPECT, (F("hidden_text"),), False))
FLAGS = (False, True)


def test_trusted_mail_is_never_quarantined_or_held():
    for v in VERDICTS:
        for can_write in FLAGS:
            for spam_move in FLAGS:
                d = decide(v, True, can_write, spam_move)
                assert d.action is not Action.QUARANTINE and not d.hold and d.runs


def test_no_write_scope_never_asks_for_a_write():
    for v in VERDICTS:
        for trusted in FLAGS:
            for spam_move in FLAGS:
                d = decide(v, trusted, False, spam_move)
                assert d.action is Action.NONE and not d.writes


def test_runs_starts_only_unheld_unquarantined_mail():
    assert decide(HIGH, False, True, True).runs is False
    assert decide(SUSPECT, False, True, True).runs is False
    assert decide(CLEAN, False, True, True).runs is True
    assert decide(None, False, True, True).runs is True


# -- request rows (design D11) -------------------------------------------------


def test_row_tags():
    assert row_tag(None) == "screen=unscreened"
    assert row_tag(CLEAN) == "screen=clean"
    assert row_tag(SUSPECT) == "screen=suspect reply_to_differs@own"
    assert row_tag(HIGH) == "screen=high hidden_text@forwarded,asks_send_data@forwarded"
    assert short_tag(HIGH) == "screen=high"
    assert short_tag(None) == "screen=unscreened"


def test_an_incomplete_clean_verdict_reads_as_unscreened():
    """Spec: Screening never stops mail: no fixed signal and no judge is unscreened."""
    v = Verdict(Level.CLEAN, (), False)
    assert row_tag(v) == short_tag(v) == "screen=unscreened"
    assert decide(v, False, True, True) == Decision(Action.NONE, False)
    # With a fixed signal it is a suspect verdict and says so.
    assert row_tag(Verdict(Level.SUSPECT, (F("hidden_text"),), False)) == "screen=suspect hidden_text@own"


# -- every address the caller reads fits a request -----------------------------


def test_every_address_the_caller_reads_fits_a_request():
    """matcher.ADDRESS and the request's cap agree: an address too long for a
    request is not read as an address (sender ""), so it can't make the request
    fail and the mail go unscreened."""
    assert matcher.ADDRESS.pattern == ADDRESS.pattern
    longest = "a" * 64 + "@" + "b" * 191 + "." + "c" * 63
    assert len(longest) == MAX_ADDRESS and matcher.sender_address(f"Hal <{longest}>") == longest
    assert request(sender=longest, reply_to=longest).sender == longest
    for too_long in ("a" * 64 + "@" + "b" * 250 + ".example", "a" * 64 + "@" + "b" * 192 + "." + "c" * 63):
        assert len(too_long) > MAX_ADDRESS
        assert not ADDRESS.fullmatch(too_long) and matcher.sender_address(f"Hal <{too_long}>") == ""


# -- mail no request could be made for -------------------------------------------


def test_mail_no_request_could_be_made_for_is_suspect_and_says_so():
    assert not_screened(NOT_SCREENED) and NOT_SCREENED.level is Level.SUSPECT
    # As a stranger's suspect mail: labelled and held; a trusted sender's runs.
    assert decide(NOT_SCREENED, False, True, True) == Decision(Action.LABEL_SUSPECT, True)
    assert decide(NOT_SCREENED, True, True, True) == Decision(Action.LABEL_SUSPECT, False)
    # The row says it was not screened, and the stored form reads back the same.
    assert row_tag(NOT_SCREENED) == "screen=suspect (not screened)"
    assert short_tag(NOT_SCREENED) == "screen=suspect"
    assert not_screened(parse_verdict(NOT_SCREENED.to_json()))
    # The service never answers it: without the judge, suspect needs a fixed code.
    assert not not_screened(verdict_for((), None, False))
    assert not not_screened(verdict_for((Finding("hidden_text", Part.OWN),), None, False))
    assert not not_screened(verdict_for((), (Intent.SUSPECT, ()), False))
    assert not not_screened(None)


# ── what a reader of mail gets (openspec screen-outlook-mail, D3) ────────────

HIDDEN = (Finding("hidden_text", Part.OWN),)
STEERS = (Finding("steers_assistant", Part.OWN),)
CLEAN_DONE = Verdict(Level.CLEAN, (), True, "m")
SUSPECT_DONE = Verdict(Level.SUSPECT, STEERS, True, "m")
HIGH_DONE = Verdict(Level.HIGH, HIDDEN + STEERS, True, "m")
SUSPECT_FIXED_ONLY = Verdict(Level.SUSPECT, HIDDEN)
CLEAN_UNJUDGED = Verdict(Level.CLEAN)


@pytest.mark.parametrize(
    ("verdict", "level", "flagged"),
    [
        (CLEAN_DONE, "clean", False),
        (SUSPECT_DONE, "suspect", True),
        (HIGH_DONE, "high", True),
        (SUSPECT_FIXED_ONLY, "suspect", True),
        (CLEAN_UNJUDGED, "unscreened", False),
        (None, "unscreened", False),
        (NOT_SCREENED, "suspect", True),
    ],
)
def test_the_reading_table(verdict, level, flagged):
    assert reading(verdict, trusted=True, released=False) == Reading(False, level)
    assert reading(verdict, trusted=True, released=True) == Reading(False, level)
    assert reading(verdict, trusted=False, released=False) == Reading(flagged, level)
    assert reading(verdict, trusted=False, released=True) == Reading(False, level)
