"""Deterministic engineering SI unit parser, normalizer, and formatter.

Supports standard SI prefixes (f, p, n, u/µ/μ, m, c, k/K, M/Meg, G, T),
RKM component notation (e.g. '4k7' -> 4700 Ohm, '5k1' -> 5100 Ohm, '100nF'),
imperial electronics dimensions (mil, inch), temperatures (°C, K), and ranges.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

SI_PREFIXES: dict[str, float] = {
    "f": 1e-15,
    "p": 1e-12,
    "n": 1e-9,
    "u": 1e-6,
    "µ": 1e-6,
    "μ": 1e-6,
    "m": 1e-3,
    "c": 1e-2,
    "": 1.0,
    "k": 1e3,
    "K": 1e3,
    "M": 1e6,
    "Meg": 1e6,
    "meg": 1e6,
    "G": 1e9,
    "T": 1e12,
}

# Canonical base units (case-sensitive after cleanup)
BASE_UNIT_ALIASES: dict[str, tuple[str, float]] = {
    "V": ("V", 1.0),
    "v": ("V", 1.0),
    "VDC": ("V", 1.0),
    "VAC": ("V", 1.0),
    "Vrms": ("V", 1.0),
    "Vpp": ("V", 1.0),
    "A": ("A", 1.0),
    "a": ("A", 1.0),
    "ADC": ("A", 1.0),
    "Arms": ("A", 1.0),
    "W": ("W", 1.0),
    "w": ("W", 1.0),
    "Ohm": ("Ohm", 1.0),
    "ohm": ("Ohm", 1.0),
    "ohms": ("Ohm", 1.0),
    "OHM": ("Ohm", 1.0),
    "Ω": ("Ohm", 1.0),
    "Ω": ("Ohm", 1.0),
    "R": ("Ohm", 1.0),
    "F": ("F", 1.0),
    "H": ("H", 1.0),
    "Hz": ("Hz", 1.0),
    "hz": ("Hz", 1.0),
    "HZ": ("Hz", 1.0),
    "sps": ("sps", 1.0),
    "SPS": ("sps", 1.0),
    "bps": ("bps", 1.0),
    "baud": ("bps", 1.0),
    "B": ("B", 1.0),
    "bit": ("bit", 1.0),
    "s": ("s", 1.0),
    "sec": ("s", 1.0),
    "m": ("m", 1.0),
    "g": ("kg", 1e-3),
    "N": ("N", 1.0),
    "Pa": ("Pa", 1.0),
    "bar": ("Pa", 1e5),
    "lm": ("lm", 1.0),
    "cd": ("cd", 1.0),
    "lx": ("lx", 1.0),
}

# Exact non-prefixed special units
DIRECT_UNIT_MAP: dict[str, tuple[str, float]] = {
    "°C": ("degC", 1.0),
    "℃": ("degC", 1.0),
    "degC": ("degC", 1.0),
    "C_temp": ("degC", 1.0),
    "°C/W": ("K/W", 1.0),
    "K/W": ("K/W", 1.0),
    "K": ("K", 1.0),
    "%": ("%", 1.0),
    "ppm": ("ppm", 1.0),
    "ppm/°C": ("ppm/K", 1.0),
    "ppm/K": ("ppm/K", 1.0),
    "dB": ("dB", 1.0),
    "dBm": ("dBm", 1.0),
    "dBi": ("dBi", 1.0),
    "mil": ("m", 2.54e-5),
    "mils": ("m", 2.54e-5),
    "in": ("m", 0.0254),
    "inch": ("m", 0.0254),
    "inches": ("m", 0.0254),
    "kg": ("kg", 1.0),
    "min": ("s", 60.0),
    "h": ("s", 3600.0),
    "hr": ("s", 3600.0),
    "mAh": ("C_charge", 3.6),
    "Ah": ("C_charge", 3600.0),
}

_RKM_RE = re.compile(r"^\s*([+-]?\d+)([RrkKmMuUnNpPµμ])(\d+)\s*([A-Za-zΩΩ°%]*)\s*$")
_QTY_RE = re.compile(
    r"^\s*(?:±|\+/-|~|typ\.?\s*|max\.?\s*|min\.?\s*)?"
    r"([+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?)"
    r"\s*([^\s,;()]+(?:/[A-Za-z°℃]+)?)\s*$"
)
_RANGE_SPLIT_RE = re.compile(r"\s*(?:\.\.\.?|to|–|—|~|(?<=\d)\s*-\s*(?=[+-]?\d))\s*", re.IGNORECASE)


@dataclass(slots=True, frozen=True)
class ParsedQuantity:
    """Normalized engineering quantity."""

    raw: str
    value: float | None
    unit: str
    si_value: float | None
    si_base_unit: str
    min_si: float | None = None
    max_si: float | None = None


@dataclass(slots=True, frozen=True)
class SpecSINormalized:
    """Normalized min/typ/max triple in canonical SI base units."""

    si_min: float | None
    si_typ: float | None
    si_max: float | None
    si_base_unit: str


def resolve_unit_factor(raw_unit: str) -> tuple[str, float]:
    """Return (canonical_base_unit, multiplier_to_base) for a unit string."""
    u = (raw_unit or "").strip()
    if not u:
        return ("", 1.0)

    # Normalize common unicode / spelling variants
    u_clean = (
        u.replace("Kohms", "kOhm")
        .replace("kohms", "kOhm")
        .replace("Mohms", "MOhm")
        .replace("mohms", "mOhm")
        .replace("Ohms", "Ohm")
        .replace("ohms", "Ohm")
        .replace("deg C", "°C")
        .replace("° C", "°C")
    )

    if u_clean in DIRECT_UNIT_MAP:
        return DIRECT_UNIT_MAP[u_clean]
    if u_clean in BASE_UNIT_ALIASES:
        return BASE_UNIT_ALIASES[u_clean]

    # Try matching prefix + base unit (longest prefix first, e.g. 'Meg')
    for prefix in sorted(SI_PREFIXES.keys(), key=len, reverse=True):
        if not prefix:
            continue
        if u_clean.startswith(prefix):
            rest = u_clean[len(prefix) :]
            if rest in BASE_UNIT_ALIASES:
                # Guard: 'min' is handled in DIRECT_UNIT_MAP, 'm' alone is meter
                base_name, base_mult = BASE_UNIT_ALIASES[rest]
                return (base_name, SI_PREFIXES[prefix] * base_mult)

    return (u_clean, 1.0)


def normalize_unit_and_value(value: float | None, unit: str) -> tuple[float | None, str]:
    """Convert numeric value + unit into (si_value, si_base_unit)."""
    base_unit, factor = resolve_unit_factor(unit)
    if value is None or math.isnan(value) or math.isinf(value):
        return (None, base_unit)
    return (float(value) * factor, base_unit)


def parse_engineering_quantity(expr: str | float | int) -> ParsedQuantity:
    """Parse an engineering value, RKM code, or range string into SI units."""
    if isinstance(expr, int | float):
        val = float(expr)
        return ParsedQuantity(
            raw=str(expr),
            value=val,
            unit="",
            si_value=val,
            si_base_unit="",
            min_si=val,
            max_si=val,
        )

    raw = (expr or "").strip()
    if not raw:
        return ParsedQuantity(raw="", value=None, unit="", si_value=None, si_base_unit="")

    # 1. Check range expressions like "4.5V to 28V" or "-40 .. +125 °C"
    parts = _RANGE_SPLIT_RE.split(raw)
    if len(parts) == 2 and parts[0].strip() and parts[1].strip():
        left = parse_engineering_quantity(parts[0])
        right = parse_engineering_quantity(parts[1])
        if left.value is not None and right.value is not None:
            effective_unit = right.unit or left.unit
            l_si, base_u = normalize_unit_and_value(left.value, left.unit or effective_unit)
            r_si, r_base = normalize_unit_and_value(right.value, right.unit or effective_unit)
            final_base = base_u or r_base
            if l_si is not None and r_si is not None:
                lo, hi = min(l_si, r_si), max(l_si, r_si)
                mid = (lo + hi) / 2.0
                return ParsedQuantity(
                    raw=raw,
                    value=mid,
                    unit=effective_unit,
                    si_value=mid,
                    si_base_unit=final_base,
                    min_si=lo,
                    max_si=hi,
                )

    # 2. Check RKM notation like "4k7", "5k1", "2R2", "100n"
    rkm = _RKM_RE.match(raw)
    if rkm:
        int_part, code, frac_part, trailing_unit = rkm.groups()
        numeric = float(f"{int_part}.{frac_part}")
        code_norm = code
        inferred_base = trailing_unit
        if code in {"R", "r"}:
            mult = 1.0
            inferred_base = inferred_base or "Ohm"
        else:
            if code in {"K"}:
                code_norm = "k"
            elif code in {"U"}:
                code_norm = "u"
            elif code in {"N"}:
                code_norm = "n"
            elif code in {"P"}:
                code_norm = "p"
            mult = SI_PREFIXES.get(code_norm, 1.0)
            if not inferred_base and code_norm in {"k", "M"}:
                inferred_base = "Ohm"
            elif not inferred_base and code_norm in {"u", "µ", "μ", "n", "p"}:
                inferred_base = "F"
        base_unit, unit_mult = resolve_unit_factor(inferred_base)
        si_val = numeric * mult * (unit_mult if trailing_unit else 1.0)
        unit_str = f"{'' if code in {'R', 'r'} else code_norm}{base_unit}"
        return ParsedQuantity(
            raw=raw,
            value=numeric,
            unit=unit_str,
            si_value=si_val,
            si_base_unit=base_unit,
            min_si=si_val,
            max_si=si_val,
        )

    # 3. Standard number + optional unit
    m = _QTY_RE.match(raw)
    if m:
        num_s, unit_s = m.groups()
        val = float(num_s)
        si_val, base_u = normalize_unit_and_value(val, unit_s)
        return ParsedQuantity(
            raw=raw,
            value=val,
            unit=unit_s,
            si_value=si_val,
            si_base_unit=base_u,
            min_si=si_val,
            max_si=si_val,
        )

    # 4. Bare number fallback
    try:
        val = float(raw)
        return ParsedQuantity(
            raw=raw,
            value=val,
            unit="",
            si_value=val,
            si_base_unit="",
            min_si=val,
            max_si=val,
        )
    except ValueError:
        return ParsedQuantity(raw=raw, value=None, unit="", si_value=None, si_base_unit="")


def normalize_spec_triple(
    min_val: float | None,
    typ_val: float | None,
    max_val: float | None,
    unit: str = "",
    text_val: str = "",
) -> SpecSINormalized:
    """Normalize a spec's (min_val, typ_val, max_val, unit) or fallback text_val."""
    si_min, base_u = normalize_unit_and_value(min_val, unit)
    si_typ, base_u2 = normalize_unit_and_value(typ_val, unit)
    si_max, base_u3 = normalize_unit_and_value(max_val, unit)
    final_base = base_u or base_u2 or base_u3

    if si_min is None and si_typ is None and si_max is None and text_val:
        parsed = parse_engineering_quantity(f"{text_val} {unit}".strip())
        if parsed.si_value is not None:
            return SpecSINormalized(
                si_min=parsed.min_si,
                si_typ=parsed.si_value,
                si_max=parsed.max_si,
                si_base_unit=parsed.si_base_unit or final_base,
            )

    return SpecSINormalized(
        si_min=si_min,
        si_typ=si_typ,
        si_max=si_max,
        si_base_unit=final_base,
    )


def format_si(si_value: float | None, base_unit: str = "") -> str:
    """Format an SI base value with engineering prefixes (e.g. 4700 Ohm -> '4.7 kOhm')."""
    if si_value is None:
        return "—"
    if si_value == 0 or base_unit in {"degC", "K", "%", "dB", "dBm", "ppm"}:
        return f"{si_value:g} {base_unit}".strip()

    abs_v = abs(si_value)
    tiers = [
        (1e12, "T"),
        (1e9, "G"),
        (1e6, "M"),
        (1e3, "k"),
        (1.0, ""),
        (1e-3, "m"),
        (1e-6, "µ"),
        (1e-9, "n"),
        (1e-12, "p"),
        (1e-15, "f"),
    ]
    for scale, prefix in tiers:
        if abs_v >= scale * 0.999999:
            scaled = si_value / scale
            return f"{scaled:.4g} {prefix}{base_unit}".strip()
    scaled = si_value / 1e-15
    return f"{scaled:.4g} f{base_unit}".strip()
