from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from Undefined.skills.toolsets.group.get_honor_info.handler import execute


@pytest.mark.asyncio
async def test_get_honor_info_reads_current_talkative_and_talkative_list() -> None:
    onebot = SimpleNamespace(
        _call_api=AsyncMock(
            return_value={
                "status": "ok",
                "retcode": 0,
                "data": {
                    "group_id": 1074091596,
                    "current_talkative": {
                        "user_id": 1654152590,
                        "nickname": "NaN",
                        "day_count": 5,
                    },
                    "talkative_list": [
                        {
                            "user_id": 3907823959,
                            "nickname": "Tester2",
                            "description": "连续7天",
                        }
                    ],
                    "performer_list": [],
                },
            }
        )
    )

    result = await execute({"group_id": 1074091596}, {"onebot_client": onebot})

    assert "👑 龙王: NaN (1654152590) - 已蝉联 5 天" in result
    assert "✨ 历史龙王:" in result
    assert "Tester2 (3907823959) [连续7天]" in result


@pytest.mark.asyncio
async def test_get_honor_info_falls_back_to_legacy_talkative_field() -> None:
    onebot = SimpleNamespace(
        _call_api=AsyncMock(
            return_value={
                "status": "ok",
                "retcode": 0,
                "data": {
                    "talkative": {
                        "user_id": 10001,
                        "nickname": "Legacy",
                        "day_count": 2,
                    },
                    "talkative_list": [],
                },
            }
        )
    )

    result = await execute({"group_id": 10001}, {"onebot_client": onebot})

    assert "👑 龙王: Legacy (10001) - 已蝉联 2 天" in result
    assert "历史龙王" not in result
