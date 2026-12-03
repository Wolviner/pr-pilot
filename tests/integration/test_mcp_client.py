"""langchain-mcp-adapters against the real sandbox-mcp and GitHub MCP servers."""

from __future__ import annotations

import os

import pytest
from langchain_mcp_adapters.client import MultiServerMCPClient
from pydantic import SecretStr

from issue_to_pr.config import Settings
from issue_to_pr.guardrails.policy_schema import load_policy
from issue_to_pr.mcp_client import (
    GitHubReader,
    PolicyRefusal,
    assert_read_only,
    github_connection,
    open_runtime,
    parse_issue_ref,
)
from tests.conftest import docker_available

POLICY = load_policy()
needs_docker = pytest.mark.skipif(not docker_available(), reason="Docker or image missing")


def _image_present(name: str) -> bool:
    try:
        import docker

        docker.from_env().images.get(name)
    except Exception:
        return False
    return True


@pytest.mark.docker
@needs_docker
async def test_runtime_per_node_tools_against_real_sandbox() -> None:
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    async with open_runtime(POLICY, settings) as rt:
        created = await rt.call_system(
            "create_workspace",
            repo_url="local:toy-calculator",
            commit="fixture",
            setup_cmds=["pip install -e ."],
        )
        ws = created["workspace_id"]
        try:
            tools = rt.tools(ws)
            localize = {t.name: t for t in tools.for_node("localize")}
            assert set(localize) == set(POLICY.node_tools["localize"])
            out = await localize["read_file"].ainvoke({"path": "toy_calculator/ops.py"})
            assert "def divide" in out and "<untrusted_tool_output" in out
            edit = {t.name: t for t in tools.for_node("edit")}
            refused = await edit["write_file"].ainvoke(
                {"path": ".github/workflows/x.yml", "content": "x"}
            )
            assert refused.startswith("ERROR") and "protected_path" in refused
            with pytest.raises(PolicyRefusal):
                await rt.call_system("run_tests", ws=ws)  # not a system tool
            report = await rt.call_sandbox("run_tests", ws=ws)
            assert report["passed"] == 10
        finally:
            await rt.call_system("destroy_workspace", ws=ws)


GH_IMAGE = "ghcr.io/github/github-mcp-server:v2.3.0"
DUMMY_PAT = "ghp_dummy_listing_only"  # pragma: allowlist secret


@pytest.mark.docker
@pytest.mark.skipif(not _image_present(GH_IMAGE), reason="GitHub MCP image not pulled")
async def test_github_read_only_instance_has_no_write_tools() -> None:
    """Listing tools needs no GitHub call, so a dummy token is enough here."""
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        github_personal_access_token=SecretStr(DUMMY_PAT),
    )
    ro = MultiServerMCPClient(
        {"gh": github_connection(settings, POLICY, read_only=True)}  # type: ignore[dict-item]
    )
    async with ro.session("gh") as session:
        await assert_read_only(session, POLICY)
    rw = MultiServerMCPClient(
        {"gh": github_connection(settings, POLICY, read_only=False)}  # type: ignore[dict-item]
    )
    async with rw.session("gh") as session:
        with pytest.raises(PolicyRefusal, match="github_not_read_only"):
            await assert_read_only(session, POLICY)


@pytest.mark.github
@pytest.mark.skipif(
    not os.environ.get("GITHUB_PERSONAL_ACCESS_TOKEN") or not os.environ.get("TEST_ISSUE_REF"),
    reason="needs GITHUB_PERSONAL_ACCESS_TOKEN and TEST_ISSUE_REF=owner/repo#n",
)
async def test_fetch_real_issue() -> None:
    owner, repo, num = parse_issue_ref(os.environ["TEST_ISSUE_REF"])
    async with open_runtime(POLICY, Settings(), with_github=True) as rt:
        assert rt.github_read is not None
        issue = await GitHubReader.from_session(rt.github_read).fetch_issue(owner, repo, num)
    assert issue.title
