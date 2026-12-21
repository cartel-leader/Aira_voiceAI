"""Only the worker can call the loopback lab. Never replay a write on timeout."""

import os

import httpx

from aira.lab import Apply, Check, Lookup, Receipt, Request, Result


async def request(tool: Request, *, transport=None) -> Result:
    data = tool.model_dump(mode="json")
    # SecretStr masks codes in repr, JSON logs and stored receipts. Pass only on
    # the internal request that verifies an existing booking.
    if isinstance(tool, Lookup):
        data["code"] = tool.code.get_secret_value()
    elif isinstance(tool, (Apply, Check)) and tool.change.identity:
        data["change"]["identity"]["code"] = (
            tool.change.identity.code.get_secret_value()
        )
    async with httpx.AsyncClient(
        timeout=3, trust_env=False, transport=transport
    ) as client:
        response = await client.post(
            "http://127.0.0.1:8000/internal/lab",
            json=data,
            headers={"X-Aira-Worker": os.environ["AIRA_WORKER_TOKEN"]},
        )
        response.raise_for_status()
        return Result.model_validate_json(response.content)


async def execute(tool: Request, send=request) -> Result:
    try:
        return await send(tool)
    except (httpx.HTTPError, TimeoutError, ValueError):
        if not isinstance(tool, Apply):
            return Result(status="failed")
    # A failed connection can mean the commit succeeded but its reply was lost.
    try:
        saved = await send(Receipt(key=tool.key))
        if saved.status in {"booked", "cancelled", "rescheduled", "requested"}:
            return saved
    except (httpx.HTTPError, TimeoutError, ValueError):
        pass
    return Result(status="uncertain")
