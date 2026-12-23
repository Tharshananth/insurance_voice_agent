"""Parsers and checks run by code on the caller's raw words (hard rule 2). Nothing here calls an LLM."""

import re
from datetime import date

from .numbers import _word_value, parse_amount, parse_spoken_digits, to_ascii_digits

# ---------------------------------------------------------------------------------------
# Policy number
# ---------------------------------------------------------------------------------------

POLICY_RE = re.compile(r"^HP-\d{8}$")


def parse_policy_number(text: str) -> str | None:
    """'H P 1 0 0 2 3 4 5 6' / 'one zero zero two ...' / 'HP-10023456' -> 'HP-10023456'. None if not 8 digits."""
    digits = parse_spoken_digits(text or "")
    return f"HP-{digits}" if len(digits) == 8 else None


# ---------------------------------------------------------------------------------------
# Dates (day first, as spoken in India)
# ---------------------------------------------------------------------------------------

_MONTHS: dict[str, int] = {}
for _i, _names in enumerate(
    [
        ("january", "jan", "janavari", "janvari", "जनवरी", "ஜனவரி"),
        ("february", "feb", "farvari", "pharvari", "फरवरी", "फ़रवरी", "பிப்ரவரி"),
        ("march", "mar", "maarch", "मार्च", "மார்ச்"),
        ("april", "apr", "aprail", "अप्रैल", "ஏப்ரல்"),
        ("may", "mai", "मई", "மே"),
        ("june", "jun", "joon", "जून", "ஜூன்"),
        ("july", "jul", "julai", "जुलाई", "ஜூலை"),
        ("august", "aug", "agast", "अगस्त", "ஆகஸ்ட்"),
        ("september", "sep", "sept", "sitambar", "सितंबर", "सितम्बर", "செப்டம்பர்"),
        ("october", "oct", "aktoobar", "aktubar", "अक्टूबर", "அக்டோபர்"),
        ("november", "nov", "navambar", "नवंबर", "नवम्बर", "நவம்பர்"),
        ("december", "dec", "disambar", "दिसंबर", "दिसम्बर", "டிசம்பர்"),
    ],
    start=1,
):
    for _n in _names:
        _MONTHS[_n] = _i

_ORDINAL = re.compile(r"(?<=\d)(st|nd|rd|th)\b")
_DATE_NOISE = {"of", "the", "on", "date", "is", "was", "it", "my", "birth", "dob", "born", "in", "tarikh", "ko"}


_ORDINAL_WORDS = {
    "first": "1", "second": "2", "third": "3", "fourth": "4", "fifth": "5", "sixth": "6", "seventh": "7",
    "eighth": "8", "ninth": "9", "tenth": "10", "eleventh": "11", "twelfth": "12", "thirteenth": "13",
    "fourteenth": "14", "fifteenth": "15", "sixteenth": "16", "seventeenth": "17", "eighteenth": "18",
    "nineteenth": "19", "twentieth": "20", "thirtieth": "30", "thirty-first": "31",
}


def _year_from(tokens: list[str], today: date) -> int | None:
    """Year, ignoring any chatter after it ("... twenty twenty six there in the hospital")."""
    for n in range(min(len(tokens), 5), 0, -1):
        y = _year_exact(tokens[:n], today)
        if y is not None and 1900 <= y <= 2200:
            return y
    return None


def _year_exact(tokens: list[str], today: date) -> int | None:
    """Year from digits ('1985', '85') or words ('nineteen eighty five', 'unnees sau pachasi')."""
    if not tokens:
        return None
    joined = " ".join(tokens)
    m = re.fullmatch(r"\d{4}", joined.replace(" ", ""))
    if m:
        return int(m.group())
    if re.fullmatch(r"\d{1,2}", joined):
        yy = int(joined)
        return 2000 + yy if yy <= today.year % 100 else 1900 + yy
    digits = parse_spoken_digits(joined)  # "one nine nine zero"
    if digits and re.fullmatch(r"\d{4}", digits):
        return int(digits)
    value = parse_amount(joined)
    if value and 1000 <= value <= 2200:
        return value
    # "nineteen eighty five": first word is the century, the rest the two-digit year.
    first = _word_value(tokens[0]) if not tokens[0].isdigit() else float(tokens[0])
    if first in (19, 20) and len(tokens) >= 2:
        rest = parse_amount(" ".join(tokens[1:]))
        if rest is not None and 0 <= rest <= 99:
            return int(first) * 100 + rest
    if value is not None and 0 < value < 100:
        return 2000 + value if value <= today.year % 100 else 1900 + value
    return None


def _day_from(tokens: list[str]) -> int | None:
    """Day next to the month. 'twenty two' is 22 (a tens word + a digit word), never 2 plus chatter before it."""
    if not tokens:
        return None
    last = parse_amount(tokens[-1])
    if last is not None and 1 <= last <= 9 and len(tokens) >= 2:
        tens = parse_amount(tokens[-2])
        if tens in (20, 30) and 1 <= tens + last <= 31:
            return tens + last
    for n in (1, 2, 3):  # otherwise the shortest match next to the month; ignore chatter before it
        if len(tokens) >= n:
            v = parse_amount(" ".join(tokens[-n:]))
            if v and 1 <= v <= 31:
                return v
    return None


def parse_date(text: str, today: date | None = None) -> date | None:
    """'5 March 1985', '05-03-1985', '1985-03-05', 'paanch march unnees sau pachasi' -> date. None if unclear."""
    today = today or date.today()
    s = to_ascii_digits((text or "").lower())
    s = _ORDINAL.sub("", s)

    iso = re.search(r"\b(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})\b", s)
    if iso:
        return _safe_date(int(iso.group(1)), int(iso.group(2)), int(iso.group(3)))
    num = re.search(r"\b(\d{1,2})[-/.\s](\d{1,2})[-/.\s](\d{4}|\d{2})\b", s)
    if num and not any(name in s for name in _MONTHS if len(name) > 2):
        year = _year_from([num.group(3)], today)
        return _safe_date(year, int(num.group(2)), int(num.group(1)))

    tokens = [t for t in re.findall(r"[0-9]+|[^\s\d.,;:!?()\"'/\-]+", s) if t not in _DATE_NOISE]
    tokens = [_ORDINAL_WORDS.get(t, t) for t in tokens]
    month_idx = next((i for i, t in enumerate(tokens) if t in _MONTHS), None)
    if month_idx is None:
        return None
    month = _MONTHS[tokens[month_idx]]
    before, after = tokens[:month_idx], tokens[month_idx + 1 :]
    day = _day_from(before)
    if day is not None:
        year = _year_from(after, today)
    else:
        # "March 5 1985"
        day = _day_from(after[:1])
        year = _year_from(after[1:], today)
    if day is None or year is None:
        return None
    return _safe_date(year, month, day)


def _safe_date(year: int | None, month: int, day: int) -> date | None:
    if year is None:
        return None
    try:
        return date(year, month, day)
    except ValueError:
        return None


def check_incident_date(d: date, start: date, end: date, today: date) -> str:
    """'ok', 'future' (after today) or 'outside' (not within the policy period)."""
    if d > today:
        return "future"
    if d < start or d > end:
        return "outside"
    return "ok"


def check_bill_amount(amount: int, sum_insured: int) -> str:
    """'ok', 'low' (< 100) or 'high' (> sum insured): the caller is asked to say it again."""
    if amount < 100:
        return "low"
    if amount > sum_insured:
        return "high"
    return "ok"


# ---------------------------------------------------------------------------------------
# Yes / no / goodbye / words
# ---------------------------------------------------------------------------------------

def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z']+", (text or "").lower()))


_YES_ROMAN = {"yes", "yeah", "yep", "yup", "correct", "right", "sure", "ok", "okay", "confirm", "confirmed",
              "haan", "han", "ha", "haa", "sahi", "theek", "thik", "bilkul", "hmm", "ji", "aam", "aamam",
              "avunu", "howdu", "athe", "hoy", "haa", "jee"}
_NO_ROMAN = {"no", "nope", "nah", "wrong", "incorrect", "nahi", "nahin", "nai", "galat", "illai", "illa",
             "kadu", "ledu", "illa", "alla", "naa", "nay", "na", "naahi"}
_YES_NATIVE = ("हाँ", "हां", "जी", "सही", "ठीक", "बिल्कुल", "ஆம்", "ஆமாம்", "ஆமா", "சரி", "அவுனு", "అవును",
               "సరే", "ಹೌದು", "ಸರಿ", "അതെ", "ശരി", "হ্যাঁ", "ঠিক", "होय", "बरोबर", "હા", "ਹਾਂ", "ਠੀਕ", "ਜੀ")
_NO_NATIVE = ("नहीं", "नही", "गलत", "नाही", "इल्ला", "இல்லை", "இல்ல", "தவறு", "வேண்டாம்", "కాదు", "లేదు",
              "ತಪ್ಪು", "ಇಲ್ಲ", "അല്ല", "ഇല്ല", "না", "নয়", "ভুল", "ના", "ખોટું", "ਨਹੀਂ", "ਗਲਤ", "चूक")


def parse_yes_no(text: str) -> str | None:
    """'yes' / 'no' / None. Negation wins: 'theek nahi hai' is a no."""
    words = _words(text)
    low = (text or "")
    is_no = bool(words & _NO_ROMAN) or any(n in low for n in _NO_NATIVE)
    is_yes = bool(words & _YES_ROMAN) or any(y in low for y in _YES_NATIVE)
    if is_no:
        return "no"
    if is_yes:
        return "yes"
    return None


_GOODBYE_ROMAN = {"bye", "goodbye", "thanks", "thank", "dhanyavad", "shukriya", "nandri", "bas", "that's", "thats"}
_GOODBYE_NATIVE = ("धन्यवाद", "शुक्रिया", "बस", "நன்றி", "அவ்வளவுதான்", "ధన్యవాదాలు", "ఇంతే", "ಧನ್ಯವಾದ", "ಅಷ್ಟೇ",
                   "നന്ദി", "അത്രമാത്രം", "ধন্যবাদ", "आभार", "આભાર", "ਧੰਨਵਾਦ")


def is_goodbye(text: str) -> bool:
    words = _words(text)
    low = text or ""
    if "nothing" in words or ("that" in words and "all" in words):
        return True
    return bool(words & _GOODBYE_ROMAN) or any(g in low for g in _GOODBYE_NATIVE)


def is_repeat_request(text: str) -> bool:
    low = (text or "").lower()
    return any(k in low for k in ("repeat", "say again", "once more", "dobara", "phir se", "फिर से", "दोबारा",
                                  "மீண்டும்", "திரும்ப"))


# ---------------------------------------------------------------------------------------
# Family member
# ---------------------------------------------------------------------------------------

_RELATION_WORDS: dict[str, tuple[str, ...]] = {
    "self": ("self", "myself", "me", "i", "khud", "main", "mera", "मैं", "खुद", "मेरा", "நானே", "நான்", "எனக்கு"),
    "spouse": ("wife", "husband", "spouse", "patni", "biwi", "pati", "पत्नी", "बीवी", "पति", "மனைவி", "கணவர்"),
    "son": ("son", "beta", "बेटा", "மகன்"),
    "daughter": ("daughter", "beti", "बेटी", "மகள்"),
    "mother": ("mother", "mom", "mummy", "maa", "ma", "माँ", "मां", "माता", "अम्मा", "அம்மா", "தாய்"),
    "father": ("father", "dad", "papa", "pita", "पिता", "पापा", "அப்பா", "தந்தை"),
}


def match_member(text: str, members: list[dict]) -> dict | None:
    """Which family member was treated? By first name (Roman letters) or by relation word."""
    words = _words(text)
    low = text or ""
    for m in members:
        first = m["name"].split()[0].lower()
        if first in words:
            return m
    for m in members:
        aliases = _RELATION_WORDS.get(m["relation"], ())
        for a in aliases:
            if (a.isascii() and a in words) or (not a.isascii() and a in low):
                return m
    return None


# ---------------------------------------------------------------------------------------
# Documents
# ---------------------------------------------------------------------------------------

REQUIRED_DOCUMENTS = ("discharge_summary", "final_bill", "pharmacy_bills", "test_reports", "photo_id", "bank_details")

_DOC_KEYWORDS: dict[str, tuple[str, ...]] = {
    "discharge_summary": ("discharge", "डिस्चार्ज", "டிஸ்சார்ஜ்", "డిశ్చార్జ్", "ಡಿಸ್ಚಾರ್ಜ್", "ഡിസ്ചാർജ്", "ডিসচার্জ",
                          "ડિસ્ચાર્જ", "ਡਿਸਚਾਰਜ"),
    "pharmacy_bills": ("pharmacy", "medicine", "dawai", "dawa", "chemist", "prescription", "parchi", "फार्मेसी",
                       "दवा", "पर्ची", "மருந்து", "மருந்தகம்", "ఫార్మసీ", "మందుల", "ಔಷಧ", "ഫാർമസി", "ഔഷധ",
                       "ওষুধ", "औषध", "દવા", "ਦਵਾਈ"),
    "final_bill": ("final bill", "hospital bill", "bill", "invoice", "receipt", "बिल", "रसीद", "ரசீது", "பில்",
                   "బిల్లు", "ಬಿಲ್", "ബിൽ", "বিল", "રસીદ", "ਬਿੱਲ"),
    "test_reports": ("report", "test", "lab", "blood", "scan", "x-ray", "xray", "रिपोर्ट", "टेस्ट", "அறிக்கை",
                     "ரிப்போர்ட்", "டெஸ்ட்", "రిపోర్ట్", "ರಿಪೋರ್ಟ್", "റിപ്പോർട്ട്", "রিপোর্ট", "અહેવાલ", "ਰਿਪੋਰਟ"),
    "photo_id": ("aadhaar", "aadhar", "passport", "voter", "identity", "photo id", "आधार", "पहचान", "ஆதார்",
                 "அடையாள", "ఆధార్", "ಆಧಾರ್", "ആധാർ", "আধার", "આધાર", "ਆਧਾਰ"),
    "bank_details": ("bank", "cheque", "account", "बैंक", "चेक", "வங்கி", "செக்", "బ్యాంక్", "ಬ್ಯಾಂಕ್", "ബാങ്ക്",
                     "ব্যাংক", "બેંક", "ਬੈਂਕ"),
}
_ALL_WORDS = ("all", "everything", "sab", "sabhi", "सब", "सभी", "அனைத்தும்", "எல்லாம்", "అన్నీ", "ಎಲ್ಲಾ", "എല്ലാം",
              "সব", "બધા", "ਸਭ")
_NONE_PHRASES = ("none", "nothing", "no documents", "koi nahi", "kuch nahi", "कुछ नहीं", "कोई नहीं", "எதுவும் இல்லை",
                 "ఏమీ లేవు", "ಏನೂ ಇಲ್ಲ", "ഒന്നുമില്ല", "কিছু নেই", "કંઈ નથી", "ਕੁਝ ਨਹੀਂ")


def parse_documents(text: str) -> tuple[set[str], bool] | None:
    """Which documents the caller has. Returns (documents, understood) or None if nothing was recognised.

    'all' -> every required document. An explicit 'none' -> (empty set, True).
    """
    low = (text or "").lower()
    words = _words(text)
    if any(p in low for p in _NONE_PHRASES) and not any(k in low for ks in _DOC_KEYWORDS.values() for k in ks):
        return set(), True
    if words & {"all", "everything", "sab", "sabhi"} or any(a in low for a in _ALL_WORDS if not a.isascii()):
        return set(REQUIRED_DOCUMENTS), True
    found: set[str] = set()
    cleaned = re.sub(r"pharmacy\s+bills?|medicine\s+bills?|dawai\s+ke\s+bill", " pharmacy ", low)
    for doc, keys in _DOC_KEYWORDS.items():
        text_to_scan = cleaned if doc == "final_bill" else low
        for k in keys:
            if k.isascii() and len(k) <= 3:
                if k in words:
                    found.add(doc)
            elif k in text_to_scan:
                found.add(doc)
    if "id" in words:
        found.add("photo_id")
    return (found, True) if found else None


# ---------------------------------------------------------------------------------------
# Corrections, FAQ topics, policy facts
# ---------------------------------------------------------------------------------------

_CORRECTION_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("incident_date", ("date", "tarikh", "day", "तारीख", "तिथि", "தேதி", "తేదీ", "ದಿನಾಂಕ", "തീയതി", "তারিখ",
                       "तारीख", "તારીખ", "ਤਾਰੀਖ")),
    ("bill_amount", ("amount", "bill", "price", "cost", "rupee", "paisa", "rakam", "रकम", "बिल", "राशि", "पैसे",
                     "தொகை", "பில்", "మొత్తం", "ಮೊತ್ತ", "തുക", "পরিমাণ", "રકમ", "ਰਕਮ")),
    ("hospital", ("hospital", "aspatal", "city", "अस्पताल", "शहर", "மருத்துவமனை", "ఆసుపత్రి", "ಆಸ್ಪತ್ರೆ",
                  "ആശുപത്രി", "হাসপাতাল", "हॉस्पिटल", "હોસ્પિટલ", "ਹਸਪਤਾਲ")),
    ("member", ("patient", "member", "who was", "which person", "मरीज", "सदस्य", "நோயாளி", "உறுப்பினர்")),
    ("documents", ("document", "documents", "papers", "कागज", "दस्तावेज", "ஆவண")),
    ("incident", ("incident", "what happened", "reason", "problem", "illness", "disease", "bimari", "kaaran",
                  "बीमारी", "कारण", "समस्या", "நோய்", "காரணம்", "பிரச்சனை", "వ్యాధి", "ಕಾರಣ", "കാരണം", "কারণ")),
]


def parse_correction_field(text: str) -> str | None:
    low = (text or "").lower()
    for field, keys in _CORRECTION_KEYWORDS:
        if any(k in low for k in keys):
            return field
    return None


FAQ_KEYWORDS: dict[str, tuple[str, ...]] = {
    "FAQ-01": ("document", "kagaz", "kaagaz", "papers", "दस्तावेज", "कागज", "ஆவண", "ఫైల్", "పత్రాలు", "ದಾಖಲೆ",
               "രേഖ", "নথি", "દસ્તાવેજ", "ਦਸਤਾਵੇਜ਼"),
    "FAQ-02": ("cashless", "reimbursement", "कैशलेस", "रीइम्बर्समेंट", "கேஷ்லெஸ்", "క్యాష్‌లెస్", "ಕ್ಯಾಶ್‌ಲೆಸ್",
               "ക്യാഷ്‌ലെസ്", "ক্যাশলেস", "કેશલેસ", "ਕੈਸ਼ਲੈੱਸ"),
    "FAQ-03": ("how long", "how many days", "timeline", "kitne din", "kab tak", "how much time", "settle",
               "कितने दिन", "कब तक", "எத்தனை நாள்", "எவ்வளவு நாள்", "எவ்வளவு நேரம்"),
    "FAQ-04": ("deadline", "last date", "submit within", "time limit", "समय सीमा", "आखिरी तारीख", "கடைசி தேதி"),
    "FAQ-05": ("upload", "website", "online", "अपलोड", "वेबसाइट", "பதிவேற்ற", "இணையதளம்"),
    "FAQ-06": ("network hospital", "network", "नेटवर्क", "நெட்வொர்க்", "నెట్‌వర్క్", "ನೆಟ್‌ವರ್ಕ್", "നെറ്റ്‌വർക്ക്"),
    "FAQ-07": ("inform", "intimat", "intimation", "सूचना", "सूचित", "தகவல் தெரிவிக்க", "அறிவிக்க"),
    "FAQ-08": ("waiting period", "waiting", "प्रतीक्षा", "वेटिंग", "வெயிட்டிங்", "காத்திருப்பு"),
    "FAQ-09": ("not covered", "exclusion", "excluded", "what is covered", "cover nahi", "कवर नहीं", "शामिल नहीं",
               "உள்ளடக்கம்", "காப்பீடு இல்லை"),
    "FAQ-10": ("room rent", "room", "icu", "रूम", "कमरे", "ரூம்", "அறை"),
    "FAQ-11": ("status mean", "what does status", "pending mean", "स्टेटस का मतलब", "ஸ்டேட்டஸ் என்றால்"),
    "FAQ-12": ("not paid", "part of my claim", "deduct", "less amount", "paid less", "कम पैसे", "कटौती",
               "குறைவாக", "பிடித்தம்"),
    "FAQ-13": ("how to complain", "complaint process", "grievance", "शिकायत कैसे", "புகார் எப்படி"),
    "FAQ-14": ("renew", "grace", "renewal", "रिन्यू", "नवीनीकरण", "புதுப்பி", "புதுப்பிக்க"),
    "FAQ-15": ("family member", "for my wife", "for my mother", "for my son", "for my husband", "parivaar",
               "परिवार", "कुटुंब", "குடும்ப"),
    "FAQ-16": ("real company", "is this real", "is it real", "fake", "demo company", "असली", "नकली", "உண்மையான"),
}


_FAQ_STRONG = {"FAQ-04": ("deadline", "last date", "time limit", "समय सीमा", "आखिरी तारीख", "கடைசி தேதி")}


def match_faq(text: str) -> str | None:
    """Best FAQ id by keyword hits (None if nothing matches, then RAG takes over)."""
    low = (text or "").lower()
    best, best_hits = None, 0
    for faq_id, keys in FAQ_KEYWORDS.items():
        hits = sum(1 for k in keys if k in low)
        hits += 2 * sum(1 for k in _FAQ_STRONG.get(faq_id, ()) if k in low)  # "deadline for documents" is FAQ-04
        if hits > best_hits:
            best, best_hits = faq_id, hits
    return best


_POLICY_FACT_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("sum_insured", ("sum insured", "how much cover", "coverage amount", "cover amount", "kitna cover",
                     "कितना कवर", "कवरेज राशि", "காப்பீட்டுத் தொகை", "எவ்வளவு கவர்")),
    ("validity", ("valid", "expiry", "expire", "end date", "when does my policy", "renewal date", "validity",
                  "start date", "since when", "कब तक", "समाप्त", "कब खत्म", "முடிவு", "எப்போது முடிகிறது", "செல்லுபடி")),
    ("members", ("members", "who is covered", "family covered", "who all", "कौन कवर", "कौन-कौन", "உறுப்பினர்",
                 "யார் யார்")),
    ("status", ("policy active", "is my policy", "policy status", "active", "पॉलिसी चालू", "ஆக்டிவ்", "செயலில்")),
]


def match_policy_fact(text: str) -> str | None:
    low = (text or "").lower()
    for fact, keys in _POLICY_FACT_KEYWORDS:
        if any(k in low for k in keys):
            return fact
    return None
