"""OneBot v11 WebSocket 客户端实现。"""

import asyncio
import base64
from contextvars import ContextVar
from dataclasses import dataclass
from copy import deepcopy
import hashlib
import json
import logging
from pathlib import Path
import tempfile
import time
from typing import Any, Callable, Coroutine

import websockets
from websockets.asyncio.client import ClientConnection

from Undefined.context import RequestContext
from Undefined.onebot.file_errors import FileTransferError, OneBotAPIError
from Undefined.onebot.file_transport import OneBotFileTransport
from Undefined.onebot.file_store import DELIVERY_TIMEOUT
from Undefined.onebot.file_references import local_file_path
from Undefined.utils import io
from Undefined.attachments.segments import display_name_from_source
from Undefined.utils.logging import log_debug_json, redact_string, sanitize_data

logger = logging.getLogger(__name__)

_DELIVERY_ACTIONS = frozenset(
    {
        "send_group_msg",
        "send_private_msg",
        "upload_group_file",
        "upload_private_file",
        "send_forward_msg",
        "send_private_forward_msg",
    }
)
_DELIVERY_TIMEOUT_MARKERS = (
    "timeout",
    "timed out",
    "超时",
    "结果未知",
    "可能已发送",
    "请勿盲目重试",
    "delivery_uncertain",
    "delivery uncertain",
    "uncertain",
)
_UNCERTAIN_DELIVERY_KEYS_RESOURCE = "onebot_uncertain_delivery_keys"


class OneBotDeliveryUncertainError(RuntimeError):
    """OneBot 投递已发起，但最终是否送达无法确认。"""

    delivery_uncertain: bool = True

    def __init__(
        self,
        action: str,
        message: str,
        *,
        retcode: Any = None,
    ) -> None:
        self.action = action
        self.upstream_message = message
        self.retcode = retcode
        retcode_text = f" (retcode={retcode})" if retcode is not None else ""
        super().__init__(f"OneBot 投递结果未确认: {message}{retcode_text}")


def _is_delivery_timeout(
    action: str,
    message: Any,
    response: dict[str, Any] | None = None,
) -> bool:
    if action not in _DELIVERY_ACTIONS:
        return False
    if isinstance(response, dict):
        data = response.get("data")
        if response.get("delivery_uncertain") is True or (
            isinstance(data, dict) and data.get("delivery_uncertain") is True
        ):
            return True
    normalized = str(message or "").strip().casefold()
    return any(marker in normalized for marker in _DELIVERY_TIMEOUT_MARKERS)


def _delivery_key(action: str, params: dict[str, Any]) -> str:
    serialized = json.dumps(
        {"action": action, "params": params},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _uncertain_delivery_keys(*, create: bool) -> set[str] | None:
    ctx = RequestContext.current()
    if ctx is None:
        return None
    value = ctx.get_resource(_UNCERTAIN_DELIVERY_KEYS_RESOURCE)
    if isinstance(value, set):
        return value
    if not create:
        return None
    keys: set[str] = set()
    ctx.set_resource(_UNCERTAIN_DELIVERY_KEYS_RESOURCE, keys)
    return keys


def _remember_uncertain_delivery(action: str, params: dict[str, Any]) -> None:
    keys = _uncertain_delivery_keys(create=True)
    if keys is not None:
        keys.add(_delivery_key(action, params))


def _was_delivery_uncertain(action: str, params: dict[str, Any]) -> bool:
    keys = _uncertain_delivery_keys(create=False)
    return keys is not None and _delivery_key(action, params) in keys


def _mark_message_sent_this_turn() -> None:
    ctx = RequestContext.current()
    if ctx is None:
        return
    # 标记本轮已向用户发出消息，供 end 工具判断是否可静默结束。
    ctx.set_resource("message_sent_this_turn", True)


@dataclass(frozen=True, slots=True)
class MediaOrigin:
    connection: ClientConnection
    message_id: int
    group_id: int | None
    user_id: int | None


# OneBot v11 WebSocket 客户端
class OneBotClient:
    """OneBot v11 WebSocket 客户端"""

    def __init__(
        self,
        ws_url: str,
        token: str = "",
        *,
        config_getter: Callable[[], Any] | None = None,
        file_transport: OneBotFileTransport | None = None,
    ) -> None:
        self._event_ws: ContextVar[ClientConnection | None] = ContextVar(
            "event_ws", default=None
        )
        self._profile_ws: ClientConnection | None = None
        self._profile_task: asyncio.Task[str] | None = None
        self.ws_url = ws_url
        self.token = token
        self.ws: ClientConnection | None = None
        self._message_id = 0
        self._pending_responses: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self._pending_streams: dict[str, asyncio.Queue[dict[str, Any]]] = {}
        self._message_handler: (
            Callable[[dict[str, Any]], Coroutine[Any, Any, None]] | None
        ) = None
        self._running = False
        self._accepting_messages = True
        self._tasks: set[asyncio.Task[None]] = set()
        self.file_transport = (
            file_transport
            if file_transport is not None
            else OneBotFileTransport(self._call_api_raw, config_getter=config_getter)
        )

    def capture_media_origin(
        self,
        *,
        message_id: int | str | None,
        group_id: int | None = None,
        user_id: int | None = None,
    ) -> MediaOrigin | None:
        ws = self._event_ws.get() or self.ws
        try:
            mid = int(str(message_id))
        except ValueError:
            return None
        if (
            ws is None
            or not -(2**31) <= mid < 2**31
            or (group_id is None) == (user_id is None)
        ):
            return None
        return MediaOrigin(ws, mid, group_id, user_id)

    async def _probe_profile(self, ws: ClientConnection) -> str:
        if self.ws is not ws:
            return "unknown"
        try:
            async with asyncio.timeout(2):
                response = await self._call_api("get_version_info", {})
            data = response.get("data")
            if (
                self.ws is ws
                and response.get("status") == "ok"
                and isinstance(data, dict)
            ):
                if data.get("app_name") == "purehuman":
                    return (
                        "purehuman"
                        if data.get("purehuman_scoped_media") is True
                        else "purehuman_legacy"
                    )
                if data.get("app_name") == "NapCat.Onebot":
                    return "napcat"
        except Exception as exc:
            logger.debug("OneBot 版本探测失败: %s", redact_string(str(exc)))
        return "unknown"

    async def get_backend_profile(self) -> str:
        ws = self.ws
        if ws is None:
            return "unknown"
        if self._profile_ws is not ws or self._profile_task is None:
            self._profile_ws = ws
            self._profile_task = asyncio.create_task(self._probe_profile(ws))
        profile = await asyncio.shield(self._profile_task)
        return profile if self.ws is ws else "unknown"

    async def _media_params(
        self, file: str, file_id: str, origin: MediaOrigin | None
    ) -> dict[str, Any]:
        ws = self.ws
        if origin is not None and origin.connection is not ws:
            raise ConnectionError("附件所属的 OneBot 连接已更换")
        params: dict[str, Any] = {}
        if file:
            params["file"] = file
        if file_id:
            params["file_id"] = file_id
        if origin is None and not file_id:
            return params
        profile = await self.get_backend_profile()
        if self.ws is not ws:
            raise ConnectionError("查询附件时 OneBot 连接已更换")
        if profile == "napcat" and file_id:
            return {"file": file_id}
        if profile == "purehuman" and origin is not None:
            params["message_id"] = origin.message_id
            if origin.group_id is not None:
                params["group_id"] = origin.group_id
            elif origin.user_id is not None:
                params["user_id"] = origin.user_id
        return params

    def set_message_handler(
        self, handler: Callable[[dict[str, Any]], Coroutine[Any, Any, None]]
    ) -> None:
        """设置消息处理器"""
        self._message_handler = handler

    def connection_status(self) -> dict[str, Any]:
        """返回连接状态快照。"""
        ws = self.ws
        ws_exists = ws is not None
        # websockets v13+ ClientConnection 没有 .closed 属性，
        # 用 close_code 判断：连接关闭后 close_code 为 int，活跃时为 None
        ws_closed = (ws.close_code is not None) if ws is not None else True
        connected = ws_exists and (not ws_closed) and self._running
        return {
            "connected": connected,
            "running": self._running,
            "ws_exists": ws_exists,
            "ws_closed": ws_closed,
            "ws_url": self.ws_url,
        }

    async def connect(self) -> None:
        """连接到 OneBot WebSocket"""
        url = self.ws_url
        if self.token:
            separator = "&" if "?" in url else "?"
            url = f"{url}{separator}access_token={self.token}"

        safe_ws_url = redact_string(self.ws_url)
        logger.info(
            f"[bold cyan][WebSocket][/bold cyan] 正在连接到 [blue]{safe_ws_url}[/blue]..."
        )

        # 同时在请求头中传递 token（兼容不同实现）
        extra_headers = {}
        if self.token:
            extra_headers["Authorization"] = f"Bearer {self.token}"

        # websockets 的 DEBUG 会记录未脱敏的握手和原始帧；请求细节由本模块脱敏后记录。
        wire_logger = logging.getLogger(f"{__name__}.wire")
        wire_logger.setLevel(logging.INFO)
        try:
            self.ws = await websockets.connect(
                url,
                ping_interval=20,
                ping_timeout=DELIVERY_TIMEOUT,
                max_size=100 * 1024 * 1024,  # 100MB，支持大量历史消息
                additional_headers=extra_headers if extra_headers else None,
                logger=wire_logger,
            )
            logger.info("[bold green][WebSocket][/bold green] 连接成功")
        except Exception as e:
            logger.error("[WebSocket] 连接失败: %s", redact_string(str(e)))
            raise

    async def disconnect(self) -> None:
        """断开连接"""
        self.stop_accepting_messages()
        self.stop()
        try:
            if self.ws:
                logger.info("[WebSocket] 正在主动断开连接...")
                await self.ws.close()
                self.ws = None
                logger.info("[WebSocket] 连接已断开")
        finally:
            await self._cancel_message_tasks()

    async def _cancel_message_tasks(self) -> None:
        tasks = tuple(self._tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    def stop_accepting_messages(self) -> None:
        """停止接收新事件，保留 API 响应接收与发送能力供已接受任务收尾。"""
        self._accepting_messages = False

    async def drain_message_tasks(self) -> None:
        """等待已经接受的入站处理完成；调用前须关闭新消息接入。"""
        if self._tasks:
            await asyncio.gather(*tuple(self._tasks), return_exceptions=True)

    async def _call_api(
        self,
        action: str,
        params: dict[str, Any] | None = None,
        *,
        suppress_error_retcodes: set[int] | None = None,
        mark_sent: bool = True,
        fallback: tuple[str, dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        original = deepcopy(params) if params is not None else {}
        if fallback is not None:
            fallback = (fallback[0], deepcopy(fallback[1]))
        if action not in _DELIVERY_ACTIONS:
            return await self._call_api_raw(
                action, original, suppress_error_retcodes=suppress_error_retcodes
            )
        if _was_delivery_uncertain(action, original):
            if mark_sent:
                _mark_message_sent_this_turn()
            raise OneBotDeliveryUncertainError(
                action, "同一请求内相同投递此前结果未确认，已阻止重复发送"
            )
        try:
            async with self.file_transport.prepare(action, original) as files:
                try:
                    result = await self._call_api_raw(
                        action,
                        files.apply(action, original),
                        suppress_error_retcodes=suppress_error_retcodes,
                    )
                except OneBotAPIError:
                    if fallback is None:
                        raise
                    fallback_action, fallback_params = fallback
                    logger.warning("[文件上传] %s 明确失败，尝试文件消息段回退", action)
                    result = await self._call_api_raw(
                        fallback_action, files.apply(fallback_action, fallback_params)
                    )
                if mark_sent:
                    _mark_message_sent_this_turn()
                return result
        except FileTransferError as exc:
            if exc.stage != "send":
                raise
            # 总预算在发送阶段耗尽：请求可能已发出，按结果未确认处理。
            _remember_uncertain_delivery(action, original)
            if fallback is not None:
                _remember_uncertain_delivery(*fallback)
            if mark_sent:
                _mark_message_sent_this_turn()
            raise OneBotDeliveryUncertainError(
                action, "文件传输超过本次投递总时间预算，投递结果未确认"
            ) from exc
        except OneBotDeliveryUncertainError:
            _remember_uncertain_delivery(action, original)
            if fallback is not None:
                _remember_uncertain_delivery(*fallback)
            if mark_sent:
                _mark_message_sent_this_turn()
            raise
        except asyncio.CancelledError as exc:
            # 取消可能发生在请求发出之后：登记未确认投递，但不改写取消语义。
            if getattr(exc, "onebot_delivery_uncertain", False):
                _remember_uncertain_delivery(action, original)
                if fallback is not None:
                    _remember_uncertain_delivery(*fallback)
                if mark_sent:
                    _mark_message_sent_this_turn()
            raise

    async def _call_api_raw(
        self,
        action: str,
        params: dict[str, Any] | None = None,
        *,
        suppress_error_retcodes: set[int] | None = None,
    ) -> dict[str, Any]:
        """调用 OneBot API"""
        if not self.ws:
            raise RuntimeError("WebSocket 未连接")

        request_params = params or {}
        self._message_id += 1
        echo = str(self._message_id)  # 使用字符串类型

        request = {
            "action": action,
            "params": request_params,
            "echo": echo,
        }

        safe_params = sanitize_data(request_params)
        logger.debug(
            f"[bold yellow][API请求][/bold yellow] [green]{action}[/green] (ID=[magenta]{echo}[/magenta]) | 参数: {safe_params}"
        )
        if logger.isEnabledFor(logging.DEBUG):
            log_debug_json(logger, "[OneBot请求体]", request)

        future: asyncio.Future[dict[str, Any]] = asyncio.Future()
        self._pending_responses[echo] = future

        start_time = time.perf_counter()

        try:
            await self.ws.send(json.dumps(request))
            # 等待响应，超时 8 分钟
            response = await asyncio.wait_for(future, timeout=DELIVERY_TIMEOUT)
            duration = time.perf_counter() - start_time

            status = response.get("status")
            if status == "failed":
                retcode = response.get("retcode", -1)
                msg = redact_string(str(response.get("message", "未知错误")))
                if suppress_error_retcodes and retcode in suppress_error_retcodes:
                    logger.warning(
                        f"[bold yellow][API预期失败][/bold yellow] [green]{action}[/green] (ID=[magenta]{echo}[/magenta]) | 耗时=[magenta]{duration:.2f}s[/magenta] | retcode=[yellow]{retcode}[/yellow] | message={msg}"
                    )
                else:
                    logger.error(
                        f"[bold red][API失败][/bold red] [green]{action}[/green] (ID=[magenta]{echo}[/magenta]) | 耗时=[magenta]{duration:.2f}s[/magenta] | retcode=[red]{retcode}[/red] | message={msg}"
                    )
                if _is_delivery_timeout(action, msg, response):
                    raise OneBotDeliveryUncertainError(
                        action,
                        str(msg),
                        retcode=retcode,
                    )
                raise OneBotAPIError(msg, retcode)

            logger.info(
                f"[bold green][API成功][/bold green] [green]{action}[/green] (ID=[magenta]{echo}[/magenta]) | 耗时=[magenta]{duration:.2f}s[/magenta]"
            )
            if logger.isEnabledFor(logging.DEBUG):
                log_debug_json(logger, "[OneBot响应体]", response)
            return response
        except asyncio.CancelledError as exc:
            duration = time.perf_counter() - start_time
            logger.error(f"[API超时] {action} (ID={echo}) | 耗时={duration:.2f}s")
            if action in _DELIVERY_ACTIONS:
                # 请求可能已发出：标记后由 _call_api 登记未确认投递，取消原样传播。
                setattr(exc, "onebot_delivery_uncertain", True)
            raise
        except (
            TimeoutError,
            websockets.exceptions.ConnectionClosed,
            ConnectionError,
            OSError,
        ) as exc:
            duration = time.perf_counter() - start_time
            logger.error(f"[API超时] {action} (ID={echo}) | 耗时={duration:.2f}s")
            if action in _DELIVERY_ACTIONS:
                raise OneBotDeliveryUncertainError(
                    action,
                    "投递请求发出后等待响应超时或连接中断",
                ) from exc
            if isinstance(exc, websockets.exceptions.ConnectionClosed):
                raise ConnectionError("OneBot WebSocket 连接中断") from exc
            raise
        finally:
            self._pending_responses.pop(echo, None)

    async def send_group_message(
        self,
        group_id: int,
        message: str | list[dict[str, Any]],
        *,
        mark_sent: bool = True,
    ) -> dict[str, Any]:
        """发送群消息"""
        result = await self._call_api(
            "send_group_msg",
            {
                "group_id": group_id,
                "message": message,
            },
            mark_sent=mark_sent,
        )
        return result

    async def send_private_message(
        self,
        user_id: int,
        message: str | list[dict[str, Any]],
        *,
        group_id: int | None = None,
        mark_sent: bool = True,
    ) -> dict[str, Any]:
        """发送私聊消息

        参数:
            user_id: 用户 QQ 号
            message: 消息内容
            group_id: 共享群号；传入时通过该群的临时会话发送
            mark_sent: 是否标记本轮已发送（用于 end 工具判定）
        """
        params: dict[str, Any] = {
            "user_id": user_id,
            "message": message,
        }
        if group_id is not None:
            params["group_id"] = group_id

        result = await self._call_api(
            "send_private_msg",
            params,
            mark_sent=mark_sent,
        )
        return result

    async def get_group_msg_history(
        self,
        group_id: int,
        message_seq: int | str | None = None,
        count: int = 500,
    ) -> list[dict[str, Any]]:
        """获取群消息历史

        参数:
            group_id: 群号
            message_seq: 起始消息序号，None 表示从最新消息开始
            count: 获取的消息数量

        返回:
            消息列表
        """
        params: dict[str, Any] = {
            "group_id": group_id,
            "count": count,
        }
        if message_seq is not None:
            params["message_seq"] = message_seq

        result = await self._call_api("get_group_msg_history", params)

        if result is None:
            logger.warning("get_group_msg_history 返回 None")
            return []

        data = result.get("data")
        if data is None:
            logger.warning(f"get_group_msg_history 响应无 data 字段: {result}")
            return []

        messages: list[dict[str, Any]] = data.get("messages", [])
        logger.debug(f"获取到 {len(messages)} 条历史消息")
        return messages

    async def get_image_info(
        self, file: str, *, origin: MediaOrigin | None = None
    ) -> dict[str, Any]:
        """获取图片完整信息字典（保留 url、本地 file 与可选 base64）。

        参数:
            file: 图片文件名、file_id 或 URL

        返回:
            图片信息字典，包含 url / file / file_name / file_size / base64 等字段
        """
        result = await self._call_api(
            "get_image", await self._media_params(file, "", origin)
        )
        data = result.get("data", {})
        return dict(data) if isinstance(data, dict) else {}

    async def get_image(self, file: str) -> str:
        """获取图片信息

        参数:
            file: 图片文件名或 URL

        返回:
            图片的本地路径或 URL
        """
        data = await self.get_image_info(file)
        url: str = str(data.get("url", "") or data.get("file", "") or "")
        return url

    async def get_file_info(
        self, file: str = "", *, file_id: str = "", origin: MediaOrigin | None = None
    ) -> dict[str, Any]:
        """获取文件完整信息字典（兼容标准与常见 OneBot 扩展的 file/file_id 参数）。

        参数:
            file: 文件名或路径
            file_id: 文件 ID / UUID（可选）

        返回:
            文件信息字典，包含 file / url / file_name / file_size / base64 等字段
        """
        params = await self._media_params(file, file_id, origin)
        if not params:
            return {}
        result = await self._call_api("get_file", params)
        data = result.get("data", {})
        return dict(data) if isinstance(data, dict) else {}

    @staticmethod
    def _is_unsupported_stream_error(exc: OneBotAPIError) -> bool:
        msg = str(exc.message or "").casefold()
        return exc.retcode in {102, 1404} or any(
            marker in msg
            for marker in ("未知动作", "unsupported", "unknown action", "不支持")
        )

    async def _call_download_stream(
        self,
        action: str,
        params: dict[str, Any],
        *,
        max_bytes: int = 0,
        timeout: float = DELIVERY_TIMEOUT,
    ) -> tuple[Path, dict[str, Any]]:
        """调用 WebSocket 流式下载接口并将分片写入临时文件。"""
        if not self.ws:
            raise RuntimeError("WebSocket 未连接")

        self._message_id += 1
        echo = str(self._message_id)
        request = {
            "action": action,
            "params": params,
            "echo": echo,
        }
        safe_params = sanitize_data(params)
        logger.debug(
            f"[bold yellow][流式下载][/bold yellow] [green]{action}[/green] (ID=[magenta]{echo}[/magenta]) | 参数: {safe_params}"
        )

        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._pending_streams[echo] = queue
        start_time = time.perf_counter()

        tmp_file = tempfile.NamedTemporaryFile(delete=False, suffix=".bin")
        temp_path = Path(tmp_file.name)
        meta: dict[str, Any] = {}
        received_bytes = 0
        next_index = 0
        pending_chunks: dict[int, bytes] = {}

        try:
            await self.ws.send(json.dumps(request))
            while True:
                frame = await asyncio.wait_for(queue.get(), timeout=timeout)
                if frame.get("_stream_closed"):
                    raise ConnectionError(
                        str(frame.get("error") or "OneBot WebSocket 连接中断")
                    )

                frame_data = frame.get("data")
                data_dict = frame_data if isinstance(frame_data, dict) else {}
                frame_status = frame.get("status")
                stream_type = str(data_dict.get("type") or "")
                if frame_status == "failed" or stream_type == "error":
                    retcode = frame.get("retcode", -1)
                    err_msg = redact_string(
                        str(
                            frame.get("message")
                            or frame.get("wording")
                            or "流式下载失败"
                        )
                    )
                    raise OneBotAPIError(err_msg, retcode)

                data_type = str(data_dict.get("data_type") or "")
                if stream_type == "stream" and data_type == "file_info":
                    meta = dict(data_dict)
                    raw_size = data_dict.get("file_size")
                    if isinstance(raw_size, int) and not isinstance(raw_size, bool):
                        declared_size = raw_size
                    elif isinstance(raw_size, str) and raw_size.strip().isdigit():
                        declared_size = int(raw_size.strip())
                    else:
                        declared_size = 0
                    if max_bytes > 0 and declared_size > max_bytes:
                        raise ValueError(
                            f"流式下载文件大小超过限制: {declared_size} > {max_bytes}"
                        )
                    continue

                if stream_type == "stream" and data_type == "file_chunk":
                    raw_chunk_b64 = str(data_dict.get("data") or "")
                    chunk_bytes = (
                        base64.b64decode(raw_chunk_b64) if raw_chunk_b64 else b""
                    )
                    received_bytes += len(chunk_bytes)
                    if max_bytes > 0 and received_bytes > max_bytes:
                        raise ValueError(
                            f"流式下载累计体积超过限制: {received_bytes} > {max_bytes}"
                        )
                    raw_index = data_dict.get("index")
                    chunk_index = (
                        int(raw_index)
                        if isinstance(raw_index, int)
                        and not isinstance(raw_index, bool)
                        and raw_index >= 0
                        else next_index
                    )
                    if chunk_index < next_index or chunk_index in pending_chunks:
                        raise ValueError(f"流式分片索引重复或乱序异常: {chunk_index}")
                    pending_chunks[chunk_index] = chunk_bytes
                    while next_index in pending_chunks:
                        tmp_file.write(pending_chunks.pop(next_index))
                        next_index += 1
                    continue

                if stream_type == "response" and data_type == "file_complete":
                    while next_index in pending_chunks:
                        tmp_file.write(pending_chunks.pop(next_index))
                        next_index += 1
                    if pending_chunks:
                        raise ValueError("流式下载结束但存在缺失分片")
                    meta.setdefault("total_bytes", received_bytes)
                    break

                if frame_status == "ok" and frame.get("stream") != "stream-action":
                    break

            tmp_file.flush()
            tmp_file.close()
            duration = time.perf_counter() - start_time
            logger.info(
                f"[bold green][流式下载成功][/bold green] [green]{action}[/green] (ID=[magenta]{echo}[/magenta]) | bytes=[magenta]{received_bytes}[/magenta] | 耗时=[magenta]{duration:.2f}s[/magenta]"
            )
            return temp_path, meta
        except (Exception, asyncio.CancelledError):
            try:
                tmp_file.close()
            except OSError:
                pass
            temp_path.unlink(missing_ok=True)
            raise
        finally:
            self._pending_streams.pop(echo, None)

    async def download_file_stream(
        self,
        file: str = "",
        *,
        file_id: str = "",
        chunk_size: int = 65536,
        max_bytes: int = 0,
        origin: MediaOrigin | None = None,
    ) -> tuple[Path, dict[str, Any]]:
        """通过 WebSocket ``download_file_stream`` 分片拉取文件到临时路径。"""
        params = await self._media_params(file, file_id, origin)
        params["chunk_size"] = chunk_size
        if "file" not in params and "file_id" not in params:
            raise ValueError("缺少有效的 file 或 file_id 参数")
        return await self._call_download_stream(
            "download_file_stream",
            params,
            max_bytes=max_bytes,
        )

    async def download_file_image_stream(
        self,
        file: str = "",
        *,
        file_id: str = "",
        chunk_size: int = 65536,
        max_bytes: int = 0,
        origin: MediaOrigin | None = None,
    ) -> tuple[Path, dict[str, Any]]:
        """通过 WebSocket ``download_file_image_stream`` 拉取图片；不支持时回落文件流。"""
        params = await self._media_params(file, file_id, origin)
        params["chunk_size"] = chunk_size
        if "file" not in params and "file_id" not in params:
            raise ValueError("缺少有效的 file 或 file_id 参数")
        ws = self.ws
        try:
            return await self._call_download_stream(
                "download_file_image_stream",
                params,
                max_bytes=max_bytes,
            )
        except OneBotAPIError as exc:
            if self.ws is not ws or not self._is_unsupported_stream_error(exc):
                raise
            return await self._call_download_stream(
                "download_file_stream",
                params,
                max_bytes=max_bytes,
            )

    async def get_group_info(self, group_id: int) -> dict[str, Any] | None:
        """获取群信息

        参数:
            group_id: 群号

        返回:
            群信息字典，包含 group_name 等字段
        """
        try:
            result = await self._call_api("get_group_info", {"group_id": group_id})
            data: dict[str, Any] = result.get("data", {})
            return data
        except Exception as e:
            logger.error(f"获取群信息失败: {e}")
            return None

    async def get_stranger_info(self, user_id: int) -> dict[str, Any] | None:
        """获取陌生人信息

        参数:
            user_id: 用户QQ号

        返回:
            用户信息字典，包含 nickname 等字段
        """
        try:
            result = await self._call_api("get_stranger_info", {"user_id": user_id})
            data: dict[str, Any] = result.get("data", {})
            return data
        except Exception as e:
            logger.error(f"获取陌生人信息失败: {e}")
            return None

    async def get_group_member_info(
        self, group_id: int, user_id: int, no_cache: bool = False
    ) -> dict[str, Any] | None:
        """获取群成员信息

        参数:
            group_id: 群号
            user_id: 群成员QQ号
            no_cache: 是否不使用缓存（默认 false）

        返回:
            群成员信息字典，包含群昵称、QQ昵称、加群时间、等级、最后发言时间等字段
        """
        try:
            result = await self._call_api(
                "get_group_member_info",
                {"group_id": group_id, "user_id": user_id, "no_cache": no_cache},
            )
            data: dict[str, Any] = result.get("data", {})
            return data
        except Exception as e:
            logger.error(f"获取群成员信息失败: {e}")
            return None

    async def get_group_member_list(self, group_id: int) -> list[dict[str, Any]]:
        """获取群成员列表

        参数:
            group_id: 群号

        返回:
            群成员信息列表
        """
        try:
            result = await self._call_api(
                "get_group_member_list", {"group_id": group_id}
            )
            data: list[dict[str, Any]] = result.get("data", [])
            return data
        except Exception as e:
            logger.error(f"获取群成员列表失败: {e}")
            return []

    async def get_friend_list(self) -> list[dict[str, Any]]:
        """获取好友列表

        返回:
            好友信息列表，每个好友包含:
            - user_id: QQ号
            - nickname: QQ昵称
            - remark: 备注名
        """
        try:
            result = await self._call_api("get_friend_list")
            data: list[dict[str, Any]] = result.get("data", [])
            return data
        except Exception as e:
            logger.error(f"获取好友列表失败: {e}")
            return []

    async def get_group_list(self) -> list[dict[str, Any]]:
        """获取群列表

        返回:
            群信息列表，每个群包含:
            - group_id: 群号
            - group_name: 群名称
            - member_count: 成员数
            - max_member_count: 最大成员数
        """
        try:
            result = await self._call_api("get_group_list")
            data: list[dict[str, Any]] = result.get("data", [])
            return data
        except Exception as e:
            logger.error(f"获取群列表失败: {e}")
            return []

    async def get_forward_msg(self, id: str) -> list[dict[str, Any]]:
        """获取合并转发消息详情

        参数:
            id: 合并转发 ID

        返回:
            消息节点列表
        """
        forward_id = str(id)
        try:
            result = await self._call_api(
                "get_forward_msg",
                {"id": forward_id, "message_id": forward_id},
                suppress_error_retcodes={1200},
            )
            data = result.get("data", {})
            # data 可能是字典（包含 messages 或标准 message）或列表（直接是 nodes）
            if isinstance(data, dict):
                for key in ("messages", "message"):
                    candidate = data.get(key)
                    if isinstance(candidate, list) and candidate:
                        return [
                            dict(item) for item in candidate if isinstance(item, dict)
                        ]
                for key in ("messages", "message"):
                    candidate = data.get(key)
                    if isinstance(candidate, list):
                        return [
                            dict(item) for item in candidate if isinstance(item, dict)
                        ]
                return []
            if isinstance(data, list):
                return [dict(item) for item in data if isinstance(item, dict)]
            return []
        except Exception as e:
            error_text = str(e)
            if "retcode=1200" in error_text:
                logger.debug(
                    "合并转发消息不可获取（可能过期或内层）: id=%s err=%s", id, e
                )
                return []
            logger.error(f"获取合并转发消息失败: {e}")
            return []

    async def get_msg(self, message_id: int) -> dict[str, Any] | None:
        """获取单条消息详情

        参数:
            message_id: 消息 ID

        返回:
            消息详情字典
        """
        try:
            result = await self._call_api("get_msg", {"message_id": message_id})
            return result.get("data")
        except Exception as e:
            logger.error(f"获取消息详情失败: {e}")
            return None

    async def send_forward_msg(
        self, group_id: int, messages: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """发送合并转发消息到群聊

        参数:
            group_id: 群号
            messages: 消息节点列表，每个节点格式为:
                {
                    "type": "node",
                    "data": {
                        "nickname": "发送者昵称",
                        "user_id": "发送者QQ号",
                        "content": "消息内容（字符串或消息段数组）",
                        "time": "时间戳（可选）"
                    }
                }

        返回:
            API 响应
        """
        return await self._call_api(
            "send_forward_msg", {"group_id": group_id, "messages": messages}
        )

    async def send_private_forward_msg(
        self, user_id: int, messages: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """发送合并转发消息到私聊。"""
        return await self._call_api(
            "send_private_forward_msg",
            {"user_id": user_id, "messages": messages},
        )

    async def send_like(self, user_id: int, times: int = 1) -> dict[str, Any]:
        """给用户点赞

        参数:
            user_id: 对方 QQ 号
            times: 赞的次数（默认1次）

        返回:
            API 响应
        """
        return await self._call_api("send_like", {"user_id": user_id, "times": times})

    @staticmethod
    def _resolve_emoji_type(emoji_id: int | str, emoji_type: str | None = None) -> str:
        """按协议约定推导表情类型：'1' 为 QQ 表情，'2' 为 Unicode 表情。"""
        if emoji_type is not None:
            explicit = str(emoji_type).strip()
            if explicit:
                return explicit
        return "2" if len(str(emoji_id).strip()) > 3 else "1"

    async def fetch_emoji_like(
        self,
        message_id: int,
        emoji_id: int | str | None = None,
        emoji_type: str | None = None,
        *,
        count: int = 20,
        cookie: str = "",
    ) -> dict[str, Any] | list[Any]:
        """获取消息已设置的表情反应信息（扩展接口）。

        同时传入 snake_case（``emoji_id`` / ``emoji_type``）与
        NapCat camelCase（``emojiId`` / ``emojiType``），兼容常见扩展协议端。

        参数:
            message_id: 消息 ID
            emoji_id: 可选的表情 ID；未传时仅传 ``message_id``（兼容旧调用方）
            emoji_type: 可选的表情类型（默认按 ID 长度自动区分 QQ 表情 '1' 与 Unicode '2'）
            count: 分页拉取条数（默认 20）
            cookie: 分页游标（默认空）

        返回:
            data 字段内容（字典或列表），异常时抛出 RuntimeError
        """
        params: dict[str, Any] = {"message_id": message_id}
        if emoji_id is not None:
            emoji_id_str = str(emoji_id).strip()
            resolved_type = self._resolve_emoji_type(emoji_id_str, emoji_type)
            params.update(
                {
                    "emoji_id": emoji_id_str,
                    "emoji_type": resolved_type,
                    "emojiId": emoji_id_str,
                    "emojiType": resolved_type,
                    "count": count,
                    "cookie": cookie,
                }
            )
        result = await self._call_api("fetch_emoji_like", params)
        data = result.get("data")
        if isinstance(data, (dict, list)):
            return data
        return {}

    async def set_msg_emoji_like(
        self,
        message_id: int,
        emoji_id: int,
        *,
        set_like: bool = True,
        emoji_type: str | None = None,
        mark_sent: bool = True,
    ) -> dict[str, Any]:
        """给指定消息添加/取消表情反应（扩展接口）。

        参数:
            message_id: 目标消息 ID
            emoji_id: 表情 ID
            set_like: True=添加反应，False=取消反应
            emoji_type: 可选表情类型；默认按 ID 长度区分 '1' (QQ) / '2' (Unicode)
            mark_sent: 是否标记本轮已发送（用于 end 工具判定）

        返回:
            API 响应
        """
        resolved_type = self._resolve_emoji_type(emoji_id, emoji_type)
        base_params: dict[str, Any] = {
            "message_id": message_id,
            "emoji_id": emoji_id,
            "emoji_type": resolved_type,
            "emojiType": resolved_type,
        }
        if set_like:
            try:
                result = await self._call_api("set_msg_emoji_like", dict(base_params))
            except RuntimeError:
                logger.warning(
                    "[消息表情] set_msg_emoji_like 默认参数失败，尝试 set=true 回退: msg=%s emoji=%s",
                    message_id,
                    emoji_id,
                )
                result = await self._call_api(
                    "set_msg_emoji_like",
                    {**base_params, "set": True},
                )
        else:
            # 取消反应可能依赖实现方扩展参数，默认采用 set=false。
            result = await self._call_api(
                "set_msg_emoji_like",
                {**base_params, "set": False},
            )

        if mark_sent:
            _mark_message_sent_this_turn()
        return result

    async def send_group_poke(
        self,
        group_id: int,
        user_id: int,
        *,
        mark_sent: bool = True,
    ) -> dict[str, Any]:
        """在群聊中拍一拍指定成员。

        参数:
            group_id: 群号
            user_id: 被拍一拍的用户 QQ 号
            mark_sent: 是否标记本轮已发送（用于 end 工具判定）

        返回:
            API 响应
        """
        try:
            result = await self._call_api(
                "group_poke", {"group_id": group_id, "user_id": user_id}
            )
        except RuntimeError:
            logger.warning(
                "[拍一拍] group_poke 失败，尝试 send_poke 回退: group=%s user=%s",
                group_id,
                user_id,
            )
            result = await self._call_api(
                "send_poke",
                {
                    "group_id": group_id,
                    "user_id": user_id,
                    "target_id": user_id,
                },
            )

        if mark_sent:
            _mark_message_sent_this_turn()
        return result

    async def send_private_poke(
        self,
        user_id: int,
        *,
        mark_sent: bool = True,
    ) -> dict[str, Any]:
        """在私聊中拍一拍指定用户。

        参数:
            user_id: 被拍一拍的用户 QQ 号
            mark_sent: 是否标记本轮已发送（用于 end 工具判定）

        返回:
            API 响应
        """
        try:
            result = await self._call_api("friend_poke", {"user_id": user_id})
        except RuntimeError:
            logger.warning(
                "[拍一拍] friend_poke 失败，尝试 send_poke 回退: user=%s",
                user_id,
            )
            result = await self._call_api(
                "send_poke",
                {
                    "user_id": user_id,
                    "target_id": user_id,
                },
            )

        if mark_sent:
            _mark_message_sent_this_turn()
        return result

    async def upload_group_file(
        self,
        group_id: int,
        file_path: str,
        name: str | None = None,
    ) -> dict[str, Any]:
        """上传文件到群聊

        参数:
            group_id: 群号
            file_path: 本地文件绝对路径
            name: 文件名（可选，默认使用原文件名）
        """
        file_uri, file_name = await self._file_upload_source(file_path, name)
        return await self._call_api(
            "upload_group_file",
            {"group_id": group_id, "file": file_uri, "name": file_name},
            fallback=(
                "send_group_msg",
                {
                    "group_id": group_id,
                    "message": [
                        {"type": "file", "data": {"file": file_uri, "name": file_name}}
                    ],
                },
            ),
        )

    async def upload_private_file(
        self,
        user_id: int,
        file_path: str,
        name: str | None = None,
    ) -> dict[str, Any]:
        """上传文件到私聊

        参数:
            user_id: 用户 QQ 号
            file_path: 本地文件绝对路径
            name: 文件名（可选，默认使用原文件名）
        """
        file_uri, file_name = await self._file_upload_source(file_path, name)
        return await self._call_api(
            "upload_private_file",
            {"user_id": user_id, "file": file_uri, "name": file_name},
            fallback=(
                "send_private_msg",
                {
                    "user_id": user_id,
                    "message": [
                        {"type": "file", "data": {"file": file_uri, "name": file_name}}
                    ],
                },
            ),
        )

    async def send_group_sign(self, group_id: int) -> dict[str, Any]:
        """执行群打卡

        参数:
            group_id: 群号

        返回:
            API 响应
        """
        return await self._call_api("send_group_sign", {"group_id": group_id})

    @staticmethod
    async def _file_upload_source(source: str, name: str | None) -> tuple[str, str]:
        from pathlib import Path

        path = local_file_path(source)
        if path is None and "://" not in source and await io.is_file(Path(source)):
            path = Path(source)
        filename = name or display_name_from_source(source, "file")
        if path is not None:
            filename = name or path.name
            if not source.startswith("file://"):
                source = (await io.resolve_path(path)).as_uri()
        return source, filename

    async def _get_group_notices(self, group_id: int) -> list[dict[str, Any]]:
        """获取群公告列表（非标准 API，依赖具体实现）

        参数:
            group_id: 群号

        返回:
            公告列表
        """
        try:
            result = await self._call_api("_get_group_notice", {"group_id": group_id})
            data = result.get("data")
            if isinstance(data, list):
                return data
            elif isinstance(data, dict):
                # 尝试获取常见的列表字段
                notices = data.get("notices")
                if notices is None:
                    notices = data.get("list")
                if isinstance(notices, list):
                    return notices
            return []
        except Exception as e:
            logger.error(f"获取群公告失败: {e}")
            return []

    async def run(self) -> None:
        """运行消息接收循环"""
        if not self.ws:
            raise RuntimeError("WebSocket 未连接")

        self._running = True
        cancelled = False
        logger.info("[WebSocket] 消息接收循环已启动")

        try:
            while self._running:
                raw_message = ""
                try:
                    message_data = await self.ws.recv()
                    raw_message = (
                        message_data.decode("utf-8")
                        if isinstance(message_data, bytes)
                        else message_data
                    )
                    data = json.loads(raw_message)
                    # 处理消息（不阻塞接收循环）
                    await self._dispatch_message(data)
                except json.JSONDecodeError as e:
                    logger.error(
                        "[WebSocket] 无法解析 JSON 消息: size=%d, 错误: %s",
                        len(raw_message),
                        e,
                    )
                except websockets.ConnectionClosed:
                    logger.warning("[WebSocket] 连接已关闭，接收循环结束")
                    break
                except Exception as e:
                    logger.exception(f"[WebSocket] 接收消息时发生异常: {e}")
        except asyncio.CancelledError:
            cancelled = True
            raise
        finally:
            self._running = False
            for future in self._pending_responses.values():
                if not future.done():
                    future.set_exception(
                        ConnectionError("OneBot WebSocket 接收循环已停止")
                    )
            for stream_queue in self._pending_streams.values():
                stream_queue.put_nowait(
                    {
                        "_stream_closed": True,
                        "error": "OneBot WebSocket 接收循环已停止",
                    }
                )
            # 消息处理跨连接跟踪；网络断线不等待长任务，主动停止才取消收尾。
            if cancelled or getattr(self, "_should_stop", False):
                await self._cancel_message_tasks()
            logger.info("[WebSocket] 接收循环已停止")

    async def _dispatch_message(self, data: dict[str, Any]) -> None:
        """分发消息（API响应同步处理，事件异步处理）"""
        if logger.isEnabledFor(logging.DEBUG):
            log_debug_json(logger, "[WebSocket消息]", data)
        # 检查是否是 API 响应（需要立即处理）
        echo = data.get("echo")
        if echo is not None:
            echo_str = str(echo)
            if echo_str in self._pending_streams:
                logger.debug(f"收到流式 API 响应: echo={echo_str}")
                self._pending_streams[echo_str].put_nowait(data)
                return
            if echo_str in self._pending_responses:
                logger.debug(f"收到 API 响应: echo={echo_str}")
                future = self._pending_responses[echo_str]
                if not future.done():
                    future.set_result(data)
                return
            else:
                logger.debug(
                    f"收到未知 echo 响应: {echo_str}, 待处理: {list(self._pending_responses.keys())}"
                )
                return

        if not self._accepting_messages:
            return

        # 事件类型的消息异步处理，不阻塞接收循环
        post_type = data.get("post_type")
        if post_type == "message":
            msg_type = data.get("message_type", "unknown")
            sender = data.get("sender", {}).get("user_id", "unknown")
            logger.info(
                f"[bold blue][收到消息][/bold blue] type=[yellow]{msg_type}[/yellow], sender=[blue]{sender}[/blue]"
            )
            if self._message_handler:
                # 创建后台任务处理消息
                task = asyncio.create_task(self._safe_handle_message(data, self.ws))
                self._tasks.add(task)
                task.add_done_callback(self._tasks.discard)
        elif post_type == "message_sent":
            msg_type = data.get("message_type", "unknown")
            target = (
                data.get("group_id")
                if msg_type == "group"
                else data.get("target_id", data.get("peer_id", "unknown"))
            )
            logger.debug(
                "[自发消息] type=%s target=%s message_id=%s",
                msg_type,
                target,
                data.get("message_id"),
            )
            if self._message_handler:
                task = asyncio.create_task(self._safe_handle_message(data, self.ws))
                self._tasks.add(task)
                task.add_done_callback(self._tasks.discard)
        elif post_type == "notice":
            notice_type = data.get("notice_type", "")
            sub_type = data.get("sub_type", "")
            # 处理拍一拍事件
            if notice_type == "notify" and sub_type == "poke":
                target_id = data.get("target_id", 0)
                sender_id = data.get("user_id", 0)
                group_id = data.get("group_id", 0)
                logger.info(
                    f"[bold magenta][收到拍一拍][/bold magenta] sender=[blue]{sender_id}[/blue], target=[blue]{target_id}[/blue], group=[blue]{group_id}[/blue]"
                )
                if self._message_handler:
                    # 将 poke 事件转换为类似消息的格式，方便 handler 处理
                    poke_event = {
                        "post_type": "notice",
                        "notice_type": "poke",
                        "group_id": group_id,
                        "user_id": sender_id,
                        "sender": {"user_id": sender_id},
                        "target_id": target_id,
                        "message": [],  # 空消息
                    }
                    task = asyncio.create_task(self._safe_handle_message(poke_event))
                    self._tasks.add(task)
                    task.add_done_callback(self._tasks.discard)
            elif notice_type in {"group_increase", "group_decrease"}:
                sender_id = data.get("user_id", 0)
                group_id = data.get("group_id", 0)
                logger.info(
                    "[bold magenta][收到群成员变动][/bold magenta] type=%s sender=%s group=%s",
                    notice_type,
                    sender_id,
                    group_id,
                )
                if self._message_handler:
                    member_event = {
                        "post_type": "notice",
                        "notice_type": notice_type,
                        "group_id": group_id,
                        "user_id": sender_id,
                        "sub_type": sub_type,
                    }
                    task = asyncio.create_task(self._safe_handle_message(member_event))
                    self._tasks.add(task)
                    task.add_done_callback(self._tasks.discard)
            else:
                logger.debug(
                    f"收到通知事件: notice_type={notice_type}, sub_type={sub_type}"
                )
        elif post_type:
            logger.debug(
                f"收到事件: post_type={post_type}, meta={data.get('meta_event_type', '')}"
            )

    async def _safe_handle_message(
        self, data: dict[str, Any], ws: ClientConnection | None = None
    ) -> None:
        """安全地处理消息（捕获异常）"""
        token = self._event_ws.set(ws)
        try:
            if self._message_handler:
                await self._message_handler(data)
        except Exception as e:
            logger.exception(f"处理消息时出错: {e}")
        finally:
            self._event_ws.reset(token)

    async def run_with_reconnect(
        self,
        reconnect_interval: float = 5.0,
        *,
        on_connected: Callable[[], None] | None = None,
    ) -> None:
        """带自动重连的运行"""
        self._should_stop = False
        reconnect_count = 0

        try:
            while not self._should_stop:
                try:
                    if reconnect_count > 0:
                        logger.info(
                            f"[WebSocket] 正在尝试第 {reconnect_count} 次重连..."
                        )
                    await self.connect()
                    reconnect_count = 0  # 连接成功重置计数
                    if on_connected is not None:
                        on_connected()
                    await self.run()
                except websockets.ConnectionClosed as e:
                    logger.warning(f"[WebSocket] 连接已断开: {e}")
                except Exception as e:
                    logger.error(f"[WebSocket] 发生错误: {e}")

                if self._should_stop:
                    break

                reconnect_count += 1
                logger.info(f"{reconnect_interval} 秒后尝试重连...")
                await asyncio.sleep(reconnect_interval)
        finally:
            await self._cancel_message_tasks()

    def stop(self) -> None:
        """停止运行"""
        self._should_stop = True
        self._running = False
