"""Room credentials and private demo tools. Media stays in LiveKit."""

import os
import secrets
import sqlite3
from datetime import timedelta
from pathlib import Path
from threading import Lock
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException, Response
from fastapi.staticfiles import StaticFiles
from livekit import api
from starlette.middleware.trustedhost import TrustedHostMiddleware

from aira import AGENT_NAME
from aira.lab import Lab, Request, Result

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])


# One ticket per live launcher process, even on simultaneous browser clicks.
live_ticket = Lock()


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
def issue_token(response: Response, x_aira_call: str = Header(default="")):
    # This custom header forces a CORS preflight from other origins. No CORS enabled.
    if x_aira_call != "start":
        raise HTTPException(403, "Start a call from the Aira app.")
    if os.getenv("AIRA_PIPELINE") == "live" and not live_ticket.acquire(blocking=False):
        raise HTTPException(
            429, "Live call limit reached. Restart to explicitly allow another."
        )
    room = f"aira-{uuid4().hex}"
    grants = api.VideoGrants(
        room_join=True,
        room=room,
        can_subscribe=True,
        can_publish=True,
        can_publish_sources=["microphone"],
        can_publish_data=False,
        can_update_own_metadata=False,
    )
    dispatch = api.RoomConfiguration(
        agents=[api.RoomAgentDispatch(agent_name=AGENT_NAME)]
    )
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
    if not expected or not secrets.compare_digest(expected, x_aira_worker):
        raise HTTPException(403, "Worker access required")
    response.headers["Cache-Control"] = "no-store"
    try:
        return Lab(Path(".local/lab.sqlite")).run(tool)
    except (sqlite3.Error, OSError, ValueError):
        raise HTTPException(503, "Lab temporarily unavailable") from None


if os.path.isdir("web/dist"):
    app.mount("/", StaticFiles(directory="web/dist", html=True))
