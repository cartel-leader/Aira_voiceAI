"""Use real SDK transports with in-memory responses, no keys or network."""

import asyncio
import base64
import io
import json
from types import SimpleNamespace

import aiohttp
import av
from google.genai import models, types
from livekit import agents
from livekit.agents.voice import io as voice_io
from livekit.plugins import google, sarvam

from aira.providers import GEMINI_MODEL, TTS_MODEL, live_models, session_options
from aira.streaming import Receptionist


def encoded_silence():
    output = io.BytesIO()
    with av.open(output, mode="w", format="mp3") as container:
        stream = container.add_stream("mp3", rate=24000)
        stream.cctx.layout = "mono"
        frame = av.AudioFrame(format="s16", layout="mono", samples=12000)
        frame.sample_rate = 24000
        frame.planes[0].update(bytes(frame.planes[0].buffer_size))
        for packet in stream.encode(frame) + stream.encode(None):
            container.mux(packet)
    return base64.b64encode(output.getvalue()).decode()


class Socket:
    closed = False

    def __init__(self):
        self.frames = asyncio.Queue()
        self.text = []
        self.fixture = encoded_silence()

    async def send_str(self, payload):
        msg = json.loads(payload)
        if msg["type"] == "config":
            assert msg["data"]["model"] == TTS_MODEL
        if msg["type"] == "text":
            self.text.append(msg["data"]["text"])
        if msg["type"] == "flush":
            self.frames.put_nowait({"type": "audio", "data": {"audio": self.fixture}})
            self.frames.put_nowait({"type": "event", "data": {"event_type": "final"}})

    async def receive(self, **kwargs):
        return SimpleNamespace(
            type=aiohttp.WSMsgType.TEXT, data=json.dumps(await self.frames.get())
        )

    async def close(self):
        self.closed = True


class Sink(voice_io.AudioOutput):
    def __init__(self):
        super().__init__(
            label="test", capabilities=voice_io.AudioOutputCapabilities(pause=False)
        )
        self.first_frame = asyncio.Event()
        self.duration = 0

    async def capture_frame(self, frame):
        await super().capture_frame(frame)
        self.first_frame.set()
        self.duration += frame.duration

    def flush(self):
        super().flush()
        if self.duration:
            self.on_playback_finished(
                playback_position=self.duration, interrupted=False
            )
            self.duration = 0

    def clear_buffer(self):
        self.flush()


def test_real_plugins_with_simulated_responses(monkeypatch):
    async def run():
        socket = Socket()
        sink = Sink()
        notices = []

        async def connect(*args, **kwargs):
            return socket

        async def generate(self, *, model, contents, config):
            assert model == GEMINI_MODEL

            async def chunks():
                for part in ("आपका Hb", "A1c सवाल मिला। ", "कृपया दोहराएँ।"):
                    if part.startswith("कृपया"):
                        # A deadlock here would mean audio waits for the full answer.
                        await asyncio.wait_for(sink.first_frame.wait(), timeout=3)
                    yield types.GenerateContentResponse(
                        candidates=[
                            types.Candidate(
                                content=types.Content(
                                    role="model", parts=[types.Part(text=part)]
                                )
                            )
                        ]
                    )

            return chunks()

        monkeypatch.setenv("SARVAM_API_KEY", "fixture")
        monkeypatch.setenv("AIRA_LLM", "gemini")
        monkeypatch.setenv("GEMINI_API_KEY", "fixture")
        monkeypatch.setattr(google.LLM, "prewarm", lambda self, **kwargs: None)
        monkeypatch.setattr(models.AsyncModels, "generate_content_stream", generate)
        monkeypatch.setattr(
            sarvam.TTS,
            "_ensure_session",
            lambda self: SimpleNamespace(ws_connect=connect),
        )
        plugins = live_models()
        session = agents.AgentSession(
            llm=plugins["llm"],
            tts=plugins["tts"],
            tts_text_transforms=[],
            **session_options(),
        )
        session.output.audio = sink
        agent = Receptionist(lambda event, **fields: notices.append((event, fields)))
        try:
            await session.start(agent=agent, record=False)
            async with asyncio.timeout(8):
                await session.generate_reply(user_input="HbA1c?")
            assert ("audio", True) in [(k, v.get("overlap")) for k, v in notices]
            assert socket.text == ["आपका HbA1c सवाल मिला।", "कृपया दोहराएँ।"]
        finally:
            await session.aclose()
            for plugin in plugins.values():
                await plugin.aclose()

    asyncio.run(run())


def test_lab_voice_commits_only_after_playout(tmp_path):
    from datetime import datetime

    from livekit import rtc
    from livekit.agents import llm

    from aira.dialog import Desk
    from aira.lab import IST, Lab
    from aira.lab_voice import LabAgent
    from aira.rehearsal import FixtureLLM

    async def run():
        lab = Lab(tmp_path / "demo.sqlite")
        now = datetime(2030, 1, 1, 12, tzinfo=IST)
        sent = []

        async def send(command):
            sent.append(command.kind)
            return lab.run(command, now=now)

        class LocalAgent(LabAgent):
            async def speak(self, text, model_settings):
                spoken.append("".join([part async for part in text]))
                for _ in range(10):
                    yield rtc.AudioFrame.create(24000, 1, 480)

        spoken = []
        agent = LocalAgent(lambda *a, **kw: None, Desk(send, clock=lambda: now))
        session = agents.AgentSession(
            llm=FixtureLLM(), tts_text_transforms=[], **session_options()
        )
        agent.bind(session)
        session.output.audio = Sink()
        try:
            await session.start(agent=agent, record=False)

            async def turn(text):
                session.emit(
                    "user_state_changed", SimpleNamespace(new_state="speaking")
                )
                msg = llm.ChatMessage(role="user", content=[text])
                await agent.on_user_turn_completed(None, msg)
                async with asyncio.timeout(5):
                    await session.generate_reply(user_input=text)
                await asyncio.sleep(0)

            await turn("kal subah 8 baje mera CBC mummy thyroid book 110001")
            assert agent.desk.played and sent == ["check"]
            await turn("mummy thyroid nahi HbA1c 9 baje")
            assert "9 AM" in spoken[-1] and "HbA1c" in spoken[-1]
            assert sent == ["check", "check"]
            await turn("confirm")
            assert sent == ["check", "check", "apply"]
            assert "booking हो गई" in spoken[-1]
        finally:
            await session.aclose()

    asyncio.run(run())
