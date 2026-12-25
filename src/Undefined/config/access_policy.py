"""可复用的功能级黑白名单访问控制辅助逻辑（对齐 [access] 语义）。"""

from __future__ import annotations

from collections.abc import Collection
import logging
from typing import Any, Final

logger = logging.getLogger(__name__)

VALID_ACCESS_MODES: Final[frozenset[str]] = frozenset({"off", "blacklist", "allowlist"})


def normalize_access_mode(raw: Any, *, field_name: str = "mode") -> str:
    """归一化访问控制模式为 off / blacklist / allowlist；非法值告警并回退 off。"""
    if raw is None:
        return "off"
    normalized = str(raw).strip().lower()
    if not normalized:
        return "off"
    if normalized not in VALID_ACCESS_MODES:
        logger.warning(
            "[配置] %s 非法（仅支持 off/blacklist/allowlist），已回退为 off: %s",
            field_name,
            raw,
        )
        return "off"
    return normalized


def is_id_allowed_by_mode(
    target_id: int,
    *,
    mode: str,
    allowed_ids: Collection[int],
    blocked_ids: Collection[int],
) -> bool:
    """按 [access] 语义判断目标 ID 是否允许启用功能。

    - ``off``: 不限制，始终返回 True；
    - ``blacklist``: 名单留空 = 全部启用；命中 ``blocked_ids`` 返回 False；
    - ``allowlist``: 对应维度名单留空 = 不限制（返回 True）；非空时仅名单内返回 True。
    """
    normalized_mode = str(mode or "off").strip().lower()
    normalized_id = int(target_id)
    if normalized_mode == "off":
        return True
    if normalized_mode == "blacklist":
        return normalized_id not in blocked_ids
    if normalized_mode == "allowlist":
        if not allowed_ids:
            return True
        return normalized_id in allowed_ids
    return True
