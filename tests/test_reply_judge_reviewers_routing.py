"""Tests for reply_judge reviewer per-group routing and deprecation warnings."""

from __future__ import annotations

import logging

import pytest

from Undefined.config import Config
from Undefined.config.parsers import resolve_reply_judge_reviewer_slots


def _base_mapping() -> dict[str, object]:
    return {
        "models": {
            "agent": {
                "api_url": "https://api.example.com/v1",
                "api_key": "sk-agent",
                "model_name": "agent-default",
            },
            "reply_judge": {
                "api_url": "https://api.example.com/v1",
                "api_key": "sk-judge",
                "model_name": "judge-primary",
            },
        },
        "reply_judge": {"enabled": True, "reviewer_count": 2},
    }


def test_reviewers_per_group_and_generic_fallback() -> None:
    data = _base_mapping()
    models = data["models"]
    assert isinstance(models, dict)
    models["reply_judge"]["reviewers"] = [
        {
            "name": "generic-a",
            "model_name": "gen-a",
            "count": 1,
        },
        {
            "name": "generic-b",
            "model_name": "gen-b",
            "count": 1,
        },
        {
            "name": "vip-only",
            "model_name": "vip-model",
            "group_ids": [1001, 1002],
            "count": 2,
        },
    ]
    cfg = Config.from_mapping(data, strict=False)

    vip_slots = resolve_reply_judge_reviewer_slots(cfg, group_id=1001)
    assert [(name, m.model_name) for name, m in vip_slots] == [
        ("vip-only#1", "vip-model"),
        ("vip-only#2", "vip-model"),
    ]

    normal_slots = resolve_reply_judge_reviewer_slots(cfg, group_id=9999)
    assert [(name, m.model_name) for name, m in normal_slots] == [
        ("generic-a", "gen-a"),
        ("generic-b", "gen-b"),
    ]


def test_reviewers_only_for_other_group_fallback_to_primary() -> None:
    data = _base_mapping()
    models = data["models"]
    assert isinstance(models, dict)
    models["reply_judge"]["reviewers"] = [
        {
            "name": "vip-a",
            "model_name": "vip-model",
            "group_ids": [1001],
        }
    ]
    cfg = Config.from_mapping(data, strict=False)

    other_slots = resolve_reply_judge_reviewer_slots(cfg, group_id=2002)
    assert [(name, m.model_name) for name, m in other_slots] == [
        ("primary", "judge-primary"),
        ("secondary", "judge-primary"),
    ]


def test_reviewers_blank_count_is_treated_as_unset() -> None:
    data = _base_mapping()
    models = data["models"]
    assert isinstance(models, dict)
    models["reply_judge"]["reviewers"] = [
        {"name": "a", "model_name": "m-a", "count": ""},
        {"name": "b", "model_name": "m-b", "count": "   "},
    ]
    cfg = Config.from_mapping(data, strict=False)
    assert all(entry.count is None for entry in cfg.reply_judge_reviewers)
    slots = resolve_reply_judge_reviewer_slots(cfg, group_id=123)
    assert [(name, m.model_name) for name, m in slots] == [
        ("a", "m-a"),
        ("b", "m-b"),
    ]


def test_reviewers_per_group_count_sum_validated_independently() -> None:
    data = _base_mapping()
    models = data["models"]
    assert isinstance(models, dict)
    models["reply_judge"]["reviewers"] = [
        {"name": "g-a", "model_name": "gen-a", "count": 2},
        {"name": "vip-a", "model_name": "vip-a", "group_ids": [1001], "count": 1},
    ]
    with pytest.raises(ValueError, match="群 1001"):
        Config.from_mapping(data, strict=False)


def test_reply_judge_secondary_warns_deprecated_and_still_works(
    caplog: pytest.LogCaptureFixture,
) -> None:
    data = _base_mapping()
    models = data["models"]
    assert isinstance(models, dict)
    models["reply_judge_secondary"] = {"model_name": "legacy-secondary"}

    with caplog.at_level(logging.WARNING):
        cfg = Config.from_mapping(data, strict=False)

    assert "models.reply_judge_secondary" in caplog.text
    slots = resolve_reply_judge_reviewer_slots(cfg, group_id=123)
    assert [(name, m.model_name) for name, m in slots] == [
        ("primary", "judge-primary"),
        ("secondary", "legacy-secondary"),
    ]


def test_reviewers_reject_invalid_group_ids_instead_of_promoting_to_generic() -> None:
    for bad_ids in (["123abc"], [0], [-100], [True], [1001, "bad"], 123):
        data = _base_mapping()
        models = data["models"]
        assert isinstance(models, dict)
        models["reply_judge"]["reviewers"] = [
            {"name": "bad", "model_name": "m-bad", "group_ids": bad_ids}
        ]
        with pytest.raises(ValueError, match="group_ids"):
            Config.from_mapping(data, strict=False)


def test_heterogeneous_reviewer_can_explicitly_disable_inherited_pool() -> None:
    data = _base_mapping()
    models = data["models"]
    assert isinstance(models, dict)
    models["reply_judge"]["pool"] = {
        "enabled": True,
        "strategy": "round_robin",
        "models": [{"model_name": "pool-a"}],
    }
    models["reply_judge"]["reviewers"] = [
        {
            "name": "custom",
            "model_name": "claude-judge",
            "pool": {"enabled": False},
        },
        {"name": "inherit-primary"},
    ]
    cfg = Config.from_mapping(data, strict=False)
    assert cfg.reply_judge_reviewers[0].config.model_name == "claude-judge"
    assert cfg.reply_judge_reviewers[0].config.pool is not None
    assert cfg.reply_judge_reviewers[0].config.pool.enabled is False
    assert cfg.reply_judge_reviewers[1].config.pool is not None
    assert cfg.reply_judge_reviewers[1].config.pool.enabled is True


def test_reply_judge_primary_group_override_preserves_legacy_secondary() -> None:
    data = _base_mapping()
    models = data["models"]
    assert isinstance(models, dict)
    models["reply_judge"]["group_models"] = [
        {"group_ids": [1001], "model_name": "judge-vip"}
    ]
    models["reply_judge_secondary"] = {"model_name": "legacy-secondary"}
    cfg = Config.from_mapping(data, strict=False)

    slots = resolve_reply_judge_reviewer_slots(cfg, group_id=1001)
    assert [(name, m.model_name) for name, m in slots] == [
        ("primary", "judge-vip"),
        ("secondary", "legacy-secondary"),
    ]
