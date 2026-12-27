from __future__ import annotations

import asyncio
import logging
from typing import Any

logger = logging.getLogger(__name__)

_VALID_TIME_RANGES: frozenset[str] = frozenset({"day", "week", "month", "year"})
_DEFAULT_NUM_RESULTS: int = 5
_MIN_NUM_RESULTS: int = 1
_MAX_NUM_RESULTS: int = 20


def _coerce_num_results(raw: Any) -> int:
    if isinstance(raw, bool):
        return _DEFAULT_NUM_RESULTS
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return _DEFAULT_NUM_RESULTS
    return max(_MIN_NUM_RESULTS, min(_MAX_NUM_RESULTS, value))


def _parse_categories(raw: Any) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        parts = [part.strip() for part in raw.split(",")]
        return [part for part in parts if part]
    if isinstance(raw, (list, tuple)):
        items: list[str] = []
        for elem in raw:
            text = str(elem or "").strip()
            if text:
                items.append(text)
        return items
    return []


def _extract_published_date_map(search_wrapper: Any) -> dict[str, str]:
    raw_result = getattr(search_wrapper, "_result", None)
    raw_items = getattr(raw_result, "results", None)
    if not isinstance(raw_items, list):
        return {}
    mapping: dict[str, str] = {}
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()
        published = str(item.get("publishedDate") or item.get("pubdate") or "").strip()
        if url and published and url not in mapping:
            mapping[url] = published
    return mapping


def _format_structured_results(
    items: list[dict[str, Any]],
    published_dates: dict[str, str],
) -> str:
    formatted_entries: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        link = str(item.get("link") or item.get("url") or "").strip()
        snippet = str(item.get("snippet") or item.get("content") or "").strip()
        if not title and not link and not snippet:
            continue
        published = str(
            item.get("publishedDate")
            or item.get("published_date")
            or published_dates.get(link, "")
            or ""
        ).strip()
        engines_raw = item.get("engines")
        engines = ""
        if isinstance(engines_raw, (list, tuple)):
            engines = ", ".join(
                str(engine).strip() for engine in engines_raw if str(engine).strip()
            )
        elif isinstance(engines_raw, str):
            engines = engines_raw.strip()

        index = len(formatted_entries) + 1
        lines = [f"{index}. {title or '(无标题)'}"]
        if link:
            lines.append(f"   URL: {link}")
        if published:
            lines.append(f"   发布时间: {published}")
        if engines:
            lines.append(f"   引擎: {engines}")
        if snippet:
            lines.append(f"   摘要: {snippet}")
        formatted_entries.append("\n".join(lines))

    if not formatted_entries:
        return ""
    return "搜索结果:\n" + "\n\n".join(formatted_entries)


async def execute(args: dict[str, Any], context: dict[str, Any]) -> str:
    """使用 SearXNG 搜索引擎查询指定关键词，返回结构化搜索结果列表。"""
    query = str(args.get("query") or "").strip()
    if not query:
        return "搜索关键词不能为空"

    search_wrapper = context.get("search_wrapper")
    if not search_wrapper:
        return "搜索功能未启用（未配置 SEARXNG_URL）"

    num_results = _coerce_num_results(args.get("num_results", _DEFAULT_NUM_RESULTS))
    raw_time_range = args.get("time_range")
    time_range = str(raw_time_range or "").strip().lower()
    if time_range and time_range not in _VALID_TIME_RANGES:
        return "time_range 仅支持 day、week、month 或 year"

    categories = _parse_categories(args.get("categories"))

    try:
        results_fn = getattr(search_wrapper, "results", None)
        if callable(results_fn):
            call_kwargs: dict[str, Any] = {"num_results": num_results}
            if categories:
                call_kwargs["categories"] = categories
            if time_range:
                call_kwargs["time_range"] = time_range

            raw_items = await asyncio.to_thread(results_fn, query, **call_kwargs)
            if isinstance(raw_items, list):
                published_dates = _extract_published_date_map(search_wrapper)
                formatted = _format_structured_results(raw_items, published_dates)
                if formatted:
                    return formatted
                return "搜索未返回结果"
            if raw_items:
                return f"搜索结果:\n{raw_items}"
            return "搜索未返回结果"

        results = await asyncio.to_thread(
            search_wrapper.run, query, num_results=num_results
        )
        if results:
            return f"搜索结果:\n{results}"
        return "搜索未返回结果"
    except Exception as exc:
        logger.error("搜索执行失败: %s", exc)
        return "搜索执行失败，请稍后重试"
