import asyncio
import json
from datetime import date

from answers.rag import Passage, check_answer, retrieve
from answers.faq import faq_answer
from brain import prompts
from brain.call_log import CallLog
from brain.extractor import llm_extract, parse_llm_json
from brain.safety import contains_blocked
from brain.validators import (check_bill_amount, check_incident_date, match_faq, parse_date, parse_policy_number,
                              parse_yes_no)
from brain.state import CallState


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


def test_extractor_parsing():
    good = '{"intent":"give_info","slots":{"bill_amount":"dedh lakh"},"faq_topic":"none","correction_field":"none","confidence":0.9,"language":"hi"}'
    e = parse_llm_json(good, "BILL_AMOUNT")
    assert e and e.understood and e.slot("bill_amount") == "dedh lakh"
    assert parse_llm_json("not json", "BILL_AMOUNT") is None
    low = good.replace("0.9", "0.3")
    e2 = parse_llm_json(low, "BILL_AMOUNT")
    assert e2 is None or not e2.understood


def test_llm_extract_uses_fake_llm():
    async def fake(system, user):
        return '{"intent":"yes","slots":{},"faq_topic":"none","correction_field":"none","confidence":0.95,"language":"en"}'
    e = asyncio.run(llm_extract(fake, "CONFIRM", "yeah sure"))
    assert e and e.intent == "yes"

    async def broken(system, user):
        raise RuntimeError("down")
    try:
        r = asyncio.run(llm_extract(broken, "CONFIRM", "x"))
    except RuntimeError:
        r = None
    assert r is None


def test_all_flow_languages_have_all_keys_and_no_blocked_words():
    base = set(prompts.FLOW["en"])
    for lang, lines in prompts.FLOW.items():
        assert set(lines) == base - {"lang_unavailable"} or set(lines) == base, (lang, base ^ set(lines))
        for key, text in lines.items():
            assert not contains_blocked(text), (lang, key)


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
    log.update(CallState(name="X", slots={"claim_id": "CLM-2026-5001"}, identity_verified=True))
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
