#!/usr/bin/env bash
# Installs or updates the Inventa Antigravity Plugin globally in
# ~/.gemini/config/plugins/inventa so Antigravity can access the Inventa MCP
# server across ALL workspaces on macOS and Linux.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
SOURCE_PLUGIN="${REPO_ROOT}/.agents/plugins/inventa"
TARGET_PLUGIN="${HOME}/.gemini/config/plugins/inventa"
DATA_PATH="${REPO_ROOT}/data"

echo "Installing Inventa plugin globally to: ${TARGET_PLUGIN}"
mkdir -p "${TARGET_PLUGIN}"
cp -R "${SOURCE_PLUGIN}/." "${TARGET_PLUGIN}/"

if [[ -x "${REPO_ROOT}/.venv/bin/inventa" ]]; then
  cat > "${TARGET_PLUGIN}/mcp_config.json" <<EOF
{
  "mcpServers": {
    "inventa": {
      "command": "${REPO_ROOT}/.venv/bin/inventa",
      "args": [
        "--data-dir",
        "${DATA_PATH}",
        "serve",
        "--transport",
        "stdio"
      ]
    }
  }
}
EOF
elif command -v uv >/dev/null 2>&1; then
  UV_BIN="$(command -v uv)"
  cat > "${TARGET_PLUGIN}/mcp_config.json" <<EOF
{
  "mcpServers": {
    "inventa": {
      "command": "${UV_BIN}",
      "args": [
        "run",
        "--directory",
        "${REPO_ROOT}",
        "inventa",
        "--data-dir",
        "${DATA_PATH}",
        "serve",
        "--transport",
        "stdio"
      ]
    }
  }
}
EOF
else
  echo "Error: Neither ${REPO_ROOT}/.venv/bin/inventa nor 'uv' was found." >&2
  echo "Run 'uv sync' or 'python3 -m venv .venv && .venv/bin/pip install -e .' first." >&2
  exit 1
fi

echo "Inventa global plugin installed successfully! Active across all Antigravity workspaces."
