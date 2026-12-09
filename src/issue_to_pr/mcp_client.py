"""MCP client side: connections, per-node tool sets, and the GitHub read/write wrappers.

Least privilege (spec 7.4) is structural here:

* Only **sandbox-mcp** tools can ever be bound to an LLM, and only the ones listed for that
  node in ``policy.yaml -> node_tools``. System tools are never bindable.
* GitHub tools are **never** converted to LangChain tools. The read-only GitHub MCP instance is
  used by plain code (``GitHubReader``); the write instance only by ``GitHubWriter``, which
  re-checks the repo allowlist, the ``agent/`` branch prefix and protected paths before
  **every** call.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import sys
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field
from typing import Any, Protocol

from langchain_core.tools import BaseTool, StructuredTool, ToolException
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.tools import load_mcp_tools
from mcp import ClientSession

from issue_to_pr.config import PROJECT_ROOT, Settings
from issue_to_pr.guardrails.paths import matches_any
from issue_to_pr.guardrails.policy_schema import Policy
from issue_to_pr.models import Issue

GITHUB_MCP_IMAGE = "ghcr.io/github/github-mcp-server:v2.3.0"
SANDBOX_SERVER = "sandbox"
GITHUB_READ_SERVER = "github_read"
GITHUB_WRITE_SERVER = "github_write"

_PASSTHROUGH_ENV = (
    "PATH",
    "SYSTEMROOT",
    "SYSTEMDRIVE",
    "WINDIR",
    "TEMP",
    "TMP",
    "DOCKER_HOST",
    "USERPROFILE",
    "HOMEDRIVE",
    "HOMEPATH",
    "APPDATA",
    "LOCALAPPDATA",
    "PROGRAMDATA",
    "PROGRAMFILES",
    "HOME",
)


class PolicyRefusal(Exception):
    """Raised by client-side checks before a call leaves the process."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"[{code}] {message}")
        self.code = code


# --------------------------------------------------------------------------- connections
def _base_env() -> dict[str, str]:
    """Minimal env for child MCP servers: never forwards LLM or Langfuse keys."""
    return {k: v for k, v in os.environ.items() if k.upper() in _PASSTHROUGH_ENV}


def remote_sandbox(settings: Settings) -> tuple[dict[str, Any], str] | None:
    """Streamable-HTTP connection to a shared sandbox-mcp (docker-compose), or None for stdio.

    Fails closed: a URL without both shared tokens is a configuration error, never an
    unauthenticated connection.
    """
    if not settings.sandbox_mcp_url:
        return None
    if settings.sandbox_mcp_token is None or settings.sandbox_mcp_system_token is None:
        raise PolicyRefusal(
            "sandbox_auth_missing",
            "SANDBOX_MCP_URL needs SANDBOX_MCP_TOKEN and SANDBOX_MCP_SYSTEM_TOKEN",
        )
    conn = {
        "transport": "streamable_http",
        "url": settings.sandbox_mcp_url,
        "headers": {"Authorization": f"Bearer {settings.sandbox_mcp_token.get_secret_value()}"},
    }
    return conn, settings.sandbox_mcp_system_token.get_secret_value()


def sandbox_connection(system_token: str) -> dict[str, Any]:
    env = _base_env()
    env["SANDBOX_MCP_SYSTEM_TOKEN"] = system_token
    return {
        "transport": "stdio",
        "command": sys.executable,
        "args": ["-m", "mcp_servers.sandbox_mcp", "--transport", "stdio"],
        "env": env,
        "cwd": str(PROJECT_ROOT),
    }


def github_connection(settings: Settings, policy: Policy, *, read_only: bool) -> dict[str, Any]:
    """Official GitHub MCP server via Docker (stdio). Token forwarded by name, not in argv."""
    if settings.github_personal_access_token is None:
        raise PolicyRefusal("github_token_missing", "GITHUB_PERSONAL_ACCESS_TOKEN is not set")
    env = _base_env()
    env["GITHUB_PERSONAL_ACCESS_TOKEN"] = settings.github_personal_access_token.get_secret_value()
    toolsets = ",".join(policy.github.read_toolsets)
    if settings.github_mcp_command:
        # Same server binary, copied into the API image (no Docker socket needed there).
        env["GITHUB_TOOLSETS"] = toolsets
        if read_only:
            env["GITHUB_READ_ONLY"] = "1"
        return {
            "transport": "stdio",
            "command": settings.github_mcp_command,
            "args": ["stdio"],
            "env": env,
        }
    args = ["run", "-i", "--rm", "-e", "GITHUB_PERSONAL_ACCESS_TOKEN"]
    args += ["-e", f"GITHUB_TOOLSETS={toolsets}"]
    if read_only:
        args += ["-e", "GITHUB_READ_ONLY=1"]
    args.append(GITHUB_MCP_IMAGE)
    return {"transport": "stdio", "command": "docker", "args": args, "env": env}


def is_github_write_tool(name: str, policy: Policy) -> bool:
    return any(name.startswith(m) for m in policy.github.write_tool_markers) or name in {
        "issue_write",
        "pull_request_review_write",
        "sub_issue_write",
    }


# --------------------------------------------------------------------------- tool gate
class ToolGate(Protocol):
    """Hook the run context provides: limits, loop breaker, logging, guard events."""

    def before_tool(self, node: str, name: str, args: dict[str, Any]) -> None: ...

    def after_tool(self, node: str, name: str, args: dict[str, Any], output: str) -> str: ...


class NullGate:
    def before_tool(self, node: str, name: str, args: dict[str, Any]) -> None:
        return None

    def after_tool(self, node: str, name: str, args: dict[str, Any], output: str) -> str:
        return output


def bindable_tools(policy: Policy) -> set[str]:
    """Every tool any node may hold: read/write/exec classes minus system tools."""
    tc = policy.tool_classes
    return (set(tc.read) | set(tc.write) | set(tc.exec)) - set(tc.system)


def validate_node_tool_policy(policy: Policy) -> None:
    """Fail closed if policy.yaml binds a system tool or unknown tool to any node."""
    allowed = bindable_tools(policy)
    for node, tools in policy.node_tools.items():
        bad = set(tools) - allowed
        if bad:
            raise PolicyRefusal("node_tools", f"node {node!r} lists non-bindable tools {bad}")
        if any(is_github_write_tool(t, policy) for t in tools):
            raise PolicyRefusal("node_tools", f"node {node!r} lists a GitHub write tool")


def _strip_ws(schema: dict[str, Any]) -> dict[str, Any]:
    schema = json.loads(json.dumps(schema))
    schema.get("properties", {}).pop("ws", None)
    if "required" in schema:
        schema["required"] = [r for r in schema["required"] if r != "ws"]
    return schema


@dataclass
class SandboxTools:
    """Sandbox MCP tools for one workspace, sliced per node."""

    policy: Policy
    mcp_tools: dict[str, BaseTool]
    workspace_id: str
    gate: ToolGate = field(default_factory=NullGate)
    # (tool name, output) -> output; the client-side input guard for repo content
    output_filter: Callable[[str, str], str] | None = None

    def for_node(self, node: str) -> list[BaseTool]:
        """Return the LangChain tools node ``node`` may hold (and nothing else)."""
        validate_node_tool_policy(self.policy)
        names = self.policy.node_tools.get(node)
        if names is None:
            raise PolicyRefusal("node_tools", f"no tool set configured for node {node!r}")
        out: list[BaseTool] = []
        for name in names:
            if name not in self.mcp_tools:
                raise PolicyRefusal("node_tools", f"sandbox-mcp does not expose {name!r}")
            out.append(self._wrap(node, self.mcp_tools[name]))
        return out

    def _wrap(self, node: str, tool: BaseTool) -> BaseTool:
        allowed = set(self.policy.node_tools[node])
        ws = self.workspace_id
        gate = self.gate
        name = tool.name
        out_filter = self.output_filter

        async def _call(**kwargs: Any) -> str:
            if name not in allowed:  # belt and braces: re-check at call time
                raise PolicyRefusal("tool_not_allowed", f"{name} not allowed in {node}")
            gate.before_tool(node, name, kwargs)
            try:
                result = await tool.ainvoke({**kwargs, "ws": ws})
                text = result if isinstance(result, str) else _content_text(result)
            except ToolException as exc:
                text = f"ERROR: {exc}"
            if out_filter is not None:
                text = out_filter(name, text)
            return gate.after_tool(node, name, kwargs, text)

        input_model: Any = tool.get_input_schema()
        raw_schema: dict[str, Any] = (
            tool.args_schema
            if isinstance(tool.args_schema, dict)
            else input_model.model_json_schema()
        )
        return StructuredTool(
            name=name,
            description=tool.description,
            args_schema=_strip_ws(raw_schema),
            coroutine=_call,
            metadata={"node": node, "mcp_server": SANDBOX_SERVER},
        )


def _content_text(result: Any) -> str:
    if isinstance(result, list):
        parts = []
        for item in result:
            if isinstance(item, dict):
                parts.append(str(item.get("text", item)))
            else:
                parts.append(str(getattr(item, "text", item)))
        return "\n".join(parts)
    return str(result)


# --------------------------------------------------------------------------- runtime
@dataclass
class McpRuntime:
    """Live MCP sessions for one run. Created with :func:`open_runtime`."""

    policy: Policy
    system_token: str
    sandbox_session: ClientSession
    sandbox_tools: dict[str, BaseTool]
    github_read: ClientSession | None = None

    async def call_system(self, name: str, **args: Any) -> Any:
        """Call a sandbox system tool from code (token attached here, never in prompts)."""
        if name not in self.policy.tool_classes.system:
            raise PolicyRefusal("not_system", f"{name} is not a system tool")
        result = await self.sandbox_session.call_tool(
            name, {**args, "system_token": self.system_token}
        )
        return _parse_call_result(result)

    async def call_sandbox(self, name: str, **args: Any) -> Any:
        """Call a non-system sandbox tool from code (e.g. ``verify``'s run_tests)."""
        result = await self.sandbox_session.call_tool(name, args)
        return _parse_call_result(result)

    def tools(
        self,
        workspace_id: str,
        gate: ToolGate | None = None,
        output_filter: Callable[[str, str], str] | None = None,
    ) -> SandboxTools:
        return SandboxTools(
            self.policy, self.sandbox_tools, workspace_id, gate or NullGate(), output_filter
        )


def _parse_call_result(result: Any) -> Any:
    text = "\n".join(getattr(c, "text", "") for c in getattr(result, "content", []))
    if getattr(result, "isError", False):
        raise PolicyRefusal("tool_error", text[:2000])
    structured = getattr(result, "structuredContent", None)
    if structured is not None:
        if set(structured) == {"result"}:
            return structured["result"]
        return structured
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


@asynccontextmanager
async def open_runtime(
    policy: Policy, settings: Settings, *, with_github: bool = False
) -> AsyncIterator[McpRuntime]:
    remote = remote_sandbox(settings)
    if remote is not None:
        sandbox_conn, token = remote
    else:
        token = secrets.token_urlsafe(32)
        sandbox_conn = sandbox_connection(token)
    connections: dict[str, Any] = {SANDBOX_SERVER: sandbox_conn}
    if with_github:
        connections[GITHUB_READ_SERVER] = github_connection(settings, policy, read_only=True)
    client = MultiServerMCPClient(connections)
    async with AsyncExitStack() as stack:
        session = await stack.enter_async_context(client.session(SANDBOX_SERVER))
        loaded = await load_mcp_tools(session, handle_tool_errors=False)
        tools = {t.name: t for t in loaded}
        gh = None
        if with_github:
            gh = await stack.enter_async_context(client.session(GITHUB_READ_SERVER))
            await assert_read_only(gh, policy)
        yield McpRuntime(policy, token, session, tools, gh)


async def assert_read_only(session: ClientSession, policy: Policy) -> None:
    """Fail closed unless the 'read-only' GitHub instance really exposes only read tools."""
    listed = (await session.list_tools()).tools
    bad = [
        t.name
        for t in listed
        if is_github_write_tool(t.name, policy)
        or not (t.annotations is not None and t.annotations.readOnlyHint)
    ]
    if bad:
        raise PolicyRefusal("github_not_read_only", f"read-only instance exposes {bad}")


# --------------------------------------------------------------------------- GitHub read
_REF = re.compile(r"^(?P<owner>[\w.-]+)/(?P<repo>[\w.-]+)#(?P<num>\d+)$")


def parse_issue_ref(ref: str) -> tuple[str, str, int]:
    m = _REF.match(ref.strip())
    if not m:
        raise ValueError("expected owner/repo#number")
    return m.group("owner"), m.group("repo"), int(m.group("num"))


CallTool = Callable[[str, dict[str, Any]], Awaitable[Any]]


class GitHubReader:
    """Read-only GitHub access through the read-only MCP instance. Pure code, no LLM."""

    def __init__(self, call: CallTool) -> None:
        self._call = call

    @classmethod
    def from_session(cls, session: ClientSession) -> GitHubReader:
        async def call(name: str, args: dict[str, Any]) -> Any:
            return _parse_call_result(await session.call_tool(name, args))

        return cls(call)

    async def fetch_issue(self, owner: str, repo: str, number: int) -> Issue:
        base = {"owner": owner, "repo": repo, "issue_number": number}
        data = await self._call("issue_read", {"method": "get", **base})
        if isinstance(data, str):
            data = json.loads(data)
        comments_raw = await self._call("issue_read", {"method": "get_comments", **base})
        if isinstance(comments_raw, str):
            try:
                comments_raw = json.loads(comments_raw)
            except json.JSONDecodeError:
                comments_raw = []
        if isinstance(comments_raw, dict):
            comments_raw = comments_raw.get("comments", [])
        labels = [lb["name"] if isinstance(lb, dict) else str(lb) for lb in data.get("labels", [])]
        return Issue(
            repo=f"{owner}/{repo}",
            number=number,
            title=data.get("title", ""),
            body=data.get("body") or "",
            labels=labels,
            state=data.get("state", "open"),
            comments=[c.get("body", "") for c in comments_raw if isinstance(c, dict)][:20],
            url=data.get("html_url"),
        )

    async def branch_head(self, owner: str, repo: str, branch: str) -> str | None:
        """Current head SHA of ``branch`` (None if it can't be determined)."""
        data = await self._call("list_branches", {"owner": owner, "repo": repo, "perPage": 100})
        if isinstance(data, str):
            try:
                data = json.loads(data)
            except json.JSONDecodeError:
                return None
        items = data.get("branches", data.get("items", [])) if isinstance(data, dict) else data
        for b in items if isinstance(items, list) else []:
            if isinstance(b, dict) and b.get("name") == branch:
                commit = b.get("commit")
                sha = commit.get("sha") if isinstance(commit, dict) else b.get("sha")
                return str(sha) if sha else None
        return None


# --------------------------------------------------------------------------- GitHub write
class GitHubWriter:
    """The ONLY path to GitHub writes. Called by deterministic code after human approval.

    Every method re-checks, in code, right before the call: repo allowlist, ``agent/`` branch
    prefix, protected paths and the T3 policy. It is never exposed as an LLM tool.
    """

    def __init__(self, call: CallTool, policy: Policy, allowed_repos: list[str]) -> None:
        self._call = call
        self._policy = policy
        self._allowed = {r.lower() for r in allowed_repos}

    def check_repo(self, owner: str, repo: str) -> None:
        full = f"{owner}/{repo}".lower()
        if not self._allowed:
            raise PolicyRefusal("repo_not_allowed", "ALLOWED_PR_REPOS is empty")
        if full not in self._allowed:
            raise PolicyRefusal("repo_not_allowed", f"{full} is not in ALLOWED_PR_REPOS")

    def check_branch(self, branch: str) -> None:
        prefix = self._policy.github.branch_prefix
        if (
            not branch.startswith(prefix)
            or len(branch) <= len(prefix)
            or ".." in branch
            or branch.endswith("/")
            or not re.fullmatch(r"[A-Za-z0-9._/-]+", branch)
        ):
            raise PolicyRefusal("branch_not_allowed", f"branch must start with {prefix!r}")

    def check_paths(self, paths: list[str]) -> None:
        for p in paths:
            if p.startswith("/") or ".." in p.split("/"):
                raise PolicyRefusal("path_not_allowed", f"bad path {p!r}")
            if matches_any(self._policy.paths.protected, p):
                raise PolicyRefusal("protected_path", f"refusing to publish protected path {p}")

    async def create_branch(self, owner: str, repo: str, branch: str, from_branch: str) -> Any:
        self.check_repo(owner, repo)
        self.check_branch(branch)
        return await self._call(
            "create_branch",
            {"owner": owner, "repo": repo, "branch": branch, "from_branch": from_branch},
        )

    async def push_files(
        self, owner: str, repo: str, branch: str, files: list[dict[str, str]], message: str
    ) -> Any:
        self.check_repo(owner, repo)
        self.check_branch(branch)
        self.check_paths([f["path"] for f in files])
        return await self._call(
            "push_files",
            {"owner": owner, "repo": repo, "branch": branch, "files": files, "message": message},
        )

    async def create_pull_request(
        self, owner: str, repo: str, head: str, base: str, title: str, body: str
    ) -> Any:
        self.check_repo(owner, repo)
        self.check_branch(head)
        if base.startswith(self._policy.github.branch_prefix):
            raise PolicyRefusal("branch_not_allowed", "base must not be an agent branch")
        return await self._call(
            "create_pull_request",
            {
                "owner": owner,
                "repo": repo,
                "head": head,
                "base": base,
                "title": title,
                "body": body,
                "draft": False,
            },
        )

    async def add_issue_comment(self, owner: str, repo: str, number: int, body: str) -> Any:
        self.check_repo(owner, repo)
        return await self._call(
            "add_issue_comment",
            {"owner": owner, "repo": repo, "issue_number": number, "body": body},
        )


@asynccontextmanager
async def open_github_writer(policy: Policy, settings: Settings) -> AsyncIterator[GitHubWriter]:
    """Open the write instance. Only ``open_pr`` / approved comment posting use this."""
    conn = github_connection(settings, policy, read_only=False)
    client = MultiServerMCPClient({GITHUB_WRITE_SERVER: conn})  # type: ignore[dict-item]
    async with client.session(GITHUB_WRITE_SERVER) as session:

        async def call(name: str, args: dict[str, Any]) -> Any:
            return _parse_call_result(await session.call_tool(name, args))

        yield GitHubWriter(call, policy, settings.allowed_pr_repos)
