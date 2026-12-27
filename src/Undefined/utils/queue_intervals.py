from __future__ import annotations

from typing import Any

from Undefined.config import Config
from Undefined.services.queue_manager import (
    QUEUE_KEY_MESSAGE_POLISH,
    QUEUE_KEY_REPLY_JUDGE,
    QUEUE_KEY_SILENT_MEMORY,
)


def _is_feature_enabled(config: Config, method_name: str, section_name: str) -> bool:
    method = getattr(config, method_name, None)
    if callable(method):
        return bool(method())
    section = getattr(config, section_name, None)
    return bool(getattr(section, "enabled", False))


def _register_interval_if_absent(
    intervals: dict[str, float],
    model_name: object,
    interval: float,
) -> None:
    name = str(model_name or "").strip()
    if name and name not in intervals:
        intervals[name] = float(interval)


def _register_group_models_if_absent(
    intervals: dict[str, float],
    model_config: Any,
) -> None:
    if model_config is None:
        return
    for entry in getattr(model_config, "group_models", None) or ():
        _register_interval_if_absent(
            intervals,
            getattr(entry, "model_name", ""),
            float(getattr(entry, "queue_interval_seconds", 0.0)),
        )


def _register_private_models_if_absent(
    intervals: dict[str, float],
    model_config: Any,
) -> None:
    if model_config is None:
        return
    for entry in getattr(model_config, "private_models", None) or ():
        _register_interval_if_absent(
            intervals,
            getattr(entry, "model_name", ""),
            float(getattr(entry, "queue_interval_seconds", 0.0)),
        )


def _register_model_and_pool_if_absent(
    intervals: dict[str, float],
    model_config: Any,
    *,
    include_private_models: bool = False,
) -> None:
    if model_config is None:
        return
    _register_interval_if_absent(
        intervals,
        getattr(model_config, "model_name", ""),
        float(getattr(model_config, "queue_interval_seconds", 0.0)),
    )
    pool = getattr(model_config, "pool", None)
    if pool and getattr(pool, "enabled", False):
        for entry in getattr(pool, "models", None) or ():
            _register_interval_if_absent(
                intervals,
                getattr(entry, "model_name", ""),
                float(getattr(entry, "queue_interval_seconds", 0.0)),
            )
    _register_group_models_if_absent(intervals, model_config)
    if include_private_models:
        _register_private_models_if_absent(intervals, model_config)


def build_model_queue_intervals(config: Config) -> dict[str, float]:
    summary_model = getattr(config, "summary_model", config.agent_model)
    pairs: list[tuple[str, float]] = [
        (config.chat_model.model_name, config.chat_model.queue_interval_seconds),
        (config.agent_model.model_name, config.agent_model.queue_interval_seconds),
        (config.vision_model.model_name, config.vision_model.queue_interval_seconds),
        (
            config.security_model.model_name,
            config.security_model.queue_interval_seconds,
        ),
        (
            config.naga_model.model_name,
            config.naga_model.queue_interval_seconds,
        ),
        (
            summary_model.model_name,
            summary_model.queue_interval_seconds,
        ),
        (config.search_model.model_name, config.search_model.queue_interval_seconds),
        (
            config.historian_model.model_name,
            config.historian_model.queue_interval_seconds,
        ),
    ]
    intervals: dict[str, float] = {}
    for model_name, interval in pairs:
        name = str(model_name).strip()
        if not name:
            continue
        intervals[name] = float(interval)

    # 注册主模型 pool 与全部 8 个基础 LLM 模型的 group_models / private_models 队列间隔
    for pool_source in (config.chat_model, config.agent_model):
        if pool_source.pool and pool_source.pool.enabled:
            for entry in pool_source.pool.models:
                _register_interval_if_absent(
                    intervals, entry.model_name, entry.queue_interval_seconds
                )
    for model_source in (
        config.chat_model,
        config.agent_model,
        config.vision_model,
        config.security_model,
        config.naga_model,
        summary_model,
        config.search_model,
        config.historian_model,
    ):
        _register_group_models_if_absent(intervals, model_source)
        _register_private_models_if_absent(intervals, model_source)

    if _is_feature_enabled(config, "reply_judge_enabled", "reply_judge"):
        reply_judge_cfg = getattr(config, "reply_judge", None)
        reply_judge_model = (
            getattr(config, "reply_judge_model", None) or config.agent_model
        )
        reply_judge_secondary_model = (
            getattr(config, "reply_judge_secondary_model", None) or reply_judge_model
        )
        silent_memory_model = (
            getattr(config, "silent_memory_model", None) or config.agent_model
        )
        rj_interval_raw = getattr(reply_judge_cfg, "queue_interval_seconds", 1.0)
        intervals[QUEUE_KEY_REPLY_JUDGE] = float(
            1.0 if rj_interval_raw is None else rj_interval_raw
        )
        sm_override = getattr(
            reply_judge_cfg, "silent_memory_queue_interval_seconds", None
        )
        sm_interval = (
            float(silent_memory_model.queue_interval_seconds)
            if sm_override is None
            else float(sm_override)
        )
        intervals[QUEUE_KEY_SILENT_MEMORY] = sm_interval

        _register_model_and_pool_if_absent(intervals, reply_judge_model)
        _register_model_and_pool_if_absent(intervals, reply_judge_secondary_model)
        for reviewer in getattr(config, "reply_judge_reviewers", None) or []:
            _register_model_and_pool_if_absent(
                intervals, getattr(reviewer, "config", None)
            )
        _register_model_and_pool_if_absent(intervals, silent_memory_model)

    if _is_feature_enabled(config, "message_polish_enabled", "message_polish"):
        message_polish_cfg = getattr(config, "message_polish", None)
        message_polish_model = (
            getattr(config, "message_polish_model", None) or config.chat_model
        )
        mp_override = getattr(message_polish_cfg, "queue_interval_seconds", None)
        mp_interval = (
            float(message_polish_model.queue_interval_seconds)
            if mp_override is None
            else float(mp_override)
        )
        intervals[QUEUE_KEY_MESSAGE_POLISH] = mp_interval
        _register_model_and_pool_if_absent(
            intervals,
            message_polish_model,
            include_private_models=True,
        )

    return intervals
