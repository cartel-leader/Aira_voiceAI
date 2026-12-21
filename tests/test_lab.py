import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from threading import Barrier
from uuid import uuid4

import pytest
from pydantic import ValidationError

from aira.lab import IST, Apply, Change, Check, Lab, Lookup, Receipt, Visit


@pytest.fixture
def lab(tmp_path):
    return Lab(tmp_path / "lab.sqlite")


def visit(**changes):
    return Visit(
        **(
            {
                "pin": "110001",
                "day": "2099-01-03",
                "hour": 8,
                "tests": {"self": ["CBC"]},
            }
            | changes
        )
    )


def reserve(**changes):
    return Apply(key=uuid4(), change=Change(action="book", visit=visit(**changes)))


def test_two_callers_one_slot(lab):
    barrier = Barrier(2)

    def attempt(pin):
        tool = reserve(pin=pin)
        assert lab.run(Check(change=tool.change)).status == "available"
        barrier.wait(timeout=5)
        return lab.run(tool).status

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(attempt, ["110001", "400001"])) == ["booked", "full"]
    with sqlite3.connect(lab.path) as db:
        assert db.execute("SELECT count(*) FROM bookings").fetchone() == (1,)


def test_receipt_survives_restart_and_refuses_changed_request(lab):
    tool = reserve()
    saved = lab.run(tool)
    assert saved.status == "booked"
    assert Lab(lab.path).run(tool) == lab.run(Receipt(key=tool.key)) == saved
    assert (
        lab.run(Apply(key=tool.key, change=reserve(hour=9).change)).status == "conflict"
    )
    assert lab.run(Receipt(key=uuid4())).status == "missing"


def test_verify_change_cancel_and_release(lab):
    ref = lab.run(reserve()).reference
    bad = Lookup(reference=ref, code="0000")
    assert lab.run(bad).status == "unverified"
    assert (
        lab.run(
            Apply(key=uuid4(), change=Change(action="cancel", identity=bad, version=1))
        ).status
        == "unverified"
    )
    identity = Lookup(reference=ref, code="2468")
    assert lab.run(identity).visit == visit()
    key = uuid4()
    move = Apply(
        key=key,
        change=Change(
            action="reschedule", identity=identity, version=1, visit=visit(hour=9)
        ),
    )
    assert lab.run(move).status == "rescheduled"
    assert lab.run(identity).visit.hour == 9
    assert lab.run(move.model_copy(update={"key": uuid4()})).status == "stale"
    assert lab.run(reserve()).status == "booked"
    cancel = Apply(
        key=uuid4(), change=Change(action="cancel", identity=identity, version=2)
    )
    assert lab.run(cancel).status == lab.run(identity).status == "cancelled"
    assert lab.run(reserve(hour=9)).status == "booked"


def test_validation_and_time(lab):
    for invalid in (
        {"pin": "1100"},
        {"tests": {"self": []}},
        {"tests": {"self": ["CBC", "CBC"]}},
        {"tests": {"mother": ["unknown"]}},
    ):
        with pytest.raises(ValidationError):
            visit(**invalid)
    with pytest.raises(ValidationError):
        Change(action="cancel")
    assert lab.run(reserve(pin="999999")).status == "unsupported"
    assert lab.run(reserve(hour=15)).status == "invalid_time"
    assert (
        lab.run(reserve(), now=datetime(2099, 1, 3, 8, tzinfo=IST)).status
        == "invalid_time"
    )


def test_api_boundary_and_lost_response(tmp_path, monkeypatch):
    import asyncio

    import httpx

    from aira.api import app
    from aira.lab_client import execute, request

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AIRA_WORKER_TOKEN", "fixture")
    transport = httpx.ASGITransport(app=app)
    tool = reserve()
    sent = []

    async def lose_once(command):
        sent.append(command.kind)
        result = await request(command, transport=transport)
        if isinstance(command, Apply):
            raise httpx.ReadTimeout("simulated lost acknowledgement")
        return result

    async def run():
        async with httpx.AsyncClient(
            transport=transport, base_url="http://localhost"
        ) as raw:
            response = await raw.post(
                "/internal/lab", json=tool.model_dump(mode="json")
            )
            assert response.status_code == 403
            assert not (tmp_path / ".local/lab.sqlite").exists()
        result = await execute(tool, send=lose_once)
        assert result.status == "booked"
        assert sent == ["apply", "receipt"]
        assert (
            await request(
                Lookup(reference=result.reference, code="2468"), transport=transport
            )
        ).status == "active"

    asyncio.run(run())


def test_failure_does_not_claim_success():
    import asyncio

    from aira.lab_client import execute

    async def offline(tool):
        raise TimeoutError

    assert asyncio.run(execute(reserve(), offline)).status == "uncertain"
    assert (
        asyncio.run(execute(Check(change=reserve().change), offline)).status == "failed"
    )
