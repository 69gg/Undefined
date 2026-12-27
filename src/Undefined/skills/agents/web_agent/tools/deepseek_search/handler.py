from __future__ import annotations

import asyncio
import base64
import json
import logging
from typing import Any
from urllib.parse import urlparse

import httpx

from Undefined.skills.http_client import request_with_retry
from Undefined.skills.http_config import build_url
from Undefined.skills.shared import (
    register_remote_image_attachment,
    resolve_attachment_local_bytes,
)

logger = logging.getLogger(__name__)

_VALID_SEARCH_TYPES: frozenset[str] = frozenset(
    {"text", "text_to_image", "image_to_image"}
)
_RETRY_STATUS_CODES: frozenset[int] = frozenset({408, 429})
_DEFAULT_COUNT: int = 10
_MIN_COUNT: int = 1
_MAX_COUNT: int = 50
_MAX_QUERY_CHARS: int = 10000
_MAX_URL_CHARS: int = 8192
_MAX_IMAGE_BYTES: int = 32 * 1024 * 1024
_MAX_CONTENT_CHARS: int = 4000
_MAX_AUTO_REGISTER_IMAGES: int = 5
_IMAGE_REGISTER_CONCURRENCY: int = 3


def _get_runtime_config(context: dict[str, Any]) -> Any | None:
    runtime_config = context.get("runtime_config")
    if runtime_config is not None:
        return runtime_config
    ai_client = context.get("ai_client")
    return getattr(ai_client, "runtime_config", None) if ai_client is not None else None


def _string_value(value: Any) -> str:
    return str(value or "").strip()


def _coerce_count(value: Any) -> int:
    if isinstance(value, bool):
        return _DEFAULT_COUNT
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return _DEFAULT_COUNT
    return max(_MIN_COUNT, min(_MAX_COUNT, parsed))


def _coerce_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off"}:
        return False
    return default


def _validate_http_url(url: str, *, field_name: str) -> str | None:
    if len(url) > _MAX_URL_CHARS:
        return f"{field_name} 长度不能超过 {_MAX_URL_CHARS} 个字符"
    parsed = urlparse(url)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.netloc
        or not parsed.hostname
    ):
        return f"{field_name} 必须是包含 host 的合法 HTTP/HTTPS URL"
    if parsed.username is not None or parsed.password is not None:
        return f"{field_name} 不能携带用户名或密码"
    return None


def _parse_image_region(raw: Any) -> tuple[dict[str, float] | None, str | None]:
    if raw is None:
        return None, None
    if not isinstance(raw, dict):
        return None, "image_region 必须是对象（包含 x_min/y_min/x_max/y_max）"

    defaults = {"x_min": 0.0, "y_min": 0.0, "x_max": 1.0, "y_max": 1.0}
    region: dict[str, float] = {}
    for key, default in defaults.items():
        val = raw.get(key, default)
        if isinstance(val, bool):
            return None, f"image_region.{key} 必须是 [0, 1] 范围内的数值"
        try:
            num = float(val)
        except (TypeError, ValueError):
            return None, f"image_region.{key} 必须是 [0, 1] 范围内的数值"
        if num < 0.0 or num > 1.0:
            return None, f"image_region.{key} 必须在 [0, 1] 范围内"
        region[key] = num

    if region["x_max"] <= region["x_min"] or region["y_max"] <= region["y_min"]:
        return None, "image_region 必须满足 x_max > x_min 且 y_max > y_min"
    return region, None


def _extract_error_message(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except Exception:
        return ""
    if not isinstance(payload, dict):
        return ""
    err = payload.get("error")
    if isinstance(err, dict):
        msg = err.get("message")
        if isinstance(msg, str) and msg.strip():
            return msg.strip()
    elif isinstance(err, str) and err.strip():
        return err.strip()
    msg = payload.get("message")
    return msg.strip() if isinstance(msg, str) and msg.strip() else ""


def _format_http_error(exc: httpx.HTTPStatusError) -> str:
    status_code = exc.response.status_code
    detail = _extract_error_message(exc.response)
    if status_code == 400:
        if "Content Exists Risk" in detail:
            return "DeepSeek 搜索被内容安全审核拦截（Content Exists Risk）"
        return (
            f"DeepSeek 搜索请求参数不合法：{detail}"
            if detail
            else "DeepSeek 搜索请求参数不合法"
        )
    if status_code == 401:
        return "DeepSeek 搜索认证失败，请检查 search.deepseek.api_key"
    if status_code == 402:
        return "DeepSeek 账号余额不足（HTTP 402），请先充值后重试"
    if status_code == 408:
        return "DeepSeek 搜索读取请求超时，请稍后重试"
    if status_code == 413:
        return "DeepSeek 搜索请求体超过大小限制（上限 48 MiB）"
    if status_code == 429:
        return "DeepSeek 搜索触发 QPS 限流，请稍后重试"
    if status_code == 503:
        return "DeepSeek 图片预处理服务繁忙（HTTP 503），请稍后重试"
    if status_code == 504:
        return "DeepSeek 搜索下游请求超时（HTTP 504），请稍后重试"
    return (
        f"DeepSeek 搜索失败（HTTP {status_code}）：{detail}"
        if detail
        else f"DeepSeek 搜索失败（HTTP {status_code}）"
    )


def _format_text_results(items: list[Any], *, need_content: bool) -> str:
    lines: list[str] = ["DeepSeek 网页搜索结果:"]
    rendered = 0
    for item in items:
        if not isinstance(item, dict):
            continue
        title = _string_value(item.get("title")) or "(无标题)"
        url = _string_value(item.get("url"))
        site_name = _string_value(item.get("site_name"))
        date = _string_value(item.get("date"))
        summary = _string_value(item.get("summary")) or _string_value(
            item.get("snippet")
        )
        content = _string_value(item.get("content")) if need_content else ""
        rerank_score = item.get("rerank_score")
        authority = item.get("authority")

        rendered += 1
        lines.append(f"{rendered}. {title}")
        if url:
            lines.append(f"   URL: {url}")
        meta_parts: list[str] = []
        if site_name:
            meta_parts.append(f"来源={site_name}")
        if date:
            meta_parts.append(f"发布时间={date}")
        if isinstance(rerank_score, (int, float)) and not isinstance(
            rerank_score, bool
        ):
            meta_parts.append(f"评分={rerank_score:.2f}")
        if (
            isinstance(authority, int)
            and not isinstance(authority, bool)
            and authority >= 0
        ):
            meta_parts.append(f"权威性={authority}/4")
        if meta_parts:
            lines.append("   " + " | ".join(meta_parts))
        if summary:
            lines.append(f"   摘要: {summary}")
        if content:
            if len(content) > _MAX_CONTENT_CHARS:
                content = content[:_MAX_CONTENT_CHARS] + "...（正文已截断）"
            lines.append(f"   正文: {content}")

    if rendered == 0:
        return "DeepSeek 搜索未返回结果"
    return "\n".join(lines)


async def _register_search_result_image(
    context: dict[str, Any],
    image_info: dict[str, Any],
    index: int,
    semaphore: asyncio.Semaphore,
) -> str | None:
    candidate_urls: list[str] = []
    for key in ("url", "thumbnail_url", "originurl"):
        candidate = _string_value(image_info.get(key))
        if candidate and candidate not in candidate_urls:
            candidate_urls.append(candidate)
    if not candidate_urls:
        return None

    async with semaphore:
        for url in candidate_urls:
            uid = await register_remote_image_attachment(
                context,
                url,
                display_name=f"deepseek_search_{index}.jpg",
                source_kind="deepseek_image_search",
            )
            if uid:
                return uid
    return None


def _format_image_content_blocks(raw_content: Any) -> str:
    if not isinstance(raw_content, list) or not raw_content:
        return ""
    parts: list[str] = []
    for block in raw_content:
        if not isinstance(block, dict):
            continue
        block_type = _string_value(block.get("type"))
        if block_type == "text":
            text = _string_value(block.get("text"))
            if text:
                parts.append(text)
        elif block_type == "image":
            img_url = _string_value(block.get("img_url"))
            img_alt = _string_value(block.get("img_alt"))
            if img_url:
                parts.append(f"[图片: {img_alt or '无描述'} ({img_url})]")
    joined = "\n".join(parts).strip()
    if len(joined) > _MAX_CONTENT_CHARS:
        return joined[:_MAX_CONTENT_CHARS] + "...（图文正文已截断）"
    return joined


async def _format_image_results(
    items: list[Any],
    *,
    search_type: str,
    need_content: bool,
    context: dict[str, Any],
) -> str:
    valid_items = [item for item in items if isinstance(item, dict)]
    if not valid_items:
        return "DeepSeek 图片搜索未返回结果"

    semaphore = asyncio.Semaphore(_IMAGE_REGISTER_CONCURRENCY)
    register_tasks: list[asyncio.Task[str | None]] = []
    for idx, item in enumerate(valid_items[:_MAX_AUTO_REGISTER_IMAGES], start=1):
        image_info = item.get("image")
        if isinstance(image_info, dict):
            register_tasks.append(
                asyncio.create_task(
                    _register_search_result_image(context, image_info, idx, semaphore)
                )
            )
        else:

            async def _none() -> None:
                return None

            register_tasks.append(asyncio.create_task(_none()))

    registered_uids: list[str | None] = (
        list(await asyncio.gather(*register_tasks)) if register_tasks else []
    )

    label = "以图搜图" if search_type == "image_to_image" else "以文搜图"
    lines: list[str] = [f"DeepSeek 图片搜索结果（{label}）:"]
    for idx, item in enumerate(valid_items, start=1):
        title = _string_value(item.get("title")) or "(无标题)"
        page_url = _string_value(item.get("url"))
        site_name = _string_value(item.get("site_name"))
        date = _string_value(item.get("date"))
        summary = _string_value(item.get("summary")) or _string_value(
            item.get("snippet")
        )
        rerank_score = item.get("rerank_score")
        authority = item.get("authority")
        raw_image = item.get("image")
        image_meta: dict[str, Any] = raw_image if isinstance(raw_image, dict) else {}
        image_url = _string_value(image_meta.get("url"))
        thumbnail_url = _string_value(image_meta.get("thumbnail_url"))
        origin_url = _string_value(image_meta.get("originurl"))
        image_alt = _string_value(image_meta.get("image_alt"))
        uid = registered_uids[idx - 1] if idx - 1 < len(registered_uids) else None

        lines.append(f"{idx}. {title}")
        if uid:
            lines.append(f'   附件: <attachment uid="{uid}"/>')
        if image_alt:
            lines.append(f"   图片描述: {image_alt}")
        if image_url:
            lines.append(f"   图片链接(7天有效): {image_url}")
        if thumbnail_url:
            lines.append(f"   缩略图链接: {thumbnail_url}")
        if origin_url:
            lines.append(f"   原图地址: {origin_url}")
        if page_url:
            lines.append(f"   来源页: {page_url}")

        meta_parts: list[str] = []
        if site_name:
            meta_parts.append(f"来源={site_name}")
        if date:
            meta_parts.append(f"发布时间={date}")
        if isinstance(rerank_score, (int, float)) and not isinstance(
            rerank_score, bool
        ):
            meta_parts.append(f"评分={rerank_score:.2f}")
        if (
            isinstance(authority, int)
            and not isinstance(authority, bool)
            and authority >= 0
        ):
            meta_parts.append(f"权威性={authority}/4")
        if meta_parts:
            lines.append("   " + " | ".join(meta_parts))
        if summary:
            lines.append(f"   摘要: {summary}")
        if need_content:
            content_text = _format_image_content_blocks(item.get("content"))
            if content_text:
                lines.append(f"   图文内容: {content_text}")

    return "\n".join(lines)


async def execute(args: dict[str, Any], context: dict[str, Any]) -> str:
    runtime_config = _get_runtime_config(context)
    if runtime_config is None:
        return "DeepSeek 搜索功能不可用（缺少运行时配置）"
    if not bool(getattr(runtime_config, "deepseek_search_enabled", False)):
        return "DeepSeek 搜索功能未启用（search.deepseek_search_enabled=false）"

    api_key = _string_value(getattr(runtime_config, "deepseek_search_api_key", ""))
    if not api_key:
        return "DeepSeek 搜索配置不完整：缺少 search.deepseek.api_key"
    base_url = _string_value(
        getattr(runtime_config, "deepseek_search_base_url", "https://api.deepseek.com")
    )
    if not base_url:
        return "DeepSeek 搜索配置不完整：缺少 search.deepseek.base_url"

    search_type = _string_value(args.get("type") or "text").lower()
    if search_type not in _VALID_SEARCH_TYPES:
        return "type 仅支持 text、text_to_image 或 image_to_image"

    query = _string_value(args.get("query"))
    if search_type in {"text", "text_to_image"} and not query:
        return "搜索关键词 query 不能为空"
    if query and len(query) > _MAX_QUERY_CHARS:
        return f"query 长度不能超过 {_MAX_QUERY_CHARS} 个字符"

    count = _coerce_count(args.get("count", _DEFAULT_COUNT))
    need_content = _coerce_bool(args.get("need_content"), False)
    ori_question = _string_value(args.get("ori_question"))
    if ori_question and len(ori_question) > _MAX_QUERY_CHARS:
        ori_question = ori_question[:_MAX_QUERY_CHARS]

    payload: dict[str, Any] = {
        "type": search_type,
        "count": count,
        "need_content": need_content,
    }
    if query:
        payload["query"] = query
    if ori_question:
        payload["ori_question"] = ori_question
    localization = _string_value(
        getattr(runtime_config, "deepseek_search_localization", "")
    )
    if localization:
        payload["localization"] = localization

    if search_type == "image_to_image":
        image_url = _string_value(args.get("image_url"))
        image_uid = _string_value(args.get("image_uid"))
        if bool(image_url) == bool(image_uid):
            return "image_to_image 必须在 image_url 与 image_uid 中且只能提供一个"

        image_payload: dict[str, Any] = {}
        if image_url:
            url_err = _validate_http_url(image_url, field_name="image_url")
            if url_err:
                return url_err
            image_payload["url"] = image_url
        else:
            raw_bytes, read_err = await resolve_attachment_local_bytes(
                context, image_uid, max_bytes=_MAX_IMAGE_BYTES
            )
            if read_err or raw_bytes is None:
                return read_err or f"读取附件 {image_uid} 失败"
            image_payload["base64"] = base64.b64encode(raw_bytes).decode("ascii")

        region, region_err = _parse_image_region(args.get("image_region"))
        if region_err:
            return region_err
        if region is not None:
            image_payload["region"] = region
        payload["image"] = image_payload

    request_url = build_url(base_url, "/v1/tools/search")
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    try:
        response = await request_with_retry(
            "POST",
            request_url,
            json_data=payload,
            headers=headers,
            default_timeout=30.0,
            context=context,
            proxy_scope="search",
            retry_status_codes=_RETRY_STATUS_CODES,
        )
        data = response.json()
    except json.JSONDecodeError:
        logger.exception("[deepseek_search] 响应不是合法 JSON")
        return "DeepSeek 搜索失败：响应格式异常"
    except httpx.TimeoutException:
        return "DeepSeek 搜索请求超时，请稍后重试"
    except httpx.HTTPStatusError as exc:
        logger.warning(
            "[deepseek_search] HTTP 错误: status=%s", exc.response.status_code
        )
        return _format_http_error(exc)
    except httpx.RequestError:
        logger.exception("[deepseek_search] 网络请求失败")
        return "DeepSeek 搜索失败：网络请求错误"
    except Exception:
        logger.exception("[deepseek_search] 搜索失败")
        return "DeepSeek 搜索失败，请稍后重试"

    if not isinstance(data, dict):
        return "DeepSeek 搜索失败：响应格式异常"

    results = data.get("results")
    if not isinstance(results, list) or not results:
        return "DeepSeek 搜索未返回结果"

    if search_type == "text":
        return _format_text_results(results, need_content=need_content)
    return await _format_image_results(
        results,
        search_type=search_type,
        need_content=need_content,
        context=context,
    )
