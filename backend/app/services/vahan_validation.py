"""Parse and validate aggregate EV registration flows; never infer active stock."""
import csv
import io
import itertools
import re
from collections import Counter
from datetime import date
from typing import Any

from openpyxl import load_workbook

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_ROWS = 10_000

ALIASES = {
    "state": {"state", "state name", "state ut", "state or ut"},
    "district": {"district", "district name"},
    "rto": {"rto", "rto code", "registering authority", "registration office"},
    "year": {"year", "registration year"},
    "month": {"month", "registration month"},
    "vehicle_category": {"vehicle category", "vehicle class", "vehicle type", "category"},
    "fuel_type": {"fuel type", "fuel", "fuel category"},
    "registration_count": {"registration count", "registrations", "registration", "ev registrations", "count"},
}
REQUIRED = {"state", "district", "year", "month", "vehicle_category", "fuel_type", "registration_count"}
CATEGORIES = {
    "two wheeler": "Two-Wheeler", "2w": "Two-Wheeler", "2 wheeler": "Two-Wheeler",
    "two wheeler non transport": "Two-Wheeler", "scooter": "Two-Wheeler", "motorcycle": "Two-Wheeler",
    "three wheeler": "Three-Wheeler", "3w": "Three-Wheeler", "3 wheeler": "Three-Wheeler",
    "auto rickshaw": "Three-Wheeler", "e rickshaw": "Three-Wheeler",
    "car": "Car", "four wheeler": "Car", "4w": "Car", "motor car": "Car", "lmv": "Car",
    "bus": "Bus", "buses": "Bus", "omnibus": "Bus",
    "goods vehicle": "Goods Vehicle", "goods carrier": "Goods Vehicle", "truck": "Goods Vehicle",
    "other": "Other",
}
ELECTRIC_FUELS = {"electric", "electric bov", "electricity", "ev", "battery operated", "battery operated vehicle"}


def _key(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").strip().casefold()).strip()


def _text(value: Any) -> str:
    return " ".join(str(value or "").strip().split())


def district_matches(source: str, project: str, state: str) -> bool:
    """Recognize the documented Belgaum/Belagavi district name change."""
    left, right = _text(source).casefold(), _text(project).casefold()
    return left == right or (state.casefold() == "karnataka" and {left, right} == {"belgaum", "belagavi"})


def _integer(value: Any, label: str, row_number: int, *, minimum: int, maximum: int) -> int:
    raw = _text(value).replace(",", "")
    if isinstance(value, float) and value.is_integer():
        raw = str(int(value))
    if not re.fullmatch(r"\d+", raw):
        raise ValueError(f"Row {row_number}: {label} must be a whole number.")
    number = int(raw)
    if not minimum <= number <= maximum:
        raise ValueError(f"Row {row_number}: {label} must be between {minimum} and {maximum}.")
    return number


def _table(filename: str, content: bytes) -> tuple[list[Any], list[list[Any]]]:
    suffix = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if suffix == "csv":
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValueError("CSV must use UTF-8 text encoding.") from exc
        reader = csv.reader(io.StringIO(text, newline=""))
        rows = list(itertools.islice(reader, MAX_ROWS + 2))
    elif suffix == "xlsx":
        try:
            workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
            if len(workbook.worksheets) != 1:
                raise ValueError("XLSX must contain exactly one worksheet to avoid an ambiguous import.")
            rows = [list(row) for row in itertools.islice(workbook.active.iter_rows(values_only=True), MAX_ROWS + 2)]
            workbook.close()
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError("XLSX file could not be read.") from exc
    else:
        raise ValueError("Upload a .csv or .xlsx file.")
    if not rows or not rows[0]:
        raise ValueError("Dataset is empty or has no header row.")
    if len(rows) - 1 > MAX_ROWS:
        raise ValueError(f"Dataset exceeds the {MAX_ROWS:,}-row limit.")
    return rows[0], rows[1:]


def _columns(headers: list[Any]) -> dict[str, int]:
    mapped: dict[str, int] = {}
    for index, header in enumerate(headers):
        canonical = next((name for name, choices in ALIASES.items() if _key(header) in choices), None)
        if canonical:
            if canonical in mapped:
                raise ValueError(f"Ambiguous columns: more than one column maps to {canonical}.")
            mapped[canonical] = index
    missing = sorted(REQUIRED - mapped.keys())
    if missing:
        raise ValueError("Missing required columns: " + ", ".join(missing) + ".")
    return mapped


def quality_summary(rows: list[dict], *, extra_warnings: list[str] | None = None) -> dict:
    periods = sorted({(row["year"], row["month"]) for row in rows})
    missing: list[str] = []
    if periods:
        cursor = date(*periods[0], 1)
        end = date(*periods[-1], 1)
        while cursor <= end:
            if (cursor.year, cursor.month) not in periods:
                missing.append(cursor.strftime("%Y-%m"))
            cursor = date(cursor.year + (cursor.month == 12), cursor.month % 12 + 1, 1)
    warnings = list(extra_warnings or [])
    if missing:
        warnings.append(f"{len(missing)} month(s) missing within the dataset date range.")
    unknown = sum(row.get("category_unknown", 0) for row in rows)
    if unknown:
        warnings.append(f"{unknown} row(s) have an unmapped vehicle class; grouped as Other.")
    if any(not row.get("rto") for row in rows):
        warnings.append("RTO is absent on some rows; district-level RTO reconciliation is unavailable.")
    partial_years = sorted(year for year in {year for year, _ in periods}
                           if sum(1 for period_year, _ in periods if period_year == year) < 12)
    if partial_years:
        warnings.append("Partial calendar year(s): " + ", ".join(map(str, partial_years)) + ". Annual totals are period totals, not full-year totals.")
    return {
        "row_count": len(rows), "months_represented": len(periods), "partial_years": partial_years,
        "total_months_in_range": len(periods) + len(missing), "missing_months": missing,
        "unknown_vehicle_classes": unknown, "warnings": warnings,
    }


def validate_upload(filename: str, content: bytes, *, state: str, district: str | None) -> dict:
    if not content:
        raise ValueError("Dataset is empty.")
    if len(content) > MAX_UPLOAD_BYTES:
        raise ValueError("File exceeds the 5 MB upload limit.")
    headers, data_rows = _table(filename, content)
    mapping = _columns(headers)
    parsed: list[dict] = []
    errors: list[str] = []
    seen: set[tuple] = set()
    for row_number, values in enumerate(data_rows, start=2):
        if not any(value is not None and str(value).strip() for value in values):
            continue
        def field(name: str) -> Any:
            index = mapping.get(name)
            return values[index] if index is not None and index < len(values) else None
        try:
            row_state, row_district = _text(field("state")), _text(field("district"))
            if not row_state or not row_district:
                raise ValueError(f"Row {row_number}: state and district are required.")
            if row_state.casefold() != state.strip().casefold() or (district and not district_matches(row_district, district, state)):
                raise ValueError(f"Row {row_number}: geography does not match the project ({state}{', ' + district if district else ''}).")
            year = _integer(field("year"), "year", row_number, minimum=2000, maximum=2100)
            month = _integer(field("month"), "month", row_number, minimum=1, maximum=12)
            count = _integer(field("registration_count"), "registration_count", row_number, minimum=0, maximum=1_000_000_000)
            original_category = _text(field("vehicle_category"))
            original_fuel = _text(field("fuel_type"))
            if not original_category or not original_fuel:
                raise ValueError(f"Row {row_number}: vehicle category and fuel type are required.")
            if _key(original_fuel) not in ELECTRIC_FUELS:
                raise ValueError(f"Row {row_number}: fuel type {original_fuel!r} is not recognized as electric; import EV rows only.")
            category = CATEGORIES.get(_key(original_category), "Other")
            rto = _text(field("rto")) or None
            duplicate_key = (row_state.casefold(), row_district.casefold(), (rto or "").casefold(), year, month, category)
            if duplicate_key in seen:
                raise ValueError(f"Row {row_number}: duplicate aggregate key (geography, RTO, period, vehicle category).")
            seen.add(duplicate_key)
            parsed.append({
                "state": row_state, "district": row_district, "rto": rto,
                "year": year, "month": month, "vehicle_category": category,
                "original_vehicle_category": original_category, "fuel_type": "Electric",
                "original_fuel_type": original_fuel, "registration_count": count,
                "category_unknown": int(_key(original_category) not in CATEGORIES),
            })
        except ValueError as exc:
            if len(errors) < 25:
                errors.append(str(exc))
    if not parsed and not errors:
        errors.append("Dataset has no data rows.")
    quality = quality_summary(parsed, extra_warnings=[
        "Geography names were checked against this project's state and district, but administrative boundary identities were not independently verified."
    ])
    return {
        "valid": not errors, "errors": errors, "rows": parsed,
        "column_mapping": {name: str(headers[index]) for name, index in mapping.items()},
        "preview": parsed[:10], "quality": quality,
    }
