"""One invitation, one hosted call. Never start from CI or on import."""

import os
import re
import secrets
import signal
import socket
import subprocess
import sys
import time
from collections import deque
from ipaddress import IPv4Address
from pathlib import Path
from threading import Thread

import httpx

from aira.invite import LIFETIME
from scripts.run import config, safe_logs, stop_services

TUNNEL = Path(".local/cli/cloudflared")
HOST = re.compile(r"https://([a-z0-9-]+\.trycloudflare\.com)(?=\s|$)")


def invite():
    if not sys.stdin.isatty():
        raise SystemExit("Run from an interactive terminal.")
    print("10-minute link. Anyone with the link can see the code form.")
    print(
        "Give the 10-digit code separately. Only the first browser to enter it gets access."
    )
    print("One ticket. LiveKit Cloud and Sarvam receive audio. Credits may be used.")
    if input("Type SHARE to start: ").strip() != "SHARE":
        raise SystemExit("Cancelled.")


def public_address(client, host):
    # A new tunnel can be missing from the Mac's DNS cache. Only resolve the
    # generated hostname. No invitation code or credentials go to the resolver.
    reply = client.get(
        "https://cloudflare-dns.com/dns-query",
        params={"name": host, "type": "A"},
        headers={"Accept": "application/dns-json"},
        follow_redirects=False,
    )
    if reply.status_code != 200:
        return None
    try:
        for record in reply.json().get("Answer", []):
            if record["type"] == 1:
                ip = IPv4Address(record["data"])
                if ip.is_global and not ip.is_multicast:
                    return str(ip)
    except (ValueError, AttributeError, KeyError, TypeError):
        pass
    return None


def verified_entry(client, host):
    # Check the same public URL as the guest, without submitting the code or
    # following a Cloudflare sign-in redirect. Never spend the one call ticket.
    try:
        base = f"https://{host}"
        options = {"follow_redirects": False}
        try:
            page = client.get(base + "/", **options)
        except httpx.ConnectError:
            address = public_address(client, host)
            if not address:
                return False
            # Keep TLS verification and HTTP routing bound to the original host.
            base = f"https://{address}"
            options.update(headers={"Host": host}, extensions={"sni_hostname": host})
            page = client.get(base + "/", **options)
        if page.is_redirect or page.status_code == 403:
            raise SystemExit(
                "Cloudflare blocked or redirected the invitation. Link closed."
            )
        if page.status_code != 200:
            return False
        if 'action="/unlock"' not in page.text or "Private voice demo" not in page.text:
            raise SystemExit("Unexpected invitation page. Link closed.")
        status = client.get(base + "/api/status", **options)
        if status.status_code == 200:
            raise SystemExit("Missing access protection. Link closed.")
        return status.status_code == 401 and status.text == "Invitation required."
    except httpx.TransportError:
        # DNS and the connector can take a few seconds to become available.
        return False


def wait_for(children, check, seconds, interval=0.2):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if any(child.poll() is not None for child in children):
            raise SystemExit("A demo service stopped.")
        if result := check():
            return result
        time.sleep(interval)
    raise SystemExit("Demo startup timed out.")


def share():
    settings = config(True)
    if not TUNNEL.is_file():
        raise SystemExit("Install cloudflared in .local/cli.")
    invite()
    code = f"{secrets.randbelow(10**10):010d}"
    settings["AIRA_SHARE_CODE"] = code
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

            def read_tunnel():
                for line in tunnel.stdout:
                    if match := HOST.search(line):
                        hosts.append(match[1])

            Thread(target=read_tunnel, daemon=True).start()
            host = wait_for(children, lambda: hosts and hosts[0], 45)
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
            Thread(target=safe_logs, args=("api", app.stdout), daemon=True).start()

            print("Checking the public Aira code page…", flush=True)
            # Allow time for the tunnel's DNS record before the first lookup.
            time.sleep(5)
            with httpx.Client(timeout=4, trust_env=False) as client:
                wait_for(children, lambda: verified_entry(client, host), 60, interval=1)
            print(f"Verified link: https://{host}", flush=True)
            print(f"One-time code (share separately): {code}", flush=True)
            print("Open this new link in your browser. No email needed.")
            print("End the call first, then Ctrl+C to close the link.", flush=True)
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
