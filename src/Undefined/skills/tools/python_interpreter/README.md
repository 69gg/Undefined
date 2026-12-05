<p align="center">
  <a href="README.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="切换为简体中文" /></a>
  <br/>
  <sub><b>English</b> · <a href="README.zh-CN.md">简体中文</a></sub>
</p>

# python_interpreter Tool

Executes Python code inside an isolated Docker container, suitable for computation, data processing, and logic verification.

Limitations:
- The main execution container has **no network access** and a read-only root filesystem (`--network none --read-only`).
- Only the temporary working directory for the current run is mounted to `/tmp`; `send_files` can only return artifacts inside that directory.

## Parameters

| Parameter | Type | Required | Description |
|------|------|------|------|
| `code` | string | Yes | Python code to execute |
| `libraries` | list[string] | No | Required third-party libraries; when specified, the container first runs `pip install` with network access, then executes the code in an offline environment |
| `send_files` | list[string] | No | Artifact paths inside the container's `/tmp/` to return as attachments after execution |

## Using Host Docker from Inside a Container

In source or `host` mode, the Bot and the Docker daemon share the same host filesystem, and the tool creates working directories under the system temp directory by default.

When the Bot itself runs inside a container with the host Docker socket mounted, Docker bind mount sources are resolved by the host daemon, so both sides of the shared directory path must be mapped explicitly. The `container` mode of `uv run deploy up` automatically reuses the existing `data/` mount and sets:

| Bot Environment Variable | Value in One-Click Deployment |
|---|---|
| `UNDEFINED_PYTHON_INTERPRETER_LOCAL_DIR` | `/data/Undefined/data/cache/python_interpreter`, shared directory readable and writable by the Bot |
| `UNDEFINED_PYTHON_INTERPRETER_HOST_DIR` | Absolute path to `deploy/data/cache/python_interpreter` in the current repository, the same directory visible to host Docker |

For manual deployments, set both variables to their corresponding absolute paths pointing to the same shared directory. The tool creates an isolated working directory on the Bot side, writes the script, passes the corresponding host path to Docker, reads outputs back on the Bot side, and cleans up. The entire host `/tmp` is never mounted. After moving the repository location, regenerate the deployment configuration to avoid retaining stale host absolute paths.

The execution directory is cleaned up after completion; when files need to be returned, it is retained for 30 seconds so attachment delivery can finish. If cancellation is received while creating the directory, the tool waits for the background creation thread to finish, cleans up the directory, and propagates cancellation to avoid leaving orphaned temporary working directories.

Directory structure:
- `config.json`: Tool definition
- `handler.py`: Execution logic
