"""Named, on-demand agent for a dedicated private LiveKit demo project."""

import asyncio
import os
import re
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory

from livekit import agents

from aira import HOSTED_AGENT_NAME
from aira.dialog import Desk
from aira.lab import Lab, Result
from aira.session import converse

server = agents.AgentServer(num_idle_processes=1)


async def admit(request):
    # The project's authenticated token service controls access. Reject unrelated rooms.
    if not re.fullmatch(r"aira-demo-[0-9a-f]{32}", request.room.name):
        await request.reject()
        return
    if not os.environ.get("SARVAM_API_KEY", "").strip():
        await request.reject()
        return
    await request.accept()


@server.rtc_session(agent_name=HOSTED_AGENT_NAME, on_request=admit)
async def demo_call(ctx):
    try:
        async with asyncio.timeout(20):
            await ctx.connect(auto_subscribe=agents.AutoSubscribe.AUDIO_ONLY)
            await ctx.wait_for_participant()

        # Never route a cloud job to the Mac's loopback URL or share visits across calls.
        with TemporaryDirectory(prefix="aira-") as folder:
            lab = Lab(Path(folder) / "demo.sqlite")

            async def send(tool):
                try:
                    return await asyncio.to_thread(lab.run, tool)
                except (sqlite3.Error, OSError, ValueError):
                    return Result(status="failed")

            await converse(ctx, live=True, lab=True, desk=Desk(send))
    finally:
        try:
            await ctx.room.disconnect()
        finally:
            ctx.shutdown()


if __name__ == "__main__":
    agents.cli.run_app(server)
