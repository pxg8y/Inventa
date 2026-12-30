"""High-level orchestration service shared by Inventa MCP tools, REST API, and CLI."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from inventa.config import InventaSettings
from inventa.db import InventaDB
from inventa.fetcher import FetchedPayload, download_datasheet_url, load_local_or_base64_payload
from inventa.pdf_engine import parse_document_bytes_safe, render_pdf_page_to_png
from inventa.storage import CASVault


class InventaService:
    """Unified application service for component & datasheet operations."""

    def __init__(self, settings: InventaSettings | None = None) -> None:
        self.settings = settings or InventaSettings.from_env()
        self.settings.ensure_dirs()
        self.vault = CASVault(self.settings.data_dir, max_bytes=self.settings.max_pdf_bytes)
        self.db = InventaDB(self.settings.db_path, self.vault)

    async def ingest_datasheet(
        self,
        *,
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
    ) -> dict[str, Any]:
        """Ingest, deduplicate, parse, index, and link a datasheet from URL, path, or Base64."""
        if source_url.strip():
            payload: FetchedPayload = await download_datasheet_url(
                source_url.strip(),
                max_bytes=self.settings.max_pdf_bytes,
                allow_private=self.settings.allow_private_urls,
            )
        else:
            payload = load_local_or_base64_payload(
                file_path=file_path,
                content_base64=content_base64,
                filename=filename,
                max_bytes=self.settings.max_pdf_bytes,
            )

        return self.ingest_payload(
            payload=payload,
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

    def ingest_payload(
        self,
        *,
        payload: FetchedPayload,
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
    ) -> dict[str, Any]:
        """Synchronous ingestion core once raw bytes are loaded."""
        blob = self.vault.store_bytes(
            payload.data,
            filename_hint=payload.filename,
            mime_hint=payload.mime_hint,
        )
        parsed = parse_document_bytes_safe(
            payload.data,
            mime_type=blob.mime_type,
            filename=payload.filename,
        )
        hints = parsed.auto_hints

        effective_mpn = mpn.strip()
        if not effective_mpn and payload.filename:
            stem = Path(payload.filename).stem.strip()
            if stem and stem.lower() not in {"datasheet", "document", "manual"}:
                effective_mpn = stem

        effective_mfg = manufacturer.strip() or str(hints.get("detected_manufacturer", ""))
        effective_cat = category.strip() or str(hints.get("detected_category", ""))
        detected_pkgs = hints.get("detected_packages") or []
        effective_pkg = package.strip() or (detected_pkgs[0] if detected_pkgs else "")
        effective_lcsc = lcsc_id.strip() or str(hints.get("detected_lcsc_id", ""))
        effective_rev = revision.strip() or parsed.revision

        merged_tags = list(tags or [])
        for iface in hints.get("detected_interfaces", []):
            merged_tags.append(str(iface).lower())

        component: dict[str, Any] | None = None
        comp_id: int | None = None
        if effective_mpn:
            component = self.db.upsert_component(
                mpn=effective_mpn,
                manufacturer=effective_mfg,
                category=effective_cat or "Uncategorized",
                package=effective_pkg,
                lcsc_id=effective_lcsc,
                rohs_compliant=True if hints.get("rohs_mentioned") else None,
                summary=summary.strip(),
                tags=merged_tags,
            )
            comp_id = int(component["id"])

        stored_doc = self.db.store_indexed_document(
            component_id=comp_id,
            doc_type=doc_type,
            title=title.strip() or parsed.title,
            revision=effective_rev,
            language="en",
            source_url=payload.source_url,
            original_filename=payload.filename,
            mime_type=blob.mime_type,
            sha256=blob.sha256,
            blob_relpath=blob.relpath,
            size_bytes=blob.size_bytes,
            page_count=parsed.page_count,
            toc=parsed.toc,
            auto_hints=hints,
            pages=parsed.pages,
        )

        auto_pins_saved = 0
        candidate_pins = hints.get("candidate_pins") or []
        if auto_apply_pins and comp_id is not None and candidate_pins:
            existing_dossier = self.db.get_component_dossier(comp_id)
            if existing_dossier and not existing_dossier["pins"]:
                for cp in candidate_pins:
                    cp["source_document_id"] = stored_doc["id"]
                saved = self.db.upsert_pins(comp_id, candidate_pins)
                auto_pins_saved = len(saved)

        return {
            "component": self.db.get_component_dossier(comp_id) if comp_id else None,
            "document": stored_doc,
            "auto_extracted": {
                "manufacturer": effective_mfg,
                "category": effective_cat,
                "packages": detected_pkgs,
                "interfaces": hints.get("detected_interfaces", []),
                "lcsc_id": effective_lcsc,
                "revision": effective_rev,
                "toc_sections": len(parsed.toc),
                "tables_found": sum(len(p.get("tables", [])) for p in parsed.pages),
                "auto_pins_saved": auto_pins_saved,
            },
        }

    def resolve_document_id(
        self,
        *,
        document_id: int | None = None,
        component_identifier: str | int | None = None,
        doc_type: str = "datasheet",
    ) -> dict[str, Any]:
        """Resolve a document by explicit document_id or by component MPN/slug/LCSC + doc_type."""
        if document_id is not None:
            doc = self.db.get_document(int(document_id))
            if doc is None:
                raise ValueError(f"Document ID {document_id} not found.")
            return doc

        if component_identifier is not None and str(component_identifier).strip():
            dossier = self.db.get_component_dossier(component_identifier)
            if dossier is None:
                raise ValueError(f"Component {component_identifier!r} not found.")
            docs = dossier["documents"]
            if not docs:
                raise ValueError(f"Component {dossier['mpn']!r} has no attached documents.")
            preferred = next(
                (d for d in docs if d["doc_type"].lower() == doc_type.lower()),
                docs[0],
            )
            full_doc = self.db.get_document(int(preferred["id"]))
            if full_doc is None:
                raise ValueError(f"Document {preferred['id']} not found.")
            return full_doc

        raise ValueError("Provide either document_id or component_identifier (MPN/slug/LCSC).")

    def render_page(
        self,
        *,
        document_id: int | None = None,
        component_identifier: str | int | None = None,
        page_number: int = 1,
        dpi: int = 180,
        crop_box: list[float] | tuple[float, float, float, float] | None = None,
        highlight_terms: list[str] | None = None,
    ) -> dict[str, Any]:
        """Render a PDF datasheet page (or sub-region crop) to a cached PNG file."""
        doc = self.resolve_document_id(
            document_id=document_id, component_identifier=component_identifier
        )
        if doc["mime_type"] != "application/pdf":
            raise ValueError(
                f"Document {doc['id']} ({doc['mime_type']}) is not a PDF and cannot be rendered as a page image."
            )

        pdf_abs = self.vault.resolve_blob_path(doc["blob_relpath"])
        if not pdf_abs.is_file():
            raise ValueError(f"PDF blob missing on disk: {doc['blob_relpath']}")

        crop_tuple: tuple[float, float, float, float] | None = None
        if crop_box is not None:
            if len(crop_box) != 4:
                raise ValueError("crop_box must contain exactly 4 numbers: [x0, y0, x1, y1].")
            crop_tuple = (
                float(crop_box[0]),
                float(crop_box[1]),
                float(crop_box[2]),
                float(crop_box[3]),
            )

        cache_png = self.vault.render_cache_path(
            doc["sha256"],
            page_number=page_number,
            dpi=dpi,
            crop_box=crop_tuple,
            highlight_terms=highlight_terms,
        )
        if cache_png.is_file():
            # Fast cached hit — read PNG dimensions from IHDR header (bytes 16..24)
            header = cache_png.read_bytes()[:24]
            width_px = int.from_bytes(header[16:20], "big") if len(header) >= 24 else 0
            height_px = int.from_bytes(header[20:24], "big") if len(header) >= 24 else 0
            return {
                "document_id": doc["id"],
                "title": doc["title"],
                "png_path": str(cache_png),
                "page_number": page_number,
                "page_count": doc["page_count"],
                "dpi": dpi,
                "width_px": width_px,
                "height_px": height_px,
                "cached": True,
            }

        rendered = render_pdf_page_to_png(
            pdf_abs,
            cache_png,
            page_number=page_number,
            dpi=dpi,
            crop_box=crop_tuple,
            highlight_terms=highlight_terms,
        )
        rendered["document_id"] = doc["id"]
        rendered["title"] = doc["title"]
        rendered["cached"] = False
        return rendered
