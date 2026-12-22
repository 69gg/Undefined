"""独立智能体共用运行时单元测试。"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import pytest

from Undefined.services.standalone_agent_runtime import (
    READONLY_JUDGE_TOOL_NAMES,
    build_history_archive_block,
    build_standalone_context_messages,
    collect_readonly_tools,
    extract_current_batch_xml,
    normalize_project_name_spelling,
    prepare_structured_tool_model_config,
    run_standalone_tool_loop,
)


@dataclass
class _DummyModelConfig:
    api_url: str = "https://example.com/v1"
    api_key: str = "test-key"
    model_name: str = "test-model"
    max_tokens: int = 512
    api_mode: str = "openai.chat_completions"
    thinking_enabled: bool = False
    thinking_budget_tokens: int = 0
    thinking_include_budget: bool = True
    thinking_tool_call_compat: bool = True
    reasoning_content_replay: bool = True
    responses_tool_choice_compat: bool = False
    reasoning_enabled: bool = False
    reasoning_effort: str = "medium"


@dataclass
class _DummyMemory:
    fact: str


class _DummyMemoryStorage:
    def __init__(self, facts: list[str]) -> None:
        self._facts = [_DummyMemory(fact) for fact in facts]

    def get_all(self) -> list[_DummyMemory]:
        return list(self._facts)


class _FakeToolManager:
    def __init__(self, schemas: list[dict[str, Any]]) -> None:
        self._schemas = schemas
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def get_openai_tools(self) -> list[dict[str, Any]]:
        return list(self._schemas)

    async def execute_tool(
        self, name: str, args: dict[str, Any], context: dict[str, Any]
    ) -> str:
        self.calls.append((name, args))
        return f"result:{name}:{args}"


class _ScriptedRequester:
    def __init__(self, responses: list[Any]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    async def request(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        item = self._responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item  # type: ignore[no-any-return]


def _make_schema(name: str) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": f"tool {name}",
            "parameters": {"type": "object", "properties": {}},
        },
    }


def test_normalize_project_name_spelling() -> None:
    assert normalize_project_name_spelling("Unfined 和 Undefind / undefind") == (
        "Undefined 和 Undefined / Undefined"
    )


def test_extract_current_batch_xml_preserves_batch_and_strips_footer() -> None:
    full_question = (
        "(用户 @ 了你)\n"
        '<message message_id="1" sender="Alice" sender_id="10" group_id="99" '
        'group_name="测试群" location="测试群" bot_trigger="none" role="member" '
        'title="" time="2026-12-21 10:00:00">\n'
        " <content>第一条</content>\n"
        " </message>\n"
        '<message message_id="2" sender="Alice" sender_id="10" group_id="99" '
        'group_name="测试群" location="测试群" bot_trigger="none" role="member" '
        'title="" time="2026-12-21 10:00:02">\n'
        " <content>第二条</content>\n"
        " </message>\n\n"
        " 【连续消息说明】以上 2 条 <message> 是同一用户连续发送\n\n"
        " 【P0 上下文核对 — 先读完整段对话，再判断是否轮到你】\n- 忽略"
    )
    extracted = extract_current_batch_xml(full_question)
    assert 'message_id="1"' in extracted
    assert 'message_id="2"' in extracted
    assert "【连续消息说明】" in extracted
    assert "【P0 上下文核对" not in extracted


def test_build_history_archive_block_dedups_and_separates() -> None:
    batch_xml = (
        '<message message_id="20" sender="Bob" sender_id="2" group_id="100" '
        'group_name="G" location="G群" bot_trigger="none" role="member" '
        'title="" time="2026-12-21 10:01:00">\n <content>最新</content>\n </message>'
    )
    recent = [
        {
            "type": "group",
            "message_id": "18",
            "user_id": 1,
            "display_name": "Alice",
            "group_id": 100,
            "group_name": "G",
            "message": "老消息1",
            "timestamp": "2026-12-21 09:59:00",
        },
        {
            "type": "group",
            "message_id": "19",
            "user_id": 1,
            "display_name": "Alice",
            "group_id": 100,
            "group_name": "G",
            "message": "老消息2",
            "timestamp": "2026-12-21 10:00:00",
        },
        {
            "type": "group",
            "message_id": "20",
            "user_id": 2,
            "display_name": "Bob",
            "group_id": 100,
            "group_name": "G",
            "message": "最新",
            "timestamp": "2026-12-21 10:01:00",
        },
    ]
    block = build_history_archive_block(
        recent,
        current_batch_xml=batch_xml,
        recent_messages_limit=2,
    )
    assert '<history_archive readonly="true">' in block
    assert "老消息1" in block
    assert "老消息2" in block
    assert "最新" not in block
    assert "\n---\n" in block


def test_build_standalone_context_messages_structure() -> None:
    msgs = build_standalone_context_messages(
        system_prompt="SYS",
        bot_qq=12345,
        current_batch_xml='<message message_id="1"><content>hi</content></message>',
        recent_messages=[
            {
                "type": "group",
                "message_id": "0",
                "user_id": 9,
                "display_name": "Tom",
                "group_id": 1,
                "group_name": "G",
                "message": "prev",
                "timestamp": "2026-12-21 09:00:00",
            }
        ],
        recent_messages_limit=5,
        memory_storage=_DummyMemoryStorage(["偏好中文"]),
        end_summaries=[
            {
                "timestamp": "2026-12-21 08:50:00",
                "summary": "刚查过文档",
                "location": {"type": "group", "name": "G"},
            }
        ],
        now=datetime(2026, 12, 21, 10, 0, 0),
    )
    assert msgs[0]["role"] == "system"
    assert "12345" in msgs[0]["content"]
    joined_sys = "\n".join(m["content"] for m in msgs[:-1])
    assert "偏好中文" in joined_sys
    assert "刚查过文档" in joined_sys
    assert '<history_archive readonly="true">' in joined_sys
    assert "2026-12-21 10:00:00" in joined_sys
    assert msgs[-1]["role"] == "user"
    assert "<current_input_batch>" in msgs[-1]["content"]


def test_collect_readonly_tools_filters_write_tools() -> None:
    manager = _FakeToolManager(
        [
            _make_schema("cognitive.search_events"),
            _make_schema("memory.list"),
            _make_schema("memory.add"),
            _make_schema("messages.send_message"),
            _make_schema("end"),
        ]
    )
    selected = collect_readonly_tools(manager, READONLY_JUDGE_TOOL_NAMES)
    names = [item["function"]["name"] for item in selected]
    assert names == ["cognitive.search_events", "memory.list"]


def test_prepare_structured_tool_model_config_for_responses() -> None:
    cfg = _DummyModelConfig(api_mode="openai.responses", thinking_enabled=True)
    patched = prepare_structured_tool_model_config(cfg)
    assert patched.responses_tool_choice_compat is True
    assert patched.thinking_enabled is False
    assert cfg.responses_tool_choice_compat is False


@pytest.mark.asyncio
async def test_run_standalone_tool_loop_executes_readonly_then_submits() -> None:
    submit_tool = _make_schema("submit_judge")
    readonly_tools = [_make_schema("memory.list")]
    manager = _FakeToolManager(readonly_tools)
    requester = _ScriptedRequester(
        [
            {
                "_tool_name_map": {"api_to_internal": {"memory-_-list": "memory.list"}},
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {
                                        "name": "memory-_-list",
                                        "arguments": "{}",
                                    },
                                }
                            ],
                        }
                    }
                ],
            },
            {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "call_2",
                                    "type": "function",
                                    "function": {
                                        "name": "submit_judge",
                                        "arguments": '{"should_reply": false}',
                                    },
                                }
                            ],
                        }
                    }
                ]
            },
        ]
    )
    parsed, text = await run_standalone_tool_loop(
        requester=requester,
        model_config=_DummyModelConfig(),
        messages=[{"role": "user", "content": "check"}],
        call_type="reply_judge",
        max_tokens=200,
        max_retries=0,
        timeout_seconds=10.0,
        max_tool_iterations=2,
        readonly_tools=readonly_tools,
        tool_manager=manager,
        tool_context={},
        submit_tool=submit_tool,
        submit_tool_name="submit_judge",
    )
    assert parsed == {"should_reply": False}
    assert text == ""
    assert manager.calls == [("memory.list", {})]
    assert len(requester.calls) == 2


@pytest.mark.asyncio
async def test_run_standalone_tool_loop_blocks_unauthorized_tool() -> None:
    submit_tool = _make_schema("submit_judge")
    readonly_tools = [_make_schema("memory.list")]
    manager = _FakeToolManager(readonly_tools)
    requester = _ScriptedRequester(
        [
            {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "call_bad",
                                    "type": "function",
                                    "function": {
                                        "name": "messages.send_message",
                                        "arguments": '{"message":"hack"}',
                                    },
                                }
                            ],
                        }
                    }
                ]
            },
            {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "call_ok",
                                    "type": "function",
                                    "function": {
                                        "name": "submit_judge",
                                        "arguments": '{"should_reply": true}',
                                    },
                                }
                            ],
                        }
                    }
                ]
            },
        ]
    )
    parsed, _ = await run_standalone_tool_loop(
        requester=requester,
        model_config=_DummyModelConfig(),
        messages=[{"role": "user", "content": "check"}],
        call_type="reply_judge",
        max_tokens=200,
        max_retries=0,
        timeout_seconds=10.0,
        max_tool_iterations=1,
        readonly_tools=readonly_tools,
        tool_manager=manager,
        tool_context={},
        submit_tool=submit_tool,
        submit_tool_name="submit_judge",
    )
    assert parsed == {"should_reply": True}
    assert manager.calls == []
    # Second call should have forced only submit_tool
    assert requester.calls[1]["tools"] == [submit_tool]


@pytest.mark.asyncio
async def test_run_standalone_tool_loop_propagates_cancelled_error() -> None:
    requester = _ScriptedRequester([asyncio.CancelledError()])
    with pytest.raises(asyncio.CancelledError):
        await run_standalone_tool_loop(
            requester=requester,
            model_config=_DummyModelConfig(),
            messages=[{"role": "user", "content": "check"}],
            call_type="message_polish",
            max_tokens=200,
            max_retries=0,
            timeout_seconds=10.0,
            max_tool_iterations=1,
            readonly_tools=[],
            tool_manager=None,
            tool_context={},
        )


@pytest.mark.asyncio
async def test_run_standalone_tool_loop_prefers_queued_llm_call() -> None:
    submit_tool = _make_schema("submit_judge")
    requester = _ScriptedRequester([])
    queued_calls: list[dict[str, Any]] = []

    async def _fake_queued_call(**kwargs: Any) -> dict[str, Any]:
        queued_calls.append(kwargs)
        return {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {
                                "id": "call_q",
                                "type": "function",
                                "function": {
                                    "name": "submit_judge",
                                    "arguments": '{"should_reply": false}',
                                },
                            }
                        ],
                    }
                }
            ]
        }

    parsed, text = await run_standalone_tool_loop(
        requester=requester,
        model_config=_DummyModelConfig(),
        messages=[{"role": "user", "content": "check"}],
        call_type="reply_judge",
        max_tokens=256,
        max_retries=2,
        timeout_seconds=10.0,
        max_tool_iterations=1,
        readonly_tools=[],
        tool_manager=None,
        tool_context={},
        submit_tool=submit_tool,
        submit_tool_name="submit_judge",
        queued_llm_call=_fake_queued_call,
        queue_lane="background",
    )

    assert parsed == {"should_reply": False}
    assert text == ""
    assert requester.calls == []
    assert len(queued_calls) == 1
    call = queued_calls[0]
    assert call["call_type"] == "reply_judge"
    assert call["max_tokens"] == 256
    assert call["queue_lane"] == "background"
    assert call["skip_prefetch_tools"] is True
    assert call["tools"] == [submit_tool]
    assert call["transport_state"] is None


def test_extract_current_batch_xml_preserves_footer_like_text_inside_content() -> None:
    question = (
        '<message message_id="1" sender="Alice" sender_id="10" group_id="99" '
        'group_name="测试群" location="测试群" bot_trigger="none" role="member" '
        'title="" time="2026-12-21 10:00:00">\n'
        " <content>我在讨论【P0 上下文核对】和【私聊消息】这两个标题</content>\n"
        " </message>\n\n"
        " 【P0 上下文核对 — 真实尾注】\n- 应被剔除"
    )
    extracted = extract_current_batch_xml(question)
    assert "我在讨论【P0 上下文核对】和【私聊消息】这两个标题" in extracted
    assert "真实尾注" not in extracted


@pytest.mark.asyncio
async def test_run_standalone_tool_loop_blocks_cross_session_history_and_suppresses_announcements() -> (
    None
):
    captured_contexts: list[dict[str, Any]] = []
    seen_reads: list[tuple[str, str]] = []

    class _RecordingToolManager:
        def get_openai_tools(self) -> list[dict[str, Any]]:
            return [_make_schema("messages.get_recent_messages")]

        async def execute_tool(
            self, name: str, args: dict[str, Any], context: dict[str, Any]
        ) -> str:
            captured_contexts.append(dict(context))
            cb = context["get_recent_messages_callback"]
            rows = await cb(args["chat_id"], args["type"], 0, 5)
            return str(rows)

    async def _fake_get_recent(
        chat_id: str, msg_type: str, _start: int, _end: int
    ) -> list[dict[str, Any]]:
        seen_reads.append((msg_type, chat_id))
        return [{"message": "ok"}]

    requester = _ScriptedRequester(
        [
            {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "call_cross",
                                    "type": "function",
                                    "function": {
                                        "name": "messages.get_recent_messages",
                                        "arguments": '{"chat_id":"99999","type":"group"}',
                                    },
                                },
                                {
                                    "id": "call_same",
                                    "type": "function",
                                    "function": {
                                        "name": "messages.get_recent_messages",
                                        "arguments": '{"chat_id":"100","type":"group"}',
                                    },
                                },
                            ],
                        }
                    }
                ]
            },
            {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "完成",
                        }
                    }
                ]
            },
        ]
    )

    _, text = await run_standalone_tool_loop(
        requester=requester,
        model_config=_DummyModelConfig(),
        messages=[{"role": "user", "content": "polish"}],
        call_type="message_polish",
        max_tokens=200,
        max_retries=0,
        timeout_seconds=10.0,
        max_tool_iterations=1,
        readonly_tools=[_make_schema("messages.get_recent_messages")],
        tool_manager=_RecordingToolManager(),
        tool_context={
            "request_type": "group",
            "group_id": 100,
            "get_recent_messages_callback": _fake_get_recent,
        },
    )

    assert text == "完成"
    assert seen_reads == [("group", "100")]
    assert len(captured_contexts) == 1
    assert captured_contexts[0]["suppress_tool_announcements"] is True
    assert captured_contexts[0]["easter_egg_silent"] is True


@pytest.mark.asyncio
async def test_run_standalone_tool_loop_rejects_tool_call_on_final_round() -> None:
    manager = _FakeToolManager([_make_schema("memory.list")])
    requester = _ScriptedRequester(
        [
            {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {
                                        "name": "memory.list",
                                        "arguments": "{}",
                                    },
                                }
                            ],
                        }
                    }
                ]
            }
        ]
    )
    with pytest.raises(RuntimeError, match="最终轮"):
        await run_standalone_tool_loop(
            requester=requester,
            model_config=_DummyModelConfig(),
            messages=[{"role": "user", "content": "polish"}],
            call_type="message_polish",
            max_tokens=200,
            max_retries=0,
            timeout_seconds=10.0,
            max_tool_iterations=0,
            readonly_tools=[_make_schema("memory.list")],
            tool_manager=manager,
            tool_context={},
        )
    assert manager.calls == []


@pytest.mark.asyncio
async def test_run_standalone_tool_loop_scopes_group_member_tools() -> None:
    seen_onebot_calls: list[tuple[str, int]] = []
    proxy_errors: list[str] = []

    class _FakeOneBot:
        async def get_group_member_info(
            self, group_id: int, user_id: int, no_cache: bool = False
        ) -> dict[str, Any]:
            seen_onebot_calls.append(("info", group_id))
            return {"user_id": user_id, "nickname": "ok", "no_cache": no_cache}

        async def get_group_member_list(self, group_id: int) -> list[dict[str, Any]]:
            seen_onebot_calls.append(("list", group_id))
            return []

    class _MemberToolManager:
        def __init__(self) -> None:
            self.calls: list[tuple[str, dict[str, Any]]] = []

        def get_openai_tools(self) -> list[dict[str, Any]]:
            return [
                _make_schema("group.get_member_info"),
                _make_schema("group.find_member"),
            ]

        async def execute_tool(
            self, name: str, args: dict[str, Any], context: dict[str, Any]
        ) -> str:
            self.calls.append((name, args))
            client = context["onebot_client"]
            try:
                await client.get_group_member_info(99999, 1)
            except PermissionError:
                proxy_errors.append("blocked_cross_group_proxy")
            if name == "group.get_member_info":
                await client.get_group_member_info(context["group_id"], 1)
            else:
                await client.get_group_member_list(context["group_id"])
            return "ok"

    manager = _MemberToolManager()
    requester = _ScriptedRequester(
        [
            {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "call_cross_info",
                                    "type": "function",
                                    "function": {
                                        "name": "group.get_member_info",
                                        "arguments": '{"group_id": 99999, "user_id": 1}',
                                    },
                                },
                                {
                                    "id": "call_cross_find",
                                    "type": "function",
                                    "function": {
                                        "name": "group.find_member",
                                        "arguments": '{"group_id": 88888, "nickname": "a"}',
                                    },
                                },
                                {
                                    "id": "call_same_info",
                                    "type": "function",
                                    "function": {
                                        "name": "group.get_member_info",
                                        "arguments": '{"user_id": 1}',
                                    },
                                },
                                {
                                    "id": "call_same_find",
                                    "type": "function",
                                    "function": {
                                        "name": "group.find_member",
                                        "arguments": '{"group_id": 100, "nickname": "a"}',
                                    },
                                },
                            ],
                        }
                    }
                ]
            },
            {"choices": [{"message": {"role": "assistant", "content": "done"}}]},
        ]
    )

    _, text = await run_standalone_tool_loop(
        requester=requester,
        model_config=_DummyModelConfig(),
        messages=[{"role": "user", "content": "check"}],
        call_type="message_polish",
        max_tokens=200,
        max_retries=0,
        timeout_seconds=10.0,
        max_tool_iterations=1,
        readonly_tools=manager.get_openai_tools(),
        tool_manager=manager,
        tool_context={
            "request_type": "group",
            "group_id": 100,
            "onebot_client": _FakeOneBot(),
        },
    )
    assert text == "done"
    assert [c[0] for c in manager.calls] == [
        "group.get_member_info",
        "group.find_member",
    ]
    assert seen_onebot_calls == [("info", 100), ("list", 100)]
    assert proxy_errors == ["blocked_cross_group_proxy", "blocked_cross_group_proxy"]

    # 私聊上下文下必须拒绝群成员查询
    private_manager = _MemberToolManager()
    private_requester = _ScriptedRequester(
        [
            {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "call_priv",
                                    "type": "function",
                                    "function": {
                                        "name": "group.get_member_info",
                                        "arguments": '{"group_id": 100, "user_id": 1}',
                                    },
                                }
                            ],
                        }
                    }
                ]
            },
            {"choices": [{"message": {"role": "assistant", "content": "done"}}]},
        ]
    )
    await run_standalone_tool_loop(
        requester=private_requester,
        model_config=_DummyModelConfig(),
        messages=[{"role": "user", "content": "check"}],
        call_type="message_polish",
        max_tokens=200,
        max_retries=0,
        timeout_seconds=10.0,
        max_tool_iterations=1,
        readonly_tools=private_manager.get_openai_tools(),
        tool_manager=private_manager,
        tool_context={
            "request_type": "private",
            "user_id": 123,
            "onebot_client": _FakeOneBot(),
        },
    )
    assert private_manager.calls == []


@pytest.mark.asyncio
async def test_run_standalone_tool_loop_restricts_forward_msg_to_registered_uid() -> (
    None
):
    @dataclass
    class _FakeRecord:
        media_type: str
        source_ref: str

    class _FakeRegistry:
        def __init__(self) -> None:
            self._data: dict[tuple[str, str], _FakeRecord] = {
                ("forward_ok", "group:100"): _FakeRecord("forward", "raw_100"),
                ("forward_other", "group:999"): _FakeRecord("forward", "raw_999"),
            }

        def resolve(self, uid: str, scope_key: str) -> _FakeRecord | None:
            return self._data.get((uid, scope_key))

    executed_refs: list[tuple[str, str | None]] = []
    readonly_flags: list[bool] = []

    class _ForwardToolManager:
        def get_openai_tools(self) -> list[dict[str, Any]]:
            return [_make_schema("messages.get_forward_msg")]

        async def execute_tool(
            self, _name: str, args: dict[str, Any], context: dict[str, Any]
        ) -> str:
            get_scope = context["get_scope_from_context"]
            executed_refs.append((str(args.get("message_id")), get_scope(context)))
            readonly_flags.append(bool(context.get("readonly_forward_lookup")))
            return "forward-content"

    requester = _ScriptedRequester(
        [
            {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "call_raw",
                                    "type": "function",
                                    "function": {
                                        "name": "messages.get_forward_msg",
                                        "arguments": '{"message_id": "raw_999"}',
                                    },
                                },
                                {
                                    "id": "call_unreg",
                                    "type": "function",
                                    "function": {
                                        "name": "messages.get_forward_msg",
                                        "arguments": '{"message_id": "forward_missing"}',
                                    },
                                },
                                {
                                    "id": "call_cross",
                                    "type": "function",
                                    "function": {
                                        "name": "messages.get_forward_msg",
                                        "arguments": '{"message_id": "forward_other"}',
                                    },
                                },
                                {
                                    "id": "call_ok",
                                    "type": "function",
                                    "function": {
                                        "name": "messages.get_forward_msg",
                                        "arguments": '{"message_id": "forward_ok"}',
                                    },
                                },
                            ],
                        }
                    }
                ]
            },
            {"choices": [{"message": {"role": "assistant", "content": "done"}}]},
        ]
    )

    _, text = await run_standalone_tool_loop(
        requester=requester,
        model_config=_DummyModelConfig(),
        messages=[{"role": "user", "content": "check"}],
        call_type="reply_judge",
        max_tokens=200,
        max_retries=0,
        timeout_seconds=10.0,
        max_tool_iterations=1,
        readonly_tools=[_make_schema("messages.get_forward_msg")],
        tool_manager=_ForwardToolManager(),
        tool_context={
            "request_type": "group",
            "group_id": 100,
            "attachment_registry": _FakeRegistry(),
        },
    )
    assert text == "done"
    assert executed_refs == [("forward_ok", "group:100")]
    assert readonly_flags == [True]
