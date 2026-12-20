"""Exercise Silero on one local synthetic clip and labelled variants."""

import asyncio
import wave
from array import array
from contextlib import aclosing
from pathlib import Path

from livekit import rtc
from livekit.agents.vad import VADEventType
from livekit.plugins import silero

RATE = 16000


async def count_segments(model, samples):
    async with aclosing(model.stream()) as stream:
        padded = samples + array("h", [0]) * RATE
        for offset in range(0, len(padded), 320):
            data = padded[offset : offset + 320]
            stream.push_frame(rtc.AudioFrame(data.tobytes(), RATE, 1, len(data)))
        stream.end_input()
        count = 0
        async for event in stream:
            if event.type == VADEventType.END_OF_SPEECH:
                count += 1
        return count


async def main():
    with wave.open(str(Path(".local/caller.wav")), "rb") as wav:
        assert (wav.getnchannels(), wav.getframerate(), wav.getsampwidth()) == (
            1,
            RATE,
            2,
        )
        samples = array("h", wav.readframes(wav.getnframes()))
    mid = len(samples) // 2
    cases = {
        "synthetic": samples,
        "quiet (-18 dB)": array("h", (round(x / 8) for x in samples)),
        "inserted pause (300 ms)": samples[:mid]
        + array("h", [0]) * 4800
        + samples[mid:],
        "silence": array("h", [0]) * len(samples),
    }
    model = silero.VAD.load()
    result = {}
    for name, case in cases.items():
        result[name] = await count_segments(model, case)
        print(f"{name} — {result[name]} speech segment(s)")
    assert result["synthetic"] >= 1 and result["silence"] == 0


if __name__ == "__main__":
    asyncio.run(main())
