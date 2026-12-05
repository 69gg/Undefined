<p align="center">
  <a href="README.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="切换为简体中文" /></a>
  <br/>
  <sub><b>English</b> · <a href="README.zh-CN.md">简体中文</a></sub>
</p>

# scripts/

Collection of operations and maintenance scripts.

> The containerized deployment entrypoint is not a script here, but the package command `uv run deploy` (implemented in `src/Undefined/deploy/`). See [Containerized One-Shot Deployment](../docs/docker-deploy.md).

## Script List

### [`build_native_apps.py`](build_native_apps.py) — Local Native App Build

Orchestrates building native Console / Chat artifacts locally on the host machine. The script does not automatically install system dependencies, Android SDK packages, or Rust targets; the `check` subcommand only reports gaps and prints remediation hints.

```bash
# Inspect the local build matrix that would run
uv run python scripts/build_native_apps.py list --product all --targets all --android-abi all

# Check the Android arm64 debug APK build environment
uv run python scripts/build_native_apps.py check --targets android --android-abi arm64-v8a

# Build the Chat arm64 debug APK
uv run python scripts/build_native_apps.py build --product chat --targets android --android-abi arm64-v8a

# Build Linux deb packages for Console + Chat
uv run python scripts/build_native_apps.py build --product all --targets desktop --desktop-bundles deb
```

Common flags:

- `--product chat|console|all`: Select app(s); defaults to `chat`.
- `--targets android|desktop|all`: Select host target(s); defaults to `android`.
- `--android-abi arm64-v8a|armeabi-v7a|x86|x86_64|all`: Select Android ABI(s); defaults to `arm64-v8a`.
- `--desktop-bundles deb|appimage|all`: Linux desktop bundle type; defaults to `deb`.
- `--android-init auto|always|skip`: Initialization policy for generated Android project; defaults to `auto`.
- `--output-dir PATH`: Output collection directory; defaults to `dist/native/<short-sha>/`.
- `--dry-run`: Print commands only without executing.
- `--no-install-deps`: Do not automatically run `npm ci` when `node_modules/.bin/tauri` is missing.

### [`sync_config_template.py`](sync_config_template.py) — Sync Config Template & Comments

Preserves existing values in `config.toml` while syncing newly added configuration keys, default empty tables, and bilingual comments from `config.toml.example`.

```bash
# Run directly with Python
python scripts/sync_config_template.py

# Or run using the project virtual environment
uv run python scripts/sync_config_template.py

# Preview only without writing to disk
python scripts/sync_config_template.py --dry-run

# Print the full synchronized output
python scripts/sync_config_template.py --stdout
```

**Use cases**:
- Backfilling new configuration keys into an existing `config.toml` after a project upgrade
- Restoring the latest bilingual comments from `config.toml.example`
- Avoiding manual diffs between old and new config files

### [`reembed_cognitive.py`](reembed_cognitive.py) — Re-embed Cognitive Memory Vector Store

Re-embeds all entries in ChromaDB's `cognitive_events` and `cognitive_profiles` when switching embedding models (dimension changes or model upgrades).

**How it works**: ChromaDB stores the full original text (`documents`); the script reads every record, recomputes vectors using the new model, and upserts them while keeping metadata intact.

The script does not re-read profile Markdown files and is not for restoring historical profile revisions. To restore a revision or sync retrieval text and vectors from current Markdown, use `restore_profile.py restore` / `sync` below.

**Dimension changes**: A collection fixes its vector dimension on first write, so upserting vectors of a different dimension raises `InvalidArgumentError`. The script writes new vectors into a temporary collection, deletes the old collection only after all writes finish and record counts match, and renames the temporary collection to the production name. Actual runs clean up incomplete temporary collections or recover a temporary collection if the production one is missing.

`--dry-run` copies the vector store to a system temp directory first and opens the Chroma client only on the copy, leaving source vector store data and files untouched. It does not create missing collections, delete leftover temporary collections, or rename temporary collections; if only a temporary collection exists, it reads its records to preview post-recovery re-embedding. Previewing still calls the embedding API to compute vectors and may record token usage; sufficient temporary disk space is required for a full copy. Stop the bot and any other processes writing to the store beforehand so copies and actual migrations read consistent data.

**Prerequisite**: Update `[models.embedding]` in `config.toml` to the new model configuration first.

```bash
# Re-embed everything (events + profiles)
uv run python scripts/reembed_cognitive.py

# Re-embed events only
uv run python scripts/reembed_cognitive.py --events-only

# Re-embed profiles only
uv run python scripts/reembed_cognitive.py --profiles-only

# Custom batch size (default 32; lower to reduce API pressure)
uv run python scripts/reembed_cognitive.py --batch-size 16

# Dry run (does not modify source ChromaDB; verifies config and counts)
uv run python scripts/reembed_cognitive.py --dry-run

# Verbose logging
uv run python scripts/reembed_cognitive.py -v
```

**Notes**:
- Do not run the bot at the same time to avoid ChromaDB write conflicts
- Watch API rate limits on large datasets; reduce concurrency via `--batch-size`
- Run `--dry-run` first to verify record counts and configuration correctness

### [`restore_profile.py`](restore_profile.py) — Restore Cognitive Memory Profile Revisions

Before each profile write, the previous content is saved as a historical snapshot (`cognitive.profile.revision_keep`, default 5). This script provides commands to list, inspect, and restore historical revisions.

```bash
# List historical revisions for a user or group
uv run python scripts/restore_profile.py list --entity-type user --entity-id 123456

# Inspect the contents of a specific revision
uv run python scripts/restore_profile.py show --entity-type user --entity-id 123456 --revision 20260101000000000000.md

# Stop the bot and other writers, then restore and sync retrieval text & vector for that entity
uv run python scripts/restore_profile.py restore --entity-type user --entity-id 123456 --revision 20260101000000000000.md

# Preview only without writing to disk
uv run python scripts/restore_profile.py restore --entity-type user --entity-id 123456 --revision 20260101000000000000.md --dry-run

# Re-sync from current Markdown (e.g., retry after restore succeeded but vector write failed)
uv run python scripts/restore_profile.py sync --entity-type user --entity-id 123456 --dry-run
uv run python scripts/restore_profile.py sync --entity-type user --entity-id 123456
```

By default, `restore` restores the Markdown file, saves the current content as a historical snapshot, and updates the entity's retrieval text and vector in `cognitive_profiles` using the current cognitive embedding config. `sync` updates retrieval from the current Markdown only without creating a snapshot. If the model request fails, files remain untouched; if the vector write fails, the command errors while keeping the restored file so you can fix the issue and re-run `sync` without relying on a potentially pruned snapshot. Because files and the vector store do not share cross-store transactions, stop the bot and other writer processes before running `restore` / `sync`, then restart afterward.

`--dry-run` prints file contents, retrieval text, and paths without opening Chroma, calling the model, or writing to disk. Directories default to `cognitive.profile.path` and `cognitive.vector_store.path` from TOML config; pass both `--profiles-path` and `--db-path` when operating on standalone copies. Actual `restore` / `sync` calls the embedding API and may record token usage. If the new model's vector dimension differs from the existing store, re-embed the full store before restoring/syncing an individual profile.

### `release_notes.py` — Release Version Validation & Release Notes Generation

The release workflow uses this script to validate version consistency before building and to generate GitHub Release notes from the latest version entry in `CHANGELOG.md`. Release notes begin with the content extracted from the changelog, followed by `---` and a `Detailed Changes` section grouping commit subjects from the previous tag to the current tag into features, bug fixes, and maintenance/others.
`__version__` in `src/Undefined/__init__.py` supports both plain assignments and type-annotated assignments such as `__version__: str = "..."`.

```bash
# Verify that tag, build versions, and the latest CHANGELOG entry match
uv run python scripts/release_notes.py validate --tag v3.4.0

# Generate Release notes from the latest CHANGELOG entry and append Detailed Changes
python3 scripts/release_notes.py notes --tag v3.4.0 --output release_notes.md
```

**Validation scope**:

- `pyproject.toml`
- `src/Undefined/__init__.py`
- `apps/undefined-console/package.json`
- `apps/undefined-console/package-lock.json`
- `apps/undefined-console/src-tauri/Cargo.toml`
- `apps/undefined-console/src-tauri/tauri.conf.json`
- `apps/undefined-console/src-tauri/Cargo.lock` root package version
- `apps/undefined-chat/package.json`
- `apps/undefined-chat/package-lock.json`
- `apps/undefined-chat/src-tauri/Cargo.toml`
- `apps/undefined-chat/src-tauri/tauri.conf.json`
- `apps/undefined-chat/src-tauri/Cargo.lock` root package version
- Latest version entry in `CHANGELOG.md`

### `bump_version.py` — Synchronize Project Version Numbers

Using `pyproject.toml` as the canonical version source, updates version files across the Python package, Console, and Chat.

```bash
uv run python scripts/bump_version.py 3.6.0
uv run python scripts/bump_version.py 3.6.0 --dry-run
uv run python scripts/bump_version.py 3.6.0 --commit
```

Sync scope:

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

When not in dry-run mode, the script also runs `uv sync`, plus `npm install --package-lock-only` and `cargo update --workspace` in both Console and Chat to keep lock files and manifests aligned.
Each invocation verifies every version file individually, updating any remaining targets even if `pyproject.toml` is already at the target version; in non-dry-run mode, lock-file synchronization still runs in full. If writing files or syncing dependencies fails partway through, fix the cause and re-run with the same version to resume—it will not skip because the primary version was already updated. Any `uv.lock`, `package-lock.json`, and `Cargo.lock` files modified by lock sync are also included in the change list. `--commit` checks and stages the complete set of managed version targets above plus `uv.lock`, including targets already written before a previous failure, even when this run produced no file-write diff; a commit is created only when those targets have pending changes to commit, while unrelated already-staged files stay staged and are excluded from the version commit. `--dry-run` previews version file diffs only without writing to disk, syncing dependencies, or running Git.
When updating JSON manifests, the script replaces only the top-level `version` field while preserving existing formatting so Tauri configs do not drift from Biome formatting rules.

### `prepare_tauri_android.py` — Post-Init Android Patching

Tauri's `src-tauri/gen/` is a generated directory and is not committed to the repository. Undefined Chat requires a separate Android Activity for mobile HTML preview and an Android Keystore secure storage plugin, so Chat's `npm run tauri:android:init` runs afterward:

```bash
python3 ../../scripts/prepare_tauri_android.py .
python3 ../../scripts/prepare_tauri_android.py . --check
```

The script applies only to `apps/undefined-chat`, injecting `HtmlPreviewActivity.kt` and `SecretPlugin.kt` into the generated Android app and declaring `android:exported="false"` for the preview Activity in `AndroidManifest.xml`. For Console, it remains a no-op.
