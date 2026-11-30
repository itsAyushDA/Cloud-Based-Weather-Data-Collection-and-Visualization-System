#!/usr/bin/env python3
"""Verify OpenWeatherMap API connectivity and inspect formatted weather output."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

# Ensure repository root is importable when invoked as python3 scripts/test_api_connection.py
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from weather_service import WeatherAPIError, WeatherService


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Test OpenWeatherMap connectivity and inspect formatted weather JSON."
    )
    parser.add_argument("--city", default="London", help="City name to query (default: London)")
    parser.add_argument(
        "--units",
        default="metric",
        choices=["metric", "imperial"],
        help="Units system (metric or imperial)",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Run in demo mode without requiring an OpenWeatherMap API key",
    )
    args = parser.parse_args()

    service = WeatherService(demo_mode=True if args.demo else None)
    try:
        data = service.get_combined_weather(city=args.city, units=args.units)
    except WeatherAPIError as err:
        print(f"[ERROR] {err.code} (HTTP {err.status_code}): {err.message}", file=sys.stderr)
        return 1

    current = data["current"]
    labels = data["unit_labels"]
    loc = data["location"]
    print(f"Location:    {loc['city']}, {loc['country']} ({loc['coordinates']['lat']}, {loc['coordinates']['lon']})")
    print(f"Source:      {data['meta']['source']}")
    print(f"Temperature: {current['temperature']} {labels['temperature']} (feels like {current['feels_like']} {labels['temperature']})")
    print(f"Humidity:    {current['humidity']} {labels['humidity']}")
    print(f"Wind Speed:  {current['wind_speed']} {labels['wind_speed']} ({current['wind_cardinal']})")
    print(f"Condition:   {current['condition']} - {current['description']}")
    print(f"Forecast:    {len(data['forecast']['daily'])} daily summaries, {len(data['forecast']['hourly'])} 3-hour intervals")
    print("\nSample Daily Forecast JSON:")
    print(json.dumps(data["forecast"]["daily"][:2], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
