<p align="center">
  <a href="README.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="切换为简体中文" /></a>
  <br/>
  <sub><b>English</b> · <a href="README.zh-CN.md">简体中文</a></sub>
</p>

# Undefined Main Package

This directory contains the core bot implementation and runtime modules.

Core modules:
- `ai/`: Model requests, prompt building, tool dispatching, multimodal capabilities, and summarization
- `arxiv/`: arXiv paper parsing, metadata retrieval, PDF download, and sending (auto-triggered + AI tools)
- `bilibili/`: Bilibili video parsing, download, and sending (auto-triggered + AI tools)
- `github/`: GitHub public repository link/ID parsing, API retrieval, and image card sending (auto-triggered)
- `memes/`: Global meme library, multimodal parsing pipeline, and async storage
- `services/`: Security, command, queue, and coordination services
- `skills/`: Tools and agent plugin system
- `utils/`: General utilities and cross-platform support
- `webui/`: WebUI server

Entry file:
- `main.py`: Program startup entry point
