"""M9: local Ollama models get the configured context window; existing config hashes are stable."""

from __future__ import annotations

from typing import Any

import pytest

from issue_to_pr import llm
from issue_to_pr.config import RunConfig, Settings, load_run_config


def _build(cfg: RunConfig, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    seen: dict[str, Any] = {}

    def fake_init(model_id: str, **kwargs: Any) -> object:
        seen.update(kwargs, model_id=model_id)
        return object()

    monkeypatch.setattr(llm, "init_chat_model", fake_init)
    router = llm.LLMRouter(
        cfg=cfg,
        settings=Settings(_env_file=None),
        max_output_tokens=1024,
    )
    router._build(cfg.models["edit"])
    return seen


def test_ollama_config_passes_num_ctx(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = load_run_config("ollama")
    assert cfg.num_ctx and cfg.num_ctx >= 16384
    seen = _build(cfg, monkeypatch)
    assert seen["model_id"].startswith("ollama:")
    assert seen["num_ctx"] == cfg.num_ctx
    assert seen["num_predict"] == 1024 and "max_tokens" not in seen
    # every Ollama tag in the config was checked by hand (no LangChain profile)
    assert set(cfg.models.values()) <= set(cfg.capability_overrides)


def test_num_ctx_is_not_sent_when_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = load_run_config("ollama").model_copy(update={"num_ctx": None})
    assert "num_ctx" not in _build(cfg, monkeypatch)


def test_too_small_num_ctx_is_rejected() -> None:
    data = load_run_config("ollama").model_dump()
    data["num_ctx"] = 512
    with pytest.raises(ValueError, match="num_ctx"):
        RunConfig.model_validate(data)


def test_unset_num_ctx_keeps_the_hash_existing_results_were_written_with() -> None:
    cfg = load_run_config("baseline")
    legacy = cfg.model_dump_json(exclude={"num_ctx"})
    import hashlib

    assert cfg.config_hash() == hashlib.sha256(legacy.encode()).hexdigest()[:12]
    assert cfg.model_copy(update={"num_ctx": 8192}).config_hash() != cfg.config_hash()
