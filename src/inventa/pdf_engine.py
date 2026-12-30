"""PyMuPDF (fitz) datasheet parser, table extractor, heuristic analyzer, and PNG renderer."""

from __future__ import annotations

import json
import logging
import re
import subprocess  # nosec B404
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pymupdf as fitz

logger = logging.getLogger(__name__)

KNOWN_MANUFACTURERS: list[tuple[str, re.Pattern[str]]] = [
    ("Espressif Systems", re.compile(r"\bEspressif\b", re.IGNORECASE)),
    ("Texas Instruments", re.compile(r"\bTexas\s+Instruments\b", re.IGNORECASE)),
    ("STMicroelectronics", re.compile(r"\bSTMicroelectronics\b", re.IGNORECASE)),
    ("Sensirion", re.compile(r"\bSensirion\b", re.IGNORECASE)),
    ("Analog Devices", re.compile(r"\bAnalog\s+Devices\b", re.IGNORECASE)),
    ("Microchip Technology", re.compile(r"\bMicrochip\b", re.IGNORECASE)),
    ("NXP Semiconductors", re.compile(r"\bNXP\s+Semiconductors\b|\bNXP\b", re.IGNORECASE)),
    ("Infineon Technologies", re.compile(r"\bInfineon\b", re.IGNORECASE)),
    ("Bosch Sensortec", re.compile(r"\bBosch\s+Sensortec\b", re.IGNORECASE)),
    ("Nordic Semiconductor", re.compile(r"\bNordic\s+Semiconductor\b", re.IGNORECASE)),
    ("Raspberry Pi", re.compile(r"\bRaspberry\s+Pi\b|\bRP2040\b|\bRP2350\b", re.IGNORECASE)),
    ("Semtech", re.compile(r"\bSemtech\b", re.IGNORECASE)),
    ("onsemi", re.compile(r"\bonsemi\b|\bON\s+Semiconductor\b", re.IGNORECASE)),
    ("Diodes Incorporated", re.compile(r"\bDiodes\s+Incorporated\b", re.IGNORECASE)),
    ("Monolithic Power Systems", re.compile(r"\bMonolithic\s+Power\s+Systems\b", re.IGNORECASE)),
    ("Vishay", re.compile(r"\bVishay\b", re.IGNORECASE)),
    ("Murata", re.compile(r"\bMurata\b", re.IGNORECASE)),
    ("Winbond", re.compile(r"\bWinbond\b", re.IGNORECASE)),
    ("Renesas", re.compile(r"\bRenesas\b", re.IGNORECASE)),
    ("Silicon Labs", re.compile(r"\bSilicon\s+Labs\b", re.IGNORECASE)),
    ("WCH (Nanjing Qinheng)", re.compile(r"\bQinheng\b|\bWCH\b", re.IGNORECASE)),
    ("Würth Elektronik", re.compile(r"\bW[üu]rth\s+Elektronik\b", re.IGNORECASE)),
]

PACKAGE_PATTERNS: re.Pattern[str] = re.compile(
    r"\b("
    r"(?:V|W|U|HV|UF)?QFN-\d+(?:-\d+)?|"
    r"(?:U|W|T)?DFN-\d+|"
    r"SOT-23(?:-\d)?|SOT-223|SOT-89|SOT-363|SOT-563|SC-70|"
    r"SOIC-\d+|SOP-\d+|TSSOP-\d+|MSOP-\d+|SSOP-\d+|VSSOP-\d+|"
    r"LQFP-\d+|TQFP-\d+|WLCSP-\d+|BGA-\d+|LGA-\d+|"
    r"TO-220(?:-\d)?|TO-252|TO-263|TO-92|DIP-\d+|PDIP-\d+|"
    r"0201|0402|0603|0805|1206|1210|2512"
    r")\b",
    re.IGNORECASE,
)

INTERFACE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("I2C", re.compile(r"\bI2C\b|\bI²C\b|\bIIC\b")),
    ("SPI", re.compile(r"\bSPI\b|\bQSPI\b")),
    ("UART", re.compile(r"\bUART\b|\bUSART\b")),
    ("USB", re.compile(r"\bUSB\s*2\.0\b|\bUSB-C\b|\bUSB\s+Type-C\b|\bUSB\b")),
    ("CAN", re.compile(r"\bCAN\s*FD\b|\bCAN\s*2\.0\b|\bTWAI\b")),
    ("I2S", re.compile(r"\bI2S\b|\bI²S\b")),
    ("SWD", re.compile(r"\bSWD\b")),
    ("JTAG", re.compile(r"\bJTAG\b")),
    ("PWM", re.compile(r"\bPWM\b")),
    ("ADC", re.compile(r"\bADC\b")),
    ("Wi-Fi", re.compile(r"\bWi-Fi\b|\b802\.11\b")),
    ("BLE", re.compile(r"\bBluetooth\b|\bBLE\b")),
    ("LoRa", re.compile(r"\bLoRa\b")),
    ("RS-485", re.compile(r"\bRS-485\b|\bRS485\b")),
]

CATEGORY_RULES: list[tuple[str, re.Pattern[str]]] = [
    (
        "Buck Converter",
        re.compile(r"\b(?:step-down|buck)\s+(?:converter|regulator|switcher)\b", re.I),
    ),
    ("Boost Converter", re.compile(r"\b(?:step-up|boost)\s+(?:converter|regulator)\b", re.I)),
    ("LDO Regulator", re.compile(r"\blow-dropout\b|\bLDO\b|\blinear\s+regulator\b", re.I)),
    ("Battery Management", re.compile(r"\bbattery\s+charger\b|\bfuel\s+gauge\b|\bBMS\b", re.I)),
    (
        "Microcontroller / SoC",
        re.compile(
            r"\bmicrocontroller\b|\bMCU\b|\b32-bit\b.*\b(?:RISC-V|ARM|Cortex|Xtensa)\b", re.I
        ),
    ),
    (
        "Environmental Sensor",
        re.compile(r"\b(?:humidity|temperature|pressure|CO2|VOC|gas)\s+sensor\b", re.I),
    ),
    ("Motion / IMU Sensor", re.compile(r"\b(?:accelerometer|gyroscope|IMU|magnetometer)\b", re.I)),
    (
        "RF / Wireless Transceiver",
        re.compile(r"\bLoRa\b.*\btransceiver\b|\bRF\s+transceiver\b|\bsub-GHz\b", re.I),
    ),
    (
        "ESD / TVS Protection",
        re.compile(r"\bTVS\b|\bESD\s+protection\b|\btransient\s+voltage\s+suppressor\b", re.I),
    ),
    ("Power MOSFET", re.compile(r"\b(?:N-Channel|P-Channel|Power)\s+MOSFET\b", re.I)),
    (
        "Op-Amp / Comparator",
        re.compile(r"\boperational\s+amplifier\b|\bop-amp\b|\bcomparator\b", re.I),
    ),
    ("Connector", re.compile(r"\breceptacle\b|\bconnector\b|\bUSB\s+Type-C\b", re.I)),
    ("Flash / Memory", re.compile(r"\bserial\s+flash\b|\bEEPROM\b|\bNOR\s+Flash\b", re.I)),
]

STANDARD_SECTION_RE = re.compile(
    r"^(?:(\d+(?:\.\d+){0,2})\s+)?"
    r"(Features|Applications|Description|General Description|Functional Block Diagram|"
    r"Pin Configuration(?:s| and Functions)?|Pinout|Pin Layout|Pin Definitions|Pin Description|"
    r"Strapping Pins|Specifications|Absolute Maximum Ratings|ESD Ratings|"
    r"Recommended Operating Conditions|Thermal Information|Electrical Characteristics|"
    r"Timing Requirements|Switching Characteristics|Typical Application(?:s)?|"
    r"Application and Implementation|Power Supply Recommendations|Layout(?: Guidelines)?|"
    r"Register Map|Package(?: Dimensions| Information| Outline)|"
    r"Mechanical,? Packaging,? and Orderable Information|Ordering Information|Revision History)\b",
    re.IGNORECASE,
)

LCSC_RE = re.compile(r"(?:^|[^A-Za-z0-9])(C[1-9]\d{3,10})(?=$|[^A-Za-z0-9])")
REV_RE = re.compile(r"\b(?:Rev(?:ision)?\.?|Version)\s*([A-Z0-9]+(?:\.[0-9]+)?)\b", re.IGNORECASE)


@dataclass(slots=True)
class ParsedDocument:
    """Structured result of parsing a PDF or text datasheet."""

    title: str
    revision: str
    page_count: int
    toc: list[dict[str, Any]]
    pages: list[dict[str, Any]]
    auto_hints: dict[str, Any] = field(default_factory=dict)


def _clean_text(text: str) -> str:
    cleaned = text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    cleaned = re.sub(r"[ \t]+\n", "\n", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def _detect_fallback_toc(pages_text: list[str]) -> list[dict[str, Any]]:
    """Build a section outline when a PDF has no embedded bookmark TOC."""
    toc: list[dict[str, Any]] = []
    seen_titles: set[str] = set()
    for idx, text in enumerate(pages_text, start=1):
        for raw_line in text.splitlines()[:45]:
            line = raw_line.strip()
            if len(line) < 4 or len(line) > 90:
                continue
            m = STANDARD_SECTION_RE.match(line)
            if m:
                num_prefix = m.group(1) or ""
                level = num_prefix.count(".") + 1 if num_prefix else 1
                key = line.lower()
                if key not in seen_titles:
                    seen_titles.add(key)
                    toc.append({"level": min(level, 3), "title": line, "page": idx})
    return toc


def _assign_page_sections(page_count: int, toc: list[dict[str, Any]]) -> dict[int, str]:
    """Map 1-indexed page numbers to their active section title."""
    mapping: dict[int, str] = {}
    if not toc:
        return mapping
    sorted_toc = sorted(toc, key=lambda e: int(e.get("page", 1)))
    current = str(sorted_toc[0].get("title", ""))
    toc_idx = 0
    for p in range(1, page_count + 1):
        while toc_idx < len(sorted_toc) and int(sorted_toc[toc_idx].get("page", 1)) <= p:
            current = str(sorted_toc[toc_idx].get("title", ""))
            toc_idx += 1
        mapping[p] = current
    return mapping


def _extract_tables_from_page(page: fitz.Page) -> tuple[str, list[dict[str, Any]]]:
    """Extract clean Markdown and structured rows from vector/grid tables on a PDF page."""
    md_blocks: list[str] = []
    structured: list[dict[str, Any]] = []
    try:
        finder = page.find_tables()
        tables = getattr(finder, "tables", []) or []
    except Exception:
        return ("", [])

    for t_idx, tab in enumerate(tables[:12], start=1):
        try:
            raw_rows = tab.extract()
            if not raw_rows or len(raw_rows) < 2:
                continue
            cleaned_rows: list[list[str]] = []
            for row in raw_rows:
                cells = [
                    re.sub(r"\s+", " ", (cell or "")).strip().replace("|", "\\|") for cell in row
                ]
                if any(cells):
                    cleaned_rows.append(cells)
            if len(cleaned_rows) < 2:
                continue

            col_count = max(len(r) for r in cleaned_rows)
            if col_count < 2:
                continue
            padded = [r + [""] * (col_count - len(r)) for r in cleaned_rows]
            headers = [h or f"Col_{i + 1}" for i, h in enumerate(padded[0])]

            md_lines = [
                "| " + " | ".join(headers) + " |",
                "| " + " | ".join(["---"] * col_count) + " |",
            ]
            for data_row in padded[1:80]:
                md_lines.append("| " + " | ".join(data_row) + " |")
            md_str = "\n".join(md_lines)
            md_blocks.append(f"#### Table {t_idx}\n{md_str}")
            structured.append(
                {
                    "table_index": t_idx,
                    "headers": headers,
                    "rows": padded[1:80],
                    "row_count": len(padded) - 1,
                }
            )
        except Exception as exc:
            logger.debug("Skipping unparseable table %d on page: %s", t_idx, exc)
            continue

    return ("\n\n".join(md_blocks), structured)


def _extract_candidate_pins(pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Detect structured pinout rows from extracted datasheet tables."""
    candidates: list[dict[str, Any]] = []
    seen_pins: set[str] = set()

    for pg in pages:
        page_num = int(pg["page_number"])
        for tab in pg.get("tables", []):
            headers_low = [str(h).lower() for h in tab.get("headers", [])]
            num_col: int | None = None
            name_col: int | None = None
            type_col: int | None = None
            desc_col: int | None = None

            for idx, h in enumerate(headers_low):
                if num_col is None and any(k in h for k in ("no", "num", "pin #", "ball", "pad")):
                    num_col = idx
                elif name_col is None and any(k in h for k in ("name", "symbol", "signal")):
                    name_col = idx
                elif type_col is None and any(k in h for k in ("type", "i/o", "dir")):
                    type_col = idx
                elif desc_col is None and any(k in h for k in ("function", "description", "def")):
                    desc_col = idx

            # Handle 3-column "Pin | Type | Description" where "Pin" holds name or number
            if num_col is None and name_col is not None and len(headers_low) >= 3:
                first_h = headers_low[0]
                if "pin" in first_h and name_col != 0:
                    num_col = 0

            if num_col is None or name_col is None or num_col == name_col:
                continue

            for row in tab.get("rows", []):
                if max(num_col, name_col) >= len(row):
                    continue
                p_num = str(row[num_col]).strip()
                p_name = str(row[name_col]).strip()
                if not p_num or not p_name or len(p_num) > 8 or len(p_name) > 32:
                    continue
                if not re.match(r"^(?:[0-9]{1,3}|[A-Z]{1,2}[0-9]{1,2}|EP|PAD|TAB)$", p_num, re.I):
                    continue
                if p_num in seen_pins:
                    continue
                seen_pins.add(p_num)

                raw_type = (
                    str(row[type_col]).strip().lower()
                    if (type_col is not None and type_col < len(row))
                    else ""
                )
                e_type = "unspecified"
                if any(k in p_name.upper() for k in ("GND", "VSS", "PGND", "AGND", "EP")):
                    e_type = "gnd"
                elif any(k in p_name.upper() for k in ("VDD", "VCC", "VIN", "VBAT", "3V3", "AVDD")) or "p" in raw_type or "pwr" in raw_type or "supply" in raw_type:
                    e_type = "power_in"
                elif "i/o" in raw_type or "io" in raw_type or "bi" in raw_type:
                    e_type = "bidirectional"
                elif raw_type in {"i", "in", "input"}:
                    e_type = "input"
                elif raw_type in {"o", "out", "output"}:
                    e_type = "output"
                elif "nc" in p_name.lower() or "no connect" in raw_type:
                    e_type = "nc"

                desc = (
                    str(row[desc_col]).strip()
                    if (desc_col is not None and desc_col < len(row))
                    else ""
                )
                candidates.append(
                    {
                        "pin_number": p_num.upper(),
                        "pin_name": p_name,
                        "electrical_type": e_type,
                        "description": desc[:240],
                        "source_page": page_num,
                    }
                )
    return candidates[:128]


def extract_datasheet_hints(
    pages: list[dict[str, Any]],
    filename: str = "",
    pdf_title: str = "",
) -> dict[str, Any]:
    """Run deterministic engineering heuristics over extracted datasheet text & tables."""
    front_text = "\n".join(str(p.get("text_content", "")) for p in pages[:6])
    full_sample = "\n".join(str(p.get("text_content", "")) for p in pages[:25])

    manufacturer = ""
    for mfg_name, pat in KNOWN_MANUFACTURERS:
        if pat.search(front_text):
            manufacturer = mfg_name
            break

    packages = sorted({m.group(1).upper() for m in PACKAGE_PATTERNS.finditer(full_sample)})
    interfaces = [iface for iface, pat in INTERFACE_PATTERNS if pat.search(full_sample)]

    category = ""
    for cat_name, pat in CATEGORY_RULES:
        if pat.search(front_text):
            category = cat_name
            break

    lcsc_match = LCSC_RE.search(filename) or LCSC_RE.search(front_text)
    lcsc_id = lcsc_match.group(1).upper() if lcsc_match else ""

    rev_match = REV_RE.search(front_text)
    revision = rev_match.group(1) if rev_match else ""

    rohs = bool(re.search(r"\bRoHS\b|\bLead-Free\b|\bPb-Free\b", full_sample, re.IGNORECASE))
    aec_q = sorted({m.group(0).upper() for m in re.finditer(r"\bAEC-Q\d{3}\b", full_sample, re.I)})

    candidate_pins = _extract_candidate_pins(pages)

    return {
        "detected_manufacturer": manufacturer,
        "detected_category": category,
        "detected_packages": packages,
        "detected_interfaces": interfaces,
        "detected_lcsc_id": lcsc_id,
        "detected_revision": revision,
        "rohs_mentioned": rohs,
        "automotive_qualifications": aec_q,
        "pdf_title": pdf_title,
        "candidate_pins_count": len(candidate_pins),
        "candidate_pins": candidate_pins,
    }


def parse_document_bytes(
    data: bytes,
    *,
    mime_type: str = "application/pdf",
    filename: str = "",
    extract_tables: bool = True,
) -> ParsedDocument:
    """Parse a PDF or text/Markdown specification document into indexed pages and TOC."""
    if mime_type != "application/pdf":
        text = data.decode("utf-8", errors="replace")
        chunks = re.split(r"\n(?=#{1,3}\s+)", text) if mime_type == "text/markdown" else [text]
        pages: list[dict[str, Any]] = []
        toc: list[dict[str, Any]] = []
        for idx, chunk in enumerate(chunks, start=1):
            clean = _clean_text(chunk)
            if not clean:
                continue
            first_line = clean.splitlines()[0].lstrip("#").strip()[:90]
            toc.append(
                {"level": 1, "title": first_line or f"Section {idx}", "page": len(pages) + 1}
            )
            pages.append(
                {
                    "page_number": len(pages) + 1,
                    "section_title": first_line,
                    "text_content": clean,
                    "tables_markdown": "",
                    "tables": [],
                    "image_count": 0,
                }
            )
        if not pages:
            pages = [
                {
                    "page_number": 1,
                    "section_title": "Document",
                    "text_content": _clean_text(text),
                    "tables_markdown": "",
                    "tables": [],
                    "image_count": 0,
                }
            ]
        hints = extract_datasheet_hints(pages, filename=filename)
        title = Path(filename).stem if filename else (toc[0]["title"] if toc else "Specification")
        return ParsedDocument(
            title=title,
            revision=hints.get("detected_revision", ""),
            page_count=len(pages),
            toc=toc,
            pages=pages,
            auto_hints=hints,
        )

    doc = fitz.open(stream=data, filetype="pdf")
    try:
        meta = doc.metadata or {}
        pdf_title = (meta.get("title") or "").strip()
        raw_toc = doc.get_toc(simple=True) or []
        toc = [
            {"level": int(lvl), "title": str(title).strip(), "page": max(1, int(pg))}
            for lvl, title, pg in raw_toc
            if str(title).strip()
        ]

        raw_pages_text: list[str] = []
        extracted_pages: list[dict[str, Any]] = []
        for idx in range(doc.page_count):
            page = doc.load_page(idx)
            p_text = _clean_text(str(page.get_text("text", sort=True)))
            raw_pages_text.append(p_text)
            tables_md, tables_struct = (
                _extract_tables_from_page(page) if extract_tables else ("", [])
            )
            img_count = len(page.get_images(full=False))
            extracted_pages.append(
                {
                    "page_number": idx + 1,
                    "section_title": "",
                    "text_content": p_text,
                    "tables_markdown": tables_md,
                    "tables": tables_struct,
                    "image_count": img_count,
                }
            )

        if not toc:
            toc = _detect_fallback_toc(raw_pages_text)

        sec_map = _assign_page_sections(doc.page_count, toc)
        for pg in extracted_pages:
            pg["section_title"] = sec_map.get(int(pg["page_number"]), "")

        hints = extract_datasheet_hints(extracted_pages, filename=filename, pdf_title=pdf_title)
        effective_title = (
            pdf_title
            if (pdf_title and not pdf_title.lower().endswith(".indd"))
            else (Path(filename).stem if filename else "Datasheet")
        )
        return ParsedDocument(
            title=effective_title,
            revision=hints.get("detected_revision", ""),
            page_count=doc.page_count,
            toc=toc,
            pages=extracted_pages,
            auto_hints=hints,
        )
    finally:
        doc.close()


def parse_document_bytes_safe(
    data: bytes,
    *,
    mime_type: str = "application/pdf",
    filename: str = "",
    timeout_s: float = 90.0,
) -> ParsedDocument:
    """Parse a document safely, isolating PyMuPDF table extraction from native crashes.

    Some vendor PDFs (e.g., Bosch BME280 p.29 register map) can trigger a native
    C-level crash inside MuPDF's ``find_tables()``. Running PDF table parsing in
    a short-lived subprocess protects the live MCP/Web server and automatically
    falls back to text+TOC indexing when a native crash occurs.
    """
    if mime_type != "application/pdf":
        return parse_document_bytes(data, mime_type=mime_type, filename=filename)

    worker_code = (
        "import json, sys; from pathlib import Path; "
        "from inventa.pdf_engine import parse_document_bytes; "
        "d = Path(sys.argv[1]).read_bytes(); "
        "p = parse_document_bytes(d, mime_type='application/pdf', filename=sys.argv[2], extract_tables=True); "
        "Path(sys.argv[3]).write_text(json.dumps({"
        "'title': p.title, 'revision': p.revision, 'page_count': p.page_count, "
        "'toc': p.toc, 'pages': p.pages, 'auto_hints': p.auto_hints"
        "}), encoding='utf-8')"
    )

    with tempfile.TemporaryDirectory(prefix="inventa-pdf-") as tmp_dir:
        tmp_pdf = Path(tmp_dir) / "input.pdf"
        tmp_json = Path(tmp_dir) / "parsed.json"
        tmp_pdf.write_bytes(data)
        try:
            # Invokes fixed sys.executable with hardcoded worker code and shell=False.
            proc = subprocess.run(  # noqa: S603  # nosec B603
                [sys.executable, "-c", worker_code, str(tmp_pdf), filename, str(tmp_json)],
                capture_output=True,
                text=True,
                timeout=timeout_s,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            logger.warning(
                "Isolated PDF table parse failed (%s) for %s; falling back to text-only.",
                exc,
                filename,
            )
            proc = None

        if proc is not None and proc.returncode == 0 and tmp_json.is_file():
            payload = json.loads(tmp_json.read_text(encoding="utf-8"))
            return ParsedDocument(
                title=str(payload["title"]),
                revision=str(payload["revision"]),
                page_count=int(payload["page_count"]),
                toc=list(payload["toc"]),
                pages=list(payload["pages"]),
                auto_hints=dict(payload["auto_hints"]),
            )

    logger.warning(
        "PyMuPDF table extraction crashed or timed out for %s; retrying text+TOC only.",
        filename,
    )
    fallback = parse_document_bytes(
        data,
        mime_type=mime_type,
        filename=filename,
        extract_tables=False,
    )
    fallback.auto_hints["table_extraction_skipped"] = True
    return fallback


def render_pdf_page_to_png(
    pdf_path: Path,
    output_png_path: Path,
    *,
    page_number: int = 1,
    dpi: int = 180,
    crop_box: tuple[float, float, float, float] | None = None,
    highlight_terms: list[str] | None = None,
) -> dict[str, Any]:
    """Render a 1-indexed PDF page (or crop region) to a crisp PNG with optional highlights."""
    clamped_dpi = max(72, min(int(dpi), 300))
    doc = fitz.open(str(pdf_path))
    try:
        if doc.page_count < 1:
            raise ValueError("PDF has 0 pages.")
        if page_number < 1 or page_number > doc.page_count:
            raise ValueError(f"page_number {page_number} out of range (1..{doc.page_count}).")
        page = doc.load_page(page_number - 1)
        rect = page.rect

        highlight_hits = 0
        if highlight_terms:
            shape = page.new_shape()
            for term in highlight_terms:
                clean_term = term.strip()
                if not clean_term:
                    continue
                for quad_rect in page.search_for(clean_term)[:40]:
                    padded = fitz.Rect(
                        quad_rect.x0 - 2,
                        quad_rect.y0 - 2,
                        quad_rect.x1 + 2,
                        quad_rect.y1 + 2,
                    )
                    shape.draw_rect(padded)
                    highlight_hits += 1
            if highlight_hits > 0:
                shape.finish(
                    color=(0.88, 0.42, 0.0),
                    fill=(1.0, 0.85, 0.15),
                    fill_opacity=0.32,
                    width=1.4,
                )
                shape.commit(overlay=True)

        clip_rect: fitz.Rect | None = None
        if crop_box is not None:
            x0, y0, x1, y1 = crop_box
            if x1 <= x0 or y1 <= y0:
                raise ValueError("Invalid crop_box: require x0 < x1 and y0 < y1.")
            if 0.0 <= x0 <= 1.0 and 0.0 <= y0 <= 1.0 and 0.0 <= x1 <= 1.0 and 0.0 <= y1 <= 1.0:
                clip_rect = fitz.Rect(
                    rect.x0 + x0 * rect.width,
                    rect.y0 + y0 * rect.height,
                    rect.x0 + x1 * rect.width,
                    rect.y0 + y1 * rect.height,
                )
            else:
                clip_rect = fitz.Rect(x0, y0, x1, y1) & rect

        pix = page.get_pixmap(dpi=clamped_dpi, clip=clip_rect, alpha=False)
        output_png_path.parent.mkdir(parents=True, exist_ok=True)
        pix.save(str(output_png_path))

        return {
            "png_path": str(output_png_path),
            "page_number": page_number,
            "page_count": doc.page_count,
            "dpi": clamped_dpi,
            "width_px": pix.width,
            "height_px": pix.height,
            "highlight_hits": highlight_hits,
        }
    finally:
        # Close without saving so temporary highlight overlays never touch the CAS PDF
        doc.close()
