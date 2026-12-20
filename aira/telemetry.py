"""Send only captions and selected numeric metrics to the caller's room."""

import asyncio
import json

from livekit.agents import metrics
from livekit.agents.voice import io

# Sarvam pay-as-you-go, 20 Dec 2026. Excludes credits, taxes, LLM and transport.
STT_PER_MIN = 0.49
TTS_PER_1000 = 2.0


def usage_snapshot(usage, agent, live):
    entries = usage.model_usage
    stt_seconds = sum(
        m.audio_duration for m in entries if isinstance(m, metrics.STTModelUsage)
    )
    characters = sum(
        m.characters_count for m in entries if isinstance(m, metrics.TTSModelUsage)
    )
    llms = [m for m in entries if isinstance(m, metrics.LLMModelUsage)]
    # A provider may report nothing until a final result. Show the input estimate too.
    seconds = max(stt_seconds, agent.input_seconds)
    chars = max(characters, agent.characters)
    cost = STT_PER_MIN * seconds / 60 + TTS_PER_1000 * chars / 1000 if live else 0
    return {
        "seconds": round(seconds, 1),
        "chars": chars,
        "reportedSeconds": round(stt_seconds, 2) if live else 0,
        "reportedChars": characters if live else 0,
        "input": sum(m.input_tokens for m in llms),
        "output": sum(m.output_tokens for m in llms),
        "speechInr": round(cost, 3),
    }


def timing(item):
    allowed = {
        "end_of_turn_delay": "endpoint",
        "transcription_delay": "transcription",
        "tts_node_ttfb": "tts",
        "e2e_latency": "response",
    }
    return {
        name: round(item.metrics[key] * 1000)
        for key, name in allowed.items()
        if item.metrics.get(key) is not None
    }


class SyncedCaptions(io.TextOutput):
    """Receive the synchronizer's played words instead of raw model output."""

    def __init__(self, events):
        super().__init__(label="captions", next_in_chain=None)
        self.events = events

    async def capture_text(self, text):
        self.events.emit("caption", text=str(text))

    def flush(self):
        pass


class CallEvents:
    def __init__(self, room):
        self.room = room
        self.events = asyncio.Queue()
        self.finished = asyncio.Event()
        self.turn = 0

    def emit(self, kind, **fields):
        if self.finished.is_set():
            return
        self.events.put_nowait({"kind": kind, "turn": self.turn, **fields})
        if kind in {"timeout", "error", "limit", "ended"}:
            self.finished.set()

    def bind(self, session):
        @session.on("user_input_transcribed")
        def draft(ev):
            self.emit("draft", text=ev.transcript)

        @session.on("agent_state_changed")
        def state(ev):
            self.emit("state", state=ev.new_state)

        @session.on("conversation_item_added")
        def item_added(ev):
            item = ev.item
            if item.type != "message" or item.role not in ("user", "assistant"):
                return
            if item.role == "user":
                self.turn += 1
            self.emit(
                "message",
                role=item.role,
                text=item.text_content or "",
                timing=timing(item),
                interrupted=item.interrupted,
            )

        @session.on("error")
        def error(ev):
            if not getattr(ev.error, "recoverable", False):
                stage = {
                    "stt_error": "recognition",
                    "llm_error": "model",
                    "tts_error": "synthesis",
                }.get(getattr(ev.error, "type", ""), "session")
                self.emit("error", stage=stage)

        # Speech activity without words can be noise. Keep the existing session
        # and its time limit, without submitting an empty turn to the model.
        session.on("user_transcription_timeout", lambda _: self.emit("missed"))
        session.on("close", lambda _: self.emit("ended"))

    async def publish(self):
        while True:
            event = await self.events.get()
            try:
                await self.room.local_participant.publish_data(
                    json.dumps(event, ensure_ascii=False),
                    topic="aira.call",
                    reliable=True,
                )
            finally:
                self.events.task_done()
