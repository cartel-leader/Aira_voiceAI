"""Real inference is opt-in. Only the worker receives provider credentials."""

import os

from livekit import agents

from aira.turns import NORMAL_DELAY

STT_MODEL = "saaras:v3"
GEMINI_MODEL = "gemini-3.8-flash"
TTS_MODEL = "bulbul:v4-flash"
SPEAKER = "ishita_enhi_customer"
LIVE_SECONDS = 45
MAX_REPLIES = 2
MAX_CHARS = 180
MODEL_TIMEOUT = 18


def live_models():
    from livekit.plugins import google, sarvam

    sarvam_key = os.environ["SARVAM_API_KEY"]
    return {
        "stt": sarvam.STT(
            api_key=sarvam_key,
            model=STT_MODEL,
            language="hi-IN",
            mode="codemix",
        ),
        "llm": sarvam.LLM(
            api_key=sarvam_key,
            model="sarvam-105b-conversations",
            base_url="https://api.sarvam.ai/v2",
            max_tokens=192,
        )
        if os.getenv("AIRA_LLM", "sarvam") == "sarvam"
        else google.LLM(
            api_key=os.environ["GEMINI_API_KEY"],
            model=GEMINI_MODEL,
            max_output_tokens=192,
            # Gemini 3.8 Flash rejects MINIMAL even though the plugin accepts it.
            thinking_config={"thinking_level": "LOW"},
        ),
        "tts": sarvam.TTS(
            api_key=sarvam_key,
            model=TTS_MODEL,
            speaker=SPEAKER,
            target_language_code="hi-IN",
            speech_sample_rate=24000,
            max_chunk_length=MAX_CHARS,
            min_buffer_size=30,
        ),
    }


def session_options():
    # Avoid speculative requests and repeated charges for a failing connection.
    options = agents.APIConnectOptions(max_retry=0, timeout=10)
    return {
        "turn_handling": {
            "turn_detection": "vad",
            "endpointing": {
                "mode": "fixed",
                "min_delay": NORMAL_DELAY,
                "max_delay": 3.0,
            },
            "preemptive_generation": {"enabled": False},
            "interruption": {
                "mode": "vad",
                "min_duration": 0.064,
                "resume_false_interruption": True,
                "false_interruption_timeout": 0.65,
            },
        },
        "conn_options": agents.SessionConnectOptions(
            stt_conn_options=options,
            llm_conn_options=agents.APIConnectOptions(
                max_retry=0, timeout=MODEL_TIMEOUT
            ),
            tts_conn_options=options,
            max_unrecoverable_errors=1,
        ),
    }
