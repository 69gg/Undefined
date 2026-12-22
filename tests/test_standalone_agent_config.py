"""Tests for standalone agent config, reply_judge reviewers, inheritance, validation, and hot reload."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

from Undefined.config import Config
from Undefined.config.env_registry import ENV_REGISTRY
from Undefined.config.hot_reload import (
    _QUEUE_INTERVAL_KEYS,
    _RUNTIME_AI_MODEL_CONFIG_PREFIXES,
    _needs_queue_interval_update,
    _needs_runtime_ai_model_update,
)
from Undefined.config.manager import ConfigManager
from Undefined.config.models import (
    AgentModelConfig,
    ChatModelConfig,
    ModelPool,
    ModelPoolEntry,
    ReplyJudgeConfig,
    ReplyJudgeReviewerEntry,
)
from Undefined.config.parsers import (
    _parse_reply_judge_reviewers,
    resolve_reply_judge_reviewer_slots,
    validate_reply_judge_config,
)
from Undefined.config.parsers.message_polish import chat_to_agent_model_config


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
                "use_proxy": True,
                "context_window_tokens": 16384,
                "queue_interval_seconds": 1.5,
                "api_mode": "openai.responses",
                "thinking_param_enabled": False,
                "thinking_enabled": True,
                "thinking_budget_tokens": 1024,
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
                "request_params": {"temperature": 0.7, "nested": {"a": 1}},
                "pool": {
                    "enabled": True,
                    "strategy": "round_robin",
                    "models": [
                        {
                            "api_url": "https://chat-pool.example/v1",
                            "api_key": "chat-pool-key",
                            "model_name": "chat-pool-a",
                            "max_tokens": 2048,
                            "request_params": {"seed": 7},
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
                "use_proxy": True,
                "context_window_tokens": 32768,
                "queue_interval_seconds": 2.0,
                "api_mode": "anthropic.messages",
                "thinking_param_enabled": False,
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
                "request_params": {"top_p": 0.9, "nested": {"k": "v"}},
                "pool": {
                    "enabled": True,
                    "strategy": "random",
                    "models": [
                        {
                            "api_url": "https://agent-pool.example/v1",
                            "api_key": "agent-pool-key",
                            "model_name": "agent-pool-a",
                            "max_tokens": 4096,
                            "request_params": {"extra": 1},
                        }
                    ],
                },
            },
        },
    }


def _assert_all_model_fields_match(
    actual: AgentModelConfig,
    expected: ChatModelConfig | AgentModelConfig,
) -> None:
    field_names = (
        "api_url",
        "api_key",
        "model_name",
        "max_tokens",
        "use_proxy",
        "context_window_tokens",
        "queue_interval_seconds",
        "api_mode",
        "thinking_param_enabled",
        "thinking_enabled",
        "thinking_budget_tokens",
        "thinking_include_budget",
        "thinking_tool_call_compat",
        "reasoning_content_replay",
        "system_prompt_as_user",
        "responses_tool_choice_compat",
        "responses_force_stateless_replay",
        "prompt_cache_enabled",
        "reasoning_enabled",
        "reasoning_effort",
        "stream_enabled",
        "request_params",
        "pool",
    )
    for field_name in field_names:
        assert getattr(actual, field_name) == getattr(expected, field_name), field_name


def test_chat_to_agent_model_config_deep_copies_pool_and_params() -> None:
    chat = ChatModelConfig(
        api_url="https://chat.example/v1",
        api_key="chat-key",
        model_name="chat-main",
        max_tokens=4096,
        use_proxy=True,
        request_params={"temp": 0.5, "nested": {"flag": True}},
        pool=ModelPool(
            enabled=True,
            strategy="round_robin",
            models=[
                ModelPoolEntry(
                    api_url="https://p.example/v1",
                    api_key="p-key",
                    model_name="p-1",
                    max_tokens=1024,
                    request_params={"seed": 1},
                )
            ],
        ),
    )

    converted = chat_to_agent_model_config(chat)

    _assert_all_model_fields_match(converted, chat)
    assert converted.request_params is not chat.request_params
    assert converted.pool is not None
    assert chat.pool is not None
    assert converted.pool is not chat.pool
    assert converted.pool.models is not chat.pool.models
    assert converted.pool.models[0] is not chat.pool.models[0]
    assert (
        converted.pool.models[0].request_params
        is not chat.pool.models[0].request_params
    )

    converted.pool.models[0].model_name = "mutated"
    converted.pool.models[0].request_params["seed"] = 99
    assert chat.pool.models[0].model_name == "p-1"
    assert chat.pool.models[0].request_params["seed"] == 1


def test_fallback_model_inherits_use_proxy_and_pool() -> None:
    data = _base_mapping()
    data["models"]["reply_judge"] = {"model_name": "rj-custom"}
    data["models"]["reply_judge_secondary"] = {
        "pool": {
            "enabled": True,
            "strategy": "default",
            "models": [
                {
                    "api_url": "https://rj2-pool.example/v1",
                    "api_key": "rj2-pool-key",
                    "model_name": "rj2-pool-a",
                    "max_tokens": 512,
                }
            ],
        }
    }
    data["models"]["message_polish"] = {"model_name": "mp-custom"}

    cfg = Config.from_mapping(data)

    assert cfg.reply_judge_model is not None
    assert cfg.reply_judge_model.use_proxy is True
    assert cfg.reply_judge_model.pool == cfg.agent_model.pool
    assert cfg.reply_judge_model.pool is not cfg.agent_model.pool
    assert cfg.reply_judge_model.pool is not None
    assert cfg.agent_model.pool is not None
    assert cfg.reply_judge_model.pool.models[0] is not cfg.agent_model.pool.models[0]

    assert cfg.reply_judge_secondary_model is not None
    assert cfg.reply_judge_secondary_model.use_proxy is True
    assert cfg.reply_judge_secondary_model.model_name == "rj-custom"
    assert cfg.reply_judge_secondary_model.pool is not None
    assert cfg.reply_judge_secondary_model.pool.enabled is True
    assert cfg.reply_judge_secondary_model.pool.models[0].model_name == "rj2-pool-a"

    assert cfg.message_polish_model is not None
    assert cfg.message_polish_model.use_proxy is True
    assert cfg.message_polish_model.pool == cfg.chat_model.pool
    assert cfg.message_polish_model.pool is not cfg.chat_model.pool


def test_reviewers_full_inheritance_and_pool_override() -> None:
    data = _base_mapping()
    data["reply_judge"] = {
        "enabled": True,
        "reviewer_count": 3,
        "silence_pass_percent": 66.7,
        "queue_interval_seconds": 0.4,
        "silent_memory_queue_interval_seconds": 0.0,
    }
    data["message_polish"] = {
        "enabled": True,
        "queue_interval_seconds": -3.0,
    }
    data["models"]["reply_judge"] = {
        "reviewers": [
            {
                "name": "alpha",
                "count": 2,
                "model_name": "reviewer-alpha",
            },
            {
                "name": "beta",
                "model_name": "reviewer-beta",
                "use_proxy": False,
                "api_mode": "openai.chat_completions",
                "queue_interval_seconds": -1.0,
                "request_params": {"temperature": 0.1},
                "pool": {
                    "enabled": True,
                    "strategy": "round_robin",
                    "models": [
                        {
                            "api_url": "https://beta-pool.example/v1",
                            "api_key": "beta-key",
                            "model_name": "beta-pool-1",
                            "max_tokens": 256,
                        }
                    ],
                },
            },
        ]
    }

    cfg = Config.from_mapping(data)

    assert cfg.reply_judge.reviewer_count == 3
    assert cfg.reply_judge.silence_pass_percent == 66.7
    assert cfg.reply_judge.queue_interval_seconds == 0.4
    assert cfg.reply_judge.silent_memory_queue_interval_seconds == 0.0
    assert cfg.message_polish.queue_interval_seconds == 0.0

    assert len(cfg.reply_judge_reviewers) == 2
    assert cfg.reply_judge_model is not None
    alpha, beta = cfg.reply_judge_reviewers

    assert alpha.name == "alpha"
    assert alpha.count == 2
    assert alpha.config.model_name == "reviewer-alpha"
    assert alpha.config.api_url == cfg.reply_judge_model.api_url
    assert alpha.config.use_proxy is True
    assert alpha.config.api_mode == cfg.reply_judge_model.api_mode
    assert alpha.config.thinking_param_enabled is False
    assert alpha.config.thinking_enabled is True
    assert alpha.config.thinking_budget_tokens == 4096
    assert alpha.config.thinking_include_budget is False
    assert alpha.config.thinking_tool_call_compat is False
    assert alpha.config.reasoning_content_replay is False
    assert alpha.config.system_prompt_as_user is True
    assert alpha.config.responses_tool_choice_compat is True
    assert alpha.config.responses_force_stateless_replay is True
    assert alpha.config.prompt_cache_enabled is False
    assert alpha.config.reasoning_enabled is True
    assert alpha.config.reasoning_effort == "low"
    assert alpha.config.stream_enabled is True
    assert alpha.config.request_params == cfg.reply_judge_model.request_params
    assert alpha.config.pool == cfg.reply_judge_model.pool
    assert alpha.config.pool is not cfg.reply_judge_model.pool

    assert beta.name == "beta"
    assert beta.count is None
    assert beta.config.use_proxy is False
    assert beta.config.api_mode == "openai.chat_completions"
    assert beta.config.queue_interval_seconds == 0.0
    assert beta.config.request_params == {
        "top_p": 0.9,
        "nested": {"k": "v"},
        "temperature": 0.1,
    }
    assert beta.config.pool is not None
    assert beta.config.pool.strategy == "round_robin"
    assert beta.config.pool.models[0].model_name == "beta-pool-1"

    slots = resolve_reply_judge_reviewer_slots(cfg)
    assert [label for label, _ in slots] == ["alpha#1", "alpha#2", "beta"]
    assert slots[0][1] is alpha.config
    assert slots[1][1] is alpha.config
    assert slots[2][1] is beta.config


def test_parse_reply_judge_reviewers_empty_and_non_list() -> None:
    primary = AgentModelConfig(
        api_url="https://a.example/v1", api_key="k", model_name="m"
    )
    assert _parse_reply_judge_reviewers({}, primary) == []
    assert _parse_reply_judge_reviewers({"models": {"reply_judge": {}}}, primary) == []
    assert (
        _parse_reply_judge_reviewers(
            {"models": {"reply_judge": {"reviewers": "not-a-list"}}}, primary
        )
        == []
    )
    assert (
        _parse_reply_judge_reviewers(
            {"models": {"reply_judge": {"reviewers": []}}}, primary
        )
        == []
    )


def test_resolve_reply_judge_reviewer_slots_all_branches() -> None:
    data = _base_mapping()
    data["models"]["reply_judge"] = {"model_name": "rj-primary"}
    data["models"]["reply_judge_secondary"] = {"model_name": "rj-secondary"}

    # Backward compat: reviewer_count == 2
    cfg2 = Config.from_mapping(data)
    slots2 = resolve_reply_judge_reviewer_slots(cfg2)
    assert [(name, model.model_name) for name, model in slots2] == [
        ("primary", "rj-primary"),
        ("secondary", "rj-secondary"),
    ]

    # Backward compat: reviewer_count == 1
    data1 = _base_mapping()
    data1["reply_judge"] = {"reviewer_count": 1}
    data1["models"]["reply_judge"] = {"model_name": "rj-primary"}
    data1["models"]["reply_judge_secondary"] = {"model_name": "rj-secondary"}
    cfg1 = Config.from_mapping(data1)
    slots1 = resolve_reply_judge_reviewer_slots(cfg1)
    assert [(name, model.model_name) for name, model in slots1] == [
        ("primary", "rj-primary")
    ]

    # Backward compat: reviewer_count > 2, secondary == primary
    data_same = _base_mapping()
    data_same["reply_judge"] = {"reviewer_count": 3}
    data_same["models"]["reply_judge"] = {"model_name": "rj-primary"}
    cfg_same = Config.from_mapping(data_same)
    slots_same = resolve_reply_judge_reviewer_slots(cfg_same)
    assert [(name, model.model_name) for name, model in slots_same] == [
        ("reviewer-1", "rj-primary"),
        ("reviewer-2", "rj-primary"),
        ("reviewer-3", "rj-primary"),
    ]

    # Backward compat: reviewer_count > 2, secondary != primary
    data_alt = _base_mapping()
    data_alt["reply_judge"] = {"reviewer_count": 4}
    data_alt["models"]["reply_judge"] = {"model_name": "rj-primary"}
    data_alt["models"]["reply_judge_secondary"] = {"model_name": "rj-secondary"}
    cfg_alt = Config.from_mapping(data_alt)
    slots_alt = resolve_reply_judge_reviewer_slots(cfg_alt)
    assert [(name, model.model_name) for name, model in slots_alt] == [
        ("reviewer-1", "rj-primary"),
        ("reviewer-2", "rj-secondary"),
        ("reviewer-3", "rj-primary"),
        ("reviewer-4", "rj-secondary"),
    ]

    # Single reviewer without count repeated to reviewer_count
    data_single = _base_mapping()
    data_single["reply_judge"] = {"reviewer_count": 3}
    data_single["models"]["reply_judge"] = {
        "reviewers": [{"name": "solo", "model_name": "m-solo"}]
    }
    cfg_single = Config.from_mapping(data_single)
    assert [
        (name, model.model_name)
        for name, model in resolve_reply_judge_reviewer_slots(cfg_single)
    ] == [
        ("solo#1", "m-solo"),
        ("solo#2", "m-solo"),
        ("solo#3", "m-solo"),
    ]

    # Multiple reviewers without count cycled to reviewer_count, duplicate & unnamed
    data_cycle = _base_mapping()
    data_cycle["reply_judge"] = {"reviewer_count": 4}
    data_cycle["models"]["reply_judge"] = {
        "reviewers": [
            {"name": "dup", "model_name": "m-a"},
            {"model_name": "m-b"},
            {"name": "dup", "model_name": "m-c"},
        ]
    }
    cfg_cycle = Config.from_mapping(data_cycle)
    assert [
        (name, model.model_name)
        for name, model in resolve_reply_judge_reviewer_slots(cfg_cycle)
    ] == [
        ("dup#1", "m-a"),
        ("reviewer-2", "m-b"),
        ("dup#2", "m-c"),
        ("dup#3", "m-a"),
    ]


@pytest.mark.parametrize("strict", [True, False])
def test_validation_rejects_bad_count_sum(strict: bool) -> None:
    data = _base_mapping()
    data["reply_judge"] = {"reviewer_count": 3}
    data["models"]["reply_judge"] = {
        "reviewers": [
            {"name": "a", "count": 1, "model_name": "m-a"},
            {"name": "b", "count": 1, "model_name": "m-b"},
        ]
    }
    with pytest.raises(ValueError, match="count 总和"):
        Config.from_mapping(data, strict=strict)


@pytest.mark.parametrize("strict", [True, False])
@pytest.mark.parametrize("bad_count", [0, -1, True, False, 1.5, "2"])
def test_validation_rejects_invalid_reviewer_count_field(
    strict: bool, bad_count: Any
) -> None:
    data = _base_mapping()
    data["reply_judge"] = {"reviewer_count": 2}
    data["models"]["reply_judge"] = {
        "reviewers": [{"name": "a", "count": bad_count, "model_name": "m-a"}]
    }
    with pytest.raises(ValueError, match="count"):
        Config.from_mapping(data, strict=strict)


@pytest.mark.parametrize("strict", [True, False])
@pytest.mark.parametrize("bad_value", [0, -2, True, False, 2.5, "abc", ""])
def test_validation_rejects_invalid_reviewer_count(
    strict: bool, bad_value: Any
) -> None:
    data = _base_mapping()
    data["reply_judge"] = {"reviewer_count": bad_value}
    with pytest.raises(ValueError, match="reviewer_count"):
        Config.from_mapping(data, strict=strict)


@pytest.mark.parametrize("strict", [True, False])
@pytest.mark.parametrize(
    "bad_percent",
    [0, 0.0, -5.0, 100.1, math.nan, math.inf, -math.inf, True, False, "bad"],
)
def test_validation_rejects_invalid_silence_pass_percent(
    strict: bool, bad_percent: Any
) -> None:
    data = _base_mapping()
    data["reply_judge"] = {"silence_pass_percent": bad_percent}
    with pytest.raises(ValueError, match="silence_pass_percent"):
        Config.from_mapping(data, strict=strict)


def test_validate_reply_judge_config_direct_calls() -> None:
    dummy = AgentModelConfig(
        api_url="https://a.example/v1", api_key="k", model_name="m"
    )
    validate_reply_judge_config(
        ReplyJudgeConfig(reviewer_count=3, silence_pass_percent=50.0),
        [
            ReplyJudgeReviewerEntry(config=dummy, count=2),
            ReplyJudgeReviewerEntry(config=dummy, count=None),
        ],
    )
    with pytest.raises(ValueError, match="count"):
        validate_reply_judge_config(
            ReplyJudgeConfig(reviewer_count=1),
            [ReplyJudgeReviewerEntry(config=dummy, count=0)],
        )
    with pytest.raises(ValueError, match="silence_pass_percent"):
        validate_reply_judge_config(
            ReplyJudgeConfig(silence_pass_percent=float("nan")), []
        )


def test_env_registry_and_env_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    assert ENV_REGISTRY[("reply_judge", "reviewer_count")] == (
        "REPLY_JUDGE_REVIEWER_COUNT"
    )
    assert ENV_REGISTRY[("reply_judge", "silence_pass_percent")] == (
        "REPLY_JUDGE_SILENCE_PASS_PERCENT"
    )
    assert ENV_REGISTRY[("reply_judge", "queue_interval_seconds")] == (
        "REPLY_JUDGE_QUEUE_INTERVAL"
    )
    assert ENV_REGISTRY[("reply_judge", "silent_memory_queue_interval_seconds")] == (
        "REPLY_JUDGE_SILENT_MEMORY_QUEUE_INTERVAL"
    )
    assert ENV_REGISTRY[("message_polish", "queue_interval_seconds")] == (
        "MESSAGE_POLISH_QUEUE_INTERVAL"
    )

    monkeypatch.setenv("REPLY_JUDGE_REVIEWER_COUNT", "4")
    monkeypatch.setenv("REPLY_JUDGE_SILENCE_PASS_PERCENT", "75.5")
    monkeypatch.setenv("REPLY_JUDGE_QUEUE_INTERVAL", "-1")
    monkeypatch.setenv("REPLY_JUDGE_SILENT_MEMORY_QUEUE_INTERVAL", "2.5")
    monkeypatch.setenv("MESSAGE_POLISH_QUEUE_INTERVAL", "0.25")

    cfg = Config.from_mapping(_base_mapping())
    assert cfg.reply_judge.reviewer_count == 4
    assert cfg.reply_judge.silence_pass_percent == 75.5
    assert cfg.reply_judge.queue_interval_seconds == 0.0
    assert cfg.reply_judge.silent_memory_queue_interval_seconds == 2.5
    assert cfg.message_polish.queue_interval_seconds == 0.25

    monkeypatch.setenv("REPLY_JUDGE_SILENT_MEMORY_QUEUE_INTERVAL", "  ")
    monkeypatch.setenv("MESSAGE_POLISH_QUEUE_INTERVAL", "")
    cfg_blank = Config.from_mapping(_base_mapping())
    assert cfg_blank.reply_judge.silent_memory_queue_interval_seconds is None
    assert cfg_blank.message_polish.queue_interval_seconds is None


def test_hot_reload_keys_and_invalid_reload_preserves_old_config(
    tmp_path: Path,
) -> None:
    for key in (
        "reply_judge.queue_interval_seconds",
        "reply_judge.silent_memory_queue_interval_seconds",
        "message_polish.queue_interval_seconds",
        "reply_judge_reviewers",
        "reply_judge_model.pool",
        "reply_judge_secondary_model.pool",
        "silent_memory_model.pool",
        "message_polish_model.pool",
    ):
        assert key in _QUEUE_INTERVAL_KEYS
        assert _needs_queue_interval_update({key})

    assert "reply_judge_reviewers" in _RUNTIME_AI_MODEL_CONFIG_PREFIXES
    assert _needs_runtime_ai_model_update({"reply_judge_reviewers"})

    config_path = tmp_path / "config.toml"
    config_path.write_text(
        """
[core]
bot_qq = 10001
superadmin_qq = 20002

[onebot]
ws_url = "ws://127.0.0.1:3001"

[reply_judge]
enabled = true
reviewer_count = 2
silence_pass_percent = 50.0

[models.chat]
api_url = "https://chat.example/v1"
api_key = "chat-key"
model_name = "chat-main"
max_tokens = 4096

[models.vision]
api_url = "https://vision.example/v1"
api_key = "vision-key"
model_name = "vision-main"

[models.agent]
api_url = "https://agent.example/v1"
api_key = "agent-key"
model_name = "agent-main"
max_tokens = 4096

[[models.reply_judge.reviewers]]
name = "r1"
count = 1
model_name = "judge-1"

[[models.reply_judge.reviewers]]
name = "r2"
count = 1
model_name = "judge-2"
""".strip(),
        encoding="utf-8",
    )

    manager = ConfigManager(config_path=config_path)
    loaded = manager.load(strict=True)
    assert loaded.reply_judge.reviewer_count == 2
    assert loaded.reply_judge.silence_pass_percent == 50.0
    assert [entry.config.model_name for entry in loaded.reply_judge_reviewers] == [
        "judge-1",
        "judge-2",
    ]

    # Write invalid count sum: should raise ValueError and retain old config
    config_path.write_text(
        config_path.read_text(encoding="utf-8").replace(
            "reviewer_count = 2", "reviewer_count = 3"
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="count 总和"):
        manager.reload(strict=False)

    assert loaded.reply_judge.reviewer_count == 2
    assert loaded.reply_judge.silence_pass_percent == 50.0
    assert [entry.config.model_name for entry in loaded.reply_judge_reviewers] == [
        "judge-1",
        "judge-2",
    ]
