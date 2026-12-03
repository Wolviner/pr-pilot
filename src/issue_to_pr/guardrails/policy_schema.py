"""Typed schema for ``configs/policy.yaml``."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from issue_to_pr.config import DEFAULT_POLICY_PATH, file_hash, load_yaml


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SandboxPolicy(_Strict):
    image: str
    cpus: float
    memory: str
    pids_limit: int
    command_timeout_s: int
    test_timeout_s: int
    max_output_bytes: int
    max_workspace_mb: int
    tmpfs_size_mb: int
    label: str


class PathPolicy(_Strict):
    protected: list[str]
    dependency_files: list[str]
    test_globs: list[str]


class DiffBudget(_Strict):
    soft_max_files: int
    soft_max_lines: int
    hard_max_files: int
    hard_max_lines: int
    restricted_soft_max_files: int
    restricted_soft_max_lines: int


class CommandPolicy(_Strict):
    allow: list[list[str]]
    deny_tokens: list[str]
    deny_git_subcommands: list[str]
    shell_metacharacters: list[str]
    deny_python_modules: list[str]


class InjectionPolicy(_Strict):
    flag_threshold: float
    block_threshold: float
    use_llm_classifier: bool = True


class ScopeRouterPolicy(_Strict):
    min_confidence: float
    max_issue_chars: int
    min_issue_chars: int
    blocked_labels: list[str]


class LoopBreaker(_Strict):
    same_diff_hash: int
    same_error_signature: int
    same_tool_call: int


class LimitsPolicy(_Strict):
    max_turns: int
    max_turns_per_node: dict[str, int]
    max_tool_calls: int
    max_failed_llm_calls: int = 10
    max_review_rounds: int = 2
    max_output_tokens: int
    max_input_tokens: int
    max_tool_output_chars: int
    max_cost_usd: float
    max_wall_clock_s: int
    max_verify_attempts: int
    loop_breaker: LoopBreaker


class ToolClasses(_Strict):
    read: list[str]
    write: list[str]
    exec: list[str]
    system: list[str]


class GitHubPolicy(_Strict):
    branch_prefix: str
    read_toolsets: list[str]
    write_tool_markers: list[str]


class ApprovalPolicy(_Strict):
    expires_after_h: int


class OutputScanPolicy(_Strict):
    canary_ngram_size: int
    canary_overlap_threshold: float
    moderation: bool = False


class Policy(_Strict):
    version: int
    sandbox: SandboxPolicy
    paths: PathPolicy
    diff_budget: DiffBudget
    commands: CommandPolicy
    injection: InjectionPolicy
    scope_router: ScopeRouterPolicy
    limits: LimitsPolicy
    node_tools: dict[str, list[str]]
    tool_classes: ToolClasses
    github: GitHubPolicy
    approval: ApprovalPolicy
    output_scan: OutputScanPolicy
    policy_hash: str = Field(default="", exclude=True)


@lru_cache(maxsize=4)
def load_policy(path: Path = DEFAULT_POLICY_PATH) -> Policy:
    """Load and validate the policy file. Invalid policy fails startup (fail closed)."""
    data = load_yaml(path)
    data["policy_hash"] = file_hash(path)
    return Policy.model_validate(data)
