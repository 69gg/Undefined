from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any, cast

import pytest
from aiohttp import web

from Undefined.api import RuntimeAPIContext, RuntimeAPIServer
from Undefined.api.routes import system as runtime_api_system


@pytest.mark.asyncio
async def test_runtime_internal_probe_includes_chat_model_transport_fields() -> None:
    context = RuntimeAPIContext(
        config_getter=lambda: SimpleNamespace(
            api=SimpleNamespace(
                enabled=True,
                host="127.0.0.1",
                port=8788,
                auth_key="changeme",
                openapi_enabled=True,
            ),
            chat_model=SimpleNamespace(
                model_name="gpt-5.4",
                api_url="https://api.example.com/v1",
                api_mode="responses",
                thinking_enabled=False,
                thinking_param_enabled=False,
                thinking_tool_call_compat=True,
                responses_tool_choice_compat=False,
                responses_force_stateless_replay=False,
                prompt_cache_enabled=True,
                stream_enabled=True,
                reasoning_enabled=True,
                reasoning_effort="high",
            ),
            search_model=SimpleNamespace(
                model_name="web-search-model",
                api_url="https://search.example/v1",
                thinking_enabled=False,
                thinking_param_enabled=True,
                prompt_cache_enabled=True,
                stream_enabled=True,
                reasoning_enabled=True,
                reasoning_effort="low",
            ),
            embedding_model=SimpleNamespace(
                model_name="text-embedding-3-small",
                api_url="https://api.example.com/v1",
            ),
        ),
        onebot=SimpleNamespace(connection_status=lambda: {}),
        ai=SimpleNamespace(memory_storage=None),
        command_dispatcher=SimpleNamespace(),
        queue_manager=SimpleNamespace(snapshot=lambda: {}),
        history_manager=SimpleNamespace(),
    )
    server = RuntimeAPIServer(context, host="127.0.0.1", port=8788)

    request = cast(web.Request, cast(Any, SimpleNamespace()))
    response = await server._internal_probe_handler(request)
    response_text = response.text
    assert response_text is not None
    payload = json.loads(response_text)

    chat_model = payload["models"]["chat_model"]
    assert chat_model == {
        "model_name": "gpt-5.4",
        "api_url": "https://api.example.com/...",
        "api_mode": "responses",
        "thinking_enabled": False,
        "thinking_param_enabled": False,
        "thinking_tool_call_compat": True,
        "responses_tool_choice_compat": False,
        "responses_force_stateless_replay": False,
        "prompt_cache_enabled": True,
        "stream_enabled": True,
        "reasoning_enabled": True,
        "reasoning_effort": "high",
    }
    assert payload["models"]["embedding_model"] == {
        "model_name": "text-embedding-3-small",
        "api_url": "https://api.example.com/...",
    }
    assert payload["models"]["search_model"] == {
        "model_name": "web-search-model",
        "api_url": "https://search.example/...",
        "thinking_enabled": False,
        "thinking_param_enabled": True,
        "prompt_cache_enabled": True,
        "stream_enabled": True,
        "reasoning_enabled": True,
        "reasoning_effort": "low",
    }


@pytest.mark.asyncio
async def test_runtime_internal_probe_includes_group_superadmin_queue_snapshot() -> (
    None
):
    context = RuntimeAPIContext(
        config_getter=lambda: SimpleNamespace(
            api=SimpleNamespace(
                enabled=True,
                host="127.0.0.1",
                port=8788,
                auth_key="changeme",
                openapi_enabled=True,
            ),
            chat_model=SimpleNamespace(
                model_name="gpt-5.4",
                api_url="https://api.example.com/v1",
                api_mode="responses",
                thinking_enabled=False,
                thinking_tool_call_compat=True,
                responses_tool_choice_compat=False,
                responses_force_stateless_replay=False,
                reasoning_enabled=True,
                reasoning_effort="high",
            ),
        ),
        onebot=SimpleNamespace(connection_status=lambda: {}),
        ai=SimpleNamespace(memory_storage=None),
        command_dispatcher=SimpleNamespace(),
        queue_manager=SimpleNamespace(
            snapshot=lambda: {
                "totals": {
                    "retry": 1,
                    "superadmin": 2,
                    "group_superadmin": 3,
                    "private": 4,
                    "group_mention": 5,
                    "group_normal": 6,
                    "background": 7,
                }
            }
        ),
        history_manager=SimpleNamespace(),
    )
    server = RuntimeAPIServer(context, host="127.0.0.1", port=8788)

    request = cast(web.Request, cast(Any, SimpleNamespace()))
    response = await server._internal_probe_handler(request)
    response_text = response.text
    assert response_text is not None
    payload = json.loads(response_text)

    assert payload["queues"]["totals"]["group_superadmin"] == 3


@pytest.mark.asyncio
async def test_runtime_internal_probe_includes_scheduler_summary() -> None:
    scheduler = SimpleNamespace(
        clock_running=True,
        list_tasks=lambda: {
            "task_daily": {"cron": "0 9 * * *"},
            "task_weekly": {"cron": "0 8 * * 1"},
        },
    )
    context = RuntimeAPIContext(
        config_getter=lambda: SimpleNamespace(
            api=SimpleNamespace(
                enabled=True,
                host="127.0.0.1",
                port=8788,
                auth_key="changeme",
                openapi_enabled=True,
            ),
            chat_model=SimpleNamespace(
                model_name="gpt-5.4",
                api_url="https://api.example.com/v1",
                api_mode="responses",
                thinking_enabled=False,
                thinking_tool_call_compat=True,
                responses_tool_choice_compat=False,
                responses_force_stateless_replay=False,
                reasoning_enabled=True,
                reasoning_effort="high",
            ),
        ),
        onebot=SimpleNamespace(connection_status=lambda: {}),
        ai=SimpleNamespace(memory_storage=None),
        command_dispatcher=SimpleNamespace(),
        queue_manager=SimpleNamespace(snapshot=lambda: {}),
        history_manager=SimpleNamespace(),
        scheduler=scheduler,
    )
    server = RuntimeAPIServer(context, host="127.0.0.1", port=8788)

    response = await server._internal_probe_handler(
        cast(web.Request, cast(Any, SimpleNamespace()))
    )
    response_text = response.text
    assert response_text is not None
    payload = json.loads(response_text)

    assert payload["scheduler"] == {
        "available": True,
        "count": 2,
        "running": True,
    }


@pytest.mark.asyncio
async def test_runtime_internal_probe_includes_all_skill_directory_summaries() -> None:
    class FakeCommandRegistry:
        def __init__(self, commands: list[Any]) -> None:
            self._commands = commands

        def list_commands(self, *, include_hidden: bool = False) -> list[Any]:
            if include_hidden:
                return self._commands
            return [command for command in self._commands if command.show_in_help]

    tool_registry = SimpleNamespace(
        _items={
            "get_current_time": SimpleNamespace(loaded=False),
            "messages.send_message": SimpleNamespace(loaded=True),
        },
        get_stats=lambda: {
            "messages.send_message": SimpleNamespace(count=3, success=2, failure=1)
        },
    )
    agent_registry = SimpleNamespace(
        _items={"web_agent": SimpleNamespace(loaded=False)},
        get_stats=lambda: {},
    )
    anthropic_registry = SimpleNamespace(
        _items={"code-review": SimpleNamespace()},
        get_stats=lambda: {},
    )
    pipeline_registry = SimpleNamespace(
        _items_lock=asyncio.Lock(),
        _items={
            "github": SimpleNamespace(order=30, description="GitHub repo cards"),
            "arxiv": SimpleNamespace(order=10, description="arXiv papers"),
        },
        _watch_task=None,
    )
    command_dispatcher = SimpleNamespace(
        command_registry=FakeCommandRegistry(
            [
                SimpleNamespace(
                    name="help",
                    handler=None,
                    aliases=[],
                    subcommands={},
                    permission="public",
                    allow_in_private=True,
                    show_in_help=True,
                ),
                SimpleNamespace(
                    name="faq",
                    handler=object(),
                    aliases=["f"],
                    subcommands={"ls": object(), "view": object()},
                    permission="public",
                    allow_in_private=False,
                    show_in_help=True,
                ),
            ]
        )
    )
    context = RuntimeAPIContext(
        config_getter=lambda: SimpleNamespace(
            api=SimpleNamespace(
                enabled=True,
                host="127.0.0.1",
                port=8788,
                auth_key="changeme",
                openapi_enabled=True,
            ),
            chat_model=SimpleNamespace(
                model_name="gpt-5.4",
                api_url="https://api.example.com/v1",
                api_mode="responses",
                thinking_enabled=False,
                thinking_tool_call_compat=True,
                responses_tool_choice_compat=False,
                responses_force_stateless_replay=False,
                reasoning_enabled=True,
                reasoning_effort="high",
            ),
        ),
        onebot=SimpleNamespace(connection_status=lambda: {}),
        ai=SimpleNamespace(
            memory_storage=None,
            tool_registry=tool_registry,
            agent_registry=agent_registry,
            anthropic_skill_registry=anthropic_registry,
        ),
        command_dispatcher=command_dispatcher,
        queue_manager=SimpleNamespace(snapshot=lambda: {}),
        history_manager=SimpleNamespace(),
        pipeline_registry=pipeline_registry,
    )
    server = RuntimeAPIServer(context, host="127.0.0.1", port=8788)

    request = cast(web.Request, cast(Any, SimpleNamespace()))
    response = await server._internal_probe_handler(request)
    response_text = response.text
    assert response_text is not None
    payload = json.loads(response_text)

    skills = payload["skills"]
    assert skills["tools"]["count"] == 2
    assert skills["toolsets"]["count"] == 1
    assert skills["toolsets"]["categories"] == [
        {"name": "messages", "count": 1, "loaded": 1}
    ]
    assert skills["agents"]["count"] == 1
    assert skills["pipelines"]["count"] == 2
    assert [item["name"] for item in skills["pipelines"]["items"]] == [
        "arxiv",
        "github",
    ]
    assert skills["commands"]["count"] == 2
    assert skills["commands"]["aliases"] == 1
    assert skills["commands"]["subcommands"] == 2
    assert skills["anthropic_skills"]["loaded"] == 1


@pytest.mark.asyncio
async def test_runtime_external_probe_skips_naga_model_when_integration_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _fake_probe_http_endpoint(**kwargs: Any) -> dict[str, Any]:
        return {
            "name": kwargs["name"],
            "status": "ok",
            "url": "https://api.example.com/...",
            "http_status": 200,
            "latency_ms": 1.0,
            "model_name": kwargs.get("model_name", ""),
        }

    async def _fake_probe_ws_endpoint(_: str) -> dict[str, Any]:
        return {
            "name": "onebot_ws",
            "status": "ok",
            "host": "127.0.0.1",
            "port": 3001,
            "latency_ms": 1.0,
        }

    monkeypatch.setattr(
        runtime_api_system, "_probe_http_endpoint", _fake_probe_http_endpoint
    )
    monkeypatch.setattr(
        runtime_api_system, "_probe_ws_endpoint", _fake_probe_ws_endpoint
    )

    context = RuntimeAPIContext(
        config_getter=lambda: SimpleNamespace(
            api=SimpleNamespace(
                enabled=True,
                host="127.0.0.1",
                port=8788,
                auth_key="changeme",
                openapi_enabled=True,
            ),
            nagaagent_mode_enabled=False,
            naga=SimpleNamespace(enabled=False),
            chat_model=SimpleNamespace(
                model_name="chat",
                api_url="https://api.example.com/v1",
                api_key="k1",
            ),
            vision_model=SimpleNamespace(
                model_name="vision",
                api_url="https://api.example.com/v1",
                api_key="k2",
            ),
            security_model=SimpleNamespace(
                model_name="security",
                api_url="https://api.example.com/v1",
                api_key="k3",
            ),
            naga_model=SimpleNamespace(
                model_name="naga",
                api_url="https://api.example.com/v1",
                api_key="k4",
            ),
            agent_model=SimpleNamespace(
                model_name="agent",
                api_url="https://api.example.com/v1",
                api_key="k5",
            ),
            search_model=SimpleNamespace(
                model_name="search-model",
                api_url="https://search.example/v1",
                api_key="k55",
            ),
            embedding_model=SimpleNamespace(
                model_name="embed",
                api_url="https://api.example.com/v1",
                api_key="k6",
            ),
            rerank_model=SimpleNamespace(
                model_name="rerank",
                api_url="https://api.example.com/v1",
                api_key="k7",
            ),
            onebot_ws_url="ws://127.0.0.1:3001",
        ),
        onebot=SimpleNamespace(connection_status=lambda: {}),
        ai=SimpleNamespace(memory_storage=None),
        command_dispatcher=SimpleNamespace(),
        queue_manager=SimpleNamespace(snapshot=lambda: {}),
        history_manager=SimpleNamespace(),
    )
    server = RuntimeAPIServer(context, host="127.0.0.1", port=8788)

    request = cast(web.Request, cast(Any, SimpleNamespace()))
    response = await server._external_probe_handler(request)
    response_text = response.text
    assert response_text is not None
    payload = json.loads(response_text)

    naga_probe = next(
        item for item in payload["results"] if item["name"] == "naga_model"
    )
    assert naga_probe == {
        "name": "naga_model",
        "status": "skipped",
        "reason": "naga_integration_disabled",
        "model_name": "naga",
    }
    search_probe = next(
        item for item in payload["results"] if item["name"] == "search_model"
    )
    assert search_probe["status"] == "ok"
    assert search_probe["model_name"] == "search-model"
