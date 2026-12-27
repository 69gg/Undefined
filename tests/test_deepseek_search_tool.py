from __future__ import annotations

import base64
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest

from Undefined.ai.prompts.system_context import build_model_config_info
from Undefined.config.search import SEARCH_TOOL_DEEPSEEK
from Undefined.skills.agents.runner import _filter_tools_for_runtime_config
from Undefined.skills.agents.web_agent.tools.deepseek_search import (
    handler as ds_handler,
)


def _runtime_config(**overrides: Any) -> Any:
    defaults: dict[str, Any] = {
        "deepseek_search_enabled": True,
        "deepseek_search_api_key": "sk-deepseek-test",
        "deepseek_search_base_url": "https://api.deepseek.com",
        "deepseek_search_localization": "",
    }
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def _make_response(
    status_code: int,
    payload: dict[str, Any],
    url: str = "https://api.deepseek.com/v1/tools/search",
) -> httpx.Response:
    request = httpx.Request("POST", url)
    return httpx.Response(status_code=status_code, json=payload, request=request)


def test_deepseek_search_schema_exposes_text_and_image_fields() -> None:
    config_path = (
        Path("src")
        / "Undefined"
        / "skills"
        / "agents"
        / "web_agent"
        / "tools"
        / "deepseek_search"
        / "config.json"
    )
    schema = json.loads(config_path.read_text(encoding="utf-8"))
    props = schema["function"]["parameters"]["properties"]

    assert schema["function"]["name"] == "deepseek_search"
    assert props["type"]["enum"] == ["text", "text_to_image", "image_to_image"]
    for key in (
        "query",
        "count",
        "ori_question",
        "need_content",
        "image_url",
        "image_uid",
        "image_region",
    ):
        assert key in props


@pytest.mark.asyncio
async def test_deepseek_search_disabled_and_missing_key() -> None:
    disabled = await ds_handler.execute(
        {"query": "DeepSeek"},
        {"runtime_config": _runtime_config(deepseek_search_enabled=False)},
    )
    assert disabled == "DeepSeek 搜索功能未启用（search.deepseek_search_enabled=false）"

    no_key = await ds_handler.execute(
        {"query": "DeepSeek"},
        {"runtime_config": _runtime_config(deepseek_search_api_key="")},
    )
    assert no_key == "DeepSeek 搜索配置不完整：缺少 search.deepseek.api_key"


@pytest.mark.asyncio
async def test_deepseek_text_search_formats_metadata_and_content(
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
                "type": "text",
                "results": [
                    {
                        "rerank_score": 2.4,
                        "title": "DeepSeek V4 发布",
                        "url": "https://example.com/v4",
                        "snippet": "短摘要",
                        "summary": "长摘要内容，适合模型阅读。",
                        "content": "完整正文" * 20,
                        "site_name": "Example News",
                        "date": "2026-12-27T08:00:00+08:00",
                        "authority": 3,
                    }
                ],
            },
        )

    monkeypatch.setattr(ds_handler, "request_with_retry", fake_request)

    result = await ds_handler.execute(
        {
            "query": "DeepSeek V4 after:2026-12-25",
            "count": 5,
            "ori_question": "DeepSeek 最近有什么发布？",
            "need_content": True,
        },
        {
            "runtime_config": _runtime_config(deepseek_search_localization="1.2.3.4"),
        },
    )

    assert captured["method"] == "POST"
    assert captured["url"] == "https://api.deepseek.com/v1/tools/search"
    assert captured["kwargs"]["headers"]["Authorization"] == "Bearer sk-deepseek-test"
    assert captured["kwargs"]["retry_status_codes"] == frozenset({408, 429})
    assert captured["kwargs"]["json_data"] == {
        "type": "text",
        "query": "DeepSeek V4 after:2026-12-25",
        "count": 5,
        "ori_question": "DeepSeek 最近有什么发布？",
        "localization": "1.2.3.4",
        "need_content": True,
    }
    assert "1. DeepSeek V4 发布" in result
    assert "URL: https://example.com/v4" in result
    assert "来源=Example News" in result
    assert "发布时间=2026-12-27T08:00:00+08:00" in result
    assert "评分=2.40" in result
    assert "权威性=3/4" in result
    assert "摘要: 长摘要内容，适合模型阅读。" in result
    assert "正文: 完整正文" in result


@pytest.mark.asyncio
async def test_deepseek_text_to_image_auto_registers_up_to_five_attachments(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    items = [
        {
            "image": {
                "originurl": f"https://origin.example/{idx}.png",
                "image_alt": f"海报 {idx}",
                "url": f"https://ds-img.example/{idx}",
                "thumbnail_url": f"https://ds-thumb.example/{idx}",
            },
            "rerank_score": 2.1,
            "title": f"标题 {idx}",
            "url": f"https://page.example/{idx}",
            "summary": f"摘要 {idx}",
            "site_name": "Site",
            "date": "2026-12-27T08:00:00+08:00",
            "authority": 2,
        }
        for idx in range(1, 7)
    ]

    async def fake_request(method: str, url: str, **kwargs: Any) -> httpx.Response:
        _ = (method, url)
        assert "image" not in kwargs["json_data"]
        assert kwargs["json_data"]["type"] == "text_to_image"
        return _make_response(200, {"type": "text_to_image", "results": items})

    registered_urls: list[str] = []

    async def fake_register(
        context: dict[str, Any],
        url: str,
        *,
        display_name: str,
        source_kind: str = "deepseek_image_search",
    ) -> str | None:
        _ = (context, display_name, source_kind)
        registered_urls.append(url)
        if url.endswith("/2"):
            return None  # 首选 url 失败时应尝试 thumbnail_url
        return f"pic_reg_{len(registered_urls)}"

    monkeypatch.setattr(ds_handler, "request_with_retry", fake_request)
    monkeypatch.setattr(ds_handler, "register_remote_image_attachment", fake_register)

    output = await ds_handler.execute(
        {"type": "text_to_image", "query": "DeepSeek 发布海报", "count": 6},
        {"runtime_config": _runtime_config()},
    )

    # 最多自动注册前 5 张（第 2 条回退到 thumbnail_url）
    assert "https://ds-img.example/1" in registered_urls
    assert "https://ds-img.example/2" in registered_urls
    assert "https://ds-thumb.example/2" in registered_urls
    assert "https://ds-img.example/5" in registered_urls
    assert "https://ds-img.example/6" not in registered_urls
    assert '<attachment uid="pic_reg_' in output
    assert "6. 标题 6" in output
    assert "图片链接(7天有效): https://ds-img.example/6" in output


@pytest.mark.asyncio
async def test_deepseek_image_to_image_supports_uid_base64_and_region(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    img_bytes = b"\x89PNG\r\n\x1a\nfake-image-payload"
    img_file = tmp_path / "sample.png"
    img_file.write_bytes(img_bytes)

    captured_payload: dict[str, Any] = {}

    async def fake_request(method: str, url: str, **kwargs: Any) -> httpx.Response:
        _ = (method, url)
        captured_payload.update(kwargs["json_data"])
        return _make_response(
            200,
            {
                "type": "image_to_image",
                "results": [
                    {
                        "image": {
                            "url": "https://ds-img.example/match",
                            "image_alt": "同款图片",
                        },
                        "title": "同风格海报",
                        "url": "https://example.com/match",
                        "summary": "匹配结果",
                    }
                ],
            },
        )

    registry = SimpleNamespace(
        resolve=lambda uid, scope: (
            SimpleNamespace(local_path=img_file)
            if uid == "pic_abc12345" and scope == "group:1001"
            else None
        ),
        register_remote_url=AsyncMock(return_value=SimpleNamespace(uid="pic_found01")),
    )

    monkeypatch.setattr(ds_handler, "request_with_retry", fake_request)

    output = await ds_handler.execute(
        {
            "type": "image_to_image",
            "image_uid": "pic_abc12345",
            "image_region": {"x_min": 0.1, "y_min": 0.2, "x_max": 0.9, "y_max": 0.8},
            "query": "同风格海报",
        },
        {
            "runtime_config": _runtime_config(),
            "attachment_registry": registry,
            "scope_key": "group:1001",
        },
    )

    assert captured_payload["type"] == "image_to_image"
    assert captured_payload["image"] == {
        "base64": base64.b64encode(img_bytes).decode("ascii"),
        "region": {"x_min": 0.1, "y_min": 0.2, "x_max": 0.9, "y_max": 0.8},
    }
    assert '<attachment uid="pic_found01"/>' in output


@pytest.mark.asyncio
async def test_deepseek_image_to_image_validation_errors() -> None:
    both = await ds_handler.execute(
        {
            "type": "image_to_image",
            "image_url": "https://example.com/a.png",
            "image_uid": "pic_12345678",
        },
        {"runtime_config": _runtime_config()},
    )
    assert "且只能提供一个" in both

    creds = await ds_handler.execute(
        {
            "type": "image_to_image",
            "image_url": "https://user:pass@example.com/a.png",
        },
        {"runtime_config": _runtime_config()},
    )
    assert "用户名或密码" in creds

    bad_region = await ds_handler.execute(
        {
            "type": "image_to_image",
            "image_url": "https://example.com/a.png",
            "image_region": {"x_min": 0.8, "x_max": 0.2},
        },
        {"runtime_config": _runtime_config()},
    )
    assert "x_max > x_min" in bad_region


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status_code", "body", "expected"),
    [
        (400, {"error": {"message": "Content Exists Risk"}}, "内容安全审核"),
        (401, {"error": {"message": "Unauthorized"}}, "认证失败"),
        (402, {"error": {"message": "Insufficient Balance"}}, "余额不足"),
        (413, {"error": {"message": "Too Large"}}, "大小限制"),
        (429, {"error": {"message": "Rate limit"}}, "QPS 限流"),
        (503, {"error": {"message": "Busy"}}, "图片预处理服务繁忙"),
    ],
)
async def test_deepseek_search_http_error_messages(
    monkeypatch: pytest.MonkeyPatch,
    status_code: int,
    body: dict[str, Any],
    expected: str,
) -> None:
    async def fake_request(method: str, url: str, **kwargs: Any) -> httpx.Response:
        _ = (method, url, kwargs)
        resp = _make_response(status_code, body)
        raise httpx.HTTPStatusError("err", request=resp.request, response=resp)

    monkeypatch.setattr(ds_handler, "request_with_retry", fake_request)

    out = await ds_handler.execute(
        {"query": "test"},
        {"runtime_config": _runtime_config()},
    )
    assert expected in out


def test_runner_filters_and_system_context_lists_deepseek_search() -> None:
    tools = [
        {"function": {"name": SEARCH_TOOL_DEEPSEEK}},
        {"function": {"name": "web_search"}},
    ]
    filtered_off = _filter_tools_for_runtime_config(
        "web_agent",
        tools,
        SimpleNamespace(deepseek_search_enabled=False),
    )
    assert [t["function"]["name"] for t in filtered_off] == ["web_search"]

    filtered_on = _filter_tools_for_runtime_config(
        "web_agent",
        tools,
        SimpleNamespace(deepseek_search_enabled=True),
    )
    assert [t["function"]["name"] for t in filtered_on] == [
        SEARCH_TOOL_DEEPSEEK,
        "web_search",
    ]

    info = build_model_config_info(
        SimpleNamespace(
            search_priority=["deepseek_search", "web_search"],
            ai_search_enabled=False,
            deepseek_search_enabled=True,
            firecrawl_search_enabled=False,
            searxng_url="http://127.0.0.1:8849",
        )
    )
    assert "优先级=deepseek_search > web_search" in info
