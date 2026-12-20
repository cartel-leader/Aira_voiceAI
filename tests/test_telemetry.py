import asyncio
from types import SimpleNamespace

from livekit.agents import llm, metrics

from aira.telemetry import timing, usage_snapshot


def test_meter_is_cumulative_and_excludes_credits():
    meta = {"provider": "fixture", "model": "fixture"}
    usage = metrics.AgentSessionUsage(
        model_usage=[
            metrics.STTModelUsage(**meta, audio_duration=20.0),
            metrics.TTSModelUsage(**meta, characters_count=50),
            metrics.LLMModelUsage(**meta, input_tokens=100, output_tokens=20),
        ]
    )
    agent = SimpleNamespace(input_seconds=30.0, characters=100)
    snapshot = usage_snapshot(usage, agent, True)
    assert snapshot["speechInr"] == 0.445
    assert snapshot["reportedSeconds"] == 20 and snapshot["reportedChars"] == 50
    assert (snapshot["input"], snapshot["output"]) == (100, 20)
    assert usage_snapshot(usage, agent, False)["speechInr"] == 0


def test_timing_excludes_identifiers_and_missing_fields():
    message = llm.ChatMessage(
        role="assistant",
        content=["sample"],
        metrics={"e2e_latency": 1.02, "provider_request_ids": ["private"]},
    )
    assert timing(message) == {"response": 1020}


def test_provider_error_reports_stage_only():
    from livekit import agents

    from aira.telemetry import CallEvents

    async def run():
        session = agents.AgentSession()
        bridge = CallEvents(None)
        bridge.bind(session)
        session.emit(
            "error",
            SimpleNamespace(
                error=SimpleNamespace(
                    type="llm_error",
                    recoverable=False,
                    error=Exception("sensitive details"),
                )
            ),
        )
        assert bridge.events.get_nowait() == {
            "turn": 0,
            "kind": "error",
            "stage": "model",
        }
        assert bridge.finished.is_set()

    asyncio.run(run())


def test_missing_transcript_keeps_call_open_for_next_turn():
    from livekit import agents

    from aira.telemetry import CallEvents

    async def run():
        session = agents.AgentSession()
        bridge = CallEvents(None)
        bridge.bind(session)
        session.emit("user_transcription_timeout", SimpleNamespace())
        assert bridge.events.get_nowait() == {"kind": "missed", "turn": 0}
        assert not bridge.finished.is_set()
        session.emit(
            "conversation_item_added",
            SimpleNamespace(item=llm.ChatMessage(role="user", content=["CBC?"])),
        )
        assert bridge.events.get_nowait()["turn"] == 1

    asyncio.run(run())
