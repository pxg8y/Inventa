"""SQLite WAL + FTS5 database engine for Inventa component & datasheet library."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import sqlite3
import zipfile
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from inventa.storage import CASVault
from inventa.units import format_si, normalize_spec_triple, parse_engineering_quantity

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS components (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL UNIQUE,
    mpn TEXT NOT NULL,
    manufacturer TEXT NOT NULL DEFAULT '',
    aliases_json TEXT NOT NULL DEFAULT '[]',
    category TEXT NOT NULL DEFAULT 'Uncategorized',
    subcategory TEXT NOT NULL DEFAULT '',
    package TEXT NOT NULL DEFAULT '',
    mounting_type TEXT NOT NULL DEFAULT '',
    pin_count INTEGER,
    lcsc_id TEXT NOT NULL DEFAULT '',
    kicad_symbol TEXT NOT NULL DEFAULT '',
    kicad_footprint TEXT NOT NULL DEFAULT '',
    lifecycle_status TEXT NOT NULL DEFAULT 'active',
    rohs_compliant INTEGER NOT NULL DEFAULT 1,
    summary TEXT NOT NULL DEFAULT '',
    tags_json TEXT NOT NULL DEFAULT '[]',
    extra_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_components_mpn ON components(mpn COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_components_lcsc ON components(lcsc_id COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_components_category ON components(category COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_components_package ON components(package COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_components_manufacturer ON components(manufacturer COLLATE NOCASE);

CREATE VIRTUAL TABLE IF NOT EXISTS components_fts USING fts5(
    mpn,
    manufacturer,
    aliases_json,
    category,
    package,
    lcsc_id,
    summary,
    tags_json,
    content='components',
    content_rowid='id',
    tokenize="unicode61 remove_diacritics 2 tokenchars '_-./'"
);

CREATE TRIGGER IF NOT EXISTS trg_components_ai AFTER INSERT ON components BEGIN
    INSERT INTO components_fts(rowid, mpn, manufacturer, aliases_json, category, package, lcsc_id, summary, tags_json)
    VALUES (new.id, new.mpn, new.manufacturer, new.aliases_json, new.category, new.package, new.lcsc_id, new.summary, new.tags_json);
END;

CREATE TRIGGER IF NOT EXISTS trg_components_ad AFTER DELETE ON components BEGIN
    INSERT INTO components_fts(components_fts, rowid, mpn, manufacturer, aliases_json, category, package, lcsc_id, summary, tags_json)
    VALUES ('delete', old.id, old.mpn, old.manufacturer, old.aliases_json, old.category, old.package, old.lcsc_id, old.summary, old.tags_json);
END;

CREATE TRIGGER IF NOT EXISTS trg_components_au AFTER UPDATE ON components BEGIN
    INSERT INTO components_fts(components_fts, rowid, mpn, manufacturer, aliases_json, category, package, lcsc_id, summary, tags_json)
    VALUES ('delete', old.id, old.mpn, old.manufacturer, old.aliases_json, old.category, old.package, old.lcsc_id, old.summary, old.tags_json);
    INSERT INTO components_fts(rowid, mpn, manufacturer, aliases_json, category, package, lcsc_id, summary, tags_json)
    VALUES (new.id, new.mpn, new.manufacturer, new.aliases_json, new.category, new.package, new.lcsc_id, new.summary, new.tags_json);
END;

CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    component_id INTEGER REFERENCES components(id) ON DELETE CASCADE,
    doc_type TEXT NOT NULL DEFAULT 'datasheet',
    title TEXT NOT NULL,
    revision TEXT NOT NULL DEFAULT '',
    language TEXT NOT NULL DEFAULT 'en',
    source_url TEXT NOT NULL DEFAULT '',
    original_filename TEXT NOT NULL DEFAULT '',
    mime_type TEXT NOT NULL DEFAULT 'application/pdf',
    sha256 TEXT NOT NULL,
    blob_relpath TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    page_count INTEGER NOT NULL DEFAULT 0,
    toc_json TEXT NOT NULL DEFAULT '[]',
    auto_hints_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_documents_component ON documents(component_id);
CREATE INDEX IF NOT EXISTS idx_documents_sha256 ON documents(sha256);
CREATE INDEX IF NOT EXISTS idx_documents_type ON documents(doc_type);

CREATE TABLE IF NOT EXISTS document_pages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page_number INTEGER NOT NULL,
    section_title TEXT NOT NULL DEFAULT '',
    text_content TEXT NOT NULL DEFAULT '',
    tables_markdown TEXT NOT NULL DEFAULT '',
    tables_json TEXT NOT NULL DEFAULT '[]',
    char_count INTEGER NOT NULL DEFAULT 0,
    has_tables INTEGER NOT NULL DEFAULT 0,
    image_count INTEGER NOT NULL DEFAULT 0,
    UNIQUE(document_id, page_number)
);

CREATE INDEX IF NOT EXISTS idx_doc_pages_doc_page ON document_pages(document_id, page_number);

CREATE VIRTUAL TABLE IF NOT EXISTS document_pages_fts USING fts5(
    section_title,
    text_content,
    tables_markdown,
    content='document_pages',
    content_rowid='id',
    tokenize="unicode61 remove_diacritics 2 tokenchars '_-./'"
);

CREATE TRIGGER IF NOT EXISTS trg_doc_pages_ai AFTER INSERT ON document_pages BEGIN
    INSERT INTO document_pages_fts(rowid, section_title, text_content, tables_markdown)
    VALUES (new.id, new.section_title, new.text_content, new.tables_markdown);
END;

CREATE TRIGGER IF NOT EXISTS trg_doc_pages_ad AFTER DELETE ON document_pages BEGIN
    INSERT INTO document_pages_fts(document_pages_fts, rowid, section_title, text_content, tables_markdown)
    VALUES ('delete', old.id, old.section_title, old.text_content, old.tables_markdown);
END;

CREATE TRIGGER IF NOT EXISTS trg_doc_pages_au AFTER UPDATE ON document_pages BEGIN
    INSERT INTO document_pages_fts(document_pages_fts, rowid, section_title, text_content, tables_markdown)
    VALUES ('delete', old.id, old.section_title, old.text_content, old.tables_markdown);
    INSERT INTO document_pages_fts(rowid, section_title, text_content, tables_markdown)
    VALUES (new.id, new.section_title, new.text_content, new.tables_markdown);
END;

CREATE TABLE IF NOT EXISTS component_specs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    component_id INTEGER NOT NULL REFERENCES components(id) ON DELETE CASCADE,
    spec_key TEXT NOT NULL,
    display_name TEXT NOT NULL,
    group_name TEXT NOT NULL DEFAULT 'Electrical Characteristics',
    min_val REAL,
    typ_val REAL,
    max_val REAL,
    text_val TEXT NOT NULL DEFAULT '',
    unit TEXT NOT NULL DEFAULT '',
    si_min REAL,
    si_typ REAL,
    si_max REAL,
    si_base_unit TEXT NOT NULL DEFAULT '',
    conditions TEXT NOT NULL DEFAULT '',
    source_document_id INTEGER REFERENCES documents(id) ON DELETE SET NULL,
    source_page INTEGER,
    verified INTEGER NOT NULL DEFAULT 1,
    UNIQUE(component_id, spec_key, conditions)
);

CREATE INDEX IF NOT EXISTS idx_specs_component ON component_specs(component_id);
CREATE INDEX IF NOT EXISTS idx_specs_key_si ON component_specs(spec_key, si_typ, si_min, si_max);

CREATE TABLE IF NOT EXISTS component_pins (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    component_id INTEGER NOT NULL REFERENCES components(id) ON DELETE CASCADE,
    pin_number TEXT NOT NULL,
    pin_name TEXT NOT NULL,
    electrical_type TEXT NOT NULL DEFAULT 'unspecified',
    alternate_functions_json TEXT NOT NULL DEFAULT '[]',
    voltage_max_v REAL,
    required_external TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    source_document_id INTEGER REFERENCES documents(id) ON DELETE SET NULL,
    source_page INTEGER,
    UNIQUE(component_id, pin_number)
);

CREATE INDEX IF NOT EXISTS idx_pins_component ON component_pins(component_id);
CREATE INDEX IF NOT EXISTS idx_pins_name ON component_pins(pin_name COLLATE NOCASE);

CREATE TABLE IF NOT EXISTS design_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    component_id INTEGER NOT NULL REFERENCES components(id) ON DELETE CASCADE,
    note_type TEXT NOT NULL DEFAULT 'application',
    severity TEXT NOT NULL DEFAULT 'important',
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    source_document_id INTEGER REFERENCES documents(id) ON DELETE SET NULL,
    source_page INTEGER,
    created_at TEXT NOT NULL,
    UNIQUE(component_id, note_type, title)
);

CREATE INDEX IF NOT EXISTS idx_notes_component ON design_notes(component_id, severity);

CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS project_bom_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    component_id INTEGER NOT NULL REFERENCES components(id) ON DELETE CASCADE,
    refdes TEXT NOT NULL DEFAULT '',
    quantity INTEGER NOT NULL DEFAULT 1,
    dnp INTEGER NOT NULL DEFAULT 0,
    notes TEXT NOT NULL DEFAULT '',
    UNIQUE(project_id, component_id, refdes)
);

CREATE INDEX IF NOT EXISTS idx_bom_project ON project_bom_items(project_id);
"""

_SLUG_CLEAN_RE = re.compile(r"[^a-z0-9]+")
_FTS_TOKEN_RE = re.compile(r'"([^"]+)"|([A-Za-z0-9_\-./]+)')


def utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def slugify(text: str) -> str:
    cleaned = _SLUG_CLEAN_RE.sub("-", (text or "").strip().lower()).strip("-")
    return cleaned or "part"


def normalize_spec_key(raw: str) -> str:
    cleaned = re.sub(r"[^a-z0-9_]+", "_", (raw or "").strip().lower()).strip("_")
    return cleaned or "parameter"


def build_fts5_query(raw_query: str) -> str:
    """Compile arbitrary user text into a syntax-safe FTS5 match expression."""
    tokens: list[str] = []
    for quoted, word in _FTS_TOKEN_RE.findall(raw_query or ""):
        if quoted:
            safe_q = quoted.replace('"', '""').strip()
            if safe_q:
                tokens.append(f'"{safe_q}"')
        elif word:
            upper = word.upper()
            if upper in {"AND", "OR", "NOT"} and tokens:
                tokens.append(upper)
                continue
            safe_w = word.replace('"', '""').strip(".-/")
            if safe_w:
                if len(safe_w) >= 3 and not any(ch in safe_w for ch in "-./"):
                    tokens.append(f'"{safe_w}"*')
                else:
                    tokens.append(f'"{safe_w}"')

    while tokens and tokens[-1] in {"AND", "OR", "NOT"}:
        tokens.pop()
    if not tokens:
        return ""
    # Join adjacent terms with implicit AND unless explicit boolean operator exists
    parts: list[str] = []
    for tok in tokens:
        if tok in {"AND", "OR", "NOT"}:
            parts.append(tok)
        else:
            if parts and parts[-1] not in {"AND", "OR", "NOT"}:
                parts.append("AND")
            parts.append(tok)
    return " ".join(parts)


def _pin_sort_key(pin_row: dict[str, Any]) -> tuple[int, int, str]:
    raw = str(pin_row.get("pin_number", "")).strip()
    if raw.isdigit():
        return (0, int(raw), raw)
    m = re.match(r"^([A-Za-z]+)(\d+)$", raw)
    if m:
        return (1, int(m.group(2)), m.group(1).upper())
    return (2, 999999, raw.upper())


def _severity_rank(sev: str) -> int:
    return {"critical": 0, "important": 1, "tip": 2}.get(sev.lower(), 3)


def _row_to_component(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    data["aliases"] = json.loads(data.pop("aliases_json", "[]") or "[]")
    data["tags"] = json.loads(data.pop("tags_json", "[]") or "[]")
    data["extra"] = json.loads(data.pop("extra_json", "{}") or "{}")
    data["rohs_compliant"] = bool(data.get("rohs_compliant", 1))
    return data


def _row_to_document(row: sqlite3.Row, *, include_toc: bool = True) -> dict[str, Any]:
    data = dict(row)
    toc = json.loads(data.pop("toc_json", "[]") or "[]")
    hints = json.loads(data.pop("auto_hints_json", "{}") or "{}")
    if include_toc:
        data["toc"] = toc
    else:
        data["toc_entries"] = len(toc)
    data["auto_hints"] = hints
    return data


class InventaDB:
    """High-concurrency SQLite WAL + FTS5 repository for Inventa."""

    def __init__(self, db_path: Path, vault: CASVault) -> None:
        self.db_path = db_path.resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.vault = vault
        self._init_schema()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.execute("PRAGMA synchronous = NORMAL;")
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute("PRAGMA busy_timeout = 10000;")
            conn.execute("PRAGMA temp_store = MEMORY;")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(SCHEMA_SQL)
            conn.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES ('schema_version', '1.0.0')"
            )

    # ------------------------------------------------------------------
    # Component CRUD & Resolution
    # ------------------------------------------------------------------
    def resolve_component(
        self,
        identifier: str | int,
        *,
        conn: sqlite3.Connection | None = None,
    ) -> dict[str, Any] | None:
        """Resolve a component by integer ID, slug, MPN, LCSC ID, or alias."""
        if conn is not None:
            return self._resolve_component_conn(conn, identifier)
        with self.connect() as c:
            return self._resolve_component_conn(c, identifier)

    def _resolve_component_conn(
        self, conn: sqlite3.Connection, identifier: str | int
    ) -> dict[str, Any] | None:
        if isinstance(identifier, int) or (
            isinstance(identifier, str) and identifier.strip().isdigit()
        ):
            row = conn.execute(
                "SELECT * FROM components WHERE id = ?", (int(identifier),)
            ).fetchone()
            if row:
                return _row_to_component(row)

        ident_s = str(identifier or "").strip()
        if not ident_s:
            return None

        row = conn.execute(
            """
            SELECT * FROM components
            WHERE slug = ?
               OR mpn = ? COLLATE NOCASE
               OR (lcsc_id != '' AND lcsc_id = ? COLLATE NOCASE)
            ORDER BY id ASC
            LIMIT 1
            """,
            (slugify(ident_s), ident_s, ident_s),
        ).fetchone()
        if row:
            return _row_to_component(row)

        # Fallback check against aliases_json
        like_pat = f'%"{ident_s.lower()}"%'
        row = conn.execute(
            "SELECT * FROM components WHERE lower(aliases_json) LIKE ? LIMIT 1",
            (like_pat,),
        ).fetchone()
        return _row_to_component(row) if row else None

    def upsert_component(
        self,
        *,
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
        lifecycle_status: str = "",
        rohs_compliant: bool | None = None,
        summary: str = "",
        tags: list[str] | None = None,
        extra: dict[str, Any] | None = None,
        slug: str = "",
    ) -> dict[str, Any]:
        """Create or update a component record, merging aliases, tags, and extra metadata."""
        mpn_clean = (mpn or "").strip()
        if not mpn_clean:
            raise ValueError("mpn is required.")

        now = utc_now_iso()
        lcsc_clean = (lcsc_id or "").strip().upper()

        with self.connect() as conn:
            existing = self._resolve_component_conn(conn, slug or mpn_clean)
            if existing is None and lcsc_clean:
                existing = self._resolve_component_conn(conn, lcsc_clean)

            if existing is None:
                base_slug = slugify(slug or mpn_clean)
                final_slug = self._unique_slug(conn, "components", base_slug)
                clean_aliases = sorted({a.strip() for a in (aliases or []) if a and a.strip()})
                clean_tags = sorted({t.strip().lower() for t in (tags or []) if t and t.strip()})
                cur = conn.execute(
                    """
                    INSERT INTO components (
                        slug, mpn, manufacturer, aliases_json, category, subcategory,
                        package, mounting_type, pin_count, lcsc_id, kicad_symbol,
                        kicad_footprint, lifecycle_status, rohs_compliant, summary,
                        tags_json, extra_json, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        final_slug,
                        mpn_clean,
                        manufacturer.strip(),
                        json.dumps(clean_aliases),
                        (category or "Uncategorized").strip(),
                        subcategory.strip(),
                        package.strip(),
                        mounting_type.strip(),
                        pin_count,
                        lcsc_clean,
                        kicad_symbol.strip(),
                        kicad_footprint.strip(),
                        (lifecycle_status or "active").strip(),
                        1 if (rohs_compliant is None or rohs_compliant) else 0,
                        summary.strip(),
                        json.dumps(clean_tags),
                        json.dumps(extra or {}),
                        now,
                        now,
                    ),
                )
                comp_id = int(cur.lastrowid or 0)
            else:
                comp_id = int(existing["id"])
                merged_aliases = sorted(
                    {
                        *existing["aliases"],
                        *(a.strip() for a in (aliases or []) if a and a.strip()),
                    }
                    - {mpn_clean}
                )
                merged_tags = sorted(
                    {
                        *existing["tags"],
                        *(t.strip().lower() for t in (tags or []) if t and t.strip()),
                    }
                )
                merged_extra = {**existing["extra"], **(extra or {})}
                new_cat = category.strip() if category.strip() else existing["category"]
                if existing["category"] == "Uncategorized" and category.strip():
                    new_cat = category.strip()

                conn.execute(
                    """
                    UPDATE components SET
                        mpn = ?,
                        manufacturer = ?,
                        aliases_json = ?,
                        category = ?,
                        subcategory = ?,
                        package = ?,
                        mounting_type = ?,
                        pin_count = ?,
                        lcsc_id = ?,
                        kicad_symbol = ?,
                        kicad_footprint = ?,
                        lifecycle_status = ?,
                        rohs_compliant = ?,
                        summary = ?,
                        tags_json = ?,
                        extra_json = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        mpn_clean or existing["mpn"],
                        manufacturer.strip() or existing["manufacturer"],
                        json.dumps(merged_aliases),
                        new_cat,
                        subcategory.strip() or existing["subcategory"],
                        package.strip() or existing["package"],
                        mounting_type.strip() or existing["mounting_type"],
                        pin_count if pin_count is not None else existing["pin_count"],
                        lcsc_clean or existing["lcsc_id"],
                        kicad_symbol.strip() or existing["kicad_symbol"],
                        kicad_footprint.strip() or existing["kicad_footprint"],
                        lifecycle_status.strip() or existing["lifecycle_status"],
                        (
                            (1 if rohs_compliant else 0)
                            if rohs_compliant is not None
                            else (1 if existing["rohs_compliant"] else 0)
                        ),
                        summary.strip() or existing["summary"],
                        json.dumps(merged_tags),
                        json.dumps(merged_extra),
                        now,
                        comp_id,
                    ),
                )

            row = conn.execute("SELECT * FROM components WHERE id = ?", (comp_id,)).fetchone()
            if row is None:
                raise RuntimeError(f"Failed to load persisted component id={comp_id}")
            return _row_to_component(row)

    def _unique_slug(self, conn: sqlite3.Connection, table: str, base_slug: str) -> str:
        if table not in {"components", "projects"}:
            raise ValueError("Invalid table for slug generation.")
        candidate = base_slug
        idx = 2
        query = (
            "SELECT 1 FROM components WHERE slug = ?"
            if table == "components"
            else "SELECT 1 FROM projects WHERE slug = ?"
        )
        while conn.execute(query, (candidate,)).fetchone() is not None:
            candidate = f"{base_slug}-{idx}"
            idx += 1
        return candidate

    def list_components(
        self,
        *,
        category: str = "",
        package: str = "",
        manufacturer: str = "",
        lifecycle_status: str = "",
        tag: str = "",
        limit: int = 100,
        offset: int = 0,
    ) -> dict[str, Any]:
        """List components with summary counts of documents, specs, pins, and notes."""
        cat = category.strip()
        pkg = package.strip()
        pkg_like = f"%{pkg}%"
        mfg = manufacturer.strip()
        mfg_like = f"%{mfg}%"
        life = lifecycle_status.strip()
        tg = tag.strip().lower()
        tg_like = f'%"{tg}"%'
        filter_params = (cat, cat, pkg, pkg_like, mfg, mfg_like, life, life, tg, tg_like)

        capped_limit = max(1, min(int(limit), 500))
        capped_offset = max(0, int(offset))

        with self.connect() as conn:
            total = int(
                conn.execute(
                    """
                    SELECT COUNT(*) FROM components c
                    WHERE (? = '' OR c.category = ? COLLATE NOCASE)
                      AND (? = '' OR c.package LIKE ?)
                      AND (? = '' OR c.manufacturer LIKE ?)
                      AND (? = '' OR c.lifecycle_status = ? COLLATE NOCASE)
                      AND (? = '' OR lower(c.tags_json) LIKE ?)
                    """,
                    filter_params,
                ).fetchone()[0]
            )
            rows = conn.execute(
                """
                SELECT
                    c.*,
                    (SELECT COUNT(*) FROM documents d WHERE d.component_id = c.id) AS doc_count,
                    (SELECT COUNT(*) FROM component_specs s WHERE s.component_id = c.id) AS spec_count,
                    (SELECT COUNT(*) FROM component_pins p WHERE p.component_id = c.id) AS pin_count_db,
                    (SELECT COUNT(*) FROM design_notes n WHERE n.component_id = c.id) AS note_count
                FROM components c
                WHERE (? = '' OR c.category = ? COLLATE NOCASE)
                  AND (? = '' OR c.package LIKE ?)
                  AND (? = '' OR c.manufacturer LIKE ?)
                  AND (? = '' OR c.lifecycle_status = ? COLLATE NOCASE)
                  AND (? = '' OR lower(c.tags_json) LIKE ?)
                ORDER BY c.updated_at DESC, c.id DESC
                LIMIT ? OFFSET ?
                """,
                (*filter_params, capped_limit, capped_offset),
            ).fetchall()

        items = []
        for r in rows:
            comp = _row_to_component(r)
            comp["counts"] = {
                "documents": comp.pop("doc_count", 0),
                "specs": comp.pop("spec_count", 0),
                "pins": comp.pop("pin_count_db", 0),
                "design_notes": comp.pop("note_count", 0),
            }
            items.append(comp)
        return {"total": total, "limit": capped_limit, "offset": capped_offset, "items": items}

    # ------------------------------------------------------------------
    # Document & Page Indexing
    # ------------------------------------------------------------------
    def store_indexed_document(
        self,
        *,
        component_id: int | None,
        doc_type: str,
        title: str,
        revision: str,
        language: str,
        source_url: str,
        original_filename: str,
        mime_type: str,
        sha256: str,
        blob_relpath: str,
        size_bytes: int,
        page_count: int,
        toc: list[dict[str, Any]],
        auto_hints: dict[str, Any],
        pages: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Atomically persist document metadata and all extracted FTS5 pages."""
        now = utc_now_iso()
        with self.connect() as conn:
            existing = conn.execute(
                """
                SELECT * FROM documents
                WHERE sha256 = ? AND COALESCE(component_id, -1) = COALESCE(?, -1)
                LIMIT 1
                """,
                (sha256, component_id),
            ).fetchone()

            if existing is not None:
                doc_id = int(existing["id"])
                conn.execute(
                    """
                    UPDATE documents SET
                        doc_type = ?,
                        title = ?,
                        revision = ?,
                        source_url = CASE WHEN ? != '' THEN ? ELSE source_url END,
                        toc_json = ?,
                        auto_hints_json = ?
                    WHERE id = ?
                    """,
                    (
                        doc_type or existing["doc_type"],
                        title or existing["title"],
                        revision or existing["revision"],
                        source_url,
                        source_url,
                        json.dumps(toc),
                        json.dumps(auto_hints),
                        doc_id,
                    ),
                )
                row = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
                if row is None:
                    raise RuntimeError(f"Failed to reload deduplicated document id={doc_id}")
                result = _row_to_document(row)
                result["deduplicated"] = True
                return result

            cur = conn.execute(
                """
                INSERT INTO documents (
                    component_id, doc_type, title, revision, language, source_url,
                    original_filename, mime_type, sha256, blob_relpath, size_bytes,
                    page_count, toc_json, auto_hints_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    component_id,
                    (doc_type or "datasheet").strip(),
                    title.strip() or original_filename or "Datasheet",
                    revision.strip(),
                    (language or "en").strip(),
                    source_url.strip(),
                    original_filename.strip(),
                    mime_type,
                    sha256,
                    blob_relpath,
                    size_bytes,
                    page_count,
                    json.dumps(toc),
                    json.dumps(auto_hints),
                    now,
                ),
            )
            doc_id = int(cur.lastrowid or 0)

            for pg in pages:
                tables_list = pg.get("tables", [])
                conn.execute(
                    """
                    INSERT INTO document_pages (
                        document_id, page_number, section_title, text_content,
                        tables_markdown, tables_json, char_count, has_tables, image_count
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        doc_id,
                        int(pg["page_number"]),
                        str(pg.get("section_title", "")),
                        str(pg.get("text_content", "")),
                        str(pg.get("tables_markdown", "")),
                        json.dumps(tables_list),
                        len(str(pg.get("text_content", ""))),
                        1 if tables_list else 0,
                        int(pg.get("image_count", 0)),
                    ),
                )

            if component_id is not None:
                conn.execute(
                    "UPDATE components SET updated_at = ? WHERE id = ?",
                    (now, component_id),
                )

            row = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
            if row is None:
                raise RuntimeError(f"Failed to reload inserted document id={doc_id}")
            result = _row_to_document(row)
            result["deduplicated"] = False
            return result

    def get_document(self, document_id: int) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT d.*, c.mpn AS component_mpn, c.slug AS component_slug
                FROM documents d
                LEFT JOIN components c ON c.id = d.component_id
                WHERE d.id = ?
                """,
                (int(document_id),),
            ).fetchone()
            if not row:
                return None
            doc = _row_to_document(row, include_toc=True)
            page_summary = conn.execute(
                """
                SELECT page_number, section_title, char_count, has_tables, image_count
                FROM document_pages
                WHERE document_id = ?
                ORDER BY page_number ASC
                """,
                (int(document_id),),
            ).fetchall()
            doc["pages_index"] = [dict(p) for p in page_summary]
            return doc

    def read_document_pages(
        self,
        document_id: int,
        *,
        start_page: int | None = None,
        end_page: int | None = None,
        section_query: str = "",
        include_tables: bool = True,
        max_pages: int = 15,
    ) -> dict[str, Any]:
        """Read extracted text & Markdown tables from specific pages or matching sections."""
        with self.connect() as conn:
            doc_row = conn.execute(
                "SELECT * FROM documents WHERE id = ?", (int(document_id),)
            ).fetchone()
            if not doc_row:
                raise ValueError(f"Document {document_id} not found.")
            doc = _row_to_document(doc_row, include_toc=True)
            total_pages = max(1, int(doc["page_count"] or 1))

            if section_query.strip() and start_page is None:
                q_low = section_query.strip().lower()
                # Check TOC first for exact section start/end range
                toc = doc.get("toc", [])
                matched_start: int | None = None
                matched_end: int | None = None
                for idx, entry in enumerate(toc):
                    if q_low in str(entry.get("title", "")).lower():
                        matched_start = int(entry.get("page", 1))
                        lvl = int(entry.get("level", 1))
                        for nxt in toc[idx + 1 :]:
                            if int(nxt.get("level", 1)) <= lvl:
                                matched_end = max(
                                    matched_start, int(nxt.get("page", matched_start))
                                )
                                break
                        if matched_end is None:
                            matched_end = min(total_pages, matched_start + 4)
                        break

                if matched_start is not None:
                    start_page = matched_start
                    end_page = matched_end
                else:
                    fts_q = build_fts5_query(section_query)
                    hit = conn.execute(
                        """
                        SELECT dp.page_number
                        FROM document_pages_fts f
                        JOIN document_pages dp ON dp.id = f.rowid
                        WHERE dp.document_id = ? AND document_pages_fts MATCH ?
                        ORDER BY bm25(document_pages_fts, 4.0, 1.0, 2.0) ASC
                        LIMIT 1
                        """,
                        (int(document_id), fts_q),
                    ).fetchone()
                    start_page = int(hit["page_number"]) if hit else 1
                    end_page = min(total_pages, start_page + 2)

            s_page = max(1, int(start_page or 1))
            e_page = min(total_pages, int(end_page or min(total_pages, s_page + 4)))
            if e_page < s_page:
                e_page = s_page
            if (e_page - s_page + 1) > max_pages:
                e_page = s_page + max_pages - 1

            rows = conn.execute(
                """
                SELECT page_number, section_title, text_content, tables_markdown,
                       char_count, has_tables, image_count
                FROM document_pages
                WHERE document_id = ? AND page_number BETWEEN ? AND ?
                ORDER BY page_number ASC
                """,
                (int(document_id), s_page, e_page),
            ).fetchall()

        pages_out = []
        for r in rows:
            item = dict(r)
            if not include_tables:
                item.pop("tables_markdown", None)
            pages_out.append(item)

        return {
            "document_id": int(document_id),
            "title": doc["title"],
            "page_count": doc["page_count"],
            "start_page": s_page,
            "end_page": e_page,
            "pages": pages_out,
        }

    # ------------------------------------------------------------------
    # Specs, Pinout & Design Notes
    # ------------------------------------------------------------------
    def upsert_specs(self, component_id: int, specs: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Batch upsert normalized parametric specifications for a component."""
        now = utc_now_iso()
        with self.connect() as conn:
            for item in specs:
                s_key = normalize_spec_key(
                    str(item.get("spec_key") or item.get("display_name") or "")
                )
                d_name = str(item.get("display_name") or s_key).strip()
                g_name = str(item.get("group_name") or "Electrical Characteristics").strip()
                min_v = float(item["min_val"]) if item.get("min_val") is not None else None
                typ_v = float(item["typ_val"]) if item.get("typ_val") is not None else None
                max_v = float(item["max_val"]) if item.get("max_val") is not None else None
                unit = str(item.get("unit") or "").strip()
                text_val = str(item.get("text_val") or "").strip()
                cond = str(item.get("conditions") or "").strip()
                src_doc = (
                    int(item["source_document_id"]) if item.get("source_document_id") else None
                )
                src_page = int(item["source_page"]) if item.get("source_page") else None
                verified = 1 if item.get("verified", True) else 0

                norm = normalize_spec_triple(min_v, typ_v, max_v, unit=unit, text_val=text_val)

                conn.execute(
                    """
                    INSERT INTO component_specs (
                        component_id, spec_key, display_name, group_name,
                        min_val, typ_val, max_val, text_val, unit,
                        si_min, si_typ, si_max, si_base_unit,
                        conditions, source_document_id, source_page, verified
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(component_id, spec_key, conditions) DO UPDATE SET
                        display_name = excluded.display_name,
                        group_name = excluded.group_name,
                        min_val = excluded.min_val,
                        typ_val = excluded.typ_val,
                        max_val = excluded.max_val,
                        text_val = excluded.text_val,
                        unit = excluded.unit,
                        si_min = excluded.si_min,
                        si_typ = excluded.si_typ,
                        si_max = excluded.si_max,
                        si_base_unit = excluded.si_base_unit,
                        source_document_id = COALESCE(excluded.source_document_id, component_specs.source_document_id),
                        source_page = COALESCE(excluded.source_page, component_specs.source_page),
                        verified = excluded.verified
                    """,
                    (
                        component_id,
                        s_key,
                        d_name,
                        g_name,
                        min_v,
                        typ_v,
                        max_v,
                        text_val,
                        unit,
                        norm.si_min,
                        norm.si_typ,
                        norm.si_max,
                        norm.si_base_unit,
                        cond,
                        src_doc,
                        src_page,
                        verified,
                    ),
                )
            conn.execute("UPDATE components SET updated_at = ? WHERE id = ?", (now, component_id))
            rows = conn.execute(
                "SELECT * FROM component_specs WHERE component_id = ? ORDER BY group_name, spec_key",
                (component_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def upsert_pins(self, component_id: int, pins: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Batch upsert structured pin definitions for a component."""
        now = utc_now_iso()
        with self.connect() as conn:
            for item in pins:
                p_num = str(item.get("pin_number", "")).strip()
                p_name = str(item.get("pin_name", "")).strip()
                if not p_num or not p_name:
                    continue
                alt_funcs = item.get("alternate_functions") or []
                if isinstance(alt_funcs, str):
                    alt_funcs = [s.strip() for s in alt_funcs.split(",") if s.strip()]
                v_max = (
                    float(item["voltage_max_v"]) if item.get("voltage_max_v") is not None else None
                )
                src_doc = (
                    int(item["source_document_id"]) if item.get("source_document_id") else None
                )
                src_page = int(item["source_page"]) if item.get("source_page") else None

                conn.execute(
                    """
                    INSERT INTO component_pins (
                        component_id, pin_number, pin_name, electrical_type,
                        alternate_functions_json, voltage_max_v, required_external,
                        description, source_document_id, source_page
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(component_id, pin_number) DO UPDATE SET
                        pin_name = excluded.pin_name,
                        electrical_type = excluded.electrical_type,
                        alternate_functions_json = excluded.alternate_functions_json,
                        voltage_max_v = COALESCE(excluded.voltage_max_v, component_pins.voltage_max_v),
                        required_external = CASE
                            WHEN excluded.required_external != '' THEN excluded.required_external
                            ELSE component_pins.required_external
                        END,
                        description = CASE
                            WHEN excluded.description != '' THEN excluded.description
                            ELSE component_pins.description
                        END,
                        source_document_id = COALESCE(excluded.source_document_id, component_pins.source_document_id),
                        source_page = COALESCE(excluded.source_page, component_pins.source_page)
                    """,
                    (
                        component_id,
                        p_num,
                        p_name,
                        str(item.get("electrical_type") or "unspecified").strip(),
                        json.dumps(list(alt_funcs)),
                        v_max,
                        str(item.get("required_external") or "").strip(),
                        str(item.get("description") or "").strip(),
                        src_doc,
                        src_page,
                    ),
                )
            conn.execute("UPDATE components SET updated_at = ? WHERE id = ?", (now, component_id))
            rows = conn.execute(
                "SELECT * FROM component_pins WHERE component_id = ?", (component_id,)
            ).fetchall()

        result = []
        for r in rows:
            d = dict(r)
            d["alternate_functions"] = json.loads(d.pop("alternate_functions_json", "[]") or "[]")
            result.append(d)
        result.sort(key=_pin_sort_key)
        return result

    def add_design_notes(
        self, component_id: int, notes: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Batch upsert design notes, application checklists, strapping rules, or errata."""
        now = utc_now_iso()
        with self.connect() as conn:
            for item in notes:
                title = str(item.get("title", "")).strip()
                content = str(item.get("content", "")).strip()
                if not title or not content:
                    continue
                n_type = str(item.get("note_type") or "application").strip().lower()
                sev = str(item.get("severity") or "important").strip().lower()
                if sev not in {"critical", "important", "tip"}:
                    sev = "important"
                src_doc = (
                    int(item["source_document_id"]) if item.get("source_document_id") else None
                )
                src_page = int(item["source_page"]) if item.get("source_page") else None

                conn.execute(
                    """
                    INSERT INTO design_notes (
                        component_id, note_type, severity, title, content,
                        source_document_id, source_page, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(component_id, note_type, title) DO UPDATE SET
                        severity = excluded.severity,
                        content = excluded.content,
                        source_document_id = COALESCE(excluded.source_document_id, design_notes.source_document_id),
                        source_page = COALESCE(excluded.source_page, design_notes.source_page)
                    """,
                    (component_id, n_type, sev, title, content, src_doc, src_page, now),
                )
            conn.execute("UPDATE components SET updated_at = ? WHERE id = ?", (now, component_id))
            rows = conn.execute(
                "SELECT * FROM design_notes WHERE component_id = ?", (component_id,)
            ).fetchall()

        out = [dict(r) for r in rows]
        out.sort(key=lambda n: (_severity_rank(n["severity"]), n["note_type"], n["id"]))
        return out

    def get_component_dossier(self, identifier: str | int) -> dict[str, Any] | None:
        """Load the complete engineering dossier for a component."""
        with self.connect() as conn:
            comp = self._resolve_component_conn(conn, identifier)
            if comp is None:
                return None
            cid = int(comp["id"])

            doc_rows = conn.execute(
                "SELECT * FROM documents WHERE component_id = ? ORDER BY id ASC", (cid,)
            ).fetchall()
            spec_rows = conn.execute(
                "SELECT * FROM component_specs WHERE component_id = ? ORDER BY group_name, spec_key",
                (cid,),
            ).fetchall()
            pin_rows = conn.execute(
                "SELECT * FROM component_pins WHERE component_id = ?", (cid,)
            ).fetchall()
            note_rows = conn.execute(
                "SELECT * FROM design_notes WHERE component_id = ?", (cid,)
            ).fetchall()

        pins = []
        for r in pin_rows:
            d = dict(r)
            d["alternate_functions"] = json.loads(d.pop("alternate_functions_json", "[]") or "[]")
            pins.append(d)
        pins.sort(key=_pin_sort_key)

        notes = [dict(r) for r in note_rows]
        notes.sort(key=lambda n: (_severity_rank(n["severity"]), n["note_type"], n["id"]))

        specs = [dict(r) for r in spec_rows]
        for s in specs:
            rep = (
                s["si_typ"]
                if s["si_typ"] is not None
                else (s["si_max"] if s["si_max"] is not None else s["si_min"])
            )
            s["si_formatted"] = format_si(rep, s["si_base_unit"]) if rep is not None else ""

        comp["documents"] = [_row_to_document(r, include_toc=True) for r in doc_rows]
        comp["specs"] = specs
        comp["pins"] = pins
        comp["design_notes"] = notes
        return comp

    # ------------------------------------------------------------------
    # Full-Text Search & Parametric Filtering
    # ------------------------------------------------------------------
    def search_library(
        self,
        query: str,
        *,
        scope: str = "all",
        component_identifier: str | int | None = None,
        category: str = "",
        limit: int = 20,
    ) -> dict[str, Any]:
        """Hybrid search across component catalog, structured specs/pins/notes, and datasheet pages."""
        fts_query = build_fts5_query(query)
        capped = max(1, min(int(limit), 100))
        comp_hits: list[dict[str, Any]] = []
        page_hits: list[dict[str, Any]] = []
        spec_pin_hits: list[dict[str, Any]] = []

        with self.connect() as conn:
            filter_cid: int | None = None
            if component_identifier is not None and str(component_identifier).strip():
                resolved = self._resolve_component_conn(conn, component_identifier)
                if resolved is None:
                    return {
                        "query": query,
                        "fts_query": fts_query,
                        "components": [],
                        "datasheet_pages": [],
                        "specs_and_pins": [],
                    }
                filter_cid = int(resolved["id"])

            if fts_query and scope in {"all", "components"}:
                comp_sql = """
                    SELECT c.*, bm25(components_fts, 8.0, 4.0, 5.0, 3.0, 3.0, 8.0, 2.0, 3.0) AS score
                    FROM components_fts f
                    JOIN components c ON c.id = f.rowid
                    WHERE components_fts MATCH ?
                """
                c_params: list[Any] = [fts_query]
                if filter_cid is not None:
                    comp_sql += " AND c.id = ?"
                    c_params.append(filter_cid)
                if category.strip():
                    comp_sql += " AND c.category = ? COLLATE NOCASE"
                    c_params.append(category.strip())
                comp_sql += " ORDER BY score ASC LIMIT ?"
                c_params.append(capped)
                for r in conn.execute(comp_sql, c_params).fetchall():
                    item = _row_to_component(r)
                    comp_hits.append(item)

            if fts_query and scope in {"all", "pages"}:
                page_sql = """
                    SELECT
                        dp.document_id,
                        dp.page_number,
                        dp.section_title,
                        dp.has_tables,
                        dp.image_count,
                        d.title AS document_title,
                        d.doc_type,
                        d.component_id,
                        c.mpn AS component_mpn,
                        c.slug AS component_slug,
                        c.category AS component_category,
                        snippet(document_pages_fts, 1, '«', '»', ' … ', 28) AS text_snippet,
                        snippet(document_pages_fts, 2, '«', '»', ' … ', 24) AS table_snippet,
                        bm25(document_pages_fts, 4.0, 1.0, 2.5) AS score
                    FROM document_pages_fts f
                    JOIN document_pages dp ON dp.id = f.rowid
                    JOIN documents d ON d.id = dp.document_id
                    LEFT JOIN components c ON c.id = d.component_id
                    WHERE document_pages_fts MATCH ?
                """
                p_params: list[Any] = [fts_query]
                if filter_cid is not None:
                    page_sql += " AND d.component_id = ?"
                    p_params.append(filter_cid)
                if category.strip():
                    page_sql += " AND c.category = ? COLLATE NOCASE"
                    p_params.append(category.strip())
                page_sql += " ORDER BY score ASC LIMIT ?"
                p_params.append(capped)
                page_hits = [dict(r) for r in conn.execute(page_sql, p_params).fetchall()]

            if query.strip() and scope in {"all", "specs"}:
                like_q = f"%{query.strip()}%"
                for r in conn.execute(
                    """
                    SELECT 'spec' AS kind, c.mpn, c.slug, s.spec_key AS key_name,
                           s.display_name AS label, s.typ_val, s.min_val, s.max_val,
                           s.unit, s.text_val, s.source_page
                    FROM component_specs s
                    JOIN components c ON c.id = s.component_id
                    WHERE (s.spec_key LIKE ? OR s.display_name LIKE ? OR s.text_val LIKE ?)
                      AND (? IS NULL OR c.id = ?)
                    LIMIT ?
                    """,
                    (like_q, like_q, like_q, filter_cid, filter_cid, capped),
                ).fetchall():
                    spec_pin_hits.append(dict(r))

                for r in conn.execute(
                    """
                    SELECT 'pin' AS kind, c.mpn, c.slug, p.pin_number AS key_name,
                           p.pin_name AS label, p.electrical_type, p.alternate_functions_json,
                           p.required_external, p.description, p.source_page
                    FROM component_pins p
                    JOIN components c ON c.id = p.component_id
                    WHERE (p.pin_name LIKE ? OR p.alternate_functions_json LIKE ?
                           OR p.description LIKE ? OR p.required_external LIKE ?)
                      AND (? IS NULL OR c.id = ?)
                    LIMIT ?
                    """,
                    (like_q, like_q, like_q, like_q, filter_cid, filter_cid, capped),
                ).fetchall():
                    d = dict(r)
                    d["alternate_functions"] = json.loads(
                        d.pop("alternate_functions_json", "[]") or "[]"
                    )
                    spec_pin_hits.append(d)

        return {
            "query": query,
            "fts_query": fts_query,
            "components": comp_hits,
            "datasheet_pages": page_hits,
            "specs_and_pins": spec_pin_hits,
        }

    def filter_components_by_specs(
        self,
        *,
        constraints: list[dict[str, Any]] | None = None,
        category: str = "",
        package: str = "",
        manufacturer: str = "",
        mounting_type: str = "",
        rohs_only: bool = False,
        has_lcsc: bool = False,
        limit: int = 50,
    ) -> dict[str, Any]:
        """Filter components by metadata and SI-normalized numeric specification constraints."""
        cat = category.strip()
        pkg = package.strip()
        pkg_like = f"%{pkg}%"
        mfg = manufacturer.strip()
        mfg_like = f"%{mfg}%"
        mnt = mounting_type.strip()
        rohs_flag = 1 if rohs_only else 0
        lcsc_flag = 1 if has_lcsc else 0
        capped = max(1, min(int(limit), 200))

        normalized_constraints: list[dict[str, Any]] = []
        for raw_c in constraints or []:
            s_key = normalize_spec_key(str(raw_c.get("spec_key", "")))
            op = str(raw_c.get("op", "=")).strip().lower()
            raw_val = raw_c.get("value")
            parsed = parse_engineering_quantity(str(raw_val) if raw_val is not None else "")
            if parsed.si_value is None:
                raise ValueError(f"Could not parse numeric/unit value {raw_val!r} for {s_key!r}.")
            if op not in {"covers", ">=", ">", "<=", "<", "=", "=="}:
                raise ValueError(
                    f"Unsupported operator {op!r}; use '>=', '<=', '>', '<', '=', or 'covers'."
                )
            normalized_constraints.append(
                {
                    "spec_key": s_key,
                    "op": op,
                    "input": raw_val,
                    "si_value": parsed.si_value,
                    "si_base_unit": parsed.si_base_unit,
                }
            )

        with self.connect() as conn:
            allowed_ids: set[int] | None = None
            for nc in normalized_constraints:
                s_key = nc["spec_key"]
                op = nc["op"]
                target_si = float(nc["si_value"])

                if op == "covers":
                    c_rows = conn.execute(
                        """
                        SELECT DISTINCT component_id FROM component_specs
                        WHERE spec_key = ?
                          AND COALESCE(si_min, si_typ, si_max) <= ?
                          AND COALESCE(si_max, si_typ, si_min) >= ?
                        """,
                        (s_key, target_si, target_si),
                    ).fetchall()
                elif op == ">=":
                    c_rows = conn.execute(
                        """
                        SELECT DISTINCT component_id FROM component_specs
                        WHERE spec_key = ? AND COALESCE(si_max, si_typ, si_min) >= ?
                        """,
                        (s_key, target_si),
                    ).fetchall()
                elif op == ">":
                    c_rows = conn.execute(
                        """
                        SELECT DISTINCT component_id FROM component_specs
                        WHERE spec_key = ? AND COALESCE(si_max, si_typ, si_min) > ?
                        """,
                        (s_key, target_si),
                    ).fetchall()
                elif op == "<=":
                    c_rows = conn.execute(
                        """
                        SELECT DISTINCT component_id FROM component_specs
                        WHERE spec_key = ? AND COALESCE(si_typ, si_max, si_min) <= ?
                        """,
                        (s_key, target_si),
                    ).fetchall()
                elif op == "<":
                    c_rows = conn.execute(
                        """
                        SELECT DISTINCT component_id FROM component_specs
                        WHERE spec_key = ? AND COALESCE(si_typ, si_max, si_min) < ?
                        """,
                        (s_key, target_si),
                    ).fetchall()
                else:
                    tol = max(abs(target_si) * 1e-3, 1e-15)
                    c_rows = conn.execute(
                        """
                        SELECT DISTINCT component_id FROM component_specs
                        WHERE spec_key = ?
                          AND ABS(COALESCE(si_typ, si_max, si_min) - ?) <= ?
                        """,
                        (s_key, target_si, tol),
                    ).fetchall()

                hit_ids = {int(r[0]) for r in c_rows}
                allowed_ids = hit_ids if allowed_ids is None else (allowed_ids & hit_ids)

            if allowed_ids is not None and not allowed_ids:
                return {
                    "normalized_constraints": normalized_constraints,
                    "count": 0,
                    "components": [],
                }

            base_rows = conn.execute(
                """
                SELECT * FROM components c
                WHERE (? = '' OR c.category = ? COLLATE NOCASE)
                  AND (? = '' OR c.package LIKE ?)
                  AND (? = '' OR c.manufacturer LIKE ?)
                  AND (? = '' OR c.mounting_type = ? COLLATE NOCASE)
                  AND (? = 0 OR c.rohs_compliant = 1)
                  AND (? = 0 OR c.lcsc_id != '')
                ORDER BY c.mpn ASC
                """,
                (cat, cat, pkg, pkg_like, mfg, mfg_like, mnt, mnt, rohs_flag, lcsc_flag),
            ).fetchall()

            matched = []
            for r in base_rows:
                cid = int(r["id"])
                if allowed_ids is not None and cid not in allowed_ids:
                    continue
                comp = _row_to_component(r)
                specs = conn.execute(
                    "SELECT spec_key, display_name, min_val, typ_val, max_val, unit, text_val, conditions, source_page "
                    "FROM component_specs WHERE component_id = ? ORDER BY spec_key",
                    (cid,),
                ).fetchall()
                comp["specs"] = [dict(s) for s in specs]
                matched.append(comp)
                if len(matched) >= capped:
                    break

        return {
            "normalized_constraints": normalized_constraints,
            "count": len(matched),
            "components": matched,
        }

    # ------------------------------------------------------------------
    # Side-by-Side Comparison & Board Design Checklist
    # ------------------------------------------------------------------
    def compare_components(self, identifiers: Sequence[str | int]) -> dict[str, Any]:
        """Build an aligned side-by-side parametric comparison matrix across components."""
        dossiers = []
        missing = []
        for ident in identifiers:
            dos = self.get_component_dossier(ident)
            if dos is None:
                missing.append(str(ident))
            else:
                dossiers.append(dos)

        all_spec_keys: list[str] = []
        spec_labels: dict[str, str] = {}
        for d in dossiers:
            for s in d["specs"]:
                k = s["spec_key"]
                if k not in spec_labels:
                    all_spec_keys.append(k)
                    spec_labels[k] = s["display_name"]

        matrix: list[dict[str, Any]] = []
        for k in all_spec_keys:
            row_values: dict[str, Any] = {}
            for d in dossiers:
                match = next((s for s in d["specs"] if s["spec_key"] == k), None)
                if match is None:
                    row_values[d["mpn"]] = "—"
                else:
                    parts = []
                    if match["min_val"] is not None or match["max_val"] is not None:
                        mn = f"{match['min_val']:g}" if match["min_val"] is not None else ""
                        ty = f" (typ {match['typ_val']:g})" if match["typ_val"] is not None else ""
                        mx = f"{match['max_val']:g}" if match["max_val"] is not None else ""
                        rng = f"{mn}..{mx}".strip(".")
                        parts.append(f"{rng}{ty} {match['unit']}".strip())
                    elif match["typ_val"] is not None:
                        parts.append(f"{match['typ_val']:g} {match['unit']}".strip())
                    elif match["text_val"]:
                        parts.append(f"{match['text_val']} {match['unit']}".strip())
                    if match["conditions"]:
                        parts.append(f"[{match['conditions']}]")
                    row_values[d["mpn"]] = " ".join(parts) or "—"
            matrix.append({"spec_key": k, "display_name": spec_labels[k], "values": row_values})

        summaries = [
            {
                "id": d["id"],
                "slug": d["slug"],
                "mpn": d["mpn"],
                "manufacturer": d["manufacturer"],
                "category": d["category"],
                "package": d["package"],
                "pin_count": d["pin_count"] or len(d["pins"]),
                "lcsc_id": d["lcsc_id"],
                "lifecycle_status": d["lifecycle_status"],
                "critical_notes": [
                    n["title"] for n in d["design_notes"] if n["severity"] == "critical"
                ],
            }
            for d in dossiers
        ]
        return {"components": summaries, "spec_matrix": matrix, "not_found": missing}

    def compile_board_checklist(
        self,
        *,
        identifiers: Sequence[str | int] | None = None,
        project_slug: str = "",
    ) -> dict[str, Any]:
        """Compile a complete schematic, strapping, decoupling, layout, and errata checklist."""
        target_idents: list[str | int] = list(identifiers or [])
        bom_context: dict[int, dict[str, Any]] = {}

        if project_slug.strip():
            proj = self.get_project(project_slug.strip())
            if proj is None:
                raise ValueError(f"Project {project_slug!r} not found.")
            for item in proj["items"]:
                if not item["dnp"]:
                    cid = int(item["component_id"])
                    target_idents.append(cid)
                    bom_context[cid] = item

        seen_ids: set[int] = set()
        critical_rules: list[dict[str, Any]] = []
        pin_requirements: list[dict[str, Any]] = []
        coverage_gaps: list[str] = []
        parts_reviewed: list[dict[str, Any]] = []
        not_in_library: list[str] = []

        for ident in target_idents:
            dos = self.get_component_dossier(ident)
            if dos is None:
                not_in_library.append(str(ident))
                coverage_gaps.append(
                    f"Part {ident!r} is missing from Inventa — ingest its datasheet first."
                )
                continue
            cid = int(dos["id"])
            if cid in seen_ids:
                continue
            seen_ids.add(cid)

            refdes = bom_context.get(cid, {}).get("refdes", "")
            parts_reviewed.append(
                {
                    "mpn": dos["mpn"],
                    "refdes": refdes,
                    "package": dos["package"],
                    "lcsc_id": dos["lcsc_id"],
                    "documents": len(dos["documents"]),
                    "specs": len(dos["specs"]),
                    "pins": len(dos["pins"]),
                    "notes": len(dos["design_notes"]),
                }
            )
            if not dos["documents"]:
                coverage_gaps.append(f"{dos['mpn']}: No datasheet PDF attached.")
            if not dos["specs"]:
                coverage_gaps.append(f"{dos['mpn']}: No structured parametric specs extracted yet.")
            if not dos["pins"]:
                coverage_gaps.append(f"{dos['mpn']}: No structured pinout extracted yet.")

            for n in dos["design_notes"]:
                critical_rules.append(
                    {
                        "mpn": dos["mpn"],
                        "refdes": refdes,
                        "severity": n["severity"],
                        "note_type": n["note_type"],
                        "title": n["title"],
                        "content": n["content"],
                        "source_page": n["source_page"],
                    }
                )

            for p in dos["pins"]:
                if p["required_external"] or p["electrical_type"] == "boot_strap":
                    pin_requirements.append(
                        {
                            "mpn": dos["mpn"],
                            "refdes": refdes,
                            "pin_number": p["pin_number"],
                            "pin_name": p["pin_name"],
                            "electrical_type": p["electrical_type"],
                            "required_external": p["required_external"] or "Check strapping state",
                            "source_page": p["source_page"],
                        }
                    )

        critical_rules.sort(key=lambda r: (_severity_rank(r["severity"]), r["mpn"]))
        return {
            "project_slug": project_slug or None,
            "parts_reviewed": parts_reviewed,
            "not_in_library": not_in_library,
            "design_rules": critical_rules,
            "pin_external_requirements": pin_requirements,
            "coverage_gaps": coverage_gaps,
        }

    # ------------------------------------------------------------------
    # Projects & BOM Export
    # ------------------------------------------------------------------
    def upsert_project(self, *, name: str, slug: str = "", description: str = "") -> dict[str, Any]:
        now = utc_now_iso()
        target_slug = slugify(slug or name)
        with self.connect() as conn:
            existing = conn.execute(
                "SELECT * FROM projects WHERE slug = ?", (target_slug,)
            ).fetchone()
            if existing is None:
                conn.execute(
                    "INSERT INTO projects (slug, name, description, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (target_slug, name.strip(), description.strip(), now, now),
                )
            else:
                conn.execute(
                    "UPDATE projects SET name = ?, description = ?, updated_at = ? WHERE slug = ?",
                    (
                        name.strip() or existing["name"],
                        description.strip() or existing["description"],
                        now,
                        target_slug,
                    ),
                )
        proj = self.get_project(target_slug)
        if proj is None:
            raise RuntimeError(f"Failed to reload project {target_slug!r}")
        return proj

    def upsert_bom_item(
        self,
        *,
        project_slug: str,
        component_identifier: str | int,
        refdes: str,
        quantity: int = 1,
        dnp: bool = False,
        notes: str = "",
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self.connect() as conn:
            proj = conn.execute(
                "SELECT * FROM projects WHERE slug = ?", (slugify(project_slug),)
            ).fetchone()
            if proj is None:
                raise ValueError(f"Project {project_slug!r} does not exist.")
            comp = self._resolve_component_conn(conn, component_identifier)
            if comp is None:
                raise ValueError(f"Component {component_identifier!r} not found in library.")

            conn.execute(
                """
                INSERT INTO project_bom_items (
                    project_id, component_id, refdes, quantity, dnp, notes
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(project_id, component_id, refdes) DO UPDATE SET
                    quantity = excluded.quantity,
                    dnp = excluded.dnp,
                    notes = excluded.notes
                """,
                (
                    int(proj["id"]),
                    int(comp["id"]),
                    refdes.strip(),
                    max(1, int(quantity)),
                    1 if dnp else 0,
                    notes.strip(),
                ),
            )
            conn.execute("UPDATE projects SET updated_at = ? WHERE id = ?", (now, int(proj["id"])))
        out = self.get_project(project_slug)
        if out is None:
            raise RuntimeError(f"Failed to reload project {project_slug!r}")
        return out

    def remove_bom_item(
        self, *, project_slug: str, component_identifier: str | int, refdes: str = ""
    ) -> dict[str, Any]:
        with self.connect() as conn:
            proj = conn.execute(
                "SELECT * FROM projects WHERE slug = ?", (slugify(project_slug),)
            ).fetchone()
            if proj is None:
                raise ValueError(f"Project {project_slug!r} not found.")
            comp = self._resolve_component_conn(conn, component_identifier)
            if comp is None:
                raise ValueError(f"Component {component_identifier!r} not found.")
            if refdes.strip():
                conn.execute(
                    "DELETE FROM project_bom_items WHERE project_id = ? AND component_id = ? AND refdes = ?",
                    (int(proj["id"]), int(comp["id"]), refdes.strip()),
                )
            else:
                conn.execute(
                    "DELETE FROM project_bom_items WHERE project_id = ? AND component_id = ?",
                    (int(proj["id"]), int(comp["id"])),
                )
        out = self.get_project(project_slug)
        if out is None:
            raise RuntimeError(f"Failed to reload project {project_slug!r}")
        return out

    def get_project(self, project_slug: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            proj = conn.execute(
                "SELECT * FROM projects WHERE slug = ? OR name = ? COLLATE NOCASE LIMIT 1",
                (slugify(project_slug), project_slug.strip()),
            ).fetchone()
            if proj is None:
                return None
            rows = conn.execute(
                """
                SELECT b.*, c.mpn, c.slug AS component_slug, c.manufacturer,
                       c.category, c.package, c.lcsc_id, c.kicad_footprint
                FROM project_bom_items b
                JOIN components c ON c.id = b.component_id
                WHERE b.project_id = ?
                ORDER BY b.refdes ASC, c.mpn ASC
                """,
                (int(proj["id"]),),
            ).fetchall()

        data = dict(proj)
        items = []
        for r in rows:
            it = dict(r)
            it["dnp"] = bool(it.get("dnp", 0))
            items.append(it)
        data["items"] = items
        return data

    def list_projects(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT p.*,
                       (SELECT COUNT(*) FROM project_bom_items b WHERE b.project_id = p.id) AS line_items
                FROM projects p
                ORDER BY p.updated_at DESC
                """
            ).fetchall()
        return [dict(r) for r in rows]

    def export_project_bom(self, project_slug: str, fmt: str = "markdown") -> str:
        proj = self.get_project(project_slug)
        if proj is None:
            raise ValueError(f"Project {project_slug!r} not found.")
        fmt_low = fmt.strip().lower()

        if fmt_low == "json":
            return json.dumps(proj, indent=2)

        if fmt_low == "jlcpcb_csv":
            buf = io.StringIO()
            writer = csv.writer(buf, lineterminator="\n")
            writer.writerow(["Comment", "Designator", "Footprint", "JLCPCB Part #（optional）"])
            for it in proj["items"]:
                if it["dnp"]:
                    continue
                fp = it["kicad_footprint"] or it["package"]
                writer.writerow([it["mpn"], it["refdes"], fp, it["lcsc_id"]])
            return buf.getvalue()

        if fmt_low == "csv":
            buf = io.StringIO()
            writer = csv.writer(buf, lineterminator="\n")
            writer.writerow(
                ["RefDes", "Qty", "MPN", "Manufacturer", "Package", "LCSC", "DNP", "Notes"]
            )
            for it in proj["items"]:
                writer.writerow(
                    [
                        it["refdes"],
                        it["quantity"],
                        it["mpn"],
                        it["manufacturer"],
                        it["package"],
                        it["lcsc_id"],
                        "DNP" if it["dnp"] else "",
                        it["notes"],
                    ]
                )
            return buf.getvalue()

        lines = [
            f"# BOM — {proj['name']} (`{proj['slug']}`)",
            "",
            "| RefDes | Qty | MPN | Manufacturer | Package | LCSC | Status | Notes |",
            "| :--- | ---: | :--- | :--- | :--- | :--- | :--- | :--- |",
        ]
        for it in proj["items"]:
            status = "DNP" if it["dnp"] else "Populate"
            lines.append(
                f"| {it['refdes']} | {it['quantity']} | **{it['mpn']}** | "
                f"{it['manufacturer']} | {it['package']} | {it['lcsc_id'] or '—'} | "
                f"{status} | {it['notes']} |"
            )
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Deletion, Portable Bundle Export/Import & Health Audit
    # ------------------------------------------------------------------
    def delete_item(
        self,
        *,
        item_type: str,
        identifier: str | int,
        purge_blobs: bool = False,
    ) -> dict[str, Any]:
        kind = item_type.strip().lower()
        deleted = 0
        with self.connect() as conn:
            if kind == "component":
                comp = self._resolve_component_conn(conn, identifier)
                if comp is not None:
                    cur = conn.execute("DELETE FROM components WHERE id = ?", (int(comp["id"]),))
                    deleted = cur.rowcount
            elif kind == "document":
                cur = conn.execute("DELETE FROM documents WHERE id = ?", (int(identifier),))
                deleted = cur.rowcount
            elif kind == "spec":
                cur = conn.execute("DELETE FROM component_specs WHERE id = ?", (int(identifier),))
                deleted = cur.rowcount
            elif kind == "pin":
                cur = conn.execute("DELETE FROM component_pins WHERE id = ?", (int(identifier),))
                deleted = cur.rowcount
            elif kind == "note":
                cur = conn.execute("DELETE FROM design_notes WHERE id = ?", (int(identifier),))
                deleted = cur.rowcount
            elif kind == "project":
                cur = conn.execute(
                    "DELETE FROM projects WHERE slug = ? OR id = ?",
                    (
                        slugify(str(identifier)),
                        int(identifier) if str(identifier).isdigit() else -1,
                    ),
                )
                deleted = cur.rowcount
            else:
                raise ValueError(
                    f"Unsupported item_type {item_type!r}; choose component, document, spec, pin, note, or project."
                )

            refs = {
                str(r["blob_relpath"])
                for r in conn.execute("SELECT DISTINCT blob_relpath FROM documents").fetchall()
            }

        purged = self.vault.purge_unreferenced(refs) if purge_blobs else 0
        return {"item_type": kind, "deleted": deleted, "purged_blobs": purged}

    def export_bundle(
        self,
        output_path: Path,
        *,
        component_identifiers: Sequence[str | int] | None = None,
    ) -> dict[str, Any]:
        """Export components, structured specs/pins/notes, and CAS blobs into a .inventa.zip."""
        out_resolved = output_path.expanduser().resolve()
        out_resolved.parent.mkdir(parents=True, exist_ok=True)

        with self.connect() as conn:
            if component_identifiers:
                comp_ids = []
                for ident in component_identifiers:
                    c = self._resolve_component_conn(conn, ident)
                    if c:
                        comp_ids.append(int(c["id"]))
            else:
                comp_ids = [
                    int(r["id"])
                    for r in conn.execute("SELECT id FROM components ORDER BY id ASC").fetchall()
                ]

        dossiers = [self.get_component_dossier(cid) for cid in comp_ids]
        clean_dossiers = [d for d in dossiers if d is not None]
        projects = self.list_projects() if not component_identifiers else []
        full_projects = [self.get_project(p["slug"]) for p in projects]

        blob_entries: set[str] = set()
        pages_by_doc: dict[int, list[dict[str, Any]]] = {}
        with self.connect() as conn:
            for d in clean_dossiers:
                for doc in d["documents"]:
                    blob_entries.add(doc["blob_relpath"])
                    doc_id = int(doc["id"])
                    p_rows = conn.execute(
                        """
                        SELECT page_number, section_title, text_content,
                               tables_markdown, tables_json, image_count
                        FROM document_pages
                        WHERE document_id = ?
                        ORDER BY page_number ASC
                        """,
                        (doc_id,),
                    ).fetchall()
                    pages_by_doc[doc_id] = [dict(pr) for pr in p_rows]

        manifest = {
            "format": "inventa-bundle",
            "version": "1.0.0",
            "exported_at": utc_now_iso(),
            "components": clean_dossiers,
            "document_pages": {str(k): v for k, v in pages_by_doc.items()},
            "projects": [p for p in full_projects if p is not None],
        }

        with zipfile.ZipFile(out_resolved, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("manifest.json", json.dumps(manifest, indent=2))
            for rel in sorted(blob_entries):
                abs_blob = self.vault.resolve_blob_path(rel)
                if abs_blob.is_file():
                    zf.write(abs_blob, arcname=rel)

        return {
            "bundle_path": str(out_resolved),
            "size_bytes": out_resolved.stat().st_size,
            "components_exported": len(clean_dossiers),
            "blobs_exported": len(blob_entries),
            "projects_exported": len(full_projects),
        }

    def import_bundle(self, bundle_path: Path) -> dict[str, Any]:
        """Safely import a .inventa.zip archive with ZIP-slip and SHA-256 verification."""
        b_path = bundle_path.expanduser().resolve()
        if not b_path.is_file():
            raise ValueError(f"Bundle file not found: {b_path}")

        imported_components = 0
        imported_documents = 0

        with zipfile.ZipFile(b_path, "r") as zf:
            for member in zf.namelist():
                norm_m = member.replace("\\", "/")
                if norm_m.startswith("/") or ".." in norm_m.split("/"):
                    raise ValueError(f"Unsafe archive entry blocked (ZIP-Slip): {member!r}")

            if "manifest.json" not in zf.namelist():
                raise ValueError("Invalid Inventa bundle: missing manifest.json.")

            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
            if manifest.get("format") != "inventa-bundle":
                raise ValueError("Unsupported bundle format.")

            doc_pages_map: dict[str, list[dict[str, Any]]] = manifest.get("document_pages", {})

            for comp_data in manifest.get("components", []):
                upserted = self.upsert_component(
                    mpn=comp_data["mpn"],
                    manufacturer=comp_data.get("manufacturer", ""),
                    aliases=comp_data.get("aliases", []),
                    category=comp_data.get("category", "Uncategorized"),
                    subcategory=comp_data.get("subcategory", ""),
                    package=comp_data.get("package", ""),
                    mounting_type=comp_data.get("mounting_type", ""),
                    pin_count=comp_data.get("pin_count"),
                    lcsc_id=comp_data.get("lcsc_id", ""),
                    kicad_symbol=comp_data.get("kicad_symbol", ""),
                    kicad_footprint=comp_data.get("kicad_footprint", ""),
                    lifecycle_status=comp_data.get("lifecycle_status", "active"),
                    rohs_compliant=comp_data.get("rohs_compliant", True),
                    summary=comp_data.get("summary", ""),
                    tags=comp_data.get("tags", []),
                    extra=comp_data.get("extra", {}),
                    slug=comp_data.get("slug", ""),
                )
                imported_components += 1
                new_cid = int(upserted["id"])
                old_to_new_doc: dict[int, int] = {}

                for doc in comp_data.get("documents", []):
                    rel = doc["blob_relpath"]
                    raw_bytes = zf.read(rel)
                    actual_sha = hashlib.sha256(raw_bytes).hexdigest()
                    if actual_sha != doc["sha256"]:
                        raise ValueError(
                            f"SHA-256 mismatch for blob {rel}: expected {doc['sha256']}, got {actual_sha}"
                        )
                    stored_blob = self.vault.store_bytes(
                        raw_bytes,
                        filename_hint=doc.get("original_filename", Path(rel).name),
                        mime_hint=doc.get("mime_type", ""),
                    )
                    raw_pages = doc_pages_map.get(str(doc["id"]), [])
                    formatted_pages = [
                        {
                            "page_number": pg["page_number"],
                            "section_title": pg.get("section_title", ""),
                            "text_content": pg.get("text_content", ""),
                            "tables_markdown": pg.get("tables_markdown", ""),
                            "tables": json.loads(pg.get("tables_json", "[]") or "[]")
                            if isinstance(pg.get("tables_json"), str)
                            else pg.get("tables", []),
                            "image_count": pg.get("image_count", 0),
                        }
                        for pg in raw_pages
                    ]
                    new_doc = self.store_indexed_document(
                        component_id=new_cid,
                        doc_type=doc.get("doc_type", "datasheet"),
                        title=doc.get("title", "Datasheet"),
                        revision=doc.get("revision", ""),
                        language=doc.get("language", "en"),
                        source_url=doc.get("source_url", ""),
                        original_filename=doc.get("original_filename", ""),
                        mime_type=stored_blob.mime_type,
                        sha256=stored_blob.sha256,
                        blob_relpath=stored_blob.relpath,
                        size_bytes=stored_blob.size_bytes,
                        page_count=doc.get("page_count", len(formatted_pages)),
                        toc=doc.get("toc", []),
                        auto_hints=doc.get("auto_hints", {}),
                        pages=formatted_pages,
                    )
                    old_to_new_doc[int(doc["id"])] = int(new_doc["id"])
                    imported_documents += 1

                specs = comp_data.get("specs", [])
                for s in specs:
                    if s.get("source_document_id") in old_to_new_doc:
                        s["source_document_id"] = old_to_new_doc[int(s["source_document_id"])]
                    else:
                        s["source_document_id"] = None
                if specs:
                    self.upsert_specs(new_cid, specs)

                pins = comp_data.get("pins", [])
                for p in pins:
                    if p.get("source_document_id") in old_to_new_doc:
                        p["source_document_id"] = old_to_new_doc[int(p["source_document_id"])]
                    else:
                        p["source_document_id"] = None
                if pins:
                    self.upsert_pins(new_cid, pins)

                notes = comp_data.get("design_notes", [])
                for n in notes:
                    if n.get("source_document_id") in old_to_new_doc:
                        n["source_document_id"] = old_to_new_doc[int(n["source_document_id"])]
                    else:
                        n["source_document_id"] = None
                if notes:
                    self.add_design_notes(new_cid, notes)

            for proj in manifest.get("projects", []):
                self.upsert_project(
                    name=proj["name"],
                    slug=proj.get("slug", ""),
                    description=proj.get("description", ""),
                )
                for item in proj.get("items", []):
                    if self.resolve_component(item["mpn"]) is not None:
                        self.upsert_bom_item(
                            project_slug=proj["slug"],
                            component_identifier=item["mpn"],
                            refdes=item.get("refdes", ""),
                            quantity=item.get("quantity", 1),
                            dnp=bool(item.get("dnp", False)),
                            notes=item.get("notes", ""),
                        )

        return {
            "imported_components": imported_components,
            "imported_documents": imported_documents,
        }

    def get_library_status(self) -> dict[str, Any]:
        """Return comprehensive library counts, category distribution, and storage health."""
        with self.connect() as conn:
            counts = {
                "components": int(conn.execute("SELECT COUNT(*) FROM components").fetchone()[0]),
                "documents": int(conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]),
                "indexed_pages": int(
                    conn.execute("SELECT COUNT(*) FROM document_pages").fetchone()[0]
                ),
                "specs": int(conn.execute("SELECT COUNT(*) FROM component_specs").fetchone()[0]),
                "pins": int(conn.execute("SELECT COUNT(*) FROM component_pins").fetchone()[0]),
                "design_notes": int(
                    conn.execute("SELECT COUNT(*) FROM design_notes").fetchone()[0]
                ),
                "projects": int(conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0]),
            }
            cat_rows = conn.execute(
                "SELECT category, COUNT(*) AS count FROM components "
                "GROUP BY category ORDER BY count DESC, category ASC"
            ).fetchall()
            refs = {
                str(r["blob_relpath"])
                for r in conn.execute("SELECT DISTINCT blob_relpath FROM documents").fetchall()
            }
            integrity = [str(r[0]) for r in conn.execute("PRAGMA integrity_check;").fetchall()]
            fk_issues = conn.execute("PRAGMA foreign_key_check;").fetchall()
            comp_fts_count = int(conn.execute("SELECT COUNT(*) FROM components_fts").fetchone()[0])
            page_fts_count = int(
                conn.execute("SELECT COUNT(*) FROM document_pages_fts").fetchone()[0]
            )

        vault_audit = self.vault.audit_consistency(refs)
        fts_in_sync = (
            comp_fts_count == counts["components"] and page_fts_count == counts["indexed_pages"]
        )
        db_ok = integrity == ["ok"] and len(fk_issues) == 0 and fts_in_sync and vault_audit.healthy

        return {
            "healthy": db_ok,
            "db_path": str(self.db_path),
            "counts": counts,
            "categories": [dict(r) for r in cat_rows],
            "audit": {
                "integrity_check": integrity,
                "foreign_key_violations": len(fk_issues),
                "fts5_in_sync": fts_in_sync,
                "vault_healthy": vault_audit.healthy,
                "missing_blobs": vault_audit.missing_relpaths,
                "orphaned_blobs": vault_audit.orphaned_relpaths,
                "total_blob_bytes": vault_audit.total_blob_bytes,
                "render_cache_files": vault_audit.render_cache_files,
            },
        }
