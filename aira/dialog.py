"""Per-call demo workflow. The model may propose an intent, never a write."""

from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from aira.details import (
    CATALOG,
    ECG,
    PEOPLE,
    UNSUPPORTED,
    Clarify,
    Draft,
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
]
YES = {
    "confirm",
    "i confirm",
    "yes confirm",
    "haan confirm",
    "confirm karo",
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
    "full": "That slot is full. Please choose another time.",
    "unsupported": "Home collection is unavailable there. Please use a covered demo PIN.",
    "invalid_time": "Please choose a future date and a slot at 8, 9, 10 or 11 AM IST.",
    "stale": "The booking changed. Please verify the current version again.",
    "unverified": "Please check your demo booking reference and verification code.",
    "failed": "I couldn't check the lab. Please try again.",
    "conflict": "That request conflicts with an earlier one. Please check the booking.",
}
VERIFY = "Please say your six-digit demo booking reference and four-digit demo code."
UNCERTAIN = "I couldn't verify the result. Please say check again. Don't book twice."
HELP = "Please ask about demo tests, home collection, a report or a simulated callback."


TEST_MENU = (
    "Which test would you like? This demo offers CBC, Thyroid profile and HbA1c."
)
ECG_UNAVAILABLE = (
    "ECG isn't available in this demo. We offer CBC, Thyroid profile and HbA1c."
)
ECG_FOLLOWUP = "I can't book ECG here. Say callback to request a simulated follow-up."
RECOVER = "Sorry, I misunderstood. Which test were you asking about?"
ECG_CONTINUATION = "You wanted to book ECG. This demo doesn't offer it."
EDIT_HELP = "Please clarify which detail to change. No changes made."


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
    "karwana hai",
}


def off_topic(text):
    # A form of address or complaint alone does not identify a patient.
    if any(token in CATALOG for token in entities(text)):
        return False
    return contains(
        text,
        "pagal",
        "पागल",
        "teri",
        "तेरी",
        "tumhari",
        "तुम्हारी",
        "समझ नहीं",
        "samajh nahi",
        "गलत समझा",
        "गलत समझी",
        "you misunderstood",
        "what do you mean",
    ) or text in {"bhai", "भाई"}


class Proposal(Tool):
    key: UUID
    change: Change
    text: str


def route(text: str) -> Intent:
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
        "कौन सा टेस्ट",
    ):
        return "clarify"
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
    if contains(text, "callback", "call back", "agent", "human", "कॉल बैक", "कॉलबैक"):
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
    ):
        return "catalog"
    if contains(text, "status", "report", "रिपोर्ट", "स्टेटस"):
        return "report"
    if contains(text, "cover", "coverage", "covered", "serviceable", "serve", "कवरेज"):
        return "coverage"
    if contains(
        text,
        "book",
        "booking",
        "appointment",
        "collection",
        "ghar",
        "karwana",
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


def summary(change):
    if change.action == "callback":
        return "Save a simulated callback request only? Say confirm."
    ref = change.identity.reference if change.identity else ""
    if change.action == "cancel":
        return f"Cancel demo booking {' '.join(ref)}? Say confirm."
    visit = change.visit
    people = ", ".join(
        f"{PEOPLE[name]} {' and '.join(group)}" for name, group in visit.tests.items()
    )
    verb = "Book" if change.action == "book" else f"Move {' '.join(ref)} to"
    return f"{verb} home collection, {visit.day:%d %b %Y}, {visit.hour} AM IST, PIN {' '.join(visit.pin)}. {people}. Say confirm."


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
        self.last_ecg = False
        self.recovering = False

    def playback(self, key, text, interrupted):
        """Only the current complete spoken proposal can arm confirmation."""
        if self.pending and self.pending.key == key:
            self.played = (
                key if not interrupted and text.strip() == self.pending.text else None
            )

    def clear(self):
        self.action = self.identity = self.version = self.pending = self.played = None
        self.draft = Draft()

    def outcome(self, result: Result):
        if result.status in {"missing", "failed", "uncertain"}:
            return UNCERTAIN
        self.in_flight = None
        if result.status in ERRORS:
            if result.status == "stale":
                self.clear()
            return ERRORS[result.status]
        self.clear()
        if result.status == "requested":
            return "Demo callback request saved. No call or transfer was made."
        if result.status in {"booked", "cancelled", "rescheduled"} and result.reference:
            return (
                f"Demo visit {result.status}. Reference {' '.join(result.reference)}."
            )
        return HELP

    async def respond(
        self, raw: str, *, heard: UUID | None = None, classify=None
    ) -> str:
        """heard is captured at caller speech onset, before recognition finishes."""
        text = normalize(raw)
        if self.in_flight:
            return self.outcome(await self.send(Receipt(key=self.in_flight)))
        previous_ecg, self.last_ecg = self.last_ecg, False
        was_recovering, self.recovering = self.recovering, False
        prior, played = self.pending, self.played
        self.pending = self.played = None
        if text in YES and prior and prior.key == played == heard:
            # Set before awaiting I/O. A cancelled speech must not reissue a write.
            self.in_flight = prior.key
            return self.outcome(
                await self.send(Apply(key=prior.key, change=prior.change))
            )
        if text in NO:
            self.clear()
            return "Draft discarded. No change made."
        if text in YES or text in {
            "haan ji",
            "हाँ जी",
            "हां जी",
            "yes",
            "haan",
            "हाँ",
            "हां",
        }:
            if not prior:
                return "Please give the details first. No changes made."
            return await self.propose(prior.change)
        try:
            intent = route(text)
            # A split request can arrive as "ECG ka" and then "test karwana hai".
            # Never turn a missing catalog entry into an edit or a partial booking.
            if intent in {"book", "details", "catalog", "reschedule"}:
                if contains(text, *ECG) or (previous_ecg and text in TEST_FRAGMENTS):
                    self.last_ecg = True
                    if previous_ecg and text in TEST_FRAGMENTS:
                        return ECG_CONTINUATION
                    return ECG_FOLLOWUP if previous_ecg else ECG_UNAVAILABLE
                if contains(text, *UNSUPPORTED) and intent != "catalog":
                    return "That test isn't available in this demo. " + TEST_MENU
            if intent == "details" and off_topic(text):
                self.recovering = not was_recovering
                return HELP if was_recovering else RECOVER
            if not self.action and text in TEST_FRAGMENTS:
                return TEST_MENU
            if (
                intent == "details"
                and classify
                and not self.action
                and not digit_groups(text)
            ):
                intent = await classify(raw)
            return await self.handle(raw, text, intent)
        except Clarify as exc:
            return str(exc)

    async def handle(self, raw, text, intent):
        if contains(text, "atm", "otp", "bank", "password", "बैंक", "ओटीपी"):
            return (
                "Please use fictional postal details only. Never share private codes."
            )
        if intent == "clarify":
            return HELP
        if intent == "catalog":
            return catalog_answer(text)
        if intent == "coverage" or self.action == "coverage" and intent == "details":
            try:
                pin = postal_pin(text)
            except Clarify:
                if not self.action:
                    self.action = "coverage"
                self.last_pin = None
                return (
                    "Please repeat the demo postal PIN in two groups of three digits."
                )
            if not pin:
                if not self.action:
                    self.action = "coverage"
                return "Please give a six-digit demo postal PIN."
            if self.action == "coverage":
                self.action = None
            self.last_pin = pin
            if not self.action:
                self.draft = self.draft.model_copy(update={"pin": pin})
            return (
                "Demo home collection is available there."
                if pin in AREAS
                else "That area is outside demo coverage."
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
                return VERIFY
            identity = Lookup(reference=refs[0], code=codes[0])
            current = await self.send(identity)
            if current.status != "active":
                return ERRORS.get(current.status, "That demo booking is inactive.")
            if self.action == "report":
                self.clear()
                return (
                    "Demo report ready."
                    if current.ready
                    else "Demo report is not ready yet."
                )
            self.identity = identity
            self.version = current.version
            self.draft = Draft.model_validate(current.visit.model_dump())
            if self.action == "reschedule":
                return "Verified. Please give the new collection date or time."
            return await self.propose(
                Change(action="cancel", identity=identity, version=current.version)
            )
        if self.action in {"cancel", "callback"}:
            self.clear()
            return "Please repeat the request. No changes made."

        today = self.clock().astimezone(IST).date()
        if contains(text, "repeat", "रिपीट", "दोहराओ", "phir se", "फिर से") and contains(
            text, "pin", "पिन", "pincode"
        ):
            pin = postal_pin(text) if digit_groups(text) else self.last_pin
            if pin in AREAS:
                self.last_pin = pin
                return f"Demo postal PIN {' '.join(pin)}."
            return "Please use a covered fictional postal PIN."
        if intent == "book" and not self.action:
            self.action = "book"
        if (
            self.action == "reschedule"
            and self.identity
            and contains(text, "reference", "booking id", "रेफरेंस")
        ):
            self.clear()
            return "Please start the change again for that reference."
        updated = self.draft.revise(raw, today, repair=True)
        if self.action in {"book", "reschedule"} and updated.tests and not updated.pin:
            repeated = (
                self.draft.tests
                and not self.draft.pin
                and any(len(group) >= 5 for group in digit_groups(text))
            )
            self.draft = updated
            self.last_pin = None
            if repeated:
                return (
                    "Please repeat the demo postal PIN in two groups of three digits."
                )
            return "Please give the six-digit demo postal PIN, one digit at a time."
        if (
            self.action in {"book", "reschedule"}
            and updated.tests
            and updated.day
            and updated.hour is None
        ):
            self.draft = updated
            return "Please give the time from 8 to 11 AM IST."

        if updated == self.draft and not contains(
            text, "repeat", "दोहराओ", "रिपीट", "book", "बुक"
        ):
            if not self.draft.tests and self.action in {None, "book"}:
                return TEST_MENU
            return EDIT_HELP
        self.draft = updated
        self.last_pin = updated.pin
        if not self.action:
            if any(word in CATALOG for word in entities(text)):
                return catalog_answer(text)
            return "Details noted. Say book home collection to start a demo booking."
        if missing := self.draft.missing():
            return f"Please give the {missing}."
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
            return ERRORS.get(result.status, HELP)
        text = summary(change)
        if len(text) > 180:
            return "Too many details to read safely. Please simplify the request."
        self.pending = Proposal(key=uuid4(), change=change, text=text)
        return text
