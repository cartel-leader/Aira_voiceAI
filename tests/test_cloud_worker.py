"""Exercise the private worker without a network connection or provider keys."""

import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from aira import cloud_worker
from aira.lab import Lookup


@pytest.mark.parametrize(
    "room,key,allowed",
    [
        ("aira-demo-" + "a" * 32, "fixture", True),
        ("aira-demo-" + "a" * 32, "", False),
        ("aira-" + "b" * 32, "fixture", False),
        ("other-room", "fixture", False),
    ],
)
def test_cloud_admission(room, key, allowed, monkeypatch):
    monkeypatch.setenv("SARVAM_API_KEY", key)
    request = SimpleNamespace(
        room=SimpleNamespace(name=room), accept=AsyncMock(), reject=AsyncMock()
    )
    asyncio.run(cloud_worker.admit(request))
    assert request.accept.await_count == int(allowed)
    assert request.reject.await_count == int(not allowed)


def test_new_call_cannot_see_previous_booking(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    ctx = SimpleNamespace(
        connect=AsyncMock(),
        wait_for_participant=AsyncMock(),
        room=SimpleNamespace(disconnect=AsyncMock()),
        shutdown=Mock(),
    )
    paths = []
    saved = []
    original = cloud_worker.Lab

    def lab(path):
        paths.append(path)
        return original(path)

    async def scripted(context, *, live, lab, desk):
        assert live and lab
        if saved:
            result = await desk.send(Lookup(reference=saved[0], code="2468"))
            assert result.status == "unverified"
            return
        await desk.respond("kal subah 8 baje mera CBC ghar pe book 110001")
        assert desk.pending
        await desk.respond("8 nahi 9 baje")
        proposal = desk.pending
        assert proposal.change.visit.hour == 9
        desk.playback(proposal.key, proposal.text, False)
        await desk.respond("confirm", heard=proposal.key)
        from aira.lab import Receipt

        result = await desk.send(Receipt(key=proposal.key))
        assert result.status == "booked"
        saved.append(result.reference)

    monkeypatch.setattr(cloud_worker, "Lab", lab)
    monkeypatch.setattr(cloud_worker, "converse", scripted)
    for _ in range(2):
        asyncio.run(cloud_worker.demo_call(ctx))
    assert len(paths) == 2 and all(not path.exists() for path in paths)
    assert not Path(".local/lab.sqlite").exists()
    assert ctx.room.disconnect.await_count == ctx.shutdown.call_count == 2
