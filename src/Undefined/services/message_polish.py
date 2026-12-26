"""外发消息人格润色服务：特殊片段占位符保护、保真校验与只读工具查询。"""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Awaitable, Callable, Sequence
import json
import logging
import re
from typing import Any, Final

from Undefined.context import RequestContext
from Undefined.services.queue_manager import QUEUE_KEY_MESSAGE_POLISH
from Undefined.services.standalone_agent_runtime import (
    READONLY_POLISH_TOOL_NAMES,
    build_standalone_context_messages,
    collect_readonly_tools,
    extract_current_batch_xml,
    normalize_project_name_spelling,
    resolve_standalone_model_config,
    run_standalone_tool_loop,
)
from Undefined.utils.coerce import safe_int
from Undefined.utils.resources import read_text_resource

logger = logging.getLogger(__name__)

PROTECTED_TOKEN_PREFIX: Final[str] = "⟦U_KEEP_"
DEFAULT_POLISH_PROMPT_PATH: Final[str] = "res/prompts/message_polish.xml"

# 按优先级从外层容器到内层字面量顺序保护：
# 1) Fenced code -> 2) Inline code -> 3) 附件/图片/转发标签 -> 4) CQ 码/@提及 -> 5) 平衡括号 URL
# 行内代码必须优先于 URL/标签，确保 `` `https://...` `` 等嵌套结构单次还原不出现嵌套占位符。
_PROTECTED_PATTERNS: Final[tuple[re.Pattern[str], ...]] = (
    # 1. Fenced code blocks
    re.compile(r"```[\s\S]*?```"),
    # 2. Inline code
    re.compile(r"`[^`\n]+`"),
    # 3. Attachment / image / forward tags
    re.compile(
        r"<attachment\b[^>]*?/?>|<pic\b[^>]*?/?>|<forward\b[^>]*?/?>",
        re.IGNORECASE,
    ),
    # 4. CQ codes and @ mentions (including brace-compatible [@{qq}])
    re.compile(r"\[CQ:[^\]]+\]|\[@\{?\d+\}?\]"),
)

_URL_SCHEME_RE: Final[re.Pattern[str]] = re.compile(r"https?://")
_URL_HARD_STOP_CHARS: Final[frozenset[str]] = frozenset(
    "<>\"'，。！？；：、]】｝〕》」』”’"
)
_URL_TRAILING_PUNCT: Final[str] = ".,;:!?"

_ACTIVE_TRANSPORT_SYNTAX_RE: Final[re.Pattern[str]] = re.compile(
    r"<attachment\b[^>]*?/?>|<pic\b[^>]*?/?>|<forward\b[^>]*?/?>|\[CQ:[^\]]+\]|\[@\{?\d+\}?\]",
    re.IGNORECASE,
)

_TOKEN_RE: Final[re.Pattern[str]] = re.compile(r"⟦U_KEEP_\d+⟧")


def _trim_url_candidate(raw: str) -> str:
    """单遍 O(N) 裁剪 URL 候选串末尾的非 URL 标点及不匹配的括号，保留成对平衡的 ASCII/中文括号。"""
    ascii_depth = 0
    cjk_depth = 0
    matched_ascii_closers: set[int] = set()
    matched_cjk_closers: set[int] = set()
    for idx, ch in enumerate(raw):
        if ch == "(":
            ascii_depth += 1
        elif ch == ")" and ascii_depth > 0:
            ascii_depth -= 1
            matched_ascii_closers.add(idx)
        elif ch == "（":
            cjk_depth += 1
        elif ch == "）" and cjk_depth > 0:
            cjk_depth -= 1
            matched_cjk_closers.add(idx)

    end = len(raw)
    while end > 0:
        last_idx = end - 1
        last = raw[last_idx]
        if last in _URL_TRAILING_PUNCT or last in {"(", "（"}:
            end -= 1
            continue
        if last == ")" and last_idx not in matched_ascii_closers:
            end -= 1
            continue
        if last == "）" and last_idx not in matched_cjk_closers:
            end -= 1
            continue
        break
    return raw[:end]


def _is_emoticon_open_paren(text: str, pos: int) -> bool:
    return pos > 0 and text[pos - 1] in {":", ";", "="}


def _advance_ascii_wrapper_depth(
    text: str,
    start: int,
    end: int,
    depth: int,
    *,
    scheme_start: int | None = None,
) -> int:
    """增量维护非颜文字 ASCII 左括号嵌套深度（单遍 O(N)）；紧贴 URL 的 ``(`` 始终视作外层括号。"""
    for idx in range(start, end):
        ch = text[idx]
        if ch == "(":
            is_direct_url_wrapper = scheme_start is not None and idx + 1 == scheme_start
            if is_direct_url_wrapper or not _is_emoticon_open_paren(text, idx):
                depth += 1
        elif ch == ")" and depth > 0:
            depth -= 1
    return depth


def _is_ascii_url_continuation(text: str, idx: int) -> bool:
    """判断右括号后紧邻的字符是否仍属于 URL 字面量主体。"""
    if idx >= len(text) or _TOKEN_RE.match(text, idx) is not None:
        return False
    ch = text[idx]
    if not ch.isascii() or ch.isspace():
        return False
    if ch in _URL_HARD_STOP_CHARS or ch in _URL_TRAILING_PUNCT:
        return False
    return True


def _scan_url_end(
    text: str,
    start: int,
    *,
    enclosed_by_ascii_paren: bool = False,
) -> int:
    """从协议头之后扫描 URL 结束位置：保留成对平衡的 ASCII/中文括号及 URL 内部字面量右括号。"""
    idx = start
    length = len(text)
    ascii_paren = 0
    cjk_paren = 0
    while idx < length:
        if _TOKEN_RE.match(text, idx) is not None:
            break
        ch = text[idx]
        if ch.isspace() or ch in _URL_HARD_STOP_CHARS:
            break
        if ch == "(":
            ascii_paren += 1
        elif ch == ")":
            if ascii_paren == 0:
                if not enclosed_by_ascii_paren and _is_ascii_url_continuation(
                    text, idx + 1
                ):
                    idx += 1
                    continue
                break
            ascii_paren -= 1
        elif ch == "（":
            cjk_paren += 1
        elif ch == "）":
            if cjk_paren == 0:
                break
            cjk_paren -= 1
        idx += 1
    return idx


def _protect_urls(
    text: str,
    register_token: Callable[[str], str],
) -> str:
    parts: list[str] = []
    pos = 0
    wrapper_depth = 0
    while True:
        scheme_match = _URL_SCHEME_RE.search(text, pos)
        if scheme_match is None:
            break
        start = scheme_match.start()
        wrapper_depth = _advance_ascii_wrapper_depth(
            text, pos, start, wrapper_depth, scheme_start=start
        )
        end = _scan_url_end(
            text,
            scheme_match.end(),
            enclosed_by_ascii_paren=wrapper_depth > 0,
        )
        raw_url = text[start:end]
        trimmed = _trim_url_candidate(raw_url)
        if len(trimmed) <= len(scheme_match.group(0)):
            parts.append(text[pos:end])
            pos = end
            continue
        trailing = raw_url[len(trimmed) :]
        parts.append(text[pos:start])
        parts.append(register_token(trimmed))
        parts.append(trailing)
        wrapper_depth = _advance_ascii_wrapper_depth(
            trailing, 0, len(trailing), wrapper_depth
        )
        pos = end
    parts.append(text[pos:])
    return "".join(parts)


def protect_special_segments(text: str) -> tuple[str, dict[str, str]]:
    """将代码块、行内代码、附件/图片/转发标签、CQ 码、@提及与 URL 替换为占位符。"""
    if not text:
        return "", {}

    tokens: dict[str, str] = {}
    protected = text
    next_index = 0

    def _register(value: str) -> str:
        nonlocal next_index
        while True:
            key = f"{PROTECTED_TOKEN_PREFIX}{next_index}⟧"
            next_index += 1
            if key not in tokens and key not in protected:
                tokens[key] = value
                return key

    def _replace(match: re.Match[str]) -> str:
        return _register(match.group(0))

    for pattern in _PROTECTED_PATTERNS:
        protected = pattern.sub(_replace, protected)

    protected = _protect_urls(protected, _register)
    return protected, tokens


def _is_structured_json_payload(text: str) -> bool:
    stripped = text.strip()
    if not stripped or stripped[0] not in "{[":
        return False
    try:
        parsed = json.loads(stripped)
    except RecursionError:
        return True
    except (ValueError, TypeError):
        return False
    return isinstance(parsed, (dict, list))


def has_polishable_prose(protected_text: str, tokens: dict[str, str]) -> bool:
    """移除受保护占位符、空白与标点后，判断是否仍存在需要润色的自然语言文字。"""
    if not protected_text:
        return False
    remaining = protected_text
    for key in tokens:
        remaining = remaining.replace(key, "")
    stripped = remaining.strip()
    if not stripped:
        return False
    if _is_structured_json_payload(stripped):
        return False
    if not tokens and _is_structured_json_payload(protected_text):
        return False
    # 仅字母/汉字视为自然语言正文；纯数字、时间戳、金额、百分比与标点直接跳过
    return any(ch.isalpha() for ch in stripped)


def restore_special_segments(
    polished: str,
    tokens: dict[str, str],
    *,
    expected_sequence: Sequence[str] | None = None,
    original_draft: str | None = None,
) -> str | None:
    """校验占位符完整性、顺序与无新增主动传输语法后，单次安全还原受保护片段。

    校验规则：
    - ``polished``（未还原前）不得新增任何附件/图片/转发标签、CQ 码或 ``[@qq]`` 提及；
    - ``polished`` 中不得出现任何不在 ``tokens`` 中的未知 ``⟦U_KEEP_N⟧`` 占位符；
    - 若提供 ``expected_sequence``，占位符出现顺序与次数必须与源草稿严格一致；
      否则退回校验 ``tokens`` 中的每个占位符恰好出现 1 次；
    - 还原后的最终文本中主动传输语法序列必须与源草稿（或受保护片段自身）完全一致，
      防止润色文本与占位符内容拼接出新的 CQ 码、提及或标签；
    - 校验失败返回 ``None``。
    """
    if _ACTIVE_TRANSPORT_SYNTAX_RE.search(polished):
        return None

    found = _TOKEN_RE.findall(polished)
    if any(token not in tokens for token in found):
        return None

    if expected_sequence is not None:
        if found != list(expected_sequence):
            return None
    elif tokens:
        counts = Counter(found)
        if any(counts.get(key, 0) != 1 for key in tokens):
            return None

    if not tokens:
        return polished

    restored = _TOKEN_RE.sub(lambda match: tokens[match.group(0)], polished)
    expected_transport = (
        _ACTIVE_TRANSPORT_SYNTAX_RE.findall(original_draft)
        if original_draft is not None
        else [
            match
            for tok in found
            for match in _ACTIVE_TRANSPORT_SYNTAX_RE.findall(tokens[tok])
        ]
    )
    if _ACTIVE_TRANSPORT_SYNTAX_RE.findall(restored) != expected_transport:
        return None
    return restored


def infer_polish_channel(
    context: dict[str, Any] | None,
    *,
    default: str = "qq_group",
) -> str:
    """根据运行上下文推断润色排版频道标识。"""
    if isinstance(context, dict):
        if context.get("webui_session"):
            return "webui"
        if str(context.get("logical_identity") or "").strip():
            return "logical"
        if str(context.get("channel") or "").strip().lower() == "wechat":
            return "wechat"
        request_type = str(context.get("request_type") or "").strip().lower()
        if request_type == "private" or context.get("is_private_chat"):
            return "qq_private"
        if request_type == "group":
            return "qq_group"
    return default


def _resolve_max_tokens(model_config: Any) -> int:
    raw = getattr(model_config, "max_tokens", 4096)
    if isinstance(raw, bool):
        return 4096
    try:
        return int(raw)
    except (TypeError, ValueError):
        return 4096


def _build_polish_user_content(
    *,
    current_batch_xml: str,
    protected_draft: str,
    channel: str,
) -> str:
    return (
        "【当前输入批次】（仅用于理解语境与对方语气，不要重新回答）\n"
        "<current_input_batch>\n"
        f"{current_batch_xml or '（无）'}\n"
        "</current_input_batch>\n\n"
        "【待润色外发草稿】\n"
        f'<outbound_draft channel="{channel}">\n'
        f"{protected_draft}\n"
        "</outbound_draft>\n\n"
        "请严格保留所有 ⟦U_KEEP_N⟧ 占位符与全部事实边界，仅输出润色后的最终正文。"
    )


class MessagePolishService:
    """独立外发消息人格润色服务。"""

    def __init__(
        self,
        config_getter: Callable[[], Any],
        requester: Any,
        *,
        tool_manager: Any = None,
        memory_storage: Any = None,
        end_summaries_getter: Callable[[], Any] | None = None,
        queued_llm_call: Callable[..., Awaitable[dict[str, Any]]] | None = None,
        prompt_path: str = DEFAULT_POLISH_PROMPT_PATH,
    ) -> None:
        self._config_getter = config_getter
        self._requester = requester
        self._tool_manager = tool_manager
        self._memory_storage = memory_storage
        self._end_summaries_getter = end_summaries_getter
        self._queued_llm_call = queued_llm_call
        self._prompt_path = prompt_path

    def _load_system_prompt(self) -> str:
        return read_text_resource(self._prompt_path)

    def _resolve_current_batch_xml(self, context: dict[str, Any]) -> str:
        explicit = str(context.get("current_input_batch_xml") or "").strip()
        if explicit:
            return explicit
        question = str(context.get("current_question") or "").strip()
        if not question:
            return ""
        return extract_current_batch_xml(question)

    def _resolve_recent_messages(
        self,
        context: dict[str, Any],
        recent_messages_limit: int,
    ) -> list[dict[str, Any]] | None:
        snapshot = context.get("recent_messages_snapshot")
        if isinstance(snapshot, list):
            return [item for item in snapshot if isinstance(item, dict)]

        if recent_messages_limit <= 0:
            return []

        history_manager = context.get("history_manager")
        get_recent = getattr(history_manager, "get_recent", None)
        if not callable(get_recent):
            return None

        request_type = str(context.get("request_type") or "").strip().lower()
        group_id = context.get("group_id")
        user_id = context.get("user_id")
        try:
            if (request_type == "private" or context.get("is_private_chat")) and (
                user_id is not None
            ):
                rows = get_recent(str(user_id), "private", 0, recent_messages_limit)
            elif group_id is not None:
                rows = get_recent(str(group_id), "group", 0, recent_messages_limit)
            elif user_id is not None:
                rows = get_recent(str(user_id), "private", 0, recent_messages_limit)
            else:
                return None
            if isinstance(rows, list):
                return [item for item in rows if isinstance(item, dict)]
        except Exception:
            logger.debug("[消息润色] 读取最近历史失败，降级为空列表", exc_info=True)
            return []
        return None

    async def polish(
        self,
        draft: str,
        *,
        channel: str | None = None,
        context: dict[str, Any] | None = None,
    ) -> str:
        """按人格与频道排版规则润色外发草稿；任何异常或校验失败均安全回退原文。"""
        cfg_root = self._config_getter()
        enabled_getter = getattr(cfg_root, "message_polish_enabled", None)
        if not callable(enabled_getter) or not enabled_getter():
            return draft
        if not str(draft or "").strip():
            return draft

        ctx = dict(context) if isinstance(context, dict) else {}
        polish_cfg = getattr(cfg_root, "message_polish", None)
        resolved_channel = (channel or infer_polish_channel(ctx)).strip() or (
            "qq_group"
        )
        explicit_channel = (channel or "").strip().lower()
        raw_req_type = str(ctx.get("request_type") or "").strip().lower()
        if explicit_channel == "qq_group":
            is_private_target = False
        elif explicit_channel in {"qq_private", "wechat", "webui"}:
            is_private_target = True
        else:
            is_private_target = bool(ctx.get("is_private_chat")) or (
                raw_req_type == "private"
            )

        current_ctx = RequestContext.current()
        target_gid = safe_int(ctx.get("group_id"))
        if (
            not is_private_target
            and (target_gid is None or target_gid <= 0)
            and current_ctx is not None
            and current_ctx.request_type == "group"
            and current_ctx.group_id
        ):
            target_gid = safe_int(current_ctx.group_id)

        target_uid = safe_int(ctx.get("user_id"))
        if (
            is_private_target
            and (target_uid is None or target_uid <= 0)
            and current_ctx is not None
            and current_ctx.request_type == "private"
            and current_ctx.user_id
        ):
            target_uid = safe_int(current_ctx.user_id)

        if polish_cfg is not None:
            if not is_private_target and target_gid is not None and target_gid > 0:
                is_group_allowed_fn = getattr(polish_cfg, "is_group_allowed", None)
                if callable(is_group_allowed_fn) and not is_group_allowed_fn(
                    target_gid
                ):
                    return draft
            elif (
                (is_private_target or target_gid is None or target_gid <= 0)
                and target_uid is not None
                and target_uid > 0
            ):
                is_private_allowed_fn = getattr(polish_cfg, "is_private_allowed", None)
                if callable(is_private_allowed_fn) and not is_private_allowed_fn(
                    target_uid
                ):
                    return draft

        try:
            protected, tokens = protect_special_segments(draft)
            if not has_polishable_prose(protected, tokens):
                return draft
            # 按源文本实际出现顺序记录占位符序列（不依赖分配编号大小）
            expected_sequence = _TOKEN_RE.findall(protected)

            timeout_seconds = float(
                getattr(polish_cfg, "timeout_seconds", 30.0) or 30.0
            )
            max_tool_iterations = int(
                getattr(polish_cfg, "max_tool_iterations", 2)
                if polish_cfg is not None
                else 2
            )
            recent_messages_limit = int(
                getattr(polish_cfg, "recent_messages_limit", 8)
                if polish_cfg is not None
                else 8
            )
            model_config = getattr(cfg_root, "message_polish_model", None) or getattr(
                cfg_root, "chat_model", None
            )
            if model_config is None:
                logger.warning("[消息润色] 未找到可用模型配置，回退原文")
                return draft
            if (
                not is_private_target
                and target_gid is not None
                and target_gid > 0
                and hasattr(model_config, "resolve_for_group")
            ):
                model_config = model_config.resolve_for_group(target_gid)
            elif (
                is_private_target
                and target_uid is not None
                and target_uid > 0
                and hasattr(model_config, "resolve_for_private")
            ):
                model_config = model_config.resolve_for_private(target_uid)
            model_config = resolve_standalone_model_config(
                model_config,
                global_pool_enabled=bool(
                    getattr(cfg_root, "model_pool_enabled", False)
                ),
            )

            max_retries = max(
                0, int(getattr(cfg_root, "ai_request_max_retries", 0) or 0)
            )
            max_tokens = _resolve_max_tokens(model_config)
            bot_qq = int(getattr(cfg_root, "bot_qq", 0) or 0)

            current_batch_xml = self._resolve_current_batch_xml(ctx)
            recent_messages = self._resolve_recent_messages(ctx, recent_messages_limit)
            memory_storage = (
                self._memory_storage
                if self._memory_storage is not None
                else ctx.get("memory_storage")
            )

            system_prompt = self._load_system_prompt()
            user_content = _build_polish_user_content(
                current_batch_xml=current_batch_xml,
                protected_draft=protected,
                channel=resolved_channel,
            )
            messages = build_standalone_context_messages(
                system_prompt=system_prompt,
                bot_qq=bot_qq,
                current_batch_xml=current_batch_xml,
                recent_messages=recent_messages,
                recent_messages_limit=recent_messages_limit,
                memory_storage=memory_storage,
                end_summaries=None,
                include_end_summaries=False,
                user_content=user_content,
            )
            readonly_tools = collect_readonly_tools(
                self._tool_manager, READONLY_POLISH_TOOL_NAMES
            )
            tool_context = dict(ctx)
            tool_context.pop("polish_message_callback", None)
            tool_context.pop("cognitive_service", None)

            _, final_text = await run_standalone_tool_loop(
                requester=self._requester,
                model_config=model_config,
                messages=messages,
                call_type="message_polish",
                max_tokens=max_tokens,
                max_retries=max_retries,
                timeout_seconds=timeout_seconds,
                max_tool_iterations=max_tool_iterations,
                readonly_tools=readonly_tools,
                tool_manager=self._tool_manager,
                tool_context=tool_context,
                submit_tool=None,
                queued_llm_call=self._queued_llm_call,
                queue_key=QUEUE_KEY_MESSAGE_POLISH,
            )

            polished_text = final_text.strip()
            if not polished_text:
                logger.warning(
                    "[消息润色] 模型返回空白正文，回退原文: channel=%s",
                    resolved_channel,
                )
                return draft

            # 先对自然语言与占位符骨架做项目名归一化，避免误改受保护代码块/URL 内容
            normalized_text = normalize_project_name_spelling(polished_text)
            restored = restore_special_segments(
                normalized_text,
                tokens,
                expected_sequence=expected_sequence,
                original_draft=draft,
            )
            if restored is None:
                logger.warning(
                    "[消息润色] 占位符完整性校验失败，回退原文: channel=%s token_count=%s",
                    resolved_channel,
                    len(tokens),
                )
                return draft
            return restored
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning(
                "[消息润色] 润色失败，回退原文: channel=%s err=%s",
                resolved_channel,
                exc,
            )
            return draft


__all__ = [
    "DEFAULT_POLISH_PROMPT_PATH",
    "PROTECTED_TOKEN_PREFIX",
    "MessagePolishService",
    "has_polishable_prose",
    "infer_polish_channel",
    "protect_special_segments",
    "restore_special_segments",
]
