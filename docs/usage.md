<p align="center">
  <a href="usage.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="" /></a>
</p>

# Usage and Features

This document provides a systematic overview of Undefined's feature modules. Once you complete the [deployment configuration](deployment.md) and successfully establish a connection to QQ, you can use all of the capabilities below via natural language or structured commands.

---

## Table of Contents

1. [Basic Interaction](#1-basic-interaction)
2. [Cognitive Memory System](#2-cognitive-memory-system)
3. [Built-in Agents](#3-built-in-agents)
4. [Toolsets and Tools Overview](#4-toolsets-and-tools-overview)
5. [Automation and Scheduling](#5-automation-and-scheduling)
6. [FAQ Knowledge Base Management](#6-faq-knowledge-base-management)
7. [Built-in Slash Commands Reference](#7-built-in-slash-commands-reference)
8. [Multi-Model Pool (Private Chat Model Switching)](#8-multi-model-pool-private-chat-model-switching)
9. [WebUI and Cross-Platform Management](#9-webui-and-cross-platform-management)

---

## 1. Basic Interaction

### Private Chat
In a private chat session, you can send any message directly to the Bot without adding any prefix or formatting requirements. The system automatically maintains the full context of the current conversation.

### Group Chat
In group chats, the Bot responds by default only to messages triggered in the following ways:
- **@Mention**: `@Bot` in the message followed by your instruction or request.
- **Command Prefix**: Using the prefix configured in `config.toml` (if any).

> **Queue Priority**: Underneath, the system uses a four-tier message queue scheduling model, ordered from highest to lowest priority: Superadmin > Private Chat > @Mention > Regular Group Chat. Under high group-chat concurrency, administrative requests and direct mentions are prioritized.

> **Group Chat Recipient Detection**: When `process_every_message = true`, regular group messages may also enter the AI queue, but "entering the queue" does not mean "asking the Bot to reply". Every current group message carries a system-generated `bot_trigger` (`mention` / `poke` / `none`); the AI must first combine this marker, @/reply relationships, explicit vocatives, and the immediately surrounding conversation to judge whether the message is genuinely directed at Undefined. Mere occurrences of "you/y'all", question marks, imperative tone, generic mentions of AI/bot, technical topics, or administrator status are not trigger evidence; when the message is clearly addressed to other group members or remains uncertain, the AI simply ends the turn without sending messages or invoking business tools.

> **Context and Participation Frequency**: The default prompt instructs the model to first read through the provided recent history and the entire current batch in chronological order—confirming the addressee, topic and references, subsequent corrections, and whether the issue has already been resolved—before deciding whether to reply. Temporal adjacency, the same sender, topic similarity, or prior Bot participation cannot alone prove that the current message is still directed at the Bot. Ordinary technical discussions and sharing of results/links/errors stay silent by default; when not directly addressed, the Bot may reply at an extremely low frequency—at most once—only to unresolved technical or project inquiries clearly directed at the whole group where it can provide directly relevant, substantive help. Once the conversation turns to someone else, a sufficient answer already exists, or the exchange has concluded, it will not follow up, chime in, or summarize; participating once does not extend permission to participate later. Private chats, @mentions, pokes, explicit vocatives, and follow-ups directly continuing specific content from the Bot are still evaluated and answered normally. This is a model prompt constraint; actual behavior should still be verified against model output.

> **Same-Sender Short-Window Message Batching**: Enabled by default. Multiple consecutive messages sent by the same sender within 5 seconds (configurable) are merged into a single AI invocation, allowing the AI to inspect all message blocks at once and distinguish "independent requests / corrections / additions / interruptions", avoiding duplicate triggers and conflicting replies. For example, if you send "draw me a cat" and quickly follow up with "make it a dog", the Bot will respond only to the final intent; multiple independent requests will each be answered by the AI. See [docs/configuration.md §4.10.2](configuration.md#4102-message_batcher-same-sender-short-window-message-batching) and [docs/message-batching.md](message-batching.md) for configuration details.

> **Reply Information Selection**: The default prompt guides the Bot to treat what the user has just said, confirmed, or demonstrated understanding of in follow-ups as shared background, prioritizing answers to new questions and reducing repetitive explanations. It will not assume the user understands something solely based on their identity or terminology; when the user asks for an explanation, recap, summary, complete steps, or when a correction is needed to ensure correct operation, the necessary details are still provided. Emotional responses and banter in casual chat are unaffected, and existing reply trigger rules remain unchanged.

> **Casual Replies and Memory**: Background memory is used for understanding and keeping the conversation natural. For casual reactions like "You still remember that?" or "How did you know?", the default behavior is to briefly give a grounded reason without proactively explaining internal categories like "profiles" or storage/retrieval pipelines, nor adding unasked caveats, correction promises, or self-justifications. When explicitly asked about implementation, sources, update conditions, or privacy, it still answers those questions truthfully; the same principle applies to other casual chat topics.

> **Tone and Formatting**: By default, replies use short, natural, conversational phrasing, stopping once the point is clear and minimizing long analyses, preambles, or repetitive summaries. Multiple independent points are preferentially sent as separate messages, while closely related ideas stay together to avoid fragmented message spam. Daily QQ messages avoid blank lines where possible, using at most a single line break when needed; short casual sentences default to spaces instead of commas for pauses, and short answers omit trailing periods, while question marks, exclamation marks, and disambiguating punctuation are used as normal. Formal long-form writing, complete step-by-step instructions, code, data, links, and quotes retain necessary punctuation without rewriting original text or structured formats; WebUI/WeChat Markdown preserves necessary paragraphs and blank lines, and user-specified length, style, and format take precedence. These preferences are jointly guided by both main system prompts and per-turn reminders, though actual output still depends on the model in use.

---

## 2. Cognitive Memory System

Undefined is equipped with a ChromaDB vector-database-backed background cognitive system that enables long-term cross-session context tracking without manual entry.

| Capability | Description |
|---|---|
| **Chat Profile** | Organizes identity, preferences, and style in the background from reliable, stable information in conversations; memes, copy-pastes, and unconfirmed second-hand remarks are not treated as factual personal info, and profiles are not forced when reliable information is absent. Profile files have four sections (metadata / evaluation / body / sharp roast); the sharp roast should be biting, accurate, and concise. `/profile` renders as an image by default, placing the sharp roast right after the evaluation and before the body |
| **Historical Event Retrieval** | Vector semantic retrieval supporting filtering by user, group, and time range, with time-decay weighted ranking |
| **Group Chat Macro Summary** | Semantically recalls and integrates historical messages to quickly distill key points from high-volume chats |

Factual judgment is performed by the model according to prompts and cannot guarantee catching every joke or misleading statement; earnest self-descriptions and explicit corrections from the user themselves are still accepted. If later conversations clearly reveal a misrecorded detail in an old profile, related entries and derived evaluations should be cleaned up during merging, though existing data is not automatically batch-purged. See [Distinguishing Facts from Jokes](cognitive-memory.md#distinguishing-facts-from-jokes).

**Examples:**
> *"Recall what we discussed about the project plan last week."*
> *"Summarize the main topics discussed in this group over the past three days."*

---

## 3. Built-in Agents

Agents are highly autonomous task processors driven by independent LLMs. When the main AI recognizes that a task exceeds its direct capabilities, it automatically delegates the task to the appropriate specialized Agent, which recursively invokes sub-tools to complete the work and report back.

### `web_agent` — Web Information Retrieval Assistant

Handles web search and webpage content scraping to obtain real-time, up-to-date information from the internet.

**Sub-tools**: `ai_search` (web-search model), `deepseek_search` (DeepSeek web & image search with automatic image attachment UID registration), `firecrawl_search` (Firecrawl search), `web_search` (SearXNG search with `time_range`/`categories` filters and structured output), `crawl_webpage` (webpage content extraction with automatic routing and fallback between DeepSeek Fetch and crawl4ai when DeepSeek Fetch is enabled)

When `ai_search` is enabled, the tool injects search constraints when invoking the web-search model configured in `[models.search]`: use the server-provided current time as reference, invoke search capabilities first, cross-reference with multiple search queries or multiple search tools, prohibit fabrication, and cite sources in the output. With a single `[search.deepseek].api_key`, you can independently toggle `deepseek_search_enabled` and `deepseek_fetch_enabled` and configure priorities via `[search].priority` and `[search].fetch_priority`.

Search tool priority is configured by `[search].priority` and injected into the `web_agent` prompt; disabled search tools are hidden from the tool list. `firecrawl_search` supports a Firecrawl API Key and falls back to keyless search when no key is configured.

**Examples:**
> *"Search for the latest DeepSeek updates from the past three days and generate a summary."*
> *"Crawl the main content of this webpage and organize it into structured notes."*

---

### `file_analysis_agent` — File Analysis Assistant

Supports parsing and analyzing code, PDF, Word, Excel, and other file formats. Users can send files directly or provide an attachment UID, URL, arXiv ID/URL, Bilibili BV/AV/URL, Douyin link/`aweme_id`, or JM comic ID/link.

**Sub-tools**: `download_file`, `extract_pdf`, `describe_pdf_page`, `extract_docx`, `extract_xlsx`, `analyze_code`, `analyze_multimodal`

**Examples:**
> *"Analyze this PDF document and extract the core data from Chapter 3."*
> *"Look at the charts on pages 3–5 of arXiv:2501.01234 and explain the experimental conclusions."*
> *"Analyze what this BV1xx411c7mD video mainly talks about."*
> *"Check this Python code and find potential performance bottlenecks."*

---

### `info_agent` — Information Query Assistant

Integrates multiple public information query capabilities covering weather, trending searches, domain WHOIS, Bilibili, academic papers, and JM comics.

**Sub-tools**: `weather_query`, `*hot` (trending lists), `whois` (domain lookup), `bilibili_search`, `bilibili_user_info`, `arxiv_search`, `jm_search` (JM comic search)

**Examples:**
> *"What is the weather like in Beijing tomorrow?"*
> *"Check today's top 10 Weibo hot searches."*
> *"Search arXiv for the latest papers on Chain-of-Thought."*
> *"Check the recent uploads of Bilibili creator xxx."*
> *"Search for doujinshi by author mana."*
> *"Check this week's top 10 JM comic rankings."*

---

### `entertainment_agent` — Entertainment Assistant

Provides leisure and entertainment features such as horoscopes, novels, random images, and random videos.

**Sub-tools**: `horoscope`, `novel_search`, `ai_draw_one` (AI image generation), `video_random_recommend` (random video recommendations)

**Examples:**
> *"Check today's horoscope for Scorpio."*
> *"Recommend a few fun random videos."*
> *"Draw a cyberpunk-style night cityscape for me."*

---

### `code_delivery_agent` — Code Analysis and Delivery Assistant

Supports sandboxed code generation, local execution verification, and automatic packaging. Once tests pass, the code deliverables are automatically packaged as a `.zip` file and sent to the user via QQ.
Suitable for tasks requiring creating, modifying, running/verifying, or packaging and delivering code; for read-only inspection of Undefined / NagaAgent repository source code, prefer the corresponding code inspection Agents.

**Example:**
> *"Write a Python HTTP speed-test script listening on port 8080, verify it runs properly, and send the whole project zipped to this group."*

---

### `naga_code_analysis_agent` — NagaAgent Code Analysis Assistant

Dedicated to in-depth analysis of the NagaAgent framework's source code structure.
Used exclusively for implementation, configuration, deployment, build, and troubleshooting questions about NagaAgent itself; does not handle Undefined's own source code, user-uploaded files, or code delivery tasks.

**Sub-tools**: `read_file`, `list_directory`, `glob`, `search_file_content`, `read_naga_intro`

---

### `undefined_self_code_agent` — Undefined Self-Code Inspection Assistant

Read-only inspection of Undefined's current repository source code, tests, docs, resources, scripts, configuration examples, and app implementations. Access is restricted to `src/`, `scripts/`, `tests/`, `res/`, `docs/`, `apps/`, and root-level `README.md`, `CHANGELOG.md`, `ARCHITECTURE.md`, `config.toml.example`.
`code/NagaAgent/` is the NagaAgent submodule and is outside Undefined's self-code inspection scope; NagaAgent technical questions should be routed to `naga_code_analysis_agent`.

**Sub-tools**: `read_file`, `list_directory`, `glob`, `search_file_content`

---

## 4. Toolsets and Tools Overview

In addition to on-demand invocation through Agents, all of the following tools can be triggered directly in conversation using natural language.

### On-Demand Tool Directory (Tool Search)

When there are many tools, you can enable on-demand tool loading for the main AI via `skills.tool_search_enabled = true` (i.e., `tool_search_enabled` under `[skills]`). Once enabled, the model receives full schemas on the first turn only for basic tools such as `send_message` and `end`, plus `tool_search`, while remaining capabilities appear only as a name directory. The model searches and loads target tools when needed and invokes them on the next turn; users still only need to describe their request in natural language without manually writing search queries.

This mechanism only reduces the schemas sent to the main model—it does not unload local tools, bypass session permissions, or alter sub-Agent toolsets. For detailed configuration, query rules, and compatibility boundaries, see [Tool Search On-Demand Tool Loading](tool-search.md).

If the call easter-egg mode is `tools`, `clean`, or `all`, both the virtual `tool_search` and the subsequently executed target tool will each send a call notification; `none` and `agent` modes do not send notifications for `tool_search`.

When the model invokes the same tool multiple times in parallel within the same turn, easter-egg notifications are automatically merged with a count (e.g., `web_agent：crawl_webpage，我调用你了，我要调用你了！ x4`) to prevent duplicate message spam. Different tools and subsequent model turns still notify separately.

### Rendering (`render.*`)

| Tool | Description |
|---|---|
| `render.render_markdown` | Renders Markdown text (including tables, code blocks, headings, etc.) into a standard image or a single long image |
| `render.render_latex` | Renders common LaTeX math formulas into an image or PDF via local `matplotlib.mathtext`; makes no external network calls, so complex TeX environments may not be supported |
| `render.render_html` | Renders full HTML with inline CSS/scripts into a standard image or a single long image; browser context is completely offline and loads no external resources |

Supports two image delivery modes: `embed` (embedded in reply) and `send` (sent directly).

Both HTML and Markdown tools support an explicit long-image layout:

- `layout=default`: Keeps the original page and centered wide layout; does not accept `width` / `padding`.
- `layout=long`: Outputs a single PNG whose height stretches with content, removing outer horizontal margins. `width` specifies the maximum pixel width of the image, and `padding` specifies inner padding. If the page layout is narrower, it shrinks to `content width + 2 × padding` (minimum `320px`); pages with a fixed `body` width and default automatic `html` width can also shrink, while full-viewport responsive pages keep their full width.
- When width and padding are unspecified, they default to `900px` and `28px`, adjustable under `[render]`. Full-bleed HTML designs can explicitly pass `padding=0`.

**Examples:**
> *"Render this math formula into an image and send it to me: $E=mc^2$"*
> *"Render the Markdown table below as an image."*
> *"Render this Markdown as a 900px-wide single long image with no side margins."*
> *"Render this complete HTML as a long image, 1080px wide with 0 padding."*

---

### Memes (`memes.*`)

| Tool | Description |
|---|---|
| `memes.search_memes` | Supports three search modes: `keyword` (exact keyword match), `semantic` (semantic association search), and `hybrid` (hybrid mode) |
| `memes.send_meme_by_uid` | Sends the original meme image as a standalone message using its unified image UID |

They are typically used together: `search_memes` locates the target meme's UID, and `send_meme_by_uid` sends the original image separately.

**Example:**
> *"Send a fitting meme based on the current group chat vibe."*

---

### Message Operations (`messages.*`)

| Tool | Description |
|---|---|
| `messages.send_message` | Sends a message to the current conversation |
| `messages.send_private_message` | Sends a private message to a specified user |
| `messages.send_voice` | Explicitly sends an audio attachment UID in the current session as a QQ/WeChat voice message; regular attachments are still sent as files |
| `messages.get_recent_messages` | Retrieves the most recent N historical messages |
| `messages.get_messages_by_time` | Searches historical messages within a time range |
| `messages.react_message_emoji` | Adds an emoji reaction to a specified message |
| `messages.send_poke` | Sends a poke |
| `messages.send_text_file` | Generates a file from text content and sends it |
| `messages.send_url_file` | Downloads a file from a specified URL and sends it |
| `messages.send_group_sign` | Performs a group check-in |
| `messages.get_forward_msg` | Reads merged-forward contents layer by layer; supports `<forward uid="forward_xxx"/>` and legacy forward IDs, preferring local snapshots recursively saved on receipt and falling back to OneBot when missing, with `offset`/`limit` pagination |

---

### Group Information Queries (`group.*`)

| Tool | Description |
|---|---|
| `group.get_member_list` | Retrieves the group member list |
| `group.get_member_info` | Queries detailed information for a specified member |
| `group.find_member` | Searches group members by nickname/remark |
| `group.get_member_title` | Retrieves a member's group title |
| `group.get_honor_info` | Queries group honors (Dragon King, Chatterbox, etc.) |
| `group.get_files` | Retrieves the group file list |

Analytical capabilities such as group chat statistics, rankings, activity levels, and risk detection are consolidated under `group_analysis.*`.

**Examples:**
> *"Help me find which members in this group haven't spoken in the past 30 days."*
> *"List the top 10 most active speakers in this group recently."*

---

### Group Deep Analysis (`group_analysis.*`)

| Tool | Description |
|---|---|
| `group_analysis.member_structure` | Summarizes member structure facts such as role distribution, level overview, join-time coverage, and last-spoken tiers |
| `group_analysis.message_mix` | Summarizes message type distribution, active hours, active weekdays, time coverage, and recent message samples |
| `group_analysis.member_activity` | Distinguishes rankings by most recent speech, message count in the history window, and hybrid metrics (`member_list` / `history` / `hybrid`) |
| `group_analysis.rank_members` | Ranks group members across multiple dimensions |
| `group_analysis.filter_members` | Filters group members by role, level, join time, active time, and other criteria |
| `group_analysis.inactive_risk` | Detects activity risks such as long-term lurkers or silent new members |
| `group_analysis.activity_trend` | Analyzes trends in group activity over time |
| `group_analysis.level_distribution` | Computes group member level distribution |
| `group_analysis.member_messages` | Performs deep analysis of a specified member's message count, type distribution, and active hours |
| `group_analysis.join_statistics` | Computes member join trends and retention statistics |
| `group_analysis.new_member_activity` | Analyzes post-join activity changes for new members |

In `member_activity`, "most recently active" does not mean "most messages sent": `source=member_list` sorts only by the member list's last-sent timestamp; to find who spoke the most within a window, use `source=history`, which ranks by message count retrieved in that window with timestamps taken from those window messages; the default `source=hybrid` combines window message counts, active days, and member-list last-sent time into a score. Last-sent time does not indicate current online status; missing or zero values are marked as "unknown" rather than "never spoke" or lurking. Historical messages may be incomplete due to fetch limits or API availability, so retrieving no messages does not prove nobody spoke during the entire window. For full metric definitions, see [group_analysis Toolset Documentation](../src/Undefined/skills/toolsets/group_analysis/README.md).

History statistics only use messages with valid timestamps; missing, invalid, or out-of-range timestamps are skipped rather than substituted with the current time and counted toward message counts, active days, or rankings.

**Examples:**
> *"Analyze how active this group has been overall recently."*
> *"Are there any members at high risk of lurking? Also check how new members are joining."*

---

### Cognitive Memory Queries (`cognitive.*`)

| Tool | Description |
|---|---|
| `cognitive.search_events` | Semantically searches historical memory events by keyword, supporting filters by user, group, and time range |
| `cognitive.get_profile` | Retrieves the cognitive profile for a specified user |
| `cognitive.search_profiles` | Semantically searches profiles across users |

---

### Slash Command Queries (`commands.*`)

The main AI system prompt injects a summary of slash commands available to **the current message sender** (not the full catalog). When you need to inspect all commands or details for a specific one, use the tools below; matching uses plain-text substring matching without RAG.

| Tool | Description |
|---|---|
| `commands.search` | Searches slash commands by name, alias, description, usage, or documentation; searches all commands by default, or accepts `group_id` / `user_id` to filter from that user's perspective in that group or private chat |
| `commands.get` | Retrieves a single command's permissions, rate limits, usage, and README; when perspective parameters are provided, also indicates whether it is usable in that context |

Mention permission requirements when introducing commands. The AI should only explain commands and must never send slash commands on behalf of the user. See [Command System and Slash Commands](slash-commands.md).

---

### Pinned Memos (`memory.*`)

Used to manage the AI's self-constraints and high-priority to-dos. These memos are injected into the context on every turn (up to 500 entries) as a more stable background reference than cognitive memory, but they always rank below the current input batch and current session metadata. Memo contents cannot independently trigger tasks, tool calls, or message sending, nor can they override targets, recipients, addresses, or parameters specified in the current message.

Even across long tasks involving searches, Agents, and multiple rounds of tool calls, every action re-anchors on the current input batch as the source of truth. Even if memos, cognitive memory, or historical results are written as rules, commands, defaults, or successful precedents, they cannot override the current turn's intent or arbitrarily rewrite operation parameters. A user's own stated preferences and relevant factual background that apply to the current session and do not conflict with the current input may serve as read-only reference without needing to be restated every turn; do not use them to proactively bring up others' information or leak cross-session privacy. When explicitly continuing a specific project/task or reusing its historical plan/parameters—and the target task and referenced parameters can be uniquely identified and all required parameters are complete when combined with the current input—there is no need to re-specify each item; use only content within the explicit reference scope, prioritizing current updates and clarifying any missing or ambiguous items first. Background references themselves do not constitute operational authorization, and restrictions on cross-session targets, privacy, and canceling/redoing in-progress tasks remain unchanged.

| Tool | Description |
|---|---|
| `memory.add` | Adds a pinned memo (e.g., "User requested replies in English going forward") |
| `memory.update` | Updates the content of a specified memo |
| `memory.delete` | Deletes a specified memo |
| `memory.list` | Lists all current pinned memos |
| `memory.query_archive` | Queries archived historical memos |
| `memory.search_summaries` | Semantically searches historical memos |

> **Note**: Long-term user facts such as preferences and identity should be saved into **Cognitive Memory** (`cognitive.*`) via conversation, not here. Pinned memos are dedicated to the AI's own behavioral constraints and short-term high-priority to-dos; if they conflict with the current input, the current input takes precedence. When the current message does not specify a cross-session target, never inherit other group/private chat addresses from memos or past tasks.

---

### Knowledge Base Retrieval (`knowledge_*`)

If administrators configure knowledge bases in `config.toml`, the AI can search their contents via the following tools:

| Tool | Description |
|---|---|
| `knowledge_semantic_search` | Vector-based semantic search (supports reranking and relevance filtering) |
| `knowledge_text_search` | Exact keyword-based text search |
| `knowledge_list` | Lists currently available knowledge bases |

---

### Contacts Lookup (`contacts.*`)

| Tool | Description |
|---|---|
| `contacts.query_friends` | Queries the Bot's friend list |
| `contacts.query_groups` | Queries the list of groups the Bot belongs to |

---

### Music (`music.*`)

Once an administrator deploys [lxmusic2api](https://github.com/69gg/lxmusic2api), configures custom music sources, and sets the API Key, the AI gains the following user-facing music capabilities; when `api_key` is left blank, the entire toolset is automatically hidden.

| Tool | Description |
|---|---|
| `music.search_songs` | Searches songs across platforms by keyword; returns compact candidates and an intra-task `track_ref` without downloading or sending |
| `music.search_playlists` | Searches playlists |
| `music.get_hot_search` | Retrieves hot searches for one or all platforms |
| `music.browse_playlists` | Retrieves playlist tags, lists, and details |
| `music.browse_rankings` | Retrieves ranking lists and details |
| `music.get_lyrics` | Retrieves lyrics, translations, word-by-word lyrics, and other upstream data |
| `music.get_cover` | Retrieves cover art, returning an image attachment by default or a URL |
| `music.get_comments` | Retrieves latest/top comments and comment replies |
| `music.find_song_matches` | Finds matching versions on other platforms |
| `music.get_audio` | Downloads or resolves audio and returns an attachment/direct URL; prepares content only without sending |

Search, playlist details, ranking details, and match results return only compact song metadata to the AI—including title, artist, album, duration, platform, available audio qualities, and a short `track_ref`. The full Track object is stored by the program within the current AI task; when calling lyrics, cover, comments, match, or audio tools, pass only the chosen candidate's `track_ref` instead of having the AI copy low-level fields such as `sourceData` or `picUrl`.

Sending a song is an explicit three-step flow: first use `music.search_songs` to obtain candidates, next pass the selected song's `track_ref` to `music.get_audio`, and finally invoke a messaging tool to deliver it. Neither of the first two tools sends content to the user on its own; search success, audio download success, or receiving an attachment UID does not mean the song has been sent.

`track_ref` is valid only within the current AI decision chain—it persists across multiple tool-call turns and `tool_search` within that chain, but does not carry over to the user's next message or across process restarts. When a reference becomes invalid, the tool asks to search again; this is the expected recovery behavior for lightweight references and does not indicate an `lxmusic2api` failure.

`music.get_audio` streams `/v1/tracks/stream` by default, registers an attachment for the current session, and returns `<attachment uid="..."/>` along with `uid`; audio size is bounded by `[attachments].remote_download_max_size_mb`. Empty audio streams on success responses are rejected rather than generating zero-byte attachments; file extensions are determined primarily by the response MIME type and the final quality reported by the server, preventing wrong extensions when quality fallback occurs. For ordinary audio files, call `messages.send_message` with the returned attachment tag verbatim inside `message`. Use `messages.send_voice(uid=<returned_uid>)` only when the user explicitly requests "send as a native voice message", and never send both copies. `delivery="url"` only resolves a direct link that may expire quickly and still must be sent to the user via `messages.send_message`.

Audio prepared by `music.get_audio` and sent by the AI saves an attachment description with `semantic_kind="music"`, including song title, artist/creator, album, duration, actual platform, actual quality, format, size, and any platform/quality fallback info. This description is written only to local history and automatically injected into subsequent AI context alongside historical attachments—it is never appended to user-visible messages. Attachment-only messages, mixed text-and-media messages, WebUI file delivery, and explicit native voice messages all reuse the original attachment record and retain the same semantic metadata; cross-session sends copy it to the target session scope. Newer `lxmusic2api` versions report the final platform and quality via `/tracks/stream` response headers; older servers or invalid headers still send normally, but the description explicitly marks the chosen platform, requested quality, and "final result not reported" so requested values are not mislabeled as actual outcomes.

`messages.send_message` can receive one or more regular attachment tags alone: in that case it dispatches the files directly and records history through file delivery without submitting an empty text message first. For mixed text and attachments, visible text is still sent first, followed by each attachment in order; tool results distinguish full success, partial success, and total failure.

A timeout returned by QQ/NapCat during `sendMsg` does not mean the message went undelivered: the server may have completed delivery and only timed out returning the receipt. Text, regular attachments, and native voice sent via `messages.send_voice` mark such responses as "delivery result unconfirmed", stop switching delivery methods, and do not prompt the AI to retry automatically; private chats halt immediately on this state instead of resending via a current group temporary chat or iterating over other shared groups. Duplicate deliveries to the same target with the same content within the same request are still blocked, and another attempt is only made if the user explicitly asks to resend in a subsequent message. For errors that definitively confirm non-delivery—such as unsupported message bodies or permission denials—the existing compatibility fallbacks remain in place. Background broadcasts using `mark_sent=false` internally still register deduplication keys, but do not count as a user-facing reply for the current turn.

This toolset intentionally omits low-level APIs for download jobs, queues, pausing, resuming, or deleting (for example, `music.download_jobs` and `music.create_download` are not registered). Managed download files on the upstream service are retained for at most 24 hours and cleaned up automatically; streamed audio entering Undefined follows this project's attachment cache cleanup policy. Before using this toolset, review the upstream repository's deployment, license, and custom music source instructions, and ensure usage complies with copyright requirements.

**Examples:**
> *"Search for Jay Chou's Nocturne and give me the lyrics and cover."*
> *"Check the NetEase Cloud Rising Chart, then send me the first song as a regular audio attachment."*

---

### Standalone Atomic Tools

| Tool | Description |
|---|---|
| `get_current_time` | Retrieves current system time, supporting Gregorian calendar, Lunar calendar, Almanac, and other output formats |
| `get_picture` | Fetches images of a specified category (over 10 categories such as anime, wallpaper, white stockings, black stockings, JK, today in history, etc.) |
| `qq_like` | Likes a specified QQ user's profile card (10 likes by default) |
| `python_interpreter` | Executes Python code inside an isolated **Docker container**, supporting on-demand third-party package installation and automatic sending of generated files (images, CSVs, etc.) after execution |
| `bilibili_video` | Sends a Bilibili video, returns a video attachment UID, or fetches video metadata only (supports BV IDs, AV IDs, and URLs) |
| `bilibili_opus` | Sends a Bilibili opus post as a merged forward, returns body image attachment UIDs, fetches opus metadata, or reads body text by character range / keyword (supports dynamic IDs, opus URLs, and `b23.tv` short links) |
| `douyin_video` | Sends a Douyin video, returns a video attachment UID, or fetches video metadata only (supports short links, long links, and `aweme_id`) |
| `arxiv_paper` | Sends an arXiv paper PDF, returns a PDF attachment UID, or fetches paper metadata only (supports arXiv IDs and links) |
| `jm_book` | Sends a JM comic as a merged forward plus a `.zip` of "one encrypted PDF per chapter", returns an unencrypted PDF attachment UID, or fetches comic metadata only (supports `JM350234`, bare numeric IDs, and JM links) |
| `fetch_image_uid` | Downloads an image from a specified URL and converts it into an internal system UID |
| `task_progress` | Sends staged progress notifications to the user for long-running tasks |
| `changelog_query` | Queries the system's built-in version changelog |

**Examples:**
> *"Download arXiv paper 2501.01234 and send it to this group."*
> *"Install matplotlib in Docker, plot a sine wave image, and send it to me."*
> *"Give QQ number 123456 10 profile likes."*

---

## 5. Automation and Scheduling

Automations turn "what to do when a condition is met" into a flowchart: once triggered by a message (keyword / @mention), poke, group join/leave, or scheduled time, the Bot walks the graph to execute tool calls, template processing, LLM generation, conditional branches, and loops, and can even take over the current turn's AI reply. You can create them directly with natural language:

> *"Every morning at 9:00, summarize yesterday's key group topics and post them to this group."*
> *"Whenever someone @s me and mentions 'check-in', reply with 'Check-in successful'."*
> *"Automatically send a welcome message when a new member joins the group."*

Legacy Crontab scheduled tasks are converted once at startup into the new format. See [Automations](automations.md) for full documentation on triggers, node types, and the variable system.

You can also view, create, and edit workflows in the canvas editor on the WebUI's "Automations" tab; WebUI accesses the Runtime API through the authenticated Management proxy without exposing the Runtime API key to the browser frontend.

Delivery targets use unified canonical addresses: `qq:<QQ_ID>` for QQ private chat, `group:<group_ID>` for group chat, and `wechat:<logical_QQ_ID>` for WeChat private chat. When asking the AI to create an automation inside a chat session, it inherits the current physical channel by default; time-based triggers use the target address saved on the task. Legacy `target_type + target_id` remains supported for backward compatibility.

### Two Authoring Styles

| Style | Best For | Contents |
|---|---|---|
| **Short Command** | Simple one-step tasks | Scene + @ condition + text match, followed by a single action (prompt / tool / Agent) |
| **Full Graph** | Multi-step workflows | `start` + multiple nodes and edges, supporting `if` / LLM branches / loops and variable passing |

### Task Management Tools

| Tool | Description |
|---|---|
| `automation.create` | Creates an automation from a short command or full graph |
| `automation.update` | `merge` / `patch_nodes` |
| `automation.delete` | Deletes an automation |
| `automation.list` / `automation.get` | Lists or retrieves automation details |
| `automation.set_enabled` | Enables or disables an automation |

---

## 6. FAQ Knowledge Base Management

The Bot supports maintaining a structured, group-specific FAQ knowledge base at runtime, which can be viewed, searched, and deleted using slash commands.

| Command | Alias | Permission | Description |
|---|---|---|---|
| `/faq [subcommand] [args]` | `/f` | Public (`del` requires Admin) | FAQ management: list/view/search/delete, with automatic subcommand inference |

---

## 7. Built-in Slash Commands Reference

All slash commands start with `/` and can be triggered directly in group or private chats. The table below is compiled from actual code configurations:

| Command | Aliases | Permission | Private Chat | Description |
|---|---|---|---|---|
| `/help [command] [-t]` | — | Public | ✅ | Displays command list or detailed help as an image by default; `-t` outputs plain text |
| `/profile [g] [-t\|-f\|-r] [QQ\|@user]` | `/me` `/p` | Public | ✅ | Views cognitive profile; renders as an image by default (YAML metadata, evaluation, sharp roast, body), `-f` for merged forward, `-t` for plain text; superadmins can specify others |
| `/summary [count\|time_range] [desc]` | `/sum` | Public | ✅ | Summarizes chat messages within the specified range |
| `/version` | `/v` | Public | ✅ | Shows the current version number and latest release change title |
| `/changelog [subcommand]` | `/cl` | Public | ✅ | Views version changelog (see details below) |
| `/copyright` | `/about` `/license` `/cprt` | Public | ✅ | Views copyright information and MIT license notice |
| `/stats [days] [--ai]` | — | Public | ✅ | Views Token usage statistics charts; append `--ai` to enable AI intelligent analysis report |
| `/faq [subcommand] [args]` | `/f` | Public | ❌ | FAQ management: list/view/search/delete, with automatic subcommand inference |
| `/feedback [subcommand] [content_or_ID]` | `/fb` | Public (`del` requires Superadmin) | ✅ | Feedback board: submit, view, and delete public feedback, with automatic subcommand inference |
| `/bugfix <QQ_ID> [start_end_time]` | — | Admin | ❌ | Generates an entertaining bug-fix report based on the target user's recent messages |
| `/admin [ls\|add\|del] [args]` | — | Admin / Superadmin | ✅ | Admin management: `ls` (list, Admin+), `add` (Superadmin only), `del` (Superadmin only); defaults to `ls` with no arguments |
| `/naga <bind\|unbind>` | — | Public | ✅ | Binds or unbinds an associated NagaAgent instance; `bind` is group-only, `unbind` requires Superadmin |

### `/changelog` Subcommands

```
/changelog                  # List the latest 8 versions (version + title)
/changelog list <count>     # List more versions, up to 20 entries
/changelog latest           # Show full change details for the latest version
/changelog show <version>   # Show full details for a specified version (with or without leading v)
/changelog <version>        # Equivalent to show
```

### `/stats` Notes

- Defaults to the past **7 days**; you can pass a day count parameter (allowed range: 1 to 365 days).
- By default, only statistical charts and numeric summaries are generated; AI analysis is **not triggered**.
- When `--ai` (or `-a`) is appended, the system waits for AI analysis first before rendering and delivering the charts; the wait timeout is dynamically calculated from queue and model retry settings, and any timeout notice is included in the delivered chart result.
- Statistics stream records within the target time range and skip archives whose filenames indicate they are outside the range; when private chat supports forward delivery, charts and summaries are sent together, falling back to a plain-text summary on failure.
- Raw calls are recorded in `data/token_usage.jsonl`: always containing total duration and token counts; streaming calls also include `ttft_seconds` / `tokens_per_second` when computable (see [Model API and Compatibility Layer](model-compatibility.md#sdks--api-modes)). `/stats` charts still focus on totals and duration summaries.
- Rate limit for regular users is once every 3600 seconds; admins and superadmins have no limit.

### `/feedback` Notes

```
/fb                           # View the latest 20 feedback entries
/fb Add a quiet night mode    # Submit feedback
/fb 20260509-1                # View full content of a specific feedback entry
/feedback del 20260509-1      # Delete feedback (Superadmin only)
```

- Feedback can be submitted in both group and private chats and is saved to `data/feedback/feedback.json`.
- Regular users can view public feedback content, without seeing audit fields such as submitter QQ, group ID, private chat user ID, or creation timestamp.
- Superadmins see complete audit details when viewing lists and entries.
- Lists are rendered as images by default, automatically falling back to plain text if rendering fails.

### Extending Custom Commands

The system supports hot-pluggable loading: creating the corresponding directory structure and saving the files takes effect immediately without restarting the service. For detailed development steps and parameter specifications, see [Command System and Slash Commands](slash-commands.md).

---

## 8. Multi-Model Pool (Private Chat Model Switching)

After globally enabling `[features] pool_enabled = true` in `config.toml`, the Bot supports flexible scheduling across multiple configured LLMs:

- **Automatic Rotation**: When `strategy = "round_robin"` or `"random"` is configured, private chat requests automatically switch among models in the pool according to the strategy.
- **Manual Selection**: In private chats, you can send commands like `"选 1"` or `"选 2"` to manually lock the model used for the session.

> Group chats always use the primary model and do not participate in multi-model pool scheduling.

For full configuration details and Agent model pool instructions, see [Multi-Model Pool](multi-model.md).

---

## 9. WebUI and Cross-Platform Management

Undefined provides a complete visual management console so you can dynamically manage the system without editing config files or restarting services:

- Switch underlying LLMs in real time (e.g., GPT-4o, Claude 3.5 Sonnet, etc.).
- Edit system prompts and persona panels online.
- Monitor and intervene in runtime task queues and memory states.
- View full Token consumption statistics and invocation logs.

WebUI is accessed via browser (default address `http://127.0.0.1:8787`, default password `changeme`; **you must change the default password under `[webui]` in `config.toml` on first launch**). To manage remotely from mobile or other devices, you can use the companion multi-platform console app; see [Cross-Platform Console App](app.md).

> **Auto-Start Bot**: WebUI supports configuring `[webui].autostart_bot = true` to automatically launch the Bot process on startup; see [WebUI Guide](webui-guide.md).

> **Release Update Notifications**: When `[webui].check_updates = true`, opening and logging into WebUI asynchronously checks the latest official GitHub Release; when a new version is detected, you can confirm pulling the corresponding tag and restarting. Even when disabled, you can still check manually on the Overview tab.

---

*For underlying design principles and API integration details of individual modules, please refer to the remaining technical documentation in this directory.*
