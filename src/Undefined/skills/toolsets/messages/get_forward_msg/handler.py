from __future__ import annotations

from datetime import datetime
import logging
from typing import Any, Mapping

from Undefined.attachments import build_attachment_scope, register_message_attachments
from Undefined.attachments.forward_snapshot import (
    load_forward_snapshot,
    save_forward_snapshot,
    snapshot_forward_tree,
)
from Undefined.attachments.segments import (
    extract_forward_node_fields,
    forward_ref_to_tag,
    normalize_forward_nodes,
    normalize_message_segments,
)
from Undefined.utils.xml import (
    escape_xml_attr,
    escape_xml_text_preserving_attachment_tags,
)

logger = logging.getLogger(__name__)

_DEFAULT_LIMIT = 50
_MAX_LIMIT = 100


def _safe_int(value: Any, default: int, *, minimum: int = 0, maximum: int = 100) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, parsed))


def _format_time(raw_time: Any) -> str:
    if raw_time is None or raw_time == "":
        return "未知时间"
    try:
        timestamp = float(raw_time)
        if timestamp > 1_000_000_000_000:
            timestamp /= 1000.0
        if timestamp <= 0:
            return str(raw_time)
        return datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError, OSError, OverflowError):
        return str(raw_time)


def _normalize_nodes(raw_nodes: Any) -> list[dict[str, Any]]:
    return normalize_forward_nodes(raw_nodes)


def _resolve_scope_key(context: Mapping[str, Any]) -> str | None:
    get_scope = context.get("get_scope_from_context")
    if callable(get_scope):
        try:
            resolved = get_scope(context)
            if resolved is None:
                return None
            return str(resolved)
        except Exception:
            logger.debug("从工具上下文推断 scope 失败", exc_info=True)
    return build_attachment_scope(
        group_id=context.get("group_id"),
        user_id=context.get("user_id"),
        request_type=str(context.get("request_type", "") or ""),
        webui_session=bool(context.get("webui_session", False)),
    )


def _raw_forward_id_from_record(uid_or_id: str, context: Mapping[str, Any]) -> str:
    if not uid_or_id.startswith("forward_"):
        return uid_or_id
    registry = context.get("attachment_registry")
    scope_key = _resolve_scope_key(context)
    if registry is None or not scope_key:
        return ""
    resolve = getattr(registry, "resolve", None)
    if not callable(resolve):
        return ""
    record = resolve(uid_or_id, scope_key)
    if record is None or getattr(record, "media_type", "") != "forward":
        return ""
    return str(getattr(record, "source_ref", "") or "").strip()


def _resolve_forward_record(
    uid_or_id: str,
    context: Mapping[str, Any],
) -> tuple[str, str | None, Any | None]:
    """解析工具入参对应的 raw forward id、scope 和注册记录。"""
    if not uid_or_id.startswith("forward_"):
        return uid_or_id, _resolve_scope_key(context), None

    registry = context.get("attachment_registry")
    scope_key = _resolve_scope_key(context)
    if registry is None or not scope_key:
        return "", scope_key, None
    resolve = getattr(registry, "resolve", None)
    if not callable(resolve):
        return "", scope_key, None
    record = resolve(uid_or_id, scope_key)
    if record is None or getattr(record, "media_type", "") != "forward":
        return "", scope_key, None
    return str(getattr(record, "source_ref", "") or "").strip(), scope_key, record


def _format_unavailable_message(
    *,
    message_id: str,
    raw_forward_id: str,
    record: Any | None,
) -> str:
    lines = [
        "未能获取到合并转发消息的内容或内容为空。",
        "这通常表示协议端当前无法回源该层合并转发，常见原因包括内层转发不可二次读取、资源过期或权限受限。",
        f"请求 ID: {message_id}",
        f"源 ID: {raw_forward_id}",
    ]
    if record is not None:
        segment_data = getattr(record, "segment_data", {}) or {}
        if isinstance(segment_data, Mapping) and segment_data:
            details = ", ".join(
                f"{key}={value}" for key, value in sorted(segment_data.items())
            )
            if details:
                lines.append(f"原始字段: {details}")
    return "\n".join(lines)


async def _register_node_segments(
    *,
    segments: list[Mapping[str, Any]],
    context: Mapping[str, Any],
) -> tuple[str, list[dict[str, str]]]:
    registry = context.get("attachment_registry")
    scope_key = _resolve_scope_key(context)
    onebot = context.get("onebot_client")
    resolve_image_url = (
        getattr(onebot, "get_image", None) if onebot is not None else None
    )
    resolve_image_info = (
        getattr(onebot, "get_image_info", None) if onebot is not None else None
    )
    get_file_info = (
        getattr(onebot, "get_file_info", None) if onebot is not None else None
    )
    stream_image_fn = (
        getattr(onebot, "download_file_image_stream", None)
        if onebot is not None
        else None
    )
    stream_file_fn = (
        getattr(onebot, "download_file_stream", None) if onebot is not None else None
    )

    async def _resolve_file_info(file: str, file_id: str) -> dict[str, Any] | None:
        if not callable(get_file_info):
            return None
        result_info = await get_file_info(file, file_id=file_id)
        return dict(result_info) if isinstance(result_info, Mapping) else None

    async def _download_image_stream(
        file: str, max_bytes: int
    ) -> tuple[Any, dict[str, Any]] | None:
        if not callable(stream_image_fn):
            return None
        result_stream = await stream_image_fn(file, max_bytes=max_bytes)
        return result_stream  # type: ignore[no-any-return]

    async def _download_file_stream(
        file: str, file_id: str, max_bytes: int
    ) -> tuple[Any, dict[str, Any]] | None:
        if not callable(stream_file_fn):
            return None
        result_stream = await stream_file_fn(file, file_id=file_id, max_bytes=max_bytes)
        return result_stream  # type: ignore[no-any-return]

    if (
        registry is None
        or not scope_key
        or bool(context.get("readonly_forward_lookup"))
    ):
        text_parts: list[str] = []
        for segment in segments:
            type_ = str(segment.get("type", "") or "")
            raw_data = segment.get("data", {})
            data = raw_data if isinstance(raw_data, Mapping) else {}
            if type_ == "text":
                text_parts.append(str(data.get("text", "") or ""))
            elif type_ == "forward":
                forward_id = str(data.get("id") or data.get("resid") or "").strip()
                text_parts.append(
                    f"[合并转发: {forward_id}]" if forward_id else "[合并转发]"
                )
            elif type_ == "image":
                text_parts.append("[图片]")
            elif type_ == "file":
                text_parts.append("[文件]")
            elif type_ == "at":
                qq = str(data.get("qq", "") or "").strip()
                text_parts.append(f"[@{qq}]" if qq else "[@]")
            elif type_ == "face":
                text_parts.append("[表情]")
            elif type_ == "reply":
                text_parts.append("[引用]")
            elif type_:
                text_parts.append(f"[{type_}]")
        return "".join(text_parts).strip(), []

    result = await register_message_attachments(
        registry=registry,
        segments=segments,
        scope_key=scope_key,
        resolve_image_url=resolve_image_url,
        resolve_image_info=resolve_image_info if callable(resolve_image_info) else None,
        resolve_file_info=_resolve_file_info if callable(get_file_info) else None,
        download_image_stream=_download_image_stream
        if callable(stream_image_fn)
        else None,
        download_file_stream=_download_file_stream
        if callable(stream_file_fn)
        else None,
        get_forward_messages=context.get("get_forward_msg_callback"),
        register_forward_refs=True,
        expand_forward_attachments=False,
        snapshot_forward_messages=True,
    )
    refs = list(result.attachments) + list(result.forward_refs)
    return result.normalized_text, refs


async def execute(args: dict[str, Any], context: dict[str, Any]) -> str:
    message_id = str(args.get("message_id") or args.get("uid") or "").strip()
    if not message_id:
        return "错误：message_id 不能为空"

    get_forward_msg_callback = context.get("get_forward_msg_callback")
    if not callable(get_forward_msg_callback):
        return "错误：获取合并转发消息的回调未设置"

    raw_forward_id, scope_key, record = _resolve_forward_record(message_id, context)
    if not raw_forward_id:
        return f"错误：合并转发 UID 不可用或不属于当前会话：{message_id}"

    offset = _safe_int(args.get("offset"), 0, minimum=0, maximum=1_000_000)
    limit = _safe_int(args.get("limit"), _DEFAULT_LIMIT, minimum=1, maximum=_MAX_LIMIT)
    # 保留参数用于向后兼容和未来扩展；当前实现默认首层，不递归展开。
    _ = _safe_int(args.get("max_depth"), 1, minimum=1, maximum=5)

    nodes: list[dict[str, Any]] = []
    source_note = ""
    if scope_key:
        try:
            load_nodes = await load_forward_snapshot(
                scope_key=scope_key,
                forward_id=raw_forward_id,
            )
            if load_nodes:
                nodes = load_nodes
                source_note = "（来自本地快照）"
        except Exception:
            logger.debug("读取合并转发快照失败: id=%s", raw_forward_id, exc_info=True)

    if not nodes:
        try:
            nodes = _normalize_nodes(await get_forward_msg_callback(raw_forward_id))
            if nodes and scope_key and not bool(context.get("readonly_forward_lookup")):
                try:
                    await save_forward_snapshot(
                        scope_key=scope_key,
                        forward_id=raw_forward_id,
                        nodes=nodes,
                    )
                    await snapshot_forward_tree(
                        scope_key=scope_key,
                        forward_id=raw_forward_id,
                        get_forward_messages=get_forward_msg_callback,
                    )
                    nodes = (
                        await load_forward_snapshot(
                            scope_key=scope_key,
                            forward_id=raw_forward_id,
                        )
                        or nodes
                    )
                except Exception:
                    logger.debug(
                        "递归保存合并转发快照失败: id=%s",
                        raw_forward_id,
                        exc_info=True,
                    )
        except Exception as exc:
            logger.exception("获取合并转发消息失败: id=%s", raw_forward_id)
            if scope_key:
                try:
                    nodes = await load_forward_snapshot(
                        scope_key=scope_key,
                        forward_id=raw_forward_id,
                    )
                    if nodes:
                        source_note = "（来自本地快照，OneBot 回源失败）"
                except Exception:
                    logger.debug(
                        "OneBot 失败后读取合并转发快照也失败: id=%s",
                        raw_forward_id,
                        exc_info=True,
                    )
            if not nodes:
                return f"获取合并转发消息失败：{exc}"

    if not nodes:
        return _format_unavailable_message(
            message_id=message_id,
            raw_forward_id=raw_forward_id,
            record=record,
        )

    window = nodes[offset : offset + limit]
    if not window:
        return (
            f"合并转发 {message_id} 共 {len(nodes)} 个节点，"
            f"offset={offset} 已超出范围。"
        )

    formatted_messages: list[str] = []
    for node in window:
        fields = extract_forward_node_fields(node)
        sender_name = fields["sender_name"] or "未知用户"
        sender_id = fields["sender_id"] or "未知ID"
        timestamp = _format_time(fields["time"])
        raw_content = fields["raw_content"]
        segments = normalize_message_segments(raw_content)
        text, refs = await _register_node_segments(
            segments=segments,
            context=context,
        )
        if not text:
            text = "(空消息)"
        safe_text = escape_xml_text_preserving_attachment_tags(text, refs)
        attachment_lines: list[str] = []
        forward_lines: list[str] = []
        for ref in refs:
            media_type = str(ref.get("media_type") or ref.get("kind") or "").strip()
            if media_type == "forward":
                tag = forward_ref_to_tag(ref)
                if tag:
                    forward_uid = str(ref.get("uid", "") or "").strip()
                    forward_lines.append(
                        f' <forward-ref uid="{escape_xml_attr(forward_uid)}">'
                        f"{tag}</forward-ref>"
                    )
                continue
            uid = str(ref.get("uid", "") or "").strip()
            if not uid:
                continue
            name = str(ref.get("display_name", "") or "").strip()
            name_attr = f' name="{escape_xml_attr(name)}"' if name else ""
            escaped_type = escape_xml_attr(media_type or "file")
            attachment_lines.append(
                f' <attachment uid="{escape_xml_attr(uid)}" '
                f'type="{escaped_type}"{name_attr} />'
            )
        extra = ""
        if attachment_lines or forward_lines:
            extra = "\n" + "\n".join(attachment_lines + forward_lines)
        formatted_messages.append(
            f'<message sender="{escape_xml_attr(sender_name)}" '
            f'sender_id="{escape_xml_attr(sender_id)}" location="合并转发" '
            f'time="{escape_xml_attr(timestamp)}">\n'
            f"<content>{safe_text}</content>{extra}\n"
            f"</message>"
        )

    next_offset = offset + len(window)
    page_note = (
        f"合并转发 {message_id}（源 ID: {raw_forward_id}）{source_note}节点 "
        f"{offset + 1}-{next_offset}/{len(nodes)}"
    )
    if next_offset < len(nodes):
        page_note += (
            "\n继续读取：调用 "
            f'get_forward_msg(message_id="{message_id}", '
            f"offset={next_offset}, limit={limit})"
        )
    result = page_note + "\n" + "\n---\n".join(formatted_messages)
    logger.info(
        "get_forward_msg 完成: id=%s raw=%s offset=%s limit=%s total=%s",
        message_id,
        raw_forward_id,
        offset,
        limit,
        len(nodes),
    )
    return result
