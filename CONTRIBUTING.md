<p align="center">
  <a href="CONTRIBUTING.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="切换为简体中文" /></a>
  <br/>
  <sub><b>English</b> · <a href="CONTRIBUTING.zh-CN.md">简体中文</a></sub>
</p>

# Contributing

Thank you for contributing to Undefined! This document outlines the minimum requirements before opening a PR; for module responsibilities and development details, see [docs/development.md](docs/development.md) and [CLAUDE.md](CLAUDE.md).

## Environment Setup

```bash
uv sync                       # Install runtime + dev dependencies (the same dev group used by CI)
uv run playwright install     # Browser runtimes required for screenshots / web scraping
bash scripts/install_git_hooks.sh   # Enable .githooks/pre-commit (ruff + mypy + conditional frontend checks)
```

Frontend (as needed):

```bash
cd apps/undefined-console && npm ci && npm run check   # Biome + tsc + cargo fmt/check
cd apps/undefined-chat    && npm ci && npm run check   # Biome + tsc + Vitest unit/E2E + cargo
```

## Pre-Submission Checks

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest tests/ --cov
```

- The coverage gate is configured in `pyproject.toml` under `[tool.coverage.report].fail_under` (currently 65%); if your changes lower coverage, add tests rather than lowering the threshold.
- When modifying WebUI scripts (`src/Undefined/webui/static/js/`) or either of the two native apps, run `npm run check` in the corresponding app in addition to the Python checks.
- Use Conventional Commits for commit messages (e.g., `fix(queue): ...`, `feat(config): ...`), keeping the subject imperative and concise.

## Coding Conventions (Summary)

- Python uses 4-space indentation, full type annotations, and strict mypy; disk I/O must go through `src/Undefined/utils/io.py`.
- Skills handlers may only depend on the standard library, third-party packages, `Undefined.skills.*`, same-directory relative imports, and `context` injection; place cross-skill shared helpers in `src/Undefined/skills/shared.py`. Out-of-bounds imports are blocked by the ratchet baseline in `tests/test_skills_import_boundary.py`.
- Adding or modifying configuration options must also update `config.toml.example` (with bilingual Chinese/English comments) and `docs/configuration.md`; clearly document any hot-reload behavior changes.
- For architectural or behavioral changes, explain the rationale and verification method in the PR description, and update `ARCHITECTURE.md` / related documentation when necessary.

## Pull Requests

- Use the repository's PR template and fill in the change summary, impact scope, linked issues, and checklist items.
- PRs trigger CI: `quality-check` (lint / mypy / pytest + coverage / wheel build), `python-compat` (3.11 and 3.13), and `native-app-quality-check` (Console and Chat).
- Do not request a review before CI passes; if early feedback is genuinely needed, state the reason in the PR description.
- Attach screenshots for user-visible UI changes.

## Reporting Issues

- Bugs and feature requests: open a repository Issue (include reproduction steps, configuration snippets, and log keywords, making sure to redact tokens / API keys).
- Security issues: do not disclose details publicly; contact the maintainers privately first.
