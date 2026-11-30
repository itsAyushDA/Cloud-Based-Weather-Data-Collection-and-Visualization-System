"""Service layer for loading and querying the Italy weather CSV dataset."""

from __future__ import annotations

import csv
import os
from datetime import datetime
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parent / "data"
CSV_FILE = DATA_DIR / "Italy_weather_data.csv"


def _parse_float(value: str) -> float | None:
    try:
        return float(value)
    except (ValueError, TypeError):
        return None


def _parse_date(value: str) -> datetime | None:
    for fmt in ("%d-%m-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(value.strip(), fmt)
        except ValueError:
            continue
    return None


def load_dataset(filepath: str | Path | None = None) -> list[dict[str, Any]]:
    """Load the Italy weather CSV dataset into a list of dictionaries."""
    path = Path(filepath) if filepath else CSV_FILE
    if not path.exists():
        raise FileNotFoundError(f"Dataset not found at {path}")

    rows: list[dict[str, Any]] = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            parsed_date = _parse_date(row.get("Date", ""))
            rows.append({
                "country": (row.get("Country") or "").strip(),
                "date": parsed_date.strftime("%Y-%m-%d") if parsed_date else row.get("Date", "").strip(),
                "year": parsed_date.year if parsed_date else None,
                "month": parsed_date.month if parsed_date else None,
                "temp_max": _parse_float(row.get("Temp_Max")),
                "temp_min": _parse_float(row.get("Temp_Min")),
                "temp_mean": _parse_float(row.get("Temp_Mean")),
                "precipitation": _parse_float(row.get("Precipitation_Sum")),
                "windspeed_max": _parse_float(row.get("Windspeed_Max")),
                "windgusts_max": _parse_float(row.get("Windgusts_Max")),
                "sunshine_duration": _parse_float(row.get("Sunshine_Duration")),
            })
    return rows


# Module-level cache so we don't re-read the CSV on every request
_DATASET_CACHE: list[dict[str, Any]] | None = None


def get_dataset() -> list[dict[str, Any]]:
    """Return the cached dataset, loading it on first access."""
    global _DATASET_CACHE
    if _DATASET_CACHE is None:
        _DATASET_CACHE = load_dataset()
    return _DATASET_CACHE


def filter_dataset(
    data: list[dict[str, Any]],
    year: int | None = None,
    month: int | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> list[dict[str, Any]]:
    """Filter dataset rows by year, month, and/or date range."""
    filtered = data
    if year is not None:
        filtered = [r for r in filtered if r["year"] == year]
    if month is not None:
        filtered = [r for r in filtered if r["month"] == month]
    if start_date:
        filtered = [r for r in filtered if r["date"] >= start_date]
    if end_date:
        filtered = [r for r in filtered if r["date"] <= end_date]
    return filtered


def compute_stats(data: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute summary statistics for a list of weather records."""
    if not data:
        return {"count": 0}

    def _safe_values(key: str) -> list[float]:
        return [r[key] for r in data if r[key] is not None]

    temps_max = _safe_values("temp_max")
    temps_min = _safe_values("temp_min")
    temps_mean = _safe_values("temp_mean")
    precip = _safe_values("precipitation")
    wind = _safe_values("windspeed_max")
    sunshine = _safe_values("sunshine_duration")

    def _avg(vals: list[float]) -> float | None:
        return round(sum(vals) / len(vals), 2) if vals else None

    return {
        "count": len(data),
        "date_range": {
            "start": data[0]["date"],
            "end": data[-1]["date"],
        },
        "temperature": {
            "max_recorded": round(max(temps_max), 1) if temps_max else None,
            "min_recorded": round(min(temps_min), 1) if temps_min else None,
            "avg_mean": _avg(temps_mean),
            "avg_max": _avg(temps_max),
            "avg_min": _avg(temps_min),
        },
        "precipitation": {
            "total": round(sum(precip), 2) if precip else None,
            "avg_daily": _avg(precip),
            "max_daily": round(max(precip), 1) if precip else None,
            "rainy_days": sum(1 for v in precip if v > 0),
        },
        "wind": {
            "max_speed": round(max(wind), 1) if wind else None,
            "avg_max_speed": _avg(wind),
        },
        "sunshine": {
            "avg_duration": _avg(sunshine),
            "max_duration": round(max(sunshine), 2) if sunshine else None,
        },
    }


def monthly_averages(data: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Compute monthly averages across the entire dataset."""
    buckets: dict[int, list[dict[str, Any]]] = {}
    for row in data:
        m = row.get("month")
        if m is not None:
            buckets.setdefault(m, []).append(row)

    month_names = [
        "", "January", "February", "March", "April", "May", "June",
        "July", "August", "September", "October", "November", "December",
    ]

    result = []
    for month_num in sorted(buckets.keys()):
        rows = buckets[month_num]
        stats = compute_stats(rows)
        result.append({
            "month": month_num,
            "month_name": month_names[month_num] if 1 <= month_num <= 12 else str(month_num),
            "avg_temp_max": stats["temperature"]["avg_max"],
            "avg_temp_min": stats["temperature"]["avg_min"],
            "avg_temp_mean": stats["temperature"]["avg_mean"],
            "total_precipitation": stats["precipitation"]["total"],
            "avg_wind_max": stats["wind"]["avg_max_speed"],
            "avg_sunshine": stats["sunshine"]["avg_duration"],
            "record_count": stats["count"],
        })
    return result


def yearly_averages(data: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Compute yearly averages across the entire dataset."""
    buckets: dict[int, list[dict[str, Any]]] = {}
    for row in data:
        y = row.get("year")
        if y is not None:
            buckets.setdefault(y, []).append(row)

    result = []
    for yr in sorted(buckets.keys()):
        rows = buckets[yr]
        stats = compute_stats(rows)
        result.append({
            "year": yr,
            "avg_temp_max": stats["temperature"]["avg_max"],
            "avg_temp_min": stats["temperature"]["avg_min"],
            "avg_temp_mean": stats["temperature"]["avg_mean"],
            "total_precipitation": stats["precipitation"]["total"],
            "rainy_days": stats["precipitation"]["rainy_days"],
            "avg_wind_max": stats["wind"]["avg_max_speed"],
            "avg_sunshine": stats["sunshine"]["avg_duration"],
            "record_count": stats["count"],
        })
    return result
