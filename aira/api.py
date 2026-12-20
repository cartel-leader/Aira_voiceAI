"""Only the signaling credentials pass through this API. Media stays in LiveKit."""

import os
from datetime import timedelta
from threading import Lock
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException, Response
from fastapi.staticfiles import StaticFiles
from livekit import api
from starlette.middleware.trustedhost import TrustedHostMiddleware

from aira import AGENT_NAME

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])


# One ticket per live launcher process, even on simultaneous browser clicks.
live_ticket = Lock()


@app.get("/api/status")
def status():
    return {
        "mode": os.environ.get("AIRA_MODE", "local"),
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


if os.path.isdir("web/dist"):
    app.mount("/", StaticFiles(directory="web/dist", html=True))
