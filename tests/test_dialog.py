import asyncio
import sqlite3
from datetime import datetime

import pytest

from aira.dialog import Desk
from aira.lab import IST, Apply, Lab, Visit

START = "Kal subah 8 baje mera CBC aur mummy ka thyroid profile ghar pe karwana hai"
FIX = "Ruko, mummy ka thyroid nahi, HbA1c. Aur 9 baje kar do."
PIN = "Demo PIN one one zero zero zero one"
NOW = datetime(2030, 1, 31, 22, 30, tzinfo=IST)


@pytest.fixture
def lab(tmp_path):
    return Lab(tmp_path / "demo.sqlite")


def desk(lab):
    async def send(tool):
        return lab.run(tool, now=NOW)

    return Desk(send, clock=lambda: NOW)


def stored(lab):
    with sqlite3.connect(lab.path) as db:
        return [
            Visit.model_validate_json(row[0])
            for row in db.execute("SELECT visit FROM bookings WHERE slot IS NOT NULL")
        ]


def hear(call):
    proposal = call.pending
    call.playback(proposal.key, proposal.text, False)
    return call.played


def test_signature_correction_and_fresh_confirmation(lab):
    async def run():
        call = desk(lab)
        assert "PIN" in await call.respond(START)
        first = await call.respond(PIN)
        assert "8 AM" in first and "Thyroid for your mother" in first
        old = call.pending.key
        call.playback(old, first[:10], True)
        assert not call.played
        revised = await call.respond(FIX)
        assert (
            "9 AM" in revised
            and "CBC for you" in revised
            and "HbA1c for your mother" in revised
        )
        assert "Thyroid" not in revised
        call.playback(old, first, False)
        assert not call.played
        await call.respond("confirm", heard=old)
        assert stored(lab) == []
        # An acknowledgement cannot authorize even after a complete read-back.
        await call.respond("haan ji", heard=hear(call))
        assert stored(lab) == []
        assert "booked" in await call.respond("haan confirm", heard=hear(call))
        assert stored(lab) == [
            Visit(
                pin="110001",
                day="2030-02-01",
                hour=9,
                tests={"self": ["CBC"], "mother": ["HbA1c"]},
            )
        ]
        await call.respond("confirm")
        assert len(stored(lab)) == 1

    asyncio.run(run())


@pytest.mark.parametrize(
    "interrupted,partial,early",
    [(True, False, False), (False, True, False), (False, False, True)],
)
def test_no_write_on_incomplete_or_overlapping_confirmation(
    lab, interrupted, partial, early
):
    async def run():
        call = desk(lab)
        text = await call.respond(START + " " + PIN)
        key = call.pending.key
        call.playback(key, text[:-1] if partial else text, interrupted)
        await call.respond("confirm", heard=None if early else key)
        assert stored(lab) == []

    asyncio.run(run())


def test_same_details_different_order_and_unavailable_slot(lab):
    async def run():
        one, two = desk(lab), desk(lab)
        await one.respond(PIN)
        await one.respond("tomorrow at nine")
        await one.respond("book my CBC")
        await two.respond(START + " " + PIN)
        await one.respond("confirm", heard=hear(one))
        assert "full" in await two.respond(FIX)
        assert not two.pending
        await two.respond("confirm")
        assert len(stored(lab)) == 1
        assert "10 AM" in await two.respond("10 baje")
        assert "booked" in await two.respond("confirm", heard=hear(two))
        assert sorted(v.hour for v in stored(lab)) == [9, 10]

    asyncio.run(run())


def test_status_and_actions_are_verified(lab):
    async def run():
        seed = desk(lab)
        await seed.respond(START + " " + PIN)
        await seed.respond("confirm", heard=hear(seed))
        with sqlite3.connect(lab.path) as db:
            ref = db.execute("SELECT ref FROM bookings").fetchone()[0]
        call = desk(lab)
        assert "reference" in await call.respond("report status")
        assert "ready" not in await call.respond(f"{ref} code 1234")
        assert "not ready" in await call.respond(f"{ref} code 2468")
        with sqlite3.connect(lab.path) as db:
            db.execute("UPDATE bookings SET ready=1 WHERE ref=?", (ref,))
        assert "report is ready" in await call.respond(f"report {ref} code 2468")
        await call.respond("reschedule")
        await call.respond(f"{ref} code 2468")
        assert "11 AM" in await call.respond("11 baje")
        assert "rescheduled" in await call.respond("confirm", heard=hear(call))
        assert stored(lab)[0].hour == 11
        assert "not ready" in await call.respond(f"report {ref} code 2468")
        assert "reference" in await call.respond("cancel booking")
        await call.respond(f"{ref} code 2468")
        assert stored(lab)
        assert "cancelled" in await call.respond("confirm", heard=hear(call))
        assert not stored(lab)

    asyncio.run(run())


def test_callback_only_records_a_request(lab):
    async def run():
        call = desk(lab)
        await call.respond("human callback please")
        assert "No call" in await call.respond("confirm", heard=hear(call))
        with sqlite3.connect(lab.path) as db:
            assert db.execute("SELECT count(*) FROM callbacks").fetchone() == (1,)
        assert not stored(lab)

    asyncio.run(run())


def test_ambiguous_correction_invalidates_confirmation(lab):
    async def run():
        call = desk(lab)
        assert "rupees" not in await call.respond("MRI price")
        assert "1 1 0" not in await call.respond("repeat demo bank PIN 110001")
        assert "outside" in await call.respond("coverage 999999")
        await call.respond(START + " " + PIN)
        old = hear(call)
        await call.respond("change blood test")
        await call.respond("confirm", heard=old)
        assert not stored(lab)

    asyncio.run(run())


def test_speech_cancelled_after_commit_reconciles_instead_of_writing_twice(lab):
    async def run():
        committed = asyncio.Event()

        async def send(tool):
            result = lab.run(tool, now=NOW)
            if isinstance(tool, Apply):
                committed.set()
                await asyncio.Event().wait()
            return result

        call = Desk(send, clock=lambda: NOW)
        await call.respond(START + " " + PIN)
        turn = asyncio.create_task(call.respond("confirm", heard=hear(call)))
        await asyncio.wait_for(committed.wait(), 1)
        turn.cancel()
        with pytest.raises(asyncio.CancelledError):
            await turn
        assert "booked" in await call.respond("check again")
        assert len(stored(lab)) == 1

    asyncio.run(run())


def test_area_followup_and_failed_tools(lab):
    async def run():
        call = desk(lab)
        assert "PIN" in await call.respond("coverage")
        assert "available" in await call.respond("110 001")
        assert "8 AM" in await call.respond(START)
        heard = hear(call)

        async def failed(tool):
            from aira.lab import Result

            return Result(status="failed")

        call.send = failed
        assert "verify" in await call.respond("confirm", heard=heard)
        assert "verify" in await call.respond("confirm")
        assert not stored(lab)

    asyncio.run(run())


def test_slot_taken_between_readback_and_confirm(lab):
    async def run():
        a, b = desk(lab), desk(lab)
        for call in (a, b):
            await call.respond(START + " " + PIN)
            hear(call)
        assert "booked" in await a.respond("confirm", heard=a.played)
        assert "full" in await b.respond("confirm", heard=b.played)
        assert b.pending is None and len(stored(lab)) == 1

    asyncio.run(run())


def test_negation_and_same_turn_yes_cannot_save(lab):
    async def run():
        call = desk(lab)
        await call.respond(START + " " + PIN)
        await call.respond("confirm but change to 9 baje", heard=hear(call))
        assert call.pending.change.visit.hour == 9
        await call.respond("do not book", heard=hear(call))
        assert not call.pending
        assert not stored(lab)

    asyncio.run(run())


def test_repair_preserves_fields_and_revokes_old_summary(lab):
    async def run():
        call = desk(lab)
        await call.respond(START + " " + PIN)
        old = hear(call)
        assert "digit" in await call.respond("PIN 11001")
        assert call.draft.hour == 8 and call.draft.pin is None
        await call.respond("confirm", heard=old)
        assert not stored(lab)
        assert "8 AM" in await call.respond("one one zero zero zero two")
        await call.respond("मम्मी का थायरॉइड नहीं HBA1C11 बजे")
        assert call.pending.change.visit.hour == 11
        assert call.draft.tests == {"self": ("CBC",), "mother": ("HbA1c",)}
        assert not stored(lab)

    asyncio.run(run())


def test_pm_never_becomes_am_during_repair(lab):
    async def run():
        call = desk(lab)
        await call.respond("बुक माय CBC tomorrow at 10:00 PM 002")
        assert call.draft.hour is None and call.draft.pin is None
        assert "time" in await call.respond("110002")
        assert not call.pending
        assert "10 AM" in await call.respond("10 baje")
        assert not stored(lab)

    asyncio.run(run())


def test_incomplete_coverage_and_repeated_pin(lab):
    async def run():
        call = desk(lab)
        assert "groups" in await call.respond("कवरेज पिन 40001")
        assert "available" in await call.respond("400 001")
        call = desk(lab)
        await call.respond(START)
        assert "groups" in await call.respond("40001")
        assert not call.pending
        assert "8 AM" in await call.respond("400 001")
        assert not stored(lab)

    asyncio.run(run())


def test_split_ecg_then_recovery(lab):
    from unittest.mock import AsyncMock

    async def run():
        call = desk(lab)
        classify = AsyncMock(return_value="book")
        replies = []
        for text in ("mujhe e c g ka", "टेस्ट करवाना है।", "ईसीजी"):
            spoken = await call.respond(text, classify=classify, hindi=True)
            assert "ECG" in spoken and "नहीं" in spoken
            assert not call.pending and not call.action
            replies.append(spoken)
        assert len(set(replies)) == 3
        assert all("callback" not in r and "CBC" in r and "HbA1c" in r for r in replies)
        classify.assert_not_awaited()
        assert "PIN" in await call.respond("भाई मेरा CBC घर पे बुक करो")
        assert call.draft.tests == {"self": ("CBC",)}
        assert not stored(lab)

    asyncio.run(run())


@pytest.mark.parametrize("name", ["ECG", "ईसीजी", "ई सी जी", "E.C.G.", "EKG"])
def test_ecg_never_silently_books_a_subset(lab, name):
    async def run():
        call = desk(lab)
        reply = await call.respond(START + " and " + name + " " + PIN)
        assert "ECG" in reply and not call.draft.tests
        await call.respond(START + " " + PIN)
        old = hear(call)
        assert "ECG" in await call.respond("change test to " + name)
        await call.respond("confirm", heard=old)
        assert not stored(lab)

    asyncio.run(run())


def test_addressing_the_agent_is_not_a_family_booking(lab):
    async def run():
        call = desk(lab)
        previous = None
        for text in ("भाई", "तुम गलत समझी भाई", "behen what do you mean"):
            answer = await call.respond(text)
            assert "mother and father" not in answer and answer != previous
            previous = answer
            assert not call.action
        for text in ("भाई का CBC बुक करो", "bhai ka CBC book karo"):
            assert "PIN" in await call.respond(text)
            assert call.draft.tests == {"brother": ("CBC",)}

    asyncio.run(run())
