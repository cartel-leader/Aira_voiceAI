"""One LiveKit Agents session owns microphone input, turn detection and playout."""

import asyncio
import os
from contextlib import suppress

from livekit import agents
from livekit.plugins import silero

from aira.lab_voice import LAB_SECONDS, LabAgent
from aira.providers import LIVE_SECONDS, live_models, session_options
from aira.streaming import Receptionist
from aira.telemetry import CallEvents, SyncedCaptions, usage_snapshot

REHEARSAL_SECONDS = 75


async def converse(ctx, live, *, lab=False, desk=None):
    events = CallEvents(ctx.room)
    if live:
        models = live_models()
        agent = LabAgent(events.emit, desk=desk) if lab else Receptionist(events.emit)
    else:
        from aira.rehearsal import FixtureLLM, FixtureSTT, RehearsalAgent

        models = {"stt": FixtureSTT(), "llm": FixtureLLM()}
        agent = RehearsalAgent(events.emit)

    vad = silero.VAD.load()
    options = session_options()
    if not live and os.getenv("AIRA_REPLAY") == "default":
        del options["turn_handling"]["interruption"]["min_duration"]
    session = agents.AgentSession(
        **models,
        vad=vad,
        # Protect the onset from echo without masking the first three seconds.
        aec_warmup_duration=0.2,
        transcription_timeout=8.0,
        tts_text_transforms=[],
        **options,
    )
    events.bind(session)
    if lab:
        agent.bind(session)
    duration = LAB_SECONDS if lab else LIVE_SECONDS if live else REHEARSAL_SECONDS

    def meter():
        events.emit("usage", **usage_snapshot(session.usage, agent, live))

    @session.on("conversation_item_added")
    def update(ev):
        if ev.item.type == "message" and ev.item.role == "assistant":
            meter()
            if agent.turn >= agent.max_replies:
                events.emit("limit")

    sender = asyncio.create_task(events.publish())
    try:
        async with asyncio.timeout(duration):
            await session.start(
                agent=agent,
                room=ctx.room,
                record={
                    "audio": False,
                    "logs": False,
                    "traces": False,
                    "transcript": False,
                    "redaction": True,
                },
                session_host=False,
                room_options=agents.room_io.RoomOptions(
                    text_input=False,
                    text_output=agents.room_io.TextOutputOptions(
                        sync_transcription=True, next_in_chain=SyncedCaptions(events)
                    ),
                ),
            )
            events.emit("ready")
            while not events.finished.is_set():
                if sender.done():
                    await sender
                    break
                meter()
                with suppress(TimeoutError):
                    await asyncio.wait_for(events.finished.wait(), timeout=1)
    except TimeoutError:
        events.emit("limit")
    except Exception:
        events.emit("error")
        raise
    finally:
        try:
            agent.invalidate()
            session.shutdown(drain=False)
            with suppress(TimeoutError):
                await asyncio.wait_for(events.events.join(), timeout=1)
            with suppress(TimeoutError):
                await asyncio.wait_for(session.aclose(), timeout=3)
        finally:
            sender.cancel()
            with suppress(TimeoutError):
                async with asyncio.timeout(2):
                    await asyncio.gather(
                        sender,
                        *[m.aclose() for m in models.values()],
                        return_exceptions=True,
                    )
