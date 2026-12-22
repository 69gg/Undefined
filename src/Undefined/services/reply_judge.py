"""群聊并发回复双评服务（Fail-Open 双模型一致否决制）。"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
import logging
import time
from typing import Any, Final

from Undefined.services.standalone_agent_runtime import (
    READONLY_JUDGE_TOOL_NAMES,
    build_standalone_context_messages,
    collect_readonly_tools,
    normalize_project_name_spelling,
    run_standalone_tool_loop,
)
from Undefined.utils.coerce import safe_int
from Undefined.utils.resources import read_text_resource

logger = logging.getLogger(__name__)

_SUBMIT_TOOL_NAME: Final[str] = "submit_reply_judge_decision"
_VALID_CONFIDENCES: Final[frozenset[str]] = frozenset({"high", "medium", "low"})
_DEFAULT_TIMEOUT_SECONDS: Final[float] = 30.0
_DEFAULT_MAX_TOOL_ITERATIONS: Final[int] = 2
_DEFAULT_RECENT_MESSAGES_LIMIT: Final[int] = 12
_DEFAULT_MAX_RETRIES: Final[int] = 2
_MIN_MAX_TOKENS: Final[int] = 256
_DEFAULT_MAX_TOKENS: Final[int] = 512
_MAX_MAX_TOKENS: Final[int] = 2048

_REPLY_JUDGE_TOOL: Final[dict[str, Any]] = {
    "type": "function",
    "function": {
        "name": _SUBMIT_TOOL_NAME,
        "description": "提交群聊回复双评的最终结构化判定结果。",
        "parameters": {
            "type": "object",
            "properties": {
                "should_reply": {
                    "type": "boolean",
                    "description": "是否需要进入主对话流程回复当前输入批次。",
                },
                "confidence": {
                    "type": "string",
                    "enum": ["high", "medium", "low"],
                    "description": "判定置信度。",
                },
                "reason": {
                    "type": "string",
                    "description": "简短中文理由，点明核心证据。",
                },
            },
            "required": ["should_reply", "confidence", "reason"],
        },
    },
}


@dataclass(frozen=True)
class JudgeVote:
    """单个评审员的判定票结果。"""

    reviewer: str
    model_name: str
    should_reply: bool
    confidence: str
    reason: str
    duration_seconds: float
    ok: bool = True
    error: str | None = None


@dataclass(frozen=True)
class DualJudgeResult:
    """双评仲裁结果。"""

    should_reply: bool
    votes: tuple[JudgeVote, JudgeVote]
    bypassed: bool = False
    bypass_reason: str = ""


def _parse_strict_bool(value: Any) -> bool:
    """严格解析布尔值：仅接受 bool 或明确字符串 ``\"true\"``/``\"false\"``。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered == "true":
            return True
        if lowered == "false":
            return False
    raise ValueError(f"should_reply 字段非法，期望布尔值: {value!r}")


def _parse_confidence(value: Any) -> str:
    """严格校验并归一化置信度为 high / medium / low。"""
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in _VALID_CONFIDENCES:
            return normalized
    raise ValueError(f"confidence 字段非法，期望 high/medium/low: {value!r}")


def _resolve_max_tokens(model_config: Any) -> int:
    """为双评调用计算保守合理的 ``max_tokens``。"""
    raw = getattr(model_config, "max_tokens", _DEFAULT_MAX_TOKENS)
    parsed = safe_int(raw, _DEFAULT_MAX_TOKENS)
    if parsed <= 0:
        parsed = _DEFAULT_MAX_TOKENS
    return max(_MIN_MAX_TOKENS, min(parsed, _MAX_MAX_TOKENS))


def _resolve_timeout_seconds(value: Any) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return _DEFAULT_TIMEOUT_SECONDS
    if parsed <= 0:
        return _DEFAULT_TIMEOUT_SECONDS
    return parsed


class ReplyJudgeService:
    """并发双评服务：两名独立评委同时判定，仅当双方成功且均判 False 时才静默。"""

    def __init__(
        self,
        config_getter: Callable[[], Any],
        requester: Any,
        *,
        tool_manager: Any = None,
        memory_storage: Any = None,
        end_summaries_getter: Callable[[], Any] | None = None,
        queued_llm_call: Callable[..., Awaitable[dict[str, Any]]] | None = None,
        prompt_path: str = "res/prompts/reply_judge.xml",
    ) -> None:
        self._config_getter = config_getter
        self._requester = requester
        self._tool_manager = tool_manager
        self._memory_storage = memory_storage
        self._end_summaries_getter = end_summaries_getter
        self._queued_llm_call = queued_llm_call
        self._prompt_path = prompt_path
        self._cached_prompt: str | None = None

    def _load_prompt(self) -> str:
        if self._cached_prompt is None:
            self._cached_prompt = read_text_resource(self._prompt_path)
        return self._cached_prompt

    async def _run_single_judge(
        self,
        reviewer: str,
        model_config: Any,
        *,
        messages: list[dict[str, Any]],
        readonly_tools: list[dict[str, Any]],
        tool_context: dict[str, Any],
        timeout_seconds: float,
        max_tool_iterations: int,
        max_retries: int,
    ) -> JudgeVote:
        started = time.monotonic()
        model_name = str(getattr(model_config, "model_name", "") or "unknown")
        if model_config is None or (
            self._requester is None and not callable(self._queued_llm_call)
        ):
            error = "judge_model_or_requester_unavailable"
            logger.warning(
                "[回复双评][%s] 模型或 requester 不可用，触发 Fail-Open",
                reviewer,
            )
            return JudgeVote(
                reviewer=reviewer,
                model_name=model_name,
                should_reply=True,
                confidence="low",
                reason="评审模型或请求器不可用（Fail-Open）",
                duration_seconds=time.monotonic() - started,
                ok=False,
                error=error,
            )

        max_tokens = _resolve_max_tokens(model_config)
        try:
            submitted, _ = await run_standalone_tool_loop(
                requester=self._requester,
                model_config=model_config,
                messages=list(messages),
                call_type="reply_judge",
                max_tokens=max_tokens,
                max_retries=max_retries,
                timeout_seconds=timeout_seconds,
                max_tool_iterations=max_tool_iterations,
                readonly_tools=readonly_tools,
                tool_manager=self._tool_manager,
                tool_context=dict(tool_context),
                submit_tool=_REPLY_JUDGE_TOOL,
                submit_tool_name=_SUBMIT_TOOL_NAME,
                queued_llm_call=self._queued_llm_call,
            )
            if not isinstance(submitted, dict):
                raise ValueError("未收到有效的 submit_reply_judge_decision 参数对象")
            if "should_reply" not in submitted:
                raise ValueError("判定结果缺少 should_reply 字段")
            should_reply = _parse_strict_bool(submitted["should_reply"])
            confidence = _parse_confidence(submitted.get("confidence"))
            raw_reason = submitted.get("reason")
            if not isinstance(raw_reason, str) or not raw_reason.strip():
                raise ValueError("判定结果缺少有效的非空 reason 字段")
            reason = normalize_project_name_spelling(raw_reason.strip())
            return JudgeVote(
                reviewer=reviewer,
                model_name=model_name,
                should_reply=should_reply,
                confidence=confidence,
                reason=reason,
                duration_seconds=time.monotonic() - started,
                ok=True,
                error=None,
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            error_text = str(exc).strip() or type(exc).__name__
            logger.warning(
                "[回复双评][%s] 判定失败（Fail-Open）: model=%s err=%s",
                reviewer,
                model_name,
                error_text,
            )
            return JudgeVote(
                reviewer=reviewer,
                model_name=model_name,
                should_reply=True,
                confidence="low",
                reason=f"评审异常（Fail-Open）：{error_text}",
                duration_seconds=time.monotonic() - started,
                ok=False,
                error=error_text,
            )

    async def evaluate(
        self,
        *,
        current_batch_xml: str,
        recent_messages: list[dict[str, Any]] | None,
        bot_qq: int,
        group_id: int,
        group_name: str,
        sender_id: int,
        sender_name: str,
        is_batched: bool = False,
        tool_context: dict[str, Any] | None = None,
    ) -> DualJudgeResult:
        """并发执行双评并按 Fail-Open 一致否决规则返回仲裁结论。"""
        try:
            config = self._config_getter()
            cfg = getattr(config, "reply_judge", None)
            timeout_seconds = _resolve_timeout_seconds(
                getattr(cfg, "timeout_seconds", _DEFAULT_TIMEOUT_SECONDS)
            )
            max_tool_iterations = max(
                0,
                safe_int(
                    getattr(cfg, "max_tool_iterations", _DEFAULT_MAX_TOOL_ITERATIONS),
                    _DEFAULT_MAX_TOOL_ITERATIONS,
                ),
            )
            recent_messages_limit = max(
                0,
                safe_int(
                    getattr(
                        cfg, "recent_messages_limit", _DEFAULT_RECENT_MESSAGES_LIMIT
                    ),
                    _DEFAULT_RECENT_MESSAGES_LIMIT,
                ),
            )
            fallback_model = getattr(config, "agent_model", None)
            primary_model = getattr(config, "reply_judge_model", None) or fallback_model
            secondary_model = (
                getattr(config, "reply_judge_secondary_model", None) or primary_model
            )
            max_retries = max(
                0,
                safe_int(
                    getattr(config, "ai_request_max_retries", _DEFAULT_MAX_RETRIES),
                    _DEFAULT_MAX_RETRIES,
                ),
            )

            system_prompt = self._load_prompt()
            end_summaries = (
                self._end_summaries_getter()
                if self._end_summaries_getter is not None
                else None
            )
            messages = build_standalone_context_messages(
                system_prompt=system_prompt,
                bot_qq=bot_qq,
                current_batch_xml=current_batch_xml,
                recent_messages=recent_messages,
                recent_messages_limit=recent_messages_limit,
                memory_storage=self._memory_storage,
                end_summaries=end_summaries,
            )
            readonly_tools = collect_readonly_tools(
                self._tool_manager,
                READONLY_JUDGE_TOOL_NAMES,
            )
            resolved_tool_context: dict[str, Any] = dict(tool_context or {})
            resolved_tool_context.setdefault("request_type", "group")
            resolved_tool_context.setdefault("group_id", group_id)
            resolved_tool_context.setdefault("group_name", group_name)
            resolved_tool_context.setdefault("sender_id", sender_id)
            resolved_tool_context.setdefault("user_id", sender_id)
            resolved_tool_context.setdefault("sender_name", sender_name)
            resolved_tool_context.setdefault("bot_qq", bot_qq)
            resolved_tool_context.setdefault("current_input_is_batched", is_batched)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            error_text = str(exc).strip() or type(exc).__name__
            logger.warning(
                "[回复双评] 准备阶段失败，触发 Fail-Open 放行主对话: group=%s sender=%s err=%s",
                group_id,
                sender_id,
                error_text,
            )
            fallback_reason = f"评审准备异常（Fail-Open）：{error_text}"
            return DualJudgeResult(
                should_reply=True,
                votes=(
                    JudgeVote(
                        reviewer="primary",
                        model_name="unknown",
                        should_reply=True,
                        confidence="low",
                        reason=fallback_reason,
                        duration_seconds=0.0,
                        ok=False,
                        error=error_text,
                    ),
                    JudgeVote(
                        reviewer="secondary",
                        model_name="unknown",
                        should_reply=True,
                        confidence="low",
                        reason=fallback_reason,
                        duration_seconds=0.0,
                        ok=False,
                        error=error_text,
                    ),
                ),
                bypassed=True,
                bypass_reason=f"judge_setup_error:{error_text}",
            )

        vote_a, vote_b = await asyncio.gather(
            self._run_single_judge(
                "primary",
                primary_model,
                messages=messages,
                readonly_tools=readonly_tools,
                tool_context=resolved_tool_context,
                timeout_seconds=timeout_seconds,
                max_tool_iterations=max_tool_iterations,
                max_retries=max_retries,
            ),
            self._run_single_judge(
                "secondary",
                secondary_model,
                messages=messages,
                readonly_tools=readonly_tools,
                tool_context=resolved_tool_context,
                timeout_seconds=timeout_seconds,
                max_tool_iterations=max_tool_iterations,
                max_retries=max_retries,
            ),
        )

        # Fail-Open：仅当两位评委都成功返回且一致判定不回复时，才拦截主对话流程。
        should_reply = not (
            vote_a.ok
            and vote_b.ok
            and (not vote_a.should_reply)
            and (not vote_b.should_reply)
        )

        logger.info(
            "[回复双评] group=%s sender=%s(%s) decision=%s | "
            "%s(%s): reply=%s ok=%s conf=%s %.2fs reason=%r | "
            "%s(%s): reply=%s ok=%s conf=%s %.2fs reason=%r",
            group_id,
            sender_name,
            sender_id,
            "REPLY" if should_reply else "SILENT",
            vote_a.reviewer,
            vote_a.model_name,
            vote_a.should_reply,
            vote_a.ok,
            vote_a.confidence,
            vote_a.duration_seconds,
            vote_a.reason,
            vote_b.reviewer,
            vote_b.model_name,
            vote_b.should_reply,
            vote_b.ok,
            vote_b.confidence,
            vote_b.duration_seconds,
            vote_b.reason,
        )

        return DualJudgeResult(
            should_reply=should_reply,
            votes=(vote_a, vote_b),
        )


__all__ = [
    "DualJudgeResult",
    "JudgeVote",
    "ReplyJudgeService",
]
