# Inventa — Autonomous MCP Component Specification & Datasheet Intelligence Library

**Inventa** (`inventa-mcp`) is a local-first **Model Context Protocol (MCP) server**, REST service, interactive **MCP App (`ui://inventa/app.html`)**, and **Web Studio UI** built to give AI agents and hardware engineers a persistent, citation-backed engineering memory for electronic and mechanical component datasheets.

Instead of re-downloading 100-page PDFs or hallucinating pinouts, strapping states, I²C addresses, and absolute maximum ratings, MCP-compatible agents (**Antigravity, Claude Desktop, Cursor, VS Code, Windsurf**, etc.) can ingest datasheets into Inventa, search across pages and tables via SQLite FTS5, run SI-unit parametric queries, render exact pages or cropped diagrams as PNGs for visual inspection, and compile pre-schematic BOM checklists.

> **Scope note:** Inventa is a **datasheet & specification intelligence library** — not an ERP or warehouse stock system. It ships **empty by default** (no copyrighted manufacturer PDFs are bundled) and includes an optional reference demo seeder so you can test every feature in seconds.

---

## Core Capabilities

1. **Dual-Transport MCP Server (`stdio` & Streamable HTTP `/mcp`)**
   - **Local (`stdio`)**: Runs directly as a child process of your MCP client with zero open network ports and concurrent-safe SQLite WAL storage.
   - **Server / Remote (`http`, default port `4860`)**: Serves the **MCP Streamable HTTP endpoint (`/mcp`)**, the **REST API (`/api/v1/*`)**, and the **Inventa Web Studio (`/`)** from one hardened process — ideal for local browser inspection, a home NAS, or a VPS behind a reverse proxy/tunnel.
2. **SHA-256 Content-Addressed Storage (CAS) Vault (`data/blobs/`)**
   - Atomically deduplicates PDF, Markdown, JSON, CSV, and image documents by SHA-256 digest.
   - Validates `%PDF-` magic headers to block HTML error/login/CAPTCHA pages disguised as `.pdf`, and enforces path-traversal, ZIP-slip, and private-network SSRF protections.
3. **PyMuPDF Datasheet Intelligence**
   - Extracts PDF Table of Contents (TOC) bookmarks with automatic section-heading fallback (`Pin Configuration`, `Absolute Maximum Ratings`, `Electrical Characteristics`, `Layout`, etc.).
   - Extracts vector/grid tables into clean **GitHub-Flavored Markdown** alongside full page text indexed in SQLite FTS5.
   - Auto-detects manufacturer, component category, package codes (`QFN-32`, `SOT-23-6`, `DFN-4`, …), interfaces (`I2C`, `SPI`, `USB`, `Wi-Fi`, `BLE`, `LoRa`), LCSC IDs (`C...`), and candidate pin tables during ingestion.
   - Renders full pages or normalized regions (`crop_box=[x0, y0, x1, y1]`) to high-DPI PNGs with colored bounding-box highlights (`highlight_terms=["GPIO9", "CC1"]`).
4. **Deterministic SI-Unit Engine & Citation-Backed Knowledge**
   - Parses SI prefixes (`f`, `p`, `n`, `µ`/`u`, `m`, `k`, `M`, `G`, `T`), RKM notation (`4k7` → `4700 Ω`, `5k1` → `5100 Ω`, `100nF`), and ranges (`4.5V to 28V`, `-40°C .. +125°C`) into canonical SI base units.
   - Supports cross-unit parametric filtering (e.g., `i_q <= 50uA` matches both `45 µA` and `0.028 mA`; `v_in covers 12V` checks `si_min <= 12 <= si_max`).
   - Every stored specification, pin entry, and design note links directly to `source_document_id` and `source_page`.
5. **Interactive Web Studio & MCP App**
   - **Web Studio (`http://127.0.0.1:4860/`)**: Accessible dark/light UI with split-pane datasheet inspector, 1-click page citation jumps, side-by-side comparison matrix, design checklists, and JLCPCB CSV BOM export.
   - **MCP App (`ui://inventa/app.html`)**: Bundled `@modelcontextprotocol/ext-apps` UI for compatible MCP hosts (inline component dossiers, side-by-side comparison, side-panel explorer, and *Pin to Chat Context*).

---

## Quickstart

### Prerequisites
- Python **3.11+**
- [`uv`](https://docs.astral.sh/uv/) (recommended) or `pip`
- Node.js 20+ *(only needed if you modify and rebuild the `mcp-app/` bundle; the prebuilt bundle is already included in `src/inventa/static/mcp_app.html`)*

### 1. Clone & Install

```bash
git clone https://github.com/pxg8y/Inventa.git
cd Inventa

# Recommended with uv:
uv sync --extra dev

# Or with standard pip:
python -m venv .venv
# Windows: .venv\Scripts\activate   |   macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
```

### 2. Start on an Empty Library (or Load Optional Demo Data)

Inventa initializes an empty SQLite database and CAS vault automatically on first start:

```bash
uv run inventa status
```

To try Inventa immediately with **5 realistic reference components** (`ESP32-C3-MINI-1-N4`, `SHT40-AD1B-R3`, `TPS54302DDCR`, `AP2112K-3.3TRG1`, `TYPE-C-31-M-12`), structured specs, pinouts, critical design rules, and a sample BOM:

```bash
uv run python scripts/seed_reference_library.py
```

*(The seeder attempts to download official datasheets at runtime and falls back to generated summary PDFs if a CDN is unreachable.)*

### 3. Launch Web Studio + Streamable HTTP MCP Server

```bash
uv run inventa serve --transport http --host 127.0.0.1 --port 4860
```

- **Web Studio UI**: `http://127.0.0.1:4860/`
- **MCP Streamable HTTP**: `http://127.0.0.1:4860/mcp`
- **Healthcheck**: `http://127.0.0.1:4860/api/v1/health`

---

## Connecting MCP Clients

See [`mcp_config.examples.json`](mcp_config.examples.json) for ready-to-paste templates.

### Claude Desktop, Cursor, VS Code, Windsurf (`stdio`)

```json
{
  "mcpServers": {
    "inventa": {
      "command": "uv",
      "args": [
        "run",
        "--directory",
        "/path/to/Inventa",
        "inventa",
        "--data-dir",
        "/path/to/Inventa/data",
        "serve",
        "--transport",
        "stdio"
      ]
    }
  }
}
```

### Streamable HTTP MCP Client (Local or Remote)

```json
{
  "mcpServers": {
    "inventa": {
      "url": "http://127.0.0.1:4860/mcp"
    }
  }
}
```

When `INVENTA_API_TOKEN` is set on the server, pass `Authorization: Bearer <token>` (or `X-Inventa-Token: <token>`).

### Antigravity Plugin (Workspace & Global)

This repository includes a preconfigured Antigravity plugin under `.agents/plugins/inventa/` (manifest, MCP server config, `SKILL.md` workflow, and `rules/AGENTS.md`).

To install the plugin globally across **all** Antigravity workspaces:

```powershell
# Windows (PowerShell)
powershell -ExecutionPolicy Bypass -File .\scripts\install-global-plugin.ps1
```

```bash
# macOS / Linux
./scripts/install-global-plugin.sh
```

---

## Hardened Docker Deployment

Copy `.env.example` to `.env`, set a strong `INVENTA_API_TOKEN` if exposing beyond localhost, and launch:

```bash
cp .env.example .env
docker compose up -d --build
```

The container runs as a non-root user (`uid=1000`), with a read-only root filesystem, `cap_drop: ALL`, `no-new-privileges:true`, a persistent `/data` volume, and a built-in `/api/v1/health` check.

---

## MCP Tools Reference

| MCP Tool | Purpose |
| :--- | :--- |
| `library_status` | Health check, component/document/page/spec counts, categories, and CAS/FTS5 integrity check |
| `open_inventa_explorer` | Open or refresh the interactive Inventa MCP App explorer view |
| `ingest_datasheet` | Ingest a datasheet from HTTPS URL, local path, or Base64; parse TOC, tables, metadata, and index all pages |
| `upsert_component` | Create or update component master data (MPN, manufacturer, package, LCSC ID, KiCad symbol/footprint, tags) |
| `list_components` | Filterable catalog listing by category, package, manufacturer, lifecycle status, or tag |
| `get_component_dossier` | Complete component dossier including documents, SI specs, pinout, and design rules |
| `search_library` | Hybrid BM25 full-text search across components, specs/pins, and all datasheet pages & tables |
| `filter_components_by_specs` | Parametric selection with automatic SI unit conversion (`covers`, `>=`, `<=`, `>`, `<`, `=`) |
| `get_datasheet_outline` | Retrieve document TOC bookmarks and pages containing extracted tables or figures |
| `read_datasheet_pages` | Read page ranges or jump directly by `section_query` (e.g. `"Electrical Characteristics"`) |
| `render_datasheet_page` | Render a datasheet page or `crop_box` as PNG (optionally with `highlight_terms`) for visual verification |
| `upsert_component_specs` | Persist structured specs (`min_val`, `typ_val`, `max_val`, `unit`, `conditions`, `source_page`) |
| `upsert_component_pins` | Persist structured pinouts (`electrical_type`, `alternate_functions`, `required_external`) |
| `add_design_notes` | Record critical `strapping`, `decoupling`, `layout`, `thermal`, and `errata` rules |
| `compare_components` | Generate a side-by-side comparison matrix for 2–10 components |
| `compile_board_design_checklist` | Compile mandatory external circuits, strapping pins, layout rules, and coverage gaps for a BOM |
| `manage_project_bom` | Manage hardware projects and export BOMs (`markdown`, `csv`, `jlcpcb_csv`, `json`) |
| `delete_library_item` | Remove components, documents, specs, pins, notes, or projects (with optional unreferenced blob cleanup) |
| `export_import_library_bundle` | Export or import portable, SHA-256-verified `.inventa.zip` library bundles |

---

## Configuration (Environment Variables)

| Variable | Default | Description |
| :--- | :--- | :--- |
| `INVENTA_DATA_DIR` | `./data` (repo) or `~/.inventa/data` | Persistent directory for `inventa.db`, `blobs/`, `renders/`, and `exports/` |
| `INVENTA_HOST` | `127.0.0.1` | HTTP server bind address |
| `INVENTA_PORT` | `4860` | HTTP server port |
| `INVENTA_API_TOKEN` | *(empty — open on localhost)* | Bearer / `X-Inventa-Token` secret required on `/api/v1/*` and `/mcp` when set |
| `INVENTA_CORS_ORIGINS` | `http://127.0.0.1:4860,http://localhost:4860` | Comma-separated allowed CORS origins |
| `INVENTA_ALLOW_PRIVATE_URLS` | `false` | Allow fetching datasheets from loopback/RFC1918 URLs (disabled by default for SSRF safety) |
| `INVENTA_MAX_PDF_MB` | `100` | Maximum ingested document size in megabytes |
| `INVENTA_MCP_APP_HTML` | *(bundled)* | Optional override path to a custom built MCP App HTML bundle |

---

## Development & Quality Gates

```bash
uv run pytest -v
uv run coverage run -m pytest && uv run coverage report
uv run ruff check src tests scripts
uv run pyright
uv run bandit -r src
```

To rebuild the MCP App bundle after editing `mcp-app/app.js` or `mcp-app/build.mjs`:

```bash
cd mcp-app
npm ci
npm run build
```

---

## Disclaimer & Engineering Responsibility

> [!IMPORTANT]
> **No Warranty — Always Verify Against Official Datasheets.**
> Automated PDF parsing, table and pinout extraction, SI-unit normalization, and AI-assisted design checklists may contain OCR, parsing, or transcription errors, or omit footnotes, errata, and manufacturer revisions. **Always verify critical electrical ratings, absolute maximum limits, pinouts, footprints, thermal constraints, and safety-relevant circuits against the official manufacturer datasheet** before designing PCBs, ordering components, or operating hardware.

Inventa is provided **"AS IS"** without warranty of any kind, express or implied, in accordance with Sections 15 and 16 of the **GNU Affero General Public License v3.0** (see [`LICENSE`](LICENSE)). The authors and contributors assume no responsibility or liability for extraction errors, misinterpretations, board respins, hardware damage, safety incidents, or any direct or consequential losses arising from use of this software or its outputs.

---

## License

Inventa is licensed under the **GNU Affero General Public License v3.0 or later (`AGPL-3.0-or-later`)** — see [`LICENSE`](LICENSE) for the full text.

This license is chosen intentionally to remain fully compliant with Inventa's core PDF processing dependency, **PyMuPDF (MuPDF)**, which is distributed under GNU AGPLv3.
