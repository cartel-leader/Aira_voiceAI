"""Matched, provider-free Chrome replays against our own local rehearsal."""

import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from livekit import agents

from aira.audio import generate
from aira.providers import session_options
from scripts.benchmark import metadata, percentile, rate, save


def distribution(values):
    return {
        "n": len(values),
        "p50_ms": percentile(values, 0.5),
        "p95_ms": percentile(values, 0.95),
    }


def score(rows):
    valid = [r for r in rows if r.get("scheduled") and r.get("reply_ms") is not None]
    genuine = [r for r in valid if r["kind"] == "interrupt"]
    controls = [r for r in valid if r["kind"] == "ack"]
    stopped = [
        r
        for r in genuine
        if r["interrupted"] and not r["late"] and r["stop_ms"] is not None
    ]
    return {
        "rows": rows,
        "opportunities": len(rows),
        "invalid": len(rows) - len(valid),
        "non_tool_reply": distribution([r["reply_ms"] for r in valid]),
        "tool_reply": None,
        "stop": distribution([r["stop_ms"] for r in stopped]),
        "missed": rate(len(genuine) - len(stopped), len(genuine)),
        "no_second_reply": rate(
            sum(not r["answered"] or not r["resumed"] for r in genuine), len(genuine)
        ),
        "false_stops": rate(
            sum(r["interrupted"] or not r["complete"] for r in controls), len(controls)
        ),
    }


def run(mode, ack):
    cmd = [
        sys.executable,
        "-u",
        "scripts/run.py",
        "--pipeline",
        "rehearsal",
        "--replay",
        mode,
    ]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True) as launcher:
        try:
            if "ready at" not in launcher.stdout.readline():
                raise RuntimeError("Stop any previous Aira launcher, then retry.")
            result = subprocess.run(
                ["node", "benchmark.mjs", mode, str(ack.absolute())],
                cwd="web",
                text=True,
                stdout=subprocess.PIPE,
                check=True,
                timeout=210,
            )
            rows = [json.loads(line) for line in result.stdout.splitlines()]
            if len(rows) != 4:
                raise RuntimeError("Incomplete replay")
            return score(rows)
        finally:
            launcher.terminate()


def experiment():
    report = {
        "run": metadata(),
        "replay": {},
        "conditions": "Local LiveKit 1.14.1, fixture STT, LLM and PCM, real Silero. Browser signal proxy, non-tool.",
        "threshold": 0.01,
        "window_samples": 1024,
        "poll_ms": 12,
    }
    with TemporaryDirectory() as work:
        ack = Path(work) / "ack.wav"
        generate(ack, "Haan ji.", rate=16000)
        for mode in ("default", "tuned"):
            options = session_options()
            if mode == "default":
                del options["turn_handling"]["interruption"]["min_duration"]
            session = agents.AgentSession(**options)
            duration = session.options.interruption["min_duration"]
            print(f"Replaying {mode} duration ({duration}s)", flush=True)
            report["replay"][mode] = run(mode, ack) | {"min_duration": duration}
    return report


if __name__ == "__main__":
    os.umask(0o077)
    save(experiment(), "replay")
