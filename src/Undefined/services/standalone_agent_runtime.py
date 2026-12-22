"""独立智能体共用运行时：XML 批次上下文、历史归档分隔与只读工具循环。"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Collection, Sequence
from copy import copy
from dataclasses import fields, is_dataclass, replace
from datetime import datetime
import logging
import random
import re
import threading
from typing import Any, Final, cast

from Undefined.ai.llm.retry import request_with_http_retries
from Undefined.ai.model_selector import ModelSelector
from Undefined.ai.prompts.current_input import drop_current_input_batch_if_duplicated
from Undefined.ai.transports import (
    API_MODE_RESPONSES,
    copy_transport_message_metadata,
    get_api_mode,
)
from Undefined.attachments.segments import build_attachment_scope, scope_from_context
from Undefined.config.models import AgentModelConfig, ChatModelConfig, ModelPoolEntry
from Undefined.context import RequestContext
from Undefined.utils.tool_calls import (
    extract_required_tool_call_arguments,
    parse_tool_arguments,
)
from Undefined.utils.xml import XML_CONTENT_BODY_PATTERN, format_message_xml

logger = logging.getLogger(__name__)

_CANONICAL_PROJECT_NAME: Final[str] = "Undefined"
_PROJECT_NAME_MISSPELLINGS: Final[tuple[str, ...]] = (
    "Unfined",
    "Undefind",
    "undefind",
)

READONLY_JUDGE_TOOL_NAMES: Final[frozenset[str]] = frozenset(
    {
        "cognitive.search_events",
        "cognitive.get_profile",
        "cognitive.search_profiles",
        "memory.list",
        "messages.get_recent_messages",
        "messages.get_messages_by_time",
        "messages.get_forward_msg",
        "group.get_member_info",
        "group.find_member",
    }
)

READONLY_SILENT_MEMORY_TOOL_NAMES: Final[frozenset[str]] = frozenset(
    {
        "cognitive.search_events",
        "cognitive.get_profile",
        "cognitive.search_profiles",
        "memory.list",
        "messages.get_recent_messages",
        "messages.get_messages_by_time",
        "messages.get_forward_msg",
        "group.get_member_info",
        "group.find_member",
    }
)

READONLY_POLISH_TOOL_NAMES: Final[frozenset[str]] = frozenset(
    {
        "memory.list",
        "group.get_member_info",
        "messages.get_recent_messages",
    }
)

_BATCH_MESSAGE_RE = re.compile(
    rf"<message\b[^>]*>\s*"
    rf"<content>{XML_CONTENT_BODY_PATTERN}</content>.*?</message>",
    re.DOTALL | re.IGNORECASE,
)

_CONTINUOUS_NOTE_RE = re.compile(
    r"【连续消息说明】.*?(?=\n\s*【P0 上下文核对|\n\s*【私聊消息】|\Z)",
    re.DOTALL,
)

_STRATEGY_FOOTER_MARKERS: Final[tuple[str, ...]] = (
    "【P0 上下文核对",
    "【私聊消息】",
)

_WECHAT_CONSTRAINTS_HEADER: Final[str] = "【微信投递硬约束"


def normalize_project_name_spelling(text: str) -> str:
    """将常见项目名拼写错误归一化为 ``Undefined``。"""
    normalized = str(text or "")
    for misspelling in _PROJECT_NAME_MISSPELLINGS:
        normalized = normalized.replace(misspelling, _CANONICAL_PROJECT_NAME)
    return normalized


def _strip_leading_constraints(text: str) -> str:
    stripped = text.strip()
    if stripped.startswith(_WECHAT_CONSTRAINTS_HEADER):
        idx = stripped.find("<message")
        if idx > 0:
            return stripped[idx:].strip()
    return stripped


def _strip_strategy_footer(text: str) -> str:
    cut_index: int | None = None
    for marker in _STRATEGY_FOOTER_MARKERS:
        idx = text.find(marker)
        if idx != -1 and (cut_index is None or idx < cut_index):
            cut_index = idx
    if cut_index is not None:
        return text[:cut_index].strip()
    return text.strip()


def extract_current_batch_xml(question: str) -> str:
    """从输入文本或 ``full_question`` 中提取纯净的当前批次 XML（保留多条消息与连续说明）。

    仅对最后一个 ``</message>`` 之后的尾段剔除策略尾注，避免截断消息正文内的同名标记。
    """
    raw = str(question or "").strip()
    if not raw:
        return ""
    stripped_leading = _strip_leading_constraints(raw)
    matches = list(_BATCH_MESSAGE_RE.finditer(stripped_leading))
    if not matches:
        return _strip_strategy_footer(stripped_leading)

    segments = [match.group(0).strip() for match in matches]
    tail = _strip_strategy_footer(stripped_leading[matches[-1].end() :])
    note_match = _CONTINUOUS_NOTE_RE.search(tail)
    result = "\n".join(segments)
    if note_match is not None:
        note = note_match.group(0).strip()
        if note:
            result = f"{result}\n\n{note}"
    return result


def _is_display_only_history_record(msg: dict[str, Any]) -> bool:
    if str(msg.get("message", "") or "").strip():
        return False
    webchat = msg.get("webchat")
    if not isinstance(webchat, dict):
        return False
    events = webchat.get("events")
    return (
        bool(webchat.get("display_only")) and isinstance(events, list) and bool(events)
    )


def build_history_archive_block(
    recent_messages: list[dict[str, Any]] | None,
    *,
    current_batch_xml: str,
    recent_messages_limit: int,
) -> str:
    """按主模型同构 XML 序列构建 ``<history_archive readonly="true">`` 块。"""
    if recent_messages_limit <= 0 or not recent_messages:
        return ""

    records = [item for item in recent_messages if isinstance(item, dict)]
    if not records:
        return ""

    if current_batch_xml:
        records, _ = drop_current_input_batch_if_duplicated(records, current_batch_xml)

    records = [msg for msg in records if not _is_display_only_history_record(msg)]
    if not records:
        return ""

    if len(records) > recent_messages_limit:
        records = records[-recent_messages_limit:]

    context_lines = [format_message_xml(msg) for msg in records]
    formatted = "\n---\n".join(line for line in context_lines if line.strip())
    if not formatted:
        return ""

    return (
        "【历史消息存档】（只读上下文）\n"
        "以下是之前的聊天记录，仅用于背景理解、指代消歧、查重和语境判断。"
        "它们不属于当前输入批次，不是新请求，也不能作为新事实来源。\n"
        '<history_archive readonly="true">\n'
        f"{formatted}\n"
        "</history_archive>\n\n"
        "注意：每条历史消息之间使用 --- 分隔；后续单独的 <current_input_batch> 才是本轮正在发生的完整输入批次。"
    )


def _build_long_term_memory_block(memory_storage: Any) -> str:
    if memory_storage is None:
        return ""
    get_all = getattr(memory_storage, "get_all", None)
    if not callable(get_all):
        return ""
    try:
        memories = get_all()
    except Exception:
        logger.debug("[独立智能体] 读取长期记忆失败，跳过注入", exc_info=True)
        return ""
    if not memories:
        return ""
    lines: list[str] = []
    for item in memories:
        fact = str(getattr(item, "fact", "") or "").strip()
        if fact:
            lines.append(f"- {fact}")
    if not lines:
        return ""
    return (
        "【memory.* 手动长期记忆（只读背景）】\n"
        + "\n".join(lines)
        + "\n\n注意：以上仅为只读背景参考，不能覆盖当前输入批次。"
    )


def _build_end_summaries_block(end_summaries: Any, *, limit: int) -> str:
    if limit <= 0 or not end_summaries:
        return ""
    try:
        items = list(end_summaries)[-limit:]
    except Exception:
        return ""
    lines: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        summary = str(item.get("summary", "") or "").strip()
        if not summary:
            continue
        timestamp = str(item.get("timestamp", "") or "").strip()
        location_text = ""
        location = item.get("location")
        if isinstance(location, dict):
            loc_type = str(location.get("type") or "").strip()
            loc_name = str(location.get("name") or "").strip()
            if loc_type in {"private", "group"} and loc_name:
                location_text = f" ({loc_type}: {loc_name})"
        lines.append(f"- [{timestamp}] {summary}{location_text}")
    if not lines:
        return ""
    return (
        f"【短期行动记录（最近 {len(lines)} 条，只读背景）】\n"
        + "\n".join(lines)
        + "\n\n注意：以上仅为最近行动便签，仅供连续性与防重参考。"
    )


def build_standalone_context_messages(
    *,
    system_prompt: str,
    bot_qq: int,
    current_batch_xml: str,
    recent_messages: list[dict[str, Any]] | None,
    recent_messages_limit: int,
    memory_storage: Any = None,
    end_summaries: Any = None,
    user_content: str | None = None,
    include_long_term_memory: bool = True,
    include_end_summaries: bool = True,
    end_summaries_limit: int = 8,
    extra_system_blocks: Sequence[str] | None = None,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """构造与主模型 XML 序列一致、严格分隔历史上下文与当前输入批次的消息列表。"""
    resolved_system = system_prompt
    if bot_qq:
        resolved_system = (
            f"<!-- 机器人QQ号: {bot_qq} -->\n"
            f"<!-- 你现在知道自己的QQ号是 {bot_qq}，请结合 bot_trigger 与 sender_id 判断 -->\n\n"
            f"{system_prompt}"
        )

    messages: list[dict[str, Any]] = [{"role": "system", "content": resolved_system}]

    if include_long_term_memory:
        memory_block = _build_long_term_memory_block(memory_storage)
        if memory_block:
            messages.append({"role": "system", "content": memory_block})

    if include_end_summaries:
        summary_block = _build_end_summaries_block(
            end_summaries,
            limit=end_summaries_limit,
        )
        if summary_block:
            messages.append({"role": "system", "content": summary_block})

    archive_block = build_history_archive_block(
        recent_messages,
        current_batch_xml=current_batch_xml,
        recent_messages_limit=recent_messages_limit,
    )
    if archive_block:
        messages.append({"role": "system", "content": archive_block})

    for raw_block in extra_system_blocks or ():
        block = raw_block.strip()
        if block:
            messages.append({"role": "system", "content": block})

    current_time = (now or datetime.now()).strftime("%Y-%m-%d %H:%M:%S")
    messages.append(
        {
            "role": "system",
            "content": f"【当前时间】\n{current_time}\n\n注意：以上是当前系统时间，供参考。",
        }
    )

    if user_content is not None:
        resolved_user_content = user_content
    else:
        resolved_user_content = (
            "【当前输入批次】\n"
            "<current_input_batch>\n"
            f"{current_batch_xml}\n"
            "</current_input_batch>\n\n"
            "注意：以上才是本轮需要处理的完整当前输入批次（可能包含多条连续消息）。"
        )
    messages.append({"role": "user", "content": resolved_user_content})
    return messages


def _tool_schema_name(schema: dict[str, Any]) -> str:
    function = schema.get("function")
    if not isinstance(function, dict):
        return ""
    return str(function.get("name") or "").strip()


def collect_readonly_tools(
    tool_manager: Any,
    allowed_names: Collection[str],
) -> list[dict[str, Any]]:
    """从 ``tool_manager`` 按白名单筛选只读查询工具 Schema。"""
    if tool_manager is None or not allowed_names:
        return []
    get_tools = getattr(tool_manager, "get_openai_tools", None)
    if not callable(get_tools):
        return []
    try:
        all_tools = get_tools()
    except Exception:
        logger.debug("[独立智能体] 获取工具列表失败，降级为无工具模式", exc_info=True)
        return []
    if not isinstance(all_tools, list):
        return []

    allowed_set = {str(name).strip() for name in allowed_names if str(name).strip()}
    selected: list[dict[str, Any]] = []
    seen: set[str] = set()
    for schema in all_tools:
        if not isinstance(schema, dict):
            continue
        name = _tool_schema_name(schema)
        if not name or name not in allowed_set or name in seen:
            continue
        selected.append(schema)
        seen.add(name)
    return selected


_STANDALONE_POOL_RR_LOCK = threading.Lock()
_STANDALONE_POOL_RR_COUNTERS: dict[tuple[int, tuple[str, ...]], int] = {}


def resolve_standalone_model_config(
    model_config: Any,
    *,
    global_pool_enabled: bool = False,
) -> Any:
    """按模型池策略为独立智能体选择本轮生效的模型配置。

    ``default`` 策略返回主配置（与 :class:`ModelSelector` 保持一致）。
    """
    if model_config is None or not global_pool_enabled:
        return model_config
    pool = getattr(model_config, "pool", None)
    if pool is None or not getattr(pool, "enabled", False):
        return model_config
    raw_models = getattr(pool, "models", None)
    if not raw_models:
        return model_config
    models = [
        entry
        for entry in raw_models
        if entry is not None and str(getattr(entry, "model_name", "") or "").strip()
    ]
    if not models:
        return model_config

    strategy = str(getattr(pool, "strategy", "default") or "default").strip().lower()
    if strategy == "default":
        return model_config
    if strategy == "random":
        selected = random.choice(models)
    elif strategy == "round_robin":
        rr_key = (
            id(pool),
            tuple(str(getattr(entry, "model_name", "")) for entry in models),
        )
        with _STANDALONE_POOL_RR_LOCK:
            idx = _STANDALONE_POOL_RR_COUNTERS.get(rr_key, 0)
            selected = models[idx % len(models)]
            _STANDALONE_POOL_RR_COUNTERS[rr_key] = idx + 1
    else:
        return model_config

    if isinstance(selected, type(model_config)):
        return selected
    if isinstance(model_config, ChatModelConfig) and isinstance(
        selected, ModelPoolEntry
    ):
        return ModelSelector._entry_to_chat_config(selected, model_config)
    if isinstance(model_config, AgentModelConfig) and isinstance(
        selected, ModelPoolEntry
    ):
        return ModelSelector._entry_to_agent_config(selected, model_config)
    if is_dataclass(model_config) and not isinstance(model_config, type):
        target_fields = {f.name for f in fields(model_config)}
        overrides = {
            name: getattr(selected, name)
            for name in target_fields
            if name != "pool" and hasattr(selected, name)
        }
        if overrides:
            return replace(cast(Any, model_config), **overrides)
    return selected


def prepare_structured_tool_model_config(model_config: Any) -> Any:
    """为需要强制 tool call 的 Responses API 模型开启兼容模式（保留全部推理参数）。"""
    if get_api_mode(model_config) != API_MODE_RESPONSES:
        return model_config
    if is_dataclass(model_config) and not isinstance(model_config, type):
        return replace(
            cast(Any, model_config),
            responses_tool_choice_compat=True,
        )
    cloned = copy(model_config)
    setattr(cloned, "responses_tool_choice_compat", True)
    return cloned


def _extract_api_to_internal_map(result: dict[str, Any]) -> dict[str, str]:
    tool_name_map = result.get("_tool_name_map")
    if not isinstance(tool_name_map, dict):
        return {}
    raw_map = tool_name_map.get("api_to_internal")
    if not isinstance(raw_map, dict):
        return {}
    return {str(k): str(v) for k, v in raw_map.items()}


def _build_required_tool_choice(model_config: Any, tool_name: str) -> Any:
    if get_api_mode(model_config) == API_MODE_RESPONSES:
        return "required"
    return {
        "type": "function",
        "function": {"name": tool_name},
    }


def _resolve_request_kwargs(model_config: Any) -> dict[str, Any]:
    _ = model_config
    return {}


_HISTORY_SCOPED_TOOL_NAMES: Final[frozenset[str]] = frozenset(
    {
        "messages.get_recent_messages",
        "messages.get_messages_by_time",
    }
)

_GROUP_SCOPED_TOOL_NAMES: Final[frozenset[str]] = frozenset(
    {
        "group.get_member_info",
        "group.find_member",
    }
)


def _resolve_authorized_history_scope(
    tool_context: dict[str, Any],
) -> tuple[str, str] | None:
    """解析当前独立智能体唯一被授权读取的会话作用域 ``(msg_type, chat_id)``。"""
    ctx = RequestContext.current()
    if ctx is not None:
        request_type = str(ctx.request_type or "").strip().lower()
        if request_type == "group" and ctx.group_id is not None:
            return ("group", str(ctx.group_id).strip())
        if request_type == "private":
            identity = str(
                ctx.logical_identity
                or (ctx.user_id if ctx.user_id is not None else "")
                or (ctx.sender_id if ctx.sender_id is not None else "")
            ).strip()
            if identity:
                return ("private", identity)
        return None

    request_type = str(tool_context.get("request_type") or "").strip().lower()
    if request_type == "group" and tool_context.get("group_id") is not None:
        chat_id = str(tool_context.get("group_id")).strip()
        if chat_id:
            return ("group", chat_id)
    elif request_type == "private" or tool_context.get("is_private_chat"):
        raw_id = (
            tool_context.get("logical_identity")
            or tool_context.get("user_id")
            or tool_context.get("sender_id")
        )
        chat_id = str(raw_id or "").strip()
        if chat_id:
            return ("private", chat_id)
    return None


def _is_authorized_chat_ref(
    requested_chat_id: Any,
    requested_type: Any,
    *,
    expected_type: str,
    expected_chat_id: str,
    allowed_name: str,
) -> bool:
    norm_type = str(requested_type or "").strip().lower()
    norm_chat_id = str(requested_chat_id or "").strip()
    if norm_type != expected_type or not norm_chat_id:
        return False
    if norm_chat_id == expected_chat_id:
        return True
    if allowed_name and norm_chat_id == allowed_name:
        return True
    return False


class _ScopedHistoryManagerProxy:
    """仅允许读取授权会话的 history_manager 轻量代理。"""

    def __init__(
        self,
        target: Any,
        *,
        expected_type: str,
        expected_chat_id: str,
    ) -> None:
        self._target = target
        self._expected_type = expected_type
        self._expected_chat_id = expected_chat_id

    def _check_scope(self, chat_id: Any, msg_type: Any) -> None:
        if (
            str(msg_type or "").strip().lower() != self._expected_type
            or str(chat_id or "").strip() != self._expected_chat_id
        ):
            raise PermissionError(
                f"拒绝跨会话历史读取: type={msg_type!r} chat_id={chat_id!r}"
            )

    def get_recent(
        self,
        chat_id: str,
        msg_type: str,
        start: int = 0,
        end: int = 10,
    ) -> Any:
        self._check_scope(chat_id, msg_type)
        return self._target.get_recent(
            self._expected_chat_id, self._expected_type, start, end
        )


class _ScopedOneBotClientProxy:
    """仅允许查询授权群聊成员信息的 OneBot 客户端轻量代理。"""

    def __init__(self, target: Any, *, expected_group_id: str) -> None:
        self._target = target
        self._expected_group_id = expected_group_id

    def _check_group_scope(self, group_id: Any) -> None:
        if str(group_id).strip() != self._expected_group_id:
            raise PermissionError(
                f"拒绝跨群成员查询: group_id={group_id!r} "
                f"expected={self._expected_group_id!r}"
            )

    async def get_group_member_info(
        self,
        group_id: Any,
        user_id: Any,
        no_cache: bool = False,
    ) -> Any:
        self._check_group_scope(group_id)
        return await self._target.get_group_member_info(group_id, user_id, no_cache)

    async def get_group_member_list(self, group_id: Any) -> Any:
        self._check_group_scope(group_id)
        return await self._target.get_group_member_list(group_id)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._target, name)


def _resolve_authorized_attachment_scope(
    exec_context: dict[str, Any],
) -> str | None:
    """解析当前独立智能体被授权的附件/合并转发作用域键。"""
    ctx = RequestContext.current()
    if ctx is not None:
        return build_attachment_scope(
            group_id=ctx.group_id,
            user_id=ctx.user_id if ctx.user_id is not None else ctx.sender_id,
            request_type=ctx.request_type,
            webui_session=bool(
                ctx.metadata.get("webui_session", False)
                or exec_context.get("webui_session", False)
            ),
            logical_identity=ctx.logical_identity,
            logical_conversation_id=(
                str(
                    ctx.metadata.get("logical_conversation_id")
                    or exec_context.get("logical_conversation_id")
                    or ""
                ).strip()
                or None
            ),
        )

    get_scope = exec_context.get("get_scope_from_context")
    if callable(get_scope):
        try:
            resolved = get_scope(exec_context)
            if resolved:
                return str(resolved).strip() or None
        except Exception:
            logger.debug("[独立智能体] 从上下文解析附件作用域失败", exc_info=True)
    return scope_from_context(exec_context)


def _bind_history_scope(
    exec_context: dict[str, Any],
    *,
    expected_type: str,
    expected_chat_id: str,
) -> None:
    original_cb = exec_context.get("get_recent_messages_callback")
    if callable(original_cb):

        async def _scoped_get_recent(
            chat_id: str,
            msg_type: str,
            start: int,
            end: int,
        ) -> Any:
            if (
                str(msg_type or "").strip().lower() != expected_type
                or str(chat_id or "").strip() != expected_chat_id
            ):
                raise PermissionError(
                    f"拒绝跨会话历史读取: type={msg_type!r} chat_id={chat_id!r}"
                )
            return await original_cb(expected_chat_id, expected_type, start, end)

        exec_context["get_recent_messages_callback"] = _scoped_get_recent

    original_hm = exec_context.get("history_manager")
    if original_hm is not None:
        exec_context["history_manager"] = _ScopedHistoryManagerProxy(
            original_hm,
            expected_type=expected_type,
            expected_chat_id=expected_chat_id,
        )


async def _execute_readonly_tool_call(
    *,
    tool_manager: Any,
    tool_context: dict[str, Any],
    call_id: str,
    api_name: str,
    internal_name: str,
    raw_args: Any,
    allowed_names: frozenset[str],
    call_type: str,
) -> dict[str, Any]:
    if internal_name not in allowed_names:
        logger.warning(
            "[独立智能体][%s] 拒绝非白名单工具调用: internal=%s api=%s",
            call_type,
            internal_name,
            api_name,
        )
        return {
            "role": "tool",
            "tool_call_id": call_id,
            "name": api_name,
            "content": f"错误：工具 {internal_name} 未授权用于当前只读智能体。",
        }

    parsed_args = parse_tool_arguments(raw_args, logger=logger, tool_name=internal_name)
    exec_context = dict(tool_context)
    # 独立智能体工具调用在所有彩蛋模式（none/agent/tools/all/clean）下均禁止外发播报
    exec_context["suppress_tool_announcements"] = True
    exec_context["easter_egg_silent"] = True

    if internal_name in _HISTORY_SCOPED_TOOL_NAMES:
        scope = _resolve_authorized_history_scope(exec_context)
        if scope is None:
            return {
                "role": "tool",
                "tool_call_id": call_id,
                "name": api_name,
                "content": "错误：当前会话作用域缺失，拒绝读取历史消息。",
            }
        expected_type, expected_chat_id = scope
        allowed_name = str(
            exec_context.get("group_name")
            if expected_type == "group"
            else exec_context.get("sender_name") or ""
        ).strip()
        if not _is_authorized_chat_ref(
            parsed_args.get("chat_id"),
            parsed_args.get("type"),
            expected_type=expected_type,
            expected_chat_id=expected_chat_id,
            allowed_name=allowed_name,
        ):
            logger.warning(
                "[独立智能体][%s] 拒绝跨会话历史读取: tool=%s req_type=%r req_chat=%r expected=%s:%s",
                call_type,
                internal_name,
                parsed_args.get("type"),
                parsed_args.get("chat_id"),
                expected_type,
                expected_chat_id,
            )
            return {
                "role": "tool",
                "tool_call_id": call_id,
                "name": api_name,
                "content": "错误：仅允许读取当前授权会话的历史消息。",
            }
        parsed_args = {
            **parsed_args,
            "type": expected_type,
            "chat_id": expected_chat_id,
        }
        _bind_history_scope(
            exec_context,
            expected_type=expected_type,
            expected_chat_id=expected_chat_id,
        )
    elif internal_name in _GROUP_SCOPED_TOOL_NAMES:
        scope = _resolve_authorized_history_scope(exec_context)
        if scope is None or scope[0] != "group" or not scope[1]:
            return {
                "role": "tool",
                "tool_call_id": call_id,
                "name": api_name,
                "content": "错误：当前会话不是已授权的群聊，拒绝查询群成员信息。",
            }
        expected_group_id = scope[1]
        raw_group_id = parsed_args.get("group_id")
        if (
            raw_group_id is not None
            and str(raw_group_id).strip() != ""
            and str(raw_group_id).strip() != expected_group_id
        ):
            logger.warning(
                "[独立智能体][%s] 拒绝跨群成员查询: tool=%s req_group=%r expected=%s",
                call_type,
                internal_name,
                raw_group_id,
                expected_group_id,
            )
            return {
                "role": "tool",
                "tool_call_id": call_id,
                "name": api_name,
                "content": "错误：仅允许查询当前授权群聊的成员信息。",
            }
        exec_context["group_id"] = (
            int(expected_group_id) if expected_group_id.isdigit() else expected_group_id
        )
        original_onebot = exec_context.get("onebot_client")
        if original_onebot is not None:
            exec_context["onebot_client"] = _ScopedOneBotClientProxy(
                original_onebot,
                expected_group_id=expected_group_id,
            )
    elif internal_name == "messages.get_forward_msg":
        ref = str(parsed_args.get("message_id") or parsed_args.get("uid") or "").strip()
        if not ref.startswith("forward_"):
            logger.warning(
                "[独立智能体][%s] 拒绝未登记原始合并转发引用: ref=%r",
                call_type,
                ref,
            )
            return {
                "role": "tool",
                "tool_call_id": call_id,
                "name": api_name,
                "content": (
                    "错误：独立智能体仅允许读取当前会话已登记的合并转发 UID（forward_...），"
                    "拒绝使用未登记的原始转发引用。"
                ),
            }
        scope_key = _resolve_authorized_attachment_scope(exec_context)
        registry = exec_context.get("attachment_registry")
        resolve_fn = getattr(registry, "resolve", None)
        if not scope_key or not callable(resolve_fn):
            return {
                "role": "tool",
                "tool_call_id": call_id,
                "name": api_name,
                "content": "错误：当前会话合并转发作用域或附件注册表不可用，拒绝读取。",
            }
        record = resolve_fn(ref, scope_key)
        if (
            record is None
            or getattr(record, "media_type", "") != "forward"
            or not str(getattr(record, "source_ref", "") or "").strip()
        ):
            logger.warning(
                "[独立智能体][%s] 拒绝未授权合并转发 UID: ref=%r scope=%r",
                call_type,
                ref,
                scope_key,
            )
            return {
                "role": "tool",
                "tool_call_id": call_id,
                "name": api_name,
                "content": "错误：合并转发 UID 不可用或不属于当前授权会话。",
            }
        exec_context["get_scope_from_context"] = lambda _ctx, _s=scope_key: _s
        exec_context["readonly_forward_lookup"] = True

    if tool_manager is None or not callable(
        getattr(tool_manager, "execute_tool", None)
    ):
        return {
            "role": "tool",
            "tool_call_id": call_id,
            "name": api_name,
            "content": "错误：当前环境工具执行器不可用。",
        }

    try:
        output = await tool_manager.execute_tool(
            internal_name,
            parsed_args,
            exec_context,
        )
        content = str(output) if output is not None else ""
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.warning(
            "[独立智能体][%s] 只读工具执行失败: tool=%s err=%s",
            call_type,
            internal_name,
            exc,
        )
        content = f"工具调用失败：{exc}"

    return {
        "role": "tool",
        "tool_call_id": call_id,
        "name": api_name,
        "content": content,
    }


async def run_standalone_tool_loop(
    *,
    requester: Any,
    model_config: Any,
    messages: list[dict[str, Any]],
    call_type: str,
    max_tokens: int,
    max_retries: int,
    timeout_seconds: float,
    max_tool_iterations: int,
    readonly_tools: list[dict[str, Any]],
    tool_manager: Any,
    tool_context: dict[str, Any],
    submit_tool: dict[str, Any] | None = None,
    submit_tool_name: str | None = None,
    queued_llm_call: Callable[..., Awaitable[dict[str, Any]]] | None = None,
    queue_lane: str | None = None,
    queue_key: str | None = None,
) -> tuple[dict[str, Any] | None, str]:
    """运行受控多轮只读工具循环。

    - 若提供 ``submit_tool`` 与 ``submit_tool_name``：返回 ``(submitted_args, "")``；
    - 否则（如润色智能体）：返回 ``(None, final_text)``。
    """
    allowed_names = frozenset(
        name for schema in readonly_tools if (name := _tool_schema_name(schema))
    )
    safe_max_iters = max(0, int(max_tool_iterations))
    safe_timeout = max(1.0, float(timeout_seconds))
    working_messages = list(messages)
    effective_config = (
        prepare_structured_tool_model_config(model_config)
        if submit_tool is not None
        else model_config
    )
    capture_reasoning = bool(
        getattr(effective_config, "thinking_tool_call_compat", False)
        or getattr(effective_config, "reasoning_content_replay", True)
    )
    request_kwargs = _resolve_request_kwargs(effective_config)

    async def _run() -> tuple[dict[str, Any] | None, str]:
        transport_state: dict[str, Any] | None = None
        total_rounds = safe_max_iters + 1
        for round_index in range(total_rounds):
            is_final_round = round_index >= safe_max_iters
            if submit_tool is not None and submit_tool_name:
                if is_final_round or not readonly_tools:
                    tools_to_send: list[dict[str, Any]] | None = [submit_tool]
                    tool_choice: Any = _build_required_tool_choice(
                        effective_config, submit_tool_name
                    )
                else:
                    tools_to_send = [*readonly_tools, submit_tool]
                    tool_choice = "auto"
            elif is_final_round or not readonly_tools:
                tools_to_send = None
                tool_choice = None
            else:
                tools_to_send = list(readonly_tools)
                tool_choice = "auto"

            if callable(queued_llm_call):
                queued_kwargs: dict[str, Any] = {
                    "model_config": effective_config,
                    "messages": working_messages,
                    "tools": tools_to_send,
                    "tool_choice": (
                        tool_choice if tools_to_send is not None else "auto"
                    ),
                    "call_type": call_type,
                    "max_tokens": max_tokens,
                    "transport_state": transport_state,
                    "queue_lane": queue_lane,
                    "skip_prefetch_tools": True,
                }
                if queue_key is not None:
                    queued_kwargs["queue_key"] = queue_key
                result = await queued_llm_call(**queued_kwargs)
            else:
                call_kwargs: dict[str, Any] = dict(request_kwargs)
                if transport_state is not None:
                    call_kwargs["transport_state"] = transport_state
                if tools_to_send is not None:
                    call_kwargs["tools"] = tools_to_send
                    call_kwargs["tool_choice"] = tool_choice

                result = await request_with_http_retries(
                    requester.request,
                    model_config=effective_config,
                    messages=working_messages,
                    max_tokens=max_tokens,
                    call_type=call_type,
                    max_retries=max(0, int(max_retries)),
                    log_prefix=f"[独立智能体:{call_type}]",
                    log=logger,
                    **call_kwargs,
                )

            if not isinstance(result, dict):
                raise ValueError(f"{call_type} 模型响应类型非法")

            next_state = result.get("_transport_state")
            transport_state = next_state if isinstance(next_state, dict) else None
            api_to_internal = _extract_api_to_internal_map(result)

            choices = result.get("choices")
            if not isinstance(choices, list) or not choices:
                raise ValueError(f"{call_type} 响应缺少 choices")
            message = (
                choices[0].get("message") if isinstance(choices[0], dict) else None
            )
            if not isinstance(message, dict):
                raise ValueError(f"{call_type} 响应缺少 message")
            finish_reason = (
                str(choices[0].get("finish_reason") or "").strip().lower()
                if isinstance(choices[0], dict)
                else ""
            )

            content = str(message.get("content") or "")
            raw_tool_calls = message.get("tool_calls")
            tool_calls = raw_tool_calls if isinstance(raw_tool_calls, list) else []

            if submit_tool is not None and submit_tool_name:
                if not tool_calls:
                    if is_final_round:
                        if finish_reason in {"length", "max_tokens"}:
                            raise RuntimeError(
                                f"{call_type} 提交结果被长度截断 (finish_reason={finish_reason})"
                            )
                        parsed = extract_required_tool_call_arguments(
                            result,
                            expected_tool_name=submit_tool_name,
                            stage=call_type,
                            logger=logger,
                        )
                        return parsed, ""
                    assistant_msg: dict[str, Any] = {
                        "role": "assistant",
                        "content": content,
                    }
                    copy_transport_message_metadata(
                        message,
                        assistant_msg,
                        include_readable_reasoning=capture_reasoning,
                    )
                    working_messages.append(assistant_msg)
                    working_messages.append(
                        {
                            "role": "user",
                            "content": (
                                f"请不要直接输出纯文本；如需查证请调用提供的只读工具，"
                                f"否则请立即调用 {submit_tool_name} 提交最终结果。"
                            ),
                        }
                    )
                    continue

                for tool_call in tool_calls:
                    if not isinstance(tool_call, dict):
                        continue
                    function = tool_call.get("function")
                    if not isinstance(function, dict):
                        continue
                    api_name = str(function.get("name") or "").strip()
                    internal_name = api_to_internal.get(api_name, api_name)
                    if internal_name == submit_tool_name:
                        if finish_reason in {"length", "max_tokens"}:
                            raise RuntimeError(
                                f"{call_type} 提交结果被长度截断 (finish_reason={finish_reason})"
                            )
                        parsed = parse_tool_arguments(
                            function.get("arguments"),
                            logger=logger,
                            tool_name=submit_tool_name,
                        )
                        return parsed, ""

                if is_final_round:
                    if finish_reason in {"length", "max_tokens"}:
                        raise RuntimeError(
                            f"{call_type} 提交结果被长度截断 (finish_reason={finish_reason})"
                        )
                    parsed = extract_required_tool_call_arguments(
                        result,
                        expected_tool_name=submit_tool_name,
                        stage=call_type,
                        logger=logger,
                    )
                    return parsed, ""
            elif not tool_calls:
                if finish_reason in {"length", "max_tokens"}:
                    raise RuntimeError(
                        f"{call_type} 输出被长度截断 (finish_reason={finish_reason})"
                    )
                return None, content
            elif is_final_round:
                raise RuntimeError(
                    f"{call_type} 在最终轮（工具预算已耗尽）仍返回工具调用，拒绝执行"
                )

            assistant_tool_msg: dict[str, Any] = {
                "role": "assistant",
                "content": content,
                "tool_calls": tool_calls,
            }
            copy_transport_message_metadata(
                message,
                assistant_tool_msg,
                include_readable_reasoning=capture_reasoning,
            )
            working_messages.append(assistant_tool_msg)

            pending_tasks = []
            for tool_call in tool_calls:
                if not isinstance(tool_call, dict):
                    continue
                call_id = str(tool_call.get("id") or "")
                function = tool_call.get("function")
                if not isinstance(function, dict):
                    continue
                api_name = str(function.get("name") or "").strip()
                internal_name = api_to_internal.get(api_name, api_name)
                pending_tasks.append(
                    _execute_readonly_tool_call(
                        tool_manager=tool_manager,
                        tool_context=tool_context,
                        call_id=call_id,
                        api_name=api_name,
                        internal_name=internal_name,
                        raw_args=function.get("arguments"),
                        allowed_names=allowed_names,
                        call_type=call_type,
                    )
                )

            if pending_tasks:
                tool_responses = await asyncio.gather(*pending_tasks)
                working_messages.extend(tool_responses)

        raise RuntimeError(f"{call_type} 未在限定轮次内收敛")

    return await asyncio.wait_for(_run(), timeout=safe_timeout)


__all__ = [
    "READONLY_JUDGE_TOOL_NAMES",
    "READONLY_POLISH_TOOL_NAMES",
    "READONLY_SILENT_MEMORY_TOOL_NAMES",
    "build_history_archive_block",
    "build_standalone_context_messages",
    "collect_readonly_tools",
    "extract_current_batch_xml",
    "normalize_project_name_spelling",
    "prepare_structured_tool_model_config",
    "resolve_standalone_model_config",
    "run_standalone_tool_loop",
]
