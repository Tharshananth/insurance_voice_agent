import re

from brain.machine import Aux
from brain.extractor import Extraction


def verify(sim, policy="one zero zero two three four five eight", dob="2 December 1990", reason="I want to file a claim"):
    sim.say(reason)
    sim.say(policy)
    return sim.say(dob)


def test_greeting_commits_only_when_heard(tmp_path):
    from tests.conftest import Sim
    s = Sim(tmp_path)
    assert s.state.name == "CALL_REASON"


def test_propose_is_pure(sim):
    before = sim.state
    a = sim.brain.propose(before, "I want to file a claim")
    b = sim.brain.propose(before, "I want to file a claim")
    assert a == b and sim.state is before


def test_unheard_reply_does_not_commit(sim):
    p = sim.brain.propose(sim.state, "I want to file a claim")
    assert sim.brain.commit(sim.state, p, "") is sim.state


def test_identity_then_claim_full_flow(sim):
    sim.say("I want to file a claim")
    assert sim.state.name == "IDENTITY_POLICY_NUMBER"
    sim.say("HP 10023458")
    assert sim.state.name == "IDENTITY_DOB"
    sim.say("2 December 1990")
    assert sim.state.identity_verified and sim.state.name == "INCIDENT"
    sim.say("I had a surgery on 5 May 2026")
    assert sim.state.name == "HOSPITAL"
    sim.say("Marina Care Hospital Chennai")
    assert sim.state.name == "BILL_AMOUNT"
    sim.say("one lakh twenty thousand")
    assert sim.state.name == "MORE_BILLS"
    sim.say("no")
    assert sim.state.name == "DOCUMENTS"
    sim.say("I have the bills and the discharge summary")
    assert sim.state.name == "CONFIRM"
    readback = sim.replies[-1]
    assert "1,20,000" in readback or "120000" in readback or "1.2" in readback
    assert sim.proposals[-1].interruptible is False
    out = sim.say("yes")
    assert sim.state.name == "ANYTHING_ELSE"
    claim_id = sim.state.slots["claim_id"]
    assert claim_id.startswith("CLM-")
    assert " ".join(claim_id.split("-")[-1]) in out or claim_id.split("-")[-1][0] in out
    sim.say("no thanks")
    assert sim.state.name == "ENDED"


def test_filing_is_idempotent(sim):
    from actions.file_claim import file_claim
    slots = {"policy_number": "HP-10023458", "member_id": "M-1003-1", "bills": (1000,)}
    a = file_claim(sim.backend, "c1", slots)
    b = file_claim(sim.backend, "c1", slots)
    assert a["claim_id"] == b["claim_id"]
    assert len(sim.backend.new_claims()) == 1


def test_wrong_policy_number_three_tries_then_ticket(sim):
    sim.say("file a claim")
    for _ in range(2):
        sim.say("HP 99999999")
        assert sim.state.name == "IDENTITY_POLICY_NUMBER"
    sim.say("HP 99999999")
    assert sim.state.name == "ANYTHING_ELSE"
    assert sim.state.slots.get("ticket_id")
    assert not sim.state.identity_verified


def test_wrong_dob_three_tries_then_ticket(sim):
    sim.say("file a claim")
    sim.say("HP 10023458")
    for _ in range(3):
        sim.say("1 January 1980")
    assert sim.state.name == "ANYTHING_ELSE"
    assert sim.state.slots.get("ticket_id")


def test_never_says_approved(sim):
    from brain.safety import contains_blocked
    verify(sim)
    sim.say("surgery on 5 May 2026")
    sim.say("Marina Care Hospital Chennai")
    sim.say("50000")
    sim.say("no")
    sim.say("bills")
    sim.say("yes")
    for r in sim.replies:
        assert not contains_blocked(r), r


def test_rejected_readback_fixes_only_that_field(sim):
    verify(sim)
    sim.say("surgery on 5 May 2026")
    sim.say("Marina Care Hospital Chennai")
    sim.say("50000")
    sim.say("no")
    sim.say("bills")
    assert sim.state.name == "CONFIRM"
    sim.say("no, the amount is wrong")
    assert sim.state.name == "BILL_AMOUNT"
    assert sim.state.slots["hospital_name"] == "Marina Care Hospital"
    sim.say("60000")
    assert sim.state.name == "CONFIRM"
    assert sim.state.slots["bills"] == (60000,)
    assert sim.state.slots["hospital_name"] == "Marina Care Hospital"
    assert "60,000" in sim.replies[-1]


def test_expired_policy_no_filing(sim):
    sim.say("file a claim")
    sim.say("HP 10023461")
    sim.say("17 April 1988")
    assert sim.state.name == "ANYTHING_ELSE"
    assert not sim.backend.new_claims()
    assert sim.state.slots.get("ticket_id")


def test_future_incident_date_rejected(sim):
    verify(sim)
    sim.say("surgery on 5 December 2026")
    assert sim.state.name == "INCIDENT"


def test_family_floater_asks_member(sim):
    sim.say("file a claim")
    sim.say("HP 10023456")
    sim.say("14 August 1972")
    assert sim.state.name == "IDENTITY_MEMBER"
    sim.say("Kamla Devi")
    assert sim.state.slots["member_id"] == "M-1001-4"
    assert sim.state.name == "INCIDENT"


def test_claim_status(sim):
    sim.say("what is my claim status")
    sim.say("HP 10023457")
    out = sim.say("5 March 1985")
    assert sim.state.name == "ANYTHING_ELSE"
    assert "CLM" in out or "C L M" in out or "2 7" in out or "27" in out


def test_general_faq_needs_no_identity(sim):
    sim.say("I have a question")
    assert sim.state.name == "GENERAL_QUESTION"
    sim.say("which documents are needed for a claim")
    assert sim.state.name == "ANYTHING_ELSE"
    assert not sim.state.identity_verified


def test_unknown_question_offers_callback_not_a_guess(sim):
    sim.say("I have a question")
    p = sim.brain.propose(sim.state, "tell me a joke about cricket")
    assert p.needs == "rag"
    from answers.rag import Answer
    p2 = sim.brain.propose(sim.state, "tell me a joke about cricket", None, Aux(answer=Answer(reason="no_passages")))
    assert p2.next_state == "OFFER_CALLBACK" and not p2.needs


def test_goodbye_ends(sim):
    sim.say("I have a question")
    sim.say("which documents are needed for a claim")
    sim.say("bye")
    assert sim.state.name == "ENDED"


def test_extraction_helps_when_rules_fail(sim):
    sim.say("file a claim")
    p = sim.brain.propose(sim.state, "umm the number is blah")
    assert p.needs == "extract"
    aux = Aux(extraction=Extraction(intent="give_info", slots={"policy_number": "HP-10023458"}, confidence=0.9))
    p2 = sim.brain.propose(sim.state, "umm the number is blah", None, aux)
    assert p2.next_state == "IDENTITY_DOB"


def test_language_request_switches_and_acknowledges(sim):
    out = sim.say("let's talk in Tamil")
    assert sim.state.language == "ta" and sim.state.language_locked
    assert out


def test_explicit_language_request_midflow_keeps_state(sim):
    sim.say("file a claim")
    sim.say("please speak in Hindi")
    assert sim.state.name == "IDENTITY_POLICY_NUMBER" and sim.state.language == "hi"


def test_repeat_request_repeats_question(sim):
    sim.say("file a claim")
    first = sim.replies[-1]
    sim.say("sorry can you repeat")
    assert sim.state.name == "IDENTITY_POLICY_NUMBER"
    assert sim.replies[-1]


def test_every_state_loop_is_bounded(sim):
    sim.say("file a claim")
    for _ in range(10):
        sim.say("blah blah")
    assert sim.state.name in ("ANYTHING_ELSE", "ENDED")


def test_tamil_and_hindi_full_claim_no_blocked_words(make_sim):
    from brain.safety import contains_blocked
    for opener in ("let's talk in Tamil", "please speak in Hindi", "let's talk in Telugu"):
        s = make_sim()
        s.say(opener)
        s.say("file a claim")
        s.say("HP 10023458")
        s.say("2 December 1990")
        s.say("surgery on 5 May 2026")
        s.say("Marina Care Hospital Chennai")
        s.say("50000")
        s.say("no")
        s.say("bills")
        s.say("yes")
        assert s.state.slots.get("claim_id"), opener
        assert all(r and not contains_blocked(r) for r in s.replies), opener


def test_real_call_incident_sentence_with_hospital_and_midflow_correction(sim):
    sim.say("I want to file a claim")
    sim.say("one zero zero two three four five eight")
    sim.say("second December nineteen ninety")
    sim.say("Um. Surgery on fifth May twenty twenty six there in Marina Care Hospital Chennai. Then fifty thousand.")
    assert sim.state.name == "BILL_AMOUNT"
    assert sim.state.slots["incident_date"] == "2026-05-05"
    sim.say("fifty thousand")
    sim.say("no")
    assert sim.state.name == "DOCUMENTS"
    sim.say("Hey, I just want to say that the amount I mentioned is wrong")
    assert sim.state.name == "BILL_AMOUNT"
    sim.say("sixty thousand")
    assert sim.state.name == "MORE_BILLS" and sim.state.slots["bills"] == (60000,)
