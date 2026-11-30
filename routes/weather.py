"""Weather API endpoints for current weather, 5-day forecast, city search, and health."""

from __future__ import annotations

from flask import Blueprint, current_app, g, jsonify, request

from weather_service import WeatherAPIError, WeatherService

weather_bp = Blueprint("weather", __name__, url_prefix="/api")


def _get_service() -> WeatherService:
    return current_app.extensions["weather_service"]


def _location_args() -> tuple[str | None, str | None, str | None, str | None]:
    return (
        request.args.get("city"),
        request.args.get("lat"),
        request.args.get("lon"),
        request.args.get("units"),
    )


def build_health_payload() -> tuple[dict, int]:
    """Build health payload probing configured cache backend."""
    service = _get_service()
    has_key = bool(
        service.api_key and service.api_key != "your_openweathermap_api_key_here"
    )
    cache_backend = getattr(service.cache, "backend_name", "memory")
    cache_ok = service.cache.ping() if hasattr(service.cache, "ping") else True
    return (
        {
            "success": True,
            "status": "ok" if cache_ok else "degraded",
            "cache": cache_backend,
            "cache_ok": cache_ok,
            "api_key_configured": has_key,
            "demo_mode": service.demo_mode,
        },
        200,
    )


@weather_bp.before_request
def enforce_rate_limit():
    """Apply per-IP rate limiting to weather/city endpoints (excluding /api/health)."""
    if request.endpoint == "weather.health_check":
        return None
    limiter = current_app.extensions.get("rate_limiter")
    if limiter is None:
        return None

    client_ip = request.remote_addr or "unknown"
    result = limiter.check(client_ip)
    g.rate_limit_result = result
    if not result.allowed:
        raise WeatherAPIError(
            code="RATE_LIMIT_EXCEEDED",
            message="Too many requests from your IP address. Please wait a minute and try again.",
            status_code=429,
            details={"retry_after": result.retry_after},
        )
    return None


@weather_bp.get("/health")
def health_check():
    """API health check endpoint for monitoring and load balancers."""
    payload, status_code = build_health_payload()
    return jsonify(payload), status_code


@weather_bp.get("/weather")
def get_weather():
    """Return combined current weather and 5-day forecast for a location."""
    city, lat, lon, units = _location_args()
    data = _get_service().get_combined_weather(city=city, lat=lat, lon=lon, units=units)
    return jsonify({"success": True, "data": data})


@weather_bp.get("/weather/current")
def get_current_weather():
    """Return only current weather conditions for a location."""
    city, lat, lon, units = _location_args()
    data = _get_service().get_current_weather(city=city, lat=lat, lon=lon, units=units)
    return jsonify({"success": True, "data": data})


@weather_bp.get("/weather/forecast")
def get_forecast_weather():
    """Return only the 5-day (daily + 3-hour) forecast for a location."""
    city, lat, lon, units = _location_args()
    data = _get_service().get_forecast(city=city, lat=lat, lon=lon, units=units)
    return jsonify({"success": True, "data": data})


@weather_bp.get("/cities/search")
def search_cities():
    """Autocomplete / geocode city search for frontend location pickers."""
    query = request.args.get("q")
    limit_raw = request.args.get("limit", "5")
    try:
        limit = int(limit_raw)
    except ValueError as exc:
        raise WeatherAPIError(
            code="INVALID_PARAMETER",
            message="'limit' must be an integer between 1 and 10.",
            status_code=400,
        ) from exc

    results = _get_service().search_cities(query=query, limit=limit)
    return jsonify({"success": True, "data": {"results": results, "count": len(results)}})
