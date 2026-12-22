"""Start a local demo from a clean checkout. Provider use requires explicit opt-in."""

import argparse
import os
import platform
import shutil
import signal
import socket
import subprocess
import sys
import webbrowser
from pathlib import Path

from scripts.run import run


def preflight():
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        raise SystemExit("The local LiveKit installer requires an Apple Silicon Mac.")
    if not all(shutil.which(tool) for tool in ("node", "npm", "say")):
        raise SystemExit("Install Node.js 22.12+, npm and the macOS Rishi voice.")
    for port in (8000, 8081, 7880, 7882):
        kind = socket.SOCK_DGRAM if port == 7882 else socket.SOCK_STREAM
        with socket.socket(type=kind) as probe:
            if kind == socket.SOCK_STREAM:
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind(("127.0.0.1", port))
            except OSError:
                raise SystemExit(
                    f"Port {port} unavailable. Stop any previous launcher first."
                ) from None


def prepare():
    lock = Path("web/node_modules/.package-lock.json")
    if (
        not lock.exists()
        or not Path("web/node_modules/.bin/vite").exists()
        or any(
            Path(f"web/{name}").stat().st_mtime > lock.stat().st_mtime
            for name in ("package.json", "package-lock.json")
        )
    ):
        subprocess.run(
            ["npm", "--prefix", "web", "ci", "--no-audit", "--no-fund"], check=True
        )
    if not Path(".local/livekit/1.14.1/bin/livekit-server").is_file():
        subprocess.run(["sh", "scripts/install-livekit.sh"], check=True)
    if any(
        not Path(f".local/{clip}.wav").is_file()
        for clip in ("greeting", "caller", "tests", "sample")
    ):
        subprocess.run([sys.executable, "-m", "aira.audio"], check=True)
    subprocess.run(["npm", "--prefix", "web", "run", "build"], check=True)


def open_page():
    print("Click Start call, allow the mic and wait for Listening.", flush=True)
    if os.getenv("AIRA_NO_BROWSER") != "1":
        try:
            if webbrowser.open("http://127.0.0.1:8000"):
                return
        except (OSError, webbrowser.Error):
            pass
    print("Open http://127.0.0.1:8000 in your browser.", flush=True)


def demo(mode):
    preflight()
    live = mode == "lab"
    if live:
        print("Metered Sarvam call. Audio leaves this Mac. Use fictional details only.")
        print("One ticket, up to 6 replies or 100 seconds. Bookings persist locally.")
        if not sys.stdin.isatty() or input("Type LIVE to continue: ").strip() != "LIVE":
            raise SystemExit("Cancelled before starting any services.")
    prepare()
    if not live:
        print(
            "\n1 / Booking replay · scripted Hinglish turns, temporary SQLite",
            flush=True,
        )
        subprocess.run([sys.executable, "-m", "scripts.lab_demo"], check=True)
        print(
            "\n2 / Voice rehearsal · real speech detection, sample replies", flush=True
        )
        print("Try saying 'CBC aur HbA1c ke baare mein bataiye.'", flush=True)
    run(False, "live" if live else "rehearsal", lab=live, on_ready=open_page)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("rehearsal", "lab"))
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        demo(parser.parse_args().mode)
    except KeyboardInterrupt:
        pass
