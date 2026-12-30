"""Model Context Protocol (MCP) server definition for Inventa."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult, ImageContent, TextContent, ToolAnnotations

from inventa.config import InventaSettings
from inventa.service import InventaService

APP_URI = "ui://inventa/app.html"

INLINE_UI: dict[str, Any] = {"ui": {"resourceUri": APP_URI}}
PANE_UI: dict[str, Any] = {
    "ui": {"resourceUri": APP_URI},
    "com.google.antigravity/ui": {
        "entrypoints": [
            {"type": "aux_pane", "title": "Inventa Library"},
            {"type": "global", "title": "Inventa Library"},
        ]
    },
}
APP_ONLY: dict[str, Any] = {"ui": {"visibility": ["app"]}}

SERVER_INSTRUCTIONS = """
Inventa is the persistent Component Specification & Datasheet Intelligence Library.
Workflow best practices:
1. Before searching the web for a component's pinout, voltage ratings, strapping pins, or layout rules, check Inventa via `search_library` or `get_component_dossier`.
2. Whenever you discover or use a new hardware component datasheet (URL or local PDF), persist it in Inventa with `ingest_datasheet`.
3. After ingesting a datasheet, inspect its structure via `get_datasheet_outline`, read key sections with `read_datasheet_pages` (and visually inspect diagrams/footprints via `render_datasheet_page`), then persist verified structured data with `upsert_component_specs`, `upsert_component_pins`, and `add_design_notes` — always setting `source_document_id` and `source_page` citations.
4. Before finalizing a schematic or PCB BOM, run `compile_board_design_checklist` to verify all strapping pins, pull-ups/pull-downs, decoupling rules, and errata.
5. Automated PDF text, table, and pinout extraction may omit footnotes or misread symbols — always visually verify critical pinouts, footprints, and absolute maximum ratings on the rendered datasheet page (`render_datasheet_page`) against the original manufacturer document before engineering sign-off.
""".strip()


def _ok_result(summary_text: str, data: dict[str, Any]) -> CallToolResult:
    return CallToolResult(
        content=[TextContent(type="text", text=summary_text)],
        structuredContent=data,
        isError=False,
    )


def _err_result(message: str) -> CallToolResult:
    return CallToolResult(
        content=[TextContent(type="text", text=f"Error: {message}")],
        structuredContent={"error": message},
        isError=True,
    )


def _load_mcp_app_html(settings: InventaSettings) -> str:
    if settings.mcp_app_html_path and settings.mcp_app_html_path.is_file():
        return settings.mcp_app_html_path.read_text(encoding="utf-8")
    bundled = Path(__file__).resolve().parent / "static" / "mcp_app.html"
    if bundled.is_file():
        return bundled.read_text(encoding="utf-8")
    return (
        "<!doctype html><html><head><meta charset='utf-8'><title>Inventa</title></head>"
        "<body><p>Inventa MCP App bundle not built yet.</p></body></html>"
    )


def _format_dossier_markdown(dos: dict[str, Any]) -> str:
    lines = [
        f"# {dos['mpn']} — {dos['manufacturer'] or 'Unknown Manufacturer'}",
        f"- **Slug:** `{dos['slug']}` | **Category:** {dos['category']} | **Package:** {dos['package'] or '—'} | **LCSC:** {dos['lcsc_id'] or '—'} | **Lifecycle:** {dos['lifecycle_status']}",
    ]
    if dos.get("kicad_symbol") or dos.get("kicad_footprint"):
        lines.append(
            f"- **KiCad:** Symbol `{dos['kicad_symbol'] or '—'}` | Footprint `{dos['kicad_footprint'] or '—'}`"
        )
    if dos.get("summary"):
        lines.append(f"- **Summary:** {dos['summary']}")

    docs = dos.get("documents", [])
    lines.append(f"\n## Attached Documents ({len(docs)})")
    for d in docs:
        rev = f" (Rev {d['revision']})" if d.get("revision") else ""
        lines.append(
            f"- **[Doc #{d['id']}]** `{d['doc_type']}` — {d['title']}{rev} "
            f"({d['page_count']} pages, SHA-256 `{d['sha256'][:12]}…`)"
        )

    specs = dos.get("specs", [])
    lines.append(f"\n## Parametric Specifications ({len(specs)})")
    for s in specs[:40]:
        vals = []
        if s["min_val"] is not None:
            vals.append(f"min {s['min_val']:g}")
        if s["typ_val"] is not None:
            vals.append(f"typ {s['typ_val']:g}")
        if s["max_val"] is not None:
            vals.append(f"max {s['max_val']:g}")
        if not vals and s["text_val"]:
            vals.append(s["text_val"])
        val_str = ", ".join(vals) + (f" {s['unit']}" if s["unit"] else "")
        cite = f" (p.{s['source_page']})" if s.get("source_page") else ""
        cond = f" [{s['conditions']}]" if s.get("conditions") else ""
        lines.append(
            f"- **{s['display_name']}** (`{s['spec_key']}`): {val_str.strip()}{cond}{cite}"
        )

    pins = dos.get("pins", [])
    lines.append(f"\n## Pinout ({len(pins)} pins)")
    for p in pins[:48]:
        ext = f" — **Req:** {p['required_external']}" if p.get("required_external") else ""
        alt = (
            f" (Alt: {', '.join(p['alternate_functions'])})" if p.get("alternate_functions") else ""
        )
        lines.append(
            f"- **Pin {p['pin_number']} `{p['pin_name']}`** [{p['electrical_type']}]{alt}: "
            f"{p['description']}{ext}"
        )

    notes = dos.get("design_notes", [])
    lines.append(f"\n## Design Notes & Checklists ({len(notes)})")
    for n in notes:
        cite = f" (p.{n['source_page']})" if n.get("source_page") else ""
        lines.append(
            f"- **[{n['severity'].upper()} / {n['note_type']}] {n['title']}**{cite}: {n['content']}"
        )
    return "\n".join(lines)


def create_mcp_server(service: InventaService | None = None) -> FastMCP:
    """Instantiate the FastMCP server with all Inventa tools, resources, and prompts."""
    svc = service or InventaService()
    mcp = FastMCP(
        name="inventa",
        instructions=SERVER_INSTRUCTIONS,
        host=svc.settings.host,
        port=svc.settings.port,
        streamable_http_path="/mcp",
        max_request_body_size=120 * 1024 * 1024,
    )

    # ------------------------------------------------------------------
    # Resources (including MCP App UI resource ui://inventa/app.html)
    # ------------------------------------------------------------------
    @mcp.resource(
        APP_URI,
        name="Inventa Component & Datasheet Explorer",
        description="Interactive UI for browsing component specifications, pinouts, and datasheets.",
        mime_type="text/html;profile=mcp-app",
        meta={"ui": {"prefersBorder": False}},
    )
    def inventa_mcp_app_html() -> str:
        return _load_mcp_app_html(svc.settings)

    @mcp.resource(
        "inventa://catalog/summary",
        name="Inventa Catalog Summary",
        description="JSON overview of library counts, categories, and database health.",
        mime_type="application/json",
    )
    def resource_catalog_summary() -> str:
        return json.dumps(svc.db.get_library_status(), indent=2)

    @mcp.resource(
        "inventa://component/{slug}",
        name="Component Engineering Dossier",
        description="Complete Markdown specification dossier for a component by slug or MPN.",
        mime_type="text/markdown",
    )
    def resource_component_dossier(slug: str) -> str:
        dos = svc.db.get_component_dossier(slug)
        if dos is None:
            return f"# Not Found\nComponent `{slug}` is not in Inventa."
        return _format_dossier_markdown(dos)

    @mcp.resource(
        "inventa://document/{document_id}/outline",
        name="Datasheet Section Outline",
        description="Table of contents and per-page table/image index of a stored datasheet.",
        mime_type="application/json",
    )
    def resource_document_outline(document_id: str) -> str:
        doc = svc.db.get_document(int(document_id))
        if doc is None:
            return json.dumps({"error": f"Document {document_id} not found."})
        return json.dumps(doc, indent=2)

    # ------------------------------------------------------------------
    # Prompts
    # ------------------------------------------------------------------
    @mcp.prompt(
        name="extract_full_component_spec",
        description="Step-by-step workflow to ingest a datasheet and persist verified specs, pinouts, and design rules.",
    )
    def prompt_extract_full_component_spec(source: str, mpn: str = "") -> str:
        return (
            f"Ingest and fully index the component datasheet from `{source}` "
            f"{f'for MPN `{mpn}` ' if mpn else ''}into Inventa:\n"
            "1. Call `ingest_datasheet` with the URL or file path.\n"
            "2. Inspect the returned TOC / `get_datasheet_outline` to locate: "
            "(a) Features & Ordering/Packages, (b) Pin Configuration & Functions, "
            "(c) Absolute Maximum Ratings & Recommended Operating Conditions, "
            "(d) Electrical Characteristics, and (e) Typical Application / PCB Layout / Strapping Pins.\n"
            "3. Read those specific page ranges via `read_datasheet_pages` (and call `render_datasheet_page` "
            "on critical pinout or application schematic pages to verify graphical details).\n"
            "4. Persist complete structured specifications via `upsert_component_specs`, full pinout via "
            "`upsert_component_pins`, and critical schematic/layout/errata rules via `add_design_notes` — "
            "recording exact `source_document_id` and `source_page` citations on every entry."
        )

    @mcp.prompt(
        name="audit_project_hardware_design",
        description="Verify all components in a project or BOM against their datasheets and design checklists.",
    )
    def prompt_audit_project_hardware_design(target: str) -> str:
        return (
            f"Run a full datasheet compliance review for `{target}` using Inventa:\n"
            "1. Call `compile_board_design_checklist` for the project slug or list of MPNs.\n"
            "2. For any component flagged under `coverage_gaps`, ingest or read its datasheet pages "
            "and backfill missing specs, pin requirements, and strapping/decoupling notes.\n"
            "3. Present a structured verification table covering power rails, strapping pins, "
            "pull-ups/pull-downs, local decoupling capacitors, thermal layout rules, and errata."
        )

    # ------------------------------------------------------------------
    # Model & UI Tools
    # ------------------------------------------------------------------
    @mcp.tool(
        title="Inventa Library Status & Health",
        annotations=ToolAnnotations(readOnlyHint=True, idempotentHint=True),
    )
    def library_status() -> CallToolResult:
        """Inspect Inventa database health, component/document/page/spec counts, categories, and CAS vault integrity."""
        try:
            status = svc.db.get_library_status()
            c = status["counts"]
            text = (
                f"Inventa Library ({'HEALTHY' if status['healthy'] else 'DEGRADED'}): "
                f"{c['components']} components, {c['documents']} documents ({c['indexed_pages']} indexed pages), "
                f"{c['specs']} parametric specs, {c['pins']} pins, {c['design_notes']} design notes, "
                f"{c['projects']} projects."
            )
            return _ok_result(text, status)
        except Exception as exc:
            return _err_result(str(exc))

    @mcp.tool(
        name="open_inventa_explorer",
        title="Open Inventa Component Library",
        annotations=ToolAnnotations(readOnlyHint=True, idempotentHint=True),
        meta=PANE_UI,
    )
    def open_inventa_explorer(
        query: str = "",
        category: str = "",
        selected_mpn: str = "",
    ) -> CallToolResult:
        """Open or update the interactive Inventa Component & Datasheet Explorer in the Antigravity Side Pane."""
        try:
            state = _build_explorer_payload(
                svc, query=query, category=category, selected_mpn=selected_mpn
            )
            sel = state.get("selected_component")
            msg = (
                f"Opened Inventa Explorer focused on {sel['mpn']}."
                if sel
                else f"Opened Inventa Explorer ({state['catalog']['total']} components)."
            )
            return _ok_result(msg, state)
        except Exception as exc:
            return _err_result(str(exc))

    @mcp.tool(
        title="Ingest Datasheet (URL, Local File, or Base64)",
        annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True),
    )
    async def ingest_datasheet(
        source_url: str = "",
        file_path: str = "",
        content_base64: str = "",
        filename: str = "",
        mpn: str = "",
        manufacturer: str = "",
        category: str = "",
        package: str = "",
        lcsc_id: str = "",
        doc_type: str = "datasheet",
        title: str = "",
        revision: str = "",
        summary: str = "",
        tags: list[str] | None = None,
        auto_apply_pins: bool = True,
    ) -> CallToolResult:
        """Autonomously ingest, validate, deduplicate (SHA-256 CAS), parse, and FTS5-index a PDF or Markdown/text datasheet.

        Provide one of `source_url` (http/https), `file_path` (local path), or `content_base64`.
        Automatically extracts TOC sections, per-page text, Markdown tables, manufacturer/package/interface hints, and candidate pinout tables.
        """
        try:
            res = await svc.ingest_datasheet(
                source_url=source_url,
                file_path=file_path,
                content_base64=content_base64,
                filename=filename,
                mpn=mpn,
                manufacturer=manufacturer,
                category=category,
                package=package,
                lcsc_id=lcsc_id,
                doc_type=doc_type,
                title=title,
                revision=revision,
                summary=summary,
                tags=tags,
                auto_apply_pins=auto_apply_pins,
            )
            doc = res["document"]
            comp = res["component"]
            ae = res["auto_extracted"]
            toc_preview = "\n".join(
                f"  - p.{e['page']}: {e['title']}" for e in (doc.get("toc") or [])[:18]
            )
            comp_label = (
                f"{comp['mpn']} (id={comp['id']}, slug='{comp['slug']}')" if comp else "Unassigned"
            )
            summary_md = (
                f"Ingested Document #{doc['id']} '{doc['title']}' ({doc['page_count']} pages, "
                f"{doc['size_bytes']} bytes, sha256={doc['sha256'][:12]}…) -> Component: {comp_label}.\n"
                f"Auto-detected: manufacturer={ae['manufacturer'] or '—'}, category={ae['category'] or '—'}, "
                f"packages={ae['packages']}, interfaces={ae['interfaces']}, tables={ae['tables_found']}, "
                f"auto_pins_saved={ae['auto_pins_saved']}.\n"
                f"Top TOC sections:\n{toc_preview or '  (no TOC headings detected)'}"
            )
            # Keep structuredContent compact (< 1 MiB)
            compact_doc = {k: v for k, v in doc.items() if k != "auto_hints"}
            return _ok_result(
                summary_md,
                {
                    "view": "dossier" if comp else "document",
                    "selected_component": comp,
                    "document": compact_doc,
                    "auto_extracted": ae,
                },
            )
        except Exception as exc:
            return _err_result(str(exc))

    @mcp.tool(
        title="Create or Update Component Metadata",
        annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True),
    )
    def upsert_component(
        mpn: str,
        manufacturer: str = "",
        aliases: list[str] | None = None,
        category: str = "",
        subcategory: str = "",
        package: str = "",
        mounting_type: str = "",
        pin_count: int | None = None,
        lcsc_id: str = "",
        kicad_symbol: str = "",
        kicad_footprint: str = "",
        lifecycle_status: str = "active",
        rohs_compliant: bool | None = None,
        summary: str = "",
        tags: list[str] | None = None,
        extra: dict[str, Any] | None = None,
    ) -> CallToolResult:
        """Create or update a component record in Inventa (merges aliases, tags, and extra JSON)."""
        try:
            comp = svc.db.upsert_component(
                mpn=mpn,
                manufacturer=manufacturer,
                aliases=aliases,
                category=category,
                subcategory=subcategory,
                package=package,
                mounting_type=mounting_type,
                pin_count=pin_count,
                lcsc_id=lcsc_id,
                kicad_symbol=kicad_symbol,
                kicad_footprint=kicad_footprint,
                lifecycle_status=lifecycle_status,
                rohs_compliant=rohs_compliant,
                summary=summary,
                tags=tags,
                extra=extra,
            )
            return _ok_result(
                f"Upserted component {comp['mpn']} (id={comp['id']}, slug='{comp['slug']}', category='{comp['category']}').",
                {"component": comp},
            )
        except Exception as exc:
            return _err_result(str(exc))

    @mcp.tool(
        title="List Components in Catalog",
        annotations=ToolAnnotations(readOnlyHint=True, idempotentHint=True),
    )
    def list_components(
        category: str = "",
        package: str = "",
        manufacturer: str = "",
        lifecycle_status: str = "",
        tag: str = "",
        limit: int = 50,
        offset: int = 0,
    ) -> CallToolResult:
        """List stored components filtered by category, package, manufacturer, lifecycle status, or tag."""
        try:
            res = svc.db.list_components(
                category=category,
                package=package,
                manufacturer=manufacturer,
                lifecycle_status=lifecycle_status,
                tag=tag,
                limit=limit,
                offset=offset,
            )
            lines = [f"Catalog ({len(res['items'])} of {res['total']} components):"]
            for it in res["items"]:
                c = it["counts"]
                lines.append(
                    f"- **{it['mpn']}** ({it['manufacturer'] or '—'}) [{it['category']} | {it['package'] or '—'} | "
                    f"LCSC: {it['lcsc_id'] or '—'}] — {c['documents']} docs, {c['specs']} specs, {c['pins']} pins, {c['design_notes']} notes"
                )
            return _ok_result("\n".join(lines), res)
        except Exception as exc:
            return _err_result(str(exc))

    @mcp.tool(
        title="Get Component Engineering Dossier",
        annotations=ToolAnnotations(readOnlyHint=True, idempotentHint=True),
        meta=INLINE_UI,
    )
    def get_component_dossier(identifier: str) -> CallToolResult:
        """Retrieve the full component dossier (metadata, datasheets, TOCs, parametric specs, pinout, and design notes) by MPN, slug, LCSC ID, or numeric ID."""
        try:
            dos = svc.db.get_component_dossier(identifier)
            if dos is None:
                return _err_result(f"Component {identifier!r} not found in Inventa.")
            return _ok_result(
                _format_dossier_markdown(dos),
                {"view": "dossier", "selected_component": dos},
            )
        except Exception as exc:
            return _err_result(str(exc))

    @mcp.tool(
        title="Search Component Library & Datasheet Pages",
        annotations=ToolAnnotations(readOnlyHint=True, idempotentHint=True),
    )
    def search_library(
        query: str,
        scope: str = "all",
        component_identifier: str = "",
        category: str = "",
        limit: int = 20,
    ) -> CallToolResult:
        """Full-text BM25 search across components, specs/pins, and every indexed datasheet page & Markdown table.

        `scope`: 'all', 'components', 'pages', or 'specs'.
        Pass `component_identifier` (MPN/slug/LCSC) to search inside a single component's datasheets.
        """
        try:
            res = svc.db.search_library(
                query,
                scope=scope,
                component_identifier=component_identifier or None,
                category=category,
                limit=limit,
            )
            lines = [
                f"Search results for {query!r} (components={len(res['components'])}, "
                f"datasheet_pages={len(res['datasheet_pages'])}, specs_pins={len(res['specs_and_pins'])}):"
            ]
            for c in res["components"][:10]:
                lines.append(
                    f"- [Component] **{c['mpn']}** ({c['manufacturer']}) — {c['category']} | {c['package']} | LCSC: {c['lcsc_id'] or '—'}"
                )
            for sp in res["specs_and_pins"][:10]:
                lines.append(
                    f"- [{sp['kind'].upper()}] **{sp['mpn']}** `{sp['key_name']}` ({sp['label']}) p.{sp.get('source_page') or '?'}"
                )
            for pg in res["datasheet_pages"][:15]:
                snip = (pg.get("text_snippet") or pg.get("table_snippet") or "").replace("\n", " ")
                lines.append(
                    f"- [Doc #{pg['document_id']} p.{pg['page_number']}] **{pg.get('component_mpn') or pg['document_title']}** "
                    f"({pg['section_title'] or 'Page'}): {snip}"
                )
            return _ok_result("\n".join(lines), res)
        except Exception as exc:
            return _err_result(str(exc))

    @mcp.tool(
        title="Parametric Component Search (SI-Normalized)",
        annotations=ToolAnnotations(readOnlyHint=True, idempotentHint=True),
    )
    def filter_components_by_specs(
        constraints: list[dict[str, Any]] | None = None,
        category: str = "",
        package: str = "",
        manufacturer: str = "",
        mounting_type: str = "",
        rohs_only: bool = False,
        has_lcsc: bool = False,
        limit: int = 30,
    ) -> CallToolResult:
        """Filter components by numeric specification rules with automatic SI unit conversion.

        Each item in `constraints` is `{"spec_key": "v_in", "op": ">=" | "<=" | ">" | "<" | "=" | "covers", "value": "24V"}`.
        Use `op="covers"` when checking if a part's `[min, max]` range includes a target operating point (e.g. `v_in covers 12V`).
        """
        try:
            res = svc.db.filter_components_by_specs(
                constraints=constraints,
                category=category,
                package=package,
                manufacturer=manufacturer,
                mounting_type=mounting_type,
                rohs_only=rohs_only,
                has_lcsc=has_lcsc,
                limit=limit,
            )
            lines = [f"Matched {res['count']} component(s):"]
            for c in res["components"]:
                lines.append(
                    f"- **{c['mpn']}** ({c['manufacturer']}) [{c['category']} | {c['package'] or '—'} | LCSC: {c['lcsc_id'] or '—'}]"
                )
            return _ok_result("\n".join(lines), res)
        except Exception as exc:
            return _err_result(str(exc))

    @mcp.tool(
        title="Get Datasheet Table of Contents & Page Index",
        annotations=ToolAnnotations(readOnlyHint=True, idempotentHint=True),
    )
    def get_datasheet_outline(
        document_id: int | None = None,
        component_identifier: str = "",
        doc_type: str = "datasheet",
    ) -> CallToolResult:
        """Return the Table of Contents (TOC) and per-page table/figure counts for a stored datasheet."""
        try:
            doc = svc.resolve_document_id(
                document_id=document_id,
                component_identifier=component_identifier or None,
                doc_type=doc_type,
            )
            lines = [
                f"# Document #{doc['id']}: {doc['title']} ({doc['page_count']} pages, type={doc['doc_type']})",
                "## Table of Contents",
            ]
            for entry in doc.get("toc", []):
                indent = "  " * max(0, int(entry.get("level", 1)) - 1)
                lines.append(f"{indent}- p.{entry['page']}: {entry['title']}")
            table_pages = [
                f"p.{p['page_number']}" for p in doc.get("pages_index", []) if p.get("has_tables")
            ]
            if table_pages:
                lines.append(f"\nPages with extracted tables: {', '.join(table_pages[:40])}")
            return _ok_result("\n".join(lines), doc)
        except Exception as exc:
            return _err_result(str(exc))

    @mcp.tool(
        title="Read Datasheet Pages & Extracted Markdown Tables",
        annotations=ToolAnnotations(readOnlyHint=True, idempotentHint=True),
    )
    def read_datasheet_pages(
        document_id: int | None = None,
        component_identifier: str = "",
        start_page: int | None = None,
        end_page: int | None = None,
        section_query: str = "",
        include_tables: bool = True,
        max_pages: int = 10,
    ) -> CallToolResult:
        """Read clean text and Markdown tables from a page range (`start_page`..`end_page`) or jump directly by `section_query` (e.g. 'Pin Configuration', 'Electrical Characteristics')."""
        try:
            doc = svc.resolve_document_id(
                document_id=document_id,
                component_identifier=component_identifier or None,
            )
            res = svc.db.read_document_pages(
                int(doc["id"]),
                start_page=start_page,
                end_page=end_page,
                section_query=section_query,
                include_tables=include_tables,
                max_pages=max_pages,
            )
            blocks = [
                f"# {res['title']} (Doc #{res['document_id']}, pages {res['start_page']}–{res['end_page']} of {res['page_count']})"
            ]
            for pg in res["pages"]:
                blocks.append(
                    f"\n---\n## Page {pg['page_number']}"
                    + (f" — {pg['section_title']}" if pg.get("section_title") else "")
                )
                blocks.append(pg["text_content"] or "(No selectable text on this page)")
                if include_tables and pg.get("tables_markdown"):
                    blocks.append("\n### Extracted Structured Tables\n" + pg["tables_markdown"])
            return _ok_result("\n".join(blocks), res)
        except Exception as exc:
            return _err_result(str(exc))

    @mcp.tool(
        title="Render Datasheet Page or Diagram Crop to PNG",
        annotations=ToolAnnotations(readOnlyHint=True, idempotentHint=True),
    )
    def render_datasheet_page(
        document_id: int | None = None,
        component_identifier: str = "",
        page_number: int = 1,
        dpi: int = 160,
        crop_box: list[float] | None = None,
        highlight_terms: list[str] | None = None,
        return_inline_image: bool = True,
    ) -> CallToolResult:
        """Render a PDF datasheet page (or normalized `[x0, y0, x1, y1]` crop in `0.0..1.0`) to PNG for visual diagram, schematic, timing, or footprint inspection.

        Optionally highlights occurrences of `highlight_terms` in amber directly on the rendered PNG.
        """
        try:
            rendered = svc.render_page(
                document_id=document_id,
                component_identifier=component_identifier or None,
                page_number=page_number,
                dpi=dpi,
                crop_box=crop_box,
                highlight_terms=highlight_terms,
            )
            png_path = Path(rendered["png_path"])
            summary = (
                f"Rendered Doc #{rendered['document_id']} '{rendered['title']}' page {page_number}/{rendered['page_count']} "
                f"({rendered['width_px']}x{rendered['height_px']} px @ {rendered['dpi']} DPI) -> {png_path}"
            )
            contents: list[Any] = [TextContent(type="text", text=summary)]
            if return_inline_image and png_path.is_file() and png_path.stat().st_size <= 900_000:
                b64 = base64.b64encode(png_path.read_bytes()).decode("ascii")
                contents.append(ImageContent(type="image", data=b64, mimeType="image/png"))
            return CallToolResult(
                content=contents,
                structuredContent=rendered,
                isError=False,
            )
        except Exception as exc:
            return _err_result(str(exc))

    @mcp.tool(
        title="Save Structured Parametric Specifications",
        annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True),
    )
    def upsert_component_specs(
        component_identifier: str,
        specs: list[dict[str, Any]],
    ) -> CallToolResult:
        """Batch-upsert structured parametric specifications with automatic SI normalization.

        Each spec dict supports: `spec_key` (e.g. 'v_in', 'i_out_max', 'i_q', 'r_ds_on', 'i2c_address'),
        `display_name`, `group_name`, `min_val`, `typ_val`, `max_val`, `unit`, `text_val`, `conditions`,
        `source_document_id`, `source_page`, `verified`.
        """
        try:
            comp = svc.db.resolve_component(component_identifier)
            if comp is None:
                return _err_result(f"Component {component_identifier!r} not found.")
            saved = svc.db.upsert_specs(int(comp["id"]), specs)
            return _ok_result(
                f"Saved {len(specs)} spec(s) for {comp['mpn']} (total specs now: {len(saved)}).",
                {"component_id": comp["id"], "mpn": comp["mpn"], "specs": saved},
            )
        except Exception as exc:
            return _err_result(str(exc))

    @mcp.tool(
        title="Save Structured Component Pinout",
        annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True),
    )
    def upsert_component_pins(
        component_identifier: str,
        pins: list[dict[str, Any]],
    ) -> CallToolResult:
        """Batch-upsert structured pin definitions for a component.

        Each pin dict supports: `pin_number` ('1', 'EP', 'A1'), `pin_name` ('VDD', 'GPIO9', 'CC1'),
        `electrical_type` ('power_in', 'power_out', 'gnd', 'input', 'output', 'bidirectional', 'open_drain', 'analog', 'boot_strap', 'nc', 'passive'),
        `alternate_functions` (list of strings), `voltage_max_v`, `required_external` (e.g. '5.1k pull-down to GND'),
        `description`, `source_document_id`, `source_page`.
        """
        try:
            comp = svc.db.resolve_component(component_identifier)
            if comp is None:
                return _err_result(f"Component {component_identifier!r} not found.")
            saved = svc.db.upsert_pins(int(comp["id"]), pins)
            return _ok_result(
                f"Upserted {len(pins)} pin(s) for {comp['mpn']} (total pins now: {len(saved)}).",
                {"component_id": comp["id"], "mpn": comp["mpn"], "pins": saved},
            )
        except Exception as exc:
            return _err_result(str(exc))

    @mcp.tool(
        title="Save Engineering Design Notes, Checklists & Errata",
        annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True),
    )
    def add_design_notes(
        component_identifier: str,
        notes: list[dict[str, Any]],
    ) -> CallToolResult:
        """Batch-upsert design notes, strapping pin requirements, decoupling rules, PCB layout guidelines, or errata.

        Each note dict requires `title` and `content`, plus optional `note_type`
        ('strapping', 'decoupling', 'layout', 'thermal', 'schematic_checklist', 'errata', 'firmware', 'safety'),
        `severity` ('critical', 'important', 'tip'), `source_document_id`, `source_page`.
        """
        try:
            comp = svc.db.resolve_component(component_identifier)
            if comp is None:
                return _err_result(f"Component {component_identifier!r} not found.")
            saved = svc.db.add_design_notes(int(comp["id"]), notes)
            return _ok_result(
                f"Saved {len(notes)} design note(s) for {comp['mpn']} (total notes now: {len(saved)}).",
                {"component_id": comp["id"], "mpn": comp["mpn"], "design_notes": saved},
            )
        except Exception as exc:
            return _err_result(str(exc))

    @mcp.tool(
        title="Compare Components Side-by-Side",
        annotations=ToolAnnotations(readOnlyHint=True, idempotentHint=True),
        meta=INLINE_UI,
    )
    def compare_components(identifiers: list[str]) -> CallToolResult:
        """Build a side-by-side parametric comparison matrix across 2 to 10 components (by MPN, slug, or LCSC ID)."""
        try:
            res = svc.db.compare_components(list(identifiers))
            mpns = [c["mpn"] for c in res["components"]]
            lines = [f"# Component Comparison: {', '.join(mpns)}", ""]
            if mpns:
                lines.append("| Parameter | " + " | ".join(mpns) + " |")
                lines.append("| :--- | " + " | ".join(["---"] * len(mpns)) + " |")
                lines.append(
                    "| **Package** | "
                    + " | ".join(c["package"] or "—" for c in res["components"])
                    + " |"
                )
                lines.append(
                    "| **LCSC ID** | "
                    + " | ".join(c["lcsc_id"] or "—" for c in res["components"])
                    + " |"
                )
                for row in res["spec_matrix"]:
                    cells = [str(row["values"].get(m, "—")) for m in mpns]
                    lines.append(f"| **{row['display_name']}** | " + " | ".join(cells) + " |")
            return _ok_result("\n".join(lines), {"view": "compare", **res})
        except Exception as exc:
            return _err_result(str(exc))

    @mcp.tool(
        title="Compile Consolidated Board Design & ERC/DRC Checklist",
        annotations=ToolAnnotations(readOnlyHint=True, idempotentHint=True),
    )
    def compile_board_design_checklist(
        identifiers: list[str] | None = None,
        project_slug: str = "",
    ) -> CallToolResult:
        """Compile all critical strapping, pull-up/pull-down, decoupling, thermal layout, and errata rules for a list of MPNs or a saved project BOM."""
        try:
            res = svc.db.compile_board_checklist(
                identifiers=list(identifiers or []),
                project_slug=project_slug,
            )
            lines = [
                f"# Hardware Design Verification Checklist ({len(res['parts_reviewed'])} part(s))",
            ]
            if res["coverage_gaps"]:
                lines.append("\n## Library Coverage Warnings")
                for g in res["coverage_gaps"]:
                    lines.append(f"- ⚠️ {g}")
            lines.append(f"\n## Design & Layout Rules ({len(res['design_rules'])})")
            for r in res["design_rules"]:
                ref = f" ({r['refdes']})" if r["refdes"] else ""
                cite = f" [p.{r['source_page']}]" if r.get("source_page") else ""
                lines.append(
                    f"- **[{r['severity'].upper()}] {r['mpn']}{ref} — {r['title']}**{cite}: {r['content']}"
                )
            lines.append(
                f"\n## Mandatory Pin External Components ({len(res['pin_external_requirements'])})"
            )
            for p in res["pin_external_requirements"]:
                ref = f" ({p['refdes']})" if p["refdes"] else ""
                lines.append(
                    f"- **{p['mpn']}{ref} Pin {p['pin_number']} (`{p['pin_name']}`)**: {p['required_external']}"
                )
            return _ok_result("\n".join(lines), res)
        except Exception as exc:
            return _err_result(str(exc))

    @mcp.tool(
        title="Manage Hardware Projects & Export BOMs",
        annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False),
    )
    def manage_project_bom(
        action: str,
        project_name: str = "",
        project_slug: str = "",
        description: str = "",
        component_identifier: str = "",
        refdes: str = "",
        quantity: int = 1,
        dnp: bool = False,
        notes: str = "",
        export_format: str = "markdown",
    ) -> CallToolResult:
        """Manage project BOMs.

        `action`: 'upsert_project', 'add_item', 'remove_item', 'get_project', 'list_projects', or 'export_bom'.
        `export_format`: 'markdown', 'json', 'csv', or 'jlcpcb_csv'.
        """
        try:
            act = action.strip().lower()
            if act == "list_projects":
                projs = svc.db.list_projects()
                return _ok_result(f"Found {len(projs)} project(s).", {"projects": projs})
            if act == "upsert_project":
                proj = svc.db.upsert_project(
                    name=project_name or project_slug,
                    slug=project_slug,
                    description=description,
                )
                return _ok_result(
                    f"Saved project '{proj['name']}' (`{proj['slug']}`).", {"project": proj}
                )
            if act == "add_item":
                proj = svc.db.upsert_bom_item(
                    project_slug=project_slug or project_name,
                    component_identifier=component_identifier,
                    refdes=refdes,
                    quantity=quantity,
                    dnp=dnp,
                    notes=notes,
                )
                return _ok_result(
                    f"Updated BOM for '{proj['name']}' ({len(proj['items'])} line items).",
                    {"project": proj},
                )
            if act == "remove_item":
                proj = svc.db.remove_bom_item(
                    project_slug=project_slug or project_name,
                    component_identifier=component_identifier,
                    refdes=refdes,
                )
                return _ok_result(f"Removed item from '{proj['name']}'.", {"project": proj})
            if act == "get_project":
                proj = svc.db.get_project(project_slug or project_name)
                if proj is None:
                    return _err_result("Project not found.")
                return _ok_result(
                    svc.db.export_project_bom(proj["slug"], "markdown"),
                    {"project": proj},
                )
            if act == "export_bom":
                rendered = svc.db.export_project_bom(
                    project_slug or project_name, fmt=export_format
                )
                return _ok_result(
                    rendered,
                    {
                        "project_slug": project_slug or project_name,
                        "format": export_format,
                        "bom": rendered,
                    },
                )
            return _err_result(f"Unknown action {action!r}.")
        except Exception as exc:
            return _err_result(str(exc))

    @mcp.tool(
        title="Delete Library Item",
        annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True),
    )
    def delete_library_item(
        item_type: str,
        identifier: str,
        purge_unreferenced_blobs: bool = False,
    ) -> CallToolResult:
        """Delete a `component`, `document`, `spec`, `pin`, `note`, or `project` by identifier/ID."""
        try:
            res = svc.db.delete_item(
                item_type=item_type,
                identifier=identifier,
                purge_blobs=purge_unreferenced_blobs,
            )
            return _ok_result(
                f"Deleted {res['deleted']} {res['item_type']} record(s) (purged_blobs={res['purged_blobs']}).",
                res,
            )
        except Exception as exc:
            return _err_result(str(exc))

    @mcp.tool(
        title="Export or Import Portable .inventa.zip Library Bundle",
        annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False),
    )
    def export_import_library_bundle(
        action: str,
        bundle_path: str,
        component_identifiers: list[str] | None = None,
    ) -> CallToolResult:
        """Export (`action='export'`) or import (`action='import'`) a portable, SHA-256-verified `.inventa.zip` archive containing components, specs, pinouts, notes, projects, and PDF blobs."""
        try:
            act = action.strip().lower()
            target = Path(bundle_path)
            if act == "export":
                res = svc.db.export_bundle(
                    target,
                    component_identifiers=list(component_identifiers)
                    if component_identifiers
                    else None,
                )
                return _ok_result(
                    f"Exported {res['components_exported']} component(s) and {res['blobs_exported']} datasheet blob(s) to {res['bundle_path']} ({res['size_bytes']} bytes).",
                    res,
                )
            if act == "import":
                res = svc.db.import_bundle(target)
                return _ok_result(
                    f"Imported {res['imported_components']} component(s) and {res['imported_documents']} document(s) from {target}.",
                    res,
                )
            return _err_result("action must be 'export' or 'import'.")
        except Exception as exc:
            return _err_result(str(exc))

    # ------------------------------------------------------------------
    # App-Only UI Helper Tools (hidden from model, callable by MCP App UI)
    # ------------------------------------------------------------------
    @mcp.tool(meta=APP_ONLY)
    def app_get_explorer_state(
        query: str = "",
        category: str = "",
        selected_mpn: str = "",
    ) -> CallToolResult:
        try:
            state = _build_explorer_payload(
                svc, query=query, category=category, selected_mpn=selected_mpn
            )
            return _ok_result("OK", state)
        except Exception as exc:
            return _err_result(str(exc))

    @mcp.tool(meta=APP_ONLY)
    def app_render_page_preview(
        document_id: int,
        page_number: int = 1,
        dpi: int = 120,
        highlight_terms: list[str] | None = None,
    ) -> CallToolResult:
        try:
            rendered = svc.render_page(
                document_id=document_id,
                page_number=page_number,
                dpi=min(int(dpi), 160),
                highlight_terms=highlight_terms,
            )
            png_bytes = Path(rendered["png_path"]).read_bytes()
            data_url = "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")
            return _ok_result(
                "Rendered preview",
                {
                    "document_id": document_id,
                    "page_number": rendered["page_number"],
                    "page_count": rendered["page_count"],
                    "width_px": rendered["width_px"],
                    "height_px": rendered["height_px"],
                    "data_url": data_url,
                },
            )
        except Exception as exc:
            return _err_result(str(exc))

    return mcp


def _build_explorer_payload(
    svc: InventaService,
    *,
    query: str = "",
    category: str = "",
    selected_mpn: str = "",
) -> dict[str, Any]:
    status = svc.db.get_library_status()
    catalog = svc.db.list_components(category=category, limit=100, offset=0)
    search_res = (
        svc.db.search_library(query, category=category, limit=25) if query.strip() else None
    )

    selected: dict[str, Any] | None = None
    if selected_mpn.strip():
        selected = svc.db.get_component_dossier(selected_mpn.strip())
    elif search_res and search_res["components"]:
        selected = svc.db.get_component_dossier(search_res["components"][0]["id"])
    elif catalog["items"]:
        selected = svc.db.get_component_dossier(catalog["items"][0]["id"])

    return {
        "view": "explorer",
        "status": status,
        "catalog": catalog,
        "search": search_res,
        "selected_component": selected,
        "active_filters": {"query": query, "category": category},
    }
