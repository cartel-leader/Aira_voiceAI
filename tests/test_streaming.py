import asyncio
from contextlib import aclosing

import pytest
from livekit import agents
from livekit.agents import llm

from aira.rehearsal import LINES, FixtureLLM
from aira.streaming import phrases


async def parts(*chunks):
    for chunk in chunks:
        yield chunk


def collect(*chunks, limit=180):
    async def run():
        return [x async for x in phrases(parts(*chunks), limit=limit)]

    return asyncio.run(run())


def test_chunk_boundaries():
    assert collect("Dr.", " Rao, Hb", "A1c 6.", "5 और C", "BC। अगला सवाल?") == [
        "Dr. Rao, HbA1c 6.5 और CBC।",
        "अगला सवाल?",
    ]
    assert collect("PIN 110", " 00", "1. Thyroid pro", "file?") == [
        "PIN 110 001.",
        "Thyroid profile?",
    ]
    assert collect("Okay. HbA1c 6.5", limit=9) == ["Okay."]
    assert collect("नमस्ते। CBC?") == ["नमस्ते।", "CBC?"]


def test_stalled_provider_closes():
    closed = asyncio.Event()

    async def wait():
        try:
            yield "unspoken frag"
            await asyncio.Event().wait()
        finally:
            closed.set()

    async def run():
        with pytest.raises(TimeoutError):
            async for _ in phrases(wait(), timeout=0.01):
                pytest.fail("incomplete phrase sent to TTS")
        assert closed.is_set()

    asyncio.run(run())


def test_fixture_stream_yields_before_generation_ends():
    async def run():
        stream = FixtureLLM().chat(
            chat_ctx=llm.ChatContext(),
            tools=[],
            conn_options=agents.APIConnectOptions(),
        )
        complete = False

        async def chunks():
            nonlocal complete
            async with stream:
                async for chunk in stream:
                    yield chunk.delta.content
            complete = True

        async with aclosing(phrases(chunks())) as output:
            assert await anext(output) == next(iter(LINES))
            assert not complete
            assert await anext(output) == list(LINES)[1]
            assert complete

    asyncio.run(run())


def test_turn_limit_blocks_another_model_request():
    from aira.rehearsal import RehearsalAgent

    events = []
    agent = RehearsalAgent(events.append)

    async def run():
        await agent.on_user_turn_completed(None, None)
        await agent.on_user_turn_completed(None, None)
        with pytest.raises(agents.StopResponse):
            await agent.on_user_turn_completed(None, None)
        assert events == ["limit"]

    asyncio.run(run())


def test_stale_work_cannot_reach_the_next_turn(monkeypatch):
    from aira.streaming import Receptionist

    async def run():
        notices = []
        agent = Receptionist(lambda kind, **kwargs: notices.append(kind))
        gate = asyncio.Event()
        started = asyncio.Event()
        closed = []

        async def delayed_model(*args):
            try:
                started.set()
                await gate.wait()
                yield llm.ChatChunk(
                    id="old", delta=llm.ChoiceDelta(role="assistant", content="Old. ")
                )
            finally:
                closed.append("model")

        async def delayed_audio(*args):
            try:
                await gate.wait()
                yield b"old"
            finally:
                closed.append("audio")

        monkeypatch.setattr(agents.Agent.default, "llm_node", delayed_model)
        monkeypatch.setattr(agent, "speak", delayed_audio)
        await agent.on_user_turn_completed(None, None)
        model = asyncio.create_task(anext(agent.llm_node(None, [], None), None))
        audio = asyncio.create_task(anext(agent.tts_node(parts("old"), None), None))
        await started.wait()
        agent.invalidate()
        assert await anext(agent.tts_node(parts("stale"), None), None) is None
        await agent.on_user_turn_completed(None, None)
        gate.set()
        assert await asyncio.gather(model, audio) == [None, None]
        assert sorted(closed) == ["audio", "model"]
        assert notices == []
        assert not (asyncio.all_tasks() - {asyncio.current_task()})

    asyncio.run(run())


def test_partial_readback_timeout_invalidates_playback(monkeypatch):
    from aira.lab_voice import LabAgent

    async def run():
        events = []
        agent = LabAgent(lambda name, **data: events.append(name))
        epoch = agent.epoch

        async def truncated(*args):
            yield b"first frame"
            raise TimeoutError

        monkeypatch.setattr(agent, "speak", truncated)
        frames = [frame async for frame in agent.tts_node(parts("read-back"), None)]
        assert frames == [b"first frame"]
        assert events == ["audio", "timeout"]
        assert agent.epoch != epoch and agent.invalid

    asyncio.run(run())


def test_demo_pin_followup_does_not_invent_tests_or_call_model():
    from types import SimpleNamespace

    from aira.streaming import Receptionist

    async def run():
        agent = Receptionist(lambda *args, **kwargs: None)
        for raw, expected in [
            ("डेमो PIN 110 001 रिपीट करो।", "1 1 0 0 0 1"),
            ("हाँ जी", "और क्या"),
        ]:
            await agent.on_user_turn_completed(None, SimpleNamespace(text_content=raw))
            output = [part async for part in agent.llm_node(None, [], None)]
            assert expected in output[0] and "CBC" not in output[0]
        assert "1 1 0" in agent.postal_reply("PIN phir se repeat karo")
        assert "1 1 0" not in agent.postal_reply("my bank pin is 110001")
        assert "1 1 0" not in agent.postal_reply("bank demo pin 110001")

    asyncio.run(run())
