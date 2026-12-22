from __future__ import annotations

import asyncio
import re
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from Undefined.config.models import AgentModelConfig, ModelPool, ModelPoolEntry
from Undefined.services.message_polish import (
    MessagePolishService,
    has_polishable_prose,
    infer_polish_channel,
    protect_special_segments,
    restore_special_segments,
)


def _make_config(
    *,
    enabled: bool = True,
    timeout_seconds: float = 10.0,
    max_tool_iterations: int = 2,
    recent_messages_limit: int = 8,
    max_tokens: Any = 2048,
    model_pool_enabled: bool = False,
    message_polish_model: Any = None,
) -> Any:
    return SimpleNamespace(
        bot_qq=123456,
        ai_request_max_retries=0,
        model_pool_enabled=model_pool_enabled,
        message_polish=SimpleNamespace(
            enabled=enabled,
            timeout_seconds=timeout_seconds,
            max_tool_iterations=max_tool_iterations,
            recent_messages_limit=recent_messages_limit,
        ),
        message_polish_model=(
            message_polish_model
            if message_polish_model is not None
            else SimpleNamespace(
                model_name="polish-model",
                api_url="https://api.example.com/v1",
                api_key="sk-test",
                max_tokens=max_tokens,
                api_mode="chat_completions",
                thinking_enabled=False,
            )
        ),
        chat_model=None,
        message_polish_enabled=lambda: enabled,
    )


def _make_response(
    content: str,
    *,
    tool_calls: list[dict[str, Any]] | None = None,
    api_to_internal: dict[str, str] | None = None,
) -> dict[str, Any]:
    message: dict[str, Any] = {"content": content}
    if tool_calls is not None:
        message["tool_calls"] = tool_calls
    response: dict[str, Any] = {"choices": [{"message": message}]}
    if api_to_internal is not None:
        response["_tool_name_map"] = {"api_to_internal": api_to_internal}
    return response


@pytest.mark.asyncio
async def test_polish_disabled_skips_model_call() -> None:
    requester = SimpleNamespace(request=AsyncMock())
    service = MessagePolishService(lambda: _make_config(enabled=False), requester)

    draft = "你好，请问需要什么帮助？"
    result = await service.polish(draft, context={"request_type": "group"})

    assert result == draft
    requester.request.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "draft",
    [
        '<attachment uid="pic_1"/>',
        '<pic uid="pic_abc"/>',
        "[CQ:image,file=abc.png]",
        "[@12345678]",
        "```python\nprint('hello')\n```",
        "https://example.com/docs/page。",
        "https://en.wikipedia.org/wiki/Python_(programming_language)",
        "123456",
        "2026-12-21 10:30:00",
        "3.14159",
        '{"status": "ok", "count": 2}',
        "[1, 2, 3]",
        "   \n\t  ",
        '<attachment uid="pic_1"/> [CQ:at,qq=123] https://example.com',
    ],
)
async def test_polish_skips_non_prose_messages(draft: str) -> None:
    requester = SimpleNamespace(request=AsyncMock())
    service = MessagePolishService(lambda: _make_config(enabled=True), requester)

    result = await service.polish(draft, context={"request_type": "group"})

    assert result == draft
    requester.request.assert_not_awaited()


def test_protect_and_restore_mixed_segments() -> None:
    draft = (
        "看下这段代码\n"
        "```python\nurl = 'https://inner.example.com'\ntag = '<attachment uid=\"pic_x\"/>'\n```\n"
        '附件 <attachment uid="pic_1"/> 和图片 <pic uid="pic_2"/> 转发 <forward id="fw1"/>\n'
        "[CQ:at,qq=12345] [@67890] 链接 https://example.com/a/b?c=1，以及行内 `foo_bar()`。"
    )
    protected, tokens = protect_special_segments(draft)

    assert len(tokens) == 8
    assert has_polishable_prose(protected, tokens) is True
    assert "inner.example.com" not in protected
    assert "pic_1" not in protected
    assert "pic_2" not in protected
    assert "fw1" not in protected
    assert "CQ:at" not in protected
    assert "[@67890]" not in protected
    assert "https://example.com/a/b?c=1" not in protected
    assert "`foo_bar()`" not in protected
    # 中文标点不应被吞入 URL
    assert "，" in protected

    restored = restore_special_segments(protected, tokens)
    assert restored == draft


def test_restore_rejects_deleted_duplicated_or_fabricated_tokens() -> None:
    protected, tokens = protect_special_segments(
        "前文 `a` 中间 https://example.com 后文"
    )
    keys = list(tokens.keys())
    assert len(keys) == 2

    # 删除一个
    assert restore_special_segments(protected.replace(keys[0], ""), tokens) is None
    # 重复一个
    assert restore_special_segments(f"{protected} {keys[0]}", tokens) is None
    # 伪造未知占位符
    assert restore_special_segments(f"{protected} ⟦U_KEEP_99⟧", tokens) is None
    # 无占位符时出现未知占位符
    assert restore_special_segments("正文 ⟦U_KEEP_0⟧", {}) is None


def test_restore_avoids_recursive_substitution() -> None:
    draft = "代码 ```txt\n⟦U_KEEP_1⟧\n``` 和 `second`"
    protected, tokens = protect_special_segments(draft)
    restored = restore_special_segments(protected, tokens)
    assert restored == draft


def test_infer_polish_channel_variants() -> None:
    assert (
        infer_polish_channel({"webui_session": True, "request_type": "private"})
        == "webui"
    )
    assert infer_polish_channel({"logical_identity": "task-1"}) == "logical"
    assert (
        infer_polish_channel({"channel": "wechat", "request_type": "private"})
        == "wechat"
    )
    assert infer_polish_channel({"request_type": "private"}) == "qq_private"
    assert infer_polish_channel({"is_private_chat": True}) == "qq_private"
    assert infer_polish_channel({"request_type": "group"}) == "qq_group"
    assert infer_polish_channel(None, default="qq_private") == "qq_private"


@pytest.mark.asyncio
async def test_polish_mixed_message_preserves_segments_and_normalizes_name_only_in_prose() -> (
    None
):
    captured_messages: list[dict[str, Any]] = []

    async def fake_request(**kwargs: Any) -> dict[str, Any]:
        captured_messages.extend(kwargs["messages"])
        user_text = kwargs["messages"][-1]["content"]
        # 提取草稿实际出现的占位符顺序（不依赖分配编号）
        draft_block = user_text.split('<outbound_draft channel="qq_group">\n', 1)[
            1
        ].split("\n</outbound_draft>", 1)[0]
        seq = re.findall(r"⟦U_KEEP_\d+⟧", draft_block)
        assert len(seq) == 5
        return _make_response(
            f"Unfined 已整理好\n{seq[0]}\n{seq[1]} {seq[2]} 看 {seq[3]} 或 {seq[4]}"
        )

    requester = SimpleNamespace(request=AsyncMock(side_effect=fake_request))
    service = MessagePolishService(lambda: _make_config(enabled=True), requester)

    draft = (
        "您好，我已经为您整理好了：\n"
        "```python\nname = 'Unfined'\n```\n"
        '<attachment uid="pic_1"/> [CQ:at,qq=123] 请参考 https://example.com 以及 `Unfined_raw`'
    )
    result = await service.polish(
        draft,
        channel="qq_group",
        context={
            "request_type": "group",
            "group_id": 10001,
            "current_input_batch_xml": '<message sender="甲" sender_id="1"><content>怎么拼</content></message>',
            "recent_messages_snapshot": [
                {
                    "sender_id": 2,
                    "sender_nickname": "乙",
                    "message": "刚才聊到拼写",
                    "time": "2026-12-21 10:00:00",
                    "message_id": "m1",
                }
            ],
        },
    )

    assert "Undefined 已整理好" in result
    # 代码块与行内代码内的拼写不得被误改
    assert "```python\nname = 'Unfined'\n```" in result
    assert "`Unfined_raw`" in result
    assert '<attachment uid="pic_1"/>' in result
    assert "[CQ:at,qq=123]" in result
    assert "https://example.com" in result

    # 验证上下文严格分隔
    joined_system = "\n".join(
        str(msg.get("content") or "")
        for msg in captured_messages
        if msg.get("role") == "system"
    )
    user_content = str(captured_messages[-1].get("content") or "")
    assert '<history_archive readonly="true">' in joined_system
    assert "<current_input_batch>" in user_content
    assert '<outbound_draft channel="qq_group">' in user_content
    assert "怎么拼" in user_content


@pytest.mark.asyncio
async def test_polish_falls_back_on_broken_placeholder_blank_timeout_or_error() -> None:
    draft = "看这里 `cmd` 结束"

    # 1. 模型删除占位符
    req_drop = SimpleNamespace(
        request=AsyncMock(return_value=_make_response("看这里 结束"))
    )
    svc_drop = MessagePolishService(lambda: _make_config(), req_drop)
    assert await svc_drop.polish(draft, context={"request_type": "group"}) == draft

    # 2. 模型伪造占位符
    req_fake = SimpleNamespace(
        request=AsyncMock(return_value=_make_response("看这里 ⟦U_KEEP_0⟧ ⟦U_KEEP_9⟧"))
    )
    svc_fake = MessagePolishService(lambda: _make_config(), req_fake)
    assert await svc_fake.polish(draft, context={"request_type": "group"}) == draft

    # 3. 模型返回空白
    req_blank = SimpleNamespace(request=AsyncMock(return_value=_make_response("   ")))
    svc_blank = MessagePolishService(lambda: _make_config(), req_blank)
    assert await svc_blank.polish(draft, context={"request_type": "group"}) == draft

    # 4. 超时
    async def slow_request(**_kwargs: Any) -> dict[str, Any]:
        await asyncio.sleep(2.0)
        return _make_response("不会返回")

    req_timeout = SimpleNamespace(request=AsyncMock(side_effect=slow_request))
    svc_timeout = MessagePolishService(
        lambda: _make_config(timeout_seconds=1.0),
        req_timeout,
    )
    assert await svc_timeout.polish(draft, context={"request_type": "group"}) == draft

    # 5. 普通异常
    req_err = SimpleNamespace(
        request=AsyncMock(side_effect=RuntimeError("upstream error"))
    )
    svc_err = MessagePolishService(lambda: _make_config(), req_err)
    assert await svc_err.polish(draft, context={"request_type": "group"}) == draft


@pytest.mark.asyncio
async def test_polish_supports_readonly_tool_loop() -> None:
    tool_schema = {
        "type": "function",
        "function": {
            "name": "group.get_member_info",
            "description": "获取成员最新昵称",
            "parameters": {"type": "object", "properties": {}},
        },
    }
    tool_manager = SimpleNamespace(
        get_openai_tools=lambda: [tool_schema],
        execute_tool=AsyncMock(return_value="阿明"),
    )
    requester = SimpleNamespace(
        request=AsyncMock(
            side_effect=[
                _make_response(
                    "",
                    tool_calls=[
                        {
                            "id": "call_1",
                            "type": "function",
                            "function": {
                                "name": "group-_-get_member_info",
                                "arguments": '{"user_id": 42, "brief": true}',
                            },
                        }
                    ],
                    api_to_internal={
                        "group-_-get_member_info": "group.get_member_info"
                    },
                ),
                _make_response("阿明 你要的日志在 ⟦U_KEEP_0⟧"),
            ]
        )
    )
    service = MessagePolishService(
        lambda: _make_config(max_tool_iterations=2),
        requester,
        tool_manager=tool_manager,
    )

    result = await service.polish(
        "用户您好，您要的日志在 `app.log`",
        context={"request_type": "group", "group_id": 10001},
    )

    assert result == "阿明 你要的日志在 `app.log`"
    tool_manager.execute_tool.assert_awaited_once()
    call_args = tool_manager.execute_tool.await_args
    assert call_args is not None
    assert call_args.args[0] == "group.get_member_info"
    assert call_args.args[1] == {"user_id": 42, "brief": True}


@pytest.mark.asyncio
async def test_polish_propagates_cancelled_error() -> None:
    async def cancelled_request(**_kwargs: Any) -> dict[str, Any]:
        raise asyncio.CancelledError

    requester = SimpleNamespace(request=AsyncMock(side_effect=cancelled_request))
    service = MessagePolishService(lambda: _make_config(), requester)

    with pytest.raises(asyncio.CancelledError):
        await service.polish("正常文本消息", context={"request_type": "group"})


def test_protect_inline_code_with_url_and_balanced_parens_url() -> None:
    draft = (
        "参考 `https://inline.example.com/a` "
        "和 [文档](https://en.wikipedia.org/wiki/Python_(programming_language))"
    )
    protected, tokens = protect_special_segments(draft)
    assert len(tokens) == 2
    assert "`https://inline.example.com/a`" in tokens.values()
    assert (
        "https://en.wikipedia.org/wiki/Python_(programming_language)" in tokens.values()
    )
    # Markdown 外层右括号不能被吞进 URL 占位符
    assert protected.endswith(")")
    assert restore_special_segments(protected, tokens) == draft


def test_restore_rejects_reordered_tokens_and_new_active_syntax() -> None:
    draft = "先看 `first` 再看 https://example.com"
    protected, tokens = protect_special_segments(draft)
    expected = re.findall(r"⟦U_KEEP_\d+⟧", protected)
    assert len(expected) == 2
    # 调换顺序必须拒绝（即便数量一致）
    reordered = f"先看 {expected[1]} 再看 {expected[0]}"
    assert (
        restore_special_segments(reordered, tokens, expected_sequence=expected) is None
    )
    # 凭空新增 @ 提及 / CQ 码 / 附件标签必须拒绝
    for injected in ("[@99999]", "[CQ:at,qq=99999]", '<attachment uid="pic_9"/>'):
        assert (
            restore_special_segments(
                f"{protected} {injected}",
                tokens,
                expected_sequence=expected,
            )
            is None
        )


@pytest.mark.asyncio
async def test_polish_rejects_truncated_completion() -> None:
    draft = "这是一段完整需要润色的自然语言消息草稿"
    requester = SimpleNamespace(
        request=AsyncMock(
            return_value={
                "choices": [
                    {
                        "finish_reason": "length",
                        "message": {"content": "这是一段被截断"},
                    }
                ]
            }
        )
    )
    service = MessagePolishService(lambda: _make_config(), requester)
    assert await service.polish(draft, context={"request_type": "group"}) == draft


@pytest.mark.asyncio
async def test_polish_routes_through_queued_llm_call() -> None:
    queued_calls: list[dict[str, Any]] = []
    requester = SimpleNamespace(request=AsyncMock())

    async def _fake_queued_call(**kwargs: Any) -> dict[str, Any]:
        queued_calls.append(kwargs)
        return _make_response("已通过队列润色")

    service = MessagePolishService(
        lambda: _make_config(),
        requester,
        queued_llm_call=_fake_queued_call,
    )

    result = await service.polish(
        "您好，已完成。",
        context={"request_type": "group", "group_id": 10001},
    )

    assert result == "已通过队列润色"
    requester.request.assert_not_awaited()
    assert len(queued_calls) == 1
    assert queued_calls[0]["call_type"] == "message_polish"
    assert queued_calls[0]["skip_prefetch_tools"] is True
    assert queued_calls[0]["queue_lane"] is None
    assert queued_calls[0]["queue_key"] == "__message_polish__"


def test_protect_url_stops_before_adjacent_inline_code_placeholder() -> None:
    draft = (
        "见 https://en.wikipedia.org/wiki/Python_(programming_language)`code`"
        " 和 https://example.com/a`tag`"
    )
    protected, tokens = protect_special_segments(draft)
    assert len(tokens) == 4
    values = set(tokens.values())
    assert "`code`" in values
    assert "`tag`" in values
    assert "https://en.wikipedia.org/wiki/Python_(programming_language)" in values
    assert "https://example.com/a" in values
    assert not any("⟦U_KEEP_" in val for val in values)
    assert restore_special_segments(protected, tokens) == draft


@pytest.mark.asyncio
async def test_polish_deeply_nested_json_returns_draft_without_calling_model() -> None:
    deep_json = "[" * 2000 + "]" * 2000
    protected, tokens = protect_special_segments(deep_json)
    assert has_polishable_prose(protected, tokens) is False

    requester = SimpleNamespace(request=AsyncMock())
    service = MessagePolishService(lambda: _make_config(enabled=True), requester)
    result = await service.polish(deep_json, context={"request_type": "group"})

    assert result == deep_json
    requester.request.assert_not_awaited()


@pytest.mark.asyncio
async def test_polish_excludes_cognitive_tools_and_strips_cognitive_service() -> None:
    from Undefined.services.standalone_agent_runtime import READONLY_POLISH_TOOL_NAMES

    assert not any(name.startswith("cognitive.") for name in READONLY_POLISH_TOOL_NAMES)

    captured_tool_names: list[str] = []
    captured_contexts: list[dict[str, Any]] = []
    tool_schemas = [
        {
            "type": "function",
            "function": {
                "name": "cognitive.search_events",
                "description": "search events",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "cognitive.get_profile",
                "description": "get profile",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "cognitive.search_profiles",
                "description": "search profiles",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "memory.list",
                "description": "list memory",
                "parameters": {"type": "object", "properties": {}},
            },
        },
    ]

    async def _fake_execute_tool(
        _name: str, _args: dict[str, Any], context: dict[str, Any]
    ) -> str:
        captured_contexts.append(dict(context))
        return "ok"

    tool_manager = SimpleNamespace(
        get_openai_tools=lambda: tool_schemas,
        execute_tool=AsyncMock(side_effect=_fake_execute_tool),
    )

    async def _fake_request(**kwargs: Any) -> dict[str, Any]:
        tools = kwargs.get("tools") or []
        if not captured_tool_names:
            captured_tool_names.extend(t["function"]["name"] for t in tools)
            return _make_response(
                "",
                tool_calls=[
                    {
                        "id": "c1",
                        "type": "function",
                        "function": {"name": "memory.list", "arguments": "{}"},
                    }
                ],
            )
        return _make_response("已润色")

    requester = SimpleNamespace(request=AsyncMock(side_effect=_fake_request))
    service = MessagePolishService(
        lambda: _make_config(max_tool_iterations=2),
        requester,
        tool_manager=tool_manager,
    )
    result = await service.polish(
        "这是一句需要润色的普通回复。",
        context={
            "request_type": "group",
            "group_id": 10001,
            "cognitive_service": object(),
        },
    )

    assert result == "已润色"
    assert captured_tool_names == ["memory.list"]
    assert len(captured_contexts) == 1
    assert "cognitive_service" not in captured_contexts[0]


def test_protect_url_preserves_literal_corner_brackets_and_stops_at_token() -> None:
    draft = (
        "地址 https://example.com/a⟦name⟧ 以及紧邻行内代码 https://example.com/b`tag`"
    )
    protected, tokens = protect_special_segments(draft)
    assert len(tokens) == 3
    values = set(tokens.values())
    assert "https://example.com/a⟦name⟧" in values
    assert "https://example.com/b" in values
    assert "`tag`" in values
    assert not any("⟦U_KEEP_" in val for val in values)
    assert restore_special_segments(protected, tokens) == draft


def test_protect_and_reject_brace_compatible_at_mentions() -> None:
    draft = "提醒 [@{123456}] 看一下文档"
    protected, tokens = protect_special_segments(draft)
    assert len(tokens) == 1
    assert "[@{123456}]" in tokens.values()
    assert restore_special_segments(protected, tokens) == draft

    plain_draft = "请看这段说明"
    plain_protected, plain_tokens = protect_special_segments(plain_draft)
    for injected in ("[@{123456}]", "[@{123456]", "[@123456}]", "[@123456]"):
        assert (
            restore_special_segments(
                f"{plain_protected} {injected}",
                plain_tokens,
                expected_sequence=[],
            )
            is None
        )


def test_protect_url_excludes_cjk_closing_punctuation() -> None:
    draft = "见https://example.com/x）下一句 和 参考“https://example.com/y”再看"
    protected, tokens = protect_special_segments(draft)
    assert len(tokens) == 2
    values = set(tokens.values())
    assert "https://example.com/x" in values
    assert "https://example.com/y" in values
    assert "）下一句" in protected
    assert "”再看" in protected
    assert restore_special_segments(protected, tokens) == draft


@pytest.mark.asyncio
async def test_polish_does_not_inject_shared_end_summaries() -> None:
    captured_messages: list[dict[str, Any]] = []

    async def _fake_request(**kwargs: Any) -> dict[str, Any]:
        captured_messages.extend(kwargs["messages"])
        return _make_response("已润色")

    requester = SimpleNamespace(request=AsyncMock(side_effect=_fake_request))
    secret_summaries = [
        {
            "timestamp": "2026-12-22 09:00:00",
            "summary": "来自其他群的机密摘要内容",
            "location": {"type": "group", "name": "其他群"},
        }
    ]
    service = MessagePolishService(
        lambda: _make_config(enabled=True),
        requester,
        end_summaries_getter=lambda: secret_summaries,
    )

    result = await service.polish(
        "您好，这是一条普通回复。",
        context={
            "request_type": "group",
            "group_id": 10001,
            "end_summaries": secret_summaries,
        },
    )

    assert result == "已润色"
    joined = "\n".join(str(m.get("content") or "") for m in captured_messages)
    assert "来自其他群的机密摘要内容" not in joined
    assert "【短期行动记录" not in joined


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
async def test_polish_passes_max_tokens_without_hard_clamping(
    configured_max_tokens: Any,
    expected_max_tokens: int,
) -> None:
    queued_calls: list[dict[str, Any]] = []

    async def _fake_queued_call(**kwargs: Any) -> dict[str, Any]:
        queued_calls.append(kwargs)
        return _make_response("已润色")

    service = MessagePolishService(
        lambda: _make_config(max_tokens=configured_max_tokens),
        SimpleNamespace(request=AsyncMock()),
        queued_llm_call=_fake_queued_call,
    )

    result = await service.polish(
        "您好，已完成。",
        context={"request_type": "group", "group_id": 10001},
    )

    assert result == "已润色"
    assert len(queued_calls) == 1
    assert queued_calls[0]["queue_key"] == "__message_polish__"
    assert queued_calls[0]["max_tokens"] == expected_max_tokens


@pytest.mark.asyncio
async def test_polish_selects_model_from_enabled_pool() -> None:
    primary = AgentModelConfig(
        api_url="https://primary.example.com/v1",
        api_key="sk-primary",
        model_name="polish-primary",
        max_tokens=2048,
        pool=ModelPool(
            enabled=True,
            strategy="round_robin",
            models=[
                ModelPoolEntry(
                    api_url="https://pool-a.example.com/v1",
                    api_key="sk-a",
                    model_name="polish-pool-a",
                    max_tokens=0,
                ),
                ModelPoolEntry(
                    api_url="https://pool-b.example.com/v1",
                    api_key="sk-b",
                    model_name="polish-pool-b",
                    max_tokens=8192,
                ),
            ],
        ),
    )
    queued_calls: list[dict[str, Any]] = []

    async def _fake_queued_call(**kwargs: Any) -> dict[str, Any]:
        queued_calls.append(kwargs)
        return _make_response("已润色")

    service = MessagePolishService(
        lambda: _make_config(
            model_pool_enabled=True,
            message_polish_model=primary,
        ),
        SimpleNamespace(request=AsyncMock()),
        queued_llm_call=_fake_queued_call,
    )

    res1 = await service.polish(
        "第一条消息。",
        context={"request_type": "group", "group_id": 10001},
    )
    res2 = await service.polish(
        "第二条消息。",
        context={"request_type": "group", "group_id": 10001},
    )

    assert res1 == "已润色"
    assert res2 == "已润色"
    assert len(queued_calls) == 2
    selected = [
        (call["model_config"].model_name, call["max_tokens"]) for call in queued_calls
    ]
    assert {name for name, _ in selected} == {"polish-pool-a", "polish-pool-b"}
    for name, tokens in selected:
        if name == "polish-pool-a":
            assert tokens == 0
        else:
            assert tokens == 8192


@pytest.mark.asyncio
async def test_protect_url_preserves_balanced_cjk_parens_and_edge_cases() -> None:
    url_only = "https://example.com/函数（数学）/说明"
    protected, tokens = protect_special_segments(url_only)
    assert len(tokens) == 1
    assert list(tokens.values()) == [url_only]
    assert has_polishable_prose(protected, tokens) is False
    assert restore_special_segments(protected, tokens) == url_only

    requester = SimpleNamespace(request=AsyncMock())
    service = MessagePolishService(lambda: _make_config(enabled=True), requester)
    assert await service.polish(url_only, context={"request_type": "group"}) == url_only
    requester.request.assert_not_awaited()

    mixed = (
        "见https://example.com/x）下一句 "
        "参考“https://example.com/y”再看 "
        "[文档](https://en.wikipedia.org/wiki/Python_(programming_language)) "
        "地址 https://example.com/a⟦name⟧ "
        "紧邻 https://example.com/b`tag`"
    )
    mixed_protected, mixed_tokens = protect_special_segments(mixed)
    values = set(mixed_tokens.values())
    assert "https://example.com/x" in values
    assert "https://example.com/y" in values
    assert "https://en.wikipedia.org/wiki/Python_(programming_language)" in values
    assert "https://example.com/a⟦name⟧" in values
    assert "https://example.com/b" in values
    assert "`tag`" in values
    assert "）下一句" in mixed_protected
    assert "”再看" in mixed_protected
    assert restore_special_segments(mixed_protected, mixed_tokens) == mixed


@pytest.mark.asyncio
async def test_protect_url_preserves_internal_ascii_paren_and_delimiters() -> None:
    internal_url = "https://example.com/a)b"
    protected, tokens = protect_special_segments(internal_url)
    assert list(tokens.values()) == [internal_url]
    assert has_polishable_prose(protected, tokens) is False
    assert restore_special_segments(protected, tokens) == internal_url

    requester = SimpleNamespace(request=AsyncMock())
    service = MessagePolishService(lambda: _make_config(enabled=True), requester)
    assert (
        await service.polish(internal_url, context={"request_type": "group"})
        == internal_url
    )
    requester.request.assert_not_awaited()

    mixed = (
        "见https://example.com/a)b。 "
        "还有https://example.com/c)d) "
        "(https://example.com/e)和 "
        "[文档](https://example.com/f)和 "
        "见https://example.com/g)下一句"
    )
    mixed_protected, mixed_tokens = protect_special_segments(mixed)
    values = set(mixed_tokens.values())
    assert "https://example.com/a)b" in values
    assert "https://example.com/c)d" in values
    assert "https://example.com/e" in values
    assert "https://example.com/f" in values
    assert "https://example.com/g" in values
    assert ")和" in mixed_protected
    assert ")下一句" in mixed_protected
    assert restore_special_segments(mixed_protected, mixed_tokens) == mixed


@pytest.mark.asyncio
async def test_protect_url_consecutive_parens_and_stray_opener() -> None:
    double_paren_url = "https://example.com/a))b"
    protected, tokens = protect_special_segments(double_paren_url)
    assert list(tokens.values()) == [double_paren_url]
    assert has_polishable_prose(protected, tokens) is False
    assert restore_special_segments(protected, tokens) == double_paren_url

    requester = SimpleNamespace(request=AsyncMock())
    service = MessagePolishService(lambda: _make_config(enabled=True), requester)
    assert (
        await service.polish(double_paren_url, context={"request_type": "group"})
        == double_paren_url
    )
    requester.request.assert_not_awaited()

    mixed = (
        "表情:( 见 https://example.com/a)b "
        "双括号 https://example.com/c))d "
        "末尾 https://example.com/e)) 后面 "
        "(https://example.com/f))g"
    )
    mixed_protected, mixed_tokens = protect_special_segments(mixed)
    values = set(mixed_tokens.values())
    assert "https://example.com/a)b" in values
    assert "https://example.com/c))d" in values
    assert "https://example.com/e" in values
    assert "https://example.com/f" in values
    assert ")) 后面" in mixed_protected
    assert "))g" in mixed_protected
    assert restore_special_segments(mixed_protected, mixed_tokens) == mixed


@pytest.mark.asyncio
async def test_protect_url_wrapped_with_prefix_and_internal_balanced_parens() -> None:
    mixed = (
        "(见 https://example.com/a)b "
        "(见 https://example.com/c)d?x=1) "
        "(见 https://example.com/e))f "
        "还有 https://example.com/g)(h) "
        "以及 https://example.com/i)j(k)"
    )
    mixed_protected, mixed_tokens = protect_special_segments(mixed)
    values = set(mixed_tokens.values())
    assert "https://example.com/a" in values
    assert "https://example.com/c" in values
    assert "https://example.com/e" in values
    assert "https://example.com/g)(h)" in values
    assert "https://example.com/i)j(k)" in values
    assert ")b" in mixed_protected
    assert ")d?x=1)" in mixed_protected
    assert "))f" in mixed_protected
    assert restore_special_segments(mixed_protected, mixed_tokens) == mixed


@pytest.mark.asyncio
async def test_protect_url_direct_colon_wrapper_and_linear_closer_trimming() -> None:
    colon_wrapped = "See:(https://example.com/x)next"
    protected, tokens = protect_special_segments(colon_wrapped)
    assert list(tokens.values()) == ["https://example.com/x"]
    assert ")next" in protected
    assert restore_special_segments(protected, tokens) == colon_wrapped

    emoticon_case = "表情:( 见 https://example.com/a)b"
    emo_protected, emo_tokens = protect_special_segments(emoticon_case)
    assert list(emo_tokens.values()) == ["https://example.com/a)b"]
    assert restore_special_segments(emo_protected, emo_tokens) == emoticon_case

    many_closers = "https://example.com/a" + ")" * 4000 + " tail"
    trimmed_protected, trimmed_tokens = protect_special_segments(many_closers)
    assert list(trimmed_tokens.values()) == ["https://example.com/a"]
    assert trimmed_protected.endswith(" tail")
    assert restore_special_segments(trimmed_protected, trimmed_tokens) == many_closers


@pytest.mark.asyncio
async def test_restore_rejects_transport_syntax_synthesized_after_substitution() -> (
    None
):
    draft = "看看 `123]` 吧"
    protected, tokens = protect_special_segments(draft)
    seq = re.findall(r"⟦U_KEEP_\d+⟧", protected)
    assert len(seq) == 1

    spliced = f"看看 [CQ:at,qq={seq[0]} 吧"
    assert (
        restore_special_segments(
            spliced,
            tokens,
            expected_sequence=seq,
            original_draft=draft,
        )
        is None
    )

    requester = SimpleNamespace(request=AsyncMock(return_value=_make_response(spliced)))
    service = MessagePolishService(lambda: _make_config(enabled=True), requester)
    assert await service.polish(draft, context={"request_type": "group"}) == draft

    benign_draft = "参考 `[CQ:at,qq=1]` 说明"
    benign_protected, benign_tokens = protect_special_segments(benign_draft)
    benign_seq = re.findall(r"⟦U_KEEP_\d+⟧", benign_protected)
    assert (
        restore_special_segments(
            f"请看 {benign_seq[0]} 说明",
            benign_tokens,
            expected_sequence=benign_seq,
            original_draft=benign_draft,
        )
        == "请看 `[CQ:at,qq=1]` 说明"
    )
