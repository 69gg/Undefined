import asyncio
import logging
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, Protocol, cast

import aiofiles
import httpx

from Undefined.skills.http_config import build_httpx_client_kwargs

logger = logging.getLogger(__name__)

SIZE_LIMITS = {
    "text": 10 * 1024 * 1024,
    "code": 5 * 1024 * 1024,
    "pdf": 50 * 1024 * 1024,
    "docx": 20 * 1024 * 1024,
    "pptx": 20 * 1024 * 1024,
    "xlsx": 10 * 1024 * 1024,
    "image": 10 * 1024 * 1024,
    "audio": 50 * 1024 * 1024,
    "video": 100 * 1024 * 1024,
    "archive": 100 * 1024 * 1024,
}

DEFAULT_SIZE_LIMIT = 100 * 1024 * 1024
_MAX_PATH_SOURCE_LENGTH = 4096


class WriteBytesFn(Protocol):
    async def __call__(
        self, file_path: str | Path, content: bytes, use_lock: bool = True
    ) -> None: ...


def _safe_download_filename(
    *,
    preferred_name: str,
    fallback_name: str = "",
    fallback_prefix: str,
    task_uuid: str,
) -> str:
    name = str(preferred_name or "").strip()
    suffix = _safe_suffix(name) or _safe_suffix(str(fallback_name or "").strip())
    if suffix:
        return f"{fallback_prefix}_{task_uuid}{suffix}"
    return f"{fallback_prefix}_{task_uuid}"


def _safe_suffix(name: str) -> str:
    if not name or len(name) > 255:
        return ""
    basename = name.replace("\\", "/").rsplit("/", 1)[-1].split("?", 1)[0]
    basename = basename.split("#", 1)[0]
    suffixes = Path(basename).suffixes[-2:]
    suffix = "".join(suffixes).lower()
    if len(suffix) > 16:
        suffix = Path(suffix).suffix.lower()
    if not suffix or len(suffix) > 16:
        return ""
    if any(ch not in ".abcdefghijklmnopqrstuvwxyz0123456789_-" for ch in suffix):
        return ""
    return suffix


def _download_prefix(record: Any | None = None) -> str:
    if record is None:
        return "file"
    kind = str(getattr(record, "media_type", "") or getattr(record, "kind", ""))
    return "image" if kind.strip().lower() == "image" else "file"


def _is_http_url(value: str) -> bool:
    return value.startswith("http://") or value.startswith("https://")


def _is_file_uri(value: str) -> bool:
    return value.startswith("file://")


def _can_treat_as_local_path(value: str) -> bool:
    if not value or len(value) > _MAX_PATH_SOURCE_LENGTH:
        return False
    lowered = value.lower()
    if lowered.startswith(("base64://", "data:")):
        return False
    if "://" in value and not _is_file_uri(value):
        return False
    return True


async def _copy_file_to_temp(
    source: Path,
    target: Path,
    write_bytes_fn: WriteBytesFn,
) -> None:
    async with aiofiles.open(source, "rb") as src:
        content = await src.read()
    await write_bytes_fn(target, content, use_lock=False)


async def execute(args: Dict[str, Any], context: Dict[str, Any]) -> str:
    """下载指定文件到临时缓存目录

    参数:
        args: 包含 file_source (URL 或 file_id) 和可选 max_size_mb
        context: 包含回调函数的上下文

    返回:
        下载后的本地磁盘路径或错误信息
    """
    file_source: str = args.get("file_source", "")
    max_size_mb: float = args.get("max_size_mb", 100)

    if not file_source:
        return "错误：文件源不能为空"

    task_uuid: str = uuid.uuid4().hex[:16]

    download_cache_dir_raw = context.get("download_cache_dir")
    ensure_dir_fn = context.get("ensure_dir_fn")
    if download_cache_dir_raw is None or not callable(ensure_dir_fn):
        return "错误：download_file 缺少下载缓存目录上下文依赖"
    write_bytes_fn = context.get("write_bytes_fn")
    if not callable(write_bytes_fn):
        return "错误：download_file 缺少原子文件写入上下文依赖"
    write_bytes = cast(WriteBytesFn, write_bytes_fn)

    download_cache_dir = Path(download_cache_dir_raw)
    temp_dir: Path = cast(Callable[[Path], Path], ensure_dir_fn)(
        download_cache_dir / task_uuid
    )

    attachment_registry = context.get("attachment_registry")
    scope_key = str(context.get("scope_key") or "").strip() or None
    if scope_key is None:
        get_scope_from_context = context.get("get_scope_from_context")
        if callable(get_scope_from_context):
            scope_key_raw = get_scope_from_context(context)
            scope_key = str(scope_key_raw or "").strip() or None
    if attachment_registry and scope_key:
        try:
            load = getattr(attachment_registry, "load", None)
            if load is not None:
                await load()
            resolve_async = getattr(attachment_registry, "resolve_async", None)
            if resolve_async is not None:
                record = await resolve_async(file_source, scope_key)
            else:
                record = attachment_registry.resolve(file_source, scope_key)
        except Exception:
            logger.exception("附件 UID 解析失败: %s", file_source)
            record = None
        if record is not None:
            return await _download_from_attachment_record(
                record,
                registry=attachment_registry,
                temp_dir=temp_dir,
                max_size_mb=max_size_mb,
                task_uuid=task_uuid,
                write_bytes_fn=write_bytes,
            )

    is_url: bool = _is_http_url(file_source)

    if is_url:
        return await _download_from_url(
            file_source,
            temp_dir,
            max_size_mb,
            task_uuid,
            write_bytes,
        )
    else:
        return await _download_from_file_id(
            file_source,
            temp_dir,
            context,
            task_uuid,
            write_bytes,
            max_size_mb=max_size_mb,
        )


async def _download_from_url(
    url: str,
    temp_dir: Path,
    max_size_mb: float,
    task_uuid: str,
    write_bytes_fn: WriteBytesFn,
) -> str:
    """从 Web URL 进行下载，包含大小预检"""
    max_size_bytes: int = int(max_size_mb * 1024 * 1024)

    client_kwargs = build_httpx_client_kwargs(
        url,
        proxy_scope="messages",
        timeout=60.0,
    )
    async with httpx.AsyncClient(**client_kwargs) as client:
        try:
            logger.info(f"正在获取文件大小: {url}")
            head_response = await client.head(url, timeout=30.0)
            content_length = head_response.headers.get("content-length")

            if content_length is None:
                return "错误：无法获取文件大小，拒绝下载"

            file_size = int(content_length)
            if file_size > max_size_bytes:
                return f"错误：文件大小 ({file_size / 1024 / 1024:.2f}MB) 超过限制 ({max_size_mb}MB)"

            logger.info(f"文件大小: {file_size / 1024 / 1024:.2f}MB，允许下载")

            logger.info("正在下载文件...")
            response = await client.get(url, timeout=120.0)
            response.raise_for_status()

            filename = _safe_download_filename(
                preferred_name=_extract_filename_from_url(url),
                fallback_prefix="file",
                task_uuid=task_uuid,
            )
            file_path = temp_dir / filename
            await write_bytes_fn(file_path, response.content, use_lock=False)

            logger.info(f"文件已保存到: {file_path}")
            return str(file_path)

        except httpx.TimeoutException:
            return "错误：下载超时"
        except httpx.HTTPStatusError as e:
            return f"错误：HTTP 错误 {e.response.status_code}"
        except Exception as e:
            logger.exception(f"下载失败: {e}")
            return "错误：下载失败"


async def _copy_local_file_to_temp(
    local_ref: str,
    temp_dir: Path,
    task_uuid: str,
    write_bytes_fn: WriteBytesFn,
) -> str | None:
    if not _can_treat_as_local_path(local_ref):
        return None
    local_path = Path(local_ref[7:] if _is_file_uri(local_ref) else local_ref)
    if not local_path.is_file():
        return None
    async with aiofiles.open(local_path, "rb") as f:
        content = await f.read()
    filename = _safe_download_filename(
        preferred_name=local_path.name,
        fallback_prefix="file",
        task_uuid=task_uuid,
    )
    file_path = temp_dir / filename
    await write_bytes_fn(file_path, content, use_lock=False)
    logger.info(f"本地文件已复制到: {file_path}")
    return str(file_path)


async def _stream_file_id_to_temp(
    file_id: str,
    temp_dir: Path,
    task_uuid: str,
    write_bytes_fn: WriteBytesFn,
    stream_fns: list[Any],
    max_bytes: int,
) -> str | None:
    for stream_fn in stream_fns:
        if not callable(stream_fn):
            continue
        tmp_path: Path | None = None
        try:
            fetched = await stream_fn(file_id, max_bytes=max_bytes)
            if not fetched:
                continue
            tmp_path, meta = fetched
            if not isinstance(tmp_path, Path) or not tmp_path.is_file():
                continue
            async with aiofiles.open(tmp_path, "rb") as f:
                content = await f.read()
            meta_name = (
                str(meta.get("file_name") or "").strip()
                if isinstance(meta, dict)
                else ""
            )
            filename = _safe_download_filename(
                preferred_name=meta_name or file_id,
                fallback_name=file_id,
                fallback_prefix="file",
                task_uuid=task_uuid,
            )
            file_path = temp_dir / filename
            await write_bytes_fn(file_path, content, use_lock=False)
            logger.info(f"流式下载文件已保存到: {file_path}")
            return str(file_path)
        except Exception:
            logger.debug("流式回退下载失败: file_id=%s", file_id, exc_info=True)
        finally:
            if isinstance(tmp_path, Path):
                tmp_path.unlink(missing_ok=True)
    return None


async def _download_from_file_id(
    file_id: str,
    temp_dir: Path,
    context: Dict[str, Any],
    task_uuid: str,
    write_bytes_fn: WriteBytesFn,
    *,
    max_size_mb: float = 100.0,
) -> str:
    """从 OneBot file_id 进行下载或解析（支持 URL 失败时回退本地 file 或流式下载）"""
    onebot_client = context.get("onebot_client")
    get_image_info = (
        getattr(onebot_client, "get_image_info", None)
        if onebot_client is not None
        else None
    )
    stream_image_fn = (
        getattr(onebot_client, "download_file_image_stream", None)
        if onebot_client is not None
        else None
    )
    stream_file_fn = (
        getattr(onebot_client, "download_file_stream", None)
        if onebot_client is not None
        else None
    )
    stream_fns = [fn for fn in (stream_image_fn, stream_file_fn) if callable(fn)]
    get_image_url_callback = context.get("get_image_url_callback")
    if not callable(get_image_info) and not stream_fns and not get_image_url_callback:
        return "错误：file_id 模式需要 get_image_url_callback"
    max_bytes = max(0, int(max_size_mb * 1024 * 1024))

    try:
        logger.info(f"正在解析 file_id: {file_id}")
        url = ""
        fallback_local = ""
        if callable(get_image_info):
            info = await get_image_info(file_id)
            if isinstance(info, dict):
                url = str(info.get("url") or "").strip()
                fallback_local = str(info.get("file") or "").strip()
        elif get_image_url_callback:
            resolved = await get_image_url_callback(file_id)
            url = str(resolved or "").strip()

        if not url and not fallback_local:
            streamed = await _stream_file_id_to_temp(
                file_id, temp_dir, task_uuid, write_bytes_fn, stream_fns, max_bytes
            )
            if streamed is not None:
                return streamed
            return f"错误：无法将 file_id {file_id} 解析为 URL"

        logger.info(f"获取到 URL: {url or fallback_local}")

        if _is_http_url(url):
            client_kwargs = build_httpx_client_kwargs(
                url,
                proxy_scope="messages",
                timeout=120.0,
                config=context.get("runtime_config"),
            )
            try:
                async with httpx.AsyncClient(**client_kwargs) as client:
                    response = await client.get(url, timeout=120.0)
                    response.raise_for_status()
                filename = _safe_download_filename(
                    preferred_name=file_id,
                    fallback_prefix="file",
                    task_uuid=task_uuid,
                )
                file_path = temp_dir / filename
                await write_bytes_fn(file_path, response.content, use_lock=False)
                logger.info(f"文件已保存到: {file_path}")
                return str(file_path)
            except Exception as http_exc:
                if fallback_local:
                    copied = await _copy_local_file_to_temp(
                        fallback_local, temp_dir, task_uuid, write_bytes_fn
                    )
                    if copied is not None:
                        return copied
                streamed = await _stream_file_id_to_temp(
                    file_id,
                    temp_dir,
                    task_uuid,
                    write_bytes_fn,
                    stream_fns,
                    max_bytes,
                )
                if streamed is not None:
                    return streamed
                raise http_exc

        local_source = url or fallback_local
        if _can_treat_as_local_path(local_source):
            local_path = Path(
                local_source[7:] if _is_file_uri(local_source) else local_source
            )
            if local_path.exists():
                copied = await _copy_local_file_to_temp(
                    local_source, temp_dir, task_uuid, write_bytes_fn
                )
                if copied is not None:
                    return copied
        streamed = await _stream_file_id_to_temp(
            file_id, temp_dir, task_uuid, write_bytes_fn, stream_fns, max_bytes
        )
        if streamed is not None:
            return streamed
        if not _can_treat_as_local_path(local_source):
            return "错误：解析结果不是可访问的本地文件路径或 HTTP URL"
        return f"错误：本地文件不存在: {local_source}"

    except Exception as e:
        logger.exception(f"下载失败（file_id 模式）: {e}")
        return "错误：下载失败，请检查 file_id 或网络状态"


def _extract_filename_from_url(url: str) -> str:
    if "?" in url:
        url = url.split("?")[0]
    filename = url.split("/")[-1]
    return filename


async def _download_from_attachment_record(
    record: Any,
    *,
    registry: Any,
    temp_dir: Path,
    max_size_mb: float,
    task_uuid: str,
    write_bytes_fn: WriteBytesFn,
) -> str:
    max_size_bytes: int = int(max_size_mb * 1024 * 1024)
    try:
        ensure_local_file = getattr(registry, "ensure_local_file", None)
        if ensure_local_file is not None:
            record = await ensure_local_file(record)

        source_ref = str(getattr(record, "source_ref", "") or "").strip()
        local_path_raw = str(getattr(record, "local_path", "") or "").strip()
        if not _can_treat_as_local_path(local_path_raw):
            if _is_http_url(source_ref):
                return await _download_from_url(
                    source_ref,
                    temp_dir,
                    max_size_mb,
                    task_uuid,
                    write_bytes_fn,
                )
            return f"错误：无法从附件 UID {getattr(record, 'uid', '')} 解析到可下载文件"

        local_path = Path(
            local_path_raw[7:] if _is_file_uri(local_path_raw) else local_path_raw
        )
        if not await asyncio.to_thread(local_path.is_file):
            if _is_http_url(source_ref):
                return await _download_from_url(
                    source_ref,
                    temp_dir,
                    max_size_mb,
                    task_uuid,
                    write_bytes_fn,
                )
            return f"错误：附件 UID 本地文件不存在：{getattr(record, 'uid', '')}"

        size = await asyncio.to_thread(lambda: local_path.stat().st_size)
        if size > max_size_bytes:
            return (
                f"错误：文件大小 ({size / 1024 / 1024:.2f}MB) "
                f"超过限制 ({max_size_mb}MB)"
            )

        display_name = str(getattr(record, "display_name", "") or "").strip()
        filename = _safe_download_filename(
            preferred_name=display_name,
            fallback_name=local_path.name,
            fallback_prefix=_download_prefix(record),
            task_uuid=task_uuid,
        )
        target = temp_dir / filename
        await _copy_file_to_temp(
            local_path,
            target,
            write_bytes_fn,
        )
        logger.info("附件 UID 已通过注册表复制到: %s", target)
        return str(target)
    except OSError as exc:
        logger.warning(
            "附件 UID 本地化复制失败 uid=%s err=%s",
            getattr(record, "uid", ""),
            exc,
        )
        return "错误：附件文件读取失败"
    except Exception:
        logger.exception("附件 UID 本地化失败 uid=%s", getattr(record, "uid", ""))
        return "错误：附件 UID 本地化失败"
