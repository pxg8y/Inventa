"""Unit tests for SI engineering unit parser and CAS storage vault."""

from __future__ import annotations

from pathlib import Path

import pytest

from inventa.storage import CASVault, detect_mime_and_ext
from inventa.units import (
    format_si,
    normalize_spec_triple,
    normalize_unit_and_value,
    parse_engineering_quantity,
)


def test_si_unit_parsing_and_rkm() -> None:
    q1 = parse_engineering_quantity("4.7 kΩ")
    assert q1.si_base_unit == "Ohm"
    assert q1.si_value == pytest.approx(4700.0)

    q2 = parse_engineering_quantity("5k1")
    assert q2.si_base_unit == "Ohm"
    assert q2.si_value == pytest.approx(5100.0)

    q3 = parse_engineering_quantity("2R2")
    assert q3.si_base_unit == "Ohm"
    assert q3.si_value == pytest.approx(2.2)

    q4 = parse_engineering_quantity("100 nF")
    assert q4.si_base_unit == "F"
    assert q4.si_value == pytest.approx(1e-7)

    q5 = parse_engineering_quantity("45 µA")
    assert q5.si_base_unit == "A"
    assert q5.si_value == pytest.approx(4.5e-5)

    q_range = parse_engineering_quantity("4.5V to 28V")
    assert q_range.si_base_unit == "V"
    assert q_range.min_si == pytest.approx(4.5)
    assert q_range.max_si == pytest.approx(28.0)

    q_temp = parse_engineering_quantity("-40°C .. +125°C")
    assert q_temp.si_base_unit == "degC"
    assert q_temp.min_si == pytest.approx(-40.0)
    assert q_temp.max_si == pytest.approx(125.0)

    val_m, base_m = normalize_unit_and_value(100.0, "mil")
    assert base_m == "m"
    assert val_m == pytest.approx(0.00254)


def test_normalize_spec_triple_and_format() -> None:
    norm = normalize_spec_triple(4.5, 12.0, 28.0, unit="V")
    assert norm.si_min == pytest.approx(4.5)
    assert norm.si_typ == pytest.approx(12.0)
    assert norm.si_max == pytest.approx(28.0)
    assert norm.si_base_unit == "V"

    fallback = normalize_spec_triple(None, None, None, unit="", text_val="400 kHz")
    assert fallback.si_typ == pytest.approx(4e5)
    assert fallback.si_base_unit == "Hz"

    assert format_si(4700.0, "Ohm") == "4.7 kOhm"
    assert format_si(4.5e-5, "A") == "45 µA"
    assert format_si(25.0, "degC") == "25 degC"
    assert format_si(None, "V") == "—"


def test_cas_vault_deduplication_and_security(tmp_path: Path) -> None:
    vault = CASVault(tmp_path, max_bytes=1024 * 1024)

    fake_pdf = b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\n%%EOF"
    b1 = vault.store_bytes(fake_pdf, filename_hint="part1.pdf")
    b2 = vault.store_bytes(fake_pdf, filename_hint="duplicate.pdf")
    assert b1.sha256 == b2.sha256
    assert b1.relpath == b2.relpath
    assert b1.abspath.is_file()

    # Reject HTML login/CAPTCHA wall masquerading as PDF
    html_bytes = b"<!DOCTYPE html><html><body>Please solve CAPTCHA</body></html>"
    with pytest.raises(ValueError, match="HTML page"):
        vault.store_bytes(html_bytes, filename_hint="fake.pdf", mime_hint="application/pdf")

    # Reject empty payload
    with pytest.raises(ValueError, match="empty"):
        detect_mime_and_ext(b"")

    # Block path traversal
    with pytest.raises(ValueError, match="Path traversal"):
        vault.resolve_blob_path("../../etc/passwd")

    # Audit consistency & orphan purge
    audit_ok = vault.audit_consistency({b1.relpath})
    assert audit_ok.healthy is True
    assert audit_ok.orphaned_relpaths == []

    audit_orphan = vault.audit_consistency(set())
    assert len(audit_orphan.orphaned_relpaths) == 1
    removed = vault.purge_unreferenced(set())
    assert removed == 1
    assert not b1.abspath.exists()
