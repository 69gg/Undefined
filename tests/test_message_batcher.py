"""MessageBatcher 单元测试。"""

from __future__ import annotations

import asyncio
from dataclasses import replace
import time

import pytest

from Undefined.config.models import MessageBatcherConfig
from Undefined.services.message_batcher import (
    BatchDispatchToken,
    BufferedMessage,
    MessageBatcher,
    make_scope,
)


def _make_item(
    *,
    scope: str = "group:1",
    sender_id: int = 100,
    text: str = "hi",
    is_private: bool = False,
    is_poke: bool = False,
    is_at_bot: bool = False,
    sender_name: str = "test",
) -> BufferedMessage:
    return BufferedMessage(
        scope=scope,
        sender_id=sender_id,
        text=text,
        message_content=[{"type": "text", "data": {"text": text}}],
        attachments=[],
        sender_name=sender_name,
        arrival_time=time.time(),
        is_private=is_private,
        trigger_message_id=1,
        is_poke=is_poke,
        is_at_bot=is_at_bot,
        group_id=None if is_private else 1,
    )


def _current_token(batcher: MessageBatcher) -> BatchDispatchToken:
    token = batcher._buckets[("group:1", 100)].dispatch_token
    assert token is not None
    return token


class _Recorder:
    def __init__(self) -> None:
        self.batches: list[list[BufferedMessage]] = []
        self.event = asyncio.Event()

    async def __call__(self, items: list[BufferedMessage]) -> None:
        self.batches.append(items)
        self.event.set()


def test_make_scope() -> None:
    assert make_scope(group_id=10) == "group:10"
    assert make_scope(user_id=5) == "private:5"
    assert make_scope() == "unknown"


@pytest.mark.asyncio
async def test_consecutive_same_sender_merge() -> None:
    cfg = MessageBatcherConfig(enabled=True, window_seconds=0.1, strategy="extend")
    rec = _Recorder()
    batcher = MessageBatcher(cfg, rec)

    await batcher.submit(_make_item(text="msg1"))
    await batcher.submit(_make_item(text="msg2"))
    await batcher.submit(_make_item(text="msg3"))

    await asyncio.wait_for(rec.event.wait(), timeout=1.0)
    assert len(rec.batches) == 1
    assert [m.text for m in rec.batches[0]] == ["msg1", "msg2", "msg3"]


@pytest.mark.asyncio
async def test_different_senders_isolated() -> None:
    cfg = MessageBatcherConfig(enabled=True, window_seconds=0.1)
    rec = _Recorder()
    batcher = MessageBatcher(cfg, rec)

    await batcher.submit(_make_item(sender_id=1, text="a"))
    await batcher.submit(_make_item(sender_id=2, text="b"))

    await asyncio.sleep(0.3)
    assert len(rec.batches) == 2
    flat = sorted([b[0].sender_id for b in rec.batches])
    assert flat == [1, 2]


@pytest.mark.asyncio
async def test_max_messages_immediate_flush() -> None:
    cfg = MessageBatcherConfig(
        enabled=True,
        window_seconds=10.0,
        max_messages_per_batch=2,
    )
    rec = _Recorder()
    batcher = MessageBatcher(cfg, rec)

    await batcher.submit(_make_item(text="x"))
    await batcher.submit(_make_item(text="y"))

    # 立即发车，不需要等窗口
    assert len(rec.batches) == 1
    assert len(rec.batches[0]) == 2


@pytest.mark.asyncio
async def test_max_window_hard_cap() -> None:
    cfg = MessageBatcherConfig(
        enabled=True,
        window_seconds=0.05,
        strategy="extend",
        max_window_seconds=0.15,
    )
    rec = _Recorder()
    batcher = MessageBatcher(cfg, rec)

    # 持续提交,extend 应被 max_window 硬顶
    for _ in range(10):
        await batcher.submit(_make_item(text="x"))
        await asyncio.sleep(0.03)

    await asyncio.sleep(0.3)
    # 至少触发过一次 flush
    assert len(rec.batches) >= 1


@pytest.mark.asyncio
async def test_disabled_means_caller_should_bypass() -> None:
    cfg = MessageBatcherConfig(enabled=False, window_seconds=0.1)
    rec = _Recorder()
    batcher = MessageBatcher(cfg, rec)

    assert batcher.is_enabled_for(is_group=True) is False
    assert batcher.is_enabled_for(is_group=False) is False


@pytest.mark.asyncio
async def test_group_only_disabled() -> None:
    cfg = MessageBatcherConfig(
        enabled=True, window_seconds=0.1, group_enabled=False, private_enabled=True
    )
    batcher = MessageBatcher(cfg, lambda items: asyncio.sleep(0))
    assert batcher.is_enabled_for(is_group=True) is False
    assert batcher.is_enabled_for(is_group=False) is True


@pytest.mark.asyncio
async def test_has_buffer() -> None:
    cfg = MessageBatcherConfig(enabled=True, window_seconds=10.0)
    rec = _Recorder()
    batcher = MessageBatcher(cfg, rec)

    assert not batcher.has_buffer("group:1", 100)
    await batcher.submit(_make_item())
    assert batcher.has_buffer("group:1", 100)


@pytest.mark.asyncio
async def test_flush_all_on_shutdown() -> None:
    cfg = MessageBatcherConfig(enabled=True, window_seconds=10.0)
    rec = _Recorder()
    batcher = MessageBatcher(cfg, rec)

    await batcher.submit(_make_item(sender_id=1, text="a"))
    await batcher.submit(_make_item(sender_id=2, text="b"))
    assert len(rec.batches) == 0

    await batcher.flush_all()
    assert len(rec.batches) == 2


@pytest.mark.asyncio
async def test_extend_resets_timer() -> None:
    cfg = MessageBatcherConfig(enabled=True, window_seconds=0.15, strategy="extend")
    rec = _Recorder()
    batcher = MessageBatcher(cfg, rec)

    await batcher.submit(_make_item(text="a"))
    await asyncio.sleep(0.10)
    await batcher.submit(_make_item(text="b"))
    await asyncio.sleep(0.10)
    # 这个时间点本来 a 已经超过初始 0.15s 窗口；若 extend 重置则 b 还在等
    assert len(rec.batches) == 0
    await asyncio.sleep(0.20)
    assert len(rec.batches) == 1


@pytest.mark.asyncio
async def test_fixed_does_not_reset_timer() -> None:
    cfg = MessageBatcherConfig(enabled=True, window_seconds=0.15, strategy="fixed")
    rec = _Recorder()
    batcher = MessageBatcher(cfg, rec)

    await batcher.submit(_make_item(text="a"))
    await asyncio.sleep(0.05)
    await batcher.submit(_make_item(text="b"))
    # fixed 策略下定时器从首条算起,大约 0.15s 后 flush
    await asyncio.sleep(0.20)
    assert len(rec.batches) == 1
    assert len(rec.batches[0]) == 2


@pytest.mark.asyncio
async def test_update_config_runtime() -> None:
    cfg = MessageBatcherConfig(enabled=True, window_seconds=0.1)
    rec = _Recorder()
    batcher = MessageBatcher(cfg, rec)

    new_cfg = MessageBatcherConfig(enabled=False, window_seconds=0.5)
    batcher.update_config(new_cfg)
    assert batcher.config.enabled is False
    assert batcher.is_enabled_for(is_group=True) is False


@pytest.mark.asyncio
async def test_callback_exception_does_not_break_batcher() -> None:
    cfg = MessageBatcherConfig(enabled=True, window_seconds=0.05)

    calls: list[int] = []

    async def bad_callback(items: list[BufferedMessage]) -> None:
        calls.append(len(items))
        raise RuntimeError("boom")

    batcher = MessageBatcher(cfg, bad_callback)
    await batcher.submit(_make_item(text="a"))
    await asyncio.sleep(0.2)
    assert calls == [1, 1]
    assert batcher.has_buffer("group:1", 100)

    # 应能继续接受新消息
    await batcher.submit(_make_item(text="b"))
    await asyncio.sleep(0.2)
    assert calls == [1, 1, 2]
    assert batcher.has_buffer("group:1", 100)


@pytest.mark.asyncio
async def test_timer_task_strong_reference_survives_gc() -> None:
    """timer 触发后创建的 flush task 必须被强引用，避免被 GC 回收。

    asyncio 文档明确警告 ``create_task`` 返回值若不被保留，可能在执行前被 GC。
    """
    import gc

    cfg = MessageBatcherConfig(enabled=True, window_seconds=0.05, strategy="extend")
    rec = _Recorder()
    batcher = MessageBatcher(cfg, rec)

    await batcher.submit(_make_item(text="x"))
    # 在 timer 触发后但 callback 未必完成时强制 GC
    await asyncio.sleep(0.06)
    gc.collect()
    await asyncio.wait_for(rec.event.wait(), timeout=1.0)
    assert len(rec.batches) == 1


@pytest.mark.asyncio
async def test_flush_all_awaits_in_flight_tasks() -> None:
    """flush_all 应等待 timer 触发但 callback 仍在执行的 task 收尾。"""
    cfg = MessageBatcherConfig(enabled=True, window_seconds=0.05)
    finished: list[bool] = []
    started = asyncio.Event()

    async def slow_callback(items: list[BufferedMessage]) -> None:
        started.set()
        await asyncio.sleep(0.15)
        finished.append(True)

    batcher = MessageBatcher(cfg, slow_callback)
    await batcher.submit(_make_item(text="x"))
    # 等 timer 触发并进入 callback
    await asyncio.wait_for(started.wait(), timeout=1.0)
    # callback 仍在 sleep 中调 flush_all 应阻塞直到完成
    await batcher.flush_all()
    assert finished == [True]


@pytest.mark.asyncio
async def test_max_window_seconds_zero_means_unlimited() -> None:
    """max_window_seconds=0 表示不限制硬顶，只要 extend 持续刷新就一直等。"""
    cfg = MessageBatcherConfig(
        enabled=True,
        window_seconds=0.05,
        strategy="extend",
        max_window_seconds=0.0,
    )
    rec = _Recorder()
    batcher = MessageBatcher(cfg, rec)

    # 连续 6 次提交，每次间隔 30ms（< window_seconds），如果 max_window 仍生效会被强行 flush
    for i in range(6):
        await batcher.submit(_make_item(text=f"m{i}"))
        await asyncio.sleep(0.03)
    # 此时距首条已 ~180ms（远超旧 max_window 的虚假"硬顶"，但 0=不限），仍应在 buffer 中
    assert rec.batches == []
    # 停止追加，让 timer 自然到期
    await asyncio.sleep(0.1)
    assert len(rec.batches) == 1
    assert len(rec.batches[0]) == 6


# ---------------------------------------------------------------------------
# 投机预发送（speculative pre-fire）测试
# ---------------------------------------------------------------------------


class _FakeRequestContext:
    """模拟 RequestContext，仅暴露 get_resource。"""

    def __init__(self) -> None:
        self._resources: dict[str, object] = {}

    def set_resource(self, key: str, value: object) -> None:
        self._resources[key] = value

    def get_resource(self, key: str, default: object = None) -> object:
        return self._resources.get(key, default)


@pytest.mark.asyncio
async def test_speculative_prefire_fires_at_t2_but_batch_continues() -> None:
    """T2 < T1：T2 到期先发车，items 不弹出；T1 之前再来消息会取消投机。"""
    cfg = MessageBatcherConfig(
        enabled=True,
        window_seconds=0.3,
        pre_send_seconds=0.1,
        strategy="extend",
    )
    rec = _Recorder()
    batcher = MessageBatcher(cfg, rec)

    await batcher.submit(_make_item(text="m1"))
    # 等待 T2 触发（~100ms）但远未到 T1（300ms）
    await asyncio.sleep(0.18)
    assert len(rec.batches) == 1, "T2 应已 pre-fire"
    # 桶仍存在
    assert batcher.has_buffer("group:1", 100)


@pytest.mark.asyncio
async def test_t1_after_speculative_prefire_does_not_dispatch_twice() -> None:
    """T2 已经投机发车后，T1 只结束 batch，不能再次调用 callback。"""
    cfg = MessageBatcherConfig(
        enabled=True,
        window_seconds=0.12,
        pre_send_seconds=0.03,
        strategy="extend",
    )
    rec = _Recorder()
    batcher = MessageBatcher(cfg, rec)

    await batcher.submit(_make_item(text="m1"))
    await asyncio.wait_for(rec.event.wait(), timeout=0.5)
    await asyncio.sleep(0.18)

    assert len(rec.batches) == 1
    assert not batcher.has_buffer("group:1", 100)


@pytest.mark.asyncio
async def test_speculative_cancelled_when_new_message_and_no_send() -> None:
    """投机调用尚未发出消息时，新消息到达应取消 inflight 并把它合进新一轮。"""
    cfg = MessageBatcherConfig(
        enabled=True,
        window_seconds=0.3,
        pre_send_seconds=0.05,
        strategy="extend",
    )

    cancelled = asyncio.Event()
    fake_ctx = _FakeRequestContext()  # 默认 message_sent_this_turn=False

    async def slow_flush(items: list[BufferedMessage]) -> None:
        try:
            await asyncio.sleep(2.0)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    batcher = MessageBatcher(cfg, slow_flush)

    await batcher.submit(_make_item(text="m1"))
    # 等待 T2 触发
    await asyncio.sleep(0.1)
    # 模拟 coordinator 上报 inflight
    inflight_task = next(iter(batcher._pending_tasks))
    batcher.register_inflight(
        "group:1", 100, inflight_task, fake_ctx, token=_current_token(batcher)
    )
    # 第二条消息到达，应取消 inflight
    await batcher.submit(_make_item(text="m2"))
    await asyncio.wait_for(cancelled.wait(), timeout=1.0)


@pytest.mark.asyncio
async def test_speculative_not_cancelled_when_already_sent_default() -> None:
    """已经发过消息时默认不取消 inflight，新消息开新 batch。"""
    cfg = MessageBatcherConfig(
        enabled=True,
        window_seconds=0.3,
        pre_send_seconds=0.05,
        strategy="extend",
        allow_cancel_after_send=False,
    )

    fake_ctx = _FakeRequestContext()
    fake_ctx.set_resource("message_sent_this_turn", True)

    finished = asyncio.Event()

    async def flush(items: list[BufferedMessage]) -> None:
        try:
            await asyncio.sleep(0.1)
        finally:
            finished.set()

    batcher = MessageBatcher(cfg, flush)

    await batcher.submit(_make_item(text="m1"))
    await asyncio.sleep(0.08)
    inflight_task = next(iter(batcher._pending_tasks))
    batcher.register_inflight(
        "group:1", 100, inflight_task, fake_ctx, token=_current_token(batcher)
    )
    # 新消息到达：投机已发过消息，inflight 不应被 cancel
    await batcher.submit(_make_item(text="m2"))
    # 等 inflight 自然完成
    await asyncio.wait_for(finished.wait(), timeout=1.0)
    assert not inflight_task.cancelled()


@pytest.mark.asyncio
@pytest.mark.parametrize("already_sent", [False, True])
@pytest.mark.parametrize("allow_cancel_after_send", [False, True])
async def test_completed_speculation_does_not_reprocess_answered_items(
    already_sent: bool, allow_cancel_after_send: bool
) -> None:
    cfg = MessageBatcherConfig(
        enabled=True,
        window_seconds=100.0,
        pre_send_seconds=50.0,
        allow_cancel_after_send=allow_cancel_after_send,
    )
    rec = _Recorder()
    batcher = MessageBatcher(cfg, rec)
    fake_ctx = _FakeRequestContext()
    fake_ctx.set_resource("message_sent_this_turn", already_sent)
    try:
        await batcher.submit(_make_item(text="m1"))
        await batcher._handle_t2(("group:1", 100))
        inflight = asyncio.create_task(asyncio.sleep(0))
        token = _current_token(batcher)
        batcher.register_inflight("group:1", 100, inflight, fake_ctx, token=token)
        await inflight
        batcher.unregister_inflight("group:1", 100, inflight, token=token)

        await batcher.submit(_make_item(text="m2"))
        await batcher.flush_sender("group:1", 100)
        expected = [["m1"], ["m2"]] if already_sent else [["m1"], ["m1", "m2"]]
        assert [[item.text for item in items] for items in rec.batches] == expected
    finally:
        await batcher.flush_all()


@pytest.mark.asyncio
async def test_speculative_cancelled_when_already_sent_with_allow_flag() -> None:
    """``allow_cancel_after_send=True`` 时即便已发过消息也强制取消 inflight。

    inflight 协程会捕获 ``CancelledError`` 转记日志（_invoke_callback 默认行为），
    所以仅靠 ``Task.cancelled()`` 不足以判断 — 必须看 callback 是否真的收到 cancel 信号。
    """
    cfg = MessageBatcherConfig(
        enabled=True,
        window_seconds=0.2,
        pre_send_seconds=0.05,
        strategy="extend",
        allow_cancel_after_send=True,
    )

    fake_ctx = _FakeRequestContext()
    fake_ctx.set_resource("message_sent_this_turn", True)

    cancelled_event = asyncio.Event()

    async def flush(items: list[BufferedMessage]) -> None:
        try:
            await asyncio.sleep(5.0)
        except asyncio.CancelledError:
            cancelled_event.set()
            raise

    batcher = MessageBatcher(cfg, flush)

    await batcher.submit(_make_item(text="m1"))
    await asyncio.sleep(0.08)
    assert batcher._pending_tasks
    inflight_task = next(iter(batcher._pending_tasks))
    batcher.register_inflight(
        "group:1", 100, inflight_task, fake_ctx, token=_current_token(batcher)
    )

    await batcher.submit(_make_item(text="m2"))
    # 正常情况下 cancel 信号会在 50ms 内传到 callback；超时即视为未取消
    await asyncio.wait_for(cancelled_event.wait(), timeout=1.0)


@pytest.mark.asyncio
async def test_speculative_disabled_when_pre_send_zero() -> None:
    """pre_send_seconds=0 时投机关闭，仅 T1 静默到期发车。"""
    cfg = MessageBatcherConfig(
        enabled=True,
        window_seconds=0.1,
        pre_send_seconds=0.0,
    )
    rec = _Recorder()
    batcher = MessageBatcher(cfg, rec)
    assert not batcher.speculative_enabled

    await batcher.submit(_make_item(text="m1"))
    await asyncio.sleep(0.05)
    assert rec.batches == []
    await asyncio.sleep(0.1)
    assert len(rec.batches) == 1


@pytest.mark.asyncio
async def test_snapshot_includes_phase() -> None:
    cfg = MessageBatcherConfig(enabled=True, window_seconds=0.5, pre_send_seconds=0.05)
    rec = _Recorder()
    batcher = MessageBatcher(cfg, rec)
    await batcher.submit(_make_item(text="m1"))
    snap = batcher.snapshot()
    assert snap["pending_buckets"] == 1
    assert snap["buckets"][0]["phase"] in {"typing", "speculating"}
    assert "speculative_enabled" in snap["config"]
    assert snap["config"]["speculative_enabled"] is True


@pytest.mark.asyncio
async def test_t1_finalizing_does_not_clobber_new_bucket() -> None:
    """T1 await inflight 时新消息走 FINALIZING 分支建新桶，finally 不能误删新桶。"""
    cfg = MessageBatcherConfig(
        enabled=True,
        window_seconds=0.1,
        pre_send_seconds=0.04,
        strategy="extend",
    )

    fake_ctx = (
        _FakeRequestContext()
    )  # message_sent_this_turn 默认 False，inflight 可被取消
    # 但本测试要让 T1 fire，inflight 仍未结束 → FINALIZING 分支

    release_inflight = asyncio.Event()
    inflight_started = asyncio.Event()

    async def flush(items: list[BufferedMessage]) -> None:
        inflight_started.set()
        try:
            await release_inflight.wait()
        except asyncio.CancelledError:
            release_inflight.set()
            raise

    batcher = MessageBatcher(cfg, flush)

    await batcher.submit(_make_item(text="m1"))
    await asyncio.wait_for(inflight_started.wait(), timeout=0.5)
    inflight_task = next(iter(batcher._pending_tasks))
    batcher.register_inflight(
        "group:1", 100, inflight_task, fake_ctx, token=_current_token(batcher)
    )
    # 等到 T1 触发，桶切到 FINALIZING 等 inflight
    await asyncio.sleep(0.12)
    # 此刻新消息进入 FINALIZING 分支，开新桶
    await batcher.submit(_make_item(text="m2"))
    assert batcher.has_buffer("group:1", 100)
    # 释放 inflight，让 _handle_t1 finally 运行
    release_inflight.set()
    await asyncio.sleep(0.05)
    # 新桶不该被旧 _handle_t1 finally 清掉
    assert batcher.has_buffer("group:1", 100), "新桶被旧 _handle_t1 finally 误删"


@pytest.mark.asyncio
async def test_speculative_cancelled_before_inflight_registered() -> None:
    """T2 fire 后 inflight 还没 register 就被新消息抢占：应取消 flush task。"""
    cfg = MessageBatcherConfig(
        enabled=True,
        window_seconds=0.5,
        pre_send_seconds=0.05,
        strategy="extend",
    )

    callback_started = asyncio.Event()
    callback_cancelled = asyncio.Event()

    async def slow_flush(items: list[BufferedMessage]) -> None:
        callback_started.set()
        try:
            await asyncio.sleep(2.0)
        except asyncio.CancelledError:
            callback_cancelled.set()
            raise

    batcher = MessageBatcher(cfg, slow_flush)

    await batcher.submit(_make_item(text="m1"))
    # 等 T2 触发并 callback 启动，但**不**调 register_inflight
    await asyncio.wait_for(callback_started.wait(), timeout=0.5)
    # 新消息：inflight 是 None，应走"cancel flush task"分支
    await batcher.submit(_make_item(text="m2"))
    await asyncio.wait_for(callback_cancelled.wait(), timeout=1.0)


@pytest.mark.asyncio
async def test_speculative_callback_failure_rolls_back_for_t1_retry() -> None:
    """T2 callback 失败不能丢消息；应回到 TYPING，等 T1 再发一次。"""
    cfg = MessageBatcherConfig(
        enabled=True,
        window_seconds=0.12,
        pre_send_seconds=0.03,
        strategy="extend",
    )

    calls = 0
    recovered = asyncio.Event()

    async def flaky_flush(items: list[BufferedMessage]) -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("temporary enqueue failure")
        recovered.set()

    batcher = MessageBatcher(cfg, flaky_flush)

    await batcher.submit(_make_item(text="m1"))
    await asyncio.wait_for(recovered.wait(), timeout=0.5)

    assert calls == 2
    assert not batcher.has_buffer("group:1", 100)


@pytest.mark.asyncio
async def test_speculative_queued_token_cancelled_before_inflight_registered() -> None:
    """T2 callback 已完成入队但 inflight 未注册时，新消息应取消旧 token。"""
    cfg = MessageBatcherConfig(
        enabled=True,
        window_seconds=0.5,
        pre_send_seconds=0.05,
        strategy="extend",
    )

    callbacks = 0
    first_callback_done = asyncio.Event()
    second_callback_done = asyncio.Event()
    seen_tokens: list[BatchDispatchToken | None] = []

    async def enqueue_only(items: list[BufferedMessage]) -> None:
        nonlocal callbacks
        callbacks += 1
        seen_tokens.append(items[0].batch_token)
        if callbacks == 1:
            first_callback_done.set()
        elif callbacks == 2:
            second_callback_done.set()

    batcher = MessageBatcher(cfg, enqueue_only)

    await batcher.submit(_make_item(text="m1"))
    await asyncio.wait_for(first_callback_done.wait(), timeout=0.5)
    old_token = seen_tokens[0]
    assert old_token is not None
    assert old_token.speculative is True
    assert old_token.cancelled is False

    await batcher.submit(_make_item(text="m2"))
    assert old_token.cancelled is True

    await asyncio.wait_for(second_callback_done.wait(), timeout=0.5)
    new_token = seen_tokens[1]
    assert new_token is not None
    assert new_token is not old_token
    assert new_token.cancelled is False


@pytest.mark.asyncio
async def test_stale_unregister_does_not_clear_new_inflight() -> None:
    """旧 inflight 的 finally 不能把新一轮已注册的 inflight 清掉。"""
    cfg = MessageBatcherConfig(
        enabled=True,
        window_seconds=0.4,
        pre_send_seconds=0.05,
        strategy="extend",
    )

    async def enqueue_only(items: list[BufferedMessage]) -> None:
        return None

    batcher = MessageBatcher(cfg, enqueue_only)
    fake_ctx = _FakeRequestContext()
    old_task = asyncio.create_task(asyncio.sleep(10.0))
    new_task = asyncio.create_task(asyncio.sleep(10.0))

    try:
        await batcher.submit(_make_item(text="m1"))
        await asyncio.sleep(0.08)
        old_token = _current_token(batcher)
        batcher.register_inflight("group:1", 100, old_task, fake_ctx, token=old_token)

        await batcher.submit(_make_item(text="m2"))
        await asyncio.sleep(0.08)
        new_token = _current_token(batcher)
        batcher.register_inflight("group:1", 100, new_task, fake_ctx, token=new_token)

        batcher.unregister_inflight("group:1", 100, old_task, token=old_token)
        batcher.unregister_inflight("group:1", 100, new_task, token=old_token)
        snap = batcher.snapshot()
        assert snap["buckets"][0]["has_inflight"] is True
    finally:
        old_task.cancel()
        new_task.cancel()
        await asyncio.gather(old_task, new_task, return_exceptions=True)


@pytest.mark.asyncio
@pytest.mark.parametrize("invalid_token", ["missing", "same_fields", "cancelled"])
async def test_inflight_registration_requires_current_token_identity(
    invalid_token: str,
) -> None:
    batcher = MessageBatcher(
        MessageBatcherConfig(enabled=True, window_seconds=60.0, pre_send_seconds=10.0),
        _Recorder(),
    )
    task = asyncio.create_task(asyncio.sleep(60.0))
    try:
        await batcher.submit(_make_item())
        await batcher._handle_t2(("group:1", 100))
        current_token = _current_token(batcher)
        token: BatchDispatchToken | None = current_token
        if invalid_token == "missing":
            token = None
        elif invalid_token == "same_fields":
            token = replace(current_token)
        else:
            current_token.cancel()
        assert not batcher.register_inflight("group:1", 100, task, token=token)
        assert batcher._buckets[("group:1", 100)].inflight is None
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await batcher.flush_all()


@pytest.mark.asyncio
async def test_flush_all_loops_until_concurrent_bucket_is_flushed() -> None:
    """flush_all 快照后若 callback 又创建新桶，也应继续清空。"""
    cfg = MessageBatcherConfig(enabled=True, window_seconds=10.0)
    batches: list[list[str]] = []
    injected = False
    batcher: MessageBatcher

    async def callback(items: list[BufferedMessage]) -> None:
        nonlocal injected
        batches.append([item.text for item in items])
        if not injected:
            injected = True
            await batcher.submit(_make_item(sender_id=101, text="late"))

    batcher = MessageBatcher(cfg, callback)

    await batcher.submit(_make_item(sender_id=100, text="first"))
    await batcher.flush_all()

    assert batches == [["first"], ["late"]]
    assert batcher.snapshot()["pending_buckets"] == 0


@pytest.mark.asyncio
async def test_submit_after_flush_all_dispatches_immediately() -> None:
    """进入关停模式后新消息不再建桶，避免 flush_all 与 submit 互相追逐。"""
    cfg = MessageBatcherConfig(enabled=True, window_seconds=10.0)
    rec = _Recorder()
    batcher = MessageBatcher(cfg, rec)

    await batcher.submit(_make_item(text="before-shutdown"))
    await batcher.flush_all()
    await batcher.submit(_make_item(text="after-shutdown"))

    assert [[item.text for item in batch] for batch in rec.batches] == [
        ["before-shutdown"],
        ["after-shutdown"],
    ]
    snap = batcher.snapshot()
    assert snap["pending_buckets"] == 0
    assert snap["config"]["shutdown"] is True


@pytest.mark.asyncio
async def test_regular_callback_failure_restores_for_retry() -> None:
    cfg = MessageBatcherConfig(enabled=True, window_seconds=0.03, strategy="extend")
    calls = 0
    recovered = asyncio.Event()

    async def flaky_flush(items: list[BufferedMessage]) -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("temporary enqueue failure")
        assert [item.text for item in items] == ["m1"]
        recovered.set()

    batcher = MessageBatcher(cfg, flaky_flush)

    await batcher.submit(_make_item(text="m1"))
    await asyncio.wait_for(recovered.wait(), timeout=0.5)

    assert calls == 2
    assert not batcher.has_buffer("group:1", 100)


@pytest.mark.asyncio
async def test_immediate_callback_failure_restores_for_retry() -> None:
    cfg = MessageBatcherConfig(
        enabled=True,
        window_seconds=0.03,
        max_messages_per_batch=2,
    )
    calls = 0
    recovered = asyncio.Event()

    async def flaky_flush(items: list[BufferedMessage]) -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("temporary enqueue failure")
        assert [item.text for item in items] == ["x", "y"]
        recovered.set()

    batcher = MessageBatcher(cfg, flaky_flush)

    await batcher.submit(_make_item(text="x"))
    await batcher.submit(_make_item(text="y"))
    await asyncio.wait_for(recovered.wait(), timeout=0.5)

    assert calls == 2
    assert not batcher.has_buffer("group:1", 100)


@pytest.mark.asyncio
async def test_flush_all_callback_failure_raises_and_keeps_buffer() -> None:
    cfg = MessageBatcherConfig(enabled=True, window_seconds=10.0)

    async def failing_flush(items: list[BufferedMessage]) -> None:
        raise RuntimeError("temporary enqueue failure")

    batcher = MessageBatcher(cfg, failing_flush)

    await batcher.submit(_make_item(text="m1"))

    with pytest.raises(RuntimeError, match="message batcher flush callback failed"):
        await batcher.flush_all()

    assert batcher.has_buffer("group:1", 100)


@pytest.mark.asyncio
async def test_silent_memory_committed_closes_bucket_and_avoids_replay() -> None:
    batches: list[list[str]] = []
    batch_done = asyncio.Event()

    async def flush(items: list[BufferedMessage]) -> None:
        batches.append([item.text for item in items])
        if len(batches) == 2:
            batch_done.set()

    batcher = MessageBatcher(
        MessageBatcherConfig(
            enabled=True,
            window_seconds=0.35,
            pre_send_seconds=0.05,
            strategy="extend",
            allow_cancel_after_send=True,
        ),
        flush,
    )
    ctx = _FakeRequestContext()
    inflight = asyncio.create_task(asyncio.sleep(10.0))
    try:
        await batcher.submit(_make_item(text="m1"))
        await asyncio.sleep(0.08)
        token = _current_token(batcher)
        assert batcher.register_inflight("group:1", 100, inflight, ctx, token=token)

        # 模拟静默记忆已提交（无论是否已发消息，unregister 都必须关闭旧桶）
        ctx.set_resource("silent_memory_committed", True)
        batcher.unregister_inflight("group:1", 100, inflight, token=token)
        assert not batcher.has_buffer("group:1", 100)

        await batcher.submit(_make_item(text="m2"))
        await asyncio.wait_for(batch_done.wait(), timeout=1.0)
        assert batches == [["m1"], ["m2"]]
    finally:
        inflight.cancel()
        await asyncio.gather(inflight, return_exceptions=True)


@pytest.mark.asyncio
async def test_new_message_opens_new_bucket_when_silent_memory_committed_inflight() -> (
    None
):
    batches: list[list[str]] = []
    batch_done = asyncio.Event()

    async def flush(items: list[BufferedMessage]) -> None:
        batches.append([item.text for item in items])
        if len(batches) == 2:
            batch_done.set()

    batcher = MessageBatcher(
        MessageBatcherConfig(
            enabled=True,
            window_seconds=0.35,
            pre_send_seconds=0.05,
            strategy="extend",
            allow_cancel_after_send=True,
        ),
        flush,
    )
    ctx = _FakeRequestContext()
    inflight = asyncio.create_task(asyncio.sleep(10.0))
    try:
        await batcher.submit(_make_item(text="m1"))
        await asyncio.sleep(0.08)
        token = _current_token(batcher)
        assert batcher.register_inflight("group:1", 100, inflight, ctx, token=token)

        ctx.set_resource("silent_memory_committed", True)
        await batcher.submit(_make_item(text="m2"))

        assert not inflight.cancelled()
        assert token.cancelled is False
        await asyncio.wait_for(batch_done.wait(), timeout=1.0)
        assert batches == [["m1"], ["m2"]]
    finally:
        inflight.cancel()
        await asyncio.gather(inflight, return_exceptions=True)


@pytest.mark.asyncio
async def test_new_message_opens_new_bucket_when_silent_memory_committing_inflight() -> (
    None
):
    batches: list[list[str]] = []
    batch_done = asyncio.Event()

    async def flush(items: list[BufferedMessage]) -> None:
        batches.append([item.text for item in items])
        if len(batches) == 2:
            batch_done.set()

    batcher = MessageBatcher(
        MessageBatcherConfig(
            enabled=True,
            window_seconds=0.35,
            pre_send_seconds=0.05,
            strategy="extend",
            allow_cancel_after_send=True,
        ),
        flush,
    )
    ctx = _FakeRequestContext()
    inflight = asyncio.create_task(asyncio.sleep(10.0))
    try:
        await batcher.submit(_make_item(text="m1"))
        await asyncio.sleep(0.08)
        token = _current_token(batcher)
        assert batcher.register_inflight("group:1", 100, inflight, ctx, token=token)

        ctx.set_resource("silent_memory_committing", True)
        await batcher.submit(_make_item(text="m2"))

        assert not inflight.cancelled()
        assert token.cancelled is False
        await asyncio.wait_for(batch_done.wait(), timeout=1.0)
        assert batches == [["m1"], ["m2"]]
    finally:
        inflight.cancel()
        await asyncio.gather(inflight, return_exceptions=True)
