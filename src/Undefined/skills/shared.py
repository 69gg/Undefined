"""Skills 内部共享助手。

`skills/` 下的 handler 允许依赖本模块（以及同目录的相对导入），用于收敛那些
在每个工具里各写一份的小函数。跨 `skills/` 的公共能力应优先放到这里，而不是
在多个 handler 间复制实现。
"""

from __future__ import annotations

from collections.abc import Coroutine
import asyncio
import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from jmcpy import Genre, SearchTarget, SortBy, SubGenre, TimeRange

    from Undefined.jm.searcher import JmListingMode

_ResultT = TypeVar("_ResultT")


async def run_cancellation_safe(operation: Coroutine[Any, Any, _ResultT]) -> _ResultT:
    """复用公共 IO 的取消保护，等待临界区结束后再传播取消。"""
    from Undefined.utils.io import run_cancellation_safe as run_io_cancellation_safe

    return await run_io_cancellation_safe(operation)


def download_cache_root(context: dict[str, Any]) -> Path:
    """取得执行上下文的下载缓存根目录。"""
    from Undefined.utils.paths import DOWNLOAD_CACHE_DIR

    return Path(context.get("download_cache_dir") or DOWNLOAD_CACHE_DIR).resolve()


def resolve_download_cache_path(path: Path, context: dict[str, Any]) -> Path:
    """解析缓存内路径，拒绝缓存根本身和通过符号链接逃逸的路径。"""
    root = download_cache_root(context)
    resolved = path.resolve()
    if resolved == root or not resolved.is_relative_to(root):
        raise ValueError("路径必须位于下载缓存目录内，且不能是缓存根目录")
    return resolved


async def delete_download_cache_directory(path: Path) -> None:
    """通过公共异步 IO 清理已验证的下载缓存子目录。"""
    from Undefined.utils.io import delete_tree

    await delete_tree(path)


def private_access_error(
    runtime_config: Any,
    target_id: int,
    *,
    prefix: str = "发送失败：",
    access_note: str = "，已被访问控制拦截",
) -> str:
    """按访问控制拒绝原因生成统一的用户可见说明。

    读取 `runtime_config.private_access_denied_reason(target_id)`：
    - `blacklist` 表示命中 `access.blocked_private_ids`；
    - 其余情况（含 `allowlist` / 未配置）统一提示不在允许列表内。

    `prefix` / `access_note` 用于保留各工具调用点的原有文案差异
    （如表情反应没有"发送失败"语义、文件类工具不带拦截说明）。
    """
    reason_getter = getattr(runtime_config, "private_access_denied_reason", None)
    reason = reason_getter(target_id) if callable(reason_getter) else None
    if reason == "blacklist":
        return (
            f"{prefix}目标用户 {target_id} 在黑名单内"
            f"（access.blocked_private_ids）{access_note}"
        )
    return (
        f"{prefix}目标用户 {target_id} 不在允许列表内"
        f"（access.allowed_private_ids）{access_note}"
    )


def parse_positive_int(
    value: Any,
    field_name: str,
) -> tuple[int | None, str | None]:
    """解析可选正整数字段，返回 `(值, 错误说明)`。

    `None` 表示未提供（返回 `(None, None)`）；非法值返回 `(None, 错误说明)`。
    """
    if value is None:
        return None, None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None, f"{field_name} 必须是整数"
    if parsed <= 0:
        return None, f"{field_name} 必须是正整数"
    return parsed, None


def jm_normalize_book_id(value: str) -> str | None:
    """把车号 / ``JM<数字>`` / 禁漫链接归一化成纯数字车号（失败返回 `None`）。"""
    from Undefined.jm.parser import normalize_jm_id

    return normalize_jm_id(value)


def jm_scope_key(context: dict[str, Any]) -> str:
    """当前会话的附件作用域：优先取上下文里已解析的 ``scope_key``。"""
    scope_key = str(context.get("scope_key") or "").strip()
    if scope_key:
        return scope_key
    from Undefined.attachments import scope_from_context

    return scope_from_context(context) or ""


async def jm_book_info_text(book_id: str, *, config: Any) -> str:
    """只取本子详情（不下载），返回可直接给用户/模型的文本。"""
    from Undefined.jm.downloader import fetch_book
    from Undefined.jm.sender import format_jm_book_info

    return format_jm_book_info(await fetch_book(book_id, config=config))


async def jm_search_text(
    query: str,
    *,
    config: Any,
    mode: JmListingMode,
    page: int,
    limit: int,
    target: SearchTarget,
    sort: SortBy,
    time_range: TimeRange,
    genre: Genre,
    sub_genre: SubGenre | None,
) -> str:
    """查询禁漫本子列表（搜索 / 浏览 / 排行），返回可直接给用户/模型的文本。"""
    from Undefined.jm.searcher import describe_query, fetch_listing, format_listing

    listing = await fetch_listing(
        config=config,
        mode=mode,
        query=query,
        page=page,
        target=target,
        sort=sort,
        time_range=time_range,
        genre=genre,
        sub_genre=sub_genre,
    )
    heading = describe_query(
        mode=mode,
        query=query,
        target=target,
        sort=sort,
        time_range=time_range,
        genre=genre,
        sub_genre=sub_genre,
    )
    return format_listing(listing, heading=heading, limit=limit)


async def jm_book_attachment_text(
    book_id: str,
    *,
    registry: Any,
    scope_key: str,
    config: Any,
) -> str:
    """下载整本并注册为未加密 PDF 附件 UID，返回概要文本。"""
    from Undefined.jm.sender import fetch_jm_book_attachment

    return await fetch_jm_book_attachment(
        book_id=book_id,
        attachment_registry=registry,
        scope_key=scope_key,
        config=config,
    )


async def jm_send_book(
    book_id: str,
    *,
    sender: Any,
    target_type: str,
    target_id: int,
    config: Any,
) -> str:
    """下载整本，发送「信息 / 密码」合并转发并单独发送「一章一份加密 PDF」的 zip。"""
    from Undefined.jm.sender import send_jm_book as _send_jm_book

    return await _send_jm_book(
        book_id,
        sender=sender,
        target_type=target_type,  # type: ignore[arg-type]
        target_id=target_id,
        config=config,
    )


def resolve_attachment_scope_key(context: dict[str, Any]) -> str:
    """解析当前会话的附件作用域键。"""
    scope_key = str(context.get("scope_key") or "").strip()
    if scope_key:
        return scope_key
    from Undefined.attachments import scope_from_context

    return str(scope_from_context(context) or "").strip()


async def resolve_attachment_local_bytes(
    context: dict[str, Any],
    uid: str,
    *,
    max_bytes: int,
) -> tuple[bytes | None, str | None]:
    """按附件 UID 读取本地文件字节，并执行大小校验。"""
    cleaned_uid = str(uid or "").strip()
    if not cleaned_uid:
        return None, "附件 UID 不能为空"

    registry = context.get("attachment_registry")
    if registry is None:
        return None, f"无法解析附件 {cleaned_uid}：缺少 attachment_registry"

    scope_key = resolve_attachment_scope_key(context)
    if not scope_key:
        return None, f"无法解析附件 {cleaned_uid}：缺少会话作用域"

    try:
        load_fn = getattr(registry, "load", None)
        if callable(load_fn):
            await load_fn()
        resolve_async = getattr(registry, "resolve_async", None)
        if callable(resolve_async):
            record = await resolve_async(cleaned_uid, scope_key)
        else:
            record = registry.resolve(cleaned_uid, scope_key)
        if record is None:
            return None, f"当前会话中未找到附件：{cleaned_uid}"

        ensure_local_file = getattr(registry, "ensure_local_file", None)
        if callable(ensure_local_file):
            local_path = await ensure_local_file(record)
        else:
            raw_path = getattr(record, "local_path", None)
            local_path = Path(raw_path) if raw_path else None
        if local_path is None or not Path(local_path).is_file():
            return None, f"附件本地文件不可用：{cleaned_uid}"

        path_obj = Path(local_path)
        size = await asyncio.to_thread(lambda: path_obj.stat().st_size)
        if size <= 0:
            return None, f"附件文件为空：{cleaned_uid}"
        if size > max_bytes:
            max_mb = max_bytes // (1024 * 1024)
            return None, f"附件 {cleaned_uid} 大小超过限制（上限 {max_mb} MiB）"
        data = await asyncio.to_thread(path_obj.read_bytes)
        return data, None
    except Exception as exc:
        logger.warning("读取附件失败: uid=%s err=%s", cleaned_uid, exc)
        return None, f"读取附件 {cleaned_uid} 失败：{exc}"


async def register_remote_image_attachment(
    context: dict[str, Any],
    url: str,
    *,
    display_name: str,
    source_kind: str = "deepseek_image_search",
) -> str | None:
    """将远程图片 URL 注册为当前会话的附件，成功返回 uid，失败返回 None。"""
    cleaned_url = str(url or "").strip()
    if not cleaned_url:
        return None

    registry = context.get("attachment_registry")
    if registry is None:
        return None

    scope_key = resolve_attachment_scope_key(context)
    if not scope_key:
        return None

    register_fn = getattr(registry, "register_remote_url", None)
    if not callable(register_fn):
        return None

    try:
        record = await register_fn(
            scope_key,
            cleaned_url,
            kind="image",
            display_name=display_name or "search_image.jpg",
            source_kind=source_kind,
            source_ref=cleaned_url,
        )
        uid = str(getattr(record, "uid", "") or "").strip()
        return uid or None
    except Exception as exc:
        logger.warning("注册搜索图片附件失败: url=%s err=%s", cleaned_url, exc)
        return None


__all__ = [
    "delete_download_cache_directory",
    "download_cache_root",
    "jm_book_attachment_text",
    "jm_book_info_text",
    "jm_normalize_book_id",
    "jm_scope_key",
    "jm_search_text",
    "jm_send_book",
    "parse_positive_int",
    "private_access_error",
    "register_remote_image_attachment",
    "resolve_attachment_local_bytes",
    "resolve_attachment_scope_key",
    "resolve_download_cache_path",
]
