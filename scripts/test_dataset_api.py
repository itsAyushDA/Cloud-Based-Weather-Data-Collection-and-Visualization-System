"""Test script to verify all dataset API endpoints work correctly."""

from __future__ import annotations

import json
import sys
from pathlib import Path

# Ensure project root is importable
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app import create_app
from weather_service import WeatherService


def main() -> int:
    service = WeatherService(api_key="test-key", demo_mode=True)
    app = create_app(weather_service=service)
    app.config["TESTING"] = True
    client = app.test_client()

    tests_passed = 0
    tests_failed = 0

    def check(name: str, url: str, expected_status: int = 200, checks: dict | None = None):
        nonlocal tests_passed, tests_failed
        resp = client.get(url)
        body = resp.get_json()
        ok = True

        if resp.status_code != expected_status:
            print(f"  FAIL {name}: expected status {expected_status}, got {resp.status_code}")
            ok = False
        elif not body.get("success"):
            print(f"  FAIL {name}: success is False")
            ok = False
        else:
            if checks:
                for key, expected in checks.items():
                    actual = body
                    for part in key.split("."):
                        if isinstance(actual, dict):
                            actual = actual.get(part)
                        elif isinstance(actual, list) and part.isdigit():
                            actual = actual[int(part)]
                        else:
                            actual = None
                            break
                    if callable(expected):
                        if not expected(actual):
                            print(f"  FAIL {name}: check '{key}' failed (value={actual})")
                            ok = False
                    elif actual != expected:
                        print(f"  FAIL {name}: expected {key}={expected}, got {actual}")
                        ok = False

        if ok:
            tests_passed += 1
            print(f"  PASS {name}")
        else:
            tests_failed += 1
        return body

    print("=" * 60)
    print("DATASET API TESTS")
    print("=" * 60)

    # 1. Dataset overview
    print("\n--- Dataset Overview ---")
    body = check(
        "GET /api/dataset/",
        "/api/dataset/",
        checks={
            "data.total_records": lambda v: v == 8766,
            "data.statistics.count": lambda v: v == 8766,
            "data.statistics.date_range.start": "2000-01-01",
            "data.statistics.date_range.end": "2023-12-31",
            "data.statistics.temperature.max_recorded": lambda v: v is not None and v > 30,
            "data.statistics.temperature.min_recorded": lambda v: v is not None and v < 0,
        },
    )
    if body and body.get("success"):
        stats = body["data"]["statistics"]
        print(f"    Total records: {body['data']['total_records']}")
        print(f"    Date range: {stats['date_range']['start']} to {stats['date_range']['end']}")
        print(f"    Temp range: {stats['temperature']['min_recorded']}°C to {stats['temperature']['max_recorded']}°C")
        print(f"    Avg mean temp: {stats['temperature']['avg_mean']}°C")
        print(f"    Total precipitation: {stats['precipitation']['total']}mm")
        print(f"    Rainy days: {stats['precipitation']['rainy_days']}")

    # 2. Filtered records
    print("\n--- Filtered Records ---")
    check(
        "Records for July 2020",
        "/api/dataset/records?year=2020&month=7",
        checks={
            "data.pagination.total_records": 31,
            "data.records.0.month": 7,
            "data.records.0.year": 2020,
            "data.filters_applied.year": 2020,
            "data.filters_applied.month": 7,
        },
    )

    check(
        "Records with date range",
        "/api/dataset/records?start_date=2023-06-01&end_date=2023-06-30",
        checks={
            "data.pagination.total_records": 30,
        },
    )

    check(
        "Pagination (page 2, 10 per page)",
        "/api/dataset/records?year=2023&per_page=10&page=2",
        checks={
            "data.pagination.page": 2,
            "data.pagination.per_page": 10,
            "data.records.0.date": lambda v: v is not None,
        },
    )

    # 3. Statistics
    print("\n--- Statistics ---")
    body = check(
        "Stats for 2023",
        "/api/dataset/stats?year=2023",
        checks={
            "data.statistics.count": lambda v: v is not None and v > 300,
            "data.filters_applied.year": 2023,
        },
    )
    if body and body.get("success"):
        s = body["data"]["statistics"]
        print(f"    2023 records: {s['count']}")
        print(f"    2023 avg mean temp: {s['temperature']['avg_mean']}°C")
        print(f"    2023 max temp: {s['temperature']['max_recorded']}°C")
        print(f"    2023 rainy days: {s['precipitation']['rainy_days']}")

    check(
        "Stats for January across all years",
        "/api/dataset/stats?month=1",
        checks={
            "data.filters_applied.month": 1,
            "data.statistics.count": lambda v: v is not None and v > 700,
        },
    )

    # 4. Monthly averages
    print("\n--- Monthly Averages ---")
    body = check(
        "Monthly averages (all years)",
        "/api/dataset/monthly",
        checks={
            "data.monthly_averages": lambda v: isinstance(v, list) and len(v) == 12,
        },
    )
    if body and body.get("success"):
        for m in body["data"]["monthly_averages"]:
            print(f"    {m['month_name']:>10}: avg_max={m['avg_temp_max']}°C  avg_min={m['avg_temp_min']}°C  precip={m['total_precipitation']}mm")

    body = check(
        "Monthly averages for 2023",
        "/api/dataset/monthly?year=2023",
        checks={
            "data.year_filter": 2023,
            "data.monthly_averages": lambda v: isinstance(v, list) and len(v) == 12,
        },
    )

    # 5. Yearly averages
    print("\n--- Yearly Averages ---")
    body = check(
        "Yearly averages",
        "/api/dataset/yearly",
        checks={
            "data.yearly_averages": lambda v: isinstance(v, list) and len(v) >= 23,
        },
    )
    if body and body.get("success"):
        for y in body["data"]["yearly_averages"]:
            print(f"    {y['year']}: avg_mean={y['avg_temp_mean']}°C  precip={y['total_precipitation']}mm  rainy={y['rainy_days']}d")

    # 6. Existing weather APIs still work
    print("\n--- Existing Weather APIs (Demo Mode) ---")
    check(
        "Combined weather (demo)",
        "/api/weather?city=Rome&units=metric",
        checks={
            "data.location.city": "Rome",
            "data.meta.source": "demo",
            "data.current.temperature": lambda v: v is not None,
            "data.forecast.daily": lambda v: isinstance(v, list) and len(v) > 0,
        },
    )

    check("Health endpoint", "/health", checks={"status": "ok"})
    check("API health", "/api/health", checks={"status": "ok"})
    # Root index doesn't have "success" field, test it directly
    resp = client.get("/")
    root_body = resp.get_json()
    if resp.status_code == 200 and root_body.get("endpoints", {}).get("dataset_overview") == "/api/dataset/":
        tests_passed += 1
        print("  PASS Root index includes dataset endpoints")
    else:
        tests_failed += 1
        print("  FAIL Root index: missing dataset endpoints")

    # Summary
    print("\n" + "=" * 60)
    total = tests_passed + tests_failed
    print(f"RESULTS: {tests_passed}/{total} passed, {tests_failed} failed")
    print("=" * 60)
    return 0 if tests_failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
