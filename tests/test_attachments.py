from __future__ import annotations

import asyncio
import base64
import os
import time
from pathlib import Path
from typing import Any

import httpx
import pytest

from Undefined.attachments import forward_snapshot
from Undefined.attachments import remote as attachment_remote
from Undefined.attachments import segments as attachment_segments
from Undefined.attachments import (
    AttachmentRecord,
    AttachmentRegistry,
    append_attachment_text,
    attachment_refs_to_xml,
    load_forward_snapshot,
    register_message_attachments,
    render_message_with_pic_placeholders,
)
from Undefined.utils import io as io_utils


_PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR"
    b"\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00"
    b"\x90wS\xde"
    b"\x00\x00\x00\x0cIDATx\x9cc``\x00\x00\x00\x02\x00\x01"
    b"\x0b\xe7\x02\x9d"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)


@pytest.fixture(autouse=True)
def _mock_remote_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    async def resolve(host: str, port: int) -> tuple[str, ...]:
        return ("93.184.216.34",)

    monkeypatch.setattr(attachment_remote, "resolve_host_addresses", resolve)


@pytest.mark.asyncio
async def test_attachment_registry_persists_and_respects_scope(
    tmp_path: Path,
) -> None:
    registry_path = tmp_path / "attachment_registry.json"
    cache_dir = tmp_path / "attachments"
    registry = AttachmentRegistry(registry_path=registry_path, cache_dir=cache_dir)

    record = await registry.register_bytes(
        "group:10001",
        _PNG_BYTES,
        kind="image",
        display_name="cat.png",
        source_kind="test",
    )

    reloaded = AttachmentRegistry(registry_path=registry_path, cache_dir=cache_dir)
    await reloaded.load()
    assert reloaded.resolve(record.uid, "group:10001") is not None
    assert reloaded.resolve(record.uid, "group:10002") is None


@pytest.mark.asyncio
async def test_attachment_registry_load_uses_async_read_json(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    registry_path = tmp_path / "attachment_registry.json"
    cache_dir = tmp_path / "attachments"
    cache_dir.mkdir(parents=True, exist_ok=True)
    cached_file = cache_dir / "pic_async123.png"
    cached_file.write_bytes(_PNG_BYTES)
    seen_calls: list[tuple[Path, bool]] = []
    payload = {
        "pic_async123": {
            "uid": "pic_async123",
            "scope_key": "group:10001",
            "kind": "image",
            "media_type": "image",
            "display_name": "cat.png",
            "source_kind": "test",
            "source_ref": "test",
            "local_path": str(cached_file),
            "mime_type": "image/png",
            "sha256": "digest",
            "created_at": "2026-04-02T00:00:00",
        }
    }

    async def _fake_read_json(file_path: str | Path, use_lock: bool = False) -> Any:
        seen_calls.append((Path(file_path), use_lock))
        return payload

    def _unexpected_sync_read_text(_self: Path, *_args: Any, **_kwargs: Any) -> str:
        raise AssertionError(
            "should use async read_json helper instead of Path.read_text"
        )

    monkeypatch.setattr(io_utils, "read_json", _fake_read_json)
    monkeypatch.setattr(Path, "read_text", _unexpected_sync_read_text)

    registry = AttachmentRegistry(registry_path=registry_path, cache_dir=cache_dir)
    assert seen_calls == []
    await registry.load()

    assert seen_calls == [(registry_path, False)]
    assert registry.resolve("pic_async123", "group:10001") is not None


def test_attachment_refs_to_xml_includes_meme_semantic_metadata() -> None:
    xml = attachment_refs_to_xml(
        [
            {
                "uid": "pic_global01",
                "kind": "image",
                "media_type": "image",
                "display_name": "meme.png",
                "source_kind": "meme_library",
                "semantic_kind": "meme",
                "description": "无语猫猫表情包",
            }
        ]
    )

    assert 'source_kind="meme_library"' in xml
    assert 'semantic_kind="meme"' in xml
    assert 'description="无语猫猫表情包"' in xml


def test_attachment_refs_to_xml_includes_music_semantic_metadata() -> None:
    xml = attachment_refs_to_xml(
        [
            {
                "uid": "file_music01",
                "kind": "audio",
                "media_type": "audio",
                "display_name": "测试歌曲 - 测试歌手.mp3",
                "source_kind": "lxmusic2api_audio",
                "semantic_kind": "music",
                "description": "[音乐] 名称：测试歌曲；歌手/作者：测试歌手；音质：320 kbps",
            }
        ]
    )

    assert 'type="audio"' in xml
    assert 'source_kind="lxmusic2api_audio"' in xml
    assert 'semantic_kind="music"' in xml
    assert "名称：测试歌曲" in xml
    assert "歌手/作者：测试歌手" in xml


def test_attachment_refs_to_xml_includes_url_reference_source() -> None:
    xml = attachment_refs_to_xml(
        [
            {
                "uid": "file_remote01",
                "kind": "file",
                "media_type": "file",
                "display_name": "big.zip",
                "source_kind": "remote_file_reference",
                "source_ref": "https://example.com/big.zip",
            }
        ]
    )

    assert 'source_ref="https://example.com/big.zip"' in xml


def test_append_attachment_text_uses_unified_attachment_tags() -> None:
    result = append_attachment_text(
        "看这张",
        [
            {
                "uid": "pic_demo",
                "kind": "image",
                "media_type": "image",
                "display_name": "demo.png",
            }
        ],
    )

    assert result == '看这张\n附件: <attachment uid="pic_demo"/>'
    assert "[图片 uid=" not in result


@pytest.mark.asyncio
async def test_remote_attachment_above_limit_keeps_url_reference(
    tmp_path: Path,
) -> None:
    async def _handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={
                "content-length": "4096",
                "content-type": "application/zip",
            },
            content=b"",
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
        registry = AttachmentRegistry(
            registry_path=tmp_path / "attachment_registry.json",
            cache_dir=tmp_path / "attachments",
            http_client=client,
            remote_download_max_bytes=1024,
        )

        record = await registry.register_remote_url(
            "group:10001",
            "https://example.com/big.zip",
            kind="file",
            display_name="big.zip",
            source_kind="remote_file",
        )

    assert record.uid.startswith("file_")
    assert record.local_path is None
    assert record.source_kind == "remote_file_reference"
    assert record.source_ref == "https://example.com/big.zip"
    assert record.mime_type == "application/zip"
    assert "超过下载上限" in record.description
    assert record.prompt_ref()["source_ref"] == "https://example.com/big.zip"

    reloaded = AttachmentRegistry(
        registry_path=tmp_path / "attachment_registry.json",
        cache_dir=tmp_path / "attachments",
    )
    await reloaded.load()
    resolved = await reloaded.resolve_async(record.uid, "group:10001")

    assert resolved is not None
    assert resolved.local_path is None
    assert resolved.source_ref == "https://example.com/big.zip"


@pytest.mark.asyncio
async def test_remote_attachment_zero_limit_does_not_request_url(
    tmp_path: Path,
) -> None:
    requests = 0

    async def _handler(_request: httpx.Request) -> httpx.Response:
        nonlocal requests
        requests += 1
        return httpx.Response(200, content=b"unexpected")

    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
        registry = AttachmentRegistry(
            registry_path=tmp_path / "attachment_registry.json",
            cache_dir=tmp_path / "attachments",
            http_client=client,
            remote_download_max_bytes=0,
        )

        record = await registry.register_remote_url(
            "group:10001",
            "https://example.com/remote.bin",
            kind="file",
            display_name="remote.bin",
        )

    assert requests == 0
    assert record.local_path is None
    assert record.source_ref == "https://example.com/remote.bin"
    assert "remote_download_max_size_mb=0" in record.description


@pytest.mark.asyncio
async def test_remote_reference_uses_url_not_provenance_source_ref(
    tmp_path: Path,
) -> None:
    registry = AttachmentRegistry(
        registry_path=tmp_path / "attachment_registry.json",
        cache_dir=tmp_path / "attachments",
        remote_download_max_bytes=0,
    )

    record = await registry.register_remote_url(
        "group:10001",
        "https://example.com/avatar.jpg",
        kind="image",
        display_name="avatar.jpg",
        source_kind="get_avatar",
        source_ref="qq:12345",
    )
    rendered = await render_message_with_pic_placeholders(
        f'<attachment uid="{record.uid}"/>',
        registry=registry,
        scope_key="group:10001",
        strict=True,
    )

    assert record.local_path is None
    assert record.source_ref == "https://example.com/avatar.jpg"
    assert record.segment_data["original_source_ref"] == "qq:12345"
    assert "file=https://example.com/avatar.jpg" in rendered.delivery_text
    assert "original_source_ref" not in rendered.delivery_text


@pytest.mark.asyncio
async def test_register_message_attachments_remote_reference_keeps_resolved_url(
    tmp_path: Path,
) -> None:
    registry = AttachmentRegistry(
        registry_path=tmp_path / "attachment_registry.json",
        cache_dir=tmp_path / "attachments",
        remote_download_max_bytes=0,
    )

    async def _resolve_image_url(_file_id: str) -> str:
        return "https://example.com/onebot-image.jpg"

    result = await register_message_attachments(
        registry=registry,
        segments=[{"type": "image", "data": {"file": "onebot-file-id"}}],
        scope_key="group:10001",
        resolve_image_url=_resolve_image_url,
    )
    uid = result.attachments[0]["uid"]
    record = registry.resolve(uid, "group:10001")
    assert record is not None

    rendered = await render_message_with_pic_placeholders(
        f'<attachment uid="{uid}"/>',
        registry=registry,
        scope_key="group:10001",
        strict=True,
    )

    assert record.source_ref == "https://example.com/onebot-image.jpg"
    assert record.segment_data["original_source_ref"] == "onebot-file-id"
    assert "file=https://example.com/onebot-image.jpg" in rendered.delivery_text
    assert "original_source_ref" not in rendered.delivery_text


@pytest.mark.asyncio
async def test_register_message_attachments_falls_back_to_segment_url(
    tmp_path: Path,
) -> None:
    """get_image 失败时用消息段自带的 url 兜底，图片不能被静默丢弃。"""
    registry = AttachmentRegistry(
        registry_path=tmp_path / "attachment_registry.json",
        cache_dir=tmp_path / "attachments",
        remote_download_max_bytes=0,
    )

    async def _failing_resolver(_file_id: str) -> str:
        raise RuntimeError("get_image timeout")

    segment_url = "https://multimedia.nt.qq.com.cn/download?fileid=abc&rkey=xyz"
    result = await register_message_attachments(
        registry=registry,
        segments=[
            {
                "type": "image",
                "data": {
                    "file": "5d-5d04d373cf0a70c5ce79bbc8e137436b.gif",
                    "url": segment_url,
                },
            }
        ],
        scope_key="group:10001",
        resolve_image_url=_failing_resolver,
    )

    assert len(result.attachments) == 1
    uid = result.attachments[0]["uid"]
    record = registry.resolve(uid, "group:10001")
    assert record is not None
    assert record.kind == "image"
    assert record.source_kind.startswith("remote_image")
    assert record.source_ref == segment_url
    assert record.display_name == "5d-5d04d373cf0a70c5ce79bbc8e137436b.gif"
    assert record.segment_data["original_source_ref"] == (
        "5d-5d04d373cf0a70c5ce79bbc8e137436b.gif"
    )
    # 登记成功时段落文本是可引用的附件标签，而不是「图片丢了」的占位符
    assert result.normalized_text == f'<attachment uid="{uid}"/>'


@pytest.mark.asyncio
async def test_register_message_attachments_falls_back_when_resolver_returns_file_name(
    tmp_path: Path,
) -> None:
    """get_image 返回裸文件名（非 URL、非本地路径）时同样回落消息段 url。"""
    registry = AttachmentRegistry(
        registry_path=tmp_path / "attachment_registry.json",
        cache_dir=tmp_path / "attachments",
        remote_download_max_bytes=0,
    )

    async def _file_name_resolver(_file_id: str) -> str:
        return "5d-5d04d373cf0a70c5ce79bbc8e137436b.gif"

    segment_url = "https://multimedia.nt.qq.com.cn/download?fileid=abc&rkey=xyz"
    result = await register_message_attachments(
        registry=registry,
        segments=[
            {
                "type": "image",
                "data": {
                    "file": "5d-5d04d373cf0a70c5ce79bbc8e137436b.gif",
                    "url": segment_url,
                },
            }
        ],
        scope_key="group:10001",
        resolve_image_url=_file_name_resolver,
    )

    assert len(result.attachments) == 1
    record = registry.resolve(result.attachments[0]["uid"], "group:10001")
    assert record is not None
    assert record.source_ref == segment_url


@pytest.mark.asyncio
async def test_register_message_attachments_keeps_resolver_result_over_segment_url(
    tmp_path: Path,
) -> None:
    """解析成功时仍以 get_image 的结果为准，段内 url 不参与。"""
    registry = AttachmentRegistry(
        registry_path=tmp_path / "attachment_registry.json",
        cache_dir=tmp_path / "attachments",
        remote_download_max_bytes=0,
    )

    async def _resolve_image_url(_file_id: str) -> str:
        return "https://example.com/resolved.jpg"

    result = await register_message_attachments(
        registry=registry,
        segments=[
            {
                "type": "image",
                "data": {
                    "file": "5d-5d04d373cf0a70c5ce79bbc8e137436b.gif",
                    "url": "https://multimedia.nt.qq.com.cn/download?fileid=abc&rkey=xyz",
                },
            }
        ],
        scope_key="group:10001",
        resolve_image_url=_resolve_image_url,
    )

    record = registry.resolve(result.attachments[0]["uid"], "group:10001")
    assert record is not None
    assert record.source_ref == "https://example.com/resolved.jpg"


@pytest.mark.asyncio
async def test_remote_attachment_stream_over_limit_keeps_url_reference(
    tmp_path: Path,
) -> None:
    async def _handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "application/octet-stream"},
            content=b"x" * 2048,
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
        registry = AttachmentRegistry(
            registry_path=tmp_path / "attachment_registry.json",
            cache_dir=tmp_path / "attachments",
            http_client=client,
            remote_download_max_bytes=1024,
        )

        record = await registry.register_remote_url(
            "group:10001",
            "https://example.com/stream.bin",
            kind="file",
            display_name="stream.bin",
        )

    assert record.local_path is None
    assert record.source_ref == "https://example.com/stream.bin"


@pytest.mark.asyncio
async def test_remote_attachment_under_limit_is_cached(tmp_path: Path) -> None:
    payload = b"small file"

    async def _handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={
                "content-length": str(len(payload)),
                "content-type": "text/plain",
            },
            content=payload,
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
        registry = AttachmentRegistry(
            registry_path=tmp_path / "attachment_registry.json",
            cache_dir=tmp_path / "attachments",
            http_client=client,
            remote_download_max_bytes=1024,
        )

        record = await registry.register_remote_url(
            "group:10001",
            "https://example.com/small.txt",
            kind="file",
            display_name="small.txt",
            source_kind="remote_file",
        )

    assert record.local_path is not None
    assert Path(record.local_path).read_bytes() == payload
    assert record.source_kind == "remote_file"
    assert record.source_ref == "https://example.com/small.txt"


@pytest.mark.asyncio
async def test_attachment_cache_total_limit_prunes_local_copy_keeps_url(
    tmp_path: Path,
) -> None:
    async def _handler(request: httpx.Request) -> httpx.Response:
        name = request.url.path.rsplit("/", 1)[-1]
        size = 40 if name.startswith("first") else 8
        return httpx.Response(
            200,
            headers={"content-type": "text/plain"},
            content=name.encode("utf-8")[:1] * size,
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
        registry = AttachmentRegistry(
            registry_path=tmp_path / "attachment_registry.json",
            cache_dir=tmp_path / "attachments",
            http_client=client,
            max_cache_bytes=32,
        )
        first = await registry.register_remote_url(
            "group:10001",
            "https://example.com/first.txt",
            kind="file",
            display_name="first.txt",
        )
        first_path = Path(str(first.local_path))
        second = await registry.register_remote_url(
            "group:10001",
            "https://example.com/second.txt",
            kind="file",
            display_name="second.txt",
        )

    first_after = registry.resolve(first.uid, "group:10001")
    second_after = registry.resolve(second.uid, "group:10001")

    assert first_after is not None
    assert first_after.local_path is None
    assert first_after.source_ref == "https://example.com/first.txt"
    assert first_after.prompt_ref()["source_ref"] == "https://example.com/first.txt"
    assert first_path.exists() is False
    assert second_after is not None
    assert second_after.local_path is not None


@pytest.mark.asyncio
async def test_attachment_url_length_limit_rejects_remote_url(tmp_path: Path) -> None:
    registry = AttachmentRegistry(
        registry_path=tmp_path / "attachment_registry.json",
        cache_dir=tmp_path / "attachments",
        url_max_length=20,
    )

    with pytest.raises(ValueError, match="URL"):
        await registry.register_remote_url(
            "group:10001",
            "https://example.com/too-long.png",
            kind="image",
            display_name="too-long.png",
        )


@pytest.mark.asyncio
async def test_url_reference_count_limit_prunes_oldest_reference(
    tmp_path: Path,
) -> None:
    registry = AttachmentRegistry(
        registry_path=tmp_path / "attachment_registry.json",
        cache_dir=tmp_path / "attachments",
        remote_download_max_bytes=0,
        url_reference_max_records=1,
    )
    first = await registry.register_remote_url(
        "group:10001",
        "https://example.com/first.png",
        kind="image",
        display_name="first.png",
    )
    second = await registry.register_remote_url(
        "group:10001",
        "https://example.com/second.png",
        kind="image",
        display_name="second.png",
    )

    assert registry.resolve(first.uid, "group:10001") is None
    assert registry.resolve(second.uid, "group:10001") is not None


@pytest.mark.asyncio
async def test_ensure_local_file_keeps_existing_dedup_record(
    tmp_path: Path,
) -> None:
    payload = b"same content"

    async def _handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "text/plain"},
            content=payload,
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
        registry = AttachmentRegistry(
            registry_path=tmp_path / "attachment_registry.json",
            cache_dir=tmp_path / "attachments",
            http_client=client,
        )
        cached = await registry.register_bytes(
            "group:10001",
            payload,
            kind="file",
            display_name="cached.txt",
            source_kind="test",
        )
        reference = await registry.register_remote_reference(
            "group:10001",
            "https://example.com/same.txt",
            kind="file",
            display_name="same.txt",
        )

        restored = await registry.ensure_local_file(reference)

    assert restored.uid == reference.uid
    assert restored.local_path == cached.local_path
    assert registry.resolve(cached.uid, "group:10001") is not None
    assert registry.resolve(reference.uid, "group:10001") is not None


@pytest.mark.asyncio
async def test_attachment_age_limit_keeps_url_backed_record(
    tmp_path: Path,
) -> None:
    async def _handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"old cache")

    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
        registry = AttachmentRegistry(
            registry_path=tmp_path / "attachment_registry.json",
            cache_dir=tmp_path / "attachments",
            http_client=client,
            max_age_seconds=1,
        )
        record = await registry.register_remote_url(
            "group:10001",
            "https://example.com/old.txt",
            kind="file",
            display_name="old.txt",
        )

        assert record.local_path is not None
        old_time = time.time() - 10
        os.utime(record.local_path, (old_time, old_time))
        fresh = await registry.register_bytes(
            "group:10001",
            b"fresh cache",
            kind="file",
            display_name="fresh.txt",
            source_kind="test",
        )

    resolved = registry.resolve(record.uid, "group:10001")

    assert resolved is not None
    assert resolved.local_path is None
    assert resolved.source_ref == "https://example.com/old.txt"
    assert registry.resolve(fresh.uid, "group:10001") is not None


@pytest.mark.asyncio
async def test_register_message_attachments_normalizes_webui_base64_image(
    tmp_path: Path,
) -> None:
    registry = AttachmentRegistry(
        registry_path=tmp_path / "attachment_registry.json",
        cache_dir=tmp_path / "attachments",
    )
    payload = base64.b64encode(_PNG_BYTES).decode("ascii")
    segments = [
        {"type": "text", "data": {"text": "我给你看"}},
        {"type": "image", "data": {"file": f"base64://{payload}"}},
        {"type": "text", "data": {"text": "这张图"}},
    ]

    result = await register_message_attachments(
        registry=registry,
        segments=segments,
        scope_key="webui",
    )

    assert len(result.attachments) == 1
    uid = result.attachments[0]["uid"]
    record = registry.resolve(uid, "webui")
    assert uid.startswith("pic_")
    assert record is not None
    assert record.display_name == "image_2.png"
    assert len(record.display_name) < 64
    assert f'<attachment uid="{uid}"/>' in result.normalized_text
    assert "[图片 uid=" not in result.normalized_text
    assert "这张图" in result.normalized_text


@pytest.mark.asyncio
async def test_register_message_attachments_uses_short_data_url_image_name(
    tmp_path: Path,
) -> None:
    registry = AttachmentRegistry(
        registry_path=tmp_path / "attachment_registry.json",
        cache_dir=tmp_path / "attachments",
    )
    payload = base64.b64encode(_PNG_BYTES).decode("ascii")

    result = await register_message_attachments(
        registry=registry,
        segments=[
            {
                "type": "image",
                "data": {"file": f"data:image/png;base64,{payload}"},
            }
        ],
        scope_key="webui",
    )

    uid = result.attachments[0]["uid"]
    record = registry.resolve(uid, "webui")

    assert record is not None
    assert record.display_name == "image_1.png"
    assert record.source_kind == "data_url_image"
    assert len(record.display_name) < 64
    assert result.normalized_text == f'<attachment uid="{uid}"/>'


@pytest.mark.asyncio
async def test_register_message_attachments_recurses_into_forward_images(
    tmp_path: Path,
) -> None:
    registry = AttachmentRegistry(
        registry_path=tmp_path / "attachment_registry.json",
        cache_dir=tmp_path / "attachments",
    )
    payload = base64.b64encode(_PNG_BYTES).decode("ascii")

    async def _fake_get_forward(_forward_id: str) -> list[dict[str, object]]:
        return [
            {
                "message": [
                    {"type": "text", "data": {"text": "转发内容"}},
                    {"type": "image", "data": {"file": f"base64://{payload}"}},
                ]
            }
        ]

    result = await register_message_attachments(
        registry=registry,
        segments=[{"type": "forward", "data": {"id": "forward-1"}}],
        scope_key="group:10001",
        get_forward_messages=_fake_get_forward,
    )

    assert result.normalized_text == "[合并转发: forward-1]"
    assert len(result.attachments) == 1
    assert result.attachments[0]["uid"].startswith("pic_")


@pytest.mark.asyncio
async def test_register_message_attachments_registers_forward_uid_without_expansion(
    tmp_path: Path,
) -> None:
    registry = AttachmentRegistry(
        registry_path=tmp_path / "attachment_registry.json",
        cache_dir=tmp_path / "attachments",
    )
    calls = 0

    async def _fake_get_forward(_forward_id: str) -> list[dict[str, object]]:
        nonlocal calls
        calls += 1
        return [{"message": [{"type": "image", "data": {"file": "unused"}}]}]

    result = await register_message_attachments(
        registry=registry,
        segments=[{"type": "forward", "data": {"id": "forward-1"}}],
        scope_key="group:10001",
        get_forward_messages=_fake_get_forward,
        register_forward_refs=True,
        expand_forward_attachments=False,
    )

    assert calls == 0
    assert result.attachments == []
    assert len(result.forward_refs) == 1
    forward_ref = result.forward_refs[0]
    assert forward_ref["uid"].startswith("forward_")
    assert result.normalized_text == f'<forward uid="{forward_ref["uid"]}"/>'
    record = registry.resolve(forward_ref["uid"], "group:10001")
    assert record is not None
    assert record.media_type == "forward"
    assert record.source_ref == "forward-1"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("snapshot_forward_messages", "snapshot_nested_forward_messages"),
    [
        (True, False),
        (False, True),
    ],
)
async def test_register_message_attachments_snapshots_forward_tree_without_expansion(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    snapshot_forward_messages: bool,
    snapshot_nested_forward_messages: bool,
) -> None:
    monkeypatch.setattr(
        forward_snapshot,
        "FORWARD_SNAPSHOT_CACHE_DIR",
        tmp_path / "forward_snapshots",
    )
    monkeypatch.setattr(forward_snapshot, "_snapshot_locks", {})
    monkeypatch.setattr(forward_snapshot, "_snapshot_lock_users", {})
    monkeypatch.setattr(forward_snapshot, "_snapshot_inflight", {})
    registry = AttachmentRegistry(
        registry_path=tmp_path / "attachment_registry.json",
        cache_dir=tmp_path / "attachments",
    )
    calls: list[str] = []

    async def _fake_get_forward(forward_id: str) -> list[dict[str, object]]:
        calls.append(forward_id)
        if forward_id == "outer-forward":
            return [
                {
                    "message": [
                        {"type": "text", "data": {"text": "外层内容"}},
                        {"type": "forward", "data": {"id": "inner-forward"}},
                    ]
                }
            ]
        if forward_id == "inner-forward":
            return [
                {
                    "message": [
                        {"type": "text", "data": {"text": "内层内容"}},
                    ]
                }
            ]
        return []

    result = await register_message_attachments(
        registry=registry,
        segments=[{"type": "forward", "data": {"id": "outer-forward"}}],
        scope_key="group:10001",
        get_forward_messages=_fake_get_forward,
        register_forward_refs=True,
        expand_forward_attachments=False,
        snapshot_forward_messages=snapshot_forward_messages,
        snapshot_nested_forward_messages=snapshot_nested_forward_messages,
    )

    assert calls == ["outer-forward", "inner-forward"]
    assert result.attachments == []
    assert len(result.forward_refs) == 1
    assert result.normalized_text == f'<forward uid="{result.forward_refs[0]["uid"]}"/>'
    assert "外层内容" not in result.normalized_text
    assert await load_forward_snapshot(
        scope_key="group:10001",
        forward_id="inner-forward",
    ) == [
        {
            "message": [
                {"type": "text", "data": {"text": "内层内容"}},
            ]
        }
    ]


@pytest.mark.asyncio
async def test_register_message_attachments_empty_snapshot_falls_back_to_resolver(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry = AttachmentRegistry(
        registry_path=tmp_path / "attachment_registry.json",
        cache_dir=tmp_path / "attachments",
    )
    encoded_image = base64.b64encode(_PNG_BYTES).decode("ascii")
    calls: list[str] = []

    async def _noop_snapshot_forward_tree(**_kwargs: Any) -> None:
        return None

    async def _empty_load_forward_snapshot(**_kwargs: Any) -> list[dict[str, Any]]:
        return []

    async def _fake_get_forward(forward_id: str) -> list[dict[str, object]]:
        calls.append(forward_id)
        return [
            {
                "message": [
                    {
                        "type": "image",
                        "data": {"file": f"base64://{encoded_image}"},
                    }
                ]
            }
        ]

    monkeypatch.setattr(
        attachment_segments,
        "snapshot_forward_tree",
        _noop_snapshot_forward_tree,
    )
    monkeypatch.setattr(
        attachment_segments,
        "load_forward_snapshot",
        _empty_load_forward_snapshot,
    )

    result = await register_message_attachments(
        registry=registry,
        segments=[{"type": "forward", "data": {"id": "outer-forward"}}],
        scope_key="group:10001",
        get_forward_messages=_fake_get_forward,
        expand_forward_attachments=True,
        snapshot_forward_messages=True,
    )

    assert calls == ["outer-forward"]
    assert len(result.attachments) == 1
    assert result.attachments[0]["uid"].startswith("pic_")


def test_attachment_refs_to_xml_skips_forward_refs() -> None:
    xml = attachment_refs_to_xml(
        [
            {
                "uid": "forward_demo",
                "kind": "forward",
                "media_type": "forward",
                "display_name": "合并转发",
            }
        ]
    )

    assert xml == ""


@pytest.mark.asyncio
async def test_register_message_attachments_preserves_segment_data_for_images(
    tmp_path: Path,
) -> None:
    registry = AttachmentRegistry(
        registry_path=tmp_path / "attachment_registry.json",
        cache_dir=tmp_path / "attachments",
    )
    payload = base64.b64encode(_PNG_BYTES).decode("ascii")

    result = await register_message_attachments(
        registry=registry,
        segments=[
            {
                "type": "image",
                "data": {
                    "file": f"base64://{payload}",
                    "subType": "1",
                },
            }
        ],
        scope_key="group:10001",
    )

    uid = result.attachments[0]["uid"]
    rendered = await render_message_with_pic_placeholders(
        f'<pic uid="{uid}"/>',
        registry=registry,
        scope_key="group:10001",
        strict=True,
    )

    assert "subType=1" in rendered.delivery_text


@pytest.mark.asyncio
async def test_render_message_with_pic_placeholders_uses_file_uri_and_shadow_text(
    tmp_path: Path,
) -> None:
    registry = AttachmentRegistry(
        registry_path=tmp_path / "attachment_registry.json",
        cache_dir=tmp_path / "attachments",
    )
    record = await registry.register_bytes(
        "group:10001",
        _PNG_BYTES,
        kind="image",
        display_name="cat.png",
        source_kind="test",
    )

    rendered = await render_message_with_pic_placeholders(
        f'介绍一下\n<pic uid="{record.uid}"/>\n如图',
        registry=registry,
        scope_key="group:10001",
        strict=True,
    )

    assert "[CQ:image,file=file://" in rendered.delivery_text
    assert f"[图片 uid={record.uid} name=cat.png]" in rendered.history_text


@pytest.mark.asyncio
async def test_render_message_with_pic_placeholders_escapes_segment_data_for_cq(
    tmp_path: Path,
) -> None:
    registry = AttachmentRegistry(
        registry_path=tmp_path / "attachment_registry.json",
        cache_dir=tmp_path / "attachments",
    )
    record = await registry.register_bytes(
        "group:10001",
        _PNG_BYTES,
        kind="image",
        display_name="cat.png",
        source_kind="test",
        segment_data={"summary": "a,b]&["},
    )

    rendered = await render_message_with_pic_placeholders(
        f'<pic uid="{record.uid}"/>',
        registry=registry,
        scope_key="group:10001",
        strict=True,
    )

    assert "summary=a&#44;b&#93;&amp;&#91;" in rendered.delivery_text


@pytest.mark.asyncio
async def test_render_message_with_pic_placeholders_supports_async_global_resolver(
    tmp_path: Path,
) -> None:
    blob = tmp_path / "async-meme.png"
    blob.write_bytes(_PNG_BYTES)
    registry = AttachmentRegistry(
        registry_path=tmp_path / "attachment_registry.json",
        cache_dir=tmp_path / "attachments",
    )

    async def _global_resolver(uid: str) -> AttachmentRecord | None:
        await asyncio.sleep(0)
        if uid != "pic_async_global":
            return None
        return AttachmentRecord(
            uid=uid,
            scope_key="",
            kind="image",
            media_type="image",
            display_name="async-meme.png",
            source_kind="meme_library",
            source_ref=blob.resolve().as_uri(),
            local_path=str(blob),
            mime_type="image/png",
            sha256="async-deadbeef",
            created_at="2026-04-12T12:00:00",
            segment_data={"subType": "1"},
        )

    registry.set_global_image_resolver_async(_global_resolver)

    rendered = await render_message_with_pic_placeholders(
        'hello\n<pic uid="pic_async_global"/>',
        registry=registry,
        scope_key="group:123",
        strict=True,
    )

    assert (
        rendered.delivery_text
        == f"hello\n[CQ:image,file={blob.resolve().as_uri()},subType=1]"
    )


@pytest.mark.asyncio
async def test_attachment_registry_prunes_old_records_and_files(tmp_path: Path) -> None:
    registry = AttachmentRegistry(
        registry_path=tmp_path / "attachment_registry.json",
        cache_dir=tmp_path / "attachments",
        max_records=1,
    )

    first = await registry.register_bytes(
        "group:10001",
        _PNG_BYTES,
        kind="image",
        display_name="first.png",
        source_kind="test",
    )
    first_path = Path(str(first.local_path))
    second = await registry.register_bytes(
        "group:10001",
        _PNG_BYTES + b"2",
        kind="image",
        display_name="second.png",
        source_kind="test",
    )

    assert registry.resolve(first.uid, "group:10001") is None
    assert registry.resolve(second.uid, "group:10001") is not None
    assert first_path.exists() is False
    cache_files = [
        item for item in (tmp_path / "attachments").iterdir() if item.is_file()
    ]
    assert len(cache_files) == 1
    assert cache_files[0].name.startswith(second.uid)


@pytest.mark.asyncio
async def test_attachment_registry_load_prunes_orphan_cache_files(
    tmp_path: Path,
) -> None:
    cache_dir = tmp_path / "attachments"
    cache_dir.mkdir(parents=True, exist_ok=True)
    orphan = cache_dir / "orphan.png"
    orphan.write_bytes(_PNG_BYTES)

    registry = AttachmentRegistry(
        registry_path=tmp_path / "attachment_registry.json",
        cache_dir=cache_dir,
    )
    await registry.load()

    assert orphan.exists() is False


@pytest.mark.asyncio
async def test_attachment_registry_scope_mismatch_does_not_fallback_to_global(
    tmp_path: Path,
) -> None:
    registry = AttachmentRegistry(
        registry_path=tmp_path / "attachment_registry.json",
        cache_dir=tmp_path / "attachments",
    )
    record = await registry.register_bytes(
        "group:10001",
        _PNG_BYTES,
        kind="image",
        display_name="cat.png",
        source_kind="test",
    )
    resolver_calls: list[str] = []

    def _global_resolver(uid: str) -> AttachmentRecord | None:
        resolver_calls.append(uid)
        return AttachmentRecord(
            uid=uid,
            scope_key="",
            kind="image",
            media_type="image",
            display_name="global.png",
            source_kind="meme_library",
            source_ref="global",
            local_path=record.local_path,
            mime_type="image/png",
            sha256="global",
            created_at="2026-04-05T00:00:00",
            segment_data={"subType": "1"},
        )

    registry.set_global_image_resolver(_global_resolver)

    assert registry.resolve(record.uid, "group:10002") is None
    assert resolver_calls == []


@pytest.mark.asyncio
async def test_register_message_attachments_image_info_falls_back_to_local_file_on_http_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from Undefined.attachments import remote

    async def _public_dns(_host: str, _port: int) -> tuple[str, ...]:
        return ("93.184.216.34",)

    monkeypatch.setattr(remote, "resolve_host_addresses", _public_dns)
    local_img = tmp_path / "cached.png"
    local_img.write_bytes(_PNG_BYTES)

    def _failing_http(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, text="missing rkey")

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(_failing_http)
    ) as client:
        registry = AttachmentRegistry(
            registry_path=tmp_path / "attachment_registry.json",
            cache_dir=tmp_path / "attachments",
            http_client=client,
        )

        async def _resolve_image_info(_file: str) -> dict[str, Any]:
            return {
                "url": "https://public.test/download?appid=1406",
                "file": str(local_img),
                "file_name": "cached.png",
            }

        result = await register_message_attachments(
            registry=registry,
            segments=[{"type": "image", "data": {"file": "id-no-rkey.png"}}],
            scope_key="group:10001",
            resolve_image_info=_resolve_image_info,
        )

    assert len(result.attachments) == 1
    uid = result.attachments[0]["uid"]
    record = registry.resolve(uid, "group:10001")
    assert record is not None
    assert record.source_kind == "local_image"
    assert record.local_path is not None and Path(record.local_path).is_file()


@pytest.mark.asyncio
async def test_register_message_attachments_resolves_qq_file_segment(
    tmp_path: Path,
) -> None:
    local_doc = tmp_path / "report.txt"
    local_doc.write_bytes(b"hello onebot file")
    registry = AttachmentRegistry(
        registry_path=tmp_path / "attachment_registry.json",
        cache_dir=tmp_path / "attachments",
        remote_download_max_bytes=1024 * 1024,
    )
    calls: list[tuple[str, str]] = []

    async def _resolve_file_info(file: str, file_id: str) -> dict[str, Any]:
        calls.append((file, file_id))
        return {"file": str(local_doc), "url": "", "file_name": "report.txt"}

    result = await register_message_attachments(
        registry=registry,
        segments=[
            {
                "type": "file",
                "data": {
                    "file": "report.txt",
                    "file_id": "uuid-file-1",
                    "file_size": "20",
                },
            },
            {
                "type": "file",
                "data": {
                    "file": "huge.zip",
                    "file_id": "uuid-huge",
                    "file_size": str(50 * 1024 * 1024),
                },
            },
        ],
        scope_key="group:10001",
        resolve_file_info=_resolve_file_info,
    )

    assert calls == [("report.txt", "uuid-file-1")]
    assert len(result.attachments) == 1
    uid = result.attachments[0]["uid"]
    record = registry.resolve(uid, "group:10001")
    assert record is not None
    assert record.kind == "file"
    assert record.display_name == "report.txt"


@pytest.mark.asyncio
async def test_register_message_attachments_falls_back_to_stream_download(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from Undefined.attachments import remote

    async def _public_dns(_host: str, _port: int) -> tuple[str, ...]:
        return ("93.184.216.34",)

    monkeypatch.setattr(remote, "resolve_host_addresses", _public_dns)

    def _failing_http(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, text="missing rkey")

    stream_img_tmp = tmp_path / "stream_img.bin"
    stream_img_tmp.write_bytes(_PNG_BYTES)
    stream_file_tmp = tmp_path / "stream_file.bin"
    stream_file_tmp.write_bytes(b"cross-container-doc")

    async def _download_image_stream(
        file_ref: str, max_bytes: int
    ) -> tuple[Path, dict[str, Any]]:
        assert file_ref == "remote-pic-id"
        assert max_bytes == 1024 * 1024
        return stream_img_tmp, {"file_name": "streamed_pic.png"}

    async def _download_file_stream(
        file_ref: str, file_id: str, max_bytes: int
    ) -> tuple[Path, dict[str, Any]]:
        assert (file_ref, file_id) == ("spec.pdf", "uuid-spec")
        assert max_bytes == 1024 * 1024
        return stream_file_tmp, {"file_name": "spec.pdf"}

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(_failing_http)
    ) as client:
        registry = AttachmentRegistry(
            registry_path=tmp_path / "attachment_registry.json",
            cache_dir=tmp_path / "attachments",
            http_client=client,
            remote_download_max_bytes=1024 * 1024,
        )

        async def _resolve_image_info(_file: str) -> dict[str, Any]:
            return {
                "url": "https://public.test/download?appid=1406",
                "file": "/container-a/nonexistent/pic.png",
                "file_name": "pic.png",
            }

        async def _resolve_file_info(_file: str, _file_id: str) -> dict[str, Any]:
            return {
                "url": "",
                "file": "/container-a/nonexistent/spec.pdf",
                "file_name": "spec.pdf",
            }

        result = await register_message_attachments(
            registry=registry,
            segments=[
                {"type": "image", "data": {"file": "remote-pic-id"}},
                {
                    "type": "file",
                    "data": {"file": "spec.pdf", "file_id": "uuid-spec"},
                },
            ],
            scope_key="group:10001",
            resolve_image_info=_resolve_image_info,
            resolve_file_info=_resolve_file_info,
            download_image_stream=_download_image_stream,
            download_file_stream=_download_file_stream,
        )

    assert len(result.attachments) == 2
    img_rec = registry.resolve(result.attachments[0]["uid"], "group:10001")
    file_rec = registry.resolve(result.attachments[1]["uid"], "group:10001")
    assert img_rec is not None and img_rec.source_kind == "stream_image"
    assert img_rec.display_name == "streamed_pic.png"
    assert file_rec is not None and file_rec.source_kind == "stream_file"
    assert file_rec.local_path is not None
    assert Path(file_rec.local_path).read_bytes() == b"cross-container-doc"
    # 临时流式文件在注册后已清理
    assert not stream_img_tmp.exists()
    assert not stream_file_tmp.exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("fallback_field", ["message_url", "get_image_file_url"])
async def test_image_uses_valid_url_after_get_image_or_dns_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    fallback_field: str,
) -> None:
    import socket

    from Undefined.attachments import remote

    secret = "sample-signature-never-log"
    good_url = f"https://good.test/example.png?rkey={secret}"
    bad_url = f"https://bad.test/example.png?rkey={secret}"

    async def resolve(host: str, _port: int) -> tuple[str, ...]:
        if host == "bad.test":
            raise socket.gaierror("DNS failed")
        return ("93.184.216.34",)

    async def get_image(_file: str) -> dict[str, str]:
        if fallback_field == "message_url":
            raise RuntimeError(f"HTTP 400: {bad_url}")
        return {"url": bad_url, "file": good_url}

    def download(request: httpx.Request) -> httpx.Response:
        assert request.headers["host"] == "good.test"
        return httpx.Response(200, content=_PNG_BYTES)

    monkeypatch.setattr(remote, "resolve_host_addresses", resolve)
    caplog.set_level("DEBUG", logger="Undefined.attachments.segments")
    async with httpx.AsyncClient(transport=httpx.MockTransport(download)) as client:
        registry = AttachmentRegistry(
            registry_path=tmp_path / "registry.json",
            cache_dir=tmp_path / "attachments",
            http_client=client,
            remote_download_max_bytes=1024 * 1024,
        )
        result = await register_message_attachments(
            registry=registry,
            segments=[
                {
                    "type": "image",
                    "data": {
                        "file": "remote-pic-id",
                        "url": good_url if fallback_field == "message_url" else "",
                    },
                }
            ],
            scope_key="group:10001",
            resolve_image_info=get_image,
        )

    assert len(result.attachments) == 1
    segment_logs = [
        log.getMessage()
        for log in caplog.records
        if log.name == "Undefined.attachments.segments"
    ]
    assert any(
        f"status=registered source={fallback_field}" in log for log in segment_logs
    )
    assert all(secret not in log for log in segment_logs)
