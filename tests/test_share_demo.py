from pathlib import Path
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
        share_demo.public_check(client, "invite.example.org")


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
        assert share_demo.public_check(client, host) == "code page HTTP 503"
        assert share_demo.public_check(client, host) is None
        with pytest.raises(SystemExit, match="Missing access protection"):
            share_demo.public_check(client, host)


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


@pytest.mark.parametrize(
    "connected,reason,phone,expected",
    [
        (True, "DNS or connection error", False, None),
        (True, "DNS or connection error", True, False),
        (True, "network error (ConnectTimeout)", True, False),
        (True, "code page HTTP 502", True, None),
        (False, "DNS or connection error", True, None),
        (False, None, False, True),
    ],
)
def test_registered_tunnel_alone_does_not_verify_public_access(
    monkeypatch, connected, reason, phone, expected
):
    from threading import Event
    from types import SimpleNamespace

    registered = Event()
    if connected:
        registered.set()
    clock = iter([0, 1, 2, 30])
    monkeypatch.setattr(
        share_demo,
        "time",
        SimpleNamespace(monotonic=lambda: next(clock), sleep=lambda _: None),
    )
    monkeypatch.setattr(share_demo, "check_entry", lambda *a, **kw: None)
    monkeypatch.setattr(share_demo, "public_check", lambda *a: reason)
    args = (None, [], "http://localhost", "invite.example.org", registered, phone)
    if expected is None:
        with pytest.raises(share_demo.StartupFailure):
            share_demo.verify_startup(*args)
    else:
        assert share_demo.verify_startup(*args) is expected


def test_retries_are_bounded_before_display(monkeypatch):
    attempts = []

    def launch(settings, phone_fallback):
        attempts.append(settings.copy())
        settings["used"] = True
        raise share_demo.StartupFailure("offline")

    monkeypatch.setattr(share_demo, "config", lambda _: {})
    monkeypatch.setattr(share_demo, "TUNNEL", Path(__file__))
    monkeypatch.setattr(share_demo, "invite", lambda: None)
    monkeypatch.setattr(share_demo, "launch", launch)
    with pytest.raises(SystemExit, match="Demo closed"):
        share_demo.share()
    assert attempts == [{}, {}, {}]


def test_retry_stops_on_first_verified_link(monkeypatch):
    attempts = []

    def launch(settings, phone_fallback):
        attempts.append(phone_fallback)
        if len(attempts) == 1:
            raise share_demo.StartupFailure("DNS lookup pending")

    monkeypatch.setattr(share_demo, "config", lambda _: {})
    monkeypatch.setattr(share_demo, "TUNNEL", Path(__file__))
    monkeypatch.setattr(share_demo, "invite", lambda: None)
    monkeypatch.setattr(share_demo, "launch", launch)
    share_demo.share()
    assert attempts == [False, True]


def test_certificate_error_closes_invitation():
    import ssl

    def rejected(request):
        raise httpx.ConnectError("TLS") from ssl.SSLCertVerificationError()

    with (
        httpx.Client(transport=httpx.MockTransport(rejected)) as client,
        pytest.raises(SystemExit, match="certificate"),
    ):
        share_demo.public_check(client, "invite.example.org")


def test_phone_check_reports_reachability_without_authorizing(capsys):
    from aira.invite import PHONE_READY, InviteGate

    gate = InviteGate(api.app, "localhost", "0012345678", phone_check="sample")
    client = TestClient(gate, base_url="https://localhost")
    for path in ("/", "/?check=wrong"):
        assert client.get(path).status_code == 200
    assert not capsys.readouterr().out
    for _ in range(2):
        response = client.get("/?check=sample")
        assert "0012345678" not in response.text and not response.cookies
    assert capsys.readouterr().out.splitlines() == [PHONE_READY]
    assert client.post("/api/token").status_code == 401


def test_disconnected_phone_never_displays_code(capsys):
    from threading import Event

    with pytest.raises(SystemExit, match="expired"):
        share_demo.show_invitation(
            "invite.example.org", "0012345678", False, "sample", Event(), [], 0
        )
    assert "0012345678" not in capsys.readouterr().out
