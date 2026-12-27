from __future__ import annotations

import logging
from typing import Any, Dict

from Undefined.ai.crawl4ai_support import get_crawl4ai_capabilities
from Undefined.config import get_config
from Undefined.skills.http_config import get_configured_proxy

from .deepseek_fetch import FetchResult, fetch_with_deepseek

logger = logging.getLogger(__name__)


def _resolve_runtime_config(context: Dict[str, Any]) -> Any:
    runtime_config = context.get("runtime_config")
    if runtime_config is not None:
        return runtime_config
    ai_client = context.get("ai_client")
    if ai_client is not None:
        ai_runtime = getattr(ai_client, "runtime_config", None)
        if ai_runtime is not None:
            return ai_runtime
    return get_config(strict=False)


def _resolve_playwright_install_hint(error: BaseException) -> str | None:
    text = str(error)
    if (
        "Executable doesn't exist" in text
        or "playwright install" in text
        or "Looks like Playwright was just installed or updated" in text
    ):
        return (
            "网页获取依赖的 Playwright 浏览器未安装，"
            "请运行 `uv run playwright install` 后重试。"
        )
    return None


def _coerce_max_chars(raw: Any) -> int:
    if isinstance(raw, bool):
        return 4096
    try:
        return int(raw)
    except (TypeError, ValueError):
        return 4096


async def _crawl_with_crawl4ai(
    url: str,
    *,
    max_chars: int,
    runtime_config: Any,
) -> FetchResult:
    try:
        capabilities = get_crawl4ai_capabilities()
    except Exception as exc:
        logger.error("[crawl_webpage] crawl4ai 初始化失败: %s", exc)
        return FetchResult(
            ok=False,
            content="",
            error=f"网页获取功能不可用（crawl4ai 环境异常: {exc}）",
        )

    AsyncWebCrawler = capabilities.async_web_crawler
    BrowserConfig = capabilities.browser_config
    CrawlerRunConfig = capabilities.crawler_run_config
    ProxyConfig = capabilities.proxy_config

    try:
        proxy = get_configured_proxy(
            url,
            use_proxy=bool(getattr(runtime_config, "render_use_proxy", False)),
            config=runtime_config,
        )

        browser_config = BrowserConfig(
            headless=True,
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            viewport_width=1280,
            viewport_height=720,
        )

        run_config_kwargs: dict[str, Any] = {
            "word_count_threshold": 1,
            "cache_mode": "bypass",
            "page_timeout": 30000,
            "wait_for": "body",
            "delay_before_return_html": 2.0,
        }

        if proxy:
            logger.info("使用代理: %s", proxy)
            if capabilities.proxy_config_available and ProxyConfig is not None:
                run_config_kwargs["proxy_config"] = ProxyConfig(server=proxy)
            else:
                run_config_kwargs["proxy_config"] = proxy

        run_config = CrawlerRunConfig(**run_config_kwargs)

        async with AsyncWebCrawler(config=browser_config) as crawler:
            result = await crawler.arun(url=url, config=run_config)

            if result.success:
                content = "# 网页解析结果\n\n"
                content += f"**URL**: {result.url}\n\n"

                if hasattr(result, "title") and result.title:
                    content += f"**标题**: {result.title}\n\n"

                if hasattr(result, "description") and result.description:
                    content += f"**描述**: {result.description}\n\n"

                content += "---\n\n## 内容\n\n"

                markdown_text = result.markdown or ""
                if max_chars > 0 and len(markdown_text) > max_chars:
                    markdown_text = markdown_text[:max_chars] + "\n\n...（内容已截断）"

                content += markdown_text
                return FetchResult(ok=True, content=content)

            error_msg = getattr(result, "error_message", "未知错误")
            logger.error("抓取失败: %s", error_msg)
            return FetchResult(ok=False, content="", error=f"网页抓取失败: {error_msg}")

    except RuntimeError as e:
        install_hint = _resolve_playwright_install_hint(e)
        if install_hint is not None:
            logger.error("Playwright 浏览器缺失: %s", e)
            return FetchResult(ok=False, content="", error=install_hint)
        if "ERR_NETWORK_CHANGED" in str(e) or "ERR_CONNECTION" in str(e):
            logger.error("网络连接错误: %s", e)
            return FetchResult(
                ok=False,
                content="",
                error="网络连接错误，可能是代理配置问题。请检查代理设置或关闭代理。",
            )
        logger.error("抓取网页时发生错误: %s", e)
        return FetchResult(ok=False, content="", error="抓取网页时发生错误，请稍后重试")
    except Exception as e:
        install_hint = _resolve_playwright_install_hint(e)
        if install_hint is not None:
            logger.error("Playwright 浏览器缺失: %s", e)
            return FetchResult(ok=False, content="", error=install_hint)
        logger.error("网页获取失败: %s", e)
        return FetchResult(ok=False, content="", error="网页获取失败，请稍后重试")


async def execute(args: Dict[str, Any], context: Dict[str, Any]) -> str:
    """对指定网页进行抓取、渲染并提取其中的文本或特定元素内容。"""
    url = str(args.get("url", "") or "").strip()
    if not url:
        return "URL 不能为空"

    max_chars = _coerce_max_chars(args.get("max_chars", 4096))
    runtime_config = _resolve_runtime_config(context)

    deepseek_fetch_enabled = bool(
        getattr(runtime_config, "deepseek_fetch_enabled", False)
    )
    if not deepseek_fetch_enabled:
        crawl_res = await _crawl_with_crawl4ai(
            url, max_chars=max_chars, runtime_config=runtime_config
        )
        return crawl_res.content if crawl_res.ok else crawl_res.error

    fetch_priority = (
        str(getattr(runtime_config, "search_fetch_priority", "deepseek") or "deepseek")
        .strip()
        .lower()
    )

    if fetch_priority == "crawl4ai":
        primary_name, fallback_name = "crawl4ai", "DeepSeek Fetch"
        primary_res = await _crawl_with_crawl4ai(
            url, max_chars=max_chars, runtime_config=runtime_config
        )
        if primary_res.ok:
            return primary_res.content
        logger.warning(
            "[crawl_webpage] %s 抓取失败，自动回退 %s: url=%s err=%s",
            primary_name,
            fallback_name,
            url,
            primary_res.error,
        )
        fallback_res = await fetch_with_deepseek(
            url,
            max_chars=max_chars,
            runtime_config=runtime_config,
            context=context,
        )
        if fallback_res.ok:
            return fallback_res.content
        return (
            f"网页抓取失败（{primary_name}: {primary_res.error}；"
            f"回退 {fallback_name}: {fallback_res.error}）"
        )

    primary_name, fallback_name = "DeepSeek Fetch", "crawl4ai"
    primary_res = await fetch_with_deepseek(
        url,
        max_chars=max_chars,
        runtime_config=runtime_config,
        context=context,
    )
    if primary_res.ok:
        return primary_res.content
    logger.warning(
        "[crawl_webpage] %s 抓取失败，自动回退 %s: url=%s err=%s",
        primary_name,
        fallback_name,
        url,
        primary_res.error,
    )
    fallback_res = await _crawl_with_crawl4ai(
        url, max_chars=max_chars, runtime_config=runtime_config
    )
    if fallback_res.ok:
        return fallback_res.content
    return (
        f"网页抓取失败（{primary_name}: {primary_res.error}；"
        f"回退 {fallback_name}: {fallback_res.error}）"
    )
