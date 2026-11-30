"""Automated tests for Weather API, formatting, caching, rate limiting, validation, and logging."""

from __future__ import annotations

import json
import logging
import sys
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
import requests

from app import create_app
from config import resolve_api_key
from extensions import RateLimiter, RedisTTLCache
from logging_config import JSONFormatter
from weather_service import WeatherService, degrees_to_cardinal, validate_city


SAMPLE_CURRENT_RAW: dict[str, Any] = {
    "coord": {"lon": -0.1257, "lat": 51.5085},
    "weather": [{"id": 802, "main": "Clouds", "description": "scattered clouds", "icon": "03d"}],
    "main": {
        "temp": 14.23,
        "feels_like": 13.48,
        "temp_min": 12.8,
        "temp_max": 15.6,
        "pressure": 1014,
        "humidity": 72,
    },
    "visibility": 10000,
    "wind": {"speed": 4.62, "deg": 230},
    "clouds": {"all": 40},
    "dt": 1764401400,
    "sys": {"country": "GB", "sunrise": 1764402060, "sunset": 1764431760},
    "timezone": 0,
    "name": "London",
}

SAMPLE_FORECAST_RAW: dict[str, Any] = {
    "city": {
        "name": "London",
        "country": "GB",
        "coord": {"lat": 51.5085, "lon": -0.1257},
        "timezone": 0,
    },
    "list": [
        {
            "dt": 1764414000,
            "main": {"temp": 13.0, "feels_like": 12.1, "humidity": 70, "pressure": 1015},
            "weather": [{"main": "Clouds", "description": "broken clouds", "icon": "04d"}],
            "wind": {"speed": 4.0, "deg": 210},
            "pop": 0.2,
        },
        {
            "dt": 1764424800,
            "main": {"temp": 15.0, "feels_like": 14.2, "humidity": 64, "pressure": 1014},
            "weather": [{"main": "Rain", "description": "light rain", "icon": "10d"}],
            "wind": {"speed": 5.0, "deg": 230},
            "pop": 0.65,
        },
        {
            "dt": 1764500400,
            "main": {"temp": 11.5, "feels_like": 10.5, "humidity": 80, "pressure": 1010},
            "weather": [{"main": "Clear", "description": "clear sky", "icon": "01d"}],
            "wind": {"speed": 3.2, "deg": 180},
            "pop": 0.0,
        },
    ],
}

SAMPLE_GEO_RAW = [
    {"name": "London", "state": "England", "country": "GB", "lat": 51.5073, "lon": -0.1276},
    {"name": "London", "state": "Ontario", "country": "CA", "lat": 42.9834, "lon": -81.233},
]


def _make_response(status_code: int, json_data: Any = None, headers: dict[str, str] | None = None) -> MagicMock:
    resp = MagicMock(spec=requests.Response)
    resp.status_code = status_code
    resp.headers = headers or {}
    resp.text = ""
    if json_data is not None:
        resp.json.return_value = json_data
    else:
        resp.json.side_effect = ValueError("No JSON")
    return resp


def _make_mock_session(responses: list[Any]) -> MagicMock:
    session = MagicMock(spec=requests.Session)
    session.get.side_effect = responses
    return session


def _build_client(
    session: MagicMock | None = None,
    api_key: str = "test-key",
    demo_mode: bool = False,
    rate_limiter: RateLimiter | None = None,
):
    service = WeatherService(
        api_key=api_key,
        base_url="https://api.openweathermap.org",
        cache_ttl_seconds=300,
        demo_mode=demo_mode,
        session=session,
    )
    app = create_app(weather_service=service, rate_limiter=rate_limiter)
    app.config["TESTING"] = True
    return app.test_client(), service, app


def test_degrees_to_cardinal():
    assert degrees_to_cardinal(0) == "N"
    assert degrees_to_cardinal(90) == "E"
    assert degrees_to_cardinal(230) == "SW"
    assert degrees_to_cardinal(None) is None


def test_validate_city_accepts_valid_and_rejects_invalid():
    assert validate_city("  New York, US  ") == "New York, US"
    assert validate_city("St. John's") == "St. John's"
    assert validate_city("São Paulo") == "São Paulo"

    for bad in ("London; rm -rf /", "<script>alert(1)</script>", "$HOME", "x" * 101):
        with pytest.raises(Exception):
            validate_city(bad)


def test_health_and_root_endpoints():
    client, _, _ = _build_client()
    root_resp = client.get("/")
    assert root_resp.status_code == 200
    assert "/health" in root_resp.get_json()["endpoints"]["health"]

    for path in ("/health", "/api/health"):
        resp = client.get(path)
        assert resp.status_code == 200
        payload = resp.get_json()
        assert payload["success"] is True
        assert payload["status"] == "ok"
        assert payload["cache"] == "memory"
        assert payload["cache_ok"] is True
        assert payload["api_key_configured"] is True


def test_combined_weather_formatting_caching_and_timeout():
    session = _make_mock_session(
        [
            _make_response(200, SAMPLE_CURRENT_RAW),
            _make_response(200, SAMPLE_FORECAST_RAW),
        ]
    )
    client, _, _ = _build_client(session=session)

    resp = client.get("/api/weather?city=London&units=metric")
    assert resp.status_code == 200
    assert "X-RateLimit-Limit" in resp.headers
    assert "X-RateLimit-Remaining" in resp.headers
    body = resp.get_json()
    assert body["success"] is True

    # Verify explicit upstream timeout is passed
    for call in session.get.call_args_list:
        assert call.kwargs["timeout"] == 5

    data = body["data"]
    assert data["location"]["city"] == "London"
    assert data["location"]["country"] == "GB"
    assert data["units"] == "metric"
    assert data["unit_labels"]["temperature"] == "°C"

    current = data["current"]
    assert current["temperature"] == 14.2
    assert current["humidity"] == 72
    assert current["wind_speed"] == 4.6
    assert current["wind_cardinal"] == "SW"
    assert current["condition"] == "Clouds"
    assert current["icon_url"] == "https://openweathermap.org/img/wn/03d@2x.png"

    forecast = data["forecast"]
    assert len(forecast["hourly"]) == 3
    assert len(forecast["daily"]) == 2
    assert forecast["daily"][0]["temp_min"] == 13.0
    assert forecast["daily"][0]["temp_max"] == 15.0
    assert forecast["daily"][0]["precipitation_probability"] == 65
    assert data["meta"]["cached"] is False

    # Second call served from cache without calling upstream API again
    resp2 = client.get("/api/weather?city=London&units=metric")
    assert resp2.status_code == 200
    assert resp2.get_json()["data"]["meta"]["cached"] is True
    assert session.get.call_count == 2


def test_current_forecast_and_coords_endpoints():
    session = _make_mock_session(
        [
            _make_response(200, SAMPLE_CURRENT_RAW),
            _make_response(200, SAMPLE_FORECAST_RAW),
        ]
    )
    client, _, _ = _build_client(session=session)

    curr = client.get("/api/weather/current?lat=51.5085&lon=-0.1257")
    assert curr.status_code == 200
    assert curr.get_json()["data"]["current"]["temperature"] == 14.2

    fc = client.get("/api/weather/forecast?lat=51.5085&lon=-0.1257")
    assert fc.status_code == 200
    assert len(fc.get_json()["data"]["forecast"]["daily"]) == 2


def test_city_search_endpoint():
    session = _make_mock_session([_make_response(200, SAMPLE_GEO_RAW)])
    client, _, _ = _build_client(session=session)

    resp = client.get("/api/cities/search?q=London&limit=2")
    assert resp.status_code == 200
    data = resp.get_json()["data"]
    assert data["count"] == 2
    assert data["results"][0]["display_name"] == "London, England, GB"
    assert data["results"][1]["display_name"] == "London, Ontario, CA"


@pytest.mark.parametrize(
    ("url", "expected_status", "expected_code"),
    [
        ("/api/weather", 400, "MISSING_LOCATION"),
        ("/api/weather?city=   ", 400, "MISSING_LOCATION"),
        ("/api/weather?city=<script>", 400, "INVALID_PARAMETER"),
        ("/api/weather?city=London;ls", 400, "INVALID_PARAMETER"),
        ("/api/weather?city=London&units=kelvin", 400, "INVALID_PARAMETER"),
        ("/api/weather?lat=120&lon=10", 400, "INVALID_PARAMETER"),
        ("/api/weather?lat=abc&lon=10", 400, "INVALID_PARAMETER"),
        ("/api/cities/search?q=a", 400, "INVALID_PARAMETER"),
        ("/api/cities/search?q=Lo$n", 400, "INVALID_PARAMETER"),
        ("/api/cities/search?q=London&limit=abc", 400, "INVALID_PARAMETER"),
        ("/api/unknown", 404, "ROUTE_NOT_FOUND"),
    ],
)
def test_validation_and_route_errors(url: str, expected_status: int, expected_code: str):
    client, _, _ = _build_client()
    resp = client.get(url)
    assert resp.status_code == expected_status
    body = resp.get_json()
    assert body["success"] is False
    assert body["error"]["code"] == expected_code


def test_per_ip_rate_limiting_and_proxy_headers():
    limiter = RateLimiter(limit_per_minute=2, enabled=True)
    client, _, _ = _build_client(demo_mode=True, rate_limiter=limiter)

    # First two requests from IP 203.0.113.10 succeed
    r1 = client.get("/api/weather?city=London", headers={"X-Forwarded-For": "203.0.113.10"})
    r2 = client.get("/api/weather?city=Paris", headers={"X-Forwarded-For": "203.0.113.10"})
    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r2.headers.get("X-RateLimit-Remaining") == "0"

    # Third request from same IP is blocked with 429
    r3 = client.get("/api/weather?city=Tokyo", headers={"X-Forwarded-For": "203.0.113.10"})
    assert r3.status_code == 429
    assert r3.get_json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"
    assert int(r3.headers.get("Retry-After", "0")) > 0

    # Different IP still succeeds, and health endpoints remain accessible
    r_other = client.get("/api/weather?city=Tokyo", headers={"X-Forwarded-For": "198.51.100.7"})
    assert r_other.status_code == 200
    assert client.get("/health", headers={"X-Forwarded-For": "203.0.113.10"}).status_code == 200
    assert client.get("/api/health", headers={"X-Forwarded-For": "203.0.113.10"}).status_code == 200


def test_redis_cache_and_rate_limiter_integration():
    store: dict[str, str] = {}
    mock_redis = MagicMock()
    mock_redis.ping.return_value = True
    mock_redis.get.side_effect = lambda k: store.get(k)
    mock_redis.setex.side_effect = lambda k, _ttl, v: store.__setitem__(k, v)

    cache = RedisTTLCache(redis_client=mock_redis, ttl_seconds=300)
    assert cache.ping() is True
    cache.set("key1", {"temp": 20})
    assert cache.get("key1") == {"temp": 20}

    pipe = MagicMock()
    pipe.execute.return_value = [1, True]
    mock_redis.pipeline.return_value = pipe
    limiter = RateLimiter(limit_per_minute=30, enabled=True, redis_client=mock_redis)
    res = limiter.check("1.2.3.4")
    assert res.allowed is True
    assert res.remaining == 29


def test_city_not_found_error():
    session = _make_mock_session(
        [_make_response(404, {"cod": "404", "message": "city not found"})]
    )
    client, _, _ = _build_client(session=session)

    resp = client.get("/api/weather?city=NoSuchCityXYZ")
    assert resp.status_code == 404
    body = resp.get_json()
    assert body["success"] is False
    assert body["error"]["code"] == "CITY_NOT_FOUND"
    assert "NoSuchCityXYZ" in body["error"]["message"]


def test_upstream_rate_limit_preserves_retry_after():
    session = _make_mock_session(
        [
            _make_response(
                429,
                {"cod": 429, "message": "rate limit exceeded"},
                headers={"Retry-After": "60"},
            )
        ]
    )
    client, _, _ = _build_client(session=session)

    resp = client.get("/api/weather?city=London")
    assert resp.status_code == 429
    assert resp.headers.get("Retry-After") == "60"
    assert resp.get_json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"


def test_invalid_api_key_and_missing_key_errors():
    session = _make_mock_session([_make_response(401, {"cod": 401, "message": "Invalid API key"})])
    client, _, _ = _build_client(session=session, api_key="bad-key")
    resp = client.get("/api/weather?city=London")
    assert resp.status_code == 502
    assert resp.get_json()["error"]["code"] == "API_AUTH_ERROR"

    client_no_key, _, _ = _build_client(api_key="", demo_mode=False)
    resp_no_key = client_no_key.get("/api/weather?city=London")
    assert resp_no_key.status_code == 503
    assert resp_no_key.get_json()["error"]["code"] == "API_KEY_MISSING"


def test_upstream_timeout_error():
    session = _make_mock_session([requests.Timeout("timed out")])
    client, _, _ = _build_client(session=session)

    resp = client.get("/api/weather?city=London")
    assert resp.status_code == 504
    assert resp.get_json()["error"]["code"] == "UPSTREAM_TIMEOUT"


def test_unhandled_exception_does_not_leak_traceback():
    service = MagicMock(spec=WeatherService)
    service.api_key = "test-key"
    service.demo_mode = False
    service.cache = MagicMock()
    service.get_combined_weather.side_effect = RuntimeError("secret-db-connection-string")

    app = create_app(weather_service=service)
    app.config["TESTING"] = False
    client = app.test_client()

    resp = client.get("/api/weather?city=London")
    assert resp.status_code == 500
    body = resp.get_json()
    assert body["success"] is False
    assert body["error"]["code"] == "INTERNAL_SERVER_ERROR"
    assert "secret-db-connection-string" not in resp.get_data(as_text=True)


def test_structured_json_logging_formatter():
    formatter = JSONFormatter()
    record = logging.LogRecord(
        name="weather_api",
        level=logging.INFO,
        pathname=__file__,
        lineno=10,
        msg="http_request",
        args=(),
        exc_info=None,
    )
    record.city = "London"
    record.duration_ms = 12.4
    parsed = json.loads(formatter.format(record))
    assert parsed["level"] == "INFO"
    assert parsed["msg"] == "http_request"
    assert parsed["city"] == "London"
    assert parsed["duration_ms"] == 12.4
    assert "timestamp" in parsed


def test_aws_ssm_secret_resolution(monkeypatch):
    mock_ssm = MagicMock()
    mock_ssm.get_parameter.return_value = {"Parameter": {"Value": "ssm-secret-key"}}
    mock_boto3 = SimpleNamespace(client=MagicMock(return_value=mock_ssm))
    monkeypatch.setitem(sys.modules, "boto3", mock_boto3)

    resolved = resolve_api_key(
        env_key="fallback-key",
        ssm_param_name="/weather-app/openweather-api-key",
        aws_region="us-east-1",
    )
    assert resolved == "ssm-secret-key"
    mock_boto3.client.assert_called_once_with("ssm", region_name="us-east-1")


def test_demo_mode_serves_complete_payload():
    client, _, _ = _build_client(api_key="", demo_mode=True)
    resp = client.get("/api/weather?city=Tokyo&units=imperial")
    assert resp.status_code == 200
    data = resp.get_json()["data"]
    assert data["location"]["city"] == "Tokyo"
    assert data["units"] == "imperial"
    assert data["unit_labels"]["temperature"] == "°F"
    assert data["meta"]["source"] == "demo"
    assert len(data["forecast"]["daily"]) == 5
    assert len(data["forecast"]["hourly"]) == 40
