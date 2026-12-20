"""LLM extractor: caller's words -> fixed JSON (CLAUDE.md 4a). The LLM never decides what happens next and
never writes a reply here. Slot values are the caller's RAW words; code converts them (numbers.py, validators.py).

The LLM is called only when the rule-based parsers in validators.py could not understand the turn.
"""

import json
import re
from dataclasses import dataclass, field
from typing import Awaitable, Callable

LLMCall = Callable[[str, str], Awaitable[str]]  # (system_prompt, user_text) -> raw model text

MIN_CONFIDENCE = 0.6

REASONS = ("file_claim", "claim_status", "policy_question", "general_question", "complaint", "other")
INTENTS = (*REASONS, "give_info", "yes", "no", "repeat", "correction", "dont_know", "goodbye")
FAQ_IDS = tuple(f"FAQ-{i:02d}" for i in range(1, 17))
CORRECTION_FIELDS = ("policy_number", "dob", "member", "incident", "incident_date", "hospital", "bill_amount",
                     "documents")

# Which slots the LLM is asked for in each state (and nothing else).
STATE_SLOTS: dict[str, tuple[str, ...]] = {
    "CALL_REASON": (),
    "IDENTITY_POLICY_NUMBER": ("policy_number",),
    "IDENTITY_DOB": ("dob",),
    "IDENTITY_MEMBER": ("member",),
    "INCIDENT": ("incident_description", "incident_date"),
    "HOSPITAL": ("hospital_name", "hospital_city"),
    "BILL_AMOUNT": ("bill_amount",),
    "MORE_BILLS": (),
    "DOCUMENTS": ("documents",),
    "CONFIRM": (),
    "CORRECTION_FIELD": (),
    "ANYTHING_ELSE": (),
    "GENERAL_QUESTION": (),
    "POLICY_QUESTION": (),
    "NETWORK_CHECK": ("hospital_name", "hospital_city"),
    "COMPLAINT_TEXT": (),
    "OFFER_CALLBACK": (),
}


@dataclass(frozen=True)
class Extraction:
    intent: str = "other"
    slots: dict = field(default_factory=dict)  # raw words, e.g. {"bill_amount": "dedh lakh"}
    faq_topic: str = "none"
    correction_field: str = "none"
    confidence: float = 0.0
    language: str = ""

    @property
    def understood(self) -> bool:
        return self.confidence >= MIN_CONFIDENCE

    def slot(self, name: str) -> str:
        return str(self.slots.get(name, "") or "").strip() if self.understood else ""


def build_prompt(state_name: str) -> str:
    slots = STATE_SLOTS.get(state_name, ())
    slot_text = ", ".join(slots) if slots else "(none)"
    return f"""You turn a phone caller's words into JSON for a health-insurance claims assistant. The caller may speak
English, Hindi, Tamil or another Indian language, or a mix. You never answer the caller and never decide what happens next.
Reply with ONE JSON object and nothing else (no markdown, no explanation):
{{"intent": one of {list(INTENTS)},
 "slots": {{{', '.join(f'"{s}": "..."' for s in slots)}}},
 "faq_topic": one of {list(FAQ_IDS) + ['none']},
 "correction_field": one of {list(CORRECTION_FIELDS) + ['none']},
 "confidence": number from 0 to 1,
 "language": "hi" | "en" | "ta" | "mixed" | another language code}}
Rules:
- Current step asks for these slots only: {slot_text}. Leave a slot out if the caller did not say it.
- A slot value is the caller's EXACT words for it, copied as spoken. Never convert numbers or dates.
- "intent" is one of file_claim, claim_status, policy_question, general_question, complaint when the caller states why
  they are calling; yes / no for agreement or refusal; correction when they say something is wrong and name it.
- Use faq_topic only for general questions about how claims work. Otherwise "none".
- If you are unsure, lower the confidence.
Examples:
Caller: "Mera bill dedh lakh ka tha, Apollo Hyderabad mein" (step: BILL_AMOUNT)
{{"intent":"give_info","slots":{{"bill_amount":"dedh lakh"}},"faq_topic":"none","correction_field":"none","confidence":0.9,"language":"hi"}}
Caller: "I want to know what happens if my claim is late" (step: CALL_REASON)
{{"intent":"general_question","slots":{{}},"faq_topic":"FAQ-04","correction_field":"none","confidence":0.8,"language":"en"}}
Caller: "No, the amount is wrong" (step: CONFIRM)
{{"intent":"correction","slots":{{}},"faq_topic":"none","correction_field":"bill_amount","confidence":0.9,"language":"en"}}
Caller: "umm I am not sure" (step: HOSPITAL)
{{"intent":"dont_know","slots":{{}},"faq_topic":"none","correction_field":"none","confidence":0.7,"language":"en"}}"""


def _first_json_object(raw: str) -> str | None:
    """Pull the first {...} out of the model text (it may add fences or thinking text)."""
    raw = re.sub(r"<think>.*?</think>", "", raw or "", flags=re.DOTALL)
    start = raw.find("{")
    if start < 0:
        return None
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(raw)):
        ch = raw[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return raw[start : i + 1]
    return None


def parse_llm_json(raw: str, state_name: str = "") -> Extraction | None:
    """Validate the model's JSON against the fixed schema. None = invalid = treat as not understood."""
    blob = _first_json_object(raw)
    if not blob:
        return None
    try:
        data = json.loads(blob)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    intent = data.get("intent")
    if intent not in INTENTS:
        return None
    slots = data.get("slots", {})
    if not isinstance(slots, dict):
        return None
    allowed = set(STATE_SLOTS.get(state_name, ())) if state_name else set(slots)
    clean_slots = {k: str(v) for k, v in slots.items() if k in allowed and v not in (None, "", [], {})}
    faq = data.get("faq_topic", "none")
    faq = faq if faq in FAQ_IDS else "none"
    fix = data.get("correction_field", "none")
    fix = fix if fix in CORRECTION_FIELDS else "none"
    try:
        confidence = float(data.get("confidence", 0))
    except (TypeError, ValueError):
        return None
    confidence = max(0.0, min(1.0, confidence))
    return Extraction(
        intent=intent,
        slots=clean_slots,
        faq_topic=faq,
        correction_field=fix,
        confidence=confidence,
        language=str(data.get("language", "")),
    )


async def llm_extract(llm_call: LLMCall, state_name: str, transcript: str) -> Extraction | None:
    """Ask the LLM. Returns None when it fails or returns invalid JSON (caller treats that as not understood)."""
    try:
        raw = await llm_call(build_prompt(state_name), f'Step: {state_name}\nCaller: "{transcript}"')
    except Exception:  # network, timeout, quota: never crash the call
        return None
    return parse_llm_json(raw, state_name)
