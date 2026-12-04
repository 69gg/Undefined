"""测试 Undefined 对 OneBot 11 message_sent、mface 及 data=null 的适配。"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from Undefined.attachments.registry import AttachmentRegistry
from Undefined.attachments.segments import register_message_attachments, segment_text
from Undefined.handlers.message_flow import MessageHandler
from Undefined.onebot.client import OneBotClient
from Undefined.utils import history as history_mod
from Undefined.utils.common import extract_text
from Undefined.utils.history import MessageHistoryManager


@pytest.mark.asyncio
async def test_dispatch_message_routes_message_sent() -> None:
    client = OneBotClient("ws://127.0.0.1:5700", "")
    received: list[dict[str, Any]] = []

    async def handler(event: dict[str, Any]) -> None:
        received.append(event)

    client.set_message_handler(handler)
    payload: dict[str, Any] = {
        "post_type": "message_sent",
        "message_type": "private",
        "user_id": 10000,
        "target_id": 20002,
        "message_id": 501,
        "message": [{"type": "text", "data": {"text": "手机同步消息"}}],
    }
    await client._dispatch_message(payload)
    if client._tasks:
        await asyncio.gather(*list(client._tasks))
    assert len(received) == 1
    assert received[0]["post_type"] == "message_sent"
    assert received[0]["target_id"] == 20002


@pytest.mark.asyncio
async def test_message_sent_records_history_with_dedup_and_target_id(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(history_mod, "HISTORY_DIR", str(tmp_path / "history"))
    history = MessageHistoryManager(max_records=50)
    await history._ensure_initialized()

    handler = object.__new__(MessageHandler)
    handler.config = SimpleNamespace(  # type: ignore[assignment]
        bot_qq=10000,
        is_group_allowed=lambda gid: gid == 9001,
        is_private_allowed=lambda uid: uid == 20002,
    )
    handler.history_manager = history
    handler.onebot = SimpleNamespace(  # type: ignore[assignment]
        get_msg=AsyncMock(return_value=None),
        get_forward_msg=AsyncMock(return_value=[]),
    )
    handler.ai = None  # type: ignore[assignment]
    handler._append_bot_repeat_counter = AsyncMock()  # type: ignore[method-assign]

    # 1. 群聊 message_sent 首次入史，同 message_id 第二次去重跳过
    group_event: dict[str, Any] = {
        "post_type": "message_sent",
        "message_type": "group",
        "group_id": 9001,
        "user_id": 10000,
        "message_id": 777,
        "sender": {"user_id": 10000, "nickname": "BotNick", "card": "BotCard"},
        "message": [{"type": "text", "data": {"text": "群自发消息"}}],
    }
    await handler.handle_message(group_event)
    await handler.handle_message(group_event)
    assert len(history._message_history["9001"]) == 1
    assert history._message_history["9001"][0]["message"] == "群自发消息"
    assert handler._append_bot_repeat_counter.await_count == 1

    # 2. 私聊 message_sent 写入 target_id (20002)，不写进 bot_qq (10000)
    private_event: dict[str, Any] = {
        "post_type": "message_sent",
        "message_type": "private",
        "user_id": 10000,
        "target_id": 20002,
        "message_id": 888,
        "sender": {"user_id": 10000, "nickname": "BotNick"},
        "message": [{"type": "text", "data": {"text": "私聊自发消息"}}],
    }
    await handler.handle_message(private_event)
    await handler.handle_message(private_event)
    assert "10000" not in history._private_message_history
    assert len(history._private_message_history["20002"]) == 1
    assert history._private_message_history["20002"][0]["message"] == "私聊自发消息"


@pytest.mark.asyncio
async def test_mface_text_and_attachment_registration(tmp_path: Path) -> None:
    segments: list[dict[str, Any]] = [
        {
            "type": "mface",
            "data": {
                "emoji_id": "abcdef123456",
                "emoji_package_id": 10057,
                "key": "k1",
                "summary": "[开心]",
                "url": "https://gxh.vip.qq.com/club/item/parcel/item/ab/abcdef123456/raw300.gif",
            },
        }
    ]
    assert extract_text(segments, 10000) == "[开心]"
    assert segment_text("mface", {"summary": "[开心]"}, None) == "[开心]"
    assert segment_text("mface", {}, None) == "[商城表情]"

    registry = AttachmentRegistry(
        registry_path=tmp_path / "registry.json",
        cache_dir=tmp_path / "cache",
    )
    fake_record = SimpleNamespace(
        prompt_ref=lambda: {
            "uid": "pic_mface_1",
            "media_type": "image",
            "display_name": "mface_abcdef123456.gif",
            "description": "",
        }
    )
    register_mock = AsyncMock(return_value=fake_record)
    registry.register_remote_url = register_mock  # type: ignore[method-assign]

    res = await register_message_attachments(
        registry=registry,
        segments=segments,
        scope_key="group:9001",
    )
    assert len(res.attachments) == 1
    assert res.attachments[0]["uid"] == "pic_mface_1"
    register_mock.assert_awaited_once()
    call_kwargs = register_mock.call_args.kwargs
    assert call_kwargs["kind"] == "image"
    assert call_kwargs["source_kind"] == "mface_url"
    assert call_kwargs["segment_data"]["sub_type"] == "1"
    assert call_kwargs["segment_data"]["summary"] == "[开心]"


@pytest.mark.asyncio
async def test_void_onebot_actions_accept_null_data() -> None:
    client = OneBotClient("ws://127.0.0.1:5700", "")
    null_resp: dict[str, Any] = {"status": "ok", "retcode": 0, "data": None}
    client._call_api_raw = AsyncMock(return_value=null_resp)  # type: ignore[method-assign]

    like_res = await client.send_like(20002, 5)
    assert like_res["data"] is None

    emoji_res = await client.set_msg_emoji_like(123, 76, mark_sent=False)
    assert emoji_res["data"] is None

    poke_res = await client.send_group_poke(9001, 20002, mark_sent=False)
    assert poke_res["data"] is None
