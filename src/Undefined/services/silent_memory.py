"""静默记忆提取服务：在双评一致否决后提取可靠观察与极简备忘。"""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Awaitable, Callable, Coroutine, Iterable, Sequence
from dataclasses import dataclass
import html
import logging
import re
import time
from typing import Any, Final, TypeVar

from Undefined.ai.prompts.current_input import (
    drop_current_input_batch_if_duplicated,
    format_bucket_extracted_memory_block,
)
from Undefined.end_summary_storage import (
    EndSummaryLocation,
    EndSummaryRecord,
    EndSummaryStorage,
    MAX_END_SUMMARIES,
)
from Undefined.services.queue_manager import (
    QUEUE_KEY_SILENT_MEMORY,
    QUEUE_LANE_BACKGROUND,
)
from Undefined.services.standalone_agent_runtime import (
    READONLY_SILENT_MEMORY_TOOL_NAMES,
    build_standalone_context_messages,
    collect_readonly_tools,
    extract_current_batch_xml,
    normalize_project_name_spelling,
    resolve_standalone_model_config,
    run_standalone_tool_loop,
)
from Undefined.utils.coerce import safe_int
from Undefined.utils.resources import read_text_resource
from Undefined.utils.xml import (
    XML_CONTENT_BODY_PATTERN,
    decode_xml_content_text,
    format_message_xml,
)

logger = logging.getLogger(__name__)

_SUBMIT_TOOL_NAME: Final[str] = "submit_silent_memory"
_DEFAULT_TIMEOUT_SECONDS: Final[float] = 45.0
_DEFAULT_MAX_TOOL_ITERATIONS: Final[int] = 3
_DEFAULT_RECENT_MESSAGES_LIMIT: Final[int] = 12
_DEFAULT_MAX_RETRIES: Final[int] = 2

_DEFAULT_HISTORIAN_TEXT_LEN: Final[int] = 800
_MIN_HISTORIAN_TEXT_LEN: Final[int] = 16
_MAX_HISTORIAN_TEXT_LEN: Final[int] = 4000
_MIN_HISTORIAN_LINES: Final[int] = 0
_MAX_HISTORIAN_LINES: Final[int] = 50

_MESSAGE_TAG_RE = re.compile(
    rf"<message\b(?P<attrs>[^>]*)>\s*"
    rf"<content>(?P<content>{XML_CONTENT_BODY_PATTERN})</content>.*?</message>",
    re.DOTALL | re.IGNORECASE,
)
_MESSAGE_ATTR_RE = re.compile(r'(?P<name>[\w:-]+)="(?P<value>[^"]*)"')

_SILENT_MEMORY_TOOL: Final[dict[str, Any]] = {
    "type": "function",
    "function": {
        "name": _SUBMIT_TOOL_NAME,
        "description": "提交静默批次提取的结构化观察与可选备忘。",
        "parameters": {
            "type": "object",
            "properties": {
                "observations": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "可靠、实质、值得日后检索的新观察列表；玩笑、玩梗、反讽、角色扮演、起哄贴标签和多人复读台词绝不写入；无可靠新事实时必须为 []。",
                },
                "memo": {
                    "type": "string",
                    "description": '可选的极简短期备忘；通常留空字符串 ""；严禁把玩笑、玩梗或复读台词当作事实写入。',
                },
            },
            "required": ["observations", "memo"],
        },
    },
}


@dataclass(frozen=True)
class SilentMemoryExtractionResult:
    """单次静默记忆提取结果。"""

    observations: list[str]
    memo: str
    model_name: str
    duration_seconds: float
    enqueued_job_id: str | None = None
    skipped: bool = False
    skip_reason: str = ""
    error: str | None = None
    summary_written: bool = False


SilentMemorySink = Callable[
    [SilentMemoryExtractionResult, dict[str, Any]],
    Awaitable[None],
]


_T = TypeVar("_T")


async def _await_observed_write(
    coro: Coroutine[Any, Any, _T],
    *,
    on_success: Callable[[_T], None] | None = None,
    track_write_task: Callable[[asyncio.Task[Any], str, Sequence[str], str], None]
    | None = None,
    write_destination: str = "",
    write_observations: Sequence[str] = (),
    write_memo: str = "",
) -> _T:
    """运行持久化写入并在成功完成时立即回调记录，同时允许调用方立即响应取消。"""
    if on_success is None and track_write_task is None:
        return await coro
    task: asyncio.Task[_T] = asyncio.create_task(coro)
    if on_success is not None:

        def _on_done(done_task: asyncio.Task[_T]) -> None:
            if done_task.cancelled() or done_task.exception() is not None:
                return
            try:
                on_success(done_task.result())
            except Exception:
                logger.debug("[静默记忆] 写入完成回调记录失败", exc_info=True)

        # 先注册 on_done，确保 FIFO 回调顺序早于后续 waiter 唤醒
        task.add_done_callback(_on_done)
    if track_write_task is not None:
        track_write_task(task, write_destination, write_observations, write_memo)
    return await asyncio.shield(task)


def _clamp_int(value: int, min_value: int, max_value: int) -> int:
    if value < min_value:
        return min_value
    if value > max_value:
        return max_value
    return value


def _extract_prior_memory_set(prior: dict[str, Any] | None, key: str) -> set[str]:
    if not isinstance(prior, dict):
        return set()
    raw = prior.get(key)
    if not isinstance(raw, Iterable) or isinstance(raw, (str, bytes, bytearray)):
        return set()
    items: set[str] = set()
    for entry in raw:
        if not isinstance(entry, str):
            continue
        text = entry.strip()
        if text:
            items.add(normalize_project_name_spelling(text))
    return items


def _clip_text(value: Any, max_len: int) -> str:
    text = str(value or "").strip()
    if len(text) <= max_len:
        return text
    return text[: max_len - 3].rstrip() + "..."


def _resolve_timeout_seconds(value: Any) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return _DEFAULT_TIMEOUT_SECONDS
    if parsed <= 0:
        return _DEFAULT_TIMEOUT_SECONDS
    return parsed


def _resolve_max_tokens(model_config: Any) -> int:
    raw = getattr(model_config, "max_tokens", 4096)
    if isinstance(raw, bool):
        return 4096
    try:
        return int(raw)
    except (TypeError, ValueError):
        return 4096


def _resolve_historian_limits(config: Any, fallback_recent_k: int) -> tuple[int, int]:
    max_source_len = _DEFAULT_HISTORIAN_TEXT_LEN
    recent_k = fallback_recent_k

    if config is not None and hasattr(config, "get_context_recent_messages_limit"):
        try:
            recent_k = int(config.get_context_recent_messages_limit())
        except Exception:
            pass

    cognitive = getattr(config, "cognitive", None) if config is not None else None
    if cognitive is not None:
        max_source_len = safe_int(
            getattr(cognitive, "historian_source_message_max_len", max_source_len),
            max_source_len,
        )

    return (
        _clamp_int(max_source_len, _MIN_HISTORIAN_TEXT_LEN, _MAX_HISTORIAN_TEXT_LEN),
        _clamp_int(recent_k, _MIN_HISTORIAN_LINES, _MAX_HISTORIAN_LINES),
    )


def _parse_message_attrs(attrs_text: str) -> dict[str, str]:
    return {
        match.group("name"): html.unescape(match.group("value"))
        for match in _MESSAGE_ATTR_RE.finditer(attrs_text)
    }


def _format_source_message_line(
    index: int,
    attrs: dict[str, str],
    content: str,
    *,
    content_max_len: int,
) -> str:
    label_parts: list[str] = []
    for key in (
        "message_id",
        "sender",
        "sender_id",
        "group_id",
        "group_name",
        "location",
        "time",
    ):
        value = attrs.get(key)
        if value:
            label_parts.append(f"{key}={value}")
    label = " ".join(label_parts) or "message"
    return f"[{index}] {label}: {_clip_text(content, content_max_len)}"


def _extract_current_input_batch_source(text_xml: str, *, max_len: int) -> str:
    """将当前批次 XML 提取为适合史官消费的源文本（与 end 工具同构）。"""
    text = str(text_xml or "").strip()
    if not text:
        return ""
    matches = list(_MESSAGE_TAG_RE.finditer(text))
    if matches:
        if len(matches) == 1:
            return _clip_text(
                decode_xml_content_text(matches[0].group("content")),
                max_len,
            )
        content_max_len = max(32, max_len // max(len(matches), 1))
        lines = [
            _format_source_message_line(
                index,
                _parse_message_attrs(match.group("attrs")),
                decode_xml_content_text(match.group("content")),
                content_max_len=content_max_len,
            )
            for index, match in enumerate(matches, start=1)
        ]
        return _clip_text("\n".join(lines), max_len)
    return _clip_text(text, max_len)


def _build_historian_recent_lines(
    recent_messages: list[dict[str, Any]] | None,
    *,
    current_batch_xml: str,
    recent_k: int,
) -> list[str]:
    if recent_k <= 0 or not recent_messages:
        return []
    records = [msg for msg in recent_messages if isinstance(msg, dict)]
    if not records:
        return []
    if current_batch_xml:
        records, _ = drop_current_input_batch_if_duplicated(records, current_batch_xml)
    lines: list[str] = []
    for msg in records:
        if not str(msg.get("message", "") or "").strip():
            continue
        lines.append(format_message_xml(msg))
    return lines[-recent_k:]


def _build_location(context: dict[str, Any]) -> EndSummaryLocation | None:
    request_type = context.get("request_type")
    if request_type == "group":
        group_name_raw = context.get("group_name")
        if isinstance(group_name_raw, str) and group_name_raw.strip():
            group_name = group_name_raw.strip()
        else:
            group_id = context.get("group_id")
            group_name = f"群{group_id}" if group_id is not None else "未知群聊"
        return {"type": "group", "name": group_name}

    if request_type == "private":
        sender_name_raw = context.get("sender_name")
        if isinstance(sender_name_raw, str) and sender_name_raw.strip():
            sender_name = sender_name_raw.strip()
        else:
            sender_id = context.get("sender_id")
            user_id = context.get("user_id")
            sender_name = str(sender_id or user_id or "未知用户")
        return {"type": "private", "name": sender_name}

    return None


def _clean_observations(raw: Any) -> list[str]:
    candidates: list[str]
    if isinstance(raw, str):
        candidates = [raw]
    elif isinstance(raw, list):
        candidates = [str(item) for item in raw]
    else:
        return []

    seen: set[str] = set()
    cleaned: list[str] = []
    for item in candidates:
        stripped = item.strip()
        if not stripped:
            continue
        normalized = normalize_project_name_spelling(stripped)
        if normalized in seen:
            continue
        seen.add(normalized)
        cleaned.append(normalized)
    return cleaned


def _clean_memo(raw: Any) -> str:
    if not isinstance(raw, str):
        return ""
    stripped = raw.strip()
    if not stripped:
        return ""
    return normalize_project_name_spelling(stripped)


class SilentMemoryService:
    """在静默群聊批次上运行只读提取智能体，写入摘要、认知队列及自定义 sink。"""

    def __init__(
        self,
        config_getter: Callable[[], Any],
        requester: Any,
        *,
        tool_manager: Any = None,
        memory_storage: Any = None,
        end_summaries_getter: Callable[[], Any] | None = None,
        queued_llm_call: Callable[..., Awaitable[dict[str, Any]]] | None = None,
        prompt_path: str = "res/prompts/silent_memory.xml",
    ) -> None:
        self._config_getter = config_getter
        self._requester = requester
        self._tool_manager = tool_manager
        self._memory_storage = memory_storage
        self._end_summaries_getter = end_summaries_getter
        self._queued_llm_call = queued_llm_call
        self._prompt_path = prompt_path
        self._cached_prompt: str | None = None
        self._sinks: list[SilentMemorySink] = []

    def register_sink(self, sink: SilentMemorySink) -> None:
        """注册自定义静默记忆输出 sink（按对象身份去重）。"""
        if not any(existing is sink for existing in self._sinks):
            self._sinks.append(sink)

    def unregister_sink(self, sink: SilentMemorySink) -> None:
        """移除已注册的自定义 sink。"""
        self._sinks = [existing for existing in self._sinks if existing is not sink]

    def _load_prompt(self) -> str:
        if self._cached_prompt is None:
            self._cached_prompt = read_text_resource(self._prompt_path)
        return self._cached_prompt

    async def _write_end_summary(
        self,
        memo: str,
        *,
        context: dict[str, Any],
        end_summary_storage: Any,
        end_summaries: Any,
    ) -> tuple[bool, str | None]:
        """写入短期摘要；存在持久化存储时仅在落盘成功后才更新内存缓存。"""
        location = _build_location(context)
        record: EndSummaryRecord | None = None
        if isinstance(end_summary_storage, EndSummaryStorage):
            record = await end_summary_storage.append_summary(memo, location=location)
            if record is None:
                logger.warning("[静默记忆] 摘要持久化失败，跳过内存缓存更新")
                return False, "end_summary_persist_failed"
        elif end_summary_storage is not None:
            append_fn = getattr(end_summary_storage, "append_summary", None)
            if callable(append_fn):
                try:
                    record = await append_fn(memo, location=location)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    err = str(exc).strip() or type(exc).__name__
                    logger.warning(
                        "[静默记忆] 写入 end_summary_storage 失败，跳过内存缓存更新: %s",
                        err,
                    )
                    return False, f"end_summary_persist_failed:{err}"
                if record is None:
                    logger.warning("[静默记忆] 摘要持久化返回空，跳过内存缓存更新")
                    return False, "end_summary_persist_failed"
            else:
                logger.warning(
                    "[静默记忆] end_summary_storage 类型异常: %s",
                    type(end_summary_storage),
                )
                return False, "end_summary_storage_invalid"
        else:
            if end_summaries is None:
                return False, None
            record = EndSummaryStorage.make_record(memo, location=location)

        if end_summaries is not None:
            if isinstance(end_summaries, deque):
                end_summaries.append(record)
            elif isinstance(end_summaries, list):
                end_summaries.append(record)
                del end_summaries[:-MAX_END_SUMMARIES]
            else:
                logger.warning(
                    "[静默记忆] end_summaries 类型异常: %s",
                    type(end_summaries),
                )
        return True, None

    async def _dispatch_sinks(
        self,
        result: SilentMemoryExtractionResult,
        context: dict[str, Any],
    ) -> None:
        for sink in list(self._sinks):
            try:
                await sink(result, dict(context))
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("[静默记忆] 自定义 sink 执行失败: %s", exc)

    async def process_silent_batch(
        self,
        *,
        current_batch_xml: str,
        full_question: str,
        recent_messages: list[dict[str, Any]] | None,
        context: dict[str, Any],
        cognitive_service: Any,
        end_summary_storage: Any = None,
        end_summaries: Any = None,
        on_destination_committed: Callable[[str, Sequence[str], str], None]
        | None = None,
        track_write_task: Callable[[asyncio.Task[Any], str, Sequence[str], str], None]
        | None = None,
    ) -> SilentMemoryExtractionResult:
        """处理单个被双评静默的批次，提取观察与备忘并投递至已启用的 sink。"""
        cognitive_enabled = bool(
            cognitive_service and getattr(cognitive_service, "enabled", False)
        )
        resolved_end_summaries = (
            end_summaries
            if end_summaries is not None
            else (
                self._end_summaries_getter()
                if self._end_summaries_getter is not None
                else None
            )
        )
        has_summary_destination = (
            end_summary_storage is not None or resolved_end_summaries is not None
        )
        if not cognitive_enabled and not has_summary_destination and not self._sinks:
            return SilentMemoryExtractionResult(
                observations=[],
                memo="",
                model_name="",
                duration_seconds=0.0,
                skipped=True,
                skip_reason="no_active_memory_sink",
            )

        config = self._config_getter()
        cfg = getattr(config, "reply_judge", None)
        timeout_seconds = _resolve_timeout_seconds(
            getattr(cfg, "silent_memory_timeout_seconds", _DEFAULT_TIMEOUT_SECONDS)
        )
        max_tool_iterations = max(
            0,
            safe_int(
                getattr(
                    cfg,
                    "silent_memory_max_tool_iterations",
                    _DEFAULT_MAX_TOOL_ITERATIONS,
                ),
                _DEFAULT_MAX_TOOL_ITERATIONS,
            ),
        )
        recent_messages_limit = max(
            0,
            safe_int(
                getattr(cfg, "recent_messages_limit", _DEFAULT_RECENT_MESSAGES_LIMIT),
                _DEFAULT_RECENT_MESSAGES_LIMIT,
            ),
        )
        fallback_model = getattr(config, "agent_model", None)
        model_config = getattr(config, "silent_memory_model", None) or fallback_model
        model_name = str(getattr(model_config, "model_name", "") or "unknown")
        max_retries = max(
            0,
            safe_int(
                getattr(config, "ai_request_max_retries", _DEFAULT_MAX_RETRIES),
                _DEFAULT_MAX_RETRIES,
            ),
        )

        if model_config is None or (
            self._requester is None and not callable(self._queued_llm_call)
        ):
            logger.warning("[静默记忆] 模型或 requester 不可用，跳过提取")
            result = SilentMemoryExtractionResult(
                observations=[],
                memo="",
                model_name=model_name,
                duration_seconds=0.0,
                error="silent_memory_model_unavailable",
            )
            await self._dispatch_sinks(result, context)
            return result

        silent_gid = safe_int(context.get("group_id"), 0)
        if silent_gid > 0 and hasattr(model_config, "resolve_for_group"):
            model_config = model_config.resolve_for_group(silent_gid)
        model_config = resolve_standalone_model_config(
            model_config,
            global_pool_enabled=bool(getattr(config, "model_pool_enabled", False)),
        )
        model_name = str(getattr(model_config, "model_name", "") or "unknown")

        effective_batch_xml = str(current_batch_xml or "").strip() or (
            extract_current_batch_xml(full_question)
        )
        bot_qq = safe_int(
            context.get("bot_qq", getattr(config, "bot_qq", 0)),
            0,
        )

        raw_prior_bucket_memory = context.get("bucket_extracted_memory")
        prior_bucket_memory = (
            raw_prior_bucket_memory
            if isinstance(raw_prior_bucket_memory, dict)
            else None
        )
        bucket_memory_block = format_bucket_extracted_memory_block(prior_bucket_memory)

        system_prompt = self._load_prompt()
        messages = build_standalone_context_messages(
            system_prompt=system_prompt,
            bot_qq=bot_qq,
            current_batch_xml=effective_batch_xml,
            recent_messages=recent_messages,
            recent_messages_limit=recent_messages_limit,
            memory_storage=self._memory_storage,
            end_summaries=resolved_end_summaries,
            extra_system_blocks=[bucket_memory_block] if bucket_memory_block else None,
        )
        readonly_tools = collect_readonly_tools(
            self._tool_manager,
            READONLY_SILENT_MEMORY_TOOL_NAMES,
        )

        started = time.monotonic()
        try:
            submitted, _ = await run_standalone_tool_loop(
                requester=self._requester,
                model_config=model_config,
                messages=messages,
                call_type="silent_memory",
                max_tokens=_resolve_max_tokens(model_config),
                max_retries=max_retries,
                timeout_seconds=timeout_seconds,
                max_tool_iterations=max_tool_iterations,
                readonly_tools=readonly_tools,
                tool_manager=self._tool_manager,
                tool_context=dict(context),
                submit_tool=_SILENT_MEMORY_TOOL,
                submit_tool_name=_SUBMIT_TOOL_NAME,
                queued_llm_call=self._queued_llm_call,
                queue_lane=QUEUE_LANE_BACKGROUND,
                queue_key=QUEUE_KEY_SILENT_MEMORY,
            )
            if not isinstance(submitted, dict):
                raise ValueError("未收到有效的 submit_silent_memory 参数对象")
            observations = _clean_observations(submitted.get("observations"))
            memo = _clean_memo(submitted.get("memo"))
            prior_obs_set = _extract_prior_memory_set(
                prior_bucket_memory, "observations"
            )
            has_per_dest_memos = isinstance(prior_bucket_memory, dict) and (
                "summary_memos" in prior_bucket_memory
                or "cognitive_memos" in prior_bucket_memory
            )
            if has_per_dest_memos:
                prior_summary_memo_set = _extract_prior_memory_set(
                    prior_bucket_memory, "summary_memos"
                )
                prior_cognitive_memo_set = _extract_prior_memory_set(
                    prior_bucket_memory, "cognitive_memos"
                )
            else:
                legacy_memo_set = _extract_prior_memory_set(
                    prior_bucket_memory, "memos"
                )
                prior_summary_memo_set = legacy_memo_set
                prior_cognitive_memo_set = legacy_memo_set
            if prior_obs_set:
                observations = [
                    item for item in observations if item not in prior_obs_set
                ]
            memo_for_summary = "" if (memo and memo in prior_summary_memo_set) else memo
            memo_for_cognitive = (
                "" if (memo and memo in prior_cognitive_memo_set) else memo
            )
            if memo and not memo_for_summary and not memo_for_cognitive:
                memo = ""
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            duration = time.monotonic() - started
            error_text = str(exc).strip() or type(exc).__name__
            logger.warning(
                "[静默记忆] 提取失败，已安全忽略: model=%s %.2fs err=%s",
                model_name,
                duration,
                error_text,
            )
            result = SilentMemoryExtractionResult(
                observations=[],
                memo="",
                model_name=model_name,
                duration_seconds=duration,
                error=error_text,
            )
            await self._dispatch_sinks(result, context)
            return result

        duration = time.monotonic() - started
        enqueued_job_id: str | None = None
        summary_written = False
        errors: list[str] = []
        should_enqueue = cognitive_enabled and bool(memo_for_cognitive or observations)
        should_write_summary = has_summary_destination and bool(memo_for_summary)

        if should_enqueue:
            max_source_len, recent_k = _resolve_historian_limits(
                config,
                fallback_recent_k=recent_messages_limit,
            )
            job_context = dict(context)
            job_context["current_question"] = full_question or effective_batch_xml
            source_message = _extract_current_input_batch_source(
                effective_batch_xml,
                max_len=max_source_len,
            )
            if source_message:
                job_context["historian_source_message"] = source_message
            recent_lines = _build_historian_recent_lines(
                recent_messages,
                current_batch_xml=effective_batch_xml or full_question,
                recent_k=recent_k,
            )
            if recent_lines:
                job_context["historian_recent_messages"] = recent_lines

            try:

                def _on_cognitive_success(raw_job_id_value: Any) -> None:
                    if on_destination_committed is None:
                        return
                    if raw_job_id_value is not None and str(raw_job_id_value):
                        on_destination_committed(
                            "cognitive",
                            list(observations),
                            memo_for_cognitive,
                        )

                raw_job_id = await _await_observed_write(
                    cognitive_service.enqueue_job(
                        memo=memo_for_cognitive,
                        observations=observations,
                        context=job_context,
                        force=True,
                    ),
                    on_success=_on_cognitive_success
                    if on_destination_committed is not None
                    else None,
                    track_write_task=track_write_task,
                    write_destination="cognitive",
                    write_observations=tuple(observations),
                    write_memo=memo_for_cognitive,
                )
                enqueued_job_id = str(raw_job_id) if raw_job_id is not None else None
                logger.info(
                    "[静默记忆] 认知任务已入队: job_id=%s obs=%d has_memo=%s %.2fs",
                    enqueued_job_id or "",
                    len(observations),
                    bool(memo),
                    duration,
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                enqueue_err = str(exc).strip() or type(exc).__name__
                errors.append(f"cognitive_enqueue_failed:{enqueue_err}")
                logger.warning("[静默记忆] 认知任务入队失败: %s", enqueue_err)
        else:
            logger.info(
                "[静默记忆] 提取完成（无须入队）: obs=%d has_memo=%s cognitive=%s %.2fs",
                len(observations),
                bool(memo),
                cognitive_enabled,
                duration,
            )

        if should_write_summary:

            def _on_summary_success(result_pair: tuple[bool, str | None]) -> None:
                if on_destination_committed is None:
                    return
                if result_pair[0]:
                    on_destination_committed("summary", (), memo_for_summary)

            summary_written, summary_err = await _await_observed_write(
                self._write_end_summary(
                    memo_for_summary,
                    context=context,
                    end_summary_storage=end_summary_storage,
                    end_summaries=resolved_end_summaries,
                ),
                on_success=_on_summary_success
                if on_destination_committed is not None
                else None,
                track_write_task=track_write_task,
                write_destination="summary",
                write_observations=(),
                write_memo=memo_for_summary,
            )
            if summary_err:
                errors.append(summary_err)

        post_error = "; ".join(errors) if errors else None

        result = SilentMemoryExtractionResult(
            observations=observations,
            memo=memo,
            model_name=model_name,
            duration_seconds=duration,
            enqueued_job_id=enqueued_job_id,
            error=post_error,
            summary_written=summary_written,
        )
        await self._dispatch_sinks(result, context)
        return result


__all__ = [
    "SilentMemoryExtractionResult",
    "SilentMemoryService",
    "SilentMemorySink",
]
