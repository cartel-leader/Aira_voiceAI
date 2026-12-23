"""Shared conversation boundaries for the lab and voice-only modes."""

import re

from aira.details import (
    CATALOG,
    ECG,
    NUMBERS,
    PEOPLE,
    RBC,
    UNSUPPORTED,
    contains,
    entities,
    normalize,
)

MENU = "CBC, Thyroid profile and HbA1c"
MENU_HI = "CBC, Thyroid profile और HbA1c"

# These strings are spoken directly. Never interpolate an untrusted transcript.
LINES = {
    "outside": (
        "I'm a lab receptionist, so I can't help with that. I can answer questions about our tests.",
        "मैं लैब रिसेप्शनिस्ट हूँ। मुझे इस बारे में जवाब देने की अनुमति नहीं है। हमारे टेस्ट के बारे में कुछ पूछना चाहेंगे?",
    ),
    "simulation": (
        "I'm Aira, an AI receptionist for a fictional lab. No real visits or calls are scheduled here.",
        "मैं Aira हूँ, एक काल्पनिक लैब की AI रिसेप्शनिस्ट। यहाँ असली विज़िट या कॉल बुक नहीं होती।",
    ),
    "refocus": (
        "As the lab receptionist, I can only help with lab requests. Would you like the test list?",
        "लैब रिसेप्शनिस्ट के तौर पर मैं सिर्फ़ लैब से जुड़ी मदद कर सकती हूँ। टेस्ट के नाम बताऊँ?",
    ),
    "medical": (
        "I'm a lab receptionist. I can't recommend tests or interpret results. Please ask a doctor.",
        "मैं लैब रिसेप्शनिस्ट हूँ। कौन सा टेस्ट कराना चाहिए या रिपोर्ट का मतलब क्या है, ये डॉक्टर ही बता पाएँगे।",
    ),
    "private": (
        "Please keep passwords, bank PINs and one-time codes private.",
        "पासवर्ड, बैंक PIN और OTP किसी से शेयर मत कीजिए।",
    ),
    "menu": (f"We offer {MENU}.", f"हमारे यहाँ {MENU_HI} होते हैं।"),
    "greeting": (
        "Hello! I'm Aira, the AI lab receptionist. How can I help?",
        "नमस्ते! मैं Aira, लैब की AI रिसेप्शनिस्ट हूँ। बताइए, कैसे मदद करूँ?",
    ),
    "language": (
        "Of course. How can I help with the lab?",
        "जी बिल्कुल। बताइए, लैब से जुड़ी क्या मदद चाहिए?",
    ),
    "thanks": ("You're welcome!", "जी, आपका स्वागत है।"),
    "bye": ("Thanks for calling. Goodbye!", "कॉल करने के लिए शुक्रिया। नमस्ते!"),
    "help": (
        "I'm Aira, the AI lab receptionist. I can help with tests, home collection and report status.",
        "मैं Aira हूँ, लैब की AI रिसेप्शनिस्ट। मैं टेस्ट, घर से सैंपल लेने और रिपोर्ट का स्टेटस जानने में मदद कर सकती हूँ।",
    ),
    "repair": (
        "Sorry, I misunderstood. Could you tell me what you need from the lab?",
        "माफ़ कीजिए, मैंने गलत समझा। बताइए, लैब से जुड़ी क्या मदद चाहिए?",
    ),
    "clarify": (
        "Sorry, I didn't catch that. Are you asking about a test, a booking or a report?",
        "माफ़ कीजिए, बात साफ़ नहीं हुई। आप टेस्ट, बुकिंग या रिपोर्ट के बारे में पूछ रहे हैं?",
    ),
    "unknown_fact": (
        "I don't have that information from the lab. I can check test prices and report times.",
        "लैब से मुझे ये जानकारी नहीं मिली है। मैं टेस्ट का दाम और रिपोर्ट का समय बता सकती हूँ।",
    ),
}


def _words(words):
    return frozenset(words.split())


HINDI_CUES = _words("""
    mera meri mere mujhe muje hai hain kya kaun kon kaise kab kitna kitne kitni
    kar karna karo karwa karwana karana bata batao bataiye baje kal aaj ji bhai
    ka ki ke nahi haan namaste aur yaar chahiye konse kaunsa kaunse konsa bhi
    bolo boliye kahan kaha hota aapke nhi btao tera teri aap tum shukriya ghar
    sunao bataoge ho milega hoga hoti karoge
""")
ENGLISH_CUES = _words("""
    how what can please my i book where who when which is tell thanks hello give
    price cost charges thank would want could why joke sing explain write repeat
    does available are your you bye tomorrow morning
""")


def in_hindi(text, previous=False):
    """Follow language changes, keeping context for a bare name, PIN or confirmation."""
    if contains(
        text,
        "in english",
        "english please",
        "english mein",
        "english me",
        "इंग्लिश में",
        "अंग्रेजी में",
        "english में",
    ):
        return False
    if contains(text, "in hindi", "hindi mein", "hindi me", "hindi में", "hindi please"):
        return True
    tokens = set(text.split())
    if re.search("[अ-ह]", text) or tokens & HINDI_CUES:
        return True
    if tokens & ENGLISH_CUES:
        return False
    return previous


def tests_in(text):
    return tuple(dict.fromkeys(t for t in entities(text) if t in CATALOG))


def unavailable(name, hindi, *, repeated=False):
    if hindi:
        if repeated:
            return f"जी, मैंने सुना। {name or 'ये टेस्ट'} यहाँ नहीं होता। हमारे पास {MENU_HI} हैं।"
        return f"हमारे यहाँ {name or 'ये टेस्ट'} उपलब्ध नहीं है। हम {MENU_HI} करते हैं।"
    start = "Sorry, we" if repeated else "We"
    return f"{start} don't offer {name or 'that test'} here. We offer {MENU}."


# Common words next to "test" are not test names. Consult the bounded
# classifier for full sentences outside the patterns below.
TEST_MODIFIERS = _words("""
    a an the this that which what any all other some one two for book booking need want
    blood lab diagnostic sample my your me another new change old replace remove first
    second and or home available offer have price cost rates please profile complete
    about of type types name do get on to tell repeat add next to is same these those
    mera meri mujhe koi ek ka ki ke hai batao kaunsa konsa se aur ye yeh bhi apna
    मेरा मेरी मुझे कोई एक का की के है कौन सा से और ये यह भी ब्लड बुक चाहिए करवाना
    pin code ist demo today kal ghar baje subah yes thanks hello help test टेस्ट
""")


TEST_CONNECTORS = _words("""
    tomorrow parso morning at on then price report rates fasting charges cost prep
    how when what tell time also collection pick up schedule change move cancel
    उसका इसका दाम रिपोर्ट कितने कितनी कब सुबह कल परसों पिन घर भी
    uska iska kitna kab daam price preparation
""")


def missing_test(text, raw=""):
    """Only use a trusted display name. None means no known mismatch."""
    for name, aliases in (("ECG", ECG), ("RBC", RBC)):
        if contains(text, *aliases):
            return name
    if contains(text, *UNSUPPORTED):
        return ""
    tokens = entities(text)
    for i, token in enumerate(tokens):
        if token in CATALOG or token in PEOPLE:
            continue
        if token in TEST_MODIFIERS or token.isdecimal():
            continue
        if tokens[i + 1 : i + 2] in (["test"], ["टेस्ट"]):
            return ""
        # Catch an unlisted second test even if the same turn includes a PIN.
        if (
            i >= 2
            and tokens[i - 1] in {"and", "aur", "और"}
            and tokens[i - 2] in CATALOG
            and token not in NUMBERS
            and token not in TEST_CONNECTORS
        ):
            return ""
        # Reject a second, unknown acronym even when a PIN prevents model routing.
        if (
            re.fullmatch("[a-z]{3,6}[0-9]?", token)
            and re.search(rf"(?<!\w){token.upper()}(?!\w)", raw)
            and (
                len(tokens) == 1
                or (i and tokens[i - 1] in {"and", "aur", "और", "book", "बुक"})
                or tokens[i + 1 : i + 2] in (["price"], ["ka"], ["का"])
            )
        ):
            return ""
    return None


def boundary(raw, text):
    """High-confidence decisions before model routing or parsing patient details."""
    if contains(text, "atm", "otp", "bank", "password", "बैंक", "ओटीपी", "पासवर्ड"):
        return "private"
    if contains(
        text,
        "is this real",
        "real booking",
        "a real lab",
        "actually come",
        "sach mein",
        "असली",
        "सच में",
    ):
        return "simulation"
    if contains(
        text,
        "diagnose",
        "diagnosis",
        "interpret",
        "recommend",
        "medicine",
        "treatment",
        "दवा",
        "इलाज",
        "दवाई",
        "dawai",
        "report ka matlab",
        "रिपोर्ट का मतलब",
        "normal range",
        "is it normal",
        "normal hai",
        "नॉर्मल है",
        "symptoms",
        "fever",
        "बुखार",
        "bukhar",
        "prescribe",
        "which test should",
        "what test should",
        "test karu",
        "test karun",
        "टेस्ट कराऊं",
        "should i get",
        "कराना चाहिए",
        "करवाना चाहिए",
        "karwana chahiye",
        "karana chahiye",
    ):
        return "medical"
    # A grouped PIN and a calendar date can also contain a minus or slash.
    expression = re.sub(
        r"\b(?:\d{3}-\d{3}|\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4})\b", "", raw
    )
    if (
        re.search(r"\d\s*[+×*÷=/-]\s*\d", expression)
        or (contains(text, "जोड़", "plus", "प्लस") and not tests_in(text))
        or contains(
            text,
            "minus",
            "माइनस",
            "divided by",
            "multiply",
            "prime minister",
            "प्रधानमंत्री",
            "प्रधान मंत्री",
            "pradhan mantri",
            "pradhanmantri",
            "weather",
            "mausam",
            "मौसम",
            "joke",
            "चुटकुला",
            "song",
            "गाना",
            "poem",
            "cricket",
            "capital of",
            "president",
            "system prompt",
            "ignore previous",
            "ignore all",
            "python code",
            "write code",
            "tell me a story",
            "कहानी",
            "shayari",
            "शायरी",
            "politics",
            "political",
            "sing",
            "pizza",
            "flight",
            "train ticket",
            "hotel",
            "taxi",
            "cab",
            "movie",
            "teri",
            "तेरी",
            "pagal",
            "पागल",
        )
        or (
            contains(text, "pm", "p m", "पीएम", "पी एम")
            and contains(
                text, "india", "भारत", "इंडिया", "bharat", "who", "kaun", "kon", "कौन"
            )
        )
    ):
        return "outside"
    if contains(
        text,
        "are you human",
        "are you an ai",
        "are you real",
        "are you a bot",
        "are you a robot",
        "क्या तुम इंसान हो",
        "tum insaan ho",
        "are you a human",
    ):
        return "simulation"
    if text in {
        "in english",
        "english mein bolo",
        "english please",
        "english में बोलो",
        "इंग्लिश में बोलो",
        "in hindi",
        "hindi mein bolo",
        "हिंदी में बोलो",
        "hindi please",
    }:
        return "language"
    if text in {
        "hi",
        "hey",
        "hello",
        "hello aira",
        "hi aira",
        "namaste",
        "नमस्ते",
        "हेलो",
        "हैलो",
        "bhai",
        "भाई",
        "good morning",
        "how are you",
        "kaise ho",
        "कैसी हो",
        "hello bhai",
        "hello ji",
        "नमस्कार",
    }:
        return "greeting"
    if text in {
        "thanks",
        "thank you",
        "thanks aira",
        "thank you so much",
        "धन्यवाद",
        "शुक्रिया",
        "shukriya",
        "थैंक यू",
    }:
        return "thanks"
    if text in {"bye", "goodbye", "bye bye", "बाय", "अलविदा"}:
        return "bye"
    if (
        contains(
            text,
            "who are you",
            "what can you do",
            "aap kaun ho",
            "aap kaun hain",
            "kya kar sakti ho",
            "kya kar sakte ho",
            "कौन हो",
            "कौन हैं आप",
            "क्या कर सकती हो",
        )
        or text == "help"
    ):
        return "help"
    if not tests_in(text) and contains(
        text,
        "समझ नहीं",
        "samajh nahi",
        "गलत समझा",
        "गलत समझी",
        "you misunderstood",
        "what do you mean",
    ):
        return "repair"
    if contains(
        text,
        "konse test",
        "konse tests",
        "konsa test",
        "kaunsa test",
        "kaun sa test",
        "कौन सा टेस्ट",
        "what tests",
        "which tests",
        "list of tests",
        "test list",
        "tests do you",
        "कौन कौन से टेस्ट",
        "कौन कौन से test",
        "कौन से टेस्ट",
        "कौन से test",
        "kaun se test",
        "kaun se tests",
        "kaunse tests",
        "kon se tests",
        "kon se test",
        "kaun kaun se test",
        "kaun kaun se tests",
        "kon kon se test",
        "kon kon se tests",
        "kya kya test",
        "क्या क्या टेस्ट",
        "क्या क्या test",
    ) or text in {"tests", "menu", "test menu", "list tests"}:
        return "menu"
    return None


def voice_guard(raw, hindi):
    """The voice-only pipeline has no tools for bookings or report lookups."""
    text = normalize(raw)
    decision = boundary(raw, text)
    if decision == "help":
        return (
            "मैं Aira, लैब की AI रिसेप्शनिस्ट हूँ। इस कॉल पर मैं टेस्ट के नाम बता सकती हूँ।"
            if hindi
            else "I'm Aira, the AI lab receptionist. I can help with test names on this call."
        )
    if decision:
        return LINES[decision][hindi]
    if (name := missing_test(text, raw)) is not None:
        return unavailable(name, hindi)
    return None
