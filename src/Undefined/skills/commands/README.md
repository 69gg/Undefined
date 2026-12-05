<p align="center">
  <a href="README.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="切换为简体中文" /></a>
  <br/>
  <sub><b>English</b> · <a href="README.zh-CN.md">简体中文</a></sub>
</p>

# Slash Commands

> 👈 **[Back to Skills Center](../README.md)** | **[Read Detailed Slash Commands Development Guide](../../../../docs/slash-commands.md)**

This directory contains all runtime business slash command implementations for the Undefined system. The underlying engine architecture supports dynamic auto-discovery and registration.

## Directory Structure
Each specific command feature is represented as a separate folder. For example:

```text
commands/
├── admin/          # Admin management: list/add/remove (supports subcommands, auto-inference)
├── bugfix/         # Fun tool that reads group context in one click to diagnose and reply with bug causes
├── changelog/      # Version history and single-version changelog summary (supports subcommands and auto-inference)
├── copyright/      # Outputs copyright info, open-source license, and risk disclaimer
├── faq/            # FAQ management: list/view/search/delete (supports auto-inferred subcommands)
├── feedback/       # Feedback: submit/view/delete public feedback (supports auto-inferred subcommands)
├── help/           # Prints basic command list or detailed help for a single command
├── naga/           # Naga integration status and policy query (supports subcommands)
├── profile/        # Cognitive memory profile query (/me)
├── stats/          # Token usage statistics and charts
├── summary/        # Message summarization (/sum)
├── version/        # Current version and latest version change title (/v)
└── my_cmd/         # Location to place your new custom command
```

## Creation & Integration Example

To get a slash command running in the system, create a new directory and place the following inside:

- `config.json`: Command metadata (name, permissions, rate limiting, subcommands, auto-inference, help summary, etc.)
- `handler.py`: Command execution logic
- `README.md`: Detailed help documentation (automatically read by `/help <command>` and rendered as Markdown into a help image; use `/help <command> -t` when plain text is needed)

For the exact parameter format of `config.json` (including subcommand declarations, auto-inference configuration, and rate-limiting rules) as well as the execution context and logic writing for `handler.py`, please visit the **[Slash Commands Development Guide](../../../../docs/slash-commands.md#-part-2-how-to-customize--extend-new-slash-commands)** for the latest developer instructions.
