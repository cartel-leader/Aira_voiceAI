"""Per-call turn decisions. LiveKit owns the timers and media buffers."""

import re
import unicodedata

NORMAL_DELAY = 0.5
DIGIT_DELAY = 1.4
DIGITS = {
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "oh",
    "shunya",
    "ek",
    "do",
    "teen",
    "chaar",
    "char",
    "paanch",
    "panch",
    "chhe",
    "che",
    "saat",
    "aath",
    "nau",
    "शून्य",
    "जीरो",
    "ज़ीरो",
    "एक",
    "दो",
    "तीन",
    "चार",
    "पाँच",
    "पांच",
    "छह",
    "सात",
    "आठ",
    "नौ",
}
REPEATS = {"double": 2, "डबल": 2, "triple": 3, "ट्रिपल": 3, "ट्रिप्पल": 3}
PIN = re.compile(r"(?:^|\s)(?:pin|पिन|postal)\s*(?:code|कोड)?(?:\s|$)")


def words(text):
    return "".join(
        " " if unicodedata.category(ch).startswith("P") else ch
        for ch in text.casefold()
    ).split()


def expand_digits(tokens):
    """Expand only a single spoken digit, keeping zeroes and word boundaries."""
    expanded = []
    for token in tokens:
        if (
            expanded
            and expanded[-1] in REPEATS
            and (token in DIGITS or (len(token) == 1 and token.isdecimal()))
        ):
            count = REPEATS[expanded.pop()]
            expanded.extend([token] * count)
        else:
            expanded.append(token)
    return expanded


def endpoint_delay(text):
    """Allow a bounded pause inside a six-digit PIN or a spoken number."""
    tokens = expand_digits(words(text))
    if tokens and tokens[-1] in REPEATS:
        return DIGIT_DELAY
    count = 0
    for token in reversed(tokens):
        if token.isdecimal():
            count += len(token)
        elif token in DIGITS:
            count += 1
        else:
            break
    if count >= 6:
        return NORMAL_DELAY
    # A dangling possessive often precedes the test or another family member.
    if len(tokens) > 1 and tokens[-1] in {"ka", "ki", "ke", "का", "की", "के"}:
        return 1.2
    joined = " ".join(tokens)
    if (
        tokens
        and tokens[-1] in {"thyroid", "थायरॉइड", "थायराइड", "cbc", "hba1c"}
        and ({"book", "बुक", "collection", "कलेक्शन"} & set(tokens))
        and not any(t.isdecimal() for t in tokens)
    ):
        return 0.9
    # A lone Hindi "do" may be a verb, e.g. "cancel kar do".
    if count >= 2 or (count and tokens[-1].isdecimal()):
        return DIGIT_DELAY
    if PIN.search(joined) and (
        count or tokens[-1] in {"pin", "पिन", "code", "कोड", "hai", "है"}
    ):
        return DIGIT_DELAY
    return NORMAL_DELAY


class TurnPolicy:
    def __init__(self, session):
        self.session = session
        self.overlap = False
        session.on("user_state_changed", self.speech_started)
        self.delay = NORMAL_DELAY
        self.pending = ""
        session.on("conversation_item_added", self.committed)

    def committed(self, event):
        if event.item.type == "message" and event.item.role == "user":
            self.pending = ""
            self.set_delay(NORMAL_DELAY)

    def set_delay(self, delay):
        if self.delay != delay:
            self.session.update_options(endpointing_opts={"min_delay": delay})
            self.delay = delay

    def final(self, text):
        self.pending = f"{self.pending} {text}".strip()
        self.set_delay(endpoint_delay(self.pending))

    def speech_started(self, event):
        # Recognition may finish after playout. Classify by onset, not arrival.
        if event.new_state == "speaking":
            self.overlap = self.session.agent_state == "speaking"

    def accept(self, text, *, final):
        normalized = " ".join(words(text))
        if not normalized or normalized in NOISE:
            return False
        if self.overlap and normalized in ACKNOWLEDGEMENTS:
            return False
        if final:
            self.final(text)
        return True


ACKNOWLEDGEMENTS = {
    "haan",
    "han",
    "haan ji",
    "han ji",
    "haanji",
    "जी",
    "हाँ",
    "हां",
    "हाँ जी",
    "हां जी",
    "हांजी",
    "जी हाँ",
    "जी हां",
    "ji",
    "hmm",
    "mhm",
    "uh huh",
    "okay",
    "ok",
    "अच्छा",
    "अच्छा जी",
    "yes",
}
NOISE = {"noise", "background noise", "breathing", "breath", "silence", "साँस", "शोर"}
