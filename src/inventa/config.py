"""Configuration management for Inventa MCP & Web Server."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _default_data_dir() -> Path:
    env_dir = os.environ.get("INVENTA_DATA_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    repo_root = Path(__file__).resolve().parents[2]
    if (repo_root / "pyproject.toml").is_file():
        return (repo_root / "data").resolve()
    return (Path.home() / ".inventa" / "data").resolve()


def _parse_bool(raw: str | None, default: bool = False) -> bool:
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _parse_origins(raw: str | None, host: str, port: int) -> list[str]:
    if raw and raw.strip():
        return [item.strip() for item in raw.split(",") if item.strip()]
    defaults = {
        f"http://127.0.0.1:{port}",
        f"http://localhost:{port}",
        f"http://{host}:{port}",
    }
    return sorted(defaults)


@dataclass(slots=True)
class InventaSettings:
    """Runtime settings for Inventa."""

    data_dir: Path = field(default_factory=_default_data_dir)
    host: str = "127.0.0.1"
    port: int = 4860
    api_token: str = ""
    cors_origins: list[str] = field(default_factory=list)
    allow_private_urls: bool = False
    max_pdf_bytes: int = 100 * 1024 * 1024
    mcp_app_html_path: Path | None = None

    def __post_init__(self) -> None:
        self.data_dir = Path(self.data_dir).expanduser().resolve()
        if not self.cors_origins:
            self.cors_origins = _parse_origins(None, self.host, self.port)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "inventa.db"

    @property
    def blobs_dir(self) -> Path:
        return self.data_dir / "blobs"

    @property
    def renders_dir(self) -> Path:
        return self.data_dir / "renders"

    @property
    def exports_dir(self) -> Path:
        return self.data_dir / "exports"

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.blobs_dir.mkdir(parents=True, exist_ok=True)
        self.renders_dir.mkdir(parents=True, exist_ok=True)
        self.exports_dir.mkdir(parents=True, exist_ok=True)

    @classmethod
    def from_env(
        cls,
        *,
        data_dir: str | Path | None = None,
        host: str | None = None,
        port: int | None = None,
    ) -> InventaSettings:
        resolved_host = host or os.environ.get("INVENTA_HOST", "127.0.0.1").strip() or "127.0.0.1"
        raw_port = os.environ.get("INVENTA_PORT", "4860").strip()
        resolved_port = port if port is not None else int(raw_port or "4860")
        resolved_data = Path(data_dir).expanduser().resolve() if data_dir else _default_data_dir()
        max_mb = int(os.environ.get("INVENTA_MAX_PDF_MB", "100").strip() or "100")
        app_html_raw = os.environ.get("INVENTA_MCP_APP_HTML", "").strip()
        app_html = Path(app_html_raw).expanduser().resolve() if app_html_raw else None

        return cls(
            data_dir=resolved_data,
            host=resolved_host,
            port=resolved_port,
            api_token=os.environ.get("INVENTA_API_TOKEN", "").strip(),
            cors_origins=_parse_origins(
                os.environ.get("INVENTA_CORS_ORIGINS"),
                resolved_host,
                resolved_port,
            ),
            allow_private_urls=_parse_bool(
                os.environ.get("INVENTA_ALLOW_PRIVATE_URLS"),
                default=False,
            ),
            max_pdf_bytes=max(1, max_mb) * 1024 * 1024,
            mcp_app_html_path=app_html,
        )
