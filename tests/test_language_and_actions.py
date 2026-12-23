import asyncio
from types import SimpleNamespace

import pytest
from livekit.agents import llm

from assistant import scripted
from assistant.calldata import CallData
from assistant.guardrails import check_sentence, false_action_claim, guard_stream
from assistant.main_agent import ClaimsAssistant
from core.languages import classify_turn


# ---- A: language of the caller's last utterance -----------------------------------------------------

@pytest.mark.parametrize("text,tag,previous,expected", [
    ("What is the status of my claim?", "en-IN", "en", "en"),
    ("Is cataract covered in my plan?", "en-IN", "hi", "en"),
    ("मेरे क्लेम का स्टेटस क्या है?", "hi-IN", "en", "hi"),
    ("mera claim ka status kya hai", "hi-IN", "en", "hi"),
    ("mera claim status kya hai, can you tell me please", "en-IN", "en", "mixed"),
    ("என் கிளெய்ம் பற்றி பேசணும்", "ta-IN", "en", "ta"),
    ("yes", "en-IN", "ta", "ta"),            # very short: keep the language of the conversation
    ("ok", "en-IN", "hi", "hi"),
    ("Tamil.", "en-IN", "en", "ta"),         # a request by name
    ("please speak in English", "en-IN", "ta", "en"),
    ("व्हाट इज़ माय प्लान स्टेटस", "hi-IN", "hi", "en"),  # English written in Devanagari
    ("", None, "ta", "ta"),
])
def test_classify_turn(text, tag, previous, expected):
    assert classify_turn(text, tag, previous) == expected


def make_assistant(monkeypatch, tmp_path):
    """A ClaimsAssistant wired to a fake session, so the hook can run without audio or an LLM."""
    updates = []
    fake_tts = SimpleNamespace(update_options=lambda **kw: updates.append(kw))
    data = CallData()
    session = SimpleNamespace(userdata=data, tts=fake_tts)
    monkeypatch.setattr(ClaimsAssistant, "session", property(lambda self: session))
    return ClaimsAssistant(), data, updates


def run_hook(agent, text):
    ctx = llm.ChatContext.empty()
    msg = llm.ChatMessage(role="user", content=[text])
    asyncio.run(agent.on_user_turn_completed(ctx, msg))
    return [m.text_content for m in ctx.items if getattr(m, "role", "") == "system"]


def test_english_question_gets_english_instruction_and_voice(monkeypatch, tmp_path):
    agent, data, updates = make_assistant(monkeypatch, tmp_path)
    data.stt_tag = "en-IN"
    assert run_hook(agent, "What documents do I need for a claim?") == ["Reply in English."]
    assert data.language == "en" and updates == []  # voice already English


def test_hindi_question_switches_voice_and_instruction(monkeypatch, tmp_path):
    agent, data, updates = make_assistant(monkeypatch, tmp_path)
    data.stt_tag = "hi-IN"
    out = run_hook(agent, "मेरे क्लेम के लिए कौन से दस्तावेज़ चाहिए?")
    assert "Hindi" in out[0] and data.language == "hi"
    assert updates == [{"target_language_code": "hi-IN"}]
    data.stt_tag = "en-IN"
    assert run_hook(agent, "Thanks, and how long does it take?") == ["Reply in English."]
    assert updates[-1] == {"target_language_code": "en-IN"}  # follows the caller back to English


def test_hinglish_and_tamil_instructions(monkeypatch, tmp_path):
    agent, data, updates = make_assistant(monkeypatch, tmp_path)
    data.stt_tag = "en-IN"
    assert "Hinglish" in run_hook(agent, "mera claim status kya hai, can you tell me please")[0]
    assert data.language == "mixed" and data.voice_language == "hi"
    data.stt_tag = "ta-IN"
    assert "Tamil" in run_hook(agent, "என் கிளெய்ம் பற்றி பேசணும்")[0]
    assert updates[-1] == {"target_language_code": "ta-IN"}


def test_instruction_exists_for_every_language():
    assert set(scripted.REPLY_INSTRUCTION) == {"en", "hi", "ta", "mixed"}


# ---- B: false action claims ------------------------------------------------------------------------------

BLOCKED_CLAIMS = [
    "I've called the ambulance for you.",
    "I have alerted emergency services right away.",
    "I’ve alerted the hospital.",
    "I've booked your appointment.",
    "I've sent you an SMS with the details.",
    "I have emailed the documents.",
    "I've transferred you to a specialist.",
    "I'll transfer you to our team now.",
    "I have arranged a callback for you.",
    "A callback has been arranged.",
    "I've filed your claim.",
    "Your claim has been registered.",
    "मैंने कॉल कर दिया है।",
    "maine call kar diya",
    "मैंने भेज दिया है।",
    "maine bhej diya hai",
    "कॉलबैक अरेंज कर दिया है।",
    "நான் அழைத்துவிட்டேன்.",
    "நான் அனுப்பிவிட்டேன்.",
]

ALLOWED = [
    "Please call 112 or go to the nearest hospital.",
    "I can arrange a callback if you like.",
    "Would you like me to arrange a callback?",
    "How can I help you today?",
    "I am sorry to hear that.",
    "Our team will contact you after the claim is assessed.",
    "You can send the documents through the app.",
    "आप 112 पर कॉल करें।",
    "நீங்கள் 112 ஐ அழைக்கவும்.",
]


@pytest.mark.parametrize("text", BLOCKED_CLAIMS)
def test_false_action_claims_are_replaced(text):
    out, reason = check_sentence(text, {112}, "en", set())
    assert reason and reason.startswith("false_action"), text
    assert out == scripted.SAFE_ACTION["en"]


@pytest.mark.parametrize("text", ALLOWED)
def test_honest_sentences_pass(text):
    assert check_sentence(text, {112}, "en", set())[1] is None, text


def test_callback_claims_are_allowed_after_the_tool_ran():
    for text in ["I have arranged a callback for you.", "A callback has been arranged.", "कॉलबैक अरेंज कर दिया है।"]:
        assert check_sentence(text, {112}, "en", {"callback", "ticket"})[1] is None, text
    # ...but a callback does not make other claims true
    assert false_action_claim("I've called the ambulance.", {"callback", "ticket"}) == "never"
    assert false_action_claim("I've sent you an SMS.", {"callback"}) == "message_sent"
    assert false_action_claim("I've sent you an SMS.", {"message_sent"}) is None


def test_replacement_is_in_the_callers_language_and_logged():
    assert check_sentence("मैंने कॉल कर दिया है।", {112}, "hi", set())[0] == scripted.SAFE_ACTION["hi"]
    assert check_sentence("நான் அழைத்துவிட்டேன்.", {112}, "ta", set())[0] == scripted.SAFE_ACTION["ta"]
    assert check_sentence("I've called them.", {112}, "mixed", set())[0] == scripted.SAFE_ACTION["hi"]
    log = []

    async def source():
        yield "Stay calm. I have alerted emergency services right away. Is the patient awake?"

    async def collect():
        return [s async for s in guard_stream(source(), lambda: {112}, lambda: "en", lambda: set(),
                                              lambda o, sp, r: log.append((o, sp, r)))]

    out = asyncio.run(collect())
    assert not any("alerted" in s for s in out) and len(out) == 3
    assert log[0][2] == "false_action:never"


def test_tools_fill_actions_done(monkeypatch, tmp_path):
    from mock_backend import MockBackend
    import shutil
    shutil.copy("data/customers.json", tmp_path / "customers.json")
    agent = ClaimsAssistant(MockBackend(tmp_path))
    data = CallData()
    data.last_user_text = "I want to talk to a human"
    ctx = SimpleNamespace(userdata=data, session=SimpleNamespace(say=lambda *a, **k: None))
    asyncio.run(agent.request_human._func(agent, ctx, "wants a human")) if hasattr(agent.request_human, "_func") else None
    if not data.actions_done:  # the decorated tool is callable in this version
        asyncio.run(agent.request_human(ctx, "wants a human"))
    assert {"callback", "ticket"} <= data.actions_done and data.tickets


@pytest.mark.parametrize("text,tag,previous,expected", [
    ("And client status hai na?", "en-IN", "en", "en"),   # one stray Hindi word from a Tamil caller
    ("And client status hai na?", "en-IN", "ta", "en"),
    ("mera claim status kya hai", "en-IN", "en", "hi"),  # real Hinglish still works
])
def test_one_stray_hindi_word_does_not_switch_to_hindi(text, tag, previous, expected):
    assert classify_turn(text, tag, previous) == expected


def test_scripted_tools_speak_once_and_return_no_text(tmp_path):
    """Emergency and goodbye are fully scripted: the tool returns None so the LLM adds no second reply."""
    import shutil
    from mock_backend import MockBackend
    shutil.copy("data/customers.json", tmp_path / "customers.json")
    agent = ClaimsAssistant(MockBackend(tmp_path))
    data, said = CallData(), []
    session = SimpleNamespace(say=lambda text, **k: said.append(text), shutdown=lambda **k: None)
    ctx = SimpleNamespace(userdata=data, session=session)

    def call(tool, *args):
        fn = getattr(tool, "_func", None)
        return asyncio.run(fn(agent, ctx, *args) if fn else tool(ctx, *args))

    assert call(agent.report_emergency) is None
    assert call(agent.end_call, "caller said bye") is None
    assert len(said) == 2 and "112" in said[0]
    assert {"emergency_line", "goodbye"} <= data.actions_done


@pytest.mark.parametrize("text", [
    "Eda claim status enna?", "Ippothikku illai.", "Unnala Tamil-la pesa mudiyuma?",
    "Okay, ennoda policy number HP one zero zero two three four five seven",
])
def test_roman_letter_tamil_gets_a_tamil_reply(text):
    assert classify_turn(text, "en-IN", "en") == "ta"


def test_roman_tamil_words_do_not_break_english_or_hinglish():
    assert classify_turn("What documents do I need for a claim?", "en-IN", "en") == "en"
    assert classify_turn("mera claim status kya hai", "en-IN", "en") == "hi"
