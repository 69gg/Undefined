"""Tests for WebUI group_models, reply_judge.reviewers, config_sync, and /api/patch validation."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from aiohttp.test_utils import TestClient, TestServer
from aiohttp import web

from Undefined.webui.routes import _config as webui_config_routes
from Undefined.webui.utils.config_sync import sync_config_text

CONFIG_FORM_JS = Path("src/Undefined/webui/static/js/config-form.js")

ALL_11_MODELS: tuple[str, ...] = (
    "chat",
    "vision",
    "security",
    "naga",
    "agent",
    "historian",
    "summary",
    "reply_judge",
    "silent_memory",
    "message_polish",
    "grok",
)


def test_aot_paths_cover_pools_group_models_and_reviewers() -> None:
    if shutil.which("node") is None:
        pytest.skip("node is required")
    source = CONFIG_FORM_JS.read_text(encoding="utf-8")
    expected = [
        *(
            f"models.{k}.pool.models"
            for k in (
                "chat",
                "agent",
                "reply_judge",
                "silent_memory",
                "message_polish",
            )
        ),
        *(f"models.{k}.group_models" for k in ALL_11_MODELS),
        "models.reply_judge.reviewers",
    ]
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
for (const path of payload.expected) {
  assert.equal(aotPaths.has(path), true, `missing AOT path: ${path}`);
}
"""
    import json

    result = subprocess.run(
        ["node", "-e", script],
        input=json.dumps({"source": source, "expected": expected}),
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_frontend_aot_group_ids_select_and_optional_count() -> None:
    if shutil.which("node") is None:
        pytest.skip("node is required")
    source = CONFIG_FORM_JS.read_text(encoding="utf-8")
    script = r"""
const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const src = fs.readFileSync(0, "utf8");

function makeEl(tag) {
  return {
    tag,
    type: "",
    className: "",
    innerText: "",
    value: "",
    checked: false,
    dataset: {},
    style: {},
    children: [],
    appendChild(c) { this.children.push(c); return c; },
    setAttribute() {},
    querySelector(sel) {
      if (sel === ".aot-field-input") {
        return this.children.find(c => (c.className || "").includes("aot-field-input")) || null;
      }
      return null;
    },
    querySelectorAll() { return []; },
  };
}

const context = {
  state: { lang: "zh", comments: { "models.chat.api_mode": { zh: "API 模式" }, "models.reply_judge.model_name": { zh: "评审模型" } } },
  document: {
    createElement: makeEl,
    querySelectorAll() { return []; },
  },
  isPlainObject: (v) => v !== null && typeof v === "object" && !Array.isArray(v),
  isRequestParamsPath: (p) => p === "request_params" || p.endsWith(".request_params"),
  isSensitiveKey: (k) => /key|token|password/i.test(k),
  getComment: (p) => context.state.comments[p]?.zh || "",
  t: (k) => k,
  autoSave() {},
  scheduleAutoSave() {},
  console,
  Set, Object, Array, Number, String, Boolean,
};
vm.createContext(context);
const snippet = src.slice(src.indexOf("function isLongText("), src.indexOf("async function autoSave("));
vm.runInContext(snippet, context);

assert.deepEqual(Array.from(context.getFieldSelectOptions("core.process_every_message_mode")), ["off", "blacklist", "allowlist"]);

const gmTpl = context.buildAotTemplate("models.chat.group_models", []);
assert.deepEqual(Array.from(gmTpl.group_ids), []);
assert.equal(gmTpl.api_mode, "openai.chat_completions");

const rvTpl = context.buildAotTemplate("models.reply_judge.reviewers", []);
assert.equal(rvTpl.name, "");
assert.equal(rvTpl.count, "");
assert.deepEqual(Array.from(rvTpl.group_ids), []);

const entry = context.createAotEntry("models.chat.group_models", {
  group_ids: [1001, 1002],
  api_mode: "openai.responses",
  model_name: "vip",
});
const grid = entry.children[0];
const gidField = grid.children.find(c => c.dataset.fieldKey === "group_ids");
assert.equal(gidField.dataset.fieldEditor, "scalar");
const gidInput = gidField.querySelector(".aot-field-input");
assert.equal(gidInput.value, "1001, 1002");
assert.equal(gidInput.dataset.valueType, "array");
assert.equal(gidInput.dataset.arrayType, "number");
assert.deepEqual(Array.from(context.parseInputValue(gidInput)), [1001, 1002]);

const modeField = grid.children.find(c => c.dataset.fieldKey === "api_mode");
const modeSelect = modeField.querySelector(".aot-field-input");
assert.equal(modeSelect.tag, "select");
assert.ok(modeField.children.some(c => c.className === "form-hint" && c.innerText === "API 模式"));
"""
    result = subprocess.run(
        ["node", "-e", script],
        input=source,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_config_sync_templates_and_comments_for_group_models_and_reviewers() -> None:
    example = """
# zh: 安全模型
[models.security]
# zh: 启用开关
enabled = true
# zh: 模型名
model_name = ""
# zh: 按群覆写
group_models = []

# zh: 评审模型
[models.reply_judge]
# zh: 评审模型名
model_name = ""
# zh: 评审员列表
reviewers = []
"""
    current = """
[[models.security.group_models]]
group_ids = [1001]
model_name = "sec-vip"

[[models.reply_judge.reviewers]]
name = "r1"
model_name = "rj-1"
"""
    result = sync_config_text(current, example)
    assert "models.security.group_models.model_name" in result.comments
    assert "models.security.group_models.enabled" not in result.comments
    assert "models.reply_judge.reviewers.model_name" in result.comments
    assert "sec-vip" in result.content
    assert "rj-1" in result.content


@pytest.mark.asyncio
async def test_config_patch_rejects_duplicate_group_id_without_overwriting(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg_path = tmp_path / "config.toml"
    original = '[models.chat]\nmodel_name = "chat-base"\n'
    cfg_path.write_text(original, encoding="utf-8")

    monkeypatch.setattr(webui_config_routes, "CONFIG_PATH", cfg_path)
    monkeypatch.setattr(webui_config_routes, "_BACKUP_DIR", tmp_path / "backups")
    monkeypatch.setattr(webui_config_routes, "check_auth", lambda _req: True)
    monkeypatch.setattr(
        webui_config_routes,
        "read_config_source",
        lambda: {"content": cfg_path.read_text(encoding="utf-8")},
    )
    monkeypatch.setattr(webui_config_routes, "load_comment_map", lambda: {})
    monkeypatch.setattr(
        webui_config_routes,
        "get_config_manager",
        lambda: type("M", (), {"reload": lambda self: None})(),
    )

    app = web.Application()
    app.router.add_post("/api/patch", webui_config_routes.config_patch_handler)

    async with TestClient(TestServer(app)) as client:
        payload: dict[str, Any] = {
            "patch": {
                "models.chat.group_models": [
                    {"group_ids": [1001], "model_name": "m1"},
                    {"group_ids": [1001], "model_name": "m2"},
                ]
            }
        }
        resp = await client.post("/api/patch", json=payload)
        assert resp.status == 400
        body = await resp.json()
        assert "1001" in body["error"]
        assert cfg_path.read_text(encoding="utf-8") == original
