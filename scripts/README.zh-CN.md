<p align="center">
  <a href="README.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_Switch_to_English-English-0969da?style=for-the-badge" alt="Switch to English" /></a>
  <br/>
  <sub><a href="README.md">English</a> · <b>简体中文</b></sub>
</p>

# scripts/

运维与维护脚本集合。

> 容器化部署入口不是脚本，而是包内命令 `uv run deploy`（实现位于
> `src/Undefined/deploy/`），见 [容器化一键部署](../docs/docker-deploy.zh-CN.md)。

## 脚本列表

### [`build_native_apps.py`](build_native_apps.py) — 本地原生 App 构建

统一编排本机可构建的 Console / Chat 原生产物。脚本不会自动安装系统依赖、Android SDK 包或 Rust target；`check` 子命令只报告缺口并给出修复提示。

```bash
# 查看将要执行的本地构建矩阵
uv run python scripts/build_native_apps.py list --product all --targets all --android-abi all

# 检查 Android arm64 debug APK 构建环境
uv run python scripts/build_native_apps.py check --targets android --android-abi arm64-v8a

# 构建 Chat arm64 debug APK
uv run python scripts/build_native_apps.py build --product chat --targets android --android-abi arm64-v8a

# 构建 Console + Chat 的 Linux deb
uv run python scripts/build_native_apps.py build --product all --targets desktop --desktop-bundles deb
```

常用参数：

- `--product chat|console|all`：选择 App，默认 `chat`。
- `--targets android|desktop|all`：选择本机目标，默认 `android`。
- `--android-abi arm64-v8a|armeabi-v7a|x86|x86_64|all`：选择 Android ABI，默认 `arm64-v8a`。
- `--desktop-bundles deb|appimage|all`：Linux 桌面包类型，默认 `deb`。
- `--android-init auto|always|skip`：Android 生成工程初始化策略，默认 `auto`。
- `--output-dir PATH`：产物收集目录，默认 `dist/native/<short-sha>/`。
- `--dry-run`：只打印命令，不执行。
- `--no-install-deps`：不在缺少 `node_modules/.bin/tauri` 时自动执行 `npm ci`。

### [`sync_config_template.py`](sync_config_template.py) — 同步配置模板与注释

保留当前 `config.toml` 已有配置值，同时把 `config.toml.example` 中新增的配置项、默认空表和双语注释同步回来。

```bash
# 直接用 Python 运行
python scripts/sync_config_template.py

# 若希望复用项目虚拟环境，也可这样运行
uv run python scripts/sync_config_template.py

# 仅预览，不落盘
python scripts/sync_config_template.py --dry-run

# 输出同步后的完整内容
python scripts/sync_config_template.py --stdout
```

**适用场景**：
- 项目升级后想把新增配置项补齐到现有 `config.toml`
- 想恢复 `config.toml.example` 中的最新双语注释
- 不想手工比对新旧配置文件

### [`reembed_cognitive.py`](reembed_cognitive.py) — 认知记忆向量库重嵌入

当更换嵌入模型（维度变化或模型升级）时，对 ChromaDB 中的 `cognitive_events` 和 `cognitive_profiles` 进行全量重嵌入。

**原理**：ChromaDB 存储了完整的原文本（`documents`），脚本读取所有记录，用新模型重新计算向量后 upsert 覆写，metadata 保持不变。

脚本不重新读取侧写 Markdown，也不用于历史侧写恢复。恢复版本或从当前 Markdown 更新检索正文与向量，请使用下方的 `restore_profile.py restore` / `sync`。

**维度变化**：collection 在首次写入时定维，异维 upsert 会直接报 `InvalidArgumentError`。脚本把新向量写入临时 collection，全部写完并校验记录数后才删除旧库、把临时库换名为正式库。实际运行会清理未完成的临时库，或在正式库缺失时恢复临时库。

`--dry-run` 先复制向量库到系统临时目录，仅在副本上打开 Chroma 客户端，源向量库的数据和文件均不修改。它不会创建缺失的 collection、删除残留临时库或把临时库换名；若只有临时库，会读取其中的记录预览恢复后的重嵌入。预览仍会调用嵌入 API 计算向量，并可能记录 token 用量；需要足够临时磁盘空间保存完整副本。运行前停止机器人及其他写入该库的进程，保证复制和正式迁移读取一致的数据。

**前置条件**：先在 `config.toml` 中将 `[models.embedding]` 更新为新模型配置。

```bash
# 全量重嵌入（事件 + 侧写）
uv run python scripts/reembed_cognitive.py

# 仅重嵌入事件
uv run python scripts/reembed_cognitive.py --events-only

# 仅重嵌入侧写
uv run python scripts/reembed_cognitive.py --profiles-only

# 自定义批大小（默认 32，降低可减小 API 压力）
uv run python scripts/reembed_cognitive.py --batch-size 16

# 模拟运行（不修改源 ChromaDB，用于验证配置和统计数量）
uv run python scripts/reembed_cognitive.py --dry-run

# 详细日志
uv run python scripts/reembed_cognitive.py -v
```

**注意**：
- 运行期间不要同时启动机器人，避免 ChromaDB 写入冲突
- 大量记录时注意 API 限速，可通过 `--batch-size` 降低并发
- 建议先用 `--dry-run` 确认记录数量和配置正确性

### [`restore_profile.py`](restore_profile.py) — 认知记忆侧写历史版本恢复

侧写每次写入前会把旧内容存成历史快照（`cognitive.profile.revision_keep`，默认 5 份）。本脚本提供历史版本的列出、查看与恢复入口。

```bash
# 列出某用户/群聊的历史版本
uv run python scripts/restore_profile.py list --entity-type user --entity-id 123456

# 查看某个历史版本内容
uv run python scripts/restore_profile.py show --entity-type user --entity-id 123456 --revision 20260101000000000000.md

# 停止机器人及其他写入进程后恢复，并同步该实体的检索正文与向量
uv run python scripts/restore_profile.py restore --entity-type user --entity-id 123456 --revision 20260101000000000000.md

# 仅预览，不写盘
uv run python scripts/restore_profile.py restore --entity-type user --entity-id 123456 --revision 20260101000000000000.md --dry-run

# 补同步当前 Markdown（例如恢复成功但向量写入失败后重试）
uv run python scripts/restore_profile.py sync --entity-type user --entity-id 123456 --dry-run
uv run python scripts/restore_profile.py sync --entity-type user --entity-id 123456
```

`restore` 默认恢复 Markdown、把当前内容另存为历史快照，并使用当前 cognitive 嵌入配置更新 `cognitive_profiles` 中该实体的检索正文与向量。`sync` 只从当前 Markdown 补同步检索，不创建快照。模型请求失败时文件保持原状；向量写入失败时命令报错，已恢复文件保留，可修复错误后重跑 `sync`，无需依赖可能已被清理的旧快照。文件与向量库没有跨存储事务，实际恢复/同步前需停止机器人和其他写入进程，成功后再启动。

`--dry-run` 展示文件内容、检索正文与路径，不打开 Chroma、不调用模型、不写盘。目录默认来自 TOML 配置的 `cognitive.profile.path` 与 `cognitive.vector_store.path`；操作独立副本时同时传入 `--profiles-path` 和 `--db-path`。实际恢复/同步会调用嵌入 API，可能记录 token 用量。若新模型维度不同于现有库，先完成全库重嵌入再恢复/同步单个侧写。

### release_notes.py — 发布版本校验与 Release notes 生成

Release workflow 使用这个脚本在构建前校验版本一致性，并在发布阶段从 `CHANGELOG.md` 最新版本条目生成 GitHub Release 说明。Release notes 会先写入 changelog 自动提取内容，再用 `---` 分隔并追加 `Detailed Changes`，按上一个 tag 到当前 tag 的 commit 主题分类列出 features、bug fixes 和 maintenance/others。
`src/Undefined/__init__.py` 中的 `__version__` 既支持普通赋值，也支持 `__version__: str = "..."` 这种带类型注解的写法。

```bash
# 校验 tag、构建版本和 CHANGELOG 最新版本一致
uv run python scripts/release_notes.py validate --tag v3.4.0

# 从 CHANGELOG 最新条目生成 Release notes，并追加 Detailed Changes
python3 scripts/release_notes.py notes --tag v3.4.0 --output release_notes.md
```

**校验范围**：

- `pyproject.toml`
- `src/Undefined/__init__.py`
- `apps/undefined-console/package.json`
- `apps/undefined-console/package-lock.json`
- `apps/undefined-console/src-tauri/Cargo.toml`
- `apps/undefined-console/src-tauri/tauri.conf.json`
- `apps/undefined-console/src-tauri/Cargo.lock` 根包版本
- `apps/undefined-chat/package.json`
- `apps/undefined-chat/package-lock.json`
- `apps/undefined-chat/src-tauri/Cargo.toml`
- `apps/undefined-chat/src-tauri/tauri.conf.json`
- `apps/undefined-chat/src-tauri/Cargo.lock` 根包版本
- `CHANGELOG.md` 最新版本条目

### bump_version.py — 同步项目版本号

统一以 `pyproject.toml` 的主版本为源，更新 Python 包、Console 和 Chat 的版本文件。

```bash
uv run python scripts/bump_version.py 3.6.0
uv run python scripts/bump_version.py 3.6.0 --dry-run
uv run python scripts/bump_version.py 3.6.0 --commit
```

同步范围：

- `pyproject.toml`
- `src/Undefined/__init__.py`
- `apps/undefined-console/package.json`
- `apps/undefined-console/package-lock.json`
- `apps/undefined-console/src-tauri/Cargo.toml`
- `apps/undefined-console/src-tauri/tauri.conf.json`
- `apps/undefined-console/src-tauri/Cargo.lock`
- `apps/undefined-chat/package.json`
- `apps/undefined-chat/package-lock.json`
- `apps/undefined-chat/src-tauri/Cargo.toml`
- `apps/undefined-chat/src-tauri/tauri.conf.json`
- `apps/undefined-chat/src-tauri/Cargo.lock`

非 dry-run 时脚本还会执行 `uv sync`，并分别在 Console / Chat 下执行 `npm install --package-lock-only` 与 `cargo update --workspace`，保证 lock 文件和 manifest 不漂移。
每次运行都会逐一核对所有版本文件，即使 `pyproject.toml` 已是目标版本也会补齐其余目标；非 dry-run 时仍完整执行锁文件同步。若写文件或同步依赖中途失败，修复原因后重跑同一个版本即可继续，不会因主版本已更新而跳过。锁同步实际修改的 `uv.lock`、`package-lock.json` 和 `Cargo.lock` 也会列入本次变更清单。`--commit` 会核对并暂存上述完整的版本管理目标与 `uv.lock`，包括上次失败前已写入的目标，即使本次没有文件写入差异也会检查；只有这些目标存在待提交差异时才创建提交，已暂存的无关文件保持暂存状态，不纳入版本提交。`--dry-run` 只预览版本文件差异，不写盘、执行依赖同步或运行 Git。
脚本更新 JSON manifest 时只替换顶层 `version` 字段，保留现有格式，避免 Tauri 配置与 Biome 格式化规则漂移。

### prepare_tauri_android.py — 生成后 Android 修补

Tauri 的 `src-tauri/gen/` 是生成目录，不提交到仓库。Undefined Chat 需要移动端 HTML 预览使用独立 Android Activity，并需要 Android Keystore 安全存储插件，因此 Chat 的 `npm run tauri:android:init` 会在生成后运行：

```bash
python3 ../../scripts/prepare_tauri_android.py .
python3 ../../scripts/prepare_tauri_android.py . --check
```

脚本只对 `apps/undefined-chat` 生效，会向生成的 Android app 注入 `HtmlPreviewActivity.kt`、`SecretPlugin.kt`，并在 `AndroidManifest.xml` 中声明预览 Activity 的 `android:exported="false"`。Console 保持 no-op。
