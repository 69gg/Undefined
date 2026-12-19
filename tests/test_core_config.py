from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from Undefined.config.loader import Config
from Undefined.config.env_registry import ENV_REGISTRY


_MINIMAL = """
[onebot]
ws_url = "ws://127.0.0.1:3001"
[models.chat]
api_url = "https://api.example/v1"
api_key = "sk-test"
model_name = "gpt-test"
"""


def _load(tmp_path: Path, extra: str = "") -> Config:
    config_path = tmp_path / "config.toml"
    config_path.write_text(_MINIMAL + extra, "utf-8")
    return Config.load(config_path, strict=False)


def test_missing_tool_call_retries_defaults_to_three(tmp_path: Path) -> None:
    cfg = _load(tmp_path)
    assert cfg.missing_tool_call_retries == 3


def test_missing_tool_call_retries_clamps_negative(tmp_path: Path) -> None:
    cfg = _load(tmp_path, "\n[core]\nmissing_tool_call_retries = -1\n")
    assert cfg.missing_tool_call_retries == 0


def test_missing_tool_call_retries_loads_explicit_value(tmp_path: Path) -> None:
    cfg = _load(tmp_path, "\n[core]\nmissing_tool_call_retries = 5\n")
    assert cfg.missing_tool_call_retries == 5


def test_group_llm_queue_limit_defaults_and_env_precedence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GROUP_LLM_QUEUE_MAX_PENDING", raising=False)
    assert _load(tmp_path).group_llm_queue_max_pending == 128
    assert ENV_REGISTRY[("core", "group_llm_queue_max_pending")] == (
        "GROUP_LLM_QUEUE_MAX_PENDING"
    )
    monkeypatch.setenv("GROUP_LLM_QUEUE_MAX_PENDING", "32")
    assert _load(tmp_path).group_llm_queue_max_pending == 32
    assert (
        _load(
            tmp_path, "\n[core]\ngroup_llm_queue_max_pending = 7\n"
        ).group_llm_queue_max_pending
        == 7
    )


@pytest.mark.parametrize("value", [0, -1, True, False, 1.5, "bad", "0", "", []])
def test_invalid_group_llm_queue_limit_is_rejected(value: Any) -> None:
    with pytest.raises(
        ValueError, match="core.group_llm_queue_max_pending 必须为正整数"
    ):
        Config.from_mapping(
            {"core": {"group_llm_queue_max_pending": value}}, strict=False
        )


def test_invalid_group_llm_queue_limit_env_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GROUP_LLM_QUEUE_MAX_PENDING", "-1")
    with pytest.raises(ValueError, match="必须为正整数"):
        _load(tmp_path)


def test_mention_only_group_ids_defaults_to_empty(tmp_path: Path) -> None:
    cfg = _load(tmp_path)
    assert cfg.mention_only_group_ids == []
    assert cfg.is_mention_only_group(111) is False
    # 刻意不提供环境变量回退，防止以后误加
    assert ("core", "mention_only_group_ids") not in ENV_REGISTRY


def test_mention_only_group_ids_loads_list_and_membership(tmp_path: Path) -> None:
    cfg = _load(tmp_path, "\n[core]\nmention_only_group_ids = [111, 222]\n")
    assert cfg.mention_only_group_ids == [111, 222]
    assert cfg.is_mention_only_group(111) is True
    assert cfg.is_mention_only_group(222) is True
    assert cfg.is_mention_only_group(333) is False


def test_mention_only_group_ids_coerces_comma_string(tmp_path: Path) -> None:
    cfg = _load(tmp_path, '\n[core]\nmention_only_group_ids = "111,222"\n')
    assert cfg.mention_only_group_ids == [111, 222]
    assert cfg.is_mention_only_group(111) is True
