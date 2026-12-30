"""Content-Addressed Storage (CAS) vault for datasheets and rendered page previews."""

from __future__ import annotations

import contextlib
import hashlib
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

ALLOWED_EXTENSIONS: dict[str, str] = {
    ".pdf": "application/pdf",
    ".md": "text/markdown",
    ".txt": "text/plain",
    ".json": "application/json",
    ".csv": "text/csv",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
    ".step": "model/step",
    ".stp": "model/step",
}


@dataclass(slots=True, frozen=True)
class StoredBlob:
    """Metadata of an atomically stored CAS blob."""

    sha256: str
    relpath: str
    abspath: Path
    size_bytes: int
    mime_type: str


@dataclass(slots=True, frozen=True)
class VaultAuditResult:
    """Storage consistency audit metrics."""

    healthy: bool
    referenced_count: int
    existing_blob_files: int
    missing_relpaths: list[str]
    orphaned_relpaths: list[str]
    render_cache_files: int
    total_blob_bytes: int


def detect_mime_and_ext(
    data: bytes, filename_hint: str = "", mime_hint: str = ""
) -> tuple[str, str]:
    """Detect and validate canonical extension and MIME type from magic bytes and hints."""
    if not data:
        raise ValueError("Cannot store empty document (0 bytes).")

    # Magic-byte detection first
    leading = data[:512].lstrip()
    if data.startswith(b"%PDF-") or b"%PDF-" in data[:64]:
        return (".pdf", "application/pdf")
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return (".png", "image/png")
    if data.startswith(b"\xff\xd8\xff"):
        return (".jpg", "image/jpeg")
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return (".webp", "image/webp")

    ext_hint = Path(filename_hint).suffix.lower() if filename_hint else ""
    mime_clean = (mime_hint or "").split(";")[0].strip().lower()

    # Guard against HTML error/login/CAPTCHA pages masquerading as PDFs!
    looks_like_html = leading[:32].lower().startswith((b"<!doctype html", b"<html"))
    if (ext_hint == ".pdf" or mime_clean == "application/pdf") and not (
        data.startswith(b"%PDF-") or b"%PDF-" in data[:64]
    ):
        if looks_like_html:
            raise ValueError(
                "Downloaded or provided payload is an HTML page (e.g. login wall, CAPTCHA, or 404), "
                "not a valid PDF datasheet (%PDF header missing)."
            )
        raise ValueError("Invalid PDF payload: missing '%PDF-' magic header.")

    if ext_hint in ALLOWED_EXTENSIONS:
        return (ext_hint, ALLOWED_EXTENSIONS[ext_hint])

    for ext, known_mime in ALLOWED_EXTENSIONS.items():
        if mime_clean == known_mime:
            return (ext, known_mime)

    if looks_like_html:
        raise ValueError(
            "HTML pages cannot be stored directly as datasheets; provide a PDF, Markdown, JSON, CSV, or image."
        )

    return (".txt", "text/plain")


class CASVault:
    """Thread- and multiprocess-safe SHA-256 Content-Addressed Storage vault."""

    def __init__(self, data_dir: Path, *, max_bytes: int = 100 * 1024 * 1024) -> None:
        self.data_dir = data_dir.resolve()
        self.blobs_dir = (self.data_dir / "blobs").resolve()
        self.renders_dir = (self.data_dir / "renders").resolve()
        self.max_bytes = max_bytes
        self.blobs_dir.mkdir(parents=True, exist_ok=True)
        self.renders_dir.mkdir(parents=True, exist_ok=True)

    def resolve_blob_path(self, relpath: str) -> Path:
        """Safely resolve a relative blob path while enforcing directory containment."""
        if not relpath or "\\" in relpath or relpath.startswith("/"):
            clean_rel = relpath.replace("\\", "/").lstrip("/")
        else:
            clean_rel = relpath
        candidate = (self.data_dir / clean_rel).resolve()
        if not candidate.is_relative_to(self.data_dir):
            raise ValueError(f"Path traversal blocked for blob path: {relpath!r}")
        return candidate

    def store_bytes(
        self,
        data: bytes,
        *,
        filename_hint: str = "",
        mime_hint: str = "",
    ) -> StoredBlob:
        """Validate and atomically store bytes in content-addressed storage."""
        if len(data) > self.max_bytes:
            raise ValueError(
                f"Document size ({len(data)} bytes) exceeds configured limit ({self.max_bytes} bytes)."
            )

        ext, mime_type = detect_mime_and_ext(data, filename_hint=filename_hint, mime_hint=mime_hint)
        digest = hashlib.sha256(data).hexdigest()
        shard = digest[:2]
        shard_dir = (self.blobs_dir / shard).resolve()
        shard_dir.mkdir(parents=True, exist_ok=True)

        target_name = f"{digest}{ext}"
        target_path = (shard_dir / target_name).resolve()
        if not target_path.is_relative_to(self.blobs_dir):
            raise ValueError("Resolved CAS target escaped blobs directory.")

        if not target_path.is_file():
            fd, tmp_name = tempfile.mkstemp(prefix=".cas_", suffix=".tmp", dir=str(shard_dir))
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(data)
                    handle.flush()
                os.replace(tmp_name, target_path)
            except Exception:
                if os.path.exists(tmp_name):
                    with contextlib.suppress(OSError):
                        os.unlink(tmp_name)
                raise

        relpath = f"blobs/{shard}/{target_name}"
        return StoredBlob(
            sha256=digest,
            relpath=relpath,
            abspath=target_path,
            size_bytes=len(data),
            mime_type=mime_type,
        )

    def render_cache_path(
        self,
        sha256: str,
        page_number: int,
        dpi: int,
        crop_box: tuple[float, float, float, float] | None = None,
        highlight_terms: list[str] | None = None,
    ) -> Path:
        """Build a deterministic, path-contained render cache filename."""
        key_parts = [f"p{page_number}", f"d{dpi}"]
        if crop_box is not None:
            key_parts.append("c" + "_".join(f"{v:.4f}" for v in crop_box))
        if highlight_terms:
            joined = "|".join(sorted(t.strip().lower() for t in highlight_terms if t.strip()))
            if joined:
                h_digest = hashlib.sha256(joined.encode("utf-8")).hexdigest()[:10]
                key_parts.append(f"h{h_digest}")
        suffix_hash = hashlib.sha256(":".join(key_parts).encode("utf-8")).hexdigest()[:12]
        filename = f"{sha256[:20]}_p{page_number}_d{dpi}_{suffix_hash}.png"
        target = (self.renders_dir / filename).resolve()
        if not target.is_relative_to(self.renders_dir):
            raise ValueError("Invalid render cache target path.")
        return target

    def audit_consistency(self, referenced_relpaths: set[str]) -> VaultAuditResult:
        """Verify 1:1 consistency between SQLite blob references and on-disk CAS files."""
        normalized_refs = {r.replace("\\", "/").lstrip("/") for r in referenced_relpaths if r}
        on_disk: set[str] = set()
        total_bytes = 0

        if self.blobs_dir.is_dir():
            for file_path in self.blobs_dir.rglob("*"):
                if file_path.is_file() and not file_path.name.startswith(".cas_"):
                    rel = file_path.resolve().relative_to(self.data_dir).as_posix()
                    on_disk.add(rel)
                    total_bytes += file_path.stat().st_size

        render_count = (
            sum(1 for p in self.renders_dir.iterdir() if p.is_file())
            if self.renders_dir.is_dir()
            else 0
        )

        missing = sorted(normalized_refs - on_disk)
        orphaned = sorted(on_disk - normalized_refs)
        return VaultAuditResult(
            healthy=(len(missing) == 0),
            referenced_count=len(normalized_refs),
            existing_blob_files=len(on_disk),
            missing_relpaths=missing,
            orphaned_relpaths=orphaned,
            render_cache_files=render_count,
            total_blob_bytes=total_bytes,
        )

    def purge_unreferenced(
        self, referenced_relpaths: set[str], *, clear_renders: bool = False
    ) -> int:
        """Delete unreferenced CAS blobs (and optionally render cache PNGs)."""
        audit = self.audit_consistency(referenced_relpaths)
        removed = 0
        for rel in audit.orphaned_relpaths:
            target = self.resolve_blob_path(rel)
            if target.is_file():
                target.unlink()
                removed += 1
        if clear_renders and self.renders_dir.is_dir():
            for p in self.renders_dir.glob("*.png"):
                p.unlink(missing_ok=True)
                removed += 1
        return removed
