import asyncio
from typing import Any, Dict
import logging

from Undefined.attachments import (
    dispatch_pending_file_sends,
    render_message_with_pic_placeholders,
    scope_from_context,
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


def _format_send_success(user_id: int, message_id: Any) -> str:
    resolved_message_id = normalize_sent_message_id(message_id)
    if resolved_message_id is not None:
        return f"私聊消息已发送给用户 {user_id}（message_id={resolved_message_id}）"
    return f"私聊消息已发送给用户 {user_id}"


async def execute(args: Dict[str, Any], context: Dict[str, Any]) -> str:
    """向指定用户发送私聊消息"""
    request_id = str(context.get("request_id", "-"))
    resolve_address = context.get("resolve_delivery_address")
    parse_address = context.get("parse_delivery_address")
    if not callable(resolve_address) or not callable(parse_address):
        return "发送失败：投递地址解析服务未设置"

    target, target_error = resolve_address(args, context)
    if target_error or target is None:
        return f"发送失败：{target_error or '无法确定目标私聊'}"
    if target.target_type != "private":
        return "发送失败：send_private_message 不支持群聊地址"
    user_id = target.target_id
    message = str(args.get("message", ""))

    reply_to_id, reply_error = parse_reply_to(
        args.get("reply_to"),
        channel=target.channel,
    )

    if not message:
        return "消息内容不能为空"
    if reply_error:
        return f"发送失败：{reply_error}"

    runtime_config = context.get("runtime_config")
    if runtime_config is not None:
        if not runtime_config.is_private_allowed(user_id):
            return private_access_error(runtime_config, user_id)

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
                "[私聊发送] 图片内嵌渲染失败: request_id=%s err=%s", request_id, exc
            )
            return f"发送失败：{exc}"
    if callable(polish_cb):
        polish_channel = "wechat" if target.channel == "wechat" else "qq_private"
        polish_context = dict(context)
        polish_context["request_type"] = "private"
        polish_context["is_private_chat"] = True
        polish_context["user_id"] = user_id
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
                "[私聊发送] 消息润色回调失败，回退原文: request_id=%s err=%s",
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
            "[私聊发送] 图片内嵌渲染失败: request_id=%s err=%s", request_id, exc
        )
        return f"发送失败：{exc}"
    message = rendered.delivery_text
    history_message = rendered.history_text
    history_attachments = list(rendered.attachments)
    has_delivery_message = bool(message.strip())
    pending_file_count = len(rendered.pending_file_sends)
    if not has_delivery_message and pending_file_count == 0:
        return "消息内容不能为空"

    send_private_message_callback = context.get("send_private_message_callback")
    sender = context.get("sender")

    if sender:
        try:
            send_kwargs: dict[str, Any] = {
                "reply_to": reply_to_id,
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
                elif target.channel == "qq":
                    sent_message_id = await sender.send_private_message(
                        user_id,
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
                target_type="private",
                target_id=user_id,
                registry=attachment_registry,
                address=target,
                auto_history=not has_delivery_message,
            )
            if dispatched_file_count > 0:
                mark_message_sent(context)
            if dispatched_file_count < pending_file_count:
                if has_delivery_message:
                    return (
                        "私聊正文已发送，但仅成功发送 "
                        f"{dispatched_file_count}/{pending_file_count} 个附件"
                    )
                if dispatched_file_count > 0:
                    return (
                        "仅成功发送 "
                        f"{dispatched_file_count}/{pending_file_count} 个私聊附件"
                    )
                return "发送失败：附件服务暂时不可用，请稍后重试"
            return _format_send_success(user_id, sent_message_id)
        except ValueError as exc:
            return f"发送失败：{exc}"
        except Exception as e:
            if transfer_message := file_transfer_error_message(e):
                delivered = file_transfer_error_dispatched_count(e)
                if delivered > 0:
                    mark_message_sent(context)
                if not body_sent and delivered <= 0:
                    return transfer_message
                prefix = "私聊正文已发送，但仅成功发送 " if body_sent else "仅成功发送 "
                return f"{prefix}{delivered}/{pending_file_count} 个私聊附件：{transfer_message}"
            if is_delivery_uncertain_error(e):
                logger.warning(
                    "[私聊发送] 投递结果未确认，阻止自动重试: user=%s request_id=%s",
                    user_id,
                    request_id,
                )
                return handle_delivery_uncertain(context)
            logger.exception(
                "[私聊发送] sender 发送失败: user=%s request_id=%s err=%s",
                user_id,
                request_id,
                e,
            )
            return "发送失败：消息服务暂时不可用，请稍后重试"

    if pending_file_count > 0:
        return "发送失败：当前环境无法发送附件"

    if send_private_message_callback and target.channel == "qq":
        try:
            await send_private_message_callback(user_id, message, reply_to=reply_to_id)
            mark_message_sent(context)
            return f"私聊消息已发送给用户 {user_id}"
        except Exception as e:
            logger.exception(
                "[私聊发送] callback 发送失败: user=%s request_id=%s err=%s",
                user_id,
                request_id,
                e,
            )
            return "发送失败：消息服务暂时不可用，请稍后重试"

    send_message_callback = context.get("send_message_callback")
    current_address, _ = parse_address(context.get("address"))
    if send_message_callback and current_address == target:
        try:
            await send_message_callback(message, reply_to=reply_to_id)
            mark_message_sent(context)
            return f"私聊消息已发送给用户 {user_id}"
        except Exception as exc:
            logger.exception(
                "[私聊发送] 当前会话回调失败: address=%s request_id=%s err=%s",
                target.canonical,
                request_id,
                exc,
            )
            return "发送失败：消息服务暂时不可用，请稍后重试"

    logger.error("[私聊发送] 发送通道未设置: request_id=%s", request_id)
    return "私聊发送回调未设置"
