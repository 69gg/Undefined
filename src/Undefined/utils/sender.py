"""消息发送管理"""

import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
import time
from typing import Any, Literal

from weixin_ilink_client import (
    MediaKind,
    OutboundMediaItem,
    OutboundMessageItem,
    OutboundTextItem,
    RefMessage,
)

from Undefined.attachments import (
    AttachmentRecord,
    attachment_refs_to_text,
    build_attachment_scope,
)
from Undefined.config import Config
from Undefined.onebot import OneBotClient
from Undefined.onebot.client import OneBotDeliveryUncertainError
from Undefined.onebot.file_errors import FileTransferError, OneBotAPIError
from Undefined.utils import io
from Undefined.utils.history import MessageHistoryManager
from Undefined.utils.common import (
    message_to_segments,
    extract_text,
    process_at_mentions,
)
from Undefined.utils.logging import redact_string
from Undefined.utils.message_targets import DeliveryAddress
from Undefined.utils.message_reply import (
    ReplyContext,
    build_safe_reply_preview,
    format_markdown_reply,
)
from Undefined.utils.message_turn import mark_message_sent_this_turn
from Undefined.utils.paths import file_uri_path_text
from Undefined.weixin.audio import PreparedWeixinVoice
from Undefined.weixin.transport import (
    WeixinDeliveryUncertainError,
    is_definitive_weixin_delivery_rejection as is_definitive_weixin_delivery_rejection,
)

logger = logging.getLogger(__name__)

# OneBot 与微信 iLink 的单条文本长度限制（保守值）
MAX_MESSAGE_LENGTH = 4000
_WEIXIN_MEDIA_SEGMENT_TYPES: frozenset[str] = frozenset(
    {"image", "video", "file", "record", "audio"}
)


@dataclass(frozen=True, slots=True)
class _WeixinDeliveryUnit:
    kind: str
    text: str = ""
    path: Path | None = None
    voice: PreparedWeixinVoice | None = None


class WeixinReplyTargetError(ValueError):
    """Raised when a quoted target is outside the current WeChat route."""


@contextmanager
def _weixin_history_guard(user_id: int) -> Iterator[None]:
    """ACK 后的历史副作用失败不能被上层当作投递失败并触发重发。"""
    try:
        yield
    except Exception:
        logger.exception(
            "[历史记录] 微信消息已送达，但发送后历史或附件记录失败（不重发）: user=%s",
            user_id,
        )


@contextmanager
def _weixin_partial_delivery_guard(has_sent: Callable[[], bool]) -> Iterator[None]:
    """后续分片失败时保留本条消息已部分送达的事实，禁止整条降级重发。"""
    try:
        yield
    except Exception as exc:
        if has_sent() and not getattr(exc, "delivery_uncertain", False):
            raise WeixinDeliveryUncertainError(
                "微信消息已部分送达，禁止整条自动重发"
            ) from exc
        raise


def _extract_message_id(result: object) -> int | None:
    if not isinstance(result, dict):
        return None

    message_id = result.get("message_id")
    if message_id is None:
        data = result.get("data")
        if isinstance(data, dict):
            message_id = data.get("message_id")

    try:
        return int(message_id) if message_id is not None else None
    except (TypeError, ValueError):
        return None


def _coerce_qq_reply_id(value: int | str | None) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError("QQ 引用消息 ID 必须是正整数")
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("QQ 引用消息 ID 必须是正整数") from exc
    if parsed <= 0:
        raise ValueError("QQ 引用消息 ID 必须是正整数")
    return parsed


def _format_size(size_bytes: int | None) -> str:
    if size_bytes is None or size_bytes < 0:
        return "未知大小"
    if size_bytes < 1024:
        return f"{size_bytes}B"
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f}KB"
    if size_bytes < 1024 * 1024 * 1024:
        return f"{size_bytes / 1024 / 1024:.2f}MB"
    return f"{size_bytes / 1024 / 1024 / 1024:.2f}GB"


def _build_file_history_message(file_name: str, size_bytes: int | None) -> str:
    return f"[文件] {file_name} ({_format_size(size_bytes)})"


def _append_attachment_refs(
    history_content: str,
    attachments: list[dict[str, str]] | None,
) -> str:
    refs_text = attachment_refs_to_text(attachments or [])
    if not refs_text or refs_text in history_content:
        return history_content
    if not history_content:
        return refs_text
    return f"{history_content}\n{refs_text}"


def _merge_attachment_refs(
    *groups: list[dict[str, str]] | None,
) -> list[dict[str, str]]:
    merged: list[dict[str, str]] = []
    seen_uids: set[str] = set()
    for group in groups:
        for item in group or []:
            uid = str(item.get("uid", "") or "").strip()
            if uid and uid in seen_uids:
                continue
            if uid:
                seen_uids.add(uid)
            merged.append(item)
    return merged


def _iter_segments_deep(value: object) -> list[dict[str, Any]]:
    """递归收集消息段，用于合并转发中的本地媒体登记。"""
    segments: list[dict[str, Any]] = []
    if isinstance(value, dict):
        type_value = value.get("type")
        data = value.get("data")
        if type_value is not None and isinstance(data, dict):
            segments.append(value)
            content = data.get("content")
            if isinstance(content, (list, dict)):
                segments.extend(_iter_segments_deep(content))
        else:
            for child in value.values():
                if isinstance(child, (list, dict)):
                    segments.extend(_iter_segments_deep(child))
    elif isinstance(value, list):
        for child in value:
            if isinstance(child, (list, dict)):
                segments.extend(_iter_segments_deep(child))
    return segments


def _file_uri_path_text(raw_source: str) -> str:
    return file_uri_path_text(raw_source)


async def _local_path_from_segment_source(source: Any) -> Path | None:
    raw_source = str(source or "").strip()
    if not raw_source:
        return None
    lowered = raw_source.lower()
    if lowered.startswith(("http://", "https://", "base64://")):
        return None
    if lowered.startswith("file://"):
        path = Path(_file_uri_path_text(raw_source))
    else:
        path = Path(raw_source)
    path = await io.resolve_path(path)
    return path if await io.is_file(path) else None


async def _get_file_size(file_path: str | Path) -> int | None:
    try:
        return await io.get_file_size(file_path)
    except OSError:
        return None


def _split_text_chunks(text: str, limit: int = MAX_MESSAGE_LENGTH) -> list[str]:
    """按长度分片，优先在换行后切分并保留原始文本。"""
    if not text:
        return []
    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + limit, len(text))
        if end < len(text):
            newline = text.rfind("\n", start, end)
            if newline >= start:
                end = newline + 1
        chunks.append(text[start:end])
        start = end
    return chunks


# 合并转发「顶层节点直接携带的文本」预算。
#
# NapCat 的 packet 模式把转发卡片（``com.tencent.multimsg``）的 `news` 预览
# 建成「每个顶层节点所有元素预览的拼接」，文本元素的预览就是它的全文（图片
# 预览是短 summary、嵌套节点预览只有 `[卡片消息]`）。顶层文本因此直接决定
# 卡片体积：实测约 1–2KB 的卡片可发、约 14KB 的卡片被 QQ 拒收
# （``发送转发消息（res_id：… 失败``，retcode=1200）。这里取 2000 字作为
# 上限，并有需要时把超出的内容下沉为嵌套节点。
_FORWARD_PREVIEW_TEXT_BUDGET = 2000

# 下沉后的单个嵌套节点文本上限：≈ QQ 单条消息，取值与
# ``bilibili.format.NODE_TEXT_BUDGET`` 一致。
_FORWARD_INLINE_TEXT_BUDGET = 1200


def _segments_direct_text_length(content: Any) -> int:
    """节点直接携带的文本长度；嵌套节点不计入（其预览只是 ``[卡片消息]``）。"""
    if not isinstance(content, list):
        return 0
    total = 0
    for segment in content:
        if not isinstance(segment, dict) or segment.get("type") != "text":
            continue
        data = segment.get("data")
        if isinstance(data, dict):
            total += len(str(data.get("text", "")))
    return total


def _node_content_segments(content: Any) -> list[dict[str, Any]]:
    """把节点内容规范成消息段列表（字符串内容视为单个文本段）。"""
    if isinstance(content, str):
        return [{"type": "text", "data": {"text": content}}] if content else []
    if isinstance(content, list):
        return [segment for segment in content if isinstance(segment, dict)]
    return []


def _pack_forward_segments(
    segments: list[dict[str, Any]],
    *,
    node_text_budget: int = _FORWARD_INLINE_TEXT_BUDGET,
) -> list[list[dict[str, Any]]]:
    """按累计文本上限把消息段打包成多个块，顺序不变、图片跟随原位置。"""
    budget = max(1, int(node_text_budget))
    chunks: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    current_chars = 0
    for segment in segments:
        if segment.get("type") != "text":
            current.append(segment)
            continue
        data = segment.get("data")
        text = str(data.get("text", "")) if isinstance(data, dict) else ""
        for piece in _split_text_chunks(text, budget):
            if current and current_chars + len(piece) > budget:
                chunks.append(current)
                current = []
                current_chars = 0
            current.append({"type": "text", "data": {"text": piece}})
            current_chars += len(piece)
    if current:
        chunks.append(current)
    return chunks


def _nest_forward_node(
    node: dict[str, Any],
    *,
    node_text_budget: int = _FORWARD_INLINE_TEXT_BUDGET,
) -> dict[str, Any] | None:
    """把节点的直接内容下沉为嵌套节点；没有可下沉的内容时返回 ``None``。"""
    data = node.get("data")
    if not isinstance(data, dict):
        return None
    segments = _node_content_segments(data.get("content"))
    if not segments:
        return None
    chunks = _pack_forward_segments(segments, node_text_budget=node_text_budget)
    if not chunks:
        return None
    nickname = str(data.get("nickname") or data.get("name") or "")
    user_id = data.get("user_id") if "user_id" in data else data.get("uin")
    total = len(chunks)
    nested_nodes: list[dict[str, Any]] = []
    for index, chunk in enumerate(chunks, start=1):
        nested_data: dict[str, Any] = {
            "nickname": f"{nickname} {index}/{total}" if total > 1 else nickname,
            "content": chunk,
        }
        if user_id is not None:
            nested_data["user_id"] = user_id
        nested_nodes.append({"type": "node", "data": nested_data})
    return {**node, "data": {**data, "content": nested_nodes}}


def _bound_forward_preview(
    nodes: list[dict[str, Any]],
    *,
    preview_budget: int = _FORWARD_PREVIEW_TEXT_BUDGET,
    node_text_budget: int = _FORWARD_INLINE_TEXT_BUDGET,
) -> list[dict[str, Any]]:
    """收敛合并转发顶层节点的文本预览（见 ``_FORWARD_PREVIEW_TEXT_BUDGET``）。

    顶层直接文本合计超过 ``preview_budget`` 时，按文本量从大到小把节点的内容
    下沉为嵌套节点，直到预算够用；嵌套节点段原样保留、不递归。小转发不受影响。
    """
    if not nodes:
        return nodes
    sizes = [
        _segments_direct_text_length(node.get("data", {}).get("content"))
        if isinstance(node.get("data"), dict)
        else 0
        for node in nodes
    ]
    total = sum(sizes)
    budget = max(1, int(preview_budget))
    if total <= budget:
        return nodes

    bounded = list(nodes)
    remaining = total
    for index in sorted(
        range(len(bounded)), key=lambda item: sizes[item], reverse=True
    ):
        if remaining <= budget:
            break
        nested = _nest_forward_node(bounded[index], node_text_budget=node_text_budget)
        if nested is None:
            continue
        bounded[index] = nested
        remaining -= sizes[index]
        logger.info(
            "[合并转发] 顶层预览超预算，内容已下沉为嵌套节点: node=%s chars=%s preview=%s/%s",
            nested["data"].get("name"),
            sizes[index],
            remaining,
            budget,
        )
    return bounded


def _forward_structure_summary(nodes: list[dict[str, Any]]) -> str:
    """转发结构摘要，用于发送失败时定位（顶层文本即卡片 `news` 的规模）。"""
    preview = 0
    segments = 0
    images = 0
    for node in nodes:
        content = node.get("data", {}).get("content")
        if not isinstance(content, list):
            continue
        segments += len(content)
        for segment in content:
            if not isinstance(segment, dict):
                continue
            if segment.get("type") == "image":
                images += 1
        preview += _segments_direct_text_length(content)
    return f"节点={len(nodes)} 顶层文本={preview} 段={segments} 图片={images}"


async def _prepare_weixin_delivery_units(
    segments: list[dict[str, Any]],
    bot_qq: int,
) -> tuple[list[_WeixinDeliveryUnit], str]:
    """Validate all media and preserve the original text/media segment order."""

    units: list[_WeixinDeliveryUnit] = []
    pending_text: list[dict[str, Any]] = []
    all_text: list[dict[str, Any]] = []

    def flush_text() -> None:
        if not pending_text:
            return
        text = extract_text(pending_text, bot_qq)
        pending_text.clear()
        if text:
            units.append(_WeixinDeliveryUnit(kind="text", text=text))

    for segment in segments:
        segment_type = str(segment.get("type", "") or "").strip().lower()
        if segment_type not in _WEIXIN_MEDIA_SEGMENT_TYPES:
            pending_text.append(segment)
            all_text.append(segment)
            continue
        data = segment.get("data")
        if not isinstance(data, dict):
            raise ValueError("微信媒体消息缺少有效参数")
        path = await _local_path_from_segment_source(data.get("file"))
        if path is None:
            raise ValueError("微信 iLink 当前只支持发送本地媒体文件")
        flush_text()
        kind = "voice" if segment_type in {"record", "audio"} else segment_type
        units.append(_WeixinDeliveryUnit(kind=kind, path=path))
    flush_text()
    return units, extract_text(all_text, bot_qq)


async def _preflight_weixin_delivery_units(
    service: Any,
    units: list[_WeixinDeliveryUnit],
) -> list[_WeixinDeliveryUnit]:
    media_paths = [unit.path for unit in units if unit.path is not None]
    if media_paths:
        await service.validate_media_files(media_paths)
    prepared: list[_WeixinDeliveryUnit] = []
    for unit in units:
        if unit.kind != "voice":
            prepared.append(unit)
            continue
        if unit.path is None:
            raise ValueError("微信语音消息缺少本地文件")
        voice = await service.prepare_voice(unit.path)
        prepared.append(replace(unit, voice=voice))
    return prepared


class MessageSender:
    """消息发送器"""

    def __init__(
        self,
        onebot: OneBotClient,
        history_manager: MessageHistoryManager,
        bot_qq: int,
        config: Config,
        attachment_registry: Any | None = None,
    ):
        self.onebot = onebot
        self.history_manager = history_manager
        self.bot_qq = bot_qq
        self.config = config
        self.attachment_registry = attachment_registry
        self._weixin_service: Any | None = None

    def set_weixin_service(self, service: Any | None) -> None:
        """注入可选的微信投递服务。"""
        self._weixin_service = service

    async def send_address_message(
        self,
        address: DeliveryAddress,
        message: str,
        auto_history: bool = True,
        *,
        mark_sent: bool = True,
        reply_to: int | str | None = None,
        preferred_temp_group_id: int | None = None,
        history_message: str | None = None,
        attachments: list[dict[str, str]] | None = None,
    ) -> int | str | None:
        """按规范地址投递消息，并保留原 QQ 方法的兼容语义。"""
        if address.channel == "group":
            return await self.send_group_message(
                address.target_id,
                message,
                auto_history=auto_history,
                mark_sent=mark_sent,
                reply_to=_coerce_qq_reply_id(reply_to),
                history_message=history_message,
                attachments=attachments,
            )
        if address.channel == "qq":
            return await self.send_private_message(
                address.target_id,
                message,
                auto_history=auto_history,
                mark_sent=mark_sent,
                reply_to=_coerce_qq_reply_id(reply_to),
                preferred_temp_group_id=preferred_temp_group_id,
                history_message=history_message,
                attachments=attachments,
            )
        return await self._send_weixin_message(
            address.target_id,
            message,
            auto_history=auto_history,
            mark_sent=mark_sent,
            reply_to=reply_to,
            history_message=history_message,
            attachments=attachments,
        )

    async def send_address_file(
        self,
        address: DeliveryAddress,
        file_path: str,
        name: str | None = None,
        *,
        kind: str | None = None,
        auto_history: bool = True,
        history_attachment: AttachmentRecord | None = None,
    ) -> None:
        """按规范地址发送一个本地文件。"""
        normalized_kind = str(kind or "").strip().lower()
        if normalized_kind in {"voice", "record", "audio"}:
            await self.send_address_voice(
                address,
                file_path,
                name=name,
                auto_history=auto_history,
                history_attachment=history_attachment,
            )
            return
        if address.channel == "group":
            await self.send_group_file(
                address.target_id,
                file_path,
                name=name,
                auto_history=auto_history,
                history_attachment=history_attachment,
            )
            return
        if address.channel == "qq":
            await self.send_private_file(
                address.target_id,
                file_path,
                name=name,
                auto_history=auto_history,
                history_attachment=history_attachment,
            )
            return
        self._ensure_private_allowed(address.target_id, "微信文件发送")
        service = self._require_weixin_service()
        sent_message_id = await service.send_file(
            address.target_id,
            file_path,
            name=name,
            kind=kind,
        )
        mark_message_sent_this_turn()
        sent_at_ms = time.time_ns() // 1_000_000
        if not auto_history:
            return
        with _weixin_history_guard(address.target_id):
            file_name = name or Path(file_path).name
            file_size = await _get_file_size(file_path)
            history_attachments = await self.register_sent_file_attachment(
                "private",
                address.target_id,
                file_path,
                file_name,
                kind=(
                    history_attachment.kind if history_attachment else kind or "file"
                ),
                source_attachment=history_attachment,
            )
            history_content = _append_attachment_refs(
                _build_file_history_message(file_name, file_size),
                history_attachments,
            )
            await self.history_manager.add_private_message(
                user_id=address.target_id,
                text_content=history_content,
                display_name="Bot",
                user_name="Bot",
                attachments=history_attachments,
                message_id=sent_message_id,
                transport={
                    "channel": "wechat",
                    "address": address.canonical,
                    "direction": "outbound",
                    "message_ids": [sent_message_id],
                    "sent_at_ms": sent_at_ms,
                },
            )

    async def send_address_voice(
        self,
        address: DeliveryAddress,
        file_path: str,
        name: str | None = None,
        *,
        auto_history: bool = True,
        history_attachment: AttachmentRecord | None = None,
    ) -> int | str | None:
        """按规范地址将本地音频显式作为语音发送。"""

        path = await io.resolve_path(file_path)
        file_uri = path.as_uri()
        history_attachments: list[dict[str, str]] = []
        if (
            auto_history
            and history_attachment is not None
            and address.channel in {"group", "qq"}
        ):
            history_attachments = await self.register_sent_file_attachment(
                "group" if address.channel == "group" else "private",
                address.target_id,
                str(path),
                name or path.name,
                kind="record",
                source_attachment=history_attachment,
            )
        if address.channel == "group":
            return await self.send_group_message(
                address.target_id,
                f"[CQ:record,file={file_uri}]",
                auto_history=auto_history,
                attachments=history_attachments or None,
            )
        if address.channel == "qq":
            return await self.send_private_message(
                address.target_id,
                f"[CQ:record,file={file_uri}]",
                auto_history=auto_history,
                attachments=history_attachments or None,
            )
        self._ensure_private_allowed(address.target_id, "微信语音发送")

        service = self._require_weixin_service()
        prepared = await service.prepare_voice(path)
        return await self._send_weixin_prepared_voice(
            address,
            path,
            prepared,
            name=name,
            auto_history=auto_history,
            history_attachment=history_attachment,
        )

    async def _send_weixin_prepared_voice(
        self,
        address: DeliveryAddress,
        path: Path,
        prepared: PreparedWeixinVoice,
        *,
        name: str | None,
        auto_history: bool,
        history_attachment: AttachmentRecord | None = None,
    ) -> str:
        """发送已预检语音，供混合消息保持全量预检语义。"""

        if not self.config.is_private_allowed(address.target_id):
            enabled = self.config.access_control_enabled()
            reason = (
                self.config.private_access_denied_reason(address.target_id) or "unknown"
            )
            raise PermissionError(
                "blocked by access control: "
                f"type=private reason={reason} user_id={address.target_id} "
                f"enabled={enabled}"
            )
        service = self._require_weixin_service()
        sent_message_id = str(
            await service.send_prepared_voice(
                address.target_id,
                prepared,
            )
        ).strip()
        mark_message_sent_this_turn()
        if not auto_history:
            return sent_message_id
        with _weixin_history_guard(address.target_id):
            sent_at_ms = time.time_ns() // 1_000_000
            file_name = name or path.name
            file_size = await _get_file_size(path)
            history_attachments = await self.register_sent_file_attachment(
                "private",
                address.target_id,
                str(path),
                file_name,
                kind="record",
                source_attachment=history_attachment,
            )
            history_content = _append_attachment_refs(
                f"[语音] {file_name} ({_format_size(file_size)})",
                history_attachments,
            )
            await self.history_manager.add_private_message(
                user_id=address.target_id,
                text_content=history_content,
                display_name="Bot",
                user_name="Bot",
                attachments=history_attachments,
                message_id=sent_message_id,
                transport={
                    "channel": "wechat",
                    "address": address.canonical,
                    "direction": "outbound",
                    "message_ids": [sent_message_id],
                    "sent_at_ms": sent_at_ms,
                },
            )
        return sent_message_id

    async def set_address_typing(self, address: DeliveryAddress, typing: bool) -> None:
        """仅微信支持的输入状态提示；其他通道无操作。"""
        if address.channel != "wechat":
            return
        service = self._require_weixin_service()
        await service.set_typing(address.target_id, typing)

    def _require_weixin_service(self) -> Any:
        if self._weixin_service is None:
            raise RuntimeError("微信消息服务未启用")
        return self._weixin_service

    async def _send_weixin_message(
        self,
        user_id: int,
        message: str,
        *,
        auto_history: bool,
        mark_sent: bool,
        reply_to: int | str | None,
        history_message: str | None,
        attachments: list[dict[str, str]] | None,
    ) -> str | None:
        self._ensure_private_allowed(user_id, "微信消息发送")
        service = self._require_weixin_service()
        reply_context: ReplyContext | None = None
        reference: RefMessage | None = None
        if reply_to is not None:
            reply_context = await self._resolve_weixin_reply_context(
                user_id,
                reply_to,
            )
            preview = build_safe_reply_preview(
                reply_context.text,
                reply_context.attachments,
            )
            reference = RefMessage.from_text(reply_context.title, preview)
        segments = message_to_segments(message)
        delivery_units, text = await _prepare_weixin_delivery_units(
            segments,
            self.bot_qq,
        )
        delivery_units = await _preflight_weixin_delivery_units(
            service,
            delivery_units,
        )

        sent_ids: list[str] = []
        sent_any = False
        first_sent_at_ms: int | None = None

        def record_sent(receipt: object) -> None:
            nonlocal first_sent_at_ms, sent_any
            sent_any = True
            if first_sent_at_ms is None:
                first_sent_at_ms = time.time_ns() // 1_000_000
            receipt_id = str(receipt or "").strip()
            if receipt_id:
                sent_ids.append(receipt_id)
            if mark_sent:
                mark_message_sent_this_turn()

        async def send_media_unit(
            unit: _WeixinDeliveryUnit,
            *,
            item_reference: RefMessage | None = None,
        ) -> object:
            if unit.path is None:
                raise ValueError("微信媒体消息缺少本地文件")
            if unit.kind == "voice":
                if unit.voice is None:
                    raise ValueError("微信语音尚未完成发送前编码")
                voice_kwargs: dict[str, Any] = {}
                if item_reference is not None:
                    voice_kwargs["reference"] = item_reference
                return await service.send_prepared_voice(
                    user_id,
                    unit.voice,
                    **voice_kwargs,
                )
            media_kwargs: dict[str, Any] = {
                "name": unit.path.name,
                "kind": unit.kind,
            }
            if item_reference is not None:
                media_kwargs["reference"] = item_reference
            return await service.send_file(
                user_id,
                unit.path,
                **media_kwargs,
            )

        reply_mode = ""
        reference_pending = reference is not None
        with _weixin_partial_delivery_guard(lambda: sent_any):
            for unit in delivery_units:
                if unit.kind == "text":
                    text_chunks = _split_text_chunks(unit.text)
                    if reference_pending:
                        assert reference is not None
                        try:
                            receipt = await service.send_text(
                                user_id,
                                text_chunks[0],
                                reference=reference,
                            )
                        except Exception as exc:
                            if not is_definitive_weixin_delivery_rejection(exc):
                                raise
                            logger.warning(
                                "[微信引用] 原生引用被明确拒绝，降级为 Markdown: "
                                "user=%s target=%s error=%s",
                                user_id,
                                reply_to,
                                type(exc).__name__,
                            )
                            assert reply_context is not None
                            fallback_text = format_markdown_reply(
                                reply_context,
                                unit.text,
                            )
                            for chunk in _split_text_chunks(fallback_text):
                                record_sent(await service.send_text(user_id, chunk))
                            reply_mode = "markdown_fallback"
                        else:
                            record_sent(receipt)
                            for chunk in text_chunks[1:]:
                                record_sent(await service.send_text(user_id, chunk))
                            reply_mode = "native"
                        reference_pending = False
                    else:
                        for chunk in text_chunks:
                            record_sent(await service.send_text(user_id, chunk))
                    continue

                if reference_pending:
                    assert reference is not None
                    try:
                        receipt = await send_media_unit(
                            unit,
                            item_reference=reference,
                        )
                    except Exception as exc:
                        if not is_definitive_weixin_delivery_rejection(exc):
                            raise
                        logger.warning(
                            "[微信引用] 原生媒体引用被明确拒绝，降级为 Markdown: "
                            "user=%s target=%s error=%s",
                            user_id,
                            reply_to,
                            type(exc).__name__,
                        )
                        assert reply_context is not None
                        fallback_text = format_markdown_reply(reply_context, "")
                        for chunk in _split_text_chunks(fallback_text):
                            record_sent(await service.send_text(user_id, chunk))
                        record_sent(await send_media_unit(unit))
                        reply_mode = "markdown_fallback"
                    else:
                        record_sent(receipt)
                        reply_mode = "native"
                    reference_pending = False
                else:
                    record_sent(await send_media_unit(unit))
        if not sent_any and message.strip():
            raise ValueError("微信消息中没有可投递的文本或本地媒体")

        if auto_history:
            with _weixin_history_guard(user_id):
                history_attachments = _merge_attachment_refs(
                    attachments,
                    await self._register_local_segment_attachments(
                        "private",
                        user_id,
                        segments,
                    ),
                )
                history_content = history_message
                if history_content is None:
                    history_content = text
                history_content = _append_attachment_refs(
                    history_content,
                    history_attachments,
                )
                transport: dict[str, Any] = {
                    "channel": "wechat",
                    "address": f"wechat:{user_id}",
                    "direction": "outbound",
                }
                if first_sent_at_ms is not None:
                    transport["sent_at_ms"] = first_sent_at_ms
                if sent_ids:
                    transport["message_ids"] = list(sent_ids)
                if reply_to is not None:
                    transport["reply_to"] = str(reply_to)
                    transport["reply_mode"] = reply_mode
                await self.history_manager.add_private_message(
                    user_id=user_id,
                    text_content=history_content,
                    display_name="Bot",
                    user_name="Bot",
                    message_id=(sent_ids[0] if sent_ids else None),
                    attachments=history_attachments,
                    transport=transport,
                    reply_context=reply_context,
                )
        return sent_ids[0] if sent_ids else None

    async def _resolve_weixin_reply_context(
        self,
        user_id: int,
        reply_to: int | str,
    ) -> ReplyContext:
        address = f"wechat:{user_id}"
        record = await self.history_manager.find_private_message_by_id(
            user_id,
            reply_to,
            channel="wechat",
            address=address,
        )
        if record is None:
            raise WeixinReplyTargetError(
                f"微信引用目标 {reply_to} 不在当前微信会话历史中"
            )
        raw_attachments = record.get("attachments")
        attachments: list[dict[str, str]] = []
        if isinstance(raw_attachments, list):
            for item in raw_attachments:
                if not isinstance(item, dict):
                    continue
                uid = str(item.get("uid", "") or "").strip()
                if not uid:
                    continue
                attachments.append(
                    {str(key): str(value) for key, value in item.items()}
                )
        return ReplyContext(
            title=str(record.get("display_name", "") or "消息").strip() or "消息",
            message_id=str(reply_to),
            text=str(record.get("message", "") or ""),
            attachments=tuple(attachments),
        )

    async def register_sent_file_attachment(
        self,
        target_type: Literal["group", "private"],
        target_id: int,
        file_path: str,
        name: str | None = None,
        *,
        kind: str = "file",
        source_kind: str = "sent_file",
        source_ref: str = "",
        source_attachment: AttachmentRecord | None = None,
    ) -> list[dict[str, str]]:
        """将发送出的本地文件登记为当前会话可见的统一附件 UID。"""
        registry = self.attachment_registry
        if registry is None:
            return []

        scope_key = build_attachment_scope(
            group_id=target_id if target_type == "group" else None,
            user_id=target_id if target_type == "private" else None,
            request_type=target_type,
        )
        if scope_key is None:
            return []

        file_name = name or Path(file_path).name
        try:
            resolved_path = await io.resolve_path(file_path)
            registered_source_kind = source_kind
            registered_source_ref = source_ref or str(resolved_path)
            registration_kwargs: dict[str, Any] = {}
            if source_attachment is not None:
                registered_source_kind = (
                    source_attachment.source_kind or registered_source_kind
                )
                registered_source_ref = (
                    source_attachment.source_ref or registered_source_ref
                )
                registration_kwargs.update(
                    {
                        "segment_data": dict(source_attachment.segment_data),
                        "semantic_kind": source_attachment.semantic_kind,
                        "description": source_attachment.description,
                    }
                )
            record = await registry.register_local_file(
                scope_key,
                file_path,
                kind=kind,
                display_name=file_name,
                source_kind=registered_source_kind,
                source_ref=registered_source_ref,
                **registration_kwargs,
            )
            return [record.prompt_ref()]
        except Exception:
            logger.exception(
                "[附件登记] 发送文件登记失败: target=%s:%s file=%s",
                target_type,
                target_id,
                file_name,
            )
            return []

    async def _register_local_segment_attachments(
        self,
        target_type: Literal["group", "private"],
        target_id: int,
        segments: list[dict[str, Any]],
    ) -> list[dict[str, str]]:
        kind_by_segment_type = {
            "image": "image",
            "video": "video",
            "record": "record",
            "audio": "record",
            "file": "file",
        }
        attachments: list[dict[str, str]] = []
        seen_paths: set[str] = set()
        for segment in segments:
            segment_type = str(segment.get("type", "") or "").strip().lower()
            kind = kind_by_segment_type.get(segment_type)
            if kind is None:
                continue
            data = segment.get("data")
            if not isinstance(data, dict):
                continue
            path = await _local_path_from_segment_source(data.get("file"))
            if path is None:
                continue
            path_text = str(path)
            if path_text in seen_paths:
                continue
            seen_paths.add(path_text)
            attachments.extend(
                await self.register_sent_file_attachment(
                    target_type,
                    target_id,
                    path_text,
                    path.name,
                    kind=kind,
                    source_kind=f"sent_{segment_type}",
                    source_ref=str(data.get("file", "") or path_text),
                )
            )
        return attachments

    def _ensure_private_allowed(self, user_id: int, action: str) -> None:
        """私聊访问控制统一门禁：未放行时记录日志并抛出 PermissionError。"""
        if self.config.is_private_allowed(user_id):
            return
        enabled = self.config.access_control_enabled()
        reason = self.config.private_access_denied_reason(user_id) or "unknown"
        logger.warning(
            "[访问控制] 已拦截%s: user=%s reason=%s (access enabled=%s)",
            action,
            user_id,
            reason,
            enabled,
        )
        raise PermissionError(
            "blocked by access control: "
            f"type=private reason={reason} user_id={int(user_id)} enabled={enabled}"
        )

    async def send_group_message(
        self,
        group_id: int,
        message: str,
        auto_history: bool = True,
        history_prefix: str = "",
        *,
        mark_sent: bool = True,
        reply_to: int | None = None,
        history_message: str | None = None,
        attachments: list[dict[str, str]] | None = None,
    ) -> int | None:
        """发送群消息"""
        if not self.config.is_group_allowed(group_id):
            enabled = self.config.access_control_enabled()
            reason = self.config.group_access_denied_reason(group_id) or "unknown"
            logger.warning(
                "[访问控制] 已拦截群消息发送: group=%s reason=%s (access enabled=%s)",
                group_id,
                reason,
                enabled,
            )
            raise PermissionError(
                "blocked by access control: "
                f"type=group reason={reason} group_id={int(group_id)} enabled={enabled}"
            )

        safe_message = redact_string(message)
        logger.info(f"[发送消息] 目标群:{group_id} | 内容摘要:{safe_message[:100]}...")

        # 将 [@{qq_id}] 格式转换为 [CQ:at,qq={qq_id}]
        message = process_at_mentions(message)

        segments = message_to_segments(message)

        # 准备历史记录文本（不含 reply 段）
        history_content: str | None = None
        if auto_history:
            if history_message is not None:
                history_content = history_message
            else:
                history_content = extract_text(segments, self.bot_qq)
            if history_prefix:
                history_content = f"{history_prefix}{history_content}"

        # 发送消息
        bot_message_id: int | None = None
        if len(message) <= MAX_MESSAGE_LENGTH:
            send_segments = list(segments)
            if reply_to is not None:
                send_segments.insert(
                    0, {"type": "reply", "data": {"id": str(reply_to)}}
                )
            result = await self.onebot.send_group_message(
                group_id, send_segments, mark_sent=mark_sent
            )
            bot_message_id = _extract_message_id(result)
        else:
            bot_message_id = await self._send_chunked_group(
                group_id, message, mark_sent=mark_sent, reply_to=reply_to
            )

        # 发送成功后写入历史记录
        if auto_history and history_content is not None:
            history_attachments = _merge_attachment_refs(
                attachments,
                await self._register_local_segment_attachments(
                    "group",
                    group_id,
                    segments,
                ),
            )
            history_content = _append_attachment_refs(
                history_content,
                history_attachments,
            )
            logger.debug(f"[历史记录] 正在保存 Bot 群聊回复: group={group_id}")
            await self.history_manager.add_group_message(
                group_id=group_id,
                sender_id=self.bot_qq,
                text_content=history_content,
                sender_nickname="Bot",
                group_name="",
                message_id=bot_message_id,
                attachments=history_attachments,
            )
        return bot_message_id

    async def _send_chunked_group(
        self,
        group_id: int,
        message: str,
        *,
        mark_sent: bool = True,
        reply_to: int | None = None,
    ) -> int | None:
        """分段发送群消息，返回第一段的 message_id。"""
        logger.info(f"[消息分段] 消息过长 ({len(message)} 字符)，正在自动分段发送...")
        lines = message.split("\n")
        current_chunk: list[str] = []
        current_length = 0
        chunk_count = 0
        first_message_id: int | None = None

        for line in lines:
            line_length = len(line) + 1

            if current_length + line_length > MAX_MESSAGE_LENGTH and current_chunk:
                chunk_count += 1
                chunk_text = "\n".join(current_chunk)
                logger.debug(f"[消息分段] 发送第 {chunk_count} 段")
                segments = message_to_segments(chunk_text)
                if chunk_count == 1 and reply_to is not None:
                    segments.insert(0, {"type": "reply", "data": {"id": str(reply_to)}})
                result = await self.onebot.send_group_message(
                    group_id, segments, mark_sent=mark_sent
                )
                if chunk_count == 1:
                    first_message_id = _extract_message_id(result)
                current_chunk = []
                current_length = 0

            current_chunk.append(line)
            current_length += line_length

        if current_chunk:
            chunk_count += 1
            chunk_text = "\n".join(current_chunk)
            logger.debug(f"[消息分段] 发送第 {chunk_count} 段 (最后一段)")
            segments = message_to_segments(chunk_text)
            if chunk_count == 1 and reply_to is not None:
                segments.insert(0, {"type": "reply", "data": {"id": str(reply_to)}})
            result = await self.onebot.send_group_message(
                group_id, segments, mark_sent=mark_sent
            )
            if chunk_count == 1:
                first_message_id = _extract_message_id(result)

        logger.info(f"[消息分段] 已完成 {chunk_count} 段消息的发送")
        return first_message_id

    async def send_private_message(
        self,
        user_id: int,
        message: str,
        auto_history: bool = True,
        *,
        mark_sent: bool = True,
        reply_to: int | None = None,
        preferred_temp_group_id: int | None = None,
        history_message: str | None = None,
        attachments: list[dict[str, str]] | None = None,
    ) -> int | None:
        """发送私聊消息"""
        self._ensure_private_allowed(user_id, "私聊消息发送")

        safe_message = redact_string(message)
        logger.info(f"[发送消息] 目标用户:{user_id} | 内容摘要:{safe_message[:100]}...")

        segments = message_to_segments(message)

        # 准备历史记录文本
        history_content: str | None = None
        if auto_history:
            if history_message is not None:
                history_content = history_message
            else:
                history_content = extract_text(segments, self.bot_qq)

        # 发送消息
        bot_message_id: int | None = None
        if len(message) <= MAX_MESSAGE_LENGTH:
            send_segments = list(segments)
            if reply_to is not None:
                send_segments.insert(
                    0, {"type": "reply", "data": {"id": str(reply_to)}}
                )
            result, _ = await self._send_private_segments(
                user_id,
                send_segments,
                mark_sent=mark_sent,
                preferred_temp_group_id=preferred_temp_group_id,
            )
            bot_message_id = _extract_message_id(result)
        else:
            bot_message_id = await self._send_chunked_private(
                user_id,
                message,
                mark_sent=mark_sent,
                reply_to=reply_to,
                preferred_temp_group_id=preferred_temp_group_id,
            )

        # 发送成功后写入历史记录
        if auto_history and history_content is not None:
            history_attachments = _merge_attachment_refs(
                attachments,
                await self._register_local_segment_attachments(
                    "private",
                    user_id,
                    segments,
                ),
            )
            history_content = _append_attachment_refs(
                history_content,
                history_attachments,
            )
            logger.debug(f"[历史记录] 正在保存 Bot 私聊回复: user={user_id}")
            await self.history_manager.add_private_message(
                user_id=user_id,
                text_content=history_content,
                display_name="Bot",
                user_name="Bot",
                message_id=bot_message_id,
                attachments=history_attachments,
            )
        return bot_message_id

    async def send_group_forward_message(
        self,
        group_id: int,
        messages: list[dict[str, Any]],
        *,
        history_message: str,
        auto_history: bool = True,
    ) -> None:
        """发送群合并转发，并将可读摘要写入历史。"""
        if not self.config.is_group_allowed(group_id):
            enabled = self.config.access_control_enabled()
            reason = self.config.group_access_denied_reason(group_id) or "unknown"
            logger.warning(
                "[访问控制] 已拦截群合并转发: group=%s reason=%s (access enabled=%s)",
                group_id,
                reason,
                enabled,
            )
            raise PermissionError(
                "blocked by access control: "
                f"type=group reason={reason} group_id={int(group_id)} enabled={enabled}"
            )

        messages = _bound_forward_preview(messages)
        logger.info("[发送合并转发] 目标群:%s | 节点数:%s", group_id, len(messages))
        try:
            await self.onebot.send_forward_msg(group_id, messages)
        except OneBotAPIError as exc:
            logger.error(
                "[发送合并转发] 目标群:%s 发送被拒绝: retcode=%s | %s | err=%s",
                group_id,
                getattr(exc, "retcode", None),
                _forward_structure_summary(messages),
                exc,
            )
            raise

        text_content = str(history_message or "").strip()
        if not auto_history or not text_content:
            return

        try:
            history_attachments = await self._register_local_segment_attachments(
                "group",
                group_id,
                _iter_segments_deep(messages),
            )
            text_content = _append_attachment_refs(text_content, history_attachments)
            await self.history_manager.add_group_message(
                group_id=group_id,
                sender_id=self.bot_qq,
                text_content=text_content,
                sender_nickname="Bot",
                group_name="",
                attachments=history_attachments,
            )
        except Exception:
            logger.exception("[历史记录] 记录群合并转发失败: group=%s", group_id)

    async def send_private_forward_message(
        self,
        user_id: int,
        messages: list[dict[str, Any]],
        *,
        history_message: str,
        auto_history: bool = True,
    ) -> None:
        """发送私聊合并转发，并将可读摘要写入历史。"""
        self._ensure_private_allowed(user_id, "私聊合并转发")

        send_private_forward = getattr(self.onebot, "send_private_forward_msg", None)
        if not callable(send_private_forward):
            raise RuntimeError("OneBot 客户端不支持私聊合并转发")

        messages = _bound_forward_preview(messages)
        logger.info(
            "[发送私聊合并转发] 目标用户:%s | 节点数:%s", user_id, len(messages)
        )
        try:
            try:
                await send_private_forward(user_id, messages)
            except TypeError:
                await send_private_forward(user_id=user_id, messages=messages)
        except OneBotAPIError as exc:
            logger.error(
                "[发送私聊合并转发] 目标用户:%s 发送被拒绝: retcode=%s | %s | err=%s",
                user_id,
                getattr(exc, "retcode", None),
                _forward_structure_summary(messages),
                exc,
            )
            raise

        text_content = str(history_message or "").strip()
        if not auto_history or not text_content:
            return

        try:
            history_attachments = await self._register_local_segment_attachments(
                "private",
                user_id,
                _iter_segments_deep(messages),
            )
            text_content = _append_attachment_refs(text_content, history_attachments)
            await self.history_manager.add_private_message(
                user_id=user_id,
                text_content=text_content,
                display_name="Bot",
                user_name="Bot",
                attachments=history_attachments,
            )
        except Exception:
            logger.exception("[历史记录] 记录私聊合并转发失败: user=%s", user_id)

    async def _send_private_segments(
        self,
        user_id: int,
        segments: list[dict[str, Any]],
        *,
        mark_sent: bool = True,
        temp_group_id: int | None = None,
        preferred_temp_group_id: int | None = None,
    ) -> tuple[object, int | None]:
        """发送私聊消息段，必要时回退到群临时会话。"""
        if temp_group_id is not None:
            try:
                result = await self.onebot.send_private_message(
                    user_id,
                    segments,
                    group_id=temp_group_id,
                    mark_sent=mark_sent,
                )
                return result, temp_group_id
            except FileTransferError:
                raise
            except OneBotDeliveryUncertainError:
                logger.warning(
                    "[发送消息] 复用群临时会话投递结果未确认，停止回退: "
                    "user=%s group=%s",
                    user_id,
                    temp_group_id,
                )
                raise
            except Exception as exc:
                logger.warning(
                    "[发送消息] 复用群临时会话失败，尝试其他共享群: user=%s group=%s err=%s",
                    user_id,
                    temp_group_id,
                    exc,
                )
                return await self._send_private_segments_via_temp_session(
                    user_id,
                    segments,
                    mark_sent=mark_sent,
                    skip_group_ids={temp_group_id},
                    preferred_group_id=preferred_temp_group_id,
                )

        try:
            result = await self.onebot.send_private_message(
                user_id,
                segments,
                mark_sent=mark_sent,
            )
            return result, None
        except FileTransferError:
            raise
        except OneBotDeliveryUncertainError:
            logger.warning(
                "[发送消息] 私聊直发投递结果未确认，停止临时会话回退: user=%s",
                user_id,
            )
            raise
        except Exception as exc:
            logger.warning(
                "[发送消息] 私聊直发失败，尝试群临时会话回退: user=%s err=%s",
                user_id,
                exc,
            )
            return await self._send_private_segments_via_temp_session(
                user_id,
                segments,
                mark_sent=mark_sent,
                preferred_group_id=preferred_temp_group_id,
            )

    async def _send_private_segments_via_temp_session(
        self,
        user_id: int,
        segments: list[dict[str, Any]],
        *,
        mark_sent: bool = True,
        skip_group_ids: set[int] | None = None,
        preferred_group_id: int | None = None,
    ) -> tuple[object, int]:
        """遍历共享群，逐个尝试通过群临时会话发送。"""
        skipped = skip_group_ids or set()
        seen_group_ids: set[int] = set()
        last_error: Exception | None = None

        async def _try_group(group_id: int) -> tuple[object, int] | None:
            nonlocal last_error
            if group_id <= 0 or group_id in seen_group_ids or group_id in skipped:
                return None
            seen_group_ids.add(group_id)

            try:
                result = await self.onebot.send_private_message(
                    user_id,
                    segments,
                    group_id=group_id,
                    mark_sent=mark_sent,
                )
                logger.info(
                    "[发送消息] 群临时会话发送成功: user=%s group=%s",
                    user_id,
                    group_id,
                )
                return result, group_id
            except FileTransferError:
                raise
            except OneBotDeliveryUncertainError:
                logger.warning(
                    "[发送消息] 群临时会话投递结果未确认，停止遍历共享群: "
                    "user=%s group=%s",
                    user_id,
                    group_id,
                )
                raise
            except Exception as exc:
                last_error = exc
                logger.debug(
                    "[发送消息] 群临时会话发送失败: user=%s group=%s err=%s",
                    user_id,
                    group_id,
                    exc,
                )
                return None

        if preferred_group_id is not None:
            preferred_result = await _try_group(int(preferred_group_id))
            if preferred_result is not None:
                return preferred_result

        group_list = await self.onebot.get_group_list()
        for group in group_list:
            try:
                raw_group_id = group.get("group_id")
                if raw_group_id is None:
                    continue
                group_id = int(raw_group_id)
            except (AttributeError, TypeError, ValueError):
                continue
            result = await _try_group(group_id)
            if result is not None:
                return result

        if last_error is not None:
            raise last_error
        raise RuntimeError(
            f"unable to find shared group temporary session for user {int(user_id)}"
        )

    async def _send_chunked_private(
        self,
        user_id: int,
        message: str,
        *,
        mark_sent: bool = True,
        reply_to: int | None = None,
        preferred_temp_group_id: int | None = None,
    ) -> int | None:
        """分段发送私聊消息，返回第一段的 message_id。"""
        logger.info(f"[消息分段] 消息过长 ({len(message)} 字符)，正在自动分段发送...")
        lines = message.split("\n")
        current_chunk: list[str] = []
        current_length = 0
        chunk_count = 0
        first_message_id: int | None = None
        temp_group_id: int | None = None

        for line in lines:
            line_length = len(line) + 1

            if current_length + line_length > MAX_MESSAGE_LENGTH and current_chunk:
                chunk_count += 1
                chunk_text = "\n".join(current_chunk)
                logger.debug(f"[消息分段] 发送第 {chunk_count} 段")
                segments = message_to_segments(chunk_text)
                if chunk_count == 1 and reply_to is not None:
                    segments.insert(0, {"type": "reply", "data": {"id": str(reply_to)}})
                result, temp_group_id = await self._send_private_segments(
                    user_id,
                    segments,
                    mark_sent=mark_sent,
                    temp_group_id=temp_group_id,
                    preferred_temp_group_id=preferred_temp_group_id,
                )
                if chunk_count == 1:
                    first_message_id = _extract_message_id(result)
                current_chunk = []
                current_length = 0

            current_chunk.append(line)
            current_length += line_length

        if current_chunk:
            chunk_count += 1
            chunk_text = "\n".join(current_chunk)
            logger.debug(f"[消息分段] 发送第 {chunk_count} 段 (最后一段)")
            segments = message_to_segments(chunk_text)
            if chunk_count == 1 and reply_to is not None:
                segments.insert(0, {"type": "reply", "data": {"id": str(reply_to)}})
            result, temp_group_id = await self._send_private_segments(
                user_id,
                segments,
                mark_sent=mark_sent,
                temp_group_id=temp_group_id,
                preferred_temp_group_id=preferred_temp_group_id,
            )
            if chunk_count == 1:
                first_message_id = _extract_message_id(result)

        logger.info(f"[消息分段] 已完成 {chunk_count} 段消息的发送")
        return first_message_id

    async def send_group_poke(
        self,
        group_id: int,
        user_id: int,
        *,
        mark_sent: bool = True,
    ) -> None:
        """在群聊中拍一拍指定成员。"""
        if not self.config.is_group_allowed(group_id):
            enabled = self.config.access_control_enabled()
            reason = self.config.group_access_denied_reason(group_id) or "unknown"
            logger.warning(
                "[访问控制] 已拦截群拍一拍: group=%s user=%s reason=%s (access enabled=%s)",
                group_id,
                user_id,
                reason,
                enabled,
            )
            raise PermissionError(
                "blocked by access control: "
                f"type=group reason={reason} group_id={int(group_id)} enabled={enabled}"
            )

        logger.info("[拍一拍] 群=%s 用户=%s", group_id, user_id)
        await self.onebot.send_group_poke(group_id, user_id, mark_sent=mark_sent)

    async def send_private_poke(
        self,
        user_id: int,
        *,
        mark_sent: bool = True,
    ) -> None:
        """在私聊中拍一拍指定用户。"""
        self._ensure_private_allowed(user_id, "私聊拍一拍")

        logger.info("[拍一拍] 私聊用户=%s", user_id)
        await self.onebot.send_private_poke(user_id, mark_sent=mark_sent)

    async def send_group_file(
        self,
        group_id: int,
        file_path: str,
        name: str | None = None,
        auto_history: bool = True,
        *,
        history_attachment: AttachmentRecord | None = None,
    ) -> None:
        """通过统一发送层上传群文件。"""
        if not self.config.is_group_allowed(group_id):
            enabled = self.config.access_control_enabled()
            reason = self.config.group_access_denied_reason(group_id) or "unknown"
            logger.warning(
                "[访问控制] 已拦截群文件发送: group=%s reason=%s (access enabled=%s)",
                group_id,
                reason,
                enabled,
            )
            raise PermissionError(
                "blocked by access control: "
                f"type=group reason={reason} group_id={int(group_id)} enabled={enabled}"
            )

        file_name = name or Path(file_path).name
        logger.info("[发送文件] 目标群:%s | 文件:%s", group_id, file_name)

        await self.onebot.upload_group_file(group_id, file_path, file_name)

        if not auto_history:
            return

        file_size = await _get_file_size(file_path)
        history_content = _build_file_history_message(file_name, file_size)
        attachments = await self.register_sent_file_attachment(
            "group",
            group_id,
            file_path,
            file_name,
            kind=history_attachment.kind if history_attachment else "file",
            source_attachment=history_attachment,
        )
        history_content = _append_attachment_refs(history_content, attachments)
        try:
            await self.history_manager.add_group_message(
                group_id=group_id,
                sender_id=self.bot_qq,
                text_content=history_content,
                sender_nickname="Bot",
                group_name="",
                attachments=attachments,
            )
        except Exception:
            logger.exception(
                "[历史记录] 记录群文件发送失败: group=%s file=%s",
                group_id,
                file_name,
            )

    async def send_private_file(
        self,
        user_id: int,
        file_path: str,
        name: str | None = None,
        auto_history: bool = True,
        *,
        history_attachment: AttachmentRecord | None = None,
    ) -> None:
        """通过统一发送层上传私聊文件。"""
        self._ensure_private_allowed(user_id, "私聊文件发送")

        file_name = name or Path(file_path).name
        logger.info("[发送文件] 目标用户:%s | 文件:%s", user_id, file_name)

        await self.onebot.upload_private_file(user_id, file_path, file_name)

        if not auto_history:
            return

        file_size = await _get_file_size(file_path)
        history_content = _build_file_history_message(file_name, file_size)
        attachments = await self.register_sent_file_attachment(
            "private",
            user_id,
            file_path,
            file_name,
            kind=history_attachment.kind if history_attachment else "file",
            source_attachment=history_attachment,
        )
        history_content = _append_attachment_refs(history_content, attachments)
        try:
            await self.history_manager.add_private_message(
                user_id=user_id,
                text_content=history_content,
                display_name="Bot",
                user_name="Bot",
                attachments=attachments,
            )
        except Exception:
            logger.exception(
                "[历史记录] 记录私聊文件发送失败: user=%s file=%s",
                user_id,
                file_name,
            )


class AddressBoundSender:
    """将当前逻辑私聊绑定到指定物理地址的轻量发送代理。"""

    def __init__(self, sender: MessageSender, address: DeliveryAddress) -> None:
        if address.target_type != "private":
            raise ValueError("AddressBoundSender 仅支持私聊地址")
        self._sender = sender
        self._address = address

    @property
    def delivery_address(self) -> DeliveryAddress:
        """当前私聊的物理投递地址；其他目标仍按原发送器路由。"""
        return self._address

    def __getattr__(self, name: str) -> Any:
        return getattr(self._sender, name)

    async def send_private_message(
        self,
        user_id: int,
        message: str,
        auto_history: bool = True,
        *,
        mark_sent: bool = True,
        reply_to: int | str | None = None,
        preferred_temp_group_id: int | None = None,
        history_message: str | None = None,
        attachments: list[dict[str, str]] | None = None,
    ) -> int | str | None:
        if int(user_id) != self._address.target_id:
            return await self._sender.send_private_message(
                user_id,
                message,
                auto_history=auto_history,
                mark_sent=mark_sent,
                reply_to=_coerce_qq_reply_id(reply_to),
                preferred_temp_group_id=preferred_temp_group_id,
                history_message=history_message,
                attachments=attachments,
            )
        return await self._sender.send_address_message(
            self._address,
            message,
            auto_history=auto_history,
            mark_sent=mark_sent,
            reply_to=reply_to,
            preferred_temp_group_id=preferred_temp_group_id,
            history_message=history_message,
            attachments=attachments,
        )

    async def send_private_file(
        self,
        user_id: int,
        file_path: str,
        name: str | None = None,
        auto_history: bool = True,
        *,
        history_attachment: AttachmentRecord | None = None,
    ) -> None:
        if int(user_id) != self._address.target_id:
            await self._sender.send_private_file(
                user_id,
                file_path,
                name=name,
                auto_history=auto_history,
                history_attachment=history_attachment,
            )
            return
        await self._sender.send_address_file(
            self._address,
            file_path,
            name=name,
            auto_history=auto_history,
            history_attachment=history_attachment,
        )

    async def send_private_forward_message(
        self,
        user_id: int,
        messages: list[dict[str, Any]],
        *,
        history_message: str,
        auto_history: bool = True,
    ) -> None:
        if int(user_id) != self._address.target_id or self._address.channel == "qq":
            await self._sender.send_private_forward_message(
                user_id,
                messages,
                history_message=history_message,
                auto_history=auto_history,
            )
            return
        sent_message_ids = await self._send_weixin_forward(messages)
        sent_at_ms = time.time_ns() // 1_000_000
        if auto_history:
            with _weixin_history_guard(user_id):
                history_attachments = (
                    await self._sender._register_local_segment_attachments(
                        "private",
                        user_id,
                        _iter_segments_deep(messages),
                    )
                )
                history_content = _append_attachment_refs(
                    history_message,
                    history_attachments,
                )
                transport: dict[str, Any] = {
                    "channel": "wechat",
                    "address": self._address.canonical,
                    "direction": "outbound",
                    "sent_at_ms": sent_at_ms,
                }
                if sent_message_ids:
                    transport["message_ids"] = sent_message_ids
                await self._sender.history_manager.add_private_message(
                    user_id=user_id,
                    text_content=history_content,
                    display_name="Bot",
                    user_name="Bot",
                    message_id=(sent_message_ids[0] if sent_message_ids else None),
                    attachments=history_attachments,
                    transport=transport,
                )

    async def _send_weixin_forward(
        self,
        messages: list[dict[str, Any]],
    ) -> list[str]:
        service = self._sender._require_weixin_service()
        units = await self._build_weixin_forward_units(messages)
        media_paths = [unit.path for unit in units if unit.path is not None]
        if media_paths:
            await service.validate_media_files(media_paths)
        prepared_voices: dict[str, PreparedWeixinVoice] = {}
        prepared_units: list[_WeixinDeliveryUnit] = []
        for unit in units:
            if unit.kind != "voice" or unit.path is None:
                prepared_units.append(unit)
                continue
            path_key = str(unit.path)
            prepared = prepared_voices.get(path_key)
            if prepared is None:
                prepared = await service.prepare_voice(unit.path)
                prepared_voices[path_key] = prepared
            prepared_units.append(replace(unit, voice=prepared))

        weixin_config = getattr(self._sender.config, "weixin", None)
        multi_item_enabled = (
            getattr(weixin_config, "multi_item_messages_enabled", False) is True
        )
        if multi_item_enabled and callable(getattr(service, "send_items", None)):
            max_items = max(
                1,
                int(getattr(weixin_config, "multi_item_max_items", 10) or 10),
            )
            maximum_bytes = (
                max(
                    1,
                    int(getattr(weixin_config, "media_max_size_mb", 100) or 100),
                )
                * 1024
                * 1024
            )
            return await self._send_weixin_multi_item_units(
                prepared_units,
                max_items=max_items,
                maximum_bytes=maximum_bytes,
            )
        return await self._send_weixin_forward_units(prepared_units)

    async def _build_weixin_forward_units(
        self,
        messages: list[dict[str, Any]],
    ) -> list[_WeixinDeliveryUnit]:
        units: list[_WeixinDeliveryUnit] = []
        emitted_nodes = 0
        for node in messages:
            data = node.get("data")
            if not isinstance(data, dict):
                continue
            content = data.get("content")
            if not isinstance(content, (str, list)):
                continue
            title = str(
                data.get("nickname")
                or data.get("name")
                or data.get("user_id")
                or data.get("uin")
                or "转发消息"
            ).strip()
            prefix = "\n---\n" if emitted_nodes else ""
            header = f"{prefix}**{title or '转发消息'}**\n"
            if isinstance(content, str):
                if not content.strip():
                    continue
                units.append(_WeixinDeliveryUnit(kind="text", text=header + content))
                emitted_nodes += 1
                continue
            node_units: list[_WeixinDeliveryUnit] = []
            text_parts: list[str] = [header]
            has_content = False

            def flush_text() -> None:
                text = "".join(text_parts)
                text_parts.clear()
                if text.strip():
                    node_units.append(_WeixinDeliveryUnit(kind="text", text=text))

            for segment in content:
                if not isinstance(segment, dict):
                    continue
                segment_type = str(segment.get("type", "") or "").strip().lower()
                if segment_type == "node":
                    nested_units = await self._build_weixin_forward_units([segment])
                    if nested_units:
                        flush_text()
                        node_units.extend(nested_units)
                        has_content = True
                    continue
                if segment_type not in {
                    "text",
                    "image",
                    "video",
                    "file",
                    "record",
                    "audio",
                }:
                    logger.warning(
                        "[微信转发] 丢弃不支持的消息段: address=%s type=%s",
                        self._address.canonical,
                        segment_type or "unknown",
                    )
                    continue
                segment_data = segment.get("data")
                if not isinstance(segment_data, dict):
                    continue
                if segment_type == "text":
                    segment_text = str(segment_data.get("text", "") or "")
                    if segment_text:
                        text_parts.append(segment_text)
                        has_content = True
                    continue
                flush_text()
                path = await _local_path_from_segment_source(segment_data.get("file"))
                if path is None:
                    raise ValueError("微信 iLink 当前只支持发送本地媒体文件")
                kind = "voice" if segment_type in {"record", "audio"} else segment_type
                node_units.append(_WeixinDeliveryUnit(kind=kind, path=path))
                has_content = True
            flush_text()
            if not has_content:
                continue
            units.extend(node_units)
            emitted_nodes += 1
        return units

    async def _send_weixin_multi_item_units(
        self,
        units: list[_WeixinDeliveryUnit],
        *,
        max_items: int,
        maximum_bytes: int,
    ) -> list[str]:
        service = self._sender._require_weixin_service()
        expanded_units: list[_WeixinDeliveryUnit] = []
        for unit in units:
            if unit.kind != "text":
                expanded_units.append(unit)
                continue
            expanded_units.extend(
                _WeixinDeliveryUnit(kind="text", text=chunk)
                for chunk in _split_text_chunks(unit.text)
            )
        batches: list[list[_WeixinDeliveryUnit]] = []
        current: list[_WeixinDeliveryUnit] = []
        current_bytes = 0
        for unit in expanded_units:
            unit_bytes = await self._weixin_unit_size(unit)
            if current and (
                len(current) >= max_items or current_bytes + unit_bytes > maximum_bytes
            ):
                batches.append(current)
                current = []
                current_bytes = 0
            current.append(unit)
            current_bytes += unit_bytes
        if current:
            batches.append(current)

        receipts: list[str] = []
        sequential_fallback = False
        sent_any = False
        with _weixin_partial_delivery_guard(lambda: sent_any):
            for batch in batches:
                if sequential_fallback:
                    receipts.extend(await self._send_weixin_forward_units(batch))
                    sent_any = True
                    continue
                items = await self._weixin_outbound_items(batch)
                try:
                    receipt = str(
                        await service.send_items(self._address.target_id, items) or ""
                    ).strip()
                except Exception as exc:
                    if not self._is_definitive_multi_item_rejection(exc):
                        raise
                    logger.warning(
                        "[微信转发] 多项消息被上游明确拒绝，回退顺序发送: "
                        "address=%s error=%s",
                        self._address.canonical,
                        type(exc).__name__,
                    )
                    sequential_fallback = True
                    receipts.extend(await self._send_weixin_forward_units(batch))
                    sent_any = True
                else:
                    mark_message_sent_this_turn()
                    sent_any = True
                    if receipt:
                        receipts.append(receipt)
        return receipts

    async def _weixin_outbound_items(
        self,
        units: list[_WeixinDeliveryUnit],
    ) -> list[OutboundMessageItem]:
        items: list[OutboundMessageItem] = []
        for unit in units:
            if unit.kind == "text":
                items.append(OutboundTextItem(unit.text))
                continue
            if unit.path is None:
                raise ValueError("微信转发媒体消息缺少本地文件")
            if unit.kind == "voice":
                if unit.voice is None:
                    raise ValueError("微信转发语音尚未完成发送前编码")
                items.append(
                    OutboundMediaItem(
                        MediaKind.VOICE,
                        unit.voice.content,
                        unit.path.name,
                        duration_ms=unit.voice.duration_ms,
                        sample_rate=unit.voice.sample_rate,
                        bits_per_sample=unit.voice.bits_per_sample,
                    )
                )
                continue
            items.append(
                OutboundMediaItem(
                    MediaKind(unit.kind),
                    await io.read_bytes(unit.path),
                    unit.path.name,
                )
            )
        return items

    async def _weixin_unit_size(self, unit: _WeixinDeliveryUnit) -> int:
        if unit.kind == "text":
            return 0
        if unit.kind == "voice" and unit.voice is not None:
            return len(unit.voice.content)
        if unit.path is None:
            raise ValueError("微信转发媒体消息缺少本地文件")
        return await io.get_file_size(unit.path)

    async def _send_weixin_forward_units(
        self,
        units: list[_WeixinDeliveryUnit],
    ) -> list[str]:
        receipts: list[str] = []
        sent_any = False
        with _weixin_partial_delivery_guard(lambda: sent_any):
            for unit in units:
                if unit.kind == "text":
                    for chunk in _split_text_chunks(unit.text):
                        receipt = await self._sender.send_address_message(
                            self._address,
                            chunk,
                            auto_history=False,
                        )
                        sent_any = True
                        receipt_text = str(receipt or "").strip()
                        if receipt_text:
                            receipts.append(receipt_text)
                    continue
                if unit.path is None:
                    raise ValueError("微信转发媒体消息缺少本地文件")
                if unit.kind == "voice":
                    if unit.voice is None:
                        raise ValueError("微信转发语音尚未完成发送前编码")
                    receipt = await self._sender._send_weixin_prepared_voice(
                        self._address,
                        unit.path,
                        unit.voice,
                        name=unit.path.name,
                        auto_history=False,
                    )
                    sent_any = True
                    if receipt:
                        receipts.append(receipt)
                    continue
                await self._sender.send_address_file(
                    self._address,
                    str(unit.path),
                    name=unit.path.name,
                    kind=unit.kind,
                    auto_history=False,
                )
                sent_any = True
        return receipts

    @staticmethod
    def _is_definitive_multi_item_rejection(exc: Exception) -> bool:
        return is_definitive_weixin_delivery_rejection(exc)
