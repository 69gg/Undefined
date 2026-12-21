"""Reply judge model parsers."""

from __future__ import annotations

import os
from dataclasses import replace
from typing import Any

from Undefined.utils.request_params import merge_request_params

from ..coercers import (
    _coerce_bool,
    _coerce_float,
    _coerce_int,
    _coerce_str,
    _get_value,
    _normalize_queue_interval,
)
from ..models import AgentModelConfig
from ..resolvers import (
    _resolve_api_mode,
    _resolve_reasoning_content_replay,
    _resolve_reasoning_effort,
    _resolve_responses_force_stateless_replay,
    _resolve_responses_tool_choice_compat,
    _resolve_system_prompt_as_user,
    _resolve_thinking_compat_flags,
    _resolve_thinking_param_enabled,
)

_RESOLVER_ENV_SUFFIXES: tuple[str, ...] = (
    "API_MODE",
    "THINKING_PARAM_ENABLED",
    "THINKING_INCLUDE_BUDGET",
    "THINKING_TOOL_CALL_COMPAT",
    "REASONING_CONTENT_REPLAY",
    "SYSTEM_PROMPT_AS_USER",
    "RESPONSES_TOOL_CHOICE_COMPAT",
    "RESPONSES_FORCE_STATELESS_REPLAY",
)


def _parse_agent_fallback_model_config(
    data: dict[str, Any],
    fallback: AgentModelConfig,
    *,
    model_key: str,
    env_prefix: str,
) -> AgentModelConfig:
    models_raw = data.get("models", {})
    raw_section = models_raw.get(model_key, {}) if isinstance(models_raw, dict) else {}
    section = raw_section if isinstance(raw_section, dict) else {}
    scoped_data: dict[str, Any] = {"models": {model_key: section}}

    api_url_raw = _get_value(
        scoped_data, ("models", model_key, "api_url"), f"{env_prefix}API_URL"
    )
    api_key_raw = _get_value(
        scoped_data, ("models", model_key, "api_key"), f"{env_prefix}API_KEY"
    )
    model_name_raw = _get_value(
        scoped_data, ("models", model_key, "model_name"), f"{env_prefix}NAME"
    )
    max_tokens_raw = _get_value(
        scoped_data, ("models", model_key, "max_tokens"), f"{env_prefix}MAX_TOKENS"
    )
    context_window_tokens_raw = _get_value(
        scoped_data,
        ("models", model_key, "context_window_tokens"),
        f"{env_prefix}CONTEXT_WINDOW_TOKENS",
    )
    queue_interval_raw = _get_value(
        scoped_data,
        ("models", model_key, "queue_interval_seconds"),
        f"{env_prefix}QUEUE_INTERVAL",
    )
    thinking_enabled_raw = _get_value(
        scoped_data,
        ("models", model_key, "thinking_enabled"),
        f"{env_prefix}THINKING_ENABLED",
    )
    thinking_budget_raw = _get_value(
        scoped_data,
        ("models", model_key, "thinking_budget_tokens"),
        f"{env_prefix}THINKING_BUDGET_TOKENS",
    )
    prompt_cache_raw = _get_value(
        scoped_data,
        ("models", model_key, "prompt_cache_enabled"),
        f"{env_prefix}PROMPT_CACHE_ENABLED",
    )
    reasoning_enabled_raw = _get_value(
        scoped_data,
        ("models", model_key, "reasoning_enabled"),
        f"{env_prefix}REASONING_ENABLED",
    )
    reasoning_effort_raw = _get_value(
        scoped_data,
        ("models", model_key, "reasoning_effort"),
        f"{env_prefix}REASONING_EFFORT",
    )
    stream_enabled_raw = _get_value(
        scoped_data,
        ("models", model_key, "stream_enabled"),
        f"{env_prefix}STREAM_ENABLED",
    )
    use_proxy_raw = _get_value(
        scoped_data,
        ("models", model_key, "use_proxy"),
        f"{env_prefix}USE_PROXY",
    )

    thinking_param_enabled = _resolve_thinking_param_enabled(
        scoped_data,
        model_key,
        f"{env_prefix}THINKING_PARAM_ENABLED",
        default=fallback.thinking_param_enabled,
    )
    thinking_include_budget, thinking_tool_call_compat = _resolve_thinking_compat_flags(
        data=scoped_data,
        model_name=model_key,
        include_budget_env_key=f"{env_prefix}THINKING_INCLUDE_BUDGET",
        tool_call_compat_env_key=f"{env_prefix}THINKING_TOOL_CALL_COMPAT",
        legacy_env_key="",
        include_budget_default=fallback.thinking_include_budget,
        tool_call_compat_default=fallback.thinking_tool_call_compat,
    )
    api_mode = _resolve_api_mode(
        scoped_data,
        model_key,
        f"{env_prefix}API_MODE",
        fallback.api_mode,
    )
    responses_tool_choice_compat = _resolve_responses_tool_choice_compat(
        scoped_data,
        model_key,
        f"{env_prefix}RESPONSES_TOOL_CHOICE_COMPAT",
        fallback.responses_tool_choice_compat,
    )
    responses_force_stateless_replay = _resolve_responses_force_stateless_replay(
        scoped_data,
        model_key,
        f"{env_prefix}RESPONSES_FORCE_STATELESS_REPLAY",
        fallback.responses_force_stateless_replay,
    )
    reasoning_content_replay = _resolve_reasoning_content_replay(
        scoped_data,
        model_key,
        f"{env_prefix}REASONING_CONTENT_REPLAY",
        default=fallback.reasoning_content_replay,
    )
    system_prompt_as_user = _resolve_system_prompt_as_user(
        scoped_data,
        model_key,
        f"{env_prefix}SYSTEM_PROMPT_AS_USER",
        default=fallback.system_prompt_as_user,
    )

    has_override = (
        bool(section)
        or any(
            raw is not None
            for raw in (
                api_url_raw,
                api_key_raw,
                model_name_raw,
                max_tokens_raw,
                context_window_tokens_raw,
                queue_interval_raw,
                thinking_enabled_raw,
                thinking_budget_raw,
                prompt_cache_raw,
                reasoning_enabled_raw,
                reasoning_effort_raw,
                stream_enabled_raw,
                use_proxy_raw,
            )
        )
        or any(
            bool(os.getenv(f"{env_prefix}{suffix}", "").strip())
            for suffix in _RESOLVER_ENV_SUFFIXES
        )
    )
    if not has_override:
        return replace(
            fallback,
            request_params=merge_request_params(fallback.request_params),
        )

    queue_interval_seconds = _normalize_queue_interval(
        _coerce_float(queue_interval_raw, fallback.queue_interval_seconds)
    )
    return AgentModelConfig(
        api_url=_coerce_str(api_url_raw, fallback.api_url),
        api_key=_coerce_str(api_key_raw, fallback.api_key),
        model_name=_coerce_str(model_name_raw, fallback.model_name),
        max_tokens=_coerce_int(max_tokens_raw, fallback.max_tokens),
        context_window_tokens=_coerce_int(
            context_window_tokens_raw, fallback.context_window_tokens
        ),
        queue_interval_seconds=queue_interval_seconds,
        api_mode=api_mode,
        thinking_param_enabled=thinking_param_enabled,
        thinking_enabled=_coerce_bool(thinking_enabled_raw, fallback.thinking_enabled),
        thinking_budget_tokens=_coerce_int(
            thinking_budget_raw, fallback.thinking_budget_tokens
        ),
        thinking_include_budget=thinking_include_budget,
        thinking_tool_call_compat=thinking_tool_call_compat,
        reasoning_content_replay=reasoning_content_replay,
        system_prompt_as_user=system_prompt_as_user,
        responses_tool_choice_compat=responses_tool_choice_compat,
        responses_force_stateless_replay=responses_force_stateless_replay,
        prompt_cache_enabled=_coerce_bool(
            prompt_cache_raw, fallback.prompt_cache_enabled
        ),
        reasoning_enabled=_coerce_bool(
            reasoning_enabled_raw, fallback.reasoning_enabled
        ),
        reasoning_effort=_resolve_reasoning_effort(
            reasoning_effort_raw, fallback.reasoning_effort
        ),
        stream_enabled=_coerce_bool(stream_enabled_raw, fallback.stream_enabled),
        use_proxy=_coerce_bool(use_proxy_raw, False),
        request_params=merge_request_params(
            fallback.request_params,
            section.get("request_params"),
        ),
    )


def _parse_reply_judge_model_config(
    data: dict[str, Any], fallback: AgentModelConfig
) -> AgentModelConfig:
    return _parse_agent_fallback_model_config(
        data,
        fallback,
        model_key="reply_judge",
        env_prefix="REPLY_JUDGE_MODEL_",
    )


def _parse_reply_judge_secondary_model_config(
    data: dict[str, Any], fallback: AgentModelConfig
) -> AgentModelConfig:
    return _parse_agent_fallback_model_config(
        data,
        fallback,
        model_key="reply_judge_secondary",
        env_prefix="REPLY_JUDGE_SECONDARY_MODEL_",
    )
