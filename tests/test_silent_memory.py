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
async def test_silent_memory_marks_committed_only_when_persisted() -> None:
    from Undefined.context import RequestContext

    async def _enqueue_request(**_kwargs: Any) -> dict[str, Any]:
        return _submit_response(
            observations=["QQ号20001（昵称张三）喜欢 Rust"],
            memo="",
        )

    async def _empty_request(**_kwargs: Any) -> dict[str, Any]:
        return _submit_response(observations=[], memo="")

    svc_commit = SilentMemoryService(
        lambda: _make_config(),
        SimpleNamespace(request=_enqueue_request),
    )
    async with RequestContext(
        request_type="group", group_id=12345, sender_id=20001
    ) as ctx:
        ctx_dict: dict[str, Any] = {"request_type": "group", "group_id": 12345}
        result = await svc_commit.process_silent_batch(
            current_batch_xml=_multi_batch_xml(),
            full_question=_multi_batch_xml(),
            recent_messages=[],
            context=ctx_dict,
            cognitive_service=SimpleNamespace(
                enabled=True,
                enqueue_job=AsyncMock(return_value="job-42"),
            ),
        )
        assert result.enqueued_job_id == "job-42"
        assert ctx_dict.get("silent_memory_committed") is True
        assert ctx.get_resource("silent_memory_committed") is True

    svc_empty = SilentMemoryService(
        lambda: _make_config(),
        SimpleNamespace(request=_empty_request),
    )
    async with RequestContext(
        request_type="group", group_id=12345, sender_id=20001
    ) as ctx_empty:
        empty_dict: dict[str, Any] = {"request_type": "group", "group_id": 12345}
        await svc_empty.process_silent_batch(
            current_batch_xml=_multi_batch_xml(),
            full_question=_multi_batch_xml(),
            recent_messages=[],
            context=empty_dict,
            cognitive_service=SimpleNamespace(enabled=True, enqueue_job=AsyncMock()),
        )
        assert not empty_dict.get("silent_memory_committed")
        assert not ctx_empty.get_resource("silent_memory_committed")


@pytest.mark.asyncio
async def test_silent_memory_cancelling_during_write_still_marks_committed() -> None:
    from Undefined.context import RequestContext

    enqueue_started = asyncio.Event()
    summary_started = asyncio.Event()

    async def _slow_enqueue(**_kwargs: Any) -> str:
        enqueue_started.set()
        await asyncio.sleep(0.05)
        return "job-cancel-1"

    async def _obs_request(**_kwargs: Any) -> dict[str, Any]:
        return _submit_response(observations=["QQ号20001（昵称张三）喜欢 Go"], memo="")

    svc_enqueue = SilentMemoryService(
        lambda: _make_config(),
        SimpleNamespace(request=_obs_request),
    )
    async with RequestContext(
        request_type="group", group_id=12345, sender_id=20001
    ) as ctx:
        ctx_dict: dict[str, Any] = {"request_type": "group", "group_id": 12345}
        task = asyncio.create_task(
            svc_enqueue.process_silent_batch(
                current_batch_xml=_multi_batch_xml(),
                full_question=_multi_batch_xml(),
                recent_messages=[],
                context=ctx_dict,
                cognitive_service=SimpleNamespace(
                    enabled=True,
                    enqueue_job=_slow_enqueue,
                ),
            )
        )
        await enqueue_started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert ctx_dict.get("silent_memory_committed") is True
        assert ctx.get_resource("silent_memory_committed") is True
        assert not ctx_dict.get("silent_memory_committing")
        assert not ctx.get_resource("silent_memory_committing")

    async def _slow_append(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        summary_started.set()
        await asyncio.sleep(0.05)
        return {"timestamp": "2026-12-22 10:00:00", "summary": "memo-1"}

    async def _memo_request(**_kwargs: Any) -> dict[str, Any]:
        return _submit_response(observations=[], memo="重要备忘")

    svc_summary = SilentMemoryService(
        lambda: _make_config(),
        SimpleNamespace(request=_memo_request),
    )
    async with RequestContext(
        request_type="group", group_id=12345, sender_id=20001
    ) as ctx_sum:
        sum_dict: dict[str, Any] = {"request_type": "group", "group_id": 12345}
        sum_task = asyncio.create_task(
            svc_summary.process_silent_batch(
                current_batch_xml=_multi_batch_xml(),
                full_question=_multi_batch_xml(),
                recent_messages=[],
                context=sum_dict,
                cognitive_service=SimpleNamespace(enabled=False),
                end_summary_storage=SimpleNamespace(
                    append_summary=_slow_append,
                    make_record=lambda s, t=None, location=None: {
                        "summary": s,
                        "timestamp": t or "now",
                    },
                ),
            )
        )
        await summary_started.wait()
        sum_task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await sum_task
        assert sum_dict.get("silent_memory_committed") is True
        assert ctx_sum.get_resource("silent_memory_committed") is True
        assert not sum_dict.get("silent_memory_committing")
        assert not ctx_sum.get_resource("silent_memory_committing")


@pytest.mark.asyncio
async def test_silent_memory_skips_write_when_batch_token_already_cancelled() -> None:
    from Undefined.context import RequestContext

    enqueue_mock = AsyncMock(return_value="should-not-write")

    async def _obs_request(**_kwargs: Any) -> dict[str, Any]:
        return _submit_response(
            observations=["QQ号20001（昵称张三）喜欢 Python"], memo=""
        )

    service = SilentMemoryService(
        lambda: _make_config(),
        SimpleNamespace(request=_obs_request),
    )
    async with RequestContext(
        request_type="group", group_id=12345, sender_id=20001
    ) as ctx:
        cancelled_token = SimpleNamespace(cancelled=True)
        ctx.set_resource("message_batcher_token", cancelled_token)
        with pytest.raises(asyncio.CancelledError):
            await service.process_silent_batch(
                current_batch_xml=_multi_batch_xml(),
                full_question=_multi_batch_xml(),
                recent_messages=[],
                context={"request_type": "group", "group_id": 12345},
                cognitive_service=SimpleNamespace(
                    enabled=True,
                    enqueue_job=enqueue_mock,
                ),
            )
        enqueue_mock.assert_not_awaited()
        assert not ctx.get_resource("silent_memory_committed")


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
async def test_silent_memory_propagates_cancel_even_when_write_fails() -> None:
    from Undefined.context import RequestContext

    enqueue_started = asyncio.Event()
    summary_mock = AsyncMock()
    sink_mock = AsyncMock()

    async def _failing_enqueue(**_kwargs: Any) -> str:
        enqueue_started.set()
        await asyncio.sleep(0.05)
        raise OSError("disk full")

    async def _request(**_kwargs: Any) -> dict[str, Any]:
        return _submit_response(
            observations=["QQ号20001（昵称张三）喜欢 Go"],
            memo="不应继续写入",
        )

    service = SilentMemoryService(
        lambda: _make_config(),
        SimpleNamespace(request=_request),
    )
    service.register_sink(sink_mock)

    async with RequestContext(
        request_type="group", group_id=12345, sender_id=20001
    ) as ctx:
        ctx_dict: dict[str, Any] = {"request_type": "group", "group_id": 12345}
        task = asyncio.create_task(
            service.process_silent_batch(
                current_batch_xml=_multi_batch_xml(),
                full_question=_multi_batch_xml(),
                recent_messages=[],
                context=ctx_dict,
                cognitive_service=SimpleNamespace(
                    enabled=True,
                    enqueue_job=_failing_enqueue,
                ),
                end_summary_storage=SimpleNamespace(
                    append_summary=summary_mock,
                    make_record=lambda s, t=None, location=None: {
                        "summary": s,
                        "timestamp": t or "now",
                    },
                ),
            )
        )
        await enqueue_started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

        assert not ctx_dict.get("silent_memory_committed")
        assert not ctx.get_resource("silent_memory_committed")
        assert not ctx_dict.get("silent_memory_committing")
        assert not ctx.get_resource("silent_memory_committing")
        summary_mock.assert_not_awaited()
        sink_mock.assert_not_awaited()
