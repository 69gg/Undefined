from __future__ import annotations

from dataclasses import dataclass
import json
import logging
from typing import Any
from urllib.parse import urlparse

import httpx

from Undefined.skills.http_client import request_with_retry
from Undefined.skills.http_config import build_url

logger = logging.getLogger(__name__)

_RETRY_STATUS_CODES: frozenset[int] = frozenset({408, 429})
_MAX_URL_CHARS: int = 8192


@dataclass(frozen=True)
class FetchResult:
    ok: bool
    content: str
    error: str = ""


def _validate_fetch_url(url: str) -> str | None:
    if len(url) > _MAX_URL_CHARS:
        return f"URL 长度超过 DeepSeek Fetch 限制（上限 {_MAX_URL_CHARS} 字符）"
    parsed = urlparse(url)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.netloc
        or not parsed.hostname
    ):
        return "URL 必须是包含 host 的合法 HTTP/HTTPS 地址"
    if parsed.username is not None or parsed.password is not None:
        return "DeepSeek Fetch 不支持携带用户名或密码的 URL"
    return None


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
        return f"请求参数不合法（{detail}）" if detail else "请求参数不合法（HTTP 400）"
    if status_code == 401:
        return "认证失败，请检查 search.deepseek.api_key"
    if status_code == 402:
        return "DeepSeek 账号余额不足（HTTP 402）"
    if status_code == 403:
        return "被 DeepSeek 安全策略拒绝（HTTP 403）"
    if status_code == 404:
        return "未能获取可用网页内容（HTTP 404）"
    if status_code == 408:
        return "读取请求超时（HTTP 408）"
    if status_code == 413:
        return "请求体超过大小限制（HTTP 413）"
    if status_code == 429:
        return "触发 QPS 限流（HTTP 429）"
    if status_code == 504:
        return "下游请求超时（HTTP 504）"
    return (
        f"上游返回 HTTP {status_code}（{detail}）"
        if detail
        else f"上游返回 HTTP {status_code}"
    )


async def fetch_with_deepseek(
    url: str,
    *,
    max_chars: int,
    runtime_config: Any,
    context: dict[str, Any],
) -> FetchResult:
    """使用 DeepSeek Fetch API 抓取单个网页并返回 Markdown 格式结果。"""
    cleaned_url = str(url or "").strip()
    url_err = _validate_fetch_url(cleaned_url)
    if url_err:
        return FetchResult(ok=False, content="", error=url_err)

    api_key = str(getattr(runtime_config, "deepseek_search_api_key", "") or "").strip()
    if not api_key:
        return FetchResult(
            ok=False,
            content="",
            error="缺少 search.deepseek.api_key",
        )
    base_url = str(
        getattr(runtime_config, "deepseek_search_base_url", "https://api.deepseek.com")
        or "https://api.deepseek.com"
    ).strip()
    if not base_url:
        return FetchResult(
            ok=False,
            content="",
            error="缺少 search.deepseek.base_url",
        )

    request_url = build_url(base_url, "/v1/tools/fetch")
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    try:
        response = await request_with_retry(
            "POST",
            request_url,
            json_data={"url": cleaned_url},
            headers=headers,
            default_timeout=30.0,
            context=context,
            proxy_scope="search",
            retry_status_codes=_RETRY_STATUS_CODES,
        )
        data = response.json()
    except json.JSONDecodeError:
        logger.warning("[crawl_webpage][deepseek_fetch] 响应不是合法 JSON")
        return FetchResult(ok=False, content="", error="响应不是合法 JSON")
    except httpx.TimeoutException:
        return FetchResult(ok=False, content="", error="请求超时")
    except httpx.HTTPStatusError as exc:
        logger.warning(
            "[crawl_webpage][deepseek_fetch] HTTP 错误: status=%s url=%s",
            exc.response.status_code,
            cleaned_url,
        )
        return FetchResult(ok=False, content="", error=_format_http_error(exc))
    except httpx.RequestError as exc:
        logger.warning("[crawl_webpage][deepseek_fetch] 网络请求失败: %s", exc)
        return FetchResult(ok=False, content="", error="网络请求失败")
    except Exception as exc:
        logger.warning("[crawl_webpage][deepseek_fetch] 抓取异常: %s", exc)
        return FetchResult(ok=False, content="", error=str(exc) or "未知错误")

    if not isinstance(data, dict):
        return FetchResult(ok=False, content="", error="响应格式异常")

    title = str(data.get("title") or "").strip()
    markdown_text = str(data.get("content") or "")
    if not markdown_text.strip():
        return FetchResult(ok=False, content="", error="返回正文为空")

    if max_chars > 0 and len(markdown_text) > max_chars:
        markdown_text = markdown_text[:max_chars] + "\n\n...（内容已截断）"

    output = "# 网页解析结果\n\n"
    output += f"**URL**: {cleaned_url}\n\n"
    if title:
        output += f"**标题**: {title}\n\n"
    output += "---\n\n## 内容\n\n"
    output += markdown_text
    return FetchResult(ok=True, content=output)
