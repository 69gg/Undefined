"""Tests verifying per-group model routing across all 11 LLM runtime call sites."""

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
from Undefined.config import Config
from Undefined.context import RequestContext
from Undefined.injection_response_agent import InjectionResponseAgent
from Undefined.services.message_polish import MessagePolishService
from Undefined.services.reply_judge import ReplyJudgeService
from Undefined.services.security import SecurityService
from Undefined.services.silent_memory import SilentMemoryService
from Undefined.skills.agents.web_agent.tools.ai_search.handler import (
    execute as ai_search_execute,
)


def _cfg_with_group_override(kind: str, *, with_pool: bool = False) -> Config:
    section: dict[str, Any] = {
        "api_url": f"https://{kind}.example.com/v1",
        "api_key": f"sk-{kind}",
        "model_name": f"{kind}-base",
        "max_tokens": 2048,
        "context_window_tokens": 16384,
        "group_models": [
            {
                "group_ids": [1001],
                "model_name": f"{kind}-vip",
                "api_url": f"https://vip-{kind}.example.com/v1",
                "api_key": f"sk-vip-{kind}",
                "max_tokens": 8192,
                "context_window_tokens": 65536,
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
    data: dict[str, Any] = {
        "models": {kind: section},
        "features": {"pool_enabled": with_pool},
        "reply_judge": {"enabled": True, "reviewer_count": 2},
        "message_polish": {"enabled": True},
        "search": {"ai_search_enabled": True},
    }
    return Config.from_mapping(data, strict=False)


def test_chat_and_agent_selector_prefers_group_override_over_pool() -> None:
    cfg = _cfg_with_group_override("chat", with_pool=True)
    agent_cfg = _cfg_with_group_override("agent", with_pool=True)
    selector = ModelSelector()

    # 显式群号命中 group_models，优先于默认 pool
    assert (
        selector.select_chat_config(
            cfg.chat_model, group_id=1001, global_enabled=True
        ).model_name
        == "chat-vip"
    )
    assert (
        selector.select_agent_config(
            agent_cfg.agent_model, group_id=1001, global_enabled=True
        ).model_name
        == "agent-vip"
    )
    # 未命中群走默认 pool
    assert (
        selector.select_chat_config(
            cfg.chat_model, group_id=9999, global_enabled=True
        ).model_name
        == "chat-pool-1"
    )
    assert (
        selector.select_agent_config(
            agent_cfg.agent_model, group_id=9999, global_enabled=True
        ).model_name
        == "agent-pool-1"
    )


def test_chat_selector_pool_disabled_no_side_effects() -> None:
    cfg = _cfg_with_group_override("chat", with_pool=False)
    selector = ModelSelector()
    assert (
        selector.select_chat_config(
            cfg.chat_model, group_id=1001, global_enabled=False
        ).model_name
        == "chat-vip"
    )
    assert (
        selector.select_chat_config(cfg.chat_model, group_id=9999, global_enabled=False)
        is cfg.chat_model
    )


@pytest.mark.asyncio
async def test_chat_selector_reads_request_context_when_group_id_omitted() -> None:
    cfg = _cfg_with_group_override("chat", with_pool=False)
    selector = ModelSelector()
    async with RequestContext(request_type="group", group_id=1001):
        assert selector.select_chat_config(cfg.chat_model).model_name == "chat-vip"


def test_summary_resolver_uses_group_override() -> None:
    cfg = _cfg_with_group_override("summary", with_pool=False)
    assert (
        _resolve_summary_model_config(cfg, cfg.agent_model, group_id=1001).model_name
        == "summary-vip"
    )
    assert (
        _resolve_summary_model_config(cfg, cfg.agent_model, group_id=9999).model_name
        == "summary-base"
    )


@pytest.mark.asyncio
async def test_vision_analyzer_resolves_group_model_from_context(
    tmp_path: Path,
) -> None:
    cfg = _cfg_with_group_override("vision")
    img = tmp_path / "a.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\n")
    requester = SimpleNamespace(
        request=AsyncMock(
            return_value={
                "choices": [
                    {
                        "message": {
                            "tool_calls": [
                                {
                                    "function": {
                                        "name": "submit_meme_judgement",
                                        "arguments": '{"is_meme": false, "confidence": 0.1, "reason": "no"}',
                                    }
                                }
                            ]
                        }
                    }
                ]
            }
        )
    )
    analyzer = MultimodalAnalyzer(
        requester=requester,  # type: ignore[arg-type]
        vision_config=cfg.vision_model,
        config_getter=lambda: cfg,
    )
    async with RequestContext(request_type="group", group_id=1001):
        await analyzer.judge_meme_image(str(img))
    assert requester.request.await_args is not None
    assert (
        requester.request.await_args.kwargs["model_config"].model_name == "vision-vip"
    )

    await analyzer.judge_meme_image(str(img))
    assert (
        requester.request.await_args.kwargs["model_config"].model_name == "vision-base"
    )


@pytest.mark.asyncio
async def test_security_and_naga_resolve_group_override() -> None:
    cfg = _cfg_with_group_override("security")
    naga_cfg = _cfg_with_group_override("naga")
    cfg.naga_model = naga_cfg.naga_model

    service = SecurityService(cfg, httpx.AsyncClient())
    service._requester = SimpleNamespace(
        request=AsyncMock(return_value={"choices": [{"message": {"content": "SAFE"}}]})
    )  # type: ignore[assignment]
    try:
        assert await service.detect_injection("hello", group_id=1001) is False
        assert service._requester.request.await_args is not None  # type: ignore[attr-defined]
        assert (
            service._requester.request.await_args.kwargs["model_config"].model_name  # type: ignore[attr-defined]
            == "security-vip"
        )

        # injection response does not mutate shared security_config
        orig_name = service.injection_response_agent.security_config.model_name
        reply_requester = SimpleNamespace(
            request=AsyncMock(
                return_value={"choices": [{"message": {"content": "别闹"}}]}
            )
        )
        service.injection_response_agent = InjectionResponseAgent(
            cfg.security_model,
            reply_requester,  # type: ignore[arg-type]
        )
        assert await service.generate_injection_response("hi", group_id=1001) == "别闹"
        assert (
            reply_requester.request.await_args.kwargs["model_config"].model_name
            == "security-vip"
        )
        assert service.injection_response_agent.security_config.model_name == orig_name

        # naga moderation picks up RequestContext group_id
        service._requester = SimpleNamespace(
            request=AsyncMock(
                return_value={
                    "choices": [
                        {
                            "message": {
                                "tool_calls": [
                                    {
                                        "function": {
                                            "name": "submit_naga_moderation_result",
                                            "arguments": '{"decision":"allow","categories":[],"reason":"ok"}',
                                        }
                                    }
                                ]
                            }
                        }
                    ]
                }
            )
        )  # type: ignore[assignment]
        async with RequestContext(request_type="group", group_id=1001):
            mod = await service.moderate_naga_message(
                message_format="text", content="hi"
            )
        assert mod.model_name == "naga-vip"
    finally:
        await service.http_client.aclose()


def test_historian_worker_resolves_group_model() -> None:
    from Undefined.cognitive.historian.worker import HistorianWorker

    cfg = _cfg_with_group_override("historian")
    worker = HistorianWorker(
        job_queue=SimpleNamespace(),
        vector_store=SimpleNamespace(),
        profile_storage=SimpleNamespace(),
        ai_client=SimpleNamespace(agent_config=cfg.agent_model),
        config_getter=lambda: cfg.cognitive,
        model_config=cfg.historian_model,
    )
    assert (
        worker._resolve_historian_model_config({"group_id": "1001"}).model_name
        == "historian-vip"
    )
    assert (
        worker._resolve_historian_model_config(
            {}, entity_type="group", entity_id="1001"
        ).model_name
        == "historian-vip"
    )
    assert (
        worker._resolve_historian_model_config({"group_id": "9999"}).model_name
        == "historian-base"
    )


@pytest.mark.asyncio
async def test_reply_judge_silent_memory_polish_and_search_route_per_group() -> None:
    # reply_judge
    rj_cfg = _cfg_with_group_override("reply_judge", with_pool=True)
    rj_seen: list[str] = []

    async def rj_req(**kwargs: Any) -> dict[str, Any]:
        rj_seen.append(kwargs["model_config"].model_name)
        return {
            "choices": [
                {
                    "message": {
                        "tool_calls": [
                            {
                                "function": {
                                    "name": "submit_reply_judge_decision",
                                    "arguments": '{"should_reply": true, "confidence": "high", "reason": "ok"}',
                                }
                            }
                        ]
                    }
                }
            ]
        }

    rj_svc = ReplyJudgeService(
        requester=SimpleNamespace(request=rj_req),
        config_getter=lambda: rj_cfg,
    )
    await rj_svc.evaluate(
        current_batch_xml="<msg/>",
        recent_messages=[],
        bot_qq=1,
        group_id=1001,
        group_name="vip",
        sender_id=2,
        sender_name="u",
    )
    assert rj_seen == ["reply_judge-vip", "reply_judge-vip"]

    # silent_memory
    sm_cfg = _cfg_with_group_override("silent_memory", with_pool=True)
    sm_seen: list[str] = []

    async def sm_req(**kwargs: Any) -> dict[str, Any]:
        sm_seen.append(kwargs["model_config"].model_name)
        return {
            "choices": [
                {
                    "message": {
                        "tool_calls": [
                            {
                                "function": {
                                    "name": "submit_silent_memory",
                                    "arguments": '{"observations": [], "memo": ""}',
                                }
                            }
                        ]
                    }
                }
            ]
        }

    sm_svc = SilentMemoryService(
        requester=SimpleNamespace(request=sm_req),
        config_getter=lambda: sm_cfg,
    )
    await sm_svc.process_silent_batch(
        current_batch_xml="<msg/>",
        full_question="hi",
        recent_messages=[],
        context={"group_id": 1001},
        cognitive_service=None,
        end_summaries=[],
    )
    assert sm_seen == ["silent_memory-vip"]

    # message_polish
    mp_cfg = _cfg_with_group_override("message_polish", with_pool=True)
    mp_seen: list[str] = []

    async def mp_req(**kwargs: Any) -> dict[str, Any]:
        mp_seen.append(kwargs["model_config"].model_name)
        return {"choices": [{"message": {"content": "润色后的回复"}}]}

    mp_svc = MessagePolishService(
        requester=SimpleNamespace(request=mp_req),
        config_getter=lambda: mp_cfg,
    )
    await mp_svc.polish("原始回复", context={"request_type": "group", "group_id": 1001})
    assert mp_seen == ["message_polish-vip"]

    # ai_search
    search_cfg = _cfg_with_group_override("search")
    mock_ai = SimpleNamespace(
        runtime_config=search_cfg,
        submit_queued_llm_call=AsyncMock(
            return_value={"choices": [{"message": {"content": "search result"}}]}
        ),
    )
    res = await ai_search_execute(
        {"search_request": "test"},
        {"runtime_config": search_cfg, "ai_client": mock_ai, "group_id": 1001},
    )
    assert res == "search result"
    assert mock_ai.submit_queued_llm_call.await_args is not None
    assert (
        mock_ai.submit_queued_llm_call.await_args.kwargs["model_config"].model_name
        == "search-vip"
    )


@pytest.mark.asyncio
async def test_vision_cache_scoped_by_resolved_model() -> None:
    cfg = _cfg_with_group_override("vision")
    seen: list[str] = []

    async def fake_request(**kwargs: Any) -> dict[str, Any]:
        model_name = kwargs["model_config"].model_name
        seen.append(model_name)
        return {
            "choices": [{"message": {"content": f"【描述】from-{model_name}\n【OCR】"}}]
        }

    analyzer = MultimodalAnalyzer(
        requester=SimpleNamespace(request=fake_request),  # type: ignore[arg-type]
        vision_config=cfg.vision_model,
    )
    res_vip = await analyzer.analyze(
        "data:image/png;base64,iVBORw0KGgo=", "image", group_id=1001
    )
    res_base = await analyzer.analyze(
        "data:image/png;base64,iVBORw0KGgo=", "image", group_id=2002
    )
    res_vip_cached = await analyzer.analyze(
        "data:image/png;base64,iVBORw0KGgo=", "image", group_id=1001
    )
    assert "from-vision-vip" in res_vip["description"]
    assert "from-vision-base" in res_base["description"]
    assert "from-vision-vip" in res_vip_cached["description"]
    assert seen == ["vision-vip", "vision-base"]


@pytest.mark.asyncio
async def test_message_polish_respects_explicit_channel_and_request_context() -> None:
    cfg = Config.from_mapping(
        {
            "models": {
                "chat": {
                    "api_url": "https://api.example.com/v1",
                    "api_key": "sk-chat",
                    "model_name": "chat-base",
                },
                "message_polish": {
                    "api_url": "https://api.example.com/v1",
                    "api_key": "sk-mp",
                    "model_name": "mp-base",
                    "group_models": [
                        {"group_ids": [1001], "model_name": "mp-group-1001"}
                    ],
                },
            },
            "message_polish": {
                "enabled": True,
                "mode": "blacklist",
                "blocked_group_ids": [2002],
                "blocked_private_ids": [3003],
            },
        },
        strict=False,
    )
    seen: list[str] = []

    async def mp_req(**kwargs: Any) -> dict[str, Any]:
        seen.append(kwargs["model_config"].model_name)
        return {"choices": [{"message": {"content": "润色后内容"}}]}

    svc = MessagePolishService(
        requester=SimpleNamespace(request=mp_req),
        config_getter=lambda: cfg,
    )

    # 群 1001 上下文下通过 channel="qq_private" 发给被拉黑私聊 3003 -> 应被私聊黑名单跳过
    skipped = await svc.polish(
        "原文",
        channel="qq_private",
        context={"request_type": "group", "group_id": 1001, "user_id": 3003},
    )
    assert skipped == "原文"
    assert seen == []

    # 群 1001 上下文下发给允许的私聊 4004 -> 应走私聊模型 mp-base，不走群 1001 的 group_models
    polished_priv = await svc.polish(
        "原文",
        channel="qq_private",
        context={"request_type": "group", "group_id": 1001, "user_id": 4004},
    )
    assert polished_priv == "润色后内容"
    assert seen == ["mp-base"]

    # 未在 context 显式传 group_id 时，群聊维度回退 RequestContext.current()
    async with RequestContext(request_type="group", group_id=1001):
        polished_ctx = await svc.polish("原文", channel="qq_group", context={})
    assert polished_ctx == "润色后内容"
    assert seen == ["mp-base", "mp-group-1001"]
