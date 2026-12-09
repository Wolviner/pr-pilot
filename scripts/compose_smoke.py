"""Smoke-check a running ``docker compose`` stack (M10 acceptance, minus the GitHub webhook).

    docker compose up -d
    uv run python scripts/compose_smoke.py            # add --sandbox to also clone a repo

Reads tokens from ``.env`` and never prints them. Checks: api health; every API route refuses
missing or wrong bearer tokens; the webhook refuses to run without a secret; the UI login rejects
a wrong password and accepts the right one; sandbox-mcp is not published on the host and holds
no secret besides its two tokens. ``--sandbox`` also has the api container create, list and
destroy a real sandbox workspace through sandbox-mcp. Exit code 1 if any check fails.
"""

from __future__ import annotations

import argparse
import json
import socket
import subprocess
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
API = "http://127.0.0.1:8000"
UI = "http://127.0.0.1:7860"
SECRET_HINTS = ("GEMINI", "GOOGLE", "GITHUB", "LANGFUSE", "API_TOKEN", "POSTGRES", "UI_")

# toolz base commit for the sandbox probe (a public git SHA, not a secret)
TOOLZ_COMMIT = "1fb2b9f1b69ab664a264944f4eafc290acce127d"  # pragma: allowlist secret
SANDBOX_PROBE = """
import asyncio, json
from langchain_mcp_adapters.client import MultiServerMCPClient
from issue_to_pr.config import get_settings
from issue_to_pr.mcp_client import remote_sandbox
conn, tok = remote_sandbox(get_settings())
async def main():
    async with MultiServerMCPClient({"sandbox": conn}).session("sandbox") as s:
        r = await s.call_tool("create_workspace", {"repo_url": "https://github.com/pytoolz/toolz",
            "commit": "@COMMIT@", "setup_cmds": [],
            "system_token": tok})
        assert not r.isError, r.content
        ws = json.loads(r.content[0].text)["workspace_id"]
        listing = await s.call_tool("list_dir", {"ws": ws, "path": "."})
        assert "toolz" in str(listing.content)
        gone = await s.call_tool("destroy_workspace", {"ws": ws, "system_token": tok})
        assert '"destroyed": true' in str(gone.content)
        print("ok")
asyncio.run(main())
"""


def read_env(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--sandbox", action="store_true", help="also create a real workspace")
    args = ap.parse_args(argv)
    env = read_env(ROOT / ".env")
    auth = {"Authorization": "Bearer " + env["API_TOKEN"]}
    results: list[tuple[str, bool]] = []

    def check(name: str, ok: bool) -> None:
        results.append((name, ok))
        print(("PASS " if ok else "FAIL ") + name)

    check("api /healthz", httpx.get(API + "/healthz").status_code == 200)
    check("GET /runs without token -> 401", httpx.get(API + "/runs").status_code == 401)
    wrong = {"Authorization": "Bearer wrong"}
    check(
        "GET /runs wrong token -> 401", httpx.get(API + "/runs", headers=wrong).status_code == 401
    )
    check("GET /runs with token -> 200", httpx.get(API + "/runs", headers=auth).status_code == 200)
    check(
        "POST /runs without token -> 401",
        httpx.post(API + "/runs", json={"issue": "o/r#1"}).status_code == 401,
    )
    if not env.get("GITHUB_WEBHOOK_SECRET"):
        hook = httpx.post(API + "/webhook/github", content=b"{}", headers={"X-GitHub-Event": "x"})
        check("webhook without a secret configured -> 503", hook.status_code == 503)
    check("ui serves the login page", httpx.get(UI + "/", follow_redirects=True).is_success)
    bad = httpx.post(UI + "/login", data={"username": env["UI_USERNAME"], "password": "x" * 16})
    check("ui rejects a wrong password", bad.status_code in (400, 401))
    good = httpx.post(
        UI + "/login", data={"username": env["UI_USERNAME"], "password": env["UI_PASSWORD"]}
    )
    check("ui accepts the right password", good.status_code in (200, 303))
    with socket.socket() as s:
        s.settimeout(2)
        check("sandbox-mcp is not published on the host", s.connect_ex(("127.0.0.1", 8765)) != 0)
    inspect = subprocess.run(
        ["docker", "compose", "ps", "-q", "sandbox-mcp"], capture_output=True, text=True, cwd=ROOT
    )
    cid = inspect.stdout.strip()
    raw = subprocess.run(
        ["docker", "inspect", cid, "--format", "{{json .Config.Env}}"],
        capture_output=True,
        text=True,
    ).stdout
    keys = [e.split("=", 1)[0] for e in json.loads(raw or "[]")]
    leaked = [k for k in keys if any(h in k for h in SECRET_HINTS)]
    check("sandbox-mcp has only its two tokens", bool(keys) and not leaked)
    if args.sandbox:
        probe = subprocess.run(
            ["docker", "compose", "exec", "-T", "api", "python", "-"],
            input=SANDBOX_PROBE.replace("@COMMIT@", TOOLZ_COMMIT),
            capture_output=True,
            text=True,
            cwd=ROOT,
            timeout=600,
        )
        check("api -> sandbox-mcp -> real workspace", probe.stdout.strip().endswith("ok"))
    failed = [n for n, ok in results if not ok]
    print(f"{len(results) - len(failed)}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
