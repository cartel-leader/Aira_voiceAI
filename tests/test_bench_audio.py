import asyncio
from array import array

from livekit.agents import stt

from scripts.bench_audio import errors, recognize, record, variants


def test_error_rates_and_unicode():
    result = errors("CBC ka price", "cbc kya price!")
    assert result["wer"]["count"] == result["cer"]["count"] == 1
    assert result["wer"]["n"] == 3 and result["cer"]["n"] == 10
    assert errors("पिन १२३", "पिन 123")["wer"]["percent"] == 0
    assert errors("one", "two three")["wer"]["percent"] == 200
    assert errors("one", "")["cer"]["percent"] == 100


def test_noise_is_reproducible_and_clipped():
    pcm = array("h", [-32768, 32767, -4, 4] * 100)
    outputs = dict(variants(pcm))
    assert outputs == dict(variants(pcm))
    assert len(outputs) == 4
    assert all(len(row) == len(pcm) for row in outputs.values())
    assert outputs["quiet"][1] == 4096


def test_declining_capture_never_opens_mic(monkeypatch, tmp_path):
    import sounddevice

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("builtins.input", lambda prompt: "")
    monkeypatch.setattr(sounddevice, "RawInputStream", None)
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
