from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any

import pytest

from Undefined.services.reply_judge import ReplyJudgeService


def _make_config(
    *,
    timeout_seconds: float = 5.0,
    max_tool_iterations: int = 2,
    recent_messages_limit: int = 8,
    primary_model_name: str = "judge-a",
    secondary_model_name: str = "judge-b",
) -> Any:
    return SimpleNamespace(
        reply_judge=SimpleNamespace(
            enabled=True,
            timeout_seconds=timeout_seconds,
            max_tool_iterations=max_tool_iterations,
            recent_messages_limit=recent_messages_limit,
        ),
        reply_judge_model=SimpleNamespace(
            model_name=primary_model_name,
            api_mode="chat_completions",
            max_tokens=512,
            thinking_enabled=False,
        ),
        reply_judge_secondary_model=SimpleNamespace(
            model_name=secondary_model_name,
            api_mode="chat_completions",
            max_tokens=512,
            thinking_enabled=False,
        ),
        agent_model=SimpleNamespace(
            model_name="fallback-agent",
            api_mode="chat_completions",
            max_tokens=512,
            thinking_enabled=False,
        ),
        ai_request_max_retries=0,
    )


def _tool_call_response(
    tool_name: str,
    arguments: dict[str, Any] | str,
    *,
    call_id: str = "call_1",
) -> dict[str, Any]:
    raw_args = (
        arguments
        if isinstance(arguments, str)
        else json.dumps(arguments, ensure_ascii=False)
    )
    return {
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "id": call_id,
                            "type": "function",
                            "function": {
                                "name": tool_name,
                                "arguments": raw_args,
                            },
                        }
                    ],
                }
            }
        ]
    }


def _make_batch_xml(text: str = "你们晚上吃啥") -> str:
    return (
        '<message message_id="101" sender="张三" sender_id="20001" '
        'group_id="12345" group_name="测试群" location="测试群" '
        'bot_trigger="none" role="member" title="" time="2026-12-21 12:00:00">\n'
        f" <content>{text}</content>\n"
        " </message>"
    )


@pytest.mark.asyncio
async def test_reply_judge_runs_both_reviewers_concurrently() -> None:
    started_a = asyncio.Event()
    started_b = asyncio.Event()

    async def _fake_request(**kwargs: Any) -> dict[str, Any]:
        model_name = kwargs["model_config"].model_name
        if model_name == "judge-a":
            started_a.set()
            await asyncio.wait_for(started_b.wait(), timeout=2.0)
            return _tool_call_response(
                "submit_reply_judge_decision",
                {
                    "should_reply": False,
                    "confidence": "high",
                    "reason": "群友之间闲聊",
                },
            )
        started_b.set()
        await asyncio.wait_for(started_a.wait(), timeout=2.0)
        return _tool_call_response(
            "submit_reply_judge_decision",
            {
                "should_reply": False,
                "confidence": "high",
                "reason": "无指向证据",
            },
        )

    service = ReplyJudgeService(
        lambda: _make_config(),
        SimpleNamespace(request=_fake_request),
    )

    result = await service.evaluate(
        current_batch_xml=_make_batch_xml(),
        recent_messages=[],
        bot_qq=10000,
        group_id=12345,
        group_name="测试群",
        sender_id=20001,
        sender_name="张三",
    )

    assert started_a.is_set()
    assert started_b.is_set()
    assert result.should_reply is False
    assert result.votes[0].reviewer == "primary"
    assert result.votes[1].reviewer == "secondary"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("vote_a", "vote_b", "expected"),
    [
        (False, False, False),
        (True, False, True),
        (False, True, True),
        (True, True, True),
    ],
)
async def test_reply_judge_vote_combinations(
    vote_a: bool,
    vote_b: bool,
    expected: bool,
) -> None:
    async def _fake_request(**kwargs: Any) -> dict[str, Any]:
        model_name = kwargs["model_config"].model_name
        decision = vote_a if model_name == "judge-a" else vote_b
        return _tool_call_response(
            "submit_reply_judge_decision",
            {
                "should_reply": decision,
                "confidence": "medium",
                "reason": f"{model_name}:{decision}",
            },
        )

    service = ReplyJudgeService(
        lambda: _make_config(),
        SimpleNamespace(request=_fake_request),
    )

    result = await service.evaluate(
        current_batch_xml=_make_batch_xml(),
        recent_messages=[],
        bot_qq=10000,
        group_id=12345,
        group_name="测试群",
        sender_id=20001,
        sender_name="张三",
    )

    assert result.should_reply is expected
    assert result.votes[0].ok is True
    assert result.votes[1].ok is True
    assert result.votes[0].should_reply is vote_a
    assert result.votes[1].should_reply is vote_b


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure_mode",
    ["timeout", "exception", "invalid_bool", "int_bool", "missing_field", "no_tool"],
)
async def test_reply_judge_fail_open_on_single_reviewer_error(
    failure_mode: str,
) -> None:
    async def _fake_request(**kwargs: Any) -> dict[str, Any]:
        model_name = kwargs["model_config"].model_name
        if model_name == "judge-a":
            return _tool_call_response(
                "submit_reply_judge_decision",
                {
                    "should_reply": False,
                    "confidence": "high",
                    "reason": "看起来无关",
                },
            )
        if failure_mode == "timeout":
            await asyncio.sleep(5.0)
            return {}
        if failure_mode == "exception":
            raise RuntimeError("network boom")
        if failure_mode == "invalid_bool":
            return _tool_call_response(
                "submit_reply_judge_decision",
                {"should_reply": "maybe", "confidence": "high", "reason": "不确定"},
            )
        if failure_mode == "int_bool":
            return _tool_call_response(
                "submit_reply_judge_decision",
                {"should_reply": 0, "confidence": "high", "reason": "整数不应通过"},
            )
        if failure_mode == "missing_field":
            return _tool_call_response(
                "submit_reply_judge_decision",
                {"confidence": "high", "reason": "缺少字段"},
            )
        return {"choices": [{"message": {"role": "assistant", "content": "plain"}}]}

    service = ReplyJudgeService(
        lambda: _make_config(timeout_seconds=1.0, max_tool_iterations=0),
        SimpleNamespace(request=_fake_request),
    )

    result = await service.evaluate(
        current_batch_xml=_make_batch_xml(),
        recent_messages=[],
        bot_qq=10000,
        group_id=12345,
        group_name="测试群",
        sender_id=20001,
        sender_name="张三",
    )

    assert result.should_reply is True
    assert result.votes[0].ok is True
    assert result.votes[0].should_reply is False
    assert result.votes[1].ok is False
    assert result.votes[1].should_reply is True
    assert result.votes[1].error


@pytest.mark.asyncio
async def test_reply_judge_supports_readonly_tool_rounds() -> None:
    tool_calls_seen: list[tuple[str, dict[str, Any]]] = []
    round_by_model: dict[str, int] = {"judge-a": 0, "judge-b": 0}
    exposed_tool_names_by_model: dict[str, set[str]] = {}

    class _FakeToolManager:
        def get_openai_tools(self) -> list[dict[str, Any]]:
            return [
                {
                    "type": "function",
                    "function": {
                        "name": "group.get_member_info",
                        "description": "获取群成员信息",
                        "parameters": {"type": "object", "properties": {}},
                    },
                },
                {
                    "type": "function",
                    "function": {
                        "name": "send_message",
                        "description": "危险写工具",
                        "parameters": {"type": "object", "properties": {}},
                    },
                },
            ]

        async def execute_tool(
            self,
            name: str,
            args: dict[str, Any],
            _context: dict[str, Any],
        ) -> str:
            tool_calls_seen.append((name, args))
            return "张三"

    async def _fake_request(**kwargs: Any) -> dict[str, Any]:
        model_name = kwargs["model_config"].model_name
        tools = kwargs.get("tools", [])
        exposed_tool_names_by_model[model_name] = {
            t["function"]["name"] for t in tools if "function" in t
        }
        round_idx = round_by_model[model_name]
        round_by_model[model_name] += 1
        if model_name == "judge-a" and round_idx == 0:
            return _tool_call_response(
                "group.get_member_info",
                {"user_id": 20001, "brief": True},
                call_id="tool_1",
            )
        return _tool_call_response(
            "submit_reply_judge_decision",
            {
                "should_reply": False,
                "confidence": "high",
                "reason": "核实后确认指向别人，不是在叫 Unfined",
            },
        )

    service = ReplyJudgeService(
        lambda: _make_config(max_tool_iterations=2),
        SimpleNamespace(request=_fake_request),
        tool_manager=_FakeToolManager(),
    )

    result = await service.evaluate(
        current_batch_xml=_make_batch_xml("你在干嘛"),
        recent_messages=[],
        bot_qq=10000,
        group_id=12345,
        group_name="测试群",
        sender_id=20001,
        sender_name="张三",
    )

    assert result.should_reply is False
    assert "send_message" not in exposed_tool_names_by_model["judge-a"]
    assert "group.get_member_info" in exposed_tool_names_by_model["judge-a"]
    assert tool_calls_seen == [
        ("group.get_member_info", {"user_id": 20001, "brief": True})
    ]
    assert "Undefined" in result.votes[0].reason
    assert "Unfined" not in result.votes[0].reason


@pytest.mark.asyncio
async def test_reply_judge_propagates_cancelled_error() -> None:
    started = asyncio.Event()

    async def _blocking_request(**_kwargs: Any) -> dict[str, Any]:
        started.set()
        await asyncio.sleep(10.0)
        return {}

    service = ReplyJudgeService(
        lambda: _make_config(timeout_seconds=10.0),
        SimpleNamespace(request=_blocking_request),
    )

    task = asyncio.create_task(
        service.evaluate(
            current_batch_xml=_make_batch_xml(),
            recent_messages=[],
            bot_qq=10000,
            group_id=12345,
            group_name="测试群",
            sender_id=20001,
            sender_name="张三",
        )
    )
    await started.wait()
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task


@pytest.mark.asyncio
async def test_reply_judge_paces_same_model_calls_through_queued_llm_call() -> None:
    dispatch_times: list[float] = []
    min_interval = 0.05
    gate = asyncio.Lock()
    last_dispatch: float | None = None

    async def _paced_queued_call(**kwargs: Any) -> dict[str, Any]:
        nonlocal last_dispatch
        assert kwargs["call_type"] == "reply_judge"
        assert kwargs["skip_prefetch_tools"] is True
        async with gate:
            now = asyncio.get_running_loop().time()
            if last_dispatch is not None:
                wait = min_interval - (now - last_dispatch)
                if wait > 0:
                    await asyncio.sleep(wait)
            last_dispatch = asyncio.get_running_loop().time()
            dispatch_times.append(last_dispatch)
        return _tool_call_response(
            "submit_reply_judge_decision",
            {"should_reply": False, "confidence": "high", "reason": "ok"},
        )

    cfg = _make_config(
        primary_model_name="shared-model",
        secondary_model_name="shared-model",
    )
    service = ReplyJudgeService(
        lambda: cfg,
        None,
        queued_llm_call=_paced_queued_call,
    )

    result = await service.evaluate(
        current_batch_xml=_make_batch_xml(),
        recent_messages=[],
        bot_qq=10000,
        group_id=12345,
        group_name="测试群",
        sender_id=20001,
        sender_name="张三",
    )

    assert result.should_reply is False
    assert len(dispatch_times) == 2
    assert dispatch_times[1] - dispatch_times[0] >= min_interval * 0.8


def test_coordinator_wires_queued_llm_call_to_standalone_services() -> None:
    from Undefined.services.coordinator import AICoordinator

    async def _submit_queued(**_kwargs: Any) -> dict[str, Any]:
        return {}

    async def _noop_request(**_kwargs: Any) -> dict[str, Any]:
        return {}

    fake_ai = SimpleNamespace(
        _requester=SimpleNamespace(request=_noop_request),
        tool_manager=None,
        memory_storage=None,
        _prompt_builder=SimpleNamespace(end_summaries=[]),
        submit_queued_llm_call=_submit_queued,
    )
    coordinator = AICoordinator(
        config=SimpleNamespace(),  # type: ignore[arg-type]
        ai=fake_ai,
        queue_manager=SimpleNamespace(),  # type: ignore[arg-type]
        history_manager=SimpleNamespace(),  # type: ignore[arg-type]
        sender=SimpleNamespace(),  # type: ignore[arg-type]
        onebot=SimpleNamespace(),
        scheduler=SimpleNamespace(),  # type: ignore[arg-type]
        security=SimpleNamespace(),  # type: ignore[arg-type]
    )
    assert coordinator.reply_judge_service._queued_llm_call is _submit_queued
    assert coordinator.silent_memory_service._queued_llm_call is _submit_queued


@pytest.mark.asyncio
async def test_reply_judge_fails_open_when_prompt_load_fails() -> None:
    service = ReplyJudgeService(
        lambda: _make_config(),
        None,
        prompt_path="res/prompts/does_not_exist_for_test.xml",
    )
    result = await service.evaluate(
        current_batch_xml=_make_batch_xml(),
        recent_messages=[],
        bot_qq=10000,
        group_id=12345,
        group_name="测试群",
        sender_id=20001,
        sender_name="张三",
    )
    assert result.should_reply is True
    assert result.bypassed is True
    assert result.bypass_reason.startswith("judge_setup_error:")
    assert all(not v.ok for v in result.votes)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("finish_reason", "raw_args"),
    [
        ("length", '{"should_reply": false'),
        ("max_tokens", '{"should_reply": false, "confidence": "high", "reason": "x"}'),
        ("stop", '{"should_reply": false, "reason": "缺置信度"}'),
        (
            "stop",
            '{"should_reply": false, "confidence": "extreme", "reason": "非法置信度"}',
        ),
        ("stop", '{"should_reply": false, "confidence": "high", "reason": "   "}'),
    ],
)
async def test_reply_judge_rejects_truncated_or_incomplete_veto(
    finish_reason: str,
    raw_args: str,
) -> None:
    async def _fake_request(**kwargs: Any) -> dict[str, Any]:
        model_name = kwargs["model_config"].model_name
        if model_name == "judge-a":
            return {
                "choices": [
                    {
                        "finish_reason": finish_reason,
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "call_a",
                                    "type": "function",
                                    "function": {
                                        "name": "submit_reply_judge_decision",
                                        "arguments": raw_args,
                                    },
                                }
                            ],
                        },
                    }
                ]
            }
        return _tool_call_response(
            "submit_reply_judge_decision",
            {
                "should_reply": False,
                "confidence": "high",
                "reason": "另一位正常投否决",
            },
        )

    service = ReplyJudgeService(
        lambda: _make_config(max_tool_iterations=0),
        SimpleNamespace(request=_fake_request),
    )
    result = await service.evaluate(
        current_batch_xml=_make_batch_xml(),
        recent_messages=[],
        bot_qq=10000,
        group_id=12345,
        group_name="测试群",
        sender_id=20001,
        sender_name="张三",
    )
    assert result.should_reply is True
    votes_by_name = {v.reviewer: v for v in result.votes}
    assert votes_by_name["primary"].ok is False
    assert votes_by_name["secondary"].ok is True
    assert votes_by_name["secondary"].should_reply is False
