"""Local audio fixtures, VAD coverage and separate, opt-in transcription scoring."""

import argparse
import asyncio
import json
import logging
import math
import os
import random
import re
import selectors
import subprocess
import sys
import time
import wave
from array import array
from contextlib import aclosing
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from livekit import rtc
from livekit.agents import APIError, stt
from livekit.plugins import silero

from aira.audio import generate
from aira.details import NUMBERS, normalize
from aira.providers import STT_MODEL, session_options
from aira.telemetry import STT_PER_MIN
from scripts.bench_cases import CASES, DAY, Case
from scripts.benchmark import metadata, rate, replay, save, summarize
from scripts.vad_check import RATE, count_segments

RECORD_SECONDS = 16
TAKE_TIMEOUT = 20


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
    human = await human_rows(model)
    return {
        "generator": "macOS Rishi 165 wpm, mono PCM16 16 kHz",
        "generated_sources": len(CASES),
        "augmented": len(rows) - len(CASES),
        "human_clips": len(human),
        "rows": rows + human,
        "stt": None,
        "seed": 42,
    }


def saved_takes():
    """Use the same recording validation for resume and local scoring."""
    cases = {case.name: case for case in CASES}
    for path in sorted(Path("recordings").glob("*/manifest.json")):
        session = json.loads(path.read_text())
        if session.get("consent") != "self, local only":
            continue
        for item in session["clips"]:
            case = cases.get(item["source"])
            if not case or case.split != item["split"]:
                continue
            try:
                samples = read(path.parent / f"{case.name}.wav")
            except (FileNotFoundError, wave.Error, ValueError, EOFError):
                continue
            if len(samples) == RATE * RECORD_SECONDS and any(samples):
                yield case, samples


async def human_rows(model):
    human = []
    for case, samples in saved_takes():
        human.append(
            {
                "source": case.name,
                "split": case.split,
                "kind": "human",
                "segments": await count_segments(model, samples),
            }
        )
    return human


async def check_recordings():
    rows = await human_rows(silero.VAD.load())
    if not rows:
        raise SystemExit("No consented clips found. Run make record-prompts first.")
    for row in rows:
        print(row["split"], row["source"], "speech segments", row["segments"])
    print("Speech detected", sum(row["segments"] > 0 for row in rows), "of", len(rows))
    print("Local detection only. No transcription or uploads.")
    save({"run": metadata(), "rows": rows}, "human-vad")


def pending_prompts(split):
    cases = [case for case in CASES if case.split == split]
    saved = {case.name for case, _ in saved_takes() if case.split == split}
    return [(i, case) for i, case in enumerate(cases, 1) if case.name not in saved]


def capture_take():
    # A native device read or close can block even after Ctrl+C. Keep the
    # deadline and terminal in the parent, and keep unsaved audio in RAM.
    cmd = [
        sys.executable,
        str(Path(__file__).with_name("record_take.py")),
        str(RATE),
        str(RECORD_SECONDS),
    ]
    deadline = time.monotonic() + TAKE_TIMEOUT
    data = bytearray()
    started = None
    last_tick = None
    print("Opening microphone...", flush=True)
    with subprocess.Popen(
        cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE
    ) as proc:
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(proc.stdout, selectors.EVENT_READ)
                while True:
                    now = time.monotonic()
                    remaining = deadline - now
                    if remaining <= 0:
                        raise TimeoutError
                    if started is not None and int(now - started) != last_tick:
                        last_tick = int(now - started)
                        seconds = RECORD_SECONDS - last_tick
                        status = f"{seconds}s left" if seconds > 0 else "Finishing..."
                        print(
                            f"\r{status}  (timeout in {math.ceil(remaining)}s)    ",
                            end="",
                            flush=True,
                        )
                    if not selector.select(min(1, remaining)):
                        continue
                    chunk = os.read(proc.stdout.fileno(), 65536)
                    if not chunk:
                        break
                    if started is None:
                        if chunk[:1] != b"R":
                            return None
                        started = time.monotonic()
                        print("Recording now. Read the prompt once.", flush=True)
                        chunk = chunk[1:]
                    data.extend(chunk)
            result = proc.wait(timeout=max(0, deadline - time.monotonic()))
        except (TimeoutError, subprocess.TimeoutExpired):
            print(f"\nTimed out after {TAKE_TIMEOUT}s. Take discarded.")
            return None
        finally:
            if proc.poll() is None:
                proc.kill()
            print()
    if result or len(data) != RATE * RECORD_SECONDS * 2 or not any(data):
        print("Microphone failed or capture was empty or incomplete.")
        return None
    print("Recording stopped.")
    return data


def record(split):
    """Manual, local collection. Only the fixed synthetic prompts are permitted."""
    import uuid

    pending = pending_prompts(split)
    if not pending:
        print(f"All {split} prompts already saved.")
        return
    total = sum(case.split == split for case in CASES)
    print("Read only the fictional prompts. No names, real addresses or bystanders.")
    print(
        "Private files on this Mac. No uploads. Delete the session folder to withdraw."
    )
    print(f"{total - len(pending)}/{total} saved. Next prompt {pending[0][0]}/{total}.")
    if (
        input("Type I CONSENT to record your own voice for local tests: ")
        != "I CONSENT"
    ):
        return
    folder = Path("recordings") / uuid.uuid4().hex
    manifest = {"consent": "self, local only", "clips": []}
    for index, case in pending:
        action = "record"
        while True:
            print(f"[{index}/{total}] {case.utterance}")
            if (
                input(f"Enter to {action} {RECORD_SECONDS} seconds, q to end: ").lower()
                == "q"
            ):
                return
            action = "retry"
            try:
                data = capture_take()
            except KeyboardInterrupt:
                print("Take cancelled.")
                continue
            if data is None:
                continue
            choice = input(
                "KEEP to save, r to retry, q to quit, Enter to skip: "
            ).strip()
            if choice.lower() == "q":
                return
            if choice.lower() == "r":
                continue
            if choice == "KEEP":
                folder.mkdir(mode=0o700, parents=True, exist_ok=True)
                with wave.open(str(folder / (case.name + ".wav")), "wb") as f:
                    f.setparams((1, 2, RATE, 0, "NONE", ""))
                    f.writeframes(data)
                manifest["clips"].append(
                    {"source": case.name, "kind": "human", "split": split}
                )
                temp = folder / "manifest.tmp"
                temp.write_text(json.dumps(manifest, indent=2))
                temp.replace(folder / "manifest.json")
                print(f"Saved in {folder}")
            break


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


# Secondary, deliberately limited vocabulary. Keep literal WER alongside it.
SPELLINGS = {
    "कल": "kal",
    "सुबह": "subah",
    "बजे": "baje",
    "मेरा": "mera",
    "मम्मी": "mummy",
    "पापा": "papa",
    "का": "ka",
    "घर": "ghar",
    "पे": "pe",
    "और": "aur",
    "नहीं": "nahi",
    "नही": "nahi",
    "थायरॉइड": "thyroid",
    "थायराइड": "thyroid",
    "पिन": "pin",
    "बुक": "book",
    "करो": "karo",
    "रुको": "ruko",
    "परसों": "parso",
    "कवरेज": "coverage",
    "डेमो": "demo",
    "एड्रेस": "address",
    "माय": "my",
    "होम": "home",
    "कलेक्शन": "collection",
}


def equivalent_words(text):
    text = re.sub(r"(?<=\d):00(?!\d)", "", text)
    tokens = normalize(text).replace("एच बी ए वन सी", "hba1c").split()
    output = []
    for token in tokens:
        # Hindi 'do' can be a verb. Avoid collapsing it into a number.
        word = SPELLINGS.get(token, token)
        if word in {
            "zero",
            "one",
            "two",
            "three",
            "four",
            "five",
            "six",
            "seven",
            "eight",
            "nine",
            "ten",
            "eleven",
        }:
            word = NUMBERS[word]
        output.extend(list(word) if word.isdecimal() and len(word) >= 3 else [word])
    return output


def aligned_errors(reference, hypothesis):
    a, b = equivalent_words(reference), equivalent_words(hypothesis)
    return rate(distance(a, b), len(a))


def corpus(rows):
    scores = {}
    for key in ("wer", "cer"):
        scores[key] = rate(
            sum(r[key]["count"] for r in rows), sum(r[key]["n"] for r in rows)
        )
    return scores


def speak_digits(text):
    words = [
        "zero",
        "one",
        "two",
        "three",
        "four",
        "five",
        "six",
        "seven",
        "eight",
        "nine",
    ]
    return re.sub(
        r"\b(?:[0-9]{3}|[0-9]{6})\b",
        lambda match: " ".join(words[int(d)] for d in match[0]),
        text,
    )


def prompts(suite, folder, digits=False):
    for case in CASES:
        if digits:
            # Development only. Keep the original string as the scoring label.
            if case.split != "dev" or speak_digits(case.utterance) == case.utterance:
                continue
            spoken = replace(
                case, prefix=speak_digits(case.prefix), suffix=speak_digits(case.suffix)
            )
        else:
            spoken = case
        if not suite and case.name != "quote":
            continue
        yield case, "initial", case.utterance, synthetic(spoken, folder)
        if case.edit:
            edited = replace(case, prefix=case.edit, suffix="")
            yield case, "edit", case.edit, synthetic(edited, folder)


# Freeze additional prompts separately from the original ten.
FRESH = (
    Case(
        "new_dad",
        "Book my father thyroid tomorrow at nine PIN one one zero zero zero two",
        700,
        "",
        ("110002", DAY, 9, {"father": ["Thyroid"]}),
        confirmation="confirm",
        split="holdout",
    ),
    Case(
        "new_cost",
        "Thyroid profile cost",
        700,
        "",
        fact="Thyroid: 700 rupees, blood, 24 hours.",
        split="holdout",
    ),
    Case(
        "new_area",
        "Coverage PIN four zero zero zero zero one",
        700,
        "",
        fact="Demo home collection is available there.",
        split="holdout",
    ),
)


def extra_prompts(folder):
    for case in FRESH:
        yield case, "initial", case.utterance, synthetic(case, folder)
    for case in (*CASES, *FRESH):
        if case.name in {"pause", "new_area"}:
            grouped = replace(
                case, prefix="four zero zero", suffix="zero zero one", gap_ms=650
            )
            yield case, "grouped", grouped.utterance, synthetic(grouped, folder)
    # Fixed caller responses. Only replay one if the desk requests that field.
    for case in CASES:
        if case.name not in {"date", "ack", "pause"}:
            continue
        pin, _, hour, _ = case.before
        for field, answer in (
            ("pin", speak_digits(pin)),
            ("time", f"Morning {hour} baje"),
        ):
            yield (
                case,
                field,
                answer,
                synthetic(replace(case, prefix=answer, suffix=""), folder),
            )


async def live(suite=False, digits=False, repair=False):
    """Only generated probes. No microphone, LLM, speech synthesis or live writes."""
    from dotenv import dotenv_values
    from livekit.plugins import sarvam

    with TemporaryDirectory() as folder:
        clips = list(prompts(suite, Path(folder), digits))
        if repair:
            clips.extend(extra_prompts(Path(folder)))
    seconds = sum(len(pcm) for _, _, _, pcm in clips) / RATE
    estimate = seconds * STT_PER_MIN / 60
    if seconds > 120:
        raise SystemExit("Generated audio exceeds the two-minute limit.")
    print(
        f"{len(clips)} synthetic clips, {seconds:.2f}s, INR {estimate:.4f} duration estimate at 2026-12-22 rates.",
        flush=True,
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
    rows = []
    result = {
        "run": metadata(),
        "kind": "generated",
        "model": STT_MODEL,
        "digit_by_digit": digits,
        "language": "hi-IN",
        "mode": "codemix",
        "sample_rate": RATE,
        "rate_inr_min": STT_PER_MIN,
        "rate_date": "2026-12-22",
        "planned_seconds": seconds,
        "planned_inr": estimate,
        "rows": rows,
    }
    model = sarvam.STT(
        api_key=key,
        model=STT_MODEL,
        language="hi-IN",
        mode="codemix",
        flush_signal=True,
    )
    transcripts = {}
    try:
        for case, turn, reference, samples in clips:
            row = {
                "source": case.name,
                "turn": turn,
                "split": case.split,
                "seconds": len(samples) / RATE,
            }
            rows.append(row)
            try:
                text = await recognize(model, samples)
            except (TimeoutError, APIError, OSError, ValueError, RuntimeError) as exc:
                row["failure"] = type(exc).__name__
                break
            row.update(errors(reference, text))
            row["mapped_edits"] = aligned_errors(reference, text)
            row["empty"] = not bool(text.strip())
            # Store only synthetic outputs in the private report for error analysis.
            row["transcript"] = text
            transcripts[case.name, turn] = text
            print(case.name, turn, "scored", flush=True)
    finally:
        await model.aclose()
    result["completed"] = len(transcripts)
    result["attempted_inr"] = sum(r["seconds"] for r in rows) * STT_PER_MIN / 60
    result["scores"] = {}
    with TemporaryDirectory() as work:
        for split in ("dev", "holdout", "fresh"):
            cases = (
                FRESH if split == "fresh" else [c for c in CASES if c.split == split]
            )
            names = {c.name for c in cases}
            group = [
                r
                for r in rows
                if r["source"] in names
                and r["turn"] in {"initial", "edit"}
                and "wer" in r
            ]
            if not group:
                continue
            tasks = []
            repaired = []
            for case in cases:
                if (case.name, "initial") not in transcripts:
                    continue
                if case.edit and (case.name, "edit") not in transcripts:
                    continue
                observed = replace(
                    case,
                    prefix=transcripts[case.name, "initial"],
                    suffix="",
                    edit=transcripts.get((case.name, "edit"), ""),
                )
                task = await replay(observed, Path(work) / case.name)
                if case.edit and not observed.edit:
                    task.update(after=False, ok=False)
                tasks.append(task)
                if repair:
                    answers = {
                        field: transcripts[case.name, field]
                        for field in ("pin", "time", "grouped")
                        if (case.name, field) in transcripts
                    }
                    second = await replay(
                        observed, Path(work) / (case.name + "-retry"), answers
                    )
                    if case.edit and not observed.edit:
                        second.update(after=False, ok=False)
                    repaired.append(second)
            result["scores"][split] = corpus(group) | {
                "scripted_followups": summarize(tasks)
            }
            if repair:
                result["scores"][split]["with_repair"] = summarize(repaired)
    result["corpus"] = corpus([r for r in rows if "wer" in r])
    save(result, "stt")
    if len(transcripts) != len(clips):
        raise SystemExit("Stopped on stream failure. Inspect the private report.")


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--record", choices=["dev", "holdout"])
    mode.add_argument("--check-recordings", action="store_true")
    mode.add_argument("--live", action="store_true")
    mode.add_argument("--repair", action="store_true")
    mode.add_argument("--suite", action="store_true")
    mode.add_argument("--digits", action="store_true")
    args = parser.parse_args()
    if args.record:
        record(args.record)
    elif args.check_recordings:
        asyncio.run(check_recordings())
    else:
        asyncio.run(
            live(args.suite or args.digits or args.repair, args.digits, args.repair)
        )
