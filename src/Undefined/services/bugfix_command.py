"""Bugfix（/bugfix）命令实现：读取群上下文并生成娱乐性诊断。

从 `services/command.py` 拆出，作为 `CommandDispatcher` 的 mixin。
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit
from uuid import uuid4

from Undefined.utils.paths import file_uri_path_text

from Undefined.attachments.segments import is_http_url
from Undefined.ai.multimodal.analyzer import MediaReadError
from Undefined.faq import extract_faq_title
from Undefined.onebot import (
    get_message_content,
    get_message_sender_id,
    parse_message_time,
    try_parse_message_time,
)

if TYPE_CHECKING:
    from Undefined.ai import AIClient
    from Undefined.faq import FAQStorage
    from Undefined.config import Config
    from Undefined.onebot import OneBotClient
    from Undefined.utils.sender import MessageSender

logger = logging.getLogger(__name__)


class HistoryIncomplete(Exception):
    """The requested history interval could not be covered."""


class BugfixCommandMixin:
    """`/bugfix` 命令的上下文收集与诊断实现。"""

    if TYPE_CHECKING:
        config: Config
        ai: AIClient
        sender: MessageSender
        onebot: OneBotClient
        faq_storage: FAQStorage

    async def handle_bugfix(
        self, group_id: int, admin_id: int, args: list[str]
    ) -> None:
        """处理 /bugfix 命令，通过分析聊天记录自动生成 FAQ 归档"""
        # 1. 参数解析
        parsed = self._parse_bugfix_args(args)
        if isinstance(parsed, str):
            await self.sender.send_group_message(group_id, parsed)
            return

        target_qqs, start_date, end_date, start_str, end_str = parsed

        await self.sender.send_group_message(
            group_id, "🔍 正在获取对话记录进行回溯分析..."
        )

        try:
            # 2. 获取并处理消息
            ws = getattr(self.onebot, "ws", None)
            messages = await self._fetch_messages(
                group_id, target_qqs, start_date, end_date
            )
            if not messages:
                await self.sender.send_group_message(
                    group_id, "❌ 未找到符合条件的对话记录。"
                )
                return

            processed_text = await self._process_messages(
                messages, group_id=group_id, ws=ws
            )

            # 3. 生成摘要总结
            summary = await self._obtain_bugfix_summary(group_id, processed_text)

            # 4. 生成标题并入库
            title = extract_faq_title(summary)
            if not title or title == "未命名问题":
                try:
                    title = await self.ai.generate_title(summary, group_id=group_id)
                except TypeError:
                    title = await self.ai.generate_title(summary)

            faq = await self.faq_storage.create(
                group_id=group_id,
                target_qq=target_qqs[0],
                start_time=start_str,
                end_time=end_str,
                title=title,
                content=summary,
            )

            result_msg = f"✅ Bug 修复分析完成！\n\n📌 FAQ ID: {faq.id}\n📋 标题: {title}\n\n{summary}"
            await self.sender.send_group_message(group_id, result_msg)

        except HistoryIncomplete as exc:
            await self.sender.send_group_message(group_id, str(exc))
        except Exception as e:
            error_id = uuid4().hex[:8]
            logger.exception("Bugfix 失败: error_id=%s err=%s", error_id, e)
            await self.sender.send_group_message(
                group_id,
                f"❌ Bug 修复分析失败，请稍后重试（错误码: {error_id}）",
            )

    def _parse_bugfix_args(
        self, args: list[str]
    ) -> tuple[list[int], datetime, datetime, str, str] | str:
        """解析 bugfix 命令的参数"""
        if len(args) < 3:
            return (
                "❌ 用法: /bugfix <QQ号|@用户1> [QQ号|@用户2] ... <开始时间> <结束时间>\n"
                "时间格式: YYYY/MM/DD/HH:MM，结束时间可用 now\n"
                "示例: /bugfix 123456 2024/12/01/09:00 now"
            )

        try:
            # 防御性归一化：常规路径 parse_command 已把 [@QQ号(昵称)] 转成纯数字，
            # 这里兜底支持未经过该层的直接调用，保证与用法文案的 <QQ号|@用户> 一致；
            # 懒加载避免与 command.py 的模块级循环导入
            from Undefined.services.command import _normalize_qq_arg

            target_qqs = [int(_normalize_qq_arg(arg)) for arg in args[:-2]]
            start_str, end_str_raw = args[-2], args[-1]
            start_date = datetime.strptime(start_str, "%Y/%m/%d/%H:%M")

            if end_str_raw.lower() == "now":
                end_date, end_str = datetime.now(), "now"
            else:
                end_date, end_str = (
                    datetime.strptime(end_str_raw, "%Y/%m/%d/%H:%M"),
                    end_str_raw,
                )

            return target_qqs, start_date, end_date, start_str, end_str
        except ValueError:
            return "❌ 参数格式错误：QQ号应为数字或 @ 提及，时间格式应为 YYYY/MM/DD/HH:MM。"

    async def _obtain_bugfix_summary(self, group_id: int, processed_text: str) -> str:
        """利用 AI 生成聊天记录的 Bug 分析摘要"""
        total_tokens = self.ai.count_tokens(processed_text)
        summary_cfg = (
            (
                getattr(self.config, "summary_model", None)
                if getattr(self.config, "summary_model_configured", False)
                else None
            )
            or getattr(self.config, "agent_model", None)
            or self.config.chat_model
        )
        if hasattr(summary_cfg, "resolve_for_group"):
            summary_cfg = summary_cfg.resolve_for_group(group_id)
        raw_max_tokens = getattr(summary_cfg, "max_tokens", 0)
        max_tokens = (
            int(raw_max_tokens)
            if isinstance(raw_max_tokens, int)
            and not isinstance(raw_max_tokens, bool)
            and raw_max_tokens > 0
            else int(getattr(self.config.chat_model, "max_tokens", 8192) or 8192)
        )

        async def _summarize_chunk(text_chunk: str) -> str:
            try:
                return str(await self.ai.summarize_chat(text_chunk, group_id=group_id))
            except TypeError:
                return str(await self.ai.summarize_chat(text_chunk))

        if total_tokens <= max_tokens:
            return await _summarize_chunk(processed_text)

        await self.sender.send_group_message(
            group_id, f"📊 消息较长（{total_tokens} tokens），正在分段处理..."
        )
        chunks = self.ai.split_messages_by_tokens(processed_text, max_tokens)
        summaries = [await _summarize_chunk(chunk) for chunk in chunks]
        try:
            return str(await self.ai.merge_summaries(summaries, group_id=group_id))
        except TypeError:
            return str(await self.ai.merge_summaries(summaries))

    async def _fetch_messages(
        self,
        group_id: int,
        target_qqs: list[int],
        start_date: datetime,
        end_date: datetime,
    ) -> list[dict[str, Any]]:
        ws = getattr(self.onebot, "ws", None)
        targets = set(target_qqs)
        results = []
        seen: set[str] = set()
        cursors: set[str] = set()
        cursor: str | None = None
        earliest: datetime | None = None
        latest: datetime | None = None
        reason = "已达到分页上限"
        try:
            async with asyncio.timeout(60):
                profile = await self.onebot.get_backend_profile()
                known = profile in {"purehuman", "purehuman_legacy", "napcat"}
                for _ in range(100 if known else 1):
                    if getattr(self.onebot, "ws", None) is not ws:
                        raise ConnectionError()
                    page = await self.onebot.get_group_msg_history(
                        group_id, count=200 if known else 2500, message_seq=cursor
                    )
                    if getattr(self.onebot, "ws", None) is not ws:
                        raise ConnectionError()
                    if not page:
                        reason = "协议端没有更早记录"
                        break
                    dated = [
                        (dt, m)
                        for m in page
                        if (dt := try_parse_message_time(m)) is not None
                    ]
                    if len(dated) != len(page) or any(
                        m.get("group_id") is not None
                        and str(m["group_id"]) != str(group_id)
                        for _, m in dated
                    ):
                        reason = "历史记录缺少时间或群号不符"
                        break
                    oldest = min(dt for dt, _ in dated)
                    ties = [m for dt, m in dated if dt == oldest]
                    # NapCat puts its hashed short ID in message_seq; real_seq is the QQ sequence.
                    seq_key = "real_seq" if profile == "napcat" else "message_seq"
                    if all(
                        str(m.get(seq_key, "")).isascii()
                        and str(m.get(seq_key, "")).isdigit()
                        and len(str(m[seq_key])) <= 20
                        for m in ties
                    ):
                        boundary = min(ties, key=lambda m: int(m[seq_key]))
                    else:
                        boundary = ties[
                            0
                        ]  # Both backends return native chronological order.
                    earliest = min(oldest, earliest or oldest)
                    newest = max(dt for dt, _ in dated)
                    latest = max(newest, latest or newest)
                    for dt, m in dated:
                        key = str(m.get("message_id", ""))
                        if key and key in seen:
                            continue
                        if key:
                            seen.add(key)
                        if (
                            start_date <= dt <= end_date
                            and get_message_sender_id(m) in targets
                        ):
                            results.append(m)
                    if oldest < start_date:
                        return sorted(results, key=parse_message_time)
                    if not known:
                        reason = "当前协议端仅查询最近 2500 条"
                        break
                    raw = boundary.get(
                        "message_id" if profile == "napcat" else "message_seq"
                    )
                    if raw in (None, "", 0, "0") or str(raw) in cursors:
                        reason = "历史游标缺失或不再推进"
                        break
                    cursor = str(raw)
                    cursors.add(cursor)
        except (TimeoutError, ConnectionError):
            reason = "查询超时或连接已变更"
        except Exception:
            logger.warning("历史分页请求失败", exc_info=True)
            reason = "历史请求失败"
        coverage = (
            f"{earliest:%Y-%m-%d %H:%M:%S} 至 {latest:%Y-%m-%d %H:%M:%S}"
            if earliest and latest
            else "未取得历史记录"
        )
        raise HistoryIncomplete(
            f"未完整覆盖请求时段：{reason}。已查询：{coverage}。未生成 FAQ。"
        )

    async def _bugfix_image(
        self,
        data: dict[str, Any],
        origin: Any,
        *,
        group_id: int | None = None,
    ) -> str:
        limit = 20 * 1024 * 1024
        cap = getattr(
            getattr(self, "config", None),
            "attachment_remote_download_max_size_mb",
            None,
        )
        if isinstance(cap, (int, float)) and cap > 0:
            limit = min(limit, int(cap * 1024 * 1024))
        ref = str(data.get("file") or "").strip()
        direct = str(data.get("url") or "").strip()
        candidates = [direct] if direct else []
        info: dict[str, Any] = {}
        opaque_ref = bool(
            ref
            and not is_http_url(ref)
            and not ref.startswith(("base64://", "data:", "file://"))
            and not Path(ref).is_absolute()
        )
        if opaque_ref:
            try:
                info = await self.onebot.get_image_info(ref, origin=origin)
            except Exception:
                pass
        elif ref:
            candidates.append(ref)
        for key in ("url", "file"):
            val = str(info.get(key) or "").strip()
            if val:
                candidates.append(val)

        def is_local_candidate(value: str) -> bool:
            if not value or len(value) > 4096 or "\x00" in value:
                return False
            if value.startswith("file://"):
                try:
                    if urlsplit(value).netloc.lower() not in ("", "localhost"):
                        return False
                    value = file_uri_path_text(value)
                except ValueError:
                    return False
            return Path(value).is_absolute() and not value.startswith(("//", "\\\\"))

        ordered = [v for v in candidates if is_local_candidate(v)]
        ordered.extend(v for v in candidates if is_http_url(v))
        ordered.extend(v for v in candidates if v.startswith(("base64://", "data:")))
        b64 = info.get("base64")
        if isinstance(b64, str) and 0 < len(b64) <= (limit + 2) // 3 * 4 + 128:
            ordered.append(
                b64 if b64.startswith(("base64://", "data:")) else "base64://" + b64
            )

        async def analyze(value: str) -> str:
            try:
                result = await self.ai.analyze_multimodal(
                    value, "image", strict_image_limit=limit, group_id=group_id
                )
            except TypeError:
                result = await self.ai.analyze_multimodal(
                    value, "image", strict_image_limit=limit
                )
            return f"[pic]<desc>{result.get('description', '')}</desc><text>{result.get('ocr_text', '')}</text>[/pic]"

        try:
            for value in dict.fromkeys(ordered):
                try:
                    return await analyze(value)
                except MediaReadError:
                    continue
            if opaque_ref:
                path, _ = await self.onebot.download_file_image_stream(
                    file=ref, origin=origin, max_bytes=limit
                )
                try:
                    return await analyze(str(path))
                finally:
                    path.unlink(missing_ok=True)
        except Exception:
            logger.debug("历史图片处理失败", exc_info=True)
        return "[pic]<desc>图片处理失败</desc>[/pic]"

    async def _process_messages(
        self,
        messages: list[dict[str, Any]],
        *,
        group_id: int | None = None,
        ws: Any = None,
    ) -> str:
        lines = []
        for msg in messages:
            sender_id = get_message_sender_id(msg)
            msg_time = parse_message_time(msg).strftime("%Y-%m-%d %H:%M:%S")
            content = get_message_content(msg)
            text_parts = []
            for segment in content:
                seg_type, seg_data = segment.get("type", ""), segment.get("data", {})
                if seg_type == "text":
                    text_parts.append(seg_data.get("text", ""))
                elif seg_type == "image":
                    if ws is not None and getattr(self.onebot, "ws", None) is not ws:
                        raise HistoryIncomplete("连接已变更，未生成 FAQ。")
                    capture = getattr(self.onebot, "capture_media_origin", None)
                    origin = (
                        capture(
                            message_id=msg.get("message_id"),
                            group_id=group_id or msg.get("group_id"),
                        )
                        if capture
                        else None
                    )
                    text_parts.append(
                        await self._bugfix_image(
                            seg_data,
                            origin,
                            group_id=group_id or msg.get("group_id"),
                        )
                    )
                elif seg_type == "at":
                    text_parts.append(f"@{seg_data.get('qq', '')}")
            if text_parts:
                lines.append(f"[{msg_time}] {sender_id}: {''.join(text_parts)}")
        return "\n".join(lines)
