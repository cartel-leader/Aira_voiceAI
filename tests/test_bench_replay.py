import asyncio

import pytest
from livekit import rtc

from aira.rehearsal import SAMPLE, FixtureSTT
from scripts.bench_replay import score
from scripts.benchmark import rate
from scripts.run import run


def test_scripted_ack_only_in_replay(monkeypatch):
    async def exercise():
        model = FixtureSTT()
        short = rtc.AudioFrame.create(16000, 1, 16000)
        monkeypatch.delenv("AIRA_REPLAY", raising=False)
        assert (await model.recognize(short)).alternatives[0].text == SAMPLE
        monkeypatch.setenv("AIRA_REPLAY", "tuned")
        assert (await model.recognize(short)).alternatives[0].text == "haan ji"
        assert (await model.recognize([short] * 4)).alternatives[0].text == SAMPLE
        await model.aclose()

    asyncio.run(exercise())


def test_bad_replay_mode_cannot_start_providers():
    with pytest.raises(SystemExit):
        run(False, "live", replay="default")
    with pytest.raises(SystemExit):
        run(True, "rehearsal", replay="tuned")


def test_misses_and_failed_runs_stay_visible():
    good = {
        "kind": "interrupt",
        "scheduled": True,
        "reply_ms": 1200,
        "stop_ms": 210,
        "late": 0,
        "interrupted": True,
        "answered": True,
        "resumed": 12,
    }
    control = good | {"kind": "ack", "complete": True, "interrupted": False}
    result = score(
        [
            good,
            good | {"late": 4},
            {"failure": "TimeoutError"},
            control,
            control | {"interrupted": True},
        ]
    )
    assert result["invalid"] == 1
    assert result["stop"] == {"n": 1, "p50_ms": 210, "p95_ms": 210}
    assert result["missed"] == result["false_stops"] == rate(1, 2)
    assert result["non_tool_reply"]["n"] == 4
    assert result["tool_reply"] is None
