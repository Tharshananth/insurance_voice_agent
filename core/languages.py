"""Language registry: one row per language. Adding a language = adding a row here, a block in
prompts.py and (optionally) keywords in keywords.py.
"""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Language:
    code: str  # short code used inside the brain: "ta"
    name: str  # English name, spoken in the greeting
    tts_code: str  # Sarvam TTS target_language_code: "ta-IN"
    script: str | None  # regex for the language's own script (None = Roman letters)


LANGUAGES: dict[str, Language] = {
    lang.code: lang
    for lang in [
        Language("en", "English", "en-IN", None),
        Language("hi", "Hindi", "hi-IN", r"[\u0900-\u097F]"),
        Language("ta", "Tamil", "ta-IN", r"[\u0B80-\u0BFF]"),
        Language("te", "Telugu", "te-IN", r"[\u0C00-\u0C7F]"),
        Language("kn", "Kannada", "kn-IN", r"[\u0C80-\u0CFF]"),
        Language("ml", "Malayalam", "ml-IN", r"[\u0D00-\u0D7F]"),
        Language("bn", "Bengali", "bn-IN", r"[\u0980-\u09FF]"),
        Language("mr", "Marathi", "mr-IN", r"[\u0900-\u097F]"),
        Language("gu", "Gujarati", "gu-IN", r"[\u0A80-\u0AFF]"),
        Language("pa", "Punjabi", "pa-IN", r"[\u0A00-\u0A7F]"),
    ]
}

DEFAULT_LANGUAGE = "en"

# Hindi/Marathi share Devanagari, so the STT tag decides between them; script alone says Hindi.
_SCRIPT_ORDER = ["ta", "te", "kn", "ml", "bn", "gu", "pa", "hi"]

# Roman-letter words that show the caller is speaking Hindi/Hinglish.
_HINGLISH_WORDS = {
    "mujhe", "mera", "meri", "mere", "karna", "karni", "karwana", "chahiye", "hai", "hain", "kya",
    "nahi", "nahin", "haan", "aap", "kaise", "batao", "bataiye", "kijiye", "kitna", "kab", "ka", "ki",
    "ko", "se", "mein", "namaste", "shikayat", "sawaal",
}

# Roman-letter words that only Tamil speakers use ("Tanglish"). STT tags such speech as English.
_TAMIL_ROMAN_WORDS = {
    "enna", "ennoda", "enakku", "unnala", "unga", "pesanum", "pesa", "venum", "venuma", "vendam", "illai", "ippo",
    "ippothikku", "theriyanum", "sollunga", "eppadi", "evlo", "evvalavu", "romba", "aama", "aamam", "irukku",
    "pannunga", "mudiyuma", "mudiyum", "kudunga", "nandri", "vanakkam", "eda", "thaan",
}

# STT sometimes writes English words in Devanagari ("व्हाट इज़ माय प्लान स्टेटस"). Two or more of
# these means the caller really spoke English.
_DEVANAGARI_ENGLISH = {
    "व्हाट", "इज़", "इज", "माय", "आई", "वांट", "टू", "द", "कैन", "यू", "हाउ", "डू", "प्लान", "प्लीज़",
    "प्लीज", "हेलो", "हैलो", "आय", "एंड", "फॉर", "विथ", "माई", "आर",
}


def language_from_tag(tag: str | None) -> str | None:
    """'ta-IN' -> 'ta' if we support it, else None."""
    if not tag:
        return None
    short = str(tag).split("-")[0].lower()
    return short if short in LANGUAGES else None


def detect_language(text: str, current: str = DEFAULT_LANGUAGE, stt_tag: str | None = None) -> str:
    """Decide the caller's language. Silence keeps the current language.

    Order: transliterated English fix, STT tag, own script, Roman-letter word check.
    """
    text = text or ""
    if not text.strip():
        return current

    tagged = language_from_tag(stt_tag)
    in_devanagari = bool(re.search(r"[\u0900-\u097F]", text))

    if in_devanagari:
        tokens = set(re.findall(r"[\u0900-\u097F]+", text))
        if len(tokens & _DEVANAGARI_ENGLISH) >= 2:
            return "en"

    words = set(re.findall(r"[a-z]+", text.lower()))
    roman_only = bool(words) and not re.search(r"[^\x00-\x7F]", text)

    if tagged and tagged != "en":
        return tagged
    if tagged == "en" or roman_only:
        # STT often tags Hinglish as English, so check the words.
        return "hi" if words & _HINGLISH_WORDS else "en"

    for code in _SCRIPT_ORDER:
        if re.search(LANGUAGES[code].script, text):
            return code
    return current


# Language names as callers say or STT writes them (Roman and native scripts). Stems are used where
# the word changes ("தமிழ்" / "தமிழில்"). Callers often ask in English: "speak in Tamil".
_LANGUAGE_NAME_WORDS: dict[str, tuple[str, ...]] = {
    "en": ("english", "इंग्लिश", "अंग्रेजी", "अंग्रेज़ी", "ஆங்கில", "ఇంగ్లీష్", "ಇಂಗ್ಲಿಷ್", "ഇംഗ്ലീഷ്",
           "ইংরেজি", "इंग्रजी", "અંગ્રેજી", "ਅੰਗਰੇਜ਼ੀ"),
    "hi": ("hindi", "हिंदी", "हिन्दी", "ஹிந்தி", "హిందీ", "ಹಿಂದಿ", "ഹിന്ദി", "হিন্দি", "હિન્દી", "ਹਿੰਦੀ"),
    "ta": ("tamil", "தமிழ", "तमिल", "तमिळ", "తమిళం", "ತಮಿಳು", "തമിഴ്", "তামিল", "તમિલ", "ਤਮਿਲ"),
    "te": ("telugu", "తెలుగు", "तेलुगु", "तेलुगू", "தெலுங்க", "ತೆಲುಗು", "തെലുങ്ക്", "তেলুগু", "તેલુગુ", "ਤੇਲਗੂ"),
    "kn": ("kannada", "ಕನ್ನಡ", "कन्नड़", "कन्नड", "கன்னட", "కన్నడ", "കന്നഡ", "কন্নড়", "કન્નડ", "ਕੰਨੜ"),
    "ml": ("malayalam", "മലയാള", "मलयालम", "மலையாள", "మలయాళం", "ಮಲಯಾಳಂ", "মালায়ালাম", "મલયાલમ", "ਮਲਿਆਲਮ"),
    "bn": ("bengali", "bangla", "বাংলা", "बांग्ला", "बंगाली", "வங்காள", "பெங்காலி", "బెంగాలీ", "ಬೆಂಗಾಲಿ",
           "ബംഗാളി", "બંગાળી", "ਬੰਗਾਲੀ"),
    "mr": ("marathi", "मराठी", "மராத்தி", "మరాఠీ", "ಮರಾಠಿ", "മറാത്തി", "মারাঠি", "મરાઠી", "ਮਰਾਠੀ"),
    "gu": ("gujarati", "ગુજરાતી", "गुजराती", "குஜராத்தி", "గుజరాతీ", "ಗುಜರಾತಿ", "ഗുജറാത്തി", "গুজরাতি", "ਗੁਜਰਾਤੀ"),
    "pa": ("punjabi", "ਪੰਜਾਬੀ", "पंजाबी", "பஞ்சாபி", "పంజాబీ", "ಪಂಜಾಬಿ", "പഞ്ചാബി", "পাঞ্জাবি", "પંજાબી"),
}

# Words that show the caller is asking to change language ("speak", "in", "language" ...).
_SWITCH_CUES = (
    "speak", "talk", "switch", "change", "language", "reply", "answer", "convert", "in ", "mein", "baat",
    "bol", "karo", "kariye", "bhasha",
    "भाषा", "बात", "बोल", "में", "भाषेत", "बोला",
    "மொழி", "பேச", "மாற்ற", "பாஷை",
    "భాష", "మాట్లాడ", "ಭಾಷೆ", "ಮಾತನಾಡ", "ഭാഷ", "സംസാര", "ভাষা", "কথা", "ભાષા", "વાત", "ਭਾਸ਼ਾ", "ਗੱਲ",
)

_NOT_A_LANGUAGE_REQUEST = re.compile(r"tamil\s*nadu|தமிழ்\s*நாடு|தமிழ்நாடு", re.IGNORECASE)


def detect_language_request(text: str) -> str | None:
    """'speak in Tamil' -> 'ta'. A language name alone counts only when the sentence is short or
    has a switch cue, so 'Tamil Nadu hospital' is not a request. The last name mentioned wins."""
    text = _NOT_A_LANGUAGE_REQUEST.sub(" ", (text or "").lower())
    if not text.strip():
        return None
    best: tuple[int, str] | None = None
    for code, words in _LANGUAGE_NAME_WORDS.items():
        for word in words:
            pos = text.rfind(word)
            if pos >= 0 and (best is None or pos > best[0]):
                best = (pos, code)
    if best is None:
        return None
    short = len(text.split()) <= 3
    if short or any(cue in text for cue in _SWITCH_CUES):
        return best[1]
    return None


def greeting_language_list() -> str:
    names = [lang.name for lang in LANGUAGES.values() if lang.code != "en"]
    return ", ".join(names[:-1]) + " or " + names[-1] if len(names) > 1 else names[0]


# Common English function words: two or more next to Hindi words means the caller is mixing (Hinglish).
_ENGLISH_WORDS = {
    "the", "is", "are", "my", "i", "you", "what", "how", "want", "to", "a", "an", "and", "of", "for", "please",
    "can", "do", "does", "this", "that", "me", "have", "need", "about", "in", "on", "it", "with", "when", "will",
    "was", "were", "not", "no", "yes", "tell", "give", "know", "hello", "hi", "thank", "thanks", "so", "just",
}


def classify_turn(text: str, stt_tag: str | None = None, previous: str = DEFAULT_LANGUAGE) -> str:
    """Language of the caller's LAST utterance: 'en', 'hi', 'ta' or 'mixed' (Hinglish).

    A request by name ("speak in Tamil") counts for that turn. Very short utterances ("yes", "ok") keep the
    previous language. Languages we have no support for keep the previous language.
    """
    text = (text or "").strip()
    if not text:
        return previous
    request = detect_language_request(text)
    if request in ("en", "hi", "ta"):
        return request
    if re.search(LANGUAGES["ta"].script, text):
        return "ta"
    if re.search(r"[\u0900-\u097F]", text):
        return "en" if len(set(re.findall(r"[\u0900-\u097F]+", text)) & _DEVANAGARI_ENGLISH) >= 2 else "hi"
    guessed = detect_language(text, previous, stt_tag)  # also handles other scripts and the STT tag
    words = re.findall(r"[a-z']+", text.lower())
    if set(words) & _TAMIL_ROMAN_WORDS and len(set(words) & _HINGLISH_WORDS) < 2:
        return "ta"  # Tanglish: answer in Tamil
    # One stray Hindi word ("hai") in an English-tagged sentence is usually STT noise from accented
    # English or Tamil. Switch to Hindi only on 2+ Hindi words or when STT itself says Hindi.
    if len(set(words) & _HINGLISH_WORDS) < 2 and not str(stt_tag or "").lower().startswith("hi"):
        return "en" if len(words) > 2 else previous
    if guessed not in ("en", "hi", "ta"):
        return previous
    if len(words) <= 2 and guessed == "en":
        return previous if previous != "mixed" else previous
    if guessed == "hi" or set(words) & _HINGLISH_WORDS:
        english = [w for w in words if w in _ENGLISH_WORDS]
        return "mixed" if len(english) >= 2 else "hi"
    return guessed
