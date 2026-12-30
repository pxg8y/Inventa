"""Integration tests for PyMuPDF datasheet parser, renderer, and SQLite FTS5 repository."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pymupdf as fitz
import pytest

from inventa.config import InventaSettings
from inventa.db import build_fts5_query
from inventa.fetcher import FetchedPayload
from inventa.pdf_engine import parse_document_bytes
from inventa.service import InventaService


def _make_sample_datasheet_pdf() -> bytes:
    doc = fitz.open()
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text(
        (50, 60), "Texas Instruments TPS99100 Synchronous Buck Converter Rev 2.1", fontsize=15
    )
    p1.insert_text((50, 90), "Features", fontsize=13)
    p1.insert_text(
        (50, 112),
        "4.5V to 36V input range, 4A continuous output in QFN-16 package. RoHS compliant. I2C telemetry.",
        fontsize=10,
    )
    p1.insert_text((50, 150), "Electrical Characteristics", fontsize=13)
    p1.insert_text(
        (50, 172),
        "Quiescent current Iq = 22 uA typical at Ta = 25C. Switching frequency 500 kHz.",
        fontsize=10,
    )

    # Draw a real vector grid table on Page 2 for table & auto-pin extraction!
    p2 = doc.new_page(width=595, height=842)
    p2.insert_text((50, 50), "Pin Configuration and Functions", fontsize=13)
    cols = [50, 110, 200, 280, 520]
    rows_y = [75, 100, 125, 150, 175, 200]
    shape = p2.new_shape()
    for y in rows_y:
        shape.draw_line((cols[0], y), (cols[-1], y))
    for x in cols:
        shape.draw_line((x, rows_y[0]), (x, rows_y[-1]))
    shape.finish(color=(0, 0, 0), width=0.8)
    shape.commit()

    table_data = [
        ["Pin #", "Name", "Type", "Description"],
        ["1", "VIN", "Power", "Input supply voltage 4.5V to 36V"],
        ["2", "SW", "Output", "Switching node"],
        ["3", "GND", "GND", "Power ground"],
        ["4", "SDA", "I/O", "I2C serial data with 4.7k pull-up"],
    ]
    for r_i, row in enumerate(table_data):
        y_text = rows_y[r_i] + 16
        for c_i, cell in enumerate(row):
            p2.insert_text((cols[c_i] + 5, y_text), cell, fontsize=9)

    data = doc.tobytes()
    doc.close()
    return data


def test_fts5_query_builder_safety() -> None:
    q = build_fts5_query('ESP32-C3 (QFN-32) "thermal pad" 3.3V/5.1k AND')
    assert '"ESP32-C3"' in q
    assert '"thermal pad"' in q
    assert not q.endswith("AND")
    assert build_fts5_query("   ...   ") == ""


def test_end_to_end_pdf_ingest_search_filter_render_and_bundle(tmp_path: Path) -> None:
    svc = InventaService(InventaSettings(data_dir=tmp_path / "vault"))
    pdf_bytes = _make_sample_datasheet_pdf()

    res = svc.ingest_payload(
        payload=FetchedPayload(
            data=pdf_bytes,
            filename="TPS99100_C887766.pdf",
            mime_hint="application/pdf",
            source_url="https://example.com/tps99100.pdf",
        ),
        mpn="TPS99100RGER",
    )

    assert res["auto_extracted"]["manufacturer"] == "Texas Instruments"
    assert res["auto_extracted"]["category"] == "Buck Converter"
    assert "QFN-16" in res["auto_extracted"]["packages"]
    assert "I2C" in res["auto_extracted"]["interfaces"]
    assert res["auto_extracted"]["lcsc_id"] == "C887766"
    assert res["auto_extracted"]["tables_found"] >= 1
    assert res["auto_extracted"]["auto_pins_saved"] == 4

    doc_id = res["document"]["id"]
    cid = res["component"]["id"]

    # Upsert specs and design notes
    svc.db.upsert_specs(
        cid,
        [
            {
                "spec_key": "v_in",
                "display_name": "Input Voltage",
                "min_val": 4.5,
                "typ_val": 12,
                "max_val": 36,
                "unit": "V",
                "source_document_id": doc_id,
                "source_page": 1,
            },
            {
                "spec_key": "i_q",
                "display_name": "Quiescent Current",
                "typ_val": 22,
                "unit": "uA",
                "source_document_id": doc_id,
                "source_page": 1,
            },
        ],
    )
    svc.db.add_design_notes(
        cid,
        [
            {
                "note_type": "layout",
                "severity": "critical",
                "title": "Keep VIN loop tight",
                "content": "Place 100nF within 1mm of VIN.",
                "source_document_id": doc_id,
                "source_page": 1,
            },
        ],
    )

    # Add a second converter to test parametric filtering & comparison
    c2 = svc.db.upsert_component(
        mpn="LMR16006X",
        manufacturer="Texas Instruments",
        category="Buck Converter",
        package="SOT-23-6",
    )
    svc.db.upsert_specs(
        int(c2["id"]),
        [
            {
                "spec_key": "v_in",
                "display_name": "Input Voltage",
                "min_val": 4.0,
                "typ_val": 24,
                "max_val": 60,
                "unit": "V",
            },
            {
                "spec_key": "i_q",
                "display_name": "Quiescent Current",
                "typ_val": 0.028,
                "unit": "mA",
            },
        ],
    )

    # Parametric SI filtering (both 22 uA and 0.028 mA <= 30 uA!)
    filt = svc.db.filter_components_by_specs(
        category="Buck Converter",
        constraints=[
            {"spec_key": "v_in", "op": "covers", "value": "24V"},
            {"spec_key": "i_q", "op": "<=", "value": "30uA"},
        ],
    )
    assert filt["count"] == 2

    filt_48v = svc.db.filter_components_by_specs(
        constraints=[{"spec_key": "v_in", "op": "covers", "value": "48V"}]
    )
    assert filt_48v["count"] == 1
    assert filt_48v["components"][0]["mpn"] == "LMR16006X"

    # Full-text search inside PDF pages & tables
    hits = svc.db.search_library("Quiescent 500 kHz")
    assert len(hits["datasheet_pages"]) >= 1
    assert hits["datasheet_pages"][0]["component_mpn"] == "TPS99100RGER"

    # Read pages by section_query
    sec = svc.db.read_document_pages(doc_id, section_query="Pin Configuration")
    assert sec["start_page"] == 2
    assert "VIN" in sec["pages"][0]["tables_markdown"]

    # Render PNG with highlight & crop
    render1 = svc.render_page(
        document_id=doc_id,
        page_number=2,
        dpi=150,
        crop_box=[0.0, 0.0, 1.0, 0.5],
        highlight_terms=["VIN", "SDA"],
    )
    assert Path(render1["png_path"]).is_file()
    assert render1["highlight_hits"] >= 2
    # Second call hits cache
    render2 = svc.render_page(
        document_id=doc_id,
        page_number=2,
        dpi=150,
        crop_box=[0.0, 0.0, 1.0, 0.5],
        highlight_terms=["VIN", "SDA"],
    )
    assert render2["cached"] is True

    # Compare & Checklist & Project BOM
    cmp_res = svc.db.compare_components(["TPS99100RGER", "LMR16006X"])
    assert len(cmp_res["components"]) == 2
    assert len(cmp_res["spec_matrix"]) >= 2

    svc.db.upsert_project(name="Industrial 24V Gateway", slug="ind-gw")
    svc.db.upsert_bom_item(
        project_slug="ind-gw", component_identifier="TPS99100RGER", refdes="U1", quantity=1
    )
    jlc_csv = svc.db.export_project_bom("ind-gw", fmt="jlcpcb_csv")
    assert "TPS99100RGER,U1,QFN-16,C887766" in jlc_csv

    checklist = svc.db.compile_board_checklist(project_slug="ind-gw")
    assert len(checklist["design_rules"]) == 1

    # Export & Re-import portable .inventa.zip into a clean database
    bundle_file = tmp_path / "backup.inventa.zip"
    exp = svc.db.export_bundle(bundle_file)
    assert exp["components_exported"] == 2

    svc2 = InventaService(InventaSettings(data_dir=tmp_path / "vault_restored"))
    imp = svc2.db.import_bundle(bundle_file)
    assert imp["imported_components"] == 2
    assert svc2.db.get_library_status()["healthy"] is True

    # Test ZIP-Slip defense on tampered bundle
    evil_zip = tmp_path / "evil.inventa.zip"
    with zipfile.ZipFile(evil_zip, "w") as zf:
        zf.writestr("../escape.txt", "boom")
    with pytest.raises(ValueError, match="ZIP-Slip"):
        svc2.db.import_bundle(evil_zip)


def test_markdown_document_ingestion(tmp_path: Path) -> None:
    md = b"# Overview\nCustom mechanical bracket 6061-T6.\n\n# Dimensions\nThickness 3.0 mm."
    parsed = parse_document_bytes(md, mime_type="text/markdown", filename="bracket.md")
    assert parsed.page_count == 2
    assert len(parsed.toc) == 2
