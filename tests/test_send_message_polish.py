from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock

import pytest

from Undefined.ai.client import AIClient
from Undefined.attachments import render_message_with_pic_placeholders
from Undefined.attachments.models import AttachmentRecord
from Undefined.config.models import ChatModelConfig
from Undefined.skills.toolsets.messages.send_message import (
    handler as send_message_handler,
)
from Undefined.skills.toolsets.messages.send_private_message import (
    handler as send_private_message_handler,
)
from Undefined.utils.message_targets import (
    parse_delivery_address,
    resolve_delivery_address,
)
from Undefined.utils.message_turn import mark_message_sent_this_turn


def _runtime_config(
    *,
    allow_group: bool = True,
    allow_private: bool = True,
) -> Any:
    return SimpleNamespace(
        is_group_allowed=lambda _gid: allow_group,
        is_private_allowed=lambda _uid: allow_private,
        group_access_denied_reason=lambda _gid: "whitelist",
        private_access_denied_reason=lambda _uid: "whitelist",
    )


def _tool_schema(name: str) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": "test tool",
            "parameters": {"type": "object", "properties": {}},
        },
    }


def _build_ask_client(
    *,
    responses: list[dict[str, Any]],
    execute_tool: Any,
    missing_tool_call_retries: int = 0,
) -> AIClient:
    client: Any = object.__new__(AIClient)
    client.runtime_config = SimpleNamespace(
        log_thinking=False,
        ai_request_max_retries=0,
        missing_tool_call_retries=missing_tool_call_retries,
        tool_search_enabled=False,
        prefetch_tools=[],
        prefetch_tools_hide=False,
    )
    client._prompt_builder = SimpleNamespace(
        build_messages=AsyncMock(return_value=[{"role": "user", "content": "hi"}]),
        end_summaries=[],
    )
    client.tool_manager = SimpleNamespace(
        get_openai_tools=lambda: [_tool_schema("end")],
        execute_tool=execute_tool,
    )
    client._filter_tools_for_runtime_config = lambda tools, **_kwargs: tools
    client._get_runtime_config = lambda: client.runtime_config
    client.model_selector = SimpleNamespace(wait_ready=AsyncMock())
    client.chat_config = ChatModelConfig(
        api_url="https://api.openai.com/v1",
        api_key="sk-test",
        model_name="chat-model",
        max_tokens=1024,
    )
    client._find_chat_config_by_name = lambda _name: client.chat_config
    client.submit_queued_llm_call = AsyncMock(side_effect=responses)
    client._search_wrapper = None
    client._end_summary_storage = None
    client._send_private_message_callback = None
    client._send_image_callback = None
    client.memory_storage = None
    client._knowledge_manager = None
    client._cognitive_service = None
    client._meme_service = None
    client._crawl4ai_capabilities = SimpleNamespace(
        available=False,
        error=None,
        proxy_config_available=False,
    )
    return cast(AIClient, client)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("context_extra", "args_extra", "expected_channel"),
    [
        ({"request_type": "group", "group_id": 10001}, {}, "qq_group"),
        ({"request_type": "private", "user_id": 20002}, {}, "qq_private"),
        (
            {
                "request_type": "private",
                "user_id": 20002,
                "channel": "wechat",
                "address": "wechat:20002",
            },
            {},
            "wechat",
        ),
        (
            {
                "request_type": "private",
                "user_id": 42,
                "webui_session": True,
            },
            {},
            "webui",
        ),
        (
            {
                "request_type": "group",
                "group_id": 10001,
            },
            {"target_type": "private", "target_id": 30003},
            "qq_private",
        ),
    ],
)
async def test_send_message_polishes_before_render_with_expected_channel(
    monkeypatch: pytest.MonkeyPatch,
    context_extra: dict[str, Any],
    args_extra: dict[str, Any],
    expected_channel: str,
) -> None:
    call_order: list[str] = []
    seen_channels: list[str | None] = []

    async def fake_polish(
        message: str,
        *,
        context: dict[str, Any] | None = None,
        channel: str | None = None,
    ) -> str:
        assert context is not None
        call_order.append("polish")
        seen_channels.append(channel)
        return f"polished:{message}"

    original_render = render_message_with_pic_placeholders

    async def tracked_render(message: str, **kwargs: Any) -> Any:
        call_order.append("render")
        return await original_render(message, **kwargs)

    monkeypatch.setattr(
        send_message_handler,
        "render_message_with_pic_placeholders",
        tracked_render,
    )

    sender = SimpleNamespace(
        send_address_message=AsyncMock(return_value="mid-1"),
    )
    context: dict[str, Any] = {
        "mark_message_sent_this_turn": mark_message_sent_this_turn,
        "runtime_config": _runtime_config(),
        "sender": sender,
        "polish_message_callback": fake_polish,
        **context_extra,
    }
    result = await send_message_handler.execute(
        {"message": "原始草稿", **args_extra},
        context,
    )

    assert result.startswith("消息已发送")
    assert call_order == ["polish", "render"]
    assert seen_channels == [expected_channel]
    send_call = sender.send_address_message.await_args
    assert send_call is not None
    assert send_call.args[1] == "polished:原始草稿"


@pytest.mark.asyncio
async def test_send_message_logical_session_polishes_with_logical_channel() -> None:
    polish_cb = AsyncMock(return_value="润色后逻辑消息")
    session_send = AsyncMock()
    context: dict[str, Any] = {
        "mark_message_sent_this_turn": mark_message_sent_this_turn,
        "logical_identity": "conv-1",
        "session_send_callback": session_send,
        "polish_message_callback": polish_cb,
    }

    result = await send_message_handler.execute({"message": "原始逻辑消息"}, context)

    assert result == "消息已排队"
    polish_cb.assert_awaited_once_with(
        "原始逻辑消息", context=context, channel="logical"
    )
    session_send.assert_awaited_once_with("润色后逻辑消息")


@pytest.mark.asyncio
async def test_send_message_access_denied_skips_polish() -> None:
    polish_cb = AsyncMock(return_value="should not run")
    sender = SimpleNamespace(send_address_message=AsyncMock())
    context: dict[str, Any] = {
        "mark_message_sent_this_turn": mark_message_sent_this_turn,
        "request_type": "group",
        "group_id": 10001,
        "runtime_config": _runtime_config(allow_group=False),
        "sender": sender,
        "polish_message_callback": polish_cb,
    }

    result = await send_message_handler.execute({"message": "hello"}, context)

    assert "访问控制拦截" in result
    polish_cb.assert_not_awaited()
    sender.send_address_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_send_private_message_polishes_before_render_and_skips_when_denied(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    call_order: list[str] = []

    async def fake_polish(
        message: str,
        *,
        context: dict[str, Any] | None = None,
        channel: str | None = None,
    ) -> str:
        assert context is not None
        call_order.append(f"polish:{channel}")
        return f"p:{message}"

    original_render = render_message_with_pic_placeholders

    async def tracked_render(message: str, **kwargs: Any) -> Any:
        call_order.append("render")
        return await original_render(message, **kwargs)

    monkeypatch.setattr(
        send_private_message_handler,
        "render_message_with_pic_placeholders",
        tracked_render,
    )

    sender = SimpleNamespace(send_address_message=AsyncMock(return_value="pm-1"))
    context: dict[str, Any] = {
        "mark_message_sent_this_turn": mark_message_sent_this_turn,
        "resolve_delivery_address": resolve_delivery_address,
        "parse_delivery_address": parse_delivery_address,
        "runtime_config": _runtime_config(allow_private=True),
        "sender": sender,
        "polish_message_callback": fake_polish,
    }

    result = await send_private_message_handler.execute(
        {"address": "wechat:888", "message": "私聊原文"},
        context,
    )
    assert "私聊消息已发送" in result
    assert call_order == ["polish:wechat", "render"]
    assert sender.send_address_message.await_args is not None
    assert sender.send_address_message.await_args.args[1] == "p:私聊原文"

    # 访问控制拒绝时不调用润色
    call_order.clear()
    denied_context = {
        **context,
        "runtime_config": _runtime_config(allow_private=False),
    }
    denied_result = await send_private_message_handler.execute(
        {"user_id": 888, "message": "私聊原文"},
        denied_context,
    )
    assert "访问控制拦截" in denied_result
    assert call_order == []


@pytest.mark.asyncio
async def test_ask_loop_injects_polish_callback_and_context_snapshots() -> None:
    captured_context: dict[str, Any] = {}

    async def execute_tool(
        name: str, _arguments: dict[str, Any], context: dict[str, Any]
    ) -> str:
        assert name == "end"
        captured_context.update(context)
        context["conversation_ended"] = True
        return "done"

    client = _build_ask_client(
        responses=[
            {
                "choices": [
                    {
                        "message": {
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "call_end",
                                    "type": "function",
                                    "function": {"name": "end", "arguments": "{}"},
                                }
                            ],
                        }
                    }
                ]
            }
        ],
        execute_tool=execute_tool,
    )
    polish_mock = AsyncMock(return_value="ok")
    cast(Any, client).polish_outbound_message = polish_mock
    snapshot = [{"sender_id": 1, "message": "prev", "time": "2026-12-21 10:00:00"}]

    result = await client.ask(
        '<message sender="甲" sender_id="1"><content>你好</content></message>',
        recent_messages_snapshot=snapshot,
    )

    assert result == ""
    assert captured_context["polish_message_callback"] is polish_mock
    assert captured_context["recent_messages_snapshot"] == snapshot
    assert (
        captured_context["current_input_batch_xml"]
        == '<message sender="甲" sender_id="1"><content>你好</content></message>'
    )


@pytest.mark.asyncio
async def test_ask_loop_polishes_fallback_text_once_for_callback_and_return() -> None:
    # 1. 通过 send_message_callback 发送
    polish_cb_1 = AsyncMock(side_effect=lambda text, **_kw: f"P1:{text}")
    send_cb = AsyncMock()
    client_1 = _build_ask_client(
        responses=[{"choices": [{"message": {"content": "纯文本回退"}}]}],
        execute_tool=AsyncMock(return_value="ok"),
        missing_tool_call_retries=0,
    )

    result_1 = await client_1.ask(
        "问题1",
        send_message_callback=send_cb,
        extra_context={"polish_message_callback": polish_cb_1},
    )

    assert result_1 == ""
    assert polish_cb_1.await_count == 1
    send_cb.assert_awaited_once_with("P1:纯文本回退")

    # 2. 回调失败后回落到返回值，不应二次润色
    polish_cb_2 = AsyncMock(side_effect=lambda text, **_kw: f"P2:{text}")
    failing_send_cb = AsyncMock(side_effect=RuntimeError("send failed"))
    client_2 = _build_ask_client(
        responses=[{"choices": [{"message": {"content": "纯文本回退2"}}]}],
        execute_tool=AsyncMock(return_value="ok"),
        missing_tool_call_retries=0,
    )

    result_2 = await client_2.ask(
        "问题2",
        send_message_callback=failing_send_cb,
        extra_context={"polish_message_callback": polish_cb_2},
    )

    assert result_2 == "P2:纯文本回退2"
    assert polish_cb_2.await_count == 1


@pytest.mark.asyncio
async def test_send_message_compatible_without_polish_callback() -> None:
    sender = SimpleNamespace(send_address_message=AsyncMock(return_value="ok-1"))
    context: dict[str, Any] = {
        "mark_message_sent_this_turn": mark_message_sent_this_turn,
        "request_type": "group",
        "group_id": 10001,
        "runtime_config": _runtime_config(),
        "sender": sender,
    }

    result = await send_message_handler.execute({"message": "保持原样"}, context)

    assert result == "消息已发送（message_id=ok-1）"
    assert sender.send_address_message.await_args is not None
    assert sender.send_address_message.await_args.args[1] == "保持原样"


@pytest.mark.asyncio
async def test_send_tools_reject_unresolvable_attachment_before_polish() -> None:
    class _EmptyRegistry:
        async def resolve_async(self, _uid: str, _scope: str) -> None:
            return None

    polish_cb = AsyncMock(return_value="should not run")
    sender = SimpleNamespace(send_address_message=AsyncMock())

    group_context: dict[str, Any] = {
        "mark_message_sent_this_turn": mark_message_sent_this_turn,
        "request_type": "group",
        "group_id": 10001,
        "runtime_config": _runtime_config(allow_group=True),
        "attachment_registry": _EmptyRegistry(),
        "sender": sender,
        "polish_message_callback": polish_cb,
    }
    group_result = await send_message_handler.execute(
        {"message": '看这张图 <attachment uid="pic_missing"/>'},
        group_context,
    )
    assert "发送失败：" in group_result
    polish_cb.assert_not_awaited()
    sender.send_address_message.assert_not_awaited()

    private_context: dict[str, Any] = {
        "mark_message_sent_this_turn": mark_message_sent_this_turn,
        "resolve_delivery_address": resolve_delivery_address,
        "parse_delivery_address": parse_delivery_address,
        "request_type": "private",
        "user_id": 20001,
        "runtime_config": _runtime_config(allow_private=True),
        "attachment_registry": _EmptyRegistry(),
        "sender": sender,
        "polish_message_callback": polish_cb,
    }
    private_result = await send_private_message_handler.execute(
        {
            "user_id": 20001,
            "message": '私聊附件 <attachment uid="pic_missing"/>',
        },
        private_context,
    )
    assert "发送失败：" in private_result
    polish_cb.assert_not_awaited()
    sender.send_address_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_send_tools_rerender_after_polish_even_when_unchanged(
    tmp_path: Path,
) -> None:
    image_path = tmp_path / "temp.png"
    image_path.write_bytes(b"fake-png-bytes")

    class _ExpiringRegistry:
        def __init__(self, scope_key: str) -> None:
            self.available = True
            self._scope_key = scope_key

        async def resolve_async(
            self, uid: str, scope_key: str
        ) -> AttachmentRecord | None:
            if not self.available or uid != "pic_temp":
                return None
            return AttachmentRecord(
                uid="pic_temp",
                scope_key=scope_key or self._scope_key,
                kind="image",
                media_type="image",
                display_name="temp.png",
                source_kind="remote",
                source_ref="https://example.com/temp.png",
                local_path=str(image_path),
                mime_type="image/png",
                sha256="0" * 64,
                created_at="2026-12-22T00:00:00+00:00",
                segment_data={},
            )

    # 1. send_message：润色返回原文，但期间附件已被淘汰
    group_registry = _ExpiringRegistry("group:10001")
    group_polish_called = False

    async def _expire_and_return_same(
        text: str, *, context: dict[str, Any] | None = None, channel: str | None = None
    ) -> str:
        nonlocal group_polish_called
        _ = (context, channel)
        group_polish_called = True
        group_registry.available = False
        return text

    sender = SimpleNamespace(send_address_message=AsyncMock())
    group_context: dict[str, Any] = {
        "mark_message_sent_this_turn": mark_message_sent_this_turn,
        "request_type": "group",
        "group_id": 10001,
        "runtime_config": _runtime_config(allow_group=True),
        "attachment_registry": group_registry,
        "sender": sender,
        "polish_message_callback": _expire_and_return_same,
    }
    group_result = await send_message_handler.execute(
        {"message": '看图 <attachment uid="pic_temp"/>'},
        group_context,
    )
    assert group_polish_called is True
    assert "发送失败：" in group_result
    assert "pic_temp" in group_result
    sender.send_address_message.assert_not_awaited()

    # 2. send_private_message：润色抛出异常回退原文，但期间附件已被淘汰
    private_registry = _ExpiringRegistry("private:20001")
    private_polish_called = False

    async def _expire_and_fail(
        text: str, *, context: dict[str, Any] | None = None, channel: str | None = None
    ) -> str:
        nonlocal private_polish_called
        _ = (text, context, channel)
        private_polish_called = True
        private_registry.available = False
        raise RuntimeError("polish boom")

    private_context: dict[str, Any] = {
        "mark_message_sent_this_turn": mark_message_sent_this_turn,
        "resolve_delivery_address": resolve_delivery_address,
        "parse_delivery_address": parse_delivery_address,
        "request_type": "private",
        "user_id": 20001,
        "runtime_config": _runtime_config(allow_private=True),
        "attachment_registry": private_registry,
        "sender": sender,
        "polish_message_callback": _expire_and_fail,
    }
    private_result = await send_private_message_handler.execute(
        {
            "user_id": 20001,
            "message": '私聊看图 <attachment uid="pic_temp"/>',
        },
        private_context,
    )
    assert private_polish_called is True
    assert "发送失败：" in private_result
    assert "pic_temp" in private_result
    sender.send_address_message.assert_not_awaited()
