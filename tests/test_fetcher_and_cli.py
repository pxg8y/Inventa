"""Tests for HTTP datasheet fetcher, CLI commands, and remaining REST API endpoints."""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import httpx
import pymupdf as fitz
import pytest

from inventa.cli import main as cli_main
from inventa.config import InventaSettings
from inventa.fetcher import download_datasheet_url, load_local_or_base64_payload
from inventa.service import InventaService
from inventa.web_server import create_web_app


def _sample_pdf() -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text(
        (48, 72), "Microchip MCP1700 Low Quiescent Current LDO SOT-23 RoHS", fontsize=12
    )
    raw = doc.tobytes()
    doc.close()
    return raw


class _DatasheetHTTPHandler(BaseHTTPRequestHandler):
    pdf_payload = _sample_pdf()

    def log_message(self, format: str, *args: object) -> None:
        return

    def do_GET(self) -> None:
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/file")
            self.end_headers()
            return
        if self.path == "/file":
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Disposition", 'inline; filename="MCP1700_C39051.pdf"')
            self.send_header("Content-Length", str(len(self.pdf_payload)))
            self.end_headers()
            self.wfile.write(self.pdf_payload)
            return
        self.send_response(404)
        self.end_headers()


async def test_download_datasheet_redirect_and_limits(tmp_path: Path) -> None:
    server = HTTPServer(("127.0.0.1", 0), _DatasheetHTTPHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        # Must fail when allow_private=False (SSRF guard)
        with pytest.raises(ValueError, match="SSRF protection blocked"):
            await download_datasheet_url(f"http://127.0.0.1:{port}/redirect", allow_private=False)

        # Succeeds across 302 redirect when allow_private=True
        fetched = await download_datasheet_url(
            f"http://127.0.0.1:{port}/redirect", allow_private=True
        )
        assert fetched.filename == "MCP1700_C39051.pdf"
        assert fetched.data.startswith(b"%PDF-")

        # Byte limit check
        with pytest.raises(ValueError, match="exceeds limit"):
            await download_datasheet_url(
                f"http://127.0.0.1:{port}/file", max_bytes=64, allow_private=True
            )

        # HTTP 404 check
        with pytest.raises(ValueError, match="HTTP 404"):
            await download_datasheet_url(f"http://127.0.0.1:{port}/missing", allow_private=True)
    finally:
        server.shutdown()
        server.server_close()

    # Local file loader test
    local_pdf = tmp_path / "local_part.pdf"
    local_pdf.write_bytes(_sample_pdf())
    loaded = load_local_or_base64_payload(file_path=str(local_pdf))
    assert loaded.filename == "local_part.pdf"
    assert loaded.data.startswith(b"%PDF-")


def test_cli_status_and_local_ingest(tmp_path: Path) -> None:
    vault_dir = tmp_path / "cli_vault"
    pdf_file = tmp_path / "MCP1700-3302E_C39051.pdf"
    pdf_file.write_bytes(_sample_pdf())

    rc_ingest = cli_main(
        [
            "--data-dir",
            str(vault_dir),
            "ingest",
            str(pdf_file),
            "--mpn",
            "MCP1700-3302E/TT",
            "--category",
            "LDO Regulator",
        ]
    )
    assert rc_ingest == 0

    rc_status = cli_main(["--data-dir", str(vault_dir), "status"])
    assert rc_status == 0


async def test_remaining_rest_endpoints(tmp_path: Path) -> None:
    svc = InventaService(InventaSettings(data_dir=tmp_path / "rest_vault"))
    app = create_web_app(svc)

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://127.0.0.1:4860"
        ) as client:
            # Assets
            r_css = await client.get("/assets/styles.css")
            assert r_css.status_code == 200
            r_js = await client.get("/assets/app.js")
            assert r_js.status_code == 200

            # Upsert two components, specs, pins, notes
            c1 = await client.post(
                "/api/v1/components",
                json={
                    "mpn": "TLV75533PDBVR",
                    "manufacturer": "Texas Instruments",
                    "category": "LDO Regulator",
                    "package": "SOT-23-5",
                    "lcsc_id": "C141414",
                },
            )
            assert c1.status_code == 200
            c2 = await client.post(
                "/api/v1/components",
                json={
                    "mpn": "XC6206P332MR",
                    "manufacturer": "Torex",
                    "category": "LDO Regulator",
                    "package": "SOT-23",
                    "lcsc_id": "C5446",
                },
            )
            assert c2.status_code == 200

            await client.post(
                "/api/v1/components/TLV75533PDBVR/specs",
                json={
                    "specs": [
                        {
                            "spec_key": "i_q",
                            "display_name": "Quiescent Current",
                            "typ_val": 25,
                            "unit": "uA",
                        }
                    ]
                },
            )
            await client.post(
                "/api/v1/components/XC6206P332MR/specs",
                json={
                    "specs": [
                        {
                            "spec_key": "i_q",
                            "display_name": "Quiescent Current",
                            "typ_val": 1.0,
                            "unit": "uA",
                        }
                    ]
                },
            )
            await client.post(
                "/api/v1/components/TLV75533PDBVR/pins",
                json={
                    "pins": [
                        {
                            "pin_number": "1",
                            "pin_name": "IN",
                            "electrical_type": "power_in",
                            "required_external": "1uF cap",
                        }
                    ]
                },
            )
            await client.post(
                "/api/v1/components/TLV75533PDBVR/notes",
                json={
                    "notes": [
                        {
                            "note_type": "decoupling",
                            "severity": "important",
                            "title": "1uF output cap",
                            "content": "Use X5R/X7R.",
                        }
                    ]
                },
            )

            # List, Get, Search, Filter, Compare, Checklist, Projects, Delete
            assert (await client.get("/api/v1/components?category=LDO+Regulator")).json()[
                "total"
            ] == 2
            assert (await client.get("/api/v1/components/TLV75533PDBVR")).status_code == 200
            assert (await client.get("/api/v1/search?q=TLV75533")).status_code == 200

            r_flt = await client.post(
                "/api/v1/filter",
                json={"constraints": [{"spec_key": "i_q", "op": "<=", "value": "5uA"}]},
            )
            assert r_flt.status_code == 200
            assert r_flt.json()["count"] == 1

            r_cmp = await client.post(
                "/api/v1/compare",
                json={"identifiers": ["TLV75533PDBVR", "XC6206P332MR"]},
            )
            assert r_cmp.status_code == 200
            assert len(r_cmp.json()["spec_matrix"]) == 1

            await client.post(
                "/api/v1/projects", json={"name": "Low Power Sensor", "slug": "lp-sensor"}
            )
            await client.post(
                "/api/v1/projects/lp-sensor/items",
                json={"component_identifier": "TLV75533PDBVR", "refdes": "U1", "quantity": 1},
            )
            assert (await client.get("/api/v1/projects")).status_code == 200
            assert (await client.get("/api/v1/projects/lp-sensor")).status_code == 200
            assert (
                "TLV75533PDBVR"
                in (await client.get("/api/v1/projects/lp-sensor/export?fmt=jlcpcb_csv")).text
            )

            r_chk = await client.post("/api/v1/checklist", json={"project_slug": "lp-sensor"})
            assert r_chk.status_code == 200
            assert len(r_chk.json()["design_rules"]) == 1

            r_del = await client.delete("/api/v1/items/component/XC6206P332MR")
            assert r_del.status_code == 200
            assert r_del.json()["deleted"] == 1
