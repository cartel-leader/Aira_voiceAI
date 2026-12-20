import asyncio
from threading import Lock

import pytest
from fastapi.testclient import TestClient
from livekit import agents

from aira import api
from aira.providers import live_models, session_options
from scripts.run import config, provider_keys


def test_ordinary_runs_never_read_keys(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("SARVAM_API_KEY=example\nGEMINI_API_KEY=example")
    assert provider_keys("check") == provider_keys("rehearsal") == {}
    assert set(provider_keys("live")) == {"SARVAM_API_KEY"}
    assert set(provider_keys("live", "gemini")) == {"SARVAM_API_KEY", "GEMINI_API_KEY"}
    (tmp_path / ".env").write_text("SARVAM_API_KEY=example")
    with pytest.raises(SystemExit, match="GEMINI_API_KEY"):
        provider_keys("live", "gemini")


def test_single_live_ticket(monkeypatch):
    for name, value in config(False).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("AIRA_PIPELINE", "live")
    monkeypatch.setattr(api, "live_ticket", Lock())
    client = TestClient(api.app, base_url="http://localhost")
    assert client.get("/api/status").json() == {
        "mode": "local",
        "pipeline": "live",
        "llm": "sarvam",
    }
    assert client.post("/api/token").status_code == 403
    headers = {"X-Aira-Call": "start"}
    assert client.post("/api/token", headers=headers).status_code == 200
    assert client.post("/api/token", headers=headers).status_code == 429


def test_live_plugin_configuration_without_network(monkeypatch):
    for key in ("SARVAM_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.setenv(key, "offline-fixture")

    async def check():
        models = live_models()
        assert models["llm"].model == "sarvam-105b-conversations"
        monkeypatch.setattr(models["llm"], "prewarm", lambda **kwargs: None)
        try:
            assert models["stt"].capabilities.streaming
            assert models["tts"].capabilities.streaming
            session = agents.AgentSession(**models, **session_options())
            assert session.conn_options.llm_conn_options.max_retry == 0
        finally:
            for model in models.values():
                await model.aclose()

    asyncio.run(check())


def test_flash_uses_supported_thinking_level(monkeypatch):
    from livekit.plugins import google

    monkeypatch.setenv("AIRA_LLM", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "fixture")
    monkeypatch.setenv("SARVAM_API_KEY", "fixture")
    monkeypatch.setattr(google, "LLM", lambda **options: options)

    async def validate():
        models = live_models()
        assert models["llm"]["thinking_config"]["thinking_level"] == "LOW"
        await models["stt"].aclose()
        await models["tts"].aclose()

    asyncio.run(validate())
