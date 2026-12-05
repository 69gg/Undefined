<p align="center">
  <a href="knowledge.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="切换为简体中文" /></a>
  <br/>
  <sub><b>English</b> · <a href="knowledge.zh-CN.md">简体中文</a></sub>
</p>

# Local Knowledge Base

## Overview

Vectorizes local plain-text files into ChromaDB, allowing the AI to query them through three tools:

| Tool | Description |
|------|-------------|
| `knowledge_list` | List all available knowledge bases and their `intro.md` summaries |
| `knowledge_text_search` | Keyword search across raw text |
| `knowledge_semantic_search` | Semantic similarity search |

## Directory Structure

```
knowledge/                        # Project root directory, data only
└── {kb_name}/
    ├── intro.md                  # Required: knowledge base intro for the AI
    ├── texts/                    # Required: raw text directory (subdirectories supported)
    ├── chroma/                   # ChromaDB vector store (auto-generated)
    └── .manifest.json            # File hash records (auto-generated)
```

No application code goes under `knowledge/`, only data files. `intro.md` lets the AI understand "what this knowledge base is about" before deciding whether to call search tools. The system automatically scans `texts/` recursively for common plain-text files (such as `md/txt/html/htm`), ignoring `chroma/`, `.manifest.json`, and `intro.md`. `chroma/` and `.manifest.json` are included in `.gitignore`.

## Quick Start

**1. Configure `config.toml`**

```toml
[models.embedding]
api_url = "https://api.openai.com/v1"
api_key = "sk-xxx"
model_name = "text-embedding-3-small"
queue_interval_seconds = 0.0      # Dispatch interval (seconds, <= 0 means dispatch immediately)
dimensions = 512                  # Vector dimensions (optional; 0 or omitted uses model default)
query_instruction = ""            # Query-side instruction prefix (required by Qwen3-Embedding, etc.)
document_instruction = ""         # Document-side instruction prefix (E5 series requires "passage: ")

[models.rerank]
api_url = "https://api.openai.com/v1"
api_key = "sk-xxx"
model_name = "text-rerank-001"
queue_interval_seconds = 0.0      # Dispatch interval (seconds, <= 0 means dispatch immediately)
query_instruction = ""            # Query-side instruction prefix (required by some rerank models)

[knowledge]
enabled = true
base_dir = "knowledge"            # Knowledge base root directory
auto_scan = true                  # Periodically scan for text changes
auto_embed = true                 # Automatically embed detected changes
scan_interval = 60                # Scan interval (seconds)
embed_batch_size = 64             # Number of chunks per embedding batch
chunk_size = 10                   # Number of lines per vector chunk (sliding window size)
chunk_overlap = 2                 # Overlapping lines between adjacent chunks
default_top_k = 5                 # Default semantic search recall count
enable_rerank = true              # Whether to enable reranking (overridable via tool parameter)
rerank_top_k = 3                  # Number of results returned after reranking (must be < default_top_k)
```

> `[models.embedding]` is the shared default embedding configuration for the knowledge base, cognitive memory, and meme library. If the knowledge base needs a separate model or parameters, set `use_default = false` under `[models.embedding.features.knowledge]` and override individual fields;
> see [Configuration Guide](configuration.md#44101-modelsembeddingfeaturesname-per-feature-overrides) for details.

**2. Prepare the Knowledge Base Directory (including `intro.md`)**

```
knowledge/
└── my_docs/
    ├── intro.md
    └── texts/
        ├── faq.txt
        ├── manual.md
        └── docs/
            └── policy.html
```

Example `intro.md` (concise and distinguishable):

```md
这个知识库用于心脏医学研究，包含冠心病、心律失常、心力衰竭相关文献摘要与术语说明。
```

**3. Start the Bot**

After startup, it automatically scans and embeds, producing log lines such as:

```
[知识库] 初始化完成: base_dir=knowledge
[知识库] kb=my_docs file=texts/faq.txt lines=42
```

## Tool Usage

### `knowledge_list`

Lists knowledge bases (compact structured output). Recommended to call first, then choose `knowledge_base` based on the introductions.

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `only_ready` | boolean | | Whether to return only knowledge bases with `intro.md` configured, default `true` |
| `include_intro` | boolean | | Whether to return introductions, default `true` |
| `include_has_intro` | boolean | | Whether to return the `has_intro` field, default `false` |
| `intro_max_chars` | integer | | Maximum characters per introduction, default `120` |
| `max_items` | integer | | Maximum number of knowledge base entries to return, default `50` |
| `name_keyword` | string | | Filter by name keyword (case-insensitive) |

```json
{"ok":true,"count":1,"truncated":false,"items":[{"name":"cardio_research","intro":"心脏医学研究资料"}]}
```

### `knowledge_text_search`

Searches raw text by keyword (compact structured output).

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `knowledge_base` | string | ✓ | Knowledge base name |
| `keyword` | string | ✓ | Search keyword |
| `max_lines` | integer | | Maximum lines to return, default `20` |
| `max_chars` | integer | | Total character limit during search phase, default `2000` |
| `max_chars_per_item` | integer | | Maximum characters per result item, default `180` |
| `case_sensitive` | boolean | | Whether matching is case-sensitive, default `false` |
| `source_keyword` | string | | Filter by `source` path keyword |
| `include_source` | boolean | | Whether to output `source`, default `true` |
| `include_line` | boolean | | Whether to output `line`, default `true` |

Example response:

```json
{"ok":true,"knowledge_base":"my_docs","keyword":"重置密码","count":2,"items":[{"source":"texts/faq.txt","line":12,"text":"如何重置密码？"},{"source":"texts/manual.txt","line":5,"text":"密码长度不少于8位"}]}
```

### `knowledge_semantic_search`

Computes semantic similarity using embedding vectors and returns structured results.

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `knowledge_base` | string | ✓ | Knowledge base name |
| `query` | string | ✓ | Query text |
| `top_k` | integer | | Semantic recall count, defaults to config value |
| `enable_rerank` | boolean | | Whether to enable reranking; uses config default if omitted |
| `rerank_top_k` | integer | | Number of results returned after reranking, must be less than semantic recall count |
| `min_relevance` | number | | Relevance threshold (`0-1`), default `0` |
| `source_keyword` | string | | Filter by `source` path keyword |
| `max_chars_per_item` | integer | | Maximum characters per result item, default `220` |
| `include_rerank_score` | boolean | | Whether to output `rerank_score`, default `true` |
| `deduplicate` | boolean | | Whether to deduplicate by `source+text`, default `true` |

Example response:

```json
{"ok":true,"knowledge_base":"my_docs","query":"怎么重置密码","count":2,"items":[{"source":"texts/faq.txt","text":"重置密码需要验证手机号","relevance":0.91,"rerank_score":0.981245},{"source":"texts/faq.txt","text":"忘记密码可联系客服","relevance":0.87,"rerank_score":0.9123}]}
```

### Parameter Precedence and Constraints

Parameter precedence for `knowledge_semantic_search`:

1. Tool call parameters (`top_k` / `enable_rerank` / `rerank_top_k`)
2. `[knowledge]` defaults in `config.toml`

Constraint rules:

- `top_k` and `rerank_top_k` must be positive integers
- `rerank_top_k` must be strictly less than the semantic recall count for this call (the effective `top_k`)
- When constraints are violated, the system automatically degrades by reducing `rerank_top_k` or disabling reranking (and logs a warning)

## How It Works

### Text Chunking

Each text file (e.g., `.txt/.md/.html/.htm`) is split by line with blank lines ignored, then combined into vector chunks using a **sliding window**:

```
Raw lines: [l1, l2, l3, l4, l5, l6, l7]
chunk_size=4, chunk_overlap=1 → step=3

Chunk 1: l1\nl2\nl3\nl4
Chunk 2: l4\nl5\nl6\nl7
```

- `chunk_size`: Number of lines per chunk (default `10`)
- `chunk_overlap`: Overlapping lines between adjacent chunks (default `2`) to preserve semantic continuity

### Incremental Embedding

`.manifest.json` records each file's SHA256 hash. During scanning, only newly added or modified files are re-embedded; unchanged files are skipped.

Modified files finish reading and embedding first, then write new chunks; only after that succeeds are old chunks for that source removed and the hash updated. If hashing or body reading encounters a transient I/O or encoding error, the old index and old hash are preserved and scanning continues with other files; if embedding or writing new chunks fails, the old index is likewise retained for retry on the next run. Files deleted before a scan—or confirmed missing during hash/body reading after being listed—have their index entries and manifest records removed; emptying a file removes old index entries and records the new hash. Index writes and cleanups execute serially, and cancellation waits for already-initiated disk operations to finish.

### Platform / Dispatch Queue

Both embedding and rerank requests are sent serially through built-in queues, paced by their respective `queue_interval_seconds`; both `embedding` and `rerank` default to `0.0`, where any non-positive value dispatches requests immediately upon arrival. Multi-line texts are grouped by `embed_batch_size`, with one API call per batch.

When a caller cancels a request that is still queued, the queue skips it upon dequeue without calling the model or consuming a dispatch interval; requests already sent to the model are outside this queue cancellation rule.

```
texts → split_lines → [batch 1, batch 2, ...] → Queue → API (paced dispatch)
```

### Two-Stage Retrieval (Optional Reranking)

Semantic retrieval supports two stages:

1. Vector recall: Recalls `top_k` candidates by similarity first
2. Reranking: If enabled, runs rerank on recalled results and finally returns `rerank_top_k` items

Conditions to enable reranking:

- `knowledge.enable_rerank = true` or tool parameter `enable_rerank=true`
- `models.rerank` is fully configured
- `rerank_top_k < semantic recall count`

If your rerank model requires an instruction prefix (such as `Instruct: ...\nQuery: `), configure `models.rerank.query_instruction` and the system will automatically prepend it to `query` on rerank requests.

### Unified OpenAI Request Layer & Token Accounting

Both embedding and reranking in knowledge base retrieval go through the unified OpenAI request layer (OpenAI SDK):

- Embedding: `/v1/embeddings`
- Reranking: `/v1/rerank`

Benefits:

- Shared connection pooling, `base_url` compatibility handling, and error handling logic
- Easier extension of future retrieval capabilities
- Unified token usage tracking for `/stats` reporting

New call types appear in `/stats`:

- `embedding`
- `rerank`

> If an upstream response lacks a `usage` field, the system falls back to local estimation to keep statistics continuous and usable.

### Vector Storage

Uses ChromaDB's cosine distance metric. The first 16 characters of each line's SHA256 hash serve as the ID, automatically deduplicating identical content (`upsert`).

## Embedding Model Adaptation

Different embedding models require different input formats—mainly **whether an instruction prefix must be prepended on the query side**.

### `query_instruction` and `document_instruction`

Some models (such as Qwen3-Embedding, E5, BGE, and Instructor series) are trained with instruction-conditioned contrastive learning, where the Query and Document vector spaces are optimized separately. For these models, corresponding instructions must be prepended to the text, or retrieval quality drops significantly.

| Config Key | When Applied | Description |
|------------|--------------|-------------|
| `query_instruction` | During semantic search, prepended to query text | Only needed on Query side for Qwen3, BGE, etc. |
| `document_instruction` | During document embedding, prepended to each line | E5 series also requires a Document-side prefix |

Both default to empty (no prefix prepended when left blank).

### Model Configuration Examples

**OpenAI `text-embedding-3-*` / `ada-002`** (no instruction needed)

```toml
[models.embedding]
api_url = "https://api.openai.com/v1"
api_key = "sk-xxx"
model_name = "text-embedding-3-small"
dimensions = 512   # Supported by text-embedding-3-*; ada-002 does not support this parameter
```

**Qwen3-Embedding** (requires instruction, format: `Instruct: {task_description}\nQuery: `)

```toml
[models.embedding]
api_url = "http://localhost:8000/v1"   # Local deployment URL
api_key = "EMPTY"
model_name = "Qwen/Qwen3-Embedding"
query_instruction = "Instruct: 为这个搜索查询检索相关文档\nQuery: "
```

For code retrieval scenarios, switch to:

```toml
query_instruction = "Instruct: 为这个搜索查询检索相关代码片段\nQuery: "
```

**BGE Series** (e.g., `BAAI/bge-large-zh-v1.5`)

```toml
[models.embedding]
model_name = "BAAI/bge-large-zh-v1.5"
query_instruction = "为这个句子生成表示以用于检索相关文章："
```

**E5 Series** (e.g., `intfloat/multilingual-e5-large`, requires prefixes on both Query and Document)

```toml
[models.embedding]
model_name = "intfloat/multilingual-e5-large"
query_instruction = "query: "
document_instruction = "passage: "
```

> Refer to each model's official documentation for exact instruction strings. When unsure, leave them blank first and tune based on observed retrieval quality.

## Rerank Model Adaptation

Rerank models use the OpenAI-compatible `/v1/rerank` endpoint with core inputs:

- `query`: Query text
- `documents`: List of candidate documents to rerank
- `top_n`: Number of items to return

### `query_instruction` Notes

Some rerank models require prepending a task instruction to the Query, configurable via `models.rerank.query_instruction`. This prefix applies only to the **rerank stage** and does not affect embedding inputs during vector recall.

### Configuration Examples

**No instruction prefix required**

```toml
[models.rerank]
api_url = "https://api.openai.com/v1"
api_key = "sk-xxx"
model_name = "text-rerank-001"
query_instruction = ""
```

**Instruction prefix required (example)**

```toml
[models.rerank]
api_url = "http://localhost:8000/v1"
api_key = "EMPTY"
model_name = "my-rerank-model"
query_instruction = "Instruct: 为这个搜索查询重排候选文档\nQuery: "
```

> Refer to the specific model's documentation for the exact instruction template.

## Manually Triggering Embedding

If automatic scanning is disabled, you can trigger a full scan by restarting the bot, or temporarily set `auto_scan` + `auto_embed` to `true` and hot-reload the configuration.

## Notes

- Supports common plain-text formats (such as `.txt/.md/.markdown/.html/.htm/.rst/.csv/.tsv/.json/.yaml/.yml/.xml/.log/.ini/.cfg/.conf`)
- Text files should use UTF-8 encoding
- When `chroma/` grows large, you can delete it manually and re-embed (triggers a full rebuild)
- Embedding models must be compatible with the OpenAI `/v1/embeddings` API
- Rerank models must be compatible with the OpenAI `/v1/rerank` API
- Check whether your rerank model requires a `query_instruction` prefix to avoid degraded relevance
