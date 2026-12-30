# Contributing to Inventa

Thank you for considering contributing to **Inventa**!

## Development Setup

```bash
git clone https://github.com/pxg8y/Inventa.git
cd Inventa
uv sync --extra dev
```

### Rebuilding the MCP App Bundle (Optional)

Only required when modifying files under `mcp-app/`:

```bash
cd mcp-app
npm ci
npm run build
```

This writes the self-contained bundle to `src/inventa/static/mcp_app.html`.

## Quality Checks

Before opening a pull request, please ensure all checks pass locally:

```bash
uv run ruff check src tests scripts
uv run ruff format --check src tests scripts
uv run pyright
uv run bandit -r src
uv run pytest -v
```

## Important Rules for Pull Requests

1. **Never commit manufacturer PDFs or local vault data:** Keep `data/` and personal component inventories out of git. Use small synthetic PyMuPDF fixtures inside `tests/` instead.
2. **Keep the Web Studio zero-XSS:** Avoid `innerHTML` with untrusted datasheet or metadata strings; build DOM nodes explicitly via `document.createElement` / `textContent`.
3. **Preserve citation integrity:** New spec/pin/note extraction features should attach `source_document_id` and `source_page` whenever possible.
4. **License compatibility:** Contributions are licensed under `AGPL-3.0-or-later` (matching the project license and PyMuPDF).
