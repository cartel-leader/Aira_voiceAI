"""Deterministic, key-free fixtures. Only speech activity detection is real."""

import asyncio
import os
from pathlib import Path

from livekit.agents import llm, stt

from aira.audio import frames
from aira.streaming import Receptionist

SAMPLE = "मुझे CBC और HbA1c के बारे में पूछना है।"
LINES = {
    "I heard CBC and HbA1c.": Path(".local/tests.wav"),
    "This is a sample response for the voice check.": Path(".local/sample.wav"),
}


class FixtureSTT(stt.STT):
    def __init__(self):
        super().__init__(
            capabilities=stt.STTCapabilities(streaming=False, interim_results=False)
        )

    async def _recognize_impl(self, buffer, **kwargs):
        # LiveKit's built-in StreamAdapter calls this after a Silero speech segment.
        text = SAMPLE
        if os.getenv("AIRA_REPLAY"):
            # The only short clip in the controlled replay is the acknowledgement.
            frames = buffer if isinstance(buffer, list) else [buffer]
            if sum(frame.duration for frame in frames) < 2.2:
                text = "haan ji"
        return stt.SpeechEvent(
            type=stt.SpeechEventType.FINAL_TRANSCRIPT,
            alternatives=[stt.SpeechData(language="hi-IN", text=text)],
        )


class FixtureStream(llm.LLMStream):
    async def _run(self):
        for part in (
            "I heard C",
            "BC and Hb",
            "A1c. This ",
            "is a sample response ",
            "for the voice check.",
        ):
            await asyncio.sleep(0.25)
            self._event_ch.send_nowait(
                llm.ChatChunk(
                    id="sample", delta=llm.ChoiceDelta(role="assistant", content=part)
                )
            )


class FixtureLLM(llm.LLM):
    def chat(self, *, chat_ctx, tools, conn_options, **kwargs):
        return FixtureStream(
            self, chat_ctx=chat_ctx, tools=tools, conn_options=conn_options
        )


class RehearsalAgent(Receptionist):
    async def speak(self, text, model_settings):
        phrase = "".join([part async for part in text]).strip()
        for frame in frames(LINES[phrase]):
            yield frame
