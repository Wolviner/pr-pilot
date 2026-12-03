# Hardened sandbox image for issue-to-pr. The container runs as a non-root user with a
# read-only root filesystem; /workspace and /tmp are size-limited tmpfs mounts set at run time.
FROM python:3.12-slim-bookworm

ARG DEBIAN_FRONTEND=noninteractive
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update \
 && apt-get install -y --no-install-recommends git ripgrep ca-certificates \
 && rm -rf /var/lib/apt/lists/*

# Test + scan tooling available to every workspace venv via --system-site-packages.
RUN pip install --no-cache-dir \
      "pytest==9.2.0" \
      "pytest-json-report==1.5.0" \
      "bandit==1.9.4"

RUN groupadd --gid 1000 agent \
 && useradd --uid 1000 --gid 1000 --home-dir /tmp --no-create-home --shell /usr/sbin/nologin agent \
 && mkdir -p /workspace \
 && chown agent:agent /workspace

# Minimal git identity so the snapshot commit works; no credentials are ever configured.
RUN git config --system user.name "issue-to-pr-sandbox" \
 && git config --system user.email "sandbox@invalid" \
 && git config --system init.defaultBranch base \
 && git config --system safe.directory /workspace \
 && git config --system core.autocrlf false

USER agent
WORKDIR /workspace
CMD ["sleep", "infinity"]
