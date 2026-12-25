"""Tests for access-style allowlist/blacklist controls on features."""

from __future__ import annotations

import logging
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from Undefined.config import Config
from Undefined.config.access_policy import is_id_allowed_by_mode, normalize_access_mode
from Undefined.services.message_polish import MessagePolishService


def test_normalize_access_mode_handles_valid_and_invalid(
    caplog: pytest.LogCaptureFixture,
) -> None:
    assert normalize_access_mode(None) == "off"
    assert normalize_access_mode("") == "off"
    assert normalize_access_mode("BLACKLIST") == "blacklist"
    assert normalize_access_mode(" allowlist ") == "allowlist"
    with caplog.at_level(logging.WARNING):
        assert normalize_access_mode("bogus", field_name="test.mode") == "off"
    assert "test.mode" in caplog.text


def test_is_id_allowed_by_mode_semantics() -> None:
    assert is_id_allowed_by_mode(1, mode="off", allowed_ids={2}, blocked_ids={1})
    assert is_id_allowed_by_mode(
        1, mode="blacklist", allowed_ids={2}, blocked_ids=set()
    )
    assert not is_id_allowed_by_mode(
        1, mode="blacklist", allowed_ids={1}, blocked_ids={1}
    )
    assert is_id_allowed_by_mode(2, mode="blacklist", allowed_ids={1}, blocked_ids={1})
    # allowlist 空名单 = 不限制（对齐 [access]）
    assert is_id_allowed_by_mode(
        999, mode="allowlist", allowed_ids=set(), blocked_ids={999}
    )
    assert is_id_allowed_by_mode(
        1, mode="allowlist", allowed_ids={1, 2}, blocked_ids={1}
    )
    assert not is_id_allowed_by_mode(
        3, mode="allowlist", allowed_ids={1, 2}, blocked_ids=set()
    )


def test_process_every_message_modes_and_empty_allowlist() -> None:
    cfg_off = Config.from_mapping(
        {
            "core": {
                "process_every_message_mode": "off",
                "process_every_message_blocked_group_ids": [100],
            }
        },
        strict=False,
    )
    assert cfg_off.is_group_every_message_allowed(100) is True
    assert cfg_off.is_mention_only_group(100) is False

    cfg_block = Config.from_mapping(
        {
            "core": {
                "process_every_message_mode": "blacklist",
                "process_every_message_blocked_group_ids": [100],
            }
        },
        strict=False,
    )
    assert cfg_block.is_group_every_message_allowed(100) is False
    assert cfg_block.is_mention_only_group(100) is True
    assert cfg_block.is_group_every_message_allowed(200) is True

    cfg_allow_empty = Config.from_mapping(
        {
            "core": {
                "process_every_message_mode": "allowlist",
                "process_every_message_allowed_group_ids": [],
            }
        },
        strict=False,
    )
    assert cfg_allow_empty.is_group_every_message_allowed(100) is True

    cfg_allow = Config.from_mapping(
        {
            "core": {
                "process_every_message_mode": "allowlist",
                "process_every_message_allowed_group_ids": [200],
            }
        },
        strict=False,
    )
    assert cfg_allow.is_group_every_message_allowed(200) is True
    assert cfg_allow.is_group_every_message_allowed(100) is False
    assert cfg_allow.is_mention_only_group(100) is True


def test_legacy_mention_only_group_ids_warns_and_maps_to_blacklist(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING):
        cfg = Config.from_mapping(
            {"core": {"mention_only_group_ids": [111, 222]}},
            strict=False,
        )
    assert "core.mention_only_group_ids" in caplog.text
    assert cfg.process_every_message_mode == "blacklist"
    assert cfg.process_every_message_blocked_group_ids == [111, 222]
    assert cfg.is_mention_only_group(111) is True
    assert cfg.is_mention_only_group(333) is False


def test_legacy_mention_only_group_ids_merges_with_explicit_blocked() -> None:
    cfg = Config.from_mapping(
        {
            "core": {
                "process_every_message_mode": "blacklist",
                "process_every_message_blocked_group_ids": [111, 333],
                "mention_only_group_ids": [222, 333],
            }
        },
        strict=False,
    )
    assert cfg.process_every_message_mode == "blacklist"
    assert cfg.process_every_message_blocked_group_ids == [111, 333, 222]


def test_reply_judge_and_message_polish_access_lists() -> None:
    cfg = Config.from_mapping(
        {
            "reply_judge": {
                "enabled": True,
                "mode": "allowlist",
                "allowed_group_ids": [1001],
                "blocked_group_ids": [1002],
            },
            "message_polish": {
                "enabled": True,
                "mode": "blacklist",
                "blocked_group_ids": [2001],
                "blocked_private_ids": [3001],
            },
        },
        strict=False,
    )
    assert cfg.reply_judge_enabled() is True
    assert cfg.reply_judge_enabled(1001) is True
    assert cfg.reply_judge_enabled(1002) is False
    assert cfg.reply_judge_enabled(1003) is False

    assert cfg.message_polish_enabled() is True
    assert cfg.message_polish_enabled(group_id=2001) is False
    assert cfg.message_polish_enabled(group_id=2002) is True
    assert cfg.message_polish_enabled(user_id=3001, is_private=True) is False
    assert cfg.message_polish_enabled(user_id=3002, is_private=True) is True


def test_message_polish_allowlist_empty_dimension_unrestricted() -> None:
    cfg = Config.from_mapping(
        {
            "message_polish": {
                "enabled": True,
                "mode": "allowlist",
                "allowed_group_ids": [2001],
                "allowed_private_ids": [],
            }
        },
        strict=False,
    )
    assert cfg.message_polish_enabled(group_id=2001) is True
    assert cfg.message_polish_enabled(group_id=2002) is False
    assert cfg.message_polish_enabled(user_id=3001, is_private=True) is True


@pytest.mark.asyncio
async def test_message_polish_service_skips_blocked_group_and_private() -> None:
    cfg = Config.from_mapping(
        {
            "message_polish": {
                "enabled": True,
                "mode": "blacklist",
                "blocked_group_ids": [2001],
                "blocked_private_ids": [3001],
            }
        },
        strict=False,
    )
    requester = SimpleNamespace(request=AsyncMock())
    service = MessagePolishService(requester=requester, config_getter=lambda: cfg)

    out_group = await service.polish(
        "原文内容",
        context={"request_type": "group", "group_id": 2001, "user_id": 999},
    )
    assert out_group == "原文内容"

    out_private = await service.polish(
        "私聊原文",
        context={"request_type": "private", "user_id": 3001},
    )
    assert out_private == "私聊原文"
    requester.request.assert_not_awaited()


def test_feature_access_lists_hot_reload_in_place() -> None:
    base = Config.from_mapping(
        {
            "core": {"process_every_message_mode": "off"},
            "reply_judge": {"enabled": True, "mode": "off"},
            "message_polish": {"enabled": True, "mode": "off"},
        },
        strict=False,
    )
    updated = Config.from_mapping(
        {
            "core": {
                "process_every_message_mode": "allowlist",
                "process_every_message_allowed_group_ids": [555],
            },
            "reply_judge": {
                "enabled": True,
                "mode": "blacklist",
                "blocked_group_ids": [666],
            },
            "message_polish": {
                "enabled": True,
                "mode": "allowlist",
                "allowed_group_ids": [777],
                "allowed_private_ids": [888],
            },
        },
        strict=False,
    )
    changes: dict[str, tuple[Any, Any]] = base.update_from(updated)
    assert "process_every_message_mode" in changes
    assert "reply_judge.mode" in changes
    assert "message_polish.mode" in changes
    assert base.is_group_every_message_allowed(555) is True
    assert base.is_group_every_message_allowed(556) is False
    assert base.reply_judge_enabled(666) is False
    assert base.reply_judge_enabled(667) is True
    assert base.message_polish_enabled(group_id=777) is True
    assert base.message_polish_enabled(group_id=778) is False
    assert base.message_polish_enabled(user_id=888, is_private=True) is True
    assert base.message_polish_enabled(user_id=889, is_private=True) is False


def test_legacy_mention_only_group_ids_handles_blank_mode_string() -> None:
    cfg = Config.from_mapping(
        {
            "core": {
                "process_every_message_mode": "   ",
                "mention_only_group_ids": [111],
            }
        },
        strict=False,
    )
    assert cfg.process_every_message_mode == "blacklist"
    assert cfg.is_group_every_message_allowed(111) is False
    assert cfg.is_group_every_message_allowed(222) is True
