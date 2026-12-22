from threading import Lock

import httpx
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


@pytest.mark.parametrize("answer", ["demo@example.org", "CODE", "", "no"])
def test_only_share_opens_an_invite(monkeypatch, answer):
    monkeypatch.setattr(share_demo.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _: answer)
    with pytest.raises(SystemExit, match="Cancelled"):
        share_demo.invite()


@pytest.mark.parametrize("status", [302, 403, 200])
def test_reject_cloudflare_login_or_unexpected_page(status):
    def login(request):
        assert request.url.path == "/"
        return httpx.Response(status, headers={"location": "/login"}, text="Forbidden")

    with (
        httpx.Client(transport=httpx.MockTransport(login)) as client,
        pytest.raises(SystemExit, match="Link closed"),
    ):
        share_demo.verified_entry(client, "invite.example.org")


def test_public_probe_requires_a_locked_api():
    from aira.invite import FORM

    replies = iter([503, 200, 200])
    statuses = iter([401, 200])

    def tunnel(request):
        assert request.method == "GET"
        if request.url.path == "/":
            return httpx.Response(next(replies), text=FORM)
        assert request.url.path == "/api/status"
        return httpx.Response(next(statuses), text="Invitation required.")

    with httpx.Client(transport=httpx.MockTransport(tunnel)) as client:
        host = "invite.example.org"
        assert not share_demo.verified_entry(client, host)
        assert share_demo.verified_entry(client, host)
        with pytest.raises(SystemExit, match="Missing access protection"):
            share_demo.verified_entry(client, host)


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


def test_dns_retry_preserves_invitation_hostname():
    from aira.invite import FORM

    host = "invite.trycloudflare.com"

    def tunnel(request):
        if request.url.host == host:
            raise httpx.ConnectError("DNS unavailable")
        if request.url.host == "cloudflare-dns.com":
            assert request.url.params["name"] == host
            return httpx.Response(
                200,
                json={
                    "Answer": [
                        {"type": 1, "data": "127.0.0.1"},
                        {"type": 1, "data": "1.1.1.1"},
                    ]
                },
            )
        assert request.url.host == "1.1.1.1"
        assert request.headers["Host"] == request.extensions["sni_hostname"] == host
        if request.url.path == "/":
            return httpx.Response(200, text=FORM)
        return httpx.Response(401, text="Invitation required.")

    with httpx.Client(transport=httpx.MockTransport(tunnel)) as client:
        assert share_demo.verified_entry(client, host)
