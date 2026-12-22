import asyncio
from array import array

from livekit.agents import stt

from scripts.bench_audio import (
    corpus,
    errors,
    prompts,
    recognize,
    record,
    speak_digits,
    variants,
)


def test_error_rates_and_unicode():
    result = errors("CBC ka price", "cbc kya price!")
    assert result["wer"]["count"] == result["cer"]["count"] == 1
    assert result["wer"]["n"] == 3 and result["cer"]["n"] == 10
    assert errors("पिन १२३", "पिन 123")["wer"]["percent"] == 0
    assert errors("one", "two three")["wer"]["percent"] == 200
    assert errors("one", "")["cer"]["percent"] == 100


def test_corpus_weights_words_and_preserves_source_split(tmp_path, monkeypatch):
    metrics = corpus([errors("CBC", ""), errors("one two three", "one two three")])
    assert metrics["wer"] == {"count": 1, "n": 4, "percent": 25.0}
    assert corpus([])["wer"]["percent"] is None
    monkeypatch.setattr("scripts.bench_audio.synthetic", lambda case, folder: [])
    batch = list(prompts(True, tmp_path))
    assert len(batch) == 13
    assert [c.name for c, turn, *_ in batch if turn == "edit"] == [
        "family",
        "date",
        "move",
    ]
    assert all(c.split == "holdout" for c, *_ in batch if c.name == "move")
    assert len(list(prompts(False, tmp_path))) == 1
    variant = list(prompts(True, tmp_path, digits=True))
    assert {c.name for c, *_ in variant} == {
        "family",
        "address",
        "date",
        "early",
        "pause",
    }
    assert all(c.split == "dev" for c, *_ in variant)
    assert speak_digits("at 9 HbA1c 001") == "at 9 HbA1c zero zero one"


def test_noise_is_reproducible_and_clipped():
    pcm = array("h", [-32768, 32767, -4, 4] * 100)
    outputs = dict(variants(pcm))
    assert outputs == dict(variants(pcm))
    assert len(outputs) == 4
    assert all(len(row) == len(pcm) for row in outputs.values())
    assert outputs["quiet"][1] == 4096


def test_declining_capture_never_opens_mic(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("builtins.input", lambda prompt: "")
    monkeypatch.setattr("scripts.bench_audio.capture_take", None)
    record("dev")
    assert not (tmp_path / "recordings").exists()


def test_stream_scores_final_segments_and_closes():
    class Fake:
        closed = False
        ended = False
        frames = 0

        def stream(self, conn_options):
            assert conn_options.max_retry == 0
            return self

        def push_frame(self, frame):
            self.frames += frame.samples_per_channel

        def end_input(self):
            self.ended = True

        async def __aiter__(self):
            assert self.ended
            for text in ("CBC", "ka price"):
                yield stt.SpeechEvent(
                    type=stt.SpeechEventType.FINAL_TRANSCRIPT,
                    alternatives=[stt.SpeechData(language="hi-IN", text=text)],
                )

        async def aclose(self):
            self.closed = True

    model = Fake()
    assert asyncio.run(recognize(model, array("h", [0] * 321))) == "CBC ka price"
    assert model.closed and model.frames == 321


def test_script_mapping_preserves_wrong_numbers():
    from scripts.bench_audio import aligned_errors

    assert aligned_errors("kal 8 baje CBC", "कल 8:00 बजे CBC")["count"] == 0
    assert aligned_errors("kal 8 baje CBC", "कल 9:00 बजे CBC")["count"] == 1
    assert aligned_errors("PIN 110001", "पिन 11001")["count"] == 1


def test_local_recording_round_trip(monkeypatch, tmp_path):
    from scripts.bench_audio import human_rows, pending_prompts, read

    (tmp_path / "sounddevice.py").write_text(
        "class RawInputStream:\n"
        "    def __init__(self, **kw): pass\n"
        "    def __enter__(self): return self\n"
        "    def __exit__(self, *args): pass\n"
        "    def read(self, n): return bytes([5, 0]) * n, False\n"
    )
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))

    async def detect(model, samples):
        assert len(samples) == 16 * 16000
        return 1

    monkeypatch.chdir(tmp_path)
    answers = iter(["I CONSENT", "", "KEEP", "q"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    monkeypatch.setattr("scripts.bench_audio.count_segments", detect)
    record("dev")
    assert len(read(next(tmp_path.glob("recordings/*/*.wav")))) == 256000
    assert asyncio.run(human_rows(None))[0]["source"] == "family"
    next(tmp_path.glob("recordings/*/*.wav")).write_bytes(b"truncated")
    assert pending_prompts("dev")[0][1].name == "family"
    assert asyncio.run(human_rows(None)) == []


def test_repair_requires_an_actual_prompt(tmp_path):
    from dataclasses import replace

    from scripts.bench_cases import CASES
    from scripts.benchmark import replay

    case = replace(CASES[0], suffix="01")
    replies = {"pin": "one one zero zero zero one", "time": "10 baje"}
    baseline = asyncio.run(replay(case, tmp_path / "first"))
    fixed = asyncio.run(replay(case, tmp_path / "second", replies))
    assert not baseline["ok"] and not baseline["writes"]
    assert fixed["ok"] and fixed["repair_turns"] == ["pin"]


def test_resume_across_sessions_and_retry(monkeypatch, tmp_path, capsys):
    from scripts.bench_audio import pending_prompts

    monkeypatch.chdir(tmp_path)
    pcm = bytes([1, 0]) * 256000
    takes = iter([pcm, pcm, pcm, None, pcm, pcm])
    monkeypatch.setattr("scripts.bench_audio.capture_take", lambda: next(takes))
    answers = iter(
        [
            "I CONSENT",
            "",
            "KEEP",
            "",
            "KEEP",
            "q",
            "I CONSENT",
            "",
            "KEEP",
            "q",
            "I CONSENT",
            "",
            "",
            "r",
            "",
            "KEEP",
            "q",
        ]
    )
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    record("dev")
    record("dev")
    assert pending_prompts("dev")[0][0] == 4
    assert pending_prompts("holdout")[0][0] == 1
    capsys.readouterr()
    record("dev")
    assert capsys.readouterr().out.count("[4/8] CBC ka price") == 3
    assert pending_prompts("dev")[0][0] == 5
    assert len(list(tmp_path.glob("recordings/*/*.wav"))) == 4


def test_stalled_microphone(monkeypatch, tmp_path, capsys):
    from scripts import bench_audio

    monkeypatch.setattr(bench_audio, "__file__", str(tmp_path / "bench_audio.py"))
    monkeypatch.setattr(bench_audio, "TAKE_TIMEOUT", 1)
    (tmp_path / "record_take.py").write_text(
        "import time\nprint('R', end='', flush=True)\ntime.sleep(10)"
    )
    assert bench_audio.capture_take() is None
    output = capsys.readouterr().out
    assert "16s left" in output and "Timed out" in output
