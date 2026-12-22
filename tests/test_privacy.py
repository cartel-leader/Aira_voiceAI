"""Guard the publication boundary without printing file names or secret values."""

import subprocess
from pathlib import Path

from dotenv import dotenv_values


def test_private_artifacts_stay_ignored():
    samples = (
        ".env",
        ".env.local",
        "notes/lesson.pdf",
        "docs/example.md",
        "reports/run.json",
        "recordings/take.wav",
        ".local/lab.sqlite",
        "example.log",
        "private/key.pem",
        "audio.pcm",
    )
    ignored = subprocess.check_output(
        ["git", "check-ignore", "--no-index", "--", *samples]
    )
    assert len(ignored.splitlines()) == len(samples)
    # Catch files added by force, even if .gitignore still looks correct.
    tracked = subprocess.check_output(
        ["git", "ls-files", "--cached", "--ignored", "--exclude-from=.gitignore", "-z"]
    )
    assert len(tracked) == 0, "An ignored file is in the Git index"


def test_example_contains_only_placeholders():
    values = dotenv_values(Path(".env.example"), interpolate=False)
    expected = {
        "LIVEKIT_URL": "wss://your-project.livekit.cloud",
        "LIVEKIT_API_KEY": "",
        "LIVEKIT_API_SECRET": "",
        "SARVAM_API_KEY": "",
        "GEMINI_API_KEY": "",
    }
    if values != expected:
        raise AssertionError("Review the public environment template")
