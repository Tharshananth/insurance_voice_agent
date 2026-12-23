"""Output guardrails (CLAUDE.md 4.3): checked sentence by sentence, before TTS.

Only the current sentence is buffered, never the whole reply, so the first audio is not delayed.
"""

import re
from collections.abc import AsyncIterable, Callable

from core.numbers import parse_amount
from core.safety import clean_for_voice, contains_blocked

from .scripted import SAFE_ACTION, SAFE_BLOCKED, SAFE_NUMBER, line

# Blocked on top of core.safety.BLOCKED (v2 list)
EXTRA_BLOCKED = ("definitely covered", "will be paid", "पक्का मिलेगा", "पैसे मिलेंगे", "பணம் கிடைக்கும்")
MAX_WORDS = 40
_SENTENCE_END = re.compile(r"(?<=[.!?।])\s+|(?<=[.!?।])$")
_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
_AMOUNT_WORDS = re.compile(r"lakh|lac|crore|thousand|hazaar|hazar|हज़ार|हजार|लाख|करोड़|ஆயிரம்|லட்சம்|கோடி", re.I)
# English only: a negation (not / cannot / can't / unable / never / no) shortly before the promise word, no comma between
_NEGATED_PROMISE = re.compile(
    r"\b(?:not|cannot|can't|cant|unable to|never|no)\b[^,.;]{0,40}?\b(?:approved|guaranteed|sanctioned|"
    r"definitely covered|will be paid)\b", re.I)
SMALL = 10  # small counts like "2 minutes", "first", digits of an ID read one by one


# Sentences that CLAIM an action was done. Each is allowed only if a matching tool ran in this call
# (CallData.actions_done). "never" = no tool can do it yet, so the claim is always false.
_CB = r"(?:callback|call back|call-back|ticket|complaint|कॉलबैक|कॉल बैक|கால்பேக்|டிக்கெட்)"
ACTION_CLAIMS: list[tuple[re.Pattern, str]] = [
    (re.compile(p, re.I), need) for p, need in [
        # callback / ticket
        (rf"\b(?:arranged|booked|scheduled|registered|created|raised|logged|set up|organi[sz]ed)\b.{{0,40}}{_CB}", "callback"),
        (rf"{_CB}.{{0,30}}\b(?:has|have|is|was) (?:been )?(?:arranged|booked|scheduled|registered|created|raised|set up)", "callback"),
        (rf"{_CB}.{{0,30}}(?:arrange|book|schedule) (?:kar|कर) (?:diya|di|दिया|दी|liya|लिया)", "callback"),
        (rf"{_CB}.{{0,30}}(?:कर दिया|कर दी|करवा दिया|करवा दी|ஏற்பாடு செய்துவிட்டேன்|ஏற்பாடு செய்தேன்)", "callback"),
        # calls, alerts, contacts
        (r"\bI(?:'ve| have|’ve)? (?:just )?(?:called|alerted|contacted|notified|dispatched|phoned|informed)\b", "never"),
        (r"\b(?:ambulance|emergency services|police|doctor)\b.{0,30}\b(?:has|have|is|been|are) (?:been )?(?:called|alerted|dispatched|notified|on (?:the|its) way)", "never"),
        (r"\balerted (?:the )?(?:emergency|ambulance|police|hospital)", "never"),
        (r"maine (?:call|phone|fon|फोन|कॉल) (?:kar|कर) (?:diya|di|दिया|दी)|मैंने (?:कॉल|फोन|फ़ोन) कर दिया", "never"),
        (r"நான் (?:அழைத்துவிட்டேன்|அழைத்தேன்|தொடர்பு கொண்டுவிட்டேன்|தகவல் கொடுத்துவிட்டேன்)", "never"),
        # sent
        (r"\bI(?:'ve| have|’ve)? (?:just )?(?:sent|emailed|texted|messaged|whatsapped|mailed)\b", "message_sent"),
        (r"\b(?:sms|email|message|link|details) (?:has|have|was|were) (?:been )?sent\b", "message_sent"),
        (r"maine (?:bhej|bhej) (?:diya|di)|मैंने भेज दिया|भेज दिया है|bhej diya", "message_sent"),
        (r"அனுப்பிவிட்டேன்|அனுப்பினேன்|அனுப்பியுள்ளேன்", "message_sent"),
        # transfer
        (r"\bI(?:'ve| have|’ve)? (?:just )?(?:transferred|connected|forwarded) you\b|\b(?:transferring|connecting|putting) you\b|\bI(?:'ll| will) (?:transfer|connect|put) you\b", "transfer"),
        (r"transfer (?:kar|कर) (?:diya|raha|rahi)|ट्रांसफर कर दिया|मैं आपको .{0,20}(?:ट्रांसफर|कनेक्ट) कर", "transfer"),
        (r"இணைக்கிறேன்|மாற்றுகிறேன்", "transfer"),
        # booked
        (r"\bI(?:'ve| have|’ve)? (?:just )?booked\b|book (?:kar|कर) (?:diya|di)|बुक कर दिया", "never"),
        # claim filed / registered / approved-like actions
        (r"\b(?:I(?:'ve| have|’ve)? (?:just )?(?:filed|submitted|lodged|registered)) (?:your|the|a) claim|claim (?:has been|is|was) (?:filed|registered|submitted|lodged)", "claim_filed"),
        (r"क्लेम (?:दर्ज|फाइल|रजिस्टर) कर दिया|claim (?:file|register|submit) kar diya|க்ளெய்ம் (?:பதிவு|தாக்கல்) செய்துவிட்டேன்", "claim_filed"),
    ]
]


def false_action_claim(text: str, actions_done: set) -> str | None:
    """The action named in the sentence if it claims something no tool did in this call, else None."""
    for pattern, need in ACTION_CLAIMS:
        if pattern.search(text):
            if need == "callback":
                if actions_done & {"callback", "ticket"}:
                    continue
            elif need in actions_done:
                continue
            return need
    return None


def _numbers_in(sentence: str) -> list[int]:
    out = []
    for m in _NUMBER.findall(sentence):
        try:
            out.append(int(float(m.replace(",", ""))))
        except ValueError:
            continue
    return out


def check_sentence(sentence: str, allowed: set[int], language: str = "en",
                   actions_done: set | None = None) -> tuple[str, str | None]:
    """Returns (text to speak, reason it was replaced or None)."""
    text = clean_for_voice(sentence)
    if not text:
        return "", None
    low = text.lower()
    unnegated = _NEGATED_PROMISE.sub("", text)  # "I cannot confirm it will be approved" is a safe sentence
    if contains_blocked(unnegated) or any(p.lower() in unnegated.lower() for p in EXTRA_BLOCKED):
        return line(SAFE_BLOCKED, language), "blocked_phrase"
    claimed = false_action_claim(text, actions_done or set())
    if claimed:
        return line(SAFE_ACTION, language), f"false_action:{claimed}"
    for n in _numbers_in(text):
        if n > SMALL and n not in allowed:
            return line(SAFE_NUMBER, language), f"unknown_number:{n}"
    if _AMOUNT_WORDS.search(text):
        value = parse_amount(text)
        if value and value > SMALL and value not in allowed:
            return line(SAFE_NUMBER, language), f"unknown_amount:{value}"
    return text, None


async def guard_stream(
    chunks: AsyncIterable[str],
    allowed: Callable[[], set[int]],
    language: Callable[[], str],
    actions_done: Callable[[], set],
    on_replace: Callable[[str, str, str], None],
) -> AsyncIterable[str]:
    """Yield the checked text sentence by sentence. on_replace(original, spoken, reason) logs every change."""
    buffer, sentences, words = "", 0, 0

    def process(sentence: str):
        nonlocal sentences, words
        if not sentence.strip():
            return None
        if sentences >= 2 and words > MAX_WORDS:  # too long: cut after the second sentence
            on_replace(sentence, "", "too_long")
            return None
        spoken, reason = check_sentence(sentence, allowed(), language(), actions_done())
        if reason:
            on_replace(sentence, spoken, reason)
        if not spoken:
            return None
        sentences += 1
        words += len(spoken.split())
        return spoken + " "

    async for chunk in chunks:
        buffer += chunk
        parts = _SENTENCE_END.split(buffer)
        buffer = parts.pop()  # the unfinished sentence stays buffered
        for part in parts:
            out = process(part)
            if out:
                yield out
    out = process(buffer)
    if out:
        yield out
