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
        preparation="Bring the demo test slip.",
    ),
    "Thyroid": Fact(
        price=700,
        sample="blood",
        turnaround="24 hours",
        preparation="Bring the demo order for the full panel.",
    ),
    "HbA1c": Fact(
        price=550,
        sample="blood",
        turnaround="12 hours",
        preparation="Keep the demo collection reference handy.",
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
PEOPLE = {"self": "You", "mother": "Mother", "father": "Father"}
FAMILY_LIMIT = "The demo supports you, mother and father only."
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
UNSUPPORTED = (
    *ECG,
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


def entities(text):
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
        raise Clarify("Please say the old test, nahi, then the replacement test.")
    owner = None
    removed = False
    for i, token in enumerate(tokens):
        if token in PEOPLE:
            owner = token
        # "CBC for mother" and "mummy ka CBC" are both valid.
        if token in CATALOG and tokens[i + 1 : i + 2] == ["for"]:
            after = tokens[i + 2 : i + 4]
            owner = next((name for name in reversed(after) if name in PEOPLE), owner)
        if token not in CATALOG:
            continue
        if not owner and len(previous) > 1:
            raise Clarify(
                "Kiska test change karna hai? Please say the person and test."
            )
        person = owner or next(iter(previous), "self")
        group = list(result.get(person, ()))
        if replace:
            if len(group) != 1:
                raise Clarify("Please say exactly which test to replace.")
            group.clear()
        if (i + 1 < len(tokens) and tokens[i + 1] in NEGATE) or (
            i and tokens[i - 1] in ("remove", "हटाओ")
        ):
            if token not in group and previous:
                raise Clarify(
                    "Old test match nahi hua. Please repeat the person and tests."
                )
            if token in group:
                group.remove(token)
            removed = True
        elif token not in group:
            group.append(token)
        result[person] = tuple(group)
    if removed and any(not group for group in result.values()):
        raise Clarify("Replacement test ka naam bhi batayein.")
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
            raise Clarify("Please repeat a valid date.") from e
    if len(days) > 1:
        raise Clarify("Please give one date.")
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
        raise Clarify("Demo slots are 8, 9, 10 or 11 AM IST. Choose a full hour.")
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
        raise Clarify("Please say one collection time.")
    if hours and not hours.issubset(HOURS):
        raise Clarify("Please choose 8, 9, 10 or 11 AM IST.")
    return next(iter(hours), None)


def postal_pin(text):
    """Refuse partial or conflicting groups instead of completing them by guess."""
    pins = [value for value in digit_groups(text) if len(value) >= 5]
    if len(pins) == 1 and len(pins[0]) == 6:
        return pins[0]
    if pins or contains(text, "pin", "पिन", "पिनकोड", "pincode", "postal"):
        raise Clarify("Please say one six-digit demo postal PIN.")
    return None


class Draft(Tool):
    pin: str | None = None
    day: date | None = None
    hour: int | None = None
    tests: dict[Person, tuple[Test, ...]] = Field(default_factory=dict)

    def revise(self, raw: str, today: date, *, repair=False):
        text = normalize(raw)
        if contains(
            text,
            "blood test",
            "blood work",
            "ब्लड टेस्ट",
            "sugar",
            "शुगर",
            "diabetes",
            *UNSUPPORTED,
        ):
            raise Clarify("Please clarify the exact demo test before we continue.")
        # "Bhai, mera CBC" addresses the listener. "Bhai ka CBC" names a patient.
        family_text = re.sub(
            r"^(?:bhai|भाई) (?=mera |मेरे |मेरा |मुझे |meri |मेरी |mujhe )", "", text
        )
        if contains(
            family_text,
            "sister",
            "brother",
            "wife",
            "husband",
            "बहन",
            "भाई",
            "bhai",
            "behen",
            "पत्नी",
        ):
            raise Clarify(FAMILY_LIMIT)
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
            raise Clarify("Please say today, tomorrow or an exact date.")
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
                raise Clarify("Repeat the six digits.")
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
            ("six-digit demo postal PIN", self.pin),
            ("collection date", self.day),
            ("time from 8 to 11 AM IST", self.hour),
        ):
            if value is None or value == {}:
                return name
        return None


def catalog_answer(text: str) -> str:
    """The demo catalog is the only source for quoted prices or preparation."""
    text = normalize(text)
    names = list(dict.fromkeys(token for token in entities(text) if token in CATALOG))
    if not names or contains(text, *UNSUPPORTED):
        return "I don't have verified details for that test. Would you like a demo callback?"
    if contains(text, "prep", "preparation", "fasting", "तैयारी", "फास्टिंग", "khali pet"):
        if len(names) != 1:
            return "Which one test should I check preparation for?"
        return f"{names[0]} demo instructions: {CATALOG[names[0]].preparation} For medical guidance, ask the lab."
    return (
        ". ".join(
            f"{name}: {CATALOG[name].price} rupees, {CATALOG[name].sample}, {CATALOG[name].turnaround}"
            for name in names
        )
        + "."
    )
