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
from pathlib import Path
from threading import Thread
from urllib.request import Request, urlopen

from aira.invite import LIFETIME
from scripts.run import config, safe_logs, stop_services

TUNNEL = Path(".local/cli/cloudflared")
HOST = re.compile(r"https://([a-z0-9-]+\.trycloudflare\.com)(?=\s|$)")
EMAIL = re.compile(r"[A-Za-z0-9_.+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")


def invite():
    if not sys.stdin.isatty():
        raise SystemExit("Run from an interactive terminal.")
    email = input("Type CODE for a host code or enter one invited email: ").strip()
    if email == "CODE":
        email = None
        print(
            "Anyone with the link can see the code form. Only the first browser with the code can enter."
        )
        print("Give the code separately to the intended guest. No email verification.")
    elif not EMAIL.fullmatch(email):
        raise SystemExit("One exact email address required.")
    else:
        print("Use this exact email in the same browser for Cloudflare verification.")
    print("Temporary HTTPS link for 10 minutes.")
    print("One ticket. LiveKit Cloud and Sarvam receive audio. Credits may be used.")
    if input("Type SHARE to start: ").strip() != "SHARE":
        raise SystemExit("Cancelled.")
    return email


def wait_for(children, check, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if any(child.poll() is not None for child in children):
            raise SystemExit("A demo service stopped.")
        if result := check():
            return result
        time.sleep(0.2)
    raise SystemExit("Demo startup timed out.")


def share():
    settings = config(True)
    if not TUNNEL.is_file():
        raise SystemExit("Install cloudflared with --allowed-mail in .local/cli.")
    email = invite()
    if email is None:
        code = f"{secrets.randbelow(10**10):010d}"
        settings.update(AIRA_SHARE_ACCESS="code", AIRA_SHARE_CODE=code)
        access_args = []
    else:
        settings["AIRA_SHARE_ACCESS"] = "email"
        access_args = ["--allowed-mail", email]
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
                    *access_args,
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

            def ready():
                try:
                    with urlopen(
                        Request(url + "/", headers={"Host": host}), timeout=1
                    ) as r:
                        if email is None:
                            return b'action="/unlock"' in r.read()
                        return r.status == 200
                except OSError:
                    return False

            wait_for(children, ready, 25)
            print(
                f"Private invitation: https://{host}\nEnd the call first, then Ctrl+C to close the link.",
                flush=True,
            )
            if email is None:
                print(f"One-time code (share separately): {code}", flush=True)
            else:
                print("Forbidden after email verification? Stop and restart with CODE.")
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
