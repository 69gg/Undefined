"""Search tool configuration helpers."""

from __future__ import annotations

import logging
from typing import Any, Final

from .coercers import coerce_str_list

logger = logging.getLogger(__name__)

SEARCH_TOOL_AI: Final = "ai_search"
SEARCH_TOOL_DEEPSEEK: Final = "deepseek_search"
SEARCH_TOOL_FIRECRAWL: Final = "firecrawl_search"
SEARCH_TOOL_SEARXNG: Final = "web_search"

FETCH_PROVIDER_DEEPSEEK: Final = "deepseek"
FETCH_PROVIDER_CRAWL4AI: Final = "crawl4ai"
VALID_FETCH_PRIORITIES: Final[frozenset[str]] = frozenset(
    {FETCH_PROVIDER_DEEPSEEK, FETCH_PROVIDER_CRAWL4AI}
)

_LEGACY_SEARCH_TOOL_ALIASES: Final[dict[str, str]] = {
    "grok_search": SEARCH_TOOL_AI,
}

DEFAULT_SEARCH_PRIORITY: Final[tuple[str, ...]] = (
    SEARCH_TOOL_AI,
    SEARCH_TOOL_DEEPSEEK,
    SEARCH_TOOL_FIRECRAWL,
    SEARCH_TOOL_SEARXNG,
)
KNOWN_SEARCH_TOOLS: Final[frozenset[str]] = frozenset(DEFAULT_SEARCH_PRIORITY)


def normalize_search_priority(value: Any) -> list[str]:
    """Return a stable ordered search tool list from TOML/env input."""

    raw_items = coerce_str_list(value)
    normalized: list[str] = []
    legacy_mapped: set[str] = set()
    for item in raw_items:
        canonical = _LEGACY_SEARCH_TOOL_ALIASES.get(item, item)
        if canonical != item:
            legacy_mapped.add(item)
        if canonical not in KNOWN_SEARCH_TOOLS or canonical in normalized:
            continue
        normalized.append(canonical)

    for legacy_name in sorted(legacy_mapped):
        target = _LEGACY_SEARCH_TOOL_ALIASES[legacy_name]
        logger.warning(
            "配置项 search.priority 中的 %s 已弃用，请改用 %s",
            legacy_name,
            target,
        )

    if not normalized:
        return list(DEFAULT_SEARCH_PRIORITY)

    for item in DEFAULT_SEARCH_PRIORITY:
        if item not in normalized:
            normalized.append(item)
    return normalized


def normalize_fetch_priority(value: Any) -> str:
    """Normalize [search].fetch_priority to 'deepseek' or 'crawl4ai'."""
    normalized = str(value or "").strip().lower()
    if normalized in VALID_FETCH_PRIORITIES:
        return normalized
    if normalized:
        logger.warning(
            "配置项 search.fetch_priority 值无效: %r，已回退为 %s",
            value,
            FETCH_PROVIDER_DEEPSEEK,
        )
    return FETCH_PROVIDER_DEEPSEEK


def order_by_priority(
    priority: list[str] | tuple[str, ...],
    available: set[str],
) -> list[str]:
    """Order available search tools by configured priority, then append leftovers."""

    configured = list(priority or DEFAULT_SEARCH_PRIORITY)
    ordered = [name for name in configured if name in available]
    ordered.extend(
        name
        for name in DEFAULT_SEARCH_PRIORITY
        if name in available and name not in ordered
    )
    return ordered
