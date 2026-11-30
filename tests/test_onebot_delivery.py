from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock

import pytest

from Undefined.context import RequestContext
from Undefined.config.onebot import FileSendSettings
from Undefined.onebot.file_errors import OneBotAPIError
from Undefined.onebot.client import (
    OneBotClient,
    OneBotDeliveryUncertainError,
)
from Undefined.utils.coerce import was_message_sent


class _RespondingWebSocket:
    close_code: int | None = None

    def __init__(
        self,
        client: OneBotClient,
        response: dict[str, Any],
    ) -> None:
        self.client = client
        self.response = response
        self.send_count = 0
        self.requests: list[dict[str, Any]] = []

    async def send(self, payload: str) -> None:
        self.send_count += 1
        request = json.loads(payload)
        self.requests.append(request)
        echo = str(request["echo"])
        response = {**self.response, "echo": echo}
        self.client._pending_responses[echo].set_result(response)


class _SilentWebSocket:
    close_code: int | None = None

    def __init__(self) -> None:
        self.sent = asyncio.Event()

    async def send(self, payload: str) -> None:
        self.sent.set()


@pytest.mark.asyncio
async def test_delivery_cancellation_propagates_and_blocks_repeat() -> None:
    client = OneBotClient(
        "ws://example.invalid", config_getter=lambda: FileSendSettings("local")
    )
    websocket = _SilentWebSocket()
    client.ws = cast(Any, websocket)

    async with RequestContext(
        request_type="group",
        group_id=10001,
        sender_id=20002,
    ) as request_context:
        task = asyncio.create_task(client.send_group_message(10001, "hello"))
        await websocket.sent.wait()
        task.cancel()
        # 取消必须原样传播，不能被改写成普通投递错误。
        with pytest.raises(asyncio.CancelledError):
            await task

        # 请求可能已发出：同一请求内相同投递仍禁止重发。
        with pytest.raises(OneBotDeliveryUncertainError):
            await client.send_group_message(10001, "hello")
        assert was_message_sent(request_context) is True

    assert not client._pending_responses


@pytest.mark.parametrize("target_type", ["group", "private"])
@pytest.mark.parametrize("upload_file", [False, True])
async def test_default_client_preserves_local_file_delivery(
    tmp_path: Path, target_type: str, upload_file: bool
) -> None:
    client = OneBotClient("ws://example.invalid")
    websocket = _RespondingWebSocket(client, {"status": "ok"})
    client.ws = cast(Any, websocket)
    # 本地模式允许把 Bot 上不存在的路径交给协议端，不会读取或上传该文件。
    path = tmp_path / "legacy.png"
    media = [{"type": "image", "data": {"file": str(path)}}]
    if upload_file:
        if target_type == "group":
            await client.upload_group_file(1, str(path))
        else:
            await client.upload_private_file(1, str(path))
    elif target_type == "group":
        await client.send_group_message(1, media)
    else:
        await client.send_private_message(1, media)
    assert websocket.send_count == 1
    request = websocket.requests[0]
    if upload_file:
        assert request["action"] == f"upload_{target_type}_file"
        assert request["params"]["file"] == path.as_uri()
        assert request["params"]["name"] == path.name
    else:
        assert request["action"] == f"send_{target_type}_msg"
        assert request["params"]["message"] == media


@pytest.mark.asyncio
async def test_upload_group_file_does_not_fallback_or_repeat_after_timeout(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = OneBotClient(
        "ws://example.invalid", config_getter=lambda: FileSendSettings("local")
    )
    websocket = _RespondingWebSocket(
        client,
        {
            "status": "failed",
            "retcode": 1200,
            "message": (
                "Timeout: NTEvent serviceAndMethod:NodeIKernelMsgService/sendMsg "
                "ListenerName:NodeIKernelMsgListener/onMsgInfoListUpdate"
            ),
        },
    )
    client.ws = cast(Any, websocket)
    fallback = AsyncMock(return_value={"status": "ok"})
    monkeypatch.setattr(client, "send_group_message", fallback)
    file_path = tmp_path / "song.mp3"

    async with RequestContext(
        request_type="group",
        group_id=10001,
        sender_id=20002,
    ) as request_context:
        with pytest.raises(OneBotDeliveryUncertainError):
            await client.upload_group_file(10001, str(file_path), "song.mp3")

        with pytest.raises(OneBotDeliveryUncertainError):
            await client.upload_group_file(10001, str(file_path), "song.mp3")

        assert was_message_sent(request_context) is True

    assert websocket.send_count == 1
    fallback.assert_not_awaited()


@pytest.mark.asyncio
async def test_upload_group_file_keeps_fallback_for_definitive_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = OneBotClient(
        "ws://example.invalid", config_getter=lambda: FileSendSettings("local")
    )
    upload = AsyncMock(
        side_effect=[OneBotAPIError("消息体无法解析", 1200), {"status": "ok"}]
    )
    monkeypatch.setattr(client, "_call_api_raw", upload)
    file_path = tmp_path / "song.mp3"

    result = await client.upload_group_file(10001, str(file_path), "song.mp3")

    assert result == {"status": "ok"}
    assert [call.args[0] for call in upload.await_args_list] == [
        "upload_group_file",
        "send_group_msg",
    ]
    assert (
        upload.await_args_list[0].args[1]["file"]
        == upload.await_args_list[1].args[1]["message"][0]["data"]["file"]
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("target_type", ["group", "private"])
async def test_uncertain_message_delivery_respects_mark_sent_false(
    target_type: str,
) -> None:
    client = OneBotClient("ws://example.invalid")
    websocket = _RespondingWebSocket(
        client,
        {
            "status": "failed",
            "retcode": 1200,
            "message": "Timeout while waiting for sendMsg",
        },
    )
    client.ws = cast(Any, websocket)

    async with RequestContext(
        request_type=target_type,
        group_id=10001 if target_type == "group" else None,
        user_id=20002 if target_type == "private" else None,
        sender_id=20002,
    ) as request_context:
        for _ in range(2):
            with pytest.raises(OneBotDeliveryUncertainError):
                if target_type == "group":
                    await client.send_group_message(
                        10001,
                        "background announcement",
                        mark_sent=False,
                    )
                else:
                    await client.send_private_message(
                        20002,
                        "background announcement",
                        mark_sent=False,
                    )

        assert was_message_sent(request_context) is False

    assert websocket.send_count == 1


@pytest.mark.asyncio
async def test_response_wait_timeout_respects_mark_sent_false(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = OneBotClient("ws://example.invalid")
    websocket = _RespondingWebSocket(client, {"status": "ok"})
    client.ws = cast(Any, websocket)
    wait_for = AsyncMock(side_effect=asyncio.TimeoutError)
    monkeypatch.setattr("Undefined.onebot.client.asyncio.wait_for", wait_for)

    async with RequestContext(
        request_type="private",
        user_id=20002,
        sender_id=20002,
    ) as request_context:
        with pytest.raises(OneBotDeliveryUncertainError):
            await client.send_private_message(
                20002,
                "background announcement",
                mark_sent=False,
            )

        assert was_message_sent(request_context) is False

    wait_for.assert_awaited_once()
    assert websocket.send_count == 1


@pytest.mark.asyncio
async def test_retcode_200_distinguishes_napcat_definitive_error_from_uncertain() -> (
    None
):
    # 1. NapCat 所有业务异常统一为 retcode=200，普通文案必须保留为 OneBotAPIError 以便正常回退
    client_napcat = OneBotClient("ws://example.invalid")
    ws_napcat = _RespondingWebSocket(
        client_napcat,
        {
            "status": "failed",
            "retcode": 200,
            "message": "消息体无法解析, 请检查是否发送了不支持的消息类型",
        },
    )
    client_napcat.ws = cast(Any, ws_napcat)
    with pytest.raises(OneBotAPIError):
        await client_napcat.send_private_message(20002, "hello")

    # 2. 协议端断连/不确定响应携带语义词时，触发 OneBotDeliveryUncertainError
    client_ph = OneBotClient("ws://example.invalid")
    ws_ph = _RespondingWebSocket(
        client_ph,
        {
            "status": "failed",
            "retcode": 200,
            "message": "QQ 未确认结果（结果未知 / delivery uncertain，请勿盲目重试）",
        },
    )
    client_ph.ws = cast(Any, ws_ph)
    with pytest.raises(OneBotDeliveryUncertainError):
        await client_ph.send_private_message(20002, "hello")

    # 3. 显式 delivery_uncertain=True 同样触发 OneBotDeliveryUncertainError
    client_flag = OneBotClient("ws://example.invalid")
    ws_flag = _RespondingWebSocket(
        client_flag,
        {
            "status": "failed",
            "retcode": 200,
            "message": "upstream interrupted",
            "delivery_uncertain": True,
        },
    )
    client_flag.ws = cast(Any, ws_flag)
    with pytest.raises(OneBotDeliveryUncertainError):
        await client_flag.send_group_message(10001, "hello")


class _StreamingWebSocket:
    close_code: int | None = None

    def __init__(self, client: OneBotClient, responder: Any) -> None:
        self.client = client
        self.responder = responder
        self.requests: list[dict[str, Any]] = []

    async def send(self, payload: str) -> None:
        request = json.loads(payload)
        self.requests.append(request)
        echo = str(request["echo"])
        frames = self.responder(request, echo)
        for frame in frames:
            await self.client._dispatch_message(frame)


@pytest.mark.asyncio
async def test_download_file_image_stream_reassembles_chunks_and_falls_back() -> None:
    client = OneBotClient("ws://example.invalid")
    raw_bytes = b"PNG_DATA_" + bytes(range(200))

    def _responder(request: dict[str, Any], echo: str) -> list[dict[str, Any]]:
        if request["action"] == "download_file_image_stream":
            return [
                {
                    "status": "failed",
                    "retcode": 1404,
                    "message": "未知动作",
                    "data": {"type": "error", "data_type": "error"},
                    "stream": "stream-action",
                    "echo": echo,
                }
            ]
        part1 = raw_bytes[:100]
        part2 = raw_bytes[100:]
        return [
            {
                "status": "ok",
                "retcode": 0,
                "stream": "stream-action",
                "echo": echo,
                "data": {
                    "type": "stream",
                    "data_type": "file_info",
                    "file_name": "pic.png",
                    "file_size": len(raw_bytes),
                    "chunk_size": 100,
                },
            },
            # 故意颠倒分片顺序，验证客户端按 index 重排拼接
            {
                "status": "ok",
                "retcode": 0,
                "stream": "stream-action",
                "echo": echo,
                "data": {
                    "type": "stream",
                    "data_type": "file_chunk",
                    "index": 1,
                    "data": base64.b64encode(part2).decode("ascii"),
                    "size": len(part2),
                },
            },
            {
                "status": "ok",
                "retcode": 0,
                "stream": "stream-action",
                "echo": echo,
                "data": {
                    "type": "stream",
                    "data_type": "file_chunk",
                    "index": 0,
                    "data": base64.b64encode(part1).decode("ascii"),
                    "size": len(part1),
                },
            },
            {
                "status": "ok",
                "retcode": 0,
                "stream": "stream-action",
                "echo": echo,
                "data": {
                    "type": "response",
                    "data_type": "file_complete",
                    "total_chunks": 2,
                    "total_bytes": len(raw_bytes),
                },
            },
        ]

    ws = _StreamingWebSocket(client, _responder)
    client.ws = cast(Any, ws)

    tmp_path, meta = await client.download_file_image_stream("pic-uuid-1")
    try:
        assert [req["action"] for req in ws.requests] == [
            "download_file_image_stream",
            "download_file_stream",
        ]
        assert tmp_path.read_bytes() == raw_bytes
        assert meta["file_name"] == "pic.png"
        assert meta["total_bytes"] == len(raw_bytes)
    finally:
        tmp_path.unlink(missing_ok=True)
    assert not client._pending_streams


@pytest.mark.asyncio
async def test_download_file_stream_enforces_max_bytes_and_cleans_up() -> None:
    client = OneBotClient("ws://example.invalid")

    def _oversize_responder(
        _request: dict[str, Any], echo: str
    ) -> list[dict[str, Any]]:
        return [
            {
                "status": "ok",
                "retcode": 0,
                "stream": "stream-action",
                "echo": echo,
                "data": {
                    "type": "stream",
                    "data_type": "file_info",
                    "file_name": "big.bin",
                    "file_size": 1024,
                    "chunk_size": 512,
                },
            }
        ]

    client.ws = cast(Any, _StreamingWebSocket(client, _oversize_responder))
    with pytest.raises(ValueError, match="超过限制"):
        await client.download_file_stream("big-file", max_bytes=256)
    assert not client._pending_streams

    def _error_responder(_request: dict[str, Any], echo: str) -> list[dict[str, Any]]:
        return [
            {
                "status": "failed",
                "retcode": 1200,
                "message": "file not found",
                "data": {"type": "error", "data_type": "error"},
                "stream": "stream-action",
                "echo": echo,
            }
        ]

    client.ws = cast(Any, _StreamingWebSocket(client, _error_responder))
    with pytest.raises(OneBotAPIError):
        await client.download_file_stream("missing-file")
    assert not client._pending_streams


@pytest.mark.asyncio
async def test_set_msg_emoji_like_derives_unicode_and_qq_emoji_types() -> None:
    sent_requests: list[dict[str, Any]] = []

    class _CapturingWS:
        close_code: int | None = None

        def __init__(self, c: OneBotClient) -> None:
            self._client = c

        async def send(self, payload: str) -> None:
            req = json.loads(payload)
            sent_requests.append(req)
            echo = str(req["echo"])
            await self._client._dispatch_message(
                {"status": "ok", "retcode": 0, "data": {}, "echo": echo}
            )

    client = OneBotClient("ws://example.invalid")
    client.ws = cast(Any, _CapturingWS(client))

    await client.set_msg_emoji_like(100, 128077, set_like=True)
    await client.set_msg_emoji_like(100, 128077, set_like=False)
    await client.set_msg_emoji_like(100, 76, set_like=True)

    assert len(sent_requests) == 3
    assert sent_requests[0]["params"]["emoji_type"] == "2"
    assert sent_requests[0]["params"]["emojiType"] == "2"
    assert sent_requests[1]["params"]["emoji_type"] == "2"
    assert sent_requests[1]["params"]["set"] is False
    assert sent_requests[2]["params"]["emoji_type"] == "1"
    assert sent_requests[2]["params"]["emojiType"] == "1"


@pytest.mark.asyncio
async def test_bugfix_process_messages_falls_back_to_image_stream(
    tmp_path: Path,
) -> None:
    from Undefined.services.bugfix_command import BugfixCommandMixin

    stream_file = tmp_path / "streamed_bugfix.png"
    stream_file.write_bytes(b"\x89PNG\r\n\x1a\n")
    analyzed_sources: list[str] = []

    async def _analyze_multimodal(
        source: str, kind: str, *, strict_image_limit: int
    ) -> dict[str, str]:
        from Undefined.ai.multimodal.analyzer import MediaReadError

        assert strict_image_limit == 20 * 1024 * 1024
        analyzed_sources.append(f"{kind}:{source}")
        if not source.endswith("streamed_bugfix.png"):
            raise MediaReadError("container path missing")
        return {"description": "截图摘要", "ocr_text": "ERR"}

    class _DummyBugfix(BugfixCommandMixin):
        def __init__(self) -> None:
            self.ai = cast(Any, SimpleNamespace(analyze_multimodal=_analyze_multimodal))
            self.onebot = cast(
                Any,
                SimpleNamespace(
                    get_image_info=AsyncMock(
                        return_value={"url": "", "file": "/container/missing.png"}
                    ),
                    download_file_image_stream=AsyncMock(
                        return_value=(stream_file, {"file_name": "pic.png"})
                    ),
                ),
            )

    dummy = _DummyBugfix()
    output = await dummy._process_messages(
        [
            {
                "sender": {"user_id": 10001},
                "time": 1732800000,
                "message": [
                    {"type": "text", "data": {"text": "看这个报错 "}},
                    {"type": "image", "data": {"file": "missing.png"}},
                ],
            }
        ]
    )

    assert "[pic]<desc>截图摘要</desc><text>ERR</text>[/pic]" in output
    assert any(s.endswith("streamed_bugfix.png") for s in analyzed_sources)
    assert not stream_file.exists()
