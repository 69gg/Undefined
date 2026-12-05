<p align="center">
  <a href="memes.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="切换为简体中文" /></a>
  <br/>
  <sub><b>English</b> · <a href="memes.zh-CN.md">简体中文</a></sub>
</p>

# Global Meme Library (Memes)

Since version 3.3.0, the Undefined platform includes a built-in **Global Meme Library**. It automatically captures images from chats, judges and analyzes them via multimodal models, and archives them as vectors—giving the AI the ability to send fitting memes effortlessly in subsequent conversations.

## How It Works & Two-Stage Processing Pipeline

At its core is a non-blocking, asynchronous multimodal processing pipeline (`MemeWorker`):

1. **Automatic Extraction & Deduplication**:
   When an image message arrives, the system automatically places it into a deduplication queue in the background and checks via content hash whether the image is already stored.

2. **Stage 1 - Classification (Judge)**:
   Submits the image to a vision model (using the `judge_meme_image.txt` prompt) to evaluate its nature. If the image is just an ordinary selfie, a system screenshot, or something that cannot convey a meme, the pipeline stops here.
   For animated GIFs, the system can extract and reassemble frames according to configuration (grid stitching or multiple individual frames) to provide more coherent visual context. If transient network or API errors occur during this interaction, the pipeline automatically retries to ensure high availability.

3. **Stage 2 - Semantic Description (Describe)**:
   For images judged to be memes, the model further extracts (via the `describe_meme_image.txt` prompt):
   - Key visual elements and composition of the image.
   - Metaphors, emotions, and suitable reply contexts.
   - High-quality search tags (`Tags`).
   This stage is also protected by automatic retry logic to ensure long-running analysis and descriptions are reliably persisted.

4. **Vectorization & Persistence**:
   Extracted structured text and tags are saved to SQLite (`MemeStore`) and embedded into ChromaDB (`MemeVectorStore`). Original images and generated previews (such as extracted GIF frames) are persisted in the data directory.

On startup and at each poll, the job queue recovers leftover `processing` jobs older than 300 seconds. When restarting quickly after an abnormal exit, jobs that have not yet expired will expire and recover in later polls; tasks currently being executed by the active worker are always excluded so long-running analyses are never double-scheduled. Graceful shutdown waits for in-flight tasks to finish.

## How Does the AI Use Memes?

Once stored and indexed, the AI Agent uses memes through the built-in `memes.*` toolset:
- **`memes.search_memes`**: Supports keyword search (based on SQLite), semantic search (based on ChromaDB vector similarity), and hybrid search (`hybrid`). This allows the AI to quickly find the most fitting static image or GIF for the current conversation context.
- **Sending Mechanism**: Uses unified image `uid` indexing. In addition to `memes.send_meme_by_uid` for one-step sending, the AI can output `<attachment uid="..."/>` unified resource tags for mixed text-and-image messages. Images sent by users also use this format in the AI context, while legacy `<pic>` / `[图片 uid=...]` syntaxes are kept only for backward compatibility.
- **Delivery Results & Statistics**: Once the sender confirms delivery, failures when updating usage counts or vector indexes are only logged while the tool still returns sent, avoiding duplicate deliveries caused by telemetry faults. Usage statistics share the content lock with edit, disable, and delete operations; index writes preserve the current description and enabled state, and old sends do not accumulate onto re-ingested records with the same UID. Search results respect the current SQLite enabled status—even if the vector index has not updated yet, disabled entries are never returned.
- **Reply Ordering**: Only when the current turn is explicitly a meme-only / reaction-image-only reply should the AI search for and send a meme first. Whenever a turn requires text follow-up, explanation, Q&A, task progress, or action confirmation, the necessary text must be sent first; in casual chat, banter, agreement, riffing on jokes, expressing emotion, or short replies after being poked or `@`-mentioned, the AI is encouraged to follow up in a subsequent turn with a standalone meme after the text is sent successfully. Serious Q&A, code debugging, long task execution, privacy/safety refusals, or follow-up questions due to missing info default to not appending memes to avoid disrupting communication.

## Directory Structure & Configuration

All persistent files reside under `data/memes/` by default:
- `blobs/`: Original meme image files.
- `previews/`: Meme preview image files.
- `memes.sqlite3`: Metadata and tag database.
- `chromadb/`: Vector knowledge store.
- `queues/`: Asynchronous job queue cache.

Enable, disable, and tune this feature in the `[memes]` section of `config.toml`:
```toml
[memes]
enabled = true                  # Whether to enable
query_default_mode = "hybrid"   # Default search strategy: keyword / semantic / hybrid
gif_analysis_mode = "grid"      # Multi-frame GIF analysis mode: grid (stitched grid), multi (separate frames), first_frame (first frame only)
gif_analysis_frames = 6         # Number of frames extracted from GIFs
```
See [Configuration Guide](configuration.md#427-memes-meme-library) for more details.

## Management API Integration

Beyond automatic capture in chat, you can perform CRUD operations on library memes via the WebUI or by calling the Management API / Runtime API directly.
Supported actions include listing paginated memes, deleting, triggering `reanalyze` (re-judging and re-describing), and `reindex` (forcing vector cache rebuild).

Entries can still be edited or deleted while reanalysis is running. When the model returns, edit revisions and record identities are verified, and stale results—including deletion judgments from old jobs—are discarded; they will not overwrite manual edits, resurrect deleted entries, or affect newly re-ingested records with the same UID. Usage counts accumulate independently and analysis retains the latest count; temporary multi-frame GIF files are cleaned up per analysis job. Once final record and index writes start, cancellation waits for that write pass to wrap up.

Editing, disabling, or deleting invalidates the global UID attachment cache. Resolver threads currently reading an old record re-check the invalidation generation and re-read current state, preventing pre-disable records from being re-cached.

Capacity cleanup reuses the same content lock and revision checks as manual deletion; entries pinned or edited after candidates were listed are skipped, and multiple cleanup tasks check current capacity serially. Deletion cleans up vectors, original blobs, previews, and temporary GIF frames before removing the SQLite record. If index or file deletion fails, metadata is kept and continues counting toward capacity so deletion can be retried after recovery; previously cleaned files are allowed to be deleted again.

This is not an atomic deletion across SQLite, the vector store, and the filesystem: on failure, vectors or some files may already have been removed, semantic search may temporarily miss the entry, and the management record remains for retries. The API reports the failure and does not claim completion; do not delete that metadata prematurely, or subsequent retries by UID will lose the entry point for cleaning up remaining resources.

* For complete Management API endpoints, see [Management API — Runtime Proxy](management-api.md#6-runtime-proxy); for direct Runtime API endpoints, see [Runtime API — Meme Library](openapi.md#meme-library).
