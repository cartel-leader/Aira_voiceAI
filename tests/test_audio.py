import struct
import wave
from pathlib import Path

import pytest

from aira.audio import FRAME_SAMPLES, RATE, frames


def fixture(path: Path, samples: int, rate: int = RATE):
    with wave.open(str(path), "wb") as audio:
        audio.setparams((1, 2, rate, 0, "NONE", ""))
        audio.writeframes(struct.pack("<h", 500) * samples)


def test_frame_boundary(tmp_path):
    path = tmp_path / "sample.wav"
    fixture(path, FRAME_SAMPLES * 2 + 1)
    result = list(frames(path))
    assert [f.samples_per_channel for f in result] == [480, 480, 1]
    assert result[0].duration == 0.02
    assert all(f.sample_rate == RATE and f.num_channels == 1 for f in result)


@pytest.mark.parametrize("samples,rate", [(0, RATE), (480, 16000)])
def test_invalid_input(tmp_path, samples, rate):
    path = tmp_path / "invalid.wav"
    fixture(path, samples, rate)
    with pytest.raises(ValueError):
        list(frames(path))
