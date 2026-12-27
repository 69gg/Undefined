"""Tests for reply_judge, silent_memory, and message_polish config support."""

from __future__ import annotations

import tomllib
from dataclasses import fields
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from Undefined.config import Config
from Undefined.config.env_registry import ENV_REGISTRY
from Undefined.config.hot_reload import (
    HotReloadContext,
    _MODEL_NAME_KEYS,
    _QUEUE_INTERVAL_KEYS,
    _RUNTIME_AI_MODEL_CONFIG_PREFIXES,
    _needs_queue_interval_update,
    _needs_runtime_ai_model_update,
    apply_config_updates,
)
from Undefined.config.models import (
    AgentModelConfig,
    ChatModelConfig,
    MessagePolishConfig,
    ModelPool,
    ModelPoolEntry,
    ReplyJudgeConfig,
)
from Undefined.utils.queue_intervals import build_model_queue_intervals


def _base_mapping() -> dict[str, Any]:
    return {
        "core": {"bot_qq": 10001, "superadmin_qq": 20002},
        "onebot": {"ws_url": "ws://127.0.0.1:3001"},
        "models": {
            "chat": {
                "api_url": "https://chat.example/v1",
                "api_key": "chat-key",
                "model_name": "chat-main",
                "max_tokens": 4096,
                "context_window_tokens": 16384,
                "queue_interval_seconds": 1.5,
                "use_proxy": True,
                "api_mode": "openai.responses",
                "thinking_enabled": True,
                "thinking_budget_tokens": 1024,
                "reasoning_enabled": True,
                "reasoning_effort": "high",
                "stream_enabled": True,
                "request_params": {"temperature": 0.7},
                "pool": {
                    "enabled": True,
                    "strategy": "round_robin",
                    "models": [
                        {
                            "api_url": "https://pool.example/v1",
                            "api_key": "pool-key",
                            "model_name": "chat-pool-a",
                            "max_tokens": 2048,
                        }
                    ],
                },
            },
            "vision": {
                "api_url": "https://vision.example/v1",
                "api_key": "vision-key",
                "model_name": "vision-main",
            },
            "agent": {
                "api_url": "https://agent.example/v1",
                "api_key": "agent-key",
                "model_name": "agent-main",
                "max_tokens": 8192,
                "context_window_tokens": 32768,
                "queue_interval_seconds": 2.0,
                "use_proxy": True,
                "api_mode": "anthropic.messages",
                "thinking_enabled": True,
                "thinking_budget_tokens": 4096,
                "thinking_include_budget": False,
                "thinking_tool_call_compat": False,
                "reasoning_content_replay": False,
                "system_prompt_as_user": True,
                "responses_tool_choice_compat": True,
                "responses_force_stateless_replay": True,
                "prompt_cache_enabled": False,
                "reasoning_enabled": True,
                "reasoning_effort": "low",
                "stream_enabled": True,
                "request_params": {"top_p": 0.9},
            },
        },
    }


def _manual_config(base: Config) -> Config:
    skip_fields = {
        "reply_judge",
        "message_polish",
        "reply_judge_model",
        "reply_judge_secondary_model",
        "silent_memory_model",
        "message_polish_model",
    }
    kwargs: dict[str, Any] = {}
    for item in fields(Config):
        if not item.init or item.name in skip_fields:
            continue
        kwargs[item.name] = getattr(base, item.name)
    return Config(**kwargs)


def test_defaults_and_fallback_chains() -> None:
    cfg = Config.from_mapping(_base_mapping())

    assert cfg.reply_judge == ReplyJudgeConfig(
        enabled=False,
        timeout_seconds=30.0,
        max_tool_iterations=2,
        recent_messages_limit=12,
        silent_memory_timeout_seconds=45.0,
        silent_memory_max_tool_iterations=3,
    )
    assert cfg.message_polish == MessagePolishConfig(
        enabled=False,
        timeout_seconds=30.0,
        max_tool_iterations=2,
        recent_messages_limit=8,
    )
    assert cfg.reply_judge_enabled() is False
    assert cfg.message_polish_enabled() is False

    assert cfg.reply_judge_model is not None
    assert cfg.reply_judge_secondary_model is not None
    assert cfg.silent_memory_model is not None
    assert cfg.message_polish_model is not None

    # Fallback chains: reply_judge -> agent, secondary -> reply_judge, silent_memory -> agent
    assert cfg.reply_judge_model == cfg.agent_model
    assert cfg.reply_judge_model is not cfg.agent_model
    assert cfg.reply_judge_secondary_model == cfg.reply_judge_model
    assert cfg.reply_judge_secondary_model is not cfg.reply_judge_model
    assert cfg.silent_memory_model == cfg.agent_model
    assert cfg.silent_memory_model is not cfg.agent_model

    # message_polish -> chat (converted to AgentModelConfig with cloned pool)
    assert isinstance(cfg.message_polish_model, AgentModelConfig)
    assert cfg.message_polish_model.api_url == cfg.chat_model.api_url
    assert cfg.message_polish_model.api_key == cfg.chat_model.api_key
    assert cfg.message_polish_model.model_name == cfg.chat_model.model_name
    assert cfg.message_polish_model.max_tokens == cfg.chat_model.max_tokens
    assert (
        cfg.message_polish_model.context_window_tokens
        == cfg.chat_model.context_window_tokens
    )
    assert (
        cfg.message_polish_model.queue_interval_seconds
        == cfg.chat_model.queue_interval_seconds
    )
    assert cfg.message_polish_model.use_proxy == cfg.chat_model.use_proxy
    assert cfg.message_polish_model.api_mode == cfg.chat_model.api_mode
    assert cfg.message_polish_model.thinking_enabled == cfg.chat_model.thinking_enabled
    assert (
        cfg.message_polish_model.thinking_budget_tokens
        == cfg.chat_model.thinking_budget_tokens
    )
    assert (
        cfg.message_polish_model.reasoning_enabled == cfg.chat_model.reasoning_enabled
    )
    assert cfg.message_polish_model.reasoning_effort == cfg.chat_model.reasoning_effort
    assert cfg.message_polish_model.stream_enabled == cfg.chat_model.stream_enabled
    assert cfg.message_polish_model.request_params == cfg.chat_model.request_params
    assert cfg.message_polish_model.pool == cfg.chat_model.pool
    assert cfg.message_polish_model.pool is not cfg.chat_model.pool


def test_dedicated_heterogeneous_model_configs() -> None:
    data = _base_mapping()
    data["reply_judge"] = {
        "enabled": True,
        "timeout_seconds": 18.5,
        "max_tool_iterations": 4,
        "recent_messages_limit": 20,
        "silent_memory_timeout_seconds": 60.0,
        "silent_memory_max_tool_iterations": 5,
    }
    data["message_polish"] = {
        "enabled": True,
        "timeout_seconds": 12.0,
        "max_tool_iterations": 1,
        "recent_messages_limit": 6,
    }
    data["models"]["reply_judge"] = {
        "api_url": "https://judge1.example/v1",
        "api_key": "judge1-key",
        "model_name": "judge-primary",
        "max_tokens": 2048,
        "context_window_tokens": 64000,
        "queue_interval_seconds": 0.5,
        "api_mode": "openai.chat_completions",
        "thinking_param_enabled": False,
        "thinking_enabled": True,
        "thinking_budget_tokens": 512,
        "thinking_include_budget": True,
        "thinking_tool_call_compat": True,
        "reasoning_content_replay": True,
        "system_prompt_as_user": False,
        "responses_tool_choice_compat": False,
        "responses_force_stateless_replay": False,
        "prompt_cache_enabled": True,
        "reasoning_enabled": True,
        "reasoning_effort": "medium",
        "stream_enabled": False,
        "use_proxy": False,
        "request_params": {"temperature": 0.1},
    }
    data["models"]["reply_judge_secondary"] = {
        "api_url": "https://judge2.example/v1",
        "api_key": "judge2-key",
        "model_name": "judge-secondary",
        "queue_interval_seconds": 0.25,
        "api_mode": "anthropic.messages",
        "thinking_enabled": False,
        "reasoning_effort": "high",
        "use_proxy": True,
        "request_params": {"temperature": 0.2},
    }
    data["models"]["silent_memory"] = {
        "api_url": "https://silent.example/v1",
        "api_key": "silent-key",
        "model_name": "silent-extractor",
        "max_tokens": 3000,
        "queue_interval_seconds": 3.0,
        "request_params": {"seed": 42},
    }
    data["models"]["message_polish"] = {
        "api_url": "https://polish.example/v1",
        "api_key": "polish-key",
        "model_name": "polish-persona",
        "max_tokens": 1024,
        "queue_interval_seconds": 0.0,
        "request_params": {"temperature": 0.9},
    }

    cfg = Config.from_mapping(data)

    assert cfg.reply_judge_enabled() is True
    assert cfg.message_polish_enabled() is True
    assert cfg.reply_judge.timeout_seconds == 18.5
    assert cfg.reply_judge.silent_memory_max_tool_iterations == 5
    assert cfg.message_polish.recent_messages_limit == 6

    assert cfg.reply_judge_model is not None
    assert cfg.reply_judge_model.model_name == "judge-primary"
    assert cfg.reply_judge_model.api_mode == "openai.chat_completions"
    assert cfg.reply_judge_model.thinking_param_enabled is False
    assert cfg.reply_judge_model.thinking_budget_tokens == 512
    assert cfg.reply_judge_model.reasoning_effort == "medium"
    assert cfg.reply_judge_model.use_proxy is False
    assert cfg.reply_judge_model.request_params == {"top_p": 0.9, "temperature": 0.1}

    assert cfg.reply_judge_secondary_model is not None
    assert cfg.reply_judge_secondary_model.model_name == "judge-secondary"
    assert cfg.reply_judge_secondary_model.api_mode == "anthropic.messages"
    assert cfg.reply_judge_secondary_model.thinking_enabled is False
    assert cfg.reply_judge_secondary_model.reasoning_effort == "high"
    assert cfg.reply_judge_secondary_model.use_proxy is True
    assert cfg.reply_judge_secondary_model.request_params == {
        "top_p": 0.9,
        "temperature": 0.2,
    }

    assert cfg.silent_memory_model is not None
    assert cfg.silent_memory_model.model_name == "silent-extractor"
    assert cfg.silent_memory_model.queue_interval_seconds == 3.0
    assert cfg.silent_memory_model.request_params == {"top_p": 0.9, "seed": 42}
    assert cfg.silent_memory_model.use_proxy is True

    assert cfg.message_polish_model is not None
    assert cfg.message_polish_model.model_name == "polish-persona"
    assert cfg.message_polish_model.queue_interval_seconds == 0.0
    assert cfg.message_polish_model.pool == cfg.chat_model.pool
    assert cfg.message_polish_model.pool is not cfg.chat_model.pool
    assert cfg.message_polish_model.request_params == {"temperature": 0.9}
    assert cfg.message_polish_model.use_proxy is True


def test_env_only_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REPLY_JUDGE_ENABLED", "true")
    monkeypatch.setenv("REPLY_JUDGE_TIMEOUT_SECONDS", "22.5")
    monkeypatch.setenv("REPLY_JUDGE_MAX_TOOL_ITERATIONS", "3")
    monkeypatch.setenv("REPLY_JUDGE_RECENT_MESSAGES_LIMIT", "15")
    monkeypatch.setenv("REPLY_JUDGE_SILENT_MEMORY_TIMEOUT_SECONDS", "55")
    monkeypatch.setenv("REPLY_JUDGE_SILENT_MEMORY_MAX_TOOL_ITERATIONS", "4")
    monkeypatch.setenv("MESSAGE_POLISH_ENABLED", "1")
    monkeypatch.setenv("MESSAGE_POLISH_TIMEOUT_SECONDS", "19")
    monkeypatch.setenv("MESSAGE_POLISH_MAX_TOOL_ITERATIONS", "1")
    monkeypatch.setenv("MESSAGE_POLISH_RECENT_MESSAGES_LIMIT", "5")

    monkeypatch.setenv("REPLY_JUDGE_MODEL_API_URL", "https://env-j1.example/v1")
    monkeypatch.setenv("REPLY_JUDGE_MODEL_API_KEY", "env-j1-key")
    monkeypatch.setenv("REPLY_JUDGE_MODEL_NAME", "env-j1")
    monkeypatch.setenv("REPLY_JUDGE_MODEL_QUEUE_INTERVAL", "0.75")
    monkeypatch.setenv("REPLY_JUDGE_MODEL_USE_PROXY", "false")
    monkeypatch.setenv("REPLY_JUDGE_SECONDARY_MODEL_NAME", "env-j2")
    monkeypatch.setenv("REPLY_JUDGE_SECONDARY_MODEL_THINKING_ENABLED", "false")
    monkeypatch.setenv("SILENT_MEMORY_MODEL_NAME", "env-sm")
    monkeypatch.setenv("SILENT_MEMORY_MODEL_REASONING_EFFORT", "high")
    monkeypatch.setenv("MESSAGE_POLISH_MODEL_NAME", "env-mp")
    monkeypatch.setenv("MESSAGE_POLISH_MODEL_STREAM_ENABLED", "false")

    cfg = Config.from_mapping(_base_mapping())

    assert cfg.reply_judge == ReplyJudgeConfig(
        enabled=True,
        timeout_seconds=22.5,
        max_tool_iterations=3,
        recent_messages_limit=15,
        silent_memory_timeout_seconds=55.0,
        silent_memory_max_tool_iterations=4,
    )
    assert cfg.message_polish == MessagePolishConfig(
        enabled=True,
        timeout_seconds=19.0,
        max_tool_iterations=1,
        recent_messages_limit=5,
    )
    assert cfg.reply_judge_model is not None
    assert cfg.reply_judge_model.api_url == "https://env-j1.example/v1"
    assert cfg.reply_judge_model.api_key == "env-j1-key"
    assert cfg.reply_judge_model.model_name == "env-j1"
    assert cfg.reply_judge_model.queue_interval_seconds == 0.75
    assert cfg.reply_judge_model.use_proxy is False

    assert cfg.reply_judge_secondary_model is not None
    assert cfg.reply_judge_secondary_model.model_name == "env-j2"
    assert cfg.reply_judge_secondary_model.api_url == "https://env-j1.example/v1"
    assert cfg.reply_judge_secondary_model.thinking_enabled is False

    assert cfg.silent_memory_model is not None
    assert cfg.silent_memory_model.model_name == "env-sm"
    assert cfg.silent_memory_model.reasoning_effort == "high"

    assert cfg.message_polish_model is not None
    assert cfg.message_polish_model.model_name == "env-mp"
    assert cfg.message_polish_model.stream_enabled is False
    assert cfg.message_polish_model.pool == cfg.chat_model.pool
    assert cfg.message_polish_model.pool is not cfg.chat_model.pool

    assert "USE_PROXY" not in ENV_REGISTRY.values()
    assert (
        ENV_REGISTRY[("models", "reply_judge", "use_proxy")]
        == "REPLY_JUDGE_MODEL_USE_PROXY"
    )
    assert (
        ENV_REGISTRY[("models", "reply_judge_secondary", "use_proxy")]
        == "REPLY_JUDGE_SECONDARY_MODEL_USE_PROXY"
    )
    assert (
        ENV_REGISTRY[("models", "silent_memory", "use_proxy")]
        == "SILENT_MEMORY_MODEL_USE_PROXY"
    )
    assert (
        ENV_REGISTRY[("models", "message_polish", "use_proxy")]
        == "MESSAGE_POLISH_MODEL_USE_PROXY"
    )


def test_lower_bound_validation() -> None:
    data = _base_mapping()
    data["reply_judge"] = {
        "enabled": True,
        "timeout_seconds": 0,
        "max_tool_iterations": -3,
        "recent_messages_limit": -5,
        "silent_memory_timeout_seconds": -10,
        "silent_memory_max_tool_iterations": -1,
    }
    data["message_polish"] = {
        "enabled": True,
        "timeout_seconds": -2,
        "max_tool_iterations": -4,
        "recent_messages_limit": -8,
    }
    data["models"]["reply_judge"] = {"queue_interval_seconds": -2.0}

    cfg = Config.from_mapping(data)

    assert cfg.reply_judge.timeout_seconds == 1.0
    assert cfg.reply_judge.max_tool_iterations == 0
    assert cfg.reply_judge.recent_messages_limit == 0
    assert cfg.reply_judge.silent_memory_timeout_seconds == 1.0
    assert cfg.reply_judge.silent_memory_max_tool_iterations == 0

    assert cfg.message_polish.timeout_seconds == 1.0
    assert cfg.message_polish.max_tool_iterations == 0
    assert cfg.message_polish.recent_messages_limit == 0

    assert cfg.reply_judge_model is not None
    assert cfg.reply_judge_model.queue_interval_seconds == 0.0


def test_manual_config_post_init_backfills_models() -> None:
    base = Config.from_mapping(_base_mapping())
    base.chat_model = ChatModelConfig(
        api_url="https://manual-chat.example/v1",
        api_key="manual-chat-key",
        model_name="manual-chat",
        max_tokens=2048,
        pool=ModelPool(
            enabled=True,
            models=[
                ModelPoolEntry(
                    api_url="https://manual-pool.example/v1",
                    api_key="manual-pool-key",
                    model_name="manual-pool",
                    max_tokens=1024,
                )
            ],
        ),
    )
    manual = _manual_config(base)

    assert manual.reply_judge == ReplyJudgeConfig()
    assert manual.message_polish == MessagePolishConfig()
    assert manual.reply_judge_model == manual.agent_model
    assert manual.reply_judge_model is not manual.agent_model
    assert manual.reply_judge_secondary_model == manual.reply_judge_model
    assert manual.reply_judge_secondary_model is not manual.reply_judge_model
    assert manual.silent_memory_model == manual.agent_model
    assert manual.silent_memory_model is not manual.agent_model
    assert manual.message_polish_model is not None
    assert manual.message_polish_model.model_name == "manual-chat"
    assert manual.message_polish_model.pool == manual.chat_model.pool
    assert manual.message_polish_model.pool is not manual.chat_model.pool


def test_hot_reload_and_queue_intervals() -> None:
    for prefix in (
        "reply_judge_model",
        "reply_judge_secondary_model",
        "silent_memory_model",
        "message_polish_model",
        "reply_judge",
        "message_polish",
    ):
        assert prefix in _RUNTIME_AI_MODEL_CONFIG_PREFIXES
        assert _needs_runtime_ai_model_update({f"{prefix}.enabled"})
        assert _needs_runtime_ai_model_update({prefix})

    for model_attr in (
        "reply_judge_model",
        "reply_judge_secondary_model",
        "silent_memory_model",
        "message_polish_model",
    ):
        assert f"{model_attr}.queue_interval_seconds" in _QUEUE_INTERVAL_KEYS
        assert f"{model_attr}.model_name" in _MODEL_NAME_KEYS
        assert _needs_queue_interval_update({f"{model_attr}.queue_interval_seconds"})
        assert _needs_queue_interval_update({f"{model_attr}.model_name"})

    data = _base_mapping()
    data["models"]["historian"] = {
        "model_name": "shared-hist",
        "queue_interval_seconds": 3.5,
    }
    data["models"]["reply_judge"] = {
        "model_name": "rj-1",
        "queue_interval_seconds": 0.4,
    }
    data["models"]["reply_judge_secondary"] = {
        "model_name": "rj-2",
        "queue_interval_seconds": 0.8,
    }
    data["models"]["silent_memory"] = {
        "model_name": "shared-hist",
        "queue_interval_seconds": 1.2,
    }
    data["models"]["message_polish"] = {
        "model_name": "mp-1",
        "queue_interval_seconds": 0.1,
    }
    cfg = Config.from_mapping(data)

    # 流水线禁用时不得注册新模型间隔，也不能覆盖 historian 同名模型间隔
    disabled_intervals = build_model_queue_intervals(cfg)
    assert "rj-1" not in disabled_intervals
    assert "rj-2" not in disabled_intervals
    assert "mp-1" not in disabled_intervals
    assert disabled_intervals["shared-hist"] == 3.5

    # 启用开关后应注册对应模型间隔
    enabled_data = _base_mapping()
    enabled_data["reply_judge"] = {"enabled": True}
    enabled_data["message_polish"] = {"enabled": True}
    enabled_data["models"]["reply_judge"] = {
        "model_name": "rj-1",
        "queue_interval_seconds": 0.4,
    }
    enabled_data["models"]["reply_judge_secondary"] = {
        "model_name": "rj-2",
        "queue_interval_seconds": 0.8,
    }
    enabled_data["models"]["silent_memory"] = {
        "model_name": "sm-1",
        "queue_interval_seconds": 1.2,
    }
    enabled_data["models"]["message_polish"] = {
        "model_name": "mp-1",
        "queue_interval_seconds": 0.1,
    }
    enabled_cfg = Config.from_mapping(enabled_data)
    intervals = build_model_queue_intervals(enabled_cfg)
    assert intervals["rj-1"] == 0.4
    assert intervals["rj-2"] == 0.8
    assert intervals["sm-1"] == 1.2
    assert intervals["mp-1"] == 0.1

    runtime_calls: list[Config] = []
    interval_calls: list[dict[str, float]] = []

    class _FakeAI:
        def apply_runtime_config(self, updated: Config) -> None:
            runtime_calls.append(updated)

    class _FakeQueue:
        def update_model_intervals(self, mapping: dict[str, float]) -> None:
            interval_calls.append(mapping)

    ctx = HotReloadContext(
        ai_client=_FakeAI(),  # type: ignore[arg-type]
        queue_manager=_FakeQueue(),  # type: ignore[arg-type]
        config_manager=object(),  # type: ignore[arg-type]
        security_service=object(),  # type: ignore[arg-type]
    )
    assert _needs_queue_interval_update({"reply_judge.enabled"})
    assert _needs_queue_interval_update({"message_polish.enabled"})
    apply_config_updates(
        enabled_cfg,
        {
            "reply_judge.enabled": (False, True),
            "message_polish_model.queue_interval_seconds": (0.2, 0.1),
        },
        ctx,
    )
    assert runtime_calls == [enabled_cfg]
    assert len(interval_calls) == 1
    assert interval_calls[0]["mp-1"] == 0.1
    assert interval_calls[0]["rj-1"] == 0.4


def test_config_update_from_expands_new_dataclasses_without_aliasing() -> None:
    cfg = Config.from_mapping(_base_mapping())
    new_data = _base_mapping()
    new_data["reply_judge"] = {"enabled": True}
    new_data["message_polish"] = {"enabled": True}
    new_data["models"]["agent"]["model_name"] = "agent-v2"
    new_cfg = Config.from_mapping(new_data)

    reply_judge_ref = cfg.reply_judge
    message_polish_ref = cfg.message_polish
    changes = cfg.update_from(new_cfg)

    assert cfg.reply_judge is reply_judge_ref
    assert cfg.message_polish is message_polish_ref
    assert changes["reply_judge.enabled"] == (False, True)
    assert changes["message_polish.enabled"] == (False, True)
    assert changes["agent_model.model_name"] == ("agent-main", "agent-v2")
    assert cfg.reply_judge_model is not None
    assert cfg.reply_judge_model.model_name == "agent-v2"
    assert cfg.reply_judge_secondary_model is not None
    assert cfg.reply_judge_secondary_model.model_name == "agent-v2"


def test_config_toml_example_contains_all_six_new_sections() -> None:
    template_path = Path(__file__).resolve().parents[1] / "config.toml.example"
    parsed = tomllib.loads(template_path.read_text(encoding="utf-8"))

    assert "reply_judge" in parsed["models"]
    assert "reply_judge_secondary" not in parsed["models"]
    assert "reviewers" in parsed["models"]["reply_judge"]
    assert "silent_memory" in parsed["models"]
    assert "message_polish" in parsed["models"]
    assert "reply_judge" in parsed
    assert "message_polish" in parsed

    assert parsed["reply_judge"]["enabled"] is False
    assert parsed["message_polish"]["enabled"] is False
    assert parsed["models"]["reply_judge"]["model_name"] == ""
    assert parsed["models"]["silent_memory"]["model_name"] == ""
    assert parsed["models"]["message_polish"]["model_name"] == ""
    for kind in (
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
    ):
        assert parsed["models"][kind]["group_models"] == [], (
            f"models.{kind}.group_models 应位于 [models.{kind}] 顶层而非 request_params"
        )
        assert "group_models" not in parsed["models"][kind].get("request_params", {})
    assert "reviewers" not in parsed["models"]["reply_judge"].get("request_params", {})


def test_env_fallback_does_not_leak_across_models() -> None:
    with patch.dict(
        "os.environ",
        {"REPLY_JUDGE_MODEL_API_URL": "https://only-primary.example/v1"},
        clear=False,
    ):
        cfg = Config.from_mapping(_base_mapping())
    assert cfg.reply_judge_model is not None
    assert cfg.reply_judge_secondary_model is not None
    assert cfg.silent_memory_model is not None
    assert cfg.message_polish_model is not None

    assert cfg.reply_judge_model.api_url == "https://only-primary.example/v1"
    # secondary inherits from primary reply_judge
    assert cfg.reply_judge_secondary_model.api_url == "https://only-primary.example/v1"
    # silent_memory and message_polish are unaffected
    assert cfg.silent_memory_model.api_url == "https://agent.example/v1"
    assert cfg.message_polish_model.api_url == "https://chat.example/v1"
