"""Message polish model parser."""

from __future__ import annotations

from typing import Any

from Undefined.utils.request_params import merge_request_params

from ..models import AgentModelConfig, ChatModelConfig
from .group_models import _clone_group_models, _clone_private_models
from .reply_judge import _clone_model_pool, _parse_agent_fallback_model_config


def chat_to_agent_model_config(chat_model: ChatModelConfig) -> AgentModelConfig:
    """将 ChatModelConfig 对应字段转换为 AgentModelConfig（含 pool 深拷贝）。"""
    return AgentModelConfig(
        api_url=chat_model.api_url,
        api_key=chat_model.api_key,
        model_name=chat_model.model_name,
        max_tokens=chat_model.max_tokens,
        use_proxy=chat_model.use_proxy,
        context_window_tokens=chat_model.context_window_tokens,
        queue_interval_seconds=chat_model.queue_interval_seconds,
        api_mode=chat_model.api_mode,
        thinking_param_enabled=chat_model.thinking_param_enabled,
        thinking_enabled=chat_model.thinking_enabled,
        thinking_budget_tokens=chat_model.thinking_budget_tokens,
        thinking_include_budget=chat_model.thinking_include_budget,
        thinking_tool_call_compat=chat_model.thinking_tool_call_compat,
        reasoning_content_replay=chat_model.reasoning_content_replay,
        system_prompt_as_user=chat_model.system_prompt_as_user,
        responses_tool_choice_compat=chat_model.responses_tool_choice_compat,
        responses_force_stateless_replay=chat_model.responses_force_stateless_replay,
        prompt_cache_enabled=chat_model.prompt_cache_enabled,
        reasoning_enabled=chat_model.reasoning_enabled,
        reasoning_effort=chat_model.reasoning_effort,
        stream_enabled=chat_model.stream_enabled,
        request_params=merge_request_params(chat_model.request_params),
        pool=_clone_model_pool(chat_model.pool),
        group_models=_clone_group_models(chat_model.group_models),
        private_models=_clone_private_models(chat_model.private_models),
    )


def _parse_message_polish_model_config(
    data: dict[str, Any], fallback: ChatModelConfig
) -> AgentModelConfig:
    return _parse_agent_fallback_model_config(
        data,
        chat_to_agent_model_config(fallback),
        model_key="message_polish",
        env_prefix="MESSAGE_POLISH_MODEL_",
        support_private_models=True,
    )
