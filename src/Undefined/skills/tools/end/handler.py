from __future__ import annotations

from collections import deque
from collections.abc import Iterable
import html
from typing import Any, Dict
import logging
import re

from Undefined.context import RequestContext
from Undefined.ai.prompts.current_input import drop_current_input_batch_if_duplicated
from Undefined.utils.coerce import coerce_truthy, is_truthy, safe_int, was_message_sent
from Undefined.utils.xml import (
    XML_CONTENT_BODY_PATTERN,
    decode_xml_content_text,
    format_message_xml,
)

from Undefined.end_summary_storage import (
    EndSummaryLocation,
    EndSummaryRecord,
    EndSummaryStorage,
    MAX_END_SUMMARIES,
)

logger = logging.getLogger(__name__)

_MESSAGE_TAG_RE = re.compile(
    rf"<message\b(?P<attrs>[^>]*)>\s*"
    rf"<content>(?P<content>{XML_CONTENT_BODY_PATTERN})</content>.*?</message>",
    re.DOTALL | re.IGNORECASE,
)
_MESSAGE_ATTR_RE = re.compile(r'(?P<name>[\w:-]+)="(?P<value>[^"]*)"')
_DEFAULT_HISTORIAN_TEXT_LEN = 800
_DEFAULT_HISTORIAN_LINES = 12
_DEFAULT_HISTORIAN_LINE_LEN = 240
_MIN_HISTORIAN_TEXT_LEN = 16
_MAX_HISTORIAN_TEXT_LEN = 4000
_MIN_HISTORIAN_LINES = 0
_MAX_HISTORIAN_LINES = 50
_MIN_HISTORIAN_LINE_LEN = 16
_MAX_HISTORIAN_LINE_LEN = 1000
_CANONICAL_PROJECT_NAME = "Undefined"
_PROJECT_NAME_MISSPELLINGS = ("Unfined", "Undefind", "undefind")


def _parse_force_flag(value: Any) -> tuple[bool, bool]:
    """force 支持宽松布尔解析（字符串大小写、0/1 等）。"""
    return coerce_truthy(value)


def _was_message_sent_this_turn(context: Dict[str, Any]) -> bool:
    """统一入口：先看 context 里的标记，回落到当前 RequestContext。"""
    if is_truthy(context.get("message_sent_this_turn", False)):
        return True
    return was_message_sent(RequestContext.current())


def _clip_text(value: Any, max_len: int) -> str:
    text = str(value or "").strip()
    if len(text) <= max_len:
        return text
    return text[: max_len - 3].rstrip() + "..."


def _normalize_project_name_spelling(text: str) -> str:
    normalized = str(text or "")
    for misspelling in _PROJECT_NAME_MISSPELLINGS:
        normalized = normalized.replace(misspelling, _CANONICAL_PROJECT_NAME)
    return normalized


def _clamp_int(value: int, min_value: int, max_value: int) -> int:
    if value < min_value:
        return min_value
    if value > max_value:
        return max_value
    return value


def _resolve_historian_limits(context: Dict[str, Any]) -> tuple[int, int]:
    """Return (max_source_len, recent_k) for historian context injection.

    ``recent_k`` is derived from ``context_recent_messages_limit`` (same as
    main AI) so the historian sees the same message window.
    """
    max_source_len = _DEFAULT_HISTORIAN_TEXT_LEN
    recent_k = _DEFAULT_HISTORIAN_LINES

    runtime_config = context.get("runtime_config")

    # 消息数量：优先使用 context_recent_messages_limit（与主 AI 一致）
    if runtime_config is not None and hasattr(
        runtime_config, "get_context_recent_messages_limit"
    ):
        try:
            recent_k = int(runtime_config.get_context_recent_messages_limit())
        except Exception:
            pass

    cognitive = getattr(runtime_config, "cognitive", None) if runtime_config else None
    if cognitive is not None:
        max_source_len = safe_int(
            getattr(cognitive, "historian_source_message_max_len", max_source_len),
            max_source_len,
        )

    max_source_len = _clamp_int(
        max_source_len, _MIN_HISTORIAN_TEXT_LEN, _MAX_HISTORIAN_TEXT_LEN
    )
    recent_k = _clamp_int(recent_k, _MIN_HISTORIAN_LINES, _MAX_HISTORIAN_LINES)
    return max_source_len, recent_k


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
    label_parts = []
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


def _extract_current_input_batch_from_question(question: str, *, max_len: int) -> str:
    text = str(question or "").strip()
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


def _build_historian_recent_messages(
    context: Dict[str, Any], *, recent_k: int, current_question: str
) -> list[str]:
    """Build XML-formatted recent messages for historian context.

    Uses the same XML schema as the main AI prompt so the historian LLM
    sees identical message structure for better disambiguation.
    """
    if recent_k <= 0:
        return []

    history_manager = context.get("history_manager")
    if history_manager is None or not hasattr(history_manager, "get_recent"):
        return []

    request_type = str(context.get("request_type") or "").strip().lower()
    if request_type == "group":
        chat_id = str(context.get("group_id") or "").strip()
        msg_type = "group"
    elif request_type == "private":
        chat_id = str(
            context.get("logical_identity")
            or context.get("user_id")
            or context.get("sender_id")
            or ""
        ).strip()
        msg_type = "private"
    else:
        return []

    if not chat_id:
        return []

    try:
        recent = history_manager.get_recent(chat_id, msg_type, 0, recent_k)
    except Exception as exc:
        logger.warning(
            "[end工具] 获取近期历史失败: chat=%s type=%s err=%s", chat_id, msg_type, exc
        )
        return []

    if not isinstance(recent, list):
        return []
    recent, dropped = drop_current_input_batch_if_duplicated(
        recent,
        current_question,
    )
    if dropped:
        logger.info(
            "[end工具] 史官最近消息剔除当前输入批次重复消息: count=%s",
            dropped,
        )

    lines: list[str] = []
    for msg in recent:
        if not isinstance(msg, dict):
            continue
        if not str(msg.get("message", "") or "").strip():
            continue
        lines.append(format_message_xml(msg))
    return lines[-recent_k:]


def _inject_historian_reference_context(context: Dict[str, Any]) -> None:
    max_source_len, recent_k = _resolve_historian_limits(context)
    current_question = str(context.get("current_question") or "").strip()
    source_message = _extract_current_input_batch_from_question(
        current_question, max_len=max_source_len
    )
    if source_message:
        context["historian_source_message"] = source_message
    elif current_question:
        context["historian_source_message"] = _clip_text(
            current_question, max_source_len
        )

    recent_lines = _build_historian_recent_messages(
        context,
        recent_k=recent_k,
        current_question=current_question,
    )
    if recent_lines:
        context["historian_recent_messages"] = recent_lines


def _build_location(context: Dict[str, Any]) -> EndSummaryLocation | None:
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


async def execute(args: Dict[str, Any], context: Dict[str, Any]) -> str:
    memo_raw = args.get("memo", "")
    memo = (
        _normalize_project_name_spelling(memo_raw.strip())
        if isinstance(memo_raw, str)
        else ""
    )
    observations_raw = args.get("observations", [])
    if isinstance(observations_raw, str):
        observations = (
            [_normalize_project_name_spelling(observations_raw.strip())]
            if observations_raw.strip()
            else []
        )
    elif isinstance(observations_raw, list):
        observations = [
            _normalize_project_name_spelling(str(item).strip())
            for item in observations_raw
            if str(item).strip()
        ]
    else:
        observations = []
    perspective_raw = args.get("perspective", "")
    perspective = perspective_raw.strip() if isinstance(perspective_raw, str) else ""
    force_raw = args.get("force", False)
    force, force_recognized = _parse_force_flag(force_raw)
    if "force" in args and not force_recognized:
        logger.warning(
            "[end工具] force 参数无法识别，已按 False 处理: value=%r type=%s request_id=%s",
            force_raw,
            type(force_raw).__name__,
            context.get("request_id", "-"),
        )

    def _extract_prior_set(prior: dict[str, Any], key: str) -> set[str]:
        raw = prior.get(key)
        if not isinstance(raw, Iterable) or isinstance(raw, (str, bytes, bytearray)):
            return set()
        result_set: set[str] = set()
        for entry in raw:
            if not isinstance(entry, str):
                continue
            cleaned = entry.strip()
            if cleaned:
                result_set.add(_normalize_project_name_spelling(cleaned))
        return result_set

    memo_for_summary = memo
    memo_for_cognitive = memo
    prior_bucket_memory = context.get("bucket_extracted_memory")
    if isinstance(prior_bucket_memory, dict):
        prior_obs_set = _extract_prior_set(prior_bucket_memory, "observations")
        if prior_obs_set:
            observations = [item for item in observations if item not in prior_obs_set]
        has_per_dest_memos = (
            "summary_memos" in prior_bucket_memory
            or "cognitive_memos" in prior_bucket_memory
        )
        if has_per_dest_memos:
            prior_summary_memo_set = _extract_prior_set(
                prior_bucket_memory, "summary_memos"
            )
            prior_cognitive_memo_set = _extract_prior_set(
                prior_bucket_memory, "cognitive_memos"
            )
        else:
            legacy_memo_set = _extract_prior_set(prior_bucket_memory, "memos")
            prior_summary_memo_set = legacy_memo_set
            prior_cognitive_memo_set = legacy_memo_set
        if memo_for_summary and memo_for_summary in prior_summary_memo_set:
            memo_for_summary = ""
        if memo_for_cognitive and memo_for_cognitive in prior_cognitive_memo_set:
            memo_for_cognitive = ""
        if memo and not memo_for_summary and not memo_for_cognitive:
            memo = ""

    # memo 非空且本轮未发送消息时拒绝（force=true 可跳过）
    if memo and not force and not _was_message_sent_this_turn(context):
        logger.warning(
            "[end工具] 拒绝执行：本轮未发送消息，request_id=%s",
            context.get("request_id", "-"),
        )
        return (
            "拒绝结束对话：你填写了 memo（本轮行动备忘）但本轮未发送任何消息或媒体内容。"
            "若本轮本应回复却还没发出去，先发送消息或媒体后再调用 end；"
            "若本轮本来就不回复（含静默/闸门未通过），使用 force=true 强制结束，"
            "不要为了通过这项检查去给用户发消息。"
            "若本轮确实未做任何事，建议留空 memo 以避免记忆噪声。当然，你要存也没关系。这只是个提示，防止你忘了。"
            "若你获取到了新信息，应填写 observations 字段以保存这些信息，而不是放在 memo 里。"
        )

    if memo_for_summary:
        location = _build_location(context)
        record: EndSummaryRecord | None = None
        end_summary_storage = context.get("end_summary_storage")
        if isinstance(end_summary_storage, EndSummaryStorage):
            record = await end_summary_storage.append_summary(
                memo_for_summary, location=location
            )
        elif end_summary_storage is not None:
            logger.warning(
                "[end工具] end_summary_storage 类型异常: %s", type(end_summary_storage)
            )

        if record is None:
            record = EndSummaryStorage.make_record(memo_for_summary, location=location)

        end_summaries = context.get("end_summaries")
        if end_summaries is not None:
            if isinstance(end_summaries, deque):
                end_summaries.append(record)
            elif isinstance(end_summaries, list):
                end_summaries.append(record)
                del end_summaries[:-MAX_END_SUMMARIES]
            else:
                logger.warning(
                    "[end工具] end_summaries 类型异常: %s", type(end_summaries)
                )

        logger.info("保存end记录: %s...", memo_for_summary[:50])
    else:
        logger.info("[end工具] memo 为空，跳过 end 摘要写入")

    # 若 cognitive 启用，入队 memory_job
    cognitive_service = context.get("cognitive_service")
    if perspective:
        context["memory_perspective"] = perspective
    if cognitive_service and (memo_for_cognitive or observations):
        _inject_historian_reference_context(context)
        job_id = await cognitive_service.enqueue_job(
            memo=memo_for_cognitive,
            observations=observations,
            context=context,
            force=force,
        )
        logger.info("[end工具] 认知记忆任务已提交: job_id=%s", job_id or "")
    elif cognitive_service:
        logger.info("[end工具] 记忆字段均为空，跳过认知入队")

    # 通知调用方对话应结束
    context["conversation_ended"] = True

    return "对话已结束"
