"""群聊并发回复评审团服务（N 评打包并发与有效票百分比仲裁）。"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from decimal import Decimal
import logging
import math
import time
from typing import Any, Final

from Undefined.config.parsers import resolve_reply_judge_reviewer_slots
from Undefined.services.standalone_agent_runtime import (
    READONLY_JUDGE_TOOL_NAMES,
    build_standalone_context_messages,
    collect_readonly_tools,
    normalize_project_name_spelling,
    resolve_standalone_model_config,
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
_DEFAULT_MAX_TOKENS: Final[int] = 4096
_DEFAULT_SILENCE_PASS_PERCENT: Final[float] = 100.0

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
    """回复评审团仲裁结果。"""

    should_reply: bool
    votes: tuple[JudgeVote, ...]
    bypassed: bool = False
    bypass_reason: str = ""
    valid_votes: int = 0
    no_reply_votes: int = 0
    silence_ratio_percent: float = 0.0
    required_pass_percent: float = _DEFAULT_SILENCE_PASS_PERCENT


ReplyJudgeResult = DualJudgeResult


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
    """直接透传评审模型的 ``max_tokens``（仅非整数/None/bool 时回退 4096）。"""
    raw = getattr(model_config, "max_tokens", _DEFAULT_MAX_TOKENS)
    if isinstance(raw, bool) or not isinstance(raw, int):
        return _DEFAULT_MAX_TOKENS
    return raw


def _resolve_silence_pass_percent(value: Any) -> float:
    if isinstance(value, bool) or value is None:
        raise ValueError(
            f"reply_judge.silence_pass_percent 必须在 (0, 100] 区间内，当前值: {value!r}"
        )
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"reply_judge.silence_pass_percent 必须是数值，当前值: {value!r}"
        ) from exc
    if not math.isfinite(parsed) or parsed <= 0.0 or parsed > 100.0:
        raise ValueError(
            f"reply_judge.silence_pass_percent 必须在 (0, 100] 区间内，当前值: {parsed!r}"
        )
    return parsed


def _build_setup_failure_votes(
    reviewer_slots: list[tuple[str, Any]] | None,
    raw_reviewer_count: Any,
    *,
    reason: str,
    error: str,
) -> tuple[JudgeVote, ...]:
    if reviewer_slots:
        labels = [label for label, _ in reviewer_slots]
    else:
        if (
            isinstance(raw_reviewer_count, bool)
            or not isinstance(raw_reviewer_count, int)
            or raw_reviewer_count < 1
        ):
            count = 2
        else:
            count = raw_reviewer_count
        if count == 1:
            labels = ["primary"]
        elif count == 2:
            labels = ["primary", "secondary"]
        else:
            labels = [f"reviewer-{i}" for i in range(1, count + 1)]
    return tuple(
        JudgeVote(
            reviewer=label,
            model_name="unknown",
            should_reply=True,
            confidence="low",
            reason=reason,
            duration_seconds=0.0,
            ok=False,
            error=error,
        )
        for label in labels
    )


def _resolve_timeout_seconds(value: Any) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return _DEFAULT_TIMEOUT_SECONDS
    if parsed <= 0:
        return _DEFAULT_TIMEOUT_SECONDS
    return parsed


class ReplyJudgeService:
    """并发回复评审团服务：N 位评审员同时判定，按有效票静默占比阈值仲裁。"""

    def __init__(
        self,
        config_getter: Callable[[], Any],
        requester: Any,
        *,
        tool_manager: Any = None,
        memory_storage: Any = None,
        end_summaries_getter: Callable[[], Any] | None = None,
        queued_llm_call: Callable[..., Awaitable[dict[str, Any]]] | None = None,
        bundle_dispatcher: Callable[..., Awaitable[Any]] | None = None,
        prompt_path: str = "res/prompts/reply_judge.xml",
    ) -> None:
        self._config_getter = config_getter
        self._requester = requester
        self._tool_manager = tool_manager
        self._memory_storage = memory_storage
        self._end_summaries_getter = end_summaries_getter
        self._queued_llm_call = queued_llm_call
        self._bundle_dispatcher = bundle_dispatcher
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
        queued_llm_call: Callable[..., Awaitable[dict[str, Any]]] | None = None,
    ) -> JudgeVote:
        started = time.monotonic()
        model_name = str(getattr(model_config, "model_name", "") or "unknown")
        if model_config is None or (
            self._requester is None and not callable(queued_llm_call)
        ):
            error = "judge_model_or_requester_unavailable"
            logger.warning(
                "[回复评审][%s] 模型或 requester 不可用，标记为失败票",
                reviewer,
            )
            return JudgeVote(
                reviewer=reviewer,
                model_name=model_name,
                should_reply=True,
                confidence="low",
                reason="评审模型或请求器不可用（失败票）",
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
                queued_llm_call=queued_llm_call,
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
                "[回复评审][%s] 判定失败（失败票）: model=%s err=%s",
                reviewer,
                model_name,
                error_text,
            )
            return JudgeVote(
                reviewer=reviewer,
                model_name=model_name,
                should_reply=True,
                confidence="low",
                reason=f"评审异常（失败票）：{error_text}",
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
        """并发执行 N 位评审员判定，并按有效票静默百分比阈值仲裁。"""
        reviewer_slots: list[tuple[str, Any]] | None = None
        raw_reviewer_count: Any = 2
        try:
            config = self._config_getter()
            cfg = getattr(config, "reply_judge", None)
            raw_reviewer_count = (
                getattr(cfg, "reviewer_count", 2) if cfg is not None else 2
            )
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
            silence_pass_percent = _resolve_silence_pass_percent(
                getattr(cfg, "silence_pass_percent", _DEFAULT_SILENCE_PASS_PERCENT)
            )
            reviewer_slots = resolve_reply_judge_reviewer_slots(
                config, group_id=group_id
            )
            if not reviewer_slots:
                raise ValueError("未配置可用的回复评审模型槽位")
            global_pool_enabled = bool(getattr(config, "model_pool_enabled", False))
            resolved_slots = [
                (
                    reviewer_label,
                    resolve_standalone_model_config(
                        slot_model,
                        global_pool_enabled=global_pool_enabled,
                    ),
                )
                for reviewer_label, slot_model in reviewer_slots
            ]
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
                "[回复评审] 准备阶段失败，触发 Fail-Open 放行主对话: group=%s sender=%s err=%s",
                group_id,
                sender_id,
                error_text,
            )
            fallback_reason = f"评审准备异常（Fail-Open）：{error_text}"
            return DualJudgeResult(
                should_reply=True,
                votes=_build_setup_failure_votes(
                    reviewer_slots,
                    raw_reviewer_count,
                    reason=fallback_reason,
                    error=error_text,
                ),
                bypassed=True,
                bypass_reason=f"judge_setup_error:{error_text}",
                valid_votes=0,
                no_reply_votes=0,
                silence_ratio_percent=0.0,
                required_pass_percent=_DEFAULT_SILENCE_PASS_PERCENT,
            )

        use_bundle_dispatcher = self._bundle_dispatcher is not None
        effective_queued_llm_call = (
            None if use_bundle_dispatcher else self._queued_llm_call
        )

        async def _run_bundle() -> tuple[JudgeVote, ...]:
            results = await asyncio.gather(
                *(
                    self._run_single_judge(
                        reviewer_label,
                        slot_model,
                        messages=messages,
                        readonly_tools=readonly_tools,
                        tool_context=resolved_tool_context,
                        timeout_seconds=timeout_seconds,
                        max_tool_iterations=max_tool_iterations,
                        max_retries=max_retries,
                        queued_llm_call=effective_queued_llm_call,
                    )
                    for reviewer_label, slot_model in resolved_slots
                )
            )
            return tuple(results)

        if self._bundle_dispatcher is not None:
            try:
                raw_votes = await self._bundle_dispatcher(
                    _run_bundle,
                    queue_lane=resolved_tool_context.get("queue_lane"),
                    metadata={
                        "group_id": group_id,
                        "sender_id": sender_id,
                        "reviewer_count": len(resolved_slots),
                    },
                )
            except asyncio.CancelledError:
                raise
            except asyncio.TimeoutError:
                logger.warning(
                    "[回复评审] 队列等待超时（Fail-Open）: group=%s sender=%s(%s)",
                    group_id,
                    sender_name,
                    sender_id,
                )
                return DualJudgeResult(
                    should_reply=True,
                    votes=_build_setup_failure_votes(
                        resolved_slots,
                        len(resolved_slots),
                        reason="评审队列等待超时（Fail-Open）",
                        error="queue_wait_timeout",
                    ),
                    bypassed=True,
                    bypass_reason="judge_queue_wait_timeout",
                    valid_votes=0,
                    no_reply_votes=0,
                    silence_ratio_percent=0.0,
                    required_pass_percent=silence_pass_percent,
                )
            except Exception as exc:
                error_text = str(exc).strip() or type(exc).__name__
                logger.warning(
                    "[回复评审] 打包队列调度异常（Fail-Open）: group=%s sender=%s(%s) err=%s",
                    group_id,
                    sender_name,
                    sender_id,
                    error_text,
                )
                return DualJudgeResult(
                    should_reply=True,
                    votes=_build_setup_failure_votes(
                        resolved_slots,
                        len(resolved_slots),
                        reason=f"评审队列调度异常（Fail-Open）：{error_text}",
                        error=error_text,
                    ),
                    bypassed=True,
                    bypass_reason=f"judge_dispatch_error:{error_text}",
                    valid_votes=0,
                    no_reply_votes=0,
                    silence_ratio_percent=0.0,
                    required_pass_percent=silence_pass_percent,
                )
            votes: tuple[JudgeVote, ...] = tuple(raw_votes)
        else:
            votes = await _run_bundle()

        valid_votes = [vote for vote in votes if vote.ok]
        valid_count = len(valid_votes)
        no_reply_count = sum(1 for vote in valid_votes if not vote.should_reply)
        silence_ratio_percent = (
            (no_reply_count * 100.0 / valid_count) if valid_count > 0 else 0.0
        )
        if valid_count == 0:
            should_reply = True
        else:
            threshold_met = Decimal(no_reply_count) * Decimal(100) >= Decimal(
                valid_count
            ) * Decimal(str(silence_pass_percent))
            should_reply = not threshold_met

        vote_summary = " | ".join(
            f"{vote.reviewer}({vote.model_name}): reply={vote.should_reply} "
            f"ok={vote.ok} conf={vote.confidence} {vote.duration_seconds:.2f}s "
            f"reason={vote.reason!r}"
            for vote in votes
        )
        logger.info(
            "[回复评审] group=%s sender=%s(%s) decision=%s valid=%s/%s "
            "no_reply=%s ratio=%.2f%% threshold=%.2f%% | %s",
            group_id,
            sender_name,
            sender_id,
            "REPLY" if should_reply else "SILENT",
            valid_count,
            len(votes),
            no_reply_count,
            silence_ratio_percent,
            silence_pass_percent,
            vote_summary,
        )

        return DualJudgeResult(
            should_reply=should_reply,
            votes=votes,
            valid_votes=valid_count,
            no_reply_votes=no_reply_count,
            silence_ratio_percent=silence_ratio_percent,
            required_pass_percent=silence_pass_percent,
        )


__all__ = [
    "DualJudgeResult",
    "JudgeVote",
    "ReplyJudgeResult",
    "ReplyJudgeService",
]
