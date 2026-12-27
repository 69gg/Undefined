"""Tests for WebUI group_models, reply_judge.reviewers, config_sync, and /api/patch validation."""

from __future__ import annotations

import json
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
    "search",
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


@pytest.mark.asyncio
async def test_save_config_handler_rejects_invalid_group_models_without_overwriting(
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
        "get_config_manager",
        lambda: type("M", (), {"reload": lambda self: None})(),
    )

    app = web.Application()
    app.router.add_post("/api/config", webui_config_routes.save_config_handler)

    bad_toml = """
[models.chat]
model_name = "chat-base"

[[models.chat.group_models]]
group_ids = [1001]
model_name = "m1"

[[models.chat.group_models]]
group_ids = [1001]
model_name = "m2"
"""
    async with TestClient(TestServer(app)) as client:
        resp = await client.post("/api/config", json={"content": bad_toml})
        assert resp.status == 400
        body = await resp.json()
        assert "1001" in body["error"]
        assert cfg_path.read_text(encoding="utf-8") == original


def test_webui_group_models_draft_and_parent_defaults_behavior() -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("node not available")
    config_form_path = (
        Path(__file__).resolve().parents[1]
        / "src/Undefined/webui/static/js/config-form.js"
    )
    script = f"""
const fs = require("fs");
const vm = require("vm");
const source = fs.readFileSync({json.dumps(str(config_form_path))}, "utf8");

function makeEl(tag) {{
  const el = {{
    tagName: tag.toUpperCase(),
    className: "",
    dataset: {{}},
    style: {{}},
    children: [],
    attributes: {{}},
    value: "",
    checked: false,
    innerText: "",
    textContent: "",
    focused: false,
    classList: {{ add() {{}}, remove() {{}}, toggle() {{}} }},
    appendChild(c) {{ this.children.push(c); return c; }},
    setAttribute(k, v) {{ this.attributes[k] = v; }},
    focus() {{ this.focused = true; }},
    remove() {{}},
    querySelector(sel) {{
      if (sel === '[data-field-key="group_ids"] .aot-field-input') {{
        const fields = this.querySelectorAll('.aot-entry-field');
        for (const f of fields) {{
          if (f.dataset.fieldKey === 'group_ids') {{
            return f.querySelector('.aot-field-input');
          }}
        }}
        return null;
      }}
      if (sel === '.aot-field-input') {{
        return this.querySelectorAll('.aot-field-input')[0] || null;
      }}
      return null;
    }},
    querySelectorAll(sel) {{
      const out = [];
      const walk = (n) => {{
        for (const ch of n.children || []) {{
          const cls = (ch.className || "").split(/\\s+/);
          if (sel === '.aot-entry' && cls.includes('aot-entry')) out.push(ch);
          else if (sel === '.aot-entry-field' && cls.includes('aot-entry-field')) out.push(ch);
          else if (sel === '.aot-field-input' && cls.includes('aot-field-input')) out.push(ch);
          walk(ch);
        }}
      }};
      walk(this);
      return out;
    }},
  }};
  return el;
}}

let savedPatches = [];
const widgets = [];
const sandbox = {{
  state: {{
    saveTimer: null,
    comments: {{}},
    config: {{
      models: {{
        chat: {{
          model_name: "gpt-parent",
          max_tokens: 16384,
          context_window_tokens: 128000,
          queue_interval_seconds: 0.25,
          request_params: {{ extra_body: {{ x: 1 }} }},
        }},
      }},
    }},
  }},
  window: {{ addEventListener() {{}}, requestAnimationFrame() {{}} }},
  document: {{
    createElement: makeEl,
    querySelector() {{ return null; }},
    querySelectorAll(sel) {{
      if (sel === '[data-aot-path]') return widgets;
      return [];
    }},
  }},
  t: (k) => k,
  get: () => makeEl("div"),
  setTimeout: () => 1,
  clearTimeout() {{}},
  showSaveStatus() {{}},
  showToast() {{}},
  scheduleAutoSave() {{}},
  api: async (_url, opts) => {{
    savedPatches.push(JSON.parse(opts.body).patch);
    return {{ json: async () => ({{ success: true }}) }};
  }},
}};
vm.runInNewContext(source, sandbox);

// 1. getAotBaseDefaults inherits parent model fields
const defaults = sandbox.getAotBaseDefaults("models.chat.group_models");
if (defaults.max_tokens !== 16384 || defaults.context_window_tokens !== 128000 || defaults.model_name !== "gpt-parent") {{
  throw new Error("parent defaults not inherited: " + JSON.stringify(defaults));
}}

// 2. isOptionalCount only applies to models.reply_judge.reviewers.count
const otherCountInput = sandbox.createAotScalarInput("count", "abc", "models.chat.group_models.count");
if (otherCountInput.type !== "text") {{
  throw new Error("unexpected type for non-reviewer count: " + otherCountInput.type);
}}
const reviewerCountInput = sandbox.createAotScalarInput("count", "", "models.reply_judge.reviewers.count");
if (reviewerCountInput.type !== "number" || reviewerCountInput.min !== "1") {{
  throw new Error("reviewer count should be optional number >= 1");
}}

// 3. Clicking add on *.group_models marks draft, does NOT autoSave immediately, skips draft in autoSave until group_ids filled
const widget = sandbox.createAotWidget("models.chat.group_models", []);
const entriesDiv = widget.children.find((c) => c.dataset.aotPath === "models.chat.group_models");
const addBtn = widget.children.find((c) => c.tagName === "BUTTON");
widgets.push(entriesDiv);

addBtn.onclick();
if (savedPatches.length !== 0) {{
  throw new Error("add on group_models should not immediately trigger autoSave");
}}
const entryEl = entriesDiv.children[0];
if (entryEl.dataset.draft !== "true") {{
  throw new Error("new group_models entry should be marked draft");
}}

(async () => {{
  await sandbox.autoSave();
  if (savedPatches[0]["models.chat.group_models"].length !== 0) {{
    throw new Error("empty draft group_models entry must be skipped during autoSave");
  }}
  const gidInput = entryEl.querySelector('[data-field-key="group_ids"] .aot-field-input');
  gidInput.value = "1001, 1002";
  gidInput.oninput({{}});
  if (entryEl.dataset.draft !== undefined) {{
    throw new Error("draft flag should be cleared once group_ids is entered");
  }}
  await sandbox.autoSave();
  const saved = savedPatches[savedPatches.length - 1]["models.chat.group_models"];
  if (saved.length !== 1 || JSON.stringify(saved[0].group_ids) !== "[1001,1002]") {{
    throw new Error("populated group_models entry was not saved: " + JSON.stringify(saved));
  }}
  console.log("OK");
}})().catch((e) => {{
  console.error(e);
  process.exit(1);
}});
"""
    proc = subprocess.run([node, "-e", script], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert "OK" in proc.stdout
