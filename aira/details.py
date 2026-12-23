"""Normalize synthetic Hinglish lab details without asking the model for facts."""

import re
import unicodedata
from datetime import date, timedelta

from pydantic import Field

from aira.lab import AREAS, HOURS, Person, Test, Tool
from aira.turns import REPEATS, expand_digits, words

NUMBER_WORDS = (
    ("zero", "oh", "shunya", "शून्य", "जीरो", "ज़ीरो"),
    ("one", "ek", "एक"),
    ("two", "do", "दो"),
    ("three", "teen", "तीन"),
    ("four", "char", "chaar", "चार"),
    ("five", "panch", "paanch", "पाँच", "पांच"),
    ("six", "chhe", "che", "छह", "छः"),
    ("seven", "saat", "सात"),
    ("eight", "aath", "आठ"),
    ("nine", "nau", "नौ"),
    ("ten", "das", "दस"),
    ("eleven", "gyarah", "ग्यारह"),
)
NUMBERS = {name: str(i) for i, names in enumerate(NUMBER_WORDS) for name in names}


def normalize(text: str) -> str:
    text = "".join(str(unicodedata.decimal(c)) if c.isdecimal() else c for c in text)
    # Only split a glued test/time pair when the time has an explicit unit.
    text = re.sub(
        r"(?i)\b(hba1c|cbc|thyroid)(?=\d{1,2}(?:[:.]00)?\s*(?:बजे|baje|am|pm))",
        r"\1 ",
        text,
    )
    return " ".join(words(text))


def contains(text, *terms):
    return any(f" {term} " in f" {text} " for term in terms)


def digit_groups(text):
    """Keep leading zeros. Stop at six digits before an adjacent time."""
    groups = []
    group = ""
    tokens = text.split()
    expanded = expand_digits(tokens)
    if any(token in REPEATS for token in expanded):
        return []
    repeated = expanded != tokens
    expanded.append("")
    for i, word in enumerate(expanded):
        value = NUMBERS.get(word, word)
        if (
            repeated
            and len(group) == 6
            and value.isdecimal()
            and len(value) == 1
            and expanded[i + 1] not in {"baje", "बजे", "बज", "am"}
        ):
            return []
        if group and (not value.isdecimal() or len(group) >= 6 or len(value) == 6):
            groups.append(group)
            group = ""
        if value.isdecimal():
            group += value
    return groups


def demo_pin(text: str) -> str | None:
    normalized = normalize(text)
    if not contains(normalized, "demo", "डेमो") or not contains(
        normalized, "pin", "पिन", "pincode", "पिनकोड"
    ):
        return None
    if contains(
        normalized, "bank", "atm", "otp", "password", "verification", "बैंक", "ओटीपी"
    ):
        return None
    pins = [n for n in digit_groups(normalized) if len(n) >= 5]
    return pins[0] if len(pins) == 1 and pins[0] in AREAS else None


class Fact(Tool):
    price: int
    sample: str
    turnaround: str
    preparation: str


# Fictional administrative guidance only. No clinical instructions.
CATALOG: dict[Test, Fact] = {
    "CBC": Fact(
        price=350,
        sample="blood",
        turnaround="6 hours",
        preparation="Bring the test slip.",
    ),
    "Thyroid": Fact(
        price=700,
        sample="blood",
        turnaround="24 hours",
        preparation="Bring the order for the full panel.",
    ),
    "HbA1c": Fact(
        price=550,
        sample="blood",
        turnaround="12 hours",
        preparation="Keep the collection reference handy.",
    ),
}
ALIASES = {
    "self": (
        "mera",
        "meri",
        "mere",
        "my",
        "माय",
        "me",
        "myself",
        "मेरा",
        "मेरी",
        "मेरे",
        "मुझे",
    ),
    "mother": ("mom", "mum", "mother", "mummy", "maa", "मम्मी", "माँ", "मां", "माता"),
    "father": ("dad", "father", "papa", "पापा", "पिता"),
    "brother": ("brother", "bhai", "भाई"),
    "sister": ("sister", "behen", "behan", "बहन", "बहिन"),
    "wife": ("wife", "patni", "पत्नी"),
    "husband": ("husband", "pati", "पति"),
    "son": ("son", "beta", "बेटा", "बेटे", "bete"),
    "daughter": ("daughter", "beti", "बेटी"),
    "CBC": ("cbc", "c b c", "सीबीसी", "सी बी सी", "complete blood count"),
    "Thyroid": ("thyroid", "थायराइड", "थाइरॉइड", "थायरॉइड", "थाइराइड"),
    "HbA1c": (
        "hba1c",
        "hb a1c",
        "hb a 1 c",
        "h b a 1 c",
        "एचबीएवनसी",
        "एच बी ए वन सी",
        "एचबीए1सी",
    ),
}
NEGATE = ("nahi", "nahin", "नहीं", "नही", "instead", "हटाओ", "hatao", "remove")
PEOPLE: dict[Person, str] = {
    "self": "You",
    "mother": "Mother",
    "father": "Father",
    "brother": "Brother",
    "sister": "Sister",
    "wife": "Wife",
    "husband": "Husband",
    "son": "Son",
    "daughter": "Daughter",
}
PEOPLE_HI: dict[Person, str] = {
    "self": "आपका",
    "mother": "मम्मी का",
    "father": "पापा का",
    "brother": "भाई का",
    "sister": "बहन का",
    "wife": "पत्नी का",
    "husband": "पति का",
    "son": "बेटे का",
    "daughter": "बेटी का",
}
ECG = (
    "ecg",
    "e c g",
    "ईसीजी",
    "ई सी जी",
    "इसीजी",
    "इ सी जी",
    "ekg",
    "electrocardiogram",
)
RBC = (
    "rbc",
    "r b c",
    "आरबीसी",
    "आर बी सी",
    "आर बीसी",
    "red blood cell",
    "red blood cells",
)
UNSUPPORTED = (
    *ECG,
    *RBC,
    "wbc",
    "w b c",
    "डब्ल्यूबीसी",
    "platelets",
    "platelet count",
    "hemoglobin",
    "lipid profile",
    "liver function",
    "kidney function",
    "blood sugar",
    "urine",
    "dengue",
    "डेंगू",
    "malaria",
    "मलेरिया",
    "covid",
    "hiv",
    "ultrasound",
    "ct scan",
    "esr",
    "pcr",
    "rt pcr",
    "iron",
    "b12",
    "vitamin",
    "विटामिन",
    "x रे",
    "एक्स रे",
    "mri",
    "एमआरआई",
    "lft",
    "kft",
    "vitamin d",
    "vitamin b12",
    "x ray",
    "xray",
    "crp",
    "tsh",
    "t3",
    "t4",
    "thyroid antibody",
)


class Clarify(ValueError):
    """No changes should be applied when a field is ambiguous."""

    def __init__(self, english, hindi):
        super().__init__(english)
        self.hindi = hindi


def entities(text):
    # "Bhai, book my CBC" is an address. "Bhai ka CBC" identifies a patient.
    text = re.sub(
        r"^(?:bhai|भाई|behen|बहन|brother|sister) (?=mera |meri |mere |mujhe |मेरा |मेरी |मेरे |मुझे |my |book |please |aap |आप |kal |कल )",
        "",
        text,
    )
    for label, variants in ALIASES.items():
        for name in variants:
            text = f" {text} ".replace(f" {name} ", f" {label} ").strip()
    return text.split()


def parse_tests(text, previous: dict[Person, tuple[Test, ...]]):
    """Apply additions and explicit replacements only to the named person."""
    tokens = entities(text)
    result = dict(previous)
    replace = contains(text, "replace", "change test", "test change", "test बदलो")
    if replace and sum(token in CATALOG for token in tokens) != 1:
        raise Clarify(
            "Which test should I remove and which should I add?",
            "कौन सा टेस्ट हटाकर कौन सा जोड़ना है?",
        )
    if (
        len(tokens) >= 2
        and tokens[-1] in PEOPLE
        and tokens[-2] in {"and", "aur", "और"}
        and any(t in CATALOG for t in tokens)
    ):
        raise Clarify(
            "Please say the test for each person.", "हर व्यक्ति का टेस्ट अलग से बताइए।"
        )
    if (
        tokens
        and tokens[0] in {"brother", "sister"}
        and tokens[1:2]
        and tokens[1] in CATALOG
    ):
        raise Clarify("Who is the test for?", "ये टेस्ट किसके लिए है?")
    owner = None
    removed = False
    for i, token in enumerate(tokens):
        if token in PEOPLE:
            # A possessive in "my mother" belongs to the relationship.
            if token == "self" and i + 1 < len(tokens) and tokens[i + 1] in PEOPLE:
                continue
            owner = token
        # "CBC for mother" and "mummy ka CBC" are both valid.
        if token in CATALOG and tokens[i + 1 : i + 2] == ["for"]:
            after = tokens[i + 2 : i + 4]
            owner = next((name for name in reversed(after) if name in PEOPLE), owner)
            if not any(name in PEOPLE for name in after) and not any(
                name in {"today", "tomorrow", "home", "collection", "next"}
                or name.isdecimal()
                for name in after
            ):
                raise Clarify("Who is the test for?", "ये टेस्ट किसके लिए है?")
        if token not in CATALOG:
            continue
        if not owner and len(previous) > 1:
            raise Clarify(
                "Whose test should I change? Please say the person and test.",
                "किसका टेस्ट बदलना है? रिश्ता और टेस्ट बताइए।",
            )
        person = owner or next(iter(previous), "self")
        group = list(result.get(person, ()))
        if replace:
            if len(group) != 1:
                raise Clarify(
                    "Please say exactly which test to replace.", "कौन सा टेस्ट बदलना है?"
                )
            group.clear()
        if (i + 1 < len(tokens) and tokens[i + 1] in NEGATE) or (
            i and tokens[i - 1] in ("remove", "हटाओ")
        ):
            if token not in group and previous:
                raise Clarify(
                    "That test was not on the booking. Whose test should I change?",
                    "वो टेस्ट बुकिंग में नहीं था। किसका टेस्ट बदलना है?",
                )
            if token in group:
                group.remove(token)
            removed = True
        elif token not in group:
            group.append(token)
        result[person] = tuple(group)
    if removed and any(not group for group in result.values()):
        raise Clarify(
            "Which test should I put in its place?", "उसकी जगह कौन सा टेस्ट रखूँ?"
        )
    return result


def appointment_day(raw: str, today: date):
    names = normalize(raw)
    days = set()
    for offset, terms in enumerate(
        (
            ("aaj", "today", "आज"),
            ("tomorrow", "kal", "कल"),
            ("parso", "परसों", "day after tomorrow"),
        )
    ):
        if contains(names, *terms):
            days.add(today + timedelta(days=offset))
    if contains(names, "day after tomorrow"):
        days.discard(today + timedelta(days=1))
    for value in re.findall(
        r"(?<!\d)(?:\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4})(?!\d)", raw
    ):
        try:
            if "/" in value:
                d, m, y = map(int, value.split("/"))
                days.add(date(y, m, d))
            else:
                days.add(date.fromisoformat(value))
        except ValueError as e:
            raise Clarify(
                "Please repeat a valid date.", "सही तारीख फिर से बताइए।"
            ) from e
    if len(days) > 1:
        raise Clarify("Please give one date.", "कृपया एक तारीख बताइए।")
    return next(iter(days), None)


def appointment_hour(raw: str):
    text = normalize(raw)
    if contains(
        text,
        "pm",
        "evening",
        "shaam",
        "शाम",
        "afternoon",
        "साढ़े",
        "saadhe",
        "half",
        "quarter",
    ) or re.search(r"\d\s*pm\b|:\s*(?!00)\d\d", raw.casefold()):
        raise Clarify(
            "Collection slots are 8, 9, 10 or 11 AM IST. Choose a full hour.",
            "सुबह आठ, नौ, दस या ग्यारह में से एक समय चुनिए।",
        )
    cleaned = re.sub(r"(?<=\d):00", " am ", raw.casefold())
    cleaned = re.sub(r"(?<=\d)(?=am|बजे)", " ", cleaned)
    tokens = normalize(cleaned).split()
    hours = set()
    for i, token in enumerate(tokens):
        value = NUMBERS.get(token, token)
        if not value.isdecimal() or len(value) > 2:
            continue
        if (
            (
                i + 1 < len(tokens)
                and tokens[i + 1] in ("baje", "बजे", "बज", "am", "o'clock")
            )
            or (i and tokens[i - 1] in ("at", "subah", "सुबह", "morning"))
            or len(tokens) == 1
        ):
            hours.add(int(value))
    if len(hours) > 1:
        raise Clarify("Please say one collection time.", "एक समय बताइए।")
    if hours and not hours.issubset(HOURS):
        raise Clarify(
            "Please choose 8, 9, 10 or 11 AM IST.",
            "सुबह आठ, नौ, दस या ग्यारह में से एक समय चुनिए।",
        )
    return next(iter(hours), None)


def postal_pin(text):
    """Refuse partial or conflicting groups instead of completing them by guess."""
    pins = [value for value in digit_groups(text) if len(value) >= 5]
    if len(pins) == 1 and len(pins[0]) == 6:
        return pins[0]
    if pins or contains(text, "pin", "पिन", "पिनकोड", "pincode", "postal"):
        raise Clarify(
            "Please say one six-digit postal PIN.", "छह अंकों का एक पोस्टल PIN बताइए।"
        )
    return None


class Draft(Tool):
    pin: str | None = None
    day: date | None = None
    hour: int | None = None
    tests: dict[Person, tuple[Test, ...]] = Field(default_factory=dict)

    def revise(self, raw: str, today: date, *, repair=False):
        text = normalize(raw)
        if (
            not any(t in CATALOG for t in entities(text))
            and contains(text, "blood test", "blood work", "ब्लड टेस्ट")
        ) or contains(
            text,
            "sugar",
            "शुगर",
            "diabetes",
            *UNSUPPORTED,
        ):
            raise Clarify(
                "Which test do you mean? We offer CBC, Thyroid profile and HbA1c.",
                "कौन सा टेस्ट चाहिए? हमारे यहाँ CBC, Thyroid profile और HbA1c हैं।",
            )
        if contains(
            text,
            "friend",
            "dost",
            "दोस्त",
            "cousin",
            "uncle",
            "aunt",
            "grandmother",
            "grandfather",
            "दादी",
            "दादा",
            "नानी",
            "नाना",
        ):
            raise Clarify(
                "I can't add that person here. Please ask the lab for a separate booking.",
                "इस व्यक्ति को यहाँ जोड़ नहीं सकती। अलग बुकिंग के लिए लैब से बात कीजिए।",
            )
        if contains(
            text,
            "monday",
            "tuesday",
            "wednesday",
            "thursday",
            "friday",
            "saturday",
            "sunday",
            "next week",
        ):
            raise Clarify(
                "Please say today, tomorrow or an exact date.",
                "आज, कल या पूरी तारीख बताइए।",
            )
        day = appointment_day(raw, today)
        try:
            hour = appointment_hour(raw)
        except Clarify:
            if not repair:
                raise
            # Retain independently validated fields, never infer an AM time from PM.
            hour = None
        else:
            if hour is None:
                hour = self.hour
        clean = re.sub(r"\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}", " ", raw)
        # Remove explicit times before grouping adjacent postal digits.
        clean = re.sub(r"(?i)\b\d{1,2}:\d{2}\b", " ", clean)
        digits = normalize(clean)
        try:
            tail = re.split(
                r"(?:^| )(?:pin|पिन|pincode|पिनकोड)(?: code| कोड)? ", digits
            )[-1]
            sequence = "".join(NUMBERS.get(g, g) for g in expand_digits(tail.split()))
            if repair and sequence.isdecimal() and len(sequence) > 6:
                raise Clarify("Repeat the six digits.", "छह अंक फिर से बताइए।")
            pin = postal_pin(digits) or self.pin
        except Clarify:
            if not repair:
                raise
            pin = None
        return Draft(
            pin=pin, day=day or self.day, hour=hour, tests=parse_tests(text, self.tests)
        )

    def missing(self):
        for name, value in (
            ("test name for each person", self.tests),
            ("six-digit postal PIN", self.pin),
            ("collection date", self.day),
            ("time from 8 to 11 AM IST", self.hour),
        ):
            if value is None or value == {}:
                return name
        return None


def catalog_answer(text: str, *, hindi=False, context=()) -> str:
    """Only quote verified catalog fields, including for a follow-up question."""
    text = normalize(text)
    names = (
        list(dict.fromkeys(token for token in entities(text) if token in CATALOG))
        or context
    )
    if not names or contains(text, *UNSUPPORTED):
        return (
            "किस टेस्ट की जानकारी चाहिए?" if hindi else "Which test are you asking about?"
        )
    if contains(text, "fasting", "फास्टिंग", "khali pet", "खाली पेट"):
        return (
            "मेरे पास खाली पेट आने की पक्की जानकारी नहीं है। लैब से पुष्टि कर लीजिए।"
            if hindi
            else "I don't have verified fasting instructions. Please check with the lab."
        )
    if contains(text, "prep", "preparation", "तैयारी"):
        if len(names) != 1:
            return (
                "किस एक टेस्ट की तैयारी पूछ रहे हैं?"
                if hindi
                else "Which one test should I check preparation for?"
            )
        name = names[0]
        if hindi:
            return {
                "CBC": "CBC के लिए टेस्ट की पर्ची साथ रखिए।",
                "Thyroid": "Thyroid profile के लिए पूरे पैनल की पर्ची साथ रखिए।",
                "HbA1c": "HbA1c के लिए कलेक्शन का रेफरेंस साथ रखिए।",
            }[name]
        return f"{name}. {CATALOG[name].preparation}"
    if contains(
        text,
        "price",
        "cost",
        "how much",
        "kitna",
        "kitne",
        "kitni",
        "कितना",
        "कितनी",
        "कितने",
        "rate",
        "charge",
        "charges",
        "daam",
        "कीमत",
        "दाम",
        "फीस",
        "paise",
        "पैसे",
        "प्राइस",
    ) and not contains(text, "turnaround", "sample", "report", "रिपोर्ट"):
        return " ".join(
            (
                f"{name} के {CATALOG[name].price} रुपये लगेंगे।"
                if hindi
                else f"{name} costs {CATALOG[name].price} rupees."
            )
            for name in names
        )
    if contains(text, "report", "रिपोर्ट", "turnaround", "how long"):
        return " ".join(
            (
                f"{name} की रिपोर्ट {CATALOG[name].turnaround.split()[0]} घंटे में मिलती है।"
                if hindi
                else f"The {name} report takes {CATALOG[name].turnaround}."
            )
            for name in names
        )
    if len(names) == 1:
        name = names[0]
        fact = CATALOG[name]
        if hindi:
            return f"जी, {name} होता है। इसके {fact.price} रुपये लगेंगे। खून का सैंपल लेते हैं और रिपोर्ट {fact.turnaround.split()[0]} घंटे में आती है।"
        return f"Yes, we offer {name} for {fact.price} rupees. We take a blood sample. The report takes {fact.turnaround}."
    if hindi:
        return (
            " ".join(
                f"{name} के {CATALOG[name].price} रुपये। रिपोर्ट {CATALOG[name].turnaround.split()[0]} घंटे में।"
                for name in names
            )
            + " खून का सैंपल लेते हैं।"
        )
    return (
        ". ".join(
            f"{name}: {CATALOG[name].price} rupees, {CATALOG[name].sample}, {CATALOG[name].turnaround}"
            for name in names
        )
        + "."
    )
