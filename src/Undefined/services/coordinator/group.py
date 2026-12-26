"""群聊自动回复与 prompt 构建。"""

from __future__ import annotations


import asyncio
import logging
import time
from collections.abc import Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Any, Final, Literal, Optional

from Undefined.attachments import attachment_refs_to_xml
from Undefined.context import RequestContext
from Undefined.context_resource_registry import collect_context_resources
from Undefined.render import render_html_to_image, render_markdown_to_html
from Undefined.services.message_batcher import (
    BatchDispatchToken,
    BufferedMessage,
    make_scope,
)
from Undefined.services.standalone_agent_runtime import extract_current_batch_xml
from Undefined.utils.coerce import was_message_sent
from Undefined.utils.recent_messages import get_recent_messages_prefer_local
from Undefined.utils.xml import (
    escape_xml_attr,
    escape_xml_text_preserving_attachment_tags,
)
from Undefined.utils.message_targets import DeliveryAddress

if TYPE_CHECKING:
    from Undefined.config import Config
    from Undefined.services.message_batcher import BufferedMessage
    from Undefined.services.reply_judge import ReplyJudgeService
    from Undefined.services.security import SecurityService
    from Undefined.services.silent_memory import SilentMemoryService
    from Undefined.utils.history import MessageHistoryManager
    from Undefined.automations.service import AutomationService
    from Undefined.utils.sender import MessageSender

logger = logging.getLogger(__name__)

_BUCKET_MEMORY_TTL_SECONDS: Final[float] = 600.0
_BUCKET_MEMORY_MAX_ENTRIES: Final[int] = 256
_PENDING_BUCKET_WRITE_WAIT_SECONDS: Final[float] = 5.0


_GROUP_STRATEGY_FOOTER = """

 【P0 上下文核对 — 先读完整段对话，再判断是否轮到你】
 - 按时间顺序读完已提供的最近历史和整个当前输入批次，核对 sender_id、@/引用关系、对话对象、当前话题与指代、后续修正，以及问题是否已经得到回答。
 - 先理解这句话在对话里接的是什么，再理解字面内容；不能只看最后一句、问号或技术关键词就组织答案，也不能把旧话题、被否定的前提套到当前问题。
 - 相邻发送、同一发送者、相同话题、你以前参与过，都不能单独证明仍在与你对话。必须有当前消息直接承接你内容的证据；话头转向别人后停止跟随。
 - 收件人不明时沉默；已经确定是在问你但关键事实或指代不明时，才简短澄清。不要把内部核对过程发到群里。

 【P0 群聊收件人闸门 — 必须先通过，之后才可解释请求或调用工具】
 1. 先逐条判定每个 <message> 是说给谁听的，再判断内容；话题、语气和你的能力都不能反过来证明收件人是 Undefined。
 2. 每条群消息都有系统生成的 bot_trigger：
    - bot_trigger="mention"：系统确认该条 @ 了 Undefined（含已识别的假 @）→ 【必须回复】
    - bot_trigger="poke"：系统确认该条拍了拍 Undefined → 【必须回复】
    - bot_trigger="none"：系统未检测到显式 @/拍一拍；这不等于绝对没在叫你，但必须另有明确直接证据，绝不能靠人称猜测
 3. bot_trigger="none" 时，只有以下直接证据可以证明话头转向你：
    - 以 Undefined 或你的常见昵称作呼语并直接向你提问/下指令；仅在第三人称中提到名字不算
    - 当前消息明确回复 Undefined 的上一条发言，或紧接你的上一条发言并直接承接其内容；你只是更早在群里出现过不算
    - 当前消息明确面向全群求助或征询意见，没有定向给其他人；仅当问题尚未解决且你能提供切题的实质帮助时，才可评估一次回应
 4. 以下全部【不是】指向 Undefined 的证据：
    - 「你/你们/我/咱们」等人称，问号、祈使句、命令语气、请求帮忙、询问能力
    - 出现「AI」「bot」「机器人」或 Undefined 名字；讨论相关技术、项目、部署、报错；你刚好会做这件事
    - 发言者是 Null、管理员或高优先级用户；消息被系统送进哪条队列
 5. 出现以下任一情况时，负向证据优先：@/回复其他人、两名群友连续对话、明显承接其他群友、评价第三方、名字只被第三人称提及。此时即使原句写着「你就……」「你能不能……」也不是在叫你。
 6. 闸门结论：
    - 有明确直接证据且无冲突 → 才能继续评估是否回复
    - 明确在对别人说，或证据互相冲突 → 只调用 end
    - 仍拿不准 → 假设不在和你说话，只调用 end
    - 闸门未通过时，禁止 send_message、tool_search、cognitive.*、表情包、业务工具或 Agent；记忆和搜索不能替当前消息创造收件人
 7. 合并批次逐条看 bot_trigger 和各自语境；批次里某一条 @/拍一拍，不会把其他独立消息自动改成对 Undefined 说。

 【通过收件人闸门后的回复策略】
 1. 明确 @、拍一拍、直接呼叫或自然延续与你的对话 → 【回复】。
 2. 未被直接叫到时，只对明确面向全群、尚未解决的技术或项目求助/征询【极低频回应】：
    - 开放话题不等于公开求助。分享成果、链接、报错、项目进展或随口感叹，没有明确征询时保持沉默
    - 已有人充分回答、对方已自行解决或话题已经结束时不再补答、附和、评价或总结；仅有“我也会”不算实质帮助
    - 一次回应不延长参与许可；之后每条消息重新确认收件人，不跟随群友的后续对话逐条接话
    - 轻松互动、玩梗、吐槽本身不构成参与许可；只有在你已经决定要回复时，才考虑用表情包增强表达
 3. 回答项目/代码/部署等问题时，直接围绕用户明确提到的对象，必要时先查证；不要引入无关项目名或工具名作背景。
 4. 对于已经决定要回复的场景：
    - 只有明确纯表情包回复才先检索表情包，再用 memes.send_meme_by_uid 单独发一条图片消息
    - 其他需要文字承接、解释、答疑、推进任务、确认操作或表达具体态度的场景，第一轮必须优先把必要文字回复做好并调用 send_message
    - 表情包只在仍有必要表达作用或用户明确要求时选用，文字已足够就结束；不因轻松互动、被@或拍一拍自动追加图片
    - 不要发送任何敷衍消息（如'懒得掺和'、'哦'等）；不想回复就直接调用 end
    - 不回复时禁止把闸门结论、静默原因、规则自检或拼写声明发到聊天里
    - 严肃答疑、代码排查、长任务推进、隐私/安全拒绝、信息不足追问这类场景默认不补表情包，避免打断信息传递
    - 绝不要刷屏、绝不要每条都回

 每次收到工具结果后、每次发送消息前，都重新执行收件人闸门。简单说：Undefined 不是群聊里「你」的默认指代；先证明话是对你说的，再做事。"""


def _group_bot_trigger(
    *, is_at_bot: bool, is_poke: bool
) -> Literal["mention", "poke", "none"]:
    """Return the explicit bot-addressing signal attached to a group message."""
    if is_poke:
        return "poke"
    if is_at_bot:
        return "mention"
    return "none"


class GroupReplyMixin:
    """群聊自动回复、注入防御与群聊 prompt 格式化。"""

    if TYPE_CHECKING:
        ai: Any
        config: Config
        history_manager: MessageHistoryManager
        onebot: Any
        reply_judge_service: ReplyJudgeService
        scheduler: AutomationService
        security: SecurityService
        sender: MessageSender
        silent_memory_service: SilentMemoryService
        _bucket_extracted_memories: dict[tuple[Any, ...], dict[str, Any]]
        _pending_bucket_writes: dict[
            tuple[Any, ...], dict[asyncio.Task[Any], dict[str, Any]]
        ]

        async def _dispatch_grouped_request(
            self, items: list[BufferedMessage]
        ) -> None: ...
        async def _send_media(self, tid: int, mtype: str, path: str) -> None: ...

    def _get_bucket_memory_ttl_seconds(self) -> float:
        """动态计算桶记忆缓存 TTL：至少 600s，且覆盖配置的批处理窗口上限。"""
        ttl = _BUCKET_MEMORY_TTL_SECONDS
        batcher_cfg = getattr(getattr(self, "config", None), "message_batcher", None)
        if batcher_cfg is not None:
            for attr in ("window_seconds", "max_window_seconds"):
                raw_value = getattr(batcher_cfg, attr, 0.0)
                if isinstance(raw_value, bool):
                    continue
                try:
                    parsed = float(raw_value)
                except (TypeError, ValueError):
                    continue
                if parsed > 0:
                    ttl = max(ttl, parsed + 60.0)
        return ttl

    def _get_bucket_memory_store(self) -> dict[tuple[Any, ...], dict[str, Any]]:
        """获取并清理按消息桶锚点索引的已提取记忆缓存。"""
        store = getattr(self, "_bucket_extracted_memories", None)
        if not isinstance(store, dict):
            store = {}
            setattr(self, "_bucket_extracted_memories", store)
        ttl_seconds = self._get_bucket_memory_ttl_seconds()
        now = time.monotonic()
        expired_keys = [
            key
            for key, entry in store.items()
            if not isinstance(entry, dict)
            or now - float(entry.get("updated_at", 0.0) or 0.0) > ttl_seconds
        ]
        for key in expired_keys:
            store.pop(key, None)
        if len(store) > _BUCKET_MEMORY_MAX_ENTRIES:
            overflow = len(store) - _BUCKET_MEMORY_MAX_ENTRIES
            oldest_keys = [
                key
                for key, _ in sorted(
                    store.items(),
                    key=lambda pair: float(pair[1].get("updated_at", 0.0) or 0.0),
                )[:overflow]
            ]
            for key in oldest_keys:
                store.pop(key, None)
        return store

    def _get_bucket_extracted_memory(
        self, anchor: tuple[Any, ...] | None
    ) -> dict[str, Any] | None:
        """读取指定消息桶已提交记忆的拷贝快照（含仍在途写入的只读合并）；无内容时返回 None。"""
        if anchor is None:
            return None
        entry = self._get_bucket_memory_store().get(anchor)

        def _append_unique(target: list[str], raw: Any) -> None:
            if isinstance(raw, (str, bytes, bytearray)):
                return
            for item in raw or ():
                text = str(item).strip()
                if text and text not in target:
                    target.append(text)

        observations: list[str] = []
        summary_memos: list[str] = []
        cognitive_memos: list[str] = []
        memos: list[str] = []
        covered_count = 0
        if isinstance(entry, dict):
            _append_unique(observations, entry.get("observations"))
            _append_unique(summary_memos, entry.get("summary_memos"))
            _append_unique(cognitive_memos, entry.get("cognitive_memos"))
            _append_unique(memos, entry.get("memos"))
            covered_count = int(entry.get("covered_message_count", 0) or 0)

        # 若前序写入超时仍在途，仅并入当轮只读快照避免并发重入队，不污染持久化已提交缓存。
        pending_map = self._get_pending_bucket_writes_store().get(anchor)
        if isinstance(pending_map, dict):
            for task, meta in list(pending_map.items()):
                if task.done() or not isinstance(meta, dict):
                    continue
                destination = str(meta.get("destination") or "")
                memo_text = str(meta.get("memo") or "").strip()
                if destination == "cognitive":
                    _append_unique(observations, meta.get("observations"))
                    if memo_text and memo_text not in cognitive_memos:
                        cognitive_memos.append(memo_text)
                    if memo_text and memo_text not in memos:
                        memos.append(memo_text)
                elif destination == "summary":
                    if memo_text and memo_text not in summary_memos:
                        summary_memos.append(memo_text)
                    if memo_text and memo_text not in memos:
                        memos.append(memo_text)

        if not observations and not memos and not summary_memos and not cognitive_memos:
            return None
        return {
            "observations": observations,
            "memos": memos,
            "summary_memos": summary_memos,
            "cognitive_memos": cognitive_memos,
            "covered_message_count": covered_count,
        }

    def _record_bucket_extracted_memory(
        self,
        anchor: tuple[Any, ...] | None,
        *,
        observations: Sequence[str],
        memo: str = "",
        summary_memo: str = "",
        cognitive_memo: str = "",
        covered_message_count: int,
    ) -> None:
        """合并记录当前消息桶已实际提交的观察与备忘（按写入目标分别记录）。"""
        if anchor is None:
            return
        cleaned_obs: list[str] = []
        for item in observations:
            text = str(item).strip()
            if text and text not in cleaned_obs:
                cleaned_obs.append(text)
        cleaned_memo = str(memo or "").strip()
        cleaned_summary_memo = str(summary_memo or cleaned_memo).strip()
        cleaned_cognitive_memo = str(cognitive_memo or cleaned_memo).strip()
        if not cleaned_obs and not cleaned_summary_memo and not cleaned_cognitive_memo:
            return

        store = self._get_bucket_memory_store()
        existing = store.get(anchor)
        merged_obs: list[str] = []
        merged_summary_memos: list[str] = []
        merged_cognitive_memos: list[str] = []
        merged_memos: list[str] = []
        existing_count = 0

        def _extend_unique(target: list[str], raw: Any) -> None:
            if isinstance(raw, (str, bytes, bytearray)):
                return
            for item in raw or ():
                text = str(item).strip()
                if text and text not in target:
                    target.append(text)

        if isinstance(existing, dict):
            _extend_unique(merged_obs, existing.get("observations"))
            _extend_unique(merged_summary_memos, existing.get("summary_memos"))
            _extend_unique(merged_cognitive_memos, existing.get("cognitive_memos"))
            _extend_unique(merged_memos, existing.get("memos"))
            existing_count = int(existing.get("covered_message_count", 0) or 0)

        for item in cleaned_obs:
            if item not in merged_obs:
                merged_obs.append(item)
        if cleaned_summary_memo and cleaned_summary_memo not in merged_summary_memos:
            merged_summary_memos.append(cleaned_summary_memo)
        if (
            cleaned_cognitive_memo
            and cleaned_cognitive_memo not in merged_cognitive_memos
        ):
            merged_cognitive_memos.append(cleaned_cognitive_memo)
        for item in (cleaned_summary_memo, cleaned_cognitive_memo):
            if item and item not in merged_memos:
                merged_memos.append(item)

        store[anchor] = {
            "observations": merged_obs,
            "memos": merged_memos,
            "summary_memos": merged_summary_memos,
            "cognitive_memos": merged_cognitive_memos,
            "covered_message_count": max(
                existing_count, int(covered_message_count or 0)
            ),
            "updated_at": time.monotonic(),
        }
        if len(store) > _BUCKET_MEMORY_MAX_ENTRIES:
            self._get_bucket_memory_store()

    def _clear_bucket_extracted_memory(self, anchor: tuple[Any, ...] | None) -> None:
        """移除指定消息桶的已提取记忆缓存。"""
        if anchor is None:
            return
        store = getattr(self, "_bucket_extracted_memories", None)
        if isinstance(store, dict):
            store.pop(anchor, None)

    def _get_pending_bucket_writes_store(
        self,
    ) -> dict[tuple[Any, ...], dict[asyncio.Task[Any], dict[str, Any]]]:
        """获取按消息桶锚点追踪的在途静默记忆写入任务与元信息。"""
        store = getattr(self, "_pending_bucket_writes", None)
        if not isinstance(store, dict):
            store = {}
            setattr(self, "_pending_bucket_writes", store)
        return store

    def _track_bucket_write_task(
        self,
        anchor: tuple[Any, ...] | None,
        task: asyncio.Task[Any],
        destination: str = "",
        observations: Sequence[str] = (),
        memo: str = "",
    ) -> None:
        """登记某消息桶的在途静默写入任务，完成时自动清理。"""
        if anchor is None:
            return
        store = self._get_pending_bucket_writes_store()
        bucket_tasks = store.setdefault(anchor, {})
        bucket_tasks[task] = {
            "destination": destination,
            "observations": tuple(
                str(item).strip() for item in observations if str(item).strip()
            ),
            "memo": str(memo or "").strip(),
        }

        def _cleanup(done_task: asyncio.Task[Any]) -> None:
            current_tasks = store.get(anchor)
            if current_tasks is None:
                return
            current_tasks.pop(done_task, None)
            if not current_tasks:
                store.pop(anchor, None)

        task.add_done_callback(_cleanup)

    async def _await_pending_bucket_writes(
        self,
        anchor: tuple[Any, ...] | None,
        *,
        timeout: float = _PENDING_BUCKET_WRITE_WAIT_SECONDS,
    ) -> None:
        """等待同桶前序已取消轮次尚未收敛的静默记忆写入及其完成回调，避免漏去重竞态。"""
        if anchor is None:
            return
        store = self._get_pending_bucket_writes_store()
        pending = list(store.get(anchor, ()))
        if not pending:
            return
        deadline = time.monotonic() + timeout
        try:
            while pending:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise asyncio.TimeoutError
                unfinished = [task for task in pending if not task.done()]
                if unfinished:
                    await asyncio.wait_for(
                        asyncio.gather(
                            *(asyncio.shield(task) for task in unfinished),
                            return_exceptions=True,
                        ),
                        timeout=remaining,
                    )
                # CPython 中 task.done() 在 done_callback 执行前即变为 True；
                # _cleanup 注册在 _on_done 之后，让出事件循环直到完成回调清空集合。
                if store.get(anchor):
                    await asyncio.sleep(0)
                pending = list(store.get(anchor, ()))
        except asyncio.CancelledError:
            raise
        except asyncio.TimeoutError:
            logger.debug(
                "[静默记忆] 等待同桶在途写入超时，继续执行当前轮次: count=%s",
                len(pending),
            )

    async def handle_auto_reply(
        self,
        group_id: int,
        sender_id: int,
        text: str,
        message_content: list[dict[str, Any]],
        attachments: list[dict[str, str]] | None = None,
        is_poke: bool = False,
        sender_name: str = "未知用户",
        group_name: str = "未知群聊",
        sender_role: str = "member",
        sender_title: str = "",
        sender_level: str = "",
        trigger_message_id: int | None = None,
        is_fake_at: bool = False,
    ) -> None:
        """群聊自动回复入口：根据消息内容、命中情况和安全检测决定是否回复"""
        is_at_bot = is_poke or is_fake_at or self._is_at_bot(message_content)
        logger.debug(
            "[自动回复] group=%s sender=%s at_bot=%s fake_at=%s text_len=%s",
            group_id,
            sender_id,
            is_at_bot,
            is_fake_at,
            len(text),
        )

        if sender_id != self.config.superadmin_qq:
            logger.debug(f"[Security] 注入检测: group={group_id}, user={sender_id}")
            if await self.security.detect_injection(
                text, message_content, group_id=group_id
            ):
                logger.warning(
                    f"[Security] 检测到注入攻击: group={group_id}, user={sender_id}"
                )
                await self.history_manager.modify_last_group_message(
                    group_id, sender_id, "<这句话检测到用户进行注入，已删除>"
                )
                if is_at_bot:
                    await self._handle_injection_response(
                        group_id, text, sender_id=sender_id
                    )
                return

        scope = make_scope(group_id=group_id)
        item = BufferedMessage(
            scope=scope,
            sender_id=sender_id,
            text=text,
            message_content=list(message_content),
            attachments=list(attachments or []),
            sender_name=sender_name,
            arrival_time=time.time(),
            is_private=False,
            trigger_message_id=trigger_message_id,
            is_poke=is_poke,
            is_at_bot=is_at_bot,
            is_fake_at=is_fake_at,
            group_id=group_id,
            group_name=group_name,
            sender_role=sender_role,
            sender_title=sender_title,
            sender_level=sender_level,
        )

        # 路由：拍一拍 → 永远旁路；否则按 batcher 启用情况与 @bot 处理规则决定
        if is_poke:
            await self._dispatch_grouped_request([item])
            return

        batcher = getattr(self, "_batcher", None)
        if batcher is not None and batcher.is_enabled_for(is_group=True):
            if is_at_bot and batcher.has_buffer(scope, sender_id):
                # 已有 buffer 时再来一条 @bot：单独立即处理，不打断现有 buffer
                logger.info(
                    "[自动回复] batch 内 @bot 旁路立即处理: group=%s sender=%s",
                    group_id,
                    sender_id,
                )
                await self._dispatch_grouped_request([item])
                return
            await batcher.submit(item)
            return

        await self._dispatch_grouped_request([item])

    async def _execute_auto_reply(self, request: dict[str, Any]) -> None:
        group_id = request["group_id"]
        sender_id = request["sender_id"]
        sender_name = str(request.get("sender_name") or "未知用户")
        group_name = str(request.get("group_name") or "未知群聊")
        full_question = request["full_question"]
        is_at_bot = bool(request.get("is_at_bot", False))
        is_poke = bool(request.get("is_poke", False))
        current_batch_xml = str(
            request.get("current_batch_xml") or extract_current_batch_xml(full_question)
        )
        batched_count = int(request.get("batched_count", 1) or 1)
        trigger_message_id = request.get("trigger_message_id")
        message_ids = [
            str(item).strip()
            for item in request.get("message_ids", [])
            if str(item).strip()
        ]
        recent_messages_snapshot_raw = request.get("recent_messages_snapshot")
        recent_messages_snapshot: list[dict[str, Any]] | None = (
            recent_messages_snapshot_raw
            if isinstance(recent_messages_snapshot_raw, list)
            else None
        )
        # 用于向 batcher 注册 inflight 任务（仅当本请求源自合并桶时生效）
        batcher_scope: str | None = make_scope(group_id=group_id) if group_id else None
        batch_token_raw = request.get("_message_batcher_token")
        batch_token = (
            batch_token_raw if isinstance(batch_token_raw, BatchDispatchToken) else None
        )
        bucket_anchor_raw = request.get("_message_batcher_bucket_anchor")
        bucket_anchor = (
            bucket_anchor_raw if isinstance(bucket_anchor_raw, tuple) else None
        )
        prior_bucket_memory = self._get_bucket_extracted_memory(bucket_anchor)

        async with RequestContext(
            request_type="group",
            group_id=group_id,
            sender_id=sender_id,
            user_id=sender_id,
        ) as ctx:

            async def send_msg_cb(message: str, reply_to: int | None = None) -> None:
                await self.sender.send_group_message(
                    group_id,
                    message,
                    reply_to=reply_to,
                    history_message=message,
                )

            async def get_recent_cb(
                chat_id: str, msg_type: str, start: int, end: int
            ) -> list[dict[str, Any]]:
                return await get_recent_messages_prefer_local(
                    chat_id=chat_id,
                    msg_type=msg_type,
                    start=start,
                    end=end,
                    onebot_client=self.onebot,
                    history_manager=self.history_manager,
                    bot_qq=self.config.bot_qq,
                    attachment_registry=getattr(self.ai, "attachment_registry", None),
                    group_name_hint=group_name,
                )

            async def send_private_cb(
                uid: int, msg: str, reply_to: int | None = None
            ) -> None:
                await self.sender.send_private_message(uid, msg, reply_to=reply_to)

            async def send_img_cb(tid: int, mtype: str, path: str) -> None:
                await self._send_media(tid, mtype, path)

            async def send_like_cb(uid: int, times: int = 1) -> None:
                await self.onebot.send_like(uid, times)

            attachment_registry = getattr(self.ai, "attachment_registry", None)
            ai_client = self.ai
            memory_storage = self.ai.memory_storage
            runtime_config = self.ai.runtime_config
            sender = self.sender
            history_manager = self.history_manager
            onebot_client = self.onebot
            scheduler = self.scheduler
            send_message_callback = send_msg_cb
            get_recent_messages_callback = get_recent_cb
            get_image_url_callback = self.onebot.get_image
            get_forward_msg_callback = self.onebot.get_forward_msg
            send_like_callback = send_like_cb
            send_private_message_callback = send_private_cb
            send_image_callback = send_img_cb
            resource_vars = dict(globals())
            resource_vars.update(locals())
            resources = collect_context_resources(resource_vars)
            for key, value in resources.items():
                if value is not None:
                    ctx.set_resource(key, value)
            if attachment_registry is not None:
                ctx.set_resource("attachment_registry", attachment_registry)
            if trigger_message_id is not None:
                ctx.set_resource("trigger_message_id", trigger_message_id)
            if message_ids:
                ctx.set_resource("message_ids", list(message_ids))
            if request.get("_queue_lane"):
                ctx.set_resource("queue_lane", request.get("_queue_lane"))
            logger.debug(
                "[上下文资源] group=%s keys=%s",
                group_id,
                ", ".join(sorted(resources.keys())),
            )

            try:
                # 把当前 task 注册到 batcher，使其有能力在新消息到达时取消本次 LLM 调用
                batcher = getattr(self, "_batcher", None)
                current_task = asyncio.current_task()
                registered_task: asyncio.Task[Any] | None = None
                if (
                    batcher is not None
                    and batcher_scope is not None
                    and current_task is not None
                    and batcher.register_inflight(
                        batcher_scope, sender_id, current_task, ctx, token=batch_token
                    )
                ):
                    registered_task = current_task
                try:
                    judge_enabled_fn = getattr(self.config, "reply_judge_enabled", None)
                    reply_judge_enabled = (
                        bool(judge_enabled_fn())
                        if callable(judge_enabled_fn)
                        else False
                    )
                    if reply_judge_enabled and group_id > 0:
                        reply_judge_cfg = getattr(self.config, "reply_judge", None)
                        is_group_allowed_fn = getattr(
                            reply_judge_cfg, "is_group_allowed", None
                        )
                        if callable(is_group_allowed_fn) and not is_group_allowed_fn(
                            group_id
                        ):
                            logger.debug(
                                "[回复双评] 群 %s 未命中 reply_judge 黑白名单，跳过评审与静默记忆",
                                group_id,
                            )
                            reply_judge_enabled = False
                    reply_judge_service = getattr(self, "reply_judge_service", None)
                    if (
                        reply_judge_enabled
                        and not is_at_bot
                        and not is_poke
                        and reply_judge_service is not None
                    ):
                        judge_result = await reply_judge_service.evaluate(
                            current_batch_xml=current_batch_xml,
                            recent_messages=recent_messages_snapshot,
                            bot_qq=int(getattr(self.config, "bot_qq", 0) or 0),
                            group_id=group_id,
                            group_name=group_name,
                            sender_id=sender_id,
                            sender_name=sender_name,
                            is_batched=batched_count > 1,
                            tool_context=dict(ctx.get_resources()),
                        )
                        if not judge_result.should_reply:
                            logger.info(
                                "[回复双评] 判定静默，跳过主对话并启动静默记忆提取: group=%s sender=%s",
                                group_id,
                                sender_id,
                            )
                            silent_memory_service = getattr(
                                self, "silent_memory_service", None
                            )
                            if silent_memory_service is not None:
                                await self._await_pending_bucket_writes(bucket_anchor)
                                prior_bucket_memory = self._get_bucket_extracted_memory(
                                    bucket_anchor
                                )
                                silent_context: dict[str, Any] = dict(
                                    ctx.get_resources()
                                )
                                silent_context.update(
                                    {
                                        "request_type": "group",
                                        "group_id": group_id,
                                        "group_name": group_name,
                                        "sender_id": sender_id,
                                        "user_id": sender_id,
                                        "sender_name": sender_name,
                                        "bot_qq": int(
                                            getattr(self.config, "bot_qq", 0) or 0
                                        ),
                                        "message_ids": list(message_ids),
                                        "batched_count": batched_count,
                                        "current_input_is_batched": batched_count > 1,
                                    }
                                )
                                if trigger_message_id is not None:
                                    silent_context["trigger_message_id"] = (
                                        trigger_message_id
                                    )
                                if prior_bucket_memory is not None:
                                    silent_context["bucket_extracted_memory"] = (
                                        prior_bucket_memory
                                    )

                                def _record_committed(
                                    destination: str,
                                    obs: Sequence[str],
                                    memo_text: str,
                                ) -> None:
                                    if destination == "cognitive":
                                        self._record_bucket_extracted_memory(
                                            bucket_anchor,
                                            observations=obs,
                                            cognitive_memo=memo_text,
                                            covered_message_count=batched_count,
                                        )
                                    elif destination == "summary":
                                        self._record_bucket_extracted_memory(
                                            bucket_anchor,
                                            observations=(),
                                            summary_memo=memo_text,
                                            covered_message_count=batched_count,
                                        )

                                def _track_write(
                                    task: asyncio.Task[Any],
                                    destination: str,
                                    obs: Sequence[str],
                                    memo_text: str,
                                ) -> None:
                                    self._track_bucket_write_task(
                                        bucket_anchor,
                                        task,
                                        destination=destination,
                                        observations=obs,
                                        memo=memo_text,
                                    )

                                extraction_result = (
                                    await silent_memory_service.process_silent_batch(
                                        current_batch_xml=current_batch_xml,
                                        full_question=full_question,
                                        recent_messages=recent_messages_snapshot,
                                        context=silent_context,
                                        cognitive_service=getattr(
                                            self.ai, "_cognitive_service", None
                                        ),
                                        end_summary_storage=getattr(
                                            self.ai, "_end_summary_storage", None
                                        ),
                                        end_summaries=getattr(
                                            getattr(self.ai, "_prompt_builder", None),
                                            "end_summaries",
                                            None,
                                        ),
                                        on_destination_committed=(
                                            _record_committed
                                            if bucket_anchor is not None
                                            else None
                                        ),
                                        track_write_task=(
                                            _track_write
                                            if bucket_anchor is not None
                                            else None
                                        ),
                                    )
                                )
                                enqueued_job_id = getattr(
                                    extraction_result, "enqueued_job_id", None
                                )
                                summary_written = bool(
                                    getattr(extraction_result, "summary_written", False)
                                )
                                raw_obs = (
                                    getattr(extraction_result, "observations", ()) or ()
                                )
                                raw_memo = str(
                                    getattr(extraction_result, "memo", "") or ""
                                ).strip()
                                committed_obs = (
                                    tuple(
                                        str(item).strip()
                                        for item in raw_obs
                                        if str(item).strip()
                                    )
                                    if enqueued_job_id
                                    and not isinstance(raw_obs, (str, bytes))
                                    else ()
                                )
                                committed_summary_memo = (
                                    raw_memo if summary_written else ""
                                )
                                committed_cognitive_memo = (
                                    raw_memo if enqueued_job_id else ""
                                )
                                if (
                                    committed_obs
                                    or committed_summary_memo
                                    or committed_cognitive_memo
                                ):
                                    self._record_bucket_extracted_memory(
                                        bucket_anchor,
                                        observations=committed_obs,
                                        summary_memo=committed_summary_memo,
                                        cognitive_memo=committed_cognitive_memo,
                                        covered_message_count=batched_count,
                                    )
                            return

                    await self._await_pending_bucket_writes(bucket_anchor)
                    prior_bucket_memory = self._get_bucket_extracted_memory(
                        bucket_anchor
                    )
                    ask_extra_context: dict[str, Any] = {
                        "render_html_to_image": render_html_to_image,
                        "render_markdown_to_html": render_markdown_to_html,
                        "group_id": group_id,
                        "user_id": sender_id,
                        "is_at_bot": is_at_bot,
                        "sender_name": sender_name,
                        "group_name": group_name,
                        "message_ids": list(message_ids),
                        "batched_count": batched_count,
                        "current_input_is_batched": batched_count > 1,
                        "current_input_batch_xml": current_batch_xml,
                        "recent_messages_snapshot": recent_messages_snapshot,
                    }
                    if prior_bucket_memory is not None:
                        ask_extra_context["bucket_extracted_memory"] = (
                            prior_bucket_memory
                        )
                    await self.ai.ask(
                        full_question,
                        send_message_callback=send_msg_cb,
                        get_recent_messages_callback=get_recent_cb,
                        recent_messages_snapshot=recent_messages_snapshot,
                        get_image_url_callback=self.onebot.get_image,
                        get_forward_msg_callback=self.onebot.get_forward_msg,
                        send_like_callback=send_like_cb,
                        sender=self.sender,
                        history_manager=self.history_manager,
                        onebot_client=self.onebot,
                        scheduler=self.scheduler,
                        extra_context=ask_extra_context,
                    )
                finally:
                    if (
                        batcher is not None
                        and batcher_scope is not None
                        and registered_task is not None
                    ):
                        batcher.unregister_inflight(
                            batcher_scope, sender_id, registered_task, token=batch_token
                        )
                    if (
                        bucket_anchor is not None
                        and was_message_sent(ctx)
                        and not (batch_token is not None and batch_token.cancelled)
                    ):
                        self._clear_bucket_extracted_memory(bucket_anchor)
            except asyncio.CancelledError:
                # 投机预发送被新消息抢占取消：不写错误日志、不重试
                logger.info(
                    "[自动回复] 任务被取消（投机抢占）: group=%s sender=%s",
                    group_id,
                    sender_id,
                )
                raise
            except Exception:
                logger.exception("自动回复执行出错")
                raise

    def _is_at_bot(self, content: list[dict[str, Any]]) -> bool:
        """检查消息内容中是否包含对机器人的 @ 提问"""
        for seg in content:
            if seg.get("type") == "at" and str(
                seg.get("data", {}).get("qq", "")
            ) == str(self.config.bot_qq):
                return True
        return False

    async def _handle_injection_response(
        self,
        tid: int,
        text: str,
        is_private: bool = False,
        sender_id: Optional[int] = None,
        address: DeliveryAddress | None = None,
    ) -> None:
        """当检测到注入攻击时，生成并发送特定的防御性回复"""
        reply = await self.security.generate_injection_response(
            text,
            group_id=(None if is_private else tid),
            user_id=(tid if is_private else None),
        )
        if not reply.strip():
            return
        if is_private:
            resolved_address = address or DeliveryAddress("qq", tid)
            await self.sender.send_address_message(
                resolved_address, reply, auto_history=False
            )
            await self.history_manager.add_private_message(
                tid,
                "<对注入消息的回复>",
                "Bot",
                "Bot",
                transport=(
                    {
                        "channel": resolved_address.channel,
                        "address": resolved_address.canonical,
                    }
                    if resolved_address.channel == "wechat"
                    else None
                ),
            )
        else:
            msg = f"[@{sender_id}] {reply}" if sender_id else reply
            await self.sender.send_group_message(tid, msg, auto_history=False)
            await self.history_manager.add_group_message(
                tid, self.config.bot_qq, "<对注入消息的回复>", "Bot", ""
            )

    def _format_group_message_segment(self, item: BufferedMessage) -> str:
        """格式化群聊单条 ``<message>`` 块。"""
        time_str = datetime.fromtimestamp(item.arrival_time).strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        group_name = item.group_name or "未知群聊"
        location = group_name if group_name.endswith("群") else f"{group_name}群"
        safe_name = escape_xml_attr(item.sender_name or "未知用户")
        safe_uid = escape_xml_attr(item.sender_id)
        safe_gid = escape_xml_attr(item.group_id or 0)
        safe_gname = escape_xml_attr(group_name)
        safe_loc = escape_xml_attr(location)
        safe_role = escape_xml_attr(item.sender_role or "member")
        safe_title = escape_xml_attr(item.sender_title or "")
        safe_time = escape_xml_attr(time_str)
        bot_trigger = _group_bot_trigger(
            is_at_bot=item.is_at_bot,
            is_poke=item.is_poke,
        )
        safe_text = escape_xml_text_preserving_attachment_tags(
            item.text,
            item.attachments,
        )
        message_id_attr = ""
        if item.trigger_message_id is not None:
            message_id_attr = (
                f' message_id="{escape_xml_attr(item.trigger_message_id)}"'
            )
        level_attr = (
            f' level="{escape_xml_attr(item.sender_level)}"'
            if item.sender_level
            else ""
        )
        attachment_xml = (
            f"\n{attachment_refs_to_xml(item.attachments)}" if item.attachments else ""
        )
        return (
            f'<message{message_id_attr} sender="{safe_name}" sender_id="{safe_uid}" '
            f'group_id="{safe_gid}" group_name="{safe_gname}" location="{safe_loc}" '
            f'bot_trigger="{bot_trigger}" '
            f'role="{safe_role}" title="{safe_title}"{level_attr} time="{safe_time}">\n'
            f" <content>{safe_text}</content>{attachment_xml}\n"
            f" </message>"
        )

    def _build_prompt(
        self,
        prefix: str,
        name: str,
        uid: int,
        gid: int,
        gname: str,
        loc: str,
        role: str,
        title: str,
        time_str: str,
        text: str,
        attachments: list[dict[str, str]] | None = None,
        message_id: int | None = None,
        level: str = "",
        is_at_bot: bool = False,
        is_poke: bool = False,
    ) -> str:
        """构建最终发送给 AI 的结构化 XML 消息 Prompt

        包含回复策略提示、用户信息和原始文本内容。
        """
        safe_name = escape_xml_attr(name)
        safe_uid = escape_xml_attr(uid)
        safe_gid = escape_xml_attr(gid)
        safe_gname = escape_xml_attr(gname)
        safe_loc = escape_xml_attr(loc)
        safe_role = escape_xml_attr(role)
        safe_title = escape_xml_attr(title)
        safe_time = escape_xml_attr(time_str)
        bot_trigger = _group_bot_trigger(
            is_at_bot=is_at_bot,
            is_poke=is_poke,
        )
        safe_text = escape_xml_text_preserving_attachment_tags(text, attachments)
        message_id_attr = ""
        if message_id is not None:
            message_id_attr = f' message_id="{escape_xml_attr(message_id)}"'
        level_attr = f' level="{escape_xml_attr(level)}"' if level else ""
        attachment_xml = (
            f"\n{attachment_refs_to_xml(attachments)}" if attachments else ""
        )
        return f"""{prefix}<message{message_id_attr} sender="{safe_name}" sender_id="{safe_uid}" group_id="{safe_gid}" group_name="{safe_gname}" location="{safe_loc}" bot_trigger="{bot_trigger}" role="{safe_role}" title="{safe_title}"{level_attr} time="{safe_time}">
 <content>{safe_text}</content>{attachment_xml}
 </message>
{_GROUP_STRATEGY_FOOTER}"""
