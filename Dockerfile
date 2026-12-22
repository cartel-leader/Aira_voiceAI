FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim
ENV PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1
RUN useradd --create-home --uid 10001 aira && mkdir /app && chown aira:aira /app
WORKDIR /app
USER aira
COPY --chown=aira:aira pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY --chown=aira:aira aira/ ./aira/
RUN .venv/bin/python -m livekit.agents download-files
CMD ["/app/.venv/bin/python", "-m", "aira.cloud_worker", "start", "--log-level", "error"]
