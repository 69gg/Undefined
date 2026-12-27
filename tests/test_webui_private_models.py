"""Tests for WebUI private_models support in config_sync, config-form.js, and /api/patch validation."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from Undefined.webui.routes import _config as webui_config_routes
from Undefined.webui.utils.config_sync import sync_config_text

CONFIG_FORM_JS = Path("src/Undefined/webui/static/js/config-form.js")

PRIVATE_SUPPORTED_9_MODELS: tuple[str, ...] = (
    "chat",
    "vision",
    "security",
    "naga",
    "agent",
    "historian",
    "summary",
    "message_polish",
    "search",
)

GROUP_ONLY_MODELS: tuple[str, ...] = ("reply_judge", "silent_memory")


def test_aot_paths_include_9_private_models_and_exclude_group_only() -> None:
    if shutil.which("node") is None:
        pytest.skip("node is required")
    source = CONFIG_FORM_JS.read_text(encoding="utf-8")
    expected_present = [
        f"models.{k}.private_models" for k in PRIVATE_SUPPORTED_9_MODELS
    ]
    expected_absent = [f"models.{k}.private_models" for k in GROUP_ONLY_MODELS]
    script = r"""
const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const payload = JSON.parse(fs.readFileSync(0, "utf8"));
const start = payload.source.indexOf("const AOT_PATHS = new Set(");
const end = payload.source.indexOf("]);", start) + 3;
const ctx = { Set };
vm.createContext(ctx);
const aotPaths = vm.runInContext(payload.source.slice(start, end) + "\nAOT_PATHS;", ctx);
for (const path of payload.expected_present) {
  assert.equal(aotPaths.has(path), true, `missing AOT path: ${path}`);
}
for (const path of payload.expected_absent) {
  assert.equal(aotPaths.has(path), false, `unexpected AOT path: ${path}`);
}
"""
    result = subprocess.run(
        ["node", "-e", script],
        input=json.dumps(
            {
                "source": source,
                "expected_present": expected_present,
                "expected_absent": expected_absent,
            }
        ),
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_config_sync_expands_private_models_template_and_comments() -> None:
    example_text = Path("config.toml.example").read_text(encoding="utf-8")
    current_text = """
[models.chat]
api_url = "https://chat.example.com/v1"
api_key = "sk-chat"
model_name = "chat-base"
max_tokens = 16384
thinking_enabled = true

[[models.chat.private_models]]
private_ids = [10001]
model_name = "chat-priv"

[models.naga]
api_url = "https://naga.example.com/v1"
api_key = "sk-naga"
model_name = "naga-base"

[[models.naga.private_models]]
private_ids = [10002]
model_name = "naga-priv"
"""
    synced = sync_config_text(current_text, example_text)
    assert "[[models.chat.private_models]]" in synced.content
    assert "private_ids = [10001]" in synced.content
    assert 'model_name = "chat-priv"' in synced.content
    assert "models.chat.private_models.private_ids" in synced.comments
    assert "models.naga.private_models.prompt_cache_enabled" in synced.comments
    # 同步后不得用 example 默认值篡改继承自用户主模型的参数
    import tomllib
    from Undefined.config import Config

    reloaded = Config.from_mapping(tomllib.loads(synced.content), strict=False)
    priv_chat = reloaded.chat_model.resolve_for_private(10001)
    assert priv_chat.max_tokens == 16384
    assert priv_chat.thinking_enabled is True
    # 不应把 private_models 错同步进 reply_judge / silent_memory
    assert "[[models.reply_judge.private_models]]" not in synced.content
    assert "[[models.silent_memory.private_models]]" not in synced.content


def test_build_aot_template_preserves_parent_types_even_when_entries_exist() -> None:
    if shutil.which("node") is None:
        pytest.skip("node is required")
    source = CONFIG_FORM_JS.read_text(encoding="utf-8")
    script = r"""
const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const src = fs.readFileSync(0, "utf8");

function sliceBlock(startMarker, endMarker) {
  const start = src.indexOf(startMarker);
  assert.notEqual(start, -1, `missing ${startMarker}`);
  const end = src.indexOf(endMarker, start);
  assert.notEqual(end, -1, `missing ${endMarker}`);
  return src.slice(start, end + endMarker.length);
}

const snippet = [
  sliceBlock("const AOT_PATHS = new Set(", "]);"),
  sliceBlock("const MODEL_POOL_ENTRY_DEFAULTS = {", "};"),
  sliceBlock("function getParentModelDefaults(", "\n}\n"),
  sliceBlock("function getAotBaseDefaults(", "\n}\n"),
  sliceBlock("function buildAotTemplate(", "\n}\n"),
].join("\n");

const ctx = {
  Set,
  state: {
    config: {
      models: {
        chat: {
          max_tokens: 16384,
          thinking_enabled: true,
          prompt_cache_enabled: true,
          api_mode: "anthropic.messages",
          request_params: { top_p: 0.9 },
        },
      },
    },
  },
  isPlainObject: (v) => v !== null && typeof v === "object" && !Array.isArray(v),
  buildEmptyStructuredValue: (v) => (Array.isArray(v) ? [] : typeof v === "boolean" ? false : ""),
};
vm.createContext(ctx);
vm.runInContext(snippet, ctx);

const tpl = ctx.buildAotTemplate("models.chat.private_models", [
  { private_ids: [10001], max_tokens: 4096, thinking_enabled: false, request_params: { temperature: 0.2 } },
]);
assert.equal(JSON.stringify(tpl.private_ids), "[]");
assert.equal(typeof tpl.max_tokens, "number");
assert.equal(tpl.max_tokens, 16384);
assert.equal(tpl.thinking_enabled, true);
assert.equal(tpl.prompt_cache_enabled, true);
assert.equal(tpl.api_mode, "anthropic.messages");
assert.equal(JSON.stringify(tpl.request_params), JSON.stringify({ top_p: 0.9 }));
"""
    result = subprocess.run(
        ["node", "-e", script],
        input=source,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.asyncio
async def test_webui_patch_rejects_duplicate_or_invalid_private_ids(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_file = tmp_path / "config.toml"
    config_file.write_text(
        '[models.chat]\napi_url = "https://a.example.com/v1"\napi_key = "sk"\nmodel_name = "m"\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(webui_config_routes, "CONFIG_PATH", config_file)
    monkeypatch.setattr(webui_config_routes, "check_auth", lambda _req: True)
    monkeypatch.setattr(webui_config_routes, "_backup_config", lambda: None)
    monkeypatch.setattr(
        webui_config_routes,
        "get_config_manager",
        lambda: type("_M", (), {"reload": lambda self: {}})(),
    )
    monkeypatch.setattr(
        webui_config_routes, "validate_required_config", lambda: (True, "")
    )

    app = web.Application()
    app.router.add_post("/api/patch", webui_config_routes.config_patch_handler)
    app.router.add_post("/api/config", webui_config_routes.save_config_handler)

    async with TestClient(TestServer(app)) as client:
        # 重复 private_ids -> 400
        resp_dup = await client.post(
            "/api/patch",
            json={
                "patch": {
                    "models.chat.private_models": [
                        {"private_ids": [10001], "model_name": "m1"},
                        {"private_ids": [10001], "model_name": "m2"},
                    ]
                }
            },
        )
        assert resp_dup.status == 400
        body_dup: dict[str, Any] = await resp_dup.json()
        assert "error" in body_dup and "重复配置" in body_dup["error"]

        # 合法 private_ids -> 200
        resp_ok = await client.post(
            "/api/patch",
            json={
                "patch": {
                    "models.chat.private_models": [
                        {"private_ids": [10001, 10002], "model_name": "m-priv"},
                    ]
                }
            },
        )
        assert resp_ok.status == 200
        body_ok: dict[str, Any] = await resp_ok.json()
        assert body_ok["success"] is True

        # Raw /api/config 非法 private_ids -> 400
        bad_toml = (
            "[models.chat]\n"
            'api_url = "https://a.example.com/v1"\n'
            'api_key = "sk"\n'
            'model_name = "m"\n'
            "[[models.chat.private_models]]\n"
            "private_ids = []\n"
            'model_name = "bad"\n'
        )
        resp_bad = await client.post("/api/config", json={"content": bad_toml})
        assert resp_bad.status == 400
