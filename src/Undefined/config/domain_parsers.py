"""Domain configuration parsers (cognitive, memes, API, naga)."""

from __future__ import annotations

import logging
import math
from copy import deepcopy
from dataclasses import fields
from typing import Any

from .access_policy import normalize_access_mode
from .coercers import (
    _coerce_bool,
    _coerce_float,
    _coerce_int,
    _coerce_str,
    _coerce_int_list,
    _coerce_str_list,
    _get_value,
    _normalize_queue_interval,
)
from .models import (
    APIConfig,
    AutomationsConfig,
    CognitiveConfig,
    HISTORIAN_MIN_POLL_INTERVAL_SECONDS,
    MemeConfig,
    MessageBatcherConfig,
    MessagePolishConfig,
    NagaConfig,
    PROMPT_FILE_INCLUDE_SLOTS,
    PromptSystemInfoConfig,
    RenderCacheConfig,
    ReplyJudgeConfig,
    WeixinConfig,
)

DEFAULT_API_HOST = "127.0.0.1"
DEFAULT_API_PORT = 8788
DEFAULT_API_AUTH_KEY = "changeme"

logger = logging.getLogger(__name__)


def _parse_cognitive_config(data: dict[str, Any]) -> CognitiveConfig:
    cog = data.get("cognitive", {})
    vs = cog.get("vector_store", {}) if isinstance(cog, dict) else {}
    q = cog.get("query", {}) if isinstance(cog, dict) else {}
    hist = cog.get("historian", {}) if isinstance(cog, dict) else {}
    prof = cog.get("profile", {}) if isinstance(cog, dict) else {}
    que = cog.get("queue", {}) if isinstance(cog, dict) else {}
    return CognitiveConfig(
        enabled=_coerce_bool(
            cog.get("enabled") if isinstance(cog, dict) else None, True
        ),
        bot_name=_coerce_str(
            cog.get("bot_name") if isinstance(cog, dict) else None,
            "Undefined",
        ),
        vector_store_path=_coerce_str(
            vs.get("path") if isinstance(vs, dict) else None,
            "data/cognitive/chromadb",
        ),
        vector_store_scheduler_foreground_burst=max(
            1,
            _coerce_int(
                (
                    vs.get("scheduler_foreground_burst")
                    if isinstance(vs, dict)
                    else None
                ),
                8,
            ),
        ),
        queue_path=_coerce_str(
            que.get("path") if isinstance(que, dict) else None,
            "data/cognitive/queues",
        ),
        profiles_path=_coerce_str(
            prof.get("path") if isinstance(prof, dict) else None,
            "data/cognitive/profiles",
        ),
        auto_top_k=_coerce_int(q.get("auto_top_k") if isinstance(q, dict) else None, 3),
        auto_scope_candidate_multiplier=_coerce_int(
            q.get("auto_scope_candidate_multiplier") if isinstance(q, dict) else None,
            2,
        ),
        auto_current_group_boost=_coerce_float(
            q.get("auto_current_group_boost") if isinstance(q, dict) else None,
            1.15,
        ),
        auto_current_private_boost=_coerce_float(
            q.get("auto_current_private_boost") if isinstance(q, dict) else None,
            1.25,
        ),
        enable_rerank=_coerce_bool(
            q.get("enable_rerank") if isinstance(q, dict) else None, True
        ),
        recent_end_summaries_inject_k=_coerce_int(
            q.get("recent_end_summaries_inject_k") if isinstance(q, dict) else None,
            30,
        ),
        time_decay_enabled=_coerce_bool(
            q.get("time_decay_enabled") if isinstance(q, dict) else None, True
        ),
        time_decay_half_life_days_auto=_coerce_float(
            q.get("time_decay_half_life_days_auto") if isinstance(q, dict) else None,
            14.0,
        ),
        time_decay_half_life_days_tool=_coerce_float(
            q.get("time_decay_half_life_days_tool") if isinstance(q, dict) else None,
            60.0,
        ),
        time_decay_boost=_coerce_float(
            q.get("time_decay_boost") if isinstance(q, dict) else None, 0.2
        ),
        time_decay_min_similarity=_coerce_float(
            q.get("time_decay_min_similarity") if isinstance(q, dict) else None,
            0.35,
        ),
        tool_default_top_k=_coerce_int(
            q.get("tool_default_top_k") if isinstance(q, dict) else None, 12
        ),
        profile_top_k=_coerce_int(
            q.get("profile_top_k") if isinstance(q, dict) else None, 8
        ),
        rerank_candidate_multiplier=_coerce_int(
            q.get("rerank_candidate_multiplier") if isinstance(q, dict) else None, 3
        ),
        historian_recent_messages_inject_k=_coerce_int(
            hist.get("recent_messages_inject_k") if isinstance(hist, dict) else None,
            12,
        ),
        historian_recent_message_line_max_len=_coerce_int(
            hist.get("recent_message_line_max_len") if isinstance(hist, dict) else None,
            240,
        ),
        historian_source_message_max_len=_coerce_int(
            hist.get("source_message_max_len") if isinstance(hist, dict) else None,
            800,
        ),
        historian_max_concurrency=max(
            1,
            _coerce_int(
                hist.get("max_concurrency") if isinstance(hist, dict) else None,
                4,
            ),
        ),
        poll_interval_seconds=max(
            HISTORIAN_MIN_POLL_INTERVAL_SECONDS,
            _coerce_float(
                hist.get("poll_interval_seconds") if isinstance(hist, dict) else None,
                1.0,
            ),
        ),
        stale_job_timeout_seconds=_coerce_float(
            hist.get("stale_job_timeout_seconds") if isinstance(hist, dict) else None,
            300.0,
        ),
        profile_revision_keep=_coerce_int(
            prof.get("revision_keep") if isinstance(prof, dict) else None, 5
        ),
        failed_max_age_days=_coerce_int(
            que.get("failed_max_age_days") if isinstance(que, dict) else None, 30
        ),
        failed_max_files=_coerce_int(
            que.get("failed_max_files") if isinstance(que, dict) else None, 500
        ),
        failed_cleanup_interval=_coerce_int(
            que.get("failed_cleanup_interval") if isinstance(que, dict) else None,
            100,
        ),
        job_max_retries=_coerce_int(
            que.get("job_max_retries") if isinstance(que, dict) else None, 3
        ),
    )


def _parse_memes_config(data: dict[str, Any]) -> MemeConfig:
    section_raw = data.get("memes", {})
    section = section_raw if isinstance(section_raw, dict) else {}
    return MemeConfig(
        enabled=_coerce_bool(section.get("enabled"), True),
        query_default_mode=_coerce_str(section.get("query_default_mode"), "hybrid"),
        max_source_image_bytes=max(
            1,
            _coerce_int(section.get("max_source_image_bytes"), 500 * 1024),
        ),
        blob_dir=_coerce_str(section.get("blob_dir"), "data/memes/blobs"),
        preview_dir=_coerce_str(section.get("preview_dir"), "data/memes/previews"),
        db_path=_coerce_str(section.get("db_path"), "data/memes/memes.sqlite3"),
        vector_store_path=_coerce_str(
            section.get("vector_store_path"), "data/memes/chromadb"
        ),
        queue_path=_coerce_str(section.get("queue_path"), "data/memes/queues"),
        max_items=max(1, _coerce_int(section.get("max_items"), 10000)),
        max_total_bytes=max(
            1,
            _coerce_int(section.get("max_total_bytes"), 5 * 1024 * 1024 * 1024),
        ),
        allow_gif=_coerce_bool(section.get("allow_gif"), True),
        auto_ingest_group=_coerce_bool(section.get("auto_ingest_group"), True),
        auto_ingest_private=_coerce_bool(section.get("auto_ingest_private"), True),
        keyword_top_k=max(1, _coerce_int(section.get("keyword_top_k"), 30)),
        semantic_top_k=max(1, _coerce_int(section.get("semantic_top_k"), 30)),
        rerank_top_k=max(1, _coerce_int(section.get("rerank_top_k"), 20)),
        worker_max_concurrency=max(
            1, _coerce_int(section.get("worker_max_concurrency"), 4)
        ),
        gif_analysis_mode=_coerce_str(section.get("gif_analysis_mode"), "grid"),
        gif_analysis_frames=max(1, _coerce_int(section.get("gif_analysis_frames"), 6)),
    )


_VALID_BATCHER_STRATEGIES: set[str] = {"extend", "fixed"}


def _parse_message_batcher_config(data: dict[str, Any]) -> MessageBatcherConfig:
    section_raw = data.get("message_batcher", {})
    section = section_raw if isinstance(section_raw, dict) else {}
    strategy = _coerce_str(section.get("strategy"), "extend").strip().lower()
    if strategy not in _VALID_BATCHER_STRATEGIES:
        strategy = "extend"
    window_seconds = _coerce_float(section.get("window_seconds"), 5.0)
    if window_seconds < 0:
        window_seconds = 0.0
    max_window_seconds = _coerce_float(section.get("max_window_seconds"), 30.0)
    if max_window_seconds < 0:
        max_window_seconds = 0.0
    if 0 < max_window_seconds < window_seconds:
        max_window_seconds = window_seconds
    max_messages = _coerce_int(section.get("max_messages_per_batch"), 0)
    if max_messages < 0:
        max_messages = 0
    pre_send_seconds = _coerce_float(section.get("pre_send_seconds"), 0.0)
    if pre_send_seconds < 0:
        pre_send_seconds = 0.0
    # pre_send 必须严格小于 window 才有意义；不满足则直接关闭投机
    if pre_send_seconds >= window_seconds:
        pre_send_seconds = 0.0
    return MessageBatcherConfig(
        enabled=_coerce_bool(section.get("enabled"), True),
        window_seconds=window_seconds,
        strategy=strategy,
        max_window_seconds=max_window_seconds,
        max_messages_per_batch=max_messages,
        group_enabled=_coerce_bool(section.get("group_enabled"), True),
        private_enabled=_coerce_bool(section.get("private_enabled"), True),
        flush_on_command=_coerce_bool(section.get("flush_on_command"), False),
        pre_send_seconds=pre_send_seconds,
        allow_cancel_after_send=_coerce_bool(
            section.get("allow_cancel_after_send"), False
        ),
    )


def _parse_automations_config(data: dict[str, Any]) -> AutomationsConfig:
    section_raw = data.get("automations", {})
    section = section_raw if isinstance(section_raw, dict) else {}
    max_nodes = max(1, _coerce_int(section.get("max_nodes"), 30))
    max_concurrent = max(1, _coerce_int(section.get("max_concurrent"), 16))
    node_timeout = max(1.0, _coerce_float(section.get("node_timeout_seconds"), 600.0))
    workflow_timeout = max(
        node_timeout, _coerce_float(section.get("workflow_timeout_seconds"), 1200.0)
    )
    blank_iters = max(1, _coerce_int(section.get("blank_llm_max_iterations"), 100))
    loop_iters = max(1, _coerce_int(section.get("loop_max_iterations"), 25))
    cooldown = max(0, _coerce_int(section.get("default_cooldown_seconds"), 0))
    return AutomationsConfig(
        enabled=_coerce_bool(section.get("enabled"), True),
        max_nodes=max_nodes,
        max_concurrent=max_concurrent,
        node_timeout_seconds=node_timeout,
        workflow_timeout_seconds=workflow_timeout,
        blank_llm_max_iterations=blank_iters,
        loop_max_iterations=loop_iters,
        default_cooldown_seconds=cooldown,
    )


def _parse_strict_positive_int(value: Any, default: int, *, field_name: str) -> int:
    if value is None:
        return default
    if isinstance(value, bool):
        raise ValueError(f"{field_name} 不能是布尔值，当前值: {value!r}")
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = int(value.strip())
        except ValueError as exc:
            raise ValueError(
                f"{field_name} 必须是 >= 1 的整数，当前值: {value!r}"
            ) from exc
    else:
        raise ValueError(f"{field_name} 必须是 >= 1 的整数，当前值: {value!r}")
    if parsed <= 0:
        raise ValueError(f"{field_name} 必须是 >= 1 的整数，当前值: {value!r}")
    return parsed


def _parse_strict_percent(value: Any, default: float, *, field_name: str) -> float:
    if value is None:
        return default
    if isinstance(value, bool):
        raise ValueError(f"{field_name} 不能是布尔值，当前值: {value!r}")
    if isinstance(value, (int, float)):
        parsed = float(value)
    elif isinstance(value, str):
        try:
            parsed = float(value.strip())
        except ValueError as exc:
            raise ValueError(
                f"{field_name} 必须是 (0, 100] 范围内的有限数值，当前值: {value!r}"
            ) from exc
    else:
        raise ValueError(
            f"{field_name} 必须是 (0, 100] 范围内的有限数值，当前值: {value!r}"
        )
    if not math.isfinite(parsed) or not (0.0 < parsed <= 100.0):
        raise ValueError(
            f"{field_name} 必须是 (0, 100] 范围内的有限数值，当前值: {value!r}"
        )
    return parsed


def _parse_optional_queue_interval(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, str) and not value.strip():
        return None
    return _normalize_queue_interval(_coerce_float(value, 0.0))


def _parse_reply_judge_config(data: dict[str, Any]) -> ReplyJudgeConfig:
    enabled = _coerce_bool(
        _get_value(data, ("reply_judge", "enabled"), "REPLY_JUDGE_ENABLED"), False
    )
    mode = normalize_access_mode(
        _get_value(data, ("reply_judge", "mode"), "REPLY_JUDGE_MODE"),
        field_name="reply_judge.mode",
    )
    allowed_group_ids = _coerce_int_list(
        _get_value(
            data,
            ("reply_judge", "allowed_group_ids"),
            "REPLY_JUDGE_ALLOWED_GROUP_IDS",
        )
    )
    blocked_group_ids = _coerce_int_list(
        _get_value(
            data,
            ("reply_judge", "blocked_group_ids"),
            "REPLY_JUDGE_BLOCKED_GROUP_IDS",
        )
    )
    reviewer_count = _parse_strict_positive_int(
        _get_value(
            data,
            ("reply_judge", "reviewer_count"),
            "REPLY_JUDGE_REVIEWER_COUNT",
        ),
        2,
        field_name="reply_judge.reviewer_count",
    )
    silence_pass_percent = _parse_strict_percent(
        _get_value(
            data,
            ("reply_judge", "silence_pass_percent"),
            "REPLY_JUDGE_SILENCE_PASS_PERCENT",
        ),
        100.0,
        field_name="reply_judge.silence_pass_percent",
    )
    queue_interval_seconds = _normalize_queue_interval(
        _coerce_float(
            _get_value(
                data,
                ("reply_judge", "queue_interval_seconds"),
                "REPLY_JUDGE_QUEUE_INTERVAL",
            ),
            1.0,
        )
    )
    timeout_seconds = max(
        1.0,
        _coerce_float(
            _get_value(
                data,
                ("reply_judge", "timeout_seconds"),
                "REPLY_JUDGE_TIMEOUT_SECONDS",
            ),
            30.0,
        ),
    )
    max_tool_iterations = max(
        0,
        _coerce_int(
            _get_value(
                data,
                ("reply_judge", "max_tool_iterations"),
                "REPLY_JUDGE_MAX_TOOL_ITERATIONS",
            ),
            2,
        ),
    )
    recent_messages_limit = max(
        0,
        _coerce_int(
            _get_value(
                data,
                ("reply_judge", "recent_messages_limit"),
                "REPLY_JUDGE_RECENT_MESSAGES_LIMIT",
            ),
            12,
        ),
    )
    silent_memory_queue_interval_seconds = _parse_optional_queue_interval(
        _get_value(
            data,
            ("reply_judge", "silent_memory_queue_interval_seconds"),
            "REPLY_JUDGE_SILENT_MEMORY_QUEUE_INTERVAL",
        )
    )
    silent_memory_timeout_seconds = max(
        1.0,
        _coerce_float(
            _get_value(
                data,
                ("reply_judge", "silent_memory_timeout_seconds"),
                "REPLY_JUDGE_SILENT_MEMORY_TIMEOUT_SECONDS",
            ),
            45.0,
        ),
    )
    silent_memory_max_tool_iterations = max(
        0,
        _coerce_int(
            _get_value(
                data,
                ("reply_judge", "silent_memory_max_tool_iterations"),
                "REPLY_JUDGE_SILENT_MEMORY_MAX_TOOL_ITERATIONS",
            ),
            3,
        ),
    )
    return ReplyJudgeConfig(
        enabled=enabled,
        mode=mode,
        allowed_group_ids=allowed_group_ids,
        blocked_group_ids=blocked_group_ids,
        reviewer_count=reviewer_count,
        silence_pass_percent=silence_pass_percent,
        queue_interval_seconds=queue_interval_seconds,
        timeout_seconds=timeout_seconds,
        max_tool_iterations=max_tool_iterations,
        recent_messages_limit=recent_messages_limit,
        silent_memory_queue_interval_seconds=silent_memory_queue_interval_seconds,
        silent_memory_timeout_seconds=silent_memory_timeout_seconds,
        silent_memory_max_tool_iterations=silent_memory_max_tool_iterations,
    )


def _parse_message_polish_config(data: dict[str, Any]) -> MessagePolishConfig:
    enabled = _coerce_bool(
        _get_value(data, ("message_polish", "enabled"), "MESSAGE_POLISH_ENABLED"),
        False,
    )
    mode = normalize_access_mode(
        _get_value(data, ("message_polish", "mode"), "MESSAGE_POLISH_MODE"),
        field_name="message_polish.mode",
    )
    allowed_group_ids = _coerce_int_list(
        _get_value(
            data,
            ("message_polish", "allowed_group_ids"),
            "MESSAGE_POLISH_ALLOWED_GROUP_IDS",
        )
    )
    blocked_group_ids = _coerce_int_list(
        _get_value(
            data,
            ("message_polish", "blocked_group_ids"),
            "MESSAGE_POLISH_BLOCKED_GROUP_IDS",
        )
    )
    allowed_private_ids = _coerce_int_list(
        _get_value(
            data,
            ("message_polish", "allowed_private_ids"),
            "MESSAGE_POLISH_ALLOWED_PRIVATE_IDS",
        )
    )
    blocked_private_ids = _coerce_int_list(
        _get_value(
            data,
            ("message_polish", "blocked_private_ids"),
            "MESSAGE_POLISH_BLOCKED_PRIVATE_IDS",
        )
    )
    queue_interval_seconds = _parse_optional_queue_interval(
        _get_value(
            data,
            ("message_polish", "queue_interval_seconds"),
            "MESSAGE_POLISH_QUEUE_INTERVAL",
        )
    )
    timeout_seconds = max(
        1.0,
        _coerce_float(
            _get_value(
                data,
                ("message_polish", "timeout_seconds"),
                "MESSAGE_POLISH_TIMEOUT_SECONDS",
            ),
            30.0,
        ),
    )
    max_tool_iterations = max(
        0,
        _coerce_int(
            _get_value(
                data,
                ("message_polish", "max_tool_iterations"),
                "MESSAGE_POLISH_MAX_TOOL_ITERATIONS",
            ),
            2,
        ),
    )
    recent_messages_limit = max(
        0,
        _coerce_int(
            _get_value(
                data,
                ("message_polish", "recent_messages_limit"),
                "MESSAGE_POLISH_RECENT_MESSAGES_LIMIT",
            ),
            8,
        ),
    )
    return MessagePolishConfig(
        enabled=enabled,
        mode=mode,
        allowed_group_ids=allowed_group_ids,
        blocked_group_ids=blocked_group_ids,
        allowed_private_ids=allowed_private_ids,
        blocked_private_ids=blocked_private_ids,
        queue_interval_seconds=queue_interval_seconds,
        timeout_seconds=timeout_seconds,
        max_tool_iterations=max_tool_iterations,
        recent_messages_limit=recent_messages_limit,
    )


def _parse_prompt_system_info_config(data: dict[str, Any]) -> PromptSystemInfoConfig:
    prompt_raw = data.get("prompt", {})
    prompt_section = prompt_raw if isinstance(prompt_raw, dict) else {}
    system_info_raw = prompt_section.get("system_info", {})
    section = system_info_raw if isinstance(system_info_raw, dict) else {}

    return PromptSystemInfoConfig(
        enabled=_coerce_bool(section.get("enabled"), False),
        show_os=_coerce_bool(section.get("show_os"), True),
        show_runtime=_coerce_bool(section.get("show_runtime"), True),
        show_host=_coerce_bool(section.get("show_host"), True),
        show_cpu=_coerce_bool(section.get("show_cpu"), True),
        show_cpu_usage=_coerce_bool(section.get("show_cpu_usage"), True),
        show_memory=_coerce_bool(section.get("show_memory"), True),
        show_swap=_coerce_bool(section.get("show_swap"), True),
        show_disks=_coerce_bool(section.get("show_disks"), True),
        show_network=_coerce_bool(section.get("show_network"), True),
        show_process=_coerce_bool(section.get("show_process"), True),
        show_uptime=_coerce_bool(section.get("show_uptime"), True),
    )


def _parse_prompt_file_includes(data: dict[str, Any]) -> dict[str, str]:
    """解析主 Prompt 中固定插槽与本地 UTF-8 文件的一对一映射。"""
    prompt_raw = data.get("prompt", {})
    prompt_section = prompt_raw if isinstance(prompt_raw, dict) else {}
    includes_raw = prompt_section.get("file_includes", {})
    if "file_includes" in prompt_section and not isinstance(includes_raw, dict):
        logger.warning(
            "[配置] prompt.file_includes 必须是表，实际类型=%s，已忽略",
            type(includes_raw).__name__,
        )
    section = includes_raw if isinstance(includes_raw, dict) else {}

    includes: dict[str, str] = {}
    for slot in PROMPT_FILE_INCLUDE_SLOTS:
        raw_path = section.get(slot)
        if raw_path is None:
            continue
        if not isinstance(raw_path, str):
            logger.warning(
                "[配置] prompt.file_includes.%s 必须是字符串路径，已忽略",
                slot,
            )
            continue
        path = raw_path.strip()
        if path:
            includes[slot] = path

    unknown_slots = sorted(set(section) - set(PROMPT_FILE_INCLUDE_SLOTS))
    if unknown_slots:
        logger.warning(
            "[配置] 未知的 Prompt 文件插槽已忽略: %s",
            ", ".join(str(slot) for slot in unknown_slots),
        )
    return includes


def _parse_render_cache_config(data: dict[str, Any]) -> RenderCacheConfig:
    """解析 ``[render.cache]`` 段，落到 :class:`RenderCacheConfig`。

    所有上限会做下界保护（>=1 / >=0.0），避免负值导致驱逐失控。
    """
    render_raw = data.get("render", {})
    render_section = render_raw if isinstance(render_raw, dict) else {}
    cache_raw = render_section.get("cache", {})
    cache_section = cache_raw if isinstance(cache_raw, dict) else {}

    enabled = _coerce_bool(cache_section.get("enabled"), True)
    max_entries = max(1, _coerce_int(cache_section.get("max_entries"), 50))
    max_size_mb = max(1, _coerce_int(cache_section.get("max_size_mb"), 50))
    flush_interval = max(
        0.0,
        _coerce_float(cache_section.get("flush_interval_seconds"), 2.0),
    )
    return RenderCacheConfig(
        enabled=enabled,
        max_entries=max_entries,
        max_size_mb=max_size_mb,
        flush_interval_seconds=flush_interval,
    )


def _parse_api_config(data: dict[str, Any]) -> APIConfig:
    section_raw = data.get("api", {})
    section = section_raw if isinstance(section_raw, dict) else {}

    enabled = _coerce_bool(section.get("enabled"), True)
    host = _coerce_str(section.get("host"), DEFAULT_API_HOST)
    port = _coerce_int(section.get("port"), DEFAULT_API_PORT)
    if port <= 0 or port > 65535:
        port = DEFAULT_API_PORT

    auth_key = _coerce_str(section.get("auth_key"), DEFAULT_API_AUTH_KEY)
    if not auth_key:
        auth_key = DEFAULT_API_AUTH_KEY

    openapi_enabled = _coerce_bool(section.get("openapi_enabled"), True)

    tool_invoke_enabled = _coerce_bool(section.get("tool_invoke_enabled"), False)
    tool_invoke_expose = _coerce_str(
        section.get("tool_invoke_expose"), "tools+toolsets"
    )
    valid_expose = {"tools", "toolsets", "tools+toolsets", "agents", "all"}
    if tool_invoke_expose not in valid_expose:
        tool_invoke_expose = "tools+toolsets"
    tool_invoke_allowlist = _coerce_str_list(section.get("tool_invoke_allowlist"))
    tool_invoke_denylist = _coerce_str_list(section.get("tool_invoke_denylist"))
    tool_invoke_timeout = _coerce_int(section.get("tool_invoke_timeout"), 120)
    if tool_invoke_timeout <= 0:
        tool_invoke_timeout = 120
    tool_invoke_callback_timeout = _coerce_int(
        section.get("tool_invoke_callback_timeout"), 10
    )
    if tool_invoke_callback_timeout <= 0:
        tool_invoke_callback_timeout = 10
    tool_invoke_callback_use_proxy = _coerce_bool(
        _get_value(
            data,
            ("api", "tool_invoke_callback_use_proxy"),
            "API_TOOL_INVOKE_CALLBACK_USE_PROXY",
        ),
        False,
    )

    return APIConfig(
        enabled=enabled,
        host=host,
        port=port,
        auth_key=auth_key,
        openapi_enabled=openapi_enabled,
        tool_invoke_enabled=tool_invoke_enabled,
        tool_invoke_expose=tool_invoke_expose,
        tool_invoke_allowlist=tool_invoke_allowlist,
        tool_invoke_denylist=tool_invoke_denylist,
        tool_invoke_timeout=tool_invoke_timeout,
        tool_invoke_callback_timeout=tool_invoke_callback_timeout,
        tool_invoke_callback_use_proxy=tool_invoke_callback_use_proxy,
    )


def _parse_weixin_config(data: dict[str, Any]) -> WeixinConfig:
    section_raw = data.get("weixin", {})
    section = section_raw if isinstance(section_raw, dict) else {}
    return WeixinConfig(
        enabled=_coerce_bool(section.get("enabled"), False),
        state_dir=_coerce_str(section.get("state_dir"), "data/weixin"),
        long_poll_timeout_seconds=max(
            1.0, _coerce_float(section.get("long_poll_timeout_seconds"), 35.0)
        ),
        stale_token_pause_seconds=max(
            1.0, _coerce_float(section.get("stale_token_pause_seconds"), 3600.0)
        ),
        retry_delay_seconds=max(
            0.1, _coerce_float(section.get("retry_delay_seconds"), 2.0)
        ),
        failure_backoff_seconds=max(
            0.1, _coerce_float(section.get("failure_backoff_seconds"), 30.0)
        ),
        failures_before_backoff=max(
            1, _coerce_int(section.get("failures_before_backoff"), 3)
        ),
        media_max_size_mb=max(1, _coerce_int(section.get("media_max_size_mb"), 100)),
        media_upload_attempts=max(
            1, min(10, _coerce_int(section.get("media_upload_attempts"), 3))
        ),
        media_upload_concurrency=max(
            1, min(8, _coerce_int(section.get("media_upload_concurrency"), 3))
        ),
        multi_item_messages_enabled=_coerce_bool(
            section.get("multi_item_messages_enabled"), True
        ),
        multi_item_max_items=max(
            1, min(20, _coerce_int(section.get("multi_item_max_items"), 10))
        ),
        login_session_ttl_seconds=max(
            30.0, _coerce_float(section.get("login_session_ttl_seconds"), 300.0)
        ),
        privileged_confirmation_ttl_seconds=max(
            30.0,
            _coerce_float(section.get("privileged_confirmation_ttl_seconds"), 300.0),
        ),
        pending_max_records=max(
            1, _coerce_int(section.get("pending_max_records"), 100)
        ),
        audit_max_records=max(1, _coerce_int(section.get("audit_max_records"), 1000)),
    )


def _parse_naga_config(data: dict[str, Any]) -> NagaConfig:
    section_raw = data.get("naga", {})
    section = section_raw if isinstance(section_raw, dict) else {}

    enabled = _coerce_bool(section.get("enabled"), False)
    api_url = _coerce_str(section.get("api_url"), "")
    api_key = _coerce_str(section.get("api_key"), "")
    use_proxy = _coerce_bool(
        _get_value(data, ("naga", "use_proxy"), "NAGA_USE_PROXY"), False
    )
    moderation_enabled = _coerce_bool(section.get("moderation_enabled"), True)

    # 会话级名单：新字段 + 旧 allowed_groups 兼容
    allowed_group_ids = set(_coerce_int_list(section.get("allowed_group_ids")))
    blocked_group_ids = set(_coerce_int_list(section.get("blocked_group_ids")))
    allowed_private_ids = set(_coerce_int_list(section.get("allowed_private_ids")))
    blocked_private_ids = set(_coerce_int_list(section.get("blocked_private_ids")))

    has_legacy_allowed_groups = "allowed_groups" in section
    if has_legacy_allowed_groups:
        legacy_groups = set(_coerce_int_list(section.get("allowed_groups")))
        allowed_group_ids |= legacy_groups
        logger.warning(
            "配置项 naga.allowed_groups 已弃用，请改用 naga.mode + "
            "naga.allowed_group_ids / blocked_group_ids / "
            "allowed_private_ids / blocked_private_ids"
        )

    mode_raw = section.get("mode")
    mode_explicit = mode_raw is not None
    if mode_explicit:
        mode = _coerce_str(mode_raw, "off").strip().lower()
        if mode not in {"off", "blacklist", "allowlist"}:
            logger.warning(
                "无效的 naga.mode=%r，已回退为 off（允许值: off/blacklist/allowlist）",
                mode_raw,
            )
            mode = "off"
    elif has_legacy_allowed_groups:
        # 旧配置只有 allowed_groups：保持「仅名单内群」语义
        mode = "allowlist"
    else:
        mode = "off"

    return NagaConfig(
        enabled=enabled,
        api_url=api_url,
        api_key=api_key,
        use_proxy=use_proxy,
        moderation_enabled=moderation_enabled,
        mode=mode,
        allowed_group_ids=frozenset(allowed_group_ids),
        blocked_group_ids=frozenset(blocked_group_ids),
        allowed_private_ids=frozenset(allowed_private_ids),
        blocked_private_ids=frozenset(blocked_private_ids),
    )


def _parse_easter_egg_call_mode(value: Any) -> str:
    """解析彩蛋提示模式。

    兼容旧版布尔值：
    - True  => agent
    - False => none
    """
    if isinstance(value, bool):
        return "agent" if value else "none"
    if isinstance(value, (int, float)):
        return "agent" if bool(value) else "none"
    if value is None:
        return "none"

    text = str(value).strip().lower()
    if text in {"true", "1", "yes", "on"}:
        return "agent"
    if text in {"false", "0", "no", "off"}:
        return "none"
    if text in {"none", "agent", "tools", "all", "clean"}:
        return text
    return "none"


def _update_dataclass(
    old_value: Any, new_value: Any, prefix: str
) -> dict[str, tuple[Any, Any]]:
    changes: dict[str, tuple[Any, Any]] = {}
    if not isinstance(old_value, type(new_value)):
        changes[prefix] = (old_value, new_value)
        return changes
    for field in fields(old_value):
        name = field.name
        old_attr = getattr(old_value, name)
        new_attr = getattr(new_value, name)
        if old_attr != new_attr:
            copied_new = deepcopy(new_attr)
            setattr(old_value, name, copied_new)
            changes[f"{prefix}.{name}"] = (old_attr, copied_new)
    return changes
