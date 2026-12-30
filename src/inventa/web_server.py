"""FastAPI REST API, static Web Studio host, and mounted Streamable HTTP MCP server."""

from __future__ import annotations

import hmac
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field

from inventa import __version__
from inventa.fetcher import FetchedPayload
from inventa.mcp_server import create_mcp_server
from inventa.service import InventaService

STATIC_DIR = Path(__file__).resolve().parent / "static"


class ComponentUpsertBody(BaseModel):
    mpn: str
    manufacturer: str = ""
    aliases: list[str] = Field(default_factory=list)
    category: str = "Uncategorized"
    subcategory: str = ""
    package: str = ""
    mounting_type: str = ""
    pin_count: int | None = None
    lcsc_id: str = ""
    kicad_symbol: str = ""
    kicad_footprint: str = ""
    lifecycle_status: str = "active"
    rohs_compliant: bool | None = True
    summary: str = ""
    tags: list[str] = Field(default_factory=list)
    extra: dict[str, Any] = Field(default_factory=dict)


class IngestBody(BaseModel):
    source_url: str = ""
    file_path: str = ""
    content_base64: str = ""
    filename: str = ""
    mpn: str = ""
    manufacturer: str = ""
    category: str = ""
    package: str = ""
    lcsc_id: str = ""
    doc_type: str = "datasheet"
    title: str = ""
    revision: str = ""
    summary: str = ""
    tags: list[str] = Field(default_factory=list)
    auto_apply_pins: bool = True


class SpecsUpsertBody(BaseModel):
    specs: list[dict[str, Any]]


class PinsUpsertBody(BaseModel):
    pins: list[dict[str, Any]]


class NotesUpsertBody(BaseModel):
    notes: list[dict[str, Any]]


class ParametricFilterBody(BaseModel):
    constraints: list[dict[str, Any]] = Field(default_factory=list)
    category: str = ""
    package: str = ""
    manufacturer: str = ""
    mounting_type: str = ""
    rohs_only: bool = False
    has_lcsc: bool = False
    limit: int = 50


class CompareBody(BaseModel):
    identifiers: list[str]


class ChecklistBody(BaseModel):
    identifiers: list[str] = Field(default_factory=list)
    project_slug: str = ""


class ProjectUpsertBody(BaseModel):
    name: str
    slug: str = ""
    description: str = ""


class ProjectItemBody(BaseModel):
    component_identifier: str
    refdes: str
    quantity: int = 1
    dnp: bool = False
    notes: str = ""


def _extract_token(request: Request) -> str:
    auth = request.headers.get("authorization", "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    header_tok = request.headers.get("x-inventa-token", "").strip()
    if header_tok:
        return header_tok
    return ""


def create_web_app(service: InventaService | None = None) -> FastAPI:
    """Build the unified FastAPI application serving Web Studio, REST API, and `/mcp`."""
    svc = service or InventaService()
    mcp = create_mcp_server(svc)
    # Build streamable_http_app before lifespan so mcp.session_manager is initialized
    mcp_asgi_app = mcp.streamable_http_app()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        async with mcp.session_manager.run():
            yield

    app = FastAPI(
        title="Inventa Component Specification & Datasheet Library",
        version=__version__,
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=svc.settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Inventa-Token", "Mcp-Session-Id"],
        expose_headers=["Mcp-Session-Id"],
    )

    @app.middleware("http")
    async def security_and_auth_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        path = request.url.path
        expected_token = svc.settings.api_token
        if expected_token and request.method != "OPTIONS":
            is_protected = (
                path.startswith("/api/") and path != "/api/v1/health"
            ) or path.startswith("/mcp")
            if is_protected:
                provided = _extract_token(request)
                if not provided or not hmac.compare_digest(provided, expected_token):
                    return JSONResponse(
                        status_code=401,
                        content={
                            "detail": "Unauthorized: valid Bearer or X-Inventa-Token required."
                        },
                    )

        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        return response

    # ------------------------------------------------------------------
    # Health & Status
    # ------------------------------------------------------------------
    @app.get("/api/v1/health")
    def api_health() -> dict[str, Any]:
        st = svc.db.get_library_status()
        return {
            "status": "ok" if st["healthy"] else "degraded",
            "version": __version__,
            "healthy": st["healthy"],
            "counts": st["counts"],
            "auth_required": bool(svc.settings.api_token),
        }

    @app.get("/api/v1/status")
    def api_status() -> dict[str, Any]:
        return svc.db.get_library_status()

    # ------------------------------------------------------------------
    # Components, Specs, Pinouts, Notes
    # ------------------------------------------------------------------
    @app.get("/api/v1/components")
    def api_list_components(
        category: str = "",
        package: str = "",
        manufacturer: str = "",
        lifecycle_status: str = "",
        tag: str = "",
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        return svc.db.list_components(
            category=category,
            package=package,
            manufacturer=manufacturer,
            lifecycle_status=lifecycle_status,
            tag=tag,
            limit=limit,
            offset=offset,
        )

    @app.post("/api/v1/components")
    def api_upsert_component(body: ComponentUpsertBody) -> dict[str, Any]:
        try:
            return svc.db.upsert_component(
                mpn=body.mpn,
                manufacturer=body.manufacturer,
                aliases=body.aliases,
                category=body.category,
                subcategory=body.subcategory,
                package=body.package,
                mounting_type=body.mounting_type,
                pin_count=body.pin_count,
                lcsc_id=body.lcsc_id,
                kicad_symbol=body.kicad_symbol,
                kicad_footprint=body.kicad_footprint,
                lifecycle_status=body.lifecycle_status,
                rohs_compliant=body.rohs_compliant,
                summary=body.summary,
                tags=body.tags,
                extra=body.extra,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/v1/components/{identifier}")
    def api_get_component(identifier: str) -> dict[str, Any]:
        dos = svc.db.get_component_dossier(identifier)
        if dos is None:
            raise HTTPException(status_code=404, detail=f"Component {identifier!r} not found.")
        return dos

    @app.post("/api/v1/components/{identifier}/specs")
    def api_upsert_specs(identifier: str, body: SpecsUpsertBody) -> dict[str, Any]:
        comp = svc.db.resolve_component(identifier)
        if comp is None:
            raise HTTPException(status_code=404, detail=f"Component {identifier!r} not found.")
        saved = svc.db.upsert_specs(int(comp["id"]), body.specs)
        return {"component_id": comp["id"], "specs": saved}

    @app.post("/api/v1/components/{identifier}/pins")
    def api_upsert_pins(identifier: str, body: PinsUpsertBody) -> dict[str, Any]:
        comp = svc.db.resolve_component(identifier)
        if comp is None:
            raise HTTPException(status_code=404, detail=f"Component {identifier!r} not found.")
        saved = svc.db.upsert_pins(int(comp["id"]), body.pins)
        return {"component_id": comp["id"], "pins": saved}

    @app.post("/api/v1/components/{identifier}/notes")
    def api_upsert_notes(identifier: str, body: NotesUpsertBody) -> dict[str, Any]:
        comp = svc.db.resolve_component(identifier)
        if comp is None:
            raise HTTPException(status_code=404, detail=f"Component {identifier!r} not found.")
        saved = svc.db.add_design_notes(int(comp["id"]), body.notes)
        return {"component_id": comp["id"], "design_notes": saved}

    @app.delete("/api/v1/items/{item_type}/{identifier}")
    def api_delete_item(
        item_type: str, identifier: str, purge_blobs: bool = False
    ) -> dict[str, Any]:
        try:
            return svc.db.delete_item(
                item_type=item_type, identifier=identifier, purge_blobs=purge_blobs
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # ------------------------------------------------------------------
    # Ingestion (JSON + Multipart File Upload)
    # ------------------------------------------------------------------
    @app.post("/api/v1/ingest")
    async def api_ingest_json(body: IngestBody) -> dict[str, Any]:
        try:
            return await svc.ingest_datasheet(
                source_url=body.source_url,
                file_path=body.file_path,
                content_base64=body.content_base64,
                filename=body.filename,
                mpn=body.mpn,
                manufacturer=body.manufacturer,
                category=body.category,
                package=body.package,
                lcsc_id=body.lcsc_id,
                doc_type=body.doc_type,
                title=body.title,
                revision=body.revision,
                summary=body.summary,
                tags=body.tags,
                auto_apply_pins=body.auto_apply_pins,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/v1/ingest/upload")
    async def api_ingest_upload(
        file: UploadFile = File(...),
        mpn: str = Form(default=""),
        manufacturer: str = Form(default=""),
        category: str = Form(default=""),
        package: str = Form(default=""),
        lcsc_id: str = Form(default=""),
        doc_type: str = Form(default="datasheet"),
        revision: str = Form(default=""),
        summary: str = Form(default=""),
    ) -> dict[str, Any]:
        try:
            raw = await file.read()
            if len(raw) > svc.settings.max_pdf_bytes:
                raise HTTPException(status_code=413, detail="Uploaded file exceeds max limit.")
            payload = FetchedPayload(
                data=raw,
                filename=file.filename or "datasheet.pdf",
                mime_hint=file.content_type or "",
                source_url="",
            )
            return svc.ingest_payload(
                payload=payload,
                mpn=mpn,
                manufacturer=manufacturer,
                category=category,
                package=package,
                lcsc_id=lcsc_id,
                doc_type=doc_type,
                revision=revision,
                summary=summary,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # ------------------------------------------------------------------
    # Search, Parametric Filter, Compare, Board Checklist
    # ------------------------------------------------------------------
    @app.get("/api/v1/search")
    def api_search(
        q: str = "",
        scope: str = "all",
        component: str = "",
        category: str = "",
        limit: int = Query(default=25, ge=1, le=100),
    ) -> dict[str, Any]:
        return svc.db.search_library(
            q,
            scope=scope,
            component_identifier=component or None,
            category=category,
            limit=limit,
        )

    @app.post("/api/v1/filter")
    def api_parametric_filter(body: ParametricFilterBody) -> dict[str, Any]:
        try:
            return svc.db.filter_components_by_specs(
                constraints=body.constraints,
                category=body.category,
                package=body.package,
                manufacturer=body.manufacturer,
                mounting_type=body.mounting_type,
                rohs_only=body.rohs_only,
                has_lcsc=body.has_lcsc,
                limit=body.limit,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/v1/compare")
    def api_compare(body: CompareBody) -> dict[str, Any]:
        return svc.db.compare_components(body.identifiers)

    @app.post("/api/v1/checklist")
    def api_checklist(body: ChecklistBody) -> dict[str, Any]:
        try:
            return svc.db.compile_board_checklist(
                identifiers=list(body.identifiers),
                project_slug=body.project_slug,
            )
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    # ------------------------------------------------------------------
    # Documents, Page Text, PNG Page Renders & Raw Download
    # ------------------------------------------------------------------
    @app.get("/api/v1/documents/{document_id}")
    def api_get_document(document_id: int) -> dict[str, Any]:
        doc = svc.db.get_document(document_id)
        if doc is None:
            raise HTTPException(status_code=404, detail="Document not found.")
        return doc

    @app.get("/api/v1/documents/{document_id}/pages")
    def api_read_document_pages(
        document_id: int,
        start_page: int | None = None,
        end_page: int | None = None,
        section_query: str = "",
        max_pages: int = Query(default=10, ge=1, le=30),
    ) -> dict[str, Any]:
        try:
            return svc.db.read_document_pages(
                document_id,
                start_page=start_page,
                end_page=end_page,
                section_query=section_query,
                max_pages=max_pages,
            )
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/v1/documents/{document_id}/render/{page_number}.png")
    def api_render_document_page(
        document_id: int,
        page_number: int,
        dpi: int = Query(default=150, ge=72, le=300),
        highlight: str = "",
    ) -> FileResponse:
        try:
            terms = [t.strip() for t in highlight.split(",") if t.strip()] if highlight else None
            rendered = svc.render_page(
                document_id=document_id,
                page_number=page_number,
                dpi=dpi,
                highlight_terms=terms,
            )
            return FileResponse(
                rendered["png_path"],
                media_type="image/png",
                headers={"Cache-Control": "public, max-age=3600"},
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/v1/documents/{document_id}/raw")
    def api_raw_document(document_id: int) -> FileResponse:
        doc = svc.db.get_document(document_id)
        if doc is None:
            raise HTTPException(status_code=404, detail="Document not found.")
        blob_abs = svc.vault.resolve_blob_path(doc["blob_relpath"])
        if not blob_abs.is_file():
            raise HTTPException(status_code=404, detail="Blob file missing.")
        safe_name = (doc["original_filename"] or f"document-{document_id}.pdf").replace('"', "")
        return FileResponse(
            str(blob_abs),
            media_type=doc["mime_type"],
            headers={"Content-Disposition": f'inline; filename="{safe_name}"'},
        )

    # ------------------------------------------------------------------
    # Projects & BOMs
    # ------------------------------------------------------------------
    @app.get("/api/v1/projects")
    def api_list_projects() -> dict[str, Any]:
        return {"projects": svc.db.list_projects()}

    @app.post("/api/v1/projects")
    def api_upsert_project(body: ProjectUpsertBody) -> dict[str, Any]:
        return svc.db.upsert_project(name=body.name, slug=body.slug, description=body.description)

    @app.get("/api/v1/projects/{slug}")
    def api_get_project(slug: str) -> dict[str, Any]:
        proj = svc.db.get_project(slug)
        if proj is None:
            raise HTTPException(status_code=404, detail="Project not found.")
        return proj

    @app.post("/api/v1/projects/{slug}/items")
    def api_add_project_item(slug: str, body: ProjectItemBody) -> dict[str, Any]:
        try:
            return svc.db.upsert_bom_item(
                project_slug=slug,
                component_identifier=body.component_identifier,
                refdes=body.refdes,
                quantity=body.quantity,
                dnp=body.dnp,
                notes=body.notes,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/v1/projects/{slug}/export")
    def api_export_project(slug: str, fmt: str = "markdown") -> Response:
        try:
            out = svc.db.export_project_bom(slug, fmt=fmt)
            media = (
                "text/csv"
                if "csv" in fmt.lower()
                else ("application/json" if fmt == "json" else "text/markdown")
            )
            return PlainTextResponse(out, media_type=media)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    # ------------------------------------------------------------------
    # Web Studio Static Frontend
    # ------------------------------------------------------------------
    @app.get("/", response_class=HTMLResponse)
    def serve_index() -> Response:
        index_file = STATIC_DIR / "index.html"
        if not index_file.is_file():
            return HTMLResponse("<h1>Inventa Web Studio</h1><p>Static UI missing.</p>")
        return FileResponse(
            str(index_file),
            media_type="text/html",
            headers={"Cache-Control": "no-cache"},
        )

    @app.get("/assets/{asset_name}")
    def serve_asset(asset_name: str) -> FileResponse:
        safe_path = (STATIC_DIR / asset_name).resolve()
        if not safe_path.is_relative_to(STATIC_DIR) or not safe_path.is_file():
            raise HTTPException(status_code=404, detail="Asset not found.")
        ext_map = {
            ".css": "text/css; charset=utf-8",
            ".js": "application/javascript; charset=utf-8",
            ".svg": "image/svg+xml",
            ".png": "image/png",
        }
        return FileResponse(
            str(safe_path),
            media_type=ext_map.get(safe_path.suffix.lower(), "application/octet-stream"),
            headers={"Cache-Control": "no-cache"},
        )

    # Mount Streamable HTTP MCP server (/mcp) last so explicit /api and / routes win
    app.mount("/", mcp_asgi_app)
    return app
