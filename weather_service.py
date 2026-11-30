"""Weather API client, response normalizer, TTL cache, and error handling."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import re
from typing import Any

import requests

from config import Config
from extensions import InMemoryTTLCache, RedisTTLCache

VALID_UNITS = {"metric", "imperial"}
CITY_NAME_PATTERN = re.compile(r"^[\w\s,.\-']+$")
CARDINAL_DIRECTIONS = (
    "N",
    "NNE",
    "NE",
    "ENE",
    "E",
    "ESE",
    "SE",
    "SSE",
    "S",
    "SSW",
    "SW",
    "WSW",
    "W",
    "WNW",
    "NW",
    "NNW",
)

UNIT_LABELS = {
    "metric": {"temperature": "°C", "wind_speed": "m/s", "pressure": "hPa", "humidity": "%"},
    "imperial": {"temperature": "°F", "wind_speed": "mph", "pressure": "hPa", "humidity": "%"},
}


class WeatherAPIError(Exception):
    """Structured exception mapped directly to standardized JSON error responses."""

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 500,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or {}


def validate_city(city: str) -> str:
    """Validate and sanitize a city query string before calling the weather API."""
    cleaned = city.strip()
    if not cleaned:
        raise WeatherAPIError(
            code="MISSING_LOCATION",
            message="Provide a 'city' query parameter (e.g., ?city=London) or both 'lat' and 'lon'.",
            status_code=400,
        )
    if len(cleaned) > 100:
        raise WeatherAPIError(
            code="INVALID_PARAMETER",
            message="City name is too long (maximum 100 characters).",
            status_code=400,
        )
    if not CITY_NAME_PATTERN.match(cleaned):
        raise WeatherAPIError(
            code="INVALID_PARAMETER",
            message="City name contains invalid characters.",
            status_code=400,
        )
    return cleaned


# Re-export TTLCache alias for backwards compatibility
TTLCache = InMemoryTTLCache


def degrees_to_cardinal(degrees: float | int | None) -> str | None:
    """Convert wind direction in degrees (0-360) to a compass direction."""
    if degrees is None:
        return None
    index = round((float(degrees) % 360) / 22.5) % 16
    return CARDINAL_DIRECTIONS[index]


def _unix_to_iso_utc(timestamp: int | float | None) -> str | None:
    if timestamp is None:
        return None
    return datetime.fromtimestamp(float(timestamp), tz=timezone.utc).isoformat()


def _unix_to_local_str(timestamp: int | float, offset_seconds: int) -> tuple[str, str, str]:
    """Return (YYYY-MM-DD, DayName, 'YYYY-MM-DD HH:MM') in the location's local time."""
    tz = timezone(timedelta(seconds=offset_seconds))
    local_dt = datetime.fromtimestamp(float(timestamp), tz=tz)
    return (
        local_dt.strftime("%Y-%m-%d"),
        local_dt.strftime("%A"),
        local_dt.strftime("%Y-%m-%d %H:%M"),
    )


def _icon_url(icon_code: str | None) -> str | None:
    if not icon_code:
        return None
    return f"https://openweathermap.org/img/wn/{icon_code}@2x.png"


def _round_optional(value: float | int | None, digits: int = 1) -> float | None:
    if value is None:
        return None
    return round(float(value), digits)


def format_current_weather(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize OpenWeatherMap /data/2.5/weather JSON into the standardized schema."""
    main = raw.get("main") or {}
    wind = raw.get("wind") or {}
    clouds = raw.get("clouds") or {}
    sys_info = raw.get("sys") or {}
    weather_list = raw.get("weather") or [{}]
    primary_weather = weather_list[0] if weather_list else {}
    coord = raw.get("coord") or {}

    visibility_m = raw.get("visibility")
    visibility_km = round(visibility_m / 1000.0, 2) if visibility_m is not None else None
    wind_deg = wind.get("deg")

    return {
        "location": {
            "city": raw.get("name"),
            "country": sys_info.get("country"),
            "coordinates": {
                "lat": coord.get("lat"),
                "lon": coord.get("lon"),
            },
            "timezone_offset": raw.get("timezone", 0),
        },
        "current": {
            "temperature": _round_optional(main.get("temp")),
            "feels_like": _round_optional(main.get("feels_like")),
            "temp_min": _round_optional(main.get("temp_min")),
            "temp_max": _round_optional(main.get("temp_max")),
            "humidity": main.get("humidity"),
            "pressure": main.get("pressure"),
            "wind_speed": _round_optional(wind.get("speed")),
            "wind_direction": wind_deg,
            "wind_cardinal": degrees_to_cardinal(wind_deg),
            "clouds": clouds.get("all"),
            "visibility_km": visibility_km,
            "condition": primary_weather.get("main"),
            "description": primary_weather.get("description"),
            "icon": primary_weather.get("icon"),
            "icon_url": _icon_url(primary_weather.get("icon")),
            "timestamp": _unix_to_iso_utc(raw.get("dt")),
            "sunrise": _unix_to_iso_utc(sys_info.get("sunrise")),
            "sunset": _unix_to_iso_utc(sys_info.get("sunset")),
        },
    }


def format_forecast_weather(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize OpenWeatherMap /data/2.5/forecast JSON into daily and hourly series."""
    city_info = raw.get("city") or {}
    coord = city_info.get("coord") or {}
    offset_seconds = int(city_info.get("timezone", 0) or 0)
    raw_items = raw.get("list") or []

    hourly: list[dict[str, Any]] = []
    grouped_by_day: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for item in raw_items:
        dt_val = item.get("dt")
        if dt_val is None:
            continue

        main = item.get("main") or {}
        wind = item.get("wind") or {}
        weather_list = item.get("weather") or [{}]
        primary_weather = weather_list[0] if weather_list else {}
        pop_pct = round(float(item.get("pop", 0) or 0) * 100)

        date_str, day_name, local_time = _unix_to_local_str(dt_val, offset_seconds)
        entry = {
            "timestamp": _unix_to_iso_utc(dt_val),
            "local_time": local_time,
            "temperature": _round_optional(main.get("temp")),
            "feels_like": _round_optional(main.get("feels_like")),
            "humidity": main.get("humidity"),
            "pressure": main.get("pressure"),
            "wind_speed": _round_optional(wind.get("speed")),
            "wind_direction": wind.get("deg"),
            "precipitation_probability": pop_pct,
            "condition": primary_weather.get("main"),
            "description": primary_weather.get("description"),
            "icon": primary_weather.get("icon"),
            "icon_url": _icon_url(primary_weather.get("icon")),
        }
        hourly.append(entry)
        grouped_by_day[date_str].append({**entry, "day_name": day_name})

    daily: list[dict[str, Any]] = []
    for date_str in sorted(grouped_by_day.keys())[:5]:
        slots = grouped_by_day[date_str]
        temps = [s["temperature"] for s in slots if s["temperature"] is not None]
        humidities = [s["humidity"] for s in slots if s["humidity"] is not None]
        winds = [s["wind_speed"] for s in slots if s["wind_speed"] is not None]
        pops = [s["precipitation_probability"] for s in slots]

        # Prefer daytime icon/condition when available; fallback to most common overall.
        conditions = [s["condition"] for s in slots if s["condition"]]
        dominant_condition = Counter(conditions).most_common(1)[0][0] if conditions else None
        matching_slot = next(
            (s for s in slots if s["condition"] == dominant_condition and str(s.get("icon", "")).endswith("d")),
            next((s for s in slots if s["condition"] == dominant_condition), slots[0]),
        )

        daily.append(
            {
                "date": date_str,
                "day_name": slots[0]["day_name"],
                "temp_min": round(min(temps), 1) if temps else None,
                "temp_max": round(max(temps), 1) if temps else None,
                "temp_avg": round(sum(temps) / len(temps), 1) if temps else None,
                "humidity_avg": round(sum(humidities) / len(humidities)) if humidities else None,
                "wind_speed_avg": round(sum(winds) / len(winds), 1) if winds else None,
                "precipitation_probability": max(pops) if pops else 0,
                "condition": dominant_condition,
                "description": matching_slot.get("description"),
                "icon": matching_slot.get("icon"),
                "icon_url": matching_slot.get("icon_url"),
            }
        )

    return {
        "location": {
            "city": city_info.get("name"),
            "country": city_info.get("country"),
            "coordinates": {
                "lat": coord.get("lat"),
                "lon": coord.get("lon"),
            },
            "timezone_offset": offset_seconds,
        },
        "forecast": {
            "daily": daily,
            "hourly": hourly,
        },
    }


def _build_demo_payload(city: str | None, lat: float | None, lon: float | None, units: str) -> dict[str, Any]:
    """Generate deterministic realistic sample data when DEMO_MODE=true."""
    display_city = (city or "Demo City").strip().title()
    is_imperial = units == "imperial"
    base_temp = 64.0 if is_imperial else 18.0
    wind_base = 9.5 if is_imperial else 4.2
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)

    raw_current = {
        "name": display_city,
        "timezone": 0,
        "dt": int(now.timestamp()),
        "visibility": 10000,
        "coord": {"lat": lat if lat is not None else 51.5074, "lon": lon if lon is not None else -0.1278},
        "sys": {
            "country": "DEMO",
            "sunrise": int((now - timedelta(hours=4)).timestamp()),
            "sunset": int((now + timedelta(hours=6)).timestamp()),
        },
        "main": {
            "temp": base_temp,
            "feels_like": base_temp - 0.8,
            "temp_min": base_temp - 2.0,
            "temp_max": base_temp + 2.5,
            "humidity": 65,
            "pressure": 1015,
        },
        "wind": {"speed": wind_base, "deg": 225},
        "clouds": {"all": 35},
        "weather": [{"main": "Clouds", "description": "scattered clouds", "icon": "03d"}],
    }

    conditions = [
        ("Clouds", "scattered clouds", "03d", 0.15),
        ("Clear", "clear sky", "01d", 0.0),
        ("Rain", "light rain", "10d", 0.65),
        ("Clouds", "broken clouds", "04d", 0.2),
    ]
    forecast_items = []
    for step in range(40):
        slot_dt = now + timedelta(hours=3 * (step + 1))
        cond_main, cond_desc, cond_icon, pop = conditions[(step // 8) % len(conditions)]
        temp_delta = ((step % 8) - 3) * (1.8 if is_imperial else 1.0)
        forecast_items.append(
            {
                "dt": int(slot_dt.timestamp()),
                "main": {
                    "temp": round(base_temp + temp_delta, 1),
                    "feels_like": round(base_temp + temp_delta - 0.7, 1),
                    "humidity": 60 + ((step * 3) % 25),
                    "pressure": 1012 + (step % 6),
                },
                "wind": {"speed": round(wind_base + (step % 4) * 0.4, 1), "deg": (200 + step * 10) % 360},
                "pop": pop,
                "weather": [{"main": cond_main, "description": cond_desc, "icon": cond_icon}],
            }
        )

    raw_forecast = {
        "city": {
            "name": display_city,
            "country": "DEMO",
            "coord": raw_current["coord"],
            "timezone": 0,
        },
        "list": forecast_items,
    }

    current_formatted = format_current_weather(raw_current)
    forecast_formatted = format_forecast_weather(raw_forecast)

    return {
        "location": current_formatted["location"],
        "units": units,
        "unit_labels": UNIT_LABELS[units],
        "current": current_formatted["current"],
        "forecast": forecast_formatted["forecast"],
        "source": "demo",
    }


class WeatherService:
    """Service layer communicating with OpenWeatherMap with caching and clean errors."""

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout_seconds: int | None = None,
        cache_ttl_seconds: int | None = None,
        demo_mode: bool | None = None,
        session: requests.Session | None = None,
        cache: InMemoryTTLCache | RedisTTLCache | None = None,
    ) -> None:
        self.api_key = Config.OPENWEATHER_API_KEY if api_key is None else api_key
        self.base_url = (base_url or Config.OPENWEATHER_BASE_URL).rstrip("/")
        self.timeout_seconds = (
            Config.REQUEST_TIMEOUT_SECONDS if timeout_seconds is None else timeout_seconds
        )
        ttl = Config.CACHE_TTL_SECONDS if cache_ttl_seconds is None else cache_ttl_seconds
        self.demo_mode = Config.DEMO_MODE if demo_mode is None else demo_mode
        self.cache = cache if cache is not None else InMemoryTTLCache(ttl_seconds=ttl)
        self.session = session or requests.Session()

    def _validate_units(self, units: str | None) -> str:
        resolved = (units or Config.DEFAULT_UNITS or "metric").strip().lower()
        if resolved not in VALID_UNITS:
            raise WeatherAPIError(
                code="INVALID_PARAMETER",
                message=f"Unsupported units '{units}'. Choose 'metric' or 'imperial'.",
                status_code=400,
            )
        return resolved

    def _validate_location_params(
        self, city: str | None, lat: str | float | None, lon: str | float | None
    ) -> dict[str, Any]:
        if isinstance(city, str) and city != "":
            return {"q": validate_city(city)}

        if lat is not None and lon is not None:
            try:
                lat_f = float(lat)
                lon_f = float(lon)
            except (TypeError, ValueError) as exc:
                raise WeatherAPIError(
                    code="INVALID_PARAMETER",
                    message="Latitude and longitude must be valid numbers.",
                    status_code=400,
                ) from exc
            if not (-90.0 <= lat_f <= 90.0) or not (-180.0 <= lon_f <= 180.0):
                raise WeatherAPIError(
                    code="INVALID_PARAMETER",
                    message="Coordinates out of range (lat: -90..90, lon: -180..180).",
                    status_code=400,
                )
            return {"lat": lat_f, "lon": lon_f}

        raise WeatherAPIError(
            code="MISSING_LOCATION",
            message="Provide a 'city' query parameter (e.g., ?city=London) or both 'lat' and 'lon'.",
            status_code=400,
        )

    def _ensure_api_key(self) -> None:
        if not self.api_key or self.api_key == "your_openweathermap_api_key_here":
            raise WeatherAPIError(
                code="API_KEY_MISSING",
                message=(
                    "OpenWeatherMap API key is not configured. "
                    "Set OPENWEATHER_API_KEY in .env or enable DEMO_MODE=true for offline testing."
                ),
                status_code=503,
            )

    def _request_json(self, path: str, params: dict[str, Any], city_hint: str | None = None) -> Any:
        self._ensure_api_key()
        url = f"{self.base_url}{path}"
        request_params = {**params, "appid": self.api_key}

        try:
            response = self.session.get(url, params=request_params, timeout=self.timeout_seconds)
        except requests.Timeout as exc:
            raise WeatherAPIError(
                code="UPSTREAM_TIMEOUT",
                message="Weather provider timed out. Please try again shortly.",
                status_code=504,
            ) from exc
        except requests.RequestException as exc:
            raise WeatherAPIError(
                code="UPSTREAM_UNAVAILABLE",
                message="Unable to reach weather provider.",
                status_code=502,
            ) from exc

        if response.status_code == 200:
            try:
                return response.json()
            except ValueError as exc:
                raise WeatherAPIError(
                    code="INVALID_UPSTREAM_RESPONSE",
                    message="Weather provider returned malformed JSON.",
                    status_code=502,
                ) from exc

        self._raise_for_upstream_error(response, city_hint=city_hint)

    def _raise_for_upstream_error(
        self, response: requests.Response, city_hint: str | None = None
    ) -> None:
        status = response.status_code
        upstream_msg = ""
        try:
            payload = response.json()
            if isinstance(payload, dict):
                upstream_msg = str(payload.get("message", ""))
        except ValueError:
            upstream_msg = response.text[:200]

        if status == 404:
            target = f"'{city_hint}'" if city_hint else "the requested location"
            raise WeatherAPIError(
                code="CITY_NOT_FOUND",
                message=f"Location {target} was not found. Please check the city name and try again.",
                status_code=404,
            )
        if status == 401:
            raise WeatherAPIError(
                code="API_AUTH_ERROR",
                message="Weather API key is invalid or not yet activated.",
                status_code=502,
            )
        if status == 429:
            retry_after = response.headers.get("Retry-After")
            details = {"retry_after": retry_after} if retry_after else {}
            raise WeatherAPIError(
                code="RATE_LIMIT_EXCEEDED",
                message="Weather API rate limit exceeded. Please wait before making more requests.",
                status_code=429,
                details=details,
            )
        if status == 400:
            raise WeatherAPIError(
                code="INVALID_PARAMETER",
                message=upstream_msg or "Invalid location query.",
                status_code=400,
            )

        raise WeatherAPIError(
            code="UPSTREAM_ERROR",
            message=f"Weather provider returned HTTP {status}: {upstream_msg or 'Unknown error'}.",
            status_code=502,
        )

    def _cache_key(self, kind: str, location_params: dict[str, Any], units: str) -> str:
        if "q" in location_params:
            loc = f"city:{location_params['q'].lower()}"
        else:
            loc = f"coords:{round(location_params['lat'], 3)},{round(location_params['lon'], 3)}"
        return f"{kind}:{loc}:{units}"

    def get_current_weather(
        self,
        city: str | None = None,
        lat: str | float | None = None,
        lon: str | float | None = None,
        units: str | None = None,
    ) -> dict[str, Any]:
        """Fetch and format current weather conditions."""
        resolved_units = self._validate_units(units)
        location_params = self._validate_location_params(city, lat, lon)
        cache_key = self._cache_key("current", location_params, resolved_units)

        cached_data = self.cache.get(cache_key)
        if cached_data is not None:
            return {**cached_data, "meta": {**cached_data["meta"], "cached": True}}

        if self.demo_mode:
            demo = _build_demo_payload(
                city=location_params.get("q"),
                lat=location_params.get("lat"),
                lon=location_params.get("lon"),
                units=resolved_units,
            )
            result = {
                "location": demo["location"],
                "units": resolved_units,
                "unit_labels": demo["unit_labels"],
                "current": demo["current"],
                "meta": {
                    "source": "demo",
                    "cached": False,
                    "fetched_at": datetime.now(timezone.utc).isoformat(),
                },
            }
            self.cache.set(cache_key, result)
            return result

        raw = self._request_json(
            "/data/2.5/weather",
            {**location_params, "units": resolved_units},
            city_hint=location_params.get("q"),
        )
        formatted = format_current_weather(raw)
        result = {
            "location": formatted["location"],
            "units": resolved_units,
            "unit_labels": UNIT_LABELS[resolved_units],
            "current": formatted["current"],
            "meta": {
                "source": "openweathermap",
                "cached": False,
                "fetched_at": datetime.now(timezone.utc).isoformat(),
            },
        }
        self.cache.set(cache_key, result)
        return result

    def get_forecast(
        self,
        city: str | None = None,
        lat: str | float | None = None,
        lon: str | float | None = None,
        units: str | None = None,
    ) -> dict[str, Any]:
        """Fetch and format 5-day / 3-hour forecast data."""
        resolved_units = self._validate_units(units)
        location_params = self._validate_location_params(city, lat, lon)
        cache_key = self._cache_key("forecast", location_params, resolved_units)

        cached_data = self.cache.get(cache_key)
        if cached_data is not None:
            return {**cached_data, "meta": {**cached_data["meta"], "cached": True}}

        if self.demo_mode:
            demo = _build_demo_payload(
                city=location_params.get("q"),
                lat=location_params.get("lat"),
                lon=location_params.get("lon"),
                units=resolved_units,
            )
            result = {
                "location": demo["location"],
                "units": resolved_units,
                "unit_labels": demo["unit_labels"],
                "forecast": demo["forecast"],
                "meta": {
                    "source": "demo",
                    "cached": False,
                    "fetched_at": datetime.now(timezone.utc).isoformat(),
                },
            }
            self.cache.set(cache_key, result)
            return result

        raw = self._request_json(
            "/data/2.5/forecast",
            {**location_params, "units": resolved_units},
            city_hint=location_params.get("q"),
        )
        formatted = format_forecast_weather(raw)
        result = {
            "location": formatted["location"],
            "units": resolved_units,
            "unit_labels": UNIT_LABELS[resolved_units],
            "forecast": formatted["forecast"],
            "meta": {
                "source": "openweathermap",
                "cached": False,
                "fetched_at": datetime.now(timezone.utc).isoformat(),
            },
        }
        self.cache.set(cache_key, result)
        return result

    def get_combined_weather(
        self,
        city: str | None = None,
        lat: str | float | None = None,
        lon: str | float | None = None,
        units: str | None = None,
    ) -> dict[str, Any]:
        """Fetch both current weather and 5-day forecast in one unified response."""
        resolved_units = self._validate_units(units)
        location_params = self._validate_location_params(city, lat, lon)
        cache_key = self._cache_key("combined", location_params, resolved_units)

        cached_data = self.cache.get(cache_key)
        if cached_data is not None:
            return {**cached_data, "meta": {**cached_data["meta"], "cached": True}}

        current_data = self.get_current_weather(city=city, lat=lat, lon=lon, units=resolved_units)
        forecast_data = self.get_forecast(city=city, lat=lat, lon=lon, units=resolved_units)

        result = {
            "location": current_data["location"],
            "units": resolved_units,
            "unit_labels": current_data["unit_labels"],
            "current": current_data["current"],
            "forecast": forecast_data["forecast"],
            "meta": {
                "source": current_data["meta"]["source"],
                "cached": False,
                "fetched_at": datetime.now(timezone.utc).isoformat(),
            },
        }
        self.cache.set(cache_key, result)
        return result

    def search_cities(self, query: str | None, limit: int = 5) -> list[dict[str, Any]]:
        """Search matching cities via OpenWeatherMap Geocoding API."""
        clean_query = (query or "").strip()
        if len(clean_query) < 2:
            raise WeatherAPIError(
                code="INVALID_PARAMETER",
                message="Search query 'q' must be at least 2 characters long.",
                status_code=400,
            )
        clean_query = validate_city(clean_query)
        clamped_limit = max(1, min(limit, 10))
        cache_key = f"geo:{clean_query.lower()}:{clamped_limit}"

        cached_data = self.cache.get(cache_key)
        if cached_data is not None:
            return cached_data

        if self.demo_mode:
            results = [
                {
                    "name": clean_query.title(),
                    "state": None,
                    "country": "DEMO",
                    "lat": 51.5074,
                    "lon": -0.1278,
                    "display_name": f"{clean_query.title()}, DEMO",
                }
            ]
            self.cache.set(cache_key, results)
            return results

        raw = self._request_json(
            "/geo/1.0/direct",
            {"q": clean_query, "limit": clamped_limit},
            city_hint=clean_query,
        )
        results = []
        for entry in raw or []:
            name = entry.get("name")
            state = entry.get("state")
            country = entry.get("country")
            parts = [p for p in (name, state, country) if p]
            results.append(
                {
                    "name": name,
                    "state": state,
                    "country": country,
                    "lat": entry.get("lat"),
                    "lon": entry.get("lon"),
                    "display_name": ", ".join(parts),
                }
            )
        self.cache.set(cache_key, results)
        return results
