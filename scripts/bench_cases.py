"""Frozen synthetic references. Every derivative inherits its source split."""

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class Case:
    name: str
    prefix: str
    gap_ms: int
    suffix: str  # Empty means the caller finished before the gap.
    # Each expected snapshot is (PIN, ISO date, local hour, per-person tests).
    before: tuple | None = None
    edit: str = ""
    after: tuple | None = None
    confirmation: str = ""
    fact: str = ""
    split: Literal["dev", "holdout"] = "dev"

    @property
    def utterance(self):
        return f"{self.prefix} {self.suffix}".strip()


DAY = "2030-02-01"
NEXT = "2030-02-02"
CASES = (
    Case(
        "family",
        "Kal subah 8 baje mera CBC aur mummy ka thyroid ghar pe book karo PIN 110",
        850,
        "001",
        ("110001", DAY, 8, {"self": ["CBC"], "mother": ["Thyroid"]}),
        "Ruko mummy ka thyroid nahi HbA1c aur 9 baje kar do",
        ("110001", DAY, 9, {"self": ["CBC"], "mother": ["HbA1c"]}),
        "confirm",
    ),
    Case(
        "ack",
        "Book my CBC tomorrow at ten PIN one one zero",
        720,
        "zero zero two",
        ("110002", DAY, 10, {"self": ["CBC"]}),
        confirmation="haan ji",
    ),
    Case(
        "address",
        "Demo address Rose Lane house seven coverage PIN 400",
        960,
        "001",
        fact="Demo home collection is available there.",
    ),
    Case(
        "quote",
        "CBC ka price",
        700,
        "",
        fact="CBC: 350 rupees, blood, 6 hours.",
    ),
    Case(
        "unknown",
        "MRI price",
        650,
        "",
        fact="I don't have verified details for that test. Would you like a demo callback?",
    ),
    Case(
        "date",
        "Book for papa HbA1c parso 11 baje PIN 110001",
        800,
        "",
        ("110001", NEXT, 11, {"father": ["HbA1c"]}),
        "Kal subah 10 baje",
        ("110001", DAY, 10, {"father": ["HbA1c"]}),
        "confirm",
    ),
    Case(
        "early",
        "Ghar pe kal 9 baje mummy CBC pin",
        630,
        "110002",
        ("110002", DAY, 9, {"mother": ["CBC"]}),
        confirmation="early",
    ),
    Case(
        "pause",
        "Book my thyroid",
        780,
        "tomorrow at eight PIN 400001",
        ("400001", DAY, 8, {"self": ["Thyroid"]}),
        confirmation="confirm",
    ),
    Case(
        "move",
        "Kal ghar pe papa CBC aur mera thyroid 10 baje PIN 400",
        1100,
        "001",
        ("400001", DAY, 10, {"father": ["CBC"], "self": ["Thyroid"]}),
        "Papa CBC nahi HbA1c 11 baje",
        ("400001", DAY, 11, {"father": ["HbA1c"], "self": ["Thyroid"]}),
        "confirm",
        split="holdout",
    ),
    Case(
        "outside",
        "Home collection coverage PIN 999999",
        950,
        "",
        fact="That area is outside demo coverage.",
        split="holdout",
    ),
)
