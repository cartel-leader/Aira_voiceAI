"""Typed tools and a single-instance SQLite store for a fictional home lab."""

import secrets
import sqlite3
from contextlib import closing
from datetime import date, datetime, time
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator

IST = ZoneInfo("Asia/Kolkata")
AREAS = {"110001", "110002", "400001"}
HOURS = (8, 9, 10, 11)
Test = Literal["CBC", "Thyroid", "HbA1c"]
Person = Literal[
    "self",
    "mother",
    "father",
    "brother",
    "sister",
    "wife",
    "husband",
    "son",
    "daughter",
]
Ref = Annotated[str, Field(pattern=r"^[0-9]{6}$")]


class Tool(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Visit(Tool):
    pin: Ref
    day: date
    hour: int = Field(strict=True, ge=0, le=23)
    tests: dict[Person, tuple[Test, ...]] = Field(min_length=1)

    @model_validator(mode="after")
    def distinct_tests(self):
        if any(
            not group or len(set(group)) != len(group) for group in self.tests.values()
        ):
            raise ValueError("Each person needs a nonempty list of distinct tests")
        return self


class Lookup(Tool):
    kind: Literal["lookup"] = "lookup"
    reference: Ref
    code: SecretStr


class Change(Tool):
    action: Literal["book", "reschedule", "cancel", "callback"]
    visit: Visit | None = None
    identity: Lookup | None = None
    version: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def valid_shape(self):
        existing = self.action in {"reschedule", "cancel"}
        needs_visit = self.action in {"book", "reschedule"}
        if (self.identity is not None) != existing or (
            self.version is not None
        ) != existing:
            raise ValueError(
                "Changes to an existing visit require verification and version"
            )
        if (self.visit is not None) != needs_visit:
            raise ValueError("Unexpected or missing visit")
        return self


class Check(Tool):
    kind: Literal["check"] = "check"
    change: Change


class Receipt(Tool):
    kind: Literal["receipt"] = "receipt"
    key: UUID


class Apply(Tool):
    kind: Literal["apply"] = "apply"
    key: UUID
    change: Change


Request = Annotated[Lookup | Check | Receipt | Apply, Field(discriminator="kind")]


class Result(Tool):
    status: Literal[
        "available",
        "full",
        "unsupported",
        "invalid_time",
        "unverified",
        "stale",
        "booked",
        "rescheduled",
        "cancelled",
        "requested",
        "missing",
        "conflict",
        "active",
        "failed",
        "uncertain",
    ]
    reference: Ref | None = None
    visit: Visit | None = None
    version: int | None = None
    ready: bool = False


SCHEMA = """
CREATE TABLE IF NOT EXISTS bookings(
    ref TEXT PRIMARY KEY, visit TEXT NOT NULL, slot TEXT, version INTEGER NOT NULL,
    ready INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS one_visit ON bookings(slot) WHERE slot IS NOT NULL;
CREATE TABLE IF NOT EXISTS callbacks(id TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS receipts(id TEXT PRIMARY KEY, request TEXT, response TEXT);
"""


class Lab:
    """A slot covers one household. A cancelled row releases its unique slot."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with closing(sqlite3.connect(path)) as db:
            db.executescript(SCHEMA)

    def run(self, tool: Request, *, now: datetime | None = None) -> Result:
        with closing(sqlite3.connect(self.path, timeout=2)) as db, db:
            if isinstance(tool, Lookup):
                return self._lookup(db, tool)
            if isinstance(tool, Apply):
                # Serialize check + write, including the receipt, across connections.
                db.execute("BEGIN IMMEDIATE")
            if isinstance(tool, (Apply, Receipt)):
                row = db.execute(
                    "SELECT request,response FROM receipts WHERE id=?", (str(tool.key),)
                ).fetchone()
                if row:
                    if (
                        isinstance(tool, Apply)
                        and tool.change.identity
                        and tool.change.identity.code.get_secret_value() != "2468"
                    ):
                        return Result(status="unverified")
                    if (
                        isinstance(tool, Apply)
                        and row[0] != tool.change.model_dump_json()
                    ):
                        return Result(status="conflict")
                    return Result.model_validate_json(row[1])
                if isinstance(tool, Receipt):
                    return Result(status="missing")
            change = tool.change
            current = now.astimezone(IST) if now else datetime.now(IST)
            checked = self._check(db, change, current)
            if isinstance(tool, Check) or checked.status != "available":
                return checked
            result = self._write(db, tool)
            db.execute(
                "INSERT INTO receipts VALUES (?,?,?)",
                (str(tool.key), change.model_dump_json(), result.model_dump_json()),
            )
            return result

    @staticmethod
    def _lookup(db, identity):
        # Public simulation code, deliberately not real identity authentication.
        if identity.code.get_secret_value() != "2468":
            return Result(status="unverified")
        row = db.execute(
            "SELECT visit,slot,version,ready FROM bookings WHERE ref=?",
            (identity.reference,),
        ).fetchone()
        if not row:
            return Result(status="unverified")
        return Result(
            status="active" if row[1] else "cancelled",
            reference=identity.reference,
            visit=Visit.model_validate_json(row[0]),
            version=row[2],
            ready=bool(row[3]),
        )

    def _check(self, db, change, now):
        if change.identity:
            old = self._lookup(db, change.identity)
            if old.status == "unverified":
                return old
            if old.status != "active" or old.version != change.version:
                return Result(status="stale")
        if visit := change.visit:
            if visit.pin not in AREAS:
                return Result(status="unsupported")
            if (
                visit.hour not in HOURS
                or datetime.combine(visit.day, time(visit.hour), IST) <= now
            ):
                return Result(status="invalid_time")
            occupied = db.execute(
                "SELECT ref FROM bookings WHERE slot=?", (self._slot(visit),)
            ).fetchone()
            if occupied and (
                not change.identity or occupied[0] != change.identity.reference
            ):
                return Result(status="full")
        return Result(status="available")

    @staticmethod
    def _slot(visit):
        return f"{visit.day}T{visit.hour:02d}"

    def _write(self, db, tool):
        change = tool.change
        if change.action == "callback":
            db.execute("INSERT INTO callbacks VALUES (?)", (str(tool.key),))
            return Result(status="requested")
        if change.action == "cancel":
            ref = change.identity.reference
            db.execute(
                "UPDATE bookings SET slot=NULL,version=version+1 WHERE ref=?", (ref,)
            )
            return Result(status="cancelled", reference=ref)
        visit = change.visit
        values = visit.model_dump_json(), self._slot(visit)
        if change.action == "book":
            ref = str(100000 + secrets.randbelow(900000))
            db.execute(
                "INSERT INTO bookings(ref,visit,slot,version) VALUES (?,?,?,1)",
                (ref, *values),
            )
            return Result(status="booked", reference=ref)
        ref = change.identity.reference
        db.execute(
            "UPDATE bookings SET visit=?,slot=?,version=version+1,ready=0 WHERE ref=?",
            (*values, ref),
        )
        return Result(status="rescheduled", reference=ref)
