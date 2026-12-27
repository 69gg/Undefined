<p align="center">
  <a href="ARCHITECTURE.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="" /></a>
</p>

# Undefined Detailed Architecture

## 1. Full System Architecture

```mermaid
graph TB
    %% ==================== External Entities ====================
    subgraph External["External Entities Layer"]
        User([User])
        Admin([Admin])
        OneBotServer["OneBot Protocol Endpoint<br/>(NapCat / Lagrange.Core)"]
        LLM_API["LLM API Providers<br/>(OpenAI / Claude / DeepSeek / etc.)"]
    end

    %% ==================== Core Entrypoint Layer ====================
    subgraph EntryPoint["Core Entrypoint Layer (src/Undefined/)"]
        Main["main.py<br/>Startup Entrypoint"]
        ConfigLoader["ConfigManager<br/>Configuration Manager<br/>[config/manager.py + loader.py]"]
        ConfigHotReload["ConfigHotReload<br/>Hot-Reload Applier<br/>[config/hot_reload.py]"]
        ConfigModels["Config Models<br/>[config/models.py]<br/>ChatModelConfig<br/>VisionModelConfig<br/>SecurityModelConfig<br/>AgentModelConfig"]
        OneBotClient["OneBotClient<br/>WebSocket Client<br/>[onebot/]"]
        Context["RequestContext<br/>Request Context<br/>[context.py]"]
        WebUI["webui.py<br/>Configuration Console<br/>[src/Undefined/webui.py]"]
    end

    %% ==================== Message Processing Layer ====================
    subgraph MessageLayer["Message Processing Layer (src/Undefined/)"]
        MessageHandler["MessageHandler<br/>Message Handler<br/>[handlers/]"]
        AutomationService["AutomationService<br/>Automation Runtime<br/>[automations/service.py]<br/>• Event Matching • DAG Execution<br/>• APScheduler Time Triggers"]

        subgraph BilibiliModule["Bilibili Module (bilibili/)"]
            BilibiliParser["parser.py<br/>Identifier Parsing<br/>• BV/AV ID • URL<br/>• b23.tv Short Link • Mini-Program JSON"]
            BilibiliDownloader["downloader.py<br/>Video Download<br/>• DASH Stream • ffmpeg Merge"]
            BilibiliSender["sender.py<br/>Video Delivery<br/>• Video Message • Fallback Info Card"]
        end

        subgraph GitHubModule["GitHub Module (github/)"]
            GitHubParser["parser.py<br/>Repository ID Parsing<br/>• URL • SSH • owner/repo • JSON"]
            GitHubClient["client.py<br/>Public API Fetch<br/>• Repo Info • contributors"]
            GitHubSender["sender.py<br/>Image Card Delivery<br/>• Avatar • Bio • Stats"]
        end

        subgraph JmModule["JM Module (jm/)"]
            JmParser["parser.py<br/>Album ID Parsing<br/>• JM+Digits • JM URL • Share Card"]
            JmDownloader["downloader.py<br/>Full-Album Download & Build<br/>• jmcpy Per-Chapter Download<br/>• Merge into Encrypted PDF"]
            JmSender["sender.py<br/>Merged-Forward Delivery<br/>• Info/Password/PDF • Fallback"]
        end

        subgraph SecurityLayer["Security Defense (services/)"]
            SecurityService["SecurityService<br/>Security Service<br/>• Injection Detection<br/>• Rate Limiting<br/>[security.py]"]
            InjectionAgent["InjectionResponseAgent<br/>Injection Response Generator<br/>[injection_response_agent.py]"]
        end
        
        CommandDispatcher["CommandDispatcher<br/>Command Dispatcher<br/>• /help /stats /admin<br/>• /bugfix /faq<br/>[services/command.py]"]

        MessageBatcher["MessageBatcher<br/>Same-Sender Short-Window Batching<br/>• Bucketed by (scope, sender_id)<br/>• T1=window_seconds ends batch<br/>• T2=pre_send_seconds speculative pre-send<br/>• Poke / in-buffer @bot bypass<br/>• Leading @bot routes batch to mention lane<br/>[services/message_batcher/]"]

        subgraph StandaloneAgents["Standalone Agent Pipeline (services/)"]
            ReplyJudge["ReplyJudge<br/>Batched N-Reviewer Reply Judge<br/>• Queue: __reply_judge__<br/>• N concurrent reviewers / batch<br/>• Valid-vote silence % (Fail-Open)<br/>[services/reply_judge.py]"]
            SilentMemory["SilentMemory<br/>Background Memory Extraction<br/>• Queue: __silent_memory__<br/>• Triggered on silence verdict<br/>• register_sink extension point<br/>[services/silent_memory.py]"]
            MessagePolish["MessagePolish<br/>Outbound Persona Polishing<br/>• Queue: __message_polish__<br/>• AI-generated outbound text<br/>• Placeholder anchor protection<br/>[services/message_polish.py]"]
            StandaloneRuntime["StandaloneAgentRuntime<br/>Shared XML Context &<br/>Read-Only Tool Loop<br/>[standalone_agent_runtime.py]"]
        end

        subgraph QueueSystem["Station-Train Queue System (services/)"]
            AICoordinator["AICoordinator<br/>AI Coordinator<br/>• Prompt Building<br/>• Queue Management<br/>• Reply Execution<br/>[services/coordinator/]"]
            QueueManager["QueueManager<br/>Queue Manager<br/>[queue_manager.py]"]
            
            subgraph ModelQueues["ModelQueue Group (Isolated per Model)"]
                Q_SuperAdmin["Superadmin Queue<br/>Priority: Highest"]
                Q_Private["Private Chat Queue<br/>Priority: High"]
                Q_Mention["Group @mention Queue<br/>Priority: Medium"]
                Q_Normal["Group Normal Queue<br/>Priority: Normal<br/>Auto-trim: Keep Latest 2"]
            end
            
            DispatcherLoop[("Per-Model Paced<br/>Dispatch Loop<br/>Default 1Hz")]
        end
    end

    %% ==================== AI Core Capabilities Layer ====================
    subgraph AILayer["AI Core Capabilities Layer (src/Undefined/ai/)"]
        AIClient["AIClient<br/>AI Client Main Entry<br/>[ai/client/]<br/>• Skill Hot Reload • MCP Init<br/>• Agent Intro Generation"]
        
        subgraph AIComponents["AI Components"]
            PromptBuilder["PromptBuilder<br/>Prompt Builder<br/>[ai/prompts/]"]
            ToolSearchSession["ToolSearchSession<br/>Per-Request On-Demand Tool Projection<br/>[ai/tool_search.py]<br/>• Name Search • Per-Turn Schema Expansion"]
            ModelRequester["ModelRequester<br/>Model Requester<br/>[ai/llm/]<br/>• OpenAI SDK • Tool Sanitization<br/>• Thinking Extraction"]
            ToolManager["ToolManager<br/>Tool Manager<br/>[tooling.py]<br/>• Tool Execution • Agent Tool Merge<br/>• MCP Tool Injection"]
            MultimodalAnalyzer["MultimodalAnalyzer<br/>Multimodal Analyzer<br/>[ai/multimodal/]<br/>• Image/Audio/Video"]
            SummaryService["SummaryService<br/>Summary Service<br/>[summaries.py]<br/>• Chat History Summary<br/>• Title Generation"]
            TokenCounter["TokenCounter<br/>Token Statistics<br/>[tokens.py]"]
            Parsing["Parsing<br/>Response Parsing<br/>[parsing.py]"]
        end
    end

    %% ==================== Skills System Layer ====================
    subgraph SkillsLayer["Skills System (src/Undefined/skills/)"]
        subgraph RegistryLayer["Registry Core"]
            ToolRegistry["ToolRegistry<br/>Tool Registry<br/>[registry.py]<br/>• Lazy Loading • Hot Reload Support<br/>• Execution Stats"]
            AgentRegistry["AgentRegistry<br/>Agent Registry<br/>[registry.py]<br/>• Agent Discovery • Tool Aggregation"]
            AgentToolRegistry["AgentToolRegistry<br/>Agent-Dedicated Tool Registry<br/>[agents/agent_tool_registry.py]<br/>• MCP Support"]
            IntroGenerator["IntroGenerator<br/>Agent Intro Generator<br/>[agents/intro_generator.py]<br/>• Auto Hash Check<br/>• intro.generated.md"]
            AnthropicSkillRegistry["AnthropicSkillRegistry<br/>Anthropic Skills Registry<br/>[anthropic_skills/]<br/>• SKILL.md Parsing<br/>• Progressive Disclosure"]
        end
        
        subgraph AtomicTools["Atomic Tools (skills/tools/)"]
            T_End["end<br/>End Conversation"]
            T_Python["python_interpreter<br/>Python Interpreter"]
            T_Time["get_current_time<br/>Get Current Time"]
            T_GetPicture["get_picture<br/>Get Picture"]
            T_GetUserInfo["get_user_info<br/>Get User Info"]
            T_ArxivPaper["arxiv_paper<br/>arXiv Paper Send / UID Lookup"]
            T_BilibiliVideo["bilibili_video<br/>Bilibili Video Download & Send / UID Lookup"]
        end
        
        subgraph Toolsets["Toolsets (skills/toolsets/, 13 Categories)"]
            TS_Group["group.*<br/>• get_member_list<br/>• get_member_info<br/>• get_honor_info<br/>• get_files"]
            TS_Messages["messages.*<br/>• send_message<br/>• get_recent_messages<br/>• get_forward_msg"]
            TS_Memory["memory.*<br/>• add / delete<br/>• list / update"]
            TS_Contacts["contacts.*<br/>• query_friends<br/>• query_groups"]
            TS_GroupAnalysis["group_analysis.*<br/>• member_structure<br/>• message_mix<br/>• member_activity<br/>• activity_trend<br/>• inactive_risk<br/>• member_messages<br/>• join_statistics<br/>• new_member_activity"]
            TS_Notices["notices.*<br/>• list / get / stats"]
            TS_Render["render.*<br/>• render_html<br/>• render_latex<br/>• render_markdown"]
            TS_Automation["automation.*<br/>• list / get / create<br/>• update / delete / set_enabled"]
            TS_Cognitive["cognitive.*<br/>• search_events<br/>• get_profile<br/>• search_profiles"]
            TS_MCP["mcp.*<br/>MCP Toolset"]
            TS_Memes["memes.*<br/>• search_memes<br/>• send_meme_by_uid"]
        end
        
        subgraph IntelligentAgents["Intelligent Agents (skills/agents/, 7 Agents)"]
            A_Info["info_agent<br/>Information Query Assistant<br/>(17 tools)<br/>• weather_query<br/>• *hot trends<br/>• bilibili_*<br/>• arxiv_search<br/>• jm_search<br/>• whois"]
            A_Web["web_agent<br/>Web Search Assistant<br/>(5 tools + MCP)<br/>• ai_search<br/>• deepseek_search<br/>• firecrawl_search<br/>• web_search<br/>• crawl_webpage<br/>• Playwright MCP"]
            A_File["file_analysis_agent<br/>File Analysis Assistant<br/>• extract_* (PDF/Word/Excel/PPT)<br/>• describe_pdf_page<br/>• analyze_code<br/>• analyze_multimodal"]
            A_Naga["naga_code_analysis_agent<br/>NagaAgent Code Analysis<br/>(7 tools)<br/>• read_file / glob<br/>• search_file_content"]
            A_Self["undefined_self_code_agent<br/>Undefined Self-Code Inspector<br/>(4 tools)<br/>• read_file / list_directory<br/>• glob / search_file_content"]
            A_Entertainment["entertainment_agent<br/>Entertainment Assistant<br/>(9 tools)<br/>• ai_draw_one<br/>• horoscope<br/>• video_random_recommend"]
            A_Code["code_delivery_agent<br/>Code Delivery Assistant<br/>(13 tools)<br/>• Docker Isolation<br/>• Git Repo Cloning<br/>• Code Authoring & Verification<br/>• Packaging & Upload"]
        end
        
        subgraph CommandsLayer["Platform Commands (skills/commands/)"]
            Cmd_Core["Core Commands<br/>• help • stats"]
            Cmd_Admin["Admin Commands<br/>• admin (ls/add/del)"]
            Cmd_FAQ["FAQ Commands<br/>• faq (ls/view/search/del)"]
            Cmd_Fun["Fun Commands<br/>• bugfix"]
        end
        
        subgraph MCPIntegration["MCP Integration (src/Undefined/mcp/)"]
            MCPRegistry["MCPToolRegistry<br/>MCP Tool Registry<br/>[registry.py]<br/>• Connect MCP Servers<br/>• Tool Conversion"]
            MCP_Config["MCP Config<br/>config/mcp.json<br/>(Global Config)"]
            MCP_Agent_Private["Agent Private MCP<br/>mcp.json<br/>(Per Agent)"]
        end
        
        subgraph AnthropicSkills["Anthropic Skills (skills/anthropic_skills/)"]
            AS_Registry["AnthropicSkillRegistry<br/>Skills Registry<br/>[anthropic_skills/__init__.py]<br/>• Auto Discovery • Hot Reload"]
            AS_Loader["SKILL.md Parser<br/>[anthropic_skills/loader.py]<br/>• YAML frontmatter<br/>• Markdown body"]
            AS_Global["Global Skills<br/>skills/anthropic_skills/<br/>• pdf-processing<br/>• code-review"]
            AS_Agent["Agent Private Skills<br/>agents/<name>/anthropic_skills/"]
        end
    end

    %% ==================== Storage & Context Layer ====================
    subgraph StorageLayer["Storage & Context Layer (src/Undefined/)"]
        subgraph ContextLayer["Context Management"]
            RequestContext["RequestContext<br/>[context.py]<br/>• UUID Tracing<br/>• Resource Container<br/>• Auto Propagation"]
            ContextFilter["RequestContextFilter<br/>Log Filter<br/>• request_id<br/>• group_id / user_id"]
            ResourceRegistry["ContextResourceRegistry<br/>Resource Registry<br/>[context_resource_registry.py]<br/>• Dynamic Scanning"]
        end
        
        subgraph StorageComponents["Storage Components"]
            HistoryManager["MessageHistoryManager<br/>Message History Manager<br/>[utils/history.py]<br/>• Lazy Loading<br/>• 10,000-entry Cap"]
            MemoryStorage["MemoryStorage<br/>Pinned Memos<br/>[memory.py]<br/>• 500-entry Cap<br/>• Auto Deduplication"]
            EndSummaryStorage["EndSummaryStorage<br/>Short-Term Summary Store<br/>[end_summary_storage.py]"]
            CognitiveService["CognitiveService<br/>Cognitive Memory Service<br/>[cognitive/service/]<br/>• Event Retrieval • Profile Read<br/>• Enqueue memory job"]
            CognitiveJobQueue["JobQueue<br/>Cognitive Job Queue<br/>[cognitive/job_queue.py]<br/>• Persisted Queue Order & Stage<br/>• pending/processing/failed"]
            CognitiveHistorian["HistorianWorker<br/>Background Historian<br/>[cognitive/historian/]<br/>• Concurrent Event Rewrite & Ingest<br/>• Per-Entity FIFO Merge, Reads Prior Committed Profiles<br/>• Cross-Entity Concurrency Without Holding Worker Slots"]
            CognitiveVectorStore["CognitiveVectorStore<br/>Vector Store<br/>[cognitive/vector_store.py]<br/>• events/profiles<br/>• Time-Decay Weighted Ranking<br/>• MMR Deduplication"]
            CognitiveProfileStorage["ProfileStorage<br/>Profile Storage<br/>[cognitive/profile_storage.py]<br/>• users/groups Markdown<br/>• History Snapshots"]
            MemeSystem["MemeSystem<br/>Meme Storage<br/>[memes/]<br/>• worker.py (Two-Stage Recognition)<br/>• sqlite+chromadb<br/>• Blob Persistence"]
            FAQStorage["FAQStorage<br/>FAQ Storage<br/>[faq.py]<br/>• data/faq/{group_id}/"]
            AutomationStorage["AutomationStorage<br/>Automation Storage<br/>[automations/storage.py]"]
            TokenUsageStorage["TokenUsageStorage<br/>Token Usage Stats<br/>[token_usage_storage.py]<br/>• Auto Archiving<br/>• gzip Compression<br/>• Optional Streaming TTFT/TPS"]
        end
        
        subgraph IOLayer["Async IO Layer (src/Undefined/utils/)"]
            IOUtils["IO Utils<br/>[io.py]<br/>• write_json<br/>• read_json<br/>• append_line<br/>• File Lock (flock/msvcrt) + Atomic Write"]
            CacheUtils["Cache Utils<br/>[cache.py]<br/>• Periodic Cleanup"]
            SenderUtils["Sender Utils<br/>[sender.py]"]
        end
    end

    %% ==================== Data Persistence Layer ====================
        subgraph Persistence["Data Persistence Layer (data/)"]
            Dir_History["history/<br/>• group_{id}.json<br/>• private_{id}.json"]
            Dir_FAQ["faq/<br/>• {group_id}/<br/>  - {date}-{seq}.json"]
            Dir_TokenUsage["token_usage_archives/<br/>• token_usage.jsonl<br/>• *.jsonl.gz"]
            Dir_Cognitive["cognitive/<br/>• chromadb/<br/>• profiles/<br/>• queues/"]
            File_Memory["memory.json<br/>(Pinned Memos)"]
            File_EndSummary["end_summaries.json<br/>(Short-Term Summaries)"]
            File_ScheduledTasks["automations.json<br/>(Automations)"]
            Dir_Logs["logs/<br/>• bot.log<br/>• Rotating Logs"]
            File_Config["config.toml<br/>config.local.json"]
    end

    %% ==================== Resources Layer ====================
    subgraph Resources["Resources Layer (res/)"]
        Prompts["prompts/<br/>• undefined.xml<br/>• agent_self_intro.txt<br/>• analyze_multimodal.txt"]
        Intros["agents/intro/<br/>• intro.md<br/>• intro.generated.md"]
    end

    %% ==================== Connections ====================
    %% External entities to core entrypoint
    User -->|"Message"| OneBotServer
    Admin -->|"Command"| OneBotServer
    OneBotServer <-->|"WebSocket<br/>Event / API"| OneBotClient
    
    %% Inside core entrypoint layer
    Main -->|"Init"| ConfigLoader
    Main -->|"Subscribe Changes"| ConfigHotReload
    Main -->|"Create"| OneBotClient
    Main -->|"Create"| AIClient
    ConfigLoader --> ConfigModels
    ConfigLoader -->|"Read"| File_Config
    ConfigLoader -->|"Change Callback"| ConfigHotReload
    ConfigHotReload -->|"Hot Reload"| AIClient
    ConfigHotReload -->|"Hot Reload"| QueueManager
    WebUI -->|"Read/Write"| File_Config
    OneBotClient -->|"Message Event"| MessageHandler
    
    %% Message processing layer
    MessageHandler -->|"1. Security Check"| SecurityService
    SecurityService -.->|"API Call"| LLM_API
    SecurityService -->|"Injection Attack"| InjectionAgent

    MessageHandler -->|"2. Command?"| CommandDispatcher
    CommandDispatcher -->|"Write Result to History via Unified Sender"| OneBotClient
    MessageHandler -->|"2.5 Non-Command Auto Pipeline"| BilibiliParser
    BilibiliParser -->|"BV ID"| BilibiliDownloader
    BilibiliDownloader -->|"Video File"| BilibiliSender
    BilibiliSender -->|"Send"| OneBotClient
    MessageHandler -->|"2.6 Non-Command Auto Pipeline"| GitHubParser
    GitHubParser -->|"Repo ID"| GitHubClient
    GitHubClient -->|"Public Repo Info"| GitHubSender
    GitHubSender -->|"Send Image Card"| OneBotClient

    MessageHandler -->|"2.7 Non-Command Auto Pipeline"| JmParser
    JmParser -->|"Album ID"| JmDownloader
    JmDownloader -->|"Encrypted PDF"| JmSender
    JmSender -->|"Send Merged Forward"| OneBotClient

    MessageHandler -->|"2.8 Automation"| AutomationService
    AutomationService -->|"Read/Write"| AutomationStorage
    AutomationStorage -->|"Async IO"| IOUtils
    
    MessageHandler -->|"3. Auto Reply"| AICoordinator
    AICoordinator -->|"3.1 Bucket & Wait"| MessageBatcher
    MessageBatcher -->|"3.2 Flush Batch"| AICoordinator
    AICoordinator -->|"3.3 __reply_judge__ batched queue (N concurrent)"| ReplyJudge
    ReplyJudge -->|"Silence % reached -> __silent_memory__ queue"| SilentMemory
    SilentMemory -->|"register_sink / enqueue_job"| CognitiveService
    ReplyJudge -->|"Uses"| StandaloneRuntime
    SilentMemory -->|"Uses"| StandaloneRuntime
    MessagePolish -->|"Uses"| StandaloneRuntime
    AICoordinator -->|"3.4 __message_polish__ queue"| MessagePolish
    MessagePolish -->|"Send"| OneBotClient
    AICoordinator -->|"Create Context"| RequestContext
    AICoordinator -->|"Enqueue"| QueueManager
    QueueManager -->|"Dispatch"| ModelQueues
    ModelQueues -->|"Poll & Dequeue"| DispatcherLoop
    DispatcherLoop -->|"Async Execute"| AIClient
    
    %% AI core capabilities layer
    AIClient --> PromptBuilder
    AIClient --> ToolSearchSession
    AIClient --> ModelRequester
    AIClient --> ToolManager
    AIClient --> MultimodalAnalyzer
    AIClient --> SummaryService
    AIClient --> TokenCounter
    
    ModelRequester <-->|"API Request"| LLM_API
    PromptBuilder -->|"Inject Memory"| MemoryStorage
    PromptBuilder -->|"Inject Summary"| EndSummaryStorage
    PromptBuilder -->|"Inject Cognitive"| CognitiveService
    PromptBuilder -->|"Inject History"| HistoryManager
    ToolSearchSession -->|"Inject Deferred Tool Names"| PromptBuilder
    ToolSearchSession -->|"Project Per-Turn Schema"| ModelRequester
    T_End -->|"Write Short-Term Summary"| EndSummaryStorage
    T_End -->|"enqueue_job(memo/observations)"| CognitiveService
    CognitiveService -->|"Enqueue"| CognitiveJobQueue
    CognitiveJobQueue -->|"dequeue / requeue"| CognitiveHistorian
    CognitiveHistorian -.->|"background rewrite / merge"| LLM_API
    CognitiveHistorian -->|"upsert events/profiles"| CognitiveVectorStore
    CognitiveHistorian -->|"Write Profile"| CognitiveProfileStorage
    CognitiveService -->|"query events/profiles"| CognitiveVectorStore
    CognitiveService -->|"Read Profile"| CognitiveProfileStorage
    
    ToolManager -->|"Fetch Tools"| ToolRegistry
    ToolManager -->|"Fetch Agents"| AgentRegistry
    ToolManager -->|"Fetch MCP"| MCPRegistry
    
    %% Skills system layer
    ToolRegistry --> AtomicTools
    ToolRegistry --> Toolsets
    AgentRegistry --> IntelligentAgents
    AgentRegistry -->|"Trigger"| IntroGenerator
    
    CommandDispatcher -->|"Dynamic Load"| CommandsLayer
    
    A_Web -->|"Private MCP"| MCP_Agent_Private
    MCP_Agent_Private -->|"Connect"| MCPRegistry
    MCP_Config -->|"Global MCP"| MCPRegistry
    
    %% Storage layer
    RequestContext -->|"Log Enrichment"| ContextFilter
    RequestContext -->|"Resource Scan"| ResourceRegistry
    
    MessageHandler -->|"Save Message"| HistoryManager
    AICoordinator -->|"Record Stats"| TokenUsageStorage
    CommandDispatcher -->|"FAQ Ops"| FAQStorage
    
    %% IO layer to persistence
    HistoryManager -->|"Async IO"| IOUtils
    MemoryStorage -->|"Async IO"| IOUtils
    TokenUsageStorage -->|"Async IO<br/>Auto Archive"| IOUtils
    FAQStorage -->|"Async IO"| IOUtils
    CognitiveJobQueue -->|"Async IO"| IOUtils
    CognitiveProfileStorage -->|"Async IO"| IOUtils
    
    IOUtils --> Dir_History
    IOUtils --> File_Memory
    IOUtils --> File_EndSummary
    IOUtils --> Dir_TokenUsage
    IOUtils --> Dir_FAQ
    IOUtils --> Dir_Cognitive
    IOUtils --> File_ScheduledTasks
    
    %% Resource files
    PromptBuilder -->|"Load"| Prompts
    IntroGenerator -->|"Generate"| Intros
    IntelligentAgents -->|"Read"| Intros
    
    %% Agent recursive calls
    IntelligentAgents -->|"Recursive Call"| AIClient
    
    %% Style definitions
    classDef external fill:#ffebee,stroke:#c62828,stroke-width:2px
    classDef core fill:#e3f2fd,stroke:#1565c0,stroke-width:2px
    classDef message fill:#fff3e0,stroke:#ef6c00,stroke-width:2px
    classDef ai fill:#f3e5f5,stroke:#6a1b9a,stroke-width:2px
    classDef skills fill:#e8f5e9,stroke:#2e7d32,stroke-width:2px
    classDef storage fill:#e0f7fa,stroke:#00838f,stroke-width:2px
    classDef io fill:#fce4ec,stroke:#c2185b,stroke-width:1px
    classDef persistence fill:#f5f5f5,stroke:#616161,stroke-width:1px
    classDef resource fill:#fff8e1,stroke:#ff8f00,stroke-width:1px
    classDef queue fill:#e8eaf6,stroke:#3949ab,stroke-width:2px
    classDef agent fill:#e1f5fe,stroke:#0277bd,stroke-width:2px
    
    class User,Admin,OneBotServer,LLM_API external
    class Main,ConfigLoader,ConfigHotReload,ConfigModels,OneBotClient,Context,WebUI core
    class MessageHandler,AutomationService,SecurityService,InjectionAgent,CommandDispatcher,MessageBatcher,AICoordinator,ReplyJudge,SilentMemory,MessagePolish,StandaloneRuntime message
    class AIClient,PromptBuilder,ModelRequester,ToolManager,MultimodalAnalyzer,SummaryService,TokenCounter,Parsing ai
    class ToolRegistry,AgentRegistry,AgentToolRegistry,IntroGenerator skills
    class RequestContext,ContextFilter,ResourceRegistry,HistoryManager,MemoryStorage,EndSummaryStorage,CognitiveService,CognitiveJobQueue,CognitiveHistorian,CognitiveVectorStore,CognitiveProfileStorage,FAQStorage,AutomationStorage,TokenUsageStorage storage
    class IOUtils,CacheUtils,SenderUtils io
    class Dir_History,Dir_FAQ,Dir_TokenUsage,Dir_Cognitive,File_Memory,File_EndSummary,File_ScheduledTasks,Dir_Logs,File_Config persistence
    class Prompts,Intros resource
    class QueueManager,ModelQueues,DispatcherLoop queue
    class A_Info,A_Web,A_File,A_Naga,A_Self,A_Entertainment,A_Code agent
```

## 2. Data Flow Diagram

```mermaid
sequenceDiagram
    autonumber
    participant U as User
    participant OB as OneBot<br/>Endpoint
    participant MC as main.py<br/>Entry
    participant OH as OneBotClient
    participant MH as MessageHandler
    participant SS as SecurityService
    participant CD as CommandDispatcher
    participant MB as MessageBatcher
    participant AC as AICoordinator
    participant QM as QueueManager
    participant AI as AIClient
    participant LLM as LLM API
    participant TM as ToolManager
    participant ST as Storage

    %% Message receiving flow
    U->>OB: Send message
    OB->>OH: WebSocket forward
    OH->>MC: Trigger message event
    MC->>MH: handle_message()
    
    %% Security detection
    MH->>SS: detect_injection()
    SS->>LLM: Security model check
    LLM-->>SS: Detection result
    alt Injection detected
        SS->>MH: Intercept and respond
    else Safe
        %% Command processing
        MH->>CD: Parse slash command
        alt Is command
            CD->>ST: FAQ / Admin operation
            CD->>ST: Write command output to history
            CD-->>OB: Return result
            OB->>U: Send response
        else Non-command message
            MH->>MH: Detect skills/pipelines in parallel
            opt Auto-extract pipeline matched
                MH->>MH: Process all matched extractors in parallel
                MH->>OH: Send video / card / PDF
                OH->>OB: WebSocket API
                OB->>U: Display auto-extracted result
                MH->>ST: Write extraction result to history & attachment UID
            end
            %% AI processing flow
            MH->>AC: handle_auto_reply()
            alt Poke / in-buffer @bot
                AC->>QM: Enqueue immediately by priority
            else Normal message into batch bucket
                AC->>MB: submit(BufferedMessage)
                MB-->>MB: TYPING: Reset T1/T2 silence timers
                opt T2=pre_send_seconds expires
                    MB->>AC: handle_batched_dispatch(speculative batch + BatchDispatchToken)
                    AC->>QM: Pre-enqueue to save latency
                end
                MB-->>MB: T1=window_seconds expires to end batch
                opt Speculative pre-send disabled or not yet sent
                    MB->>AC: handle_batched_dispatch(final batch)
                    AC->>QM: Enqueue by priority of first trigger
                end
            end

            %% Context creation
            AC->>AC: Create RequestContext
            AC->>ST: Save history record
            AC->>QM: add_group_mention/normal_request()
            
            %% Queue processing
            QM->>QM: Per-model paced dispatch loop
            QM->>AC: execute_reply()

            %% Standalone N-reviewer reply judge & silent memory
            opt ReplyJudge enabled & ordinary group message
                AC->>QM: Enqueue batch into __reply_judge__ queue
                QM->>AI: Dispatch batch (N reviewers run concurrently)
                AI-->>AC: Valid-vote silence % verdict (all-fail Fail-Open)
            end
            alt Silence threshold met
                AC->>QM: Enqueue async job into __silent_memory__ queue
                QM-->>ST: SilentMemory extracts observations (register_sink)
                Note over AC,ST: Early return; skips ask() and outbound delivery
            else Bypassed or reply allowed
                %% AI invocation
                AC->>AI: ask()
                
                %% Prompt construction
                AI->>ST: Load memory
                AI->>ST: Load history
                AI->>ST: Load summaries
                AI->>ST: Semantic search cognitive events + read profiles
                AI->>AI: build_messages()
                
                %% Model request
                AI->>LLM: chat.completions.create()
                
                %% Tool-call loop
                loop Up to 1000 iterations
                    LLM-->>AI: Return tool_calls
                    AI->>TM: execute_tool()
                    
                    alt Regular tool
                        TM->>ST: Execute tool
                        TM-->>AI: Tool result
                    else Agent
                        TM->>AI: Recursive call
                        AI->>LLM: Sub-request
                        LLM-->>AI: Return
                        AI-->>TM: Agent result
                        TM-->>AI: Merged result
                    end
                    
                    AI->>LLM: Continue request
                end
                
                LLM-->>AI: Final reply
                AI->>ST: Record Token usage
                AI-->>AC: Return reply content
                
                AC->>ST: Save summary
                AC->>ST: end tool enqueues cognitive job (async)
                opt MessagePolish enabled
                    AC->>QM: Enqueue polish task into __message_polish__ queue
                    QM->>AI: Outbound persona polish (anchor-protected)
                    AI-->>AC: Polished outbound text (fallback on error)
                end
                AC->>OH: Send message
                OH->>OB: WebSocket API
                OB->>U: Display reply
            end
        end
    end
```

## 3. Skills System Architecture

```mermaid
graph TB
    subgraph SkillsArchitecture["Skills System Architecture"]
        AIClient["AIClient<br/>Main Entry"]
        
        subgraph RegistrySystem["Registry System"]
            BaseRegistry["BaseRegistry<br/>Base Registry<br/>• Lazy Loading<br/>• Hot Reload<br/>• Execution Stats<br/>[registry.py]"]
            ToolRegistry["ToolRegistry<br/>Tool Registry"]
            AgentRegistry["AgentRegistry<br/>Agent Registry"]
            AgentToolReg["AgentToolRegistry<br/>Agent-Dedicated Registry<br/>• MCP Support"]
        end
        
        subgraph ToolsLayer["Tools Layer"]
            AtomicTools["Atomic Tools<br/>(skills/tools/)"]
            Toolsets["Toolsets<br/>(skills/toolsets/)"]
            
            subgraph ToolsetsDetail["Toolset Details"]
                TGroup["group.*<br/>Group Management"]
                TMsg["messages.*<br/>Messages"]
                TMem["memory.*<br/>Memory"]
                TContacts["contacts.*<br/>Contacts"]
                TGroupAnalysis["group_analysis.*<br/>Group Analytics"]
                TNotice["notices.*<br/>Notices"]
                TRender["render.*<br/>Rendering"]
                TSched["automation.*<br/>Automations"]
                TCognitive["cognitive.*<br/>Cognitive Memory"]
                TMCP["mcp.*<br/>MCP Toolset"]
                TMemes["memes.*<br/>Memes"]
            end
        end
        
        subgraph AgentsLayer["Agents Layer"]
            InfoAgent["info_agent<br/>Information Query"]
            WebAgent["web_agent<br/>Web Search<br/>• MCP Playwright"]
            FileAgent["file_analysis_agent<br/>File Analysis"]
            NagaAgent["naga_code_analysis_agent<br/>Code Analysis"]
            SelfCodeAgent["undefined_self_code_agent<br/>Self-Code Inspection"]
            EntAgent["entertainment_agent<br/>Entertainment"]
            CodeAgent["code_delivery_agent<br/>Code Delivery"]
        end
        
        subgraph CommandsLayer2["Commands Layer"]
            CmdPlugins["Command Plugins<br/>(skills/commands/)"]
        end
        
        subgraph IntroSystem["Intro System"]
            IntroGen["IntroGenerator<br/>Intro Generator"]
            IntroUtils["IntroUtils<br/>Merge Utility"]
            IntroFiles["intro.md +<br/>intro.generated.md"]
        end
        
        subgraph MCPLayer["MCP Layer"]
            MCPReg["MCPToolRegistry<br/>MCP Registry"]
            MCPGlobal["Global MCP<br/>config/mcp.json"]
            MCPAgent["Agent Private MCP<br/>{agent}/mcp.json"]
        end
    end
    
    %% Connections
    AIClient --> ToolRegistry
    AIClient --> AgentRegistry
    AIClient --> IntroGen
    
    BaseRegistry --> ToolRegistry
    BaseRegistry --> AgentRegistry
    ToolRegistry --> AtomicTools
    ToolRegistry --> Toolsets
    Toolsets --> ToolsetsDetail
    AgentRegistry --> AgentsLayer
    BaseRegistry -.->|"Pattern Reference"| CommandsLayer2
    
    AgentRegistry --> AgentToolReg
    AgentToolReg --> InfoAgent
    AgentToolReg --> WebAgent
    AgentToolReg --> FileAgent
    AgentToolReg --> NagaAgent
    AgentToolReg --> SelfCodeAgent
    AgentToolReg --> EntAgent
    
    WebAgent --> MCPAgent
    MCPAgent --> MCPReg
    MCPGlobal --> MCPReg
    
    IntroGen --> IntroFiles
    IntroUtils --> IntroFiles
    AgentsLayer --> IntroUtils
```

## 4. Storage Architecture

```mermaid
graph LR
    subgraph StorageArchitecture["Storage Architecture"]
        subgraph Context["Context"]
            RC["RequestContext<br/>• UUID<br/>• Resource Container"]
        end
        
        subgraph IOLayer["IO Layer<br/>[utils/io.py]"]
            IO["Async IO<br/>• write_json<br/>• read_json<br/>• append_line<br/>• File Locking"]
        end
        
        subgraph StorageTypes["Storage Types"]
            History["MessageHistoryManager<br/>data/history/<br/>• Lazy Loading<br/>• 10,000-entry Cap"]
            Memory["MemoryStorage<br/>data/memory.json<br/>• 500-entry Cap"]
            EndSummary["EndSummaryStorage<br/>data/end_summaries.json"]
            CognitiveSvc["CognitiveService<br/>Cognitive Memory Entry"]
            CognitiveQueue["JobQueue<br/>data/cognitive/queues/"]
            CognitiveVector["CognitiveVectorStore<br/>data/cognitive/chromadb/"]
            CognitiveProfile["ProfileStorage<br/>data/cognitive/profiles/"]
            FAQ["FAQStorage<br/>data/faq/{group_id}/<br/>• ID: YYYYMMDD-NNN"]
            Tasks["AutomationStorage<br/>data/automations.json<br/>• DAG + Cron"]
            TokenUsage["TokenUsageStorage<br/>data/token_usage.jsonl<br/>• Auto Archiving<br/>• gzip Compression<br/>• Optional Streaming TTFT/TPS"]
        end
        
        subgraph Persistence["Persistence"]
            FS["Filesystem"]
        end
    end
    
    %% Connections
    RC -->|"Record Stats"| TokenUsage
    RC -->|"Save Message"| History
    RC -->|"Read/Write"| Memory
    RC -->|"Read/Write"| EndSummary
    RC -->|"Search/Enqueue"| CognitiveSvc
    RC -->|"FAQ Ops"| FAQ
    RC -->|"Task Management"| Tasks
    
    CognitiveSvc --> CognitiveQueue
    CognitiveSvc --> CognitiveVector
    CognitiveSvc --> CognitiveProfile
    
    TokenUsage --> IO
    History --> IO
    Memory --> IO
    EndSummary --> IO
    CognitiveQueue --> IO
    CognitiveProfile --> IO
    FAQ --> IO
    Tasks --> IO
    CognitiveVector --> FS
    
    IO -->|"Async-Safe"| FS
```

## 5. Queue Model Details

```mermaid
graph TB
    subgraph QueueModel["Station-Train Queue Model"]
        subgraph QueueManager["QueueManager<br/>Queue Manager"]
            direction TB
            Start["Start"]
            Loop["Per-Model Paced Loop<br/>Default 1Hz"]
            Check["Inspect Queues"]
            Dispatch["Dispatch Request"]
            Exec["Execute Callback"]
            
            Start --> Loop
            Loop --> Check
            Check -->|"Pending Request"| Dispatch
            Dispatch --> Exec
            Exec --> Loop
        end
        
        subgraph ModelQueues["ModelQueue<br/>Per-Model Isolated Queues"]
            direction TB
            
            subgraph AdminQueue["Superadmin Queue"]
                QA1["Request 1"]
                QA2["Request 2"]
                QA3["Request 3"]
                PriorityA["Priority: Highest"]
            end
            
            subgraph PrivateQueue["Private Chat Queue"]
                QP1["Request 1"]
                QP2["Request 2"]
                PriorityP["Priority: High"]
            end
            
            subgraph MentionQueue["Group @mention Queue"]
                QM1["Request 1"]
                QM2["Request 2"]
                PriorityM["Priority: Medium"]
            end
            
            subgraph NormalQueue["Group Normal Queue"]
                QN1["Request 1"]
                QN2["Request 2"]
                QN3["Request 3"]
                QN_N["...Keep Latest 2 Max"]
                PriorityN["Priority: Normal<br/>Auto-Trim"]
            end
        end
        
        subgraph Features["Features"]
            F1["Non-blocking: Even if the previous request is still running,<br/>new requests are dispatched on schedule"]
            F2["Prioritized: Six lanes ensure<br/>important messages are handled first"]
            F3["Isolated: Each model has an independent queue,<br/>preventing cross-model interference"]
            F4["Auto-trimming: When the normal queue exceeds 10 items,<br/>only the latest 2 are kept"]
            F5["Configurable pace: Each model can configure its own<br/>queue dispatch interval"]
        end
    end
    
    %% Styles
    style AdminQueue fill:#ffebee,stroke:#c62828
    style PrivateQueue fill:#fff3e0,stroke:#ef6c00
    style MentionQueue fill:#e8f5e9,stroke:#2e7d32
    style NormalQueue fill:#e3f2fd,stroke:#1565c0
```

## 6. Agent Structure Details

```mermaid
graph TB
    subgraph AgentStructure["Standard Agent Structure"]
        subgraph FileStructure["File Layout"]
            Config["config.json<br/>Tool Schema<br/>(OpenAI Function)"]
            Handler["handler.py<br/>Execution Logic<br/>• Multi-Turn Loop<br/>• Concurrent Tools"]
            Prompt["prompt.md<br/>System Prompt"]
            Intro["intro.md<br/>Manual Intro"]
            IntroGen["intro.generated.md<br/>Auto-Generated Intro"]
            MCP["mcp.json<br/>Private MCP (Optional)"]
        end
        
        subgraph ExecutionFlow["Execution Flow"]
            Input["User Request"]
            BuildTools["Build Tool List<br/>• Local Tools<br/>• MCP Tools"]
            Iteration["Multi-Turn Loop<br/>Up to 20–30 Turns"]
            Parallel["Concurrent Execution<br/>asyncio.gather"]
            Output["Return Result"]
            
            Input --> BuildTools
            BuildTools --> Iteration
            Iteration -->|"Call Tools"| Parallel
            Parallel -->|"Results"| Iteration
            Iteration -->|"Done"| Output
        end
        
        subgraph IntroGeneration["Intro Generation Flow"]
            Detect["Detect File Changes<br/>• config.json<br/>• handler.py<br/>• tools/"]
            Hash["Compute Hash"]
            Queue["Enqueue Generation"]
            Generate["AI-Generated Intro<br/>(IntroGenerator)"]
            Merge["Merge intro.md<br/>+ intro.generated.md"]
            Cache["Save Hash Cache"]
            
            Detect --> Hash
            Hash -->|"Changed"| Queue
            Queue --> Generate
            Generate --> Merge
            Merge --> Cache
        end
    end
```

## 7. MCP Integration Architecture

```mermaid
graph LR
    subgraph MCPArchitecture["MCP Integration Architecture"]
        subgraph GlobalMCP["Global MCP"]
            Config["config/mcp.json<br/>Global Config"]
            MCPReg["MCPToolRegistry<br/>mcp/registry.py"]
        end
        
        subgraph AgentMCP["Agent Private MCP"]
            WebAgent["web_agent"]
            WebMCP["web_agent/mcp.json<br/>Playwright MCP"]
        end
        
        subgraph MCPServer["MCP Server"]
            Playwright["@playwright/mcp@latest<br/>• Web Screenshots<br/>• Browser Automation"]
            Filesystem["@modelcontextprotocol/server-filesystem<br/>• File Access"]
            Other["Other MCP Servers..."]
        end
        
        subgraph ToolExecution["Tool Execution"]
            TM["ToolManager<br/>ai/tooling.py"]
            StdTools["Standard Tools"]
            MCPTools["MCP Tools"]
        end
    end
    
    %% Connections
    Config --> MCPReg
    WebAgent -->|"Temporary Load"| WebMCP
    WebMCP -->|"Connect"| Playwright
    MCPReg -->|"Connect"| Filesystem
    MCPReg -->|"Connect"| Other
    
    MCPReg -->|"Register"| MCPTools
    TM --> StdTools
    TM --> MCPTools
```

## 8. Anthropic Skills Architecture

```mermaid
graph TB
    subgraph AnthropicSkillsArch["Anthropic Skills Architecture"]
        subgraph Registry["Registry System"]
            ASReg["AnthropicSkillRegistry<br/>[anthropic_skills/__init__.py]<br/>• Auto Discovery<br/>• Hot Reload<br/>• XML Metadata Generation"]
            ASLoader["SKILL.md Parser<br/>[anthropic_skills/loader.py]<br/>• YAML frontmatter<br/>• Markdown body<br/>• name/description Validation"]
        end
        
        subgraph SkillsStorage["Skills Storage"]
            GlobalSkills["Global Skills<br/>skills/anthropic_skills/<br/>• pdf-processing/<br/>• code-review/<br/>• data-analysis/"]
            AgentSkills["Agent Private Skills<br/>agents/<name>/anthropic_skills/<br/>• search-tips/<br/>• specialized-domain/"]
        end
        
        subgraph SkillStructure["Skill Directory Layout"]
            SkillMD["SKILL.md<br/>• YAML frontmatter<br/>  - name (required)<br/>  - description (required)<br/>• Markdown Body"]
            References["references/<br/>Reference Docs (Optional)"]
            Scripts["scripts/<br/>Scripts (Optional)"]
            Assets["assets/<br/>Assets (Optional)"]
        end
        
        subgraph ToolIntegration["Tool Integration"]
            TM2["ToolManager"]
            PB["PromptBuilder<br/>Metadata Injection"]
        end
    end
    
    %% Connections
    ASReg --> ASLoader
    ASLoader --> GlobalSkills
    ASLoader --> AgentSkills
    
    GlobalSkills --> SkillStructure
    AgentSkills --> SkillStructure
    SkillStructure --> References
    SkillStructure --> Scripts
    SkillStructure --> Assets
    
    ASReg -->|"Register skill-_-<name>"| TM2
    ASReg -->|"XML Metadata"| PB
```

### Anthropic Skills Specification

Follows the [agentskills.io](https://agentskills.io) open standard, modeled after Claude Code.

**`SKILL.md` Format:**

```yaml
---
name: pdf-processing
description: Extract text and tables from PDF files and fill out forms. Use when the user mentions PDFs.
---

# PDF Processing Guide

## Text Extraction

Use pdfplumber...

## Table Extraction

...
```

**Core Features:**

- **Progressive disclosure**: Metadata (`name` + `description`) is always injected into the system prompt (Level 1), while full content is loaded on demand via tool calls (Level 2)
- **Auto discovery**: Scans subdirectories for any folder containing `SKILL.md`
- **Tool registration**: Registers each skill as a `skills-_-<name>` function tool
- **Hot reload**: Watches `SKILL.md` changes and automatically reloads
- **Agent-private skills**: Supports placing Agent-specific skills under `agents/<name>/anthropic_skills/`

## 9. Core Configuration Overview

| Category | Key Options | Description |
|---------|-----------|------|
| **Core** | `core.bot_qq`, `core.superadmin_qq`, `onebot.ws_url` | Bot identity and connection |
| **Models** | `models.chat` / `models.vision` / `models.agent` / `models.security` / `models.reply_judge` (`reviewers`) / `models.silent_memory` / `models.message_polish` | Independent configuration per model role (including `queue_interval_seconds`, full `ChatModelConfig` options, `[models.<key>.pool]` pools, full-parameter per-group overrides `[[models.<kind>.group_models]]` across all 11 LLM roles, and full-parameter per-private-chat overrides `[[models.<kind>.private_models]]` across the 9 private-chat-capable LLM roles) |
| **Reply Judge & Silent Memory** | `reply_judge.enabled`, `reply_judge.mode`, `reply_judge.*` | Batched N-reviewer reply judging via `__reply_judge__` with shared group allowlist/blacklist, valid-vote `silence_pass_percent` arbitration, and background silent memory extraction via `__silent_memory__` (default off) |
| **Message Polish** | `message_polish.enabled`, `message_polish.mode`, `message_polish.*` | Persona polishing for AI-generated outbound messages via `__message_polish__` with group/private allowlist/blacklist and placeholder protection (default off) |
| **Feature Toggles** | `skills.hot_reload`, `skills.intro_autogen_enabled`, `skills.tool_search_enabled` | Hot reload, auto intro generation, and on-demand tool projection for the main AI |
| **Logging** | `logging.level`, `logging.file_path`, `logging.max_size_mb` | Logging system |
| **MCP** | `mcp.config_path` | Path to MCP configuration file |
| **Storage** | `token_usage.*` | Token archiving and cleanup policy |
| **Cognitive Memory** | `cognitive.enabled`, `cognitive.query.*`, `models.embedding.*` | Event retrieval, time-decay weighting, profiles, and background historian |
| **Bilibili** | `bilibili.auto_extract_enabled`, `bilibili.cookie`, `bilibili.prefer_quality` | Bilibili video auto-extraction and download |
| **arXiv** | `arxiv.auto_extract_enabled`, `arxiv.max_file_size`, `arxiv.auto_extract_max_items` | arXiv paper auto-extraction, search, and PDF sending |
| **GitHub** | `github.auto_extract_enabled`, `github.request_timeout_seconds`, `github.request_retries`, `github.auto_extract_max_items` | GitHub public repo auto-extraction and image card delivery |
| **JM (Comic)** | `jm.auto_extract_enabled`, `jm.chapter_max_file_size`, `jm.max_chapters`, `jm.auto_extract_max_items` | JM comic ID auto-extraction, per-chapter encrypted PDF zipping, and merged-forward delivery |
| **Thinking** | `*.thinking_enabled` | Chain-of-thought reasoning support |
| **Thinking Compat** | `*.thinking_tool_call_compat` | Compatibility for thinking + tool calls |
| **WebUI** | `webui.url`, `webui.port`, `webui.password` | Configuration console |
| **WeChat iLink** | `weixin.enabled`, `weixin.state_dir`, `weixin.*_seconds` | WeChat private chat account lifecycle, retries, and local state |

## 10. Architecture Details

### 8-Layer Architecture Breakdown

1. **External Entities Layer**: Users, Admins, OneBot protocol endpoints (NapCat / Lagrange.Core), LLM API providers
2. **Core Entrypoint Layer** (single source of truth for module layout: [docs/development.md](docs/development.md)): `main.py` startup entrypoint, configuration manager (`config/loader.py` + `parsers/` + `load_sections/`), hot-reload applier (`config/hot_reload.py`), `OneBotClient` (`onebot/`), `WeixinService` (`weixin/` + `weixin-ilink-client`), `RequestContext` (`context.py`), Runtime API Server (`api/app.py` → `api/routes/` route submodules, including `naga/`)
3. **Message Processing Layer**: `MessageHandler` (`handlers/`), unified `DeliveryAddress` routing (`utils/message_targets.py`), `SecurityService` (`security.py`), `CommandDispatcher` (`services/command.py` + `services/commands/`), auto-processing pipelines (`skills/pipelines/`), `AutomationService` (`automations/service.py`, awaited after pipelines and before the corresponding AI loop so matches can intercept), `MessageBatcher` (`services/message_batcher/`), `ReplyJudge` (`services/reply_judge.py`), `SilentMemory` (`services/silent_memory.py`), `MessagePolish` (`services/message_polish.py`), `standalone_agent_runtime.py`, `AICoordinator` (`services/coordinator/`), `QueueManager` (`queue_manager.py`), Bilibili / arXiv / GitHub parser and sender modules.
    Auto-extraction uses `PipelineRegistry` to detect in parallel and process all matched pipelines in parallel; then automation workflows are `await`ed, and if not intercepted, the message proceeds to AI auto-reply.
4. **AI Core Capabilities Layer**: `AIClient` (`ai/client/`), `PromptBuilder` (`ai/prompts/`), `ModelRequester` (`ai/llm/`), `ToolManager` (`tooling.py`), `MultimodalAnalyzer` (`ai/multimodal/`), `SummaryService` (`summaries.py`), `TokenCounter` (`tokens.py`). For OpenAI Chat Completions / Responses, Anthropic Messages SDK normalization, CoT continuation, and text tool-call fallback, see [Model API & Compatibility Layer](docs/model-compatibility.md).
5. **Storage & Context Layer**: `MessageHistoryManager` (`utils/history.py`, 10,000-entry limit), `MemoryStorage` (`memory.py`, pinned memos, 500-entry cap), `EndSummaryStorage`, `CognitiveService` + `JobQueue` + `HistorianWorker` + `VectorStore` + `ProfileStorage`, `MemeService` + `MemeWorker` + `MemeStore` + `MemeVectorStore` (meme library), `FAQStorage`, `AutomationStorage` (`data/automations.json`; legacy `scheduled_tasks.json` is converted once on startup without deleting the old file or dual-writing), `TokenUsageStorage` (auto-archiving)
6. **Skills System Layer**: `ToolRegistry` (`registry.py`), `AgentRegistry`, 7 Agents, 13 Toolset categories
7. **Async IO Layer**: Unified IO utilities (`utils/io.py`), including `write_json`, `read_json`, `append_line`, and cross-platform file locking (`flock`/`msvcrt`)
8. **Data Persistence Layer**: History directory, FAQ directory, token archive directory, memory file, summary file, automation file, WeChat bindings / cursors / quarantine / audit state
9. **Deployment Orchestration Layer** (`deploy/`, excluded from runtime): `uv run deploy` orchestrates the bot with NapCat and optional self-hosted services (SearXNG / Firecrawl / lxmusic2api) into a single Docker Compose stack. `catalog.py` is the single source of truth for services, ports, and defaults (fixed container ports, overridable host ports); `generate.py` renders runtime files under `deploy/` from packaged compose fragments and config templates; `config_patch.py` applies minimal diff writes to `config.toml` while backing up the original to `deploy/backup/` (**note that it atomically replaces the file after full re-serialization rather than editing in place**: comments are preserved as much as possible, but line numbers and manual formatting will not stay intact); `state.py` defines the `deploy/` runtime layout and `STATE.json` (source of reused ports, bind addresses, and service selections across runs); `images.py` centrally manages upstream image pins; `nagaagent.py` ensures submodule readiness and writes the toggle that enables Q&A only without ever rewriting `[naga]`; `docker_cli.py` is the sole boundary for out-of-process Docker calls; `runner.py` implements `up`/`down`/`status`/`logs`; and `cli.py` handles argument parsing and interactive wizards. Note that the `deploy/` runtime directory is gitignored while templates ship inside the wheel; see [Containerized One-Shot Deployment](docs/docker-deploy.md).

### WeChat iLink Routing Boundary

WeChat integration is managed independently by the main process and does not depend on whether OneBot is online. `WeixinService` first validates the account and peer, then maps bound senders to a logical QQ private chat before handing off to `MessageHandler`; unknown senders enter quarantine storage before history writes or AI calls. `DeliveryAddress` separates logical identity from physical transport: `qq:<id>` and `wechat:<id>` can share the same user history, cognitive memory, and permissions, while senders, message-batching scopes, and transport metadata remain channel-isolated. Automations also persist canonical `address` values, converting legacy `target_type + target_id` into `group:` or `qq:` addresses on load.

OneBot message-processing tasks are tracked across connections by the client. A network disconnect only terminates the receive loop and notifies pending API requests of connection failure, allowing reconnection without waiting for ongoing media downloads or other handler tasks; existing processing tasks continue running. Explicitly disconnecting, stopping, or canceling the connection task cancels and awaits those tasks to completion, and cancellations during connection setup or reconnect backoff perform the same cleanup so no background tasks are left behind.

### Standalone Agent Pipeline (Batched N-Reviewer Reply Judge, Silent Memory & Message Polish)

- **Shared Runtime** (`src/Undefined/services/standalone_agent_runtime.py`): All 3 standalone agents reuse the main model's XML context layout—separating `<history_archive readonly="true">` from `<current_input_batch>` (plus optional read-only long-term memories, short-term summaries, and current time)—and run through a controlled multi-turn read-only query tool loop (`run_standalone_tool_loop`) with strict per-agent tool allowlists (`READONLY_JUDGE_TOOL_NAMES`, `READONLY_SILENT_MEMORY_TOOL_NAMES`, `READONLY_POLISH_TOOL_NAMES`).
- **Dedicated Queues & Batched N-Reviewer Judging**: After security checks and `MessageBatcher`, and before the main `ai.ask()` invocation, ordinary group messages (excluding `@bot`, pokes, private chats, and WebChat, and subject to `[reply_judge].mode` group allowlist/blacklist shared with silent memory) enter the dedicated `__reply_judge__` batched queue (paced by `[reply_judge].queue_interval_seconds`). Each dispatched batch executes `reviewer_count` reviewers concurrently (`[[models.reply_judge.reviewers]]` with optional per-group `group_ids`, inheritance from `[models.reply_judge]`, cycling, or explicit `count` validated independently per scope so each scope's sum strictly equals `reviewer_count` when any entry sets it; falling back to `[[models.reply_judge.group_models]]` / `[models.reply_judge]`, with deprecated `[models.reply_judge_secondary]` kept only for backward compatibility). Silence is decided by the valid-vote ratio of "no reply" votes reaching `[reply_judge].silence_pass_percent` (failed votes are excluded; if all reviewers fail, it fails open). When silenced, silent memory extraction runs asynchronously via the dedicated `__silent_memory__` queue (`[reply_judge].silent_memory_queue_interval_seconds`, falling back to `[models.silent_memory].queue_interval_seconds`) and exposes a `register_sink` extension point for downstream memory sinks.
- **Outbound Persona Polish**: Before delivery, AI-generated outbound messages (`send_message`, `send_private_message`, `ask_loop` fallback and final plain-text outputs; excluding slash commands, keyword replies, repeats, and auto-extraction pipelines, and filtered by `[message_polish].mode` group/private allowlist/blacklist) pass through the dedicated `__message_polish__` queue (`[message_polish].queue_interval_seconds`, falling back to `[models.message_polish].queue_interval_seconds`) using `[models.message_polish]` (with per-group overrides via `[[models.message_polish.group_models]]` and per-private-chat overrides via `[[models.message_polish.private_models]]`) and anchor/placeholder protection (`⟦U_KEEP_*⟧`) so facts, links, code blocks, and attachment tags remain intact. All 11 LLM model roles (`chat`, `vision`, `security`, `naga`, `agent`, `historian`, `summary`, `reply_judge`, `silent_memory`, `message_polish`, `search`) support full-parameter per-group overrides (`[[models.<kind>.group_models]]`), and the 9 roles with private-chat paths (excluding `reply_judge` and `silent_memory`) separately support per-private-chat overrides (`[[models.<kind>.private_models]]`); standalone agent model sections (`reply_judge`, `silent_memory`, `message_polish`, and `reviewers` entries) support full `ChatModelConfig`-level parameters and `[models.<key>.pool]` model pools.

### "Station-Train" Queue Model

For high-concurrency message handling, Undefined implements the **ModelQueue** scheduling mechanism:

*   **Per-model isolation**: Each AI model has an independent group of request queues ("platforms") that do not interfere with one another.
*   **Non-blocking dispatch**: Implements a configurable-pace non-blocking dispatch loop (default **1Hz**). Trains depart on cadence, carrying one request at a time into asynchronous background execution.
*   **High availability**: Even when an earlier request is still running (e.g., a slow web search), new requests continue to be dispatched on time without blocking the queue.
*   **Priority management**: Supports six lanes (superadmin private > superadmin in group > normal private > group `@mention` > group normal > background requests); the first two use strict priority while the middle three round-robin, ensuring important messages receive timely responses.
*   **Shutdown convergence**: `MessageHandler.close()` flushes `MessageBatcher` first, then calls `QueueManager.drain()` to wait for enqueued and in-flight requests to finish naturally before stopping the queue processors, preventing buffered messages from being enqueued without execution.

### 7 Intelligent Agents

| Agent | Role | Tool Count | Core Capabilities |
|-------|---------|---------|---------|
| **info_agent** | Information Query Assistant | 18 | Weather queries, trending charts, network diagnostics, Bilibili info queries, arXiv search, etc. |
| **web_agent** | Web Search Assistant | 3 + MCP | Web search, crawling, Playwright MCP |
| **file_analysis_agent** | File Analysis Assistant | Multiple | PDF/Word/Excel/PPT parsing, visual analysis of specific PDF pages, code analysis, multimodal analysis, arXiv/Bilibili UID lookup & analysis |
| **naga_code_analysis_agent** | NagaAgent Code Analysis | 7 | Codebase browsing, file search, directory traversal |
| **undefined_self_code_agent** | Undefined Self-Code Inspector | 4 | Restricted read access to source code, tests, docs, resources, scripts, and apps |
| **entertainment_agent** | Entertainment Assistant | 9 | AI image generation, horoscopes, novel search, random video recommendations, etc. |
| **code_delivery_agent** | Code Delivery Assistant | 13 | Docker isolation, repo cloning, code verification, packaging & upload |

### Skills Plugin System

- **Tools (Atomic Tools)**: Atomic functional units such as `send_message`, `get_history`, `bilibili_video`, and `arxiv_paper`.
- **Toolsets (Composite Toolsets)**: 13 toolset categories (`attachments`, `group`, `messages`, `memory`, `contacts`, `group_analysis`, `music`, `notices`, `render`, `automation`, `cognitive`, `mcp`, `memes`).
- **Lazy registry import + hot reload**: Reads `config.json` at startup to build local schemas, importing `handler.py` only on the first tool execution; when `config.json` or `handler.py` under `skills/` changes, it reloads automatically.
- **On-demand model schema projection**: When `skills.tool_search_enabled` is enabled, the main AI's per-request `ToolSearchSession` projects only tools configured as always-loaded, the virtual `tool_search` tool, and schemas retrieved during the current turn, while injecting only canonical names for the remaining tools; newly matched schemas become available starting on the next model turn, and each new `ask()` resets. This does not alter the full local registry, `handler.py` import timing, or sub-Agent toolsets.
- **Automatic Agent self-introduction generation**: Generates `intro.generated.md` from Agent code/config hashes at startup and merges it with `intro.md`.

### Unified IO Layer & Async Storage

-   **Unified IO utilities** (`src/Undefined/utils/io.py`): All disk read/write operations (JSON reads/writes, line appends) must go through this layer, which uses `asyncio.to_thread` internally to move blocking calls off the main thread.
-   **Kernel-level file locking**: Uses cross-platform file locks (`flock` on Linux/macOS, `msvcrt` on Windows) via lockfiles for consistent mutual exclusion across platforms.
-   **Atomic writes**: Critical JSON writes use "write temporary file + `os.replace` atomic swap" to avoid partial-write corruption on unexpected process exit.
-   **Async storage components**: All core storage classes (Memory, FAQ, Tasks) now expose async interfaces so bot responsiveness is unaffected by disk latency.

### Resource Loading & Prompt Safety

-   **Resource loading**: Prompts and preset copy are loaded via `src/Undefined/utils/resources.py`, preferring a same-named `res/...` file in the working directory (for easy overrides), falling back to packaged resources, and providing a repository-layout fallback so behavior does not depend on the startup working directory.
-   **Local prompt slots**: Both main prompts provide stable `P0`/`P1`/`P2`/`P3`/`summary` slots; UTF-8 files referenced by `[prompt.file_includes]` have their mtime checked on each request build—reusing the cache when unchanged and reloading on change—supporting hot reload of both file contents and configured paths. The recommended `config/prompts/*.local.*` path is excluded from both Git and build artifacts.
-   **Prompt structure safety**: Structured prompt and chat history injection uses `src/Undefined/utils/xml.py` for necessary XML escaping, reducing the risk of user input breaking structure or interfering with parsing.

---

**Architecture Version**: v3.8.1
**Updated**: 2026-07-14
**Based on Code Version**: Latest main branch
