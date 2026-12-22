"""Browser voice checks and opt-in conversations."""

import asyncio
import os

from livekit import agents, rtc

from aira import AGENT_NAME
from aira.audio import GREETING, RATE, frames

server = agents.AgentServer(
    host="127.0.0.1",
    port=8081,
    num_idle_processes=1,
    drain_timeout=3,
    # Allow a quick redial while the previous job exits. Ignore unrelated CPU spikes.
    load_fnc=lambda worker: len(worker.active_jobs) / 2,
    load_threshold=1.0,
)
MIC = rtc.TrackSource.SOURCE_MICROPHONE


async def greet(ctx: agents.JobContext):
    caller = await ctx.wait_for_participant()
    incoming = rtc.AudioStream.from_participant(
        participant=caller, track_source=MIC, capacity=1
    )
    try:
        await anext(incoming)  # Prove the uplink works. Silence is sufficient.
    finally:
        await incoming.aclose()

    source = rtc.AudioSource(RATE, 1, queue_size_ms=120)
    publication = None
    try:
        track = rtc.LocalAudioTrack.create_audio_track("aira", source)
        me = ctx.room.local_participant
        publication = await me.publish_track(track, rtc.TrackPublishOptions(source=MIC))
        await publication.wait_for_subscription()
        await me.publish_data(GREETING, topic="aira.greeting")
        # Allow the receiver to attach its audio element before the first word.
        for _ in range(15):
            await source.capture_frame(rtc.AudioFrame.create(RATE, 1, RATE // 50))
        for frame in frames():
            await source.capture_frame(frame)
        await source.wait_for_playout()
        await me.publish_data("done", topic="aira.done")
    finally:
        source.clear_queue()
        try:
            if publication and ctx.room.isconnected():
                await me.unpublish_track(publication.sid)
        finally:
            await source.aclose()


live_used = False


async def admit(request: agents.JobRequest):
    # Runs in the parent server before job dispatch. A replayed room token
    # must not start another provider session.
    global live_used
    if os.getenv("AIRA_PIPELINE") == "live":
        if live_used:
            await request.reject()
            return
        live_used = True
    await request.accept()


@server.rtc_session(agent_name=AGENT_NAME, on_request=admit)
async def first_call(ctx: agents.JobContext):
    left = asyncio.Event()
    ctx.room.on("participant_disconnected", lambda *_: left.set())
    ctx.room.on("disconnected", lambda *_: left.set())
    try:
        async with asyncio.timeout(20):
            await ctx.connect(auto_subscribe=agents.AutoSubscribe.AUDIO_ONLY)
    except TimeoutError:
        ctx.shutdown()
        return
    pipeline = os.getenv("AIRA_PIPELINE", "check")
    if pipeline != "check":
        from aira.session import converse

        try:
            await converse(
                ctx, live=pipeline == "live", lab=os.getenv("AIRA_LAB") == "1"
            )
        finally:
            await ctx.room.disconnect()
            ctx.shutdown()
        return
    speech = asyncio.create_task(greet(ctx))
    departure = asyncio.create_task(left.wait())
    try:
        async with asyncio.timeout(90):
            await asyncio.wait([speech, departure], return_when=asyncio.FIRST_COMPLETED)
            if speech.done():
                await speech
                await departure
    except TimeoutError:
        pass
    finally:
        for task in (speech, departure):
            task.cancel()
        await asyncio.gather(speech, departure, return_exceptions=True)
        await ctx.room.disconnect()
        ctx.shutdown()


if __name__ == "__main__":
    agents.cli.run_app(server)
