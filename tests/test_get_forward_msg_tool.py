from __future__ import annotations

import base64
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest

from Undefined.attachments import forward_snapshot
from Undefined.attachments import AttachmentRegistry
from Undefined.skills.toolsets.messages.get_forward_msg.handler import execute

_PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR"
    b"\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00"
    b"\x90wS\xde"
    b"\x00\x00\x00\x0cIDATx\x9cc``\x00\x00\x00\x02\x00\x01"
    b"\x0b\xe7\x02\x9d"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)


@pytest.mark.asyncio
async def test_get_forward_msg_accepts_forward_uid_and_registers_nested_refs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        forward_snapshot,
        "FORWARD_SNAPSHOT_CACHE_DIR",
        tmp_path / "forward_snapshots",
    )
    registry = AttachmentRegistry(
        registry_path=tmp_path / "attachment_registry.json",
        cache_dir=tmp_path / "attachments",
    )
    forward_record = await registry.register_forward_reference(
        "group:10001",
        "raw-forward-1",
    )
    payload = base64.b64encode(_PNG_BYTES).decode("ascii")
    seen_ids: list[str] = []

    async def _get_forward(forward_id: str) -> list[dict[str, Any]]:
        seen_ids.append(forward_id)
        return [
            {
                "sender": {"nickname": "Alice", "user_id": 123},
                "time": 1_700_000_000,
                "message": [
                    {"type": "text", "data": {"text": "第一层"}},
                    {"type": "image", "data": {"file": f"base64://{payload}"}},
                    {"type": "forward", "data": {"id": "raw-forward-2"}},
                ],
            }
        ]

    result = await execute(
        {"message_id": forward_record.uid},
        {
            "attachment_registry": registry,
            "get_forward_msg_callback": _get_forward,
            "group_id": 10001,
            "request_type": "group",
        },
    )

    assert seen_ids == ["raw-forward-1", "raw-forward-2"]
    assert "节点 1-1/1" in result
    assert "第一层" in result
    assert '<attachment uid="pic_' in result
    assert '<forward uid="forward_' in result


@pytest.mark.asyncio
async def test_get_forward_msg_supports_raw_id_and_pagination() -> None:
    async def _get_forward(forward_id: str) -> list[dict[str, Any]]:
        assert forward_id == "raw-forward"
        return [
            {"message": [{"type": "text", "data": {"text": "n0"}}]},
            {"message": [{"type": "text", "data": {"text": "n1"}}]},
            {"message": [{"type": "text", "data": {"text": "n2"}}]},
        ]

    result = await execute(
        {"message_id": "raw-forward", "offset": 1, "limit": 1},
        {"get_forward_msg_callback": _get_forward},
    )

    assert "节点 2-2/3" in result
    assert "n1" in result
    assert "n0" not in result
    assert "offset=2" in result


@pytest.mark.asyncio
async def test_get_forward_msg_uses_snapshot_when_nested_forward_becomes_unavailable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        forward_snapshot,
        "FORWARD_SNAPSHOT_CACHE_DIR",
        tmp_path / "forward_snapshots",
    )
    registry = AttachmentRegistry(
        registry_path=tmp_path / "attachment_registry.json",
        cache_dir=tmp_path / "attachments",
    )
    outer_record = await registry.register_forward_reference(
        "group:10001",
        "outer-forward",
    )
    seen_ids: list[str] = []

    async def _get_forward(forward_id: str) -> list[dict[str, Any]]:
        seen_ids.append(forward_id)
        if forward_id == "outer-forward":
            return [
                {
                    "sender": {"nickname": "Alice", "user_id": 123},
                    "message": [
                        {"type": "text", "data": {"text": "外层"}},
                        {"type": "forward", "data": {"id": "nested-forward"}},
                    ],
                }
            ]
        if forward_id == "nested-forward" and seen_ids.count("nested-forward") == 1:
            return [
                {
                    "sender": {"nickname": "Bob", "user_id": 456},
                    "message": [
                        {"type": "text", "data": {"text": "内层内容"}},
                    ],
                }
            ]
        return []

    context = {
        "attachment_registry": registry,
        "get_forward_msg_callback": _get_forward,
        "group_id": 10001,
        "request_type": "group",
    }

    outer_result = await execute({"message_id": outer_record.uid}, context)

    assert "外层" in outer_result
    assert "nested-forward" in seen_ids
    nested_records = [
        record
        for record in registry._records.values()
        if record.media_type == "forward" and record.source_ref == "nested-forward"
    ]
    assert len(nested_records) == 1

    nested_result = await execute({"message_id": nested_records[0].uid}, context)

    assert "来自本地快照" in nested_result
    assert "内层内容" in nested_result
    assert seen_ids.count("nested-forward") == 1

    raw_nested_result = await execute({"message_id": "nested-forward"}, context)

    assert "来自本地快照" in raw_nested_result
    assert "内层内容" in raw_nested_result
    assert seen_ids.count("nested-forward") == 1


@pytest.mark.asyncio
async def test_get_forward_msg_reports_unavailable_forward_metadata(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        forward_snapshot,
        "FORWARD_SNAPSHOT_CACHE_DIR",
        tmp_path / "forward_snapshots",
    )
    registry = AttachmentRegistry(
        registry_path=tmp_path / "attachment_registry.json",
        cache_dir=tmp_path / "attachments",
    )
    record = await registry.register_forward_reference(
        "group:10001",
        "nested-forward",
        segment_data={"id": "nested-forward", "resid": "resid-forward"},
    )

    async def _get_forward(_forward_id: str) -> list[dict[str, Any]]:
        return []

    result = await execute(
        {"message_id": record.uid},
        {
            "attachment_registry": registry,
            "get_forward_msg_callback": _get_forward,
            "group_id": 10001,
            "request_type": "group",
        },
    )

    assert "协议端当前无法回源该层合并转发" in result
    assert "源 ID: nested-forward" in result
    assert "原始字段:" in result
    assert "resid=resid-forward" in result


@pytest.mark.asyncio
async def test_get_forward_msg_parses_standard_onebot_message_nodes() -> None:
    from Undefined.onebot.client import OneBotClient

    client = OneBotClient("ws://example.invalid")
    captured: list[tuple[str, dict[str, Any] | None]] = []

    async def _fake_call(
        action: str, params: dict[str, Any] | None = None, **_kwargs: Any
    ) -> dict[str, Any]:
        captured.append((action, params))
        return {
            "status": "ok",
            "retcode": 0,
            "data": {
                "message": [
                    {
                        "type": "node",
                        "data": {
                            "user_id": "20002",
                            "nickname": "StandardBot",
                            "content": [
                                {"type": "text", "data": {"text": "标准节点正文"}}
                            ],
                        },
                    }
                ]
            },
        }

    client._call_api = _fake_call  # type: ignore[method-assign]
    nodes = await client.get_forward_msg("fwd-std-1")
    assert captured == [
        ("get_forward_msg", {"id": "fwd-std-1", "message_id": "fwd-std-1"})
    ]
    assert len(nodes) == 1

    async def _callback(_forward_id: str) -> list[dict[str, Any]]:
        return nodes

    result = await execute(
        {"message_id": "fwd-std-1"},
        {"get_forward_msg_callback": _callback},
    )
    assert 'sender="StandardBot"' in result
    assert 'sender_id="20002"' in result
    assert "标准节点正文" in result


@pytest.mark.asyncio
async def test_readonly_forward_lookup_skips_snapshot_and_attachment_persistence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import Undefined.skills.toolsets.messages.get_forward_msg.handler as handler_mod

    save_mock = AsyncMock()
    tree_mock = AsyncMock()
    register_mock = AsyncMock()
    monkeypatch.setattr(
        handler_mod, "load_forward_snapshot", AsyncMock(return_value=[])
    )
    monkeypatch.setattr(handler_mod, "save_forward_snapshot", save_mock)
    monkeypatch.setattr(handler_mod, "snapshot_forward_tree", tree_mock)
    monkeypatch.setattr(handler_mod, "register_message_attachments", register_mock)

    class _FakeRecord:
        media_type = "forward"
        source_ref = "raw-ro-1"

    class _FakeRegistry:
        def resolve(self, uid: str, scope_key: str) -> Any:
            if uid == "forward_ro1" and scope_key == "group:100":
                return _FakeRecord()
            return None

    async def _callback(_forward_id: str) -> list[dict[str, Any]]:
        return [
            {
                "type": "node",
                "data": {
                    "user_id": "20002",
                    "nickname": "ReadOnlyBot",
                    "content": [
                        {"type": "text", "data": {"text": "只读转发正文"}},
                        {"type": "image", "data": {"file": "img.png"}},
                    ],
                },
            }
        ]

    result = await execute(
        {"message_id": "forward_ro1"},
        {
            "group_id": 100,
            "request_type": "group",
            "attachment_registry": _FakeRegistry(),
            "get_forward_msg_callback": _callback,
            "readonly_forward_lookup": True,
        },
    )

    assert "只读转发正文" in result
    assert "[图片]" in result
    save_mock.assert_not_awaited()
    tree_mock.assert_not_awaited()
    register_mock.assert_not_awaited()
