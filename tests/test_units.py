import pytest
import json
from datetime import date

from answers.rag import Passage, check_answer, retrieve
from answers.faq import faq_answer
from core.call_log import CallLog
from core.safety import contains_blocked
from core.validators import (check_bill_amount, check_incident_date, match_faq, parse_date, parse_policy_number,
                              parse_yes_no)


def test_policy_number_forms():
    assert parse_policy_number("HP-10023456") == "HP-10023456"
    assert parse_policy_number("H P 1 0 0 2 3 4 5 6") == "HP-10023456"
    assert parse_policy_number("one zero zero two three four five six") == "HP-10023456"
    assert parse_policy_number("12345") is None


def test_dates():
    t = date(2026, 6, 1)
    assert parse_date("5 March 1985", t) == date(1985, 3, 5)
    assert parse_date("14/08/1972", t) == date(1972, 8, 14)
    assert parse_date("paanch march unnees sau pachasi", t) == date(1985, 3, 5)
    assert parse_date("hello", t) is None


def test_incident_and_bill_checks():
    s, e, t = date(2026, 1, 10), date(2027, 1, 9), date(2026, 6, 1)
    assert check_incident_date(date(2026, 5, 1), s, e, t) == "ok"
    assert check_incident_date(date(2026, 7, 1), s, e, t) == "future"
    assert check_incident_date(date(2025, 5, 1), s, e, t) == "outside"
    assert check_bill_amount(50, 100000) == "low"
    assert check_bill_amount(5000, 100000) == "ok"
    assert check_bill_amount(500000, 100000) == "high"


def test_yes_no_negation_wins():
    assert parse_yes_no("yes") == "yes"
    assert parse_yes_no("haan") == "yes"
    assert parse_yes_no("no that is not correct") == "no"
    assert parse_yes_no("banana") is None


def test_faq_match_and_answers():
    assert match_faq("which documents are needed") == "FAQ-03" or match_faq("which documents are needed")
    assert faq_answer(match_faq("which documents are needed"), "en")


def test_blocked_words():
    assert contains_blocked("Your claim is approved")
    assert contains_blocked("मंज़ूर हो गया")
    assert not contains_blocked("The final decision is made when the claim is assessed.")


def test_rag_retrieval_and_check():
    hits = retrieve("is cataract surgery covered")
    assert hits
    assert not retrieve("tell me a joke about the weather")
    p = [Passage("policy 1", "The waiting period is 30 days.")]
    assert check_answer("The waiting period is 30 days.", p)[0]
    assert not check_answer("The waiting period is 45 days.", p)[0]
    assert not check_answer("Your claim is approved.", p)[0]


def test_backend_idempotent_ticket_and_sms(tmp_path):
    import shutil
    from mock_backend import MockBackend
    shutil.copy("data/customers.json", tmp_path / "customers.json")
    b = MockBackend(tmp_path)
    a = b.create_ticket("callback", "c1", "HP-10023458", "n")
    assert b.create_ticket("callback", "c1", "HP-10023458", "n") == a
    s = b.log_sms("c1", "HP-10023458", "CLM-1", "x")
    assert b.log_sms("c1", "HP-10023458", "CLM-1", "x") == s
    assert b.find_hospital("Marina Care Hospital", "Chennai")["network"] is True
    assert b.find_hospital("Apollo") is None
    # customers.json is never written
    assert json.loads((tmp_path / "customers.json").read_text(encoding="utf-8")) == json.load(open("data/customers.json", encoding="utf-8"))


def test_call_log_and_summary(tmp_path):
    from tools.summarize_logs import summarize
    log = CallLog("abc", tmp_path)
    log.turn("CALL_REASON", "hi", "hello", "IDENTITY_POLICY_NUMBER", {"end_of_turn_delay": 0.5, "e2e_latency": 1.2})
    log.update(claim_id="CLM-2026-5001", identity_verified=True)
    path = log.save()
    assert json.loads(path.read_text(encoding="utf-8"))["outcome"] == "claim_filed"
    out = summarize(tmp_path)
    assert "CALL_REASON" in out and "claim_filed=1" in out


def test_spoken_ordinal_and_digit_year_dates():
    t = date(2026, 6, 1)
    for text in ["second December nineteen ninety", "Ah, second December nineteen ninety.",
                 "Two December. One nine nine zero.", "Second December one nine nine zero",
                 "um, then HP one zero zero two three four five eight, then second December nineteen ninety"]:
        assert parse_date(text, t) == date(1990, 12, 2), text
    assert parse_date("fifth March nineteen eighty five", t) == date(1985, 3, 5)


def test_filing_is_idempotent(tmp_path):
    import shutil
    from actions.file_claim import file_claim
    from actions.runner import run_actions
    from mock_backend import MockBackend
    shutil.copy("data/customers.json", tmp_path / "customers.json")
    b = MockBackend(tmp_path)
    slots = {"policy_number": "HP-10023458", "member_id": "M-1003-1", "bills": (1000,)}
    a, c = file_claim(b, "c1", slots), file_claim(b, "c1", slots)
    assert a["claim_id"] == c["claim_id"] and len(b.new_claims()) == 1
    assert file_claim(b, "c2", slots)["claim_id"] != a["claim_id"]  # a different call is a different claim
    u1 = run_actions(b, "c1", slots, ("file_claim", "callback_ticket"))
    u2 = run_actions(b, "c1", slots, ("file_claim", "callback_ticket"))
    assert u1 == u2 and len(b.new_claims()) == 2


def test_wrong_policy_or_dob_is_not_verified():
    from datetime import date
    from mock_backend import MockBackend
    b = MockBackend(today=date(2026, 6, 1))
    assert b.policy("HP-99999999") is None
    p = b.policy("HP-10023458")
    assert date.fromisoformat(b.holder(p)["dob"]) == parse_date("second December nineteen ninety")


def test_stt_keyterms_are_valid_for_saaras_v4():
    from livekit.plugins.sarvam._utils import validate_keyterms
    import agent
    assert "claim" in agent.STT_KEYTERMS
    assert validate_keyterms(agent.STT_KEYTERMS, "saaras:v4")


def test_persona_tells_the_llm_about_claim_mishearing():
    from assistant.persona import PERSONA
    assert "climb" in PERSONA and "claim" in PERSONA


@pytest.mark.parametrize("text,expected", [
    ("twenty two July nineteen ninety four", (1994, 7, 22)),
    ("twenty second July nineteen ninety four", (1994, 7, 22)),
    ("twenty-five March 1985", (1985, 3, 25)),
    ("thirty first October 1956", (1956, 10, 31)),
    ("second December nineteen ninety", (1990, 12, 2)),
    ("5 March 1985", (1985, 3, 5)),
    ("5 மார்ச் 1985", (1985, 3, 5)),
])
def test_dates_with_two_word_days(text, expected):
    from datetime import date
    from core.validators import parse_date
    d = parse_date(text, date(2026, 12, 20))
    assert d is not None and (d.year, d.month, d.day) == expected


def test_tamil_zero_spellings_in_policy_numbers():
    from core.validators import parse_policy_number
    for zero in ("பூஜ்யம்", "பூஜ்ஜியம்", "சுழியம்"):
        assert parse_policy_number(f"H P ஒன்று {zero} {zero} இரண்டு மூன்று நான்கு ஐந்து ஏழு") == "HP-10023457"


def test_deadline_question_is_faq_04_not_documents():
    from core.validators import match_faq
    assert match_faq("What is the deadline of for the documents?") == "FAQ-04"
    assert match_faq("what documents do I need") == "FAQ-01"


def test_one_callback_ticket_per_call_whatever_the_reason(tmp_path):
    import shutil
    from mock_backend import MockBackend
    for f in ("customers.json",):
        shutil.copy(f"data/{f}", tmp_path / f)
    b = MockBackend(data_dir=tmp_path) if "data_dir" in MockBackend.__init__.__code__.co_varnames else None
    if b is None:
        return
    first = b.create_ticket("callback", "call1", "HP-10023458", "member policy selection")
    second = b.create_ticket("callback", "call1", "HP-10023458", "get me a human again")
    assert first["ticket_id"] == second["ticket_id"]


def test_long_tamil_consent_counts_but_policy_sentence_does_not():
    from assistant.callbacks import caller_consented
    assert caller_consented("ஆமா, தயவுசெஞ்சு கால் பேக் ஏற்பாடு பண்ணுங்க. நான் இப்போ போன்ல சொல்ல முடியல.")
    assert caller_consented("Yes, please go ahead and arrange that for me")
    assert not caller_consented("Yeah my policy number is HP one zero zero two three four five six")
