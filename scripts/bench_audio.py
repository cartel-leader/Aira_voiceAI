"""Local audio fixtures, VAD coverage and separate, opt-in transcription scoring."""

import argparse
import asyncio
import json
import logging
import math
import os
import random
import wave
from array import array
from contextlib import aclosing
from pathlib import Path
from tempfile import TemporaryDirectory

from livekit import rtc
from livekit.agents import APIError, stt
from livekit.plugins import silero

from aira.audio import generate
from aira.details import normalize
from aira.providers import STT_MODEL, session_options
from aira.telemetry import STT_PER_MIN
from scripts.bench_cases import CASES
from scripts.benchmark import metadata, rate, save
from scripts.vad_check import RATE, count_segments


def distance(a, b):
    """Minimum insertions, substitutions and deletions using two DP rows."""
    previous = list(range(len(b) + 1))
    for i, left in enumerate(a, 1):
        row = [i]
        for j, right in enumerate(b, 1):
            row.append(
                min(row[-1] + 1, previous[j] + 1, previous[j - 1] + (left != right))
            )
        previous = row
    return previous[-1]


def errors(reference, hypothesis):
    a, b = normalize(reference), normalize(hypothesis)
    return {
        "wer": rate(distance(a.split(), b.split()), len(a.split())),
        "cer": rate(
            distance(a.replace(" ", ""), b.replace(" ", "")), len(a.replace(" ", ""))
        ),
    }


def synthetic(case, folder):
    samples = array("h")
    for index, phrase in enumerate((case.prefix, case.suffix)):
        if not phrase:
            continue
        if index:
            samples.extend([0] * (case.gap_ms * RATE // 1000))
        path = folder / f"{case.name}-{index}.wav"
        generate(path, phrase, rate=RATE, speed=165)
        samples.extend(read(path))
    return samples


def read(path):
    with wave.open(str(path), "rb") as f:
        if f.getparams()[:3] != (1, 2, RATE):
            raise ValueError("Expected mono PCM16 at 16 kHz")
        return array("h", f.readframes(f.getnframes()))


def variants(clean):
    yield "generated", clean
    yield "quiet", array("h", (round(x / 8) for x in clean))
    for condition in ("fan_proxy", "traffic_proxy"):
        rng = random.Random(42)
        noisy = array("h")
        low = 0
        for i, x in enumerate(clean):
            t = i / RATE
            low = 0.94 * low + 0.06 * rng.uniform(-1, 1)
            noise = (
                600 * math.sin(2 * math.pi * 100 * t) + 900 * low
                if condition == "fan_proxy"
                else 6000 * low * math.sin(math.pi * t / 3) ** 2
            )
            noisy.append(max(-32768, min(32767, round(x + noise))))
        yield condition, noisy


async def audio_suite():
    model = silero.VAD.load()
    rows = []
    with TemporaryDirectory() as folder:
        for case in CASES:
            for kind, samples in variants(synthetic(case, Path(folder))):
                count = await count_segments(model, samples)
                rows.append(
                    {
                        "source": case.name,
                        "split": case.split,
                        "kind": kind,
                        "seconds": round(len(samples) / RATE, 3),
                        "segments": count,
                    }
                )
    human = []
    for manifest in sorted(Path("recordings").glob("*/manifest.json")):
        session = json.loads(manifest.read_text())
        if session.get("consent") != "self, local only":
            continue
        for item in session["clips"]:
            case = next(c for c in CASES if c.name == item["source"])
            count = await count_segments(
                model, read(manifest.parent / (case.name + ".wav"))
            )
            human.append(
                {
                    "source": case.name,
                    "split": case.split,
                    "kind": "human",
                    "segments": count,
                }
            )
    return {
        "generator": "macOS Rishi 165 wpm, mono PCM16 16 kHz",
        "generated_sources": len(CASES),
        "augmented": len(rows) - len(CASES),
        "human_clips": len(human),
        "rows": rows + human,
        "stt": None,
        "seed": 42,
    }


def record(split):
    """Manual, local collection. Only the fixed synthetic prompts are permitted."""
    import uuid

    import sounddevice as sd

    print("Read only the fictional prompts. No names, real addresses or bystanders.")
    print(
        "Private files on this Mac. No uploads. Delete the session folder to withdraw."
    )
    if (
        input("Type I CONSENT to record your own voice for local tests: ")
        != "I CONSENT"
    ):
        return
    folder = Path("recordings") / uuid.uuid4().hex
    folder.mkdir(mode=0o700, parents=True)
    manifest = {"consent": "self, local only", "clips": []}
    for case in CASES:
        if case.split != split:
            continue
        print(case.utterance)
        if input("Enter to record 12 seconds, q to end: ").lower() == "q":
            break
        with sd.RawInputStream(samplerate=RATE, channels=1, dtype="int16") as mic:
            pcm, overflow = mic.read(RATE * 12)
            data = bytes(pcm)
        if overflow or not any(data):
            print("Discarding empty or incomplete capture.")
            continue
        if input("Type KEEP to save, anything else to discard: ") != "KEEP":
            continue
        with wave.open(str(folder / (case.name + ".wav")), "wb") as f:
            f.setparams((1, 2, RATE, 0, "NONE", ""))
            f.writeframes(data)
        manifest["clips"].append({"source": case.name, "kind": "human", "split": split})
        (folder / "manifest.json").write_text(json.dumps(manifest, indent=2))
    if not manifest["clips"]:
        folder.rmdir()
    else:
        print(folder)


async def recognize(model, samples):
    stream = model.stream(
        conn_options=session_options()["conn_options"].stt_conn_options
    )
    finals = []
    async with asyncio.timeout(25), aclosing(stream):
        for i in range(0, len(samples), 320):
            chunk = samples[i : i + 320]
            stream.push_frame(rtc.AudioFrame(chunk.tobytes(), RATE, 1, len(chunk)))
            await asyncio.sleep(len(chunk) / RATE)
        stream.end_input()
        async for event in stream:
            if (
                event.type == stt.SpeechEventType.FINAL_TRANSCRIPT
                and event.alternatives
            ):
                finals.append(event.alternatives[0].text)
    return " ".join(finals)


async def live():
    """One generated clip only. No microphone, LLM, TTS or lab requests."""
    import aiohttp
    from dotenv import dotenv_values
    from livekit.plugins import sarvam

    case = next(c for c in CASES if c.name == "quote")
    with TemporaryDirectory() as folder:
        samples = synthetic(case, Path(folder))
    seconds = len(samples) / RATE
    estimate = seconds * STT_PER_MIN / 60
    print(
        f"One synthetic clip, {seconds:.2f}s, INR {estimate:.4f} speech estimate at 2026-12-20 rates."
    )
    if (
        input("Check current rates and free balance. Type USE FREE CREDITS to send: ")
        != "USE FREE CREDITS"
    ):
        return
    key = dotenv_values(".env", interpolate=False).get("SARVAM_API_KEY")
    if not key:
        raise SystemExit("Missing SARVAM_API_KEY")
    logging.disable(logging.CRITICAL)
    result = {
        "run": metadata(),
        "source": case.name,
        "kind": "generated",
        "model": STT_MODEL,
        "seconds": seconds,
        "estimated_inr": estimate,
    }
    async with aiohttp.ClientSession() as http:
        model = sarvam.STT(
            api_key=key,
            model=STT_MODEL,
            language="hi-IN",
            mode="codemix",
            http_session=http,
            flush_signal=True,
        )
        try:
            text = await recognize(model, samples)
            result.update(errors(case.utterance, text))
            result["empty"] = not bool(text.strip())
        except (
            TimeoutError,
            APIError,
            aiohttp.ClientError,
            OSError,
            ValueError,
        ) as exc:
            result["failure"] = type(exc).__name__
        finally:
            await model.aclose()
    save(result, "stt")
    if "failure" in result or result.get("empty"):
        raise SystemExit("No transcript. Check the private report before any retry.")


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--record", choices=["dev", "holdout"])
    mode.add_argument("--live", action="store_true")
    args = parser.parse_args()
    if args.record:
        record(args.record)
    else:
        asyncio.run(live())
