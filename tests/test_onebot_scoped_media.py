"""Exercise wire parameters without starting the bot, QQ, or a network listener."""

import asyncio
from typing import Any, cast
from unittest.mock import AsyncMock

import pytest

from Undefined.onebot.client import OneBotClient
from Undefined.onebot.file_errors import OneBotAPIError


@pytest.mark.parametrize(
    ("version", "expected"),
    [
        (
            {"app_name": "purehuman", "purehuman_scoped_media": True},
            {"file": "same", "file_id": "uuid", "message_id": 8, "group_id": 10},
        ),
        ({"app_name": "purehuman"}, {"file": "same", "file_id": "uuid"}),
        ({"app_name": "NapCat.Onebot"}, {"file": "uuid"}),
        (
            {"app_name": "other", "purehuman_scoped_media": True},
            {"file": "same", "file_id": "uuid"},
        ),
    ],
)
async def test_media_profile_contract(
    version: dict[str, Any], expected: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    client = OneBotClient("ws://unused")
    client.ws = cast(Any, object())
    calls: list[tuple[str, dict[str, Any]]] = []

    async def api(action: str, params: dict[str, Any]) -> dict[str, Any]:
        calls.append((action, params))
        return {
            "status": "ok",
            "data": version if action == "get_version_info" else {"file": "path"},
        }

    monkeypatch.setattr(client, "_call_api", api)
    origin = client.capture_media_origin(message_id="8", group_id=10)
    await asyncio.gather(
        *(client.get_file_info("same", file_id="uuid", origin=origin) for _ in range(4))
    )
    assert calls == [("get_version_info", {})] + [("get_file", expected)] * 4
    await client.get_image_info("photo")
    assert calls[-1] == ("get_image", {"file": "photo"})
    stream = AsyncMock(side_effect=[OneBotAPIError("unsupported", 1404), (None, {})])
    monkeypatch.setattr(client, "_call_download_stream", stream)
    await client.download_file_image_stream(
        "same", file_id="uuid", origin=origin, max_bytes=124
    )
    assert [call.args[0] for call in stream.await_args_list] == [
        "download_file_image_stream",
        "download_file_stream",
    ]
    assert all(
        call.args[1] == {**expected, "chunk_size": 65536}
        and call.kwargs["max_bytes"] == 124
        for call in stream.await_args_list
    )


async def test_reconnect_invalidates_profile_and_origin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = OneBotClient("ws://unused")
    client.ws = cast(Any, object())
    origin = client.capture_media_origin(message_id=5, user_id=6)
    first = AsyncMock(side_effect=TimeoutError())
    monkeypatch.setattr(client, "_call_api", first)
    assert await client.get_backend_profile() == "unknown"
    assert await client.get_backend_profile() == "unknown"
    assert first.await_count == 1
    client.ws = cast(Any, object())
    second = AsyncMock(
        return_value={"status": "ok", "data": {"app_name": "NapCat.Onebot"}}
    )
    monkeypatch.setattr(client, "_call_api", second)
    with pytest.raises(ConnectionError):
        await client.get_image_info("same", origin=origin)
    second.assert_not_called()
    assert await client.get_backend_profile() == "napcat"
