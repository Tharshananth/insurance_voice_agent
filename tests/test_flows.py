"""Phases 2-4: identity, claim details, readback/confirm, filing, status, FAQ, complaint, callbacks. No network, no LLM."""

import asyncio
import shutil
from datetime import date
from types import SimpleNamespace

import pytest
from livekit.agents import ToolError

from assistant.callbacks import caller_consented
from assistant.calldata import CallData
from assistant.claim_fields import apply_fields, missing_fields
from assistant.guardrails import check_sentence
from assistant.main_agent import ClaimsAssistant
from assistant.tasks.claim_details import ClaimDetailsTask
from assistant.tasks.confirm import ConfirmTask, readback_text
from assistant.tasks.identity import VerifyIdentityTask
from mock_backend import MockBackend

TODAY = date(2026, 12, 20)


@pytest.fixture
def backend(tmp_path):
    shutil.copy("data/customers.json", tmp_path / "customers.json")
    return MockBackend(tmp_path, today=TODAY)


@pytest.fixture(autouse=True)
def event_loop_for_tasks():
    """AgentTask makes an asyncio Future when it is created, so every test needs a current loop."""
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    yield loop
    loop.close()
    asyncio.set_event_loop(None)


def call(tool, owner, ctx, *args, **kwargs):
    fn = getattr(tool, "_func", None)
    coro = fn(owner, ctx, *args, **kwargs) if fn else tool(ctx, *args, **kwargs)
    return asyncio.get_event_loop().run_until_complete(coro)


def result_of(task):
    """The value a task completed with (AgentTask keeps it in a private future)."""
    return task._AgentTask__fut.result()


def make_ctx():
    said = []
    data = CallData()
    session = SimpleNamespace(say=lambda text, **k: said.append(text), shutdown=lambda **k: None)
    return data, SimpleNamespace(userdata=data, session=session), said


def verified_data(backend, policy="HP-10023458", member=("M-1003-1", "Arjun Mehta", "self")):
    data = CallData()
    data.verified, data.policy_number, data.holder_name = True, policy, "Arjun Mehta"
    data.member_id, data.member_name, data.member_relation = member
    return data


# ---- identity -------------------------------------------------------------------------------------

def test_policy_number_from_spoken_words_then_dob_verifies(backend):
    data, ctx, _ = make_ctx()
    task = VerifyIdentityTask(backend)
    out = call(task.record_policy_number, task, ctx, "H P one zero zero two three four five eight")
    assert "found" in out and data.policy_number == "HP-10023458" and not data.verified
    assert call(task.record_dob, task, ctx, "second December nineteen ninety") is None  # no extra reply
    assert data.verified and data.holder_name == "Arjun Mehta" and task.done() and result_of(task).status == "verified"


def test_nothing_personal_is_revealed_before_verification(backend):
    data, ctx, _ = make_ctx()
    task = VerifyIdentityTask(backend)
    out = call(task.record_policy_number, task, ctx, "HP 10023458")
    assert "Arjun" not in out and "Mehta" not in out and not data.verified


def test_wrong_dob_three_times_gives_callback_and_stops(backend):
    data, ctx, _ = make_ctx()
    task = VerifyIdentityTask(backend)
    call(task.record_policy_number, task, ctx, "HP 10023458")
    for i in range(2):
        with pytest.raises(ToolError):
            call(task.record_dob, task, ctx, "first January nineteen eighty")
        assert data.policy_number == "HP-10023458"  # the policy number is kept
    assert call(task.record_dob, task, ctx, "first January nineteen eighty") is None  # gave up: main agent explains
    assert result_of(task).status == "failed" and not data.tickets and not data.verified  # callback only after a yes


def test_unknown_policy_number_three_times_fails(backend):
    data, ctx, _ = make_ctx()
    task = VerifyIdentityTask(backend)
    for i in range(2):
        with pytest.raises(ToolError):
            call(task.record_policy_number, task, ctx, "HP 99999999")
    assert call(task.record_policy_number, task, ctx, "HP 99999999") is None
    assert result_of(task).status == "failed" and not data.tickets


def test_dob_before_policy_number_is_refused(backend):
    _, ctx, _ = make_ctx()
    task = VerifyIdentityTask(backend)
    with pytest.raises(ToolError):
        call(task.record_dob, task, ctx, "second December nineteen ninety")


def test_expired_policy_is_flagged(backend):
    data, ctx, _ = make_ctx()
    task = VerifyIdentityTask(backend, needs_member=True)
    call(task.record_policy_number, task, ctx, "HP 10023461")
    assert call(task.record_dob, task, ctx, "17 April 1988") is None
    assert data.policy_expired and result_of(task).status == "expired"


def test_family_policy_asks_for_member_and_selects_by_relation(backend):
    data, ctx, _ = make_ctx()
    task = VerifyIdentityTask(backend, needs_member=True)
    call(task.record_policy_number, task, ctx, "HP 10023456")
    out = call(task.record_dob, task, ctx, "14 August 1972")
    assert "Kamla Devi" in out and not task.done()
    assert call(task.select_member, task, ctx, "my mother") is None
    assert data.member_id == "M-1001-4" and data.member_name == "Kamla Devi" and result_of(task).status == "verified"


def test_select_member_needs_verification_first(backend):
    _, ctx, _ = make_ctx()
    task = VerifyIdentityTask(backend, needs_member=True)
    with pytest.raises(ToolError):
        call(task.select_member, task, ctx, "mother")


# ---- claim details ----------------------------------------------------------------------------------

def test_whole_story_at_once_saves_everything_in_one_call(backend):
    data = verified_data(backend)
    saved, problems = apply_fields(data, backend, {
        "incident": "fever and breathing problem", "incident_date": "2 December 2026",
        "hospital_name": "Sunrise Multispeciality Hospital", "hospital_city": "Lucknow", "bill_amount": "dedh lakh"})
    assert not problems and len(saved) == 5 and not missing_fields(data)
    assert data.bill_amount == 150000 and data.incident_date == "2026-12-02" and data.hospital_network is True
    assert 150000 in data.allowed_numbers


def test_partial_details_report_what_is_missing(backend):
    data = verified_data(backend)
    saved, problems = apply_fields(data, backend, {"bill_amount": "42000"})
    assert saved == ["bill_amount"] and set(missing_fields(data)) == {"incident", "incident_date", "hospital_name", "hospital_city"}


@pytest.mark.parametrize("field,text", [
    ("incident_date", "2 December 2027"),   # future
    ("incident_date", "2 December 2020"),   # before the policy started
    ("incident_date", "sometime last week"),
    ("bill_amount", "a lot"),
    ("bill_amount", "5"),
    ("bill_amount", "ten crore"),            # above sum insured
])
def test_bad_values_are_refused_and_counted(backend, field, text):
    data = verified_data(backend)
    saved, problems = apply_fields(data, backend, {field: text})
    assert field in problems and not saved and data.attempts[field] == 1
    assert not getattr(data, "bill_amount" if field == "bill_amount" else "incident_date")


def test_unknown_hospital_is_not_network(backend):
    data = verified_data(backend)
    apply_fields(data, backend, {"hospital_name": "Apollo", "hospital_city": "Chennai"})
    assert data.hospital_network is False


def test_claim_details_tool_completes_and_gives_up_after_three_bad_tries(backend):
    data, ctx, _ = make_ctx()
    data.policy_number = "HP-10023458"
    task = ClaimDetailsTask(backend)
    out = call(task.record_claim_details, task, ctx, bill_amount="1 lakh 25 thousand")
    assert out.startswith("saved bill amount") and "still missing" in out
    out = call(task.record_claim_details, task, ctx, incident="viral fever and weakness", incident_date="2 December 2026",
               hospital_name="Sunrise Multispeciality Hospital", hospital_city="Lucknow")
    assert out is None and result_of(task).status == "complete"

    data2, ctx2, _ = make_ctx()
    data2.policy_number = "HP-10023458"
    task2 = ClaimDetailsTask(backend)
    for _ in range(2):
        with pytest.raises(ToolError):
            call(task2.record_claim_details, task2, ctx2, bill_amount="blah")
    assert call(task2.record_claim_details, task2, ctx2, bill_amount="blah") is None
    assert result_of(task2).status == "failed" and not data2.tickets


# ---- readback and confirm -----------------------------------------------------------------------------

def full_data(backend):
    data = verified_data(backend)
    apply_fields(data, backend, {"incident": "fever and breathing problem", "incident_date": "2 December 2026",
                                 "hospital_name": "Sunrise Multispeciality Hospital", "hospital_city": "Lucknow",
                                 "bill_amount": "1,25,000"})
    return data


@pytest.mark.parametrize("language", ["en", "hi", "ta", "mixed"])
def test_readback_is_built_from_calldata_and_passes_the_guardrail(backend, language):
    data = full_data(backend)
    text = readback_text(data, language)
    assert "Sunrise" in text and "1,25,000" in text and "Arjun" in text
    for sentence in text.replace("।", ".").split("."):
        if sentence.strip():
            spoken, reason = check_sentence(sentence, data.allowed_numbers, language)
            assert reason is None, (sentence, reason)


def test_confirm_needs_a_fully_heard_readback(backend):
    data, ctx, _ = make_ctx()
    task = ConfirmTask(backend)
    with pytest.raises(ToolError):
        call(task.confirm_details, task, ctx)
    assert not data.confirmed
    data.readback_heard = True
    assert call(task.confirm_details, task, ctx) is None
    assert data.confirmed and result_of(task) == "confirmed"


def test_correct_detail_changes_only_that_field(backend):
    data = full_data(backend)
    ctx = SimpleNamespace(userdata=data, session=SimpleNamespace())
    task = ConfirmTask(backend)
    data.confirmed = True
    out = call(task.correct_detail, task, ctx, "bill_amount", "one lakh fifty thousand")
    assert out is None and data.bill_amount == 150000 and not data.confirmed
    assert data.hospital_city == "Lucknow" and data.incident_date == "2026-12-02"
    assert result_of(task) == "corrected"


def test_correct_detail_rejects_bad_value_and_unknown_field(backend):
    data = full_data(backend)
    ctx = SimpleNamespace(userdata=data, session=SimpleNamespace())
    task = ConfirmTask(backend)
    with pytest.raises(ToolError):
        call(task.correct_detail, task, ctx, "bill_amount", "blah")
    with pytest.raises(ToolError):
        call(task.correct_detail, task, ctx, "colour", "red")
    assert data.bill_amount == 125000


# ---- filing (hard rule 6) -----------------------------------------------------------------------------

def test_filing_needs_confirmation_and_never_files_twice(backend):
    agent = ClaimsAssistant(backend)
    data, ctx, said = make_ctx()
    data.__dict__.update(full_data(backend).__dict__ | {"call_id": data.call_id, "events": [], "tool_log": []})
    with pytest.raises(ToolError):
        agent._file(ctx)  # not confirmed
    assert not backend.new_claims()
    data.confirmed = data.readback_heard = True
    agent._file(ctx)
    first = data.claim_id
    agent._file(ctx)
    assert data.claim_id == first and len(backend.new_claims()) == 1
    assert "C L M" in said[0] and "final decision" in said[0] and "anything else" in said[0]


def test_second_filing_request_in_same_call_is_refused(backend):
    agent = ClaimsAssistant(backend)
    data, ctx, _ = make_ctx()
    data.claim_id = "CLM-2026-5001"
    out = call(agent.start_claim_filing, agent, ctx)
    assert "already filed" in out


# ---- status, FAQ, hospital, complaint ----------------------------------------------------------------------

def test_status_needs_verification(backend):
    agent = ClaimsAssistant(backend)
    _, ctx, _ = make_ctx()
    with pytest.raises(ToolError):
        call(agent.check_claim_status, agent, ctx)


def test_status_returns_facts_and_allows_their_numbers(backend):
    agent = ClaimsAssistant(backend)
    data, ctx, _ = make_ctx()
    data.verified, data.policy_number = True, "HP-10023457"
    out = call(agent.check_claim_status, agent, ctx)
    assert "CLM-2026-0027" in out and "waiting for documents" in out and "discharge summary" in out
    assert 42300 in data.allowed_numbers and "approved" not in out.lower()
    out2 = call(agent.check_claim_status, agent, ctx, "zero zero two seven")
    assert "CLM-2026-0027" in out2


def test_status_unknown_claim_id_and_no_claims(backend):
    agent = ClaimsAssistant(backend)
    data, ctx, _ = make_ctx()
    data.verified, data.policy_number = True, "HP-10023457"
    with pytest.raises(ToolError):
        call(agent.check_claim_status, agent, ctx, "nine nine nine nine")
    data.policy_number = "HP-10023458"
    assert "no claims" in call(agent.check_claim_status, agent, ctx).lower()


def test_settled_claim_mentions_part_not_paid(backend):
    agent = ClaimsAssistant(backend)
    data, ctx, _ = make_ctx()
    data.verified, data.policy_number = True, "HP-10023456"
    out = call(agent.check_claim_status, agent, ctx)
    assert "settled" in out and "61,200" in out and "not payable" in out


def test_faq_answer_comes_from_the_file_and_numbers_are_allowed(backend):
    agent = ClaimsAssistant(backend)
    data, ctx, _ = make_ctx()
    out = call(agent.lookup_faq, agent, ctx, "what documents do I need for a claim")
    assert "discharge" in out.lower()
    data.language = "hi"
    hindi = call(agent.lookup_faq, agent, ctx, "what documents do I need")
    assert hindi.startswith("Aapko discharge summary")  # the Hindi FAQ text is written in Roman letters
    data.language = "ta"
    assert "Tamil" in call(agent.lookup_faq, agent, ctx, "how long does a claim take")


def test_unknown_question_never_gets_a_guess(backend):
    agent = ClaimsAssistant(backend)
    _, ctx, _ = make_ctx()
    out = call(agent.lookup_faq, agent, ctx, "what is the colour of the moon")
    assert "honest" in out and "callback" in out and "FAQ-01" in out
    from answers.faq import faq_answer
    assert call(agent.lookup_faq, agent, ctx, "x", faq_id="FAQ-02") == faq_answer("FAQ-02", "en")


def test_network_hospital_check(backend):
    agent = ClaimsAssistant(backend)
    _, ctx, _ = make_ctx()
    assert call(agent.check_network_hospital, agent, ctx, "Sunrise hospital", "Lucknow").startswith("Yes")
    assert "do not find" in call(agent.check_network_hospital, agent, ctx, "Apollo", "Chennai")


def test_complaint_needs_verification_and_is_idempotent(backend):
    agent = ClaimsAssistant(backend)
    data, ctx, _ = make_ctx()
    with pytest.raises(ToolError):
        call(agent.register_complaint, agent, ctx, "slow service")
    data.verified, data.policy_number = True, "HP-10023458"
    a = call(agent.register_complaint, agent, ctx, "slow service")
    b = call(agent.register_complaint, agent, ctx, "slow service again")
    assert a.split()[2] == b.split()[2] and len(data.tickets) == 1


# ---- callback consent (code decides, not the LLM) ------------------------------------------------------------

@pytest.mark.parametrize("text,ok", [
    ("Yes", True), ("yeah sure", True), ("ஆமாம்", True), ("हाँ", True),
    ("I want to talk to a human", True), ("call me back please", True), ("मुझे इंसान से बात करनी है", True),
    ("Yeah, my policy number is HP one zero zero two", False),
    ("what documents do I need", False), ("No", False), ("", False),
])
def test_caller_consent(text, ok):
    assert caller_consented(text) is ok


def test_request_human_refused_without_consent_and_idempotent_with_it(backend):
    agent = ClaimsAssistant(backend)
    data, ctx, _ = make_ctx()
    data.last_user_text = "Yeah, my policy number is HP one zero zero two three four five eight"
    with pytest.raises(ToolError):
        call(agent.request_human, agent, ctx, "wants help")
    assert not data.tickets
    data.last_user_text = "yes please"
    call(agent.request_human, agent, ctx, "wants help")
    call(agent.request_human, agent, ctx, "wants help")
    assert len(data.tickets) == 1


# ---- emergency stops a running task ---------------------------------------------------------------------------

def test_emergency_inside_a_task_stops_the_flow(backend):
    data, ctx, said = make_ctx()
    task = VerifyIdentityTask(backend)
    assert call(task.report_emergency, task, ctx) is None
    assert "112" in said[0] and task.done()
    with pytest.raises(ToolError):
        result_of(task)


def test_every_tool_is_timed(backend):
    data, ctx, _ = make_ctx()
    task = VerifyIdentityTask(backend)
    call(task.record_policy_number, task, ctx, "HP 10023458")
    assert data.tool_log and data.tool_log[0]["name"] == "record_policy_number" and data.tool_log[0]["ms"] >= 0


def test_empty_tool_results_are_never_sent_to_the_llm():
    """Sarvam returns 400 for an empty tool message; tools that return None must not break the next turn."""
    from livekit.agents import llm as lk_llm
    from assistant.llm import SafeSarvamLLM

    ctx = lk_llm.ChatContext()
    ctx.items.append(lk_llm.FunctionCall(call_id="c1", name="end_call", arguments="{}"))
    ctx.items.append(lk_llm.FunctionCallOutput(call_id="c1", name="end_call", output="", is_error=False))
    seen = {}

    class Probe(SafeSarvamLLM):
        def __init__(self):
            pass

    import livekit.plugins.sarvam as sv
    original = sv.LLM.chat
    sv.LLM.chat = lambda self, *, chat_ctx, **kw: seen.setdefault("ctx", chat_ctx)
    try:
        Probe().chat(chat_ctx=ctx)
    finally:
        sv.LLM.chat = original
    outputs = [i.output for i in seen["ctx"].items if i.type == "function_call_output"]
    assert outputs == ["done"] and ctx.items[1].output == ""  # fixed copy sent, original untouched


def test_per_task_endpointing_follows_claude_md_section_6(backend):
    """Latency rule 6: numbers and dates 1.2/4.0 s, yes/no 0.4/2.0 s."""
    def delays(task):
        opts = task._turn_handling if hasattr(task, "_turn_handling") else task.turn_handling
        return opts["endpointing"]["min_delay"], opts["endpointing"]["max_delay"]
    assert delays(VerifyIdentityTask(backend)) == (1.2, 4.0)
    assert delays(ClaimDetailsTask(backend)) == (1.2, 4.0)
    assert delays(ConfirmTask(backend)) == (0.4, 2.0)


def test_task_instructions_are_short(backend):
    for task in (VerifyIdentityTask(backend, needs_member=True), ClaimDetailsTask(backend), ConfirmTask(backend)):
        assert len(task.instructions.split()) < 80, task.__class__.__name__


# ---- bugs found in the user's second voice test ---------------------------------------------------------------

def test_a_different_policy_number_forces_a_new_verification(backend):
    """Verified as policy A, then the caller says policy B: they must not see A's data."""
    agent = ClaimsAssistant(backend)
    data = verified_data(backend)  # verified as HP-10023458
    data.last_user_text = "Okay, my policy number is HP one zero zero two three four five seven"
    agent._reset_if_new_policy(data)
    assert not data.verified and data.policy_number == "" and data.member_id == ""


def test_same_policy_number_or_no_number_keeps_the_verification(backend):
    agent = ClaimsAssistant(backend)
    for said in ("HP one zero zero two three four five eight", "what is my claim status", ""):
        data = verified_data(backend)
        data.last_user_text = said
        agent._reset_if_new_policy(data)
        assert data.verified and data.policy_number == "HP-10023458"


def test_hospital_city_is_not_repeated_in_the_name(backend):
    data = verified_data(backend)
    apply_fields(data, backend, {"hospital_name": "Sunrise Multi Speciality Hospital Lucknow", "hospital_city": "Lucknow"})
    assert data.hospital_name == "Sunrise Multi Speciality Hospital" and data.hospital_city == "Lucknow"
    assert data.hospital_network is True


def test_claim_id_can_be_repeated_slowly(backend):
    agent = ClaimsAssistant(backend)
    data, ctx, said = make_ctx()
    with pytest.raises(ToolError):
        call(agent.repeat_claim_id, agent, ctx)
    data.claim_id = "CLM-2026-7773"
    assert call(agent.repeat_claim_id, agent, ctx) is None
    assert "C, L, M, 2, 0, 2, 6, 7, 7, 7, 3" in said[0]


def test_upload_link_needs_identity_then_targets_the_open_claim(backend):
    agent = ClaimsAssistant(backend)
    data, ctx, _ = make_ctx()
    with pytest.raises(ToolError):
        call(agent.share_upload_link, agent, ctx)
    data.verified, data.policy_number = True, "HP-10023457"
    out = call(agent.share_upload_link, agent, ctx)
    assert "CLM-2026-0027" in out and "texted" in out  # "do not say it was texted"
    link = backend.upload_links()[0]
    assert link["claim_id"] == "CLM-2026-0027" and link["call_id"] == data.call_id
    backend.add_document(link["token"], "ds.pdf", "discharge_summary", 10, ".pdf")
    status = call(agent.check_claim_status, agent, ctx)
    assert "documents received from the caller: discharge summary" in status
    data2, ctx2, _ = make_ctx()
    data2.verified, data2.policy_number = True, "HP-10023458"  # Arjun: no claims
    with pytest.raises(ToolError):
        call(agent.share_upload_link, agent, ctx2)
