from __future__ import annotations

import base64
import json
from typing import Any

import pytest

from Undefined.services.security_decode_tools import (
    MAX_DECODE_INPUT_CHARS,
    MAX_DECODE_LAYERS,
    MAX_DECODE_OUTPUT_CHARS,
    SECURITY_DECODE_TOOL_NAMES,
    SecurityDecodeToolManager,
    decode_base64,
    decode_hex,
    decode_html_entities,
    decode_unicode_escape,
    decode_url,
)


def _loads(raw: str) -> dict[str, Any]:
    parsed = json.loads(raw)
    assert isinstance(parsed, dict)
    return parsed


def test_decode_base64_variants_encodings_and_layers() -> None:
    utf8_b64 = base64.b64encode("你好世界".encode("utf-8")).decode("ascii")
    res = _loads(decode_base64(utf8_b64))
    assert res["ok"] is True
    assert res["decoded_text"] == "你好世界"
    assert res["layers_applied"] == 1

    # 缺失 padding + 含换行空白 + URL-safe
    urlsafe = (
        base64.urlsafe_b64encode("a+b/c=?>".encode("utf-8")).decode("ascii").rstrip("=")
    )
    res_url = _loads(decode_base64(f"  {urlsafe[:4]}\n{urlsafe[4:]}  ", variant="auto"))
    assert res_url["ok"] is True
    assert res_url["decoded_text"] == "a+b/c=?>"

    # GBK 编码
    gbk_b64 = base64.b64encode("中文测试".encode("gbk")).decode("ascii")
    res_gbk = _loads(decode_base64(gbk_b64, encoding="gbk"))
    assert res_gbk["ok"] is True
    assert res_gbk["decoded_text"] == "中文测试"

    # 多层 Base64 自动收敛
    double_b64 = base64.b64encode(utf8_b64.encode("ascii")).decode("ascii")
    res_multi = _loads(decode_base64(double_b64, layers=5))
    assert res_multi["ok"] is True
    assert res_multi["decoded_text"] == "你好世界"
    assert res_multi["layers_applied"] == 2

    # 显式 standard 模式拒绝 URL-safe 字符
    res_bad = _loads(decode_base64("ab-_", variant="standard"))
    assert res_bad["ok"] is False


def test_decode_html_entities_modes_and_layers() -> None:
    # html5 模式可解 &nbsp; / &copy;，xml 模式不解 HTML5 命名实体
    sample = "&amp;lt;tag&amp;gt; &copy; &#x4e2d;&#25991;"
    res_html = _loads(decode_html_entities(sample, mode="html5", layers=2))
    assert res_html["ok"] is True
    assert res_html["decoded_text"] == "<tag> © 中文"
    assert res_html["layers_applied"] == 2

    res_xml = _loads(decode_html_entities(sample, mode="xml", layers=2))
    assert res_xml["ok"] is True
    assert res_xml["decoded_text"] == "<tag> &copy; 中文"

    # 非法模式
    res_err = _loads(decode_html_entities("&lt;", mode="unknown"))
    assert res_err["ok"] is False


def test_decode_url_encodings_plus_and_layers() -> None:
    res = _loads(decode_url("%E4%B8%AD%E6%96%87+a%20b", plus_as_space=True))
    assert res["ok"] is True
    assert res["decoded_text"] == "中文 a b"

    res_keep_plus = _loads(decode_url("a+b%20c", plus_as_space=False))
    assert res_keep_plus["ok"] is True
    assert res_keep_plus["decoded_text"] == "a+b c"

    # GBK + 双层 URL 编码
    gbk_once = "%D6%D0%CE%C4"
    gbk_twice = gbk_once.replace("%", "%25")
    res_gbk = _loads(decode_url(gbk_twice, encoding="gbk", layers=4))
    assert res_gbk["ok"] is True
    assert res_gbk["decoded_text"] == "中文"
    assert res_gbk["layers_applied"] == 2

    # 混合已有中文与 GBK 百分号字节序列，避免原非 ASCII 字符被误转码
    res_mixed = _loads(decode_url("前缀 %D6%D0%CE%C4 后缀", encoding="gbk"))
    assert res_mixed["ok"] is True
    assert res_mixed["decoded_text"] == "前缀 中文 后缀"


def test_decode_unicode_escape_forms_and_layers() -> None:
    raw = r"\u4e2d\u6587 \U0001f600 \x41 U+4E2D \N{COPYRIGHT SIGN} \uD83D\uDE00"
    res = _loads(decode_unicode_escape(raw))
    assert res["ok"] is True
    assert "中文" in res["decoded_text"]
    assert "😀" in res["decoded_text"]
    assert "A" in res["decoded_text"]
    assert "©" in res["decoded_text"]

    nested = r"\\u4e2d"
    res_nested = _loads(decode_unicode_escape(nested, layers=2))
    assert res_nested["ok"] is True
    assert res_nested["decoded_text"] == "中"


def test_decode_hex_separators_encodings_and_layers() -> None:
    raw_hex = " ".join(f"0x{b:02x}" for b in "中文".encode("utf-8"))
    res = _loads(decode_hex(raw_hex))
    assert res["ok"] is True
    assert res["decoded_text"] == "中文"

    gbk_hex = ":".join(f"{b:02X}" for b in "你好".encode("gbk"))
    res_gbk = _loads(decode_hex(gbk_hex, encoding="gbk"))
    assert res_gbk["ok"] is True
    assert res_gbk["decoded_text"] == "你好"

    # 双层 hex
    inner = "hi".encode("utf-8").hex()
    outer = inner.encode("ascii").hex()
    res_multi = _loads(decode_hex(outer, layers=5))
    assert res_multi["ok"] is True
    assert res_multi["decoded_text"] == "hi"
    assert res_multi["layers_applied"] == 2

    # 奇数长度报错
    assert _loads(decode_hex("abc"))["ok"] is False


@pytest.mark.parametrize(
    "bad_encoding",
    ["base64_codec", "rot_13", "zlib_codec", "hex_codec", "nonexistent_encoding_xyz"],
)
def test_rejects_non_text_or_unknown_encodings(bad_encoding: str) -> None:
    for fn in (
        decode_base64,
        decode_html_entities,
        decode_url,
        decode_unicode_escape,
        decode_hex,
    ):
        res = _loads(fn("4142", encoding=bad_encoding))
        assert res["ok"] is False
        assert res["error"]


def test_input_output_limits_and_layer_clamp() -> None:
    huge = "a" * (MAX_DECODE_INPUT_CHARS + 500)
    res = _loads(decode_url(huge, layers=MAX_DECODE_LAYERS + 10))
    assert res["ok"] is True
    assert res["truncated"] is True
    assert len(res["decoded_text"]) == MAX_DECODE_OUTPUT_CHARS
    assert "截断" in res["error"]


@pytest.mark.asyncio
async def test_security_decode_tool_manager_dispatch_and_allowlist() -> None:
    manager = SecurityDecodeToolManager()
    assert len(SECURITY_DECODE_TOOL_NAMES) == 5

    out = _loads(
        await manager.execute_tool(
            "decode_base64",
            {"text": base64.b64encode(b"ok").decode("ascii")},
            {},
        )
    )
    assert out["ok"] is True
    assert out["decoded_text"] == "ok"

    denied = _loads(await manager.execute_tool("run_bash_command", {}, {}))
    assert denied["ok"] is False
    assert "未授权" in denied["error"]
