from threading import Lock

import pytest
from fastapi.testclient import TestClient
from livekit.api import TokenVerifier

from aira import api
from scripts import share_demo
from scripts.run import config


def test_shared_ticket(monkeypatch):
    for key, value in config(False).items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(api, "share_host", "invite.trycloudflare.com")
    monkeypatch.setattr(api, "live_ticket", Lock())
    client = TestClient(api.app, base_url="http://localhost")
    headers = {"X-Aira-Call": "start"}
    for origin in ("", "https://another.trycloudflare.com"):
        headers["Origin"] = origin
        assert client.post("/api/token", headers=headers).status_code == 403
    headers["Origin"] = "https://invite.trycloudflare.com"
    response = client.post("/api/token", headers=headers)
    assert response.status_code == 200
    claims = TokenVerifier().verify(response.json()["token"])
    assert claims.video.room.startswith("aira-demo-")
    assert claims.room_config.agents[0].agent_name == "aira-demo"
    assert client.post("/api/token", headers=headers).status_code == 429


@pytest.mark.parametrize("email", ["*@example.org", "a@example.org,b@example.org", ""])
def test_no_group_invite(monkeypatch, email):
    monkeypatch.setattr(share_demo.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _: email)
    with pytest.raises(SystemExit, match="exact email"):
        share_demo.invite()


def test_cancel_share(monkeypatch):
    monkeypatch.setattr(share_demo.sys.stdin, "isatty", lambda: True)
    answers = iter(["demo@example.org", "no"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    with pytest.raises(SystemExit, match="Cancelled"):
        share_demo.invite()
