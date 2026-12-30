"""End-to-end tests for MCP tools/resources/prompts, SSRF guard, and FastAPI REST + /mcp."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

import httpx
import pymupdf as fitz
import pytest
from mcp.types import CallToolResult

from inventa.config import InventaSettings
from inventa.fetcher import validate_url_ssrf
from inventa.mcp_server import create_mcp_server
from inventa.service import InventaService
from inventa.web_server import create_web_app


def _tiny_pdf_bytes() -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text(
        (48, 72), "Sensirion SHT45 Digital Sensor Datasheet I2C DFN-4 RoHS", fontsize=12
    )
    out = doc.tobytes()
    doc.close()
    return out


def test_ssrf_protection_blocks_loopback_and_private_ips() -> None:
    with pytest.raises(ValueError, match="Unsupported URL scheme"):
        validate_url_ssrf("file:///C:/Windows/win.ini")

    with pytest.raises(ValueError, match="SSRF protection blocked"):
        validate_url_ssrf("http://127.0.0.1:4860/api/v1/health", allow_private=False)

    with pytest.raises(ValueError, match="SSRF protection blocked"):
        validate_url_ssrf("http://169.254.169.254/latest/meta-data/", allow_private=False)

    assert (
        validate_url_ssrf("http://127.0.0.1:4860/test.pdf", allow_private=True)
        == "http://127.0.0.1:4860/test.pdf"
    )


def _unwrap_sc(res: Any) -> dict[str, Any]:
    if isinstance(res, CallToolResult):
        assert res.isError is not True
        assert res.structuredContent is not None
        return res.structuredContent
    if isinstance(res, tuple) and len(res) == 2 and isinstance(res[1], dict):
        return res[1]
    raise AssertionError(f"Unexpected call_tool result: {type(res)}")


async def test_mcp_server_tools_resources_and_prompts(tmp_path: Path) -> None:
    svc = InventaService(InventaSettings(data_dir=tmp_path / "mcp_vault"))
    mcp = create_mcp_server(svc)

    tools = await mcp.list_tools()
    tool_names = {t.name for t in tools}
    assert "ingest_datasheet" in tool_names
    assert "get_component_dossier" in tool_names
    assert "filter_components_by_specs" in tool_names
    assert "render_datasheet_page" in tool_names
    assert "open_inventa_explorer" in tool_names

    # Verify Antigravity MCP App UI metadata on open_inventa_explorer
    explorer_tool = next(t for t in tools if t.name == "open_inventa_explorer")
    assert explorer_tool.meta is not None
    assert explorer_tool.meta["ui"]["resourceUri"] == "ui://inventa/app.html"

    # Call ingest_datasheet via Base64
    pdf_b64 = base64.b64encode(_tiny_pdf_bytes()).decode("ascii")
    ingest_res = _unwrap_sc(
        await mcp.call_tool(
            "ingest_datasheet",
            {
                "content_base64": pdf_b64,
                "filename": "SHT45_C2999999.pdf",
                "mpn": "SHT45-AD1B",
                "category": "Environmental Sensor",
            },
        )
    )
    assert ingest_res["selected_component"]["mpn"] == "SHT45-AD1B"
    doc_id = ingest_res["document"]["id"]

    # Upsert specs, pins, notes via MCP tools
    await mcp.call_tool(
        "upsert_component_specs",
        {
            "component_identifier": "SHT45-AD1B",
            "specs": [
                {
                    "spec_key": "v_dd",
                    "display_name": "Supply Voltage",
                    "min_val": 1.08,
                    "typ_val": 3.3,
                    "max_val": 3.6,
                    "unit": "V",
                    "source_document_id": doc_id,
                    "source_page": 1,
                }
            ],
        },
    )
    await mcp.call_tool(
        "upsert_component_pins",
        {
            "component_identifier": "SHT45-AD1B",
            "pins": [
                {
                    "pin_number": "1",
                    "pin_name": "SDA",
                    "electrical_type": "bidirectional",
                    "required_external": "4.7k pull-up",
                }
            ],
        },
    )
    await mcp.call_tool(
        "add_design_notes",
        {
            "component_identifier": "SHT45-AD1B",
            "notes": [
                {
                    "note_type": "thermal",
                    "severity": "critical",
                    "title": "Isolate thermally",
                    "content": "Add slot.",
                }
            ],
        },
    )

    # Read pages, outline, render PNG, checklist, status
    outline_res = _unwrap_sc(
        await mcp.call_tool("get_datasheet_outline", {"component_identifier": "SHT45-AD1B"})
    )
    assert outline_res["page_count"] == 1

    pages_res = _unwrap_sc(
        await mcp.call_tool(
            "read_datasheet_pages",
            {"component_identifier": "SHT45-AD1B", "start_page": 1, "end_page": 1},
        )
    )
    assert "Sensirion" in pages_res["pages"][0]["text_content"]

    render_res = _unwrap_sc(
        await mcp.call_tool(
            "render_datasheet_page",
            {"component_identifier": "SHT45-AD1B", "page_number": 1},
        )
    )
    assert Path(render_res["png_path"]).is_file()

    preview_res = _unwrap_sc(
        await mcp.call_tool(
            "app_render_page_preview",
            {"document_id": doc_id, "page_number": 1},
        )
    )
    assert preview_res["data_url"].startswith("data:image/png;base64,")

    # Exercise remaining MCP tools: status, list, dossier, search, filter, compare, checklist, project, bundle, delete
    st_res = _unwrap_sc(await mcp.call_tool("library_status", {}))
    assert st_res["healthy"] is True

    list_res = _unwrap_sc(
        await mcp.call_tool("list_components", {"category": "Environmental Sensor"})
    )
    assert list_res["total"] == 1

    dos_res = _unwrap_sc(await mcp.call_tool("get_component_dossier", {"identifier": "SHT45-AD1B"}))
    assert dos_res["selected_component"]["mpn"] == "SHT45-AD1B"

    srch_res = _unwrap_sc(await mcp.call_tool("search_library", {"query": "Sensirion"}))
    assert len(srch_res["datasheet_pages"]) >= 1

    flt_res = _unwrap_sc(
        await mcp.call_tool(
            "filter_components_by_specs",
            {"constraints": [{"spec_key": "v_dd", "op": "covers", "value": "3.3V"}]},
        )
    )
    assert flt_res["count"] == 1

    await mcp.call_tool(
        "upsert_component",
        {"mpn": "SHT40-AD1B", "manufacturer": "Sensirion", "category": "Environmental Sensor"},
    )
    cmp_res = _unwrap_sc(
        await mcp.call_tool("compare_components", {"identifiers": ["SHT45-AD1B", "SHT40-AD1B"]})
    )
    assert len(cmp_res["components"]) == 2

    await mcp.call_tool(
        "manage_project_bom",
        {"action": "upsert_project", "project_name": "Sensor Test", "project_slug": "sensor-test"},
    )
    await mcp.call_tool(
        "manage_project_bom",
        {
            "action": "add_item",
            "project_slug": "sensor-test",
            "component_identifier": "SHT45-AD1B",
            "refdes": "U1",
        },
    )
    bom_res = _unwrap_sc(
        await mcp.call_tool(
            "manage_project_bom",
            {"action": "export_bom", "project_slug": "sensor-test", "export_format": "jlcpcb_csv"},
        )
    )
    assert "SHT45-AD1B" in bom_res["bom"]

    chk_res = _unwrap_sc(
        await mcp.call_tool("compile_board_design_checklist", {"project_slug": "sensor-test"})
    )
    assert len(chk_res["design_rules"]) == 1

    exp_zip = tmp_path / "mcp_export.inventa.zip"
    exp_res = _unwrap_sc(
        await mcp.call_tool(
            "export_import_library_bundle", {"action": "export", "bundle_path": str(exp_zip)}
        )
    )
    assert exp_res["components_exported"] == 2

    del_res = _unwrap_sc(
        await mcp.call_tool(
            "delete_library_item", {"item_type": "component", "identifier": "SHT40-AD1B"}
        )
    )
    assert del_res["deleted"] == 1

    exp_state = _unwrap_sc(
        await mcp.call_tool("open_inventa_explorer", {"selected_mpn": "SHT45-AD1B"})
    )
    assert exp_state["selected_component"]["mpn"] == "SHT45-AD1B"

    # Read MCP App HTML resource
    resources = await mcp.list_resources()
    assert any(str(r.uri) == "ui://inventa/app.html" for r in resources)
    app_contents = await mcp.read_resource("ui://inventa/app.html")
    assert len(list(app_contents)) >= 1

    prompts = await mcp.list_prompts()
    assert len(prompts) >= 2


async def test_fastapi_rest_auth_and_streamable_http_mcp(tmp_path: Path) -> None:
    settings = InventaSettings(
        data_dir=tmp_path / "web_vault",
        api_token="super-secret-inventa-token",
    )
    svc = InventaService(settings)
    app = create_web_app(svc)

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://127.0.0.1:4860"
        ) as client:
            # Public healthcheck & index UI allowed without token
            r_health = await client.get("/api/v1/health")
            assert r_health.status_code == 200
            assert r_health.json()["auth_required"] is True

            r_index = await client.get("/")
            assert r_index.status_code == 200
            assert "Inventa" in r_index.text

            # Protected endpoints reject unauthenticated calls with 401
            r_unauth = await client.get("/api/v1/status")
            assert r_unauth.status_code == 401

            r_mcp_unauth = await client.post(
                "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"}
            )
            assert r_mcp_unauth.status_code == 401

            headers = {"Authorization": "Bearer super-secret-inventa-token"}
            r_status = await client.get("/api/v1/status", headers=headers)
            assert r_status.status_code == 200
            assert r_status.json()["healthy"] is True

            # Multipart PDF upload
            files = {"file": ("LM1117.pdf", _tiny_pdf_bytes(), "application/pdf")}
            data = {
                "mpn": "LM1117IMP-3.3",
                "manufacturer": "Texas Instruments",
                "category": "LDO Regulator",
            }
            r_up = await client.post(
                "/api/v1/ingest/upload", files=files, data=data, headers=headers
            )
            assert r_up.status_code == 200
            doc_id = r_up.json()["document"]["id"]

            # Render PNG & raw download over REST
            r_png = await client.get(
                f"/api/v1/documents/{doc_id}/render/1.png?highlight=Sensirion", headers=headers
            )
            assert r_png.status_code == 200
            assert r_png.headers["content-type"] == "image/png"

            r_raw = await client.get(f"/api/v1/documents/{doc_id}/raw", headers=headers)
            assert r_raw.status_code == 200
            assert r_raw.content.startswith(b"%PDF-")

            # Streamable HTTP MCP initialize handshake on /mcp
            mcp_headers = {
                **headers,
                "Accept": "application/json, text/event-stream",
                "Content-Type": "application/json",
            }
            init_payload = {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "pytest", "version": "1.0.0"},
                },
            }
            r_mcp = await client.post("/mcp", headers=mcp_headers, json=init_payload)
            assert r_mcp.status_code == 200
            assert "inventa" in r_mcp.text
