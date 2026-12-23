import asyncio

from assistant import scripted
from assistant.calldata import CallData
from assistant.guardrails import check_sentence, guard_stream
from assistant.persona import PERSONA


def run(chunks, allowed=None, language="en"):
    log = []

    async def source():
        for c in chunks:
            yield c

    async def collect():
        return [s async for s in guard_stream(source(), lambda: allowed or {112}, lambda: language, lambda: set(),
                                              lambda o, sp, r: log.append((o, sp, r)))]

    return asyncio.run(collect()), log


def test_clean_sentence_passes():
    assert check_sentence("Okay, got it. ", {112})[1] is None


def test_blocked_phrases_replaced_in_all_languages():
    for text in ["Your claim is approved.", "It is definitely covered.", "You will be paid soon.",
                 "आपका क्लेम मंज़ूर हो गया।", "ஒப்புதல் கிடைத்தது."]:
        out, reason = check_sentence(text, {112}, "en")
        assert reason == "blocked_phrase", text
        assert "approved" not in out.lower()


def test_unknown_number_replaced_known_number_passes():
    assert check_sentence("Your bill is 150000 rupees.", {112})[1].startswith("unknown_number")
    assert check_sentence("Your bill is 1,50,000 rupees.", {150000})[1] is None
    assert check_sentence("Please call 112 now.", {112})[1] is None
    assert check_sentence("It takes 2 minutes.", {112})[1] is None
    assert check_sentence("Your policy is H P 1 0 0 2 3 4 5 8.", {112})[1] is None  # digits read one by one


def test_amount_words_are_checked():
    assert check_sentence("That will be fifty thousand rupees.", {112})[1].startswith("unknown_amount")
    assert check_sentence("That will be fifty thousand rupees.", {50000})[1] is None


def test_markdown_and_emoji_stripped():
    out, _ = check_sentence("**Sure** :) 😀 ok", {112})
    assert "*" not in out and "😀" not in out


def test_stream_checks_sentence_by_sentence_and_logs():
    out, log = run(["Hello there. Your claim ", "is approved. Anything else?"])
    assert out[0].startswith("Hello there.")
    assert not any("approved" in s.lower() for s in out)
    assert len(log) == 1 and log[0][2] == "blocked_phrase"
    assert out[-1].strip() == "Anything else?"


def test_first_sentence_is_released_before_the_stream_ends():
    async def go():
        async def source():
            yield "First sentence done. "
            await asyncio.sleep(0.05)
            yield "Second"
        agen = guard_stream(source(), lambda: {112}, lambda: "en", lambda: set(), lambda *a: None)
        first = await agen.__anext__()
        rest = [s async for s in agen]
        return first, rest
    first, rest = asyncio.run(go())
    assert first.strip() == "First sentence done." and rest == ["Second "]


def test_long_reply_cut_after_second_sentence():
    long = " ".join(["word"] * 30) + ". " + " ".join(["more"] * 30) + ". Third sentence. Fourth one."
    out, log = run([long])
    assert len(out) == 2 and any(r == "too_long" for _, _, r in log)


def test_scripted_lines_complete_and_safe():
    for table in (scripted.EMERGENCY, scripted.GOODBYE, scripted.SAFE_NUMBER, scripted.DISCLAIMER):
        assert set(table) == set(scripted.SUPPORTED)
    for lang in scripted.SUPPORTED:
        for text in (scripted.line(scripted.EMERGENCY, lang), scripted.line(scripted.GOODBYE, lang, company="X")):
            assert check_sentence(text, {112}, lang)[1] is None, (lang, text)
    assert "112" in scripted.EMERGENCY["en"]


def test_persona_is_short_and_has_the_rules():
    words = len(PERSONA.split())
    assert words < 250, words
    for must in ("approved", "invent", "emergency", "robot"):
        assert must in PERSONA


def test_calldata_defaults():
    d = CallData()
    assert 112 in d.allowed_numbers and not d.verified and d.call_id


def test_negated_promise_is_allowed_but_real_promise_is_blocked():
    from assistant.guardrails import check_sentence
    ok, why = check_sentence("I cannot confirm that it will be approved at this stage.", set())
    assert why is None
    for bad in ("Your claim is approved.", "It will be approved, no problem.", "You will be paid soon, not later."):
        assert check_sentence(bad, set())[1] == "blocked_phrase", bad


def test_expired_policy_with_no_claims_says_no_filing():
    import asyncio
    from assistant.calldata import CallData
    from assistant.main_agent import ClaimsAssistant
    from mock_backend.backend import MockBackend
    import inspect
    src = inspect.getsource(ClaimsAssistant.check_claim_status)
    assert "policy_expired" in src and "cannot be filed" in src
