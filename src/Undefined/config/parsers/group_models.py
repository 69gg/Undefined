"""Per-group full-parameter LLM model override parser."""

from __future__ import annotations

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
    _normalize_queue_interval,
)
from ..models import (
    AgentModelConfig,
    ChatModelConfig,
    GrokModelConfig,
    GroupModelEntry,
    SecurityModelConfig,
    VisionModelConfig,
)
from ..resolvers import _resolve_reasoning_effort

LLMModelConfig = (
    ChatModelConfig
    | VisionModelConfig
    | SecurityModelConfig
    | AgentModelConfig
    | GrokModelConfig
)


def _clone_group_models(entries: Sequence[GroupModelEntry]) -> list[GroupModelEntry]:
    """深拷贝 GroupModelEntry 列表，避免共享可变 request_params。"""
    return [
        replace(
            entry,
            group_ids=tuple(entry.group_ids),
            request_params=merge_request_params(entry.request_params),
        )
        for entry in entries
    ]


def parse_strict_group_ids(
    raw: Any,
    field_label: str,
    *,
    allow_empty: bool,
) -> tuple[int, ...]:
    """严格解析正整数群号列表，拒绝 bool、非整数及 <= 0 的非法值。"""
    if raw is None:
        if allow_empty:
            return ()
        raise ValueError(f"{field_label} 必须包含至少一个有效的正整数群号")

    raw_items: list[Any]
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            if allow_empty:
                return ()
            raise ValueError(f"{field_label} 必须包含至少一个有效的正整数群号")
        raw_items = [part.strip() for part in text.split(",")]
    elif isinstance(raw, (list, tuple, set)):
        raw_items = list(raw)
    else:
        raise ValueError(
            f"{field_label} 必须是正整数群号列表或逗号分隔字符串，"
            f"当前类型: {type(raw).__name__}"
        )

    parsed_group_ids: list[int] = []
    seen_in_entry: set[int] = set()
    for elem in raw_items:
        if isinstance(elem, bool):
            raise ValueError(
                f"{field_label} 必须为正整数群号，发现非法布尔值: {elem!r}"
            )
        if isinstance(elem, int):
            gid = elem
        elif isinstance(elem, str):
            part = elem.strip()
            if not part:
                raise ValueError(f"{field_label} 包含空白群号项: {raw!r}")
            try:
                gid = int(part)
            except ValueError as exc:
                raise ValueError(
                    f"{field_label} 包含无法解析的非整数群号: {elem!r}"
                ) from exc
        else:
            raise ValueError(f"{field_label} 包含非法群号值: {elem!r}")

        if gid <= 0:
            raise ValueError(f"{field_label} 必须为正整数群号，发现非法值: {elem!r}")
        if gid not in seen_in_entry:
            parsed_group_ids.append(gid)
            seen_in_entry.add(gid)

    if not parsed_group_ids and not allow_empty:
        raise ValueError(f"{field_label} 必须包含至少一个有效的正整数群号")
    return tuple(parsed_group_ids)


def _parse_group_models(
    data: dict[str, Any],
    model_section: str,
    primary_config: LLMModelConfig,
) -> list[GroupModelEntry] | None:
    """解析 ``[[models.<model_section>.group_models]]``。

    - 未出现 ``group_models`` 键时返回 ``None``（方便回退模型决定是否继承上游）。
    - 显式设为 ``[]`` 时返回空列表 ``[]``（表示清空，不继承上游）。
    - 同一个 ``group_id`` 在多条条目中重复出现，或某条缺少有效正整数 ``group_ids`` 时，
      直接抛出 ``ValueError``（Fail-Fast）。
    """
    models_raw = data.get("models", {})
    section_raw = (
        models_raw.get(model_section, {}) if isinstance(models_raw, dict) else {}
    )
    if not isinstance(section_raw, dict) or "group_models" not in section_raw:
        return None

    raw_group_models = section_raw.get("group_models")
    if raw_group_models is None:
        return []
    if not isinstance(raw_group_models, list):
        raise ValueError(
            f"models.{model_section}.group_models 必须是表数组（list），"
            f"当前类型: {type(raw_group_models).__name__}"
        )
    if not raw_group_models:
        return []

    entries: list[GroupModelEntry] = []
    seen_groups: dict[int, int] = {}
    for idx, item in enumerate(raw_group_models):
        if not isinstance(item, dict):
            raise ValueError(
                f"models.{model_section}.group_models[{idx}] 必须是表（dict），"
                f"当前类型: {type(item).__name__}"
            )
        parsed_group_ids = parse_strict_group_ids(
            item.get("group_ids"),
            f"models.{model_section}.group_models[{idx}].group_ids",
            allow_empty=False,
        )
        for gid in parsed_group_ids:
            if gid in seen_groups:
                raise ValueError(
                    f"models.{model_section}.group_models 中群号 {gid} 重复配置"
                    f"（条目 {seen_groups[gid]} 与条目 {idx} 冲突）"
                )
            seen_groups[gid] = idx

        queue_interval_seconds = _normalize_queue_interval(
            _coerce_float(
                item.get("queue_interval_seconds"),
                primary_config.queue_interval_seconds,
            )
        )
        entries.append(
            GroupModelEntry(
                group_ids=parsed_group_ids,
                api_url=_coerce_str(item.get("api_url"), primary_config.api_url),
                api_key=_coerce_str(item.get("api_key"), primary_config.api_key),
                model_name=_coerce_str(
                    item.get("model_name"), primary_config.model_name
                ),
                max_tokens=_coerce_int(
                    item.get("max_tokens"), primary_config.max_tokens
                ),
                use_proxy=_coerce_bool(item.get("use_proxy"), primary_config.use_proxy),
                context_window_tokens=_coerce_int(
                    item.get("context_window_tokens"),
                    primary_config.context_window_tokens,
                ),
                queue_interval_seconds=queue_interval_seconds,
                api_mode=normalize_api_mode(
                    item.get("api_mode"),
                    primary_config.api_mode,
                ),
                thinking_param_enabled=_coerce_bool(
                    item.get("thinking_param_enabled"),
                    primary_config.thinking_param_enabled,
                ),
                thinking_enabled=_coerce_bool(
                    item.get("thinking_enabled"),
                    primary_config.thinking_enabled,
                ),
                thinking_budget_tokens=_coerce_int(
                    item.get("thinking_budget_tokens"),
                    primary_config.thinking_budget_tokens,
                ),
                thinking_include_budget=_coerce_bool(
                    item.get("thinking_include_budget"),
                    primary_config.thinking_include_budget,
                ),
                thinking_tool_call_compat=_coerce_bool(
                    item.get("thinking_tool_call_compat"),
                    primary_config.thinking_tool_call_compat,
                ),
                reasoning_content_replay=_coerce_bool(
                    item.get("reasoning_content_replay"),
                    primary_config.reasoning_content_replay,
                ),
                system_prompt_as_user=_coerce_bool(
                    item.get("system_prompt_as_user"),
                    primary_config.system_prompt_as_user,
                ),
                responses_tool_choice_compat=_coerce_bool(
                    item.get("responses_tool_choice_compat"),
                    primary_config.responses_tool_choice_compat,
                ),
                responses_force_stateless_replay=_coerce_bool(
                    item.get("responses_force_stateless_replay"),
                    primary_config.responses_force_stateless_replay,
                ),
                prompt_cache_enabled=_coerce_bool(
                    item.get("prompt_cache_enabled"),
                    primary_config.prompt_cache_enabled,
                ),
                reasoning_enabled=_coerce_bool(
                    item.get("reasoning_enabled"),
                    primary_config.reasoning_enabled,
                ),
                reasoning_effort=_resolve_reasoning_effort(
                    item.get("reasoning_effort"),
                    primary_config.reasoning_effort,
                ),
                stream_enabled=_coerce_bool(
                    item.get("stream_enabled"),
                    primary_config.stream_enabled,
                ),
                request_params=merge_request_params(
                    primary_config.request_params,
                    item.get("request_params"),
                ),
            )
        )

    return entries
