---
name: inventa-datasheet-library
description: >-
  Autonomous component datasheet ingestion, structured specification & pinout
  extraction, SI-normalized parametric component search, diagram rendering, and
  hardware BOM checklist auditing via the Inventa MCP server. Use whenever
  working with electronic or mechanical components, datasheets, KiCad/JLCPCB
  projects, pinouts, voltage ratings, strapping pins, or part selection.
---

# Inventa Component Specification & Datasheet Workflow

Use the `inventa` MCP server as your persistent engineering memory for hardware
components and datasheets.

## 1. Lookup First (Zero Redundant Downloads)
1. Call `search_library(query="<MPN or keyword>")` or
   `get_component_dossier(identifier="<MPN | slug | LCSC>")` before searching
   the web.
2. For parametric part selection, call `filter_components_by_specs` with
   SI-normalized constraints, e.g.:
   - `{"spec_key": "v_in", "op": "covers", "value": "12V"}`
   - `{"spec_key": "i_out_max", "op": ">=", "value": "2A"}`
   - `{"spec_key": "i_q", "op": "<=", "value": "50uA"}`

## 2. Autonomous Datasheet Ingestion & Deep Extraction
Whenever you obtain a datasheet URL (e.g., from `jlcpcb-parts` or manufacturer
docs) or a local PDF file:
1. **Ingest**: Call `ingest_datasheet(source_url=..., mpn=..., lcsc_id=...)` (or
   `file_path=...`). Inventa stores the PDF in SHA-256 Content-Addressed
   Storage, extracts the Table of Contents, indexes every page & table into
   FTS5, and auto-detects manufacturer, package, interfaces, and candidate pins.
2. **Navigate Intelligently**: Call `get_datasheet_outline` to locate exact
   sections instead of reading 100+ pages sequentially.
3. **Read & Visually Verify**:
   - Call `read_datasheet_pages(component_identifier=..., section_query="Pin")`
     and `section_query="Electrical Characteristics"` / `"Absolute Maximum"`.
   - Call `render_datasheet_page(component_identifier=..., page_number=..., highlight_terms=[...])`
     (with optional normalized `crop_box=[x0, y0, x1, y1]`) to visually inspect
     pinout top-views, application schematics, timing waveforms, and land
     patterns.
4. **Persist Citation-Backed Structured Knowledge**:
   - Call `upsert_component_specs` with `min_val`, `typ_val`, `max_val`, `unit`,
     `conditions`, `source_document_id`, and `source_page`.
   - Call `upsert_component_pins` with `pin_number`, `pin_name`,
     `electrical_type` (`power_in`, `gnd`, `boot_strap`, `bidirectional`, etc.),
     `alternate_functions`, and `required_external` (e.g. `"5.1k pull-down to GND"`).
   - Call `add_design_notes` to record critical `strapping`, `decoupling`,
     `layout`, `thermal`, and `errata` rules with `severity="critical"`.

## 3. Pre-Schematic & Pre-Release Hardware Audit
Before finalizing any KiCad schematic, PCB layout, or BOM:
1. Register the board BOM with `manage_project_bom`.
2. Run `compile_board_design_checklist(project_slug=...)` (or `identifiers=[...]`)
   and verify every mandatory external resistor/capacitor, strapping pin,
   voltage limit, thermal isolation cutout, and errata note.
