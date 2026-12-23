"""Replay a fictional call through the worker's dialogue and a disposable lab."""

import asyncio
import sqlite3
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from aira.details import normalize
from aira.dialog import Desk
from aira.lab import IST, Lab, Visit
from aira.reception import in_hindi


async def replay(path: Path):
    lab = Lab(path)
    now = datetime(2030, 1, 1, 13, tzinfo=IST)

    async def send(tool):
        return lab.run(tool, now=now)

    desk = Desk(send, clock=lambda: now)
    for text, interrupted in [
        (
            "Kal subah 8 baje mera CBC aur mummy ka thyroid profile ghar pe karwana hai.",
            False,
        ),
        ("PIN 110 001", True),
        ("Haan ji", True),
        ("Ruko, mummy ka thyroid nahi, HbA1c. Aur 9 baje kar do.", False),
        ("Confirm", False),
    ]:
        print("Caller  ", text)
        reply = await desk.respond(
            text, heard=desk.played, hindi=in_hindi(normalize(text), desk.hindi)
        )
        spoken = reply[:28] if interrupted else reply
        if desk.pending:
            desk.playback(desk.pending.key, spoken, interrupted)
        print("Aira    ", spoken + (" ... [interrupted]" if interrupted else ""))
        with sqlite3.connect(path) as db:
            rows = db.execute("SELECT visit FROM bookings").fetchall()
            assert len(rows) == int(text == "Confirm")
    saved = Visit.model_validate_json(rows[0][0])
    assert saved.tests == {"self": ("CBC",), "mother": ("HbA1c",)} and saved.hour == 9
    print("SQLite  ", saved.model_dump_json())


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        asyncio.run(replay(Path(folder) / "demo.sqlite"))
