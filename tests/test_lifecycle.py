import asyncio
import json
import signal
import subprocess
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from fastapi.testclient import TestClient

from aira import api, session
from scripts.run import config, stop_services


def test_concurrent_starts_and_rolling_expiry(monkeypatch):
    for name, value in config(False).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("AIRA_PIPELINE", "rehearsal")
    clock = Mock(return_value=10)
    window = api.StartWindow()
    monkeypatch.setattr(api, "monotonic", clock)
    monkeypatch.setattr(api, "starts", window)
    with ThreadPoolExecutor(max_workers=12) as pool:
        waits = list(pool.map(lambda _: window.reserve(), range(12)))
    assert waits.count(0) == 8 and waits.count(60) == 4
    client = TestClient(api.app, base_url="http://localhost")
    headers = {"X-Aira-Call": "start"}
    clock.return_value = 69.9
    denied = client.post("/api/token", headers=headers)
    assert denied.status_code == 429 and denied.headers["retry-after"] == "1"
    assert "token" not in denied.json()
    clock.return_value = 70
    assert client.post("/api/token", headers=headers).status_code == 200
    assert len(window.starts) == 1


def test_invalid_lab_payload_never_echoes_fields():
    client = TestClient(api.app, base_url="http://localhost")
    response = client.post("/internal/lab", json={"code": "private-value"})
    assert response.status_code == 422
    assert "private-value" not in response.text
    assert response.headers["cache-control"] == "no-store"


def test_stalled_session_expires_without_recording(monkeypatch):
    async def exercise():
        sent = []

        async def publish(data, **kwargs):
            sent.append(json.loads(data)["kind"])

        async def stalled(**kwargs):
            await asyncio.Event().wait()

        room = SimpleNamespace(local_participant=SimpleNamespace(publish_data=publish))
        sdk = Mock(start=AsyncMock(side_effect=stalled), aclose=AsyncMock())
        monkeypatch.setattr(session.agents, "AgentSession", lambda **kwargs: sdk)
        monkeypatch.setattr(session.silero.VAD, "load", lambda: None)
        monkeypatch.setattr(session, "REHEARSAL_SECONDS", 0.02)
        async with asyncio.timeout(2):
            await session.converse(SimpleNamespace(room=room), live=False)
        assert sent == ["limit"]
        assert sdk.start.call_args.kwargs["record"] == {
            "audio": False,
            "logs": False,
            "traces": False,
            "transcript": False,
            "redaction": True,
        }
        sdk.shutdown.assert_called_once_with(drain=False)
        sdk.aclose.assert_awaited_once()

    asyncio.run(exercise())


def test_shutdown_drains_then_reaps_only_stalled_group(monkeypatch):
    kill = Mock()
    monkeypatch.setattr("scripts.run.os.killpg", kill)
    stopped, slow, healthy = Mock(), Mock(pid=123), Mock()
    stopped.poll.return_value = 0
    healthy.poll.return_value = slow.poll.return_value = None
    slow.wait.side_effect = [subprocess.TimeoutExpired("worker", 8), 0]
    order = []
    healthy.terminate.side_effect = lambda: order.append("api")
    slow.terminate.side_effect = lambda: order.append("worker")
    stop_services([stopped, slow, healthy])
    assert order == ["api", "worker"]
    stopped.terminate.assert_not_called()
    healthy.wait.assert_called_once_with(timeout=8)
    kill.assert_called_once_with(123, signal.SIGKILL)
    assert slow.wait.call_count == 2
