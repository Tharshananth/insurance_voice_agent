"""Indian number parsing. Code, never the LLM, turns what the caller said into numbers (hard rule 2).

parse_amount("dedh lakh") -> 150000     parse_spoken_digits("one zero zero two") -> "1002"
Handles digits ("45,000", "1,25,000"), lakh/crore, Hindi and English words, fractions (dedh, dhai, sava,
sade, paune), mixed speech ("twelve thousand paanch sau") and Indic numerals (१२३, ௧௨௩).
"""

import re
import unicodedata
from difflib import get_close_matches

# ---- word tables ---------------------------------------------------------------

_EN_UNITS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30,
    "forty": 40, "fourty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}

# Hindi 1..99 in Roman letters (index = value). Spelling varies a lot in speech-to-text, so a close-match
# fallback is used below, and common variants are listed in _HI_VARIANTS.
_HI_ROMAN = """
- ek do teen char paanch chhe saat aath nau das
gyarah barah terah chaudah pandrah solah satrah atharah unnees bees
ikkees baees teis chaubees pachchees chhabbees sattaees atthaees unatees tees
ikatees battees taintees chauntees paintees chhattees saintees adtees untaalees chaalees
iktaalees bayaalees taintaalees chauvaalees paintaalees chhiyaalees saintaalees adtaalees unchaas pachaas
ikyaavan baavan tirpan chauvan pachpan chhappan sattaavan atthaavan unsath saath
iksath baasath tirsath chausath painsath chhiyasath sadsath adsath unhattar sattar
ikhattar bahattar tihattar chauhattar pachattar chhihattar sattattar athattar unaasi assi
ikyaasi bayaasi tiraasi chauraasi pachaasi chhiyaasi sattaasi atthaasi navaasi nabbe
ikyaanave baanave tiraanave chauraanave pachaanave chhiyaanave sattaanave atthaanave ninyaanave
""".split()
_HI_WORDS = {w: i for i, w in enumerate(_HI_ROMAN) if w != "-"}
_HI_VARIANTS = {
    "pachasi": 85, "pachas": 50, "pachaas": 50, "pachis": 25, "pachees": 25, "unnis": 19, "unis": 19,
    "bis": 20, "tis": 30, "chalis": 40, "saath": 60, "sath": 60, "sattar": 70, "assi": 80, "nabbe": 90,
    "chhah": 6, "chhe": 6, "che": 6, "chah": 6, "chhaa": 6, "paanch": 5, "panch": 5, "paach": 5, "nao": 9,
    "chalees": 40, "ikis": 21, "ikkis": 21, "bayis": 22, "baais": 22,
    "teis": 23, "chaubis": 24, "chhabbis": 26, "sattais": 27, "atthais": 28, "unatis": 29,
    "aathis": 28, "ikatis": 31, "battis": 32, "paintis": 35, "chhattis": 36, "adtis": 38,
    "pandra": 15, "pandrah": 15, "solaa": 16, "sattrah": 17, "athaarah": 18, "athara": 18, "gyaarah": 11,
    "baarah": 12, "baara": 12, "teraah": 13, "chauda": 14,
    "ikyavan": 51, "bavan": 52, "tirpan": 53, "chauvan": 54, "pachpan": 55, "chhappan": 56,
    "sattavan": 57, "atthavan": 58, "unsath": 59, "pachhattar": 75, "paintalis": 45, "paintaalis": 45,
    "chaalis": 40, "iktalis": 41, "bayalis": 42, "taintalis": 43, "chauvalis": 44, "chhiyalis": 46,
    "saintalis": 47, "adtalis": 48, "unchas": 49,
}
_HI_DEVANAGARI = {
    "शून्य": 0, "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5, "छह": 6, "छः": 6, "छ": 6, "सात": 7,
    "आठ": 8, "नौ": 9, "दस": 10, "ग्यारह": 11, "बारह": 12, "तेरह": 13, "चौदह": 14, "पंद्रह": 15, "पन्द्रह": 15,
    "सोलह": 16, "सत्रह": 17, "अठारह": 18, "उन्नीस": 19, "बीस": 20, "तीस": 30, "चालीस": 40, "पचास": 50,
    "साठ": 60, "सत्तर": 70, "अस्सी": 80, "नब्बे": 90,
}
_TA_WORDS = {
    "பூஜ்ஜியம்": 0, "பூஜ்யம்": 0, "பூஜியம்": 0, "சுழியம்": 0, "ஒன்று": 1, "ஒரு": 1, "இரண்டு": 2, "மூன்று": 3, "நான்கு": 4, "ஐந்து": 5, "ஆறு": 6,
    "ஏழு": 7, "எட்டு": 8, "ஒன்பது": 9, "பத்து": 10, "இருபது": 20, "முப்பது": 30, "நாற்பது": 40,
    "ஐம்பது": 50, "அறுபது": 60, "எழுபது": 70, "எண்பது": 80, "தொண்ணூறு": 90,
}

_MULTIPLIERS = {
    "hundred": 100, "sau": 100, "सौ": 100, "நூறு": 100,
    "thousand": 1000, "hazaar": 1000, "hazar": 1000, "hajar": 1000, "hajaar": 1000, "हजार": 1000,
    "हज़ार": 1000, "ஆயிரம்": 1000, "k": 1000,
    "lakh": 100000, "lakhs": 100000, "lac": 100000, "lacs": 100000, "लाख": 100000, "லட்சம்": 100000,
    "இலட்சம்": 100000, "லட்ச": 100000,
    "crore": 10000000, "crores": 10000000, "karod": 10000000, "करोड़": 10000000, "करोड": 10000000,
    "கோடி": 10000000,
}
_FRACTION_ALONE = {
    "dedh": 1.5, "derh": 1.5, "डेढ़": 1.5, "डेढ": 1.5, "ஒன்றரை": 1.5,
    "dhai": 2.5, "adhai": 2.5, "dhaai": 2.5, "ढाई": 2.5, "இரண்டரை": 2.5,
}
_FRACTION_PREFIX = {
    "sava": 0.25, "sawa": 0.25, "सवा": 0.25,
    "sade": 0.5, "saade": 0.5, "saadhe": 0.5, "साढ़े": 0.5, "साढे": 0.5,
    "paune": -0.25, "पौने": -0.25,
}
_FILLER = {"and", "a", "aur", "और", "only", "ka", "ki", "ke", "is", "was", "about", "around", "approximately"}

_CURRENCY = re.compile(r"(?i)\brs\.?(?=\s|\d|$)|₹|\brupees?\b|\brupaye\b|\brupaiye\b|रुपये|रुपए|रूपये|ரூபாய்")
_TOKEN = re.compile(r"[0-9]+(?:\.[0-9]+)?|[^\s\d.,;:!?()\"'₹]+")

_ALL_HI = {**_HI_WORDS, **_HI_VARIANTS}


# ---- helpers ---------------------------------------------------------------------

def to_ascii_digits(text: str) -> str:
    """Turn Devanagari, Tamil, Telugu ... digits (१२३, ௧௨௩) into 0-9."""
    return "".join(str(unicodedata.digit(c)) if c.isdigit() and not c.isascii() else c for c in text)


def _word_value(token: str) -> float | None:
    """Value of a number word (unit, tens), or None."""
    if token in _EN_UNITS:
        return _EN_UNITS[token]
    if token in _ALL_HI:
        return _ALL_HI[token]
    if token in _HI_DEVANAGARI:
        return _HI_DEVANAGARI[token]
    if token in _TA_WORDS:
        return _TA_WORDS[token]
    if token.isascii() and len(token) >= 5:
        near = get_close_matches(token, list(_ALL_HI), n=1, cutoff=0.86)
        if near:
            return _ALL_HI[near[0]]
    return None


def parse_amount(text: str) -> int | None:
    """'dedh lakh' -> 150000, '1,25,000' -> 125000, 'twelve thousand paanch sau' -> 12500. None if no number."""
    if not text or not text.strip():
        return None
    s = to_ascii_digits(text.lower())
    s = re.sub(r"(?<=\d),(?=\d)", "", s)  # 1,25,000 -> 125000
    s = re.sub(r"(?<=\d)k\b", " k", s)  # 45k -> 45 k
    s = _CURRENCY.sub(" ", s)

    total = 0.0
    current = 0.0
    prefix: float | None = None
    seen = False

    for tok in _TOKEN.findall(s):
        if tok in _FILLER:
            continue
        if re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", tok):
            value = float(tok) + (prefix or 0.0)
            prefix = None
            current += value
            seen = True
        elif tok in _FRACTION_ALONE:
            current += _FRACTION_ALONE[tok]
            seen = True
        elif tok in _FRACTION_PREFIX:
            prefix = _FRACTION_PREFIX[tok]
        elif tok in _MULTIPLIERS:
            mult = _MULTIPLIERS[tok]
            if prefix is not None:
                base = 1 + prefix
                prefix = None
            else:
                base = current if current else 1
            if mult == 100:
                current = base * 100
            else:
                total += base * mult
                current = 0.0
            seen = True
        else:
            v = _word_value(tok)
            if v is not None:
                current += v + (prefix or 0.0)
                prefix = None
                seen = True

    result = round(total + current)
    return result if seen and result > 0 else None


_DIGIT_WORDS = {
    "zero": "0", "oh": "0", "one": "1", "two": "2", "three": "3", "four": "4",
    "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
    "shunya": "0", "ek": "1", "do": "2", "teen": "3", "char": "4", "chaar": "4", "paanch": "5", "panch": "5",
    "chhe": "6", "chhah": "6", "chah": "6", "saat": "7", "aath": "8", "nau": "9",
    "शून्य": "0", "एक": "1", "दो": "2", "तीन": "3", "चार": "4", "पांच": "5", "पाँच": "5", "छह": "6", "छः": "6",
    "सात": "7", "आठ": "8", "नौ": "9",
    "பூஜ்ஜியம்": "0", "பூஜ்யம்": "0", "பூஜியம்": "0", "சுழியம்": "0", "ஒன்று": "1", "இரண்டு": "2", "மூன்று": "3", "நான்கு": "4", "ஐந்து": "5", "ஆறு": "6",
    "ஏழு": "7", "எட்டு": "8", "ஒன்பது": "9",
}
_REPEAT = {"double": 2, "triple": 3, "dabal": 2, "डबल": 2, "ட்ரிபிள்": 3, "டபிள்": 2, "tripple": 3}


def parse_spoken_digits(text: str) -> str:
    """'one zero zero 2 double three' -> '1002 33'-style digit string without spaces: '100233'."""
    s = to_ascii_digits((text or "").lower())
    out: list[str] = []
    repeat = 1
    for tok in re.findall(r"[0-9]+|[^\s\d.,;:!?()\"'\-_/]+", s):
        if tok.isdigit():
            out.append(tok * repeat if repeat > 1 and len(tok) == 1 else tok)
            repeat = 1
        elif tok in _REPEAT:
            repeat = _REPEAT[tok]
        elif tok in _DIGIT_WORDS:
            out.append(_DIGIT_WORDS[tok] * repeat)
            repeat = 1
    return "".join(out)


def format_indian(amount: int) -> str:
    """150000 -> '1,50,000' (Indian grouping)."""
    s = str(int(amount))
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return ",".join(groups + [tail])


def spell_out(value: str) -> str:
    """'HP-10023456' -> 'H P 1 0 0 2 3 4 5 6' so the voice reads it one character at a time."""
    return " ".join(c for c in value if c.isalnum())
