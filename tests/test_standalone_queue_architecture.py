from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from Undefined.ai.client.queue import ClientQueueMixin
from Undefined.services.queue_manager import (
    BUNDLE_REQUEST_TYPES,
    QUEUE_KEY_MESSAGE_POLISH,
    QUEUE_KEY_REPLY_JUDGE,
    QUEUE_KEY_SILENT_MEMORY,
    QUEUE_LANE_BACKGROUND,
    QUEUE_LANE_GROUP_NORMAL,
    ModelQueue,
    QueueEnqueueReceipt,
    QueueManager,
)
from Undefined.utils.queue_intervals import build_model_queue_intervals


def _make_model(
    model_name: str,
    interval: float,
    *,
    pool_enabled: bool = False,
    pool_models: list[tuple[str, float]] | None = None,
) -> SimpleNamespace:
    pool = None
    if pool_models is not None:
        pool = SimpleNamespace(
            enabled=pool_enabled,
            models=[
                SimpleNamespace(model_name=name, queue_interval_seconds=q_interval)
                for name, q_interval in pool_models
            ],
        )
    return SimpleNamespace(
        model_name=model_name,
        queue_interval_seconds=interval,
        max_tokens=1024,
        pool=pool,
    )


def _make_config(
    *,
    reply_judge_enabled: bool = False,
    reply_judge_interval: float = 1.0,
    silent_memory_interval_override: float | None = None,
    message_polish_enabled: bool = False,
    message_polish_interval_override: float | None = None,
    historian_name: str = "historian-model",
    historian_interval: float = 3.5,
    reply_judge_model: SimpleNamespace | None = None,
    reply_judge_secondary_model: SimpleNamespace | None = None,
    reply_judge_reviewers: list[Any] | None = None,
    silent_memory_model: SimpleNamespace | None = None,
    message_polish_model: SimpleNamespace | None = None,
) -> Any:
    return SimpleNamespace(
        chat_model=_make_model("chat-model", 0.5),
        agent_model=_make_model("agent-model", 1.5),
        vision_model=_make_model("vision-model", 2.0),
        security_model=_make_model("security-model", 0.25),
        naga_model=_make_model("naga-model", 0.75),
        summary_model=_make_model("summary-model", 1.0),
        search_model=_make_model("search-model", 1.25),
        historian_model=_make_model(historian_name, historian_interval),
        reply_judge=SimpleNamespace(
            enabled=reply_judge_enabled,
            queue_interval_seconds=reply_judge_interval,
            silent_memory_queue_interval_seconds=silent_memory_interval_override,
        ),
        message_polish=SimpleNamespace(
            enabled=message_polish_enabled,
            queue_interval_seconds=message_polish_interval_override,
        ),
        reply_judge_model=reply_judge_model,
        reply_judge_secondary_model=reply_judge_secondary_model,
        reply_judge_reviewers=reply_judge_reviewers or [],
        silent_memory_model=silent_memory_model,
        message_polish_model=message_polish_model,
        reply_judge_enabled=lambda: reply_judge_enabled,
        message_polish_enabled=lambda: message_polish_enabled,
    )


@pytest.mark.asyncio
async def test_reply_judge_bundle_enqueues_to_standalone_queue_and_is_not_counted_as_llm_call() -> (
    None
):
    queue_manager = QueueManager(
        ai_request_interval=1.0,
        model_intervals={QUEUE_KEY_REPLY_JUDGE: 0.2},
        group_llm_queue_max_pending=1,
    )
    receipt = await queue_manager.add_reply_judge_bundle_request(
        {"request_id": "bundle-1"},
        lane=QUEUE_LANE_GROUP_NORMAL,
    )
    assert receipt.model_name == QUEUE_KEY_REPLY_JUDGE
    assert receipt.lane == QUEUE_LANE_GROUP_NORMAL
    assert receipt.size == 1

    # 普通群聊 LLM 上限为 1，但 reply_judge_bundle 不计入 LLM 子请求数
    second_receipt = await queue_manager.add_reply_judge_bundle_request(
        {"request_id": "bundle-2"},
        lane=QUEUE_LANE_GROUP_NORMAL,
    )
    assert second_receipt.size == 2

    bundle_queue = queue_manager._model_queues[QUEUE_KEY_REPLY_JUDGE]
    assert bundle_queue.group_normal_queue.llm_call_count() == 0
    items = bundle_queue.group_normal_queue.drain()
    assert [item["type"] for item in items] == [
        "reply_judge_bundle",
        "reply_judge_bundle",
    ]
    assert BUNDLE_REQUEST_TYPES == frozenset({"reply_judge_bundle"})


@pytest.mark.asyncio
async def test_reply_judge_bundle_uses_independent_interval_throttling() -> None:
    dispatched: list[tuple[str, float]] = []
    done = asyncio.Event()
    queue_manager = QueueManager(
        ai_request_interval=1.0,
        model_intervals={
            "chat-model": 0.5,
            QUEUE_KEY_REPLY_JUDGE: 0.12,
        },
    )

    async def _handler(request: dict[str, Any]) -> None:
        dispatched.append((str(request["request_id"]), time.perf_counter()))
        if len(dispatched) >= 3:
            done.set()

    queue_manager.start(_handler)
    try:
        await queue_manager.add_reply_judge_bundle_request(
            {"request_id": "b1"},
            lane=QUEUE_LANE_BACKGROUND,
        )
        await queue_manager.add_reply_judge_bundle_request(
            {"request_id": "b2"},
            lane=QUEUE_LANE_BACKGROUND,
        )
        await queue_manager.add_private_request(
            {"type": "private_reply", "request_id": "chat-1"},
            model_name="chat-model",
        )
        await asyncio.wait_for(done.wait(), timeout=1.0)
    finally:
        await queue_manager.stop()

    bundle_times = [ts for req_id, ts in dispatched if req_id in {"b1", "b2"}]
    assert len(bundle_times) == 2
    assert bundle_times[1] - bundle_times[0] >= 0.09
    assert bundle_times[1] - bundle_times[0] < 0.4


def test_normal_trim_preserves_reply_judge_bundle_requests() -> None:
    queue = ModelQueue(QUEUE_KEY_REPLY_JUDGE)
    bundle_first = {"type": "reply_judge_bundle", "request_id": "bundle-first"}
    bundle_mid = {"type": "reply_judge_bundle", "request_id": "bundle-mid"}
    llm_call = {"type": "queued_llm_call", "request_id": "llm-1"}
    queue.group_normal_queue.put_nowait(bundle_first)
    for idx in range(11):
        queue.group_normal_queue.put_nowait(
            {"type": "auto_reply", "request_id": f"outer-{idx}"}
        )
        if idx == 5:
            queue.group_normal_queue.put_nowait(bundle_mid)
        if idx == 8:
            queue.group_normal_queue.put_nowait(llm_call)
    queue.trim_normal_queue()
    remaining = queue.group_normal_queue.drain()
    assert [item["request_id"] for item in remaining] == [
        "bundle-first",
        "bundle-mid",
        "llm-1",
        "outer-9",
        "outer-10",
    ]


@pytest.mark.asyncio
async def test_reply_judge_bundle_failure_does_not_retry() -> None:
    queue_manager = QueueManager(max_retries=3)
    await queue_manager.add_reply_judge_bundle_request(
        {"request_id": "bundle-fail"},
        lane=QUEUE_LANE_BACKGROUND,
    )

    async def _handler(_: dict[str, Any]) -> None:
        raise RuntimeError("bundle boom")

    queue_manager.start(_handler)
    bundle_queue = queue_manager._model_queues[QUEUE_KEY_REPLY_JUDGE]
    req = bundle_queue.background_queue.get_nowait()

    await queue_manager._safe_handle_request(
        req, QUEUE_KEY_REPLY_JUDGE, "回复评审打包作业"
    )
    assert bundle_queue.background_queue.empty()
    assert "_retry_count" not in req


def test_build_model_queue_intervals_registers_standalone_keys_models_and_pools() -> (
    None
):
    cfg = _make_config(
        reply_judge_enabled=True,
        reply_judge_interval=0.6,
        silent_memory_interval_override=None,
        message_polish_enabled=True,
        message_polish_interval_override=None,
        reply_judge_model=_make_model(
            "rj-1",
            0.4,
            pool_enabled=True,
            pool_models=[("rj-pool-1", 0.3), ("chat-model", 9.9)],
        ),
        reply_judge_secondary_model=_make_model(
            "rj-2",
            0.8,
            pool_enabled=False,
            pool_models=[("rj-disabled-pool", 0.2)],
        ),
        reply_judge_reviewers=[
            SimpleNamespace(
                config=_make_model(
                    "rev-1",
                    0.55,
                    pool_enabled=True,
                    pool_models=[("rev-pool-1", 0.45), ("historian-model", 8.8)],
                )
            )
        ],
        silent_memory_model=_make_model(
            "sm-1",
            1.2,
            pool_enabled=True,
            pool_models=[("sm-pool-1", 1.1)],
        ),
        message_polish_model=_make_model(
            "mp-1",
            0.15,
            pool_enabled=True,
            pool_models=[("mp-pool-1", 0.1)],
        ),
    )

    intervals = build_model_queue_intervals(cfg)
    assert intervals[QUEUE_KEY_REPLY_JUDGE] == 0.6
    assert intervals[QUEUE_KEY_SILENT_MEMORY] == 1.2
    assert intervals[QUEUE_KEY_MESSAGE_POLISH] == 0.15
    assert intervals["rj-1"] == 0.4
    assert intervals["rj-pool-1"] == 0.3
    assert intervals["rj-2"] == 0.8
    assert "rj-disabled-pool" not in intervals
    assert intervals["rev-1"] == 0.55
    assert intervals["rev-pool-1"] == 0.45
    assert intervals["sm-1"] == 1.2
    assert intervals["sm-pool-1"] == 1.1
    assert intervals["mp-1"] == 0.15
    assert intervals["mp-pool-1"] == 0.1
    assert intervals["chat-model"] == 0.5
    assert intervals["historian-model"] == 3.5


def test_build_model_queue_intervals_explicit_overrides_including_zero() -> None:
    cfg = _make_config(
        reply_judge_enabled=True,
        reply_judge_interval=0.0,
        silent_memory_interval_override=0.0,
        message_polish_enabled=True,
        message_polish_interval_override=0.0,
        reply_judge_model=_make_model("rj-1", 0.4),
        silent_memory_model=_make_model("sm-1", 1.2),
        message_polish_model=_make_model("mp-1", 0.9),
    )

    intervals = build_model_queue_intervals(cfg)
    assert intervals[QUEUE_KEY_REPLY_JUDGE] == 0.0
    assert intervals[QUEUE_KEY_SILENT_MEMORY] == 0.0
    assert intervals[QUEUE_KEY_MESSAGE_POLISH] == 0.0
    assert intervals["rj-1"] == 0.4
    assert intervals["sm-1"] == 1.2
    assert intervals["mp-1"] == 0.9


def test_build_model_queue_intervals_omits_disabled_features() -> None:
    cfg = _make_config(
        reply_judge_enabled=False,
        reply_judge_interval=0.6,
        silent_memory_interval_override=0.2,
        message_polish_enabled=False,
        message_polish_interval_override=0.1,
        reply_judge_model=_make_model(
            "rj-1", 0.4, pool_enabled=True, pool_models=[("rj-pool-1", 0.3)]
        ),
        reply_judge_secondary_model=_make_model("rj-2", 0.8),
        reply_judge_reviewers=[SimpleNamespace(config=_make_model("rev-1", 0.5))],
        silent_memory_model=_make_model("sm-1", 1.2),
        message_polish_model=_make_model(
            "mp-1", 0.15, pool_enabled=True, pool_models=[("mp-pool-1", 0.1)]
        ),
    )

    intervals = build_model_queue_intervals(cfg)
    assert QUEUE_KEY_REPLY_JUDGE not in intervals
    assert QUEUE_KEY_SILENT_MEMORY not in intervals
    assert QUEUE_KEY_MESSAGE_POLISH not in intervals
    for name in ("rj-1", "rj-pool-1", "rj-2", "rev-1", "sm-1", "mp-1", "mp-pool-1"):
        assert name not in intervals


def test_build_model_queue_intervals_does_not_override_historian_or_primary_models() -> (
    None
):
    cfg = _make_config(
        reply_judge_enabled=True,
        message_polish_enabled=True,
        historian_name="shared-hist",
        historian_interval=3.5,
        reply_judge_model=_make_model("shared-hist", 0.4),
        reply_judge_secondary_model=_make_model("agent-model", 0.2),
        reply_judge_reviewers=[SimpleNamespace(config=_make_model("chat-model", 0.1))],
        silent_memory_model=_make_model("shared-hist", 0.9),
        message_polish_model=_make_model("chat-model", 0.05),
    )

    intervals = build_model_queue_intervals(cfg)
    assert intervals["shared-hist"] == 3.5
    assert intervals["agent-model"] == 1.5
    assert intervals["chat-model"] == 0.5


class _RecordingQueueManager:
    def __init__(self, client: _DummyQueueClient) -> None:
        self._client = client
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    def get_max_retries(self) -> int:
        return 0

    async def add_queued_llm_request(
        self,
        request: dict[str, Any],
        *,
        lane: str,
        model_name: str = "default",
        insert_second: bool = False,
    ) -> QueueEnqueueReceipt:
        self.calls.append((model_name, lane, request))
        self._client.set_llm_call_result(
            str(request["request_id"]),
            {"choices": [{"message": {"content": "ok"}}]},
        )
        return QueueEnqueueReceipt(
            model_name=model_name,
            lane=lane,
            size=1,
            estimated_wait_seconds=0.0,
        )


class _DummyQueueClient(ClientQueueMixin):
    def __init__(self) -> None:
        self._pending_llm_calls: dict[str, tuple[asyncio.Event, Any]] = {}
        self.chat_config: Any = SimpleNamespace(
            model_name="chat-model",
            max_tokens=128,
            request_timeout_seconds=10.0,
        )
        self._runtime_config = SimpleNamespace(
            superadmin_qq=0,
            ai_request_max_retries=0,
            ai_request_timeout_seconds=10.0,
        )
        self.recorder = _RecordingQueueManager(self)
        self._queue_manager: Any = self.recorder

    def _get_runtime_config(self) -> Any:
        return self._runtime_config


@pytest.mark.asyncio
async def test_submit_queued_llm_call_routes_to_explicit_queue_key() -> None:
    client = _DummyQueueClient()
    model_config = SimpleNamespace(
        model_name="shared-hist",
        max_tokens=128,
        request_timeout_seconds=10.0,
    )

    result = await client.submit_queued_llm_call(
        model_config=model_config,
        messages=[{"role": "user", "content": "hi"}],
        queue_lane=QUEUE_LANE_BACKGROUND,
        queue_key=QUEUE_KEY_SILENT_MEMORY,
    )
    assert result["choices"][0]["message"]["content"] == "ok"
    assert len(client.recorder.calls) == 1
    routed_key, routed_lane, _ = client.recorder.calls[0]
    assert routed_key == QUEUE_KEY_SILENT_MEMORY
    assert routed_lane == QUEUE_LANE_BACKGROUND


@pytest.mark.asyncio
async def test_submit_queued_llm_call_defaults_and_background_wrapper_compat() -> None:
    client = _DummyQueueClient()
    model_config = SimpleNamespace(
        model_name="summary-model",
        max_tokens=128,
        request_timeout_seconds=10.0,
    )

    await client.submit_queued_llm_call(
        model_config=model_config,
        messages=[{"role": "user", "content": "hi"}],
        queue_key="   ",
    )
    await client.submit_background_llm_call(
        model_config=model_config,
        messages=[{"role": "user", "content": "bg"}],
    )

    assert [call[0] for call in client.recorder.calls] == [
        "summary-model",
        "summary-model",
    ]
    assert [call[1] for call in client.recorder.calls] == [
        QUEUE_LANE_BACKGROUND,
        QUEUE_LANE_BACKGROUND,
    ]


@pytest.mark.asyncio
async def test_submit_queued_llm_call_includes_explicit_queue_key_interval_in_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_timeouts: list[float] = []
    original_wait_for = asyncio.wait_for

    async def _recording_wait_for(awaitable: Any, timeout: float | None = None) -> Any:
        if timeout is not None:
            captured_timeouts.append(timeout)
        return await original_wait_for(awaitable, timeout=timeout)

    monkeypatch.setattr(asyncio, "wait_for", _recording_wait_for)

    class _IntervalQueueManager(_RecordingQueueManager):
        def get_max_retries(self) -> int:
            return 1

        def get_interval(self, model_name: str) -> float:
            if model_name == QUEUE_KEY_MESSAGE_POLISH:
                return 1000.0
            return 1.0

    client = _DummyQueueClient()
    client._queue_manager = _IntervalQueueManager(client)
    model_config = SimpleNamespace(
        model_name="polish-model",
        max_tokens=128,
        queue_interval_seconds=1.0,
    )

    await client.submit_queued_llm_call(
        model_config=model_config,
        messages=[{"role": "user", "content": "hi"}],
        queue_lane=QUEUE_LANE_BACKGROUND,
        queue_key=QUEUE_KEY_MESSAGE_POLISH,
    )
    await client.submit_queued_llm_call(
        model_config=model_config,
        messages=[{"role": "user", "content": "default"}],
        queue_lane=QUEUE_LANE_BACKGROUND,
    )

    assert len(captured_timeouts) == 2
    # 2 * 480 + 1000 + 30 = 1990.0 (uses explicit queue_key interval)
    assert captured_timeouts[0] == pytest.approx(1990.0)
    # 2 * 480 + 1 + 30 = 991.0 (keeps model-name default without explicit queue_key)
    assert captured_timeouts[1] == pytest.approx(991.0)


@pytest.mark.asyncio
async def test_reply_judge_bundle_preserves_submitting_request_context() -> None:
    from Undefined.context import RequestContext
    from Undefined.services.coordinator.background import BackgroundMixin

    class _DummyCoordinator(BackgroundMixin):
        def __init__(self, queue_manager: QueueManager) -> None:
            self.queue_manager = queue_manager

    qm = QueueManager(model_intervals={QUEUE_KEY_REPLY_JUDGE: 0.0})
    coord = _DummyCoordinator(qm)

    async def _handler(req: dict[str, Any]) -> None:
        if req.get("type") == "reply_judge_bundle":
            await coord._execute_reply_judge_bundle(req)

    qm.start(_handler)
    try:
        observed_groups: list[int | None] = []

        async def _submit_for_group(group_id: int) -> int | None:
            async with RequestContext(
                request_type="group", group_id=group_id, user_id=100 + group_id
            ):

                async def _runner() -> int | None:
                    current = RequestContext.current()
                    gid = current.group_id if current is not None else None
                    observed_groups.append(gid)
                    return gid

                res = await coord._submit_reply_judge_bundle(
                    _runner, queue_lane=QUEUE_LANE_GROUP_NORMAL
                )
                return res if isinstance(res, int) else None

        first = await _submit_for_group(11111)
        second = await _submit_for_group(22222)
        assert first == 11111
        assert second == 22222
        assert observed_groups == [11111, 22222]
    finally:
        await qm.stop()


@pytest.mark.asyncio
async def test_reply_judge_bundle_queue_wait_timeout_cancels_and_skips_without_interval_sleep() -> (
    None
):
    from Undefined.services.coordinator.background import (
        DEFAULT_REPLY_JUDGE_QUEUE_WAIT_TIMEOUT_SECONDS,
        BackgroundMixin,
        QueuedBundleState,
    )

    assert DEFAULT_REPLY_JUDGE_QUEUE_WAIT_TIMEOUT_SECONDS == 60.0

    class _DummyCoordinator(BackgroundMixin):
        def __init__(self, queue_manager: QueueManager) -> None:
            self.queue_manager = queue_manager

    # 1. 队列未启动处理循环 -> 等待超时并标记取消
    stopped_qm = QueueManager(model_intervals={QUEUE_KEY_REPLY_JUDGE: 10.0})
    stopped_coord = _DummyCoordinator(stopped_qm)
    runner_called = False

    async def _never_run() -> str:
        nonlocal runner_called
        runner_called = True
        return "should-not-run"

    with pytest.raises(asyncio.TimeoutError):
        await stopped_coord._submit_reply_judge_bundle(
            _never_run,
            queue_lane=QUEUE_LANE_GROUP_NORMAL,
            queue_wait_timeout_seconds=0.05,
        )
    assert runner_called is False
    queued_items = stopped_qm._model_queues[QUEUE_KEY_REPLY_JUDGE].group_normal_queue
    req = queued_items.get_nowait()
    assert req["_bundle_state"].cancelled is True

    # 2. 已取消的评审包出队时立即跳过，不消耗发车间隔
    qm = QueueManager(model_intervals={QUEUE_KEY_REPLY_JUDGE: 0.5})
    coord = _DummyCoordinator(qm)
    executed_ids: list[str] = []

    async def _handler(item: dict[str, Any]) -> None:
        executed_ids.append(str(item.get("request_id", "")))
        await coord._execute_reply_judge_bundle(item)

    cancelled_event = asyncio.Event()
    cancelled_state = QueuedBundleState(cancelled=True)
    fresh_event = asyncio.Event()
    fresh_holder: dict[str, Any] = {}

    async def _fresh_runner() -> str:
        return "fresh-ok"

    started = time.perf_counter()
    qm.start(_handler)
    try:
        await qm.add_reply_judge_bundle_request(
            {
                "request_id": "stale-1",
                "runner": _never_run,
                "event": cancelled_event,
                "result_holder": {},
                "_bundle_state": cancelled_state,
            },
            lane=QUEUE_LANE_GROUP_NORMAL,
        )
        await qm.add_reply_judge_bundle_request(
            {
                "request_id": "stale-2",
                "runner": _never_run,
                "event": asyncio.Event(),
                "result_holder": {},
                "_bundle_state": QueuedBundleState(cancelled=True),
            },
            lane=QUEUE_LANE_GROUP_NORMAL,
        )
        await qm.add_reply_judge_bundle_request(
            {
                "request_id": "fresh-1",
                "runner": _fresh_runner,
                "event": fresh_event,
                "result_holder": fresh_holder,
                "_bundle_state": QueuedBundleState(),
            },
            lane=QUEUE_LANE_GROUP_NORMAL,
        )
        await asyncio.wait_for(fresh_event.wait(), timeout=0.4)
        elapsed = time.perf_counter() - started
    finally:
        await qm.stop()

    assert fresh_holder["value"] == "fresh-ok"
    assert executed_ids == ["fresh-1"]
    assert cancelled_event.is_set()
    assert elapsed < 0.35


@pytest.mark.asyncio
async def test_reply_judge_bundle_does_not_cancel_if_started_races_with_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from Undefined.services.coordinator.background import BackgroundMixin

    class _DummyCoordinator(BackgroundMixin):
        def __init__(self, queue_manager: QueueManager) -> None:
            self.queue_manager = queue_manager

    qm = QueueManager(model_intervals={QUEUE_KEY_REPLY_JUDGE: 0.0})
    coord = _DummyCoordinator(qm)
    captured_state: dict[str, Any] = {}

    async def _fake_add(request: dict[str, Any], **_kwargs: Any) -> QueueEnqueueReceipt:
        captured_state["request"] = request
        return QueueEnqueueReceipt(
            model_name=QUEUE_KEY_REPLY_JUDGE,
            lane=QUEUE_LANE_GROUP_NORMAL,
            size=1,
            estimated_wait_seconds=0.0,
        )

    qm.add_reply_judge_bundle_request = _fake_add  # type: ignore[method-assign]

    async def _racing_wait_for(awaitable: Any, timeout: float | None = None) -> Any:
        _ = timeout
        if hasattr(awaitable, "close"):
            awaitable.close()
        req = captured_state["request"]
        req["_bundle_state"].started = True
        req["_bundle_state"].started_event.set()
        req["result_holder"]["value"] = "started-won"
        req["event"].set()
        raise asyncio.TimeoutError

    monkeypatch.setattr(asyncio, "wait_for", _racing_wait_for)

    async def _dummy_runner() -> str:
        return "started-won"

    result = await coord._submit_reply_judge_bundle(
        _dummy_runner,
        queue_lane=QUEUE_LANE_GROUP_NORMAL,
        queue_wait_timeout_seconds=0.05,
    )
    assert result == "started-won"


@pytest.mark.asyncio
async def test_reply_judge_evaluate_fails_open_on_queue_wait_timeout_and_preserves_cancel() -> (
    None
):
    from Undefined.services.reply_judge import ReplyJudgeService

    cfg = SimpleNamespace(
        bot_qq=123456,
        ai_request_max_retries=0,
        reply_judge=SimpleNamespace(
            enabled=True,
            reviewer_count=2,
            silence_pass_percent=100.0,
            timeout_seconds=10.0,
            max_tool_iterations=0,
            recent_messages_limit=5,
        ),
        reply_judge_model=SimpleNamespace(
            model_name="rj-1",
            api_url="https://api.example.com/v1",
            api_key="sk-test",
            max_tokens=512,
            api_mode="openai.chat_completions",
            thinking_enabled=False,
        ),
        reply_judge_secondary_model=None,
        reply_judge_reviewers=[],
        agent_model=None,
    )

    async def _timeout_dispatcher(*_args: Any, **_kwargs: Any) -> Any:
        raise asyncio.TimeoutError

    service_timeout = ReplyJudgeService(
        lambda: cfg,
        SimpleNamespace(request=AsyncMock()),
        bundle_dispatcher=_timeout_dispatcher,
    )
    res = await service_timeout.evaluate(
        current_batch_xml="<message>hi</message>",
        recent_messages=[],
        bot_qq=123456,
        group_id=12345,
        group_name="g",
        sender_id=20001,
        sender_name="u",
        is_batched=False,
        tool_context={},
    )
    assert res.should_reply is True
    assert res.bypassed is True
    assert res.bypass_reason == "judge_queue_wait_timeout"
    assert res.valid_votes == 0

    async def _cancel_dispatcher(*_args: Any, **_kwargs: Any) -> Any:
        raise asyncio.CancelledError

    service_cancel = ReplyJudgeService(
        lambda: cfg,
        SimpleNamespace(request=AsyncMock()),
        bundle_dispatcher=_cancel_dispatcher,
    )
    with pytest.raises(asyncio.CancelledError):
        await service_cancel.evaluate(
            current_batch_xml="<message>hi</message>",
            recent_messages=[],
            bot_qq=123456,
            group_id=12345,
            group_name="g",
            sender_id=20001,
            sender_name="u",
            is_batched=False,
            tool_context={},
        )
