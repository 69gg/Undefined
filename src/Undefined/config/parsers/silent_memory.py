"""Silent memory model parser."""

from __future__ import annotations

from typing import Any

from ..models import AgentModelConfig
from .reply_judge import _parse_agent_fallback_model_config


def _parse_silent_memory_model_config(
    data: dict[str, Any], fallback: AgentModelConfig
) -> AgentModelConfig:
    return _parse_agent_fallback_model_config(
        data,
        fallback,
        model_key="silent_memory",
        env_prefix="SILENT_MEMORY_MODEL_",
    )
