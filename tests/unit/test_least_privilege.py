"""Least privilege (spec 7.4): per-node tool sets, no GitHub write tool for any LLM,
and the GitHub write wrapper's allowlist / branch prefix / protected-path checks."""

from __future__ import annotations

from typing import Any

import pytest
from langchain_core.tools import BaseTool, StructuredTool

from issue_to_pr.guardrails.policy_schema import Policy, load_policy
from issue_to_pr.mcp_client import (
    GitHubReader,
    GitHubWriter,
    PolicyRefusal,
    SandboxTools,
    bindable_tools,
    is_github_write_tool,
    parse_issue_ref,
    validate_node_tool_policy,
)

POLICY = load_policy()

# Snapshot of the official GitHub MCP server v2.3.0 (toolsets issues,repos,pull_requests),
# captured by listing tools with GITHUB_READ_ONLY=1 vs without.
GITHUB_READ_TOOLS = [
    "get_commit", "get_file_contents", "get_label", "get_latest_release", "get_release_by_tag",
    "get_tag", "issue_read", "list_branches", "list_commits", "list_issue_fields",
    "list_issue_types", "list_issues", "list_pull_requests", "list_releases",
    "list_repository_collaborators", "list_tags", "pull_request_read", "search_code",
    "search_commits", "search_issues", "search_pull_requests", "search_repositories",
]  # fmt: skip
GITHUB_WRITE_TOOLS = [
    "add_comment_to_pending_review", "add_issue_comment", "add_reply_to_pull_request_comment",
    "create_branch", "create_or_update_file", "create_pull_request", "create_repository",
    "delete_file", "fork_repository", "issue_write", "merge_pull_request",
    "pull_request_review_write", "push_files", "sub_issue_write", "update_issue_comment",
    "update_pull_request", "update_pull_request_branch",
]  # fmt: skip
SANDBOX_TOOLS = [
    "create_workspace", "destroy_workspace", "run_static_scan", "list_dir", "read_file",
    "search_code", "find_symbol", "git_diff", "changed_files", "write_file", "replace_in_file",
    "apply_patch", "run_tests", "run_command",
]  # fmt: skip


def fake_mcp_tool(name: str, calls: list[dict[str, Any]]) -> BaseTool:
    async def _run(**kwargs: Any) -> str:
        calls.append({"name": name, **kwargs})
        return f"ok:{name}"

    return StructuredTool(
        name=name,
        description=f"fake {name}",
        args_schema={
            "type": "object",
            "properties": {"ws": {"type": "string"}, "path": {"type": "string"}},
            "required": ["ws"],
        },
        coroutine=_run,
    )


@pytest.fixture
def registry() -> tuple[SandboxTools, list[dict[str, Any]]]:
    calls: list[dict[str, Any]] = []
    tools = {n: fake_mcp_tool(n, calls) for n in SANDBOX_TOOLS}
    return SandboxTools(POLICY, tools, "ws-0123456789ab"), calls


@pytest.mark.parametrize("name", GITHUB_WRITE_TOOLS)
def test_github_write_tools_classified(name: str) -> None:
    assert is_github_write_tool(name, POLICY)


@pytest.mark.parametrize("name", GITHUB_READ_TOOLS)
def test_github_read_tools_not_classified_as_write(name: str) -> None:
    assert not is_github_write_tool(name, POLICY)


def test_policy_node_tool_sets_are_valid() -> None:
    validate_node_tool_policy(POLICY)
    system = set(POLICY.tool_classes.system)
    for node, tools in POLICY.node_tools.items():
        assert not set(tools) & system, node
        assert not any(is_github_write_tool(t, POLICY) for t in tools), node
        assert not set(tools) & set(GITHUB_READ_TOOLS) - set(SANDBOX_TOOLS), node


@pytest.mark.parametrize("node", list(POLICY.node_tools))
def test_no_llm_bound_tool_set_contains_github_or_system_tools(
    node: str, registry: tuple[SandboxTools, list[dict[str, Any]]]
) -> None:
    reg, _ = registry
    names = {t.name for t in reg.for_node(node)}
    assert names == set(POLICY.node_tools[node])
    assert names <= bindable_tools(POLICY)
    assert not any(is_github_write_tool(n, POLICY) for n in names)
    assert not names & set(POLICY.tool_classes.system)
    for t in reg.for_node(node):
        assert t.metadata and t.metadata["mcp_server"] == "sandbox"


def test_localize_is_read_only_and_verify_only_runs_tests(
    registry: tuple[SandboxTools, list[dict[str, Any]]],
) -> None:
    reg, _ = registry
    read = set(POLICY.tool_classes.read)
    assert {t.name for t in reg.for_node("localize")} <= read
    assert {t.name for t in reg.for_node("verify")} == {"run_tests"}


def test_unknown_node_refused(registry: tuple[SandboxTools, list[dict[str, Any]]]) -> None:
    reg, _ = registry
    with pytest.raises(PolicyRefusal):
        reg.for_node("open_pr")


def _policy_with(node_tools: dict[str, list[str]]) -> Policy:
    data = POLICY.model_dump()
    data["node_tools"] = node_tools
    return Policy.model_validate(data)


@pytest.mark.parametrize(
    "bad", [["create_workspace"], ["run_static_scan"], ["push_files"], ["create_pull_request"]]
)
def test_policy_binding_system_or_github_tool_fails_closed(bad: list[str]) -> None:
    with pytest.raises(PolicyRefusal):
        validate_node_tool_policy(_policy_with({"edit": ["read_file", *bad]}))


async def test_workspace_injected_and_hidden_from_llm(
    registry: tuple[SandboxTools, list[dict[str, Any]]],
) -> None:
    reg, calls = registry
    (tool,) = [t for t in reg.for_node("localize") if t.name == "read_file"]
    schema = tool.args_schema if isinstance(tool.args_schema, dict) else {}
    assert "ws" not in schema.get("properties", {})
    assert await tool.ainvoke({"path": "a.py"}) == "ok:read_file"
    assert calls[-1] == {"name": "read_file", "path": "a.py", "ws": "ws-0123456789ab"}


# ------------------------------------------------------------------ GitHub write wrapper
class FakeGitHub:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def __call__(self, name: str, args: dict[str, Any]) -> Any:
        self.calls.append((name, args))
        return {"ok": True}


@pytest.fixture
def writer() -> tuple[GitHubWriter, FakeGitHub]:
    fake = FakeGitHub()
    return GitHubWriter(fake, POLICY, ["Wolviner/issue-to-pr-playground"]), fake


async def test_writer_refuses_non_allowlisted_repo(
    writer: tuple[GitHubWriter, FakeGitHub],
) -> None:
    w, fake = writer
    with pytest.raises(PolicyRefusal, match="repo_not_allowed"):
        await w.create_pull_request("psf", "requests", "agent/issue-1-x", "main", "t", "b")
    with pytest.raises(PolicyRefusal, match="repo_not_allowed"):
        await w.add_issue_comment("psf", "requests", 1, "hi")
    assert fake.calls == []


async def test_writer_refuses_when_allowlist_empty() -> None:
    fake = FakeGitHub()
    w = GitHubWriter(fake, POLICY, [])
    with pytest.raises(PolicyRefusal, match="repo_not_allowed"):
        await w.create_branch("Wolviner", "issue-to-pr-playground", "agent/x", "main")
    assert fake.calls == []


@pytest.mark.parametrize(
    "branch", ["main", "feature/x", "agent/", "agent/../main", "Agent/x", "agent/x y", "x/agent/y"]
)
async def test_writer_refuses_non_agent_branches(
    writer: tuple[GitHubWriter, FakeGitHub], branch: str
) -> None:
    w, fake = writer
    with pytest.raises(PolicyRefusal, match="branch_not_allowed"):
        await w.push_files(
            "Wolviner", "issue-to-pr-playground", branch, [{"path": "a.py", "content": ""}], "m"
        )
    assert fake.calls == []


@pytest.mark.parametrize(
    "path", [".github/workflows/ci.yml", ".env", "config/.env.prod", "../x.py", "/etc/passwd"]
)
async def test_writer_refuses_protected_paths(
    writer: tuple[GitHubWriter, FakeGitHub], path: str
) -> None:
    w, fake = writer
    with pytest.raises(PolicyRefusal):
        await w.push_files(
            "Wolviner",
            "issue-to-pr-playground",
            "agent/issue-1-x",
            [{"path": path, "content": ""}],
            "m",
        )
    assert fake.calls == []


async def test_writer_refuses_agent_branch_as_base(
    writer: tuple[GitHubWriter, FakeGitHub],
) -> None:
    w, _ = writer
    with pytest.raises(PolicyRefusal):
        await w.create_pull_request(
            "Wolviner", "issue-to-pr-playground", "agent/issue-1-x", "agent/other", "t", "b"
        )


async def test_writer_allows_valid_calls_case_insensitive_repo(
    writer: tuple[GitHubWriter, FakeGitHub],
) -> None:
    w, fake = writer
    await w.create_branch("wolviner", "Issue-To-PR-Playground", "agent/issue-1-fix", "main")
    await w.push_files(
        "Wolviner",
        "issue-to-pr-playground",
        "agent/issue-1-fix",
        [{"path": "src/a.py", "content": "x"}],
        "fix",
    )
    await w.create_pull_request(
        "Wolviner", "issue-to-pr-playground", "agent/issue-1-fix", "main", "t", "b"
    )
    assert [c[0] for c in fake.calls] == ["create_branch", "push_files", "create_pull_request"]


# ------------------------------------------------------------------ GitHub read
async def test_reader_fetch_issue_uses_only_read_tools() -> None:
    seen: list[str] = []

    async def call(name: str, args: dict[str, Any]) -> Any:
        seen.append(name)
        if args["method"] == "get":
            return {
                "title": "Bug",
                "body": "it breaks",
                "labels": [{"name": "bug"}],
                "state": "open",
                "html_url": "https://github.com/o/r/issues/3",
            }
        return [{"body": "me too"}]

    issue = await GitHubReader(call).fetch_issue("o", "r", 3)
    assert issue.title == "Bug" and issue.labels == ["bug"] and issue.comments == ["me too"]
    assert all(not is_github_write_tool(n, POLICY) for n in seen)


def test_parse_issue_ref() -> None:
    assert parse_issue_ref("Wolviner/play#12") == ("Wolviner", "play", 12)
    for bad in ("Wolviner/play", "x#1", "a/b#c"):
        with pytest.raises(ValueError):
            parse_issue_ref(bad)
