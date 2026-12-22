"""One invitation, one hosted call. Never start from CI or on import."""

import os
import re
import signal
import socket
import subprocess
import sys
import time
from collections import deque
from pathlib import Path
from threading import Thread
from urllib.request import Request, urlopen

from scripts.run import config, safe_logs, stop_services

TUNNEL = Path(".local/cli/cloudflared")
HOST = re.compile(r"https://([a-z0-9-]+\.trycloudflare\.com)(?=\s|$)")
EMAIL = re.compile(r"[A-Za-z0-9_.+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")


def invite():
    if not sys.stdin.isatty():
        raise SystemExit("Run from an interactive terminal.")
    email = input("Allow one email address for this demo: ").strip()
    if not EMAIL.fullmatch(email):
        raise SystemExit("One exact email address required.")
    print("Temporary HTTPS link for 10 minutes. Cloudflare handles email verification.")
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
                    "--allowed-mail",
                    email,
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
                        Request(url + "/api/status", headers={"Host": host}), timeout=1
                    ) as r:
                        return r.status == 200
                except OSError:
                    return False

            wait_for(children, ready, 25)
            print(
                f"Private invitation: https://{host}\nEnd the call first, then Ctrl+C to close the link.",
                flush=True,
            )
            deadline = time.monotonic() + 600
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
