from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest

from Undefined.ai.prompts.builder import PromptBuilder
from Undefined.context import RequestContext
from Undefined.end_summary_storage import EndSummaryStorage
from Undefined.services.coordinator import AICoordinator
from Undefined.services.coordinator import group as coordinator_group_module
from Undefined.services.message_batcher import BatchDispatchToken, BufferedMessage
from Undefined.services.queue_manager import QUEUE_KEY_REPLY_JUDGE, QueueManager
from Undefined.services.reply_judge import (
    DualJudgeResult,
    JudgeVote,
    ReplyJudgeResult,
    ReplyJudgeService,
)
from Undefined.skills.tools.end import handler as end_handler


def _make_dual_result(*, should_reply: bool) -> DualJudgeResult:
    vote_a = JudgeVote(
        reviewer="primary",
        model_name="judge-a",
        should_reply=should_reply,
        confidence="high",
        reason="reason-a",
        duration_seconds=0.1,
    )
    vote_b = JudgeVote(
        reviewer="secondary",
        model_name="judge-b",
        should_reply=should_reply,
        confidence="high",
        reason="reason-b",
        duration_seconds=0.1,
    )
    return DualJudgeResult(should_reply=should_reply, votes=(vote_a, vote_b))


def _make_coordinator(
    *,
    reply_judge_enabled: bool,
    judge_evaluate: Any = None,
    silent_process: Any = None,
    batcher: Any = None,
) -> tuple[Any, AsyncMock, AsyncMock, AsyncMock]:
    coordinator: Any = object.__new__(AICoordinator)
    ask_mock = AsyncMock(return_value="")
    judge_mock = (
        judge_evaluate
        if judge_evaluate is not None
        else AsyncMock(return_value=_make_dual_result(should_reply=True))
    )
    silent_mock = silent_process if silent_process is not None else AsyncMock()

    coordinator.config = SimpleNamespace(
        bot_qq=10000,
        reply_judge_enabled=lambda: reply_judge_enabled,
    )
    coordinator.sender = SimpleNamespace(send_group_message=AsyncMock())
    coordinator.ai = SimpleNamespace(
        ask=ask_mock,
        memory_storage=SimpleNamespace(),
        runtime_config=SimpleNamespace(),
        attachment_registry=SimpleNamespace(name="fake-registry"),
        _cognitive_service=SimpleNamespace(enabled=True),
        _end_summary_storage=SimpleNamespace(),
        _prompt_builder=SimpleNamespace(end_summaries=[]),
    )
    coordinator.history_manager = SimpleNamespace()
    coordinator.onebot = SimpleNamespace(
        get_image=AsyncMock(),
        get_forward_msg=AsyncMock(),
        send_like=AsyncMock(),
    )
    coordinator.scheduler = SimpleNamespace()
    coordinator.reply_judge_service = SimpleNamespace(evaluate=judge_mock)
    coordinator.silent_memory_service = SimpleNamespace(
        process_silent_batch=silent_mock
    )
    coordinator._batcher = batcher
    return coordinator, ask_mock, judge_mock, silent_mock


@pytest.mark.asyncio
async def test_execute_auto_reply_skips_judge_when_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        coordinator_group_module,
        "collect_context_resources",
        lambda _vars: {},
    )
    coordinator, ask_mock, judge_mock, silent_mock = _make_coordinator(
        reply_judge_enabled=False
    )

    await coordinator._execute_auto_reply(
        {
            "group_id": 12345,
            "sender_id": 20001,
            "full_question": "prompt",
            "current_batch_xml": "<message>hi</message>",
        }
    )

    judge_mock.assert_not_awaited()
    silent_mock.assert_not_awaited()
    ask_mock.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("is_at_bot", "is_poke"),
    [(True, False), (False, True), (True, True)],
)
async def test_execute_auto_reply_bypasses_judge_for_mention_and_poke(
    monkeypatch: pytest.MonkeyPatch,
    is_at_bot: bool,
    is_poke: bool,
) -> None:
    monkeypatch.setattr(
        coordinator_group_module,
        "collect_context_resources",
        lambda _vars: {},
    )
    coordinator, ask_mock, judge_mock, silent_mock = _make_coordinator(
        reply_judge_enabled=True
    )

    await coordinator._execute_auto_reply(
        {
            "group_id": 12345,
            "sender_id": 20001,
            "full_question": "prompt",
            "current_batch_xml": "<message>hi</message>",
            "is_at_bot": is_at_bot,
            "is_poke": is_poke,
        }
    )

    judge_mock.assert_not_awaited()
    silent_mock.assert_not_awaited()
    ask_mock.assert_awaited_once()


@pytest.mark.asyncio
async def test_execute_auto_reply_silent_decision_runs_silent_memory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        coordinator_group_module,
        "collect_context_resources",
        lambda _vars: {},
    )
    snapshot = [{"message_id": "99", "message": "旧消息"}]
    coordinator, ask_mock, judge_mock, silent_mock = _make_coordinator(
        reply_judge_enabled=True,
        judge_evaluate=AsyncMock(return_value=_make_dual_result(should_reply=False)),
    )

    await coordinator._execute_auto_reply(
        {
            "group_id": 12345,
            "sender_id": 20001,
            "sender_name": "张三",
            "group_name": "测试群",
            "full_question": "full-prompt",
            "current_batch_xml": "<message>你们吃了吗</message>",
            "message_ids": ["101"],
            "batched_count": 2,
            "recent_messages_snapshot": snapshot,
        }
    )

    judge_mock.assert_awaited_once()
    assert judge_mock.await_args is not None
    assert (
        judge_mock.await_args.kwargs["tool_context"]["attachment_registry"]
        is coordinator.ai.attachment_registry
    )
    ask_mock.assert_not_awaited()
    silent_mock.assert_awaited_once()
    assert silent_mock.await_args is not None
    silent_kwargs = silent_mock.await_args.kwargs
    assert (
        silent_kwargs["context"]["attachment_registry"]
        is coordinator.ai.attachment_registry
    )
    assert silent_kwargs["current_batch_xml"] == "<message>你们吃了吗</message>"
    assert silent_kwargs["full_question"] == "full-prompt"
    assert silent_kwargs["recent_messages"] == snapshot
    assert silent_kwargs["cognitive_service"] is coordinator.ai._cognitive_service
    assert silent_kwargs["end_summary_storage"] is coordinator.ai._end_summary_storage
    assert (
        silent_kwargs["end_summaries"] is coordinator.ai._prompt_builder.end_summaries
    )


@pytest.mark.asyncio
async def test_execute_auto_reply_passes_batch_xml_and_snapshot_to_ai_ask(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        coordinator_group_module,
        "collect_context_resources",
        lambda _vars: {},
    )
    snapshot = [{"message_id": "99", "message": "旧消息"}]
    coordinator, ask_mock, judge_mock, silent_mock = _make_coordinator(
        reply_judge_enabled=True,
        judge_evaluate=AsyncMock(return_value=_make_dual_result(should_reply=True)),
    )

    await coordinator._execute_auto_reply(
        {
            "group_id": 12345,
            "sender_id": 20001,
            "full_question": "full-prompt",
            "current_batch_xml": "<message>帮我看看</message>",
            "recent_messages_snapshot": snapshot,
        }
    )

    judge_mock.assert_awaited_once()
    silent_mock.assert_not_awaited()
    ask_mock.assert_awaited_once()
    assert ask_mock.await_args is not None
    extra_context = ask_mock.await_args.kwargs["extra_context"]
    assert extra_context["current_input_batch_xml"] == "<message>帮我看看</message>"
    assert extra_context["recent_messages_snapshot"] == snapshot


@pytest.mark.asyncio
async def test_execute_auto_reply_cancel_during_judge_unregisters_inflight(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        coordinator_group_module,
        "collect_context_resources",
        lambda _vars: {},
    )
    started = asyncio.Event()

    async def _blocking_judge(**_kwargs: Any) -> DualJudgeResult:
        started.set()
        await asyncio.sleep(10.0)
        return _make_dual_result(should_reply=False)

    batcher = SimpleNamespace(
        register_inflight=Mock(return_value=True),
        unregister_inflight=Mock(),
    )
    coordinator, ask_mock, _judge_mock, silent_mock = _make_coordinator(
        reply_judge_enabled=True,
        judge_evaluate=_blocking_judge,
        batcher=batcher,
    )

    task = asyncio.create_task(
        coordinator._execute_auto_reply(
            {
                "group_id": 12345,
                "sender_id": 20001,
                "full_question": "prompt",
                "current_batch_xml": "<message>hi</message>",
            }
        )
    )
    await started.wait()
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    batcher.register_inflight.assert_called_once()
    batcher.unregister_inflight.assert_called_once()
    ask_mock.assert_not_awaited()
    silent_mock.assert_not_awaited()


@pytest.mark.asyncio
async def test_batching_dispatch_populates_current_batch_xml_and_is_poke() -> None:
    coordinator: Any = object.__new__(AICoordinator)
    queue_manager = SimpleNamespace(
        add_group_superadmin_request=AsyncMock(),
        add_group_mention_request=AsyncMock(),
        add_group_normal_request=AsyncMock(),
        add_superadmin_request=AsyncMock(),
        add_private_request=AsyncMock(),
    )
    coordinator.config = SimpleNamespace(
        superadmin_qq=99999,
        chat_model=SimpleNamespace(model_name="chat-model"),
    )
    coordinator.queue_manager = queue_manager
    coordinator.history_manager = SimpleNamespace()
    coordinator.model_pool = SimpleNamespace(
        select_chat_config=lambda chat_model, user_id: chat_model
    )

    group_items = [
        BufferedMessage(
            scope="group:12345",
            sender_id=20001,
            text="第一条",
            message_content=[],
            attachments=[],
            sender_name="张三",
            arrival_time=1_700_000_000,
            is_private=False,
            is_at_bot=False,
            is_poke=False,
            group_id=12345,
            group_name="测试群",
        ),
        BufferedMessage(
            scope="group:12345",
            sender_id=20001,
            text="第二条",
            message_content=[],
            attachments=[],
            sender_name="张三",
            arrival_time=1_700_000_003,
            is_private=False,
            is_at_bot=True,
            is_poke=True,
            group_id=12345,
            group_name="测试群",
        ),
    ]

    await AICoordinator._dispatch_grouped_request(coordinator, group_items)

    group_req = queue_manager.add_group_mention_request.await_args.args[0]
    batch_xml = group_req["current_batch_xml"]
    assert batch_xml.count("<message ") == 2
    assert "第一条" in batch_xml
    assert "第二条" in batch_xml
    assert "【连续消息说明】" in batch_xml
    assert "【P0 上下文核对" not in batch_xml
    assert group_req["is_poke"] is True

    private_items = [
        BufferedMessage(
            scope="private:wechat:20001",
            sender_id=20001,
            text="私聊一",
            message_content=[],
            attachments=[],
            sender_name="张三",
            arrival_time=1_700_000_000,
            is_private=True,
            channel="wechat",
            address="wechat:20001",
        ),
        BufferedMessage(
            scope="private:wechat:20001",
            sender_id=20001,
            text="私聊二",
            message_content=[],
            attachments=[],
            sender_name="张三",
            arrival_time=1_700_000_002,
            is_private=True,
            channel="wechat",
            address="wechat:20001",
        ),
    ]

    await AICoordinator._dispatch_grouped_request(coordinator, private_items)

    private_req = queue_manager.add_private_request.await_args.args[0]
    private_batch_xml = private_req["current_batch_xml"]
    assert private_batch_xml.count("<message ") == 2
    assert "【连续消息说明】" in private_batch_xml
    assert "【私聊消息】" not in private_batch_xml
    assert "【微信投递硬约束" not in private_batch_xml


@pytest.mark.asyncio
async def test_reply_judge_bundle_queue_runs_reviewers_concurrently_and_paces_bundles() -> (
    None
):
    import json

    interval = 0.15
    queue_manager = QueueManager(
        ai_request_interval=interval,
        model_intervals={QUEUE_KEY_REPLY_JUDGE: interval},
        max_retries=0,
    )
    coordinator: Any = object.__new__(AICoordinator)
    coordinator.queue_manager = queue_manager
    coordinator.config = SimpleNamespace(
        superadmin_qq=99999,
        bot_qq=10000,
        reply_judge=SimpleNamespace(
            enabled=True,
            reviewer_count=3,
            silence_pass_percent=100.0,
            timeout_seconds=5.0,
            max_tool_iterations=0,
            recent_messages_limit=4,
        ),
        reply_judge_reviewers=[],
        reply_judge_model=SimpleNamespace(
            model_name="shared-judge",
            api_mode="chat_completions",
            max_tokens=512,
            thinking_enabled=False,
        ),
        reply_judge_secondary_model=SimpleNamespace(
            model_name="shared-judge",
            api_mode="chat_completions",
            max_tokens=512,
            thinking_enabled=False,
        ),
        agent_model=SimpleNamespace(
            model_name="shared-judge",
            api_mode="chat_completions",
            max_tokens=512,
            thinking_enabled=False,
        ),
        model_pool_enabled=False,
        ai_request_max_retries=0,
    )

    bundle_starts: list[float] = []
    bundle_active = 0
    bundle_events: list[asyncio.Event] = [asyncio.Event(), asyncio.Event()]
    bundle_counts = [0, 0]
    current_bundle_lock = asyncio.Lock()
    call_counter = 0

    async def _fake_request(**_kwargs: Any) -> dict[str, Any]:
        nonlocal call_counter, bundle_active
        async with current_bundle_lock:
            idx = call_counter // 3
            call_counter += 1
            if bundle_counts[idx] == 0:
                bundle_starts.append(asyncio.get_running_loop().time())
            bundle_counts[idx] += 1
            bundle_active += 1
            if bundle_counts[idx] == 3:
                bundle_events[idx].set()
        # 屏障：同一包内 3 位评审员必须同时到达此处才能全部放行，证明真正并发
        await asyncio.wait_for(bundle_events[idx].wait(), timeout=2.0)
        bundle_active -= 1
        return {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {
                                "id": "c1",
                                "type": "function",
                                "function": {
                                    "name": "submit_reply_judge_decision",
                                    "arguments": json.dumps(
                                        {
                                            "should_reply": False,
                                            "confidence": "high",
                                            "reason": "ok",
                                        }
                                    ),
                                },
                            }
                        ],
                    }
                }
            ]
        }

    queued_llm_mock = AsyncMock(side_effect=AssertionError("包内不应再次走单条排队"))
    service = ReplyJudgeService(
        lambda: coordinator.config,
        SimpleNamespace(request=_fake_request),
        queued_llm_call=queued_llm_mock,
        bundle_dispatcher=coordinator._submit_reply_judge_bundle,
    )
    queue_manager.start(coordinator.execute_reply)
    try:
        res1, res2 = await asyncio.gather(
            service.evaluate(
                current_batch_xml="<message>b1</message>",
                recent_messages=[],
                bot_qq=10000,
                group_id=12345,
                group_name="测试群",
                sender_id=20001,
                sender_name="张三",
            ),
            service.evaluate(
                current_batch_xml="<message>b2</message>",
                recent_messages=[],
                bot_qq=10000,
                group_id=12345,
                group_name="测试群",
                sender_id=20002,
                sender_name="李四",
            ),
        )
    finally:
        await queue_manager.stop()

    assert isinstance(res1, ReplyJudgeResult)
    assert isinstance(res2, ReplyJudgeResult)
    assert res1.should_reply is False
    assert res2.should_reply is False
    assert len(res1.votes) == 3
    assert len(res2.votes) == 3
    assert bundle_counts == [3, 3]
    assert len(bundle_starts) == 2
    assert bundle_starts[1] - bundle_starts[0] >= interval * 0.8
    queued_llm_mock.assert_not_awaited()


@pytest.mark.asyncio
async def test_reply_judge_bundle_cancellation_queued_and_inflight() -> None:
    interval = 0.2
    queue_manager = QueueManager(
        ai_request_interval=interval,
        model_intervals={QUEUE_KEY_REPLY_JUDGE: interval},
        max_retries=0,
    )
    coordinator: Any = object.__new__(AICoordinator)
    coordinator.queue_manager = queue_manager
    coordinator.config = SimpleNamespace(superadmin_qq=99999)

    first_started = asyncio.Event()
    first_cancelled = asyncio.Event()
    second_ran = asyncio.Event()

    async def _first_runner() -> tuple[JudgeVote, ...]:
        first_started.set()
        try:
            await asyncio.sleep(10.0)
        except asyncio.CancelledError:
            first_cancelled.set()
            raise
        return ()

    async def _second_runner() -> tuple[JudgeVote, ...]:
        second_ran.set()
        return ()

    queue_manager.start(coordinator.execute_reply)
    try:
        first_task = asyncio.create_task(
            coordinator._submit_reply_judge_bundle(
                _first_runner,
                queue_lane="group_normal",
                metadata={"group_id": 100, "sender_id": 1},
            )
        )
        second_task = asyncio.create_task(
            coordinator._submit_reply_judge_bundle(
                _second_runner,
                queue_lane="group_normal",
                metadata={"group_id": 100, "sender_id": 2},
            )
        )
        await asyncio.wait_for(first_started.wait(), timeout=2.0)

        # 取消仍在队列中等待发车的第二个包，以及正在执行的第一个包
        second_task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await second_task

        first_task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first_task

        await asyncio.wait_for(first_cancelled.wait(), timeout=2.0)
        await asyncio.sleep(interval * 1.5)
        assert not second_ran.is_set()
    finally:
        await queue_manager.stop()


@pytest.mark.asyncio
async def test_batching_dispatch_attaches_bucket_anchor_when_token_present() -> None:
    coordinator: Any = object.__new__(AICoordinator)
    queue_manager = SimpleNamespace(
        add_group_superadmin_request=AsyncMock(),
        add_group_mention_request=AsyncMock(),
        add_group_normal_request=AsyncMock(),
    )
    coordinator.config = SimpleNamespace(
        superadmin_qq=99999,
        chat_model=SimpleNamespace(model_name="chat-model"),
    )
    coordinator.queue_manager = queue_manager
    coordinator.history_manager = SimpleNamespace()
    coordinator.model_pool = SimpleNamespace(
        select_chat_config=lambda chat_model, user_id: chat_model
    )

    token = BatchDispatchToken(scope="group:12345", sender_id=20001, batch_id=1)
    first = BufferedMessage(
        scope="group:12345",
        sender_id=20001,
        text="第一条",
        message_content=[],
        attachments=[],
        sender_name="张三",
        arrival_time=1_700_000_000.5,
        is_private=False,
        trigger_message_id=501,
        group_id=12345,
        group_name="测试群",
        batch_token=token,
    )
    second = BufferedMessage(
        scope="group:12345",
        sender_id=20001,
        text="第二条",
        message_content=[],
        attachments=[],
        sender_name="张三",
        arrival_time=1_700_000_002.0,
        is_private=False,
        trigger_message_id=502,
        group_id=12345,
        group_name="测试群",
        batch_token=BatchDispatchToken(
            scope="group:12345", sender_id=20001, batch_id=2
        ),
    )

    await AICoordinator._dispatch_grouped_request(coordinator, [first, second])

    group_req = queue_manager.add_group_normal_request.await_args.args[0]
    assert group_req["_message_batcher_token"] is token
    assert group_req["_message_batcher_bucket_anchor"] == (
        "group:12345",
        20001,
        1_700_000_000.5,
        501,
        id(first),
    )


@pytest.mark.asyncio
async def test_bucket_memory_merges_across_silent_retries_and_passes_prior_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        coordinator_group_module,
        "collect_context_resources",
        lambda _vars: {},
    )
    silent_results = [
        SimpleNamespace(
            observations=["QQ号20001（张三）计划今晚升级服务"],
            memo="张三提到计划升级服务",
            enqueued_job_id="job-1",
            summary_written=True,
        ),
        SimpleNamespace(
            observations=[
                "QQ号20001（张三）计划今晚升级服务",
                "QQ号20001（张三）补充时间为22点",
            ],
            memo="张三补充时间为22点",
            enqueued_job_id="job-2",
            summary_written=True,
        ),
    ]
    seen_prior_memories: list[Any] = []

    async def _fake_silent_process(**kwargs: Any) -> Any:
        seen_prior_memories.append(kwargs["context"].get("bucket_extracted_memory"))
        return silent_results[len(seen_prior_memories) - 1]

    coordinator, ask_mock, _judge_mock, _silent_mock = _make_coordinator(
        reply_judge_enabled=True,
        judge_evaluate=AsyncMock(return_value=_make_dual_result(should_reply=False)),
        silent_process=_fake_silent_process,
    )
    anchor = ("group:12345", 20001, 1_700_000_000.0, 101, 42)

    await coordinator._execute_auto_reply(
        {
            "group_id": 12345,
            "sender_id": 20001,
            "full_question": "m1",
            "current_batch_xml": "<message>m1</message>",
            "batched_count": 1,
            "_message_batcher_bucket_anchor": anchor,
        }
    )
    await coordinator._execute_auto_reply(
        {
            "group_id": 12345,
            "sender_id": 20001,
            "full_question": "m1 m2",
            "current_batch_xml": "<message>m1</message><message>m2</message>",
            "batched_count": 2,
            "_message_batcher_bucket_anchor": anchor,
        }
    )

    ask_mock.assert_not_awaited()
    assert seen_prior_memories[0] is None
    assert seen_prior_memories[1] == {
        "observations": ["QQ号20001（张三）计划今晚升级服务"],
        "memos": ["张三提到计划升级服务"],
        "summary_memos": ["张三提到计划升级服务"],
        "cognitive_memos": ["张三提到计划升级服务"],
        "covered_message_count": 1,
    }
    merged = coordinator._get_bucket_extracted_memory(anchor)
    assert merged == {
        "observations": [
            "QQ号20001（张三）计划今晚升级服务",
            "QQ号20001（张三）补充时间为22点",
        ],
        "memos": ["张三提到计划升级服务", "张三补充时间为22点"],
        "summary_memos": ["张三提到计划升级服务", "张三补充时间为22点"],
        "cognitive_memos": ["张三提到计划升级服务", "张三补充时间为22点"],
        "covered_message_count": 2,
    }


@pytest.mark.asyncio
async def test_bucket_memory_passes_to_ai_ask_and_clears_after_message_sent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        coordinator_group_module,
        "collect_context_resources",
        lambda _vars: {},
    )
    anchor = ("group:12345", 20001, 1_700_000_000.0, 201, 99)
    judge_mock = AsyncMock(
        side_effect=[
            _make_dual_result(should_reply=False),
            _make_dual_result(should_reply=True),
            _make_dual_result(should_reply=True),
        ]
    )
    silent_mock = AsyncMock(
        return_value=SimpleNamespace(
            observations=["obs1"],
            memo="memo1",
            enqueued_job_id="job-1",
            summary_written=True,
        )
    )
    ask_extra_contexts: list[dict[str, Any]] = []
    send_flags = [True, False]

    async def _fake_ask(*_args: Any, **kwargs: Any) -> str:
        ask_extra_contexts.append(dict(kwargs["extra_context"]))
        should_mark_sent = send_flags[len(ask_extra_contexts) - 1]
        if should_mark_sent:
            ctx = RequestContext.current()
            assert ctx is not None
            ctx.set_resource("message_sent_this_turn", True)
        return ""

    coordinator, _ask_mock, _judge_mock, _silent_mock = _make_coordinator(
        reply_judge_enabled=True,
        judge_evaluate=judge_mock,
        silent_process=silent_mock,
    )
    coordinator.ai.ask = _fake_ask

    # 第一轮：静默提取并写入桶缓存
    await coordinator._execute_auto_reply(
        {
            "group_id": 12345,
            "sender_id": 20001,
            "full_question": "m1",
            "current_batch_xml": "<message>m1</message>",
            "batched_count": 1,
            "_message_batcher_bucket_anchor": anchor,
        }
    )
    # 第二轮：双评放行，主 AI 收到已有记忆并在发送后清空桶缓存
    await coordinator._execute_auto_reply(
        {
            "group_id": 12345,
            "sender_id": 20001,
            "full_question": "m1 m2",
            "current_batch_xml": "<message>m1</message><message>m2</message>",
            "batched_count": 2,
            "_message_batcher_bucket_anchor": anchor,
        }
    )
    # 第三轮：缓存已被清空，不应再次注入
    await coordinator._execute_auto_reply(
        {
            "group_id": 12345,
            "sender_id": 20001,
            "full_question": "m3",
            "current_batch_xml": "<message>m3</message>",
            "batched_count": 1,
            "_message_batcher_bucket_anchor": anchor,
        }
    )

    assert ask_extra_contexts[0]["bucket_extracted_memory"] == {
        "observations": ["obs1"],
        "memos": ["memo1"],
        "summary_memos": ["memo1"],
        "cognitive_memos": ["memo1"],
        "covered_message_count": 1,
    }
    assert "bucket_extracted_memory" not in ask_extra_contexts[1]
    assert coordinator._get_bucket_extracted_memory(anchor) is None


@pytest.mark.asyncio
async def test_bucket_memory_not_cached_when_silent_write_failed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        coordinator_group_module,
        "collect_context_resources",
        lambda _vars: {},
    )
    anchor = ("group:12345", 20001, 1_700_000_000.0, 301, 77)
    seen_prior_memories: list[Any] = []

    async def _failing_silent(**kwargs: Any) -> Any:
        seen_prior_memories.append(kwargs["context"].get("bucket_extracted_memory"))
        return SimpleNamespace(
            observations=["obs1"],
            memo="memo1",
            enqueued_job_id=None,
            summary_written=False,
        )

    coordinator, _ask_mock, _judge_mock, _silent_mock = _make_coordinator(
        reply_judge_enabled=True,
        judge_evaluate=AsyncMock(return_value=_make_dual_result(should_reply=False)),
        silent_process=_failing_silent,
    )

    await coordinator._execute_auto_reply(
        {
            "group_id": 12345,
            "sender_id": 20001,
            "full_question": "m1",
            "current_batch_xml": "<message>m1</message>",
            "_message_batcher_bucket_anchor": anchor,
        }
    )
    await coordinator._execute_auto_reply(
        {
            "group_id": 12345,
            "sender_id": 20001,
            "full_question": "m1 m2",
            "current_batch_xml": "<message>m1</message><message>m2</message>",
            "_message_batcher_bucket_anchor": anchor,
        }
    )

    assert seen_prior_memories == [None, None]
    assert coordinator._get_bucket_extracted_memory(anchor) is None


@pytest.mark.asyncio
async def test_prompt_builder_injects_bucket_extracted_memory_only_when_present(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    storage = EndSummaryStorage()
    builder = PromptBuilder(
        bot_qq=10000,
        memory_storage=None,
        end_summary_storage=storage,
    )
    monkeypatch.setattr(
        builder, "_load_system_prompt", AsyncMock(return_value="system-base")
    )
    monkeypatch.setattr(builder, "_load_each_rules", AsyncMock(return_value=""))
    monkeypatch.setattr(builder, "_ensure_summaries_loaded", AsyncMock())

    messages_without = await builder.build_messages(
        "<message>hi</message>",
        recent_messages_snapshot=[],
        extra_context={"group_id": 12345, "user_id": 20001},
    )
    messages_with = await builder.build_messages(
        "<message>hi</message>",
        recent_messages_snapshot=[],
        extra_context={
            "group_id": 12345,
            "user_id": 20001,
            "bucket_extracted_memory": {
                "observations": ["QQ号20001（张三）已确认上线时间"],
                "memos": ["已记录上线时间"],
                "covered_message_count": 1,
            },
        },
    )

    assert len(messages_with) == len(messages_without) + 1
    injected_contents = [
        str(msg.get("content", ""))
        for msg in messages_with
        if msg.get("role") == "system"
    ]
    assert any(
        "QQ号20001（张三）已确认上线时间" in content and "已记录上线时间" in content
        for content in injected_contents
    )
    baseline_contents = [
        str(msg.get("content", ""))
        for msg in messages_without
        if msg.get("role") == "system"
    ]
    assert not any(
        "QQ号20001（张三）已确认上线时间" in content for content in baseline_contents
    )


@pytest.mark.asyncio
async def test_end_handler_deduplicates_bucket_extracted_memory() -> None:
    enqueue_mock = AsyncMock(return_value="job-99")
    cognitive_service = SimpleNamespace(enqueue_job=enqueue_mock)
    end_summaries: list[dict[str, Any]] = []
    context: dict[str, Any] = {
        "request_type": "group",
        "group_id": 12345,
        "group_name": "测试群",
        "message_sent_this_turn": True,
        "cognitive_service": cognitive_service,
        "end_summaries": end_summaries,
        "bucket_extracted_memory": {
            "observations": ["重复观察"],
            "memos": ["重复备忘"],
            "covered_message_count": 1,
        },
    }

    result = await end_handler.execute(
        {
            "memo": "重复备忘",
            "observations": ["重复观察", "新增观察"],
        },
        context,
    )

    assert result == "对话已结束"
    assert end_summaries == []
    enqueue_mock.assert_awaited_once()
    assert enqueue_mock.await_args is not None
    assert enqueue_mock.await_args.kwargs["memo"] == ""
    assert enqueue_mock.await_args.kwargs["observations"] == ["新增观察"]

    # 若备忘与观察都已提取过，则既不重复写摘要也不重复入队
    enqueue_mock.reset_mock()
    result_all_dup = await end_handler.execute(
        {
            "memo": "重复备忘",
            "observations": ["重复观察"],
        },
        context,
    )
    assert result_all_dup == "对话已结束"
    assert end_summaries == []
    enqueue_mock.assert_not_awaited()


@pytest.mark.asyncio
async def test_execute_auto_reply_cancel_during_main_ai_and_silent_memory_unregisters_inflight(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        coordinator_group_module,
        "collect_context_resources",
        lambda _vars: {},
    )

    # 1. 取消发生在主 AI 阶段（未发送前）
    ai_started = asyncio.Event()

    async def _blocking_ask(*_args: Any, **_kwargs: Any) -> str:
        ai_started.set()
        await asyncio.sleep(10.0)
        return ""

    batcher_ai = SimpleNamespace(
        register_inflight=Mock(return_value=True),
        unregister_inflight=Mock(),
    )
    coordinator_ai, _ask_mock, _judge_mock, silent_mock_ai = _make_coordinator(
        reply_judge_enabled=True,
        judge_evaluate=AsyncMock(return_value=_make_dual_result(should_reply=True)),
        batcher=batcher_ai,
    )
    coordinator_ai.ai.ask = _blocking_ask
    task_ai = asyncio.create_task(
        coordinator_ai._execute_auto_reply(
            {
                "group_id": 12345,
                "sender_id": 20001,
                "full_question": "prompt",
                "current_batch_xml": "<message>hi</message>",
            }
        )
    )
    await ai_started.wait()
    task_ai.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task_ai
    batcher_ai.register_inflight.assert_called_once()
    batcher_ai.unregister_inflight.assert_called_once()
    silent_mock_ai.assert_not_awaited()

    # 2. 取消发生在静默记忆提取阶段
    silent_started = asyncio.Event()

    async def _blocking_silent(**_kwargs: Any) -> Any:
        silent_started.set()
        await asyncio.sleep(10.0)
        return SimpleNamespace(
            observations=["obs"],
            memo="memo",
            enqueued_job_id="job-1",
            summary_written=True,
        )

    batcher_silent = SimpleNamespace(
        register_inflight=Mock(return_value=True),
        unregister_inflight=Mock(),
    )
    coordinator_silent, ask_mock_silent, _judge_mock2, _silent_mock2 = (
        _make_coordinator(
            reply_judge_enabled=True,
            judge_evaluate=AsyncMock(
                return_value=_make_dual_result(should_reply=False)
            ),
            silent_process=_blocking_silent,
            batcher=batcher_silent,
        )
    )
    anchor = ("group:12345", 20001, 1_700_000_000.0, 401, 88)
    task_silent = asyncio.create_task(
        coordinator_silent._execute_auto_reply(
            {
                "group_id": 12345,
                "sender_id": 20001,
                "full_question": "prompt",
                "current_batch_xml": "<message>hi</message>",
                "_message_batcher_bucket_anchor": anchor,
            }
        )
    )
    await silent_started.wait()
    task_silent.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task_silent
    batcher_silent.register_inflight.assert_called_once()
    batcher_silent.unregister_inflight.assert_called_once()
    ask_mock_silent.assert_not_awaited()
    assert coordinator_silent._get_bucket_extracted_memory(anchor) is None


@pytest.mark.asyncio
async def test_bucket_memory_tracks_partial_memo_destinations_and_keeps_cache_on_cancelled_send() -> (
    None
):
    from Undefined.services.message_batcher import BatchDispatchToken

    # 1. cognitive 入队成功但 summary 写入失败 -> 仅记录 cognitive_memos，不记录 summary_memos
    partial_silent = AsyncMock(
        return_value=SimpleNamespace(
            observations=["obs1"],
            memo="memo1",
            enqueued_job_id="job-1",
            summary_written=False,
        )
    )
    coordinator, _ask, _judge, _silent = _make_coordinator(
        reply_judge_enabled=True,
        judge_evaluate=AsyncMock(return_value=_make_dual_result(should_reply=False)),
        silent_process=partial_silent,
    )
    anchor = ("group:12345", 20001, 1_700_000_000.0, 501, 99)
    await coordinator._execute_auto_reply(
        {
            "group_id": 12345,
            "sender_id": 20001,
            "full_question": "prompt",
            "current_batch_xml": "<message>hi</message>",
            "_message_batcher_bucket_anchor": anchor,
        }
    )
    snapshot = coordinator._get_bucket_extracted_memory(anchor)
    assert snapshot is not None
    assert snapshot["observations"] == ["obs1"]
    assert snapshot["cognitive_memos"] == ["memo1"]
    assert snapshot["summary_memos"] == []

    # 2. allow_cancel_after_send=True 场景：已发送但 token 被取消 -> 不清空同桶缓存
    token = BatchDispatchToken(scope="group:12345", sender_id=20001, batch_id=7)

    async def _send_then_cancel(*_args: Any, **_kwargs: Any) -> None:
        from Undefined.context import RequestContext

        req_ctx = RequestContext.current()
        if req_ctx is not None:
            req_ctx.set_resource("message_sent_this_turn", True)
        token.cancel()

    coordinator.reply_judge_service.evaluate = AsyncMock(
        return_value=_make_dual_result(should_reply=True)
    )
    coordinator.ai.ask = _send_then_cancel
    await coordinator._execute_auto_reply(
        {
            "group_id": 12345,
            "sender_id": 20001,
            "full_question": "prompt2",
            "current_batch_xml": "<message>hi2</message>",
            "_message_batcher_bucket_anchor": anchor,
            "_message_batcher_token": token,
        }
    )
    assert coordinator._get_bucket_extracted_memory(anchor) is not None


@pytest.mark.asyncio
async def test_end_tool_normalizes_spelling_and_dedups_before_unsent_guard() -> None:
    from Undefined.skills.tools.end import handler as end_handler

    cognitive_service = SimpleNamespace(enqueue_job=AsyncMock(return_value="job-end"))
    storage = SimpleNamespace(append_summary=AsyncMock())
    context: dict[str, Any] = {
        "request_id": "req-end-dedup",
        "cognitive_service": cognitive_service,
        "end_summary_storage": storage,
        "end_summaries": [],
        "message_sent_this_turn": False,
        "bucket_extracted_memory": {
            "observations": ["Unfined 支持热重载"],
            "memos": ["已记录 Unfined 行为"],
        },
    }
    # 未发送消息且 force=False，但填写的 memo 与已提取备忘完全重复 -> 应先去重清空，直接结束而不拒绝
    result = await end_handler.execute(
        {
            "observations": ["Undefined 支持热重载"],
            "memo": "已记录 Undefined 行为",
            "force": False,
        },
        context,
    )
    assert result == "对话已结束"
    cognitive_service.enqueue_job.assert_not_awaited()
    assert context["end_summaries"] == []


@pytest.mark.asyncio
async def test_silent_memory_cancel_after_cognitive_enqueue_records_immediately_for_replay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from Undefined.services.silent_memory import SilentMemoryService

    monkeypatch.setattr(
        coordinator_group_module,
        "collect_context_resources",
        lambda _vars: {},
    )
    summary_started = asyncio.Event()
    release_summary = asyncio.Event()
    enqueue_calls: list[dict[str, Any]] = []
    summary_calls: list[str] = []

    async def _fake_enqueue(**kwargs: Any) -> str:
        enqueue_calls.append(kwargs)
        return "job-1"

    async def _fake_append_summary(memo: str, location: Any = None) -> Any:
        _ = location
        summary_calls.append(memo)
        if len(summary_calls) == 1:
            summary_started.set()
            await release_summary.wait()
        return {"summary": memo, "timestamp": "2026-12-22 21:00:00"}

    async def _fake_request(**_kwargs: Any) -> dict[str, Any]:
        return {
            "choices": [
                {
                    "message": {
                        "tool_calls": [
                            {
                                "id": "call-1",
                                "type": "function",
                                "function": {
                                    "name": "submit_silent_memory",
                                    "arguments": '{"observations":["QQ号20001（张三）喜欢 Rust"],"memo":"张三聊了 Rust"}',
                                },
                            }
                        ]
                    }
                }
            ]
        }

    cfg = SimpleNamespace(
        bot_qq=123456,
        ai_request_max_retries=0,
        reply_judge=SimpleNamespace(
            enabled=True,
            silent_memory_timeout_seconds=10.0,
            silent_memory_max_tool_iterations=0,
            recent_messages_limit=5,
        ),
        silent_memory_model=SimpleNamespace(
            model_name="sm-model",
            api_url="https://api.example.com/v1",
            api_key="sk-test",
            max_tokens=1024,
            api_mode="openai.chat_completions",
            thinking_enabled=False,
        ),
        agent_model=None,
        reply_judge_enabled=lambda: True,
    )
    real_silent = SilentMemoryService(
        lambda: cfg,
        SimpleNamespace(request=_fake_request),
    )
    coordinator, _ask, _judge, _silent = _make_coordinator(
        reply_judge_enabled=True,
        judge_evaluate=AsyncMock(return_value=_make_dual_result(should_reply=False)),
    )
    coordinator.silent_memory_service = real_silent
    coordinator.ai._cognitive_service = SimpleNamespace(
        enabled=True, enqueue_job=_fake_enqueue
    )
    coordinator.ai._end_summary_storage = SimpleNamespace(
        append_summary=_fake_append_summary
    )
    coordinator.ai._prompt_builder = SimpleNamespace(end_summaries=[])

    anchor = ("group:12345", 20001, 1_700_000_000.0, 601, 11)
    turn1 = asyncio.create_task(
        coordinator._execute_auto_reply(
            {
                "group_id": 12345,
                "sender_id": 20001,
                "full_question": "m1",
                "current_batch_xml": "<message>m1</message>",
                "batched_count": 1,
                "_message_batcher_bucket_anchor": anchor,
            }
        )
    )
    await summary_started.wait()
    # cognitive 已成功入队，但在 summary 写入期间被取消
    turn1.cancel()
    with pytest.raises(asyncio.CancelledError):
        await turn1

    # 第一轮取消后，cognitive 结果已立即写入桶缓存
    snap1 = coordinator._get_bucket_extracted_memory(anchor)
    assert snap1 is not None
    assert snap1["observations"] == ["QQ号20001（张三）喜欢 Rust"]
    assert snap1["cognitive_memos"] == ["张三聊了 Rust"]

    # 模拟第一轮在途 summary 写入随后落盘完成
    release_summary.set()
    await asyncio.sleep(0)

    # 第二轮合并重跑：等待在途写入收敛并精确去重，两路都不应重复写入
    await coordinator._execute_auto_reply(
        {
            "group_id": 12345,
            "sender_id": 20001,
            "full_question": "m1 m2",
            "current_batch_xml": "<message>m1</message><message>m2</message>",
            "batched_count": 2,
            "_message_batcher_bucket_anchor": anchor,
        }
    )
    assert len(enqueue_calls) == 1
    assert len(summary_calls) == 1


@pytest.mark.asyncio
async def test_silent_memory_cancel_mid_cognitive_write_awaits_and_dedups_on_replay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from Undefined.services.silent_memory import SilentMemoryService

    monkeypatch.setattr(
        coordinator_group_module,
        "collect_context_resources",
        lambda _vars: {},
    )
    enqueue_started = asyncio.Event()
    release_enqueue = asyncio.Event()
    enqueue_calls: list[dict[str, Any]] = []

    async def _slow_enqueue(**kwargs: Any) -> str:
        enqueue_calls.append(kwargs)
        enqueue_started.set()
        if len(enqueue_calls) == 1:
            await release_enqueue.wait()
        return f"job-{len(enqueue_calls)}"

    async def _fake_request(**_kwargs: Any) -> dict[str, Any]:
        return {
            "choices": [
                {
                    "message": {
                        "tool_calls": [
                            {
                                "id": "call-1",
                                "type": "function",
                                "function": {
                                    "name": "submit_silent_memory",
                                    "arguments": '{"observations":["QQ号20001（张三）下周出差"],"memo":""}',
                                },
                            }
                        ]
                    }
                }
            ]
        }

    cfg = SimpleNamespace(
        bot_qq=123456,
        ai_request_max_retries=0,
        reply_judge=SimpleNamespace(
            enabled=True,
            silent_memory_timeout_seconds=10.0,
            silent_memory_max_tool_iterations=0,
            recent_messages_limit=5,
        ),
        silent_memory_model=SimpleNamespace(
            model_name="sm-model",
            api_url="https://api.example.com/v1",
            api_key="sk-test",
            max_tokens=1024,
            api_mode="openai.chat_completions",
            thinking_enabled=False,
        ),
        agent_model=None,
        reply_judge_enabled=lambda: True,
    )
    real_silent = SilentMemoryService(
        lambda: cfg,
        SimpleNamespace(request=_fake_request),
    )
    coordinator, _ask, _judge, _silent = _make_coordinator(
        reply_judge_enabled=True,
        judge_evaluate=AsyncMock(return_value=_make_dual_result(should_reply=False)),
    )
    coordinator.silent_memory_service = real_silent
    coordinator.ai._cognitive_service = SimpleNamespace(
        enabled=True, enqueue_job=_slow_enqueue
    )
    coordinator.ai._end_summary_storage = None
    coordinator.ai._prompt_builder = SimpleNamespace(end_summaries=[])

    anchor = ("group:12345", 20001, 1_700_000_000.0, 701, 22)
    turn1 = asyncio.create_task(
        coordinator._execute_auto_reply(
            {
                "group_id": 12345,
                "sender_id": 20001,
                "full_question": "m1",
                "current_batch_xml": "<message>m1</message>",
                "batched_count": 1,
                "_message_batcher_bucket_anchor": anchor,
            }
        )
    )
    await enqueue_started.wait()
    turn1.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(turn1, timeout=1.0)

    # 启动第二轮，此时第一轮 enqueue 仍未完成
    turn2 = asyncio.create_task(
        coordinator._execute_auto_reply(
            {
                "group_id": 12345,
                "sender_id": 20001,
                "full_question": "m1 m2",
                "current_batch_xml": "<message>m1</message><message>m2</message>",
                "batched_count": 2,
                "_message_batcher_bucket_anchor": anchor,
            }
        )
    )
    await asyncio.sleep(0.02)
    release_enqueue.set()
    await asyncio.wait_for(turn2, timeout=2.0)

    # 第二轮应等待第一轮写入收敛后读取桶缓存，因此只入队 1 次
    assert len(enqueue_calls) == 1
    snap = coordinator._get_bucket_extracted_memory(anchor)
    assert snap is not None
    assert snap["observations"] == ["QQ号20001（张三）下周出差"]


@pytest.mark.asyncio
async def test_bucket_memory_dynamic_ttl_and_pending_timeout_readonly_merge() -> None:
    coordinator, _ask, _judge, _silent = _make_coordinator(reply_judge_enabled=True)
    coordinator.config.message_batcher = SimpleNamespace(
        window_seconds=700.0,
        max_window_seconds=0.0,
    )
    assert coordinator._get_bucket_memory_ttl_seconds() >= 760.0

    # 手动植入超过 600s 但未超过动态 TTL（760s）的记录，确认不会被过早淘汰
    import time

    anchor = ("group:12345", 20001, 1.0, 901, 33)
    store = coordinator._get_bucket_memory_store()
    store[anchor] = {
        "observations": ["long-window-obs"],
        "memos": [],
        "summary_memos": [],
        "cognitive_memos": [],
        "covered_message_count": 1,
        "updated_at": time.monotonic() - 650.0,
    }
    long_snap = coordinator._get_bucket_extracted_memory(anchor)
    assert long_snap is not None
    assert long_snap["observations"] == ["long-window-obs"]

    # 模拟超过等待超时仍在途的写入任务：只读快照应合并该在途观察，但不提前写入持久缓存
    release = asyncio.Event()

    async def _slow_write() -> str:
        await release.wait()
        return "job-slow"

    pending_task = asyncio.create_task(_slow_write())
    try:
        coordinator._track_bucket_write_task(
            anchor,
            pending_task,
            destination="cognitive",
            observations=["inflight-obs"],
            memo="inflight-memo",
        )
        await coordinator._await_pending_bucket_writes(anchor, timeout=0.02)
        merged_snap = coordinator._get_bucket_extracted_memory(anchor)
        assert merged_snap is not None
        assert "long-window-obs" in merged_snap["observations"]
        assert "inflight-obs" in merged_snap["observations"]
        assert "inflight-memo" in merged_snap["cognitive_memos"]
        # 底层持久化缓存未被污染
        assert "inflight-obs" not in store[anchor]["observations"]
    finally:
        release.set()
        await asyncio.gather(pending_task, return_exceptions=True)
