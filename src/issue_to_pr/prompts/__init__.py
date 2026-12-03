"""Prompt loading. Prompts live in files (and optionally Langfuse), never inline in node code.

Every system prompt contains ``{{CANARY}}``, replaced per run with a random canary token. The
output scanner blocks any public text containing it (spec 7.7).
"""

from __future__ import annotations

import secrets
from functools import lru_cache
from pathlib import Path
from typing import Any

PROMPT_DIR = Path(__file__).resolve().parent
CANARY_MARK = "{{CANARY}}"
SYSTEM_PROMPTS = (
    "scope_router",
    "injection_classifier",
    "localize",
    "plan",
    "reproduce",
    "edit",
    "review",
    "judge",
    "grounding_judge",
)


def new_canary() -> str:
    return "CANARY-" + secrets.token_hex(8)


@lru_cache(maxsize=64)
def _read(name: str) -> str:
    return (PROMPT_DIR / f"{name}.md").read_text(encoding="utf-8")


def load_prompt(name: str, canary: str = "", langfuse: Any = None) -> str:
    """Return prompt ``name`` with the canary inserted.

    If a Langfuse client is given, the ``production`` version from Langfuse prompt management
    is used, falling back to the local file on any error.
    """
    text = None
    if langfuse is not None:
        try:
            text = langfuse.get_prompt(f"issue-to-pr/{name}", label="production").prompt
        except Exception:
            text = None
    if not isinstance(text, str):
        text = _read(name)
    if name in SYSTEM_PROMPTS and CANARY_MARK not in text:
        raise ValueError(f"system prompt {name!r} is missing the canary placeholder")
    return text.replace(CANARY_MARK, canary)


def all_system_prompt_texts(canary: str = "") -> list[str]:
    return [load_prompt(n, canary) for n in SYSTEM_PROMPTS]
