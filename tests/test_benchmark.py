import asyncio
from dataclasses import replace

from aira.turns import NORMAL_DELAY, endpoint_delay
from scripts.bench_cases import CASES
from scripts.benchmark import endpoint, offline, percentile, rate, replay


def test_fixed_source_split_and_endpoints():
    assert len({c.name for c in CASES}) == 10
    assert {c.name for c in CASES if c.split == "holdout"} == {"move", "outside"}
    fixed = endpoint(CASES, lambda _: NORMAL_DELAY)
    tuned = endpoint(CASES, endpoint_delay)
    assert fixed["premature"] == rate(6, 6)
    assert tuned["premature"]["count"] < fixed["premature"]["count"]
    assert tuned["delayed"] == rate(0, 4)


def test_empty_metrics_are_not_perfect_scores():
    assert rate(0, 0)["percent"] is None
    assert percentile([], 0.95) is None
    assert percentile([9, 1, 7, 3], 0.5) == 3
    assert percentile([9, 1, 7, 3], 0.95) == 9


def test_score_database_against_independent_labels(tmp_path):
    wrong_hour = replace(CASES[0], edit="10 baje")
    row = asyncio.run(replay(wrong_hour, tmp_path / "wrong"))
    assert row["before"] and not row["after"]
    assert row["unsafe"] and not row["ok"]
    wrong_price = replace(CASES[3], fact="CBC: 100 rupees")
    assert not asyncio.run(replay(wrong_price, tmp_path / "quote"))["fact"]


def test_reference_replay_uses_isolated_labs():
    result = asyncio.run(offline())
    for split, n in (("dev", 8), ("holdout", 2)):
        tasks = result["text"][split]["tasks"]
        assert tasks["ok"] == rate(n, n)
        assert tasks["unsafe_cases"] == 0
        assert all(
            r["writes"] == 0 for r in tasks["rows"] if r["id"] in ("early", "ack")
        )


def test_report_separates_proxy_from_unmeasured_stt():
    from scripts.bench_report import summary, verdict

    data = asyncio.run(offline())
    data["audio"] = {
        "generator": "fixture",
        "generated_sources": 0,
        "augmented": 0,
        "human_clips": 0,
        "rows": [],
    }
    text = summary(data)
    assert "holdout | 2/2" in text
    assert "Speech recognition is unmeasured" in text
    assert verdict(250, 250) == "miss"
    assert verdict(None, 250) == "unmeasured"
