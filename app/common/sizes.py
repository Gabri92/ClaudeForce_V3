"""Company size bands: parse the search size text and check a headcount against it (pure)."""

from __future__ import annotations

import re

Band = tuple[int, int | None]  # (lower, upper); upper None = open band such as "5001+"

TOLERANCE = 0.2  # a headcount this far outside a band is still accepted (figures are rough)
MAX_EMPLOYEES = 10_000_000  # larger figures are not believed

_THOUSANDS = re.compile(r"(?<=\d)[.,](?=\d{3}(?!\d))")  # 5,001 -> 5001; 1.5 stays
_BANDS_SEPARATOR = re.compile(r";|,\s")  # a comma without a space is never a separator
_RANGE = re.compile(r"^(\d+)\s*[-–—]\s*(\d+)\b")
_OPEN = re.compile(r"^(\d+)\s*\+")


def parse_size_bands(size: str) -> list[Band]:
    """The bands of a size text such as "25-500", "5,001+" or "51-200, 201-500", in order.

    Bands are split on ";" or ", " (comma and space) after thousands separators are removed.
    Pieces that are not a band are ignored; [] when nothing can be parsed (no filtering).
    """
    bands: list[Band] = []
    for token in _BANDS_SEPARATOR.split(_THOUSANDS.sub("", size or "")):
        token = token.strip()
        found = _RANGE.match(token)
        if found:
            low, high = int(found.group(1)), int(found.group(2))
            if low <= high:
                bands.append((low, high))
            continue
        found = _OPEN.match(token)
        if found:
            bands.append((int(found.group(1)), None))
    return bands


def clean_employees(value: object) -> int | None:
    """The headcount from an int, an integral float or a numeric text ("5000", "5,000",
    "5.000", "5000+", "~5000"), if it is in 1..10M; else None. A bool is never a headcount."""
    if isinstance(value, bool):
        return None
    number: int | None = None
    if isinstance(value, int):
        number = value
    elif isinstance(value, float):
        number = int(value) if value.is_integer() else None
    elif isinstance(value, str):
        text = _THOUSANDS.sub("", value.strip().lstrip("~≈ ").rstrip("+ "))
        number = int(text) if text.isascii() and text.isdigit() else None
    if number is None or not 1 <= number <= MAX_EMPLOYEES:
        return None
    return number


def _outside_band(low: int, high: int | None, band: Band) -> bool:
    """True if the headcount range low..high does not touch the band (with tolerance)."""
    b_low, b_high = band
    if b_high is not None and low > b_high * (1 + TOLERANCE):
        return True
    return high is not None and high < b_low * (1 - TOLERANCE)


def outside_range(employees: int | None, bands: list[Band]) -> bool:
    """True if the headcount is known and outside EVERY band (each with 20% tolerance)."""
    if employees is None or not bands:
        return False
    return all(_outside_band(employees, employees, band) for band in bands)


def hint_outside_range(size_hint: str, bands: list[Band]) -> bool:
    """True if the size band the source shows lies entirely outside every searched band."""
    hints = parse_size_bands(size_hint)
    if not hints or not bands:
        return False
    return all(_outside_band(low, high, band) for low, high in hints for band in bands)
