"""Tests for full-parameter per-private-chat model overrides across the 9 private-capable LLM models."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest

from Undefined.config import Config
from Undefined.config.hot_reload import HotReloadContext, apply_config_updates
from Undefined.utils.queue_intervals import build_model_queue_intervals

PRIVATE_SUPPORTED_9_MODELS: tuple[str, ...] = (
    "chat",
    "vision",
    "security",
    "naga",
    "agent",
    "historian",
    "summary",
    "message_polish",
    "search",
)

GROUP_ONLY_MODELS: tuple[str, ...] = ("reply_judge", "silent_memory")

MODEL_ATTRS: dict[str, str] = {
    "chat": "chat_model",
    "vision": "vision_model",
    "security": "security_model",
    "naga": "naga_model",
    "agent": "agent_model",
    "historian": "historian_model",
    "summary": "summary_model",
    "reply_judge": "reply_judge_model",
    "silent_memory": "silent_memory_model",
    "message_polish": "message_polish_model",
    "search": "search_model",
}


def _make_base_models() -> dict[str, dict[str, Any]]:
    models: dict[str, dict[str, Any]] = {}
    for kind in (*PRIVATE_SUPPORTED_9_MODELS, *GROUP_ONLY_MODELS):
        models[kind] = {
            "api_url": f"https://{kind}.example.com/v1",
            "api_key": f"sk-{kind}",
            "model_name": f"{kind}-base",
            "max_tokens": 4096,
            "context_window_tokens": 16384,
            "queue_interval_seconds": 1.0,
            "use_proxy": True,
            "api_mode": "openai.chat_completions",
            "request_params": {"temperature": 0.5, "base_flag": True},
        }
    return models


@pytest.mark.parametrize("kind", PRIVATE_SUPPORTED_9_MODELS)
def test_all_9_models_parse_full_private_override_and_fallback(kind: str) -> None:
    models = _make_base_models()
    models[kind]["private_models"] = [
        {
            "private_ids": [10001, 10002],
            "model_name": f"{kind}-private-vip",
            "api_url": f"https://priv-{kind}.example.com/v1",
            "api_key": f"sk-priv-{kind}",
            "max_tokens": 16384,
            "context_window_tokens": 131072,
            "queue_interval_seconds": 0.25,
            "api_mode": "openai.responses",
            "thinking_param_enabled": False,
            "thinking_enabled": True,
            "thinking_budget_tokens": 12000,
            "thinking_include_budget": False,
            "thinking_tool_call_compat": False,
            "reasoning_content_replay": False,
            "system_prompt_as_user": True,
            "responses_tool_choice_compat": True,
            "responses_force_stateless_replay": True,
            "prompt_cache_enabled": False,
            "reasoning_enabled": True,
            "reasoning_effort": "high",
            "stream_enabled": True,
            "use_proxy": False,
            "request_params": {"temperature": 0.1, "priv_only": 1},
        }
    ]
    cfg = Config.from_mapping({"models": models}, strict=False)
    model_cfg = getattr(cfg, MODEL_ATTRS[kind])

    assert model_cfg.has_private_override(10001) is True
    assert model_cfg.has_private_override(10002) is True
    assert model_cfg.has_private_override(99999) is False

    vip = model_cfg.resolve_for_private(10001)
    assert vip.model_name == f"{kind}-private-vip"
    assert vip.api_url == f"https://priv-{kind}.example.com/v1"
    assert vip.api_key == f"sk-priv-{kind}"
    assert vip.max_tokens == 16384
    assert vip.context_window_tokens == 131072
    assert vip.queue_interval_seconds == 0.25
    assert vip.api_mode == "openai.responses"
    assert vip.thinking_param_enabled is False
    assert vip.thinking_enabled is True
    assert vip.thinking_budget_tokens == 12000
    assert vip.thinking_include_budget is False
    assert vip.thinking_tool_call_compat is False
    assert vip.reasoning_content_replay is False
    assert vip.system_prompt_as_user is True
    assert vip.responses_tool_choice_compat is True
    assert vip.responses_force_stateless_replay is True
    assert vip.prompt_cache_enabled is False
    assert vip.reasoning_enabled is True
    assert vip.reasoning_effort == "high"
    assert vip.stream_enabled is True
    assert vip.use_proxy is False
    assert vip.request_params == {"temperature": 0.1, "base_flag": True, "priv_only": 1}
    assert vip.private_models == []
    assert vip.group_models == []

    assert model_cfg.resolve_for_private(99999) is model_cfg
    assert model_cfg.resolve_for_private(None) is model_cfg
    assert model_cfg.resolve_for_private(0) is model_cfg


def test_group_ids_and_private_ids_are_independent_for_same_numeric_id() -> None:
    models = _make_base_models()
    models["chat"]["group_models"] = [
        {"group_ids": [123456], "model_name": "chat-group-123456"}
    ]
    models["chat"]["private_models"] = [
        {"private_ids": [123456], "model_name": "chat-private-123456"}
    ]
    cfg = Config.from_mapping({"models": models}, strict=False)

    assert cfg.chat_model.resolve_for_group(123456).model_name == "chat-group-123456"
    assert (
        cfg.chat_model.resolve_for_private(123456).model_name == "chat-private-123456"
    )


@pytest.mark.parametrize(
    "bad_entry",
    [
        {"model_name": "missing-ids"},
        {"private_ids": [], "model_name": "empty-ids"},
        {"private_ids": [0], "model_name": "zero-id"},
        {"private_ids": [-1], "model_name": "negative-id"},
        {"private_ids": [True], "model_name": "bool-id"},
        {"private_ids": ["abc"], "model_name": "str-id"},
        {"private_ids": ["10_001"], "model_name": "underscore-id"},
        {"private_ids": "10001, ,10002", "model_name": "blank-item"},
    ],
)
def test_private_models_rejects_invalid_private_ids(bad_entry: dict[str, Any]) -> None:
    models = _make_base_models()
    models["chat"]["private_models"] = [bad_entry]
    with pytest.raises(ValueError, match="private_ids"):
        Config.from_mapping({"models": models}, strict=False)


def test_private_models_rejects_duplicate_private_id_across_entries() -> None:
    models = _make_base_models()
    models["chat"]["private_models"] = [
        {"private_ids": [10001, 10002], "model_name": "m1"},
        {"private_ids": [10002, 10003], "model_name": "m2"},
    ]
    with pytest.raises(ValueError, match="重复配置"):
        Config.from_mapping({"models": models}, strict=False)


def test_fallback_inheritance_and_group_only_exclusion() -> None:
    data: dict[str, Any] = {
        "models": {
            "chat": {
                "api_url": "https://chat.example.com/v1",
                "api_key": "sk-chat",
                "model_name": "chat-base",
                "private_models": [
                    {"private_ids": [20001], "model_name": "chat-priv-20001"}
                ],
            },
            "agent": {
                "api_url": "https://agent.example.com/v1",
                "api_key": "sk-agent",
                "model_name": "agent-base",
                "private_models": [
                    {"private_ids": [30001], "model_name": "agent-priv-30001"}
                ],
            },
        }
    }
    cfg = Config.from_mapping(data, strict=False)

    # security -> chat, naga -> security, message_polish -> chat
    assert cfg.security_model.resolve_for_private(20001).model_name == "chat-priv-20001"
    assert cfg.naga_model.resolve_for_private(20001).model_name == "chat-priv-20001"
    assert (
        cfg.message_polish_model is not None
        and cfg.message_polish_model.resolve_for_private(20001).model_name
        == "chat-priv-20001"
    )

    # historian / summary -> agent
    assert (
        cfg.historian_model.resolve_for_private(30001).model_name == "agent-priv-30001"
    )
    assert cfg.summary_model.resolve_for_private(30001).model_name == "agent-priv-30001"

    # reply_judge & silent_memory 不继承也不启用 private_models
    assert cfg.reply_judge_model is not None
    assert cfg.reply_judge_model.private_models == []
    assert cfg.silent_memory_model is not None
    assert cfg.silent_memory_model.private_models == []


def test_explicit_empty_or_custom_child_clears_inherited_private_models() -> None:
    data: dict[str, Any] = {
        "models": {
            "chat": {
                "api_url": "https://chat.example.com/v1",
                "api_key": "sk-chat",
                "model_name": "chat-base",
                "private_models": [
                    {"private_ids": [20001], "model_name": "chat-priv-20001"}
                ],
            },
            "security": {
                "private_models": [],
            },
            "message_polish": {
                "model_name": "polish-custom",
            },
        }
    }
    cfg = Config.from_mapping(data, strict=False)
    assert cfg.security_model.private_models == []
    assert cfg.message_polish_model is not None
    assert cfg.message_polish_model.private_models == []


def test_queue_intervals_register_all_9_private_models() -> None:
    models = _make_base_models()
    for idx, kind in enumerate(PRIVATE_SUPPORTED_9_MODELS, start=1):
        models[kind]["private_models"] = [
            {
                "private_ids": [50000 + idx],
                "model_name": f"{kind}-priv-q",
                "queue_interval_seconds": 0.1 * idx,
            }
        ]
    cfg = Config.from_mapping(
        {
            "models": models,
            "message_polish": {"enabled": True},
        },
        strict=False,
    )
    intervals = build_model_queue_intervals(cfg)
    for idx, kind in enumerate(PRIVATE_SUPPORTED_9_MODELS, start=1):
        assert intervals[f"{kind}-priv-q"] == pytest.approx(0.1 * idx)


def test_hot_reload_refreshes_queue_intervals_and_security_on_private_and_naga_changes() -> (
    None
):
    cfg = Config.from_mapping(_make_base_models_payload(), strict=False)
    ai_client = MagicMock()
    queue_manager = MagicMock()
    config_manager = MagicMock()
    security_service = MagicMock()

    ctx = HotReloadContext(
        ai_client=ai_client,
        queue_manager=queue_manager,
        config_manager=config_manager,
        security_service=security_service,
    )

    apply_config_updates(
        cfg,
        {"chat_model.private_models": ([], ["new"])},
        ctx,
    )
    assert queue_manager.update_model_intervals.called
    assert ai_client.apply_model_configs.called

    queue_manager.reset_mock()
    ai_client.reset_mock()
    security_service.reset_mock()

    apply_config_updates(
        cfg,
        {"naga_model.private_models": ([], ["new"])},
        ctx,
    )
    assert queue_manager.update_model_intervals.called
    assert security_service.apply_config.called
    assert ai_client.apply_runtime_config.called


def _make_base_models_payload() -> dict[str, Any]:
    return {"models": _make_base_models()}


def test_private_models_ignored_on_group_only_sections_even_if_present() -> None:
    models = _make_base_models()
    models["reply_judge"]["private_models"] = [
        {"private_ids": [10001], "model_name": "should-not-load"}
    ]
    models["silent_memory"]["private_models"] = [
        {"private_ids": [10001], "model_name": "should-not-load"}
    ]
    cfg = Config.from_mapping({"models": models}, strict=False)
    assert cfg.reply_judge_model is not None
    assert cfg.reply_judge_model.private_models == []
    assert cfg.silent_memory_model is not None
    assert cfg.silent_memory_model.private_models == []
    _ = SimpleNamespace()


def test_historian_and_summary_non_identity_section_keeps_inherited_overrides() -> None:
    data: dict[str, Any] = {
        "models": {
            "agent": {
                "api_url": "https://agent.example.com/v1",
                "api_key": "sk-agent",
                "model_name": "agent-base",
                "group_models": [{"group_ids": [1001], "model_name": "agent-g"}],
                "private_models": [{"private_ids": [20001], "model_name": "agent-p"}],
            },
            "historian": {"max_tokens": 2048},
            "summary": {"queue_interval_seconds": 0.5},
        }
    }
    cfg = Config.from_mapping(data, strict=False)
    assert cfg.historian_model.resolve_for_group(1001).model_name == "agent-g"
    assert cfg.historian_model.resolve_for_private(20001).model_name == "agent-p"
    assert cfg.summary_model.resolve_for_group(1001).model_name == "agent-g"
    assert cfg.summary_model.resolve_for_private(20001).model_name == "agent-p"


def test_update_from_deepcopies_nested_private_models_and_detects_second_diff() -> None:
    cfg_a = Config.from_mapping(_make_base_models_payload(), strict=False)
    payload_b = _make_base_models_payload()
    payload_b["models"]["chat"]["private_models"] = [
        {"private_ids": [10001], "model_name": "priv-v1"}
    ]
    cfg_b = Config.from_mapping(payload_b, strict=False)

    changes1 = cfg_a.update_from(cfg_b)
    assert "chat_model.private_models" in changes1
    assert cfg_a.chat_model.private_models is not cfg_b.chat_model.private_models

    # 修改 cfg_b 后再次 update_from 仍必须检测到变更
    cfg_b.chat_model.private_models[0].model_name = "priv-v2"
    changes2 = cfg_a.update_from(cfg_b)
    assert "chat_model.private_models" in changes2
    assert cfg_a.chat_model.resolve_for_private(10001).model_name == "priv-v2"


def test_anthropic_override_from_openai_zero_max_tokens_gets_positive_default() -> None:
    models = _make_base_models()
    models["chat"]["max_tokens"] = 0
    models["chat"]["private_models"] = [
        {
            "private_ids": [10001],
            "model_name": "claude-sonnet-4",
            "api_mode": "anthropic.messages",
        }
    ]
    cfg = Config.from_mapping({"models": models}, strict=False)
    priv = cfg.chat_model.resolve_for_private(10001)
    assert priv.max_tokens == 8192
