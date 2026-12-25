import asyncio
from typing import Any, Dict
import logging

from Undefined.attachments import (
    dispatch_pending_file_sends,
    render_message_with_pic_placeholders,
    scope_from_context,
)
from Undefined.utils.message_targets import (
    DeliveryAddress,
    parse_delivery_address,
    parse_positive_int,
    resolve_delivery_address,
)
from Undefined.skills.toolsets.messages.context_utils import (
    handle_delivery_uncertain,
    file_transfer_error_dispatched_count,
    file_transfer_error_message,
    is_delivery_uncertain_error,
    mark_message_sent,
    normalize_sent_message_id,
    parse_reply_to,
)
from Undefined.skills.shared import private_access_error

logger = logging.getLogger(__name__)


def _resolve_target(
    args: Dict[str, Any], context: Dict[str, Any]
) -> tuple[DeliveryAddress | None, str | None]:
    return resolve_delivery_address(args, context)


def _is_current_group_target(context: Dict[str, Any], target_id: int) -> bool:
    context_group_id, _ = parse_positive_int(context.get("group_id"), "group_id")
    return context_group_id == target_id


def _is_current_private_target(context: Dict[str, Any], target_id: int) -> bool:
    context_user_id, _ = parse_positive_int(context.get("user_id"), "user_id")
    return context_user_id == target_id


def _get_context_group_id(context: Dict[str, Any]) -> int | None:
    group_id, _ = parse_positive_int(context.get("group_id"), "group_id")
    return group_id


def _group_access_error(runtime_config: Any, target_id: int) -> str:
    reason_getter = getattr(runtime_config, "group_access_denied_reason", None)
    reason = reason_getter(target_id) if callable(reason_getter) else None
    if reason == "blacklist":
        return (
            f"发送失败：目标群 {target_id} 在黑名单内（access.blocked_group_ids），"
            "已被访问控制拦截"
        )
    return (
        f"发送失败：目标群 {target_id} 不在允许列表内（access.allowed_group_ids），"
        "已被访问控制拦截"
    )


def _format_send_success(message_id: Any) -> str:
    resolved_message_id = normalize_sent_message_id(message_id)
    if resolved_message_id is not None:
        return f"消息已发送（message_id={resolved_message_id}）"
    return "消息已发送"


async def execute(args: Dict[str, Any], context: Dict[str, Any]) -> str:
    """发送消息，支持群聊/私聊与 CQ 码格式"""
    request_id = str(context.get("request_id", "-"))
    message = str(args.get("message", ""))
    if not message:
        logger.warning("[发送消息] 收到空消息请求")
        return "消息内容不能为空"

    if context.get("logical_identity") and not any(
        args.get(key) is not None
        for key in ("address", "target_type", "target_id", "group_id", "user_id")
    ):
        session_send = context.get("session_send_callback")
        if not callable(session_send):
            return "发送失败：当前逻辑会话不可用"
        polish_cb = context.get("polish_message_callback")
        if callable(polish_cb):
            try:
                polished = await polish_cb(message, context=context, channel="logical")
                if isinstance(polished, str) and polished:
                    message = polished
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning(
                    "[逻辑会话] 消息润色回调失败，回退原文: request_id=%s err=%s",
                    request_id,
                    exc,
                )
        try:
            await session_send(message)
        except Exception as exc:
            logger.warning("[逻辑会话] 发送失败: %s", type(exc).__name__)
            return "发送失败：当前逻辑会话输出失败"
        mark_message_sent(context)
        return "消息已排队"

    runtime_config = context.get("runtime_config")

    send_message_callback = context.get("send_message_callback")
    send_private_message_callback = context.get("send_private_message_callback")
    sender = context.get("sender")

    target, target_error = _resolve_target(args, context)
    if target_error or target is None:
        logger.warning(
            "[发送消息] 目标解析失败: request_id=%s err=%s", request_id, target_error
        )
        return f"发送失败：{target_error or '目标参数错误'}"

    target_type, target_id = target.target_type, target.target_id
    reply_to_id, reply_error = parse_reply_to(
        args.get("reply_to"),
        channel=target.channel,
    )
    if reply_error:
        return f"发送失败：{reply_error}"
    logger.debug(
        "[发送消息] request_id=%s address=%s",
        request_id,
        target.canonical,
    )

    if runtime_config is not None:
        if target_type == "group" and not runtime_config.is_group_allowed(target_id):
            return _group_access_error(runtime_config, target_id)
        if target_type == "private" and not runtime_config.is_private_allowed(
            target_id
        ):
            return private_access_error(runtime_config, target_id)

    attachment_registry = context.get("attachment_registry")
    scope_key = scope_from_context(context)
    polish_cb = context.get("polish_message_callback")
    if callable(polish_cb) and (
        "<pic" in message.lower() or "<attachment" in message.lower()
    ):
        try:
            await render_message_with_pic_placeholders(
                message,
                registry=attachment_registry,
                scope_key=scope_key,
                strict=True,
            )
        except Exception as exc:
            logger.warning(
                "[发送消息] 图片内嵌渲染失败: request_id=%s err=%s", request_id, exc
            )
            return f"发送失败：{exc}"
    if callable(polish_cb):
        polish_channel = (
            "wechat"
            if target.channel == "wechat"
            else ("qq_group" if target_type == "group" else "qq_private")
        )
        if (
            context.get("webui_session")
            and target.channel != "wechat"
            and target_type == "private"
            and _is_current_private_target(context, target_id)
        ):
            polish_channel = "webui"
        polish_context = dict(context)
        if target_type == "group":
            polish_context["request_type"] = "group"
            polish_context["is_private_chat"] = False
            polish_context["group_id"] = target_id
        else:
            polish_context["request_type"] = "private"
            polish_context["is_private_chat"] = True
            polish_context["user_id"] = target_id
            polish_context.pop("group_id", None)
        try:
            polished = await polish_cb(
                message, context=polish_context, channel=polish_channel
            )
            if isinstance(polished, str) and polished:
                message = polished
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning(
                "[发送消息] 消息润色回调失败，回退原文: request_id=%s err=%s",
                request_id,
                exc,
            )

    try:
        rendered = await render_message_with_pic_placeholders(
            message,
            registry=attachment_registry,
            scope_key=scope_key,
            strict=True,
        )
    except Exception as exc:
        logger.warning(
            "[发送消息] 图片内嵌渲染失败: request_id=%s err=%s", request_id, exc
        )
        return f"发送失败：{exc}"
    message = rendered.delivery_text
    history_message = rendered.history_text
    history_attachments = list(rendered.attachments)
    has_delivery_message = bool(message.strip())
    pending_file_count = len(rendered.pending_file_sends)
    if not has_delivery_message and pending_file_count == 0:
        return "消息内容不能为空"

    if sender:
        try:
            logger.info("[发送消息] 准备发送到 %s: %s", target.canonical, message[:100])
            send_kwargs: dict[str, Any] = {
                "reply_to": reply_to_id,
                "preferred_temp_group_id": _get_context_group_id(context),
                "history_message": history_message,
            }
            if history_attachments:
                send_kwargs["attachments"] = history_attachments
            sent_message_id: Any = None
            body_sent = False
            if has_delivery_message:
                send_address_message = getattr(sender, "send_address_message", None)
                if callable(send_address_message):
                    sent_message_id = await send_address_message(
                        target,
                        message,
                        **send_kwargs,
                    )
                elif target.channel == "group":
                    group_kwargs = dict(send_kwargs)
                    group_kwargs.pop("preferred_temp_group_id", None)
                    sent_message_id = await sender.send_group_message(
                        target_id,
                        message,
                        **group_kwargs,
                    )
                elif target.channel == "qq":
                    sent_message_id = await sender.send_private_message(
                        target_id,
                        message,
                        **send_kwargs,
                    )
                else:
                    raise RuntimeError("当前 sender 不支持微信投递地址")
                body_sent = True
                mark_message_sent(context)
            dispatched_file_count = await dispatch_pending_file_sends(
                rendered,
                sender=sender,
                target_type=target_type,
                target_id=target_id,
                registry=attachment_registry,
                address=target,
                auto_history=not has_delivery_message,
            )
            if dispatched_file_count > 0:
                mark_message_sent(context)
            if dispatched_file_count < pending_file_count:
                if has_delivery_message:
                    return (
                        "消息正文已发送，但仅成功发送 "
                        f"{dispatched_file_count}/{pending_file_count} 个附件"
                    )
                if dispatched_file_count > 0:
                    return (
                        "仅成功发送 "
                        f"{dispatched_file_count}/{pending_file_count} 个附件"
                    )
                return "发送失败：附件服务暂时不可用，请稍后重试"
            return _format_send_success(sent_message_id)
        except ValueError as exc:
            return f"发送失败：{exc}"
        except Exception as e:
            if transfer_message := file_transfer_error_message(e):
                delivered = file_transfer_error_dispatched_count(e)
                if delivered > 0:
                    mark_message_sent(context)
                if not body_sent and delivered <= 0:
                    return transfer_message
                prefix = "消息正文已发送，但仅成功发送 " if body_sent else "仅成功发送 "
                return f"{prefix}{delivered}/{pending_file_count} 个附件：{transfer_message}"
            if is_delivery_uncertain_error(e):
                logger.warning(
                    "[发送消息] 投递结果未确认，阻止自动重试: "
                    "target_type=%s target_id=%s request_id=%s",
                    target_type,
                    target_id,
                    request_id,
                )
                return handle_delivery_uncertain(context)
            logger.exception(
                "[发送消息] 发送失败: target_type=%s target_id=%s request_id=%s err=%s",
                target_type,
                target_id,
                request_id,
                e,
            )
            return "发送失败：消息服务暂时不可用，请稍后重试"

    if pending_file_count > 0:
        return "发送失败：当前环境无法发送附件"

    # 无 sender 时只做兼容回调；仅允许发送到"当前会话"避免误投递
    if target_type == "group":
        if send_message_callback and _is_current_group_target(context, target_id):
            try:
                await send_message_callback(message, reply_to=reply_to_id)
                mark_message_sent(context)
                return "消息已发送"
            except Exception as e:
                logger.exception(
                    "[发送消息] 群聊回调发送失败: group=%s request_id=%s err=%s",
                    target_id,
                    request_id,
                    e,
                )
                return "发送失败：消息服务暂时不可用，请稍后重试"

        logger.error(
            "[发送消息] 无 sender，且群聊目标不匹配当前会话: target=%s request_id=%s",
            target_id,
            request_id,
        )
        return "发送失败：当前环境无法发送到目标群聊"

    current_address, _ = parse_delivery_address(context.get("address"))
    is_current_address = current_address == target
    if target.channel == "wechat" and not is_current_address:
        return "发送失败：当前环境无法发送到指定微信地址"

    if send_private_message_callback and target.channel == "qq":
        try:
            await send_private_message_callback(
                target_id, message, reply_to=reply_to_id
            )
            mark_message_sent(context)
            return "消息已发送"
        except Exception as e:
            logger.exception(
                "[发送消息] 私聊回调发送失败: user=%s request_id=%s err=%s",
                target_id,
                request_id,
                e,
            )
            return "发送失败：消息服务暂时不可用，请稍后重试"

    if send_message_callback and (
        is_current_address or _is_current_private_target(context, target_id)
    ):
        try:
            await send_message_callback(message, reply_to=reply_to_id)
            mark_message_sent(context)
            return "消息已发送"
        except Exception as e:
            logger.exception(
                "[发送消息] 兼容回调发送私聊失败: user=%s request_id=%s err=%s",
                target_id,
                request_id,
                e,
            )
            return "发送失败：消息服务暂时不可用，请稍后重试"

    logger.error(
        "[发送消息] 发送失败：缺少可用私聊发送通道 request_id=%s target=%s",
        request_id,
        target_id,
    )
    return "发送失败：当前环境无法发送到目标私聊"
