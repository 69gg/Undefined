"""Tests verifying per-private-chat model routing, isolation, prompt reflection, and live config updates."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest

from Undefined.ai.client.setup import _resolve_summary_model_config
from Undefined.ai.model_selector import ModelSelector
from Undefined.ai.multimodal.analyzer import MultimodalAnalyzer
from Undefined.ai.prompts.system_context import build_model_config_info
from Undefined.ai.summaries import SummaryService
from Undefined.ai.tokens import TokenCounter
from Undefined.api.routes.naga.send import naga_messages_send_impl
from Undefined.api.webchat_store import (
    WEBCHAT_VIRTUAL_USER_ID,
    _resolve_webchat_title_chat_model,
)
from Undefined.automations.runner import WorkflowRunner
from Undefined.automations.match import AutomationEvent
from Undefined.cognitive.historian.worker import HistorianWorker
from Undefined.config import Config
from Undefined.context import RequestContext
from Undefined.services.message_polish import MessagePolishService
from Undefined.services.security import SecurityService
from Undefined.skills.agents.web_agent.tools.ai_search.handler import (
    execute as ai_search_execute,
)


def _cfg_with_group_and_private(
    kind: str,
    *,
    with_pool: bool = False,
    group_id: int = 1001,
    private_id: int = 20001,
) -> Config:
    section: dict[str, Any] = {
        "api_url": f"https://{kind}.example.com/v1",
        "api_key": f"sk-{kind}",
        "model_name": f"{kind}-base",
        "max_tokens": 2048,
        "context_window_tokens": 16384,
        "thinking_enabled": False,
        "group_models": [
            {
                "group_ids": [group_id],
                "model_name": f"{kind}-group",
                "api_url": f"https://group-{kind}.example.com/v1",
                "api_key": f"sk-group-{kind}",
                "max_tokens": 4096,
                "thinking_enabled": True,
            }
        ],
        "private_models": [
            {
                "private_ids": [private_id],
                "model_name": f"{kind}-private",
                "api_url": f"https://priv-{kind}.example.com/v1",
                "api_key": f"sk-priv-{kind}",
                "max_tokens": 12000,
                "thinking_enabled": True,
            }
        ],
    }
    if with_pool:
        section["pool"] = {
            "enabled": True,
            "strategy": "round_robin",
            "models": [
                {
                    "model_name": f"{kind}-pool-1",
                    "api_url": f"https://pool-{kind}.example.com/v1",
                    "api_key": "sk-pool",
                }
            ],
        }
    return Config.from_mapping(
        {
            "models": {kind: section},
            "features": {"pool_enabled": with_pool},
            "message_polish": {"enabled": True},
            "search": {"ai_search_enabled": True},
        },
        strict=False,
    )


def test_selector_private_override_beats_pool_and_compare_preference() -> None:
    cfg = _cfg_with_group_and_private("chat", with_pool=True)
    agent_cfg = _cfg_with_group_and_private("agent", with_pool=True)
    selector = ModelSelector()
    # 模拟用户通过 /compare + 选X 设置过偏好
    selector.set_preference(0, 20001, "chat", "chat-pool-1")
    selector.set_preference(0, 20001, "agent", "agent-pool-1")

    assert (
        selector.select_chat_config(
            cfg.chat_model, group_id=0, user_id=20001, global_enabled=True
        ).model_name
        == "chat-private"
    )
    assert (
        selector.select_agent_config(
            agent_cfg.agent_model, group_id=0, user_id=20001, global_enabled=True
        ).model_name
        == "agent-private"
    )
    # 未命中私聊覆写的普通用户仍走模型池
    assert (
        selector.select_chat_config(
            cfg.chat_model, group_id=0, user_id=99999, global_enabled=True
        ).model_name
        == "chat-pool-1"
    )


def test_group_chat_sender_id_never_triggers_private_override() -> None:
    cfg = _cfg_with_group_and_private(
        "chat", with_pool=False, group_id=1001, private_id=20001
    )
    selector = ModelSelector()

    # 未命中 group_models 的群 9999 里，发言人 20001 配置了 private_models，绝不可误命中私聊覆写
    selected = selector.select_chat_config(
        cfg.chat_model, group_id=9999, user_id=20001, global_enabled=False
    )
    assert selected is cfg.chat_model


@pytest.mark.asyncio
async def test_selector_reads_private_request_context_and_webchat_42() -> None:
    cfg = _cfg_with_group_and_private(
        "chat", with_pool=True, group_id=1001, private_id=WEBCHAT_VIRTUAL_USER_ID
    )
    selector = ModelSelector()

    async with RequestContext(
        request_type="private",
        user_id=WEBCHAT_VIRTUAL_USER_ID,
        sender_id=WEBCHAT_VIRTUAL_USER_ID,
    ):
        assert selector.select_chat_config(cfg.chat_model).model_name == "chat-private"

    ai_stub = SimpleNamespace(
        chat_config=cfg.chat_model,
        runtime_config=cfg,
        model_selector=selector,
    )
    resolved = _resolve_webchat_title_chat_model(ai_stub)
    assert resolved is not None
    assert resolved.model_name == "chat-private"


@pytest.mark.asyncio
async def test_vision_private_override_and_live_config_update(tmp_path: Path) -> None:
    cfg = _cfg_with_group_and_private("vision")
    img = tmp_path / "sample.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)

    seen_models: list[str] = []

    class _Requester:
        async def request(self, *, model_config: Any, **_kwargs: Any) -> dict[str, Any]:
            seen_models.append(model_config.model_name)
            return {
                "choices": [
                    {
                        "message": {
                            "content": '{"description": "ok", "ocr_text": ""}',
                        }
                    }
                ]
            }

    analyzer = MultimodalAnalyzer(
        _Requester(),  # type: ignore[arg-type]
        cfg.vision_model,
        config_getter=lambda: cfg,
    )
    async with RequestContext(request_type="private", user_id=20001, sender_id=20001):
        await analyzer.analyze(str(img), media_type="image")
    # 群聊 9999（未配 group_models）但 sender_id=20001 不得命中私聊覆写
    async with RequestContext(request_type="group", group_id=9999, sender_id=20001):
        await analyzer.analyze(str(img), media_type="image")

    # 模拟热更新替换 vision_model 配置，无需重建 analyzer 即可实时生效
    updated = _cfg_with_group_and_private("vision", private_id=20001)
    updated.vision_model.private_models[0].model_name = "vision-private-hot"
    cfg.update_from(updated)
    async with RequestContext(request_type="private", user_id=20001, sender_id=20001):
        await analyzer.analyze(str(img), media_type="image")

    assert seen_models == ["vision-private", "vision-base", "vision-private-hot"]


@pytest.mark.asyncio
async def test_security_private_override_and_naga_both_priority() -> None:
    cfg = Config.from_mapping(
        {
            "models": {
                "security": {
                    "api_url": "https://sec.example.com/v1",
                    "api_key": "sk-sec",
                    "model_name": "sec-base",
                    "max_tokens": 1024,
                    "group_models": [
                        {"group_ids": [1001], "model_name": "sec-group-1001"}
                    ],
                    "private_models": [
                        {"private_ids": [20001], "model_name": "sec-priv-20001"}
                    ],
                },
                "naga": {
                    "api_url": "https://naga.example.com/v1",
                    "api_key": "sk-naga",
                    "model_name": "naga-base",
                    "max_tokens": 1024,
                    "group_models": [
                        {"group_ids": [1001], "model_name": "naga-group-1001"}
                    ],
                    "private_models": [
                        {"private_ids": [20001], "model_name": "naga-priv-20001"}
                    ],
                },
            },
            "security": {"enabled": True},
        },
        strict=False,
    )

    seen: list[tuple[str, str]] = []

    class _FakeRequester:
        def __init__(self) -> None:
            self.cleared = 0

        def clear_client_cache(self) -> None:
            self.cleared += 1

        async def request(
            self, *, model_config: Any, call_type: str, **_kwargs: Any
        ) -> dict[str, Any]:
            seen.append((call_type, model_config.model_name))
            if call_type == "naga_message_moderation":
                return {
                    "choices": [
                        {
                            "message": {
                                "tool_calls": [
                                    {
                                        "id": "c1",
                                        "type": "function",
                                        "function": {
                                            "name": "submit_naga_moderation_result",
                                            "arguments": '{"decision":"allow","categories":[],"reason":"ok"}',
                                        },
                                    }
                                ]
                            }
                        }
                    ]
                }
            return {"choices": [{"message": {"content": "SAFE"}}]}

    http_client = httpx.AsyncClient()
    try:
        svc = SecurityService(cfg, http_client)
        fake_req = _FakeRequester()
        svc._requester = fake_req  # type: ignore[assignment]
        svc.injection_response_agent._requester = fake_req  # type: ignore[assignment]

        # 私聊注入检测与响应命中 private_models
        await svc.detect_injection("hello", user_id=20001)
        await svc.generate_injection_response("attack", user_id=20001)
        # 群聊 9999（未配 group_models）但 user_id=20001 不可误命中 private_models
        await svc.detect_injection("hello", group_id=9999, user_id=20001)

        # Naga 审核：mode=private -> private_models
        await svc.moderate_naga_message(
            message_format="text", content="hi", user_id=20001
        )
        # Naga mode=both：群和私聊均命中 -> 群优先
        await svc.moderate_naga_message(
            message_format="text", content="hi", group_id=1001, user_id=20001
        )
        # Naga mode=both：群未命中、私聊命中 -> 回退私聊
        await svc.moderate_naga_message(
            message_format="text", content="hi", group_id=9999, user_id=20001
        )
        # Naga mode=both：都未命中 -> 默认
        await svc.moderate_naga_message(
            message_format="text", content="hi", group_id=9999, user_id=88888
        )

        # 普通群聊上下文（非 both）即使带 user_id=20001 也绝不回退私聊覆写
        async with RequestContext(request_type="group", group_id=9999, user_id=20001):
            await svc.moderate_naga_message(message_format="text", content="hi")

        # Naga mode=both 上下文（naga_both_mode=True）：群未命中、私聊命中 -> 回退私聊
        async with RequestContext(
            request_type="group",
            group_id=9999,
            user_id=20001,
            naga_both_mode=True,
        ):
            await svc.moderate_naga_message(message_format="text", content="hi")

        svc.apply_config(cfg)
        assert fake_req.cleared == 1
    finally:
        await http_client.aclose()

    assert seen == [
        ("security_check", "sec-priv-20001"),
        ("injection_response", "sec-priv-20001"),
        ("security_check", "sec-base"),
        ("naga_message_moderation", "naga-priv-20001"),
        ("naga_message_moderation", "naga-group-1001"),
        ("naga_message_moderation", "naga-priv-20001"),
        ("naga_message_moderation", "naga-base"),
        ("naga_message_moderation", "naga-base"),
        ("naga_message_moderation", "naga-priv-20001"),
    ]


@pytest.mark.asyncio
async def test_naga_send_route_sets_context_for_private_and_both() -> None:
    captured_contexts: list[tuple[str | None, int | None, int | None]] = []

    async def _moderate(*, message_format: str, content: str) -> Any:
        _ = (message_format, content)
        ctx = RequestContext.current()
        captured_contexts.append(
            (
                ctx.request_type if ctx else None,
                ctx.group_id if ctx else None,
                ctx.user_id if ctx else None,
            )
        )
        return SimpleNamespace(
            status="passed",
            blocked=False,
            categories=[],
            message="",
            model_name="naga-test",
        )

    binding = SimpleNamespace(
        naga_id="n1",
        bind_uuid="b1",
        qq_id=20001,
        group_id=1001,
        revoked=False,
    )
    naga_store = SimpleNamespace(
        acquire_delivery=AsyncMock(return_value=(binding, None)),
        ensure_delivery_active=AsyncMock(return_value=(binding, None)),
        release_delivery=AsyncMock(),
        record_delivery_result=AsyncMock(),
        complete_delivery=AsyncMock(),
    )
    sender = SimpleNamespace(
        send_group_message=AsyncMock(return_value=1),
        send_private_message=AsyncMock(return_value=1),
    )
    cfg = Config.from_mapping(
        {
            "features": {"nagaagent_mode_enabled": True},
            "naga": {"enabled": True, "moderation_enabled": True, "mode": "off"},
        },
        strict=False,
    )
    runtime_ctx = SimpleNamespace(
        config_getter=lambda: cfg,
        naga_store=naga_store,
        sender=sender,
        command_dispatcher=SimpleNamespace(
            security=SimpleNamespace(moderate_naga_message=_moderate)
        ),
        history_manager=None,
    )

    for mode in ("private", "both"):
        resp = await naga_messages_send_impl(
            runtime_ctx,  # type: ignore[arg-type]
            naga_id="n1",
            bind_uuid="b1",
            delivery_signature="sig",
            target_qq=20001,
            target_group=1001,
            mode=mode,
            message_format="text",
            content="hello",
            trace_id="t1",
            message_key="k1",
            commit_result=AsyncMock(),
        )
        assert resp.status == 200

    assert captured_contexts == [
        ("private", None, 20001),
        ("group", 1001, 20001),
    ]


def test_historian_private_override_and_group_isolation() -> None:
    cfg = _cfg_with_group_and_private("historian")
    ai_stub = SimpleNamespace(
        agent_config=cfg.agent_model,
        _get_runtime_config=lambda: cfg,
    )
    worker = HistorianWorker(
        job_queue=None,
        vector_store=None,
        profile_storage=None,
        ai_client=ai_stub,
        config_getter=lambda: cfg.cognitive,
        model_config=cfg.historian_model,
    )

    # 纯私聊任务命中 private_models
    assert (
        worker._resolve_historian_model_config(
            {"group_id": "", "user_id": "20001", "sender_id": "20001"}
        ).model_name
        == "historian-private"
    )
    # 群聊任务（未配 group_models 的群 9999）即使 sender_id=20001 也绝不误命中私聊覆写
    assert (
        worker._resolve_historian_model_config(
            {"group_id": "9999", "user_id": "20001", "sender_id": "20001"}
        ).model_name
        == "historian-base"
    )
    # 群聊任务即使缺少 group_id 但 request_type="group" 也绝不误命中私聊覆写
    assert (
        worker._resolve_historian_model_config(
            {"request_type": "group", "group_id": "", "user_id": "20001"}
        ).model_name
        == "historian-base"
    )
    # 纯私聊任务 user_id="0" 时继续回退 sender_id
    assert (
        worker._resolve_historian_model_config(
            {"group_id": "0", "user_id": "0", "sender_id": "20001"}
        ).model_name
        == "historian-private"
    )
    # 群聊任务命中 group_models
    assert (
        worker._resolve_historian_model_config(
            {"group_id": "1001", "sender_id": "20001"}
        ).model_name
        == "historian-group"
    )


@pytest.mark.asyncio
async def test_summary_private_override_and_summary_service_model_passthrough() -> None:
    cfg = _cfg_with_group_and_private("summary")
    assert (
        _resolve_summary_model_config(cfg, cfg.agent_model, user_id=20001).model_name
        == "summary-private"
    )
    assert (
        _resolve_summary_model_config(
            cfg, cfg.agent_model, group_id=9999, user_id=20001
        ).model_name
        == "summary-base"
    )

    seen_calls: list[tuple[str, int]] = []

    class _Req:
        async def request(
            self, *, model_config: Any, max_tokens: int, **_kwargs: Any
        ) -> dict[str, Any]:
            seen_calls.append((model_config.model_name, max_tokens))
            return {"choices": [{"message": {"content": "ok"}}]}

    svc = SummaryService(_Req(), cfg.summary_model, TokenCounter())  # type: ignore[arg-type]
    priv_cfg = cfg.summary_model.resolve_for_private(20001)
    await svc.summarize_chat("hello", model_config=priv_cfg)
    await svc.merge_summaries(["a", "b"], model_config=priv_cfg)
    await svc.generate_title("sum", model_config=priv_cfg)

    assert seen_calls == [
        ("summary-private", 12000),
        ("summary-private", 12000),
        ("summary-private", 100),
    ]


@pytest.mark.asyncio
async def test_message_polish_and_search_private_override() -> None:
    polish_cfg = _cfg_with_group_and_private("message_polish")
    seen_polish_models: list[str] = []

    class _PolishReq:
        async def request(self, *, model_config: Any, **_kwargs: Any) -> dict[str, Any]:
            seen_polish_models.append(model_config.model_name)
            return {"choices": [{"message": {"content": "润色后的文本"}}]}

    polish_svc = MessagePolishService(lambda: polish_cfg, _PolishReq())
    # 即使当前在群 1001 上下文里，发往私聊 20001 时也必须走 private_models
    async with RequestContext(request_type="group", group_id=1001, sender_id=20001):
        await polish_svc.polish(
            "这是一段需要润色的自然语言内容。",
            channel="qq_private",
            context={
                "request_type": "private",
                "is_private_chat": True,
                "user_id": 20001,
            },
        )
    assert seen_polish_models == ["message_polish-private"]

    search_cfg = _cfg_with_group_and_private("search")
    seen_search_models: list[str] = []

    async def _fake_submit(*, model_config: Any, **_kwargs: Any) -> dict[str, Any]:
        seen_search_models.append(model_config.model_name)
        return {"choices": [{"message": {"content": "search result"}}]}

    ai_stub = SimpleNamespace(
        runtime_config=search_cfg,
        submit_queued_llm_call=_fake_submit,
    )
    await ai_search_execute(
        {"search_request": "news"},
        {
            "runtime_config": search_cfg,
            "ai_client": ai_stub,
            "request_type": "private",
            "user_id": 20001,
        },
    )
    await ai_search_execute(
        {"search_request": "news"},
        {
            "runtime_config": search_cfg,
            "ai_client": ai_stub,
            "request_type": "group",
            "group_id": 9999,
            "user_id": 20001,
        },
    )
    assert seen_search_models == ["search-private", "search-base"]


def test_build_model_config_info_reflects_effective_session_models_and_thinking() -> (
    None
):
    cfg = Config.from_mapping(
        {
            "models": {
                "chat": {
                    "api_url": "https://chat.example.com/v1",
                    "api_key": "sk-chat",
                    "model_name": "chat-base",
                    "thinking_enabled": False,
                    "pool": {
                        "enabled": True,
                        "strategy": "round_robin",
                        "models": [{"model_name": "chat-pool-1"}],
                    },
                    "group_models": [
                        {
                            "group_ids": [1001],
                            "model_name": "chat-group-1001",
                            "thinking_enabled": True,
                        }
                    ],
                    "private_models": [
                        {
                            "private_ids": [20001],
                            "model_name": "chat-priv-20001",
                            "thinking_enabled": True,
                        }
                    ],
                },
                "vision": {
                    "api_url": "https://v.example.com/v1",
                    "api_key": "sk-v",
                    "model_name": "vision-base",
                    "private_models": [
                        {"private_ids": [20001], "model_name": "vision-priv-20001"}
                    ],
                },
                "agent": {
                    "api_url": "https://a.example.com/v1",
                    "api_key": "sk-a",
                    "model_name": "agent-base",
                    "private_models": [
                        {"private_ids": [20001], "model_name": "agent-priv-20001"}
                    ],
                },
                "security": {
                    "api_url": "https://s.example.com/v1",
                    "api_key": "sk-s",
                    "model_name": "security-base",
                    "private_models": [
                        {"private_ids": [20001], "model_name": "security-priv-20001"}
                    ],
                },
                "search": {
                    "api_url": "https://g.example.com/v1",
                    "api_key": "sk-g",
                    "model_name": "search-base",
                    "private_models": [
                        {"private_ids": [20001], "model_name": "search-priv-20001"}
                    ],
                },
            },
            "features": {"pool_enabled": True},
        },
        strict=False,
    )

    priv_info = build_model_config_info(
        cfg,
        request_type="private",
        user_id=20001,
    )
    assert "- 我使用的模型: chat-priv-20001" in priv_info
    assert "- 视觉模型: vision-priv-20001" in priv_info
    assert "- Agent 模型: agent-priv-20001" in priv_info
    assert "- 安全模型: security-priv-20001" in priv_info
    assert "- 搜索模型: search-priv-20001" in priv_info
    assert "- 思维链: 已启用" in priv_info
    assert "当前会话使用专属模型覆写" in priv_info

    # 群聊 9999（未覆写）但 sender_id=20001 必须显示默认模型且思维链未启用
    group_info = build_model_config_info(
        cfg,
        request_type="group",
        group_id=9999,
        user_id=20001,
    )
    assert "- 我使用的模型: chat-base" in group_info
    assert "- 视觉模型: vision-base" in group_info
    assert "- 思维链: 未启用" in group_info


@pytest.mark.asyncio
async def test_workflow_runner_uses_live_agent_config_resolver() -> None:
    cfg = _cfg_with_group_and_private("agent")
    seen_models: list[tuple[str, int | None]] = []

    async def _submit_llm(
        *,
        model_config: Any,
        max_tokens: int | None = None,
        **_kwargs: Any,
    ) -> dict[str, Any]:
        seen_models.append((model_config.model_name, max_tokens))
        return {"choices": [{"message": {"content": "done"}}]}

    runner = WorkflowRunner(
        execute_tool=AsyncMock(return_value="ok"),
        ask_main=AsyncMock(return_value="ok"),
        submit_llm=_submit_llm,
        send_message=AsyncMock(),
        get_openai_tools=lambda: [],
        agent_config=cfg.agent_model,
        agent_config_resolver=lambda: cfg.agent_model.resolve_for_private(20001),
        tool_context={},
    )
    task = {
        "auto_send_final": False,
        "nodes": [
            {
                "id": "start",
                "type": "start",
                "kind": "time",
                "channels": ["private"],
            },
            {
                "id": "llm",
                "type": "llm.blank",
                "user_prompt": "hi",
                "emit": False,
            },
        ],
        "edges": [{"from": "start", "to": "llm"}],
    }
    await runner.run(
        task,
        event=AutomationEvent(kind="time", channel="private", user_id=20001),
        pass_text="",
        consume_mentions=(),
        consume_stripped="",
        mentions_all=(),
    )
    assert seen_models == [("agent-private", 12000)]


@pytest.mark.asyncio
async def test_ask_loop_resolves_group_and_private_overrides_before_prompt_and_passes_max_tokens() -> (
    None
):
    from Undefined.ai.client import AIClient

    cfg = Config.from_mapping(
        {
            "models": {
                "chat": {
                    "api_url": "https://chat-base.example.com/v1",
                    "api_key": "sk-base",
                    "model_name": "chat-shared",
                    "max_tokens": 2048,
                    "thinking_enabled": False,
                    "group_models": [
                        {
                            "group_ids": [1001],
                            "api_url": "https://chat-group.example.com/v1",
                            "api_key": "sk-group",
                            "model_name": "chat-shared",
                            "max_tokens": 6000,
                            "thinking_enabled": True,
                        }
                    ],
                    "private_models": [
                        {
                            "private_ids": [20001],
                            "api_url": "https://chat-priv.example.com/v1",
                            "api_key": "sk-priv",
                            "model_name": "chat-priv-vip",
                            "max_tokens": 16000,
                            "thinking_enabled": True,
                        }
                    ],
                },
                "vision": {
                    "api_url": "https://v.example.com/v1",
                    "api_key": "sk-v",
                    "model_name": "vision-base",
                },
                "agent": {
                    "api_url": "https://a.example.com/v1",
                    "api_key": "sk-a",
                    "model_name": "agent-base",
                },
            }
        },
        strict=False,
    )

    client = AIClient(
        cfg.chat_model,
        cfg.vision_model,
        cfg.agent_model,
        runtime_config=cfg,
    )
    captured: list[tuple[str, str, int | None, str]] = []

    async def _fake_submit(
        *,
        model_config: Any,
        messages: list[dict[str, Any]],
        max_tokens: int | None = None,
        **_kwargs: Any,
    ) -> dict[str, Any]:
        sys_joined = "\n".join(
            str(m.get("content", "")) for m in messages if m.get("role") == "system"
        )
        captured.append(
            (model_config.model_name, model_config.api_url, max_tokens, sys_joined)
        )
        return {
            "choices": [
                {
                    "message": {
                        "content": "",
                        "tool_calls": [
                            {
                                "id": "end_1",
                                "type": "function",
                                "function": {
                                    "name": "end",
                                    "arguments": '{"summary":"done","observations":[]}',
                                },
                            }
                        ],
                    }
                }
            ]
        }

    setattr(client, "submit_queued_llm_call", _fake_submit)
    try:
        # 1) 群聊 1001：与主模型同 model_name 但不同 api_url / max_tokens / thinking_enabled
        async with RequestContext(request_type="group", group_id=1001, sender_id=20001):
            await client.ask("你好", extra_context={"group_id": 1001, "user_id": 20001})

        # 2) 私聊 20001：即使传入了 selected_model_name="chat-shared"，仍必须使用 private_models
        async with RequestContext(
            request_type="private", user_id=20001, sender_id=20001
        ):
            await client.ask(
                "你好",
                extra_context={
                    "is_private_chat": True,
                    "user_id": 20001,
                    "selected_model_name": "chat-shared",
                },
            )
    finally:
        await client.close()

    assert len(captured) == 2
    g_model, g_url, g_max, g_sys = captured[0]
    assert (g_model, g_url, g_max) == (
        "chat-shared",
        "https://chat-group.example.com/v1",
        6000,
    )
    assert "- 我使用的模型: chat-shared" in g_sys
    assert "- 思维链: 已启用" in g_sys

    p_model, p_url, p_max, p_sys = captured[1]
    assert (p_model, p_url, p_max) == (
        "chat-priv-vip",
        "https://chat-priv.example.com/v1",
        16000,
    )
    assert "- 我使用的模型: chat-priv-vip" in p_sys
    assert "- 思维链: 已启用" in p_sys


@pytest.mark.asyncio
async def test_model_pool_service_notifies_when_private_override_active() -> None:
    from Undefined.services.model_pool import ModelPoolService

    cfg = _cfg_with_group_and_private("chat", with_pool=True, private_id=20001)
    sent: list[tuple[int, str]] = []

    class _Sender:
        async def send_private_message(self, user_id: int, message: str) -> None:
            sent.append((user_id, message))

    ai_stub = SimpleNamespace(model_selector=ModelSelector())
    svc = ModelPoolService(ai_stub, cfg, _Sender())
    handled = await svc.handle_private_message(20001, "/compare hello")
    assert handled is True
    assert len(sent) == 1
    assert "专属模型覆写" in sent[0][1]
    assert "chat-private" in sent[0][1]
