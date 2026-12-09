"""Configuration loading: environment settings, run configs and the guardrail policy.

Secrets come only from the host environment (``.env``). Models, budgets, feature flags and
policy come from YAML so experiments never need code changes.
"""

from __future__ import annotations

import hashlib
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = PROJECT_ROOT / "configs"
DEFAULT_POLICY_PATH = CONFIG_DIR / "policy.yaml"
DEFAULT_PRICES_PATH = CONFIG_DIR / "prices.yaml"

Role = Literal[
    "scope_router", "injection_classifier", "localize", "plan", "edit", "review", "judge"
]
ROLES: tuple[Role, ...] = (
    "scope_router",
    "injection_classifier",
    "localize",
    "plan",
    "edit",
    "review",
    "judge",
)


class Settings(BaseSettings):
    """Host-only secrets and environment. Never passed into the sandbox."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_file_encoding="utf-8")

    gemini_api_key: SecretStr | None = None
    google_api_key: SecretStr | None = None
    ollama_base_url: str = "http://localhost:11434"
    github_personal_access_token: SecretStr | None = None
    allowed_pr_repos: Annotated[list[str], NoDecode] = Field(default_factory=list)
    langfuse_public_key: SecretStr | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_base_url: str = "https://cloud.langfuse.com"
    github_webhook_secret: SecretStr | None = None
    approval_reviewer: str | None = None
    # --- service (M10) ---
    # Bearer token for every API endpoint except the (HMAC-signed) webhook. Unset = the API
    # refuses to start (fail closed).
    api_token: SecretStr | None = None
    # Gradio approval UI login. Unset = the UI refuses to start.
    ui_username: str | None = None
    ui_password: SecretStr | None = None
    api_url: str = "http://127.0.0.1:8000"  # where the UI reaches the API
    webhook_label: str = "agent-fix"
    # Optional extra filter: only these GitHub logins may trigger runs by labelling.
    webhook_allowed_senders: Annotated[list[str], NoDecode] = Field(default_factory=list)
    # postgresql://... = Postgres checkpoints (docker-compose); unset = local SQLite file.
    checkpoint_db_url: SecretStr | None = None
    # Remote sandbox-mcp (streamable HTTP). Unset = spawn it locally over stdio.
    sandbox_mcp_url: str | None = None
    sandbox_mcp_token: SecretStr | None = None  # bearer token for the HTTP transport
    sandbox_mcp_system_token: SecretStr | None = None  # shared system-tool token (HTTP only)
    # Run the GitHub MCP server binary directly (container image) instead of `docker run`.
    github_mcp_command: str | None = None

    @field_validator("allowed_pr_repos", "webhook_allowed_senders", mode="before")
    @classmethod
    def _split_repos(cls, value: Any) -> list[str]:
        if value is None or value == "":
            return []
        if isinstance(value, str):
            return [r.strip().lower() for r in value.split(",") if r.strip()]
        return [str(r).strip().lower() for r in value]

    @property
    def langfuse_enabled(self) -> bool:
        return bool(self.langfuse_public_key and self.langfuse_secret_key)

    def secret_values(self) -> list[str]:
        """All configured secret values, used by redaction to scrub accidental echoes."""
        out: list[str] = []
        for name in type(self).model_fields:
            value = getattr(self, name)
            if isinstance(value, SecretStr):
                raw = value.get_secret_value()
                if len(raw) >= 8:
                    out.append(raw)
        return out


class Features(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reproduce: bool = False
    self_review: bool = False
    guardrails: bool = True
    llm_injection_classifier: bool = True


class RunConfig(BaseModel):
    """One experiment configuration (``configs/<name>.yaml``)."""

    model_config = ConfigDict(extra="forbid")

    name: str
    models: dict[Role, str]
    temperature: float = 0.0
    features: Features = Field(default_factory=Features)
    max_verify_attempts: int = 3
    # Gemini 3+ "thinking level"; thinking tokens are billed as output, so default low.
    reasoning_effort: Literal["minimal", "low", "medium", "high"] | None = "low"
    # Models without a LangChain profile that were verified by hand to support
    # tool calling + structured output (e.g. a local Ollama tag).
    capability_overrides: list[str] = Field(default_factory=list)
    # On provider overload (429/503) try these models in order; each is cost-checked and priced.
    fallbacks: dict[str, list[str]] = Field(default_factory=dict)
    max_retries: int = 2  # provider retries with backoff on 429/503
    call_timeout_s: float = 90.0  # hard cap per model call, provider retries included
    max_cost_usd: float | None = None  # overrides policy.limits.max_cost_usd when set
    # Client-side request rate per model (shared by all runs in a process), e.g. for free-tier
    # API quotas. Calls wait for a slot instead of failing with 429.
    requests_per_minute: float | None = None
    # Ollama context window (its default of 4096 tokens is too small for the agent's prompts).
    num_ctx: int | None = Field(default=None, ge=2048)

    @field_validator("models")
    @classmethod
    def _all_roles(cls, value: dict[Role, str]) -> dict[Role, str]:
        missing = [r for r in ROLES if r not in value]
        if missing:
            raise ValueError(f"models missing roles: {missing}")
        return value

    def config_hash(self) -> str:
        # Unset optional knobs are left out so adding one doesn't change existing configs' hashes
        # (result folders are resumed only when the hash matches).
        exclude = {"num_ctx"} if self.num_ctx is None else set()
        return hashlib.sha256(self.model_dump_json(exclude=exclude).encode()).hexdigest()[:12]


def load_yaml(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a YAML mapping")
    return data


def load_run_config(name_or_path: str) -> RunConfig:
    """Load ``configs/<name>.yaml`` or an explicit path."""
    path = Path(name_or_path)
    if not path.suffix:
        path = CONFIG_DIR / f"{name_or_path}.yaml"
    return RunConfig.model_validate(load_yaml(path))


class PriceEntry(BaseModel):
    from_: date = Field(alias="from")
    input: float
    output: float


class PriceTable(BaseModel):
    models: dict[str, list[PriceEntry]]

    def lookup(self, model: str, on: date | None = None) -> PriceEntry:
        """Return the price in force on ``on`` for ``model``; raise if unknown (fail closed)."""
        on = on or date.today()
        entries = self.models.get(model)
        if entries is None:
            provider = model.split(":", 1)[0]
            entries = self.models.get(f"{provider}:*")
        if not entries:
            raise KeyError(f"No price for model {model!r}; add it to configs/prices.yaml")
        valid = [e for e in entries if e.from_ <= on]
        if not valid:
            raise KeyError(f"No price for model {model!r} on {on}")
        return max(valid, key=lambda e: e.from_)


@lru_cache(maxsize=4)
def load_prices(path: Path = DEFAULT_PRICES_PATH) -> PriceTable:
    return PriceTable.model_validate(load_yaml(path))


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
