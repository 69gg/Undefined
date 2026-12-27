from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from Undefined.skills.agents.web_agent.tools.web_search import handler as web_handler


def test_web_search_schema_exposes_time_range_and_categories() -> None:
    config_path = (
        Path("src")
        / "Undefined"
        / "skills"
        / "agents"
        / "web_agent"
        / "tools"
        / "web_search"
        / "config.json"
    )
    schema = json.loads(config_path.read_text(encoding="utf-8"))
    props = schema["function"]["parameters"]["properties"]

    assert schema["function"]["parameters"]["required"] == ["query"]
    assert props["time_range"]["enum"] == ["day", "week", "month", "year"]
    assert "categories" in props


@pytest.mark.asyncio
async def test_web_search_returns_structured_results_with_time_range() -> None:
    captured: dict[str, Any] = {}

    class DummySearxWrapper:
        def __init__(self) -> None:
            self._result = SimpleNamespace(
                results=[
                    {
                        "url": "https://news.example.com/1",
                        "publishedDate": "2026-12-27T06:00:00",
                    }
                ]
            )

        def results(self, query: str, **kwargs: Any) -> list[dict[str, Any]]:
            captured["query"] = query
            captured["kwargs"] = kwargs
            return [
                {
                    "title": "今日世界要闻",
                    "link": "https://news.example.com/1",
                    "snippet": "这是一条当天的最新新闻摘要。",
                    "engines": ["bing", "360search"],
                }
            ]

    output = await web_handler.execute(
        {
            "query": "今日新闻",
            "num_results": 8,
            "time_range": "day",
            "categories": "news, general",
        },
        {"search_wrapper": DummySearxWrapper()},
    )

    assert captured["query"] == "今日新闻"
    assert captured["kwargs"] == {
        "num_results": 8,
        "time_range": "day",
        "categories": ["news", "general"],
    }
    assert "1. 今日世界要闻" in output
    assert "URL: https://news.example.com/1" in output
    assert "发布时间: 2026-12-27T06:00:00" in output
    assert "引擎: bing, 360search" in output
    assert "摘要: 这是一条当天的最新新闻摘要。" in output


@pytest.mark.asyncio
async def test_web_search_handles_no_good_result_sentinel() -> None:
    class EmptySearxWrapper:
        def results(self, query: str, **kwargs: Any) -> list[dict[str, Any]]:
            _ = (query, kwargs)
            return [{"Result": "No good Search Result was found"}]

    output = await web_handler.execute(
        {"query": "不存在的词"},
        {"search_wrapper": EmptySearxWrapper()},
    )
    assert output == "搜索未返回结果"


@pytest.mark.asyncio
async def test_web_search_rejects_invalid_time_range() -> None:
    class DummyWrapper:
        def results(self, query: str, **kwargs: Any) -> list[dict[str, Any]]:
            raise AssertionError("should not be called")

    output = await web_handler.execute(
        {"query": "test", "time_range": "decade"},
        {"search_wrapper": DummyWrapper()},
    )
    assert "time_range" in output


@pytest.mark.asyncio
async def test_web_search_falls_back_to_run_when_results_missing() -> None:
    class LegacyWrapper:
        def run(self, query: str, num_results: int = 5) -> str:
            return f"{query}:{num_results}"

    output = await web_handler.execute(
        {"query": "fallback", "num_results": 3},
        {"search_wrapper": LegacyWrapper()},
    )
    assert output == "搜索结果:\nfallback:3"
