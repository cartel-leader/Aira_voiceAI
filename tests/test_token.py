import jwt
import pytest
from fastapi.testclient import TestClient
from livekit import api

from aira.api import app
from scripts.run import config


@pytest.fixture
def local(monkeypatch):
    settings = config(False)
    for name, value in settings.items():
        monkeypatch.setenv(name, value)
    return TestClient(app, base_url="http://127.0.0.1"), settings


def test_room_and_permissions(local):
    client, settings = local
    issued = []
    for _ in range(2):
        response = client.post(
            "/api/token",
            headers={"X-Aira-Call": "start"},
            json={"room": "arbitrary", "roomAdmin": True},
        )
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        body = response.json()
        assert set(body) == {"url", "token"}
        assert body["url"] == "ws://127.0.0.1:7880"
        assert settings["LIVEKIT_API_SECRET"] not in response.text
        claims = api.TokenVerifier().verify(body["token"])
        signed = jwt.decode(
            body["token"], settings["LIVEKIT_API_SECRET"], algorithms=["HS256"]
        )
        assert signed["exp"] - signed["nbf"] == 120
        grants = claims.video
        assert grants.room_join and grants.can_publish and grants.can_subscribe
        assert grants.room.startswith("aira-")
        assert grants.can_publish_sources == ["microphone"]
        assert not any(
            (
                grants.room_admin,
                grants.room_create,
                grants.room_list,
                grants.room_record,
                grants.can_publish_data,
                grants.agent,
            )
        )
        assert [a.agent_name for a in claims.room_config.agents] == ["aira-check"]
        issued.append((grants.room, claims.identity))
    assert issued[0][0] != issued[1][0]
    assert issued[0][1] != issued[1][1]


def test_foreign_origin_and_host(local):
    client, _ = local
    assert client.post("/api/token").status_code == 403
    assert (
        client.post(
            "/api/token", headers={"Host": "untrusted.example", "X-Aira-Call": "start"}
        ).status_code
        == 400
    )
    preflight = client.options(
        "/api/token",
        headers={
            "Origin": "https://untrusted.example",
            "Access-Control-Request-Headers": "X-Aira-Call",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert "access-control-allow-origin" not in preflight.headers


def test_local_ignores_cloud(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LIVEKIT_URL", "wss://cloud.example")
    (tmp_path / ".env").write_text("LIVEKIT_URL=wss://cloud.example")
    first = config(False)
    assert first["LIVEKIT_URL"] == "ws://127.0.0.1:7880"
    assert first["LIVEKIT_API_SECRET"] != config(False)["LIVEKIT_API_SECRET"]
    with pytest.raises(SystemExit):
        config(True)


def test_diagnostics_do_not_forward_identifiers(capsys):
    from scripts.run import safe_logs

    safe_logs("worker", ["warning: room=private", "error: token=private"])
    result = capsys.readouterr()
    assert "private" not in result.err
    assert "warning" in result.err and "error" in result.err
