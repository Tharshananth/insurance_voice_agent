"""One shared list of words the agent must never say (hard rule 7), used by tests and by the RAG answer check."""

import re

BLOCKED = (
    "approved", "approve your", "sanctioned", "guaranteed", "you will get", "you will receive", "will be paid",
    "we will pay", "definitely covered", "certainly covered", "is covered for sure",
    "मंज़ूर", "मंजूर", "स्वीकृत", "ஒப்புதல்", "అనుమతి ఇచ్చాం", "ಮಂಜೂರು", "അംഗീകരിച്ചു", "অনুমোদিত",
    "मंजूर झाला", "મંજૂર", "ਮਨਜ਼ੂਰ",
)


def contains_blocked(text: str) -> str | None:
    """The first blocked phrase found, or None."""
    low = (text or "").lower()
    for word in BLOCKED:
        if word.lower() in low:
            return word
    return None


_MARKDOWN = re.compile(r"[*#_`>|~]|^\s*[-•]\s+", re.MULTILINE)
_EMOJI = re.compile("[\U0001F300-\U0001FAFF\U00002600-\U000027BF]")


def clean_for_voice(text: str) -> str:
    """No markdown, emojis or list marks in anything that is spoken."""
    text = _EMOJI.sub("", _MARKDOWN.sub("", text or ""))
    return re.sub(r"\s+", " ", text).strip()
