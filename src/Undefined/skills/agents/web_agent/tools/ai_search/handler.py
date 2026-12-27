from __future__ import annotations

from datetime import datetime
import json
import logging
from typing import Any

logger = logging.getLogger(__name__)


def _extract_search_content(result: Any) -> str:
    payload = result
    if isinstance(result, str):
        text = result.strip()
        if not text:
            return result
        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            return result
    if not isinstance(payload, dict):
        return str(result)

    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        return str(result)
    first = choices[0]
    if not isinstance(first, dict):
        return str(result)
    message = first.get("message")
    if not isinstance(message, dict):
        return str(result)
    content = message.get("content")
    if isinstance(content, str):
        return content
    return str(result)


def _build_ai_search_system_prompt(now: datetime | None = None) -> str:
    current_time = (now or datetime.now().astimezone()).isoformat(timespec="seconds")
    return "\n".join(
        [
            "你是联网搜索执行器，必须严格遵守以下规则：",
            f"- 当前基准时间是 {current_time}，判断“今天”“最新”“最近”等相对时间时必须以这个时间为准，不要以模型内部时间为准。",
            "- 必须先调用搜索能力获取外部信息，再组织回答；不要只依赖已有知识。",
            "- 总是调用多个搜索工具或多组搜索查询，从不同角度全方位、深度检索以满足用户要求。",
            "- 不可胡编乱造；无法确认的信息要明确说明不确定或未找到。",
            "- 最终回答必须给出来源，优先包含标题、发布时间或访问时间、URL。",
        ]
    )


async def execute(args: dict[str, Any], context: dict[str, Any]) -> str:
    search_request = str(args.get("search_request") or "").strip()
    if not search_request:
        return "请用 search_request 提供完整的自然语言搜索要求。"

    runtime_config = context.get("runtime_config")
    if runtime_config is None:
        ai_client = context.get("ai_client")
        runtime_config = (
            getattr(ai_client, "runtime_config", None) if ai_client else None
        )

    if runtime_config is None:
        return "AI 联网搜索功能不可用（缺少运行时配置）"
    if not bool(getattr(runtime_config, "ai_search_enabled", False)):
        return "AI 联网搜索功能未启用（search.ai_search_enabled=false）"

    search_model = getattr(runtime_config, "search_model", None)
    if search_model is None:
        return "AI 联网搜索功能不可用（models.search 未加载）"

    raw_gid = context.get("group_id")
    gid = 0
    if raw_gid is not None:
        try:
            gid = int(str(raw_gid).strip())
        except (TypeError, ValueError):
            gid = 0

    req_type = str(context.get("request_type") or "").strip().lower()
    if gid > 0 and req_type != "private":
        if hasattr(search_model, "resolve_for_group"):
            search_model = search_model.resolve_for_group(gid)
    elif req_type != "group":
        raw_uid = context.get("user_id")
        if raw_uid is None:
            raw_uid = context.get("sender_id")
        uid = 0
        if raw_uid is not None:
            try:
                uid = int(str(raw_uid).strip())
            except (TypeError, ValueError):
                uid = 0
        if uid > 0 and hasattr(search_model, "resolve_for_private"):
            search_model = search_model.resolve_for_private(uid)

    missing = [
        key
        for key in ("api_url", "api_key", "model_name")
        if not str(getattr(search_model, key, "") or "").strip()
    ]
    if missing:
        return f"联网搜索模型配置不完整：缺少 models.search.{', models.search.'.join(missing)}"

    ai_client = context.get("ai_client")
    if ai_client is None:
        return "AI 联网搜索功能不可用（缺少 AI client）"

    messages = [
        {"role": "system", "content": _build_ai_search_system_prompt()},
        {"role": "user", "content": search_request},
    ]

    try:
        result = await ai_client.submit_queued_llm_call(
            model_config=search_model,
            messages=messages,
            call_type="agent_tool:ai_search",
            max_tokens=getattr(search_model, "max_tokens", 8192),
        )
    except Exception as exc:
        logger.exception("[ai_search] 搜索失败: %s", exc)
        return "AI 联网搜索失败，请稍后重试"

    return _extract_search_content(result)
