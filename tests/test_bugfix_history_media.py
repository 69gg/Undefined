from __future__ import annotations

from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock

import pytest
from PIL import Image

from Undefined.ai.multimodal.analyzer import (
    MediaAnalysisError,
    MediaReadError,
    MultimodalAnalyzer,
)
from Undefined.config.models import VisionModelConfig
from Undefined.services.bugfix_command import BugfixCommandMixin, HistoryIncomplete


def message(mid: int, second: int) -> dict[str, Any]:
    return {
        "message_id": mid,
        "message_seq": 1000 + mid,
        "time": second,
        "user_id": 9,
        "sender": {"user_id": 9},
        "group_id": 12,
    }


@pytest.mark.parametrize(
    ("profile", "cursor"), [("purehuman", "1002"), ("napcat", "2")]
)
async def test_history_inclusive_cursor_and_same_second(
    profile: str, cursor: str
) -> None:
    cmd = BugfixCommandMixin()
    fetch = AsyncMock(
        side_effect=[
            [message(2, 100), message(3, 101)],
            [message(0, 99), message(1, 100), message(2, 100)],
        ]
    )
    cmd.onebot = cast(
        Any,
        SimpleNamespace(
            ws=object(),
            get_backend_profile=AsyncMock(return_value=profile),
            get_group_msg_history=fetch,
        ),
    )
    rows = await cmd._fetch_messages(
        12, [9], datetime.fromtimestamp(100), datetime.fromtimestamp(101)
    )
    assert sorted(m["message_id"] for m in rows) == [1, 2, 3]
    assert fetch.await_args_list[1].kwargs["message_seq"] == cursor


@pytest.mark.parametrize(("profile", "count"), [("unknown", 2500), ("purehuman", 200)])
async def test_incomplete_history_reports_range(profile: str, count: int) -> None:
    cmd = BugfixCommandMixin()
    fetch = AsyncMock(return_value=[message(3, 100)])
    cmd.onebot = cast(
        Any,
        SimpleNamespace(
            ws=object(),
            get_backend_profile=AsyncMock(return_value=profile),
            get_group_msg_history=fetch,
        ),
    )
    with pytest.raises(HistoryIncomplete, match="未生成 FAQ"):
        await cmd._fetch_messages(
            12, [9], datetime.fromtimestamp(1), datetime.fromtimestamp(100)
        )
    assert fetch.await_count == (1 if profile == "unknown" else 2)
    assert fetch.await_args_list[0].kwargs["count"] == count


async def test_strict_image_reads_stream_with_real_mime(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cmd = BugfixCommandMixin()
    path = tmp_path / "download.bin"
    Image.new("RGB", (2, 2)).save(path, format="PNG")
    monkeypatch.setattr(MultimodalAnalyzer, "_load_history", lambda self: None)
    requester = AsyncMock()
    requester.request.return_value = {
        "choices": [{"message": {"content": "描述：截图"}}]
    }
    analyzer = MultimodalAnalyzer(
        cast(Any, requester),
        VisionModelConfig(
            api_url="https://example.invalid", api_key="test", model_name="test"
        ),
    )
    cmd.ai = cast(Any, SimpleNamespace(analyze_multimodal=analyzer.analyze))
    fetch = AsyncMock(return_value=(path, {}))
    cmd.onebot = cast(
        Any,
        SimpleNamespace(
            get_image_info=AsyncMock(
                return_value={"file": str(tmp_path / "missing.png")}
            ),
            download_file_image_stream=fetch,
        ),
    )
    assert "截图" in await cmd._bugfix_image({"file": "image.png"}, None)
    assert "data:image/png;base64," in str(
        requester.request.await_args.kwargs["messages"]
    )
    fetch.assert_awaited_once()
    assert not path.exists()
    with pytest.raises(MediaReadError):
        await analyzer.analyze(
            "base64://bm90IGFuIGltYWdl", "image", strict_image_limit=1024
        )


async def test_direct_url_survives_metadata_error_and_model_failure_stops_download() -> (
    None
):
    cmd = BugfixCommandMixin()
    analyze = AsyncMock(side_effect=MediaAnalysisError())
    stream = AsyncMock()
    cmd.ai = cast(Any, SimpleNamespace(analyze_multimodal=analyze))
    cmd.onebot = cast(
        Any,
        SimpleNamespace(
            get_image_info=AsyncMock(side_effect=ValueError()),
            download_file_image_stream=stream,
        ),
    )
    assert "图片处理失败" in await cmd._bugfix_image(
        {"file": "test.png", "url": "https://example.invalid/test.png"}, None
    )
    assert (call := analyze.await_args) is not None
    assert call.args[0] == "https://example.invalid/test.png"
    stream.assert_not_awaited()


@pytest.mark.parametrize("key", ["file", "url"])
async def test_direct_local_candidate(key: str, tmp_path: Path) -> None:
    cmd = BugfixCommandMixin()
    path = tmp_path / "image.png"
    value = path.as_uri() if key == "file" else str(path)
    analyze = AsyncMock(return_value={"description": "local"})
    cmd.ai = cast(Any, SimpleNamespace(analyze_multimodal=analyze))
    cmd.onebot = cast(Any, SimpleNamespace())
    assert "local" in await cmd._bugfix_image({key: value}, None)
    assert (call := analyze.await_args) is not None
    assert call.args[0] == value
    analyze.reset_mock()
    await cmd._bugfix_image({key: "file://example.invalid/private/image.png"}, None)
    analyze.assert_not_awaited()


async def test_history_limits_and_end() -> None:
    import asyncio

    cmd = BugfixCommandMixin()
    for pages, reason in (
        ([[message(i, 100)] for i in range(101, 1, -1)], "分页上限"),
        ([[]], "没有更早"),
        ([TimeoutError()], "查询超时"),
    ):
        fetch = AsyncMock(side_effect=pages)
        cmd.onebot = cast(
            Any,
            SimpleNamespace(
                ws=object(),
                get_backend_profile=AsyncMock(return_value="napcat"),
                get_group_msg_history=fetch,
            ),
        )
        with pytest.raises(HistoryIncomplete, match=reason):
            await cmd._fetch_messages(
                12, [9], datetime.fromtimestamp(1), datetime.fromtimestamp(101)
            )
        assert fetch.await_count == len(pages)
    fetch.side_effect = asyncio.CancelledError()
    with pytest.raises(asyncio.CancelledError):
        await cmd._fetch_messages(
            12, [9], datetime.fromtimestamp(1), datetime.fromtimestamp(101)
        )


async def test_stream_cleanup_on_cancel(tmp_path: Path) -> None:
    import asyncio

    cmd = BugfixCommandMixin()
    f = tmp_path / "cancelled.bin"
    f.touch()
    cmd.onebot = cast(
        Any,
        SimpleNamespace(
            get_image_info=AsyncMock(return_value={}),
            download_file_image_stream=AsyncMock(return_value=(f, {})),
        ),
    )
    cmd.ai = cast(
        Any,
        SimpleNamespace(
            analyze_multimodal=AsyncMock(side_effect=asyncio.CancelledError())
        ),
    )
    with pytest.raises(asyncio.CancelledError):
        await cmd._bugfix_image({"file": "opaque.png"}, None)
    assert not f.exists()


@pytest.mark.parametrize(
    ("profile", "cursor"), [("purehuman", "1001"), ("napcat", "-8")]
)
async def test_tie_uses_native_sequence_not_short_id(profile: str, cursor: str) -> None:
    first, oldest = message(1, 100), message(-8, 100)
    first.update(message_seq=1002, real_seq="1002")
    oldest.update(message_seq=1001, real_seq="1001")
    cmd = BugfixCommandMixin()
    fetch = AsyncMock(side_effect=[[first, oldest], [message(10, 99)]])
    cmd.onebot = cast(
        Any,
        SimpleNamespace(
            ws=object(),
            get_backend_profile=AsyncMock(return_value=profile),
            get_group_msg_history=fetch,
        ),
    )
    await cmd._fetch_messages(
        12, [9], datetime.fromtimestamp(100), datetime.fromtimestamp(101)
    )
    assert (call := fetch.await_args) is not None
    assert call.kwargs["message_seq"] == cursor
