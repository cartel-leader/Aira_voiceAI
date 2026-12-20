"""Reproducible, machine-local speech fixture. No recorded user audio."""

import subprocess
import wave
from pathlib import Path

from livekit import rtc

GREETING = "Namaste! I'm Aira, your AI lab receptionist. Please use fictional details only. This is a voice check."
WAV = Path(".local/greeting.wav")
RATE = 24_000
FRAME_SAMPLES = RATE // 50


def frames(path=WAV):
    with wave.open(str(path), "rb") as audio:
        if (audio.getframerate(), audio.getnchannels(), audio.getsampwidth()) != (
            RATE,
            1,
            2,
        ):
            raise ValueError("Expected 24 kHz mono PCM16")
        if not audio.getnframes():
            raise ValueError("Empty greeting")
        while data := audio.readframes(FRAME_SAMPLES):
            yield rtc.AudioFrame(
                data=data,
                sample_rate=RATE,
                num_channels=1,
                samples_per_channel=len(data) // 2,
            )


def generate(path, text, rate=RATE, speed=160):
    WAV.parent.mkdir(exist_ok=True)
    subprocess.run(
        [
            "say",
            "-v",
            "Rishi",
            "-r",
            str(speed),
            "-o",
            str(path),
            f"--data-format=LEI16@{rate}",
            text,
        ],
        check=True,
    )
    with wave.open(str(path), "rb") as result:
        if not any(result.readframes(result.getnframes())):
            raise ValueError("Synthetic voice unavailable")


if __name__ == "__main__":
    from aira.rehearsal import LINES

    generate(WAV, GREETING)
    generate(
        WAV.parent / "caller.wav",
        "Kal subah CBC aur HbA1c ke baare mein bataiye.",
        rate=16000,
        speed=165,
    )
    for line, path in LINES.items():
        generate(path, line)
    print(f"Generated {sum(frame.duration for frame in frames()):.2f}s local greeting.")
