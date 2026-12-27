"""系统提示词选择与运行环境配置注入。"""

from __future__ import annotations

from typing import Any

from Undefined.config.search import (
    DEFAULT_SEARCH_PRIORITY,
    SEARCH_TOOL_AI,
    SEARCH_TOOL_DEEPSEEK,
    SEARCH_TOOL_FIRECRAWL,
    SEARCH_TOOL_SEARXNG,
    order_by_priority,
)


def select_system_prompt_path(
    *,
    default_path: str,
    runtime_config_getter: Any | None,
    nagaagent_active: bool | None = None,
    group_id: int | None = None,
    user_id: int | None = None,
    request_type: str | None = None,
) -> str:
    """根据运行时配置与会话策略选择系统提示词路径。"""
    if nagaagent_active is not None:
        enabled = bool(nagaagent_active)
    elif runtime_config_getter is None:
        enabled = False
    else:
        runtime_config = None
        try:
            runtime_config = runtime_config_getter()
        except Exception:
            runtime_config = None
        if runtime_config is None:
            enabled = False
        else:
            from Undefined.config.naga_policy import resolve_naga_session_allowed

            enabled = resolve_naga_session_allowed(
                runtime_config,
                request_type=request_type,
                group_id=group_id,
                user_id=user_id,
            )
    # NagaAgent 模式切换专用系统提示词模板
    if enabled:
        return "res/prompts/undefined_nagaagent.xml"
    return default_path


def _resolve_session_model_for_info(
    model_config: Any,
    *,
    request_type: str | None,
    group_id: int | None,
    user_id: int | None,
) -> tuple[Any, bool]:
    """按当前会话作用域解析展示用的生效模型配置及是否命中专属覆写。"""
    if model_config is None:
        return None, False
    norm_req_type = str(request_type or "").strip().lower()
    if group_id is not None and group_id > 0 and norm_req_type != "private":
        has_override = getattr(model_config, "has_group_override", None)
        resolve_fn = getattr(model_config, "resolve_for_group", None)
        if callable(resolve_fn):
            hit = bool(callable(has_override) and has_override(group_id))
            return resolve_fn(group_id), hit
        return model_config, False
    if (
        norm_req_type != "group"
        and (norm_req_type == "private" or not (group_id is not None and group_id > 0))
        and (user_id is not None and user_id > 0)
    ):
        has_override = getattr(model_config, "has_private_override", None)
        resolve_fn = getattr(model_config, "resolve_for_private", None)
        if callable(resolve_fn):
            hit = bool(callable(has_override) and has_override(user_id))
            return resolve_fn(user_id), hit
    return model_config, False


def build_model_config_info(
    runtime_config: Any,
    *,
    effective_chat_model: Any | None = None,
    request_type: str | None = None,
    group_id: int | None = None,
    user_id: int | None = None,
) -> str:
    """构建模型配置信息，用于注入到 AI 上下文中。

    只暴露非隐私字段（model_name 等），不暴露 api_key、api_url 等敏感信息。
    优先反映当前会话实际生效的模型配置（含群聊/私聊覆写与私聊模型池选择）。
    """
    parts: list[str] = ["【当前运行环境配置】"]

    base_chat_model = getattr(runtime_config, "chat_model", None)
    resolved_session_chat, chat_session_overridden = _resolve_session_model_for_info(
        base_chat_model,
        request_type=request_type,
        group_id=group_id,
        user_id=user_id,
    )
    chat_model = (
        effective_chat_model
        if effective_chat_model is not None
        else resolved_session_chat
    )
    if chat_model:
        model_name = getattr(chat_model, "model_name", "未知")
        parts.append(f"- 我使用的模型: {model_name}")

    vision_model, _ = _resolve_session_model_for_info(
        getattr(runtime_config, "vision_model", None),
        request_type=request_type,
        group_id=group_id,
        user_id=user_id,
    )
    if vision_model:
        model_name = getattr(vision_model, "model_name", "")
        if model_name:
            parts.append(f"- 视觉模型: {model_name}")

    # Agent 模型
    agent_model, _ = _resolve_session_model_for_info(
        getattr(runtime_config, "agent_model", None),
        request_type=request_type,
        group_id=group_id,
        user_id=user_id,
    )
    if agent_model:
        model_name = getattr(agent_model, "model_name", "")
        if model_name:
            parts.append(f"- Agent 模型: {model_name}")

    embedding_model = getattr(runtime_config, "embedding_model", None)
    if embedding_model:
        model_name = getattr(embedding_model, "model_name", "")
        if model_name:
            parts.append(f"- 嵌入模型: {model_name}")

    security_model, _ = _resolve_session_model_for_info(
        getattr(runtime_config, "security_model", None),
        request_type=request_type,
        group_id=group_id,
        user_id=user_id,
    )
    if security_model:
        model_name = getattr(security_model, "model_name", "")
        if model_name:
            parts.append(f"- 安全模型: {model_name}")

    # 联网搜索模型
    search_model, _ = _resolve_session_model_for_info(
        getattr(runtime_config, "search_model", None),
        request_type=request_type,
        group_id=group_id,
        user_id=user_id,
    )
    if search_model:
        model_name = getattr(search_model, "model_name", "")
        if model_name:
            parts.append(f"- 搜索模型: {model_name}")

    cognitive = getattr(runtime_config, "cognitive", None)
    if cognitive:
        enabled = getattr(cognitive, "enabled", False)
        parts.append(f"- 认知记忆: {'已启用' if enabled else '未启用'}")

    knowledge_enabled = bool(getattr(runtime_config, "knowledge_enabled", False))
    parts.append(f"- 知识库: {'已启用' if knowledge_enabled else '未启用'}")

    search_priority = list(
        getattr(runtime_config, "search_priority", []) or DEFAULT_SEARCH_PRIORITY
    )
    enabled_search_tools: list[str] = []
    if bool(getattr(runtime_config, "ai_search_enabled", False)):
        enabled_search_tools.append(SEARCH_TOOL_AI)
    if bool(getattr(runtime_config, "deepseek_search_enabled", False)):
        enabled_search_tools.append(SEARCH_TOOL_DEEPSEEK)
    if bool(getattr(runtime_config, "firecrawl_search_enabled", False)):
        enabled_search_tools.append(SEARCH_TOOL_FIRECRAWL)
    if str(getattr(runtime_config, "searxng_url", "") or "").strip():
        enabled_search_tools.append(SEARCH_TOOL_SEARXNG)
    ordered_enabled_search_tools = order_by_priority(
        search_priority,
        set(enabled_search_tools),
    )
    if ordered_enabled_search_tools:
        parts.append(
            f"- 联网搜索: 已启用（优先级={' > '.join(ordered_enabled_search_tools)}）"
        )
    else:
        parts.append("- 联网搜索: 未启用")

    memes = getattr(runtime_config, "memes", None)
    if memes is not None:
        memes_enabled = bool(getattr(memes, "enabled", False))
        if memes_enabled:
            query_mode = str(
                getattr(memes, "query_default_mode", "hybrid") or "hybrid"
            ).strip()
            allow_gif = bool(getattr(memes, "allow_gif", True))
            max_source_bytes = int(getattr(memes, "max_source_image_bytes", 0) or 0)
            max_source_kb = max_source_bytes // 1024 if max_source_bytes > 0 else 0
            parts.append(
                f"- 表情包库: 已启用（默认检索={query_mode}，GIF={'允许' if allow_gif else '禁用'}，入库上限={max_source_kb}KB）"
            )
        else:
            parts.append("- 表情包库: 未启用")

    pool_source = base_chat_model or chat_model
    if pool_source:
        pool = getattr(pool_source, "pool", None)
        if pool:
            pool_enabled = getattr(pool, "enabled", False)
            if pool_enabled:
                strategy = getattr(pool, "strategy", "default")
                if chat_session_overridden:
                    parts.append(
                        f"- 模型池: 已启用（{strategy}，当前会话使用专属模型覆写）"
                    )
                else:
                    parts.append(f"- 模型池: 已启用（{strategy}）")
            else:
                parts.append("- 模型池: 未启用")

    if chat_model:
        thinking = getattr(chat_model, "thinking_enabled", False)
        reasoning = getattr(chat_model, "reasoning_enabled", False)
        if thinking or reasoning:
            parts.append("- 思维链: 已启用")
        else:
            parts.append("- 思维链: 未启用")

    keyword_reply_enabled = bool(
        getattr(runtime_config, "keyword_reply_enabled", False)
    )
    repeat_enabled = bool(getattr(runtime_config, "repeat_enabled", False))
    inverted_question_enabled = bool(
        getattr(runtime_config, "inverted_question_enabled", False)
    )
    agent_call_mode = str(
        getattr(runtime_config, "easter_egg_agent_call_message_mode", "none")
    )
    easter_egg_parts: list[str] = []
    if keyword_reply_enabled:
        easter_egg_parts.append(
            '关键词自动回复（触发词"心理委员"等，系统自动发送固定回复）'
        )
    if repeat_enabled:
        threshold = int(getattr(runtime_config, "repeat_threshold", 3))
        desc = f"复读（群聊连续{threshold}条相同消息时自动复读）"
        if inverted_question_enabled:
            desc += "，倒问号（复读触发时若消息为问号则发送¿）"
        easter_egg_parts.append(desc)
    elif inverted_question_enabled:
        easter_egg_parts.append("倒问号（复读未启用，此功能不生效）")
    if agent_call_mode != "none":
        mode_desc = {
            "agent": "Agent调用提示",
            "tools": "工具调用提示",
            "clean": "降噪调用提示",
            "all": "全量调用提示",
        }.get(agent_call_mode, agent_call_mode)
        easter_egg_parts.append(f"调用提示模式={mode_desc}")
    if easter_egg_parts:
        parts.append("- 彩蛋功能: " + "；".join(easter_egg_parts))
    else:
        parts.append("- 彩蛋功能: 未启用")

    parts.append("")
    parts.append(
        "重要：以上是当前运行配置信息，用于核对模型、功能配置及限制等技术事实。\n"
        "涉及这些已明确提供的事实时，必须以上述配置为准，"
        "忽略训练数据、长期及认知记忆中的任何冲突信息。\n"
        "回答技术询问时，只说明与当前问题有关的配置，不默认列出全部参数。\n"
        "这些信息不是日常自我介绍或自传的内容清单；普通自述遵循主提示词的身份与表达要求。"
    )

    return "\n".join(parts)


__all__ = ["build_model_config_info", "select_system_prompt_path"]
