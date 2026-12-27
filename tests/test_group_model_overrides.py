"""Tests for full-parameter per-group model overrides across all 11 LLM models."""

from __future__ import annotations

from typing import Any

import pytest

from Undefined.config import Config
from Undefined.config.parsers import resolve_reply_judge_reviewer_slots
from Undefined.utils.queue_intervals import build_model_queue_intervals

ALL_11_MODELS: tuple[str, ...] = (
    "chat",
    "vision",
    "security",
    "naga",
    "agent",
    "historian",
    "summary",
    "reply_judge",
    "silent_memory",
    "message_polish",
    "search",
)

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
    for kind in ALL_11_MODELS:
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


@pytest.mark.parametrize("kind", ALL_11_MODELS)
def test_all_11_models_parse_full_group_override_and_fallback(kind: str) -> None:
    models = _make_base_models()
    models[kind]["group_models"] = [
        {
            "group_ids": [1001, 1002],
            "model_name": f"{kind}-vip",
            "api_url": f"https://vip-{kind}.example.com/v1",
            "api_key": f"sk-vip-{kind}",
            "max_tokens": 8192,
            "context_window_tokens": 65536,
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
            "request_params": {"temperature": 0.1, "vip_only": 1},
        }
    ]
    cfg = Config.from_mapping({"models": models}, strict=False)
    model_cfg = getattr(cfg, MODEL_ATTRS[kind])

    assert model_cfg.has_group_override(1001) is True
    assert model_cfg.has_group_override(1002) is True
    assert model_cfg.has_group_override(9999) is False

    vip = model_cfg.resolve_for_group(1001)
    assert vip.model_name == f"{kind}-vip"
    assert vip.api_url == f"https://vip-{kind}.example.com/v1"
    assert vip.api_key == f"sk-vip-{kind}"
    assert vip.max_tokens == 8192
    assert vip.context_window_tokens == 65536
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
    assert vip.request_params == {
        "temperature": 0.1,
        "base_flag": True,
        "vip_only": 1,
    }
    if hasattr(vip, "pool"):
        assert vip.pool is None

    fallback = model_cfg.resolve_for_group(9999)
    assert fallback is model_cfg
    assert fallback.model_name == f"{kind}-base"


@pytest.mark.parametrize("kind", ALL_11_MODELS)
def test_group_models_inherit_primary_fields_including_use_proxy(kind: str) -> None:
    models = _make_base_models()
    models[kind]["group_models"] = [
        {"group_ids": [2001], "model_name": f"{kind}-partial"}
    ]
    cfg = Config.from_mapping({"models": models}, strict=False)
    model_cfg = getattr(cfg, MODEL_ATTRS[kind])
    resolved = model_cfg.resolve_for_group(2001)
    assert resolved.model_name == f"{kind}-partial"
    assert resolved.api_url == f"https://{kind}.example.com/v1"
    assert resolved.api_key == f"sk-{kind}"
    assert resolved.use_proxy is True
    assert resolved.request_params == {"temperature": 0.5, "base_flag": True}


@pytest.mark.parametrize("kind", ALL_11_MODELS)
def test_duplicate_group_id_rejected(kind: str) -> None:
    models = _make_base_models()
    models[kind]["group_models"] = [
        {"group_ids": [1001, 1002], "model_name": "m1"},
        {"group_ids": [1002, 1003], "model_name": "m2"},
    ]
    with pytest.raises(ValueError, match="1002"):
        Config.from_mapping({"models": models}, strict=False)


def test_empty_or_invalid_group_ids_rejected() -> None:
    models = _make_base_models()
    models["chat"]["group_models"] = [{"group_ids": [], "model_name": "m1"}]
    with pytest.raises(ValueError, match="group_ids"):
        Config.from_mapping({"models": models}, strict=False)

    models["chat"]["group_models"] = [{"group_ids": [-1], "model_name": "m1"}]
    with pytest.raises(ValueError, match="group_ids"):
        Config.from_mapping({"models": models}, strict=False)


def test_fallback_models_inherit_group_models_when_omitted() -> None:
    cfg = Config.from_mapping(
        {
            "models": {
                "chat": {
                    "api_url": "https://chat.example.com/v1",
                    "api_key": "sk-chat",
                    "model_name": "chat-base",
                    "group_models": [{"group_ids": [111], "model_name": "chat-111"}],
                },
                "agent": {
                    "api_url": "https://agent.example.com/v1",
                    "api_key": "sk-agent",
                    "model_name": "agent-base",
                    "group_models": [{"group_ids": [222], "model_name": "agent-222"}],
                },
            }
        },
        strict=False,
    )
    assert cfg.security_model.resolve_for_group(111).model_name == "chat-111"
    assert cfg.naga_model.resolve_for_group(111).model_name == "chat-111"
    assert cfg.message_polish_model is not None
    assert cfg.message_polish_model.resolve_for_group(111).model_name == "chat-111"
    assert cfg.historian_model.resolve_for_group(222).model_name == "agent-222"
    assert cfg.summary_model.resolve_for_group(222).model_name == "agent-222"
    assert cfg.reply_judge_model is not None
    assert cfg.reply_judge_model.resolve_for_group(222).model_name == "agent-222"
    assert cfg.silent_memory_model is not None
    assert cfg.silent_memory_model.resolve_for_group(222).model_name == "agent-222"


def test_explicit_empty_group_models_stops_inheritance() -> None:
    cfg = Config.from_mapping(
        {
            "models": {
                "agent": {
                    "api_url": "https://agent.example.com/v1",
                    "api_key": "sk-agent",
                    "model_name": "agent-base",
                    "group_models": [{"group_ids": [222], "model_name": "agent-222"}],
                },
                "summary": {
                    "model_name": "summary-base",
                    "group_models": [],
                },
            }
        },
        strict=False,
    )
    assert cfg.summary_model_configured is True
    assert cfg.summary_model.group_models == []
    assert cfg.summary_model.resolve_for_group(222).model_name == "summary-base"


def test_reply_judge_slots_use_group_models_when_no_reviewers() -> None:
    cfg = Config.from_mapping(
        {
            "models": {
                "reply_judge": {
                    "api_url": "https://rj.example.com/v1",
                    "api_key": "sk-rj",
                    "model_name": "rj-base",
                    "group_models": [
                        {"group_ids": [3001], "model_name": "rj-vip"},
                    ],
                },
            },
            "reply_judge": {"enabled": True, "reviewer_count": 2},
        },
        strict=False,
    )
    vip_slots = resolve_reply_judge_reviewer_slots(cfg, group_id=3001)
    assert [(name, m.model_name) for name, m in vip_slots] == [
        ("primary", "rj-vip"),
        ("secondary", "rj-vip"),
    ]
    assert vip_slots[0][1].pool is None


def test_queue_intervals_register_group_models_and_hot_reload() -> None:
    models = _make_base_models()
    models["chat"]["group_models"] = [
        {
            "group_ids": [101],
            "model_name": "chat-fast-101",
            "queue_interval_seconds": 0.2,
        }
    ]
    models["vision"]["group_models"] = [
        {
            "group_ids": [102],
            "model_name": "vision-102",
            "queue_interval_seconds": 0.5,
        }
    ]
    models["reply_judge"]["group_models"] = [
        {
            "group_ids": [103],
            "model_name": "rj-103",
            "queue_interval_seconds": 0.3,
        }
    ]
    cfg = Config.from_mapping(
        {"models": models, "reply_judge": {"enabled": True}},
        strict=False,
    )
    intervals = build_model_queue_intervals(cfg)
    assert intervals["chat-fast-101"] == 0.2
    assert intervals["vision-102"] == 0.5
    assert intervals["rj-103"] == 0.3

    # 热更新原地更新 group_models
    models_updated = _make_base_models()
    models_updated["chat"]["group_models"] = [
        {
            "group_ids": [202],
            "model_name": "chat-202",
            "queue_interval_seconds": 0.4,
        }
    ]
    updated = Config.from_mapping({"models": models_updated}, strict=False)
    changes = cfg.update_from(updated)
    assert "chat_model.group_models" in changes
    assert cfg.chat_model.resolve_for_group(202).model_name == "chat-202"
    assert cfg.chat_model.resolve_for_group(101).model_name == "chat-base"


def test_group_models_reject_bool_and_invalid_strings_in_group_ids() -> None:
    for bad_ids in ([True], [1001, "abc"], ["  "], "1001,bad", 1001):
        models = _make_base_models()
        models["chat"]["group_models"] = [
            {"group_ids": bad_ids, "model_name": "chat-bad"}
        ]
        with pytest.raises(ValueError, match="group_ids"):
            Config.from_mapping({"models": models}, strict=False)


def test_resolve_for_group_deep_copies_nested_request_params() -> None:
    models = _make_base_models()
    models["chat"]["group_models"] = [
        {
            "group_ids": [1001],
            "model_name": "chat-vip",
            "request_params": {"extra_body": {"metadata": {"tier": "vip"}}},
        }
    ]
    cfg = Config.from_mapping({"models": models}, strict=False)
    resolved1 = cfg.chat_model.resolve_for_group(1001)
    resolved1.request_params["extra_body"]["metadata"]["tier"] = "mutated"
    resolved2 = cfg.chat_model.resolve_for_group(1001)
    assert resolved2.request_params["extra_body"]["metadata"]["tier"] == "vip"


def test_config_post_init_clones_agent_pool_and_group_models() -> None:
    models = _make_base_models()
    models["agent"]["group_models"] = [{"group_ids": [1001], "model_name": "agent-vip"}]
    models["agent"]["pool"] = {
        "enabled": True,
        "strategy": "round_robin",
        "models": [{"model_name": "agent-pool-1"}],
    }
    base = Config.from_mapping({"models": models}, strict=False)
    from dataclasses import replace

    cloned = replace(
        base,
        reply_judge_model=None,
        reply_judge_secondary_model=None,
        silent_memory_model=None,
    )
    assert cloned.reply_judge_model is not None
    assert cloned.silent_memory_model is not None
    assert cloned.reply_judge_model.group_models is not base.agent_model.group_models
    assert cloned.silent_memory_model.group_models is not base.agent_model.group_models
    assert cloned.reply_judge_model.pool is not base.agent_model.pool
    assert cloned.silent_memory_model.pool is not base.agent_model.pool


def test_independent_child_model_does_not_inherit_parent_group_models() -> None:
    models = _make_base_models()
    models["chat"]["group_models"] = [
        {"group_ids": [1001], "model_name": "chat-expensive-vip"}
    ]
    models["agent"]["group_models"] = [
        {"group_ids": [1001], "model_name": "agent-expensive-vip"}
    ]
    cfg = Config.from_mapping({"models": models}, strict=False)
    # security / historian / summary / reply_judge / silent_memory / message_polish 均配置了独立模型
    assert cfg.security_model.resolve_for_group(1001).model_name == "security-base"
    assert cfg.naga_model.resolve_for_group(1001).model_name == "naga-base"
    assert cfg.historian_model.resolve_for_group(1001).model_name == "historian-base"
    assert cfg.summary_model.resolve_for_group(1001).model_name == "summary-base"
    assert cfg.reply_judge_model is not None
    assert (
        cfg.reply_judge_model.resolve_for_group(1001).model_name == "reply_judge-base"
    )
    assert cfg.silent_memory_model is not None
    assert (
        cfg.silent_memory_model.resolve_for_group(1001).model_name
        == "silent_memory-base"
    )
    assert cfg.message_polish_model is not None
    assert (
        cfg.message_polish_model.resolve_for_group(1001).model_name
        == "message_polish-base"
    )
