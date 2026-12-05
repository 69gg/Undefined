<p align="center">
  <a href="docker-deploy.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="切换为简体中文" /></a>
  <br/>
  <sub><b>English</b> · <a href="docker-deploy.zh-CN.md">简体中文</a></sub>
</p>

# One-Click Docker Deployment

> Recommended deployment order: [Source Deployment (Recommended)](deployment.md#source-deployment-recommended) → **One-Click Docker Deployment (this guide)** → [pip / uv tool Installation](deployment.md#pipuv-tool-deployment-quick-try).

On Linux, deploy **Undefined + NapCat** with a single command, and optionally add search and music services. The deployment tool wires the services together, generates access credentials, and automatically backs up any existing configuration before modifying it.

**For a first-time deployment, follow this order: prepare environment → run deployment → fill in model & QQ config → scan QR code to log in → start the Bot in WebUI → test a reply.** By default, SearXNG, Firecrawl, and lxmusic2api are not installed, and NagaAgent Q&A is disabled; you can add them later whenever needed.

[First Deployment](#1-before-you-begin) · [Configuration & Login](#3-complete-configuration-and-log-in-to-qq) · [Optional Services](#4-add-optional-features-on-demand) · [Daily Management](#5-daily-management) · [FAQ](#7-faq)

## 1. Before You Begin

Operate on the Linux machine or server where you intend to run the bot, and prepare:

- **Docker Engine and Compose Plugin**: Must be able to run `docker compose` (v2 or newer), and the current user must have permission to connect to Docker. See the [official Docker Engine installation guide](https://docs.docker.com/engine/install/) and [Compose plugin installation guide](https://docs.docker.com/compose/install/linux/).
- **Git**: Used to download the project.
- **uv**: Used to run deployment commands. If not installed, follow the [official uv installation guide](https://docs.astral.sh/uv/getting-started/installation/); on Linux you can run the command below and reopen your terminal as prompted after installation.
- **Model Service & QQ Accounts**: Prepare your model API base URL, API key, and model name, along with the bot's QQ number and superadmin QQ number—you will need them right after deployment.

```bash
# Run only if uv is not yet installed
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Before deploying, check that the tools are ready:

```bash
uv --version
git --version
docker compose version
docker info
```

`docker info` should return daemon details normally. The Python environment is provisioned by `uv` per project requirements; the default container-mode image already bundles the Bot's Python dependencies, FFmpeg, and Playwright Chromium.

> Currently, one-click deployment targets Linux. Windows / macOS users should follow the [Source Deployment Guide](deployment.md#source-deployment-recommended) first.

## 2. Run One-Click Deployment

Clone the project for the first time and launch the wizard:

```bash
git clone https://github.com/69gg/Undefined.git
cd Undefined
uv run deploy up
```

If you already have the repository, go directly to the repository root and run `uv run deploy up`. You do not need to create `config.toml` beforehand—if missing, it is generated automatically from the example template.

For your first deployment, choose according to this table:

| Wizard Option | What to Choose for First Deployment |
|---|---|
| Bot deployment mode | Keep the default `container` so Undefined and NapCat run together in Docker |
| Additional self-hosted services to deploy | Review [Service Purposes and Selection Advice](#4-add-optional-features-on-demand); if you don't need them yet, press Enter and add them later |
| Bind address for published ports | Keep `127.0.0.1`; if deploying on a remote server, see [Remote Access](#accessing-the-server-from-your-own-computer) below |
| Pull NagaAgent submodule? | Choose "No" if you do not need NagaAgent code Q&A |

The wizard then previews configuration changes. Before final confirmation, it only reads configuration and templates; choosing "No" or pressing Ctrl+C neither creates `config.toml` nor pulls the NagaAgent submodule. Ctrl+C exits the command immediately instead of accepting a default "Continue". Only after confirmation does it generate configuration, initialize submodules if selected, pull images, and start containers. The first run downloads dependencies and images, so wait for the command to finish.

To skip the wizard, use `uv run deploy up --yes` instead; the first run uses default choices, and subsequent runs reuse your previous deployment selections. To preview changes ahead of time without writing files or starting containers, use `uv run deploy up --dry-run`.

## 3. Complete Configuration and Log In to QQ

After deployment finishes, the terminal prints service entrypoints, the WebUI password, and the tokenized NapCat login URL. If you did not save them, run this in the repository directory:

```bash
uv run deploy status
```

Default entrypoints are listed below; if you changed ports, follow the terminal output.

| Entrypoint | Default URL | Purpose |
|---|---|---|
| Undefined WebUI | `http://127.0.0.1:8787` | Fill in configuration, manage the Bot, view logs |
| NapCat WebUI | `http://127.0.0.1:6099/webui` | Open using the tokenized URL printed in the terminal, scan QR code to log in to QQ |
| Runtime API | `http://127.0.0.1:8788` | Connects Chat and other clients after the Bot starts, authenticated with the `auth_key` printed in the terminal |

> If the command ran on a remote server, `127.0.0.1` in your browser points to your own computer. Connect via the [Remote Access Instructions](#accessing-the-server-from-your-own-computer) below before continuing setup.

### Fill In Bot and Model Configuration

1. Open Undefined WebUI and log in with the password from the deployment output.
2. Under configuration management, fill in `core.bot_qq` (the bot's QQ number) and `core.superadmin_qq` (your admin QQ number).
3. Configure the API base URL, API key, and model name for `models.chat`, `models.vision`, and `models.agent`, as well as any models required by other enabled features as prompted. For complete requirements, see [Required Fields in Strict Mode](configuration.md#3-strict-mode-stricttrue-required-fields).
4. Save the configuration and check validation results; fill in any missing or invalid fields as prompted.

You can also edit `config.toml` directly at the repository root; like the Bot itself, the deployment tool supports both UTF-8 and UTF-8 BOM encoding. The deployment tool has already populated the OneBot connection and selected service addresses, so you typically do not need to change them on first deployment. **Model APIs and QQ identity settings must be filled in by you—running containers does not mean configuration is complete.**

### Scan QR Code to Log In and Test Replies

1. Open the NapCat WebUI link printed in the terminal, scan the QR code, and log in with the QQ account matching `core.bot_qq`. You can also run `uv run deploy logs napcat --tail 200` to view login prompts.
2. Return to Undefined WebUI and click "Start Bot". The deployment tool sets `[webui].autostart_bot` to `false` so you can finish configuration and QQ login first; once containers are up, WebUI waits for you to start the Bot manually.
3. From another QQ account, send a private message to the bot or `@` the bot in an allowed group with a simple message to verify it replies.

When NapCat is not logged in yet, Bot log messages reporting inability to connect to the protocol backend are normal. If you run into trouble, check both NapCat and Bot logs; see the [WebUI User Guide](webui-guide.md) for instructions.

### Accessing the Server from Your Own Computer

By default, ports only allow access from the host running the deployment. On **your own computer**, open an SSH tunnel to forward the WebUI and NapCat admin pages:

```bash
ssh -N -L 8787:127.0.0.1:8787 -L 6099:127.0.0.1:6099 user@server-address
```

Replace `user@server-address` with your SSH login details, keep that terminal open, and visit the local URLs in the table above. Adjust forwarded ports accordingly if you customized them.

In **`container` mode**, if you need direct access via the server IP, redeploy and set the bind address for Docker published ports:

```bash
uv run deploy up --port-bind 0.0.0.0
```

This exposes **published ports for all selected Docker services**, so pair it with a firewall or reverse proxy to restrict access—especially never expose an unauthenticated Firecrawl API directly to the public internet. The script does not automatically configure HTTPS or certificates.

In **`host` mode**, `--port-bind` only affects containerized services such as NapCat and does not make Undefined WebUI or Runtime API on the host reachable via the server IP; the deployment tool still sets `[webui].url` and `[api].host` to `127.0.0.1`. You can continue using the SSH tunnel above; if you need direct access to the host process, edit those two listen addresses manually after deployment and restart the corresponding WebUI / Bot processes. Re-running the deployment tool resets both back to loopback.

## 4. Add Optional Features on Demand

**NapCat is installed with one-click deployment and is required for sending and receiving QQ messages.** SearXNG, Firecrawl, and lxmusic2api are optional; on your first run you can deploy just Undefined + NapCat and add the others later as needed.

| Service | What It Does | When You Need It |
|---|---|---|
| NapCat | Logs into QQ, sends/receives messages and files, bridges Undefined and QQ | Required for running a QQ bot; installed automatically |
| SearXNG | Aggregates multiple search engines to power `web_search` | When you want `web_search` and do not already have a reachable SearXNG instance |
| Firecrawl | Provides a self-hosted search API for `firecrawl_search` | When you want to run Firecrawl yourself; **without self-hosting, official keyless still works** |
| lxmusic2api | Provides song search, playlists, lyrics, and audio resolution for `music.*` | When you want music features and do not already have a reachable lxmusic2api instance |

Select them in the wizard as needed, or list all optional services to deploy at once with `--with`:

```bash
# Deploy the SearXNG search service
uv run deploy up --with searxng

# Deploy both SearXNG and the music service
uv run deploy up --with searxng,lxmusic2api
```

**`--with` specifies the complete list of optional services for this run.** If you already deployed other optional services and want to keep them, include them in the list; omitting `--with` reuses your previous selection, and `--with ""` disables all optional services.

### NapCat: Connecting to QQ

Undefined handles message understanding and tool execution, while NapCat logs into QQ and actually sends/receives messages. The deployment tool configures their WebSocket connection and access token automatically—you only need to scan the QR code to log in to the bot account afterward. The default admin entrypoint is `http://127.0.0.1:6099/webui`; enter via the tokenized URL printed in the terminal.

NapCat is required and does not need to be passed to `--with`. Without logging into QQ, the Bot cannot send or receive QQ messages; see [Configuration & Login](#3-complete-configuration-and-log-in-to-qq) for first-time login steps.

### SearXNG: Aggregated Web Search

SearXNG supplies search results for the `web_search` tool in `web_agent`, ideal if you want to run your own search backend. Selecting it automatically enables the JSON search endpoint and populates `[search].searxng_url`; the default browser entrypoint is `http://127.0.0.1:8080/`.

If you already have a usable instance, fill its URL directly into the configuration without redeploying. When neither deployed nor configured, `web_search` is unavailable; `grok_search`, `firecrawl_search`, and webpage reading tools are unaffected and follow their own settings.

### Firecrawl: Official Keyless or Self-Hosted Search

**Skipping the Firecrawl containers does not prevent `firecrawl_search` from using the official service.** If you only want the search tool, leave Firecrawl unchecked, enable the tool in WebUI's search settings, keep the official base URL, and leave the API key blank to use official keyless access. The corresponding `config.toml` fields are (edit the existing sections):

```toml
[search]
firecrawl_search_enabled = true

[search.firecrawl]
base_url = "https://api.firecrawl.dev"
api_key = ""
```

The tool is disabled by default, so set `firecrawl_search_enabled = true` first. Keyless requires no API key, though it is subject to official per-IP daily request and quota limits; for higher quotas, enter your own API key—see the [official Firecrawl rate-limit docs](https://docs.firecrawl.dev/rate-limits#keyless-no-api-key). When self-hosted Firecrawl is not selected, the deployment tool preserves existing Firecrawl settings; if you previously used a local instance, switch `base_url` back to the official address above as well.

To self-host, select Firecrawl in the wizard or add `firecrawl` to `--with`. The deployment tool enables `firecrawl_search` and points it to the local instance. This starts 5 containers—API, Playwright browser service, Redis, RabbitMQ, and PostgreSQL—consuming significant resources, so it is best suited for users willing to maintain the stack themselves.

The self-hosted instance defaults to API port `3002`; the terminal displays the queue management page, without a standalone dashboard or playground. Search quality depends on the instance's search backend and network environment—see the [Firecrawl Self-Host Docs](https://docs.firecrawl.dev/contributing/self-host) for details. Even if SearXNG is selected alongside it, the deployment tool does not automatically configure SearXNG as Firecrawl's search backend.

### lxmusic2api: Music Search and Audio Retrieval

lxmusic2api provides song search, playlist browsing, lyrics, and audio retrieval for `music.*` tools. Selecting it automatically configures `[lxmusic2api]`'s service URL and access key; the default API docs URL is `http://127.0.0.1:3000/docs`. If you already have an instance, enter its URL and key manually without redeploying.

Without a music service configured, `music.*` tools are unavailable while all other chat and tool features work normally. Search, playlists, and lyrics do not require an audio source script; fetching playable audio also requires the configuration below.

#### Audio Source Configuration for the Music Service

Place a `.js` script compatible with "LX Custom Source API v2" at:

```text
deploy/lxmusic2api/.private/custom-source.js
```

Then run at the repository root:

```bash
docker compose --env-file deploy/.env -f deploy/compose.yaml restart lxmusic2api
```

Without an audio source script, search, playlists, and lyrics still work, while fetching direct audio links returns `503`. Before use, read the license and LX Music supplementary agreement in the [upstream lxmusic2api project](https://github.com/69gg/lxmusic2api); the deployment tool sets the configuration flag accepting the LX Music terms.

### NagaAgent Code Q&A

When you want the bot to answer questions about NagaAgent source code, run:

```bash
uv run deploy up --with-nagaagent
```

This pulls the `code/NagaAgent` submodule and enables code Q&A capabilities. It does not deploy the Naga server; existing `[naga]` gateway settings are preserved, and server integration should be configured separately per the [Naga Configuration Guide](configuration.md#428-naga-naga-external-gateway-integration).

## 5. Daily Management

Run all of the following commands at the repository root:

```bash
uv run deploy status                              # View status, entrypoints, and deployment credentials
uv run deploy logs                                # Follow logs for all services
uv run deploy logs undefined-bot napcat --tail 200  # View recent logs for Bot and NapCat
uv run deploy down                                # Stop and remove containers while keeping data
uv run deploy up                                  # Restart using saved selections
```

Press `Ctrl+C` while viewing logs to stop following without stopping the services.

### Changing Ports and Deployment Selections

If ports conflict, specify new host ports via `--port`, for example:

```bash
uv run deploy up --port bot_webui=18787 --port napcat_webui=16099
```

After changing them, access the two admin pages on `18787` and `16099` respectively. The deployment tool remembers ports and bind addresses so you do not have to re-enter them on future runs; modify them via CLI flags and avoid hand-editing `deploy/.env` or `deploy/STATE.json`.

Re-running the wizard lets you adjust deployment mode and optional services. Repeated deployments regenerate Compose and service configs while reusing existing valid credentials; manual edits to generated files may be overwritten. If you changed the WebUI password, the current value in `config.toml` is authoritative.

A content digest of the generated music service config is written to that service's Compose label. When the config or key changes, `up` recreates only the music container that needs updating so the single-file bind mount picks up the atomically replaced config; when contents are identical, the digest remains stable and other services are not recreated for it.

In `container` mode, the Python interpreter uses an isolated temporary working directory inside `deploy/data/cache/python_interpreter/`. The deployment tool passes the distinct Bot-internal and host paths of this shared directory via container environment variables so the host Docker daemon can read scripts, dependency manifests, and generated files without sharing the entire host `/tmp`. `host` mode continues using the system temporary directory. For manual container setups, see the [Python Interpreter Tool Guide](../src/Undefined/skills/tools/python_interpreter/README.md#using-host-docker-from-inside-a-container).

### Upgrading Versions

Back up your configuration and data first, update the repository to the released version you want to deploy, and then run:

```bash
uv run deploy up --pull always
```

The deployment tool selects the Bot image according to the current repository version and checks for updates to the images in use. Running this command alone does not switch the repository to a newer version. If you need to build or maintain images locally, see [Building and Maintaining Docker Images](build.md#building-and-maintaining-docker-images).

### Data Persistence and Backups

| Location | Stored Contents |
|---|---|
| `config.toml` | Bot configuration, including your model APIs and QQ identity settings |
| `config/`, `knowledge/`, and any edited `res/`, `img/` | Custom config, raw knowledge-base files, and assets |
| `deploy/.env`, `deploy/STATE.json` | Deployment credentials, selected services, mode, and ports |
| `deploy/napcat/` | NapCat configuration and QQ login state |
| `deploy/data/`, `deploy/logs/` | Bot data and logs in `container` mode; `host` mode uses `data/` and `logs/` at the repo root |
| `deploy/backup/` | Backups of `config.toml` taken before the deployment tool edits it |
| `deploy/searxng/`, `deploy/firecrawl/`, `deploy/lxmusic2api/` | Configuration for selected services, plus audio sources, data, and downloads for the music service |

Before actually modifying an existing `config.toml`, the deployment tool saves a separate backup named `config_<UTC-timestamp>_<unique-suffix>.toml`. Multiple updates within the same second still preserve each pre-edit snapshot, and the command output prints the full path to the backup created. No backup is created when configuration is unchanged or under `--dry-run`.

When backing up, save `config.toml`, `deploy/`, and any custom directories you use. Services such as Firecrawl also use Docker named volumes, so back up those volumes separately—copying `deploy/` alone does not capture all database state.

Use `uv run deploy down` for routine stops. **`down --volumes` deletes Compose-managed data volumes; `down --purge` also permanently deletes the entire `deploy/` directory, including login state, credentials, config backups, and `container`-mode Bot data.**

## 6. Other Deployment Options and Flags

### Running Undefined on the Host

When you need to debug or run the Bot directly on the host, select `host` mode. NapCat and optional services are still managed by Docker, while Undefined is started separately:

```bash
uv run deploy up --mode host
uv run Undefined-webui
```

Install Playwright, FFmpeg, and other host dependencies per the [Source Deployment Guide](deployment.md#source-deployment-recommended). After launching WebUI, complete configuration and QQ login, then click "Start Bot". `host` mode also disables Bot autostart and uses Stream to send files to NapCat, requiring no shared send directory. `container` and `host` modes use separate data directories; switching modes does not automatically migrate historical data.

### Common Flag Reference

| Flag | Description |
|---|---|
| `--mode container\|host` | Choose where the Bot runs; defaults to `container` on first run |
| `--with searxng,firecrawl,lxmusic2api` | Set the complete optional services list as needed; standalone flags like `--with-searxng` are also supported |
| `--with-nagaagent` / `--no-nagaagent` | Enable or disable NagaAgent code Q&A; defaults to disabled on first run |
| `--port KEY=PORT` | Override host published ports (repeatable); see `uv run deploy up --help` for port keys |
| `--port-bind ADDR` | Set bind address for all published ports; defaults to `127.0.0.1` on first run; supports IPv4, bare IPv6 (e.g., `::1`), and bracketed IPv6 (e.g., `[::1]`) |
| `--pull missing\|always\|never` | Image pull policy, default `missing`: pull when absent locally, always check for updates, or never pull |
| `--dry-run` | Preview config diff and Compose with credentials redacted, without writing files or starting containers |
| `--yes` / `-y` | Skip the wizard; unspecified options reuse previous selections or initial defaults |

### Configuration Edits and Runtime Privileges

Service connection URLs generated for `host` mode wrap IPv6 addresses in brackets; `0.0.0.0`, `::`, and `[::]` are used only for listening, and generated connection targets fall back to loopback.

The deployment tool updates OneBot connections, WebUI / Runtime listen addresses and credentials, Bot startup behavior, file send mode, and selected service URLs; values for models, access control, prompts, and history settings are preserved. Existing configs are backed up before writing, though re-serialization may adjust key ordering, blank lines, or some comments—use `--dry-run` first to inspect the plan.

Every time `uv run deploy up` runs, both `container` and `host` modes write `webui.autostart_bot = false` and `onebot.file_send_mode = "stream"`. You start the Bot manually in WebUI, and local files are chunk-uploaded to NapCat over the existing OneBot WebSocket without a shared send directory or Runtime download URLs. `file_send_host` is only used in URL mode and is left untouched by the deployment tool.

Stream only handles outbound files. Receiving files whose events only contain paths inside the NapCat container still has read limitations; see the FAQ below.

By default, the Bot container mounts the host Docker socket for Python code execution and code delivery tools, giving it control over the host Docker daemon—equivalent to host root privileges. Deploy only on machines you control; if you need to restrict this privilege, maintain your own Compose configuration and evaluate tool availability accordingly.

## 7. FAQ

| Symptom | What to Do |
|---|---|
| `uv`, `docker`, or Compose plugin not found | Install the missing tool per [Before You Begin](#1-before-you-begin); `host` mode still requires Docker for NapCat and optional services |
| `docker info` cannot connect or reports permission denied | Ensure the Docker daemon is running and the user running the deploy command has access permissions |
| WebUI page does not open | First run `uv run deploy status` to verify containers are running and check ports; remote servers block direct public-IP access by default, so connect via [Remote Access Instructions](#accessing-the-server-from-your-own-computer) |
| Forgot WebUI password | The initially generated password can be viewed with `uv run deploy status`; if changed later, check `[webui].password` in `config.toml` |
| Bot logs report failure connecting to `ws://napcat:3001` | Scan the QR code in NapCat WebUI to log in first; if it still fails after login, check that NapCat's forward WebSocket config and access token match the Bot's |
| Containers are running, but the bot does not reply | Check QQ login status, model and QQ settings, Bot status in WebUI, and access control restrictions; inspect `uv run deploy logs undefined-bot napcat --tail 200` for errors |
| Still unable to connect after updating the NapCat token | A logged-in account may use a per-account network config. Follow the deploy output prompt to update that account's forward WebSocket config in NapCat WebUI, save, and restart NapCat as prompted |
| `web_search` reports disabled or SearXNG returns `403` | Confirm SearXNG was selected; `search.formats` in `deploy/searxng/settings.yml` must include `json`. Re-run deployment to restore generated config, or after manual edits restart with `docker compose --env-file deploy/.env -f deploy/compose.yaml restart searxng` |
| Firecrawl starts very slowly or exits due to OOM | Check `uv run deploy logs firecrawl-api --tail 200`; you can skip self-hosting and use the tool via [official keyless config](#firecrawl-official-keyless-or-self-hosted-search), or provision more resources before deploying |
| `music.get_audio` returns `503` | Check that a compatible script is placed per [Audio Source Configuration](#audio-source-configuration-for-the-music-service) and that the music service was restarted |
| Incoming voice or file messages cannot be read | Some messages only provide a local path inside the NapCat container that the Bot cannot read directly. Outbound Stream mode does not solve this inbound issue; configure an accessible URL or shared file path according to your protocol backend's capabilities |
| Deployment interrupted with incomplete state | Fix the reported error and re-run `uv run deploy up` to complete deployment state and service configs |
| Permission denied when cleaning up data | Some files are written as `root` by containers. After verifying the leftover paths printed by the command are no longer needed, remove them using an account with sufficient privileges |
| Want to restore the pre-deploy Bot config | Stop the Bot in WebUI, restore the matching backup from `deploy/backup/` to `config.toml` at the repository root, verify connection URLs and credentials, and start again |
