from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from Undefined.skills.toolsets.messages.list_emojis.handler import (
    execute as list_emojis_execute,
)
from Undefined.skills.toolsets.messages.lookup_emoji_id.handler import (
    execute as lookup_emoji_id_execute,
)
from Undefined.skills.toolsets.messages.react_message_emoji.handler import (
    execute as react_message_emoji_execute,
)
from Undefined.utils.message_turn import mark_message_sent_this_turn


def _runtime_config() -> Any:
    return SimpleNamespace(
        is_group_allowed=lambda _gid: True,
        is_private_allowed=lambda _uid: True,
    )


def _tool_context(**values: Any) -> dict[str, Any]:
    return {"mark_message_sent_this_turn": mark_message_sent_this_turn, **values}


@pytest.mark.asyncio
async def test_react_message_emoji_uses_trigger_message_id_and_alias() -> None:
    onebot_client = SimpleNamespace(
        get_msg=AsyncMock(return_value={"message_type": "group", "group_id": 1001}),
        fetch_emoji_like=AsyncMock(return_value={"emoji_likes": []}),
        set_msg_emoji_like=AsyncMock(return_value={}),
    )
    context: dict[str, Any] = _tool_context(
        request_type="group",
        group_id=1001,
        sender_id=2002,
        request_id="req-react-1",
        trigger_message_id=5555,
        runtime_config=_runtime_config(),
        onebot_client=onebot_client,
    )

    result = await react_message_emoji_execute({"emoji": "👍"}, context)

    assert result == "已为消息 5555 添加表情（emoji_id=76）"
    onebot_client.set_msg_emoji_like.assert_called_once_with(5555, 76, set_like=True)
    assert context["message_sent_this_turn"] is True


@pytest.mark.asyncio
async def test_react_message_emoji_skip_when_already_set() -> None:
    onebot_client = SimpleNamespace(
        get_msg=AsyncMock(return_value={"message_type": "group", "group_id": 1001}),
        fetch_emoji_like=AsyncMock(
            return_value={"emoji_likes": [{"emoji_id": 76, "is_liked": True}]}
        ),
        set_msg_emoji_like=AsyncMock(return_value={}),
    )
    context: dict[str, Any] = _tool_context(
        request_type="group",
        group_id=1001,
        request_id="req-react-2",
        trigger_message_id=6666,
        runtime_config=_runtime_config(),
        onebot_client=onebot_client,
    )

    result = await react_message_emoji_execute({"emoji_id": 76}, context)

    assert result == "消息 6666 已有 emoji_id=76，无需重复添加"
    onebot_client.set_msg_emoji_like.assert_not_called()


@pytest.mark.asyncio
async def test_react_message_emoji_reject_cross_session_by_default() -> None:
    onebot_client = SimpleNamespace(
        get_msg=AsyncMock(return_value={"message_type": "group", "group_id": 9999}),
        fetch_emoji_like=AsyncMock(return_value={}),
        set_msg_emoji_like=AsyncMock(return_value={}),
    )
    context: dict[str, Any] = _tool_context(
        request_type="group",
        group_id=1001,
        request_id="req-react-3",
        trigger_message_id=7777,
        runtime_config=_runtime_config(),
        onebot_client=onebot_client,
    )

    result = await react_message_emoji_execute({"emoji_id": 76}, context)

    assert "目标消息不属于当前会话" in result
    onebot_client.set_msg_emoji_like.assert_not_called()


@pytest.mark.asyncio
async def test_react_message_emoji_dedup_parallel_same_operation() -> None:
    async def delayed_set(*args: Any, **kwargs: Any) -> dict[str, Any]:
        await asyncio.sleep(0.05)
        return {}

    onebot_client = SimpleNamespace(
        get_msg=AsyncMock(return_value={"message_type": "group", "group_id": 1001}),
        fetch_emoji_like=AsyncMock(return_value={"emoji_likes": []}),
        set_msg_emoji_like=AsyncMock(side_effect=delayed_set),
    )
    context: dict[str, Any] = _tool_context(
        request_type="group",
        group_id=1001,
        request_id="req-react-4",
        trigger_message_id=8888,
        runtime_config=_runtime_config(),
        onebot_client=onebot_client,
    )

    result_1, result_2 = await asyncio.gather(
        react_message_emoji_execute({"emoji_id": 76}, context),
        react_message_emoji_execute({"emoji_id": 76}, context),
    )

    assert onebot_client.set_msg_emoji_like.call_count == 1
    assert sorted([result_1, result_2]) == sorted(
        [
            "已为消息 8888 添加表情（emoji_id=76）",
            "已跳过重复操作：消息 8888 的 emoji_id=76 已处理 action=set",
        ]
    )


@pytest.mark.asyncio
async def test_lookup_and_list_emoji_tools() -> None:
    lookup = await lookup_emoji_id_execute({"emoji": "点赞"}, {})
    listed = await list_emojis_execute({"keyword": "点赞", "limit": 5}, {})

    assert "emoji_id=76" in lookup
    assert "76" in listed


@pytest.mark.asyncio
async def test_react_message_emoji_napcat_emoji_likes_list_behavior() -> None:
    # 1. 点赞者列表非空时不知是否为 Bot 本人，不能跳过设置
    onebot_client_nonempty = SimpleNamespace(
        get_msg=AsyncMock(
            return_value={
                "message_type": "group",
                "group_id": 1001,
                "emoji_likes_list": [
                    {"emoji_id": "76", "emoji_type": "1", "likes_cnt": 1}
                ],
            }
        ),
        fetch_emoji_like=AsyncMock(
            return_value={
                "emojiLikesList": [
                    {"tinyId": "999", "nickName": "别人", "headUrl": ""}
                ],
                "isFirstPage": True,
                "isLastPage": True,
            }
        ),
        set_msg_emoji_like=AsyncMock(return_value={}),
    )
    context: dict[str, Any] = _tool_context(
        request_type="group",
        group_id=1001,
        request_id="req-react-nc-1",
        trigger_message_id=9001,
        runtime_config=_runtime_config(),
        onebot_client=onebot_client_nonempty,
    )
    result = await react_message_emoji_execute({"emoji_id": 76}, context)
    assert result == "已为消息 9001 添加表情（emoji_id=76）"
    onebot_client_nonempty.fetch_emoji_like.assert_awaited_once_with(9001, emoji_id=76)
    onebot_client_nonempty.set_msg_emoji_like.assert_awaited_once_with(
        9001, 76, set_like=True
    )

    # 2. get_msg.emoji_likes_list 明确无该表情且执行取消时，直接幂等跳过
    onebot_client_absent = SimpleNamespace(
        get_msg=AsyncMock(
            return_value={
                "message_type": "group",
                "group_id": 1001,
                "emoji_likes_list": [],
            }
        ),
        fetch_emoji_like=AsyncMock(),
        set_msg_emoji_like=AsyncMock(),
    )
    context_unset: dict[str, Any] = _tool_context(
        request_type="group",
        group_id=1001,
        request_id="req-react-nc-2",
        trigger_message_id=9002,
        runtime_config=_runtime_config(),
        onebot_client=onebot_client_absent,
    )
    unset_result = await react_message_emoji_execute(
        {"emoji_id": 76, "action": "unset"}, context_unset
    )
    assert unset_result == "消息 9002 当前未设置 emoji_id=76，无需取消"
    onebot_client_absent.fetch_emoji_like.assert_not_awaited()
    onebot_client_absent.set_msg_emoji_like.assert_not_awaited()


@pytest.mark.asyncio
async def test_onebot_client_fetch_emoji_like_sends_dual_format() -> None:
    from Undefined.onebot.client import OneBotClient

    client = OneBotClient("ws://example.invalid")
    called: list[tuple[str, dict[str, Any] | None]] = []

    async def _fake_call(
        action: str, params: dict[str, Any] | None = None, **_kwargs: Any
    ) -> dict[str, Any]:
        called.append((action, params))
        return {"status": "ok", "retcode": 0, "data": {"emojiLikesList": []}}

    client._call_api = _fake_call  # type: ignore[method-assign]
    await client.fetch_emoji_like(123, emoji_id=128077)
    assert called == [
        (
            "fetch_emoji_like",
            {
                "message_id": 123,
                "emoji_id": "128077",
                "emoji_type": "2",
                "emojiId": "128077",
                "emojiType": "2",
                "count": 20,
                "cookie": "",
            },
        )
    ]
