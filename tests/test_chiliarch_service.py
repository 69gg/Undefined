from __future__ import annotations

import asyncio
import base64
import hashlib
import importlib
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from Undefined.api import RuntimeAPIContext
from Undefined.api.webchat_store import WebChatConversationStore
from Undefined.ai.client.ask_loop import ChatExecutionError
from Undefined.attachments import AttachmentRegistry
from Undefined.chiliarch import ChiliarchService
from Undefined.chiliarch.service import capture_origin
from Undefined.config import Config
from Undefined.context import RequestContext
from Undefined.utils import io

native = importlib.import_module("chiliarch.client")
protocol = importlib.import_module("chiliarch.protocol")


class FakeAI:
    def __init__(self) -> None:
        self.runtime_config = Config.from_mapping({}, strict=False)
        self.attachment_registry: Any = None
        self.calls: list[dict[str, Any]] = []
        self.handler: Callable[[str, dict[str, Any]], Awaitable[str]] | None = None

    async def ask(self, question: str, **kwargs: Any) -> str:
        ctx = RequestContext.require()
        self.calls.append(
            {
                "question": question,
                "context": kwargs["extra_context"],
                "send_message_callback": kwargs.get("send_message_callback"),
                "user_id": ctx.user_id,
                "sender_id": ctx.sender_id,
                "identity": ctx.logical_identity,
            }
        )
        if self.handler is not None:
            return await self.handler(question, kwargs)
        return "已处理"


async def eventually(predicate: Callable[[], bool]) -> None:
    async with asyncio.timeout(5):
        while not predicate():
            await asyncio.sleep(0.01)


@pytest.fixture
async def channel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[ChiliarchService]:
    async def transport(client: Any) -> None:
        while not client.stop_event.is_set():
            await client._schedule()
            await asyncio.sleep(0.01)

    monkeypatch.setattr(native.AgentClient, "_ws", transport)
    monkeypatch.setattr("Undefined.chiliarch.service._PAIR_CHECK_SECONDS", 0.01)
    state = tmp_path / "paired.db"
    store = native.ClientStore(state)
    await store.open()
    await store.save_identity(
        {
            "server_url": "http://example.invalid",
            "credential": "test-only",
            "agent_id": "agent-test",
        }
    )
    await store.close()
    ai = FakeAI()
    runtime = RuntimeAPIContext(
        config_getter=lambda: ai.runtime_config,
        onebot=SimpleNamespace(connection_status=lambda: {"connected": True}),
        ai=ai,
        command_dispatcher=None,
        queue_manager=None,
        history_manager=None,
        sender=SimpleNamespace(send_address_message=AsyncMock()),
        scheduler=None,
    )
    service = ChiliarchService(runtime, state_path=state)
    runtime.chiliarch_service = service
    await service.start()
    assert service.status()["mailbox_ready"]
    try:
        yield service
    finally:
        await service.stop()


async def deliver(
    service: ChiliarchService, kind: str, payload: dict[str, Any], **kwargs: Any
) -> Any:
    envelope = protocol.Envelope(type=kind, payload=payload, **kwargs)
    await service.client._accept(envelope, AsyncMock())
    return envelope


async def test_disabled_and_unpaired_are_isolated(tmp_path: Path) -> None:
    runtime = SimpleNamespace()
    disabled = ChiliarchService(runtime, state_path=tmp_path / "off.db")
    await disabled.start()
    assert disabled.status()["state"] == "disabled"
    assert not disabled.directory.exists()
    missing = ChiliarchService(runtime, state_path=tmp_path / "missing.db")
    await missing.start()
    assert missing.status()["state"] == "disabled"
    assert not missing.status()["mailbox_ready"]
    await missing.stop()
    await disabled.stop()


async def test_pair_file_appearing_enables_running_bot_without_config(
    channel: ChiliarchService, tmp_path: Path
) -> None:
    state = tmp_path / "later.db"
    service = ChiliarchService(channel.runtime, state_path=state)
    await service.start()
    try:
        assert service.status()["state"] == "disabled"
        assert not state.exists() and not service.directory.exists()
        pending = tmp_path / "later.pairing"
        store = native.ClientStore(pending)
        await store.open()
        try:
            await store.save_identity(await channel.client.store.identity())
        finally:
            await store.close()
        await io.move_path(pending, state)
        await eventually(lambda: service.status()["state"] == "running")
        assert service.status()["enabled"]
        await deliver(service, "agent.message", {"message": "配对后直接聊天"})
        await eventually(lambda: len(channel.runtime.ai.calls) == 1)
        assert channel.runtime.ai.calls[0]["identity"] == "chiliarch_main"
    finally:
        await service.stop()


async def test_deleting_pair_file_stops_connection_and_inflight_work(
    channel: ChiliarchService,
) -> None:
    entered = asyncio.Event()
    cancelled = asyncio.Event()

    async def slow(question: str, kwargs: dict[str, Any]) -> str:
        entered.set()
        try:
            await asyncio.Event().wait()
            return "unreachable"
        finally:
            cancelled.set()

    channel.runtime.ai.handler = slow
    await deliver(
        channel, "task.dispatch", {"task_id": "unpair", "instruction": "等待"}
    )
    await entered.wait()
    client = channel.client
    await io.delete_file(channel.state_path)
    await eventually(lambda: channel.status()["state"] == "disabled")
    assert cancelled.is_set()
    assert client.stop_event.is_set() and not client.ready.is_set()
    assert client.store.connection is None and channel.client is None
    assert not channel.status()["enabled"]
    assert channel.history.directory.exists()
    await asyncio.sleep(0.05)
    assert not channel.state_path.exists()
    assert not Path(f"{channel.state_path}-wal").exists()
    assert not Path(f"{channel.state_path}-shm").exists()
    assert len(channel.runtime.ai.calls) == 1


async def test_repair_enables_again_without_replaying_old_routes(
    channel: ChiliarchService,
) -> None:
    await deliver(channel, "agent.message", {"message": "保存聊天"})
    await eventually(lambda: len(channel.runtime.ai.calls) == 1)
    await eventually(lambda: not channel._active)
    old_journal = channel.journal.path
    await channel.journal.put("routes", "old-only", {"state": "prepared"})
    await io.delete_file(channel.state_path)
    await eventually(lambda: channel.status()["state"] == "disabled")
    pending = channel.state_path.with_suffix(".pairing")
    store = native.ClientStore(pending)
    await store.open()
    try:
        await store.save_identity(
            {
                "server_url": "https://new-platform.invalid",
                "credential": "new-test-credential",
                "agent_id": "new-agent",
            }
        )
    finally:
        await store.close()
    await io.move_path(pending, channel.state_path)
    await eventually(lambda: channel.status()["state"] == "running")
    assert channel.journal.path != old_journal
    assert channel.journal.data["routes"] == {}
    assert channel.journal.data["cursor"] == 0
    assert old_journal.exists()
    history = await channel.history.get_conversation("main")
    assert history and history["messages"][0]["message"] == "保存聊天"
    assert len(channel.runtime.ai.calls) == 1


async def test_plain_supervisor_message_uses_normal_identity_once(
    channel: ChiliarchService,
) -> None:
    envelope = await deliver(channel, "agent.message", {"message": "你好"})
    await eventually(lambda: len(channel.runtime.ai.calls) == 1)
    await eventually(
        lambda: channel.journal.data["events"][envelope.id]["state"] == "completed"
    )
    call = channel.runtime.ai.calls[0]
    assert call["identity"] == "chiliarch_main"
    assert call["user_id"] is None and call["sender_id"] is None
    assert not call["context"].get("webui_session")
    await channel.client._accept(envelope, AsyncMock())
    await asyncio.sleep(0.05)
    assert len(channel.runtime.ai.calls) == 1
    history = await channel.history.get_conversation("main")
    assert history is not None
    assert [m["message"] for m in history["messages"]] == ["你好", "已处理"]
    outgoing = await channel.client.store.pending()
    assert any(
        e.type == "agent.contact" and e.correlation_id == envelope.id for e in outgoing
    )


async def test_tasks_continue_and_reject_workdir(channel: ChiliarchService) -> None:
    await deliver(channel, "task.dispatch", {"task_id": "first", "instruction": "做事"})
    await eventually(lambda: len(channel.runtime.ai.calls) == 1)
    await eventually(lambda: not channel._active)
    await deliver(
        channel,
        "task.dispatch",
        {
            "task_id": "second",
            "instruction": "继续",
            "parameters": {"chiliarch_context": {"continue_task_id": "first"}},
        },
    )
    await eventually(lambda: len(channel.runtime.ai.calls) == 2)
    assert (
        channel.journal.data["tasks"]["first"]
        == channel.journal.data["tasks"]["second"]
    )
    await deliver(
        channel,
        "task.dispatch",
        {"task_id": "wrong-dir", "instruction": "做事", "workdir": "/tmp"},
    )

    async def failed() -> bool:
        return any(
            s == "failed" and e.payload["task_id"] == "wrong-dir"
            for s, e in await channel.client.store.tasks()
        )

    async with asyncio.timeout(5):
        while not await failed():
            await asyncio.sleep(0.01)
    assert len(channel.runtime.ai.calls) == 2
    assert channel.runtime_metadata()["supports_task_workdir"] is False


@pytest.mark.parametrize("model_fails", [False, True])
async def test_task_distinguishes_execution_failure_from_empty_end(
    channel: ChiliarchService, model_fails: bool
) -> None:
    async def ask(question: str, kwargs: dict[str, Any]) -> str:
        assert kwargs["raise_on_error"] is True
        if model_fails:
            raise ChatExecutionError("upstream-secret")
        return ""

    channel.runtime.ai.handler = ask
    await deliver(channel, "task.dispatch", {"task_id": "empty", "instruction": "处理"})
    expected = "failed" if model_fails else "completed"
    async with asyncio.timeout(5):
        while not any(
            state == expected and envelope.payload["task_id"] == "empty"
            for state, envelope in await channel.client.store.tasks()
        ):
            await asyncio.sleep(0.01)
    status = next(
        envelope.payload
        for envelope in await channel.client.store.pending()
        if envelope.type == "task.status" and envelope.payload["status"] == expected
    )
    if model_fails:
        assert status["error"] == "Undefined 聊天执行失败"
        assert "upstream-secret" not in json.dumps(status)
    else:
        assert status["result"]["reply"] == ""
    assert not channel._progress
    assert not any(
        e.type == "agent.contact" for e in await channel.client.store.pending()
    )


async def test_cancel_before_dispatch_and_inflight_cleanup(
    channel: ChiliarchService,
) -> None:
    await deliver(channel, "task.cancel", {"task_id": "early"})
    await deliver(
        channel, "task.dispatch", {"task_id": "early", "instruction": "不能执行"}
    )
    entered = asyncio.Event()
    cleanup = asyncio.Event()

    async def slow(question: str, kwargs: dict[str, Any]) -> str:
        entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            cleanup.set()
        return "unreachable"

    channel.runtime.ai.handler = slow
    envelope = await deliver(
        channel, "task.dispatch", {"task_id": "slow", "instruction": "等待"}
    )
    await entered.wait()
    await deliver(channel, "task.cancel", {"task_id": "slow"})
    await eventually(lambda: not channel._active)
    states = {
        e.payload["task_id"]: state for state, e in await channel.client.store.tasks()
    }
    assert states["early"] == "cancelled"
    async with asyncio.timeout(5):
        while states.get("slow") != "cancelled":
            await asyncio.sleep(0.01)
            states = {
                e.payload["task_id"]: state
                for state, e in await channel.client.store.tasks()
            }
    assert cleanup.is_set()
    assert len(channel.runtime.ai.calls) == 1
    await channel.client._accept(envelope, AsyncMock())
    assert len(channel.runtime.ai.calls) == 1


async def test_contact_persists_origin_before_native_outbox_and_idempotent(
    channel: ChiliarchService, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = channel.client.store.enqueue

    async def checked(envelope: Any) -> None:
        disk = await io.read_json(channel.journal.path)
        assert isinstance(disk, dict)
        assert disk["routes"][envelope.id]["origin"]["address"] == "qq:123"
        await original(envelope)

    monkeypatch.setattr(channel.client.store, "enqueue", checked)
    context = {"user_id": 123, "request_type": "private"}
    args = {"message": "询问", "client_request_id": "stable"}
    first = await channel.invoke("contact", args, context)
    again = await channel.invoke("contact", args, context)
    assert first == again
    assert (
        len(
            [
                e
                for e in await channel.client.store.pending()
                if e.type == "agent.contact"
            ]
        )
        == 1
    )
    with pytest.raises(ValueError):
        await channel.invoke("contact", {**args, "message": "变更"}, context)
    envelope = await deliver(
        channel,
        "agent.message",
        {"message": "已收到"},
        correlation_id=first["message_id"],
    )
    await eventually(
        lambda: (
            channel.journal.data["events"].get(envelope.id, {}).get("state")
            == "completed"
        )
    )
    channel.runtime.sender.send_address_message.assert_not_awaited()
    assert len(channel.runtime.ai.calls) == 1
    call = channel.runtime.ai.calls[0]
    assert call["identity"] == "chiliarch_main"
    assert call["send_message_callback"] is None
    assert call["context"]["chiliarch_origin_notification"] is True
    assert call["context"]["chiliarch_origin"]["address"] == "qq:123"
    assert "已收到" in call["question"]
    assert "qq:123" in call["question"]
    # 即使 AI 返回纯文本，也不会误发 agent.contact 给总管。
    assert (
        len(
            [
                e
                for e in await channel.client.store.pending()
                if e.type == "agent.contact"
            ]
        )
        == 1
    )


async def test_request_resolved_never_notifies_user_or_pollutes_history(
    channel: ChiliarchService, tmp_path: Path
) -> None:
    store = WebChatConversationStore(
        directory=tmp_path / "webchat", migrate_legacy=False
    )
    channel.runtime.webchat_store = store
    await store.ensure_ready()
    await store.create_conversation(conversation_id="web")
    try:
        peer = await channel.invoke(
            "send_peer_message",
            {
                "recipient_agent_id": "peer-muli",
                "message": "测一下连通性",
                "client_request_id": "peer-ping",
            },
            {"address": "group:999"},
        )
        peer_rid = peer["request_id"]
        resolved_peer = await deliver(
            channel,
            "request.resolved",
            {
                "request_id": peer_rid,
                "status": "approved",
                "result": {
                    "message": {
                        "id": "peer-msg-id-1",
                        "message": "测一下连通性",
                        "recipient_agent_id": "peer-muli",
                        "sender_agent_id": "agent-test",
                    },
                    "status": "queued",
                },
                "error": None,
            },
            correlation_id=peer_rid,
        )
        web_req = await channel.invoke(
            "request",
            {
                "operation": "list_agents",
                "arguments": {},
                "client_request_id": "web-list",
            },
            {"webui_session": True, "webchat_conversation_id": "web"},
        )
        resolved_web = await deliver(
            channel,
            "request.resolved",
            {
                "request_id": web_req["request_id"],
                "status": "approved",
                "result": {"agents": [{"id": "peer-muli"}]},
            },
            correlation_id=web_req["request_id"],
        )
        await eventually(
            lambda: (
                channel.journal.data["events"].get(resolved_peer.id, {}).get("state")
                == "completed"
                and channel.journal.data["events"].get(resolved_web.id, {}).get("state")
                == "completed"
            )
        )
        channel.runtime.sender.send_address_message.assert_not_awaited()
        assert len(channel.runtime.ai.calls) == 0
        history = await channel.history.get_conversation("main")
        assert history is not None and history["messages"] == []
        web_conv = await store.get_conversation("web")
        assert web_conv is not None and web_conv["messages"] == []
        # get_result 与 aliases 关联仍完整可用。
        fetched = await channel.invoke(
            "get_result", {"request_id": peer_rid}, {"address": "group:999"}
        )
        assert fetched["status"] == "approved"
        # 对方依据 message.id 回复时，仍能通过 aliases 找到原会话并程序内通知 AI。
        peer_reply = await deliver(
            channel,
            "collaboration.message",
            {
                "message_id": "peer-reply-1",
                "sender_agent_id": "peer-muli",
                "sender_role": "agent",
                "recipient_agent_id": "agent-test",
                "message": "收到，连通正常",
                "reply_to": "peer-msg-id-1",
                "sequence": 1,
                "wake": False,
            },
        )
        await eventually(
            lambda: (
                channel.journal.data["events"].get(peer_reply.id, {}).get("state")
                == "completed"
            )
        )
        assert len(channel.runtime.ai.calls) == 1
        assert (
            channel.runtime.ai.calls[0]["context"]["chiliarch_origin"]["address"]
            == "group:999"
        )
        assert "收到，连通正常" in channel.runtime.ai.calls[0]["question"]
        channel.runtime.sender.send_address_message.assert_not_awaited()
    finally:
        await store.stop()


@pytest.mark.parametrize("address", ["qq:123", "wechat:123", "group:123"])
async def test_origin_reply_notifies_ai_internally_without_affecting_physical_chat(
    channel: ChiliarchService, address: str
) -> None:
    result = await channel.invoke(
        "contact",
        {"message": "询问", "client_request_id": address},
        {"address": address},
    )
    await channel.journal.open()
    envelope = await deliver(
        channel,
        "agent.message",
        {"message": "迟到回复"},
        correlation_id=result["message_id"],
    )
    await eventually(
        lambda: (
            channel.journal.data["events"].get(envelope.id, {}).get("state")
            == "completed"
        )
    )
    channel.runtime.sender.send_address_message.assert_not_awaited()
    assert len(channel.runtime.ai.calls) == 1
    call = channel.runtime.ai.calls[0]
    assert call["identity"] == "chiliarch_main"
    assert call["send_message_callback"] is None
    assert call["context"]["chiliarch_origin"]["address"] == address
    assert "迟到回复" in call["question"]
    assert address in call["question"]


async def test_origin_notification_supports_explicit_physical_send_without_leaking_final_text(
    channel: ChiliarchService,
) -> None:
    from Undefined.skills.toolsets.messages.send_message.handler import (
        execute as send_message_execute,
    )

    tool_results: list[str] = []

    async def handle(question: str, kwargs: dict[str, Any]) -> str:
        ctx = RequestContext.require()
        tool_ctx = {**ctx.get_resources(), **kwargs["extra_context"]}
        # 无 address 的默认输出在物理会话内部通知中必须被拒绝，不会发往总管。
        tool_results.append(
            await send_message_execute({"message": "不能发往总管"}, tool_ctx)
        )
        # 显式指定原会话地址时，允许向原会话发送自然语言汇报。
        tool_results.append(
            await send_message_execute(
                {"address": "group:456", "message": "沐璃已经确认收到啦"}, tool_ctx
            )
        )
        return "仅内部摘要，不得外发"

    channel.runtime.ai.handler = handle
    req = await channel.invoke(
        "contact",
        {"message": "问问沐璃", "client_request_id": "explicit-send"},
        {"address": "group:456"},
    )
    envelope = await deliver(
        channel,
        "agent.message",
        {"message": "我收到了"},
        correlation_id=req["message_id"],
    )
    await eventually(
        lambda: (
            channel.journal.data["events"].get(envelope.id, {}).get("state")
            == "completed"
        )
    )
    assert "不可用" in tool_results[0]
    assert "已发送" in tool_results[1]
    channel.runtime.sender.send_address_message.assert_awaited_once()
    sent_address, sent_text = (
        channel.runtime.sender.send_address_message.call_args.args[:2]
    )
    assert sent_address.canonical == "group:456"
    assert sent_text == "沐璃已经确认收到啦"
    history = await channel.history.get_conversation("main")
    assert history is not None
    # deliver_final_output=False 保证纯文本返回值未写入 bot 回复也未发给总管。
    assert len(history["messages"]) == 1
    assert (
        len(
            [
                e
                for e in await channel.client.store.pending()
                if e.type == "agent.contact"
            ]
        )
        == 1
    )


async def test_origin_notification_does_not_wait_for_onebot_or_block_inbox(
    channel: ChiliarchService,
) -> None:
    channel.runtime.onebot.connection_status = lambda: {"connected": False}
    entered = asyncio.Event()
    release = asyncio.Event()

    async def slow_once(question: str, kwargs: dict[str, Any]) -> str:
        if not entered.is_set():
            entered.set()
            await release.wait()
        return "done"

    channel.runtime.ai.handler = slow_once
    result = await channel.invoke(
        "contact",
        {"message": "询问", "client_request_id": "offline-notify"},
        {"address": "qq:123"},
    )
    reply = await deliver(
        channel,
        "agent.message",
        {"message": "断线期间的回信"},
        correlation_id=result["message_id"],
    )
    await entered.wait()
    # 内部通知仍在执行时，后续普通收件仍能推进写入 journal。
    chat = await deliver(channel, "agent.message", {"message": "后续聊天"})
    await eventually(lambda: chat.id in channel.journal.data["events"])
    assert channel.journal.data["events"][chat.id]["state"] == "queued"
    release.set()
    await eventually(
        lambda: (
            channel.journal.data["events"].get(reply.id, {}).get("state") == "completed"
            and channel.journal.data["events"].get(chat.id, {}).get("state")
            == "completed"
        )
    )
    assert len(channel.runtime.ai.calls) == 2
    channel.runtime.sender.send_address_message.assert_not_awaited()


async def test_origin_notification_recovery_and_legacy_request_resolved_migration(
    channel: ChiliarchService,
) -> None:
    req = await channel.invoke(
        "contact",
        {"message": "询问", "client_request_id": "recover"},
        {"address": "qq:123"},
    )
    # 停机状态下在 journal 写入：一个未开始的 notify_queued、一个遗留待投递 request.resolved、
    # 以及一个正在 processing 被中断的通知，验证重启后的精确语义。
    await channel.stop()
    await channel.journal.open()
    queued_env = protocol.Envelope(
        type="agent.message",
        payload={"message": "待恢复通知"},
        correlation_id=req["message_id"],
    )
    processing_env = protocol.Envelope(
        type="agent.message",
        payload={"message": "已中断通知"},
        correlation_id=req["message_id"],
    )
    legacy_resolved = protocol.Envelope(
        type="request.resolved",
        payload={"request_id": "old-rid", "status": "approved", "result": {}},
        correlation_id="old-rid",
    )
    await channel.journal.put(
        "events",
        queued_env.id,
        {
            "seq": 0,
            "envelope": queued_env.model_dump(mode="json"),
            "state": "notify_queued",
            "origin": {"kind": "physical", "address": "qq:123"},
        },
    )
    await channel.journal.put(
        "events",
        processing_env.id,
        {
            "seq": 0,
            "envelope": processing_env.model_dump(mode="json"),
            "state": "processing",
            "origin": {"kind": "physical", "address": "qq:123"},
        },
    )
    await channel.journal.put(
        "events",
        legacy_resolved.id,
        {
            "seq": 0,
            "envelope": legacy_resolved.model_dump(mode="json"),
            "state": "received",
            "delivery": "pending",
            "origin": {"kind": "physical", "address": "qq:123"},
        },
    )
    await channel.start()
    await eventually(
        lambda: channel.journal.data["events"][queued_env.id]["state"] == "completed"
    )
    assert channel.journal.data["events"][processing_env.id]["state"] == "interrupted"
    assert channel.journal.data["events"][legacy_resolved.id]["state"] == "completed"
    assert len(channel.runtime.ai.calls) == 1
    assert "待恢复通知" in channel.runtime.ai.calls[0]["question"]
    channel.runtime.sender.send_address_message.assert_not_awaited()
    # 相同正文的新事件仍是独立消息，不能按内容去重。
    duplicate_body = await deliver(
        channel,
        "agent.message",
        {"message": "待恢复通知"},
        correlation_id=req["message_id"],
    )
    await eventually(
        lambda: (
            channel.journal.data["events"].get(duplicate_body.id, {}).get("state")
            == "completed"
        )
    )
    assert len(channel.runtime.ai.calls) == 2


async def test_webui_origin_notification_targets_exact_conversation_only_when_ai_replies(
    channel: ChiliarchService, tmp_path: Path
) -> None:
    store = WebChatConversationStore(
        directory=tmp_path / "webchat", migrate_legacy=False
    )
    channel.runtime.webchat_store = store
    await store.ensure_ready()
    await store.create_conversation(conversation_id="source")
    await store.create_conversation(conversation_id="other")
    try:
        response = await channel.invoke(
            "contact",
            {"message": "询问", "client_request_id": "webui"},
            {"webui_session": True, "webchat_conversation_id": "source"},
        )
        # 1. AI 静默不调输出回调时，纯文本返回值不会泄漏到 WebUI。
        silent_env = await deliver(
            channel,
            "agent.message",
            {"message": "内部状态确认"},
            correlation_id=response["message_id"],
        )
        await eventually(
            lambda: (
                channel.journal.data["events"].get(silent_env.id, {}).get("state")
                == "completed"
            )
        )
        source = await store.get_conversation("source")
        assert source and not source["messages"]

        # 2. AI 显式调用输出回调时，精确写入原 WebUI 会话。
        async def reply_webui(question: str, kwargs: dict[str, Any]) -> str:
            await kwargs["send_message_callback"]("已为您整理来自总管的回复")
            return ""

        channel.runtime.ai.handler = reply_webui
        replied_env = await deliver(
            channel,
            "agent.message",
            {"message": "需要转告用户的回信"},
            correlation_id=response["message_id"],
        )
        await eventually(
            lambda: (
                channel.journal.data["events"].get(replied_env.id, {}).get("state")
                == "completed"
            )
        )
        source, other = (
            await store.get_conversation("source"),
            await store.get_conversation("other"),
        )
        assert source and [m["message"] for m in source["messages"]] == [
            "已为您整理来自总管的回复"
        ]
        assert other and not other["messages"]
    finally:
        await store.stop()


async def test_request_pending_keeps_id_and_origin_scope(
    channel: ChiliarchService,
) -> None:
    origin = {"address": "qq:123"}
    result = await channel.invoke(
        "request",
        {"operation": "list_agents", "arguments": {}, "client_request_id": "discover"},
        origin,
    )
    assert result["status"] == "pending"
    rid = result["request_id"]
    with pytest.raises(ValueError):
        await channel.invoke("get_result", {"request_id": rid}, {"address": "qq:456"})
    await deliver(
        channel,
        "request.resolved",
        {"request_id": rid, "status": "approved", "result": {"agents": []}},
        correlation_id=rid,
    )
    resolved = await channel.invoke("get_result", {"request_id": rid}, origin)
    assert resolved["status"] == "approved"
    assert resolved["request_id"] == rid


async def test_peer_message_always_notifies_ai_without_route_or_with_logical_origin(
    channel: ChiliarchService,
) -> None:
    unrouted = await deliver(
        channel,
        "collaboration.message",
        {
            "message_id": "peer-msg",
            "sender_agent_id": "peer",
            "sender_role": "agent",
            "recipient_agent_id": "agent-test",
            "message": "主动发来的协作消息",
            "wake": False,
            "sequence": 1,
        },
    )
    await eventually(
        lambda: (
            channel.journal.data["events"].get(unrouted.id, {}).get("state")
            == "completed"
        )
    )
    assert len(channel.runtime.ai.calls) == 1
    first_call = channel.runtime.ai.calls[0]
    assert first_call["context"]["chiliarch_origin_notification"] is True
    assert "peer" in first_call["question"]
    assert "主动发来的协作消息" in first_call["question"]
    assert 'address=""' not in first_call["question"]

    logical_ctx = {
        "logical_identity": "chiliarch_main",
        "logical_conversation_id": "main",
    }
    sent = await channel.invoke(
        "send_peer_message",
        {
            "recipient_agent_id": "peer",
            "message": "回信确认",
            "client_request_id": "logical-peer-msg",
        },
        logical_ctx,
    )
    await deliver(
        channel,
        "request.resolved",
        {
            "request_id": sent["request_id"],
            "status": "approved",
            "result": {"message": {"id": "logical-msg-1"}},
        },
        correlation_id=sent["request_id"],
    )
    routed_logical = await deliver(
        channel,
        "collaboration.message",
        {
            "message_id": "peer-reply-logical",
            "sender_agent_id": "peer",
            "sender_role": "agent",
            "recipient_agent_id": "agent-test",
            "message": "继续追问的问题",
            "reply_to": "logical-msg-1",
            "wake": False,
            "sequence": 2,
        },
    )
    await eventually(
        lambda: (
            channel.journal.data["events"].get(routed_logical.id, {}).get("state")
            == "completed"
        )
    )
    assert len(channel.runtime.ai.calls) == 2
    second_call = channel.runtime.ai.calls[1]
    assert second_call["context"]["chiliarch_origin"]["kind"] == "logical"
    assert "继续追问的问题" in second_call["question"]
    assert 'address=""' not in second_call["question"]

    logical_contact = await channel.invoke(
        "contact",
        {"message": "逻辑会话问总管", "client_request_id": "logical-contact"},
        logical_ctx,
    )
    supervisor_reply = await deliver(
        channel,
        "agent.message",
        {"message": "总管在逻辑路由下的回信"},
        correlation_id=logical_contact["message_id"],
    )
    await eventually(
        lambda: (
            channel.journal.data["events"].get(supervisor_reply.id, {}).get("state")
            == "completed"
        )
    )
    assert len(channel.runtime.ai.calls) == 3
    assert "总管在逻辑路由下的回信" in channel.runtime.ai.calls[2]["question"]


async def test_restart_marks_running_work_interrupted_and_owner_exclusive(
    channel: ChiliarchService,
) -> None:
    second = ChiliarchService(channel.runtime, state_path=channel.state_path)
    await second.start()
    assert second.status()["state"] == "unavailable"
    await second.stop()
    entered = asyncio.Event()

    async def slow(question: str, kwargs: dict[str, Any]) -> str:
        entered.set()
        await asyncio.Event().wait()
        return "unreachable"

    channel.runtime.ai.handler = slow
    await deliver(
        channel, "task.dispatch", {"task_id": "running", "instruction": "等待"}
    )
    await entered.wait()
    await channel.stop()
    channel.runtime.ai.handler = None
    await channel.start()
    states = {
        e.payload["task_id"]: state for state, e in await channel.client.store.tasks()
    }
    assert states["running"] == "interrupted"
    assert len(channel.runtime.ai.calls) == 1


async def test_task_and_plain_chat_share_capacity(channel: ChiliarchService) -> None:
    entered = asyncio.Event()
    release = asyncio.Event()

    async def slow(question: str, kwargs: dict[str, Any]) -> str:
        entered.set()
        await release.wait()
        return "done"

    channel.runtime.ai.handler = slow
    await deliver(channel, "task.dispatch", {"task_id": "busy", "instruction": "任务"})
    await entered.wait()
    await deliver(channel, "agent.message", {"message": "普通消息"})
    await asyncio.sleep(0.05)
    assert len(channel.runtime.ai.calls) == 1
    heartbeat = await channel.client.heartbeat()
    assert heartbeat.payload["metadata"]["local_active_sessions"] == 1
    assert heartbeat.payload["metadata"]["state"] == "busy"
    release.set()
    await eventually(lambda: len(channel.runtime.ai.calls) == 2)


async def test_native_transport_falls_back_and_revocation_clears_ready(
    channel: ChiliarchService, monkeypatch: pytest.MonkeyPatch
) -> None:
    await channel.stop()
    calls: list[str] = []

    async def ws(client: Any) -> None:
        calls.append("ws")
        raise OSError("blocked")

    async def sse(client: Any) -> None:
        calls.append("sse")
        raise OSError("blocked")

    async def poll(client: Any) -> None:
        calls.append("poll")
        raise native.CredentialRejected("revoked-secret-must-not-appear")

    monkeypatch.setattr(native.AgentClient, "_ws", ws)
    monkeypatch.setattr(native.AgentClient, "_sse", sse)
    monkeypatch.setattr(native.AgentClient, "_poll", poll)
    options = native.TransportSettings(
        reconnect_base_seconds=0.001, reconnect_max_seconds=0.001
    )
    original = native.AgentClient.from_state

    async def factory(*args: Any, **kwargs: Any) -> Any:
        kwargs["options"] = options
        return await original(*args, **kwargs)

    monkeypatch.setattr(native.AgentClient, "from_state", factory)
    await channel.start()
    await eventually(lambda: channel.status()["state"] == "unavailable")
    assert calls == ["ws", "sse", "poll"]
    assert channel.status()["reason"] == "CredentialRejected"
    assert "secret" not in json.dumps(channel.status())
    await eventually(lambda: not channel.status()["mailbox_ready"])
    await asyncio.sleep(0.05)
    assert calls == ["ws", "sse", "poll"]
    await io.delete_file(channel.state_path)
    await eventually(lambda: channel.status()["state"] == "disabled")


def test_capture_origin_does_not_reinterpret_internal_identity() -> None:
    assert (
        capture_origin(
            {"logical_identity": "chiliarch_main", "logical_conversation_id": "room"}
        )["kind"]
        == "logical"
    )
    with pytest.raises(ValueError):
        capture_origin({})


async def test_file_roundtrip_native_checks_cache_and_scope(
    channel: ChiliarchService, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    content = b"native transfer data with several chunks"
    uploaded: dict[int, bytes] = {}
    reads: list[int] = []
    artifact = {
        "id": "shared",
        "name": "example.txt",
        "state": "ready",
        "size": len(content),
        "sha256": hashlib.sha256(content).hexdigest(),
        "chunk_bytes": 8,
    }
    original = channel.client.store.enqueue_request

    async def platform(envelope: Any, client_request_id: str | None = None) -> str:
        rid = await original(envelope, client_request_id)
        op, args = envelope.payload["operation"], envelope.payload["arguments"]
        result: dict[str, Any]
        if op == "list_artifacts":
            result = {"limits": {"max_artifact_bytes": 1000}}
        elif op == "begin_artifact_upload":
            result = {"upload_id": "upload"}
        elif op == "get_artifact":
            result = {
                "artifact": {
                    **artifact,
                    "state": "uploading"
                    if args["artifact_id"] == "upload"
                    else "ready",
                },
                "uploaded_chunks": sorted(uploaded),
            }
        elif op == "put_artifact_chunk":
            uploaded[args["index"]] = base64.b64decode(args["data_base64"])
            result = {}
        elif op == "finish_artifact_upload":
            assert b"".join(uploaded[i] for i in sorted(uploaded)) == content
            result = {"artifact": artifact}
        else:
            assert op == "read_artifact_chunk"
            index = args["index"]
            reads.append(index)
            chunk = content[index * 8 : (index + 1) * 8]
            result = {
                "data_base64": base64.b64encode(chunk).decode(),
                "sha256": hashlib.sha256(chunk).hexdigest(),
            }
        await deliver(
            channel,
            "request.resolved",
            {"request_id": rid, "status": "approved", "result": result},
            correlation_id=rid,
        )
        return str(rid)

    monkeypatch.setattr(channel.client.store, "enqueue_request", platform)
    registry = AttachmentRegistry(
        registry_path=tmp_path / "registry.json", cache_dir=tmp_path / "cache"
    )
    channel.runtime.ai.attachment_registry = registry
    source = tmp_path / "source.txt"
    await io.write_bytes(source, content)
    context = {"address": "qq:123", "user_id": 123, "request_type": "private"}
    uploaded_result = await channel.invoke(
        "upload_artifact",
        {"path": str(source), "members": [], "client_request_id": "file-1"},
        context,
    )
    assert uploaded_result["status"] == "completed"
    result = await channel.invoke(
        "download_artifact", {"artifact_id": "shared"}, context
    )
    assert result["status"] == "completed" and result["attachment"].startswith(
        "<attachment"
    )
    assert "data_base64" not in json.dumps(result)
    record = await registry.resolve_async(result["uid"], "private:123")
    assert record and record.local_path
    assert await io.read_bytes(record.local_path) == content
    assert await registry.resolve_async(result["uid"], "private:456") is None
    count = len(reads)
    cached = await channel.invoke(
        "download_artifact", {"artifact_id": "shared"}, context
    )
    assert cached["uid"] == result["uid"] and len(reads) == count
    await io.write_bytes(result["destination"], b"corrupt")
    with pytest.raises(ValueError, match="校验失败"):
        await channel.invoke("download_artifact", {"artifact_id": "shared"}, context)


async def test_queued_chat_survives_stop_without_replaying_running_work(
    channel: ChiliarchService,
) -> None:
    entered = asyncio.Event()

    async def blocked(question: str, kwargs: dict[str, Any]) -> str:
        entered.set()
        await asyncio.Event().wait()
        return "unreachable"

    channel.runtime.ai.handler = blocked
    first = await deliver(channel, "agent.message", {"message": "第一条"})
    await entered.wait()
    second = await deliver(channel, "agent.message", {"message": "第二条"})
    await eventually(lambda: second.id in channel.journal.data["events"])
    await channel.stop()
    assert channel.journal.data["events"][first.id]["state"] == "interrupted"
    assert channel.journal.data["events"][second.id]["state"] == "queued"
    channel.runtime.ai.handler = None
    await channel.start()
    await eventually(
        lambda: channel.journal.data["events"][second.id]["state"] == "completed"
    )
    assert len(channel.runtime.ai.calls) == 2


async def test_peer_receipts_waits_and_message_cursor(
    channel: ChiliarchService,
) -> None:
    origin = {"address": "wechat:123"}
    operations: list[tuple[str, dict[str, Any]]] = [
        ("send_peer_message", {"recipient_agent_id": "peer", "message": "协作"}),
        (
            "acknowledge_peer_message",
            {"message_id": "peer-message", "state": "processed"},
        ),
        ("wait_for_tasks", {"waiting_for": ["peer-task"], "reason": "依赖"}),
    ]
    for action, args in operations:
        response = await channel.invoke(
            action, {**args, "client_request_id": action}, origin
        )
        assert response["status"] == "pending"
        outgoing = (await channel.client.store.pending())[-1]
        assert outgoing.payload["operation"] == action
        if action == "send_peer_message":
            assert outgoing.payload["arguments"]["wake"] is False
        await deliver(
            channel,
            "request.resolved",
            {"request_id": response["request_id"], "status": "approved", "result": {}},
            correlation_id=response["request_id"],
        )
    inbox = await channel.invoke("read_messages", {}, origin)
    assert len(inbox["messages"]) == 3
    assert not (await channel.invoke("read_messages", {}, {"address": "qq:456"}))[
        "messages"
    ]
    await channel.invoke("acknowledge_messages", {"cursor": inbox["cursor"]}, origin)
    assert not (await channel.invoke("read_messages", {}, origin))["messages"]


async def test_managed_progress_and_result_keep_current_task(
    channel: ChiliarchService,
) -> None:
    async def perform(question: str, kwargs: dict[str, Any]) -> str:
        context = kwargs["extra_context"]
        assert context["chiliarch_task_id"] == "managed"
        await channel.invoke(
            "progress", {"progress": 0.5, "message": "进行中"}, context
        )
        await kwargs["send_message_callback"]("阶段输出")
        return "最终结果"

    channel.runtime.ai.handler = perform
    await deliver(
        channel, "task.dispatch", {"task_id": "managed", "instruction": "汇报进度"}
    )
    async with asyncio.timeout(5):
        while True:
            states = {
                command.payload["task_id"]: state
                for state, command in await channel.client.store.tasks()
            }
            if states.get("managed") == "completed":
                break
            await asyncio.sleep(0.01)
    outgoing = await channel.client.store.pending()
    assert any(
        e.type == "task.status" and e.payload.get("progress") == 0.5 for e in outgoing
    )
    result = next(
        e
        for e in outgoing
        if e.type == "task.status" and e.payload["status"] == "completed"
    )
    assert result.payload["result"]["reply"] == "阶段输出\n最终结果"
    origin = {
        "logical_identity": "chiliarch_main",
        "logical_conversation_id": channel.journal.data["tasks"]["managed"],
        "chiliarch_task_id": "managed",
    }
    with pytest.raises(ValueError, match="已停止"):
        await channel.invoke(
            "contact", {"message": "不能发", "client_request_id": "stopped"}, origin
        )
