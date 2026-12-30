"""Command-line interface for Inventa MCP & Web Studio Server."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

import uvicorn

from inventa.config import InventaSettings
from inventa.mcp_server import create_mcp_server
from inventa.service import InventaService
from inventa.web_server import create_web_app


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="inventa",
        description="Inventa — Autonomous MCP Component Specification & Datasheet Intelligence Server",
    )
    parser.add_argument(
        "--data-dir",
        default=None,
        help="Path to persistent Inventa data directory (overrides INVENTA_DATA_DIR).",
    )
    sub = parser.add_subparsers(dest="command")

    serve_p = sub.add_parser(
        "serve",
        help="Start Inventa as a stdio MCP server or unified Streamable HTTP MCP + Web Studio server.",
    )
    serve_p.add_argument(
        "--transport",
        choices=["stdio", "http"],
        default="stdio",
        help="MCP transport mode: 'stdio' (default for local MCP clients) or 'http' (FastAPI Web UI + /mcp Streamable HTTP).",
    )
    serve_p.add_argument(
        "--host", default=None, help="Bind host for HTTP mode (default 127.0.0.1)."
    )
    serve_p.add_argument(
        "--port", type=int, default=None, help="Bind port for HTTP mode (default 4860)."
    )

    status_p = sub.add_parser("status", help="Print library health and storage consistency JSON.")
    status_p.add_argument("--pretty", action="store_true", default=True)

    ingest_p = sub.add_parser("ingest", help="Ingest a datasheet from a URL or local file path.")
    ingest_p.add_argument("source", help="HTTP/HTTPS URL or local PDF/Markdown file path.")
    ingest_p.add_argument("--mpn", default="", help="Manufacturer Part Number.")
    ingest_p.add_argument("--manufacturer", default="", help="Manufacturer name.")
    ingest_p.add_argument("--category", default="", help="Component category.")
    ingest_p.add_argument("--package", default="", help="Package / footprint code.")
    ingest_p.add_argument("--lcsc", default="", help="LCSC part ID (e.g. C2843785).")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    cmd = args.command or "serve"

    settings = InventaSettings.from_env(
        data_dir=args.data_dir,
        host=getattr(args, "host", None),
        port=getattr(args, "port", None),
    )
    service = InventaService(settings)

    if cmd == "status":
        print(json.dumps(service.db.get_library_status(), indent=2))
        return 0

    if cmd == "ingest":
        src = str(args.source).strip()
        is_url = src.lower().startswith(("http://", "https://"))
        result = asyncio.run(
            service.ingest_datasheet(
                source_url=src if is_url else "",
                file_path="" if is_url else str(Path(src).resolve()),
                mpn=args.mpn,
                manufacturer=args.manufacturer,
                category=args.category,
                package=args.package,
                lcsc_id=args.lcsc,
            )
        )
        print(
            json.dumps(
                {
                    "component": result["component"]["mpn"] if result["component"] else None,
                    "document_id": result["document"]["id"],
                    "pages": result["document"]["page_count"],
                    "auto_extracted": result["auto_extracted"],
                },
                indent=2,
            )
        )
        return 0

    transport = getattr(args, "transport", "stdio")
    if transport == "stdio":
        mcp = create_mcp_server(service)
        mcp.run(transport="stdio")
        return 0

    app = create_web_app(service)
    uvicorn.run(
        app,
        host=settings.host,
        port=settings.port,
        log_level="info",
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
