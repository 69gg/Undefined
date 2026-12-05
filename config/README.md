<p align="center">
  <a href="README.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="切换为简体中文" /></a>
  <br/>
  <sub><b>English</b> · <a href="README.zh-CN.md">简体中文</a></sub>
</p>

# Configuration Directory

This directory stores configuration examples and sample MCP configurations to help quickly set up the runtime environment.

- `../config.toml.example`: Main configuration example file in the repository root
- `mcp.json.example`: MCP server configuration example

Usage:
1. Copy `config.toml.example` to `config.toml` in the repository root and fill in your actual parameters.
2. If using MCP, copy `config/mcp.json.example` to `config/mcp.json`, and configure `[mcp].config_path` in `config.toml`.
3. To add local prompt supplements, place UTF-8 files under `config/prompts/*.local.*` and configure the fixed slots in `[prompt.file_includes]`.

Notes:
- `config.local.json` is automatically generated at runtime; do not commit it.
- `config/prompts/*.local.*` may contain identity or permission information and are excluded by Git and build configs; their contents are still sent to model providers.
- Keep sensitive information such as log paths and tokens properly protected.
