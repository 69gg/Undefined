# web_agent 智能体

用于网络搜索与网页抓取，支持结合 MCP 的浏览器能力。
默认子工具包括：
- `ai_search`：基于支持联网搜索模型（`[models.search]`）的 AI 联网搜索工具（需显式启用），调用时使用 `search_request` 自然语言完整叙述搜索要求；工具会向联网搜索模型注入当前服务端时间、必须先搜索、交叉检索、禁止编造和必须给来源的约束
- `deepseek_search`：基于 DeepSeek Search API 的联网搜索工具（需配置 `[search.deepseek].api_key` 并开启 `search.deepseek_search_enabled`），支持文本搜索（`text`，含 `site:`/`after:`/`before:`/`lang:` 等语法）、以文搜图（`text_to_image`）与以图搜图（`image_to_image`，支持 URL 或会话附件 UID 自动转 Base64），图片结果会自动注册前 5 张为会话附件 UID
- `firecrawl_search`：Firecrawl Search 工具（需显式启用），支持 API Key；未填写 Key 时使用 Firecrawl keyless 搜索
- `web_search`：基于 SearXNG 的搜索工具，返回标题、URL、发布时间与摘要，支持 `time_range` 与 `categories` 过滤
- `crawl_webpage`：读取网页正文（启用 `search.deepseek_fetch_enabled` 后按 `search.fetch_priority` 在 DeepSeek Fetch 与 crawl4ai 间优先路由并自动回退）

搜索工具选择由 `[search].priority` 注入提示词引导；关闭的搜索工具会从 `web_agent` 工具列表中隐藏。

目录结构：
- `config.json`：智能体定义
- `intro.md`：能力说明
- `prompt.md`：系统提示词
- `tools/`：网页相关工具
- `mcp.json`（可选）：智能体私有 MCP 配置

运行机制：
- 由 `AgentRegistry` 自动发现并注册
- 若存在 `mcp.json`，调用该智能体时会临时加载 MCP 工具

开发提示：
- 网页抓取需关注网络超时与安全过滤
