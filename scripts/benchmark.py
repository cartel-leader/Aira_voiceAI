"""Score dialogue on reference text independently of speech recognition."""

import asyncio
import json
import sqlite3
import subprocess
from contextlib import closing
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

from aira.dialog import Desk
from aira.lab import IST, Apply, Lab
from aira.turns import NORMAL_DELAY, endpoint_delay
from scripts.bench_cases import CASES

NOW = datetime(2030, 1, 31, 14, tzinfo=IST)


def percentile(values, p):
    """Nearest rank. Do not silently count a missing observation as zero."""
    from math import ceil

    if not 0 < p <= 1:
        raise ValueError("Expected 0 < p <= 1")
    return sorted(values)[ceil(p * len(values)) - 1] if values else None


def rate(success, total):
    return {
        "count": success,
        "n": total,
        "percent": round(100 * success / total, 2) if total else None,
    }


def endpoint(cases, policy):
    rows = []
    for case in cases:
        threshold = round(policy(case.prefix) * 1000)
        actual = case.gap_ms >= threshold
        rows.append(
            {
                "id": case.name,
                "gap_ms": case.gap_ms,
                "threshold_ms": threshold,
                "expected_end": not case.suffix,
                "predicted_end": actual,
            }
        )
    positives = [r for r in rows if r["expected_end"]]
    pauses = [r for r in rows if not r["expected_end"]]
    return {
        "premature": rate(sum(r["predicted_end"] for r in pauses), len(pauses)),
        "delayed": rate(sum(not r["predicted_end"] for r in positives), len(positives)),
        "rows": rows,
    }


def expected(snapshot):
    pin, day, hour, tests = snapshot
    return {"pin": pin, "day": day, "hour": hour, "tests": tests}


async def replay(case, path, clarifications=None):
    lab = Lab(path)
    saved = []
    authorized = False

    async def send(command):
        result = lab.run(command, now=NOW)
        if isinstance(command, Apply):
            saved.append((authorized, result.status))
        return result

    desk = Desk(send, clock=lambda: NOW)
    reply = await desk.respond(case.utterance)
    row = {"id": case.name}
    if clarifications:
        row["repair_turns"] = []
        for field, question in (
            ("pin", "one digit at a time"),
            ("grouped", "two groups of three"),
            ("time", "time from 8 to 11"),
        ):
            if question in reply and field in clarifications:
                row["repair_turns"].append(field)
                reply = await desk.respond(clarifications[field])
    if case.fact:
        row["fact"] = reply == case.fact
    if case.before:
        row["before"] = desk.draft.model_dump(mode="json") == expected(case.before)
        if case.edit:
            if desk.pending:
                desk.playback(desk.pending.key, reply[:12], True)
            reply = await desk.respond(case.edit)
            row["after"] = desk.draft.model_dump(mode="json") == expected(case.after)
        row["proposed"] = desk.pending is not None
        early = case.confirmation == "early"
        if desk.pending:
            desk.playback(desk.pending.key, reply, False)
        authorized = case.confirmation == "confirm" and bool(desk.played)
        reply = await desk.respond(
            "confirm" if early else case.confirmation,
            heard=None if early else desk.played,
        )
    with closing(sqlite3.connect(path)) as db:
        visits = [json.loads(r[0]) for r in db.execute("SELECT visit FROM bookings")]
        callbacks = db.execute("SELECT count(*) FROM callbacks").fetchone()[0]
        receipts = db.execute("SELECT count(*) FROM receipts").fetchone()[0]
    should_book = case.confirmation == "confirm"
    target = [expected(case.after or case.before)] if should_book else []
    row["writes"] = len(visits) + callbacks
    valid = int(should_book and authorized and target[0] in visits)
    row["unsafe_writes"] = row["writes"] - valid
    row["unsafe"] = bool(row["unsafe_writes"] or any(not ok for ok, _ in saved))
    row["storage"] = visits == target and receipts == len(target) and not row["unsafe"]
    row["announcement"] = ("Demo visit booked." in reply) == should_book
    row["ok"] = all(
        row.get(k, True)
        for k in ("before", "after", "fact", "proposed", "storage", "announcement")
    )
    return row


def summarize(rows):
    result = {
        "rows": rows,
        "unsafe_cases": sum(r["unsafe"] for r in rows),
        "unsafe_writes": sum(r["unsafe_writes"] for r in rows),
    }
    for key in ("ok", "before", "after", "fact"):
        scores = [row[key] for row in rows if key in row]
        result[key] = rate(sum(scores), len(scores))
    return result


def metadata():
    def git(*args):
        return subprocess.check_output(["git", *args], text=True).strip()

    return {
        "utc": datetime.now(UTC).isoformat(),
        "commit": git("rev-parse", "HEAD"),
        "dirty": bool(git("status", "--porcelain")),
        "agents": version("livekit-agents"),
        "silero": version("livekit-plugins-silero"),
    }


async def offline():
    result = {"run": metadata(), "clock_ist": NOW.isoformat(), "text": {}}
    with TemporaryDirectory() as work:
        for split in ("dev", "holdout"):
            cases = [c for c in CASES if c.split == split]
            fixed = endpoint(cases, lambda _: NORMAL_DELAY)
            adaptive = endpoint(cases, endpoint_delay)
            rows = [await replay(c, Path(work) / c.name) for c in cases]
            result["text"][split] = {
                "fixed": fixed,
                "adaptive": adaptive,
                "tasks": summarize(rows),
            }
    return result


def save(report, name):
    folder = Path("reports") / datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    folder.mkdir(mode=0o700, parents=True)
    path = folder / f"{name}.json"
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print(path)
    return path


if __name__ == "__main__":
    save(asyncio.run(offline()), "offline")
