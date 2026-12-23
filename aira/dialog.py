"""Per-call demo workflow. The model may propose an intent, never a write."""

import re
from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from aira.details import (
    PEOPLE,
    PEOPLE_HI,
    Clarify,
    Draft,
    appointment_hour,
    catalog_answer,
    contains,
    digit_groups,
    entities,
    normalize,
    postal_pin,
)
from aira.lab import (
    AREAS,
    IST,
    Apply,
    Change,
    Check,
    Lookup,
    Receipt,
    Result,
    Tool,
    Visit,
)
from aira.lab_client import execute
from aira.reception import LINES, boundary, missing_test, tests_in, unavailable
from aira.turns import ACKNOWLEDGEMENTS

Intent = Literal[
    "book",
    "cancel",
    "reschedule",
    "report",
    "callback",
    "catalog",
    "coverage",
    "details",
    "clarify",
    "outside",
    "simulation",
    "unavailable",
    "medical",
    "help",
    "menu",
    "greeting",
    "thanks",
    "bye",
    "repair",
    "unknown_fact",
    "repeat",
]
YES = {
    "confirm",
    "i confirm",
    "yes confirm",
    "haan confirm",
    "confirm karo",
    "confirm kar do",
    "कन्फर्म कर दो",
    "कंफर्म कर दो",
    "confirm कर दो",
    "कन्फर्म",
    "कंफर्म",
    "हाँ कन्फर्म",
    "हां कन्फर्म",
    "हाँ confirm",
    "हां confirm",
    "confirm करो",
    "हाँ कंफर्म",
    "हां कंफर्म",
    "कन्फर्म करो",
    "कंफर्म करो",
}
NO = {"no", "nahi", "नहीं", "stop", "discard", "रहने दो", "rehne do", "never mind"}
EXISTING = {"cancel", "reschedule", "report"}
ERRORS = {
    "full": (
        "That slot is full. Please choose another time.",
        "उस समय की बुकिंग भर गई है। कोई और समय बताइए।",
    ),
    "unsupported": (
        "Home collection is unavailable there. Is there another postal PIN?",
        "वहाँ होम कलेक्शन उपलब्ध नहीं है। कोई और पोस्टल PIN है?",
    ),
    "invalid_time": (
        "Please choose a future slot at 8, 9, 10 or 11 AM IST.",
        "आने वाली तारीख और सुबह आठ, नौ, दस या ग्यारह बजे में से एक समय चुनिए।",
    ),
    "stale": (
        "The booking changed. Please verify it again.",
        "बुकिंग बदल गई है। दोबारा पुष्टि करनी होगी।",
    ),
    "unverified": (
        "Please check your booking reference and verification code.",
        "बुकिंग रेफरेंस और वेरिफिकेशन कोड फिर से जाँच लीजिए।",
    ),
    "failed": (
        "I couldn't reach the lab. Please try again.",
        "लैब से संपर्क नहीं हो पाया। फिर से कोशिश कीजिए।",
    ),
    "conflict": (
        "That conflicts with an earlier request. Please check the booking.",
        "पिछली रिक्वेस्ट से जानकारी मेल नहीं खाती। बुकिंग जाँच लीजिए।",
    ),
}
FIELDS = {
    "six-digit postal PIN": (
        "Please give the six-digit postal PIN, one digit at a time.",
        "आपके इलाके का छह अंकों वाला PIN एक एक अंक करके बताइए।",
    ),
    "collection date": ("What collection date works for you?", "किस दिन सैंपल लेना है?"),
    "time from 8 to 11 AM IST": (
        "Please choose a time from 8 to 11 AM IST.",
        "सुबह आठ से ग्यारह के बीच कितने बजे आना है?",
    ),
    "test name for each person": (
        "Which test would you like to book?",
        "कौन सा टेस्ट बुक करना है?",
    ),
}
RETRY_PIN = (
    "Please repeat the postal PIN in two groups of three digits.",
    "PIN ठीक से सुनाई नहीं दिया। तीन तीन अंक करके फिर से बताइए।",
)
TEST_FRAGMENTS = {
    "test",
    "टेस्ट",
    "test karwana hai",
    "test करवाना है",
    "टेस्ट करवाना है",
    "test karana hai",
    "टेस्ट कराना है",
    "test कराना है",
    "करवाना है",
    "मुझे टेस्ट करवाना है",
    "मुझे test करवाना है",
    "मुझे टेस्ट कराना है",
    "mujhe test karwana hai",
    "mujhe test karana hai",
    "i want a test",
    "i want to book a test",
    "book a test",
    "karwana hai",
}


def has_visit_details(raw, text):
    """A test plus a slot or postal PIN can be a request without the word book."""
    if contains(
        text,
        "today",
        "tomorrow",
        "aaj",
        "kal",
        "parso",
        "आज",
        "कल",
        "परसों",
        "pin",
        "postal",
        "pincode",
        "पिन",
        "पिनकोड",
    ) or re.search(r"\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}", raw):
        return True
    if any(len(group) == 6 for group in digit_groups(text)):
        return True
    try:
        return appointment_hour(raw) is not None
    except Clarify:
        # An invalid slot still belongs to the booking flow. Draft.revise
        # preserves the other fields and requests a valid time.
        return True


def needs_classifier(text, intent, names, scheduled):
    """Keep identifiers and routine field updates out of the model."""
    if contains(
        text,
        "pin",
        "postal",
        "pincode",
        "पिन",
        "पिनकोड",
        "reference",
        "code",
        "कोड",
        "address",
        "phone",
        "email",
    ):
        return False
    if any(len(group) >= 3 for group in digit_groups(text)):
        return False
    if names:
        # A conjunction with an unfamiliar item could hide a second test.
        if re.search(r"(?:^| )(?:and|aur|और) (?!\d)", text) and len(names) == 1:
            return True
        return intent == "details" and contains(
            text, "why", "मतलब", "meaning", "कैसे", "how", "what is", "क्या है"
        )
    if scheduled and intent in {"book", "details"}:
        return False
    if intent == "details":
        return not (digit_groups(text) and len(text.split()) <= 2)
    if intent == "book" and contains(
        text,
        "book a test",
        "book a blood test",
        "blood test",
        "blood work",
        "ब्लड टेस्ट",
        "test karwana",
        "टेस्ट करवाना",
    ):
        return False
    if intent in {"book", "catalog"}:
        return not (
            text in TEST_FRAGMENTS
            or text
            in {
                "book",
                "book it",
                "बुक करो",
                "book karo",
                "book home collection",
                "home collection",
                "price",
                "cost",
                "fasting",
                "charges",
            }
        )
    return False


class Proposal(Tool):
    key: UUID
    change: Change
    text: str


def route(text: str) -> Intent:
    if contains(
        text,
        "do not book",
        "don t book",
        "don t cancel",
        "do not cancel",
        "not booking",
        "नहीं करना",
        "mat karo",
        "मत करो",
    ):
        return "clarify"
    if contains(
        text,
        "callback",
        "call back",
        "speak to an agent",
        "talk to a human",
        "कॉल बैक",
        "कॉलबैक",
    ):
        return "callback"
    if contains(
        text,
        "reschedule",
        "move appointment",
        "move booking",
        "रीशेड्यूल",
        "रिशेड्यूल",
        "बुकिंग बदलना",
    ):
        return "reschedule"
    if contains(text, "cancel", "कैंसिल", "कैंसल", "रद्द"):
        return "cancel"
    if contains(
        text,
        "price",
        "prices",
        "cost",
        "charges",
        "rate",
        "fees",
        "turnaround",
        "कितना",
        "कितने",
        "कितनी",
        "kitna",
        "kitne",
        "kitni",
        "how much",
        "charge",
        "daam",
        "paisa",
        "paise",
        "report kab",
        "रिपोर्ट कब",
        "खाली पेट",
        "price list",
        "दाम",
        "कीमत",
        "प्राइस",
        "फीस",
        "prep",
        "preparation",
        "fasting",
        "तैयारी",
        "फास्टिंग",
        "khali pet",
        "how long",
        "how soon",
        "time for report",
        "get the report",
    ):
        return "catalog"
    if contains(text, "status", "report", "रिपोर्ट", "स्टेटस"):
        return "report"
    if contains(
        text,
        "cover",
        "coverage",
        "covered",
        "serviceable",
        "serve",
        "कवरेज",
        "service area",
        "come to my area",
        "do you do home collection",
        "do you offer home collection",
        "home collection karte",
        "home collection available",
        "होम कलेक्शन करते",
        "घर से सैंपल लेते",
        "ghar se sample lete",
    ):
        return "coverage"
    if contains(
        text,
        "book",
        "booking",
        "appointment",
        "i want to get",
        "i need a",
        "i want a",
        "get my",
        "collection",
        "ghar",
        "test kar do",
        "test kar dena",
        "test karo",
        "test कर दो",
        "टेस्ट कर दो",
        "टेस्ट कर देना",
        "टेस्ट करो",
        "karwana",
        "karwa",
        "karana",
        "कराना",
        "करवा",
        "करवानी",
        "chahiye",
        "चाहिए",
        "घर",
        "करवाना",
        "बुक",
        "बुकिंग",
        "कलेक्शन",
    ):
        return "book"
    if contains(text, "sample", "सैंपल"):
        return "catalog"
    return "details"


def summary(change, hindi):
    if change.action == "callback":
        return (
            "Save a callback request? This won't place a call. Say confirm.",
            "कॉल बैक की रिक्वेस्ट सेव करूँ? इससे कॉल नहीं लगेगी। सही है तो कन्फर्म बोलिए।",
        )[hindi]
    ref = " ".join(change.identity.reference) if change.identity else ""
    if change.action == "cancel":
        return (
            f"Cancel booking {ref}? Say confirm.",
            f"बुकिंग {ref} रद्द करूँ? सही है तो कन्फर्म बोलिए।",
        )[hindi]
    visit = change.visit
    parts = []
    for name, group in visit.tests.items():
        if hindi:
            parts.append(f"{PEOPLE_HI[name]} {' और '.join(group)}")
        else:
            person = "you" if name == "self" else "your " + PEOPLE[name].lower()
            parts.append(f"{' and '.join(group)} for {person}")
    tests = ", ".join(parts)
    slot = f"{visit.day:%d %b %Y}, {visit.hour} AM IST, PIN {' '.join(visit.pin)}"
    if hindi:
        verb = "होम कलेक्शन" if change.action == "book" else f"बुकिंग {ref} का नया समय"
        return f"{verb}, {slot}। {tests}। सही है तो कन्फर्म बोलिए।"
    verb = "Book" if change.action == "book" else f"Move {ref} to"
    return f"{verb} home collection, {slot}. {tests}. Say confirm."


class Desk:
    def __init__(self, send=execute, clock=lambda: datetime.now(IST)):
        self.send = send
        self.clock = clock
        self.draft = Draft()
        self.action = None
        self.identity = None
        self.version = None
        self.pending = None
        self.played = None
        self.in_flight = None
        self.last_pin = None
        self.unavailable = None
        self.focus = ()
        self.quote: Draft | None = None
        self.patient = None
        self.hindi = False
        self.previous = None

    def say(self, english, hindi):
        return hindi if self.hindi else english

    def ask_for(self, missing):
        if missing == "collection date" and self.draft.hour is not None:
            hour = self.draft.hour
            tests = tuple(
                dict.fromkeys(t for group in self.draft.tests.values() for t in group)
            )
            prompt = self.say(
                f"I have {', '.join(tests)} at {hour} AM. What collection date works for you?",
                f"{', '.join(tests)} के लिए सुबह {hour} बजे का समय नोट कर लिया। किस दिन आना है?",
            )
            if prompt != self.previous:
                return prompt
            return self.say(
                "I just need the date. Today, tomorrow or another day?",
                "बस तारीख बताइए। आज, कल या किसी और दिन?",
            )
        return FIELDS[missing][self.hindi]

    def playback(self, key, text, interrupted):
        """Only the current complete spoken proposal can arm confirmation."""
        if self.pending and self.pending.key == key:
            self.played = (
                key if not interrupted and text.strip() == self.pending.text else None
            )

    def clear(self):
        self.action = self.identity = self.version = self.pending = self.played = None
        self.draft = Draft()
        self.focus = ()
        self.quote = None
        self.unavailable = None
        self.patient = None
        self.last_pin = None

    def outcome(self, result: Result):
        if result.status in {"missing", "failed", "uncertain"}:
            return self.say(
                "I couldn't verify the result. Say check again. Please don't book twice.",
                "पुष्टि नहीं हो पाई। दोबारा बुक मत कीजिए। फिर से जाँचने के लिए चेक अगेन बोलिए।",
            )
        self.in_flight = None
        if result.status in ERRORS:
            if result.status == "stale":
                self.clear()
            return ERRORS[result.status][self.hindi]
        self.clear()
        if result.status == "requested":
            return self.say(
                "Callback request saved. No call or transfer was made.",
                "कॉल बैक की रिक्वेस्ट सेव हो गई। कोई कॉल ट्रांसफर नहीं हुई।",
            )
        if result.status in {"booked", "cancelled", "rescheduled"} and result.reference:
            ref = " ".join(result.reference)
            status = {
                "booked": "हो गई",
                "cancelled": "रद्द हो गई",
                "rescheduled": "बदल गई",
            }[result.status]
            return self.say(
                f"Visit {result.status}. Reference {ref}.",
                f"बुकिंग {status}। आपका रेफरेंस है {ref}।",
            )
        return LINES["clarify"][self.hindi]

    async def respond(
        self, raw: str, *, heard: UUID | None = None, classify=None, hindi=False
    ) -> str:
        self.hindi = hindi
        try:
            reply = await self._respond(raw, heard, classify)
        except Clarify as exc:
            reply = exc.hindi if self.hindi else str(exc)
        self.previous = reply
        return reply

    async def _respond(self, raw, heard, classify):
        """heard is captured at caller speech onset, before recognition finishes."""
        text = normalize(raw)
        if self.in_flight:
            return self.outcome(await self.send(Receipt(key=self.in_flight)))
        prior, played = self.pending, self.played
        self.pending = self.played = None
        if text in YES and prior and prior.key == played == heard:
            # Set before awaiting I/O. A cancelled speech must not reissue a write.
            self.in_flight = prior.key
            return self.outcome(
                await self.send(Apply(key=prior.key, change=prior.change))
            )
        if text in NO:
            active = self.action
            self.clear()
            return (
                self.say("No changes made.", "ठीक है, कोई बदलाव नहीं किया।")
                if active
                else self.say("All right.", "ठीक है।")
            )
        if text in YES or text in ACKNOWLEDGEMENTS:
            if self.previous in LINES["refocus"] and text not in YES:
                return LINES["menu"][self.hindi]
            if prior:
                return await self.propose(prior.change)
            if self.action == "book":
                if missing := self.draft.missing():
                    return self.ask_for(missing)
                if text in YES and self.unavailable is None:
                    # A side question invalidated the earlier consent. Read back
                    # again and require another confirmation after playout.
                    return await self.propose(
                        Change(
                            action="book",
                            visit=Visit.model_validate(self.draft.model_dump()),
                        )
                    )
            if text in YES:
                return self.say(
                    "There's no confirmed request to process. What would you like to do?",
                    "अभी पुष्टि के लिए कोई रिक्वेस्ट नहीं है। बताइए, क्या करना है?",
                )
            return self.say("What else can I help you with?", "जी, और क्या जानना चाहेंगे?")

        intent = boundary(raw, text)
        if intent:
            if intent == "outside" and self.previous in LINES["outside"]:
                return LINES["refocus"][self.hindi]
            if intent == "greeting" and self.previous:
                return self.say(
                    "Yes, I'm listening. How can I help?", "जी, सुन रही हूँ। बताइए।"
                )
            if intent == "repair" and self.previous == LINES["repair"][self.hindi]:
                intent = "help"
            return LINES[intent][self.hindi]
        names = tests_in(text)
        intent = route(text)
        missing = missing_test(text, raw)
        if missing is not None:
            repeated = missing == self.unavailable and self.previous != unavailable(
                missing, self.hindi, repeated=True
            )
            self.unavailable = missing
            self.focus = ()
            self.quote = None
            return unavailable(missing, self.hindi, repeated=repeated)
        followup = text in TEST_FRAGMENTS or text in {
            "book it",
            "book karo",
            "बुक करो",
            "isko book karo",
            "इसे बुक करो",
            "and the price",
            "how long",
            "how long does it take",
            "how much does it cost",
            "aur price",
            "aur cost",
            "and fasting",
            "how much",
            "कीमत",
            "kitna",
            "कितना",
            "price",
            "cost",
            "charges",
            "fasting",
        }
        if (
            (self.focus or self.unavailable is not None)
            and not names
            and intent == "catalog"
            and contains(
                text,
                "iska",
                "इसका",
                "uska",
                "उसका",
                "its",
                "it",
                "report kab",
                "रिपोर्ट कब",
                "kitna",
                "कितना",
                "how much",
                "how long",
                "खाली पेट",
                "khali pet",
            )
        ):
            followup = True
        if self.unavailable is not None and followup:
            if text in TEST_FRAGMENTS:
                name = self.unavailable
                return self.say(
                    f"I understand you'd like to book {name or 'that test'}. It isn't available. We offer CBC, Thyroid profile and HbA1c.",
                    f"आप {name or 'वो टेस्ट'} कराना चाहते हैं। यहाँ वो नहीं होता। हमारे पास CBC, Thyroid profile और HbA1c हैं।",
                )
            return unavailable(self.unavailable, self.hindi, repeated=True)
        scheduled = has_visit_details(raw, text)
        if text in {
            "repeat",
            "repeat that",
            "say that again",
            "फिर से बोलो",
            "दोहराओ",
            "phir se bolo",
            "रिपीट करो",
        }:
            intent = "repeat"
        elif (
            not followup
            and classify
            and needs_classifier(text, intent, names, scheduled)
        ):
            decision = await classify(raw)
            if decision == "details" and not names and not self.action:
                return LINES["clarify"][self.hindi]
            if (
                decision == "clarify"
                and not names
                and not self.action
                and not contains(
                    text,
                    "lab",
                    "लैब",
                    "test",
                    "tests",
                    "टेस्ट",
                    "booking",
                    "sample",
                    "report",
                    "collection",
                    "जांच",
                    "जाँच",
                )
            ):
                decision = "outside"
            intent = decision
        if intent == "repeat":
            if prior:
                return await self.propose(prior.change)
            return self.previous or LINES["clarify"][self.hindi]
        if intent == "unavailable":
            self.unavailable = ""
            self.focus = ()
            self.quote = None
            return unavailable("", self.hindi)
        if intent in LINES:
            return LINES[intent][self.hindi]
        if (
            not self.action
            and intent == "details"
            and scheduled
            and (names or self.quote)
        ):
            intent = "book"
        if not names and self.focus and text in TEST_FRAGMENTS:
            intent = "book"
        if not self.action and intent == "book" and self.quote:
            # Reuse the quoted visit only for the same tests and patient.
            # The new turn can override any slot field before read-back.
            relatives = {t for t in entities(text) if t in PEOPLE and t != "self"}
            if (not names or names == self.focus) and (
                not relatives or relatives == set(self.quote.tests)
            ):
                self.draft = self.quote
            self.quote = None
        if names:
            self.unavailable = None
            previous = self.quote if names == self.focus else None
            self.focus = names
            self.quote = None
            if not self.action and intent in {"details", "catalog"}:
                # A price question can contain slot details, but is never consent.
                today = self.clock().astimezone(IST).date()
                self.quote = self.draft.revise(raw, today, repair=True)
                if previous and self.quote.tests == previous.tests and not scheduled:
                    self.quote = previous
        if intent == "catalog" or (names and intent == "details" and not self.action):
            return catalog_answer(text, hindi=self.hindi, context=self.focus)
        if not names and not self.action and text in TEST_FRAGMENTS and not self.focus:
            if intent == "book":
                self.action = "book"
            return (
                LINES["menu"][self.hindi]
                + " "
                + FIELDS["test name for each person"][self.hindi]
            )
        return await self.handle(raw, text, intent)

    async def handle(self, raw, text, intent):
        if intent == "coverage" or self.action == "coverage" and intent == "details":
            try:
                pin = postal_pin(text)
            except Clarify:
                if not self.action:
                    self.action = "coverage"
                self.last_pin = None
                return RETRY_PIN[self.hindi]
            if not pin:
                if not self.action:
                    self.action = "coverage"
                return self.say(
                    "We offer home collection in selected areas. What's your six-digit postal PIN?",
                    "कुछ इलाकों में हम घर से सैंपल लेते हैं। आपके इलाके का छह अंकों का PIN क्या है?",
                )
            if self.action == "coverage":
                self.action = None
            self.last_pin = pin
            if not self.action:
                self.draft = self.draft.model_copy(update={"pin": pin})
                if self.quote:
                    self.quote = self.quote.model_copy(update={"pin": pin})
            return (
                self.say(
                    "Home collection is available there.", "जी, वहाँ होम कलेक्शन उपलब्ध है।"
                )
                if pin in AREAS
                else self.say(
                    "That area is outside our coverage.",
                    "उस इलाके में अभी होम कलेक्शन उपलब्ध नहीं है।",
                )
            )
        if intent == "callback":
            self.clear()
            self.action = "callback"
            return await self.propose(Change(action="callback"))
        if self.action == "coverage":
            self.action = None
        if intent in EXISTING and self.action != intent:
            self.clear()
            self.action = intent
        if self.action in EXISTING and not self.identity:
            numbers = digit_groups(text)
            refs = [n for n in numbers if len(n) == 6]
            codes = [n for n in numbers if len(n) == 4]
            if len(refs) != 1 or len(codes) != 1:
                return self.say(
                    "Please say your six-digit booking reference and four-digit verification code.",
                    "छह अंकों का बुकिंग रेफरेंस और चार अंकों का वेरिफिकेशन कोड बताइए।",
                )
            identity = Lookup(reference=refs[0], code=codes[0])
            current = await self.send(identity)
            if current.status != "active":
                return ERRORS.get(
                    current.status,
                    ("That booking is inactive.", "यह बुकिंग अब एक्टिव नहीं है।"),
                )[self.hindi]
            if self.action == "report":
                self.clear()
                return (
                    self.say("Your report is ready.", "आपकी रिपोर्ट तैयार है।")
                    if current.ready
                    else self.say(
                        "Your report is not ready yet.", "आपकी रिपोर्ट अभी तैयार नहीं है।"
                    )
                )
            self.identity = identity
            self.version = current.version
            self.draft = Draft.model_validate(current.visit.model_dump())
            if self.action == "reschedule":
                return self.say(
                    "Verified. Please give the new collection date or time.",
                    "बुकिंग मिल गई। नई तारीख या समय बताइए।",
                )
            return await self.propose(
                Change(action="cancel", identity=identity, version=current.version)
            )
        if self.action in {"cancel", "callback"}:
            self.clear()
            return self.say(
                "Please repeat the request. No changes made.",
                "कोई बदलाव नहीं किया। फिर से बताइए।",
            )

        today = self.clock().astimezone(IST).date()
        if contains(text, "repeat", "रिपीट", "दोहराओ", "phir se", "फिर से") and contains(
            text, "pin", "पिन", "pincode"
        ):
            pin = postal_pin(text) if digit_groups(text) else self.last_pin
            if pin in AREAS:
                self.last_pin = pin
                return (
                    self.say("Your postal PIN is ", "आपका पोस्टल PIN है ")
                    + " ".join(pin)
                    + "."
                )
            return self.say(
                "I don't have a covered postal PIN yet.",
                "अभी मेरे पास सेवा वाले इलाके का PIN नहीं है।",
            )
        if intent == "book" and not self.action:
            self.action = "book"
        if (
            self.action == "reschedule"
            and self.identity
            and contains(text, "reference", "booking id", "रेफरेंस")
        ):
            self.clear()
            return self.say(
                "Please start the change again for that reference.",
                "उस रेफरेंस के लिए बदलाव की रिक्वेस्ट फिर से कीजिए।",
            )
        # A relative and their test can arrive in different speech segments.
        if self.action == "book" and not self.draft.tests:
            people = {p for p in entities(text) if p in PEOPLE and p != "self"}
            if not tests_in(text):
                if len(people) > 1:
                    self.patient = None
                    return FIELDS["test name for each person"][self.hindi]
                if people:
                    self.patient = next(iter(people))
            elif self.patient and not people and "self" not in entities(text):
                raw = f"my {self.patient} {raw}"
        updated = self.draft.revise(raw, today, repair=True)
        if updated.tests:
            self.patient = None
        if self.action in {"book", "reschedule"} and updated.tests and not updated.pin:
            repeated = (
                self.draft.tests
                and not self.draft.pin
                and any(len(group) >= 5 for group in digit_groups(text))
            )
            self.draft = updated
            self.last_pin = None
            if repeated:
                return RETRY_PIN[self.hindi]
            return FIELDS["six-digit postal PIN"][self.hindi]
        if (
            self.action in {"book", "reschedule"}
            and updated.tests
            and updated.day
            and updated.hour is None
        ):
            self.draft = updated
            self.last_pin = updated.pin
            return FIELDS["time from 8 to 11 AM IST"][self.hindi]

        if updated == self.draft and intent != "book":
            if self.action == "book" and (missing := self.draft.missing()):
                return self.ask_for(missing)
            return LINES["clarify"][self.hindi]
        self.draft = updated
        self.last_pin = updated.pin
        if not self.action:
            self.action = "book"
            return self.say(
                "Which test would you like to book for home collection?",
                "होम कलेक्शन के लिए कौन सा टेस्ट बुक करना है?",
            )
        if missing := self.draft.missing():
            return self.ask_for(missing)
        return await self.propose(
            Change(
                action=self.action,
                visit=Visit.model_validate(self.draft.model_dump()),
                identity=self.identity,
                version=self.version,
            )
        )

    async def propose(self, change):
        result = await self.send(Check(change=change))
        if result.status != "available":
            if result.status == "stale":
                self.clear()
            return ERRORS.get(result.status, LINES["clarify"])[self.hindi]
        text = summary(change, self.hindi)
        if len(text) > 180:
            return self.say(
                "That is too long to read back safely. Please request fewer tests at once.",
                "पूरी जानकारी एक बार में नहीं पढ़ पाऊँगी। कुछ कम टेस्ट एक साथ बताइए।",
            )
        self.pending = Proposal(key=uuid4(), change=change, text=text)
        return text
