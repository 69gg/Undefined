from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pytest

from Undefined.config import Config
from Undefined.config.search import (
    FETCH_PROVIDER_CRAWL4AI,
    FETCH_PROVIDER_DEEPSEEK,
    SEARCH_TOOL_AI,
    SEARCH_TOOL_DEEPSEEK,
    SEARCH_TOOL_FIRECRAWL,
    SEARCH_TOOL_SEARXNG,
    order_by_priority,
)


_MINIMAL_MAPPING: dict[str, Any] = {
    "onebot": {"ws_url": "ws://127.0.0.1:3001"},
    "models": {
        "chat": {"api_url": "u", "api_key": "k", "model_name": "chat"},
        "vision": {"api_url": "u", "api_key": "k", "model_name": "vision"},
        "agent": {"api_url": "u", "api_key": "k", "model_name": "agent"},
    },
}


def test_search_config_defaults() -> None:
    cfg = Config.from_mapping(_MINIMAL_MAPPING, strict=False)

    assert cfg.search_priority == [
        SEARCH_TOOL_AI,
        SEARCH_TOOL_DEEPSEEK,
        SEARCH_TOOL_FIRECRAWL,
        SEARCH_TOOL_SEARXNG,
    ]
    assert cfg.ai_search_enabled is False
    assert cfg.deepseek_search_enabled is False
    assert cfg.deepseek_fetch_enabled is False
    assert cfg.search_fetch_priority == FETCH_PROVIDER_DEEPSEEK
    assert cfg.deepseek_search_api_key == ""
    assert cfg.deepseek_search_base_url == "https://api.deepseek.com"
    assert cfg.deepseek_search_localization == ""
    assert cfg.firecrawl_search_enabled is False
    assert cfg.firecrawl_api_key == ""
    assert cfg.firecrawl_base_url == "https://api.firecrawl.dev"


def test_order_by_priority_filters_and_appends_default_order() -> None:
    ordered = order_by_priority(
        [SEARCH_TOOL_SEARXNG, SEARCH_TOOL_FIRECRAWL],
        {SEARCH_TOOL_AI, SEARCH_TOOL_FIRECRAWL, SEARCH_TOOL_SEARXNG},
    )

    assert ordered == [
        SEARCH_TOOL_SEARXNG,
        SEARCH_TOOL_FIRECRAWL,
        SEARCH_TOOL_AI,
    ]


def test_search_config_loads_firecrawl_and_priority(tmp_path: Path) -> None:
    config_path = tmp_path / "config.toml"
    config_path.write_text(
        """
[onebot]
ws_url = "ws://127.0.0.1:3001"

[models.chat]
api_url = "u"
api_key = "k"
model_name = "chat"

[models.vision]
api_url = "u"
api_key = "k"
model_name = "vision"

[models.agent]
api_url = "u"
api_key = "k"
model_name = "agent"

[search]
priority = ["web_search", "firecrawl_search", "web_search", "unknown"]
ai_search_enabled = true
firecrawl_search_enabled = true

[search.firecrawl]
api_key = "fc-test"
base_url = "https://firecrawl.internal/"
""",
        encoding="utf-8",
    )

    cfg = Config.load(config_path, strict=False)

    assert cfg.search_priority == [
        SEARCH_TOOL_SEARXNG,
        SEARCH_TOOL_FIRECRAWL,
        SEARCH_TOOL_AI,
        SEARCH_TOOL_DEEPSEEK,
    ]
    assert cfg.ai_search_enabled is True
    assert cfg.firecrawl_search_enabled is True
    assert cfg.firecrawl_api_key == "fc-test"
    assert cfg.firecrawl_base_url == "https://firecrawl.internal"


def test_search_config_accepts_legacy_firecrawl_enabled() -> None:
    cfg = Config.from_mapping(
        {
            **_MINIMAL_MAPPING,
            "search": {"firecrawl": {"enabled": True}},
        },
        strict=False,
    )

    assert cfg.firecrawl_search_enabled is True


def test_search_config_prefers_new_firecrawl_switch_over_legacy() -> None:
    cfg = Config.from_mapping(
        {
            **_MINIMAL_MAPPING,
            "search": {
                "firecrawl_search_enabled": False,
                "firecrawl": {"enabled": True},
            },
        },
        strict=False,
    )

    assert cfg.firecrawl_search_enabled is False


def test_search_config_prefers_legacy_firecrawl_switch_over_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FIRECRAWL_SEARCH_ENABLED", "false")
    cfg = Config.from_mapping(
        {
            **_MINIMAL_MAPPING,
            "search": {"firecrawl": {"enabled": True}},
        },
        strict=False,
    )

    assert cfg.firecrawl_search_enabled is True


def test_search_config_env_vars(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "SEARCH_PRIORITY",
        "firecrawl_search,web_search,invalid,firecrawl_search",
    )
    monkeypatch.setenv("AI_SEARCH_ENABLED", "true")
    monkeypatch.setenv("FIRECRAWL_SEARCH_ENABLED", "true")
    monkeypatch.setenv("FIRECRAWL_API_KEY", "fc-env")
    monkeypatch.setenv("FIRECRAWL_BASE_URL", "https://firecrawl.env")

    cfg = Config.from_mapping(_MINIMAL_MAPPING, strict=False)

    assert cfg.search_priority == [
        SEARCH_TOOL_FIRECRAWL,
        SEARCH_TOOL_SEARXNG,
        SEARCH_TOOL_AI,
        SEARCH_TOOL_DEEPSEEK,
    ]
    assert cfg.ai_search_enabled is True
    assert cfg.firecrawl_search_enabled is True
    assert cfg.firecrawl_api_key == "fc-env"
    assert cfg.firecrawl_base_url == "https://firecrawl.env"


def test_search_config_legacy_grok_toml_fallback_and_warnings(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING)
    cfg = Config.from_mapping(
        {
            **_MINIMAL_MAPPING,
            "search": {
                "priority": ["grok_search", "web_search"],
                "grok_search_enabled": True,
            },
            "models": {
                **_MINIMAL_MAPPING["models"],
                "grok": {
                    "api_url": "https://legacy.example/v1",
                    "api_key": "sk-legacy",
                    "model_name": "legacy-search-model",
                    "max_tokens": 4096,
                    "request_params": {"temperature": 0.2},
                    "group_models": [
                        {"group_ids": [1001], "model_name": "legacy-group-model"}
                    ],
                    "private_models": [
                        {"private_ids": [2001], "model_name": "legacy-private-model"}
                    ],
                },
            },
        },
        strict=False,
    )

    assert cfg.search_priority == [
        SEARCH_TOOL_AI,
        SEARCH_TOOL_SEARXNG,
        SEARCH_TOOL_DEEPSEEK,
        SEARCH_TOOL_FIRECRAWL,
    ]
    assert cfg.ai_search_enabled is True
    assert cfg.grok_search_enabled is True
    assert cfg.search_model.api_url == "https://legacy.example/v1"
    assert cfg.search_model.api_key == "sk-legacy"
    assert cfg.search_model.model_name == "legacy-search-model"
    assert cfg.search_model.max_tokens == 4096
    assert cfg.search_model.request_params == {"temperature": 0.2}
    assert cfg.search_model.resolve_for_group(1001).model_name == "legacy-group-model"
    assert (
        cfg.search_model.resolve_for_private(2001).model_name == "legacy-private-model"
    )
    assert cfg.grok_model is cfg.search_model

    warning_text = "\n".join(rec.message for rec in caplog.records)
    assert "grok_search" in warning_text
    assert "search.grok_search_enabled" in warning_text
    assert "[models.grok]" in warning_text


def test_search_config_prefers_models_search_over_legacy_grok(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GROK_MODEL_NAME", "env-legacy")
    monkeypatch.setenv("GROK_SEARCH_ENABLED", "true")
    cfg = Config.from_mapping(
        {
            **_MINIMAL_MAPPING,
            "search": {
                "ai_search_enabled": False,
                "grok_search_enabled": True,
            },
            "models": {
                **_MINIMAL_MAPPING["models"],
                "search": {
                    "api_url": "https://new.example/v1",
                    "api_key": "sk-new",
                    "model_name": "new-search-model",
                },
                "grok": {
                    "api_url": "https://old.example/v1",
                    "api_key": "sk-old",
                    "model_name": "old-search-model",
                },
            },
        },
        strict=False,
    )

    assert cfg.ai_search_enabled is False
    assert cfg.search_model.api_url == "https://new.example/v1"
    assert cfg.search_model.api_key == "sk-new"
    assert cfg.search_model.model_name == "new-search-model"


def test_search_config_loads_deepseek_toml_and_fetch_priority(tmp_path: Path) -> None:
    config_path = tmp_path / "config.toml"
    config_path.write_text(
        """
[onebot]
ws_url = "ws://127.0.0.1:3001"

[models.chat]
api_url = "u"
api_key = "k"
model_name = "chat"

[models.vision]
api_url = "u"
api_key = "k"
model_name = "vision"

[models.agent]
api_url = "u"
api_key = "k"
model_name = "agent"

[search]
priority = ["deepseek_search", "web_search"]
deepseek_search_enabled = true
deepseek_fetch_enabled = true
fetch_priority = "crawl4ai"

[search.deepseek]
api_key = "sk-ds-toml"
base_url = "https://ds.internal/"
localization = "1.2.3.4"
""",
        encoding="utf-8",
    )

    cfg = Config.load(config_path, strict=False)

    assert cfg.search_priority == [
        SEARCH_TOOL_DEEPSEEK,
        SEARCH_TOOL_SEARXNG,
        SEARCH_TOOL_AI,
        SEARCH_TOOL_FIRECRAWL,
    ]
    assert cfg.deepseek_search_enabled is True
    assert cfg.deepseek_fetch_enabled is True
    assert cfg.search_fetch_priority == FETCH_PROVIDER_CRAWL4AI
    assert cfg.deepseek_search_api_key == "sk-ds-toml"
    assert cfg.deepseek_search_base_url == "https://ds.internal"
    assert cfg.deepseek_search_localization == "1.2.3.4"


def test_search_config_deepseek_env_and_invalid_fetch_priority(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEEPSEEK_SEARCH_ENABLED", "true")
    monkeypatch.setenv("DEEPSEEK_FETCH_ENABLED", "true")
    monkeypatch.setenv("SEARCH_FETCH_PRIORITY", "invalid_engine")
    monkeypatch.setenv("DEEPSEEK_SEARCH_API_KEY", "sk-ds-env")
    monkeypatch.setenv("DEEPSEEK_SEARCH_BASE_URL", "https://ds.env/")
    monkeypatch.setenv("DEEPSEEK_SEARCH_LOCALIZATION", "8.8.8.8")

    cfg = Config.from_mapping(_MINIMAL_MAPPING, strict=False)

    assert cfg.deepseek_search_enabled is True
    assert cfg.deepseek_fetch_enabled is True
    assert cfg.search_fetch_priority == FETCH_PROVIDER_DEEPSEEK
    assert cfg.deepseek_search_api_key == "sk-ds-env"
    assert cfg.deepseek_search_base_url == "https://ds.env"
    assert cfg.deepseek_search_localization == "8.8.8.8"
