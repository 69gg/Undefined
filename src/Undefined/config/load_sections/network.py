"""Load network config section."""

from __future__ import annotations

# 配置分段加载：按 table 解析 TOML → ctx 字段 dict

import logging
import os
from pathlib import Path
from typing import Any, Optional

from ..coercers import (
    _coerce_bool,
    _coerce_float,
    _coerce_int,
    _coerce_str,
    _get_nested,
    _get_value,
    _normalize_base_url,
    _warn_env_fallback,
)
from ..search import normalize_fetch_priority, normalize_search_priority

logger = logging.getLogger(__name__)

_LONG_IMAGE_MIN_WIDTH: int = 320
_LONG_IMAGE_MAX_WIDTH: int = 2048
_LONG_IMAGE_MAX_PADDING: int = 160


def load_network(
    data: dict[str, Any], *, config_path: Optional[Path] = None
) -> dict[str, Any]:
    search_priority = normalize_search_priority(
        _get_value(data, ("search", "priority"), "SEARCH_PRIORITY")
    )
    searxng_url = _coerce_str(
        _get_value(data, ("search", "searxng_url"), "SEARXNG_URL"), ""
    )
    ai_search_enabled_value = _get_value(
        data,
        ("search", "ai_search_enabled"),
        "AI_SEARCH_ENABLED",
    )
    if ai_search_enabled_value is None:
        legacy_toml_enabled = _get_nested(data, ("search", "grok_search_enabled"))
        if legacy_toml_enabled is not None:
            logger.warning(
                "配置项 search.grok_search_enabled 已弃用，请改用 search.ai_search_enabled"
            )
            ai_search_enabled_value = legacy_toml_enabled
        else:
            legacy_env_enabled = os.getenv("GROK_SEARCH_ENABLED")
            if legacy_env_enabled is not None and legacy_env_enabled.strip():
                _warn_env_fallback("GROK_SEARCH_ENABLED")
                logger.warning(
                    "环境变量 GROK_SEARCH_ENABLED 已弃用，请改用 AI_SEARCH_ENABLED"
                )
                ai_search_enabled_value = legacy_env_enabled
    ai_search_enabled = _coerce_bool(ai_search_enabled_value, False)
    firecrawl_enabled_value = _get_nested(
        data,
        ("search", "firecrawl_search_enabled"),
    )
    if firecrawl_enabled_value is None:
        firecrawl_enabled_value = _get_nested(data, ("search", "firecrawl", "enabled"))
    if firecrawl_enabled_value is None:
        env_value = os.getenv("FIRECRAWL_SEARCH_ENABLED")
        if env_value is not None and env_value.strip():
            _warn_env_fallback("FIRECRAWL_SEARCH_ENABLED")
            firecrawl_enabled_value = env_value
    firecrawl_search_enabled = _coerce_bool(firecrawl_enabled_value, False)
    firecrawl_api_key = _coerce_str(
        _get_value(
            data,
            ("search", "firecrawl", "api_key"),
            "FIRECRAWL_API_KEY",
        ),
        "",
    )
    firecrawl_base_url = _normalize_base_url(
        _coerce_str(
            _get_value(
                data,
                ("search", "firecrawl", "base_url"),
                "FIRECRAWL_BASE_URL",
            ),
            "https://api.firecrawl.dev",
        ),
        "https://api.firecrawl.dev",
    )

    deepseek_search_enabled = _coerce_bool(
        _get_value(
            data,
            ("search", "deepseek_search_enabled"),
            "DEEPSEEK_SEARCH_ENABLED",
        ),
        False,
    )
    deepseek_fetch_enabled = _coerce_bool(
        _get_value(
            data,
            ("search", "deepseek_fetch_enabled"),
            "DEEPSEEK_FETCH_ENABLED",
        ),
        False,
    )
    search_fetch_priority = normalize_fetch_priority(
        _get_value(
            data,
            ("search", "fetch_priority"),
            "SEARCH_FETCH_PRIORITY",
        )
    )
    deepseek_search_api_key = _coerce_str(
        _get_value(
            data,
            ("search", "deepseek", "api_key"),
            "DEEPSEEK_SEARCH_API_KEY",
        ),
        "",
    )
    deepseek_search_base_url = _normalize_base_url(
        _coerce_str(
            _get_value(
                data,
                ("search", "deepseek", "base_url"),
                "DEEPSEEK_SEARCH_BASE_URL",
            ),
            "https://api.deepseek.com",
        ),
        "https://api.deepseek.com",
    )
    deepseek_search_localization = _coerce_str(
        _get_value(
            data,
            ("search", "deepseek", "localization"),
            "DEEPSEEK_SEARCH_LOCALIZATION",
        ),
        "",
    )

    search_use_proxy = _coerce_bool(
        _get_value(data, ("search", "use_proxy"), "SEARCH_USE_PROXY"), False
    )
    http_proxy = _coerce_str(
        _get_value(data, ("proxy", "http_proxy"), "http_proxy"), ""
    )
    # TOML 未配置时回退标准 HTTP_PROXY 环境变量（小写键名不走 ENV_REGISTRY）
    if not http_proxy:
        http_proxy = _coerce_str(os.getenv("HTTP_PROXY"), "")
        if http_proxy:
            _warn_env_fallback("HTTP_PROXY")
    https_proxy = _coerce_str(
        _get_value(data, ("proxy", "https_proxy"), "https_proxy"), ""
    )
    if not https_proxy:
        https_proxy = _coerce_str(os.getenv("HTTPS_PROXY"), "")
        if https_proxy:
            _warn_env_fallback("HTTPS_PROXY")

    network_request_timeout = _coerce_float(
        _get_value(
            data,
            ("network", "request_timeout_seconds"),
            "NETWORK_REQUEST_TIMEOUT_SECONDS",
        ),
        30.0,
    )
    if network_request_timeout <= 0:
        network_request_timeout = 480.0

    network_request_retries = _coerce_int(
        _get_value(
            data,
            ("network", "request_retries"),
            "NETWORK_REQUEST_RETRIES",
        ),
        0,
    )
    if network_request_retries < 0:
        network_request_retries = 0
    if network_request_retries > 5:
        network_request_retries = 5

    render_browser_max_concurrency = max(
        0,
        _coerce_int(
            _get_value(
                data,
                ("render", "browser_max_concurrency"),
                "RENDER_BROWSER_MAX_CONCURRENCY",
            ),
            0,
        ),
    )
    render_browser_executable_path = _coerce_str(
        _get_value(
            data,
            ("render", "browser_executable_path"),
            "RENDER_BROWSER_EXECUTABLE_PATH",
        ),
        "",
    )
    render_use_proxy = _coerce_bool(
        _get_value(data, ("render", "use_proxy"), "RENDER_USE_PROXY"), False
    )
    render_long_image_default_width = min(
        _LONG_IMAGE_MAX_WIDTH,
        max(
            _LONG_IMAGE_MIN_WIDTH,
            _coerce_int(
                _get_value(
                    data,
                    ("render", "long_image_default_width"),
                    "RENDER_LONG_IMAGE_DEFAULT_WIDTH",
                ),
                900,
            ),
        ),
    )
    render_long_image_default_padding = min(
        _LONG_IMAGE_MAX_PADDING,
        max(
            0,
            _coerce_int(
                _get_value(
                    data,
                    ("render", "long_image_default_padding"),
                    "RENDER_LONG_IMAGE_DEFAULT_PADDING",
                ),
                28,
            ),
        ),
        (render_long_image_default_width - 1) // 2,
    )

    api_xxapi_base_url = _normalize_base_url(
        _coerce_str(
            _get_value(data, ("api_endpoints", "xxapi_base_url"), "XXAPI_BASE_URL"),
            "https://v2.xxapi.cn",
        ),
        "https://v2.xxapi.cn",
    )
    api_xingzhige_base_url = _normalize_base_url(
        _coerce_str(
            _get_value(
                data,
                ("api_endpoints", "xingzhige_base_url"),
                "XINGZHIGE_BASE_URL",
            ),
            "https://api.xingzhige.com",
        ),
        "https://api.xingzhige.com",
    )
    api_jkyai_base_url = _normalize_base_url(
        _coerce_str(
            _get_value(data, ("api_endpoints", "jkyai_base_url"), "JKYAI_BASE_URL"),
            "https://api.jkyai.top",
        ),
        "https://api.jkyai.top",
    )
    api_seniverse_base_url = _normalize_base_url(
        _coerce_str(
            _get_value(
                data,
                ("api_endpoints", "seniverse_base_url"),
                "SENIVERSE_BASE_URL",
            ),
            "https://api.seniverse.com/v3",
        ),
        "https://api.seniverse.com/v3",
    )

    weather_api_key = _coerce_str(
        _get_value(data, ("weather", "api_key"), "WEATHER_API_KEY"), ""
    )
    xxapi_api_token = _coerce_str(
        _get_value(data, ("xxapi", "api_token"), "XXAPI_API_TOKEN"), ""
    )

    mcp_config_path = _coerce_str(
        _get_value(data, ("mcp", "config_path"), "MCP_CONFIG_PATH"),
        "config/mcp.json",
    )

    # Bilibili 配置
    return {
        "search_priority": search_priority,
        "searxng_url": searxng_url,
        "ai_search_enabled": ai_search_enabled,
        "firecrawl_search_enabled": firecrawl_search_enabled,
        "firecrawl_api_key": firecrawl_api_key,
        "firecrawl_base_url": firecrawl_base_url,
        "deepseek_search_enabled": deepseek_search_enabled,
        "deepseek_fetch_enabled": deepseek_fetch_enabled,
        "search_fetch_priority": search_fetch_priority,
        "deepseek_search_api_key": deepseek_search_api_key,
        "deepseek_search_base_url": deepseek_search_base_url,
        "deepseek_search_localization": deepseek_search_localization,
        "search_use_proxy": search_use_proxy,
        "http_proxy": http_proxy,
        "https_proxy": https_proxy,
        "network_request_timeout": network_request_timeout,
        "network_request_retries": network_request_retries,
        "render_browser_max_concurrency": render_browser_max_concurrency,
        "render_browser_executable_path": render_browser_executable_path,
        "render_use_proxy": render_use_proxy,
        "render_long_image_default_width": render_long_image_default_width,
        "render_long_image_default_padding": render_long_image_default_padding,
        "api_xxapi_base_url": api_xxapi_base_url,
        "api_xingzhige_base_url": api_xingzhige_base_url,
        "api_jkyai_base_url": api_jkyai_base_url,
        "api_seniverse_base_url": api_seniverse_base_url,
        "weather_api_key": weather_api_key,
        "xxapi_api_token": xxapi_api_token,
        "mcp_config_path": mcp_config_path,
    }
