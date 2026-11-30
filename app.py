"""Flask application factory and entry point for the Weather Backend API."""

from __future__ import annotations

import time
from flask import Flask, g, jsonify, request
from flask_cors import CORS
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

from config import Config
from extensions import RateLimiter, build_cache_and_limiter
from logging_config import configure_logging
from routes.weather import build_health_payload, weather_bp
from routes.dataset import dataset_bp
from weather_service import WeatherAPIError, WeatherService


def create_app(
    weather_service: WeatherService | None = None,
    rate_limiter: RateLimiter | None = None,
) -> Flask:
    """Create and configure the Flask application."""
    app = Flask(__name__)
    configure_logging(app.logger, Config.LOG_LEVEL)

    if Config.TRUST_PROXY_COUNT > 0:
        app.wsgi_app = ProxyFix(  # type: ignore[method-assign]
            app.wsgi_app,
            x_for=Config.TRUST_PROXY_COUNT,
            x_proto=Config.TRUST_PROXY_COUNT,
            x_host=Config.TRUST_PROXY_COUNT,
        )

    origins = (
        "*"
        if Config.CORS_ORIGINS == "*"
        else [origin.strip() for origin in Config.CORS_ORIGINS.split(",") if origin.strip()]
    )
    CORS(app, resources={r"/api/*": {"origins": origins}})

    cache, default_limiter = build_cache_and_limiter(
        cache_type=Config.CACHE_TYPE,
        redis_url=Config.REDIS_URL,
        ttl_seconds=Config.CACHE_TTL_SECONDS,
        rate_limit_enabled=Config.RATE_LIMIT_ENABLED,
        rate_limit_per_minute=Config.RATE_LIMIT_PER_MINUTE,
    )
    app.extensions["weather_service"] = weather_service or WeatherService(cache=cache)
    app.extensions["rate_limiter"] = rate_limiter or default_limiter
    app.register_blueprint(weather_bp)
    app.register_blueprint(dataset_bp)

    @app.before_request
    def _start_timer():
        g.request_started_at = time.monotonic()

    @app.after_request
    def _log_and_attach_headers(response):
        started = getattr(g, "request_started_at", None)
        duration_ms = round((time.monotonic() - started) * 1000, 2) if started else None

        rate_result = getattr(g, "rate_limit_result", None)
        if rate_result is not None:
            response.headers["X-RateLimit-Limit"] = str(rate_result.limit)
            response.headers["X-RateLimit-Remaining"] = str(rate_result.remaining)

        app.logger.info(
            "http_request",
            extra={
                "method": request.method,
                "path": request.path,
                "status": response.status_code,
                "city": request.args.get("city"),
                "duration_ms": duration_ms,
                "remote_addr": request.remote_addr,
            },
        )
        return response

    @app.get("/")
    def index():
        return jsonify(
            {
                "service": "Cloud-Based Weather Data Collection & Visualization Backend",
                "endpoints": {
                    "health": "/health",
                    "api_health": "/api/health",
                    "combined_weather": "/api/weather?city=London&units=metric",
                    "current_weather": "/api/weather/current?city=London&units=metric",
                    "forecast": "/api/weather/forecast?city=London&units=metric",
                    "city_search": "/api/cities/search?q=London&limit=5",
                    "dataset_overview": "/api/dataset/",
                    "dataset_records": "/api/dataset/records?year=2020&month=7&page=1&per_page=30",
                    "dataset_stats": "/api/dataset/stats?year=2023",
                    "dataset_monthly": "/api/dataset/monthly?year=2023",
                    "dataset_yearly": "/api/dataset/yearly",
                },
            }
        )

    @app.get("/health")
    def root_health():
        """Top-level health check endpoint for EC2 ALB target groups and UptimeRobot."""
        payload, status_code = build_health_payload()
        return jsonify(payload), status_code

    @app.errorhandler(WeatherAPIError)
    def handle_weather_error(error: WeatherAPIError):
        app.logger.warning(
            "weather_api_error",
            extra={
                "method": request.method,
                "path": request.path,
                "status": error.status_code,
                "city": request.args.get("city"),
                "error_code": error.code,
                "remote_addr": request.remote_addr,
            },
        )
        payload = {
            "success": False,
            "error": {
                "code": error.code,
                "message": error.message,
                "status": error.status_code,
            },
        }
        if error.details:
            payload["error"]["details"] = error.details
        response = jsonify(payload)
        response.status_code = error.status_code
        if error.status_code == 429 and "retry_after" in error.details:
            response.headers["Retry-After"] = str(error.details["retry_after"])
        return response

    @app.errorhandler(404)
    def handle_not_found(_error):
        return (
            jsonify(
                {
                    "success": False,
                    "error": {
                        "code": "ROUTE_NOT_FOUND",
                        "message": "The requested API endpoint does not exist.",
                        "status": 404,
                    },
                }
            ),
            404,
        )

    @app.errorhandler(405)
    def handle_method_not_allowed(_error):
        return (
            jsonify(
                {
                    "success": False,
                    "error": {
                        "code": "METHOD_NOT_ALLOWED",
                        "message": "HTTP method is not allowed for this endpoint.",
                        "status": 405,
                    },
                }
            ),
            405,
        )

    @app.errorhandler(Exception)
    def handle_unexpected_error(error: Exception):
        if isinstance(error, HTTPException):
            return (
                jsonify(
                    {
                        "success": False,
                        "error": {
                            "code": "HTTP_ERROR",
                            "message": error.description or "Request error.",
                            "status": error.code or 500,
                        },
                    }
                ),
                error.code or 500,
            )
        app.logger.exception(
            "unhandled_server_error",
            extra={
                "method": request.method,
                "path": request.path,
                "status": 500,
                "city": request.args.get("city"),
                "remote_addr": request.remote_addr,
            },
        )
        return (
            jsonify(
                {
                    "success": False,
                    "error": {
                        "code": "INTERNAL_SERVER_ERROR",
                        "message": "Internal server error",
                        "status": 500,
                    },
                }
            ),
            500,
        )

    return app


app = create_app()

if __name__ == "__main__":
    app.run(
        host=Config.HOST,
        port=Config.PORT,
        debug=(Config.FLASK_ENV == "development"),
    )
