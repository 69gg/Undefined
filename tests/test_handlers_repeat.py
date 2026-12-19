"""MessageHandler 复读功能测试"""

from __future__ import annotations

import asyncio
import base64
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from Undefined.attachments import AttachmentRegistry
from Undefined.handlers import (
    MessageHandler,
    REPEAT_REPLY_HISTORY_PREFIX,
)


def _build_handler(
    *,
    repeat_enabled: bool = False,
    repeat_threshold: int = 3,
    repeat_cooldown_minutes: int = 60,
    inverted_question_enabled: bool = False,
    keyword_reply_enabled: bool = False,
) -> Any:
    handler: Any = MessageHandler.__new__(MessageHandler)
    handler.config = SimpleNamespace(
        bot_qq=10000,
        repeat_enabled=repeat_enabled,
        repeat_threshold=repeat_threshold,
        repeat_cooldown_minutes=repeat_cooldown_minutes,
        inverted_question_enabled=inverted_question_enabled,
        keyword_reply_enabled=keyword_reply_enabled,
        bilibili_auto_extract_enabled=False,
        arxiv_auto_extract_enabled=False,
        should_process_group_message=lambda is_at_bot=False: True,
        should_process_private_message=lambda: True,
        is_group_allowed=lambda _gid: True,
        is_private_allowed=lambda _uid: True,
        access_control_enabled=lambda: False,
        process_every_message=True,
        is_mention_only_group=lambda _gid: False,
    )
    handler.history_manager = SimpleNamespace(
        add_group_message=AsyncMock(),
        add_private_message=AsyncMock(),
    )
    handler.sender = SimpleNamespace(
        send_group_message=AsyncMock(),
        send_private_message=AsyncMock(),
    )
    handler.pipeline_registry = SimpleNamespace(
        run=AsyncMock(return_value=[]),
    )
    handler._pipelines_initialized = True
    handler.ai_coordinator = SimpleNamespace(
        handle_auto_reply=AsyncMock(),
        handle_private_reply=AsyncMock(),
        _is_at_bot=lambda _mc: False,
    )
    handler.ai = SimpleNamespace(
        attachment_registry=None,
        _meme_service=None,
        _cognitive_service=None,
        memory_storage=None,
        model_pool=SimpleNamespace(
            handle_private_message=AsyncMock(return_value=False)
        ),
    )
    handler.onebot = SimpleNamespace(
        get_group_info=AsyncMock(return_value={"group_name": "测试群"}),
        get_stranger_info=AsyncMock(return_value={"nickname": "用户"}),
        get_msg=AsyncMock(return_value=None),
        get_forward_msg=AsyncMock(return_value=None),
    )
    handler.command_dispatcher = SimpleNamespace(
        parse_command=lambda _t: None,
    )
    handler._background_tasks = set()
    handler._repeat_counter = {}
    handler._repeat_locks = {}
    handler._repeat_cooldown = {}
    handler._profile_name_refresh_cache = {}
    handler._bot_nickname_cache = SimpleNamespace(
        get_nicknames=AsyncMock(return_value=frozenset()),
    )
    return handler


def _group_event(
    group_id: int = 30001,
    sender_id: int = 20001,
    text: str = "hello",
) -> dict[str, Any]:
    return {
        "post_type": "message",
        "message_type": "group",
        "group_id": group_id,
        "user_id": sender_id,
        "message_id": 1,
        "sender": {
            "user_id": sender_id,
            "card": f"用户{sender_id}",
            "nickname": f"昵称{sender_id}",
            "role": "member",
            "title": "",
        },
        "message": [{"type": "text", "data": {"text": text}}],
    }


def _group_forward_event(
    *,
    group_id: int = 30001,
    sender_id: int = 20001,
    forward_id: str = "forward-raw",
) -> dict[str, Any]:
    event = _group_event(group_id=group_id, sender_id=sender_id, text="")
    event["message"] = [{"type": "forward", "data": {"id": forward_id}}]
    return event


_PNG_BYTES: bytes = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR"
    b"\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00"
    b"\x90wS\xde"
    b"\x00\x00\x00\x0cIDATx\x9cc``\x00\x00\x00\x02\x00\x01"
    b"\x0b\xe7\x02\x9d"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)


# ── 基础：复读未启用时不触发 ──


@pytest.mark.asyncio
async def test_repeat_disabled_does_not_repeat() -> None:
    handler = _build_handler(repeat_enabled=False)
    for uid in [20001, 20002, 20003]:
        await handler.handle_message(_group_event(sender_id=uid, text="hello"))

    handler.sender.send_group_message.assert_not_called()


# ── 复读触发：3条相同消息来自不同人 ──


@pytest.mark.asyncio
async def test_repeat_triggers_on_3_identical_from_different_senders() -> None:
    handler = _build_handler(repeat_enabled=True)
    for uid in [20001, 20002]:
        await handler.handle_message(_group_event(sender_id=uid, text="hello"))

    handler.pipeline_registry.run.reset_mock()
    handler.ai_coordinator.handle_auto_reply.reset_mock()
    await handler.handle_message(_group_event(sender_id=20003, text="hello"))

    handler.sender.send_group_message.assert_called_once()
    call = handler.sender.send_group_message.call_args
    assert call.args[0] == 30001
    assert call.args[1] == "hello"
    assert call.kwargs.get("history_prefix") == REPEAT_REPLY_HISTORY_PREFIX
    handler.pipeline_registry.run.assert_not_called()
    handler.ai_coordinator.handle_auto_reply.assert_not_called()
    handler._bot_nickname_cache.get_nicknames.assert_not_called()


@pytest.mark.asyncio
async def test_repeat_renders_image_attachment_instead_of_sending_uid_text(
    tmp_path: Path,
) -> None:
    registry = AttachmentRegistry(
        registry_path=tmp_path / "attachment_registry.json",
        cache_dir=tmp_path / "attachments",
    )
    record = await registry.register_bytes(
        "group:30001",
        _PNG_BYTES,
        kind="image",
        display_name="repeat.png",
        source_kind="test",
    )
    handler = _build_handler(repeat_enabled=True)
    handler.sender.attachment_registry = registry
    attachment_ref = record.prompt_ref()
    text = f'<attachment uid="{record.uid}"/>'

    for uid in [20001, 20002, 20003]:
        triggered = await handler._maybe_trigger_repeat(
            30001,
            uid,
            text,
            attachments=[attachment_ref],
        )

    assert triggered is True
    handler.sender.send_group_message.assert_called_once()
    call = handler.sender.send_group_message.call_args
    assert call.args[0] == 30001
    assert "[CQ:image,file=file://" in call.args[1]
    assert "<attachment" not in call.args[1]
    assert "[图片 uid=" not in call.args[1]
    assert call.kwargs["history_prefix"] == REPEAT_REPLY_HISTORY_PREFIX
    assert call.kwargs["history_message"] == f"[图片 uid={record.uid} name=repeat.png]"
    assert call.kwargs["attachments"][0]["uid"] == record.uid


@pytest.mark.asyncio
async def test_repeat_skips_attachment_when_registry_missing() -> None:
    handler = _build_handler(repeat_enabled=True)
    text = '<attachment uid="pic_missing_registry"/>'
    attachment_ref = {
        "uid": "pic_missing_registry",
        "kind": "image",
        "media_type": "image",
        "display_name": "missing.png",
    }

    results = [
        await handler._maybe_trigger_repeat(
            30001,
            uid,
            text,
            attachments=[attachment_ref],
        )
        for uid in [20001, 20002, 20003]
    ]

    assert results[-1] is False
    handler.sender.send_group_message.assert_not_called()


@pytest.mark.asyncio
async def test_repeat_releases_group_lock_before_sending() -> None:
    handler = _build_handler(repeat_enabled=True)
    observed_locked: list[bool] = []

    async def _send_group_message(group_id: int, _text: str, **_kwargs: Any) -> None:
        observed_locked.append(handler._get_repeat_lock(group_id).locked())

    handler.sender.send_group_message = AsyncMock(side_effect=_send_group_message)

    for uid in [20001, 20002, 20003]:
        await handler._maybe_trigger_repeat(30001, uid, "hello")

    assert observed_locked == [False]


# ── 不触发：3条相同消息来自同一人 ──


@pytest.mark.asyncio
async def test_repeat_does_not_trigger_from_same_sender() -> None:
    handler = _build_handler(repeat_enabled=True)
    for _ in range(3):
        await handler.handle_message(_group_event(sender_id=20001, text="hello"))

    handler.sender.send_group_message.assert_not_called()


# ── 不触发：消息内容不同 ──


@pytest.mark.asyncio
async def test_repeat_does_not_trigger_for_different_texts() -> None:
    handler = _build_handler(repeat_enabled=True)
    for uid, text in [(20001, "hello"), (20002, "world"), (20003, "hello")]:
        await handler.handle_message(_group_event(sender_id=uid, text=text))

    handler.sender.send_group_message.assert_not_called()


# ── 防重复：触发后计数器清空 ──


@pytest.mark.asyncio
async def test_repeat_clears_counter_after_trigger() -> None:
    handler = _build_handler(repeat_enabled=True, repeat_cooldown_minutes=0)
    # 第一轮：3条相同触发复读
    for uid in [20001, 20002, 20003]:
        await handler.handle_message(_group_event(sender_id=uid, text="hello"))

    assert handler.sender.send_group_message.call_count == 1

    # 第二轮：再来3条相同应再次触发（无冷却）
    for uid in [20004, 20005, 20006]:
        await handler.handle_message(_group_event(sender_id=uid, text="hello"))

    assert handler.sender.send_group_message.call_count == 2


# ── 倒问号：问号消息触发倒问号 ──


@pytest.mark.asyncio
async def test_inverted_question_sends_inverted_mark() -> None:
    handler = _build_handler(repeat_enabled=True, inverted_question_enabled=True)
    for uid in [20001, 20002, 20003]:
        await handler.handle_message(_group_event(sender_id=uid, text="?"))

    handler.sender.send_group_message.assert_called_once()
    call = handler.sender.send_group_message.call_args
    assert call.args[1] == "¿"


@pytest.mark.asyncio
async def test_inverted_question_multiple_marks() -> None:
    handler = _build_handler(repeat_enabled=True, inverted_question_enabled=True)
    for uid in [20001, 20002, 20003]:
        await handler.handle_message(_group_event(sender_id=uid, text="???"))

    handler.sender.send_group_message.assert_called_once()
    call = handler.sender.send_group_message.call_args
    assert call.args[1] == "¿¿¿"


@pytest.mark.asyncio
async def test_inverted_question_chinese_question_mark() -> None:
    handler = _build_handler(repeat_enabled=True, inverted_question_enabled=True)
    for uid in [20001, 20002, 20003]:
        await handler.handle_message(_group_event(sender_id=uid, text="？"))

    handler.sender.send_group_message.assert_called_once()
    call = handler.sender.send_group_message.call_args
    assert call.args[1] == "¿"


@pytest.mark.asyncio
async def test_inverted_question_disabled_sends_normal_text() -> None:
    handler = _build_handler(repeat_enabled=True, inverted_question_enabled=False)
    for uid in [20001, 20002, 20003]:
        await handler.handle_message(_group_event(sender_id=uid, text="?"))

    handler.sender.send_group_message.assert_called_once()
    call = handler.sender.send_group_message.call_args
    assert call.args[1] == "?"


@pytest.mark.asyncio
async def test_inverted_question_mixed_text_not_triggered() -> None:
    """非纯问号消息不受倒问号影响，正常复读。"""
    handler = _build_handler(repeat_enabled=True, inverted_question_enabled=True)
    for uid in [20001, 20002, 20003]:
        await handler.handle_message(_group_event(sender_id=uid, text="what?"))

    handler.sender.send_group_message.assert_called_once()
    call = handler.sender.send_group_message.call_args
    assert call.args[1] == "what?"


# ── 不同群互不干扰 ──


@pytest.mark.asyncio
async def test_repeat_groups_are_independent() -> None:
    handler = _build_handler(repeat_enabled=True)
    # 群A: 2条相同
    await handler.handle_message(
        _group_event(group_id=30001, sender_id=20001, text="hi")
    )
    await handler.handle_message(
        _group_event(group_id=30001, sender_id=20002, text="hi")
    )
    # 群B: 3条相同
    for uid in [30001, 30002, 30003]:
        await handler.handle_message(
            _group_event(group_id=30002, sender_id=uid, text="hi")
        )

    # 群B触发，群A未触发
    assert handler.sender.send_group_message.call_count == 1
    call = handler.sender.send_group_message.call_args
    assert call.args[0] == 30002


# ── 计数器窗口：只看最近 N 条 ──


@pytest.mark.asyncio
async def test_repeat_counter_sliding_window() -> None:
    handler = _build_handler(repeat_enabled=True)
    # 发5条不同消息
    for i in range(5):
        await handler.handle_message(_group_event(sender_id=20001 + i, text=f"msg{i}"))
    # 再发3条相同
    for uid in [20010, 20011, 20012]:
        await handler.handle_message(_group_event(sender_id=uid, text="hello"))

    handler.sender.send_group_message.assert_called_once()
    call = handler.sender.send_group_message.call_args
    assert call.args[1] == "hello"


# ── bot 自身发言后不触发复读 ──

BOT_QQ = 10000


@pytest.mark.asyncio
async def test_repeat_no_trigger_when_bot_sends_before_users() -> None:
    """bot 先发，后面用户再发相同消息，不应触发复读。"""
    handler = _build_handler(repeat_enabled=True)
    # bot 先发
    await handler.handle_message(_group_event(sender_id=BOT_QQ, text="hello"))
    # 两个用户跟发
    for uid in [20001, 20002]:
        await handler.handle_message(_group_event(sender_id=uid, text="hello"))

    handler.sender.send_group_message.assert_not_called()


@pytest.mark.asyncio
async def test_repeat_no_trigger_when_bot_sends_in_middle() -> None:
    """用户发到一半，bot 插入相同消息，之后用户再凑满阈值，不应触发复读。"""
    handler = _build_handler(repeat_enabled=True)
    # 两个用户先发
    await handler.handle_message(_group_event(sender_id=20001, text="hello"))
    await handler.handle_message(_group_event(sender_id=20002, text="hello"))
    # bot 插入
    await handler.handle_message(_group_event(sender_id=BOT_QQ, text="hello"))
    # 第三个用户发：此时窗口 [user2, bot, user3]，含 bot → 不触发
    await handler.handle_message(_group_event(sender_id=20003, text="hello"))

    handler.sender.send_group_message.assert_not_called()


@pytest.mark.asyncio
async def test_repeat_triggers_after_bot_window_slides_out() -> None:
    """bot 消息滑出窗口后，纯用户序列应正常触发复读（threshold=3）。"""
    handler = _build_handler(repeat_enabled=True, repeat_threshold=3)
    # bot 先发（进入窗口）
    await handler.handle_message(_group_event(sender_id=BOT_QQ, text="hello"))
    # 三个不同用户依次发：窗口变为 [user1, user2, user3]（bot 已滑出）
    for uid in [20001, 20002, 20003]:
        await handler.handle_message(_group_event(sender_id=uid, text="hello"))

    handler.sender.send_group_message.assert_called_once()
    assert handler.sender.send_group_message.call_args.args[1] == "hello"


# ── 可配置阈值 ──


@pytest.mark.asyncio
async def test_repeat_custom_threshold_2() -> None:
    """threshold=2 时，2 条不同发送者相同消息即触发复读。"""
    handler = _build_handler(repeat_enabled=True, repeat_threshold=2)
    for uid in [20001, 20002]:
        await handler.handle_message(_group_event(sender_id=uid, text="hi"))

    handler.sender.send_group_message.assert_called_once()
    assert handler.sender.send_group_message.call_args.args[1] == "hi"


@pytest.mark.asyncio
async def test_repeat_custom_threshold_4() -> None:
    """threshold=4 时，3 条不同发送者相同消息不触发，第 4 条才触发。"""
    handler = _build_handler(repeat_enabled=True, repeat_threshold=4)
    for uid in [20001, 20002, 20003]:
        await handler.handle_message(_group_event(sender_id=uid, text="hey"))
    handler.sender.send_group_message.assert_not_called()

    await handler.handle_message(_group_event(sender_id=20004, text="hey"))
    handler.sender.send_group_message.assert_called_once()
    assert handler.sender.send_group_message.call_args.args[1] == "hey"


# ── 冷却机制：复读后同一内容在冷却期内不再触发 ──


@pytest.mark.asyncio
async def test_repeat_cooldown_suppresses_same_text() -> None:
    """复读触发后，同一内容在冷却期内再次满足条件也不触发，但消息继续处理。"""
    handler = _build_handler(repeat_enabled=True, repeat_cooldown_minutes=60)
    # 第一轮：触发复读
    for uid in [20001, 20002, 20003]:
        await handler.handle_message(_group_event(sender_id=uid, text="草"))
    assert handler.sender.send_group_message.call_count == 1

    # 第二轮：同一内容，应被冷却抑制——复读不发送
    for uid in [20004, 20005, 20006]:
        await handler.handle_message(_group_event(sender_id=uid, text="草"))
    assert handler.sender.send_group_message.call_count == 1  # 不增加

    # 冷却抑制后消息应继续处理（到达 AI auto-reply），不应被 silently dropped
    assert handler.ai_coordinator.handle_auto_reply.call_count > 0


@pytest.mark.asyncio
async def test_group_forward_history_expands_but_ai_input_uses_forward_uid(
    tmp_path: Path,
) -> None:
    handler = _build_handler(repeat_enabled=False)
    registry = AttachmentRegistry(
        registry_path=tmp_path / "attachment_registry.json",
        cache_dir=tmp_path / "attachments",
    )
    handler.ai.attachment_registry = registry
    handler.onebot.get_forward_msg = AsyncMock(
        return_value=[
            {
                "sender": {"nickname": "Alice", "user_id": 123},
                "message": [{"type": "text", "data": {"text": "展开内容"}}],
            }
        ]
    )

    await handler.handle_message(_group_forward_event(forward_id="forward-raw"))

    history_kwargs = handler.history_manager.add_group_message.await_args.kwargs
    assert "[合并转发展开: forward-raw]" in history_kwargs["text_content"]
    assert "展开内容" in history_kwargs["text_content"]
    assert "<forward uid=" not in history_kwargs["text_content"]

    reply_args = handler.ai_coordinator.handle_auto_reply.await_args.args
    assert reply_args[2].startswith('<forward uid="forward_')
    prompt_refs = handler.ai_coordinator.handle_auto_reply.await_args.kwargs[
        "attachments"
    ]
    assert prompt_refs[0]["media_type"] == "forward"


@pytest.mark.asyncio
async def test_forward_meme_scan_enqueues_nested_images(tmp_path: Path) -> None:
    handler = _build_handler(repeat_enabled=False)
    registry = AttachmentRegistry(
        registry_path=tmp_path / "attachment_registry.json",
        cache_dir=tmp_path / "attachments",
    )
    enqueue = AsyncMock()
    handler.ai.attachment_registry = registry
    handler.ai._meme_service = SimpleNamespace(
        enabled=True,
        enqueue_incoming_attachments=enqueue,
    )
    payload = base64.b64encode(_PNG_BYTES).decode("ascii")
    handler.onebot.get_forward_msg = AsyncMock(
        return_value=[
            {
                "message": [
                    {"type": "text", "data": {"text": "图"}},
                    {"type": "image", "data": {"file": f"base64://{payload}"}},
                ]
            }
        ]
    )

    await handler._scan_forward_memes_for_ingest(
        message_content=[{"type": "forward", "data": {"id": "forward-raw"}}],
        chat_type="group",
        chat_id=30001,
        sender_id=20001,
        message_id=1,
        scope_key="group:30001",
    )
    tasks = list(handler._background_tasks)
    if tasks:
        await asyncio.gather(*tasks)

    enqueue.assert_awaited_once()
    await_args = enqueue.await_args
    assert await_args is not None
    kwargs = await_args.kwargs
    assert kwargs["chat_type"] == "group"
    assert kwargs["scope_key"] == "group:30001"
    assert kwargs["attachments"][0]["uid"].startswith("pic_")


@pytest.mark.asyncio
async def test_forward_meme_scan_ignores_non_awaitable_resolver(
    tmp_path: Path,
) -> None:
    handler = _build_handler(repeat_enabled=False)
    handler.ai.attachment_registry = AttachmentRegistry(
        registry_path=tmp_path / "attachment_registry.json",
        cache_dir=tmp_path / "attachments",
    )
    enqueue = AsyncMock()
    handler.ai._meme_service = SimpleNamespace(
        enabled=True,
        enqueue_incoming_attachments=enqueue,
    )
    requested: list[str] = []

    def _get_forward_msg(forward_id: str) -> list[dict[str, Any]]:
        requested.append(forward_id)
        return []

    handler.onebot.get_forward_msg = _get_forward_msg

    await handler._scan_forward_memes_for_ingest(
        message_content=[{"type": "forward", "data": {"id": "forward-raw"}}],
        chat_type="group",
        chat_id=30001,
        sender_id=20001,
        message_id=1,
        scope_key="group:30001",
    )

    assert requested == ["forward-raw"]
    enqueue.assert_not_awaited()


@pytest.mark.asyncio
async def test_repeat_cooldown_allows_different_text() -> None:
    """复读 "草" 后，不同内容 "lol" 仍可正常复读。"""
    handler = _build_handler(repeat_enabled=True, repeat_cooldown_minutes=60)
    for uid in [20001, 20002, 20003]:
        await handler.handle_message(_group_event(sender_id=uid, text="草"))
    assert handler.sender.send_group_message.call_count == 1

    for uid in [20004, 20005, 20006]:
        await handler.handle_message(_group_event(sender_id=uid, text="lol"))
    assert handler.sender.send_group_message.call_count == 2
    assert handler.sender.send_group_message.call_args.args[1] == "lol"


@pytest.mark.asyncio
async def test_repeat_cooldown_expired_allows_retrigger(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """冷却过期后，相同内容可以再次触发。"""
    import time as _time

    handler = _build_handler(repeat_enabled=True, repeat_cooldown_minutes=60)
    # 第一轮：触发
    for uid in [20001, 20002, 20003]:
        await handler.handle_message(_group_event(sender_id=uid, text="草"))
    assert handler.sender.send_group_message.call_count == 1

    # 模拟时间流逝 61 分钟
    original_monotonic = _time.monotonic
    monkeypatch.setattr(_time, "monotonic", lambda: original_monotonic() + 3660)

    # 第二轮：冷却已过期，应触发
    for uid in [20004, 20005, 20006]:
        await handler.handle_message(_group_event(sender_id=uid, text="草"))
    assert handler.sender.send_group_message.call_count == 2


@pytest.mark.asyncio
async def test_repeat_cooldown_zero_disables() -> None:
    """cooldown=0 时不启用冷却，连续复读同一内容仍可触发。"""
    handler = _build_handler(repeat_enabled=True, repeat_cooldown_minutes=0)
    for uid in [20001, 20002, 20003]:
        await handler.handle_message(_group_event(sender_id=uid, text="草"))
    assert handler.sender.send_group_message.call_count == 1

    for uid in [20004, 20005, 20006]:
        await handler.handle_message(_group_event(sender_id=uid, text="草"))
    assert handler.sender.send_group_message.call_count == 2
    # cooldown=0 不应写入任何冷却记录（防止内存泄漏）
    assert len(handler._repeat_cooldown) == 0


@pytest.mark.asyncio
async def test_repeat_cooldown_question_mark_normalization() -> None:
    """全角问号 ？ 和半角问号 ? 视为等价，复读后互相抑制。"""
    handler = _build_handler(
        repeat_enabled=True,
        repeat_cooldown_minutes=60,
        inverted_question_enabled=True,
    )
    # 全角问号触发复读
    for uid in [20001, 20002, 20003]:
        await handler.handle_message(_group_event(sender_id=uid, text="？？？"))
    assert handler.sender.send_group_message.call_count == 1
    assert handler.sender.send_group_message.call_args.args[1] == "¿¿¿"

    # 半角问号——应被冷却抑制（？和 ? 等价）
    for uid in [20004, 20005, 20006]:
        await handler.handle_message(_group_event(sender_id=uid, text="???"))
    assert handler.sender.send_group_message.call_count == 1  # 不增加


@pytest.mark.asyncio
async def test_repeat_cooldown_multiple_texts_tracked() -> None:
    """多种不同内容各自独立冷却。"""
    handler = _build_handler(repeat_enabled=True, repeat_cooldown_minutes=60)
    # 复读 "草"
    for uid in [20001, 20002, 20003]:
        await handler.handle_message(_group_event(sender_id=uid, text="草"))
    # 复读 "lol"
    for uid in [20004, 20005, 20006]:
        await handler.handle_message(_group_event(sender_id=uid, text="lol"))
    assert handler.sender.send_group_message.call_count == 2

    # "草" 再次满足条件 → 冷却中，不触发
    for uid in [20007, 20008, 20009]:
        await handler.handle_message(_group_event(sender_id=uid, text="草"))
    assert handler.sender.send_group_message.call_count == 2

    # "lol" 再次满足条件 → 冷却中，不触发
    for uid in [20010, 20011, 20012]:
        await handler.handle_message(_group_event(sender_id=uid, text="lol"))
    assert handler.sender.send_group_message.call_count == 2


@pytest.mark.asyncio
async def test_repeat_cooldown_groups_independent() -> None:
    """不同群的冷却互不影响。"""
    handler = _build_handler(repeat_enabled=True, repeat_cooldown_minutes=60)
    # 群A 复读 "草"
    for uid in [20001, 20002, 20003]:
        await handler.handle_message(
            _group_event(group_id=30001, sender_id=uid, text="草")
        )
    assert handler.sender.send_group_message.call_count == 1

    # 群B 复读 "草" — 不同群，不受群A冷却影响
    for uid in [20004, 20005, 20006]:
        await handler.handle_message(
            _group_event(group_id=30002, sender_id=uid, text="草")
        )
    assert handler.sender.send_group_message.call_count == 2
