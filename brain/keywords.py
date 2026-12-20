"""Reason keywords in every supported language. Matching ignores which language was detected,
so a caller who mixes languages (or whose STT tag is wrong) is still understood.

STT spells English loan words differently each time ("claim" = க்ளைம் / கிளைம் ...), so each
language lists several spellings. Order matters: the first reason that matches wins.
Native-speaker review of these lists is welcome.
"""

REASON_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("complaint", (
        "complain", "complaint", "shikayat", "unhappy", "angry",
        "शिकायत", "तक्रार",  # hi, mr
        "புகார்", "முறையீடு",  # ta
        "ఫిర్యాదు",  # te
        "ದೂರು",  # kn
        "പരാതി",  # ml
        "অভিযোগ",  # bn
        "ફરિયાદ",  # gu
        "ਸ਼ਿਕਾਇਤ",  # pa
    )),
    ("claim_status", (
        "status", "kahan tak", "kya hua", "track",
        "स्टेटस", "स्थिति", "स्थिती",  # hi, mr
        "நிலை", "ஸ்டேட்டஸ்", "ஸ்டேடஸ்",  # ta
        "స్థితి", "స్టేటస్",  # te
        "ಸ್ಥಿತಿ", "ಸ್ಟೇಟಸ್",  # kn
        "നില", "സ്റ്റാറ്റസ്",  # ml
        "অবস্থা", "স্ট্যাটাস",  # bn
        "સ્થિતિ", "સ્ટેટસ",  # gu
        "ਸਥਿਤੀ", "ਸਟੇਟਸ",  # pa
    )),
    ("general_question", (
        "document", "a question", "some question", "general question", "janna chahta", "cashless", "network hospital", "upload", "timeline", "how long", "kitne din",
        "दस्तावेज", "डॉक्यूमेंट", "कैशलेस", "कॅशलेस", "कागदपत्र",  # hi, mr
        "ஆவண", "டாக்குமென்ட்", "கேஷ்லெஸ்", "கேஷ் லெஸ்",  # ta
        "పత్రాలు", "డాక్యుమెంట్", "క్యాష్‌లెస్", "క్యాష్ లెస్",  # te
        "ದಾಖಲೆ", "ಡಾಕ್ಯುಮೆಂಟ್", "ಕ್ಯಾಶ್‌ಲೆಸ್", "ಕ್ಯಾಶ್ ಲೆಸ್",  # kn
        "രേഖ", "ഡോക്യുമെന്റ്", "ക്യാഷ്‌ലെസ്", "ക്യാഷ് ലെസ്",  # ml
        "নথি", "ডকুমেন্ট", "ক্যাশলেস", "ক্যাশ লেস",  # bn
        "દસ્તાવેજ", "ડોક્યુમેન્ટ", "કેશલેસ",  # gu
        "ਦਸਤਾਵੇਜ਼", "ਡਾਕੂਮੈਂਟ", "ਕੈਸ਼ਲੈੱਸ", "ਕੈਸ਼ਲੈਸ",  # pa
    )),
    ("policy_question", (
        "policy", "cover", "coverage", "waiting period", "sum insured", "premium", "renew",
        "पॉलिसी", "पाॅलिसी", "कवर",  # hi, mr
        "பாலிசி", "பாலிஸி",  # ta
        "పాలసీ",  # te
        "ಪಾಲಿಸಿ",  # kn
        "പോളിസി",  # ml
        "পলিসি",  # bn
        "પોલિસી",  # gu
        "ਪਾਲਿਸੀ", "ਪੋਲਿਸੀ",  # pa
    )),
    # Last: the word "claim" in any spelling means the caller wants to claim something.
    ("file_claim", (
        "claim", "file", "reimburse", "submit", "दावा",
        "क्लेम", "क्लैम", "क्लेम",  # hi, mr
        "கிளைம்", "க்ளைம்", "கிளெய்ம்", "க்ளெய்ம்", "க்ளெயிம்", "கிளெயிம்", "க்ளேம்",  # ta
        "క్లెయిమ్", "క్లెయం", "క్లైమ్", "క్లెయిం",  # te
        "ಕ್ಲೈಮ್", "ಕ್ಲೇಮ್", "ಕ್ಲೈಂ",  # kn
        "ക്ലെയിം", "ക്ലെയം", "ക്ലേം",  # ml
        "ক্লেইম", "ক্লেম", "ক্লেয়েম",  # bn
        "ક્લેમ", "ક્લેઇમ", "ક્લેઈમ",  # gu
        "ਕਲੇਮ", "ਕਲੈਮ", "ਕਲੇਮ",  # pa
    )),
]


def detect_reason(text: str) -> str | None:
    lowered = (text or "").lower()
    for reason, keywords in REASON_KEYWORDS:
        if any(k in lowered for k in keywords):
            return reason
    return None
