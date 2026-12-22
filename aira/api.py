"""Room credentials and private demo tools. Media stays in LiveKit."""

import os
import secrets
import sqlite3
from collections import deque
from datetime import timedelta
from math import ceil
from pathlib import Path
from threading import Lock
from time import monotonic
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from livekit import api
from starlette.middleware.trustedhost import TrustedHostMiddleware

from aira import AGENT_NAME, HOSTED_AGENT_NAME
from aira.invite import InviteGate
from aira.lab import Lab, Request, Result

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
share_host = os.getenv("AIRA_SHARE_HOST")
if share_host:
    access = os.getenv("AIRA_SHARE_ACCESS")
    if access == "code":
        app.add_middleware(
            InviteGate, host=share_host, code=os.environ.pop("AIRA_SHARE_CODE")
        )
    elif access != "email":
        raise RuntimeError("Choose an invitation method before starting the demo.")
app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=[share_host] if share_host else ["127.0.0.1", "localhost"],
)


# One ticket per live launcher process, even on simultaneous browser clicks.
live_ticket = Lock()


class StartWindow:
    """One bounded queue per local launcher. No caller identifiers."""

    def __init__(self):
        self.starts = deque()
        self.lock = Lock()

    def reserve(self):
        with self.lock:
            now = monotonic()
            while self.starts and self.starts[0] <= now - 60:
                self.starts.popleft()
            if len(self.starts) >= 8:
                return max(1, ceil(self.starts[0] + 60 - now))
            self.starts.append(now)
            return 0


starts = StartWindow()


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    # Pydantic errors can include a submitted PIN or verification code.
    return JSONResponse(
        {"detail": "Invalid request."},
        status_code=422,
        headers={"Cache-Control": "no-store"},
    )


@app.get("/api/status")
def status():
    return {
        "mode": os.environ.get("AIRA_MODE", "local"),
        **({"lab": True} if os.getenv("AIRA_LAB") == "1" else {}),
        **(
            {"replay": os.environ["AIRA_REPLAY"]} if "AIRA_REPLAY" in os.environ else {}
        ),
        "llm": os.environ.get("AIRA_LLM", "sarvam"),
        "pipeline": os.environ.get("AIRA_PIPELINE", "check"),
    }


@app.post("/api/token")
def issue_token(
    response: Response,
    x_aira_call: str = Header(default=""),
    origin: str = Header(default=""),
):
    # This custom header forces a CORS preflight from other origins. No CORS enabled.
    if x_aira_call != "start":
        raise HTTPException(403, "Start a call from the Aira app.")
    if share_host and origin != f"https://{share_host}":
        raise HTTPException(403, "Use the invitation page.")
    if share_host or os.getenv("AIRA_PIPELINE") == "live":
        if not live_ticket.acquire(blocking=False):
            raise HTTPException(
                429, "Live call limit reached. Restart to explicitly allow another."
            )
    elif wait := starts.reserve():
        raise HTTPException(429, "Too many starts.", headers={"Retry-After": str(wait)})
    agent = HOSTED_AGENT_NAME if share_host else AGENT_NAME
    room = f"aira-demo-{uuid4().hex}" if share_host else f"aira-{uuid4().hex}"
    grants = api.VideoGrants(
        room_join=True,
        room=room,
        can_subscribe=True,
        can_publish=True,
        can_publish_sources=["microphone"],
        can_publish_data=False,
        can_update_own_metadata=False,
    )
    dispatch = api.RoomConfiguration(agents=[api.RoomAgentDispatch(agent_name=agent)])
    token = (
        api.AccessToken(os.environ["LIVEKIT_API_KEY"], os.environ["LIVEKIT_API_SECRET"])
        .with_identity(f"caller-{uuid4().hex}")
        .with_ttl(timedelta(minutes=2))
        .with_grants(grants)
        .with_room_config(dispatch)
        .to_jwt()
    )
    response.headers["Cache-Control"] = "no-store"
    return {"url": os.environ["LIVEKIT_URL"], "token": token}


@app.post("/internal/lab")
def lab_action(
    tool: Request, response: Response, x_aira_worker: str = Header(default="")
) -> Result:
    expected = os.getenv("AIRA_WORKER_TOKEN")
    if (
        share_host
        or not expected
        or not secrets.compare_digest(expected, x_aira_worker)
    ):
        raise HTTPException(403, "Worker access required")
    response.headers["Cache-Control"] = "no-store"
    try:
        return Lab(Path(".local/lab.sqlite")).run(tool)
    except (sqlite3.Error, OSError, ValueError):
        raise HTTPException(503, "Lab temporarily unavailable") from None


if os.path.isdir("web/dist"):
    app.mount("/", StaticFiles(directory="web/dist", html=True))
