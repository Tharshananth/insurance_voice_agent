"""The 16 scripted FAQ answers (docs/faq.md), English and Hindi. Other languages are phrased by the RAG path
from the English text (checked by code), see answers/rag.py."""

import re
from functools import lru_cache
from pathlib import Path

FAQ_FILE = Path(__file__).resolve().parent.parent / "docs" / "faq.md"

# FAQ-06 (is my hospital in the network?) is answered by code from the hospital list, not from text.
CODE_ANSWERED = {"FAQ-06"}


@lru_cache(maxsize=1)
def load_faq(path: str = str(FAQ_FILE)) -> dict[str, dict]:
    text = Path(path).read_text(encoding="utf-8")
    faqs: dict[str, dict] = {}
    for block in re.split(r"\n(?=## FAQ-)", text):
        m = re.match(r"## (FAQ-\d{2}) (.+)", block)
        if not m:
            continue
        en = re.search(r"\*\*EN:\*\*\s*(.+)", block)
        hi = re.search(r"\*\*HI:\*\*\s*(.+)", block)
        faqs[m.group(1)] = {
            "title": m.group(2).strip(),
            "en": en.group(1).strip() if en else "",
            "hi": hi.group(1).strip() if hi else "",
        }
    return faqs


def faq_answer(faq_id: str, language: str) -> str | None:
    """Scripted answer text for English or Hindi. None for other languages (RAG phrases those)."""
    entry = load_faq().get(faq_id)
    if not entry:
        return None
    if language == "hi" and entry["hi"]:
        return entry["hi"]
    if language == "en":
        return entry["en"]
    return None


def faq_english(faq_id: str) -> str | None:
    entry = load_faq().get(faq_id)
    return entry["en"] if entry else None
