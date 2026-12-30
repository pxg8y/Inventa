# Inventa Hardware Component & Datasheet Library Rules

- **Consult & Persist Datasheets in Inventa**: Whenever selecting, reviewing, or designing circuits/assemblies around electronic or mechanical components, query the `inventa` MCP server (`get_component_dossier`, `search_library`, `filter_components_by_specs`) first, and ingest any newly discovered datasheet PDFs or URLs via `ingest_datasheet` so they remain permanently available offline.
- **Citation-Backed Specifications Only**: Never guess pin numbers, strapping states, I2C addresses, or maximum ratings from memory. Verify them via `read_datasheet_pages` / `render_datasheet_page` and store structured `specs`, `pins`, and `design_notes` with exact `source_document_id` and `source_page` citations.
- **Pre-Schematic Checklist Gate**: Before drawing or signing off on a multi-part schematic or JLCPCB BOM, run `compile_board_design_checklist` across all active parts.
