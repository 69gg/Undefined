from __future__ import annotations

from pathlib import Path
import xml.etree.ElementTree as ET

from Undefined.bilibili.danmaku import (
    format_danmaku_xml,
    parse_danmaku_segment,
    write_danmaku_xml_file,
)
from Undefined.bilibili.models import DanmakuItem, VideoInfo, VideoStats


def _varint(value: int) -> bytes:
    chunks: list[int] = []
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            chunks.append(byte | 0x80)
        else:
            chunks.append(byte)
            return bytes(chunks)


def _field_varint(number: int, value: int) -> bytes:
    return _varint((number << 3) | 0) + _varint(value)


def _field_bytes(number: int, value: bytes) -> bytes:
    return _varint((number << 3) | 2) + _varint(len(value)) + value


def _elem(
    *,
    progress_ms: int,
    content: str,
    dmid: int = 1,
    ctime: int = 100,
    fontsize: int = 25,
) -> bytes:
    return b"".join(
        [
            _field_varint(1, dmid),
            _field_varint(2, progress_ms),
            _field_varint(3, 1),
            _field_varint(4, fontsize),
            _field_varint(5, 16777215),
            _field_bytes(6, b"hash"),
            _field_bytes(7, content.encode()),
            _field_varint(8, ctime),
            _field_varint(9, 6),
            _field_varint(11, 0),
            _field_bytes(12, str(dmid).encode()),
            _field_bytes(99, b"unknown"),
        ]
    )


def test_parse_danmaku_segment_reads_repeated_elems() -> None:
    payload = b"".join(
        [
            _field_bytes(1, _elem(progress_ms=2000, content="第二条", dmid=2)),
            _field_varint(2, 0),
            _field_bytes(1, _elem(progress_ms=1000, content="第一条", dmid=1)),
        ]
    )

    items = parse_danmaku_segment(payload)

    assert [item.content for item in items] == ["第二条", "第一条"]
    assert items[0].progress_ms == 2000
    assert items[0].dmid == "2"
    assert items[0].mid_hash == "hash"
    assert items[0].color == 16777215


def test_parse_danmaku_segment_skips_empty_content() -> None:
    payload = _field_bytes(1, _elem(progress_ms=1000, content=""))

    assert parse_danmaku_segment(payload) == []


def test_format_and_write_danmaku_xml_includes_detailed_attributes(
    tmp_path: Path,
) -> None:
    info = VideoInfo(
        bvid="BV1xx411c7mD",
        aid=12345,
        title="测试 <视频> & 标题",
        duration=180,
        cover_url="",
        up_name="测试UP",
        desc="",
        cid=67890,
        page_duration=180,
        stats=VideoStats(),
    )
    items = [
        DanmakuItem(
            progress_ms=65_432,
            content="第二条 <xml> & 控制符\x00\x0b",
            dmid="9002",
            mode=5,
            fontsize=36,
            pool=1,
            ctime=1700000100,
            mid_hash="ab12cd",
            color=0xFF8800,
            weight=8,
        ),
        DanmakuItem(
            progress_ms=1_500,
            content="第一条弹幕",
            dmid="9001",
            mode=1,
            fontsize=25,
            pool=0,
            ctime=1700000000,
            mid_hash="ef3456",
            color=0xFFFFFF,
            weight=3,
        ),
    ]

    xml_text = format_danmaku_xml(info, items)
    root = ET.fromstring(xml_text)

    assert root.tag == "i"
    assert root.findtext("chatid") == "67890"
    assert root.findtext("maxlimit") == "2"

    meta = root.find("meta")
    assert meta is not None
    assert meta.attrib["bvid"] == "BV1xx411c7mD"
    assert meta.attrib["title"] == "测试 <视频> & 标题"
    assert meta.attrib["count"] == "2"

    entries = root.findall("d")
    assert len(entries) == 2
    assert entries[0].text == "第一条弹幕"
    assert entries[0].attrib["time"] == "00:01.500"
    assert entries[0].attrib["time_ms"] == "1500"
    assert entries[0].attrib["mode_name"] == "滚动"
    assert entries[0].attrib["color_hex"] == "#FFFFFF"
    assert entries[0].attrib["p"] == "1.500,1,25,16777215,1700000000,0,ef3456,9001,3"

    assert entries[1].text == "第二条 <xml> & 控制符"
    assert entries[1].attrib["time"] == "01:05.432"
    assert entries[1].attrib["mode_name"] == "顶部"
    assert entries[1].attrib["color_hex"] == "#FF8800"
    assert entries[1].attrib["fontsize"] == "36"
    assert entries[1].attrib["weight"] == "8"
    assert entries[1].attrib["ctime_iso"].endswith("+08:00")

    written = write_danmaku_xml_file(info, items, output_dir=tmp_path)
    assert written.is_file()
    assert written.name.startswith("BV1xx411c7mD_danmaku_")
    assert written.suffix == ".xml"
    assert written.read_text(encoding="utf-8") == xml_text
