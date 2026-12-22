"""One invitation, one hosted call. Never start from CI or on import."""

import os
import re
import secrets
import signal
import socket
import ssl
import subprocess
import sys
import time
from collections import deque
from pathlib import Path
from threading import Event, Thread

import httpx

from aira.invite import LIFETIME, PHONE_READY
from scripts.run import config, safe_logs, stop_services

TUNNEL = Path(".local/cli/cloudflared")
HOST = re.compile(r"https://([a-z0-9-]+\.trycloudflare\.com)(?=\s|$)")


def invite():
    if not sys.stdin.isatty():
        raise SystemExit("Run from an interactive terminal.")
    print(
        "10-minute link. Up to two automatic retries before sharing. Anyone with the link can see the code form."
    )
    print(
        "Give the 10-digit code separately. Only the first browser to enter it gets access."
    )
    print("One ticket. LiveKit Cloud and Sarvam receive audio. Credits may be used.")
    if input("Type SHARE to start: ").strip() != "SHARE":
        raise SystemExit("Cancelled.")


def check_entry(client, base, **options):
    # No redirects, code submissions or call tickets during startup.
    page = client.get(base + "/", follow_redirects=False, **options)
    if page.is_redirect or page.status_code == 403:
        raise SystemExit("Invitation blocked or redirected. Link closed.")
    if page.status_code != 200:
        return f"code page HTTP {page.status_code}"
    if 'action="/unlock"' not in page.text or "Private voice demo" not in page.text:
        raise SystemExit("Unexpected invitation page. Link closed.")
    status = client.get(base + "/api/status", follow_redirects=False, **options)
    if status.status_code == 401 and status.text == "Invitation required.":
        return None
    if status.status_code >= 500:
        return f"API check HTTP {status.status_code}"
    raise SystemExit("Missing access protection. Link closed.")


def reject_bad_certificate(exc):
    while exc:
        if isinstance(exc, ssl.SSLCertVerificationError):
            raise SystemExit("HTTPS certificate check failed. Link closed.") from None
        exc = exc.__cause__


def public_check(client, host):
    try:
        return check_entry(client, f"https://{host}")
    except httpx.TransportError as exc:
        reject_bad_certificate(exc)
        if isinstance(exc, httpx.ConnectError):
            return "DNS or connection error"
        return f"network error ({type(exc).__name__})"


class StartupFailure(Exception):
    """Retryable failure before the link has been shown."""


def wait_for(children, check, seconds, stage):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if any(child.poll() is not None for child in children):
            raise StartupFailure(f"Service stopped during {stage}.")
        if result := check():
            return result
        time.sleep(0.2)
    raise StartupFailure(f"Timed out during {stage}.")


def verify_startup(client, children, url, host, connected, phone_fallback=False):
    def local_ready():
        try:
            return check_entry(client, url, headers={"Host": host}, timeout=1) is None
        except httpx.TransportError:
            return False

    wait_for(children, local_ready, 20, "local Aira code lock check")
    print("Local code lock checked. Checking public access…", flush=True)
    # A first DNS lookup before registration can cache a negative result.
    time.sleep(7)
    deadline = time.monotonic() + 18
    network_failures = 0
    previous = None
    while True:
        if any(child.poll() is not None for child in children):
            raise StartupFailure("Service stopped during public verification.")
        reason = public_check(client, host)
        if reason is None:
            return True
        network_failures = 0 if "HTTP" in reason else network_failures + 1
        if time.monotonic() >= deadline or (
            connected.is_set() and network_failures >= 2
        ):
            if not connected.is_set():
                raise StartupFailure(f"Cloudflare connection unconfirmed ({reason}).")
            if phone_fallback and network_failures:
                return False
            raise StartupFailure(
                f"Tunnel connected but public check failed ({reason})."
            )
        if reason != previous:
            print(f"Public check: {reason}. Retrying…", flush=True)
            previous = reason
        time.sleep(2)


def share():
    settings = config(True)
    if not TUNNEL.is_file():
        raise SystemExit("Install cloudflared in .local/cli.")
    invite()
    for attempt in range(3):
        try:
            return launch(settings.copy(), phone_fallback=attempt > 0)
        except StartupFailure as exc:
            if attempt == 2:
                raise SystemExit(
                    f"{exc} Demo closed. Try a different network."
                ) from None
            print(f"{exc} Retrying with a fresh tunnel…", flush=True)


def forward_logs(lines, opened):
    for line in lines:
        if line.strip() == PHONE_READY:
            opened.set()
        else:
            yield line


def show_invitation(host, code, verified, check, opened, children, deadline):
    if verified:
        print(f"Verified link: https://{host}", flush=True)
    else:
        print(
            "Mac could not reach the link. Turn off phone Wi-Fi and open this on mobile data."
        )
        print(f"Phone check: https://{host}/?check={check}", flush=True)
        print("Waiting for the page request before showing the code…", flush=True)
        while not opened.wait(0.5):
            if time.monotonic() >= deadline or any(
                p.poll() is not None for p in children
            ):
                raise SystemExit("Phone check expired or disconnected. Link closed.")
        print("Aira received the page request.")
    print(f"One-time code (share separately): {code}", flush=True)
    print("Only enter the code on the Aira Private voice demo page. No email needed.")
    print("End the call first, then Ctrl+C to close the link.", flush=True)


def launch(settings, phone_fallback):
    code = f"{secrets.randbelow(10**10):010d}"
    settings["AIRA_SHARE_CODE"] = code
    check = secrets.token_urlsafe(12)
    settings["AIRA_PHONE_CHECK"] = check
    opened = Event()
    base = {
        k: os.environ[k] for k in ("PATH", "HOME", "LANG", "TMPDIR") if k in os.environ
    }
    children = []
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{listener.getsockname()[1]}"
        try:
            tunnel = subprocess.Popen(
                [
                    str(TUNNEL),
                    "tunnel",
                    "--no-autoupdate",
                    "--url",
                    url,
                ],
                env=base,
                start_new_session=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                errors="replace",
            )
            children.append(tunnel)
            hosts = deque(maxlen=1)
            connected = Event()

            def read_tunnel():
                for line in tunnel.stdout:
                    if "Registered tunnel connection" in line:
                        connected.set()
                    elif (
                        "Unregistered tunnel connection" in line
                        or "Connection terminated" in line
                    ):
                        connected.clear()
                    if match := HOST.search(line):
                        hosts.append(match[1])

            Thread(target=read_tunnel, daemon=True).start()
            host = wait_for(
                children, lambda: hosts and hosts[0], 45, "Cloudflare URL creation"
            )
            settings.update(
                AIRA_MODE="hosted",
                AIRA_SHARE_HOST=host,
                AIRA_PIPELINE="live",
                AIRA_LAB="1",
            )
            deadline = time.monotonic() + LIFETIME
            listener.listen()
            app = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "aira.api:app",
                    "--fd",
                    str(listener.fileno()),
                    "--no-access-log",
                    "--no-proxy-headers",
                    "--log-level",
                    "warning",
                ],
                pass_fds=(listener.fileno(),),
                env=base | settings,
                start_new_session=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                errors="replace",
            )
            children.append(app)
            Thread(
                target=safe_logs,
                args=("api", forward_logs(app.stdout, opened)),
                daemon=True,
            ).start()

            with httpx.Client(timeout=3, trust_env=False) as client:
                verified = verify_startup(
                    client, children, url, host, connected, phone_fallback
                )
            show_invitation(host, code, verified, check, opened, children, deadline)
            while time.monotonic() < deadline and all(
                p.poll() is None for p in children
            ):
                time.sleep(0.5)
        finally:
            stop_services(children)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        share()
    except KeyboardInterrupt:
        pass
