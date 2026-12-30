# Changelog

All notable changes to **Inventa** (`inventa-mcp`) will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.0] - Initial Open-Source Release

### Added
- **Dual-Transport MCP Server** (`stdio` and Streamable HTTP `/mcp`) exposing 19 tools, MCP App resources (`ui://inventa/app.html`), and guided workflow prompts.
- **SHA-256 Content-Addressed Storage (CAS) Vault** with atomic writes, `%PDF-` magic-header validation, SSRF protection, and ZIP-slip-hardened `.inventa.zip` bundle export/import.
- **PyMuPDF Datasheet Engine** with TOC bookmark extraction, section-heading fallback, Markdown table extraction, metadata/pinout auto-detection, and high-DPI page/crop PNG rendering with term highlights.
- **Deterministic SI-Unit Engine & SQLite FTS5** supporting SI prefixes, RKM notation (`4k7`, `5k1`, `100nF`), range checks (`covers`), and hybrid BM25 search across components, specs, pins, and datasheet pages.
- **Web Studio UI & Bundled MCP App** in English with dark/light theme support, split-pane datasheet inspector, 1-click page citation jumps, component comparison matrix, project BOM management, and JLCPCB CSV export.
- **Hardened Docker Setup**, cross-platform Antigravity plugin installers (`ps1` and `sh`), optional reference demo seeder (`scripts/seed_reference_library.py`), and GitHub Actions CI.
