"""OneBot 消息段解析与会话作用域辅助。

负责 scope 键构建、附件引用文本/XML 序列化，以及从消息段批量注册附件；
不处理磁盘持久化或 CQ 标签渲染。
"""

from __future__ import annotations

import base64
import binascii
import logging
import re
import socket
from pathlib import Path
from typing import TYPE_CHECKING, Any, Awaitable, Callable, Mapping, Sequence
from urllib.parse import unquote, urlsplit

import aiohttp
import httpx

from Undefined.attachments.forward_snapshot import (
    load_forward_snapshot,
    snapshot_forward_tree,
)
from Undefined.attachments.models import RegisteredMessageAttachments
from Undefined.attachments.remote import UnsafeAttachmentURL
from Undefined.utils.paths import WEBUI_FILE_CACHE_DIR, file_uri_path_text
from Undefined.utils.xml import escape_xml_attr

if TYPE_CHECKING:
    from Undefined.attachments.registry import AttachmentRegistry

logger = logging.getLogger(__name__)

_MEDIA_LABELS = {
    "image": "图片",
    "mface": "商城表情",
    "file": "文件",
    "audio": "音频",
    "video": "视频",
    "record": "语音",
    "pic": "图片",
    "forward": "合并转发",
}
_WINDOWS_ABS_PATH_RE = re.compile(r"^[A-Za-z]:[\\/]")
_FORWARD_ATTACHMENT_MAX_DEPTH = 3


def _coerce_positive_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            parsed = int(text)
        except ValueError:
            return None
        return parsed if parsed > 0 else None
    return None


def build_attachment_scope(
    *,
    group_id: Any = None,
    user_id: Any = None,
    request_type: str | None = None,
    webui_session: bool = False,
    logical_identity: str | None = None,
    logical_conversation_id: str | None = None,
) -> str | None:
    """构建附件可见性作用域键。

    Args:
        group_id: 群号；优先于私聊作用域。
        user_id: 用户 QQ 号。
        request_type: 请求类型（``private`` 等）。
        webui_session: WebUI 会话时使用固定 ``webui`` 作用域。

    Returns:
        形如 ``group:123`` / ``private:456`` / ``webui`` 的键，无法推断时返回 ``None``。
    """
    if logical_identity:
        return (
            f"logical:{logical_identity}:{logical_conversation_id or logical_identity}"
        )
    if webui_session:
        return "webui"

    group = _coerce_positive_int(group_id)
    if group is not None:
        # 群聊作用域优先于私聊，避免同会话附件串读
        return f"group:{group}"

    user = _coerce_positive_int(user_id)
    request_type_text = str(request_type or "").strip().lower()
    if request_type_text == "private" and user is not None:
        return f"private:{user}"
    if user is not None:
        return f"private:{user}"
    return None


def scope_from_context(context: Mapping[str, Any] | None) -> str | None:
    """从请求上下文字典提取附件作用域键。"""
    if not context:
        return None
    return build_attachment_scope(
        group_id=context.get("group_id"),
        user_id=context.get("user_id"),
        request_type=str(context.get("request_type", "") or ""),
        webui_session=bool(context.get("webui_session", False)),
        logical_identity=str(context.get("logical_identity") or "") or None,
        logical_conversation_id=str(context.get("logical_conversation_id") or "")
        or None,
    )


def attachment_refs_to_text(attachments: Sequence[Mapping[str, str]]) -> str:
    """将附件引用列表转为可读占位文本。"""
    if not attachments:
        return ""
    parts: list[str] = []
    for item in attachments:
        uid = str(item.get("uid", "") or "").strip()
        if not uid:
            continue
        media_type = str(item.get("media_type") or item.get("kind") or "file").strip()
        label = _MEDIA_LABELS.get(media_type, "附件")
        name = str(item.get("display_name", "") or "").strip()
        if name:
            parts.append(f"[{label} uid={uid} name={name}]")
        else:
            parts.append(f"[{label} uid={uid}]")
    return " ".join(parts)


def attachment_ref_to_tag(attachment: Mapping[str, str]) -> str:
    """将单个附件引用序列化为 AI 可复用的统一内联标签。"""
    uid = str(attachment.get("uid", "") or "").strip()
    if not uid:
        return ""
    return f'<attachment uid="{escape_xml_attr(uid)}"/>'


def forward_ref_to_tag(ref: Mapping[str, str]) -> str:
    """将合并转发引用序列化为 AI 可按需读取的内联标签。"""
    uid = str(ref.get("uid", "") or "").strip()
    if not uid:
        return ""
    return f'<forward uid="{escape_xml_attr(uid)}"/>'


def attachment_refs_to_tags(
    attachments: Sequence[Mapping[str, str]],
    *,
    separator: str = " ",
) -> str:
    """将附件引用列表转为 ``<attachment uid="..."/>`` 内联标签串。"""
    tags = [tag for item in attachments if (tag := attachment_ref_to_tag(item))]
    return separator.join(tags)


def attachment_refs_to_xml(
    attachments: Sequence[Mapping[str, str]],
    *,
    indent: str = " ",
) -> str:
    """将附件引用列表序列化为 XML ``<attachments>`` 片段。"""
    if not attachments:
        return ""
    lines = [f"{indent}<attachments>"]
    for item in attachments:
        uid = str(item.get("uid", "") or "").strip()
        if not uid:
            continue
        kind = str(item.get("kind", "") or item.get("media_type", "") or "file").strip()
        media_type = str(item.get("media_type", "") or kind or "file").strip()
        if media_type == "forward" or kind == "forward":
            continue
        name = str(item.get("display_name", "") or "").strip()
        attrs = [
            f'uid="{escape_xml_attr(uid)}"',
            f'type="{escape_xml_attr(kind or media_type)}"',
            f'media_type="{escape_xml_attr(media_type)}"',
        ]
        if name:
            attrs.append(f'name="{escape_xml_attr(name)}"')
        source_kind = str(item.get("source_kind", "") or "").strip()
        if source_kind:
            attrs.append(f'source_kind="{escape_xml_attr(source_kind)}"')
        source_ref = str(item.get("source_ref", "") or "").strip()
        if source_ref:
            attrs.append(f'source_ref="{escape_xml_attr(source_ref)}"')
        semantic_kind = str(item.get("semantic_kind", "") or "").strip()
        if semantic_kind:
            attrs.append(f'semantic_kind="{escape_xml_attr(semantic_kind)}"')
        description = str(item.get("description", "") or "").strip()
        if description:
            attrs.append(f'description="{escape_xml_attr(description)}"')
        lines.append(f"{indent} <attachment {' '.join(attrs)} />")
    if len(lines) == 1:
        return ""
    lines.append(f"{indent}</attachments>")
    return "\n".join(lines)


def append_attachment_text(
    base_text: str, attachments: Sequence[Mapping[str, str]]
) -> str:
    """在基础文本后追加统一附件标签行。"""
    missing_tags = [
        tag
        for item in attachments
        if (tag := attachment_ref_to_tag(item)) and tag not in base_text
    ]
    if not missing_tags:
        return base_text
    attachment_text = " ".join(missing_tags)
    if not base_text.strip():
        return attachment_text
    return f"{base_text}\n附件: {attachment_text}"


def is_http_url(value: str) -> bool:
    """判断字符串是否为 HTTP(S) URL。"""
    return value.startswith("http://") or value.startswith("https://")


def is_data_url(value: str) -> bool:
    """判断字符串是否为 ``data:`` URL。"""
    return value.startswith("data:")


def is_localish_path(value: str) -> bool:
    """判断字符串是否像本地绝对路径或 ``file://`` URI。"""
    return (
        value.startswith("/")
        or value.startswith("file://")
        or bool(_WINDOWS_ABS_PATH_RE.match(value))
    )


def display_name_from_source(raw_source: str, fallback: str) -> str:
    """从 URL 或路径推断展示文件名。"""
    if not raw_source:
        return fallback
    if raw_source.startswith("file://"):
        name = Path(file_uri_path_text(raw_source)).name
    elif is_localish_path(raw_source):
        name = Path(raw_source).name
    else:
        name = Path(unquote(urlsplit(raw_source).path)).name
    return name or fallback


def media_kind_from_value(value: str) -> str:
    """将任意媒体类型字符串规范为 registry 支持的 kind。"""
    text = str(value or "").strip().lower()
    if text in {"image", "file", "audio", "video", "record", "forward"}:
        return text
    return "file"


def segment_text(
    type_: str, data: Mapping[str, Any], ref: Mapping[str, str] | None
) -> str:
    """将单条 OneBot 消息段转为可读占位文本。"""
    if type_ == "text":
        return str(data.get("text", "") or "")
    if type_ == "at":
        qq = str(data.get("qq", "") or "").strip()
        name = str(data.get("name") or data.get("nickname") or "").strip()
        if qq and name:
            return f"[@{qq}({name})]"
        if qq:
            return f"[@{qq}]"
        return "[@]"
    if type_ == "face":
        return "[表情]"
    if type_ == "mface":
        if ref is not None:
            tag = attachment_ref_to_tag(ref)
            if tag:
                return tag
        summary = str(data.get("summary") or "").strip()
        return summary or "[商城表情]"
    if type_ == "reply":
        reply_id = str(data.get("id") or data.get("message_id") or "").strip()
        return f"[引用: {reply_id}]" if reply_id else "[引用]"
    if type_ == "forward":
        if ref is not None:
            tag = forward_ref_to_tag(ref)
            if tag:
                return tag
        forward_id = str(data.get("id") or data.get("resid") or "").strip()
        return f"[合并转发: {forward_id}]" if forward_id else "[合并转发]"
    if ref is not None:
        tag = attachment_ref_to_tag(ref)
        if tag:
            return tag
    label = _MEDIA_LABELS.get(type_, "附件")
    raw = str(data.get("file") or data.get("url") or data.get("id") or "").strip()
    return f"[{label}: {raw}]" if raw else f"[{label}]"


def _resolve_webui_file_id(file_id: str) -> Path | None:
    if not file_id or not file_id.isalnum():
        return None
    file_dir = (Path.cwd() / WEBUI_FILE_CACHE_DIR / file_id).resolve()
    cache_root = (Path.cwd() / WEBUI_FILE_CACHE_DIR).resolve()
    if cache_root not in file_dir.parents and file_dir != cache_root:
        return None
    if not file_dir.is_dir():
        return None
    try:
        files = list(file_dir.iterdir())
    except OSError:
        return None
    for candidate in files:
        if candidate.is_file():
            return candidate
    return None


def _extract_forward_id(data: Mapping[str, Any]) -> str:
    forward_id = data.get("id") or data.get("resid") or data.get("message_id")
    return str(forward_id).strip() if forward_id is not None else ""


def segment_data_from_onebot_data(
    data: Mapping[str, Any],
    *,
    exclude_keys: set[str] | None = None,
) -> dict[str, str]:
    """提取 OneBot 段 ``data`` 中需保留的字符串键值。"""
    excluded = {key.strip().lower() for key in (exclude_keys or set()) if key.strip()}
    normalized: dict[str, str] = {}
    for raw_key, raw_value in data.items():
        key = str(raw_key or "").strip()
        if not key:
            continue
        if key.lower() in excluded:
            continue
        text = str(raw_value or "").strip()
        if not text:
            continue
        normalized[key] = text
    return normalized


def normalize_message_segments(message: Any) -> list[Mapping[str, Any]]:
    """将多种消息表示统一为 OneBot 段列表。"""
    if isinstance(message, list):
        normalized: list[Mapping[str, Any]] = []
        for item in message:
            if isinstance(item, Mapping):
                normalized.append(item)
            elif isinstance(item, str):
                normalized.append({"type": "text", "data": {"text": item}})
        return normalized
    if isinstance(message, Mapping):
        return [message]
    if isinstance(message, str):
        return [{"type": "text", "data": {"text": message}}]
    return []


def normalize_forward_nodes(raw_nodes: Any) -> list[dict[str, Any]]:
    """将多种 OneBot 合并转发返回体统一规范为节点字典列表。

    兼容裸节点列表、NapCat/go-cqhttp 的 ``messages`` 以及 OneBot 11 标准的 ``message``。
    """
    if isinstance(raw_nodes, list):
        return [dict(node) for node in raw_nodes if isinstance(node, Mapping)]
    if isinstance(raw_nodes, Mapping):
        for key in ("messages", "message"):
            candidate = raw_nodes.get(key)
            if isinstance(candidate, list) and candidate:
                return [dict(node) for node in candidate if isinstance(node, Mapping)]
        for key in ("messages", "message"):
            candidate = raw_nodes.get(key)
            if isinstance(candidate, list):
                return [dict(node) for node in candidate if isinstance(node, Mapping)]
    return []


def _normalize_forward_nodes(raw_nodes: Any) -> list[Mapping[str, Any]]:
    return list(normalize_forward_nodes(raw_nodes))


def extract_forward_node_fields(node: Mapping[str, Any]) -> dict[str, Any]:
    """抽取合并转发节点发送者与正文，同时兼容扁平节点与标准 ``type=node`` 段。"""
    raw_data = node.get("data")
    node_data = raw_data if isinstance(raw_data, Mapping) else {}
    raw_sender = node.get("sender")
    if not isinstance(raw_sender, Mapping):
        raw_sender = node_data.get("sender")
    sender_data = raw_sender if isinstance(raw_sender, Mapping) else {}

    sender_name = (
        sender_data.get("nickname")
        or sender_data.get("name")
        or sender_data.get("card")
        or node_data.get("nickname")
        or node_data.get("name")
        or node_data.get("card")
        or node.get("nickname")
        or node.get("name")
        or node.get("card")
    )
    sender_id = (
        sender_data.get("user_id")
        or sender_data.get("uin")
        or node_data.get("user_id")
        or node_data.get("uin")
        or node.get("user_id")
        or node.get("uin")
    )
    node_time = (
        node_data.get("time") if node_data.get("time") is not None else node.get("time")
    )
    raw_content = (
        node_data.get("content")
        or node_data.get("message")
        or node_data.get("raw_message")
        or node.get("content")
        or node.get("message")
        or node.get("raw_message")
    )
    return {
        "sender_name": sender_name,
        "sender_id": sender_id,
        "time": node_time,
        "raw_content": raw_content,
    }


def _existing_local_file(source: str) -> str | None:
    if not is_localish_path(source):
        return None
    local_path = file_uri_path_text(source) if source.startswith("file://") else source
    try:
        path = Path(local_path)
        return str(path) if path.is_file() else None
    except OSError:
        return None


def _registry_max_bytes(registry: AttachmentRegistry) -> int:
    raw = getattr(registry, "_remote_download_max_bytes", 0)
    return raw if isinstance(raw, int) and raw > 0 else 0


async def _register_stream_attachment(
    registry: AttachmentRegistry,
    *,
    scope_key: str,
    kind: str,
    display_name: str,
    source_kind: str,
    source_ref: str,
    segment_data: Mapping[str, Any],
    max_bytes: int,
    stream_fetch: Callable[[], Awaitable[tuple[Path, Mapping[str, Any]] | None]],
) -> dict[str, str] | None:
    """通过流式下载获取媒体临时文件并登记到附件注册表，结束后清理临时文件。"""
    tmp_path: Path | None = None
    try:
        fetched = await stream_fetch()
        if fetched is None:
            logger.debug(
                "[AttachmentRegistry] fallback=stream kind=%s status=unavailable", kind
            )
            return None
        tmp_path, meta = fetched
        if not tmp_path.is_file():
            logger.debug(
                "[AttachmentRegistry] fallback=stream kind=%s status=missing_file", kind
            )
            return None
        actual_size = tmp_path.stat().st_size
        if max_bytes > 0 and actual_size > max_bytes:
            logger.debug(
                "[AttachmentRegistry] fallback=stream kind=%s status=size_limit", kind
            )
            return None
        stream_name = (
            str(meta.get("file_name") or "").strip()
            if isinstance(meta, Mapping)
            else ""
        )
        final_name = stream_name or display_name
        record = await registry.register_local_file(
            scope_key,
            tmp_path,
            kind=kind,
            display_name=final_name,
            source_kind=source_kind,
            source_ref=source_ref,
            segment_data=segment_data,
        )
        return record.prompt_ref()
    except Exception as exc:
        logger.debug(
            "[AttachmentRegistry] fallback=stream kind=%s status=failed error_type=%s",
            kind,
            type(exc).__name__,
        )
        return None
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)


async def register_message_attachments(
    *,
    registry: AttachmentRegistry | None,
    segments: Sequence[Mapping[str, Any]],
    scope_key: str | None,
    resolve_image_url: Callable[[str], Awaitable[str | None]] | None = None,
    resolve_image_info: Callable[[str], Awaitable[Mapping[str, Any] | None]]
    | None = None,
    resolve_file_info: Callable[[str, str], Awaitable[Mapping[str, Any] | None]]
    | None = None,
    download_image_stream: Callable[
        [str, int], Awaitable[tuple[Path, Mapping[str, Any]] | None]
    ]
    | None = None,
    download_file_stream: Callable[
        [str, str, int], Awaitable[tuple[Path, Mapping[str, Any]] | None]
    ]
    | None = None,
    get_forward_messages: Callable[[str], Awaitable[list[dict[str, Any]]]]
    | None = None,
    register_forward_refs: bool = False,
    expand_forward_attachments: bool = True,
    snapshot_forward_messages: bool = False,
    snapshot_nested_forward_messages: bool = False,
) -> RegisteredMessageAttachments:
    """扫描消息段并将图片/文件注册到 ``AttachmentRegistry``。

    Args:
        registry: 附件注册表；为 ``None`` 时仅归一化文本。
        segments: OneBot 消息段序列。
        scope_key: 会话作用域键。
        resolve_image_url: 可选，将 ``file`` 字段解析为可下载 URL 或路径。
        resolve_image_info: 可选，返回完整 ``get_image`` 字典（支持多级回退）。
        resolve_file_info: 可选，调用 ``get_file`` 获取普通文件详情并自动登记。
        get_forward_messages: 可选，拉取合并转发子消息。
        register_forward_refs: 是否将顶层合并转发注册为 ``forward_`` 引用。
        expand_forward_attachments: 是否递归扫描合并转发内的附件。
        snapshot_forward_messages: 是否读取合并转发并递归缓存可访问的节点快照。
        snapshot_nested_forward_messages: 向后兼容参数；递归缓存已覆盖内层转发。

    Returns:
        已注册附件引用与归一化纯文本。
    """
    attachments: list[dict[str, str]] = []
    forward_refs: list[dict[str, str]] = []
    normalized_parts: list[str] = []
    if registry is None or not scope_key:
        for segment in segments:
            type_ = str(segment.get("type", "") or "")
            raw_data = segment.get("data", {})
            data = raw_data if isinstance(raw_data, Mapping) else {}
            normalized_parts.append(segment_text(type_, data, None))
        return RegisteredMessageAttachments(
            attachments=[],
            normalized_text="".join(normalized_parts).strip(),
        )

    visited_forward_ids: set[str] = set()
    should_snapshot_forward_messages = (
        snapshot_forward_messages or snapshot_nested_forward_messages
    )

    async def _fetch_forward_nodes(forward_id: str) -> list[Mapping[str, Any]]:
        if get_forward_messages is None:
            return []
        try:
            return _normalize_forward_nodes(await get_forward_messages(forward_id))
        except Exception as exc:
            logger.debug(
                "[AttachmentRegistry] forward resolver failed: id=%s err=%s",
                forward_id,
                exc,
            )
            return []

    async def _collect_from_segments(
        current_segments: Sequence[Mapping[str, Any]],
        *,
        depth: int,
        prefix: str,
    ) -> None:
        for index, segment in enumerate(current_segments):
            type_ = str(segment.get("type", "") or "").strip().lower()
            raw_data = segment.get("data", {})
            data = raw_data if isinstance(raw_data, Mapping) else {}
            ref: dict[str, str] | None = None

            try:
                if type_ == "image":
                    raw_source = str(data.get("file") or data.get("url") or "").strip()
                    segment_url = str(data.get("url") or "").strip()
                    image_source = "inline"
                    if raw_source.startswith("base64://"):
                        display_name = f"image_{index + 1}.png"
                        payload = raw_source[len("base64://") :].strip()
                        content = base64.b64decode(payload)
                        record = await registry.register_bytes(
                            scope_key,
                            content,
                            kind="image",
                            display_name=display_name,
                            source_kind="base64_image",
                            source_ref=f"{prefix}segment:{index}",
                            segment_data=segment_data_from_onebot_data(
                                data,
                                exclude_keys={"file", "url"},
                            ),
                        )
                        ref = record.prompt_ref()
                    elif is_data_url(raw_source):
                        display_name = f"image_{index + 1}.png"
                        record = await registry.register_data_url(
                            scope_key,
                            raw_source,
                            kind="image",
                            display_name=display_name,
                            source_kind="data_url_image",
                            source_ref=f"{prefix}segment:{index}",
                            segment_data=segment_data_from_onebot_data(
                                data,
                                exclude_keys={"file", "url"},
                            ),
                        )
                        ref = record.prompt_ref()
                    else:
                        display_name = display_name_from_source(
                            raw_source,
                            f"image_{index + 1}.png",
                        )
                        seg_data = segment_data_from_onebot_data(
                            data,
                            exclude_keys={"file", "url"},
                        )
                        info_url = ""
                        info_file = ""
                        info_base64 = ""

                        image_source = "none"
                        if raw_source and resolve_image_info is not None:
                            try:
                                info_obj = await resolve_image_info(raw_source)
                            except Exception as exc:
                                logger.debug(
                                    "[AttachmentRegistry] image index=%d stage=get_image status=failed error_type=%s",
                                    index,
                                    type(exc).__name__,
                                )
                                info_obj = None
                            if isinstance(info_obj, Mapping):
                                info_url = str(info_obj.get("url") or "").strip()
                                info_file = str(info_obj.get("file") or "").strip()
                                info_base64 = str(info_obj.get("base64") or "").strip()
                                if info_obj.get("file_name"):
                                    display_name = (
                                        str(info_obj.get("file_name")).strip()
                                        or display_name
                                    )
                        elif raw_source and resolve_image_url is not None:
                            try:
                                # NapCat file id 需经 get_image 解析为可下载 URL
                                resolved = await resolve_image_url(raw_source)
                            except Exception as exc:
                                logger.debug(
                                    "[AttachmentRegistry] image index=%d stage=get_image status=failed error_type=%s",
                                    index,
                                    type(exc).__name__,
                                )
                                resolved = None
                            if resolved:
                                resolved_text = str(resolved).strip()
                                if is_http_url(resolved_text):
                                    info_url = resolved_text
                                elif is_localish_path(resolved_text):
                                    info_file = resolved_text

                        url_candidates: dict[str, str] = {}
                        for candidate_source, candidate in (
                            ("get_image_url", info_url),
                            ("message_url", segment_url),
                            ("get_image_file_url", info_file),
                            ("message_file_url", raw_source),
                        ):
                            if is_http_url(candidate):
                                url_candidates.setdefault(candidate, candidate_source)

                        local_candidates: list[str] = []
                        for candidate in (info_file, raw_source):
                            existing = _existing_local_file(candidate)
                            if existing and existing not in local_candidates:
                                local_candidates.append(existing)

                        unsafe_blocked = False
                        for candidate_url, candidate_source in url_candidates.items():
                            try:
                                record = await registry.register_remote_url(
                                    scope_key,
                                    candidate_url,
                                    kind="image",
                                    display_name=display_name,
                                    source_kind="remote_image",
                                    source_ref=raw_source or candidate_url,
                                    segment_data=seg_data,
                                )
                                ref = record.prompt_ref()
                                image_source = candidate_source
                                break
                            except UnsafeAttachmentURL:
                                logger.warning(
                                    "[AttachmentRegistry] image index=%d stage=%s status=policy_rejected",
                                    index,
                                    candidate_source,
                                )
                                unsafe_blocked = True
                                break
                            except (
                                httpx.HTTPError,
                                aiohttp.ClientError,
                                socket.gaierror,
                                TimeoutError,
                                ValueError,
                            ) as exc:
                                status = (
                                    exc.response.status_code
                                    if isinstance(exc, httpx.HTTPStatusError)
                                    else None
                                )
                                logger.debug(
                                    "[AttachmentRegistry] image index=%d stage=%s status=failed error_type=%s http_status=%s",
                                    index,
                                    candidate_source,
                                    type(exc).__name__,
                                    status,
                                )

                        if ref is None and not unsafe_blocked:
                            for local_path in local_candidates:
                                try:
                                    record = await registry.register_local_file(
                                        scope_key,
                                        local_path,
                                        kind="image",
                                        display_name=display_name,
                                        source_kind="local_image",
                                        source_ref=raw_source or local_path,
                                        segment_data=seg_data,
                                    )
                                    ref = record.prompt_ref()
                                    image_source = "local"
                                    break
                                except FileNotFoundError:
                                    continue

                        if (
                            ref is None
                            and not unsafe_blocked
                            and download_image_stream is not None
                            and raw_source
                            and not is_http_url(raw_source)
                        ):
                            max_bytes = _registry_max_bytes(registry)
                            stream_target = raw_source
                            ref = await _register_stream_attachment(
                                registry,
                                scope_key=scope_key,
                                kind="image",
                                display_name=display_name,
                                source_kind="stream_image",
                                source_ref=raw_source,
                                segment_data=seg_data,
                                max_bytes=max_bytes,
                                stream_fetch=lambda: download_image_stream(
                                    stream_target, max_bytes
                                ),
                            )
                            if ref is not None:
                                image_source = "stream"

                        if ref is None and not unsafe_blocked and info_base64:
                            payload_b64 = (
                                info_base64[len("base64://") :]
                                if info_base64.startswith("base64://")
                                else info_base64
                            ).strip()
                            if payload_b64:
                                decoded = base64.b64decode(payload_b64)
                                record = await registry.register_bytes(
                                    scope_key,
                                    decoded,
                                    kind="image",
                                    display_name=display_name,
                                    source_kind="base64_image",
                                    source_ref=raw_source or f"{prefix}segment:{index}",
                                    segment_data=seg_data,
                                )
                                ref = record.prompt_ref()
                                image_source = "get_image_base64"

                        if ref is None:
                            logger.debug(
                                "[AttachmentRegistry] image index=%d status=unavailable policy_rejected=%s http_candidates=%d has_segment_url=%s",
                                index,
                                unsafe_blocked,
                                len(url_candidates),
                                bool(segment_url),
                            )
                    if ref is not None:
                        logger.debug(
                            "[AttachmentRegistry] image index=%d status=registered source=%s",
                            index,
                            image_source,
                        )

                elif type_ == "mface":
                    mface_url = str(data.get("url") or "").strip()
                    if mface_url and is_http_url(mface_url):
                        emoji_id = str(data.get("emoji_id") or "").strip()
                        display_name = (
                            f"mface_{emoji_id}.gif"
                            if emoji_id
                            else display_name_from_source(
                                mface_url, f"mface_{index + 1}.gif"
                            )
                        )
                        seg_data = segment_data_from_onebot_data(
                            data,
                            exclude_keys={"url"},
                        )
                        seg_data.setdefault("sub_type", "1")
                        try:
                            record = await registry.register_remote_url(
                                scope_key,
                                mface_url,
                                kind="image",
                                display_name=display_name,
                                source_kind="mface_url",
                                source_ref=mface_url,
                                segment_data=seg_data,
                            )
                            ref = record.prompt_ref()
                        except UnsafeAttachmentURL:
                            logger.warning(
                                "[AttachmentRegistry] mface index=%d status=policy_rejected",
                                index,
                            )
                        except (
                            httpx.HTTPError,
                            aiohttp.ClientError,
                            socket.gaierror,
                            TimeoutError,
                            ValueError,
                        ) as exc:
                            logger.debug(
                                "[AttachmentRegistry] mface index=%d status=failed error_type=%s",
                                index,
                                type(exc).__name__,
                            )

                elif type_ == "file":
                    file_id = str(data.get("id", "") or "").strip()
                    seg_file_id = str(data.get("file_id", "") or "").strip()
                    seg_file = str(data.get("file") or "").strip()
                    raw_source = str(data.get("file") or data.get("url") or "").strip()
                    seg_data = segment_data_from_onebot_data(
                        data,
                        exclude_keys={"file", "url"},
                    )
                    local_file_path: Path | None = None
                    if file_id:
                        local_file_path = _resolve_webui_file_id(file_id)
                    elif is_localish_path(raw_source):
                        local_file_path = Path(
                            file_uri_path_text(raw_source)
                            if raw_source.startswith("file://")
                            else raw_source
                        )
                    display_name = (
                        str(data.get("name", "") or "").strip()
                        or (local_file_path.name if local_file_path is not None else "")
                        or display_name_from_source(raw_source, f"file_{index + 1}.bin")
                    )
                    if local_file_path is not None and local_file_path.is_file():
                        record = await registry.register_local_file(
                            scope_key,
                            local_file_path,
                            kind="file",
                            display_name=display_name,
                            source_kind="webui_file" if file_id else "local_file",
                            source_ref=file_id or raw_source or str(local_file_path),
                            segment_data=seg_data,
                        )
                        ref = record.prompt_ref()
                    elif is_http_url(raw_source):
                        record = await registry.register_remote_url(
                            scope_key,
                            raw_source,
                            kind="file",
                            display_name=display_name,
                            source_kind="remote_file",
                            source_ref=file_id or raw_source,
                            segment_data=seg_data,
                        )
                        ref = record.prompt_ref()
                    elif (
                        resolve_file_info is not None
                        or download_file_stream is not None
                    ) and (seg_file or seg_file_id):
                        max_bytes = _registry_max_bytes(registry)
                        declared_size = _coerce_positive_int(data.get("file_size"))
                        if (
                            max_bytes > 0
                            and declared_size is not None
                            and declared_size > max_bytes
                        ):
                            logger.debug(
                                "[AttachmentRegistry] skip auto file fetch above max_bytes: file=%s size=%s limit=%s",
                                seg_file or seg_file_id,
                                declared_size,
                                max_bytes,
                            )
                        else:
                            file_info: Mapping[str, Any] | None = None
                            if resolve_file_info is not None:
                                try:
                                    file_info = await resolve_file_info(
                                        seg_file, seg_file_id
                                    )
                                except Exception as exc:
                                    logger.debug(
                                        "[AttachmentRegistry] file resolver failed: file=%s file_id=%s err=%s",
                                        seg_file,
                                        seg_file_id,
                                        exc,
                                    )
                            file_unsafe = False
                            info_base64 = ""
                            if isinstance(file_info, Mapping):
                                info_url = str(file_info.get("url") or "").strip()
                                info_file = str(file_info.get("file") or "").strip()
                                info_base64 = str(file_info.get("base64") or "").strip()
                                info_name = str(
                                    file_info.get("file_name") or ""
                                ).strip()
                                if info_name:
                                    display_name = info_name

                                if is_http_url(info_url):
                                    try:
                                        record = await registry.register_remote_url(
                                            scope_key,
                                            info_url,
                                            kind="file",
                                            display_name=display_name,
                                            source_kind="remote_file",
                                            source_ref=seg_file_id
                                            or seg_file
                                            or info_url,
                                            segment_data=seg_data,
                                        )
                                        ref = record.prompt_ref()
                                    except UnsafeAttachmentURL:
                                        file_unsafe = True
                                    except (
                                        httpx.HTTPError,
                                        TimeoutError,
                                        ValueError,
                                    ) as exc:
                                        logger.debug(
                                            "[AttachmentRegistry] file remote download failed, trying local path: err=%s",
                                            exc,
                                        )

                                if ref is None and not file_unsafe and info_file:
                                    existing_file = _existing_local_file(info_file)
                                    if existing_file is not None:
                                        actual_size = Path(existing_file).stat().st_size
                                        if max_bytes == 0 or actual_size <= max_bytes:
                                            record = await registry.register_local_file(
                                                scope_key,
                                                existing_file,
                                                kind="file",
                                                display_name=display_name,
                                                source_kind="local_file",
                                                source_ref=seg_file_id
                                                or seg_file
                                                or existing_file,
                                                segment_data=seg_data,
                                            )
                                            ref = record.prompt_ref()

                            if (
                                ref is None
                                and not file_unsafe
                                and download_file_stream is not None
                            ):
                                stream_file_key = seg_file
                                stream_id_key = seg_file_id
                                ref = await _register_stream_attachment(
                                    registry,
                                    scope_key=scope_key,
                                    kind="file",
                                    display_name=display_name,
                                    source_kind="stream_file",
                                    source_ref=seg_file_id or seg_file,
                                    segment_data=seg_data,
                                    max_bytes=max_bytes,
                                    stream_fetch=lambda: download_file_stream(
                                        stream_file_key, stream_id_key, max_bytes
                                    ),
                                )

                            if ref is None and not file_unsafe and info_base64:
                                payload_b64 = (
                                    info_base64[len("base64://") :]
                                    if info_base64.startswith("base64://")
                                    else info_base64
                                ).strip()
                                if payload_b64:
                                    decoded = base64.b64decode(payload_b64)
                                    if max_bytes == 0 or len(decoded) <= max_bytes:
                                        record = await registry.register_bytes(
                                            scope_key,
                                            decoded,
                                            kind="file",
                                            display_name=display_name,
                                            source_kind="base64_file",
                                            source_ref=seg_file_id or seg_file,
                                            segment_data=seg_data,
                                        )
                                        ref = record.prompt_ref()

                elif type_ == "forward":
                    # 合并转发递归展开，深度上限防止无限嵌套
                    forward_id = _extract_forward_id(data)
                    forward_nodes: Sequence[Mapping[str, Any]] = []
                    if register_forward_refs and depth == 0 and forward_id:
                        register_forward = getattr(
                            registry,
                            "register_forward_reference",
                            None,
                        )
                        if callable(register_forward):
                            record = await register_forward(
                                scope_key,
                                forward_id,
                                display_name=f"合并转发 {forward_id}",
                                source_kind="onebot_forward",
                                segment_data=segment_data_from_onebot_data(data),
                            )
                            ref = record.prompt_ref()

                    should_fetch_forward = (
                        get_forward_messages is not None
                        and forward_id
                        and forward_id not in visited_forward_ids
                        and (
                            should_snapshot_forward_messages
                            or (
                                expand_forward_attachments
                                and depth < _FORWARD_ATTACHMENT_MAX_DEPTH
                            )
                        )
                    )
                    if should_fetch_forward:
                        assert get_forward_messages is not None
                        visited_forward_ids.add(forward_id)
                        if should_snapshot_forward_messages:
                            try:
                                await snapshot_forward_tree(
                                    scope_key=scope_key,
                                    forward_id=forward_id,
                                    get_forward_messages=get_forward_messages,
                                )
                            except Exception:
                                logger.debug(
                                    "[AttachmentRegistry] forward snapshot failed: id=%s",
                                    forward_id,
                                    exc_info=True,
                                )
                            forward_nodes = await load_forward_snapshot(
                                scope_key=scope_key,
                                forward_id=forward_id,
                            )
                            if not forward_nodes:
                                forward_nodes = await _fetch_forward_nodes(forward_id)
                        else:
                            forward_nodes = await _fetch_forward_nodes(forward_id)

                    if (
                        expand_forward_attachments
                        and get_forward_messages is not None
                        and depth < _FORWARD_ATTACHMENT_MAX_DEPTH
                        and forward_id
                    ):
                        if not forward_nodes:
                            if forward_id not in visited_forward_ids:
                                visited_forward_ids.add(forward_id)
                                forward_nodes = await _fetch_forward_nodes(forward_id)
                        if not forward_nodes:
                            continue
                        for node_index, node in enumerate(forward_nodes):
                            raw_message = extract_forward_node_fields(node)[
                                "raw_content"
                            ]
                            nested_segments = normalize_message_segments(raw_message)
                            if not nested_segments:
                                continue
                            await _collect_from_segments(
                                nested_segments,
                                depth=depth + 1,
                                prefix=f"{prefix}forward:{forward_id}:{node_index}:",
                            )
            except (
                binascii.Error,
                ValueError,
                FileNotFoundError,
                httpx.HTTPError,
            ) as exc:
                logger.warning(
                    "[AttachmentRegistry] segment registration skipped: type=%s index=%s err=%s",
                    type_,
                    index,
                    exc,
                )
            except Exception as exc:
                logger.exception(
                    "[AttachmentRegistry] unexpected segment registration failure: type=%s index=%s err=%s",
                    type_,
                    index,
                    exc,
                )

            if ref is not None:
                if str(ref.get("media_type") or "") == "forward":
                    forward_refs.append(ref)
                else:
                    attachments.append(ref)
            if depth == 0:
                normalized_parts.append(segment_text(type_, data, ref))

    await _collect_from_segments(segments, depth=0, prefix="")

    return RegisteredMessageAttachments(
        attachments=attachments,
        normalized_text="".join(normalized_parts).strip(),
        forward_refs=forward_refs,
    )
