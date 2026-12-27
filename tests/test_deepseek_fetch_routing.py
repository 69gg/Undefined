from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from Undefined.skills.agents.web_agent.tools.crawl_webpage import (
    deepseek_fetch,
    handler as crawl_handler,
)


def _runtime_config(**overrides: Any) -> Any:
    defaults: dict[str, Any] = {
        "deepseek_fetch_enabled": True,
        "search_fetch_priority": "deepseek",
        "deepseek_search_api_key": "sk-deepseek-test",
        "deepseek_search_base_url": "https://api.deepseek.com",
        "render_use_proxy": False,
    }
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def _make_response(
    status_code: int,
    payload: dict[str, Any],
    url: str = "https://api.deepseek.com/v1/tools/fetch",
) -> httpx.Response:
    request = httpx.Request("POST", url)
    return httpx.Response(status_code=status_code, json=payload, request=request)


@pytest.mark.asyncio
async def test_crawl_webpage_uses_only_crawl4ai_when_deepseek_fetch_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    async def fake_crawl4ai(
        url: str, *, max_chars: int, runtime_config: Any
    ) -> deepseek_fetch.FetchResult:
        _ = (url, max_chars, runtime_config)
        calls.append("crawl4ai")
        return deepseek_fetch.FetchResult(ok=True, content="CRAWL4AI_OK")

    async def fake_ds(*args: Any, **kwargs: Any) -> deepseek_fetch.FetchResult:
        _ = (args, kwargs)
        calls.append("deepseek")
        return deepseek_fetch.FetchResult(ok=True, content="DS_OK")

    monkeypatch.setattr(crawl_handler, "_crawl_with_crawl4ai", fake_crawl4ai)
    monkeypatch.setattr(crawl_handler, "fetch_with_deepseek", fake_ds)

    result = await crawl_handler.execute(
        {"url": "https://example.com/article"},
        {"runtime_config": _runtime_config(deepseek_fetch_enabled=False)},
    )

    assert result == "CRAWL4AI_OK"
    assert calls == ["crawl4ai"]


@pytest.mark.asyncio
async def test_crawl_webpage_prefers_deepseek_and_falls_back_to_crawl4ai(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    async def fake_ds_ok(*args: Any, **kwargs: Any) -> deepseek_fetch.FetchResult:
        _ = (args, kwargs)
        calls.append("deepseek")
        return deepseek_fetch.FetchResult(ok=True, content="DS_OK")

    async def fake_crawl4ai_ok(
        url: str, *, max_chars: int, runtime_config: Any
    ) -> deepseek_fetch.FetchResult:
        _ = (url, max_chars, runtime_config)
        calls.append("crawl4ai")
        return deepseek_fetch.FetchResult(ok=True, content="CRAWL4AI_FALLBACK")

    monkeypatch.setattr(crawl_handler, "fetch_with_deepseek", fake_ds_ok)
    monkeypatch.setattr(crawl_handler, "_crawl_with_crawl4ai", fake_crawl4ai_ok)

    res_primary = await crawl_handler.execute(
        {"url": "https://example.com/a"},
        {"runtime_config": _runtime_config(search_fetch_priority="deepseek")},
    )
    assert res_primary == "DS_OK"
    assert calls == ["deepseek"]

    calls.clear()

    async def fake_ds_fail(*args: Any, **kwargs: Any) -> deepseek_fetch.FetchResult:
        _ = (args, kwargs)
        calls.append("deepseek")
        return deepseek_fetch.FetchResult(ok=False, content="", error="HTTP 404")

    monkeypatch.setattr(crawl_handler, "fetch_with_deepseek", fake_ds_fail)
    res_fallback = await crawl_handler.execute(
        {"url": "https://example.com/b"},
        {"runtime_config": _runtime_config(search_fetch_priority="deepseek")},
    )
    assert res_fallback == "CRAWL4AI_FALLBACK"
    assert calls == ["deepseek", "crawl4ai"]


@pytest.mark.asyncio
async def test_crawl_webpage_prefers_crawl4ai_and_falls_back_to_deepseek(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    async def fake_crawl4ai_fail(
        url: str, *, max_chars: int, runtime_config: Any
    ) -> deepseek_fetch.FetchResult:
        _ = (url, max_chars, runtime_config)
        calls.append("crawl4ai")
        return deepseek_fetch.FetchResult(ok=False, content="", error="Playwright 缺失")

    async def fake_ds_ok(*args: Any, **kwargs: Any) -> deepseek_fetch.FetchResult:
        _ = (args, kwargs)
        calls.append("deepseek")
        return deepseek_fetch.FetchResult(ok=True, content="DS_FALLBACK_OK")

    monkeypatch.setattr(crawl_handler, "_crawl_with_crawl4ai", fake_crawl4ai_fail)
    monkeypatch.setattr(crawl_handler, "fetch_with_deepseek", fake_ds_ok)

    res = await crawl_handler.execute(
        {"url": "https://example.com/c"},
        {"runtime_config": _runtime_config(search_fetch_priority="crawl4ai")},
    )
    assert res == "DS_FALLBACK_OK"
    assert calls == ["crawl4ai", "deepseek"]


@pytest.mark.asyncio
async def test_crawl_webpage_reports_both_errors_when_primary_and_fallback_fail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_ds_fail(*args: Any, **kwargs: Any) -> deepseek_fetch.FetchResult:
        _ = (args, kwargs)
        return deepseek_fetch.FetchResult(ok=False, content="", error="余额不足")

    async def fake_crawl4ai_fail(
        url: str, *, max_chars: int, runtime_config: Any
    ) -> deepseek_fetch.FetchResult:
        _ = (url, max_chars, runtime_config)
        return deepseek_fetch.FetchResult(ok=False, content="", error="连接超时")

    monkeypatch.setattr(crawl_handler, "fetch_with_deepseek", fake_ds_fail)
    monkeypatch.setattr(crawl_handler, "_crawl_with_crawl4ai", fake_crawl4ai_fail)

    res = await crawl_handler.execute(
        {"url": "https://example.com/d"},
        {"runtime_config": _runtime_config(search_fetch_priority="deepseek")},
    )
    assert "DeepSeek Fetch" in res
    assert "余额不足" in res
    assert "crawl4ai" in res
    assert "连接超时" in res


@pytest.mark.asyncio
async def test_fetch_with_deepseek_formats_markdown_and_truncates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    async def fake_request(method: str, url: str, **kwargs: Any) -> httpx.Response:
        captured["method"] = method
        captured["url"] = url
        captured["kwargs"] = kwargs
        return _make_response(
            200,
            {
                "title": "Example Article",
                "content": "# Heading\n" + "A" * 100,
            },
        )

    monkeypatch.setattr(deepseek_fetch, "request_with_retry", fake_request)

    res = await deepseek_fetch.fetch_with_deepseek(
        "https://example.com/article",
        max_chars=30,
        runtime_config=_runtime_config(),
        context={},
    )

    assert res.ok is True
    assert captured["method"] == "POST"
    assert captured["url"] == "https://api.deepseek.com/v1/tools/fetch"
    assert captured["kwargs"]["json_data"] == {"url": "https://example.com/article"}
    assert captured["kwargs"]["retry_status_codes"] == frozenset({408, 429})
    assert "**标题**: Example Article" in res.content
    assert "内容已截断" in res.content


@pytest.mark.asyncio
async def test_fetch_with_deepseek_rejects_credentials_in_url() -> None:
    res = await deepseek_fetch.fetch_with_deepseek(
        "https://user:secret@example.com/page",
        max_chars=4096,
        runtime_config=_runtime_config(),
        context={},
    )
    assert res.ok is False
    assert "用户名或密码" in res.error
