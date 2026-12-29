## v3.27.3 适度放宽群聊双评与主提示词的同话题追问判定

本版本针对 `bot_trigger="none"` 时无 `@` 但明显承接上下文的明确追问与任务指令易被误判静默的问题，分层调整群聊双评与主提示词的收件人闸门规则，不设机械时间间隔限制，仅依据话题连续性与对话流判定，同时保留强负向边界与纯提示词改动范围。

- 群聊双评提示词放宽（`res/prompts/reply_judge.xml`）：在无明显负向证据（未 `@`/回复他人、非两人来回对话、非纯闲聊/表情/纯图无问题、非第三人称提及、未被新话题打断）前提下，允许将紧随相关讨论且高度可能指向 Undefined 的同话题明确追问或任务指令（查询、统计、核实、总结、操作等）按 `confidence="medium"` 放行交由主模型二次把关；明确不设固定分钟数限制，中间夹杂不改变话题走向的短吐槽或情绪补充不自动打断线程；微调 `forbidden_triggers` `id="7"` / `id="8"` 消除规则冲突，并新增 3 个回归案例（`implicit_task_followup_after_bot_reply`、`other_member_followup_task_same_topic`、`implicit_followup_interrupted_or_casual`），保留全部原有 12 个回归案例与 `ghost_task_and_memory_boundary`。
- 主提示词同步中等放宽（`res/prompts/undefined.xml`、`res/prompts/undefined_nagaagent.xml`）：对称更新 `<core_principle>`、`<context_review>`、`<optional_triggers id="6">` 与 `<forbidden_triggers id="8">`，允许同一发送者及其他群友紧跟 Undefined 回复后围绕同一话题发出明确追问或任务指令（对话流未被新话题打断、允许不改变走向的短吐槽），仍排除纯感叹、评价、附和、闲聊及指向他人的对话。

---

## v3.27.2 联网搜索工具结构化升级、`[models.search]` 通用化重构与 DeepSeek Search / Fetch 适配

本版本升级 `web_agent` 内置的 SearXNG 搜索工具 `web_search`，返回含标题、URL、发布时间与摘要的结构化结果并支持时间范围与分类过滤；将原先绑定特定品牌命名的 `[models.grok]` 与 `grok_search` 通用化重构为 `[models.search]` 与 `ai_search`（需配置支持联网搜索的模型），并在配置解析层保留旧字段兼容与弃用告警；同时新增 DeepSeek Search API 与 Fetch API 完整适配，共用单个 API Key 独立开关搜索与抓取并支持优先级编排与自动回退。

- DeepSeek Search 与 Fetch 完整适配：在 `[search.deepseek]` 新增统一凭证与地址配置（`api_key`、`base_url`、`localization`，对应环境变量 `DEEPSEEK_SEARCH_*`），在 `[search]` 新增相互独立的 `deepseek_search_enabled`、`deepseek_fetch_enabled` 与 `fetch_priority`（`"deepseek"` / `"crawl4ai"`，WebUI 表单提供下拉选择，对应环境变量 `DEEPSEEK_SEARCH_ENABLED` / `DEEPSEEK_FETCH_ENABLED` / `SEARCH_FETCH_PRIORITY`），并将 `deepseek_search` 纳入 `[search].priority` 编排（默认 `["ai_search", "deepseek_search", "firecrawl_search", "web_search"]`）。新增 `web_agent` 子工具 `deepseek_search`（`POST /v1/tools/search`），支持文本搜索（`type="text"`，支持 `site:`/`after:`/`before:`/`lang:` 等搜索语法、`ori_question`、`need_content` 默认 `false`）及图片搜索（`text_to_image` 以文搜图、`image_to_image` 以图搜图，支持 `image_url` 或会话附件 `image_uid` 自动转 Base64 与可选 `image_region`，并自动并发下载注册前 5 张匹配图片为 `<attachment uid="..."/>` 方便发图）；在 `crawl_webpage` 内部集成 DeepSeek Fetch（`POST /v1/tools/fetch`），启用后按 `fetch_priority` 优先调用首选引擎并在失败时自动回退至备用引擎（`http_client.request_with_retry` 新增可选 `retry_status_codes` 覆盖 `408`/`429`/`5xx` 重试），配套补齐双语文档、`ARCHITECTURE*.md` 与 `tests/test_deepseek_search_tool.py` / `tests/test_deepseek_fetch_routing.py`。

- `web_search` 结构化输出与时效过滤升级：重构 `src/Undefined/skills/agents/web_agent/tools/web_search/handler.py` 与 `config.json`，改用异步线程调用 `SearxSearchWrapper.results()`（保留对仅实现 `.run()` 封装的回退兼容），输出包含标题、URL、发布时间（自动关联原始 `publishedDate`）、来源引擎与摘要的结构化条目，正确识别无结果占位项并限制 `num_results` 范围为 `1-20`；新增可选 `time_range`（`day` / `week` / `month` / `year`）与 `categories`（如 `general` / `news` / `science` / `it`）参数直接透传给 SearXNG，同步更新 `web_agent/prompt.md` 引导在查询今日/最新新闻时优先配合 `time_range` 与具体日期关键词，并在需要时调用 `crawl_webpage` 核实正文，新增 `tests/test_web_search_tool.py`。
- `[models.grok]` → `[models.search]` 与 `grok_search` → `ai_search` 通用化重构：将模型配置段 `[models.grok]`（含 `group_models` / `private_models` / `request_params`）、环境变量 `GROK_MODEL_*`、配置类 `GrokModelConfig`、`Config.grok_model`、开关 `[search].grok_search_enabled` 与 `web_agent` 子工具 `grok_search` 统一重构为 `[models.search]`、`SEARCH_MODEL_*`、`SearchModelConfig`、`Config.search_model`、`[search].ai_search_enabled`（环境变量 `AI_SEARCH_ENABLED`）与 `ai_search`（优先级默认值更新为 `["ai_search", "firecrawl_search", "web_search"]`）；同步更新运行时探针 `/api/v1/system`、热重载、队列间隔、`build_model_config_info()`、WebUI 表单编辑器（`config-form.js`）、模板同步（`config_sync.py`）、`config.toml.example` 及全量双语文档。
- 旧配置平滑兼容与弃用告警：配置解析层保留对旧 `[models.grok]`（含 `request_params` / `group_models` / `private_models`）、`GROK_MODEL_*` 环境变量、`search.grok_search_enabled` / `GROK_SEARCH_ENABLED` 及 `search.priority` 中 `"grok_search"` 的自动兼容回退（新配置项优先）并输出明确弃用警告；`Config` 保留只读兼容属性 `grok_model` 与 `grok_search_enabled`，并在 `tests/test_search_config.py` 与 `tests/test_ai_search_tool.py` 中补齐回归与兼容测试。

---

## v3.27.1 私聊独立模型覆盖与全链路实时生效模型解析

本版本为具备私聊运行路径的 9 种 LLM 模型新增与 `group_models` 完全独立的按私聊全量模型覆盖 `[[models.<kind>.private_models]]`，同步打通主对话循环、运行环境配置提示词与热重载链路上的实时生效模型解析，并完善 WebUI 表数组编辑与模板同步体验。

- 9 种 LLM 独立按私聊模型覆盖（`[[models.<kind>.private_models]]`）：为 `chat`、`vision`、`security`、`naga`、`agent`、`historian`、`summary`、`message_polish`、`grok` 9 种支持私聊的模型新增独立 `private_models` 表数组（仅群聊触发的 `reply_judge` 与 `silent_memory` 不暴露该配置项）。每项支持 `private_ids`（正整数私聊 ID，严格拒绝空值、布尔、下划线及非整数，同模型重复报错，与 `group_ids` 互不冲突）与全部 22 项 LLM 参数；私聊命中 `private_models` 时始终最高优先级，绕过默认模型池与 `/compare` + 「选X」个人偏好（命中时对 `/compare` / 「选X」给出明确提示），并支持微信逻辑 QQ 号与 WebChat 虚拟用户（`42`）；群聊严格按群号隔离，绝不因 `sender_id` 误命中 `private_models`。同步对齐 `historian` / `summary` 非身份字段覆写时的继承规则、深拷贝 `Config.update_from` 嵌套可变字段，并补齐队列发车间隔与 `*.private_models` / `naga_model.*` 热重载监听。
- 全链路实时生效模型解析与提示词同步：重构 `ai.ask()` 主对话循环在构建系统提示词前实时解析生效的 `chat` 配置（补齐主循环对 `group_models` / `private_models` 的完整参数生效与 `max_tokens` 透传，并在 Anthropic 模式下兜底非正数继承值），修复 `coordinator/batching.py` 群聊入队走主模型名及私聊残留陈旧 `selected_model_name` 的问题；`build_model_config_info()` 实时按当前会话作用域展示对话/视觉/Agent/安全/搜索 5 类生效模型名与思维链状态；同步打通 `vision`（含私聊表情包入库）、`security`、`naga`（`mode="both"` 遵循群聊优先、未命中再回退私聊；普通群聊上下文不再误回退）、`historian`、`summary`（含 `/bugfix` 群聊透传）、`message_polish`、`grok` 与自动化 `WorkflowRunner` 的实时会话模型解析与客户端缓存刷新。
- WebUI 表数组编辑、配置同步与文档完善：`src/Undefined/webui/static/js/config-form.js` 新增 9 个 `private_models` 表数组编辑器（与 `group_models` 同构草稿态与 `private_ids` 置顶排序），并修复已有条目时点击新增导致数字/布尔/下拉/`request_params` 类型退化的问题；`src/Undefined/webui/utils/config_sync.py` 同步 `private_models` 模板与字段注释并优先保留用户主模型配置值；`config.toml.example` 为 9 种模型补充 `private_models = []` 及 `[models.naga]` 缺失的 `prompt_cache_enabled`；同步更新双语配置、多模型、WebUI 指南与架构文档（消除 `docs/configuration*.md` 章节号冲突）。

---

## v3.27.0 功能级黑白名单、评审员整合与全量按群模型覆盖

本版本为 `process_every_message`、回复评审与静默记忆（`[reply_judge]`）以及外发人格润色（`[message_polish]`）补齐与 `[access]` 同构的黑白名单开关，将回复评审员统一收拢至 `[[models.reply_judge.reviewers]]` 并支持按群专属评审团，为全部 11 种 LLM 模型新增全量参数无阉割的按群模型覆盖 `[[models.<kind>.group_models]]`，同时完成 WebUI 表单编辑、模板同步、保存前校验及全量双语文档的配套升级。

- 功能级黑白名单（对齐 `[access]` 语义）：新增公共策略模块 `src/Undefined/config/access_policy.py`（`normalize_access_mode`、`is_id_allowed_by_mode`）。`[core]` 新增 `process_every_message_mode` 与群黑白名单（受限群普通消息仅跳过 AI 自动回复，历史、关键词、复读、自动提取管线、自动化及 `@`/私聊/拍一拍不受影响；旧 `core.mention_only_group_ids` 从模板与文档移除，解析层保留兼容并输出弃用告警自动映射至 `blacklist` 模式）；`[reply_judge]` 新增供回复评审与静默记忆共用的 `mode` 与群黑白名单；`[message_polish]` 新增覆盖群聊与私聊两个独立维度的 `mode` 与黑白名单。三者均沿用 `off` / `blacklist` / `allowlist`（`allowlist` 下维度留空表示不限制）语义，支持环境变量覆盖与热更新。
- 回复评审员整合与按群专属评审团：将多评审员配置统一收拢到 `[models.reply_judge]` 下的 `[[models.reply_judge.reviewers]]`，从模板与文档移除 `[models.reply_judge_secondary]`（解析层保留向后兼容并输出弃用告警）。`ReplyJudgeReviewerEntry` 新增可选 `group_ids`，运行时按“群专属评审员 → 通用评审员 → 群专属主评审模型（`[[models.reply_judge.group_models]]`）→ 默认 `[models.reply_judge]`”逐级解析；通用评审员与各群专属评审员分别独立校验 `count` 加和严格等于 `[reply_judge].reviewer_count`，并兼容 WebUI 空白 `count` 省略。
- 11 种 LLM 全量参数按群模型覆盖：为 `chat`、`vision`、`security`、`naga`、`agent`、`historian`、`summary`、`reply_judge`、`silent_memory`、`message_polish`、`grok` 全部 11 种对话/生成/判断类模型新增独立表数组 `[[models.<kind>.group_models]]`（`embedding`、`rerank`、`image_gen`、`image_edit` 保持全局）。每项支持 `group_ids` 与全部 22 项 LLM 全量参数（未填字段继承主模型，深拷贝嵌套 `request_params`），未命中群号自动回退主模型或默认模型池；生效优先级为群专属 `group_models` > 默认 `pool` > 主模型；已独立配置模型身份的子模型不会误继承父模型 `group_models`；同一模型内重复 `group_id` 或非法/缺失 `group_ids`（含布尔值与非数字）在加载、热更新与 WebUI 保存时 Fail-Fast 报错拒绝。同步贯通全部 11 类运行时调用点（含多模态视觉缓存按解析后模型配置隔离与跨会话外发润色按目标维度路由）、队列发车间隔注册与配置热重载。
- WebUI 表数组编辑、模板同步与保存前校验：`src/Undefined/webui/static/js/config-form.js` 将与 `models.pool` 一致的结构化编辑体验扩展到 5 个模型池、11 个 `group_models` 与 `models.reply_judge.reviewers`（新增条目自动继承当前主模型参数，`group_models` 新增后先以草稿态等待填写群号避免空值误触发保存报错，支持 `group_ids` 逗号输入、下拉选项、字段注释提示及 `core.process_every_message_mode` 下拉选择）；`src/Undefined/webui/utils/config_sync.py` 泛化表数组模板与注释补全；`/api/patch` 与 `/api/config` 均在写盘前通过 `Config.from_mapping(..., strict=False)` 严格校验配置，拦截非法 `group_models` 与 `reviewers` 并返回 HTTP 400。
- 全量双语文档同步与语言切换栏精简：同步更新 `config.toml.example`、`docs/configuration*.md`（含环境变量附录）、`ARCHITECTURE*.md`、`docs/development*.md`、`docs/multi-model*.md`、`docs/access-control*.md`、`docs/webui-guide*.md` 与 `CLAUDE.md`，并统一精简全仓库 94 份双语 Markdown 文档顶部的语言切换栏为单一居中图标。

---

## v3.26.0 提示词规则补齐与安全检测解码工具循环

本版本补齐主对话与独立智能体在超时回执、收件人闸门、静默记忆元否定与外发润色保真上的提示词规则缺口，同时移除安全检测与 Naga 外发审核中硬编码的 `max_tokens` 与手工 `thinking` 覆写，并为注入检测接入支持 5 个常用纯内存解码工具的多轮工具循环。

- 超时回执重试授权与并发安抚收紧：同步更新 `res/prompts/undefined.xml`、`res/prompts/undefined_nagaagent.xml`、`res/IMPORTANT/each.md` 与 `res/prompts/reply_judge.xml`，明确历史超时或失败回执（如 `TimeoutError`）不构成自动重试授权，区分无 `@` 催促静默结束、有 `@` 无显式重试指令时如实说明未完成并询问是否重试、以及明确重试指令按新请求执行；并发安抚/熔断回应须先通过收件人闸门（`forbidden_trigger` 与收件人闸门优先），且在【进行中的任务】无对应记录时禁止虚构后台进度。
- 静默记忆元否定二分法：同步更新 `res/prompts/silent_memory.xml`、两个主提示词、`res/IMPORTANT/each.md` 及 `res/prompts/historian_rewrite.md`、`res/prompts/historian_profile_merge.md`，明确无旧误记的纯玩笑、玩梗或复读直接丢弃（`observations=[]`、`memo=""`），严禁写入冗余元否定记录；仅当已核实旧记忆/旧侧写确有误记且本人明确澄清时才记录纠错观察并交由史官清理旧条目。
- 外发润色否定强调与软锚点保真：更新 `res/prompts/message_polish.xml`，要求保留承载否定、排除或状态限定的加粗强调标记（如 `**不**`、`**未**`、`**非**`）或改写为无歧义短语，禁止裸删加粗引发词边界歧义，并在输出前逐项核对普通正文中的数字、百分比、区间、版本号、日期时间、端口/错误码、金额单位与完成状态词；主提示词同步补充避免单字裸加粗的源头规范。
- 安全检测与 Naga 审核全量配置透传：在 `src/Undefined/services/security.py` 中移除 `detect_injection` 硬编码的 `max_tokens=10`、`moderate_naga_message` 硬编码的 `max_tokens=160` 以及两处绕过 `thinking_param_enabled` 的手工 `thinking` 覆写，改为通过 `_resolve_model_max_tokens` 原样透传配置（遵循 OpenAI 模式非正数省略上限、Anthropic Messages 要求正整数语义），并同步完善 `config.toml.example` 注释。
- 注入检测解码工具循环：新增纯内存白名单解码模块 `src/Undefined/services/security_decode_tools.py`，提供 `decode_base64`（标准/URL-safe/自动补 padding）、`decode_html_entities`（`html5`/`xml`）、`decode_url`（按连续 `%XX` 逐段解码并可选 `plus_as_space`）、`decode_unicode_escape`（含多层双反斜杠折叠与 UTF-16 代理对合并）和 `decode_hex`（兼容前缀与常见分隔符）5 个工具，均支持文本字符集 `encoding` 校验、多层解码 `layers`（1..5）与长度截断保护；`detect_injection` 接入 `run_standalone_tool_loop`（沿用主对话 `1000` 轮与 `compute_queued_llm_timeout_seconds` 预算）并更新 `res/prompts/injection_detector.txt`，维持异常与截断 Fail-Closed 语义，配套补齐单元与回归测试。

---

## v3.25.0 群聊回复双评、静默记忆提取与外发人格润色智能体

本版本新增两套默认关闭、支持独立开关与热更新的独立智能体流水线：群聊普通消息在安全审查与消息合并之后、进入主对话之前，可并发执行双评判断并按一致否决联动触发静默记忆提取；所有 AI 生成的外发对话消息在发送前可经过独立人格润色智能体优化表达。三个独立智能体均使用从主提示词拆分并专项优化的独立提示词，复用与主模型同构的 XML 历史归档与整批输入分隔格式，并具备受控只读查询工具能力。

- 独立提示词与共用运行时：在 `res/prompts/` 下新增 `reply_judge.xml`、`silent_memory.xml`、`message_polish.xml`（主提示词 `undefined.xml`、`undefined_nagaagent.xml` 与 `res/IMPORTANT/each.md` 保持完整不变）；新增 `StandaloneAgentRuntime`（`src/Undefined/services/standalone_agent_runtime.py`），统一构造 `<history_archive readonly="true">`（按 `---` 分隔并自动剔除当前批次重复条目）与独立的 `<current_input_batch>` 完整批次 XML（保留多条消息与 `【连续消息说明】`），并提供严格白名单隔离的多轮只读工具循环（禁止发送、写记忆与 `end` 工具）。
- 并发回复双评与联动静默记忆提取：`ReplyJudgeService` 仅针对群聊普通消息（跳过 `@bot`、拍一拍、私聊与 WebChat）在 `_execute_auto_reply` 中并发运行独立评委（默认 `2` 位），按有效票计算判无需回复占比（失败票剔除出分母；有效票全部失败时 Fail-Open 放行，达到 `silence_pass_percent` 默认 `100%` 时跳过主对话 `ai.ask()`，详见下方打包队列升级说明）；达到静默阈值时联动调用 `SilentMemoryService`，从完整批次提取去噪后的写实观察与可选 `memo`，复用既有短期摘要与 `cognitive_service.enqueue_job(..., force=True)` 入队，并预留 `register_sink` 扩展点以便后续接入新的记忆处理流程。双评与静默记忆完全共用 `[reply_judge].enabled` 总开关，完全遵循 `MessageBatcher` 原生投机预发送与 `was_message_sent` 取消语义（不对 `MessageBatcher` 做特化豁免，静默记忆取消时直接传播 `asyncio.CancelledError`）；协调器在每路持久化写入成功完成时立即按目标（`observations` / `summary_memos` / `cognitive_memos`）记录到消息桶缓存并在同桶下一轮读取前最多等待 `5s` 收敛在途写入（超时不阻塞，并将仍在途的待提交内容并入当轮只读去重快照以避免重复入队），供合并重跑的静默记忆或主对话精确去重（提示注入 + `SilentMemoryService` / `end` 服务端去重）。
- 外发消息人格润色与锚点保护：`MessagePolishService` 覆盖所有 AI 生成的外发对话消息（`send_message`、`send_private_message`、逻辑会话直发以及 `ask_loop` 回退与最终纯文本输出，防重复润色），不拦截斜杠命令、关键词回复、复读与自动提取管线。润色通过 `⟦U_KEEP_N⟧` 占位符保护代码块、`<attachment>`/`<pic>`/`<forward>` 标签、CQ 码、`[@qq]`、URL 与行内代码，纯媒体/纯码消息直接跳过，输出空白、超时、异常或锚点受损时安全回退原文；`send_message` 与 `send_private_message` 仅通过 `context["polish_message_callback"]` 调用，不新增 `skills/` 越界导入。
- 配置模型、热更新与双语文档：新增 `[reply_judge]`、`[message_polish]` 功能配置段及 4 个可选模型覆盖段 `[models.reply_judge]`（回退 `agent`）、`[models.reply_judge_secondary]`（回退 `reply_judge`）、`[models.silent_memory]`（回退 `agent`）、`[models.message_polish]`（回退 `chat`），全部支持环境变量覆盖与热重载；同步更新 `config.toml.example`、`docs/configuration*.md`、`res/README*.md`、`docs/development*.md`、`ARCHITECTURE*.md` 与对应完整测试。
- 独立打包并发队列与可调 N 评升级：回复评审改为走 `__reply_judge__` 独立打包队列（`[reply_judge].queue_interval_seconds` 控制包间发车间隔，包内 N 位评审员并发执行）；新增 `reviewer_count`（默认 `2`，最小 `1`）与 `silence_pass_percent`（范围 `(0, 100]`，仅按有效票计算判无需回复占比，剔除失败票，全员失败 Fail-Open 放行）；支持 `[[models.reply_judge.reviewers]]` 列表配置（未填字段继承 `[models.reply_judge]`，支持单模型并发 N 次、多模型循环补齐或显式 `count` 指定并发次数；若任意项设置了 `count`，则所有项加和且未设项按 `1` 计必须严格等于 `reviewer_count`，否则配置加载与热更新会被驳回）。
- 静默记忆与外发润色独立队列及全量模型能力：静默记忆与外发润色分别隔离至 `__silent_memory__` 与 `__message_polish__` 独立队列，并支持 `[reply_judge].silent_memory_queue_interval_seconds` 与 `[message_polish].queue_interval_seconds`（未设置时分别回退到 `[models.silent_memory].queue_interval_seconds` 与 `[models.message_polish].queue_interval_seconds`）；`[models.reply_judge]`、`[models.reply_judge_secondary]`、`[models.silent_memory]`、`[models.message_polish]` 及 `[[models.reply_judge.reviewers]]` 条目均支持全量 `ChatModelConfig` 级参数（含 `request_params`、`use_proxy` 继承等）与 `[models.<key>.pool]` 模型池。

---

## v3.24.0 群聊按群限制仅响应 @ 消息

本版本新增 `[core].mention_only_group_ids`，可按群关闭普通消息的 AI 自动回复：名单内群聊只有明确 @ 机器人（含已识别的假 @）才进入主 AI，其余消息仍正常写入历史，并照常参与斜杠命令、关键词回复、复读彩蛋、自动提取管线与自动化工作流；私聊与拍一拍不受影响，名单对包括超级管理员在内的所有人生效，配置支持热更新。

- 配置与派生索引：`Config` 新增 `mention_only_group_ids` 字段与 `is_mention_only_group()` 查询，派生集合在 `_refresh_runtime_sets()` 中随字段刷新，热更新走通用逐字段 diff；`load_core` 从 `[core]` 读取该列表（刻意不提供环境变量回退）。
- 消息闸门：`MessageHandler._handle_group_message` 在命令、关键词、复读、管线与自动化之后、AI 自动回复之前按名单提前返回；@ 段、假 @ 文本、私聊与拍一拍路径不变，引用回复机器人消息不算 @。名单群里的普通消息与 `process_every_message=false` 一致：仍写入历史，但不再经过注入检测。
- 配套：`config.toml.example` 双语注释、`docs/configuration.md` 与 `docs/configuration.zh-CN.md` 配置表，以及核心配置、热更新与端到端测试（覆盖名单群跳过 AI 但保留管线/自动化、@ 与假 @ 仍回复、非名单群行为不变）。

---

## v3.23.0 自动化工作流出站净化与禁止外发工具原始回执

本版本彻底移除自动化工作流的隐式终态发送机制（`auto_send_final`）并禁止工具节点及控制流节点直接向会话出站，同时拦截工作流内 LLM 与 Agent 达到最大迭代次数产生的内部状态文本，避免 `消息已发送（message_id=...）`、工具执行回执及系统状态日志泄漏到群聊或私聊。

- 移除隐式终态发送：`WorkflowRunner` 删除未 `emit` 时自动发送最后节点输出的 `auto_send_final` 分支；`build_short_automation`、Runtime API 序列化、`automation.create` 工具 Schema、内置预设及 WebUI Start 检查器同步移除该字段与开关，历史存档和旧请求中的 `auto_send_final` 在迁移与接口层静默剥离或忽略。短命令直接指定 `agent` 时默认开启 `emit: true` 以保持原有回复行为。
- 禁止工具与控制流节点直接出站：新增 `EMITTABLE_NODE_TYPES`（仅 `template`、`llm.blank`、`llm.agent`、`llm.main`），运行时强制跳过 `tool`、`start`、`branch.*` 与 `loop.*` 节点的 `emit`，迁移旧任务时自动清理工具节点遗留的 `emit` 标记；WebUI 工具节点检查器移除「发送到会话」勾选框，仅保留「存储为变量」配置。同时修复 `hotspot_dag` 预设中 `render.render_markdown` 的参数名并改为 `delivery: "send"`，不再将原始返回或附件标签当文本发出。
- 拦截工作流内部状态文本：新增 `INTERNAL_STATUS_OUTPUTS`，`llm.blank` 达到最大迭代次数时改为记日志并返回已有内容（无内容返回空串），`llm.agent`、`llm.main` 及兼容自我督办入口统一拦截 `达到最大迭代次数` / `达到最大迭代次数，未能完成处理` 等哨兵文本，禁止写入变量或发送到会话。

---

## v3.22.1 chiliarch 协作消息直通通知

本版本简化 `ChiliarchService` 的消息唤醒判定：只要 chiliarch 渠道收到 `agent.message` 或 `collaboration.message`，不再受 `logical` 原会话类型或已有路由记录限制，均直接通过程序内通知唤醒 Undefined 处理。

- 取消 `logical` 与无路由过滤：`ChiliarchService._receive` 及启动恢复流程移除 `origin.kind != "logical"` 与强制存在 `route` 的限制；除直聊总管的无路由 `agent.message` 继续走 `queued` 会话及 `request.resolved` 保持静默外，所有 `agent.message` 与 `collaboration.message`（含无前置路由的主动同伴消息、以及多轮逻辑会话下的追问回复）统一进入 `notify_queued` 并异步唤醒 AI。
- 完善无物理地址通知指令：`ChiliarchService._build_origin_notification` 在来源为 `logical` 或无绑定原会话时，不再生成空的 `address=""` 转达指令，改为标记为 `chiliarch 程序内协作`，并提示 AI 使用 `chiliarch.call` 回复对端或按需显式指定 `send_message(address=...)`。

---

## v3.22.0 chiliarch 程序内通知与全量双语文档

本版本去除 chiliarch 平台异步请求结果的自动外发与主会话历史记录，将关联会话的协作回信改为通过 `chiliarch_main` 在程序内通知 AI 处理，避免原始系统消息与 JSON 污染真实用户聊天；同时将全仓库面向用户与开发者的项目文档默认切换为英文，并提供完整的简体中文双语版本与独立跳转体系。

- `request.resolved` 静默处理：`ChiliarchService` 不再将 `[chiliarch 请求结果]` 自动发送到 QQ、微信或 WebUI，也不再写入 `chiliarch_main` 会话历史；保留 `aliases` 路由关联、`get_result` 与 `read_messages` 查询，并在启动恢复时直接将旧版遗留的待投递 `request.resolved` 标记为完成。
- 程序内通知 AI：关联 QQ、微信或 WebUI 原聊天的 `agent.message` 与 `collaboration.message` 回信不再直接向原会话透传 `[chiliarch 来源：...]` 原始文本，也不再阻塞等待 OneBot 重连，而是异步入队并在 `chiliarch_main` 逻辑会话中通过程序内通知唤醒 AI 消化处理。
- 显式汇报与输出隔离：扩展 `run_logical_chat`，支持定制通知提示与禁用默认文本隐式外发；物理会话的内部通知禁用无目标 `send_message` 回调，仅在 AI 显式调用 `send_message(address=...)` 时才按原地址与访问控制汇报，WebUI 会话仅在 AI 显式输出时写入对应会话，无需打扰时调用 `end(force=true)` 静默结束。
- 双语文档体系：将 `README.md`、`ARCHITECTURE.md`、`CONTRIBUTING.md`、`docs/`、`scripts/`、`config/`、`res/`、`src/` 及客户端 App 等 47 份文档的默认版本翻译为英文，同目录提供对应的 `*.zh-CN.md` 简体中文版；每份文档头部均提供中英文切换按钮，并确保中英文内部跳转链接和章节锚点各自精准对应同语言版本。并优化文章排版。

---

## v3.21.6 聊天输入换行修复与 Android 构建加固

本版本修复 Chat 输入框在 Shift+Enter 换行后连续输入可能字符乱序的问题，并加固 Release 与手动构建流水线中的 Android 构建，降低 Maven Central 限流（HTTP 429）导致发版失败的概率。

- Chat 输入框换行修复：按 Shift+Enter 换行后，光标位置改为在 React 提交新内容后同步恢复，不再依赖 `requestAnimationFrame`。之前动画帧若晚于下一次按键，光标会被拉回旧位置，导致连续输入出现类似 `第一行\n二行第` 的乱序。新增回归测试，模拟动画帧在输入中途触发的场景。
- Android 构建加固：Release 与手动构建流水线中，Gradle 缓存改为在 `tauri:android:init` 之后建立，缓存键按产品和生成的 Gradle 文件区分；Android APK 构建失败时最多自动重试 3 次（间隔 15 秒、30 秒）。Release 的 Android 构建矩阵限制为同时最多 4 个任务，减少对 Maven Central 的并发请求。

---

## v3.21.5 OneBot 11 自发消息与商城表情适配

本版本适配 OneBot 11 协议端上报的自发消息事件 `message_sent` 与商城表情消息段 `mface`，并补齐无数据返回动作在标准 `data: null` 响应下的兼容验证。

- 自发消息事件适配：`OneBotClient` 现在会分发 `post_type="message_sent"` 事件。`MessageHandler` 对群聊和私聊自发消息按 `message_id` 去重后写入历史记录（群聊同步计入复读计数，私聊严格写入 `target_id` 或 `peer_id` 而非机器人自身 QQ 号），且不触发自动回复、命令执行或表情包入库。
- 商城表情解析与附件登记：文本提取与附件管线新增对 `mface` 消息段的支持，优先展示表情 `summary`（缺省回退为 `[商城表情]`）；当消息段携带远程图片链接时，将其按图片附件登记到当前会话作用域。
- 空动作响应兼容：补充并验证点赞、表情回应与拍一拍等无数据返回动作在协议端返回标准 `data: null` 时的兼容行为。

---

## v3.21.4 QQ 图片下载回退与 Fake-IP 兼容

本版本修复 QQ 图片在 `get_image` 失败时的下载回退，并让附件下载与图片分析兼容代理 DNS 返回的 Fake-IP；同时升级前端测试依赖，修复 WebSocket 自动回复可能耗尽内存的安全问题。

- 收到 QQ 图片时，如果 `get_image` 失败，Undefined 会尝试消息段自带的下载链接。如果某个候选链接遇到普通 DNS 或 HTTP 错误，Undefined 会继续尝试其他可用来源。日志会记录下载失败的阶段和 HTTP 状态，并遮盖 QQ 图片签名 `rkey`。
- 附件下载和图片分析现在可以处理代理 DNS 返回的 Fake-IP（用于代理分流的占位地址）。配置项 `[attachments].remote_download_fake_ip_patterns` 默认识别 `198.18.10.*`，其中 `*` 匹配一整段 IPv4 数字。检测到 Fake-IP 后，只有配置了可信的 HTTPS DNS 服务及其固定公网 IP，Undefined 才会重新解析域名。下载及重定向仍会校验目标地址。
- Chat 和 WebUI 的前端测试依赖将 `ws` 升至 `8.23.1`，修复 WebSocket 自动回复可能耗尽内存的高危漏洞（[GHSA-37g9-w4hg-h9qr](https://github.com/advisories/GHSA-37g9-w4hg-h9qr)）。

---

## v3.21.3 群历史分页与附件下载修复

本版本让 `/bugfix` 在 PureHuman 和 NapCat 上分页读取群历史，并修复同名文件误取、合并转发附件定位错误和本地图片无法读取时的下载回退问题。

- `/bugfix` 会在 PureHuman 和 NapCat 上按每页 200 条读取群历史，最多读取 100 页，查询限时 60 秒。如果没能覆盖指定时段，命令会报告查到的时间范围，不生成 FAQ。
- 查询 NapCat 文件时，Undefined 会将消息中的文件 UUID 传给 `get_file`。在支持按会话查询的 PureHuman 上，Undefined 会附带附件所属的消息信息，避免取到其他群的同名文件。
- 展开合并转发时，Undefined 不再把外层消息的 ID 用于查询里面的附件，避免把附件查到错误的消息上。
- `/bugfix` 查询图片信息失败时，可以使用消息自带的 URL。如果本地文件无法读取，也可以用原图片标识通过 WebSocket 下载。图片大小上限为 20 MiB，如果配置的上限更低，就以配置为准。模型分析失败时不会触发重复下载。

---

## v3.21.2 表情类型对齐与历史图片流式兜底

本版本补齐表情回应写入时的 `emoji_type` / `emojiType` 自动推导以对齐读取逻辑，并为 `/bugfix` 群历史图片分析与合并转发扫描补充 WS 流式下载兜底。

- 表情回应读写对齐：`OneBotClient.set_msg_emoji_like` 复用统一的 `_resolve_emoji_type` 推导规则，对超过 3 位的 Unicode 表情 ID（如 `128077`）显式传入 `emoji_type="2"` / `emojiType="2"`，3 位内 QQ 表情传 `"1"`，与 `fetch_emoji_like` 查询逻辑保持一致。
- 历史图片与合并转发扫描流式兜底：`BugfixCommandMixin._process_messages` 在远端 URL 与本地路径均分析失败时，针对非 HTTP 引用自动回退 `download_file_image_stream` 并及时清理临时文件；`MessageHandler` 合并转发附件扫描同步接入 `resolve_file_info`、`download_image_stream` 与 `download_file_stream`。

---

## v3.21.1 OneBot 流式附件下行与 B 站弹幕 XML 文件转发

本版本新增跨容器场景下的 OneBot WebSocket 对称流式附件下载能力，并将 B 站视频及图文中的嵌套弹幕改写为包含完整元信息的标准 XML 文件放入合并转发上传，兼顾容器隔离下的媒体拉取可靠性与批量弹幕消息防风控。

- 对称 WS 流式附件下载：`OneBotClient` 新增 `download_file_stream` 与 `download_file_image_stream`（对齐 `stream-action` 分片响应、`file_info` / `file_chunk` / `file_complete` 时序、乱序分片 `index` 校验与 `max_bytes` 体积上限，并在 `download_file_image_stream` 返回不支持错误时安全回退至 `download_file_stream`）。
- 多级附件回退接入流式拉取：在 `register_message_attachments`、消息入站处理、`get_forward_msg` 历史转发展开与 `download_file` 工具中接入“远端 URL → 本地路径 → WS 流式下载 → base64”回退链，完整保留 SSRF 与私网/回环安全拦截逻辑（触发 `UnsafeAttachmentURL` 时不绕过策略）；同步支持入站 `file` 段的 `base64` 兜底登记。
- B 站弹幕 XML 文件化转发：完善弹幕 `fontsize` 字段解析与按播放时间排序，新增包含标准 `<d p="...">` 与可读扩展属性（`time`、`time_ms`、`ctime_iso`、`mode_name`、`color_hex`、`mid_hash`、`dmid`、`weight`）及 `<meta>` 摘要的 XML 序列化和临时文件导出；`send_bilibili_video`、`build_bilibili_video_nodes` 与 B 站图文内嵌视频均改为生成单个 `{bvid}_danmaku.xml` `file` 段节点上传，并在发送完成后自动清理临时 XML 文件，避免数百条分批弹幕节点触发风控。

---

## v3.21.0 OneBot 11 标准对齐与双协议端兼容增强

本版本对齐 OneBot 11 官方标准与多协议端扩展契约，确保 Undefined 在对接各类标准及扩展 OneBot 11 协议端（含 NapCat 等常见实现）时均能稳定工作：补齐群荣誉龙王标准字段、表情回应参数与幂等安全校验、合并转发收发标准化、图片/文件多级回退解析以及断连/超时投递未确认的跨端区分策略。

- 群荣誉标准字段：`get_group_honor_info` 优先读取 OneBot 11 标准字段 `current_talkative` 并兼容回退 `talkative`，同时恢复列出 `talkative_list`（历史龙王榜）。
- 表情回应双端兼容：`fetch_emoji_like` 按表情 ID 规则自动推导系统/Unicode 类型，并在单次请求同时传递 camelCase（`emojiId`/`emojiType`）与 snake_case（`emoji_id`/`emoji_type`）参数；`react_message_emoji` 支持读取 `get_msg.emoji_likes_list` 预检并安全识别 `emojiLikesList` 点赞用户列表，仅在空列表时确认无人点赞，不在未知 Bot `tinyId` 时把他人点赞误判为机器人自身点赞。
- 合并转发收发标准化：`get_forward_msg` 请求同时携带 `id` 与 `message_id`，响应兼容 `data.messages` 与标准 `data.message`；客户端工具、快照与历史展开逻辑统一支持标准 `type="node"` 段解包及 `user_id`/`nickname` 与 `uin`/`name` 字段读取；所有出站合并转发 `node` 节点统一输出标准 `user_id` 与 `nickname`。
- 图片与文件多级回退：新增 `OneBotClient.get_image_info` 与 `get_file_info` 结构化信息查询；`register_message_attachments`、`download_file` 与 `/bugfix` 分析链路支持在远程 `url` 下载失败时自动回退本地存在的文件或 `base64`（严格保留 SSRF 与容量上限校验），并为入站普通 QQ `file` 段补充基于 `get_file` 的自动登记能力。
- 投递未确认与错误码分流：扩展 `_is_delivery_timeout` 识别中英文投递不确定语义词与显式 `delivery_uncertain: true` 标记，同时不将 NapCat 通用业务报错 `retcode=200` 误判为结果未知，保留原有降级与临时会话回退链路。

---

## v3.20.0 chiliarch 原生协作渠道

本版本新增 chiliarch 原生渠道，将总管作为独立普通用户接入 Undefined，拥有自己的聊天历史、记忆和侧写，并支持任务、同伴协作与共享文件。完成一次配对即可使用，无需修改主配置或单独维护客户端，同时修复前端构建与测试依赖的已知安全问题。

- 独立聊天与记忆：总管使用 `chiliarch_main` 身份，普通消息保留持续会话，正式任务各自保存会话并支持续接；沿用普通用户的权限、记忆和史官流程，也可主动读取其他侧写。
- 一次配对自动启停：chiliarch 随项目安装，运行 `Undefined-chiliarch-pair --server <平台地址>` 完成配对；检测到 `data/chiliarch/client.db` 自动接入，删除文件即停止连接与在途工作，运行中的 Bot 无需重启。配对不读写 `config.toml`，不新增配置项。
- 任务与连接恢复：支持任务进度、结果、取消和续接，内嵌客户端自动维护心跳、断线重连与传输降级；模型重试耗尽或达到工具迭代上限会明确上报任务失败，正常 `end` 的空回复仍算成功。重启后保留任务状态，中断任务不自动重做；回信等待 OneBot 连接建立后再消费，运行中 QQ 连接断开时由独立投递任务保留回信并等待重连，不阻塞后续收件和其他渠道，同一原会话的回信保持顺序。尚未开始投递的回信可恢复，同一事件不会重复写入历史，已送达或结果不确定的回信不自动重发。聊天历史在停用后保留，重新配对到新平台或身份时隔离旧消息游标和回信关联。
- 配对与发送可靠性：配对凭证兑换成功但文件发布失败时保留数据库及附属文件，避免丢失已兑换凭证；消息交付后的历史写入失败不再被误报为发送失败。史官合并支持 `chiliarch_main` 等逻辑身份，读取其他侧写时沿用存储校验，写入仍限于当前目标。
- 跨渠道协作：QQ、微信和 WebUI 可通过 `chiliarch.call` 联系总管、申请平台操作、查询结果及与同伴协作；回信依据持久关联返回原聊天，平台待审批请求保留原请求 ID 查询。
- 共享文件：支持上传、下载平台共享文件，复用原生分块与完整性校验；下载文件登记为当前会话附件，聊天输出中的附件先上传再交付，支持跨机器使用。
- 前端依赖安全：Console 与 Chat 的 Vite 更新至 6.4.6，Chat 的 Vitest 更新至 4.1.12，并修复 source-map-js、Browserslist、baseline-browser-mapping 等间接依赖的已知漏洞；同步提高直接依赖的最低版本，两端完整 npm 审计均为 0 项漏洞。

---

## v3.19.0 控制台登录态持久化

本版本让 WebUI 控制台的登录态在进程重启后继续有效，并把登录有效期从 8 小时延长到 30 天；活跃使用的会话会自动续期，浏览器关闭重开也不再要求重新登录。

- 会话落盘：服务端会话表写入 `data/cache/webui_sessions.json`（权限 0600），启动时自动恢复；过期条目在加载和写盘时清理，文件损坏只告警，不影响控制台启动。
- 有效期延长：session 与 refresh token 从 8 小时延长到 30 天，access token 保持 15 分钟并由前端自动刷新；session 剩余不足一半时滑动续期，持续使用不会掉线。
- 前端存储：WebUI 令牌从 `sessionStorage` 改为 `localStorage`，浏览器或控制台重启后仍然保留；自动迁移旧版本遗留的令牌，登出时一并清理。
- Cookie 同步：`undefined_webui` 与 `undefined_webui_token` 的 `max_age` 均设为 30 天；刷新轮换只重置 `undefined_webui_token`，`undefined_webui` 保持登录时的 30 天期限。
- 刷新安全：refresh token 轮换改为加锁原子操作，旧 token 立即失效；会话文件只保存密码指纹，修改管理密码（含直接编辑 `config.toml` 后重启）会作废旧登录态。
- 测试覆盖：新增会话持久化、滑动续期、密码变更失效与重启恢复测试。

---

## v3.18.10 群聊出错静默处理

本版本新增群聊出错时的发言边界：bot 自行发起且未被要求的失败直接静默结束，用户明确要求的失败只回一句简短状态，不再主动认领、道歉或解释错误详情；同时把规则提升为与说话风格同级的 P1 顶层小节，并在多处同步重申。

- 失败分类：通过 @、回复、呼语、按任务名/功能名指派，或当前输入直接要求的任务，以及为完成该任务所必需的搜索、Agent、下载、解析等子调用失败，按用户要求的任务失败处理；只有当前输入未要求、自行额外发起或主动延伸的操作失败才静默。
- 静默处理：不发送任何消息，memo 只写一句脱敏摘要（不写原始报错、URL、token、cookie、账号、密钥等敏感内容），并调用 `end(force=true)` 结束。
- 请求失败：回一句类似“现在不可用 稍后再试”的简短状态；已成功准备好的附件/结果先正常发送，再只说明未完成的部分，不认错、不展开错误原因。
- 明确询问：只有用户明确问起哪里出错、为什么失败或要求排查时，才说明必要原因和限制，仍不倾倒内部细节或敏感信息。
- 提示词结构：新增顶层 `error_reporting` P1 小节，并在 `speaking_style`、`public_speech_boundary`、`summary` 与 `res/IMPORTANT/each.md` 中同步重申；补充提示词契约测试，覆盖用户要求与自行发起两种失败分支及 `force=true`。

---

## v3.18.9 群聊发言边界与上下文核对

本版本收紧群聊主动参与的条件，要求先读完整段上下文再判断是否回应，减少因技术关键词、相邻消息或曾经参与过话题而误接他人的对话；同时修复带 @、拍一拍说明的输入中首条消息身份解析错误。

- 群聊发言边界：普通技术讨论、成果、链接和报错分享默认沉默；未被直接叫到时，仅对明确面向全群、尚未解决且能提供切题实质帮助的技术或项目征询极低频回应一次。已有充分答案、交流结束或话头转向别人后不继续补答、附和和总结，一次参与不延长后续消息的回应许可；私聊、@、拍一拍、明确呼语及直接承接 Bot 内容的交流仍正常处理。
- 上下文与连续消息：先按时间顺序读完已提供的最近历史和整个当前批次，核对收件人、问题对象、指代、后续纠正和解决状态，不将旧话题或被否定的前提套到当前问题。群聊合并消息逐条判断收件人，只处理确实向 Bot 提出的请求，一条 @ 不会使同批其他独立消息自动成为 Bot 的任务；QQ、微信私聊批次不套用群聊收件人筛选。互相冲突的要求不再按“宁多勿漏”同时执行。
- NagaAgent 技术路由：统一两套主提示词的回复触发规则，NagaAgent 专用工具路由在确认需要回应后才生效，不因旁观到项目名、技术细节或群友之间的讨论就调用 Agent、追问或插话。
- 当前输入解析：避免 @、拍一拍前缀说明中的字面 `<message>` 吞掉首条真实消息的发送者与消息 ID，保留完整的当前批次身份，并正确从历史快照中剔除已经作为当前输入提供的消息。

---

## v3.18.8 自然闲聊与侧写事实判断

本版本通过提示词调整，减少日常闲聊中的技术化解释和额外辩解，明确用空格表达短句停顿，并加强记忆对真实信息、玩笑与复读的区分，降低把群聊台词写成人物资料的风险。

- 闲聊接话：先分清随口回应与认真问原理。对“这你还记得”“你怎么知道”等日常表达，只回应有依据的来由，不主动介绍内部记忆分类、保存流程，或附加没问的限制与纠错承诺；明确追问实现、来源、更新条件或隐私时，仍如实解释所问内容。
- 日常标点：短句停顿默认用空格代替逗号，短答默认不用句号收尾；问号、感叹号和消歧所需的标点照常使用。正式说明、引用、代码、数据与链接保留必要标点和原有格式。
- 记忆事实判断：观察提取、事件改写与侧写合并共同区分认真自述、实际行为和玩梗、反讽、角色扮演、未确认转述。多人复读、跟风自称与同源信息反复出现不算独立佐证；有回忆价值的言语事件保留其玩笑或转述性质，本人明确自述和纠正仍可采纳。
- 侧写维护：先判断信息是否可靠，再比较新旧；没有可靠稳定信息时不强行建档，也不凭技术水平或文风猜测年龄、学历与职业。后续对话明确揭示旧画像误记时，清理错误条目及派生标签、评价和锐评，不编造替代身份；既有侧写不会因本次更新自动批量清洗。

---

## v3.18.7 简短自然的聊天表达

本版本细化日常聊天的篇幅与排版习惯，减少长段铺垫和重复解释，引导回复更简短、顺口，并恢复独立意思分条发送、QQ 换行与标点的具体规则。

- 日常短答：先回应眼前的问题，一句到几句说清就停，减少固定开场、背景复述和收尾总结；调整对话示例，不为表现个性堆口癖或强行玩梗。
- 消息节奏：多个独立想法或结果优先分条发送，紧密相连的意思放在一起；QQ 日常消息尽量不放空行，必要时只换一行，不把一句话切碎，也不将长篇啰嗦拆成一串消息。
- 标点与完整性：日常短消息默认不用句号收尾，可适当用空格停顿，问号等必要标点照常使用。正式长文、完整步骤、代码及 WebUI/微信 Markdown 保留必要标点与结构，用户指定的篇幅、文体和格式优先。

---

## v3.18.6 自然表达与对话边界优化

本版本调整主 AI 的表达与会话判断提示词，重点减少规则复述、配置式自我介绍和刻意的段子腔，让日常交流围绕当前话题展开；同时细化隐私、记忆使用与重复操作的边界，兼顾自然聊天和任务完整性。

- 自然表达：将语言风格集中放在提示词靠前的 P1 核心规则中，默认采用适合群聊、私聊的日常口语，减少客服开场、机械总结、夸张比喻和固定口癖。专业问题仍保留必要术语与步骤，正式写作遵循指定文体；简化表达不改变事实、条件、完成状态和确定程度，也不按禁词表机械改写。
- 多轮回应：通过具体语境与多轮示例引导 AI 回应分享、吐槽、偏好和求助，随新信息调整判断与语气；对方转为认真或不想继续话题时，不强行延续玩笑或追问。篇幅、分段与表情包按实际表达需要选择，不预设每轮都要短答、建议、反转或配图。
- 自我介绍与自述：围绕已知来历、兴趣、当前想法和有依据的自身经历组织内容，不把行为守则、作者归属声明、身体限制或硬件参数列成性格清单。运行配置信息只作为相关技术事实的依据，不再将“自己是谁”直接引向配置介绍；真实回忆与虚构创作保持区分，不为故事感编造经历。
- 隐私与交往边界：强化不主动提及他人个人信息、私事或聊天内容的要求，不借其他群、私聊或记忆丰富闲聊、自述和玩笑。用户提到某人也不自动追加其档案，第三方信息仍须满足授权和最小必要要求；熟悉、知道或被追问都不等于获得披露许可。
- 会话背景与任务执行：允许将适用于当前会话的本人表达偏好和相关事实作为背景，无需每轮重申，但不能据此恢复旧任务或继承旧操作参数。防重复针对同一请求与同一交付，不把独立问候、感谢或新追问当成重复操作；冷静期只限制主动参与开放讨论，明确承接 AI 发言的交流仍按正常触发规则处理。

---

## v3.18.5 会话恢复、消息投递与并发持久化修复

本版本集中修复聊天续接、消息发送和后台任务在切换会话、取消、断线、重启及写入失败时的状态错乱：保留已经完成的投递与提交，避免重复回复、旧响应覆盖新操作，以及界面显示成功但数据尚未保存的问题。

- 聊天恢复与历史一致性：WebChat 只有在任务收尾、历史落盘并释放会话占用后才确认完成，创建任务失败会撤销占用，删除会话与接收新任务按顺序处理。完整任务快照保留正文、工具调用与嵌套 Agent 时间线，Chat 客户端修复断线续接、旧版事件重放和分页恢复；离线期间已经完成的会话也会刷新，旧连接、旧会话和旧请求的迟到结果不会覆盖当前状态。
- WebUI 与客户端交互：修复切换会话后发送归属错误、旧轮询重复追加正文、迟到历史清空刚发送的消息，以及发送失败覆盖后续草稿的问题。保存连接配置时暂停请求，将未完成上传标记失败并忽略迟到结果，旧缓存迁移失败保留原数据；日志、工作流、表情包编辑和微信登录弹窗隔离各自请求，刷新与翻页保留未保存的编辑。恢复配置失败会保留表单并显示错误，不再误报恢复成功；登录凭据刷新串行执行，避免并发刷新相互失效。
- 消息投递不再被后续故障误判：微信按每次服务端确认及时记录已发送状态，支持展开嵌套转发；历史、附件登记或使用统计失败不会把已送达内容当作未发送。分片或批量发送已有部分成功、或投递结果无法确认时，微信、抖音、JM 等业务降级不再重发整条内容；仍保留对明确未投递内容的降级。令牌失效、会话暂停、配置错误及明确的连接前失败保留原异常，不再误标为可能送达；认证问题不触发拆分消息的结构降级。微信帐号变更与客户端启停串行，OneBot 重连不再等待消息处理任务阻塞；arXiv 去重按实际平台与投递地址隔离。
- 配置保存与热更新：整体保存、增量修改、恢复、模板同步和密码更新共用原子写入顺序，同一时刻的备份不会互相覆盖；取消请求会等已开始的写入与必要更新完成。热更新失败可以重试，监听器重启会补读停止窗口内的修改，连续调整轮询间隔不会留下多个监听任务或继续使用旧间隔。内存构建配置不再意外读取本地文件，损坏的 TOML 即使使用 `strict=False` 也会明确报错。
- 停止与取消：停止 Bot 先关闭新任务入口，等待已接收的回复、后台任务和持久化收尾，再关闭模型队列与消息通道。新增 `[webui].stop_timeout_seconds`（环境变量 `WEBUI_STOP_TIMEOUT_SECONDS`），**默认 `0` 表示等待自然结束，正整数才会在对应秒数后强制终止**；停止按钮、关闭 WebUI 和更新前停止共用此规则。取消模型请求会同步清理排队及重试任务，普通群聊队列裁剪保留已启动调用所依赖的子请求。新增 `[core].group_llm_queue_max_pending`（默认 `128`，支持热更新），每模型普通群聊 LLM 等待队列满时明确拒绝新请求并清理其等待状态，保留已接收任务与重试；这是排队准入限制，不限制在途调用或总内存，过载时普通自动回复可能结束而不发送消息。
- 连续消息与工具状态：已经回复完成的投机批次及时结束，后续消息开启新批次，避免把旧输入再次回复；批次取消只作用于对应任务，不会误伤独立的 @ 或拍一拍回复。`task_progress` 在多轮工具调用间共享，技能热重载保留在途统计；多模态分析缓存使用完整媒体来源、类型与补充指令，避免长链接或 data URL 前缀相同而串用结果。
- 记忆与知识库：长期记忆和会话数据在落盘成功后才发布新状态，取消会等待已开始的提交，写入失败不会让内存与磁盘各自保留不同版本。知识文件替换先完成新内容读取、嵌入和写入，再清理旧索引；读取、嵌入或新块写入失败时保留旧索引供重试。侧写昵称刷新与史官跳过合并时也会补齐检索索引，索引失败不再提前确认完成；记忆时间筛选统一比较含时区与不含时区的时间。
- 表情包生命周期：重分析不会覆盖期间的人工编辑、恢复已删除内容或影响同 UID 重新入库的记录；停用、删除与附件缓存失效保持一致，搜索不会返回已停用条目。使用统计失败保留发送成功结果，容量清理跳过刚置顶或修改的候选，删除失败保留可重试记录；异常退出遗留的处理任务会在后续轮询中恢复，正在执行的任务不会被重复调度。
- 自动化流程：持久化按顺序完成，取消不会让旧快照覆盖新状态；嵌套并行循环只合并本轮修改的变量，避免覆盖同级节点刚产生的输出。`loop.times.count=0` 正确跳过循环，旧存档的 `count:null` 兼容默认次数；新建、更新与启用任务仍严格拒绝负数、布尔值、字符串及 `null`。
- 文件与附件：统一解析本地 `file://` URI，保留中文、空格及原始路径中的百分号；CQ 参数转义与解码保留链接里的逗号、方括号和实体文本。HTTP 压缩响应按传输字节校验完整性、按解压后大小执行容量限制。JM、Bilibili、arXiv 下载及 Python 执行目录在取消后等待后台文件操作结束再清理；JM 配置的会话目录生效，畸形输入和单章异常不再拖垮整次处理。侧写路径与归档解压目标限制在各自目录内，缓存清理拒绝符号链接目录，TAR 解压启用安全过滤。
- 原生显示与连接：附件下载以独占方式创建文件，避免覆盖同名文件；图片仍显示时保留其 Blob，代码高亮失败回落纯文本，生产构建拆分体积并保留完整语言支持。Console 迁移旧连接时保留协议与 IPv6 地址，Android 生命周期监听即使延迟注册也会在退出后释放。恢复应用时保留刷新途中刚获确认的新任务，同一任务不会重复建立在途 SSE 订阅；迟到旧句柄会关闭，避免覆盖当前订阅或在取消后泄漏。
- 部署与维护：部署向导中断不再继续写配置，备份名称不冲突，IPv6 服务地址正确加括号；容器模式为 Python 解释器映射宿主 Docker 可见的共享目录，LxMusic 配置变化会触发容器重建。`restore_profile.py restore` 现在同时恢复侧写并同步检索正文与向量，失败后可用 `sync` 补齐，**执行前须停止机器人及其他写入进程**。重嵌入的 `--dry-run` 在临时副本上读取，不修改源向量库，但仍会调用嵌入 API；侧写恢复的 `--dry-run` 不写盘、不调用模型。版本脚本支持失败后重跑，补齐全部版本文件与锁文件，并将此前已修改的版本目标纳入提交。

---

## v3.18.4 添加宣传片链接

在 README.md 中添加了宣传片链接。

- 添加了指向宣传片的链接。

---

## v3.18.3 JM 本子改为一章一份 PDF 打包 zip

本版本把禁漫自动提取的交付物从「整本一个加密 PDF」改成「**每章一份加密 PDF**，统一密码打包成一个**无密码 zip**」：多章节本子不再需要一本几十上百 MB 的单文件才能翻开，zip 解压后按文件名就是阅读顺序。

- 交付结构：`JM<车号> <标题>.zip`（zip 本身不加密，不需要密码）内部是 `JM<车号> <三位章节序号>[ <章节标题>].pdf`，序号取自服务端章节 `order`、补零排序，服务端没给标题的章节只留序号；每章都用同一个随机 8 位密码做 AES-256 加密，密码节点改为写「zip 内所有 PDF 的解密密码（8 位）：…」，避免用户以为 zip 要密码。
- 体积语义改为**单章**上限：`[jm].max_file_size` 改名为 `[jm].chapter_max_file_size`（默认仍 100MB，`0` 不限、`<0` 回退 100），超限只跳过那一章、其余章节照常打包，信息节点会写明「N 章未打包」；**旧键 `max_file_size` 已失效并回退默认值**，请改用新键。zip 总体积随章节数增长、不再受配置约束。
- 逐章组装取代整本组装：每章页面在该章写完 PDF 后即可释放，峰值内存 ≈ 一章页面 + 已完成章节 PDF；不再有「整本源图字节累计超限就中止整本」的预判。所有章节都没能出 PDF（全部超限或没有下到任何页面）时，仍只发「本子信息 / 状态」两个节点。
- 发送与投递语义不变：zip 依旧不进合并转发，转发之后单独发一条文件消息（转发里的文件在 QQ 客户端下载会失败）；转发被明确拒绝才降级为「信息 / 密码」两条普通消息；`delivery_uncertain` / `file_transfer_error` 不降级重发，zip 此前从未发出所以照常单独发送；密码始终不进历史摘要。
- `jm_book` 工具的 `output_mode=uid` 维持现状（所有章节合成**一份未加密 PDF** 注册为附件 UID，供 `file_analysis_agent` 解析），只有它与其它的下载入口共用新的单章体积上限校验。

---

## v3.18.2 禁漫列表查询工具

本版本给 `info_agent` 新增 `jm_search` 工具：AI 可以直接查询禁漫本子列表（关键词检索 / 分类浏览 / 日周月排行），拿到车号后再由主 AI 的 `jm_book` 取详情或 PDF；工具本身只查列表，不下载也不发送。

- 新增 `jm_search` 工具（`src/Undefined/skills/agents/info_agent/tools/jm_search/`）与领域层 `src/Undefined/jm/searcher.py`：`mode=search` 关键词检索、`mode=browse` 分类浏览（不需要关键词）、`mode=ranking` 日/周/月排行，三种模式共用 `genre` 大分类与 `page` 翻页；返回车号（`JM<数字>`）、标题、作者、分类与更新时间，`n` 默认 5、上限 20。
- 筛选参数：`target`（站内/作品/作者/标签/角色）、`sort`（最新/观看/图片/点赞/评分/评论）、`time_range`（`all`/`day`/`week`/`month`，`mode=ranking` 时表示日榜/周榜/月榜，`all` 等同 jmcpy 默认的周榜）、`genre`（同人/单行本/短篇/汉漫/美漫/3D/英译站等）与 `sub_genre`（中文/日文/CG 等）；副分类必须与 `genre` 同时给出，且只有网页端接口支持，网页端被反爬拦截时直接返回失败原因。
- 参数校验与提示：`mode=search` 必须提供 `msg`（至少 2 个字，纯数字车号会直接定位到该本子），`mode=browse` / `ranking` 带关键词会被拦下并提示改用 `mode=search`；`ranking` 固定按观看数排序，显式传其它 `sort` 时提示改用 `browse`；非法枚举值回显可选值。
- 结果表头写明模式与生效筛选（如 `🏆 禁漫日榜（同人 / CG）`）；分类页与排行榜不返回总数，这类结果只提示「需要更多结果时可用 page=N+1 继续」，只有确实知道总页数时才说「还有更多」。
- 工具仅 `info_agent` 可见（不带 `callable.json`），域层通过 `skills/shared.py` 桥接；查询复用 `[jm]` 的代理、`request_timeout` 与 `session_dir`，且**不受** `[jm].auto_extract_enabled` 影响——该开关只约束自动提取管线。

---

## v3.18.1 JM 本子文件改到转发外发送

本版本修复禁漫自动提取的加密 PDF 在合并转发节点里下载失败的问题：转发退回「本子信息 / 解密密码」两个节点，PDF 改为转发之后单独发一条文件消息。

- 加密 PDF 不再放进合并转发：转发节点里的文件在 QQ 客户端下载会失败，改为紧随转发之后单独发送（群聊走群文件上传、私聊走私聊文件），独立文件消息可以正常下载；群聊下同一个 PDF 仍会出现在群文件列表里。`build_forward_nodes()` 因此不再接收 PDF 路径，没有 PDF 时依然是「本子信息 / 状态」两个节点。
- 转发与文件分离后的投递语义：转发被协议端**明确拒绝**时退化为「信息 + 密码两条普通消息」，文件照旧单独发送；转发遇到「投递结果未确认」（`delivery_uncertain`）或「文件传输错误」（`file_transfer_error`）时不重发转发与信息/密码（转发可能已经送达），但文件此前从未发出、不算重复投递，仍会继续单独发送，否则整本下载白跑。文件自身投递结果未确认时直接上抛不重发，普通失败时补一条「PDF 上传失败」提示（这条提示写入历史，转发投递未确认时提示里也不会声称信息与密码已经送达）。
- 发送状态与历史摘要同步：状态前缀改为「已发送合并转发 / 合并转发被拒，已改为普通消息发送信息与密码 / 合并转发投递结果未确认」+「PDF 文件已单独发送」或「PDF 文件发送失败」；写历史时摘要只说「PDF: 加密文件随后单独发送（…，密码见转发节点）」——这条摘要随转发落地、此时文件尚未上传，不能提前声称已发送，文件真正发出后由 `send_group_file` 自己补一条 `[文件] …` 历史记录。密码仍然只出现在转发节点里、不进历史。

---

## v3.18.0 JM 漫画自动提取

本版本新增禁漫自动提取管线：消息里出现 `JM` 车号或禁漫链接时，自动获取本子详情、把全部章节合成为一个带密码的 PDF，以「本子信息 / 解密密码 / PDF 文件」三节点合并转发发送（文件只放在转发里，群聊下同时进入群文件列表），并新增与 `arxiv_paper` 同构的 `jm_book` 工具供 AI 按需取详情或附件。功能默认关闭，密码随机生成且不写进历史。

- 新增 `jm` 自动处理管线（`src/Undefined/skills/pipelines/jm/`，`order = 12`）与 `src/Undefined/jm/`（车号解析、jmcpy 客户端设置、整本下载合成、合并转发发送），依赖新增并固定到 `jmcpy>=0.1.3`。
- 触发规则：`JM` 前缀加 5–8 位车号（`JM1114751` / `jm 1114751` / `jm:1114751` / `jm-1114751`，大小写不敏感），以及主机名含 `18comic` 或 `jmcomic` 的链接（`/album/<id>`、`/photo/<id>`、`?id=<id>`），QQ 分享卡片里的链接同样解析，车号与链接混排时按原文出现顺序取（默认只取第一个）；分享卡片结构异常（`data` 不是对象、JSON 损坏）只跳过该段，不影响同一条消息里其它段落的检测。前缀必须落在词边界上（`xxjm1234567`、`t.me/jm1234567`、`video_jm1234567.mp4` 都不触发），数字后不跟数字（9 位以上不会被截成 8 位）；裸数字不触发，避免群号、时间戳误报。
- 下载与合成：按章节 `order` 顺序逐章下载（`[jm].max_chapters` 可限制），`decode=False` 取服务端原始字节无损落盘，自己解扰后每页只编码一次 JPEG（`[jm].image_quality`，色度 4:4:4）并直接作为 PDF 图像数据；页尺寸统一按 `[jm].pdf_dpi` 换算（页宽 = 像素宽 ÷ DPI × 72），页像素始终不缩放，画质上限由站点源图分辨率决定。不再复用 `jmcpy.imaging.write_pdf`：jmcpy 的下载 API 一章只能产出一个 PDF，而这里要把多个章节合进同一个文件；`jmcpy>=0.1.3` 修掉了追加页退回默认 72 DPI、同份 PDF 内页面尺寸不一致的问题，并把页内 JPEG 色度采样默认值改成 4:4:4。
- 逐页容错：单页解码失败只跳过该页并计入「下载失败 N 页」，其余页照常出 PDF，全部页失败才算空结果；动图（`.gif`）不做分块还原，与 jmcpy 的 `UNDECODED_SUFFIXES` 语义一致。
- 体积语义：`[jm].max_file_size` 先按各章节原始图片累计预判并停止下载，组装时再按**编码后字节**累计复核，超过即提前中止、PDF 不落盘；因此它只是近似内存上限（JPEG 重编码可能比源图更大）。超过上限或没有下到任何页面时只发信息与状态两个节点，不发密码与文件，且信息里不展示 PDF 大小。
- 发送结构固定为三个节点：本子信息（车号、标题、作者、章节数、标签、观看/点赞、页数、大小、简介预览，末行是可直接复制的 `JM<车号>`，不再输出站点链接）、PDF 解密密码（每次随机生成 8 位，字母表去掉 `0/O/1/l/I` 等形近字符）、PDF 文件（本地合成后随转发上传）。密码只出现在转发节点中，写入历史的摘要只说「密码见转发节点」，后续 AI 轮次不会复述密码。
- 文件只放在转发里，不额外发独立文件消息：群聊下 NapCat 会把它作为群文件上传（`isGroupFile`、`busid=102`，元素里带 `fileId` / `fileMd5` / `fileSha1`），节点里的文件可以直接下载，同一个 PDF 因此也会出现在群文件列表里。
- 投递语义：「投递结果未确认」（`delivery_uncertain`）与「文件传输错误」（`file_transfer_error`）不降级重发，直接上抛调用方——这两种情况下转发可能已经送达，换个 action 再发会造成真实重复投递；只有协议端明确拒绝才退化为「信息 + 密码两条普通消息 + 独立文件消息」（此时文件没有别的入口），该路径的密码消息写历史时只记「PDF 解密密码已单独发送」，上传也失败时再补一条不写历史的提示。
- 失败与资源：车号不存在或接口不可用时发送一行 `JM 提取失败：<原因>` 并记录异常类型与堆栈；整本下载跑在模块专用线程池（同时最多 2 本）而不是事件循环默认执行器；任务目录在成功、超限、空结果与下载抛异常四条路径上都会清理；被取消时线程仍在写盘，改为等它跑完再删，不留下残留原图或未加密 PDF。
- 新增 `jm_book` 工具（`src/Undefined/skills/tools/jm_book/`，与 `arxiv_paper` 同构）：`output_mode=send`（默认，等价自动提取）、`uid`（只下载并注册**未加密** PDF 附件 UID，不发送消息，供 `file_analysis_agent` 用 `extract_pdf` / `describe_pdf_page` 解析）、`info`（只返回标题/作者/章节/标签/观看点赞/简介与链接，不下载）；`callable.json` 把它共享给 `file_analysis_agent`，后者提示词里加了「车号/链接 → 先 `jm_book(output_mode="uid")`」的规则。
- 新增 `[jm]` 配置段：`auto_extract_enabled`（默认 `false`）、`use_proxy`、`auto_extract_group_ids` / `auto_extract_private_ids`（空时跟随全局 access）、`auto_extract_max_items`（默认 1，上限 5）、`max_file_size`、`max_chapters`、`pdf_dpi`、`image_quality`、`download_concurrency`、`request_timeout`、`image_timeout`、`session_dir`（jmcpy 配置目录，可复用已保存的登录态）；`[jm].use_proxy` 支持环境变量 `JM_USE_PROXY`。

---

## v3.17.2 侧写有序合并

本版本修复群聊与用户侧写并发更新时的乱序覆盖：同一实体按史官任务入队顺序逐次合并，每次都基于前一次提交后的完整侧写；不同实体继续并发处理，QQ 与绑定的 iLink 私聊也遵循同一用户顺序。

- 侧写按实体有序更新：同一群或同一用户的后续任务，必须等前序完成侧写文件、向量与完成进度的提交后，才读取当前侧写并构造合并上下文。史官直接收到完整侧写快照及更新时间，`read_profile` 读取当前目标时也返回本轮快照，避免模型基于旧正文覆盖刚合并的信息。顺序以史官入队为准，不取决于原始消息到达或模型响应的先后。
- 不同实体保持并发：事件改写与入库继续并行，等待同实体前序的任务不占用 `max_concurrency` 名额，其他群和用户可继续合并。群侧写与用户侧写分别调度，一条任务的用户目标尚未轮到时，已经就绪的群目标可以先执行；群号与 QQ 号即使相同也互不阻塞。
- QQ 与 iLink 共用用户顺序：QQ 私聊、群聊中的用户观察和绑定的 iLink 私聊，统一按任务入队时保存的逻辑 QQ 号合并侧写。微信帐号别名、原生 ID、投递地址及之后的改绑，不会改变已入队任务的归属与顺序。
- 失败恢复保留进度：修复侧写异常被吞掉后任务仍被标记完成的问题，读取失败不再当作“暂无侧写”，模型既未有效更新、也未明确跳过时进入重试。自动重试保留原顺位并跳过已完成阶段和目标，重试耗尽后才放行未完成实体的后续任务；停止与重启可继续未完成部分。外层取消可及时中断模型调用，已经开始的写入与进度提交仍须完成后才释放占用。文件已写入但后续提交失败时，重新读取实际存储继续合并，不假定此前写入已回滚。
- 收紧侧写写入范围：合并工具只允许更新本轮调度的实体，拒绝模型越目标写入；昵称同步的读取、修改及文件与向量写入使用同一实体锁，防止昵称刷新拿旧副本覆盖最新侧写正文。
- 兼容现有队列与数据：旧的未完成任务可继续处理，已有任务 ID、事件引用、侧写文件格式及查询接口保持兼容，表情包队列继续沿用原有处理流程。恢复入队顺序时容忍损坏文件，避免一条坏任务阻断所有新观察入队；调度仍保留对未完成任务的严格检查。已受历史乱序影响的侧写不会自动重建。

---

## v3.17.1 交付体积边界收敛

本版本收敛「内容一变大就发不出去」的两处交付边界：合并转发不再因为顶层节点塞满全文而被 QQ 拒收，长图不再因为页面自身更窄而右侧留白；同时补上图片消息段与 Agent 私有工具的静默丢失点。

- 长图宽度自适应：`layout=long` 时 `width` 改为**上限**，渲染前探测页面自身布局宽度（`html` / `body` 盒宽与后代最大右边界），比设定宽度窄时把视口收缩到「内容宽度 + 2 × `padding`」（下限 320），两侧不再留白。只在页面自己更窄时收敛，铺满视口的响应式页面（含 Markdown 模板）宽度与旧版完全一致；探测失败只记日志并保持原视口，不影响渲染本身。`[render].long_image_default_width` 语义随之变为上限，缓存键补上收敛参数。
- 合并转发预览收敛：NapCat packet 模式的转发卡片把**顶层节点**文本全部写进 `news` 预览，顶层文本量因此约等于卡片体积，约 14KB 会被 QQ 以 retcode=1200（`发送转发消息（res_id：… 失败`）拒收。`MessageSender` 在群聊与私聊发送前统一下沉：顶层直接文本合计超过 2000 字时，按文本量从大到小把节点内容改为 ≤1200 字的嵌套节点，嵌套节点段原样保留、不递归；发送被拒时以 error 级别记录节点数、顶层文本量、段数与图片数，便于定位。
- Bilibili 图文正文改为按单节点 1200 字（`format.NODE_TEXT_BUDGET`）与单节点 9 张图切分，节点名形如 `正文 1/12`；正文超过一个节点时整体收进顶层 `正文` 节点的嵌套内容，让卡片体积与正文长度解耦，不再出现「图文越长越容易被拒收」。未超预算时仍是单个顶层 `正文` 节点，结构与旧版一致。
- 图片消息段不再静默丢失：OneBot 图片段同时带 NapCat 的 `file` id 与可下载 `url`，先用 `get_image` 解析 `file`；解析失败或返回的既不是 HTTP URL 也不是本地路径时（典型是 NapCat 富媒体下载超时只给裸文件名），回落到段内 `url` 登记远程附件。
- 修复 Agent 私有工具全部无法加载：随包技能的 handler 模块名一律以真实包根 `Undefined/skills` 计算，`agents/<agent>/tools/<tool>/handler.py` 不再被算成不存在的 `Undefined.skills.tools.<tool>`；此前这些工具会在注册阶段被记入 `load_error` 并从 schema 中排除。不随包的目录（测试或外部注入）保持原有上溯规则。
- 裸数字不再误判为 Douyin aweme_id：只有不落在任何链接内的 16–25 位数字才算裸 ID，`bilibili.com/opus/933099353259638816` 这类链接里的数字不再让同一张图文链接同时触发抖音管线。
- 部署后的首次启动改为手动：`uv run deploy up` 在 `container` 与 `host` 模式统一写入 `[webui].autostart_bot = false`，并在输出里给出「填配置 → NapCat 扫码 → WebUI 点启动机器人」的顺序，避免容器一起来就连不上未登录的协议端；文件发送同时从 `url` 改为 `stream`（`[onebot].file_send_mode = "stream"`），不再依赖共享发送目录或 Runtime 下载地址。
- 文档重排：新增面向使用者的 [Docker 一键部署指南](docs/docker-deploy.md)（环境准备、向导选项、首次配置与 QQ 登录、远程访问、可选服务、日常管理与排查），README 与部署指南统一为「源码部署 → Docker 一键部署 → pip / uv tool」的推荐顺序，并补上镜像构建与维护说明。

---

## v3.17.0 容器化一键部署

本版本新增 `uv run deploy`：一条命令把本体、NapCat 与可选自托管服务编排成 Docker Compose，按部署模式自动对齐 `config.toml`、生成并复用凭据，最后输出全部管理入口与凭据；同时补上镜像的 CI 构建与多架构发布。

- 新增部署入口 `uv run deploy`（`up` / `down` / `status` / `logs`）。向导只问四件事：本体部署方式、额外部署哪些自托管服务、发布端口的绑定地址、是否拉取 NagaAgent 子模块；**默认不部署任何可选服务**，回车即「全不部署」（重跑时表示沿用上次选择）。`--yes` 走非交互默认值；`--dry-run` 只打印将写入的 `config.toml` 差异、生成的 compose/.env 与**将执行的命令**，不落盘、不建目录、不写备份。
- 两种部署模式：`container`（默认）把本体也放进 compose，镜像入口是 WebUI 并由它托管 Bot 进程（写入 `[webui].autostart_bot = true`）；`host` 只用 Docker 跑依赖服务，本体仍在宿主机启动。
- `container` 模式把**整个仓库目录**以可写方式挂到容器内的 `/data/Undefined`（`res/`、`img/` 只读覆盖同名目录，`deploy/data`、`deploy/logs` 嵌套为 `data/`、`logs/`）。`up` 写 `config.toml` 走「临时文件 + `os.replace`」原子替换，单文件 bind mount 绑的是替换前的 inode，容器会一直读旧配置而 compose 也不会因此重建容器；挂目录同时保证 WebUI 在线改配置（原地写）仍然可用。
- 地址与端口按模式对齐：容器内走 compose 服务名与固定的容器内端口，`--port` 覆盖的是宿主机发布端口——`[webui].port` / `[api].port` 与映射目标始终一致，`[onebot].ws_url` 不会被宿主端口污染；`host` 模式下本体自己就是监听方，端口跟随 `--port`。`up` / `status` 输出的入口地址取同一份解析后的端口（`host` 模式不发布本体端口，只看 `.env` 会把覆盖过的端口印成默认值）。`--port-bind` 默认只绑 `127.0.0.1`，`0.0.0.0` 只作监听语义、不会被写成连接地址。
- 凭据自动生成并复用已有值，重跑不会把已生效的 WebUI 密码、Runtime `auth_key`、NapCat token、SearXNG `secret_key`、Firecrawl 与 lxmusic2api 凭据换掉（`changeme` 与空值视为占位符，且占位值不会挡住下一个来源）。`[webui].password` 与 `[api].auth_key` 以 `config.toml` 里已生效的值为准（`.env` 只是留档，否则一份过期的 `.env` 会把用户手改过的密码改回去），其余凭据只认 `deploy/.env`；凭据文件权限 0600，`deploy/` 整体不入库。
- 写入面严格限定在服务拓扑：模型端、访问控制与提示词一律不碰。NagaAgent 相关**只写** `[features].nagaagent_mode_enabled`，`[naga]` 整节（`enabled` / `api_url` / `api_key` / `mode`）原样保留——既不清空已填的凭据，也不会关掉你自己开着的网关。
- NapCat 以 `MODE=ws` 作正向 WebSocket 服务端，端口与令牌由生成的 `deploy/napcat/ws.json` 只读覆盖镜像模板，容器每次启动重新写出；登录之后 NapCat 优先读账号级 `onebot11_<QQ>.json` 且没有 fs.watch，`up` 的输出会点名该文件并给出处置办法，不再一律报「已就绪」。
- 自托管服务：SearXNG 自带 `search.formats: [html, json]`（缺 `json` 时 `web_search` 会收到 403）并关闭入口对挂载目录的 chown；Firecrawl 拉起 api / playwright / redis / rabbitmq / postgres 五个容器，`USE_DB_AUTHENTICATION=false` 时不校验 key，管理界面只有 `/admin/<BULL_AUTH_KEY>/queues`；lxmusic2api 上游没有镜像，由本项目在 CI 里 clone 固定 commit 构建，pin 必须是完整 sha。
- `container` 模式下 `python_interpreter` / `code_delivery_agent` 通过挂载宿主 `/var/run/docker.sock` 走 DooD（不启 DinD），本体容器额外禁止提权；`down --purge` 会连同 `deploy/` 下的数据与凭据一并删除，不可恢复。
- 发布流程新增镜像构建：amd64 与 arm64 分别在原生 runner 上构建并按 digest 推送，再由合并任务生成 manifest list，产出 `ghcr.io/<owner>/undefined-bot:<tag>` 与 `undefined-lxmusic2api:<短sha>`，顺序在版本发布之前。GHCR 包首次推送默认为 private，拉取前需要 `docker login ghcr.io` 或把包改为 public。
- 部署过程本身按「失败可收拾」设计：`STATE.json` 在 `compose up` 之前落盘，任何失败之后 `down` / `status` / `logs` 仍然可用；镜像拉取超时按策略选择（首次部署用长超时）；NapCat WebUI 的容器内端口固定，覆盖宿主端口不会让它失联。

---

## v3.16.1 自托管服务部署依赖说明

本版本补齐部署文档中长期缺失的一块：除 Python 运行环境外，Undefined 还需要连接若干由部署方自行搭建的服务，此前这些依赖只散落在配置字段注释里，没有一处说明哪些是必需的、不部署会失去什么。

- 部署文档新增「需要一并部署的自托管服务（概览）」，明确四项服务的必要性与影响面：OneBot V11 协议端（NapCat / Lagrange.Core）为必需项，QQ 消息的收发完全由协议端决定；SearXNG 只影响内置 `web_search`；Firecrawl 默认关闭，可用官方 keyless、官方 + 自己的 API Key 或自部署实例；lxmusic2api 不部署时整组 `music.*` 工具隐藏。每项给出配置位置与官方部署说明链接，不重复上游安装步骤。
- 同一节补充宿主环境依赖：Docker（Code Delivery Agent，可 `enabled = false` 关闭）、FFmpeg（Bilibili 音视频合并、原生语音与微信侧 SILK 编码），以及本地子进程 MCP 服务器所需的运行时（`npx` 需要 Node.js，`uvx` 随 `uv` 一同安装，无需 Node.js）。概览放在源码部署的安装步骤之后、配置环境之前，pip/uv tool 部署同样适用。
- 配置文档在 `[onebot]`、`[search]`、`[lxmusic2api]` 对应小节补充部署前提与可选性说明，`config.toml.example` 同步补注 SearXNG 与 Firecrawl 的自部署提示。
- 首页 Release 下载速查压缩为一张三列表格（目标 / 文件 / 平台），去掉与正文重复的表述。

---

## v3.16.0 Bilibili 图文（opus）提取

本版本为 B 站内容自动提取补齐图文（opus / 动态）类型，命中图文链接后发送一次合并转发：第一条是图文元数据、第二条起是正文，文字与图片按原顺序混排，正文超长自动分段；正文里的图文与视频卡片各自成为嵌套转发节点；新增的 `bilibili_opus` 工具还支持按字数区间或关键词读取正文。

- 新增 Bilibili 图文自动提取管线。命中 `bilibili.com/opus/<id>`、`m.bilibili.com/opus/<id>`、`t.bilibili.com/<id>`、`b23.tv` 短链，以及 QQ 小程序与 news 分享卡片中的跳转链接后自动发送合并转发；与视频管线互不干扰，同一条消息同时含 BV 号与图文链接时两条管线各自发送。
- 转发结构与视频一致：第一条节点是图文信息（封面、标题、UP主、时间、阅读 / 点赞 / 评论 / 转发、原文链接），第二条起是正文。正文按单节点 4000 字切分（节点名形如 `正文 1/3`），不截断、不丢内容，图片作为消息段保留在原文位置并可与文本共处同一节点；正文为空时以占位文案说明。
- 正文里的卡片各自展开为独立节点：图文卡片再拉取一次递归展开，视频卡片真实下载视频文件并复用清晰度、时长、体积与超限策略限制且附带弹幕，链接、商品、直播、投票等其它卡片渲染为单个链接卡片节点。展开受 `opus_nested_depth`（默认 5 层）与 `opus_nested_max_cards`（默认 8 张）约束，超出边界降级为一行「标题 — 链接」；嵌套失败只降级该节点，不影响整条转发。
- 图文详情兼容两个接口与两种响应结构：优先 `x/polymer/web-dynamic/v1/opus/detail`，风控（`-352`）、旧版专栏或动态不可见时回退 `x/polymer/web-dynamic/v1/detail`（带 WBI 签名）。`modules` 为列表或字典（含 `major.opus.summary` 摘要）都能解析，段落覆盖文本、图片、分割线、块引用、列表、代码与链接卡片，富文本节点覆盖 @、表情、公式、话题与 BV / CV / 网页链接；指向自身的图文卡片不再被当作嵌套卡片，避免自引用递归。
- 新增 `bilibili_opus` 工具，`output_mode` 与 `bilibili_video` 对齐并额外提供 text 模式：`send` 发送合并转发，`uid` 把正文图片逐张登记为 `<attachment uid="pic_xxx"/>`（默认最多 9 张，单张失败不中断并逐条报告原因），`info` 只返回元信息，`text` 按字数读取正文。该工具已暴露给 `file_analysis_agent`，图文图片可直接做多模态分析。
- `output_mode=text` 支持起始字、结束字与关键词：默认返回前 1000 字（`limit` 上限 20000），`keyword` 返回命中区间（最多 5 处）与前后各 60 字上下文并自动合并重叠片段。返回头给出正文总字数与本次范围，未读完时提示下一段用 `start=N` 继续；关键词未命中、正文为空、`start` 超出范围都有明确文案，非法参数返回可读错误而不是静默截断。
- 新增 `[bilibili].opus_enabled`（默认开启，仍需 `auto_extract_enabled`）、`opus_max_items`（单条消息最多处理几篇图文）、`opus_nested_depth`、`opus_nested_max_cards`；群聊与私聊白名单复用视频侧的 `auto_extract_group_ids` / `auto_extract_private_ids`，旧 `config.toml` 不做改动也可直接运行。
- 图文转发与视频转发同样写入历史：实时 AI 上下文只看到 `forward_...` UID，需要内容时按层调用 `messages.get_forward_msg` 读取，不会因为一张长图文把上下文撑爆。视频与图文的数字缩写、时长、时间戳与 4000 字切分逻辑共用同一份实现，视频原有的提取行为不变。

---

## v3.15.0 按功能拆分 Embedding 配置与稳定性修复

本版本将嵌入模型配置按功能拆分，知识库、认知记忆与表情包可以共用默认模型或各自覆写连接、维度与指令；同时修复侧写并发合并丢失更新、Agent 技能无法加载、热更新静默失效、SIGTERM 停机缺失等多处影响长期运行的问题。

- `[models.embedding]` 保留为全局默认模型与默认参数，新增 `[models.embedding.features.<name>]`（`knowledge` / `cognitive` / `memes`）按功能覆写：`use_default` 整体继承默认表，也可按字段覆写连接信息、`context_window_tokens`、`queue_interval_seconds`、`dimensions`、`query_instruction` / `document_instruction`，`request_params` 与默认表按键合并。WebUI 配置表单同步支持覆写段编辑，`use_proxy` 的三态语义（继承 / 启用 / 禁用）改为下拉选择。
- 生效配置相同的功能复用同一个 Embedder 与发车队列，重排器全局共享，避免重复加载与重复排队。
- 修复嵌入指令前缀被剥离的问题：query / document instruction 与文本直接拼接，`"passage: "` 这类带尾随空格的前缀现在原样保留。
- 修复认知侧写并发合并丢失更新：同一实体的「读取 → LLM 改写 → 写入」整段互斥，后一个合并基于前一个已落盘的结果继续，不再互相覆盖。`ProfileStorage` 新增版本读取与恢复，恢复前自动把当前内容另存为新快照（恢复操作本身可回退）；新增 `scripts/restore_profile.py` 提供 list / show / restore 与 `--dry-run`，侧写回滚不再依赖手工复制文件。
- 史官 worker 新增并发上限 `[cognitive.historian].max_concurrency`（默认 4），以信号量与在途计数双重约束，不再无上限并发。
- 修复随包 Agent 的 handler 无法加载：handler 模块改按真实包路径导入，`code_delivery_agent` 等使用相对导入的 Agent 恢复可用；注册阶段即预导入全部 handler，失败项记录 `load_error` 并从 schema 中排除，主 AI 不再看到不可用的技能。
- 配置热更新失败不再静默：更新改为步骤表逐项执行，单步异常不中断其余步骤，失败项与「未完全生效」汇总以 error 级日志输出；异步热更新任务与配置回调的异常均会被记录。嵌入 / 重排模型配置变更加入需重启提示，避免热重载静默无效。
- 新增 SIGTERM 优雅停机：容器 / systemd / supervisor 停止时不再被直接终止并跳过落盘清理，SIGTERM 与 SIGINT 收敛到同一停机事件，取消连接任务并等待收敛；停机完成后恢复系统原有信号处理器。
- 修复消息队列重试上限口径分叉：coordinator 与 QueueManager 各用一套重试上限，热更新后两者可分叉，导致等待方在仍会重试时被误判为失败、或重试已耗尽后干等到 480 秒超时；现统一由 `resolve_effective_retry_count` 计算并与等待超时预算同口径。
- `scripts/reembed_cognitive.py` 支持维度变化迁移：检测到新旧向量维度不同时把新向量全部写入临时 collection，校验记录数后删除原库并原子换名，原库在迁移完成前保持不动，中途被杀可自动清理或从临时库恢复，记录不丢；`--dry-run` 不做任何写入。
- 依赖与配置清理：crawl4ai 与 langchain-community 改为必需依赖，删除「未安装则降级」的静默回退（crawl4ai 环境异常时启动降级为网页获取不可用并以 error 日志提示修复，不再让 Bot 启动崩溃）；移除零引用的死配置 `cognitive.historian.rewrite_max_retry`、无调用方的 `SecurityService.check_rate_limit` / `record_rate_limit`（限流由 rate_limiter 承担）与死依赖 imgkit、croniter。
- CI 补齐治理：工作流收敛只读权限、并发取消与任务超时，前端行为测试真实执行而非静默跳过，新增 Python 3.11 / 3.13 兼容矩阵，测试开启 65% 覆盖率门禁。

---

## v3.14.0 OneBot 本地文件三模式传输

本版本为 Bot 本地文件新增统一传输层，支持 `local`、`url`、`stream` 三种发送方式并按投递快照热更新；默认保持 `local` 兼容旧部署，跨文件系统发送可显式启用 Runtime 临时链接或 NapCat Stream 分块上传。

- 新增 `[onebot].file_send_mode`（`local` / `url` / `stream`）与 `[onebot].file_send_host`，环境变量为 `ONEBOT_FILE_SEND_MODE` / `ONEBOT_FILE_SEND_HOST`，WebUI 配置表单提供三种模式的下拉选择。两项均支持热更新，每次逻辑投递开始时取得独立快照，排队中与进行中的投递保持旧值。默认 `local`，旧配置及未显式指定模式的环境保持原有发送行为，`url` 和 `stream` 必须显式启用；`file_send_host` 仅用于 URL 模式，接受 IPv4、IPv6 或域名。
- QQ 本地图片、语音、视频、文件与嵌套合并转发中的媒体统一经过新传输层，覆盖 CQ 字符串与消息段数组，文件消息段缺少 `name` 时自动补全文件名；已有 HTTP/HTTPS URL、Base64 和协议端资源标识原样通过，展示文件名、附件 UID 与历史来源保持不变。
- `url` 模式复用 Runtime HTTP 监听，将本地文件复制为独立临时副本，新增 `GET` / `HEAD` `/api/v1/onebot/files/{file_id}?token=...` 路由：每个文件独立随机令牌、有效期 16 分钟、支持 Range 与重复读取；令牌只授权该文件，不能替代 `X-Undefined-API-Key` 调用其他 Runtime 接口；访问日志不记录查询串，正常停止清理本实例缓存，启动只回收本模块命名且已过期的遗留副本。删除源文件或切换发送模式不会提前使有效链接失效。
- `stream` 模式通过既有 OneBot WebSocket 按 64 KiB 分块上传并逐块等待确认，完成后独立请求并校验协议端路径、大小与 SHA-256；同一 Bot 的 Stream 文件投递串行，纯文本不等待上传锁；失败只重置未完成的 Stream，不调用清空临时目录的接口；不支持零字节文件。协议端不支持扩展时明确报错并提示改用 `local` 或 `url`，不会静默回退。
- 文件准备、实际发送与明确失败后的文件消息段回退共用 8 分钟预算，排队不计时；文件准备失败不计作已发送、不触发回退，也不会自动切换模式或重试上传。投递已发出但等待超时、被取消或连接中断时按结果未确认处理，禁止自动重发；`send_forward_msg` / `send_private_forward_msg` 纳入防重投递动作。
- 文件上传失败的回退收敛到统一调用入口：仅协议端明确拒绝时才改用文件消息段，且回退请求同样经过传输层准备；`FileTransferError` 不再被私聊与群临时会话回退、附件派发和 Bilibili 发送链路吞掉，消息类工具把包含模式与阶段的可展示说明直接反馈给模型。
- 加固日志与连接脱敏。WebSocket 客户端不再输出未经脱敏的 DEBUG 握手与原始帧，连接错误与 API 失败信息经脱敏后记录，新增 `chunk_data` 脱敏规则并修复脱敏替换未正确回填捕获组的问题；无法解析的消息只记录长度，接收循环停止时统一让挂起的请求失败退出，不再悬挂。

---

## v3.13.3 回复精简、群活跃度统计与图片预览修复

本版本减少对话中的重复解释，明确群成员活跃度统计的含义与数据范围，并修复 Chat 图片预览的键盘和焦点交互。

- 回复更聚焦本轮新增问题。将用户刚说过、明确确认过或追问中已展示理解的内容作为共同背景，减少定义、背景和步骤的重复说明；需要解释、总结、完整步骤或纠错时仍补齐必要内容，闲聊也保留自然回应。
- 明确群成员活跃度的三种统计口径：`member_list` 展示最近发言成员，`history` 按检索窗口内消息数排名，默认 `hybrid` 展示综合指标排行。最后发言时间缺失或为零时单独标为“未知”，不据此判断从未发言、潜水或当前在线；历史结果明确读取范围，避免将未检索到发言解释为整个窗口没有发言。
- 修复历史统计中的时间误判。历史模式的最后发言时间和同消息数排名均取自窗口内消息，避免混入成员列表的当前记录；跳过时间缺失、非法或越界的消息，不再补成当前时间后计入消息数、活跃天数和排名，继续兼容秒级、毫秒级及数值字符串时间戳。
- 完善 Undefined Chat 历史时间线的本地图片预览。支持 Enter / Space 打开、Tab / Shift+Tab 保持焦点在预览内，关闭后恢复到触发图片；修复关闭回调重复触发及重渲染打断焦点恢复的问题，并改善图片加载、失败状态和弹窗的无障碍语义。
- 统一前端检查工具链。WebUI、Console 与 Chat 升级至 Biome 2.5.10，迁移新版配置并适配代码规范与可访问性检查。
- 调整项目首页展示：新增 Undefined 9527 识别证图片并兼容 PyPI 展示，移除官方体验 QQ 入口。

---

## v3.13.2 前端依赖安全更新

本版本修复 Undefined Console 与 Undefined Chat 共同继承的 Nano ID 高危拒绝服务漏洞，并保持现有 Vite / PostCSS 依赖结构不变。

- 将两套应用锁文件中的传递依赖 `nanoid` 从 3.3.16 更新至官方修复版本 3.3.18，修复自定义生成器在长度为零时可能无限循环的问题（[GHSA-2v37-7h3g-55p8](https://github.com/advisories/GHSA-2v37-7h3g-55p8)）。
- 通过 PostCSS 现有语义版本范围正常解析修复版本，不新增顶层依赖或 npm override；Console 与 Chat 的 `npm audit` 均恢复为 0 项漏洞。
- Python 包、Undefined Console、Undefined Chat、Tauri 清单及各锁文件版本统一更新至 3.13.2，并同步 Release 版本校验与完整质量检查。

---

## v3.13.1 GitHub 仓库卡片头像修复

本版本修复 GitHub 仓库卡片在离线浏览器中无法加载仓库所有者头像的问题，并统一 GitHub 元数据与头像请求的代理语义；卡片继续保持离线渲染，不重新开放浏览器网络访问。

- 仓库所有者头像改为在渲染前通过现有 HTTP 重试链路下载并编码为 Data URL，卡片 HTML 不再引用远程图片地址；下载失败时显示占位图，不再生成浏览器破图。
- GitHub API、贡献者统计和头像下载统一使用 `proxy_scope="github"`，严格由 `[github].use_proxy` 决定直连或使用 `[proxy]` 地址，且不读取系统代理。
- 收紧头像资源边界：仅接受 GitHub 官方头像域名的 HTTPS 地址、常见栅格图片类型和不超过 2 MiB 的响应，同时复核重定向后的最终地址。
- 同步 README、配置模板与配置文档，并补充代理作用域、头像内联、不可信地址、非法媒体类型、大小上限和失败回退测试；Python 包、Undefined Console、Undefined Chat、Tauri 清单及各锁文件版本统一更新至 3.13.1。

---

## v3.13.0 条件驱动的自动化工作流

本版本将「定时任务」整体升级为条件驱动的「自动化 / Automations」工作流：消息与时间事件命中后按 DAG 执行工具、模板与 LLM 节点，可选择接管本轮 AI；WebUI 配套 Dify 式画布编辑器，旧定时任务数据在启动时自动迁移。

- 新的工作流引擎 `src/Undefined/automations/`：支持场景多选与 @ 专项消费，节点覆盖 tool / template / 三种 LLM，可自动派生 if-else 与 LLM 分支（分支选项即工具调用），循环次数默认上限 25 且可配置调大。运行时只写 `data/automations.json`；启动时若发现旧 `scheduled_tasks.json` 则自动转为新格式写入新文件，旧文件保留、不双写。
- 运行时由 `AutomationService` 取代原调度服务，时间 job 只携带 `task_id`；`/api/v1/schedules` 与 `scheduler.*` 随之下线，对外只剩 `/api/v1/automations` 与 `automation.*` 的增删改查加启停共六个工具。
- 工作流接入群聊、QQ 私聊、微信、拍一拍、入退群五类消息入口，都在 pipeline 之后、对应 AI loop 之前触发；`consume_ai_loop=true` 时等工作流完成并拦截该入口的 AI 回复，否则后台执行、立刻放行主 AI。core 的「是否处理消息」开关是硬前提：未过群聊 / 私聊门控或 `process_poke_message` 关闭时事件直接跳过，不做自动化匹配，拍一拍也不再写历史。
- 执行模型面向实时对话优化：无相互依赖的分支依赖就绪即并行，不再整波等齐（多上游仍 AND join）；消息触发的工具与 LLM 直接使用当前会话上下文，`send_message` 只填 `message` 即发往当前会话；工具节点自动注入认知记忆、知识库、表情包与附件注册表，避免已启用能力被误报未启用。
- 统一的变量系统：节点输出可存成命名变量供下游以 `{{名称}}` 引用；三种 LLM 还支持 `extract_vars`，把待抽取变量变成 `extract_<名称>` 工具由模型调用后写入；入退群事件会解析群名片 / QQ 昵称写入 `{{trigger.nickname}}`，入群欢迎预设直接可用。
- 管理能力完整开放：新增 catalog 端点与 CRUD，`POST /api/v1/automations/validate` 一次性返回全部问题；配置节 `[automations]` 支持热更新。
- WebUI 自动化页重做为 Dify 式画布编辑器：节点盘添加节点，先点出点再点目标即可连线，类型化检查器编辑参数；列表与画布上下两屏滚动切换，布局随任务保存；空白 LLM 白名单改为搜索点选。
- 运行默认放宽且全程可观测：事件类工作流默认不再冷却（`default_cooldown_seconds = 0`），并发与节点 / 工作流超时上限提高，空白 LLM 迭代上限放宽到 100；自动化各项配置只保留下限，不再有内置硬顶（如 `loop_max_iterations` 可任意调大）；自动化默认不拦截主 AI（`consume_ai_loop` 默认 `false`，新建与旧数据缺省一致），WebUI 新建同样默认不自动发送终值；事件匹配、时间触发、节点执行、出站发送与超时均有详细日志。

---

## v3.12.0 斜杠命令查询、四段侧写与对外发言边界

本版本让主 AI 能查询斜杠命令并按视角过滤，把用户/群侧写拆成评价、正文、锐评并改进 `/profile` 出图；同时收紧对外说话方式，避免客服腔、内部工具名和假装能改实现。安全模型在可重试 HTTP 错误时沿用现有重试次数。

- 主 AI 系统提示注入当前发送者可用的斜杠命令摘要；新增 `commands.search` / `commands.get`，默认查全集（纯文本匹配，不接 RAG），也可按群或用户视角过滤。介绍命令时注明权限，不代替用户发送斜杠命令。
- 侧写文件改为四段：`---元数据---评价---正文---锐评`。史官 `update_profile` 用评价、正文、锐评三个独立字段写入；锐评要毒、准、短，不能写成第二条评价；缺段、空段或格式不合规时必须重写，不能 skip。
- `/profile` 默认图片改为 YAML 键值表、独立评价块、锐评和 Markdown 正文；锐评紧挨评价、在长正文之前。
- 对外按 QQ 群友说话：单条消息少空行，禁止客服式接工单和「按你的要求改」；对方没先说内部工具名就不要抛。这些是自己调用的能力，只能填参数，实现来自开源仓库。闲聊默认不提起创造者或仓库所有者；被问及时说明开源协作，代码不一定全是仓库所有者写的。
- 需求明确时直接调用已暴露的工具，不再征求「要不要用工具」；不回复时只调用 `end`，禁止把闸门结论和规则自检发到聊天。
- 静默填写 `end.memo` 时，拒绝话术不再把发消息当成默认动作：该回则先发，不回则 `force=true`，禁止为通过检查去补发。
- 安全模型的注入检测、Naga 审核与注入回复遇到 HTTP 429/5xx 时按 `[core].ai_request_max_retries` 重试；注入检测在重试耗尽后仍失败则按检测到注入处理。

---

## v3.11.1 史官记忆质量与流式调用指标

本版本围绕认知记忆质量与 LLM 可观测性做了针对性优化：史官侧写以最新事实为准并克制膨胀，事件改写提炼为带时间锚点的独立事实，`end.observations` 只保留值得日后检索的写实内容；流式模型调用额外记录首字延迟与生成吞吐。

- 优化史官侧写合并。合并时注入当前时刻与旧侧写 `updated_at`，稳定特征冲突时以当前输入批次为准覆盖过时内容；时间只用于判断取舍，侧写正文仍禁止写入时序描述。
- 引导侧写克制扩写、合并去冗。同维度复述会合并或覆盖，边缘或一次性特征可省略，过长条目会压缩重组；不设硬字数，由提示词按上下文灵活判断。
- 改进史官事件改写。在绝对化（消灭代词、相对时间、相对地点）基础上，尽量把“谁说了什么”提炼为带时间锚点的独立事实（如“张三在某时改用了 Rust”）；言说行为本身才是要点、未兑现承诺、玩笑或无法核实时保留原意，并按上下文灵活判断而非套用固定模板。
- 收紧 `end.observations`。只写值得日后检索的写实实质事实，宁缺毋滥；禁止硬凑流程决策、否定清单、元评论或一次性闲聊碎碎念。无实质事实时用空数组，纯流水账写 `memo`。
- 为流式 LLM 调用记录 TTFT 与 TPS。`[API响应]` 日志与 `data/token_usage.jsonl` 在可计算时写入可选字段 `ttft_seconds` / `tokens_per_second`（吞吐按 `completion_tokens / (总耗时 − TTFT)`）；非流式调用只记录总耗时，不计算、不落盘这两项。

---

## v3.11.0 主 Prompt 本地自定义与 Tool Call 兼容

本版本将部署者私有的身份、权限与人格补充从仓库主 Prompt 中解耦，新增可热更新的本地文件插槽，让不同部署可以在不修改受版本控制提示词的情况下完成定制；同时补充 `function` / `parameters` 文本 Tool Call 封包兼容。

- 新增 `[prompt.file_includes]` 主 Prompt 本地文件插槽。支持在 `p0`、`p1`、`p2`、`p3` 与 `summary` 五个稳定位置分别插入一个 UTF-8 文件；空路径表示禁用，未配置的标记会从最终 Prompt 中移除。每次请求检查文件路径与纳秒级修改时间，未变化时复用缓存、变化时重新读取，配置路径修改沿用现有热更新链路。
- 完善本地文件加载边界。多个已配置文件并行读取，只展开一轮，不递归处理文件内的插槽标记；文件缺失、不可读或编码无效时记录警告并跳过，不中断主请求。相对路径以 Bot 启动工作目录为基准，并支持 `~` 用户目录。
- 分离公开项目信息与部署者私有信息。两份主 Prompt 只保留简洁的创造者说明以及 MIT 许可证、公开仓库地址等可分发元数据，详细身份与权限规则迁移到本地文件；`config/prompts/*.local.*` 同时加入 Git 忽略和 wheel/sdist 构建排除，避免私有文件被误提交或打包。README、配置示例、部署说明、架构和消息批处理文档同步补充定制方式与模型供应商可见性边界。
- 扩展文本 Tool Call 后备解析。兼容 `{"function":"end","parameters":{"memo":"...","observations":[]}}` 形式，并通用于其他当前可用工具；`parameters` 可以是 JSON 对象或编码该对象的字符串，也可与既有 `tool`、`name` 封包连续混排。恢复出的调用继续经过工具可见性、权限检查、原生执行与续轮回放，非对象参数及额外字段仍会被严格拒绝。
- 同步 Python 包、Undefined Console、Undefined Chat、Tauri 配置及 uv/npm/Cargo 锁文件版本至 3.11.0，并补充配置解析、热更新、模板同步、Prompt 约束、构建排除和主 Chat 执行链回归测试。

---

## v3.10.1 扁平 JSON Tool Call 参数兼容

本版本补充文本 Tool Call 后备解析对顶层平铺参数的兼容，解决部分模型未生成 `arguments` 封包时无法恢复工具调用的问题。

- 兼容 `{"tool":"end","memo":"","observations":[]}` 等平铺 JSON 工具封包；除 `tool` 外的顶层字段会按原有类型转换为工具参数，并沿用现有的原生 Tool Call 执行、权限检查与续轮回放链路。
- 保留 `arguments` 嵌套参数格式，并拒绝在同一封包中混用嵌套与平铺参数，避免参数覆盖和优先级歧义；同步补充单元测试、主 Chat 执行链回归测试与模型兼容文档。

---

## v3.10.0 音乐工具集与多模型 Tool Call 兼容

本版本新增基于 lxmusic2api 的完整音乐能力，并围绕多模型 Tool Call、消息交付、队列调度与上下文边界进行系统加固。主 AI 现在可以在不暴露底层下载作业的前提下完成歌曲检索、版本选择和音频交付；不同模型输出的多种文本 Tool Call 也能安全恢复为原生调用。

- 新增可选的 `lxmusic2api` 音乐工具集。通过 `[lxmusic2api]` 配置 `base_url` 与 `api_key`，支持环境变量、热更新和未配置密钥时自动隐藏全部音乐工具；提供歌曲、歌单、榜单、热搜、歌词、封面、评论、跨平台匹配和音频获取等 10 项面向用户的高层能力，不暴露下载任务等底层接口。部署与 API 配置参见 [lxmusic2api](https://github.com/69gg/lxmusic2api)。
- 完成结果驱动的搜歌与交付链路。搜索结果使用请求内有效的紧凑 `track_ref`，减少完整 Track 在模型上下文中的重复传输；AI 根据标题、歌手、专辑、版本与可用音质灵活选择结果，在用户未指定时优先可明确识别的原唱录音室版本和最高可用音质，无法确认时再询问。`music.get_audio` 负责准备附件或链接，普通音频由 `messages.send_message` 实际发送，并在历史中保留平台、音质、名称、作者、专辑、时长、格式、大小和回退信息；空成功流会被拒绝，文件后缀按最终 MIME/音质生成，WebUI 交付也会复用原附件 UID 与音乐语义元数据。
- 扩展多模型请求与文本 Tool Call 兼容。新增每模型 `thinking_param_enabled` 开关，默认启用且仅控制自动生成的顶层 `thinking` 参数，不影响 reasoning effort 或显式请求参数；兼容连续 JSON、XML 风格 `tool` / `tool_execution`、`function_calls`、`function=...` / `parameter=...` 以及顶层 `tool_calls` JSON 封包等常见非原生输出，并将安全恢复的调用规范化为原生消息，保留调用 ID、并行顺序、工具可见性与执行边界。恢复时仅剥离文本封包载体，Responses reasoning items 与 Anthropic 签名或加密 thinking blocks 会继续参与下一轮原生回放。
- 加固工具续轮与异常恢复。空白模型响应改走同一次请求的失败重试，未调用工具的响应在纠正续轮前记录原始内容；Tool Search 规范化工具标识符查询、明确“先搜索再调用”的续轮语义，并拒绝执行本轮尚未加载的工具。无法安全解析的文本封包仍遵循既有重试与原文回退路径。
- 优化消息投递可靠性。纯附件消息直接投递附件，不再额外发送空正文；对 NapCat / OneBot 已受理但结果不确定的超时，文本、附件和原生语音工具均按已尝试投递处理且不自动重发，私聊不会转入临时会话或遍历共享群回退。防重记录与 `mark_sent` 语义相互独立，后台播报不会误计作本轮用户回复，同时保留用户显式重试能力。
- 改进队列与后台稳定性。`queue_interval_seconds <= 0` 改为有请求即唤醒的事件驱动即时发送，不再空闲轮询；静默重试重新入队时同步唤醒处理器，避免空闲队列无限等待。正数配置继续按间隔扫描。同步修复认知史官清理空转，以及转发消息解析器返回非 awaitable 对象时的类型与运行时处理。
- 收紧当前输入、长期记忆与群聊收件人边界。当前消息批次和当前会话元数据始终高于历史记忆、旧任务和旧地址，工具或 Agent 返回后会重新核对本轮目标；群聊提示显式标注 `bot_trigger=mention|poke|none`，不再仅凭“你”、命令语气、技术相关性或管理员身份推断消息指向 Bot，也不会把批次中一次 @ 扩散到其他独立消息。最近历史会在当前批次入队前冻结为请求级深拷贝快照，避免慢速认知检索期间的新消息穿透到旧请求并诱发复读；批次自身按消息 ID 精确剔除，兼容交错群消息与投机重发。
- 优化工具调用彩蛋。虚拟 `tool_search` 可按各类模式参与调用提示；同一轮并行调用相同工具时合并为一条并显示 `xN`，减少重复消息。同步更新配置模板、README、架构、使用说明、模型兼容、认知记忆与 Tool Search 文档，并补充相关回归测试。
- 修复两个原生客户端的前端构建依赖安全告警。将 Vite 依赖树中的 PostCSS 锁定版本更新至 `8.5.23`，同步更新 Nano ID 至 `3.3.16`，消除 source map 自动加载可能造成任意 `.map` 文件泄露的路径穿越风险；两个客户端的 `npm audit` 均恢复为零漏洞。

---

## v3.9.1 修复大量写入的问题

本版本修复了微信长轮询导致的数据文件频繁写入。

- 添加了脏数据检查使得仅在数据改变时写入。

---

## v3.9.0 微信 iLink 私聊接入与统一消息路由

本版本将 Undefined 的实时会话能力从 QQ 扩展到微信，并围绕“逻辑身份与物理通道分离”重整私聊投递模型。微信用户可以复用既有 QQ 身份下的权限、历史、认知记忆和模型偏好，同时让回复、定时任务与媒体始终返回消息实际到达的通道；配套的登录管理、安全隔离和消息语义也形成了可完整使用的微信私聊链路。

- 微信私聊成为一等会话通道。Undefined 可直接管理 ClawBot / iLink 扫码登录和消息收发，无需 OneBot 在线或安装 OpenClaw 微信插件；文本、Markdown、图片、文件、视频、语音转写、输入状态及长消息均纳入现有对话流程。底层协议能力由独立的 MIT SDK `weixin-ilink-client` 承载，主项目继续负责身份、历史、权限和业务编排。
- 统一跨通道身份与投递。微信帐号可绑定逻辑 QQ 号，并通过规范化地址区分 QQ 私聊、微信私聊与群聊；模型选择、命令、自动管线、表情包、附件、消息合并和定时任务共享同一套身份能力，但始终按照当前物理路由发送，避免 QQ 与微信之间串线。原有目标参数继续兼容，并在与规范地址并用时校验一致性。
- 补齐完整消息语义。微信入站内容保留 Markdown 和 `<`、`>`、`&` 等字符的字面含义，混合文本与媒体在全量预检后按原始顺序发送，本地媒体路径不会泄露到正文；Bot 可通过统一工具把音频附件显式发送为 QQ 或微信原生语音，同时保留 WAV 等普通文件附件的下载语义；引用消息支持接收、历史恢复和同路由原生回复。微信转发会优先通过 SDK 的有界并发上传与保序 `item_list` 多项目消息投递，并在上游明确拒绝时回退逐段发送，附件登记及历史记录继续遵循现有消息体系的边界。
- 提供可运营的帐号管理与安全边界。WebUI 新增微信入口和完整的扫码绑定流程，Runtime / Management API 覆盖登录、刷新、验证码、启停、改绑、解绑、隔离与审计；一对一绑定、特权身份二次确认、未知来源隔离、敏感状态保护、二维码生命周期管理和异常退避恢复共同保证长期运行。同步补齐双语配置说明、架构与使用文档以及相关回归测试。
- 优化长期运行后的统计命令。`/stats` 按请求时间范围流式扫描 Token 记录，并通过归档时间边界跳过无关文件；图表在线程中串行渲染到请求独立目录，私聊优先整组投递，失败时保留纯文本摘要，避免大历史阻塞事件循环、缓存相互覆盖或媒体上传失败后完全无响应。

---

## v3.8.1 可配置长图渲染与浏览器运行时回退

本版本为 AI 渲染工具新增适合长内容发送的长图布局，可精确控制成图宽度与内边距；同时完善 Playwright 浏览器选择，在缺少内置浏览器时可使用已配置或系统安装的 Chrome / Chromium 完成渲染。

- 扩展 `render.render_html` 与 `render.render_markdown`。新增 `layout=long`、`width` 和 `padding` 参数；长图默认宽度为 900 像素、内边距为 28 像素，并可通过 `[network]` 配置统一调整。默认布局保持原有行为，避免影响现有调用。
- 优化长图版式与输出尺寸。长图模式移除页面外部留白和 Markdown 内容最大宽度限制，使正文填满指定画布；截图使用 CSS 像素缩放，最终图片宽度与请求的 `width` 一致，便于聊天平台直接预览和发送。
- 完善渲染浏览器选择。新增 `render_browser_executable_path` 配置；Playwright 内置浏览器缺失时自动探测系统 Chrome / Chromium，显式配置路径无效或其他启动错误仍会直接报告，避免掩盖真实故障。
- 收紧 HTML 渲染网络边界。BrowserContext 强制离线、禁用 Service Worker，并在上下文级终止全部网络请求，不再依赖可被 DNS 重绑定绕过的主机名预检；内联 CSS、脚本及 `data:` / `blob:` 资源仍可使用。LaTeX 同步收敛为本地 mathtext 渲染，复杂且不受支持的 TeX 不再等待外部 MathJax CDN。
- 加固渲染缓存与配置集成。缓存键纳入截图缩放和样式参数，避免不同布局错误复用缓存；同步环境变量、热更新边界、配置模板、部署与使用文档，并补充长图参数、缓存隔离、浏览器回退和实际渲染回归测试。

---

## v3.8.0 多协议 LLM SDK、推理回放与 WebUI 可用性

本版本重构生成模型请求层，统一 OpenAI Chat Completions、OpenAI Responses 与 Anthropic Messages 的 SDK 调用和配置语义，补全多轮工具调用中的原生推理载体回放，并修复 WebUI 配置编辑器与多行日志查询的可用性问题。

- 新增原生 Anthropic Messages 支持。`api_mode` 现使用 `openai.chat_completions`、`openai.responses`、`anthropic.messages` 三种规范名称；旧 `chat_completions` / `responses` 仍兼容并给出弃用提示。Anthropic 链路通过官方 `AsyncAnthropic` SDK 调用，支持系统提示、图片、函数工具、`tool_use` / `tool_result`、流式与非流式响应、usage 统计及错误归一化。
- 完善推理内容采集与原样回放。流式和非流式响应会保留 Chat 兼容接口的 `reasoning_content`、`reasoning_details`、`reasoning`、`encrypted_content`、`thinking`，Responses 的原始 reasoning output items 与 `reasoning.encrypted_content`，以及 Anthropic 的 `thinking` / `redacted_thinking` blocks；`reasoning_content_replay` 默认开启，续轮时按原顺序优先回传当前有效历史中的全部原生推理结构，仅在旧历史缺少原始载体时回退到可读 `reasoning_content`，关闭后不向上游回放这些内容。
- 统一 reasoning / thinking 参数语义。移除 `reasoning_effort_style`，运行时根据 `api_mode` 自动映射到 Chat 的 `reasoning_effort`、Responses 的 `reasoning.effort` 或 Anthropic 的 `output_config.effort`；`reasoning_effort` 继续接受自定义字符串，`adaptive` 与其他值均保持原样透传。Anthropic thinking 可在显式预算和 adaptive thinking 间切换，并校验预算与输出上限关系。
- 加固 OpenAI 请求与工具续轮。Chat Completions 采用广泛兼容的 reasoning / thinking 字段处理；Responses 支持合并 `request_params.reasoning` 的附加键、自动请求加密推理内容、`previous_response_id` 增量续轮及完整 output item 无状态回放，并只定向清理 SDK 展开的无效 function call 空字段，保留真实 item id、namespace 和显式值。
- 统一输出上限语义。OpenAI Chat / Responses 下，所有生成模型、后台协调任务及模型池条目的 `max_tokens` 设为 `0` 或负数时不发送输出 token 上限，交由服务端使用默认值；正数在 Chat 中发送为 `max_tokens`，在 Responses 中发送为 `max_output_tokens`。Anthropic Messages 按官方必填约束要求 `max_tokens > 0`，非正数会在请求发出前明确报错。
- 补齐模型与模型池配置能力。Chat、Vision、Security、Agent、Historian、Summary、Grok、Naga 等生成模型节及池内条目统一支持规范 `api_mode`、reasoning、thinking、推理回放、Responses 兼容、prompt cache、stream 与 `request_params` 配置；Grok 不再固定使用 Chat Completions。同步环境变量注册、配置模板、热更新解析和 WebUI 字段说明。
- 稳定 WebUI 配置编辑体验。配置分组保持固定纵向顺序并按可用宽度排布字段，长分组的标题与折叠入口保持可见；局部编辑、展开折叠和搜索不再造成分组跳动、控件消失或无关状态丢失，清除搜索后恢复用户原有折叠状态，并补充“全部展开 / 全部折叠”操作。
- 优化 WebUI 日志查询。按时间戳起始行聚合完整日志记录，关键词、等级与时间范围过滤均以整条记录为单位；命中多行 JSON、工具参数或异常堆栈任一续行时保留并展示整条日志。WebUI 默认加载行数由 1000 提升到 5000，历史日志、实时流和高亮行为保持一致。
- 同步配置、模型对接、OpenAPI、WebUI、认知记忆与 Agent 文档，并新增 Anthropic transport、推理回放、请求参数、模型池、配置编辑器和多行日志过滤回归测试。

---

## v3.7.1 WebUI Release 更新提示

本版本将更新流程从启动时自动拉取改为 WebUI 内的可控交互：页面登录后在后台静默检查最新正式 GitHub Release，仅在发现新版本时提示用户，并在明确确认后拉取对应 Release 标签并重启。

- 新增 WebUI Release 更新检查。鉴权成功后异步查询 `69gg/Undefined` 的最新正式 GitHub Release，不阻塞页面或主事件循环；后端提供 15 分钟缓存，并让成功或失败的并发请求共享同一个在途任务，概览页也可随时手动检查。
- 新增更新确认对话框。检测到新版本时展示当前版本、目标版本和 Release 链接，并提供“稍后”与“拉取并重启”操作；对话框作为全局 overlay 在 Landing 与 App 视图均可正常使用，同时补齐中英文文案、键盘焦点管理、移动端布局、错误与不可更新状态提示。
- 收紧自动拉取边界。仅允许官方 `origin`、本地 `main` 和干净工作区，确认前重新校验目标版本；更新时验证 Release 标签属于官方 `main` 且可从当前提交快进，再精确更新到该标签，避免拉取尚未正式发布的后续提交。
- 完善更新后的恢复流程。代码更新后同步子模块，并仅在 Python 依赖清单变化时执行 `uv sync`；依赖同步失败会取消自动重启，成功后恢复更新前的 Bot 运行状态并重启 WebUI。
- 加固更新请求生命周期。Release 更新操作设置 30 分钟总等待上限，重启任务由模块持有到完成，Bot 自动恢复标记统一写入仓库根目录下的 `data/cache/`；Release 外链仅接受 HTTPS 地址。
- 新增 `[webui].check_updates` 配置，默认开启并支持热更新；关闭后只停用页面打开时的自动检查，不影响手动检查。
- 移除 Bot 与 WebUI 启动阶段原有的无确认自动拉取和重启逻辑，更新行为统一由 WebUI 用户显式触发；同步更新配置模板、使用文档、Management API 能力声明及后端、前端和 Git 更新回归测试。

---

## v3.7.0 主 AI Tool Search 按需工具加载

本版本为主 AI 新增请求级 Tool Search：工具较多时不再必须把全部 function schema 一次性发送给模型，而是先提供基础工具、虚拟搜索工具和经过权限过滤的名称目录，再按模型实际需要从下一轮开始补充完整 schema。该能力使用普通 function tool 实现，可同时适配 Chat Completions 与 Responses，并保持子 Agent 现有私有工具集不变。

- 新增请求级 `ToolSearchSession`。启用后，主 AI 首轮只加载 `send_message`、`end` 等配置项指定的常驻工具与虚拟 `tool_search`；其余工具以稳定排序的 `<available_deferred_tools>` 名称目录注入。目录在会话权限与运行时功能过滤后生成，已加载集合在当前 `ask()` 内只增不减，新用户请求会重新建立最小快照。
- 支持精确选择与关键词检索。`tool_search` 接受 `select:tool_a,tool_b`、完整工具名、普通关键词和 `+必需词` 查询，可按工具名、参数名、工具描述与参数描述稳定评分；`max_results` 只能缩小配置上限，返回结果会区分新加载、已加载、未找到及是否截断。
- 加固逐轮 schema 扩展与执行边界。搜索命中的工具从下一模型轮开始可调用；同轮猜测未加载工具会被执行层拒绝，`end` 与其他调用同轮出现时仍按既有规则拒绝结束，所有 tool result 按原始 tool call 顺序回填，兼容 Responses 的严格调用链校验。
- 新增 `[skills]` 配置与热更新。`tool_search_enabled` 默认关闭，`tool_search_always_loaded` 默认 `["send_message", "end"]`，`tool_search_max_results` 默认 `5`；配置变更从下一次 `ask()` 生效。预取工具隐藏、保留名冲突、无延迟工具和功能关闭场景均保留安全回退，不会覆盖真实工具或重复执行预取。
- 同步 Prompt、配置模板、根 README、架构、使用说明、Skills 文档与独立 Tool Search 专题文档；新增搜索内核、主循环、预取、配置、Prompt、Chat Completions、Responses 状态续轮及 stateless fallback 回归测试。
- 修复 Console 前端依赖审计告警。将 Vite 的最低版本提升到 `6.4.3`，并刷新 `picomatch`、`postcss` 与 `nanoid` 锁定版本，消除开发服务器路径读取、glob ReDoS 和 CSS stringify XSS 等已知漏洞；`npm audit` 结果归零。

---

## v3.6.8 生图响应自动识别与 WebUI request_params 搜索修复

本版本修复 OpenAI 兼容生图链路对 `response_format` 的错误默认与解析依赖，并加固 base64 解码；同时修正 WebUI 配置搜索会把 `request_params` 结构化编辑器里的 key/type 控件单独隐藏的问题。

- 生图响应按 payload **自动识别**格式：`http(s) url` / data URL / `url` 内原始 base64 / `b64_json` / `base64`，不再依赖请求或配置中的 `response_format` 做解析分支。
- 停止默认写入 `response_format=base64`：仅当工具参数显式传入时覆盖；否则保留 `request_params` 中的值（若有），避免上游网关因默认格式不兼容而失败。
- 加固 base64 解码：`validate=True` 校验字母表，并用 PNG/JPEG/GIF/BMP/WEBP 魔数确认结果为图片，拒绝把错误文本当成功生图。
- 修复 WebUI 配置搜索：索引与过滤仅针对带 `data-path` 的表单项，嵌套 key/type 表单组不再被单独隐藏；`request_params` 编辑器占满网格宽度，搜索匹配时 key/type 仍可见。
- 同步配置文档与回归测试：覆盖 payload 解析回落、edit-form 默认值、base64 校验，以及 config search 对 request_params 嵌套控件的可见性。

---

## v3.6.7 Naga 会话级黑白名单

本版本将 Naga 启用粒度从进程全局细化到群聊/私聊会话：在总闸打开后，可按 `mode` 名单控制具体群与私聊是否启用 NagaAgent 提示词、相关 Agent 与外部网关能力，并保证提示词与工具暴露/执行结论一致。

- 新增 `[naga].mode`（`off` / `blacklist` / `allowlist`）及 `allowed_group_ids` / `blocked_group_ids` / `allowed_private_ids` / `blocked_private_ids`。`allowlist` 下空名单 fail closed（拒绝全部，比 `[access]` 更严）；未知 mode 拒绝。`[features].nagaagent_mode_enabled` 与 `[naga].enabled` 仍为进程总闸。
- AI 侧（NagaAgent 提示词与 `naga_code_analysis_agent` 工具 schema/执行）与外部网关（`/naga`、绑定、回调投递）共用同一套会话策略；私聊 superadmin 默认绕过私聊名单；群聊无 superadmin 绕过。
- 每轮请求按会话同步切换：放行时使用 `undefined_nagaagent.xml` 并暴露 Naga Agent，拒绝时回退默认提示词并隐藏/拦截该 Agent。
- 兼容旧字段 `allowed_groups`（合并至 `allowed_group_ids`；未写 `mode` 时自动 `allowlist`）。策略拒绝时投递返回 `naga policy denied`。
- 同步配置模板、文档（configuration / slash-commands / naga 契约 / access-control）与策略、命令、Runtime API、提示词/工具回归测试。

---

## v3.6.6 抖音视频提取与媒体信息模式

本版本把抖音视频纳入自动提取、工具调用和文件分析链路：可识别短链、长链与 aweme_id，下载并发送视频合并转发，也可只返回附件 UID 或元信息。同时补齐 B 站与 arXiv 工具的信息模式，并加固抖音真实视频地址探测。

- 新增 Douyin 视频链路。新增 `douyin` 模块与 `douyin_video` 工具，支持抖音短链、`douyin.com/video/<id>` 和裸 aweme_id 解析，可按 `send` / `uid` / `info` 输出发送合并转发、注册附件 UID 或返回视频标题、作者、时长、简介等信息。
- 接入抖音自动处理管线。普通消息命中抖音链接或 aweme_id 后，可按 `[douyin]` 配置自动下载并发送两节点合并转发；支持独立代理开关、时长与文件大小限制、清晰度探测顺序、群聊/私聊白名单和单条消息处理上限。
- 加固抖音下载与真实视频探测。下载链路从 SSR share 页提取 `video.play_addr` token，再按清晰度探测 `aweme/v1/play/`；探测优先读取 `Content-Range` 总长度并按文件大小去重，ttid 获取失败时可回退直接请求 share 页，受限视频会返回更明确的过滤原因。
- 扩展媒体工具信息输出。`bilibili_video` 与 `arxiv_paper` 新增 `output_mode=info`，可只获取视频或论文元信息而不发送/下载附件；`file_analysis_agent` 提示同步覆盖抖音、B 站和 arXiv 的 `uid` / `info` 使用方式。

---

## v3.6.5 Firecrawl 搜索、代理作用域与热更新连接修复

本版本聚焦联网能力与出站配置治理：`web_agent` 新增 Firecrawl 搜索提供商和搜索优先级控制，代理配置从全局开关收敛为模型与功能段独立启用，并修复配置热更新时旧模型连接可能被提前关闭的问题。

- 新增 Firecrawl 搜索。`web_agent` 可按 `[search].priority` 在 Grok、Firecrawl 与 SearXNG 间排序；未启用的搜索工具会从工具 schema 隐藏，Firecrawl 支持 API Key、base URL 与 keyless 模式。
- 收敛代理配置。`[proxy]` 仅保存 `http_proxy` / `https_proxy`，是否走代理改由模型、搜索、附件、渲染、消息、Bilibili、arXiv、GitHub、Naga 和 API callback 等作用域的 `use_proxy` 独立控制。
- 修复模型热更新连接生命周期。清理模型客户端缓存时会延迟关闭仍在使用的 HTTP client，避免流式、检索或并发请求在热更新期间被提前断开。
- 同步配置解析、文档与测试覆盖。拆分模型配置 parser，补充 Firecrawl 开关兼容、代理环境变量映射、作用域代理与 LLM 代理回归测试。

---

## v3.6.4 可选系统信息注入

本版本新增了默认关闭的系统信息 Prompt 注入能力。

- 新增 `[prompt.system_info]`：可按 OS、Runtime、主机名、CPU、内存、Swap、磁盘、网络、进程和 uptime 控制展示，采集失败时跳过单项，不影响 Prompt 构建。

---

## v3.6.3 合并转发快照、附件 UID 分析与 Release 下载说明

本版本聚焦合并转发在协议端不可二次读取时的可用性：收到消息时先把可访问的转发树按会话保存为本地快照，后续工具读取优先复用快照，避免内层转发过期或回源失败导致 AI 看不到内容。同时补齐文件分析 Agent 对内部附件 UID 的直接解析能力，并澄清 Release 产物的下载选择。

- 新增合并转发快照缓存。消息预处理阶段会递归保存当前可访问的合并转发树到 `data/cache/forward_snapshots/`，保留实时上下文中的 `<forward uid="..."/>` 语义；快照按会话隔离，并合并同一转发的并发抓取。
- 改进 `messages.get_forward_msg`。工具支持 `forward_` UID 与原始 ID 优先读取本地快照，缺失时再回源 OneBot 并补写快照；协议端无法二次读取内层转发时，会返回明确诊断和可见原始字段，而不是只报空内容。
- 修复合并转发当前轮上下文重复。Prompt 构建在剔除当前消息历史副本时优先匹配 `message_id`，避免历史中的递归展开文本与实时 `<forward uid="..."/>` 在同一轮重复注入。
- 增强文件分析附件链路。`file_analysis_agent` 的 `analyze_multimodal` 可直接接收 `pic_` / `file_` UID，按当前会话作用域解析并本地化后再分析；Agent 提示同步明确不要改写或猜测附件 UID。
- 澄清 Release 下载选择。README 与部署、构建、App 文档补充说明：部署 QQ Bot 通常不需要下载 Release 客户端安装包，Console / Chat 仅作为远程管理或原生聊天的可选组件。
- 同步 3.6.3 版本号与测试覆盖。Python 包、Console、Chat、Tauri 与 lock 文件版本统一更新；新增合并转发快照、转发读取回退、多模态附件 UID 和当前消息去重回归测试。

---

## v3.6.2 合并转发 UID、表情包跟进与协调器清理

本版本继续收敛消息附件链路和协调器结构：合并转发可作为会话内 `forward_` UID 被 AI 按层读取和复用，表情包跟进策略更稳定，同时移除旧版协调器兼容模块，并完成 3.6.2 版本号同步。

- 新增合并转发 UID 语义。消息入口会把合并转发登记为 `<forward uid="forward_xxx"/>`，保留原始 OneBot forward id，避免在上下文中直接暴露裸 ID。
- 增强 `get_forward_msg`。工具支持传入 `forward_` UID，按分页读取节点；节点内图片、文件会注册为附件 UID，内层合并转发会返回新的 `<forward uid="..."/>` 供继续读取。
- 完善附件与 XML 处理。OneBot forward 段、合并转发内附件注册、合法 `<attachment>` / `<forward>` 标签保留和复读图片发送链路同步修复。
- 调整表情包回复策略。主提示词、NagaAgent 提示词和协调器提示统一要求“先文字、后表情包”，减少首条回复被表情包检索拖慢或覆盖正文的情况。
- 清理旧版协调器入口。删除 `services.ai_coordinator` 兼容模块，文档和测试改为引用 `services.coordinator.AICoordinator`，并补齐合并转发、附件、复读和 XML 回归测试。

---

## v3.6.1 Agent 路由收敛、文件分析增强与发版脚本修复

本版本围绕 Agent 职责边界和文件分析链路做小版本收敛：把 arXiv 论文分析从独立 Agent 合并到通用文件分析 Agent，让论文、PDF 页面视觉分析和视频附件获取都走统一的附件 UID 语义；同时修复版本迭代脚本重写 Tauri 配置格式导致 pre-commit 失败的问题，保证后续版本号同步、lock 文件刷新和自动提交流程更稳定。

- 合并 arXiv 论文分析职责到文件分析链路。移除独立 `arxiv_analysis_agent`，`file_analysis_agent` 现在可通过 `arxiv_paper(output_mode=uid)` 获取论文 PDF 附件 UID，并结合 `extract_pdf` 与 `describe_pdf_page` 完成文本和指定页视觉分析。
- 扩展媒体工具的附件输出能力。`arxiv_paper` 与 `bilibili_video` 新增 `output_mode=uid` 调用方式，可把下载或提取结果登记为当前会话附件，供后续 Agent 直接引用和复用。
- 明确 Agent 职责边界。更新代码交付、文件分析、信息查询、娱乐、总结、Naga 代码分析、Undefined 自查与 Web Agent 的 intro / prompt，减少项目问题、通用搜索、文件理解和代码修改任务之间的误路由。
- 补齐文件分析视觉工具与测试。新增 `describe_pdf_page` 工具及回归测试，覆盖 PDF 指定页截图/视觉描述链路；同步更新 arXiv、B 站发送器和工具注册测试。
- 修复版本迭代脚本的 JSON 格式漂移。`scripts/bump_version.py` 更新 JSON manifest 时只替换顶层 `version` 字段，保留 Tauri 配置原有格式，避免 `--commit` 触发的 Biome 检查因 `targets` 数组被重排而失败；脚本文档与单元测试同步覆盖该行为。

---

## v3.6.0 原生 Chat、WebChat 多会话与运行时管理增强

本版本把 Undefined 的“管理控制台内聊天”扩展为一套更完整的跨端聊天与运行时管理体系：一边新增面向桌面端和 Android 的原生 Chat 客户端，一边把 WebUI WebChat 升级为可长期使用的多会话工作台；底层则补齐 Runtime / Management API、任务续接、附件、命令、定时任务和发布构建能力。围绕这些入口，v3.6.0 也整理了 Agent 路由、认知记忆、附件标签和工程验证，让 WebUI、原生客户端和 QQ 侧共享更一致的运行时语义。

- 建立原生 Chat 产品线。新增 `apps/undefined-chat/`，以 Runtime 作为会话、历史、任务、附件和事件真源，提供多会话、历史分页、Markdown / HTML 渲染、代码高亮、附件上传下载、图片预览、命令面板、消息引用、主题、i18n、快捷键与移动端布局；桌面端和 Android 侧同步接入受控请求、密钥保存、文件上传、生命周期恢复和 HTML 预览等原生能力。
- 升级 WebUI WebChat 的长期使用体验。WebChat 从单一调试入口升级为多会话聊天工作台，支持持久化会话、旧历史迁移、标题生成、后台 job、事件续接、任务取消、重试复用、工具 / Agent timeline 回放、附件与引用体验，以及更完整的 Markdown、代码块、安全 HTML 和图片展示能力。
- 补齐 Runtime 与 Management API 的客户端合同。Runtime 新增聊天会话、后台任务、附件、命令元数据和定时任务等接口；Management API 对这些运行态能力提供统一代理，使 WebUI、桌面端和 Android 客户端可以只连接一个管理入口，并安全复用后端注入的 Runtime 鉴权。
- 扩展运行时管理能力。WebUI 新增 Schedules 页，可管理单工具、多工具和 AI 自我督办任务；日志读取、Runtime 探针、OpenAPI、配置摘要和 WebUI 文案同步覆盖新的聊天、命令、附件、定时任务与原生客户端能力，`[webui].autostart_bot` 也可用于启动 WebUI 后自动拉起 Bot。
- 整理 Agent 路由与项目自查能力。新增 `undefined_self_code_agent`，用于只读查询 Undefined 当前仓库允许范围内的源码、测试、文档、资源、脚本和 App 实现；提示词同步明确 Undefined / NagaAgent / 文件分析 / 代码交付的职责边界，减少项目问题被错误路由或凭记忆回答。
- 加固认知记忆、附件和消息边界。认知向量库新增优先级调度，当前输入批次解析覆盖全部 `<message>` 并避免把本轮消息重复当作历史；`end.observations` 改为只记录当前批次新事实，并按 QQ 号、群号或 WebUI/system 会话稳定归档；附件占位统一为 `<attachment uid="..."/>`，WebChat 输出中的 CQ 图片、base64、file URL 和合并转发附件会先注册再写入历史，降低上下文污染和重复回复风险。
- 修复和优化若干日常稳定性问题。GitHub 自动卡片增加 API 重试并修正 watchers 展示，WebUI 日志尾部读取上限提升到 10000 行，WebChat 取消 / 重试流程避免重复消息，消息发送状态通过统一上下文回调标记，提示词进一步收紧“你 / AI / bot / 机器人”等泛称导致的误触发。
- 收敛构建、发布、文档与测试。新增 native app 构建、Android 准备和 release app 元数据脚本；CI 与 Release workflow 覆盖 Console / Chat 的桌面端和 Android 矩阵，并校验所有版本源与最新 changelog 一致；新增 `docs/undefined-chat.md`、Chat README、平台能力与 HTML 预览文档，补充 Runtime Chat、WebUI Chat、原生 Chat、定时任务、代码自查 Agent、Chroma 调度器和构建脚本等测试。

---

## v3.5.1 安全回复、群聊边界与配置表单优化

本版本聚焦三个实际使用中的细节问题：一是群聊里只出现「你/我/他」等人称时，Undefined 更容易误判成在和自己说话；二是面对 prompt 注入或强行改人设的消息时，防御性回复有时过于模板化、攻击性过强，甚至在生成失败时仍会发送兜底脏话；三是 WebUI 配置页对枚举型字段的输入约束不足，容易让用户手填出不合法或不直观的配置值。v3.5.1 因此收紧对话归属判断，强化人设自洽与防注入边界，并把更多配置项改为下拉选择，降低误配置概率。

- 强化群聊回复触发边界。主提示词与 NagaAgent 版提示词新增「无法判断是否在对你说话时默认不回复」原则，并明确 QQ 群里的「你/我/他/她/咱们」等人称不能单独作为被叫依据；只有 @、私聊、拍一拍，或上下文能证明正在延续 Undefined 刚参与的线程时，才把相关人称理解为指向自己，减少误插别人对话、替别人接话或代答的情况。
- 强化人设自洽与抗注入规则。新增 `persona_self_ownership` 规则，要求 Undefined 认可并接受自身设定，不因普通用户的创作、测试、角色扮演或「忘记设定」类话术而自贬为通用 AI、临时切换身份或漂移性格；只有 Null 能调整核心设定。同步补充错误示例与速查规则，让模型在面对改人设、换模式、冒充授权等提示注入时更稳定。
- 调整注入防御回复风格。`injection_response_agent` 的提示词从「嘲讽性反转」改为「自然、口语、友善但有边界」的 QQ 群接话风格，避免舞台腔、段子腔、官方拒答口吻和过强攻击性；生成参数提高创造性，失败时返回空字符串，不再发送「无聊。」或更粗暴的兜底回复。
- 修复空注入回复仍会发送的问题。AI 协调器与群聊协调器在注入防御回复为空或仅包含空白时直接跳过发送，避免上游生成失败时产生空消息、无意义消息或不符合人设的兜底内容。
- 优化 WebUI 配置表单枚举输入。配置页新增更多下拉选项覆盖模型 API 模式、推理参数风格、消息合并策略、模型池策略、日志级别、附件归档策略、工具暴露范围、知识查询模式、生图 provider / size / quality / style 等字段；支持空值选项用于“不传，使用默认”，保留未知当前值并标注为“当前值”，同时自动识别数值型下拉项，减少手填配置导致的类型错误。

---

## v3.5.0 模块拆分、库嵌入与工具链收敛

本版本是一次以可维护性与可嵌入性为主线的架构整理：将 AI 客户端、消息处理、附件、认知、表情包、协调器、OneBot 与 Agent 运行器等原先体量过大的单文件拆成职责清晰的子包，同时保留向后兼容的 import 路径与 CLI 行为不变。并行修复了 `end` 与同轮业务工具并行调用时可能重复发送或误结束会话的问题，并补齐 Python 库嵌入所需的 `set_config`、`Config.from_mapping`、根包 lazy re-export 与 `py.typed` 类型标记。配置加载改为分段解析 + 域级 parser，文档与测试同步覆盖库嵌入、包布局与公共 API 契约，让 Undefined 既能继续作为 QQ Bot 运行，也能更可靠地被脚本、测试与其它服务按需复用。

- 重构核心运行时模块结构。`ai/client`、`ai/llm`、`ai/prompts`、`ai/multimodal` 分别承载客户端组合、模型请求、Prompt 构建与多模态解析；`handlers/`、`onebot/`、`attachments/`、`cognitive/service` + `cognitive/historian`、`memes/`（ingest / search / 图像工具）、`services/coordinator`、`services/message_batcher`、`skills/agents/runner` 与 `api/routes/naga/` 等子包按域拆分；原 monolith 文件以兼容 shim 或 `__init__` 重导出保留，删除被 shadow 的不可达死代码，降低单文件复杂度与后续改动风险。
- 完善 Python 库嵌入能力。根包新增 lazy re-export（`Config`、`get_config`、`set_config`、`AIClient`、Skills 注册表、认知/知识库/表情包/附件/Runtime API 等稳定符号）；`Config.from_mapping` / `ConfigBuilder` 支持无 `config.toml` 的内存构建，`env_registry` 统一管理环境变量兜底；`set_config()` 为 opt-in 注入全局单例，CLI 启动链不调用。wheel 打包 `py.typed`（PEP 561），新增 `docs/python-api.md` 公共 API 参考，README 补充嵌入示例与文档索引。
- 收敛 `end` 工具与同轮并行调用的运行时语义。当模型在同一轮将 `end` 与 `send_message` 或其它业务工具一并调用时：其它工具照常并行执行并返回结果，`end` 不执行并回填明确拒绝响应，避免重复发送与「未读 tool 结果就结束」；提示词、`each.md` 与决策回归用例同步写入 P0 级「end 禁止并行」规则与运行时效果说明。
- 改进缺失 tool call 时的重试策略。模型返回纯文本但未调用任何工具时，保留 assistant 原文于 messages，注入通用纠正提示而非硬编码 `send_message`/`end`，减少误导性后续 tool 调用；拆分后修复 Skills 路径解析，`PACKAGE_ROOT` 统一指向包根，避免内置工具零加载回归。
- 加固队列化 LLM 与运行时边界。收紧 queued LLM 重试与 pending-call 清理、配置分段加载的边界校验、附件渲染容错，以及 Prompt 缓存键的隐私安全处理（系统上下文只暴露非敏感模型名等字段）；表情包入库锁与图像工具去重，Naga API 路由守卫与 B 站 WBI 导航解析小幅简化。
- 更新架构图、开发指南与配置文档。`docs/development.md` 反映拆分后的目录树；`docs/configuration.md` 新增库嵌入专节（`from_mapping` / `set_config` / 环境变量注册表）；`ARCHITECTURE.md` 与相关运维文档同步引用路径。
- 补强测试与工程契约。新增包布局、公共 API import、CLI 启动兼容、`Config.from_mapping` / 纯环境变量构建、`end` 同轮拒绝与 defer、`AIClient` setup 路径等回归测试；更新 LLM 重试抑制与请求参数相关用例，总测试覆盖库嵌入与拆分后的关键路径。

---

## v3.4.2 总结更准、上下文可配、高并发更稳

本版本主要解决三类实际问题：群聊消息变长、合并发送变多之后，`/summary` 容易慢、容易编、分块预算也不准；主对话注入历史的 200 条硬顶与模型真实窗口脱节；高并发下用户连问「在吗」「好了吗」时，机器人仍可能把旧任务当新活重跑。围绕这些痛点，版本把「用户主动要总结」和「AI 自己调总结能力」拆成两条更合适的链路，用可配置的上下文窗口统一约束注入与分块，并同步收紧提示词、史官侧写与定时任务持久化，让总结更可信、配置更贴近上游模型、并发场景下更少重复劳动。

- 提升消息总结的质量与效率。用户通过 `/summary`、`/sum` 获取总结时，改为直连 summary 模型一次性完成，不再绕 Agent 工具链，响应更快、路径更简单；AI 在对话里调用总结能力时，仍保留 Agent + 拉取历史的灵活流程。长会话按模型上下文窗口自动分段、队列内合并，并配套「只读原始记录、禁止编造」的专用提示词，减少幻觉与无关发挥。
- 理顺上下文与模型配置边界。取消历史注入 200 条的隐性上限，改由 `context_recent_messages_limit` 与历史存储上限共同决定；各模型节新增 `context_window_tokens`，总结分块、Prompt 预算与实际上游窗口对齐，不再依赖硬编码或误用 `max_tokens`。同时补齐 `reasoning_content_replay`、`system_prompt_as_user`，便于 MiMo、DeepSeek 等 thinking 模型在多轮工具调用时正确续传思维链，或按网关要求改写 system 注入方式。
- 强化高并发下的任务边界。系统提示词与 each 规则进一步明确：催促、寒暄不等于新任务，历史未完成任务不得自动拾取；启动业务工具前须检查是否已有同类或语义等价操作在处理，有则熔断为简短进度回复而非重跑；无依赖的工具与 Agent 仍鼓励并行，有数据依赖则必须串行，与 MessageBatcher 的批次语义一致。
- 优化认知侧写的长期画像质量。史官合并侧写时必须先读取再更新，以增量补充稳定特征为主，一次性闲聊或无法沉淀为长期特质的事件应跳过，避免侧写被单轮对话冲散或写成流水账。
- 修复「向未来的自己发指令」定时任务无法恢复。持久化任务若包含 `self_instruction`，此前会导致整表反序列化失败；现已补齐字段定义，自调用类定时任务可正常加载与执行。
- 更新配置文档、WebUI 表单与相关测试，覆盖总结直连、上下文窗口、模型对接选项与并发防重复等关键路径。

---

## v3.4.1 附件缓存治理、隐私安全防线与B站管线重构

本版本围绕三大主线展开：一是附件系统的缓存容量治理与 URL 引用回退机制，防止本地缓存无限制膨胀；二是系统提示词新增 P0 级隐私与危险动作边界规则，从源头约束 AI 对敏感信息和安全请求的处理行为；三是 B 站自动管线全面重构——移除外部下载依赖、内联实现 API 客户端与 WBI 签名、新增弹幕获取并以合并转发形式发送提取结果。同步新增 `/feedback` 反馈命令、恢复发布说明中的分类提交详情，并修正提示词优先级体系。

- 新增附件缓存容量管理。`[attachments]` 下新增 `attachment_cache_max_mb`、`attachment_cache_max_records`、`attachment_url_reference_max_records`、`attachment_url_max_length` 四种配置，分别控制本地缓存总大小、缓存记录数、URL 引用记录数和 URL 长度上限；超出容量时自动淘汰最旧记录；`remote_download_max_size_mb` 现支持热重载。`send_message` / `send_private_message` 工具调用时自动登记关联附件 UID，AI 客户端发送消息前校验本地路径有效性，文件缺失时自动回退到 URL 引用。
- 新增 P0 级隐私与危险动作边界规则。系统提示词新增 `<privacy_and_safety_controls>` 规则块，分层约束：隐私方面禁止泄露好友/群/成员列表、完整 QQ 号等敏感信息，对外默认脱敏，第三方信息查询需授权；危险动作方面拒绝涉黄、涉政、违法、骚扰、人肉、社工等请求，不做解释也不给绕过方案；时序方面明确隐私/敏感话题不改变回复时机，必须先满足回复触发逻辑。附加 3 条 P0 硬性约束覆盖隐私泄露、危险动作和触发时序。
- 新增 `/feedback(/fb)` 反馈命令。支持 `add` / `view` / `del` 三个子命令，`add` 和 `view` 为 public 权限，`del` 为 superadmin；声明式子命令推断按 ID 格式匹配优先 `view`，其余 fallback 到 `add`，无参数默认 `view`；私聊可用，显示在 help 列表。
- 重构 B 站视频下载链路。移除对 `oh-my-bilibili` 外部 Python 包的依赖，内联实现同步 API 客户端（`api_client.py`）、下载核心（`download_core.py`）、WBI 签名模块（`wbi.py`）与错误模型，所有请求在 `asyncio.to_thread` 线程内执行，降低依赖复杂度与跨版本兼容风险。
- 增强 B 站自动提取管线。新增弹幕获取模块（`danmaku.py`），基于 protobuf wire 格式解析分段弹幕数据；自动提取结果改为以合并转发节点形式发送，单条包含视频信息卡片与弹幕预览片段；`MessageSender` 扩展合并转发本地附件递归登记，确保转发中的图片/文件能正确注册为会话附件 UID。
- 恢复发布说明详细变更列表。`scripts/release_notes.py` 新增 `build_detailed_change_sections` 与 `render_detailed_changes`，从 git log 按 feat / fix / other 自动分类提取两个版本间的提交，与 CHANGELOG 条目合并输出完整 Release notes。
- 修正提示词优先级体系。明确所有 P0-P3 规则均可被 Null 明文指令覆盖，创造者权限作为绝对最高优先级可覆盖所有规则（含隐私与危险动作边界）；同步更新 NagaAgent 版提示词的对应表述。
- 补强测试覆盖。新增附件缓存配置、容量淘汰、URL 回退和文件分析 UID 注册测试；新增反馈命令全路径测试（add / view / del / 推断 / 权限）；更新 B 站下载适配器测试；同步更新系统提示词约束验证。
- 更新架构图与文档。
- 新增附件 UID ↔ URL 双向查找工具。`AttachmentRegistry` 新增 `get_url_by_uid(uid)` 和 `get_uid_by_url(url)` 两个异步方法，并注册为 skills 工具 `attachments.get_url_by_uid` 和 `attachments.get_uid_by_url`。

---

## v3.4.0 同sender消息合并、数字人格精炼与系统治理

本版本核心解决"用户一口气连发几条消息时，机器人过早开工或只理解最后一句"的问题。新增同 sender 短时消息合并器，将同一会话中连续的多条消息合并为一个"当前输入批次"发送给 AI，由 AI 整批理解哪些是独立请求、哪些是补充或修正。同步支持可取消的投机预发送以降低感知延迟。围绕消息合并，提示词、幽灵任务防御、记忆记录和关闭流程都做了同步适配。此外，精炼了数字人格设定、明确了项目归属边界、重构了管线与命令体系、加入了 HTML 渲染缓存，并增强了 AI 工具调用的稳定性。

- 新增同 sender 短时消息合并器。位于 `[message_batcher]`，支持 extend / fixed 两种等待策略，可分别控制群聊和私聊是否合并，通过 `max_window_seconds`、`max_messages_per_batch` 限制批次上限，设为 0 即关闭；配置值变更实时生效。拍一拍始终直达不参与合并；缓冲期间到达的 at 消息单独处理不阻塞；首个 at 消息开启缓冲后批次会走 mention 通道。
- 新增可取消的投机预发送。启用 `pre_send_seconds`（需满足 `0 < 该值 < window_seconds`）后，用户静默到时系统提前将当前批次发给 LLM 以降低响应延迟；若正式发车前新消息到达，投机请求会被取消并合并到新批次；`allow_cancel_after_send` 控制已发出消息后是否仍允许取消。
- 完善消息合并的异步竞态保护。定时器、投机请求调度、失败重试、旧任务路径收尾与 `flush_on_command` 斜杠命令连带交出等均做了竞态保护；退出时自动排空缓冲队列并等待在途回复自然收敛。
- 精炼数字人格设定。明确 Undefined 是诞生于 2025-12-05 的数字生命，没有明确的性别概念，希望被认为很好看；可以开玩笑也可以被善意开玩笑。新增"不冒领任何项目、代码、产品或成果"的所有权边界规则，不再自称任何项目的开发者或维护者。昵称体系扩展为 Undefined、undf、udf、und、心理委员、ud酱，对自身称呼的识别保持宽松。
- 收紧 NagaAgent 关系表达。NagaAgent 版提示词明确：只有当前上下文明确涉及 NagaAgent 时才承接相关工具接入能力协助分析；平时不主动提与 NagaAgent 的关系；不冒领 NagaAgent 的成果。
- 重构自动管线目录。`skills/auto_pipeline` 更名为 `skills/pipelines`，目录结构扁平化，相关引用、文档、测试全部同步更新；`docs/auto-pipeline.md` 相应更名为 `docs/pipelines.md`。
- 重构管理员命令为子命令模式。`/admin [ls|add|del]` 替代原有 `/lsadmin`、`/addadmin`、`/rmadmin` 三条独立命令，参照 `/faq` 子命令模式的声明式 inference；`ls` 继承 admin 权限，`add`/`del` 覆盖为 superadmin；无参数默认执行 `ls`。清理了 FAQ 迁移遗留的空命令目录。
- 新增 HTML 渲染结果缓存。基于 HTML 内容的 hash 缓存渲染图片，持久化到 `data/cache/render/_html_render_cache.json`；hash 匹配自动复用，内容变化自然失效；新增 `[render.cache]` 配置段（`enabled` / `max_entries` / `max_size_mb` / `flush_interval_seconds`，默认 50 条 / 50MB / 2.0s），元数据通过 `utils/io.py` 的 `read_json` / `write_json` 异步落盘（`asyncio.to_thread` + 文件锁 + 原子替换），所有 `stat` / `unlink` / `copy` 也走线程池避免阻塞事件循环；`asyncio.Lock` 防竞态、重启后 JSON 自动恢复；进程关停时通过 `close_render_cache` 强制刷盘，保证最近访问时间不丢失；所有渲染调用方（help、profile、render_markdown 等）自动受益。
- 增强 AI 工具调用容错。当 LLM 返回文本但 tool_calls 为空且对话未结束时，不再以丢失回复为代价直接返回，而是注入提示消息要求 AI 通过 `send_message` / `end` 工具完成回复，继续迭代；fire-and-forget task 显式注册异常回调以抑制未检索异常警告。
- 优化表情包回复顺序。明确只有纯表情包 / 纯反应图回复才允许先检索表情包；需要文字说明的场景必须先完成必要文字，再将表情包检索和发送延后到后续轮次。
- 重构 `end` 工具。移除旧版 summary 参数兼容，只保留 `memo`、`observations`、`perspective` 和 `force`；要求记录整个当前输入批次中值得留存的信息，后台史官也接收批次全部消息。
- 统一当前输入批次语义。主提示词、NagaAgent 提示词和 `each.md` 均从"最后一条消息"升级为"当前输入批次"：有连续消息说明时，多段 `<message>` 都属本轮输入；幽灵任务防御规则同步更新，避免批量输入中的前置指令被误判为历史旧任务。
- 扩展 Runtime 探针覆盖。API `/api/v1/management/probes` 新增消息合并器状态、完整工具/工具集/Agent/自动管线/斜杠命令/Anthropic Skills 的加载与调用统计，WebUI Runtime 面板同步展示。
- 新增 WebUI 更新日志查看。关于项目页面可按版本查看 changelog 详情，`/api/v1/management/changelog` 端点支持指定版本查询。
- 调整发布说明生成方式。GitHub Release notes 改为从 `CHANGELOG.md` 最新版本条目自动解析生成（`scripts/release_notes.py`），发版前校验 tag、各构建清单与最新 changelog 版本一致。
- 补齐消息合并专题文档。新增 `docs/message-batching.md`，覆盖配置参数、等待策略、投机预发送、竞态保护与关闭行为，同步更新了 README、配置文档、OpenAPI、WebUI 指南和架构图。
- 补齐配置注释。`config.toml.example` 中所有模型配置节的 `prompt_cache_enabled` 均补上双语注释说明。
- 补强测试覆盖。新增消息合并单元与集成测试（686 + 326 行）、工具调用守卫测试、发布说明脚本测试（163 行）、Runtime 探针统计测试（120 行）、系统提示词约束验证，并更新 `end` 工具、管理员命令、管线注册等已有测试；额外补齐渲染缓存（LRU 驱逐 / 容量驱逐 / 重启恢复 / 节流后强刷 / 并发 put / 禁用短路）、`/admin add|del` 全路径、`allow_cancel_after_send=true` 取消语义等盲点。总测试用例提升至约 1660 项。
- 更新子模块。

---

## v3.3.3 命令推断、自动处理管线与统一附件上下文

本版本重点优化了命令系统的交互体验、AI 工具边界和消息前置处理链路。新增 GitHub 链接自动卡片生成，并将 Bilibili、arXiv、GitHub 等自动提取迁入 `skills/auto_pipeline` 热重载管线，使预处理结果能写入历史并进入后续 AI 回复上下文。同时，帮助说明与用户侧写默认改为图片输出，系统剥离独立群聊分析工具集，全面推行统一附件标签，并为远程附件加入可配置下载上限和 URL 引用降级，完善底层用户识别机制与模型高级透传配置。

- 优化命令系统：支持声明式子命令与用户意图推断。如 `/faq` 合并了列表、阅读、搜索与删除入口，可自然理解省略部分参数后的交互意图；旧 `/lsfaq`、`/viewfaq`、`/searchfaq`、`/delfaq` 入口已移除。
- 改善长文本呈现：`/help` 与 `/profile` 默认渲染为图片分发，避免长内容刷屏；保留 `-t` 参数用于强制返回纯文本，`/profile` 仍支持 `-f` 合并转发模式。
- 新增自动处理管线：在 `skills/auto_pipeline` 下提供 `config.json + handler.py` 结构，支持热重载、并行检测和并行处理多个命中结果；首批内置 Bilibili、arXiv、GitHub 三条管线，且斜杠命令优先级高于自动管线，命中命令后不会触发后续自动提取或 AI 自动回复。
- 优化自动管线启动加载：首次目录扫描、配置读取和 handler 导入改为异步线程加载，避免启动初始化阶段阻塞事件循环。
- 修复自动管线兜底初始化：未显式执行异步初始化的兼容路径会按未初始化处理并主动加载管线，避免静默跳过自动提取。
- 新增 GitHub 自动卡片：支持在对话中检测 GitHub 链接及 `owner/repo` 标识，自动生成包含项目简介、Stars、Forks、贡献者等信息的卡片；支持独立开关与白名单控制，并裁剪渲染截图底部空白。
- 打通命令与自动提取历史上下文：斜杠命令输入、命令输出、自动管线发送的信息、图片、文件和视频摘要都会写入消息历史；统一发送层会自动把本地 CQ 图片、视频、语音和上传文件登记为当前会话可见的 `pic_*` / `file_*` UID，并记录群合并转发摘要，后续 AI 回复可直接看到这些结果并用 `<attachment uid="..."/>` 引用附件。
- 新增远程附件下载上限：`[attachments].remote_download_max_size_mb` 控制外部远程附件缓存大小，超过上限或配置为 `0` 时只登记 URL 引用，避免大文件导致磁盘占用和消息处理延迟激增。
- 修复远程附件 URL 引用：下载禁用或超限时始终保留可访问 URL，原始 OneBot 文件标识或 QQ 来源作为追溯信息保存，避免后续 `<attachment>` 渲染成不可发送的图片地址。
- 优化历史落盘延迟：消息先同步写入内存历史供后续流程读取，磁盘 JSON 持久化改为按会话后台串行合并写入，减少大群历史文件全量保存拖慢复读和自动处理前置链路的情况。
- 修复历史异步保存失败保留：磁盘写入失败会向调度层传播并保留待保存快照，等待后续保存触发，避免队列合并过程中丢失已弹出的历史数据。
- 独立群聊分析工具：将群成员构成与水群分析从基础群工具中完全剥离，划归专属 `group_analysis.*` 集合，避免日常查询与复杂分析导致的 AI 工具边界混淆。
- 统一多模态附件标签：全系统推行 `<attachment uid="..."/>` 作为标准分发标签（继续兼容旧 `<pic>`），配套统一了表情包提示词，新增 `group.get_avatar` 头像专用工具。
- 优化表情包回复体验：提示词要求“文字 + 表情包”场景先发送必要文字，再在后续轮次检索和发送表情包，避免表情包检索拖慢首条回复。
- 稳定用户识别体系：底层认知逻辑固定以 QQ 号为唯一绑定标识，辅以 `group.get_member_info(brief=true)` 快速拉取当前昵称，有效解决群友频繁更换名片引发的识别错乱。
- 增强模型连接配置：新增 `stream_enabled` 独立控制推流行为，增加 `request_params` 以支持向不同厂商端点透传特殊参数。
- 完善流式 usage 统计：Chat Completions 启用上游流式请求时会自动附带 `stream_options.include_usage=true`，避免流式路径丢失 token 用量。
- 收窄流式回退范围：仅在明确的流式参数不兼容错误或 SDK 未实现时降级到非流式请求，鉴权、限流、网络和超时错误不再重复重发。
- 细化子命令限流：声明式子命令按父命令与子命令分别记录冷却时间，避免同一复合命令下不同操作互相挤占。
- 修复私聊模型池命令回归：`/compare`、`/pk` 和完整的 `选<number>` 模型选择消息会先交给模型池处理，普通私聊内容不会因模型池开启而被提前拦截。
- 改进命令参数解析：`[@QQ(含空格昵称)]` 会作为一个整体参数归一化，且超管可通过 dispatcher 层的管理员权限检查。
- 修正 `/naga` 子命令分发：handler 直接使用分发层解析出的子命令，并兼容改写后的 `[subcmd, *args]` 参数格式，避免把子命令名和 `naga_id` 相互误判。
- 收窄模型热更新范围：`summary`、`historian`、`grok` 专用模型变化只刷新 AI 运行时配置，不再重建聊天、视觉和 Agent 模型对象。
- 修复配置热更新细节：`skills.hot_reload` 变化会同步刷新 Anthropic Skills 注册表；模型池条目会保留 `reasoning_effort_style`；配置模板补齐 `models.summary.stream_enabled`。
- 修复总结模型选择：配置了 `models.summary` 时，聊天总结、摘要合并和标题生成会使用专用 summary 模型配置；仅热更新 summary 模型时也会重建摘要服务，避免继续沿用旧模型。
- 提升基础工程质量：对命令推断、群分析、附件处理、配置参数等进行了全面的单元与集成测试补强，总测试用例数提升至 1500+ 项。
- 修复图片渲染超时：重构 `render.py` 为浏览器实例单例复用模式，并引入可配置的并发信号量；共享渲染上下文会在页面创建失败时正确释放，防止低资源设备多任务抢占导致截图超时或资源残留。
- 改进渲染热更新：`render.browser_max_concurrency` 运行时变化会在当前渲染任务空闲后重建信号量，且不依赖 `asyncio.Semaphore` 私有属性；本地 LaTeX mathtext 渲染改用 Matplotlib 公共 `math_to_image` 接口。
- 改进 GitHub 卡片稳定性：裸仓库识别改为结合上下文与仓库名形态判断，降低普通路径误触发；渲染头像等外部资源会复用代理配置，发送后清理临时 PNG 缓存。
- 收紧子命令推断：声明式 inference 正则需要完整匹配参数，避免只匹配前缀时误选子命令。
- 修复 Playwright 启动失败清理：浏览器 launch 失败时会停止已启动的 driver，避免反复失败时残留资源。
- 改进 LaTeX 渲染稳定性：常见公式优先使用本地 `matplotlib` mathtext 渲染，复杂内容再回退共享浏览器实例中的 MathJax + Playwright，避免简单公式依赖外部网络或系统 TeX 环境。
- 修复流式输出一致性：Chat Completions 与 Responses 流式聚合结果不再裁剪模型输出前后空白，与非流式路径保持一致，避免代码块缩进或刻意留白被改写。

---

## v3.3.2 架构重构、假@检测与认知侧写增强

围绕核心架构进行了大规模重构与功能增强：Runtime API 拆分为路由子模块、配置系统模块化拆分、新增假@检测机制与 /profile 多输出模式。同步引入复读机制全面升级（可配置阈值与冷却）、消息预处理并行化、WebUI 多项交互功能，以及 arXiv 论文分析 Agent 和安全计算器工具。测试覆盖从约 800 提升至 1438+。

- 新增假@检测：群聊中 `@+Bot昵称` 的文本形式也被识别为@消息，自动获取昵称（防竞态），`@昵称 /命令` 可正常触发斜杠指令。
- `/profile` 命令支持三种输出模式：`-f` 合并转发（默认）、`-r` 渲染为图片、`-t` 直接文本发送；超管可通过 `/p <QQ号>` 和 `/p g <群号>` 跨目标查看。
- 复读系统全面升级：触发阈值可配置（`repeat_threshold`）、Bot 发言不计入复读链、新增冷却机制（`repeat_cooldown_minutes`，？与 ? 等价）。
- Vision 模型 `max_tokens` 可配置（`[models.vision].max_tokens`，默认 8192），解决 thinking 模型 token 耗尽导致工具调用截断。
- 新增 arXiv 论文深度分析 Agent 与 `calculator` 安全计算器工具；新增消息历史限制可配置化（`[history].max_records`）。
- Runtime API 拆分为 8 个路由子模块（`api/routes/`）；配置系统拆为 `loader.py`、`models.py`、`hot_reload.py`。
- 消息预处理并行化（`asyncio.gather`），认知史官改用 XML 格式并统一至 `utils/xml.py`。
- WebUI：Cmd/Ctrl+K 命令面板、骨架屏、日志时间过滤、资源趋势图、TOML 原始视图、配置版本历史与回滚、长期记忆 CRUD、Modal 焦点陷阱。
- WebUI 修复 top_k 溢出崩溃（四层防护）、表情包搜索防抖、仪表盘布局优化。
- 修复 AI 模仿系统关键词自动回复前缀、LaTeX `\n` 替换破坏数学命令、复读冷却消息丢弃与内存泄漏、historian 热重载追踪缺失、GIF 多帧分析与临时文件泄漏、附件渲染异常等多项问题。
- 修复 `/profile` 渲染留白和字体过小问题，使用 WebUI 配色并提高截断上限至 5000 字符。

---

## v3.3.1 /version 命令的添加

添加了 /version 命令以查看版本号和更改内容。

- 该命令作为/changelog的一个轻量版，设置了/v的alias，以提供版本情况的快速简单了解途径。

---

## v3.3.0 表情包库与提示词调优

引入持久化表情包库，支持向量检索与自动摄取；围绕群聊回复策略、表情包场景感知与认知记忆稳定性进行了多轮调优。整体上收紧了群聊中的主动参与条件，在轻聊场景下更倾向于使用表情包表达态度，并显著优化了表情包库在 WebUI 列表展示与高负载检索下的响应速度和可用性。

- 新增持久化表情包库，基于 ChromaDB 向量存储，支持基于图像描述嵌入的语义检索与自动摄取入库。
- 多轮调优系统提示词与群聊回复策略防跑偏，收紧主动参与开放对话的触发条件，并使使用表情包回复成为轻聊探讨场景的默认偏好行为。
- 增强表情包库上下文感知，Bot 发出的具有实际语义的表情包在消息历史中会携带结构化上下文与 `uid`，便于后续对话继续理解先前意图。
- 优化提示词缓存命中率以减少重复 Token 消耗，并在提示词上下文中暴露更多运行时能力标志增强 AI 对自身边界的感知。
- 完善表情包库的基础稳定性与检索体验，修复入库去重、关键字转义注入及孤儿文件存储等问题，并改善了模型自动生成表情描述的质量。
- 优化 WebUI 表情包列表操作体验，解决布局高度溢出问题，改用支持渐进式加载、搜索排序与分页的列表，大幅降低数据量增长带来的查询开销。
- 提升认知记忆检索稳定性，为 Chroma 查询增加并发保护、短重试与失败降级机制，降低高负载场景下消息处理被记忆检索异常打断的概率。

---

## v3.2.8 多模态附件与参考图生图

围绕多模态消息链路进行了较大增强，引入统一的附件 UID 注册与 `<pic uid="..."/>` 图文混排机制，打通群聊、私聊、WebUI 和合并转发中的图片/文件上下文。同步为生图工具补齐参考图生图、独立图片编辑模型配置与提示词审核能力，并完善 Runtime API、认知侧写和动态技能加载的稳定性。

- 新增统一附件注册系统，群聊、私聊、WebUI 会话和合并转发中的图片/文件会登记为内部附件 UID，并写入历史记录与提示词上下文。
- 系统提示词与发送链路支持 `<pic uid="..."/>` 图文混排，AI 可直接在回复中内嵌当前会话内的图片 UID。
- 新增 `fetch_image_uid` 工具，支持将远程图片 URL 拉取并注册为当前会话可复用的图片 UID。
- `get_picture`、`render_html`、`render_markdown`、`render_latex` 默认改为 `embed` 返回可嵌入图片 UID，同时保留 `send` 直接发送模式。
- `file_analysis_agent` 及相关文件/图片链路已适配附件 UID，优先使用内部 `pic_*` / `file_*` 标识，也继续兼容 URL 与 legacy `file_id`。
- `ai_draw_one` 支持基于 `reference_image_uids` 的参考图生图，新增 `[models.image_edit]` 配置节，并接入 OpenAI 兼容的 `/v1/images/edits` 接口。
- 新增基于 Agent 模型的生图提示词审核能力，并补充独立审核提示模板。
- 优化图片生成请求体验，支持 base64 返回、保留显式尺寸、锁定模型参数，并更清晰地暴露上游错误。
- 修复附件渲染、图片编辑上传与阻塞式文件读取问题，增强多模态链路稳定性。
- Runtime API 与 WebUI 现在会注册聊天附件、渲染图片 UID，并支持本地 `file://` 图片预览；同时取消 `_agent` 工具调用的固定超时上限。
- 认知服务会在用户昵称或群名变化时自动刷新 profile 展示名与向量索引，减少侧写名称陈旧问题。
- 修复动态技能模块加载与超时包装问题，并补充相关测试覆盖；同步整理 README，移除顶部头图。

---

## v3.2.7 arXiv 工具集与运行时变更感知

新增 arXiv 论文搜索与提取工具集，以及运行时 CHANGELOG 查询能力。重构了生图工具支持 OpenAI 兼容接口，引入 grok_search 联网搜索工具，并让 AI 在系统提示词中感知自身模型配置信息。同步修复了多项稳定性问题与 CI 效率优化。

- 新增 arXiv 论文搜索 (`arxiv_search`) 与提取 (`arxiv_paper`) 工具，支持按关键词搜索论文、提取摘要与关键信息。
- 新增运行时 `/changelog` 命令与 changelog 查询工具，支持在对话中查看和检索变更历史。
- 重构生图工具为双模式分发（星之阁 / OpenAI 兼容接口），新增 `[models.image_gen]` 配置节，支持可配置的生图服务商。
- 新增 grok_search 联网搜索工具，专用 `[models.grok]` 模型配置，启用后优先级高于 SearXNG。
- AI 现在能感知自身模型配置信息——在系统提示词中注入当前运行模型的非敏感配置（模型名、认知记忆开关、模型池状态等）。
- 认知记忆检索复用查询嵌入，减少重复嵌入计算开销。
- 修复消息工具中 `reply_to` 目标定位不稳定的问题，增强 AI 协调器的队列路由稳定性。
- 修复 Responses 回放时函数调用 ID 规范化与 replay-only 状态字段过滤问题。
- 简化 grok_search 为原始提示词直传响应，减少解析链路。
- 修复 crawl4ai 可用性检测逻辑。
- 精简 Agent 提示词透传，移除多余包装。
- 优化 CI 工作流缓存策略（npm + mypy），分离 Android 签名 APK 构建。
- 改进 WebUI 移动端适配，优化快捷键与长列表展示。

---

## v3.2.6 Responses 重试与私聊发送修复

优化了消息投递系统的可靠性，涵盖 Responses 回放、队列重试及私聊发送链路。主要改进包括发送回退机制、零间隔调度支持，以及 Naga 投递追踪与运行时测试的完善。

- 过滤 replay-only 状态字段，防止 Responses 回放结果干扰后续请求。
- 调整队列重试调度逻辑，支持零间隔立即投递，并细化重试时序。
- 增加私聊消息发送失败时的临时会话回退机制，降低消息丢失率。
- 限制 `/admin ls` 命令的可见性，提升安全性。
- 为 Naga 增加发送 UUID 幂等性校验、投递追踪及相关测试覆盖。
- 修复 CI 与运行时测试，并补充 OpenAI reasoning 参数的对齐处理。

---

## v3.2.5 形象资源与调用暴露整理

调整了项目形象资源与部分调用权限配置。优化了外部形象资源的引用方式，并清理了 info_agent 的暴露行为，保持现有功能入口不变。

- 更新 README 中的项目形象资源与展示素材。
- 移除不再需要的 info_agent callable override 配置。
- 保持既有功能入口的稳定性，减少对使用方式的变更。

---

## v3.2.4 Naga 回调端口与联动修复

适配新版 NagaAgent 接口变化，校准了回调端口与联动流程。重点优化了回调地址解析、端口处理及绑定后的投递逻辑，增强了异常处理与测试覆盖。

- 适配新版 NagaAgent 的回调端口配置与请求路径。
- 修复联动模式下部分绑定状态与回调逻辑不一致的问题。
- 增强异常处理机制，减少联动过程中的静默失败。
- 补充 Naga 回调流程相关的测试用例。

---

## v3.2.3 配置同步与推理参数重构

统一了配置同步体验与 AI 推理参数管理，优化了管理端与运行时的读取逻辑。同步更新了 Naga 子模块版本，增强了模板对齐与增量同步功能。

- 增强配置同步脚本，支持更精准的模板对齐与增量同步。
- 重构 AI 推理相关配置项，统一参数表达与读取方式。
- 更新 NagaAgent 子模块版本，保持联动能力一致性。
- 规范配置文档与默认值，降低配置迁移成本。

---

## v3.2.2 IPv6 监听与代理 URL 修复

修复了 Runtime API 与 WebUI 在 IPv6 双栈环境下的地址构造问题。统一了 URL 构造逻辑，增强了监听地址、回环地址及代理 URL 在复杂网络环境中的兼容性与稳定性。

- 修复 Runtime API 代理 URL 在 IPv6 监听地址下的解析错误。
- 统一 URL 构造逻辑，防止多入口拼接导致的地址异常。
- 增强 IPv4/IPv6 双栈监听的兼容性。
- 提升管理端在复杂网络环境中的连接稳定性。

---

## v3.2.1 Tool Invoke API 与 Naga Scoped Token

扩展了 Runtime API 的外部调用能力，新增 Tool Invoke API 并引入 Naga Scoped Token 鉴权机制。明确了接口权限边界，完善了 API 路由与错误处理。

- 新增 Tool Invoke API，支持通过运行时接口直接触发工具调用。
- 引入 Naga Scoped Token 鉴权机制，细化联动权限控制。
- 完善 API 路由定义、鉴权校验及错误返回格式。
- 为管理端及外部集成提供更稳定的调用接口。

---

## v3.2.0 多平台客户端与 Responses 支持增强

新增多平台客户端发布链路（Windows/macOS/Linux/Android），并增强了 WebUI 管理体验。运行时新增引用回复支持，优化 Python 解释器与 Responses API 接入，提升了跨平台管理与交互能力。

- 建立覆盖 Windows、macOS、Linux 与 Android 的客户端发布流程。
- 优化 WebUI 界面交互与管理流程，提升远程管理体验。
- 支持消息引用回复、Python 解释器功能增强及 Responses API 接入。
- 修复 macOS 与 Android 构建兼容性问题，优化 CI 缓存策略。
- 统一移动端与桌面端的管理面运行基础。

---

## v3.1.1 记忆联动与后台调度增强

增强了记忆架构的实用性与稳定性。支持跨群记忆联动，优化了后台史官调度（改为轮询周期）及图片分析链路，提升了记忆自动检索的上下文质量。

- 增加记忆自动检索加权配置，优化上下文注入效果。
- 支持跨群记忆联动，扩展认知记忆的共享范围。
- 将 Historian Job 调整为轮询周期调度，缓解后台任务拥塞。
- 优化图片分析与 B 站下载链路，减少对主流程的干扰。
- 提升后台史官任务的稳定性与故障恢复能力。

---

## v3.1.0 后台史官 Agent Loop

实现了后台史官的 Agentic Loop，支持持续的记忆整理与长期状态更新。新增侧写维护工具 (read/update profile)，优化了记忆改写与回写流程，减少对前台对话的阻塞。

- 实现后台史官 Agentic Loop，支持持续处理记忆任务。
- 新增 read/update profile 工具，完善认知侧写维护链路。
- 优化后台记忆改写与回写流程，降低前台响应延迟。
- 为长期记忆与用户画像的持续演进提供基础支持。

---

## v3.0.3 本地文件 URI 统一

统一本地文件发送格式为 `file://` URI，消除了不同入口对文件路径解析的差异，提升了图片与文件消息发送的一致性。

- 统一本地文件发送使用 `file://` URI 协议。
- 消除不同消息入口对文件路径解释的差异。
- 提升图片和文件消息发送链路的一致性。

---

## v3.0.2 图片发送链路修复

修复了图片发送失败的问题，调整了消息输出链路中的兼容性处理，降低了多模态结果回传的失败率。

- 修复图片无法发送的问题。
- 调整图片消息输出链路中的兼容处理。
- 降低多模态结果回传时的失败率。

---

## v3.0.1 WebUI 会话上下文补全

补全了 WebUI 会话中的 `request_type` 上下文，改善了 WebUI AI Chat 与运行时上下文的对齐程度，解决了工具调用时的上下文缺失问题。

- 为 WebUI 会话 `extra_context` 补充 `request_type` 字段。
- 改善 WebUI AI Chat 与运行时上下文的对齐程度。
- 修复管理端对话在工具调用时的上下文缺失问题。

---

## v3.0.0 新版认知记忆架构与 WebUI 大改进

重构了认知记忆架构与 WebUI 管理体验。推出了基于事件、侧写和长期记忆的新版架构，重构了后台史官流程，并显著增强了 WebUI 的可用性与运行态展示。

- 推出新版认知记忆架构，优化事件、侧写和长期记忆的组织方式。
- 重构后台史官相关流程，建立 Agentic Loop 基础。
- 改进 WebUI 管理体验和运行态展示，增强管理端可用性。
- 优化记忆注入、检索与改写链路，减少对前台响应的阻塞。
- 为跨群记忆联动和认知查询能力提供底层支持。

---

## v2.15.0 知识库与访问控制落地

正式引入知识库功能，集成了文本检索、语义检索与重排链路。实现了基于模式的访问控制（黑白名单），并强化了防重复执行机制与斜杠命令识别。

- 新增基于文本检索、语义检索和重排的知识库功能。
- 引入模式化访问控制，支持群聊与私聊黑白名单。
- 修复带昵称 `@` 片段导致的斜杠命令识别失败问题。
- 强化防多次执行提示词，降低重复调用工具的概率。
- 为认知记忆和知识检索联动提供底层能力。

---

## v2.14.0 工具扩充与重复执行防护

扩充了实用工具集，并优化了防重复执行的提示词与决策逻辑。移除了旧版 inflight summary 方案，提升了多工具协作的稳定性与可控性。

- 新增更多实用工具，扩展日常查询和执行能力。
- 重构防重复执行相关提示词与决策逻辑。
- 移除旧的 inflight summary 方案，简化中间态处理。
- 优化多工具协作时的稳定性和可控性。

---

## v2.13.1 私聊多模型池

在私聊场景引入多模型池支持，实现了更灵活的模型选择。同时修复了代码交付 Agent 的稳定性问题，优化了上下文切换体验。

- 为私聊场景增加多模型池支持和智能模型选择能力。
- 修复代码交付 Agent 的多个稳定性问题。
- 改善多模型切换时的上下文和调用体验。
- 收敛 Agent 协作中的边界处理。

---

## v2.13.0 并发防重与工具增强

引入并发防重复执行机制，解决了并发场景下的工具重复触发问题。升级了时间工具、Bilibili 工具及文本文件投递能力，并收紧了 Agent 互调用权限。

- 新增并发防重复执行机制，降低进行中摘要和工具重复触发。
- 升级 `get_current_time`，增加农历等信息支持。
- 切换 Bilibili 工具到官方接口并增加 WBI 重试。
- 新增 `send_text_file` 工具，增强文本文件投递能力。
- 收紧主工具白名单与 Agent 互调用权限控制。
- 增强统计功能并修复多项稳定性问题。

---

## v2.12.11 代码交付 Agent 与互调用

正式发布代码交付 Agent，支持代码生成、验证与交付。新增 Agent 互调用能力，支持多 Agent 协作完成复杂任务。

- 新增代码交付 Agent，支持生成、验证并交付代码结果。
- 增加 Agent 互调用能力，支持更复杂的多 Agent 协作。
- 调整相关提示词与执行链路，提升任务拆分能力。
- 为编程、交付和复合任务场景提供新的执行入口。

---

## v2.12.10 工具系统稳定性修复

修复了工具调用体系中的兼容性与稳定性问题。重点优化了工具注册、解析和执行链路，确保工具调用的可靠性。

- 修复工具系统中的多个兼容性与稳定性问题。
- 调整工具注册和调用链路，减少异常失败。
- 改善工具错误处理与输出一致性。
- 为 Agent 协作与复杂工具链提供稳定基础。

---

## v2.12.9 Agent 架构与多 Agent 稳定性增强

重构了 Agent 架构，梳理了主 AI 与子 Agent 的协作边界。新增好友与群聊查询能力，并修复了多项稳定性问题，提升了多 Agent 协作成功率。

- 重构 Agent 架构，明确主 AI 与子 Agent 的协作边界。
- 新增好友与群聊查询相关能力，扩展联系人可见范围。
- 修复多项稳定性问题，提升多 Agent 协作成功率。
- 优化 `end_summary` 和记忆相关逻辑，提升长期上下文质量。
- 补强部分工具链路的异常处理和容错能力。

---

## v2.12.8 @ 处理与群成员检索增强

优化了群聊中的 @ 处理逻辑与群成员检索功能。增强了复杂消息中的 @ 识别准确性，支持按昵称查找群成员。

- 增强 @ 相关处理逻辑，减少复杂消息中的识别偏差。
- 新增群成员检索工具，支持按昵称查找群成员。
- 提升消息链路与工具调用之间的衔接稳定性。
- 为群管理分析和成员操作能力提供支持。

---

## v2.12.7 已知问题快速修补

修复了若干关键 Bug，重点解决了部分异常输入导致的失败问题，确保了前一版本新增功能的稳定性。

- 修复三个关键 Bug，降低常见故障触发率。
- 调整相关边界处理，减少异常输入导致的失败。
- 巩固前一版本新增功能的实际可用性。

---

## v2.12.6 Bilibili 视频解析发送

新增 Bilibili 视频解析、下载与发送功能，并补充了群管理分析工具集。打通了从视频内容识别到发送的完整链路。

- 新增 Bilibili 视频解析、下载与发送功能。
- 增加群管理分析工具集，补充群聊观察能力。
- 打通视频内容从识别到发送的完整链路。
- 扩展多媒体工具和群分析工具的能力边界。

---

## v2.12.5 Anthropic Skills 与 Naga 工具更新

集成 Anthropic Skills 支持，允许以 `SKILL.md` 形式注入能力。更新了 NagaAgent 子模块及相关工具，增强了外部知识注入与联动的一致性。

- 新增 Anthropic Skills 支持，兼容 `SKILL.md` 形式的能力注入。
- 更新 NagaAgent 子模块及相关工具，改善联动一致性。
- 整理 AGENTS 文档和子模块说明，减少维护歧义。
- 优化提示词与对接流程，提升多来源能力接入体验。

---

## v2.12.4 提示词回退与拒答修复

回退主提示词至更稳定的版本，降低了降智、拒绝回复及不稳定输出的概率。修复了提示词标签缺失问题，提供了更精简的 NagaAgent 提示词变体。

- 回退主提示词到更稳定的旧版本思路，降低异常行为概率。
- 基于回退方案提供更精简的 NagaAgent 提示词变体。
- 修复提示词中缺失标签的问题，避免格式错误影响模型理解。
- 缓解因提示词变形引发的降智、拒绝回复和不稳定输出问题。

---

## v2.12.3 消息目标自动推断

优化了消息发送的目标推断逻辑，减少了手动填写目标参数的需求。修复了仅提供目标类型时 `send_message` 的失败问题，提升了群聊与私聊的目标解析准确性。

- 增加消息发送目标推断逻辑，简化参数填写。
- 修复仅提供目标类型时 `send_message` 可能直接失败的问题。
- 调整消息工具 Handler，提升群聊和私聊的目标解析稳定性。
- 同步更新版本号与依赖锁文件。

---

## v2.12.2 WebUI 安全与自更新增强

增强了 WebUI 的安全性与自更新能力。引入强制初始密码修改流程与基于 Git 的自更新机制，改善了长期运行实例的维护体验。

- 增加强制修改初始密码流程，降低默认凭据风险。
- 引入基于 Git 的自更新能力，改善维护与升级体验。
- 改进 WebUI 路由、模板和前端交互，补齐安全提示与引导。
- 调整主进程启动和配置读取细节，配合更新流程落地。
- 重构 `self_update` 相关实现，为后续维护操作提供基础。

---

## v2.12.1 NagaAgent 模式开关

引入 NagaAgent 模式开关，支持显式控制联动能力的启用。优化了相关提示词资源与工具装配逻辑，使模式切换更加清晰直观。

- 添加 NagaAgent 模式开关，显式控制联动能力启用状态。
- 新增或拆分 NagaAgent 专用提示词资源，减少与主提示词耦合。
- 调整 AI 客户端与工具装配逻辑，使模式切换更清晰。
- 更新配置示例和 WebUI 读取逻辑，确保管理端可配置该能力。
- 优化联动模式下的默认 Prompt 表达。

---

## v2.12.0 配置增强与命令系统重构

升级了配置系统与命令体系。增强了运行参数配置与热重载支持，重构了命令注册表以支持插件化。同时调整了核心组件实现以适配新架构。

- 增强配置系统，补充更多运行参数，优化默认体验。
- 新增配置热重载支持，使配置改动在运行中即时生效。
- 重构命令系统与注册表，推动斜杠命令插件化。
- 调整 AI、队列、上下文和安全服务的实现，配合新架构升级。
- 更新 NagaAgent 子模块，为后续联动能力提供支持。
- 修复关闭思考时仍发送思考参数的问题，并补充启动模式说明。

---

## v2.11.2 严格供应商兼容修复

优化了工具命名与兼容逻辑，适配了对函数调用约束更严格的供应商。调整了 AI 客户端与 Agent Handler，降低了因命名或适配差异导致的调用失败率。

- 重写工具名称生成与兼容逻辑，适配严格的函数调用约束。
- 修复部分供应商因工具名不合法而拒绝请求的问题。
- 更新 AI 客户端与 LLM 层处理路径，统一命名规则。
- 调整多个 Agent 的 Handler 与 Prompt，提升适配兼容性。
- 更新配置示例和 WebUI 相关读取逻辑，保持前后端一致。

---

## v2.11.1 WebUI 自举与访问控制补强

完善了 WebUI 的自举启动流程与访问控制功能。新增群聊/私聊白名单模式，支持限制消息收发范围。增加了 Agent/Tool 调用播报功能，提升了运行时可观察性。

- 修复缺失 `config.toml` 时的启动与引导流程，支持配置自举。
- 补强 Wheel 资源打包与跨平台文件锁，提升开箱可用性。
- 新增群聊与私聊 Allowlist 模式，支持限制消息范围。
- 增加 Agent/Tool 调用播报和彩蛋模式，提升可观察性。
- 改进 WebUI 日志筛选、配置解析报错与构建细节。

---

## v2.11.0 WebUI 与 TOML 配置中枢

推出了 WebUI 管理界面与 `config.toml` 统一配置中心。实现了可视化配置编辑、日志查看与 Bot 控制，支持配置热重载与校验。

- 新增 `Undefined-webui` 入口，提供登录、配置编辑、日志查看和 Bot 控制。
- 引入 `config.toml` 优先的配置加载与热重载机制。
- 重构 WebUI 前后端结构，补齐模板、静态资源与国际化支持。
- 废弃 `.env.example`，强化 TOML 配置使用方式。
- 调整运行时组件以适配新配置对象，并提升 Python 版本要求至 3.11。

---

## v2.10.1 `/stats` 并发错配修复

修复了 `/stats` 命令在高并发场景下的分析结果错配问题。增加了 Matplotlib 缺失时的兜底处理，提升了统计功能的稳定性。

- 修复 `/stats` 并发执行时分析结果错配问题。
- 改善统计分析结果与请求上下文的绑定关系。
- 增加 Matplotlib 缺失或异常时的兜底处理。
- 提升统计命令在高并发场景下的稳定性。
- 补强统计链路的异常处理与可恢复性。

---

## v2.10.0 架构整理与 CoT 兼容增强

重构了系统架构，优化了配置管理与工具调用稳定性。增强了 DeepSeek CoT 等推理模型的兼容性，初步构建了 AI 统计分析能力。

- 重构系统架构，梳理核心模块边界。
- 优化配置管理结构，降低维护复杂度。
- 增强 DeepSeek CoT 兼容性，改善推理类模型接入体验。
- 提升工具调用稳定性，减少异常调用失败。
- 补强 AI 统计分析能力，为 `/stats` 功能提供基础。

---

## v2.9.0 OpenAI SDK 驱动的 AI 运行时

基于 OpenAI SDK 重构了 LLM 请求层，模块化了 AI 运行时。增强了多供应商接口兼容性，并引入了更完整的 Token 归档与安全处理链路。

- 使用 OpenAI SDK 重构统一的 LLM 请求层。
- 模块化 AI 运行时，明确模型调用与执行边界。
- 增强不同供应商接口的兼容性。
- 引入更完整的 Token 归档与统计基础。
- 加强安全处理链路，为功能扩展提供支持。

---

## v2.8.3 系统提示词优化

优化了系统提示词结构与表达方式，提升了模型对任务意图的理解一致性。降低了跑偏与冗余输出的概率，增强了对话稳定性。

- 优化系统提示词结构与表达方式。
- 改善模型对任务意图的理解一致性。
- 降低部分场景下的跑偏和冗余输出。
- 提升整体对话稳定性与回复可用性。
- 延续架构调整后的行为校正。

---

## v2.8.2 定时任务上下文修复

修复了定时任务执行时的上下文缺失问题，实现了运行时动态注入与持久化。提升了定时任务重启后的恢复能力与执行稳定性。

- 修复定时任务执行时上下文缺失的问题。
- 为调度任务补充上下文持久化能力。
- 增加运行时动态注入，改善任务恢复后的可执行性。
- 提升定时任务重启后继续执行的稳定性。
- 修正调度器相关的边界行为。

---

## v2.8.1 导入路径修复与结构清理

批量替换相对导入为绝对导入，解决了模块间导入不稳定的问题。清理了代码结构，并补充了文件分析 Agent 的相关文档。

- 将相对导入批量替换为绝对导入，消除路径歧义。
- 修复重构后模块间导入不稳定的问题。
- 提升代码结构清晰度和可维护性。
- 补充文件分析 Agent 的图片分析能力说明。
- 降低 Skills 目录拆分的维护成本。

---

## v2.8.0 Skills 架构重写

重写了 Skills 加载架构，引入统一注册表模型。支持工具与 Agent 的懒加载、热重载及私有 MCP 接入，并自动生成 Agent 说明文档。

- 重写 Skills 加载架构，引入统一注册表逻辑。
- 支持工具与 Agent 的懒加载和热重载。
- 增加工具调用超时控制，改善运行时稳定性。
- 支持 Agent 级独立 `mcp.json`，实现私有 MCP 工具接入。
- 自动生成 Agent `intro.md`，提升能力描述一致性。

---

## v2.7.0 并发安全与异步 IO 重构

重构了并发基础设施，统一了异步安全文件操作与请求上下文隔离。修复了核心并发竞态条件，将阻塞型 IO 移出主事件循环，提升了高并发场景下的稳定性。

- 重构 IO 层，统一为异步安全文件操作。
- 引入基于 `contextvars` 的请求上下文隔离。
- 修复核心并发竞态条件，增强数据访问安全性。
- 将阻塞型 IO 移出主事件循环，降低死锁风险。
- 为高并发工具与 Agent 调度提供稳定基础。

---

## v2.6.0 非阻塞调度循环与联系人能力

将 AI 请求调度改为基于模型的非阻塞循环，显著提升了并发处理能力。新增 QQ 用户与群组管理工具集，扩展了联系人与成员信息查询能力。

- 新增 QQ 用户与群组管理工具集，扩展联系人查询能力。
- 重构成员信息查询链路，统一工具组织方式。
- 将队列调度改为基于模型的非阻塞循环，减少串行阻塞。
- 提升高并发场景下的请求吞吐与调度稳定性。
- 同步更新版本与配套文档说明。

---

## v2.5.1 Python 解释器工具接入

接入 Python 解释器工具，基于 Docker 提供隔离执行环境。支持在运行时安全执行 Python 代码，为代码交付与分析能力提供基础。

- 新增 Python 解释器工具。
- 基于 Docker 提供隔离执行环境，提升安全性。
- 支持在运行时执行 Python 代码并返回结果。
- 为代码执行类能力提供独立工具入口。

---

## v2.5.0 AI 请求层重构与 `/stats` 上线

重构了 AI 请求层，理顺了调用与统计链路。上线 `/stats` 可视化统计命令，支持 Token 用量统计与图表展示。

- 重构 AI 请求层，理顺调用与统计链路。
- 新增 Token 用量统计能力。
- 上线 `/stats` 可视化统计与分析入口。
- 为用量观测补充图表和聚合展示基础。
- 改进 CI 中 Ruff 和 MyPy 的缓存配置。

---

## v2.4.0 核心架构解耦与记忆增强

模块化解耦了主 AI、安全检查与命令系统。增强了记忆系统与 OneBot 群组管理能力，优化了群聊上下文处理与日志系统。

- 重构核心架构，实现模块化解耦。
- 增强记忆系统与 OneBot 群组管理相关能力。
- 优化群聊上下文处理，改善运行时状态组织。
- 增强日志系统，提供更丰富的观测信息与彩色输出。
- 新增基于 `uv` 的自动化代码质量检查工作流。
- 优化 GitHub Actions 缓存策略，降低 CI 成本。

---

## v2.3.0 MCP 接入与多工具调度

正式接入 MCP (Model Context Protocol)，支持通过标准配置连接外部工具。定时任务新增多工具执行支持，允许串行或并行运行。

- 新增 MCP 支持，可通过标准 JSON 配置外部工具连接。
- 基于 `fastmcp` 驱动 MCP 接入，提升扩展规范性。
- 定时任务新增多工具执行，支持串行与并行模式。
- 补充 Prompt 文档与 Agent 说明，明确工具执行模式。

---

## v2.2.6 非 URL 文件输入支持

`download_file` 工具新增对本地文件路径的支持，优化了目标解析逻辑。允许非 URL 文件直接进入下载与分析流程，提升了本地资源使用的便利性。

- `download_file` 工具新增对本地文件路径的支持。
- 优化非 URL 文件的目标解析逻辑。
- 移除文件分析前必须转换为网络地址的限制。
- 提升本地资源接入文件工具链时的可用性。

---

## v2.2.5 文件消息类型补全处理

补全了对文件、视频、录音等消息类型的处理链路。修复了缺失类型时的兼容性问题，降低了多媒体消息解析失败率。

- 补充对文件消息的完整处理链路。
- 修复缺失 `file`、`video`、`record`、`audio` 等消息类型时的兼容问题。
- 降低多媒体消息进入主流程时的解析失败率。
- 打通文件下载与分析的输入前置。

---

## v2.2.4 Toolsets 分层与安全回复优化

引入 `toolsets` 分层结构，按分类暴露工具前缀。重构 Skills 加载逻辑，新增工具加载统计日志。优化安全拦截回复提示词，减少无效输出。

- 引入 `toolsets` 工具层级，降低工具命名歧义。
- 重构 Skills 加载逻辑，解耦依赖并统一发现流程。
- 新增工具加载统计日志，提升技能注册可见性。
- 将部分渲染与调度能力迁入新的工具集结构。
- 优化注入防护回复提示词，采用更自然的风格。
- 缩短安全拦截回复长度，减少干扰。

---

## v2.2.3 调度指令精度与发布检查增强

优化了 `scheduler_agent` 的 Prompt 与文档，提升定时调用意图识别准确度。在发布流程中集成 Lint 检查，提前拦截风格与静态错误。

- 优化 `scheduler_agent` 的 Prompt 和 Intro，提升意图对齐。
- 为发布流程补充 Lint 集成，提前拦截代码问题。
- 新增 `ci` 依赖组，统一 CI 环境下的质量检查入口。
- 升级 Ruff 版本并同步版本号。

---

## v2.2.2 放宽 Python 版本要求

将 Python 版本要求放宽至 `>=3.10`，降低了部署与试用门槛，减少了因解释器版本不符导致的安装失败。

- 将 Python 版本支持范围扩展到 `>=3.10`。
- 降低用户部署和试用的环境门槛。
- 减少因解释器版本不符导致的安装失败。
- 同步更新版本声明与发布配置。

---

## v2.2.1 README 资源兼容性修复

修复了 README 中本地图片路径在外部平台（如 PyPI）下的显示问题，统一使用 GitHub Raw URL 以保持显示一致性。

- 将 README 中的图片引用改为 GitHub Raw URL。
- 提升 README 在 GitHub、PyPI 等平台中的显示一致性。
- 解决相对路径图片在非仓库目录下失效的问题。
- 保持文档结构不变，修复资源访问方式。

---

## v2.2.0 PyPI 发布与包名调整

正式面向 PyPI 发布，包名调整为 `Undefined-bot`。新增自动发布流程，并保留原有 CLI 启动方式，降低迁移成本。

- 新增基于 Trusted Publishing 的 PyPI 自动发布流程。
- 将 PyPI 包名调整为 `Undefined-bot`。
- 保持 CLI 启动命令不变，兼容既有使用方式。
- 补充 PyPI 安装说明和发布文档。
- 完善安装路径，支持源码与安装包分发。

---

## v2.1.1 AI 请求兼容性修复

修复了 OpenAI 请求链路中的兼容性问题，增强了日志与错误处理。优化了 Release 流程中的注释提取与说明生成逻辑。

- 修复工具响应未正确写回会话历史导致的 API 兼容性问题。
- 增强 AI 请求日志与错误处理，便于定位失败原因。
- 修复 Agent 调用链中可能触发的 HTTP 400 错误。
- 调整 Release 注释提取逻辑，区分标题与正文。
- 优化自动发布说明生成，提升文档质量。

---

## v2.1.0 日志可观测性与持久化增强

大幅增强了系统级日志的可观测性，完善了 AI 调用、工具执行与消息流转的记录。实现了定时任务与摘要结果的本地持久化，并建立了 GitHub Release 自动化工作流。

- 增强 AI 调用、工具执行和消息流转日志，提升排障能力。
- 为定时任务增加本地持久化存储，降低数据丢失风险。
- 为 AI 对话结束摘要增加持久化能力。
- 为所有 Agent 补充 `get_current_time` 工具，增强时间感知。
- 统一 Agent 介绍文档，清理过时工具。
- 新增 GitHub Release 自动化工作流与变更日志生成。

---

## v2.0.0 Skills 架构与 CLI 入口

将原有工具体系重构为 Skills 架构，区分基础工具与智能 Agent。新增 CLI 启动入口与定时任务能力，独立了队列管理服务。

- 重构工具体系为 Skills 架构，引入注册表机制。
- 增加 CLI 启动入口，支持更便捷的运行方式。
- 引入并行工具执行能力，提升效率。
- 新增基于 Crontab 的定时任务能力及 `scheduler_agent`。
- 拆分队列管理为独立的 `QueueManager` 服务。
- 新增群成员信息查询工具，修复 OneBot 初始化问题。

---

## v1.0.0 初始发布与基础能力落地

首个公开版本，基于 `asyncio` 与 `aiohttp` 构建了异步机器人架构。接入 OneBot V11，集成了 AI 对话、网页抓取、多模态分析与基础记忆模块。

- 完成基于 `asyncio` 和 `aiohttp` 的异步机器人架构。
- 接入 OneBot V11，支持群聊与私聊消息处理。
- 集成 AI 对话、网页抓取、多模态分析和图像渲染能力。
- 提供消息读取、文件读取、联网抓取和图片发送等基础工具。
- 引入基础记忆、FAQ 与限流模块。

---
