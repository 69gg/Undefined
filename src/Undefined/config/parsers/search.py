"""Search model parser (supports [models.search] with legacy [models.grok] fallback)."""

from __future__ import annotations

import logging
import os
from typing import Any

from Undefined.utils.request_params import merge_request_params

from ..api_modes import API_MODE_OPENAI_CHAT_COMPLETIONS, normalize_api_mode
from ..coercers import (
    _coerce_bool,
    _coerce_float,
    _coerce_int,
    _coerce_str,
    _get_model_request_params,
    _get_nested,
    _get_value,
    _normalize_queue_interval,
    _warn_env_fallback,
)
from ..models import SearchModelConfig
from ..resolvers import _resolve_reasoning_effort
from .group_models import _parse_group_models, _parse_private_models

logger = logging.getLogger(__name__)


def _read_search_field(
    data: dict[str, Any],
    field_name: str,
    env_suffix: str,
    legacy_sources: set[str],
) -> Any:
    """优先读取 models.search / SEARCH_MODEL_*，缺省时兼容回退 models.grok / GROK_MODEL_*。"""
    primary_val = _get_value(
        data,
        ("models", "search", field_name),
        f"SEARCH_MODEL_{env_suffix}",
    )
    if primary_val is not None:
        return primary_val

    legacy_toml_val = _get_nested(data, ("models", "grok", field_name))
    if legacy_toml_val is not None:
        legacy_sources.add("[models.grok]")
        return legacy_toml_val

    legacy_env_key = f"GROK_MODEL_{env_suffix}"
    legacy_env_val = os.getenv(legacy_env_key)
    if legacy_env_val is not None and legacy_env_val.strip():
        _warn_env_fallback(legacy_env_key)
        legacy_sources.add(f"环境变量 {legacy_env_key}")
        return legacy_env_val

    return None


def _parse_search_model_config(data: dict[str, Any]) -> SearchModelConfig:
    legacy_sources: set[str] = set()

    queue_interval_seconds = _normalize_queue_interval(
        _coerce_float(
            _read_search_field(
                data, "queue_interval_seconds", "QUEUE_INTERVAL", legacy_sources
            ),
            1.0,
        )
    )
    context_window_tokens = max(
        1,
        _coerce_int(
            _read_search_field(
                data,
                "context_window_tokens",
                "CONTEXT_WINDOW_TOKENS",
                legacy_sources,
            ),
            8192,
        ),
    )

    primary_request_params = _get_model_request_params(data, "search")
    legacy_request_params = _get_model_request_params(data, "grok")
    if legacy_request_params:
        legacy_sources.add("[models.grok.request_params]")
        request_params = merge_request_params(
            legacy_request_params, primary_request_params
        )
    else:
        request_params = primary_request_params

    config = SearchModelConfig(
        api_url=_coerce_str(
            _read_search_field(data, "api_url", "API_URL", legacy_sources),
            "",
        ),
        api_key=_coerce_str(
            _read_search_field(data, "api_key", "API_KEY", legacy_sources),
            "",
        ),
        model_name=_coerce_str(
            _read_search_field(data, "model_name", "NAME", legacy_sources),
            "",
        ),
        max_tokens=_coerce_int(
            _read_search_field(data, "max_tokens", "MAX_TOKENS", legacy_sources),
            8192,
        ),
        context_window_tokens=context_window_tokens,
        queue_interval_seconds=queue_interval_seconds,
        api_mode=normalize_api_mode(
            _read_search_field(data, "api_mode", "API_MODE", legacy_sources),
            API_MODE_OPENAI_CHAT_COMPLETIONS,
        ),
        thinking_param_enabled=_coerce_bool(
            _read_search_field(
                data,
                "thinking_param_enabled",
                "THINKING_PARAM_ENABLED",
                legacy_sources,
            ),
            True,
        ),
        thinking_enabled=_coerce_bool(
            _read_search_field(
                data,
                "thinking_enabled",
                "THINKING_ENABLED",
                legacy_sources,
            ),
            False,
        ),
        thinking_budget_tokens=_coerce_int(
            _read_search_field(
                data,
                "thinking_budget_tokens",
                "THINKING_BUDGET_TOKENS",
                legacy_sources,
            ),
            20000,
        ),
        thinking_include_budget=_coerce_bool(
            _read_search_field(
                data,
                "thinking_include_budget",
                "THINKING_INCLUDE_BUDGET",
                legacy_sources,
            ),
            True,
        ),
        thinking_tool_call_compat=_coerce_bool(
            _read_search_field(
                data,
                "thinking_tool_call_compat",
                "THINKING_TOOL_CALL_COMPAT",
                legacy_sources,
            ),
            True,
        ),
        reasoning_content_replay=_coerce_bool(
            _read_search_field(
                data,
                "reasoning_content_replay",
                "REASONING_CONTENT_REPLAY",
                legacy_sources,
            ),
            True,
        ),
        system_prompt_as_user=_coerce_bool(
            _read_search_field(
                data,
                "system_prompt_as_user",
                "SYSTEM_PROMPT_AS_USER",
                legacy_sources,
            ),
            False,
        ),
        responses_tool_choice_compat=_coerce_bool(
            _read_search_field(
                data,
                "responses_tool_choice_compat",
                "RESPONSES_TOOL_CHOICE_COMPAT",
                legacy_sources,
            ),
            False,
        ),
        responses_force_stateless_replay=_coerce_bool(
            _read_search_field(
                data,
                "responses_force_stateless_replay",
                "RESPONSES_FORCE_STATELESS_REPLAY",
                legacy_sources,
            ),
            False,
        ),
        prompt_cache_enabled=_coerce_bool(
            _read_search_field(
                data,
                "prompt_cache_enabled",
                "PROMPT_CACHE_ENABLED",
                legacy_sources,
            ),
            True,
        ),
        reasoning_enabled=_coerce_bool(
            _read_search_field(
                data,
                "reasoning_enabled",
                "REASONING_ENABLED",
                legacy_sources,
            ),
            False,
        ),
        reasoning_effort=_resolve_reasoning_effort(
            _read_search_field(
                data,
                "reasoning_effort",
                "REASONING_EFFORT",
                legacy_sources,
            ),
            "medium",
        ),
        stream_enabled=_coerce_bool(
            _read_search_field(
                data,
                "stream_enabled",
                "STREAM_ENABLED",
                legacy_sources,
            ),
            False,
        ),
        use_proxy=_coerce_bool(
            _read_search_field(data, "use_proxy", "USE_PROXY", legacy_sources),
            False,
        ),
        request_params=request_params,
    )

    parsed_group_models = _parse_group_models(data, "search", config)
    if parsed_group_models is None:
        legacy_group_models = _parse_group_models(data, "grok", config)
        if legacy_group_models is not None:
            legacy_sources.add("[[models.grok.group_models]]")
            parsed_group_models = legacy_group_models
    config.group_models = parsed_group_models if parsed_group_models is not None else []

    parsed_private_models = _parse_private_models(data, "search", config)
    if parsed_private_models is None:
        legacy_private_models = _parse_private_models(data, "grok", config)
        if legacy_private_models is not None:
            legacy_sources.add("[[models.grok.private_models]]")
            parsed_private_models = legacy_private_models
    config.private_models = (
        parsed_private_models if parsed_private_models is not None else []
    )

    if legacy_sources:
        logger.warning(
            "检测到已弃用的联网搜索模型配置（%s），请改用 [models.search] 与 SEARCH_MODEL_*",
            ", ".join(sorted(legacy_sources)),
        )

    return config
