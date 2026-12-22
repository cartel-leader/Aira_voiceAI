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


def test_code_invite_requires_explicit_confirmation(monkeypatch):
    monkeypatch.setattr(share_demo.sys.stdin, "isatty", lambda: True)
    answers = iter(["CODE", "no", "CODE", "SHARE"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    with pytest.raises(SystemExit, match="Cancelled"):
        share_demo.invite()
    assert share_demo.invite() is None


@pytest.fixture
def gated(monkeypatch):
    from aira.invite import InviteGate

    for key, value in config(False).items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(api, "share_host", "localhost")
    monkeypatch.setattr(api, "live_ticket", Lock())
    gate = InviteGate(api.app, "localhost", "0012345678")
    return TestClient(gate, base_url="https://localhost")


def test_code_unlocks_one_browser_and_one_ticket(gated):
    headers = {"Origin": "https://localhost", "X-Aira-Call": "start"}
    form = {"code": "0012345678"}
    assert form["code"] not in gated.get("/").text
    assert gated.get("/api/status").status_code == 401
    assert gated.post("/api/token", headers=headers).status_code == 401
    assert gated.post("/unlock", data=form).status_code == 403
    assert (
        gated.post("/unlock", headers=headers, data={"code": "0000000000"}).status_code
        == 401
    )
    response = gated.post("/unlock", headers=headers, data=form, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/"
    assert "HttpOnly" in response.headers["set-cookie"]
    assert "Secure" in response.headers["set-cookie"]
    assert gated.get("/api/status").status_code == 200
    assert gated.post("/api/token", headers=headers).status_code == 200
    assert gated.post("/api/token", headers=headers).status_code == 429
    gated.cookies.clear()
    assert gated.post("/unlock", headers=headers, data=form).status_code == 410
    assert gated.get("/api/status").status_code == 401


def test_code_locks_after_five_misses(gated):
    headers = {"Origin": "https://localhost"}
    for expected in [401, 401, 401, 401, 429]:
        assert (
            gated.post(
                "/unlock", headers=headers, data={"code": "1111111111"}
            ).status_code
            == expected
        )
    assert (
        gated.post("/unlock", headers=headers, data={"code": "0012345678"}).status_code
        == 410
    )


def test_invitation_expires_even_after_unlock(gated, monkeypatch):
    from aira import invite

    gated.post(
        "/unlock", headers={"Origin": "https://localhost"}, data={"code": "0012345678"}
    )
    assert gated.get("/api/status").status_code == 200
    monkeypatch.setattr(invite, "monotonic", lambda: float("inf"))
    assert gated.get("/api/status").status_code == 410
