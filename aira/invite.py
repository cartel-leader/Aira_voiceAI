"""One browser per host-code invitation, scoped to one launcher process."""

import re
import secrets
from time import monotonic

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import HTMLResponse, RedirectResponse, Response

COOKIE = "__Host-aira"
LIFETIME = 600
PHONE_READY = "AIRA_INVITE_PAGE_REQUESTED"
FORM = """<!doctype html>
<html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Aira · Private demo</title>
<style>
body{margin:0;display:grid;place-items:center;min-height:100svh;color:#132f40;
background:linear-gradient(135deg,#dff9f7,#f9fbfc 55%,#e7ecff);font:1rem system-ui}
main{width:min(80vw,21rem);padding:2rem 0}strong{color:#007771;font-size:1.4rem}
h1{letter-spacing:-.04em}p{line-height:1.5}input,button{box-sizing:border-box;
width:100%;border-radius:1rem;padding:1rem;font:inherit;margin-top:.75rem}
input{border:1px solid #85b7be;letter-spacing:.15em;text-align:center;font-size:1.25rem}
button{background:#006e69;color:white;border:0;font-weight:600;cursor:pointer}
</style>
<main><strong>Aira</strong><h1>Private voice demo</h1>
<p role="status">MESSAGE</p>
<form method="post" action="/unlock">
<label for="code">10-digit invitation code</label>
<input id="code" name="code" required pattern="[0-9]{10}" maxlength="10"
 inputmode="numeric" autocomplete="one-time-code">
<button>Open demo</button></form></main></html>"""


def prompt(message, status=200):
    return HTMLResponse(
        FORM.replace("MESSAGE", message),
        status_code=status,
        headers={
            "Cache-Control": "private, no-store",
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; "
            "frame-ancestors 'none'; form-action 'self'; base-uri 'none'",
        },
    )


class InviteGate(BaseHTTPMiddleware):
    def __init__(self, app, host, code, phone_check=None):
        super().__init__(app)
        if not re.fullmatch(r"[0-9]{10}", code):
            raise ValueError("Missing or invalid host code")
        self.origin = f"https://{host}"
        self.code = code
        self.phone_check = phone_check
        self.attempts = 5
        self.session = None
        self.expires = monotonic() + LIFETIME

    async def dispatch(self, request, call_next):
        if monotonic() >= self.expires:
            return Response("Invitation expired.", 410)
        cookie = request.cookies.get(COOKIE, "")
        if (
            self.session
            and cookie.isascii()
            and secrets.compare_digest(cookie, self.session)
        ):
            response = await call_next(request)
            response.headers["Cache-Control"] = "private, no-store"
            return response
        if request.method == "GET" and request.url.path == "/":
            # Only signal that a separate browser reached the form. The invitation
            # code and the session cookie are still required exactly as before.
            if (
                self.phone_check
                and request.query_params.get("check") == self.phone_check
            ):
                self.phone_check = None
                print(PHONE_READY, flush=True)
            return prompt("Enter the one-time code from your host.")
        if request.method != "POST" or request.url.path != "/unlock":
            return Response("Invitation required.", 401)
        if request.headers.get("origin") != self.origin:
            return Response("Use the invitation page.", 403)
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > 32:
                return Response(status_code=413)
            body.extend(chunk)
        # No await between checking and consuming the code in this single worker.
        if self.session or not self.attempts or monotonic() >= self.expires:
            return prompt("Code unavailable. Ask for a new invitation.", 410)
        self.attempts -= 1
        if not secrets.compare_digest(body, f"code={self.code}".encode()):
            if not self.attempts:
                return prompt("Too many attempts. Ask for a new invitation.", 429)
            return prompt("Incorrect code. Check with your host and try again.", 401)
        self.session = secrets.token_urlsafe(32)
        self.code = None
        response = RedirectResponse("/", 303, headers={"Cache-Control": "no-store"})
        response.set_cookie(
            COOKIE,
            self.session,
            secure=True,
            httponly=True,
            samesite="lax",
            max_age=LIFETIME,
        )
        return response
