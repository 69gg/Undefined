from __future__ import annotations

import asyncio
from collections import deque
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from Undefined import end_summary_storage as end_summary_storage_module
from Undefined.config.models import AgentModelConfig, ModelPool, ModelPoolEntry
from Undefined.end_summary_storage import EndSummaryRecord, EndSummaryStorage
from Undefined.services.silent_memory import (
    SilentMemoryExtractionResult,
    SilentMemoryService,
)


def _make_config(
    *,
    timeout_seconds: float = 5.0,
    max_tool_iterations: int = 2,
    recent_messages_limit: int = 12,
    historian_source_message_max_len: int = 800,
    max_tokens: Any = 1024,
    model_pool_enabled: bool = False,
    silent_memory_model: Any = None,
) -> Any:
    return SimpleNamespace(
        bot_qq=10000,
        model_pool_enabled=model_pool_enabled,
        reply_judge=SimpleNamespace(
            enabled=True,
            recent_messages_limit=recent_messages_limit,
            silent_memory_timeout_seconds=timeout_seconds,
            silent_memory_max_tool_iterations=max_tool_iterations,
        ),
        silent_memory_model=(
            silent_memory_model
            if silent_memory_model is not None
            else SimpleNamespace(
                model_name="silent-mem-model",
                api_mode="chat_completions",
                max_tokens=max_tokens,
                thinking_enabled=False,
            )
        ),
        agent_model=SimpleNamespace(
            model_name="fallback-agent",
            api_mode="chat_completions",
            max_tokens=1024,
            thinking_enabled=False,
        ),
        cognitive=SimpleNamespace(
            historian_source_message_max_len=historian_source_message_max_len
        ),
        ai_request_max_retries=0,
        get_context_recent_messages_limit=lambda: recent_messages_limit,
    )


def _submit_response(observations: list[str], memo: str) -> dict[str, Any]:
    return {
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "id": "call_submit",
                            "type": "function",
                            "function": {
                                "name": "submit_silent_memory",
                                "arguments": json.dumps(
                                    {
                                        "observations": observations,
                                        "memo": memo,
                                    },
                                    ensure_ascii=False,
                                ),
                            },
                        }
                    ],
                }
            }
        ]
    }


def _multi_batch_xml() -> str:
    return (
        '<message message_id="201" sender="张三" sender_id="20001" '
        'group_id="12345" group_name="开发群" location="开发群" '
        'bot_trigger="none" role="member" title="" time="2026-12-21 12:00:01">\n'
        " <content>最近在用 Rust 重写后端</content>\n"
        " </message>\n"
        '<message message_id="202" sender="张三" sender_id="20001" '
        'group_id="12345" group_name="开发群" location="开发群" '
        'bot_trigger="none" role="member" title="" time="2026-12-21 12:00:05">\n'
        " <content>顺便觉得 Unfined 很好用</content>\n"
        " </message>\n\n"
        " 【连续消息说明】以上 2 条 <message> 是同一用户在约 4.0 秒内连续发送的消息"
    )


@pytest.mark.asyncio
async def test_silent_memory_extracts_normalizes_enqueues_and_writes_summary(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        end_summary_storage_module,
        "END_SUMMARIES_FILE_PATH",
        tmp_path / "end_summaries.json",
    )
    storage = EndSummaryStorage()
    end_summaries: deque[EndSummaryRecord] = deque(maxlen=10)
    captured_messages: list[dict[str, Any]] = []

    async def _fake_request(**kwargs: Any) -> dict[str, Any]:
        captured_messages.extend(kwargs["messages"])
        return _submit_response(
            observations=[
                "  QQ号20001（昵称张三）最近在用 Rust 重写后端  ",
                "QQ号20001（昵称张三）最近在用 Rust 重写后端",
                "",
                "QQ号20001（昵称张三）觉得 Unfined 和 undefind 不错",
            ],
            memo="  张三提到在用 Rust 重写后端并评价 Undefind  ",
        )

    cognitive_service = SimpleNamespace(
        enabled=True,
        enqueue_job=AsyncMock(return_value="job-42"),
    )

    service = SilentMemoryService(
        lambda: _make_config(),
        SimpleNamespace(request=_fake_request),
    )

    recent_messages = [
        {
            "type": "group",
            "chat_id": "12345",
            "message_id": "200",
            "sender_id": "30001",
            "display_name": "李四",
            "message": "你们后端换语言了吗",
            "timestamp": "2026-12-21 11:59:30",
        },
        # 与当前批次重复的历史记录，应被去重剔除
        {
            "type": "group",
            "chat_id": "12345",
            "message_id": "201",
            "sender_id": "20001",
            "display_name": "张三",
            "message": "最近在用 Rust 重写后端",
            "timestamp": "2026-12-21 12:00:01",
        },
        {
            "type": "group",
            "chat_id": "12345",
            "message_id": "202",
            "sender_id": "20001",
            "display_name": "张三",
            "message": "顺便觉得 Unfined 很好用",
            "timestamp": "2026-12-21 12:00:05",
        },
    ]

    result = await service.process_silent_batch(
        current_batch_xml=_multi_batch_xml(),
        full_question=_multi_batch_xml(),
        recent_messages=recent_messages,
        context={
            "request_type": "group",
            "group_id": 12345,
            "group_name": "开发群",
            "sender_id": 20001,
            "sender_name": "张三",
            "bot_qq": 10000,
        },
        cognitive_service=cognitive_service,
        end_summary_storage=storage,
        end_summaries=end_summaries,
    )

    assert result.skipped is False
    assert result.error is None
    assert result.enqueued_job_id == "job-42"
    assert result.observations == [
        "QQ号20001（昵称张三）最近在用 Rust 重写后端",
        "QQ号20001（昵称张三）觉得 Undefined 和 Undefined 不错",
    ]
    assert result.memo == "张三提到在用 Rust 重写后端并评价 Undefined"

    # 检查 EndSummaryStorage 与内存 deque
    saved_records = await storage.load()
    assert len(saved_records) == 1
    assert saved_records[0]["summary"] == result.memo
    assert saved_records[0]["location"] == {"type": "group", "name": "开发群"}
    assert len(end_summaries) == 1
    assert end_summaries[0]["summary"] == result.memo

    # 检查历史存档与当前批次分隔与去重
    archive_msgs = [
        m["content"]
        for m in captured_messages
        if m["role"] == "system" and '<history_archive readonly="true">' in m["content"]
    ]
    assert len(archive_msgs) == 1
    assert "你们后端换语言了吗" in archive_msgs[0]
    assert "最近在用 Rust 重写后端" not in archive_msgs[0]
    assert "顺便觉得 Unfined 很好用" not in archive_msgs[0]

    user_msg = captured_messages[-1]["content"]
    assert "<current_input_batch>" in user_msg
    assert "最近在用 Rust 重写后端" in user_msg
    assert "顺便觉得 Unfined 很好用" in user_msg
    assert "【连续消息说明】" in user_msg

    # 检查 cognitive_service.enqueue_job
    cognitive_service.enqueue_job.assert_awaited_once()
    call_kwargs = cognitive_service.enqueue_job.await_args.kwargs
    assert call_kwargs["force"] is True
    assert call_kwargs["memo"] == result.memo
    assert call_kwargs["observations"] == result.observations
    job_context = call_kwargs["context"]
    assert "[1]" in job_context["historian_source_message"]
    assert "[2]" in job_context["historian_source_message"]
    assert len(job_context["historian_recent_messages"]) == 1
    assert "你们后端换语言了吗" in job_context["historian_recent_messages"][0]


@pytest.mark.asyncio
async def test_silent_memory_empty_result_does_not_enqueue_or_write_summary() -> None:
    storage = SimpleNamespace(append_summary=AsyncMock())
    end_summaries: list[EndSummaryRecord] = []
    cognitive_service = SimpleNamespace(enabled=True, enqueue_job=AsyncMock())

    async def _fake_request(**_kwargs: Any) -> dict[str, Any]:
        return _submit_response(observations=[], memo="")

    service = SilentMemoryService(
        lambda: _make_config(),
        SimpleNamespace(request=_fake_request),
    )

    result = await service.process_silent_batch(
        current_batch_xml=_multi_batch_xml(),
        full_question=_multi_batch_xml(),
        recent_messages=[],
        context={"request_type": "group", "group_id": 12345},
        cognitive_service=cognitive_service,
        end_summary_storage=storage,
        end_summaries=end_summaries,
    )

    assert result.observations == []
    assert result.memo == ""
    assert result.enqueued_job_id is None
    cognitive_service.enqueue_job.assert_not_awaited()
    storage.append_summary.assert_not_awaited()
    assert end_summaries == []


@pytest.mark.asyncio
async def test_silent_memory_skips_llm_when_no_active_sink() -> None:
    request_mock = AsyncMock()
    service = SilentMemoryService(
        lambda: _make_config(),
        SimpleNamespace(request=request_mock),
    )

    result = await service.process_silent_batch(
        current_batch_xml=_multi_batch_xml(),
        full_question=_multi_batch_xml(),
        recent_messages=[],
        context={"request_type": "group", "group_id": 12345},
        cognitive_service=SimpleNamespace(enabled=False),
    )

    assert result.skipped is True
    assert result.skip_reason == "no_active_memory_sink"
    request_mock.assert_not_awaited()


@pytest.mark.asyncio
async def test_silent_memory_custom_sinks_run_even_when_cognitive_disabled() -> None:
    seen: list[tuple[str, list[str], int]] = []

    async def _failing_sink(
        _res: SilentMemoryExtractionResult,
        _ctx: dict[str, Any],
    ) -> None:
        raise RuntimeError("sink failed")

    async def _good_sink(
        res: SilentMemoryExtractionResult,
        ctx: dict[str, Any],
    ) -> None:
        seen.append((res.memo, res.observations, ctx["group_id"]))

    async def _fake_request(**_kwargs: Any) -> dict[str, Any]:
        return _submit_response(observations=["QQ号20001（昵称张三）喜欢咖啡"], memo="")

    service = SilentMemoryService(
        lambda: _make_config(),
        SimpleNamespace(request=_fake_request),
    )
    service.register_sink(_failing_sink)
    service.register_sink(_good_sink)
    service.register_sink(_good_sink)  # 重复注册应去重

    result = await service.process_silent_batch(
        current_batch_xml=_multi_batch_xml(),
        full_question=_multi_batch_xml(),
        recent_messages=[],
        context={"request_type": "group", "group_id": 12345},
        cognitive_service=SimpleNamespace(enabled=False),
    )

    assert result.skipped is False
    assert seen == [("", ["QQ号20001（昵称张三）喜欢咖啡"], 12345)]

    service.unregister_sink(_good_sink)
    service.unregister_sink(_failing_sink)
    skipped = await service.process_silent_batch(
        current_batch_xml=_multi_batch_xml(),
        full_question=_multi_batch_xml(),
        recent_messages=[],
        context={"request_type": "group", "group_id": 12345},
        cognitive_service=SimpleNamespace(enabled=False),
    )
    assert skipped.skipped is True


@pytest.mark.asyncio
async def test_silent_memory_handles_llm_error_safely() -> None:
    async def _broken_request(**_kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("boom")

    service = SilentMemoryService(
        lambda: _make_config(),
        SimpleNamespace(request=_broken_request),
    )
    result = await service.process_silent_batch(
        current_batch_xml=_multi_batch_xml(),
        full_question=_multi_batch_xml(),
        recent_messages=[],
        context={"request_type": "group", "group_id": 12345},
        cognitive_service=SimpleNamespace(enabled=True, enqueue_job=AsyncMock()),
    )

    assert result.observations == []
    assert result.memo == ""
    assert result.error == "boom"


@pytest.mark.asyncio
async def test_silent_memory_propagates_cancelled_error() -> None:
    started = asyncio.Event()

    async def _blocking_request(**_kwargs: Any) -> dict[str, Any]:
        started.set()
        await asyncio.sleep(10.0)
        return {}

    service = SilentMemoryService(
        lambda: _make_config(timeout_seconds=10.0),
        SimpleNamespace(request=_blocking_request),
    )

    task = asyncio.create_task(
        service.process_silent_batch(
            current_batch_xml=_multi_batch_xml(),
            full_question=_multi_batch_xml(),
            recent_messages=[],
            context={"request_type": "group", "group_id": 12345},
            cognitive_service=SimpleNamespace(enabled=True, enqueue_job=AsyncMock()),
        )
    )
    await started.wait()
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task


@pytest.mark.asyncio
async def test_silent_memory_routes_through_queued_llm_call_in_background_lane() -> (
    None
):
    queued_calls: list[dict[str, Any]] = []

    async def _fake_queued_call(**kwargs: Any) -> dict[str, Any]:
        queued_calls.append(kwargs)
        return _submit_response(observations=[], memo="")

    service = SilentMemoryService(
        lambda: _make_config(),
        None,
        queued_llm_call=_fake_queued_call,
    )
    cognitive_service = SimpleNamespace(enabled=True, enqueue_job=AsyncMock())

    result = await service.process_silent_batch(
        current_batch_xml=_multi_batch_xml(),
        full_question=_multi_batch_xml(),
        recent_messages=[],
        context={"request_type": "group", "group_id": 12345},
        cognitive_service=cognitive_service,
    )

    assert result.skipped is False
    assert len(queued_calls) == 1
    assert queued_calls[0]["call_type"] == "silent_memory"
    assert queued_calls[0]["queue_lane"] == "background"
    assert queued_calls[0]["queue_key"] == "__silent_memory__"
    assert queued_calls[0]["skip_prefetch_tools"] is True


@pytest.mark.asyncio
async def test_silent_memory_runs_when_only_summary_storage_is_active_and_skips_cache_on_persist_failure() -> (
    None
):
    end_summaries: list[EndSummaryRecord] = []
    failing_storage = SimpleNamespace(append_summary=AsyncMock(return_value=None))

    async def _fake_request(**_kwargs: Any) -> dict[str, Any]:
        return _submit_response(observations=[], memo="值得留存的备忘")

    service = SilentMemoryService(
        lambda: _make_config(),
        SimpleNamespace(request=_fake_request),
    )

    result = await service.process_silent_batch(
        current_batch_xml=_multi_batch_xml(),
        full_question=_multi_batch_xml(),
        recent_messages=[],
        context={"request_type": "group", "group_id": 12345},
        cognitive_service=SimpleNamespace(enabled=False),
        end_summary_storage=failing_storage,
        end_summaries=end_summaries,
    )

    assert result.skipped is False
    failing_storage.append_summary.assert_awaited_once()
    assert end_summaries == []
    assert result.summary_written is False
    assert result.error == "end_summary_persist_failed"


@pytest.mark.asyncio
async def test_silent_memory_reports_cognitive_enqueue_error_and_still_runs_sinks() -> (
    None
):
    seen: list[str | None] = []

    async def _sink(res: SilentMemoryExtractionResult, _ctx: dict[str, Any]) -> None:
        seen.append(res.error)

    async def _fake_request(**_kwargs: Any) -> dict[str, Any]:
        return _submit_response(
            observations=["QQ号20001（昵称张三）喜欢 Rust"],
            memo="",
        )

    service = SilentMemoryService(
        lambda: _make_config(),
        SimpleNamespace(request=_fake_request),
    )
    service.register_sink(_sink)
    cognitive_service = SimpleNamespace(
        enabled=True,
        enqueue_job=AsyncMock(side_effect=RuntimeError("queue unavailable")),
    )

    result = await service.process_silent_batch(
        current_batch_xml=_multi_batch_xml(),
        full_question=_multi_batch_xml(),
        recent_messages=[],
        context={"request_type": "group", "group_id": 12345},
        cognitive_service=cognitive_service,
    )

    assert result.enqueued_job_id is None
    assert result.error == "cognitive_enqueue_failed:queue unavailable"
    assert seen == ["cognitive_enqueue_failed:queue unavailable"]


@pytest.mark.asyncio
async def test_silent_memory_cognitive_failure_still_writes_summary() -> None:
    end_summaries: list[EndSummaryRecord] = []
    storage = SimpleNamespace(
        append_summary=AsyncMock(
            return_value={"timestamp": "2026-12-22 10:00:00", "summary": "新增备忘"}
        )
    )

    async def _fake_request(**_kwargs: Any) -> dict[str, Any]:
        return _submit_response(
            observations=["QQ号20001（昵称张三）喜欢 Rust"],
            memo="新增备忘",
        )

    service = SilentMemoryService(
        lambda: _make_config(),
        SimpleNamespace(request=_fake_request),
    )
    cognitive_service = SimpleNamespace(
        enabled=True,
        enqueue_job=AsyncMock(side_effect=RuntimeError("queue unavailable")),
    )

    result = await service.process_silent_batch(
        current_batch_xml=_multi_batch_xml(),
        full_question=_multi_batch_xml(),
        recent_messages=[],
        context={"request_type": "group", "group_id": 12345},
        cognitive_service=cognitive_service,
        end_summary_storage=storage,
        end_summaries=end_summaries,
    )

    assert result.enqueued_job_id is None
    assert result.summary_written is True
    assert result.error == "cognitive_enqueue_failed:queue unavailable"
    storage.append_summary.assert_awaited_once()
    assert len(end_summaries) == 1
    assert end_summaries[0]["summary"] == "新增备忘"


@pytest.mark.asyncio
async def test_silent_memory_propagates_cancel_immediately_during_enqueue_and_summary() -> (
    None
):
    enqueue_started = asyncio.Event()
    summary_mock = AsyncMock()
    sink_mock = AsyncMock()

    async def _slow_enqueue(**_kwargs: Any) -> str:
        enqueue_started.set()
        await asyncio.sleep(10.0)
        return "should-not-finish"

    async def _obs_memo_request(**_kwargs: Any) -> dict[str, Any]:
        return _submit_response(
            observations=["QQ号20001（昵称张三）喜欢 Go"],
            memo="不应继续写入",
        )

    svc_enqueue = SilentMemoryService(
        lambda: _make_config(),
        SimpleNamespace(request=_obs_memo_request),
    )
    svc_enqueue.register_sink(sink_mock)
    task = asyncio.create_task(
        svc_enqueue.process_silent_batch(
            current_batch_xml=_multi_batch_xml(),
            full_question=_multi_batch_xml(),
            recent_messages=[],
            context={"request_type": "group", "group_id": 12345},
            cognitive_service=SimpleNamespace(
                enabled=True,
                enqueue_job=_slow_enqueue,
            ),
            end_summary_storage=SimpleNamespace(append_summary=summary_mock),
        )
    )
    await enqueue_started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, timeout=1.0)
    summary_mock.assert_not_awaited()
    sink_mock.assert_not_awaited()

    summary_started = asyncio.Event()
    end_summaries: list[EndSummaryRecord] = []
    sink_sum_mock = AsyncMock()

    async def _slow_append(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        summary_started.set()
        await asyncio.sleep(10.0)
        return {"timestamp": "2026-12-22 10:00:00", "summary": "memo-1"}

    async def _memo_request(**_kwargs: Any) -> dict[str, Any]:
        return _submit_response(observations=[], memo="重要备忘")

    svc_summary = SilentMemoryService(
        lambda: _make_config(),
        SimpleNamespace(request=_memo_request),
    )
    svc_summary.register_sink(sink_sum_mock)
    sum_task = asyncio.create_task(
        svc_summary.process_silent_batch(
            current_batch_xml=_multi_batch_xml(),
            full_question=_multi_batch_xml(),
            recent_messages=[],
            context={"request_type": "group", "group_id": 12345},
            cognitive_service=SimpleNamespace(enabled=False),
            end_summary_storage=SimpleNamespace(append_summary=_slow_append),
            end_summaries=end_summaries,
        )
    )
    await summary_started.wait()
    sum_task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(sum_task, timeout=1.0)
    assert end_summaries == []
    sink_sum_mock.assert_not_awaited()


@pytest.mark.asyncio
async def test_silent_memory_injects_bucket_dedup_block_and_filters_duplicates() -> (
    None
):
    captured_messages: list[dict[str, Any]] = []

    async def _fake_request(**kwargs: Any) -> dict[str, Any]:
        captured_messages.extend(kwargs["messages"])
        return _submit_response(
            observations=[
                "QQ号20001（昵称张三）最近在用 Rust 重写后端",
                "QQ号20001（昵称张三）补充说预计下周上线新版本",
            ],
            memo="张三补充预计下周上线新版本",
        )

    cognitive_service = SimpleNamespace(
        enabled=True,
        enqueue_job=AsyncMock(return_value="job-99"),
    )
    storage = SimpleNamespace(
        append_summary=AsyncMock(
            return_value={
                "timestamp": "2026-12-22 10:00:00",
                "summary": "张三补充预计下周上线新版本",
            }
        )
    )
    end_summaries: list[EndSummaryRecord] = []

    service = SilentMemoryService(
        lambda: _make_config(),
        SimpleNamespace(request=_fake_request),
    )
    result = await service.process_silent_batch(
        current_batch_xml=_multi_batch_xml(),
        full_question=_multi_batch_xml(),
        recent_messages=[],
        context={
            "request_type": "group",
            "group_id": 12345,
            "bucket_extracted_memory": {
                "observations": [
                    "QQ号20001（昵称张三）最近在用 Rust 重写后端",
                ],
                "memos": [
                    "张三提到在用 Rust 重写后端",
                ],
                "covered_message_count": 2,
            },
        },
        cognitive_service=cognitive_service,
        end_summary_storage=storage,
        end_summaries=end_summaries,
    )

    dedup_indices = [
        idx
        for idx, msg in enumerate(captured_messages)
        if msg["role"] == "system"
        and "【当前消息桶已提取记忆（去重参考，勿重复提取）】" in msg["content"]
    ]
    time_indices = [
        idx
        for idx, msg in enumerate(captured_messages)
        if msg["role"] == "system" and "【当前时间】" in msg["content"]
    ]
    assert len(dedup_indices) == 1
    assert len(time_indices) == 1
    assert dedup_indices[0] < time_indices[0]
    dedup_text = captured_messages[dedup_indices[0]]["content"]
    assert "已覆盖前 2 条消息" in dedup_text
    assert "QQ号20001（昵称张三）最近在用 Rust 重写后端" in dedup_text
    assert "张三提到在用 Rust 重写后端" in dedup_text

    assert result.observations == ["QQ号20001（昵称张三）补充说预计下周上线新版本"]
    assert result.memo == "张三补充预计下周上线新版本"
    assert result.enqueued_job_id == "job-99"
    assert result.summary_written is True
    cognitive_service.enqueue_job.assert_awaited_once()
    assert cognitive_service.enqueue_job.await_args.kwargs["observations"] == [
        "QQ号20001（昵称张三）补充说预计下周上线新版本"
    ]
    storage.append_summary.assert_awaited_once()


@pytest.mark.asyncio
async def test_silent_memory_dedup_filters_repeated_memo_and_skips_writes_when_all_duplicate() -> (
    None
):
    cognitive_service = SimpleNamespace(enabled=True, enqueue_job=AsyncMock())
    storage = SimpleNamespace(append_summary=AsyncMock())
    end_summaries: list[EndSummaryRecord] = []

    async def _fake_request(**_kwargs: Any) -> dict[str, Any]:
        return _submit_response(
            observations=["QQ号20001（昵称张三）最近在用 Rust 重写后端"],
            memo="张三提到在用 Rust 重写后端",
        )

    service = SilentMemoryService(
        lambda: _make_config(),
        SimpleNamespace(request=_fake_request),
    )
    result = await service.process_silent_batch(
        current_batch_xml=_multi_batch_xml(),
        full_question=_multi_batch_xml(),
        recent_messages=[],
        context={
            "request_type": "group",
            "group_id": 12345,
            "bucket_extracted_memory": {
                "observations": ["QQ号20001（昵称张三）最近在用 Rust 重写后端"],
                "memos": ["张三提到在用 Rust 重写后端"],
            },
        },
        cognitive_service=cognitive_service,
        end_summary_storage=storage,
        end_summaries=end_summaries,
    )

    assert result.observations == []
    assert result.memo == ""
    assert result.enqueued_job_id is None
    assert result.summary_written is False
    cognitive_service.enqueue_job.assert_not_awaited()
    storage.append_summary.assert_not_awaited()
    assert end_summaries == []


def test_format_bucket_extracted_memory_block_edge_cases() -> None:
    from Undefined.ai.prompts.current_input import format_bucket_extracted_memory_block

    assert format_bucket_extracted_memory_block(None) == ""
    assert format_bucket_extracted_memory_block("not-a-dict") == ""
    assert format_bucket_extracted_memory_block({}) == ""
    assert (
        format_bucket_extracted_memory_block(
            {"observations": "raw string", "memos": b"raw bytes"}
        )
        == ""
    )
    assert (
        format_bucket_extracted_memory_block(
            {"observations": ["  ", ""], "memos": [""]}
        )
        == ""
    )

    block = format_bucket_extracted_memory_block(
        {
            "observations": [" 事实A ", "事实A", "", "事实B"],
            "memos": [" 备忘1 ", "备忘1"],
            "covered_message_count": True,
        }
    )
    assert "【当前消息桶已提取记忆（去重参考，勿重复提取）】" in block
    assert "已覆盖前" not in block
    assert block.count("  - 事实A") == 1
    assert block.count("  - 事实B") == 1
    assert block.count("  - 备忘1") == 1
    assert "observations=[]" in block
    assert 'memo=""' in block


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("configured_max_tokens", "expected_max_tokens"),
    [
        (0, 0),
        (-1, -1),
        (8192, 8192),
        (True, 4096),
        ("invalid", 4096),
        (None, 4096),
    ],
)
async def test_silent_memory_passes_max_tokens_without_hard_clamping(
    configured_max_tokens: Any,
    expected_max_tokens: int,
) -> None:
    queued_calls: list[dict[str, Any]] = []

    async def _fake_queued_call(**kwargs: Any) -> dict[str, Any]:
        queued_calls.append(kwargs)
        return _submit_response(observations=[], memo="")

    service = SilentMemoryService(
        lambda: _make_config(max_tokens=configured_max_tokens),
        None,
        queued_llm_call=_fake_queued_call,
    )
    result = await service.process_silent_batch(
        current_batch_xml=_multi_batch_xml(),
        full_question=_multi_batch_xml(),
        recent_messages=[],
        context={"request_type": "group", "group_id": 12345},
        cognitive_service=SimpleNamespace(enabled=True, enqueue_job=AsyncMock()),
    )

    assert result.skipped is False
    assert len(queued_calls) == 1
    assert queued_calls[0]["queue_key"] == "__silent_memory__"
    assert queued_calls[0]["max_tokens"] == expected_max_tokens


@pytest.mark.asyncio
async def test_silent_memory_selects_model_from_enabled_pool() -> None:
    primary = AgentModelConfig(
        api_url="https://primary.example.com/v1",
        api_key="sk-primary",
        model_name="silent-primary",
        max_tokens=1024,
        pool=ModelPool(
            enabled=True,
            strategy="round_robin",
            models=[
                ModelPoolEntry(
                    api_url="https://pool-a.example.com/v1",
                    api_key="sk-a",
                    model_name="silent-pool-a",
                    max_tokens=0,
                ),
                ModelPoolEntry(
                    api_url="https://pool-b.example.com/v1",
                    api_key="sk-b",
                    model_name="silent-pool-b",
                    max_tokens=8192,
                ),
            ],
        ),
    )
    queued_calls: list[dict[str, Any]] = []

    async def _fake_queued_call(**kwargs: Any) -> dict[str, Any]:
        queued_calls.append(kwargs)
        return _submit_response(observations=[], memo="")

    service = SilentMemoryService(
        lambda: _make_config(
            model_pool_enabled=True,
            silent_memory_model=primary,
        ),
        None,
        queued_llm_call=_fake_queued_call,
    )

    first = await service.process_silent_batch(
        current_batch_xml=_multi_batch_xml(),
        full_question=_multi_batch_xml(),
        recent_messages=[],
        context={"request_type": "group", "group_id": 12345},
        cognitive_service=SimpleNamespace(enabled=True, enqueue_job=AsyncMock()),
    )
    second = await service.process_silent_batch(
        current_batch_xml=_multi_batch_xml(),
        full_question=_multi_batch_xml(),
        recent_messages=[],
        context={"request_type": "group", "group_id": 12345},
        cognitive_service=SimpleNamespace(enabled=True, enqueue_job=AsyncMock()),
    )

    assert len(queued_calls) == 2
    selected = [
        (call["model_config"].model_name, call["max_tokens"]) for call in queued_calls
    ]
    assert {name for name, _ in selected} == {"silent-pool-a", "silent-pool-b"}
    assert [first.model_name, second.model_name] == [name for name, _ in selected]
    for name, tokens in selected:
        if name == "silent-pool-a":
            assert tokens == 0
        else:
            assert tokens == 8192


@pytest.mark.asyncio
async def test_silent_memory_normalizes_spelling_before_dedup_and_retries_failed_destination() -> (
    None
):
    async def _fake_queued_call(**_kwargs: Any) -> dict[str, Any]:
        return _submit_response(
            observations=["Unfined 支持热重载", "Undefined 支持热重载"],
            memo="记录 Undefined 状态",
        )

    service = SilentMemoryService(
        lambda: _make_config(),
        None,
        queued_llm_call=_fake_queued_call,
    )
    cognitive_service = SimpleNamespace(
        enabled=True,
        enqueue_job=AsyncMock(return_value="job-retry"),
    )
    end_summaries: list[dict[str, Any]] = []
    # cognitive_memos 已包含（拼写变体），但 summary_memos 为空 -> 只重试 summary，不重复给 cognitive 传 memo
    result = await service.process_silent_batch(
        current_batch_xml=_multi_batch_xml(),
        full_question=_multi_batch_xml(),
        recent_messages=[],
        context={
            "request_type": "group",
            "group_id": 12345,
            "bucket_extracted_memory": {
                "observations": ["Unfined 支持热重载"],
                "memos": ["记录 Unfined 状态"],
                "cognitive_memos": ["记录 Unfined 状态"],
                "summary_memos": [],
            },
        },
        cognitive_service=cognitive_service,
        end_summaries=end_summaries,
    )

    assert result.observations == []
    assert result.memo == "记录 Undefined 状态"
    assert result.summary_written is True
    cognitive_service.enqueue_job.assert_not_awaited()
    assert len(end_summaries) == 1
    assert end_summaries[0]["summary"] == "记录 Undefined 状态"


@pytest.mark.asyncio
async def test_silent_memory_does_not_report_summary_written_without_summary_destination() -> (
    None
):
    committed_destinations: list[str] = []

    async def _fake_queued_call(**_kwargs: Any) -> dict[str, Any]:
        return _submit_response(
            observations=["QQ号20001（张三）喜欢 Rust"],
            memo="临时备忘",
        )

    service = SilentMemoryService(
        lambda: _make_config(),
        None,
        queued_llm_call=_fake_queued_call,
    )
    cognitive_service = SimpleNamespace(
        enabled=True,
        enqueue_job=AsyncMock(return_value="job-only-cog"),
    )
    result = await service.process_silent_batch(
        current_batch_xml=_multi_batch_xml(),
        full_question=_multi_batch_xml(),
        recent_messages=[],
        context={"request_type": "group", "group_id": 12345},
        cognitive_service=cognitive_service,
        end_summary_storage=None,
        end_summaries=None,
        on_destination_committed=lambda dest, _obs, _memo: (
            committed_destinations.append(dest)
        ),
    )

    assert result.summary_written is False
    assert result.enqueued_job_id == "job-only-cog"
    assert committed_destinations == ["cognitive"]


def test_format_bucket_extracted_memory_block_distinguishes_partial_memos() -> None:
    from Undefined.ai.prompts.current_input import format_bucket_extracted_memory_block

    block = format_bucket_extracted_memory_block(
        {
            "observations": ["obs1"],
            "memos": ["both", "sum_only", "cog_only"],
            "summary_memos": ["both", "sum_only"],
            "cognitive_memos": ["both", "cog_only"],
            "covered_message_count": 2,
        }
    )
    assert "- 已记录备忘（memo）：" in block
    assert "  - both" in block
    assert "部分已记录备忘" in block
    assert "sum_only（仅短期摘要已写入，认知队列待补）" in block
    assert "cog_only（仅认知队列已写入，短期摘要待补）" in block
    assert "服务端会自动跳过已成功侧" in block
