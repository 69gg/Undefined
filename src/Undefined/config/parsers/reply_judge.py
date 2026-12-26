"""Reply judge model parsers."""

from __future__ import annotations

import logging
import math
import os
from collections.abc import Sequence
from dataclasses import replace
from typing import Any

from Undefined.utils.request_params import merge_request_params

from ..api_modes import normalize_api_mode
from ..coercers import (
    _coerce_bool,
    _coerce_float,
    _coerce_int,
    _coerce_str,
    _get_value,
    _normalize_queue_interval,
)
from ..models import (
    AgentModelConfig,
    ModelPool,
    ReplyJudgeConfig,
    ReplyJudgeReviewerEntry,
)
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
from .group_models import (
    _clone_group_models,
    _clone_private_models,
    _parse_group_models,
    _parse_private_models,
    parse_strict_group_ids,
)
from .pool import _parse_model_pool

logger = logging.getLogger(__name__)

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


def _clone_model_pool(pool: ModelPool | None) -> ModelPool | None:
    """深拷贝 ModelPool 及其 ModelPoolEntry 列表，避免共享可变引用。"""
    if pool is None:
        return None
    return ModelPool(
        enabled=pool.enabled,
        strategy=pool.strategy,
        models=[
            replace(
                entry,
                request_params=merge_request_params(entry.request_params),
            )
            for entry in pool.models
        ],
    )


def _parse_agent_fallback_model_config(
    data: dict[str, Any],
    fallback: AgentModelConfig,
    *,
    model_key: str,
    env_prefix: str,
    support_private_models: bool = False,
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
        or section.get("pool") is not None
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
            pool=_clone_model_pool(fallback.pool),
            group_models=_clone_group_models(fallback.group_models),
            private_models=(
                _clone_private_models(fallback.private_models)
                if support_private_models
                else []
            ),
        )

    queue_interval_seconds = _normalize_queue_interval(
        _coerce_float(queue_interval_raw, fallback.queue_interval_seconds)
    )
    parsed = AgentModelConfig(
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
        use_proxy=_coerce_bool(use_proxy_raw, fallback.use_proxy),
        request_params=merge_request_params(
            fallback.request_params,
            section.get("request_params"),
        ),
    )
    parsed_pool = _parse_model_pool(scoped_data, model_key, parsed)
    parsed.pool = (
        parsed_pool if parsed_pool is not None else _clone_model_pool(fallback.pool)
    )
    has_custom_model_override = any(
        bool(_coerce_str(raw_val, "").strip())
        for raw_val in (api_url_raw, api_key_raw, model_name_raw)
    )
    parsed_group_models = _parse_group_models(scoped_data, model_key, parsed)
    if parsed_group_models is not None:
        parsed.group_models = parsed_group_models
    elif has_custom_model_override:
        parsed.group_models = []
    else:
        parsed.group_models = _clone_group_models(fallback.group_models)
    if support_private_models:
        parsed_private_models = _parse_private_models(scoped_data, model_key, parsed)
        if parsed_private_models is not None:
            parsed.private_models = parsed_private_models
        elif has_custom_model_override:
            parsed.private_models = []
        else:
            parsed.private_models = _clone_private_models(fallback.private_models)
    else:
        parsed.private_models = []
    return parsed


def _parse_reply_judge_model_config(
    data: dict[str, Any], fallback: AgentModelConfig
) -> AgentModelConfig:
    return _parse_agent_fallback_model_config(
        data,
        fallback,
        model_key="reply_judge",
        env_prefix="REPLY_JUDGE_MODEL_",
    )


def _has_agent_fallback_override(
    data: dict[str, Any],
    *,
    model_key: str,
    env_prefix: str,
) -> bool:
    models_raw = data.get("models", {})
    raw_section = models_raw.get(model_key, {}) if isinstance(models_raw, dict) else {}
    section = raw_section if isinstance(raw_section, dict) else {}
    if bool(section):
        return True
    standard_env_suffixes = (
        "API_URL",
        "API_KEY",
        "NAME",
        "MAX_TOKENS",
        "CONTEXT_WINDOW_TOKENS",
        "QUEUE_INTERVAL",
        "THINKING_ENABLED",
        "THINKING_BUDGET_TOKENS",
        "PROMPT_CACHE_ENABLED",
        "REASONING_ENABLED",
        "REASONING_EFFORT",
        "STREAM_ENABLED",
        "USE_PROXY",
    )
    return any(
        bool(os.getenv(f"{env_prefix}{suffix}", "").strip())
        for suffix in (*standard_env_suffixes, *_RESOLVER_ENV_SUFFIXES)
    )


def _parse_reply_judge_secondary_model_config(
    data: dict[str, Any], fallback: AgentModelConfig
) -> AgentModelConfig:
    if _has_agent_fallback_override(
        data,
        model_key="reply_judge_secondary",
        env_prefix="REPLY_JUDGE_SECONDARY_MODEL_",
    ):
        logger.warning(
            "配置项 [models.reply_judge_secondary] 已弃用，请改用 "
            "[[models.reply_judge.reviewers]] 配置多个异构评审模型"
        )
    return _parse_agent_fallback_model_config(
        data,
        fallback,
        model_key="reply_judge_secondary",
        env_prefix="REPLY_JUDGE_SECONDARY_MODEL_",
    )


def _parse_reply_judge_reviewers(
    data: dict[str, Any], primary_model: AgentModelConfig
) -> list[ReplyJudgeReviewerEntry]:
    """解析 `[[models.reply_judge.reviewers]]` 列表，缺省字段继承 primary_model。"""
    models_raw = data.get("models", {})
    reply_judge_raw = (
        models_raw.get("reply_judge", {}) if isinstance(models_raw, dict) else {}
    )
    raw_reviewers = (
        reply_judge_raw.get("reviewers") if isinstance(reply_judge_raw, dict) else None
    )
    if not isinstance(raw_reviewers, list) or not raw_reviewers:
        return []

    entries: list[ReplyJudgeReviewerEntry] = []
    for idx, item in enumerate(raw_reviewers):
        if not isinstance(item, dict):
            continue
        count: int | None = None
        if "count" in item and item["count"] is not None:
            raw_count = item["count"]
            if isinstance(raw_count, str) and not raw_count.strip():
                count = None
            elif (
                isinstance(raw_count, bool)
                or not isinstance(raw_count, int)
                or raw_count < 1
            ):
                raise ValueError(
                    f"models.reply_judge.reviewers[{idx}].count 必须是 >= 1 的整数，"
                    f"当前值: {raw_count!r}"
                )
            else:
                count = raw_count

        group_ids = parse_strict_group_ids(
            item.get("group_ids"),
            f"models.reply_judge.reviewers[{idx}].group_ids",
            allow_empty=True,
        )

        name = _coerce_str(item.get("name"), "").strip()
        queue_interval_seconds = _normalize_queue_interval(
            _coerce_float(
                item.get("queue_interval_seconds"),
                primary_model.queue_interval_seconds,
            )
        )
        parsed = AgentModelConfig(
            api_url=_coerce_str(item.get("api_url"), primary_model.api_url),
            api_key=_coerce_str(item.get("api_key"), primary_model.api_key),
            model_name=_coerce_str(item.get("model_name"), primary_model.model_name),
            max_tokens=_coerce_int(item.get("max_tokens"), primary_model.max_tokens),
            use_proxy=_coerce_bool(item.get("use_proxy"), primary_model.use_proxy),
            context_window_tokens=_coerce_int(
                item.get("context_window_tokens"),
                primary_model.context_window_tokens,
            ),
            queue_interval_seconds=queue_interval_seconds,
            api_mode=normalize_api_mode(
                item.get("api_mode"),
                primary_model.api_mode,
            ),
            thinking_param_enabled=_coerce_bool(
                item.get("thinking_param_enabled"),
                primary_model.thinking_param_enabled,
            ),
            thinking_enabled=_coerce_bool(
                item.get("thinking_enabled"),
                primary_model.thinking_enabled,
            ),
            thinking_budget_tokens=_coerce_int(
                item.get("thinking_budget_tokens"),
                primary_model.thinking_budget_tokens,
            ),
            thinking_include_budget=_coerce_bool(
                item.get("thinking_include_budget"),
                primary_model.thinking_include_budget,
            ),
            thinking_tool_call_compat=_coerce_bool(
                item.get("thinking_tool_call_compat"),
                primary_model.thinking_tool_call_compat,
            ),
            reasoning_content_replay=_coerce_bool(
                item.get("reasoning_content_replay"),
                primary_model.reasoning_content_replay,
            ),
            system_prompt_as_user=_coerce_bool(
                item.get("system_prompt_as_user"),
                primary_model.system_prompt_as_user,
            ),
            responses_tool_choice_compat=_coerce_bool(
                item.get("responses_tool_choice_compat"),
                primary_model.responses_tool_choice_compat,
            ),
            responses_force_stateless_replay=_coerce_bool(
                item.get("responses_force_stateless_replay"),
                primary_model.responses_force_stateless_replay,
            ),
            prompt_cache_enabled=_coerce_bool(
                item.get("prompt_cache_enabled"),
                primary_model.prompt_cache_enabled,
            ),
            reasoning_enabled=_coerce_bool(
                item.get("reasoning_enabled"),
                primary_model.reasoning_enabled,
            ),
            reasoning_effort=_resolve_reasoning_effort(
                item.get("reasoning_effort"),
                primary_model.reasoning_effort,
            ),
            stream_enabled=_coerce_bool(
                item.get("stream_enabled"),
                primary_model.stream_enabled,
            ),
            request_params=merge_request_params(
                primary_model.request_params,
                item.get("request_params"),
            ),
        )
        parsed_pool = _parse_model_pool(
            {"models": {"reviewer": item}}, "reviewer", parsed
        )
        parsed.pool = (
            parsed_pool
            if parsed_pool is not None
            else _clone_model_pool(primary_model.pool)
        )
        entries.append(
            ReplyJudgeReviewerEntry(
                config=parsed,
                name=name,
                count=count,
                group_ids=group_ids,
            )
        )
    return entries


def _validate_reviewer_bucket(
    bucket: Sequence[ReplyJudgeReviewerEntry],
    reviewer_count: int,
    *,
    label: str,
) -> None:
    """校验单个评审员作用域（通用或某群专属）的 count 总和约束。"""
    if not bucket:
        return
    has_explicit_count = any(entry.count is not None for entry in bucket)
    if not has_explicit_count:
        return
    total = 0
    for idx, entry in enumerate(bucket):
        if entry.count is not None:
            if (
                isinstance(entry.count, bool)
                or not isinstance(entry.count, int)
                or entry.count < 1
            ):
                raise ValueError(
                    f"models.reply_judge.reviewers（{label}）第 {idx} 项 count 必须是 >= 1 的整数，"
                    f"当前值: {entry.count!r}"
                )
            total += entry.count
        else:
            total += 1
    if total != reviewer_count:
        raise ValueError(
            f"models.reply_judge.reviewers（{label}）的 count 总和 ({total}) "
            f"必须等于 reply_judge.reviewer_count ({reviewer_count})"
        )


def validate_reply_judge_config(
    reply_judge: ReplyJudgeConfig,
    reviewers: Sequence[ReplyJudgeReviewerEntry],
) -> None:
    """严格校验 reply_judge 评审团参数及 reviewers 的按群分组 count 约束。"""
    reviewer_count = reply_judge.reviewer_count
    if (
        isinstance(reviewer_count, bool)
        or not isinstance(reviewer_count, int)
        or reviewer_count < 1
    ):
        raise ValueError(
            f"reply_judge.reviewer_count 必须是 >= 1 的整数，当前值: {reviewer_count!r}"
        )

    silence_pass_percent = reply_judge.silence_pass_percent
    if (
        isinstance(silence_pass_percent, bool)
        or not isinstance(silence_pass_percent, (int, float))
        or not math.isfinite(silence_pass_percent)
        or not (0.0 < float(silence_pass_percent) <= 100.0)
    ):
        raise ValueError(
            "reply_judge.silence_pass_percent 必须是 (0, 100] 范围内的有限数值，"
            f"当前值: {silence_pass_percent!r}"
        )

    # 先校验所有显式 count 的合法性，再按通用/各群独立校验总和
    for idx, entry in enumerate(reviewers):
        if entry.count is not None and (
            isinstance(entry.count, bool)
            or not isinstance(entry.count, int)
            or entry.count < 1
        ):
            raise ValueError(
                f"models.reply_judge.reviewers[{idx}].count 必须是 >= 1 的整数，"
                f"当前值: {entry.count!r}"
            )

    generic_reviewers = [entry for entry in reviewers if not entry.group_ids]
    _validate_reviewer_bucket(generic_reviewers, reviewer_count, label="通用评审员")

    group_buckets: dict[int, list[ReplyJudgeReviewerEntry]] = {}
    for entry in reviewers:
        for gid in entry.group_ids:
            group_buckets.setdefault(int(gid), []).append(entry)
    for gid in sorted(group_buckets):
        _validate_reviewer_bucket(group_buckets[gid], reviewer_count, label=f"群 {gid}")


def _format_reviewer_slot_names(
    expanded: Sequence[tuple[str, AgentModelConfig]],
) -> list[tuple[str, AgentModelConfig]]:
    name_counts: dict[str, int] = {}
    for raw_name, _ in expanded:
        cleaned = raw_name.strip()
        if cleaned:
            name_counts[cleaned] = name_counts.get(cleaned, 0) + 1

    seen: dict[str, int] = {}
    slots: list[tuple[str, AgentModelConfig]] = []
    for idx, (raw_name, cfg) in enumerate(expanded, start=1):
        cleaned = raw_name.strip()
        if not cleaned:
            label = f"reviewer-{idx}"
        elif name_counts[cleaned] > 1:
            seen[cleaned] = seen.get(cleaned, 0) + 1
            label = f"{cleaned}#{seen[cleaned]}"
        else:
            label = cleaned
        slots.append((label, cfg))
    return slots


def resolve_reply_judge_reviewer_slots(
    config: Any,
    *,
    group_id: int | None = None,
) -> list[tuple[str, AgentModelConfig]]:
    """将配置展开为有序评审员槽位列表 `[(slot_name, AgentModelConfig), ...]`。

    解析优先级：
    1. ``group_id`` 命中的专属 ``[[models.reply_judge.reviewers]]`` 条目；
    2. ``group_ids`` 为空的通用 ``[[models.reply_judge.reviewers]]`` 条目；
    3. 主评审模型（回退到 ``reply_judge_model`` / ``agent_model``，兼容旧 ``reply_judge_secondary_model``）。
    """
    reply_judge = getattr(config, "reply_judge", None)
    raw_reviewer_count = (
        getattr(reply_judge, "reviewer_count", 2) if reply_judge is not None else 2
    )
    if (
        isinstance(raw_reviewer_count, bool)
        or not isinstance(raw_reviewer_count, int)
        or raw_reviewer_count < 1
    ):
        raise ValueError(
            "reply_judge.reviewer_count 必须是 >= 1 的整数，"
            f"当前值: {raw_reviewer_count!r}"
        )
    reviewer_count = raw_reviewer_count
    reviewers: list[ReplyJudgeReviewerEntry] = list(
        getattr(config, "reply_judge_reviewers", None) or []
    )
    target_gid = int(group_id) if group_id is not None and int(group_id) > 0 else None

    if reviewers:
        selected_reviewers: list[ReplyJudgeReviewerEntry] = []
        bucket_label = "通用评审员"
        if target_gid is not None:
            group_reviewers = [
                entry for entry in reviewers if target_gid in entry.group_ids
            ]
            if group_reviewers:
                selected_reviewers = group_reviewers
                bucket_label = f"群 {target_gid}"
        if not selected_reviewers:
            generic_reviewers = [entry for entry in reviewers if not entry.group_ids]
            if generic_reviewers:
                selected_reviewers = generic_reviewers
                bucket_label = "通用评审员"

        if selected_reviewers:
            has_explicit_count = any(
                entry.count is not None for entry in selected_reviewers
            )
            if has_explicit_count:
                _validate_reviewer_bucket(
                    selected_reviewers, reviewer_count, label=bucket_label
                )
                expanded: list[tuple[str, AgentModelConfig]] = []
                for entry in selected_reviewers:
                    repeat = entry.count if entry.count is not None else 1
                    for _ in range(repeat):
                        expanded.append((entry.name, entry.config))
                return _format_reviewer_slot_names(expanded)

            expanded = []
            for idx in range(reviewer_count):
                entry = selected_reviewers[idx % len(selected_reviewers)]
                expanded.append((entry.name, entry.config))
            return _format_reviewer_slot_names(expanded)

    primary: AgentModelConfig | None = getattr(
        config, "reply_judge_model", None
    ) or getattr(config, "agent_model", None)
    if primary is None:
        return []
    secondary: AgentModelConfig = (
        getattr(config, "reply_judge_secondary_model", None) or primary
    )
    resolved_primary = (
        primary.resolve_for_group(target_gid)
        if target_gid is not None and hasattr(primary, "resolve_for_group")
        else primary
    )
    resolved_secondary = (
        secondary.resolve_for_group(target_gid)
        if target_gid is not None and hasattr(secondary, "resolve_for_group")
        else secondary
    )

    if reviewer_count == 2:
        return [("primary", resolved_primary), ("secondary", resolved_secondary)]
    if reviewer_count == 1:
        return [("primary", resolved_primary)]
    if resolved_secondary == resolved_primary:
        return [
            (f"reviewer-{i}", resolved_primary) for i in range(1, reviewer_count + 1)
        ]
    return [
        (
            f"reviewer-{i}",
            resolved_primary if (i - 1) % 2 == 0 else resolved_secondary,
        )
        for i in range(1, reviewer_count + 1)
    ]
