"""Application configuration with optional AWS SSM Parameter Store secret loading."""

from __future__ import annotations

import logging
import os
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger("weather_api.config")


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _parse_int(value: str | None, default: int) -> int:
    if value is None:
        return default
    try:
        return int(value)
    except ValueError:
        return default


def get_secret_from_ssm(param_name: str, region_name: str = "us-east-1") -> str:
    """Fetch an encrypted parameter from AWS Systems Manager Parameter Store."""
    try:
        import boto3  # Imported lazily so local dev without boto3 still works
    except ImportError as exc:
        raise RuntimeError(
            "boto3 is required to load secrets from AWS SSM Parameter Store."
        ) from exc

    ssm = boto3.client("ssm", region_name=region_name)
    response = ssm.get_parameter(Name=param_name, WithDecryption=True)
    return str(response["Parameter"]["Value"]).strip()


def resolve_api_key(
    env_key: str | None = None,
    ssm_param_name: str | None = None,
    aws_region: str | None = None,
) -> str:
    """Resolve OpenWeatherMap API key from AWS SSM if configured, else environment."""
    param = (ssm_param_name if ssm_param_name is not None else os.getenv("AWS_SSM_PARAM_NAME", "")).strip()
    region = (aws_region if aws_region is not None else os.getenv("AWS_REGION", "us-east-1")).strip() or "us-east-1"
    if param:
        try:
            return get_secret_from_ssm(param, region_name=region)
        except Exception as exc:
            logger.warning("Failed to fetch API key from AWS SSM parameter '%s': %s", param, exc)

    key = env_key if env_key is not None else os.getenv("OPENWEATHER_API_KEY", "")
    return key.strip()


class Config:
    """Centralized backend configuration."""

    AWS_SSM_PARAM_NAME: str = os.getenv("AWS_SSM_PARAM_NAME", "").strip()
    AWS_REGION: str = os.getenv("AWS_REGION", "us-east-1").strip() or "us-east-1"
    OPENWEATHER_API_KEY: str = resolve_api_key()
    OPENWEATHER_BASE_URL: str = os.getenv(
        "OPENWEATHER_BASE_URL", "https://api.openweathermap.org"
    ).rstrip("/")

    FLASK_ENV: str = os.getenv("FLASK_ENV", "development").strip()
    HOST: str = os.getenv("HOST", "127.0.0.1").strip()
    PORT: int = _parse_int(os.getenv("PORT"), 5000)
    LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO").strip().upper()
    TRUST_PROXY_COUNT: int = max(0, _parse_int(os.getenv("TRUST_PROXY_COUNT"), 1))

    CORS_ORIGINS: str = os.getenv("CORS_ORIGINS", "*").strip()
    DEFAULT_UNITS: str = os.getenv("DEFAULT_UNITS", "metric").strip().lower()

    CACHE_TYPE: str = os.getenv("CACHE_TYPE", "memory").strip().lower()
    REDIS_URL: str = os.getenv("REDIS_URL", "redis://localhost:6379/0").strip()
    CACHE_TTL_SECONDS: int = max(0, _parse_int(os.getenv("CACHE_TTL_SECONDS"), 300))
    REQUEST_TIMEOUT_SECONDS: int = max(
        1, _parse_int(os.getenv("REQUEST_TIMEOUT_SECONDS"), 5)
    )

    RATE_LIMIT_ENABLED: bool = _parse_bool(os.getenv("RATE_LIMIT_ENABLED"), True)
    RATE_LIMIT_PER_MINUTE: int = max(1, _parse_int(os.getenv("RATE_LIMIT_PER_MINUTE"), 30))

    DEMO_MODE: bool = _parse_bool(os.getenv("DEMO_MODE"), False)
