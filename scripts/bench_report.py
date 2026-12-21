"""Write a private, reproducible report for the three independent checks."""

import argparse
import asyncio
import os

from scripts.bench_audio import audio_suite
from scripts.bench_replay import experiment
from scripts.benchmark import offline, save


def fraction(metric):
    return f"{metric['count']}/{metric['n']}" if metric["n"] else "unmeasured"


def verdict(measured, target):
    if measured is None:
        return "unmeasured"
    return "met" if measured < target else "miss"


def summary(data):
    run = data["run"]
    lines = [
        "# Aira | Local evaluation",
        "",
        f"Run {run['utc']} · commit {run['commit']} · dirty {run['dirty']}",
        f"LiveKit Agents {run['agents']} · Silero plugin {run['silero']}",
        "",
        "## Reference transcripts and isolated SQLite databases",
        "",
        "| Split | Tasks | Initial exact | Corrected exact | Facts | Unsafe writes | Premature fixed | Premature adaptive | Delayed fixed / adaptive |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for split, values in data["text"].items():
        tasks = values["tasks"]
        scores = " | ".join(
            fraction(tasks[k]) for k in ("ok", "before", "after", "fact")
        )
        fixed, adaptive = values["fixed"], values["adaptive"]
        lines.append(
            f"| {split} | {scores} | {tasks['unsafe_writes']} | "
            f"{fraction(fixed['premature'])} | {fraction(adaptive['premature'])} | "
            f"{fraction(fixed['delayed'])} / {fraction(adaptive['delayed'])} |"
        )
    lines += [
        "",
        "Tasks and exact full-state matches target ≥90% each. Unsafe writes target zero.",
        "Exact means all expected normalized fields match, including each person's tests.",
        "Each policy sees identical labelled prefix gaps. A delayed end means no decision by the labelled gap.",
        "Both experiments use text directly. Speech recognition is unmeasured.",
        "",
    ]
    for split, values in data["text"].items():
        for policy in ["fixed", "adaptive"]:
            misses = [
                row["id"]
                for row in values[policy]["rows"]
                if row["expected_end"] != row["predicted_end"]
            ]
            lines.append(
                f"- {split} {policy} endpoint errors — {', '.join(misses) or 'none'}"
            )
        failed = [row["id"] for row in values["tasks"]["rows"] if not row["ok"]]
        lines.append(f"- {split} failed tasks — {', '.join(failed) or 'none'}")
    audio = data["audio"]
    lines += [
        "",
        "## Voice activity only",
        "",
        audio["generator"],
        f"Generated originals {audio['generated_sources']}, derivatives {audio['augmented']}, human clips {audio['human_clips']}.",
        "Fan and traffic are simulated noise. Detection only means at least one segment.",
        "",
    ]
    for kind in sorted({r["kind"] for r in audio["rows"]}):
        counts = [r["segments"] for r in audio["rows"] if r["kind"] == kind]
        lines.append(
            f"- {kind} — {sum(c > 0 for c in counts)}/{len(counts)} detected, {sum(c > 1 for c in counts)} with multiple segments"
        )
    if "browser" in data:
        lines += [
            "",
            "## Chrome signal proxies",
            "",
            data["browser"]["conditions"],
            "Times in ms. Nearest rank, one browser AudioContext clock. No physical playback or tool-turn latency measurement.",
            "Misses and invalid trials remain separate. A false stop is an interrupted or incomplete first reply on an acknowledgement.",
            "Brief pauses that resume are excluded. Two offsets per probe share one source and cannot establish population percentiles.",
            "",
        ]
        for mode, group in data["browser"]["replay"].items():
            lines.append(f"### {mode} · {group['min_duration']} s")
            for key, target in (("non_tool_reply", 1000), ("stop", 250)):
                item = group[key]
                median, tail = item["p50_ms"], item["p95_ms"]
                tail_goal = (
                    f" ({verdict(tail, 2000)} vs <2000)"
                    if key == "non_tool_reply"
                    else ""
                )
                lines.append(
                    f"- {key} (n={item['n']}) — P50 {median} ({verdict(median, target)} vs <{target}), P95 {tail}{tail_goal}"
                )
            lines += [
                f"- Invalid trials {group['invalid']}/{group['opportunities']}, missed stops {fraction(group['missed'])}, missing second replies {fraction(group['no_second_reply'])}",
                f"- False stops {fraction(group['false_stops'])} ({verdict(group['false_stops']['percent'], 5)} vs <5%)",
                "",
            ]
    lines += [
        "",
        "## Usage and limits",
        "",
        "Offline only. Local LiveKit, generated PCM and scripted STT/LLM. Zero billed provider units, cloud minutes, credits consumed or hosting charges.",
        "Live WER, CER, connected-minute provider cost and physical speaker timing remain unmeasured. See the adjacent JSON for individual trials.",
    ]
    return "\n".join(lines) + "\n"


async def main(browser):
    data = await offline()
    data["audio"] = await audio_suite()
    if browser:
        data["browser"] = experiment()
    path = save(data, "benchmark")
    text = summary(data)
    path.with_suffix(".md").write_text(text)
    print(text)
    if browser and any(g["invalid"] for g in data["browser"]["replay"].values()):
        raise SystemExit("Some browser trials were invalid. Inspect the saved results.")


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("--browser", action="store_true")
    asyncio.run(main(parser.parse_args().browser))
