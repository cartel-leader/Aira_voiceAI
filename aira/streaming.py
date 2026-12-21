"""Turn text deltas into complete, bounded phrases for LiveKit's TTS pipeline."""

import asyncio
import re
from contextlib import aclosing
from time import perf_counter

from livekit import agents
from livekit.agents import llm, stt

from aira.details import contains, demo_pin, digit_groups, normalize
from aira.providers import MAX_CHARS, MAX_REPLIES, MODEL_TIMEOUT
from aira.turns import ACKNOWLEDGEMENTS, TurnPolicy

INSTRUCTIONS = """You are Aira, the AI receptionist for a fictional diagnostic lab.
Introduce yourself once as Aira, an AI receptionist. Never solicit real details.
Speak naturally and address the question directly. For a broad inquiry, mention
only tests named by the caller and ask what the caller wants to know. Use prior turns to
resolve follow-ups. Do not repeat the introduction or generic reminders.
Reply in the caller's Hindi, Indian English or Hinglish. Write Hindi in Devanagari and
English words in Latin script. Preserve the caller's test names. Never add other tests.
Interpret spoken test abbreviations only when present in the conversation.
If the caller just acknowledges, never infer a test request. Ask if unclear.
Use at most two short spoken sentences, under 150 characters total. No markdown.
You can clarify a test name or repeat what you heard. No lab data or tools are
available. Never invent prices, availability, preparation, results or bookings.
Never claim a transfer or action. Give no clinical advice or interpretation.
If asked, explain the limitation briefly. Never request personal identifiers."""
BOUNDARY = re.compile(r"[!?।]+|\.(?=\s)")
ABBREVIATION = re.compile(r"(?:\b(?:Dr|Mr|Mrs|Ms|Rs|Prof)|\b[A-Z])\.$", re.IGNORECASE)


async def phrases(stream, *, timeout=MODEL_TIMEOUT, limit=MAX_CHARS):
    """Wait for a complete boundary, including lookahead for a decimal point."""
    buffer = ""
    remaining = limit
    iterator = aiter(stream)
    while True:
        try:
            async with asyncio.timeout(timeout):
                part = await anext(iterator)
        except StopAsyncIteration:
            break
        buffer += part
        while True:
            cut = next(
                (
                    m.end()
                    for m in BOUNDARY.finditer(buffer)
                    if not ABBREVIATION.search(buffer[: m.end()])
                ),
                None,
            )
            if cut is None:
                break
            phrase, buffer = buffer[:cut].strip(), buffer[cut:]
            if len(phrase) > remaining:
                return
            yield phrase
            remaining -= len(phrase) + 1
        if len(buffer.strip()) > remaining:
            return
    if buffer.strip() and len(buffer.strip()) <= remaining:
        yield buffer.strip()


class Receptionist(agents.Agent):
    def __init__(self, emit):
        super().__init__(instructions=INSTRUCTIONS)
        self.emit = emit
        self.turn = 0
        self.max_replies = MAX_REPLIES
        self.postal = None
        self.direct = None
        self.epoch = 0
        self.invalid = False
        self.generating = False
        self.first_audio = False
        self.input_seconds = 0.0
        self.characters = 0

    async def on_user_turn_completed(self, turn_ctx, new_message):
        if self.turn >= self.max_replies:
            self.emit("limit")
            raise agents.StopResponse()
        self.turn += 1
        self.invalid = False
        self.epoch += 1
        self.first_audio = False

        self.direct = None
        if new_message is not None:
            self.direct = self.postal_reply(new_message.text_content or "")

    def postal_reply(self, raw):
        """Only repeat a known fictional postal area, never an arbitrary code."""
        text = normalize(raw)
        if contains(text, "pin", "पिन", "pincode", "पिनकोड"):
            if any(len(group) > 1 for group in digit_groups(text)) or not contains(
                text, "repeat", "रिपीट", "phir", "फिर"
            ):
                self.postal = demo_pin(raw)
            if contains(text, "bank", "atm", "otp", "बैंक", "ओटीपी"):
                self.postal = None
            if self.postal:
                return (
                    ("मैं Aira, AI receptionist हूँ। " if self.turn == 1 else "")
                    + "आपका demo postal PIN "
                    + " ".join(self.postal)
                    + " है।"
                )
            return "Please use a fictional demo postal PIN only. Never share personal codes."
        if self.postal and text in ACKNOWLEDGEMENTS:
            return "जी, और क्या जानना चाहेंगे?"
        return None

    async def stt_node(self, audio, model_settings):
        policy = TurnPolicy(self.session)

        async def measured():
            async for frame in audio:
                self.input_seconds += frame.duration
                yield frame

        async for event in agents.Agent.default.stt_node(
            self, measured(), model_settings
        ):
            final = event.type == stt.SpeechEventType.FINAL_TRANSCRIPT
            if final or event.type == stt.SpeechEventType.INTERIM_TRANSCRIPT:
                if not event.alternatives:
                    continue
                text = event.alternatives[0].text
                if not policy.accept(text, final=final):
                    continue
                speech = self.session.current_speech
                if (
                    final
                    and speech
                    and speech.allow_interruptions
                    and not speech.interrupted
                    and not speech.done()
                ):
                    # LiveKit cancels the producer tasks and trims spoken history.
                    # Invalidate local work before callbacks can publish late data.
                    self.invalidate()
                    self.session.interrupt()
            yield event

    def invalidate(self):
        self.invalid = True
        self.epoch += 1
        self.generating = False

    async def llm_node(self, chat_ctx, tools, model_settings):
        if self.invalid:
            return
        epoch = self.epoch
        if self.direct:
            yield self.direct
            yield agents.FlushSentinel()
            return
        started = perf_counter()
        self.generating = True

        async def deltas():
            first = True
            stream = agents.Agent.default.llm_node(
                self, chat_ctx, tools, model_settings
            )
            async with aclosing(stream):
                async for chunk in stream:
                    if epoch != self.epoch:
                        return
                    if (
                        isinstance(chunk, llm.ChatChunk)
                        and chunk.delta
                        and chunk.delta.content
                    ):
                        if first:
                            self.emit(
                                "token", ms=round((perf_counter() - started) * 1000)
                            )
                            first = False
                        yield chunk.delta.content

        try:
            sent = False
            async with aclosing(deltas()) as parts:
                async for phrase in phrases(parts):
                    if epoch != self.epoch:
                        return
                    yield (" " if sent else "") + phrase
                    yield agents.FlushSentinel()
                    sent = True
            if not sent and epoch == self.epoch:
                self.emit("error", stage="model")
        except TimeoutError:
            if epoch == self.epoch:
                self.emit("timeout", stage="model")
        finally:
            if epoch == self.epoch:
                self.generating = False

    async def speak(self, text, model_settings):
        async for frame in agents.Agent.default.tts_node(self, text, model_settings):
            yield frame

    async def tts_node(self, text, model_settings):
        if self.invalid:
            return
        epoch = self.epoch
        started = perf_counter()

        async def counted():
            async for part in text:
                if epoch != self.epoch:
                    return
                self.characters += len(part)
                yield part

        async with aclosing(self.speak(counted(), model_settings)) as audio:
            while True:
                try:
                    async with asyncio.timeout(12):
                        frame = await anext(audio)
                except StopAsyncIteration:
                    break
                except TimeoutError:
                    if epoch == self.epoch:
                        self.invalidate()
                        self.emit("timeout", stage="synthesis")
                    return
                if epoch != self.epoch:
                    return
                if not self.first_audio:
                    self.first_audio = True
                    self.emit(
                        "audio",
                        overlap=self.generating,
                        ms=round(1000 * (perf_counter() - started)),
                    )
                yield frame
