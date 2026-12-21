"""The only fixed lines (CLAUDE.md 4.1 rule 4) and the safe replacement sentences, in English, Hindi and Tamil."""

from core.languages import DEFAULT_LANGUAGE

SUPPORTED = ("en", "hi", "ta")

DISCLAIMER = {
    "en": "The final decision is made when the claim is assessed.",
    "hi": "अंतिम फ़ैसला क्लेम की जाँच के बाद ही लिया जाता है।",
    "ta": "இறுதி முடிவு க்ளெய்ம் மதிப்பீடு செய்யப்படும்போது எடுக்கப்படும்.",
}

# Used when a sentence is replaced because of a blocked phrase / an unknown number.
SAFE_BLOCKED = DISCLAIMER
SAFE_NUMBER = {
    "en": "I want to be exact with figures, so let me note that for our team to confirm.",
    "hi": "मैं आँकड़े सही बताना चाहती हूँ, इसलिए इसे हमारी टीम की पुष्टि के लिए नोट कर लेती हूँ।",
    "ta": "எண்களைச் சரியாகச் சொல்ல விரும்புகிறேன், அதனால் இதை எங்கள் குழு உறுதிப்படுத்த குறித்துக் கொள்கிறேன்.",
}

EMERGENCY = {
    "en": "If this is an emergency right now, please call 112 or go to the nearest hospital. I am here to help afterwards.",
    "hi": "अगर अभी इमरजेंसी है, तो कृपया 112 पर कॉल करें या नज़दीकी अस्पताल जाएँ। मैं बाद में मदद के लिए यहाँ हूँ।",
    "ta": "இப்போது அவசர நிலை என்றால், 112 ஐ அழைக்கவும் அல்லது அருகிலுள்ள மருத்துவமனைக்குச் செல்லவும். பிறகு உதவ நான் இருக்கிறேன்.",
}

GOODBYE = {
    "en": "Thank you for calling {company}. Take care, goodbye!",
    "hi": "{company} को कॉल करने के लिए धन्यवाद। अपना ध्यान रखिए, नमस्ते!",
    "ta": "{company} ஐ அழைத்ததற்கு நன்றி. கவனமாக இருங்கள், வணக்கம்!",
}


def greeting(company: str) -> str:
    """Demo + recording notice (spoken before anything else, cannot be interrupted)."""
    return (
        f"Hello, welcome to {company}. This is a demo test assistant, and conversations are recorded to "
        "improve it. You can speak in English, Hindi or Tamil."
    )


SAFE_ACTION = {
    "en": "I cannot do that directly on this call, but I can arrange a callback with our team.",
    "hi": "मैं यह सीधे इस कॉल पर नहीं कर सकती, लेकिन हमारी टीम से कॉलबैक करवा सकती हूँ।",
    "ta": "இதை நேரடியாக இந்த அழைப்பில் என்னால் செய்ய முடியாது, ஆனால் எங்கள் குழுவிடம் இருந்து கால்பேக் ஏற்பாடு செய்ய முடியும்.",
}

# Instruction added for ONE reply (language of the caller's last utterance).
REPLY_INSTRUCTION = {
    "en": "Reply in English.",
    "hi": "Reply in Hindi (Devanagari script).",
    "ta": "Reply in Tamil (Tamil script; common English words like claim and policy may stay in English).",
    "mixed": "Reply in Hinglish: Hindi words in Roman script mixed with common English words.",
}


def line(table: dict, language: str, **kw) -> str:
    """Scripted line in the caller's language ('mixed' uses Hindi); unknown languages use English."""
    language = "hi" if language == "mixed" else language
    return table.get(language, table[DEFAULT_LANGUAGE]).format(**kw)
