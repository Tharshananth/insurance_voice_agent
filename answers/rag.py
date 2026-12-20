"""Small RAG over docs/policy_wording.md and docs/faq.md.

Keyword retrieval (no extra services) -> the LLM phrases a SHORT answer ONLY from the retrieved passages ->
code checks it (hard rule 1 exception): no blocked words, every digit string must appear in the passages,
no markdown, length limit. If anything fails, the caller is offered a callback instead of a guess.
"""

import math
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from brain.extractor import LLMCall
from brain.languages import LANGUAGES
from brain.numbers import to_ascii_digits
from brain.safety import clean_for_voice, contains_blocked

DOCS = Path(__file__).resolve().parent.parent / "docs"

NO_ANSWER = "NO_ANSWER"
MIN_SCORE = 2.0  # below this, retrieval found nothing relevant
MAX_ANSWER_CHARS = 450

_STOP = set("""a an the is are was were be to of in on for and or if it my i me you your do does did can could
would should what which who how when where why this that there with as at by from about not no yes any have has had
please tell kya hai hain ka ki ke ko se mein me kaise kab kitna aap""".split())

DISCLAIMER = {
    "en": "The final decision is made when the claim is assessed.",
    "hi": "Aakhri faisla claim ki jaanch ke samay hota hai.",
    "ta": "இறுதி முடிவு கிளைம் மதிப்பிடப்படும் போது எடுக்கப்படும்.",
}


@dataclass(frozen=True)
class Passage:
    source: str  # "policy 3.5" | "faq FAQ-03"
    text: str


@dataclass(frozen=True)
class Answer:
    text: str = ""
    ok: bool = False
    reason: str = ""  # why not ok: no_passages | llm_failed | no_answer | blocked | bad_number | too_long
    sources: tuple = ()


def _tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", (text or "").lower()) if t not in _STOP and len(t) > 1]


@lru_cache(maxsize=1)
def load_passages(docs_dir: str = str(DOCS)) -> tuple[Passage, ...]:
    out: list[Passage] = []
    policy = (Path(docs_dir) / "policy_wording.md").read_text(encoding="utf-8")
    heading, buf, label = "", [], ""

    def flush() -> None:
        if buf and label:
            out.append(Passage(f"policy {label}", f"{heading}. " + " ".join(buf)))

    for line in policy.splitlines():
        h = re.match(r"#{2,3}\s+(.*)", line)
        clause = re.match(r"(\d+\.\d+)\s+(.*)", line)
        if h:
            flush()
            buf, label = [], ""
            heading = re.sub(r"^\d+(\.\d+)?\.?\s*", "", h.group(1)).strip()
            sub = re.match(r"(\d+\.\d+)", h.group(1))
            if sub:
                label = sub.group(1)
        elif clause:
            flush()
            label, buf = clause.group(1), [clause.group(2)]
        elif line.strip() and not line.startswith(("|", ">", "---")):
            buf.append(line.strip("-• ").strip())
    flush()

    faq = (Path(docs_dir) / "faq.md").read_text(encoding="utf-8")
    for block in re.split(r"\n(?=## FAQ-)", faq):
        m = re.match(r"## (FAQ-\d{2}) (.+)", block)
        en = re.search(r"\*\*EN:\*\*\s*(.+)", block)
        if m and en:
            out.append(Passage(f"faq {m.group(1)}", f"{m.group(2)}. {en.group(1)}"))
    return tuple(out)


def retrieve(query: str, k: int = 3, passages: tuple[Passage, ...] | None = None) -> list[tuple[float, Passage]]:
    """BM25-lite keyword ranking. Returns [(score, passage)] best first, only those above MIN_SCORE."""
    passages = passages or load_passages()
    q = _tokens(query)
    if not q:
        return []
    docs = [_tokens(p.text) for p in passages]
    n = len(docs)
    avg = sum(len(d) for d in docs) / n
    df: dict[str, int] = {}
    for d in docs:
        for t in set(d):
            df[t] = df.get(t, 0) + 1
    scored = []
    for p, d in zip(passages, docs):
        score = 0.0
        for t in set(q):
            tf = d.count(t)
            if tf:
                idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
                score += idf * (tf * 2.2) / (tf + 1.2 * (0.25 + 0.75 * len(d) / avg))
        if score > 0:
            scored.append((score, p))
    scored.sort(key=lambda x: -x[0])
    return [(s, p) for s, p in scored[:k] if s >= MIN_SCORE]


def _digit_strings(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:[.,]\d+)*", to_ascii_digits(text).replace(",", "")))


def check_answer(text: str, passages: list[Passage]) -> tuple[bool, str]:
    """Code check of an LLM-phrased answer. Returns (ok, reason_if_not)."""
    if not text or NO_ANSWER in text:
        return False, "no_answer"
    if contains_blocked(text):
        return False, "blocked"
    if len(text) > MAX_ANSWER_CHARS:
        return False, "too_long"
    allowed = set()
    for p in passages:
        allowed |= _digit_strings(p.text)
    if _digit_strings(text) - allowed:
        return False, "bad_number"
    return True, ""


def _language_name(code: str) -> str:
    return LANGUAGES[code].name if code in LANGUAGES else "English"


async def to_english_query(llm_call: LLMCall, question: str) -> str:
    """Retrieval works on the English docs, so a non-English question is first turned into English keywords."""
    if question.isascii():
        return question
    try:
        out = await llm_call(
            "Translate the caller's question about health insurance into a short English search query. "
            "Reply with the English words only.",
            question,
        )
    except Exception:
        return ""
    return out.strip()


async def answer_question(llm_call: LLMCall, question: str, language: str) -> Answer:
    english = await to_english_query(llm_call, question)
    hits = retrieve(english)
    if not hits:
        return Answer(reason="no_passages")
    passages = [p for _, p in hits]
    context = "\n".join(f"[{p.source}] {p.text}" for p in passages)
    system = (
        "You are a health insurance phone assistant. Answer the caller's question using ONLY the passages below. "
        f"Reply in {_language_name(language)}, in one or two short sentences, plain words, no lists, no markdown, "
        "no emojis. Write numbers as digits exactly as in the passages. Never say a claim is approved or "
        "promise any payout or amount. If the passages do not answer the question, reply exactly "
        f"{NO_ANSWER}.\n\nPassages:\n{context}"
    )
    try:
        raw = await llm_call(system, question)
    except Exception:
        return Answer(reason="llm_failed")
    text = clean_for_voice(raw)
    ok, why = check_answer(text, passages)
    if not ok:
        return Answer(reason=why, sources=tuple(p.source for p in passages))
    if any(p.source.startswith("policy") for p in passages):
        text = f"{text} {DISCLAIMER.get(language, DISCLAIMER['en'])}"
    return Answer(text=text, ok=True, sources=tuple(p.source for p in passages))
