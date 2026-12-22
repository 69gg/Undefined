"""后台 LLM 任务：stats 分析、队列调用与 Agent 介绍生成。"""

from __future__ import annotations


import asyncio
from collections.abc import Awaitable, Callable
import contextvars
from dataclasses import dataclass, field
import logging
from typing import TYPE_CHECKING, Any, Final, cast

from Undefined.ai.queue_budget import resolve_effective_retry_count
from Undefined.ai.client.queue import QueuedLLMCallState
from Undefined.context import RequestContext
from Undefined.services.queue_manager import (
    ALL_QUEUE_LANES,
    QUEUE_KEY_REPLY_JUDGE,
    QUEUE_LANE_BACKGROUND,
    QUEUE_LANE_GROUP_MENTION,
    QUEUE_LANE_GROUP_NORMAL,
    QUEUE_LANE_GROUP_SUPERADMIN,
    QUEUE_LANE_PRIVATE,
    QUEUE_LANE_SUPERADMIN,
)
from Undefined.utils.resources import read_text_resource

if TYPE_CHECKING:
    from Undefined.ai import AIClient
    from Undefined.config import Config
    from Undefined.services.command import CommandDispatcher
    from Undefined.services.queue_manager import QueueManager

logger = logging.getLogger(__name__)


_STATS_ANALYSIS_PROMPT_PATH = "res/prompts/stats_analysis.txt"
_STATS_ANALYSIS_FALLBACK_PROMPT = (
    "你是一位专业的数据分析师。请根据以下 Token 使用统计数据提供分析：\n\n"
    "{data_summary}\n\n"
    "请从整体概况、趋势、模型效率、成本结构、异常点和优化建议进行总结，"
    "语言简洁，建议可执行。"
)


DEFAULT_REPLY_JUDGE_QUEUE_WAIT_TIMEOUT_SECONDS: Final[float] = 60.0


@dataclass(slots=True)
class QueuedBundleState:
    """在协调器与排队评审作业包之间共享取消与启动状态。"""

    cancelled: bool = False
    started: bool = False
    task: asyncio.Task[Any] | None = None
    started_event: asyncio.Event = field(default_factory=asyncio.Event)

    def cancel(self) -> None:
        self.cancelled = True
        if self.task is not None and not self.task.done():
            self.task.cancel()


class BackgroundMixin:
    """队列分发入口与后台 LLM 任务执行。"""

    if TYPE_CHECKING:
        ai: AIClient
        config: Config
        command_dispatcher: CommandDispatcher
        queue_manager: QueueManager

        async def _execute_auto_reply(self, request: dict[str, Any]) -> None: ...
        async def _execute_private_reply(self, request: dict[str, Any]) -> None: ...

    async def execute_reply(self, request: dict[str, Any]) -> None:
        """执行排队中的回复请求（由 QueueManager 分发调用）

        参数:
            request: 包含请求类型和必要元数据的请求字典
        """
        req_type = request.get("type", "unknown")
        logger.debug("[执行请求] type=%s keys=%s", req_type, list(request.keys()))
        batch_token = request.get("_message_batcher_token")
        # 投机 pre-fire 被新消息 cancel 后，coordinator 在真正执行前跳过旧 token
        if bool(getattr(batch_token, "cancelled", False)):
            logger.info(
                "[MessageBatcher] 跳过已取消的投机请求: type=%s scope=%s sender=%s batch=%s",
                req_type,
                getattr(batch_token, "scope", ""),
                getattr(batch_token, "sender_id", ""),
                getattr(batch_token, "batch_id", ""),
            )
            return
        if req_type == "auto_reply":
            await self._execute_auto_reply(request)
        elif req_type == "private_reply":
            await self._execute_private_reply(request)
        elif req_type == "stats_analysis":
            await self._execute_stats_analysis(request)
        elif req_type == "agent_intro_generation":
            await self._execute_agent_intro_generation(request)
        elif req_type in {"queued_llm_call", "background_llm_call"}:
            await self._execute_queued_llm_call(request)
        elif req_type == "reply_judge_bundle":
            await self._execute_reply_judge_bundle(request)

    def _resolve_bundle_queue_lane(self, queue_lane: Any = None) -> str:
        queue_lane_text = str(queue_lane or "").strip().lower()
        if queue_lane_text in ALL_QUEUE_LANES:
            return queue_lane_text

        ctx = RequestContext.current()
        if ctx is not None:
            ctx_lane = str(ctx.get_resource("queue_lane") or "").strip().lower()
            if ctx_lane in ALL_QUEUE_LANES:
                return ctx_lane
            superadmin_qq = int(getattr(self.config, "superadmin_qq", 0) or 0)
            if ctx.request_type == "group":
                if superadmin_qq > 0 and ctx.sender_id == superadmin_qq:
                    return QUEUE_LANE_GROUP_SUPERADMIN
                if bool(ctx.get_resource("is_at_bot")):
                    return QUEUE_LANE_GROUP_MENTION
                return QUEUE_LANE_GROUP_NORMAL
            if ctx.request_type == "private":
                if superadmin_qq > 0 and (
                    ctx.user_id == superadmin_qq or ctx.sender_id == superadmin_qq
                ):
                    return QUEUE_LANE_SUPERADMIN
                return QUEUE_LANE_PRIVATE

        return QUEUE_LANE_GROUP_NORMAL

    async def _submit_reply_judge_bundle(
        self,
        runner: Callable[[], Awaitable[Any]],
        *,
        queue_lane: str | None = None,
        metadata: dict[str, Any] | None = None,
        queue_wait_timeout_seconds: float | None = None,
    ) -> Any:
        resolved_lane = self._resolve_bundle_queue_lane(queue_lane)
        raw_wait_timeout = (
            queue_wait_timeout_seconds
            if queue_wait_timeout_seconds is not None
            else DEFAULT_REPLY_JUDGE_QUEUE_WAIT_TIMEOUT_SECONDS
        )
        try:
            effective_queue_wait_timeout = float(raw_wait_timeout)
        except (TypeError, ValueError):
            effective_queue_wait_timeout = (
                DEFAULT_REPLY_JUDGE_QUEUE_WAIT_TIMEOUT_SECONDS
            )
        if effective_queue_wait_timeout <= 0:
            effective_queue_wait_timeout = (
                DEFAULT_REPLY_JUDGE_QUEUE_WAIT_TIMEOUT_SECONDS
            )
        event = asyncio.Event()
        result_holder: dict[str, Any] = {}
        bundle_state = QueuedBundleState()
        caller_context = contextvars.copy_context()
        request: dict[str, Any] = {
            "type": "reply_judge_bundle",
            "runner": runner,
            "event": event,
            "result_holder": result_holder,
            "_bundle_state": bundle_state,
            "_caller_context": caller_context,
        }
        if metadata:
            for key, value in metadata.items():
                if key not in request and not str(key).startswith("_"):
                    request[key] = value
            if "user_id" not in request and "sender_id" in metadata:
                request["user_id"] = metadata["sender_id"]
        try:
            await self.queue_manager.add_reply_judge_bundle_request(
                request,
                lane=resolved_lane,
                queue_key=QUEUE_KEY_REPLY_JUDGE,
            )
            try:
                await asyncio.wait_for(
                    bundle_state.started_event.wait(),
                    timeout=effective_queue_wait_timeout,
                )
            except asyncio.TimeoutError:
                if not bundle_state.started:
                    bundle_state.cancel()
                    raise
            await event.wait()
        finally:
            bundle_state.cancel()
        error = result_holder.get("error")
        if isinstance(error, BaseException):
            raise error
        return result_holder.get("value")

    async def _execute_reply_judge_bundle(self, request: dict[str, Any]) -> None:
        """执行整包并发的回复评审作业。"""
        runner = request.get("runner")
        event = request.get("event")
        result_holder = request.get("result_holder")
        bundle_state = request.get("_bundle_state")

        def _finish(*, value: Any = None, error: BaseException | None = None) -> None:
            if isinstance(result_holder, dict):
                if error is not None:
                    result_holder["error"] = error
                else:
                    result_holder["value"] = value
            if isinstance(bundle_state, QueuedBundleState):
                bundle_state.started_event.set()
            if isinstance(event, asyncio.Event):
                event.set()

        if isinstance(bundle_state, QueuedBundleState) and bundle_state.cancelled:
            logger.info("[reply_judge_bundle_cancelled] 跳过已取消的评审作业包")
            _finish(error=asyncio.CancelledError())
            return

        if not callable(runner):
            err = ValueError("reply_judge_bundle 缺少可执行 runner")
            _finish(error=err)
            return

        if isinstance(bundle_state, QueuedBundleState):
            bundle_state.started = True
            bundle_state.started_event.set()

        async def _invoke_runner() -> Any:
            return await runner()

        caller_context = request.get("_caller_context")
        if isinstance(caller_context, contextvars.Context):
            task: asyncio.Task[Any] = asyncio.create_task(
                _invoke_runner(), context=caller_context
            )
        else:
            task = asyncio.create_task(_invoke_runner())
        if isinstance(bundle_state, QueuedBundleState):
            bundle_state.task = task
            if bundle_state.cancelled:
                task.cancel()
        try:
            value = await task
        except asyncio.CancelledError as exc:
            _finish(error=exc)
            raise
        except Exception as exc:
            _finish(error=exc)
            raise
        else:
            _finish(value=value)
        finally:
            if isinstance(bundle_state, QueuedBundleState):
                bundle_state.task = None

    async def _execute_stats_analysis(self, request: dict[str, Any]) -> None:
        """执行 stats 命令的 AI 分析"""
        group_id = request["group_id"]
        request_id = request.get("request_id")
        data_summary = request.get("data_summary", "")

        if not request_id:
            logger.warning("[统计分析] 缺少 request_id，群=%s", group_id)
            return
        try:
            prompt_template = _STATS_ANALYSIS_FALLBACK_PROMPT
            try:
                loaded_prompt = read_text_resource(_STATS_ANALYSIS_PROMPT_PATH).strip()
                if loaded_prompt:
                    prompt_template = loaded_prompt
            except Exception as exc:
                logger.warning("[统计分析] 读取提示词失败，使用内置模板: %s", exc)

            if "{data_summary}" not in prompt_template:
                logger.warning(
                    "[统计分析] 提示词缺少 {data_summary} 占位符，自动追加",
                )
                prompt_template = f"{prompt_template}\n\n{{data_summary}}"

            safe_data_summary = str(data_summary).strip() or "暂无统计数据摘要"
            try:
                full_prompt = prompt_template.format(data_summary=safe_data_summary)
            except Exception as exc:
                logger.warning("[统计分析] 提示词渲染失败，使用回退模板: %s", exc)
                full_prompt = _STATS_ANALYSIS_FALLBACK_PROMPT.format(
                    data_summary=safe_data_summary
                )

            messages = [
                {"role": "system", "content": "你是一位专业的数据分析师。"},
                {"role": "user", "content": full_prompt},
            ]

            result = await self.ai.submit_queued_llm_call(
                model_config=self.config.chat_model,
                messages=messages,
                max_tokens=2048,
                call_type="stats_analysis",
                queue_lane=request.get("_queue_lane"),
            )

            choices = result.get("choices", [{}])
            if choices:
                content = choices[0].get("message", {}).get("content", "")
                analysis = content.strip()
            else:
                analysis = "AI 分析未能生成结果"

            if not analysis:
                analysis = "AI 分析结果为空，建议稍后重试。"

            logger.info(
                "[统计分析] 分析完成: group=%s length=%s request_id=%s",
                group_id,
                len(analysis),
                request_id,
            )

            if self.command_dispatcher:
                self.command_dispatcher.set_stats_analysis_result(
                    group_id, request_id, analysis
                )

        except Exception as exc:
            logger.exception("[统计分析] AI 分析失败: %s", exc)
            if self.command_dispatcher:
                self.command_dispatcher.set_stats_analysis_result(
                    group_id, request_id, ""
                )

    async def _execute_queued_llm_call(self, request: dict[str, Any]) -> None:
        """执行队列中的 LLM 子请求。"""
        request_id = request.get("request_id", "")
        retry_count = int(request.get("_retry_count", 0) or 0)
        queue_lane = str(request.get("_queue_lane") or QUEUE_LANE_BACKGROUND)
        call_type = str(request.get("call_type", "background") or "background")
        call_state = request.get("_llm_call_state")
        if isinstance(call_state, QueuedLLMCallState) and call_state.cancelled:
            logger.info(
                "[queued_llm_cancelled] 跳过已取消的调用: request_id=%s", request_id
            )
            return
        try:
            max_tokens_raw = request.get("max_tokens")
            if max_tokens_raw is None:
                max_tokens_raw = getattr(request["model_config"], "max_tokens", 4096)
            max_tokens = int(max_tokens_raw) if max_tokens_raw is not None else 4096
            model_call = self.ai.request_model(
                model_config=request["model_config"],
                messages=request["messages"],
                tools=request.get("tools"),
                tool_choice=request.get("tool_choice", "auto"),
                call_type=call_type,
                max_tokens=max_tokens,
                transport_state=request.get("transport_state"),
                skip_prefetch_tools=bool(request.get("skip_prefetch_tools", False)),
            )
            if isinstance(call_state, QueuedLLMCallState):
                call_state.task = asyncio.create_task(model_call)
                try:
                    result = await call_state.task
                finally:
                    call_state.task = None
            else:
                result = await model_call
            self.ai.set_llm_call_result(request_id, result)
            if retry_count > 0:
                logger.info(
                    "[queued_llm_retry_success] request_id=%s call_type=%s model=%s lane=%s retry=%s",
                    request_id,
                    call_type,
                    getattr(request["model_config"], "model_name", "default"),
                    queue_lane,
                    retry_count,
                )
        except Exception as exc:
            # 重试上限以 QueueManager 为准（与队列实际重试逻辑、等待超时同源），
            # 否则热更新后两边分叉：等待方可能在仍会重试时就收到失败，或在重试
            # 已耗尽时一直挂到 480s 超时。
            # 约定：后续新增 _execute_queued_* 一律使用 resolve_effective_retry_count
            # 判断重试耗尽，禁止直接读 config.ai_request_max_retries。
            retry_count = int(request.get("_retry_count", 0) or 0)
            max_retries = resolve_effective_retry_count(
                self.config, getattr(self, "queue_manager", None)
            )
            if retry_count >= max_retries:
                self.ai.set_llm_call_result(request_id, exc)
            raise

    async def _execute_agent_intro_generation(self, request: dict[str, Any]) -> None:
        """执行 Agent 自我介绍生成请求"""
        request_id = request.get("request_id")
        agent_name = request.get("agent_name")

        if not request_id or not agent_name:
            logger.warning(
                "[Agent介绍生成] 缺少必要参数: request_id=%s agent_name=%s",
                request_id,
                agent_name,
            )
            return

        try:
            from Undefined.skills.agents.intro_generator import AgentIntroGenerator

            agent_intro_generator = self.ai._agent_intro_generator
            if not isinstance(agent_intro_generator, AgentIntroGenerator):
                logger.error("[Agent介绍生成] 无法获取 AgentIntroGenerator 实例")
                return

            (
                system_prompt,
                user_prompt,
            ) = await agent_intro_generator.get_intro_prompt_and_context(agent_name)

            messages = [
                {"role": "system", "content": system_prompt or "你是一位智能助手。"},
                {"role": "user", "content": user_prompt},
            ]

            result = await self.ai.submit_queued_llm_call(
                model_config=self.ai.agent_config,
                messages=messages,
                max_tokens=agent_intro_generator.config.max_tokens,
                call_type=f"agent:{agent_name}",
                queue_lane=request.get("_queue_lane"),
            )

            choices = result.get("choices", [{}])
            if choices:
                content = choices[0].get("message", {}).get("content", "")
                generated_content = content.strip()
            else:
                generated_content = ""

            logger.info(
                "[Agent介绍生成] 生成完成: agent=%s length=%s request_id=%s",
                agent_name,
                len(generated_content),
                request_id,
            )

            agent_intro_generator.set_intro_generation_result(
                request_id, generated_content if generated_content else None
            )

        except Exception as exc:
            logger.exception(
                "[Agent介绍生成] 生成失败: agent=%s error=%s",
                agent_name,
                exc,
            )
            try:
                agent_intro_generator = cast(
                    AgentIntroGenerator, self.ai._agent_intro_generator
                )
                agent_intro_generator.set_intro_generation_result(request_id, None)
            except Exception:
                pass
