"""Run one loopback stack, or explicitly opt into a Cloud room with local worker."""

import argparse
import os
import secrets
import signal
import subprocess
import sys
import time
from contextlib import suppress
from threading import Thread
from urllib.request import urlopen

from dotenv import dotenv_values


def config(cloud):
    if not cloud:
        return {
            "AIRA_MODE": "local",
            "LIVEKIT_URL": "ws://127.0.0.1:7880",
            "LIVEKIT_API_KEY": secrets.token_hex(10),
            "LIVEKIT_API_SECRET": secrets.token_hex(32),
        }
    credentials = dotenv_values(".env", interpolate=False)
    names = ("LIVEKIT_API_KEY", "LIVEKIT_API_SECRET", "LIVEKIT_URL")
    if not all(credentials.get(name) for name in names) or not credentials[
        "LIVEKIT_URL"
    ].startswith("wss://"):
        raise SystemExit(
            "Cloud requires a wss:// URL and both LiveKit credentials in .env"
        )
    return dict(AIRA_MODE="cloud", **{name: credentials[name] for name in names})


def safe_logs(service, stream):
    # SDK logs can include JWTs, room IDs or local paths. Only emit known categories.
    for line in stream:
        if "RESOURCE_EXHAUSTED" in line or "429 Too Many Requests" in line:
            category = "provider quota or rate limit reached"
        elif "UNAUTHENTICATED" in line or "401 Unauthorized" in line:
            category = "provider credentials rejected"
        elif "PERMISSION_DENIED" in line or "403 Forbidden" in line:
            category = "provider access denied"
        elif "INVALID_ARGUMENT" in line or "400 Bad Request" in line:
            category = "provider configuration rejected"
        elif "Attempted to drop unknown FFI handle" in line:
            category = "native SDK handle warning during cleanup"
        elif "address already in use" in line.lower():
            category = "port already in use"
        elif "error" in line.lower() or "exception" in line.lower():
            category = "service error, check configuration and connectivity"
        elif "warn" in line.lower():
            category = "service warning"
        else:
            continue
        print(f"{service}: {category}", file=sys.stderr)


def provider_keys(pipeline, llm="sarvam"):
    if pipeline != "live":
        return {}
    credentials = dotenv_values(".env", interpolate=False)
    keys = ("SARVAM_API_KEY",)
    if llm == "gemini":
        keys += ("GEMINI_API_KEY",)
    missing = [name for name in keys if not (credentials.get(name) or "").strip()]
    if missing:
        raise SystemExit("Missing in .env: " + ", ".join(missing))
    return {name: credentials[name].strip() for name in keys}


def stop_services(children):
    # Give each service a chance to drain before stopping its process group.
    for child in reversed(children):
        if child.poll() is not None:
            continue
        with suppress(ProcessLookupError):
            child.terminate()
        try:
            child.wait(timeout=8)
        except subprocess.TimeoutExpired:
            with suppress(ProcessLookupError):
                os.killpg(child.pid, signal.SIGKILL)
            child.wait()


def run(cloud, pipeline="check", llm="sarvam", lab=False, replay=None, *, on_ready=None):
    if replay and (pipeline != "rehearsal" or cloud):
        raise SystemExit("Replay requires the local rehearsal pipeline.")
    if lab and (cloud or pipeline != "live"):
        raise SystemExit("Lab calls require a local live worker.")
    worker_keys = provider_keys(pipeline, llm)
    settings = config(cloud) | {"AIRA_PIPELINE": pipeline, "AIRA_LLM": llm}
    if replay:
        settings["AIRA_REPLAY"] = replay
    if lab:
        settings["AIRA_LAB"] = "1"
        settings["AIRA_WORKER_TOKEN"] = secrets.token_urlsafe(32)
    children = []
    base = {
        k: v
        for k, v in os.environ.items()
        if k in {"PATH", "HOME", "LANG", "TMPDIR", "LC_ALL", "USER"}
    }

    def launch(args, env):
        child = subprocess.Popen(
            args,
            env=base | env,
            start_new_session=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
        )
        children.append(child)
        name = args[2] if args[0] == sys.executable else "livekit"
        Thread(target=safe_logs, args=(name, child.stdout), daemon=True).start()

    def check():
        if any(p.poll() is not None for p in children):
            raise SystemExit("A service stopped. Check the ports and configuration.")

    def ready(url):
        for _ in range(150):
            check()
            try:
                with urlopen(url, timeout=0.5) as response:
                    if response.status == 200:
                        return
            except OSError:
                pass
            time.sleep(0.1)
        raise SystemExit("Local service startup timed out.")

    try:
        if not cloud:
            launch(
                [
                    ".local/livekit/1.14.1/bin/livekit-server",
                    "--bind",
                    "127.0.0.1",
                    "--node-ip",
                    "127.0.0.1",
                    "--udp-port",
                    "7882",
                ],
                {
                    "LIVEKIT_KEYS": f"{settings['LIVEKIT_API_KEY']}: {settings['LIVEKIT_API_SECRET']}",
                    "LIVEKIT_CONFIG": """logging:
  level: error
rtc:
  use_external_ip: false
  enable_loopback_candidate: true
  tcp_port: 0
  interfaces:
    includes: [lo0]
""",
                },
            )
            ready("http://127.0.0.1:7880/")
        launch(
            [sys.executable, "-m", "aira.worker", "start", "--log-level", "error"],
            settings | worker_keys,
        )
        ready("http://127.0.0.1:8081/")
        launch(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "aira.api:app",
                "--host",
                "127.0.0.1",
                "--port",
                "8000",
                "--no-access-log",
                "--log-level",
                "warning",
            ],
            settings,
        )
        ready("http://127.0.0.1:8000/api/status")
        print(
            f"Aira ({settings['AIRA_MODE']}) ready at http://127.0.0.1:8000  •  Ctrl+C to stop",
            flush=True,
        )
        if on_ready:
            on_ready()
        while True:
            check()
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        stop_services(children)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--lab", action="store_true")
    parser.add_argument("--replay", choices=("default", "tuned"))
    parser.add_argument("--cloud", action="store_true")
    parser.add_argument(
        "--pipeline", choices=("check", "rehearsal", "live"), default="check"
    )
    parser.add_argument("--llm", choices=("sarvam", "gemini"), default="sarvam")
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    args = parser.parse_args()
    run(args.cloud, args.pipeline, args.llm, args.lab, args.replay)
