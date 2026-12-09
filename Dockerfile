# Service image for docker-compose: api, ui and sandbox-mcp all run from it (different commands).
# Secrets are NEVER baked in: they come from the environment at run time (see docker-compose.yml).

# The official GitHub MCP server binary, copied in so the api container needs no Docker socket.
FROM ghcr.io/github/github-mcp-server:v2.3.0 AS github-mcp

FROM ghcr.io/astral-sh/uv:0.11.19 AS uv

FROM python:3.12.13-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"

COPY --from=uv /uv /usr/local/bin/uv
COPY --from=github-mcp /server/github-mcp-server /usr/local/bin/github-mcp-server

WORKDIR /app
# Dependencies first (layer cache), exactly as locked.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project

COPY src ./src
COPY mcp_servers ./mcp_servers
COPY configs ./configs
RUN uv sync --frozen --no-dev

RUN useradd --create-home --uid 10001 app && mkdir -p /app/runs && chown app /app/runs
USER app

EXPOSE 8000 7860 8765
CMD ["uvicorn", "issue_to_pr.api:app", "--host", "0.0.0.0", "--port", "8000"]
