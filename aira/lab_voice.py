"""Use LiveKit's playout completion as the boundary for demo confirmations."""

import asyncio
from contextlib import aclosing

from livekit import agents
from livekit.agents import llm

from aira.details import FAMILY_LIMIT, contains, normalize
from aira.dialog import (
    ECG_CONTINUATION,
    ECG_FOLLOWUP,
    ECG_UNAVAILABLE,
    EDIT_HELP,
    HELP,
    RECOVER,
    TEST_MENU,
    Desk,
    Intent,
)
from aira.lab import Tool
from aira.providers import MAX_CHARS
from aira.streaming import Receptionist

LAB_REPLIES = 6
LAB_SECONDS = 100


class Routing(Tool):
    intent: Intent


@agents.function_tool
async def route_request(intent: Intent) -> Intent:
    """Select one demo lab intent. Use details for partial input and clarify when unsure."""
    return intent


async def read_intent(stream):
    # This tool has no parameters for consent, test values, prices or success.
    calls = []
    async for chunk in stream:
        if isinstance(chunk, llm.ChatChunk) and chunk.delta:
            calls.extend(chunk.delta.tool_calls)
    if len(calls) != 1 or calls[0].name != "route_request":
        return "clarify"
    try:
        choice = Routing.model_validate_json(calls[0].arguments)
    except ValueError:
        return "clarify"
    return await route_request(choice.intent)


class LabAgent(Receptionist):
    def __init__(self, emit, desk=None):
        super().__init__(emit)
        self.max_replies = LAB_REPLIES
        self.desk = desk or Desk()
        self.heard = None
        self.lock = asyncio.Lock()
        self.hinglish = False

    def bind(self, session):
        @session.on("user_state_changed")
        def onset(event):
            if event.new_state == "speaking":
                self.heard = (
                    self.desk.played if session.agent_state == "listening" else None
                )

        @session.on("speech_created")
        def created(event):
            proposal = self.desk.pending
            if not proposal:
                return
            expected = self.direct
            epoch = self.epoch

            def finished(handle):
                messages = [
                    m
                    for m in handle.chat_items
                    if m.type == "message" and m.role == "assistant"
                ]
                if (
                    epoch == self.epoch
                    and self.first_audio
                    and not handle.interrupted
                    and handle.exception() is None
                    and len(messages) == 1
                    and not messages[0].interrupted
                    and messages[0].text_content == expected
                ):
                    self.desk.playback(proposal.key, proposal.text, False)

            event.speech_handle.add_done_callback(finished)

    async def classify(self, raw):
        # Only the current ambiguous turn is needed. Never send booking history.
        ctx = llm.ChatContext()
        ctx.add_message(
            role="system",
            content=(
                "Route the caller's Hindi or English request via route_request. "
                "Catalog covers test facts. Details means a partial booking. "
                "Use clarify for medical questions. Do not answer or execute actions."
            ),
        )
        ctx.add_message(role="user", content=raw)
        stream = agents.Agent.default.llm_node(
            self, ctx, [route_request], agents.ModelSettings(tool_choice="required")
        )
        try:
            async with asyncio.timeout(6), aclosing(stream):
                return await read_intent(stream)
        except (TimeoutError, agents.APIError):
            return "clarify"

    async def on_user_turn_completed(self, turn_ctx, new_message):
        heard, self.heard = self.heard, None
        async with self.lock:
            await super().on_user_turn_completed(turn_ctx, new_message)
            raw = new_message.text_content or ""
            self.hinglish |= any("\u0900" <= ch <= "\u097f" for ch in raw) or contains(
                normalize(raw),
                "mera",
                "mummy",
                "hai",
                "kal",
                "baje",
                "karna",
                "karo",
                "mujhe",
                "karwana",
                "bhai",
                "ka",
            )
            answer = await self.desk.respond(raw, heard=heard, classify=self.classify)
            if self.hinglish:
                answer = spoken_hinglish(answer)
            if self.turn == 1:
                intro = (
                    "मैं Aira, AI receptionist हूँ। सिर्फ demo details दें। "
                    if self.hinglish
                    else "I'm Aira, an AI. Use fictional details only. "
                )
                if len(intro + answer) > MAX_CHARS:
                    intro = (
                        "Aira AI, सिर्फ demo। "
                        if self.hinglish
                        else "Aira AI, demo only. "
                    )
                answer = intro + answer
            if len(answer) > MAX_CHARS:
                self.desk.pending = None
                answer = "I'm Aira, an AI. Please use fictional details and ask about fewer tests at a time."
            self.direct = answer


def spoken_hinglish(text):
    # Render the same validated fields without a second generative rewrite.
    for source, target in (
        (
            ECG_CONTINUATION,
            "जी, आप ECG करवाना चाहते हैं। यहाँ ECG की बुकिंग नहीं होती।",
        ),
        (
            ECG_UNAVAILABLE,
            "इस demo में ECG उपलब्ध नहीं है। यहाँ CBC, Thyroid profile और HbA1c हैं।",
        ),
        (
            ECG_FOLLOWUP,
            "ECG यहाँ बुक नहीं हो सकता। Demo callback की request के लिए callback बोलिए।",
        ),
        (RECOVER, "माफ़ कीजिए, मैं ठीक से समझ नहीं पाई। आप किस test के बारे में पूछ रहे थे?"),
        (FAMILY_LIMIT, "इस demo में आप अपने लिए, मम्मी या पापा के लिए बुक कर सकते हैं।"),
        (EDIT_HELP, "क्या बदलना है, test, तारीख या समय? अभी कोई बदलाव नहीं हुआ।"),
        (
            HELP,
            "मैं demo tests, home collection और report status में मदद कर सकती हूँ। आपको क्या जानना है?",
        ),
        ("That test isn't available in this demo. ", "इस demo में वह test उपलब्ध नहीं है। "),
        (TEST_MENU, "आपको कौन सा test चाहिए? यहाँ CBC, Thyroid profile और HbA1c हैं।"),
        (
            "Save a simulated callback request only? Say confirm.",
            "Demo callback की request सेव करूँ? सही है तो confirm बोलिए।",
        ),
        (
            "Demo callback request saved. No call or transfer was made.",
            "Demo request सेव हो गई। कोई असली कॉल नहीं आएगी।",
        ),
        (
            "Please repeat the demo postal PIN in two groups of three digits.",
            "Demo postal PIN तीन तीन अंक करके फिर से बोलिए।",
        ),
        (
            "Please give the six-digit demo postal PIN, one digit at a time.",
            "छह अंकों का demo postal PIN एक एक अंक बोलिए।",
        ),
        ("Please give the collection date.", "Collection किस दिन चाहिए?"),
        ("Please give the time from 8 to 11 AM IST.", "सुबह आठ से ग्यारह के बीच कितने बजे?"),
        ("Please give the test name for each person.", "किसके लिए कौन सा test चाहिए?"),
        ("Book home collection,", "Home collection बुक करें,"),
        (
            "That slot is full. Please choose another time.",
            "यह slot भर गया है। दूसरा समय बताइए।",
        ),
        ("You ", "आपका "),
        ("Mother ", "मम्मी का "),
        ("Father ", "पापा का "),
        ("Say confirm.", "सही है तो confirm बोलिए।"),
        ("Demo visit booked.", "Demo booking हो गई।"),
        ("Demo visit cancelled.", "Demo booking cancel हो गई।"),
        ("Demo visit rescheduled.", "Demo booking बदल दी गई।"),
        (
            "Demo home collection is available there.",
            "वहाँ demo home collection उपलब्ध है।",
        ),
        (
            "That area is outside demo coverage.",
            "वहाँ demo home collection उपलब्ध नहीं है।",
        ),
        ("Demo report is not ready yet.", "Demo report अभी तैयार नहीं है।"),
        ("Demo report ready.", "Demo report तैयार है।"),
        (
            "Please say your six-digit demo booking reference and four-digit demo code.",
            "छह अंकों का demo booking reference और चार अंकों का demo code बताइए।",
        ),
    ):
        text = text.replace(source, target)
    return text
