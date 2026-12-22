import subprocess
from unittest.mock import Mock

import pytest

from scripts import demo


@pytest.fixture
def launcher(monkeypatch):
    calls = Mock()
    monkeypatch.setattr(demo, "preflight", calls.preflight)
    monkeypatch.setattr(demo, "prepare", calls.prepare)
    monkeypatch.setattr(demo, "run", calls.run)
    monkeypatch.setattr(subprocess, "run", calls.replay)
    return calls


def test_demo_stays_local_even_with_credentials(launcher, monkeypatch):
    monkeypatch.setenv("SARVAM_API_KEY", "fixture")
    demo.demo("rehearsal")
    launcher.replay.assert_called_once_with(
        [demo.sys.executable, "-m", "scripts.lab_demo"], check=True
    )
    launcher.run.assert_called_once_with(
        False, "rehearsal", lab=False, on_ready=demo.open_page
    )


def test_failed_replay_prevents_launch(launcher):
    launcher.replay.side_effect = subprocess.CalledProcessError(1, "replay")
    with pytest.raises(subprocess.CalledProcessError):
        demo.demo("rehearsal")
    launcher.run.assert_not_called()


@pytest.mark.parametrize("terminal,answer", [(False, "LIVE"), (True, "no"), (True, "")])
def test_lab_requires_interactive_confirmation(launcher, monkeypatch, terminal, answer):
    monkeypatch.setattr(demo.sys, "stdin", Mock(isatty=lambda: terminal))
    monkeypatch.setattr("builtins.input", lambda _: answer)
    with pytest.raises(SystemExit, match="Cancelled"):
        demo.demo("lab")
    launcher.prepare.assert_not_called()
    launcher.run.assert_not_called()


def test_lab_only_after_opt_in(launcher, monkeypatch):
    monkeypatch.setattr(demo.sys, "stdin", Mock(isatty=lambda: True))
    monkeypatch.setattr("builtins.input", lambda _: "LIVE")
    demo.demo("lab")
    launcher.replay.assert_not_called()
    launcher.run.assert_called_once_with(
        False, "live", lab=True, on_ready=demo.open_page
    )


def test_headless_launcher_prints_url(monkeypatch, capsys):
    monkeypatch.setenv("AIRA_NO_BROWSER", "1")
    opener = Mock()
    monkeypatch.setattr(demo.webbrowser, "open", opener)
    demo.open_page()
    opener.assert_not_called()
    assert "http://127.0.0.1:8000" in capsys.readouterr().out
