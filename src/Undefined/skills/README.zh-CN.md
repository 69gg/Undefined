<p align="center">
  <a href="README.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_Switch_to_English-English-0969da?style=for-the-badge" alt="Switch to English" /></a>
  <br/>
  <sub><a href="README.md">English</a> · <b>简体中文</b></sub>
</p>

# 技能中心 (Skills Architecture)

> 👈 **[返回项目主页](../../../README.zh-CN.md)** | **[阅读详细扩展开发指南](../../../docs/development.zh-CN.md)**

技能目录，包含基础工具（tools）、智能代理（agents）、工具集合（toolsets）和 Anthropic Skills（anthropic_skills）。它构成了 Undefined 机器人的所有核心能力基座。

技能热重载删除或重命名工具时，已经开始的调用继续使用原处理器和统计对象完成，成功结果、异常与取消语义保持不变；后续调用使用重载后的技能列表。

## 目录结构

```
skills/
├── pipelines/        # 自动处理管线，斜杠命令之后、AI 之前并行检测/处理
│   ├── __init__.py
│   ├── registry.py
│   ├── models.py
│   ├── context.py
│   ├── bilibili/
│   ├── bilibili_opus/
│   ├── douyin/
│   ├── arxiv/
│   ├── github/
│   └── jm/
│
├── tools/          # 基础小工具，直接暴露给 AI 调用
│   ├── __init__.py
│   ├── end/
│   ├── get_current_time/
│   ├── get_picture/
│   ├── python_interpreter/
│   └── ...
│
├── agents/         # 智能代理，封装复杂任务的 AI Agent
│   ├── __init__.py
│   ├── web_agent/
│   │   ├── tools/
│   │   ├── config.json
│   │   ├── handler.py
│   │   ├── prompt.md
│   │   └── intro.md
│   ├── file_analysis_agent/
│   ├── naga_code_analysis_agent/
│   ├── info_agent/
│   ├── entertainment_agent/
│   └── code_delivery_agent/
│
├── toolsets/       # 工具集合，按功能分类组织
│   ├── __init__.py
│   ├── music/      # lxmusic2api 高层音乐工具（仅主 AI）
│   ├── render/     # 渲染工具集
│   │   ├── render_html/
│   │   ├── render_latex/
│   │   └── render_markdown/
│   └── automation/  # 条件驱动自动化
│       ├── list/ get/ create/ update/ delete/ set_enabled/
│
├── commands/       # 平台级斜杠指令，以插件形式动态加载
│   ├── __init__.py
│   ├── help/
│   ├── stats/
│   ├── admin/
│   └── ...
│
└── anthropic_skills/  # Anthropic Skills（SKILL.md 格式）
    ├── __init__.py
    ├── loader.py
    └── <skill-name>/
        ├── SKILL.md       # 必须：YAML frontmatter + Markdown body
        ├── references/    # 可选：参考文档
        ├── scripts/       # 可选：脚本文件
        └── assets/        # 可选：资源文件
```

## 工具、智能体、工具集与 Anthropic Skills 对比

### 自动处理管线

- **定位**: 消息进入 AI 前的自动预处理能力，例如 Bilibili、arXiv、GitHub 链接提取；斜杠命令优先级更高，命中后不触发管线。
- **调用方式**: `MessageHandler` 自动调用，不暴露给 AI 主动调用。
- **命名规则**: `pipelines/<name>/`，`config.json` 中的 `name` 必须与命中结果一致。
- **目录结构**: `pipelines/{pipeline_name}/config.json + handler.py`。
- **执行方式**: 同一条非命令消息会并行检测全部管线，并行处理全部命中结果；处理产出的消息通过统一发送层写入历史并自动登记本地媒体/文件附件后，再进入 AI 自动回复。
- **热重载**: 跟随 `[skills]` 的 `hot_reload`、`hot_reload_interval`、`hot_reload_debounce` 配置。
- **示例**: `bilibili`, `bilibili_opus`, `douyin`, `arxiv`, `github`, `jm`

### 基础工具

- **定位**: 单一功能的原子操作
- **调用方式**: 注册到主 AI 完整工具池；启用 Tool Search 时，除始终加载项外由主 AI 按需检索 schema
- **Agent 可见性**: 默认仅主 AI 可见；可通过 `skills/tools/{tool_name}/callable.json` 按白名单暴露给 Agent
- **命名规则**: 简单名称（如 `end`, `get_current_time`）；发消息等带业务前缀的能力在工具集里（如 `messages.send_message`）
- **适用场景**: 通用、高频使用的简单操作
- **示例**: `end`, `get_current_time`, `get_picture`, `python_interpreter`

### 工具集

- **定位**: 按功能分类的相关工具组
- **调用方式**: 注册到主 AI 完整工具池；启用 Tool Search 时按需检索 schema
- **Agent 可见性**: 默认仅主 AI 可见；可通过 `skills/toolsets/{category}/{tool_name}/callable.json` 按白名单暴露给 Agent
- **命名规则**: `{category}.{tool_name}`（如 `render.render_html`, `automation.create`）
- **目录结构**: `toolsets/{category}/{tool_name}/`
- **适用场景**: 功能相关、需要分组管理的工具
- **示例**: `render.render_html`, `automation.create`, `render.render_markdown`

### 智能体

- **定位**: 封装复杂任务的 AI Agent
- **调用方式**: 注册到主 AI 完整工具池，内部可调用多个子工具；主 AI 启用 Tool Search 时其 schema 同样按需加载
- **命名规则**: Agent 名称（如 `web_agent`, `file_analysis_agent`）
- **参数**: 统一使用 `prompt` 参数，由 Agent 内部解析
- **适用场景**: 复杂场景、领域特定任务、需要多步推理
- **特性**: 支持自动发现子工具并注册
- **示例**: `web_agent`, `file_analysis_agent`, `naga_code_analysis_agent`

### Anthropic Skills

- **定位**: 领域知识/指令注入，遵循 [agentskills.io](https://agentskills.io) 开放标准
- **调用方式**: 注册为 `skills-_-<name>` function tool，AI 调用后返回完整指令内容
- **命名规则**: 内部 `skills.<name>`，注册为 `skills-_-<name>`（分隔符取 TOML 中 `[tools].dot_delimiter`，`Config` 属性名为 `tools_dot_delimiter`）
- **目录结构**: `anthropic_skills/<skill-name>/SKILL.md` 或 `agents/<agent>/anthropic_skills/<skill-name>/`
- **适用场景**: 提供领域专业知识、工作流程指导、最佳实践
- **特性**: 渐进式披露（元数据始终注入，完整内容按需获取）、热重载；启用 Tool Search 时，对应 function schema 也可能需要先检索
- **示例**: `pdf-processing`, `code-review`, `data-analysis`

## 运行机制（重要）

- **注册表 handler 导入与校验**: 启动时读取 `config.json` 建立 schema，并立即导入每个 `handler.py`；导入失败的技能会记录 `load_error`、打印错误日志，并从对外 schema 中排除，主 AI 不会看到不可调用的技能。
- **handler 模块名即真实包路径**: 随包技能的 handler 按 `Undefined.skills.<...>.handler` 导入，因此 `handler.py` 内可以使用同目录相对导入（`from .helper import ...`）；常规 `import` 与注册表加载得到同一个模块对象。模块名以真实包根 `Undefined/skills` 为准，与注册表把哪一层目录当作 `base_dir` 无关——Agent 私有工具（`agents/<agent>/tools/<tool>/handler.py`）同样是 `Undefined.skills.agents.<agent>.tools.<tool>.handler`，不会退化成不存在的 `Undefined.skills.tools.<tool>`。
- **模型 schema 按需投影**: 可通过 `skills.tool_search_enabled`（即 `[skills]` 下的 `tool_search_enabled`）让主 AI 首轮只看到配置为始终加载的工具和 `tool_search` schema，其余工具以名称目录提示，检索后从下一模型轮开始可调用。它只降低模型上下文占用，不会卸载注册表或提前导入 handler；子 Agent 不使用该投影。
- **结构化日志 + 统计**: 统一输出 `event=execute`、`status=success/timeout/error` 等结构化字段，并记录执行耗时与成功/失败计数。
- **超时与取消**: 工具 / 工具集执行默认 480 秒超时（Agent 调用未启用超时），超时会返回提示并记录统计。
- **热重载**: 自动扫描 `skills/` 目录，检测到 `config.json` 或 `handler.py` 变更后自动重载。

Tool Search 的配置、查询语法、请求级生命周期和权限边界详见 [Tool Search 按需工具加载](../../../docs/tool-search.zh-CN.md)。

## 选择指南

| 特性 | 自动处理管线 | 基础工具 | 工具集 | 智能体 | 平台指令 (Commands) | Anthropic Skills |
|------|--------------|----------|--------|--------|------------------|------------------|
| 复杂度 | 中 | 低 | 中 | 高 | 中（独立执行逻辑） | 低（纯提示词） |
| 调用层级 | 消息预处理自动调用 | 直接调用 | 直接调用 | 间接调用 | 被群聊拦截器直接执行 | 直接调用（tool） |
| 内部工具 | 无 | 无 | 无 | 可包含多个子工具 | 无 | 无（知识注入） |
| 适用场景 | 链接/内容自动提取 | 通用原子操作 | 功能分组工具 | 领域复杂任务 | 基础系统管理与控制 | 领域知识/指导 |
| 格式 | config.json + handler.py | config.json + handler.py | config.json + handler.py | config.json + handler.py + prompt.md | config.json + handler.py | SKILL.md |

## 添加新技能

### 添加自动处理管线

1. 在 `skills/pipelines/` 下创建新目录
2. 添加 `config.json`，包含 `name`、`description`、`order` 和 `enabled`
3. 添加 `handler.py`，必须包含 `async def detect(context)` 与 `async def process(detection, context)`
4. 自动被 `PipelineRegistry` 发现和注册，并支持热重载

详细说明请参考 [自动处理管线开发指南](../../../docs/pipelines.zh-CN.md)。

### 添加基础工具

1. 在 `skills/tools/` 下创建新目录
2. 添加 `config.json`（工具定义，OpenAI 函数调用格式）
3. 添加 `handler.py`（执行逻辑，必须包含 `async def execute(args, context)`）
4. 自动被 `ToolRegistry` 发现和注册

### 添加工具集

1. 在 `skills/toolsets/` 下创建分类目录（如 `my_category/`）
2. 在分类目录下创建工具目录（如 `my_tool/`）
3. 添加 `config.json`（工具定义）
4. 添加 `handler.py`（执行逻辑）
5. 自动被 `ToolRegistry` 发现和注册，名称为 `my_category.my_tool`
6. （可选）添加 `callable.json` 将该工具按白名单暴露给 Agent

详细说明请参考 [toolsets/README.md](./toolsets/README.zh-CN.md)

### 添加智能体

1. 在 `skills/agents/` 下创建新目录
2. 添加 `intro.md`（给主 AI 看的能力说明）
3. （可选）生成 `intro.generated.md`（自动补充说明，系统启动时可自动生成）
4. 添加 `prompt.md`（智能体系统提示词）
5. 添加 `config.json`（Agent 定义）
6. 添加 `handler.py`（Agent 执行逻辑）
7. 在 `tools/` 子目录中添加子工具（可选）
8. 自动被 `AgentRegistry` 发现和注册

### 添加 Anthropic Skills

**全局 Skills（所有 AI 可用）：**

1. 在 `skills/anthropic_skills/` 下创建新目录（如 `pdf-processing/`）
2. 添加 `SKILL.md` 文件，包含 YAML frontmatter 和 Markdown 正文
3. 目录名应与 `name` 字段一致
4. 自动被 `AnthropicSkillRegistry` 发现并注册为 `skills-_-<name>` 工具

**Agent 私有 Skills（仅该 Agent 可用）：**

1. 在 `skills/agents/<agent_name>/anthropic_skills/` 下创建 skill 目录
2. 添加 `SKILL.md` 文件
3. Agent 执行时自动发现并加载，工具仅对该 Agent 可见

### 添加平台斜杠指令 (Commands)

详细说明请参考 [顶级斜杠指令指南](../../../docs/slash-commands.zh-CN.md)。
1. 在 `skills/commands/` 下创建新目录
2. 添加 `config.json`（设定命令的前缀、优先级和权限限定）
3. 添加 `handler.py`（执行逻辑，接收和回复用户的直接指令）
4. 自动被 `CommandRegistry` 发现和注册

**SKILL.md 格式示例：**

```yaml
---
name: pdf-processing
description: 从 PDF 文件中提取文本和表格，填写表单。当用户提到 PDF、表单或文档提取时使用。
---

# PDF 处理指南

## 文本提取

使用 pdfplumber:

```python
import pdfplumber

with pdfplumber.open("file.pdf") as pdf:
    text = pdf.pages[0].extract_text()
```

## 表格提取

```python
tables = pdf.pages[0].extract_tables()
```

## 最佳实践

1. 处理大文件时使用分页加载
2. 表格提取前检查是否有表格
3. 中文 PDF 可能需要指定编码
```

**规范要求：**

| 字段 | 必填 | 约束 |
|------|------|------|
| `name` | 是 | 小写字母/数字/连字符，最大64字符，不能以连字符开头/结尾 |
| `description` | 是 | 最大1024字符，应说明**做什么**和**何时使用** |
| Markdown 正文 | 否 | 详细指令/知识内容，建议 < 5000 字符 |

## 最佳实践与移植指南

为了确保技能目录 (`skills/`) 的可移植性（例如直接移动到其他项目中使用），请遵循以下准则：

1.  **依赖边界（硬规则）**:
    -   `handler.py` 只允许依赖：Python 标准库、第三方包（如 `httpx`、`pillow`）、`skills/` 内部模块（`Undefined.skills.*` 或同目录相对导入），以及 `context` 注入的依赖。
    -   **不允许**直接 `import` `skills/` 之外的仓库模块（如 `Undefined.services.*`、`Undefined.utils.*`、`Undefined.config`）；需要跨技能共享的 helper 放到 [`src/Undefined/skills/shared.py`](shared.py) 这类 skills 内模块。
    -   这条规则由 `tests/test_skills_import_boundary.py` 机械校验：新增越界导入会直接让测试失败。历史越界导入记录在该测试的基线里，重构时应顺带删除对应条目（棘轮只减不增）。

2.  **从执行上下文获取请求信息**（推荐）:
    -   运行时把 group_id、user_id、request_id 等放进 `context`，handler 直接读取即可，不要自己 import 仓库内部的上下文模块。
    -   若确实需要进程级请求隔离（并发下跨协程读取当前请求），使用 `context` 传入的客户端/服务对象，而不是引入全局状态。

    ```python
    async def execute(args, context):
        # 优先从 args 获取（用户显式指定），否则回退到执行上下文
        group_id = args.get("group_id") or context.get("group_id")
        user_id = args.get("user_id") or context.get("user_id")
        request_id = context.get("request_id", "-")

        if not group_id:
            return "无法确定群ID"

        # 使用 group_id 进行操作...
    ```

3.  **使用 Context 注入外部依赖**:
    -   如果需要使用外部项目的功能（如数据库连接、特殊的渲染函数），通过 `context` 参数传入。
    -   主程序（`handlers/` 或 `ai/` 运行时）负责在调用时将这些依赖放入 `context`。

    ```python
    # 错误的做法
    from MyProject.utils import heavy_function
    
    async def execute(args, context):
        await heavy_function()
    
    # 正确的做法
    async def execute(args, context):
        heavy_func = context.get("heavy_function")
        if not heavy_func:
            return "依赖未注入"
        await heavy_func()
    ```

4.  **兼容旧写法的读取顺序**（仅在必要时使用）:
    -   历史 handler 可能从多处取值，推荐优先级为：`args` > `context` > 旧字段（已废弃）。

    ```python
    async def execute(args, context):
        group_id = args.get("group_id") or context.get("group_id")
    ```

5.  **统一的加载机制**:
    -   所有工具和 Agent 均通过统一加载器自动加载（支持延迟加载与热重载）。
    -   保持目录结构（`config.json` + `handler.py`）的一致性。

6.  **异步安全 I/O**:
-   避免在 `handler.py` 中进行阻塞式磁盘 I/O（大量 `open()` / 读写大文件 / 频繁 flush）。如必须使用同步 I/O，请用 `asyncio.to_thread` 移出事件循环。
-   不要引入平台专用锁实现（如 `fcntl`）；在本仓库内读写 JSON/行追加请优先复用 `src/Undefined/utils/io.py`（跨平台锁 + 原子写入）。
