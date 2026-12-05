<p align="center">
  <a href="pipelines.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="切换为简体中文" /></a>
  <br/>
  <sub><b>English</b> · <a href="pipelines.zh-CN.md">简体中文</a></sub>
</p>

# Auto Processing Pipelines Development Guide

Auto processing pipelines live under `src/Undefined/skills/pipelines/` and run automatic extraction before normal messages enter AI auto-reply—for example Bilibili videos, Bilibili opus posts, Douyin videos, arXiv papers, GitHub repository cards, and JM (禁漫) comics. Slash commands take precedence over auto processing pipelines; once a command matches, neither auto extraction nor AI reply runs.

At startup, `MessageHandler` initializes asynchronously and loads pipeline configurations and handler modules on worker threads so directory scanning, `config.json` reading, and module imports do not block the event loop. It awaits completion of the initial load before registering the OneBot message callback, and subsequent hot reloads also execute on worker threads.

## Execution Order

1. `MessageHandler` first runs message preprocessing in parallel: attachment collection, history text resolution, nickname or group info lookup, etc. Media such as images and files are registered as attachment UIDs and written uniformly as `<attachment uid="..."/>` in the AI-visible body; merged forwards are registered as `<forward uid="forward_xxx"/>`, with the currently accessible forward-tree snapshot saved recursively rather than expanded automatically in live AI input.
2. The user message is written to history first. History records still expand merged-forward text recursively to preserve history search and legacy behavior compatibility; on the same turn's prompt, the duplicate history copy of the current message is stripped, live AI input retains only the forward UID, and the AI calls `messages.get_forward_msg` to read first-level or inner contents layer by layer when needed.
3. If the message matches a slash command, the command is dispatched immediately and the rest of the pipeline for this turn ends; both the command input and command output are written to history so subsequent AI turns can read them.
4. If no command matched, `PipelineRegistry` calls `detect(context)` on all registered pipelines in parallel.
5. For every matched pipeline, `process(detection, context)` is invoked in parallel.
6. Information, images, files, or video summaries sent by pipelines are written to history through the unified sender; local images, files, and videos are automatically registered as unified attachment UIDs visible in the current session, and the history body likewise uses `<attachment uid="..."/>` as a reusable reference. arXiv/Bilibili/Douyin analysis scenarios that need "UID-only without sending" or "metadata-only" are handled by `file_analysis_agent` calling the shared primary tools, without changing auto-pipeline sending behavior.
7. After auto processing finishes, the current message and pipeline outputs enter the AI auto-reply / Agent loop together.

Messages that match an auto processing pipeline still proceed to AI auto-reply so the AI can decide follow-up actions based on the user message and the newly recorded auto-extraction result.

Images inside merged forwards are still scanned recursively in the background and queued into the meme ingestion queue; this scan does not append forwarded text or image lists to the live AI context, preventing huge forward trees from overflowing context.

## Built-in Bilibili Pipeline

When the Bilibili auto-extraction pipeline matches a Bilibili URL, BV ID, or AV ID, it sends one outer merged-forward message containing three fixed nodes: video info, video file or video status, and danmaku list.

Danmaku are fetched in segments via Bilibili's protobuf API using decoding logic shipped with the codebase; neither `protoc` installation nor manual protobuf codegen is needed for deployment or development. The danmaku list node is further split into inner merged-forward messages, one per 100 danmaku items, with each danmaku sent as an individual node inside its inner merged forward.

## Built-in Douyin Pipeline

When the Douyin auto-extraction pipeline matches `v.douyin.com/...`, `douyin.com/video/<id>`, or a bare `aweme_id`, it sends one two-node merged-forward message: video info, and video file or video status. Bare numbers only match 16–25 digit numbers that do not fall inside any URL: IDs embedded in URLs (such as `bilibili.com/opus/933099353259638816`) are not treated as an `aweme_id`, preventing an opus link from triggering both the opus and Douyin pipelines. The exclusion span covers optional ports, paths, query parameters, and fragments, so numbers do not trigger Douyin extraction even when `?` or `#` immediately follows a domain without a `/`.

The download path reads `window._ROUTER_DATA` from the Douyin SSR share page, extracts the token from `video.play_addr`, and probes `aweme/v1/play/` according to `[douyin].prefer_ratios`. Probing uses a 2-byte Range GET and deduplicates identical files primarily by total length from `Content-Range`, falling back to `Content-Length` when absent.

## Built-in Bilibili Opus Pipeline

When the Bilibili opus pipeline matches `bilibili.com/opus/<id>`, `t.bilibili.com/<id>`, a `b23.tv` short link, or a QQ mini-program share card, it sends one outer merged-forward message with nodes in a fixed order:

1. `图文信息` (Opus info): cover + title / uploader / timestamp / views, likes, comments, shares / original link;
2. `正文 …` (Body …): body text and images interleaved in original order, split at 1,200 characters (`format.NODE_TEXT_BUDGET`) and 9 images per node (with node names like `正文 1/12`), without truncation or dropped content; when the body spans more than one node, all chunks are nested under the top-level `正文` node—NapCat's packet mode writes all text of **top-level nodes** into the forward card's `news` preview, so stuffing an entire article at the top level bloats the card to tens of KB and causes QQ to reject it (`发送转发消息（res_id：… 失败`, retcode=1200), whereas nesting one level down decouples card size from article length;
3. Nested nodes: opus cards and video cards referenced inside the body each become independent nested merged-forward nodes (`嵌套图文: …` / `嵌套视频: …`), while other card types render as individual `链接卡片` nodes.

Nested expansion is bounded by `[bilibili].opus_nested_depth` (default 5 levels) and `opus_nested_max_cards` (default 8 cards); beyond those bounds, cards degrade to a single-line `title — url` text node. Nested videos actually download the video file and reuse the video pipeline's resolution/duration/size limits, sending only the info node if limits are exceeded or download fails.

Data sources and parsing:

- Primary: `https://api.bilibili.com/x/polymer/web-dynamic/v1/opus/detail` (`modules` is a list grouped by `module_type`);
- Fallback on failure: `https://api.bilibili.com/x/polymer/web-dynamic/v1/detail` (`modules` is a dict, with body text in `module_dynamic.desc.text` and images in `module_dynamic.major.draw`);
- `OpusInfo.blocks` are converted from `module_content.paragraphs[]` by `para_type`: 1 text, 2 image, 3 divider, 4 blockquote, 5 list, 6 link card, 7 code.

The pipeline activates only when both `auto_extract_enabled` and `opus_enabled` are true and the session matches the allowlist; it operates independently of the video pipeline, so a message containing both a BV ID and an opus link triggers both pipelines separately.

## Built-in JM (禁漫) Pipeline

When the JM pipeline matches a `JM` prefix followed by a 5–8 digit comic ID (`JM1114751`, `jm 1114751`, `jm:1114751`) or a link whose hostname contains `18comic` / `jmcomic` (`/album/<id>`, `/photo/<id>`, `?id=<id>`), it sends one outer merged-forward message with nodes in a fixed order:

1. `本子信息` (Comic info): ID and title, author, chapter count (number of PDFs produced in this run), tags, views/likes, page count and ZIP size, skipped chapter count, summary preview, and a final line with copyable `JM<id>` (without site URL);
2. `解密密码` (Decryption password): a randomly generated 8-character password per run, valid for **all** PDFs inside the ZIP.

The packaged ZIP **does not go inside the forward message**, and is instead sent immediately afterward as a standalone file message: files placed inside merged-forward nodes fail to download in QQ clients (verified on 2026-10-01, while sending the exact same file standalone downloads normally); the standalone file message is the working download entry point, and in group chats the same ZIP also appears in the group file list.

Multi-chapter comics are downloaded in chapter order (capped by `[jm].max_chapters`), producing **one AES-256 encrypted PDF per chapter**, then bundled into an **unencrypted** ZIP (`JM<id> <title>.zip`, with entries `JM<id> <index>[ <chapter_title>].pdf` zero-padded so sorting by filename matches reading order after extraction). The ZIP itself needs no password; the password protects each individual chapter PDF inside. Bare numbers do not trigger extraction to avoid false positives on group IDs or timestamps; prefixes like `xxjm1234567` also do not trigger.

Failure semantics:

- If the forward message is explicitly rejected, it degrades to two plain messages (info and password), while the ZIP is still sent separately as usual; passwords are never written into history summaries.
- On unconfirmed delivery (`delivery_uncertain` / `file_transfer_error`), the forward and info/password messages are not re-sent (they may already have arrived), while the ZIP—which has not been sent yet—still proceeds to be sent separately so the download is not wasted; if delivery of the file itself is unconfirmed, the error is raised directly without retrying.
- If a single chapter's encoded PDF exceeds `[jm].chapter_max_file_size` or all pages in that chapter fail to download, only that chapter is skipped while the remaining chapters are still packed into the ZIP, and the info node reports `N 章未打包` (never silently dropping chapters). If zero chapter PDFs succeed (all exceeded the limit or zero pages downloaded), only the info and status nodes are sent, with no password or file.

PDF assembly bypasses `jmcpy.imaging.write_pdf` and instead writes pages directly via PyMuPDF: jmcpy's path-based output re-encodes descrambled images once and re-encodes them a second time during PDF assembly, whereas here `decode=False` fetches raw server bytes (saved losslessly), descrambles them directly, encodes each page once as JPEG (`[jm].image_quality`, 4:4:4 chroma subsampling), embeds it directly as PDF image data, normalizes page dimensions per `[jm].pdf_dpi`, and applies AES-256 encryption (same password across all chapters). Page pixels are never resized, so upper image quality is governed solely by the source image resolution. (jmcpy ≤0.1.1 also had an issue in `write_pdf` where appended pages reverted to 72 DPI and page sizes differed within the same document, fixed in 0.1.2; 4:4:4 chroma subsampling became default in 0.1.3. This pipeline requires `jmcpy>=0.1.3`.)

On the AI side, the `jm_book` tool (`src/Undefined/skills/tools/jm_book/`) mirrors `arxiv_paper`: `send` is equivalent to auto-extraction, `uid` registers only unencrypted PDF attachment UIDs (shared with `file_analysis_agent`), and `info` fetches metadata only.

Implementation notes: image decoding and PDF assembly are synchronous CPU-bound work, and the download runs via jmcpy's synchronous client inside `asyncio.to_thread` without blocking the event loop; a single job is non-cancellable and bounded by `[jm].request_timeout` / `image_timeout` plus jmcpy's multi-endpoint retries. Assembly proceeds chapter by chapter: each chapter's page images are freed once its PDF is written, leaving only the chapter PDF bytes in memory awaiting bundling, so peak memory ≈ one chapter's pages + completed chapter PDFs (lower than keeping the entire comic's pages resident). `[jm].chapter_max_file_size` is a **per-chapter** cap, while total ZIP size grows with chapter count and is not capped by config. Downloads run in a module-dedicated thread pool (up to 2 concurrent comics) rather than consuming the event loop's default executor; a single-page decode failure skips only that page and counts toward `下载失败 N 页` without failing the whole chapter; the task directory is cleaned up across all three paths—success, empty result, and exception (scattered chapter PDFs are deleted once added to the ZIP, leaving only the ZIP in the directory); if the coroutine is cancelled while the worker thread is still writing to disk, cleanup waits for the thread to finish before deleting so no raw images or unencrypted PDFs are left behind.

## Directory Structure

```text
src/Undefined/skills/pipelines/
├── __init__.py
├── registry.py
├── models.py
├── context.py
├── bilibili/
│   ├── config.json
│   └── handler.py
├── bilibili_opus/
│   ├── config.json
│   └── handler.py
├── douyin/
│   ├── config.json
│   └── handler.py
├── arxiv/
│   ├── config.json
│   └── handler.py
├── github/
│   ├── config.json
│   └── handler.py
└── jm/
    ├── config.json
    └── handler.py
```

## `config.json`

```json
{
    "name": "example",
    "description": "Detect and process a class of auto-extracted messages.",
    "order": 100,
    "enabled": true
}
```

- `name`: Unique pipeline name; must match `PipelineDetection.name`.
- `description`: Description for logs and maintenance.
- `order`: Registration sort field used only for deterministic display and result-collection order; processing does not depend on priority.
- `enabled`: When set to `false`, the pipeline is not loaded.

## `handler.py`

```python
from __future__ import annotations

from Undefined.skills.pipelines.models import PipelineContext, PipelineDetection


async def detect(context: PipelineContext) -> PipelineDetection | None:
    text = str(context["text"])
    if "example" not in text:
        return None
    return PipelineDetection(name="example", items=("example",))


async def process(
    detection: PipelineDetection,
    context: PipelineContext,
) -> None:
    handler = context["handle_bilibili_extract"]
    await handler(
        int(context["target_id"]),
        ["example"],
        str(context["target_type"]),
    )
```

`handler.py` must export two top-level async functions: `detect` and `process`.

## Context Parameters

The `context` dictionary shared by `detect(context)` and `process(detection, context)` is constructed by `build_pipeline_context()` and includes the following common fields:

| Key | Type | Description |
|-----|------|-------------|
| `config` | object | Runtime configuration object (including methods such as `xxx_auto_extract_enabled`, `is_xxx_auto_extract_allowed_group/private`, etc.) |
| `sender` | object | Message sender that may already have a canonical delivery address bound for the current private chat |
| `onebot` | object | OneBot client |
| `target_id` | int | Group ID or private chat QQ ID |
| `target_type` | str | `"group"` or `"private"` |
| `address` | DeliveryAddress / null | Current physical delivery address; for WeChat private chats this is `wechat:<logical QQ ID>`, and pipelines should prefer reusing `sender` when sending results |
| `text` | str | Extracted plain-text content |
| `message_content` | list[dict] | Raw message segment list |
| `extract_xxx_ids` | callable | Extractor function |
| `handle_xxx_extract` | callable | Handler function |

## Registration & Hot Reload

At initialization, `PipelineRegistry` scans each subdirectory under `pipelines/` and registers pipelines sorted by `order`.

Hot reload checks `mtime + size` snapshots of `config.json` and `handler.py` every 2 seconds (configurable), and reloads after a 500ms debounce when changes are detected. Adding or removing directories also takes effect on reload.

`PipelineRegistry` watches `config.json` and `handler.py` for changes. Editing only `README.md` will not trigger a reload.
