from __future__ import annotations

from Undefined.config import Config


def _is_feature_enabled(config: Config, method_name: str, section_name: str) -> bool:
    method = getattr(config, method_name, None)
    if callable(method):
        return bool(method())
    section = getattr(config, section_name, None)
    return bool(getattr(section, "enabled", False))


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
        (config.grok_model.model_name, config.grok_model.queue_interval_seconds),
        (
            config.historian_model.model_name,
            config.historian_model.queue_interval_seconds,
        ),
    ]
    if _is_feature_enabled(config, "reply_judge_enabled", "reply_judge"):
        reply_judge_model = (
            getattr(config, "reply_judge_model", None) or config.agent_model
        )
        reply_judge_secondary_model = (
            getattr(config, "reply_judge_secondary_model", None) or reply_judge_model
        )
        silent_memory_model = (
            getattr(config, "silent_memory_model", None) or config.agent_model
        )
        pairs.extend(
            (
                (
                    reply_judge_model.model_name,
                    reply_judge_model.queue_interval_seconds,
                ),
                (
                    reply_judge_secondary_model.model_name,
                    reply_judge_secondary_model.queue_interval_seconds,
                ),
                (
                    silent_memory_model.model_name,
                    silent_memory_model.queue_interval_seconds,
                ),
            )
        )
    if _is_feature_enabled(config, "message_polish_enabled", "message_polish"):
        message_polish_model = (
            getattr(config, "message_polish_model", None) or config.chat_model
        )
        pairs.append(
            (
                message_polish_model.model_name,
                message_polish_model.queue_interval_seconds,
            )
        )
    intervals: dict[str, float] = {}
    for model_name, interval in pairs:
        name = str(model_name).strip()
        if not name:
            continue
        intervals[name] = float(interval)

    # 注册 pool 中模型的队列间隔
    for pool_source in (config.chat_model, config.agent_model):
        if pool_source.pool and pool_source.pool.enabled:
            for entry in pool_source.pool.models:
                name = entry.model_name.strip()
                if name and name not in intervals:
                    intervals[name] = float(entry.queue_interval_seconds)

    return intervals
