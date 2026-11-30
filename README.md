# Cloud-Based Weather Data Collection & Visualization — Backend API 

Production-ready Python/Flask backend service that fetches, validates, caches, and serves live weather and 5-day forecast data from OpenWeatherMap for frontend visualization (Group 2), built for Ubuntu (VirtualBox) development and Amazon EC2 production hosting behind Nginx + Gunicorn + Redis.

## Features 
- **Live Weather & 5-Day Forecast**: `/api/weather?city=London` returns standardized current conditions (temperature, humidity, wind speed, condition, icon) alongside daily summaries and 3-hour forecast intervals for charts.
- **City Search & Strict Input Validation**: `/api/cities/search?q=Lon` resolves ambiguous city queries; `validate_city` rejects invalid characters and oversized inputs before hitting upstream APIs.
- **Historical Dataset & Analysis Endpoints**: `/api/dataset/` APIs query historical Italian weather dataset records, aggregated metrics, and monthly/yearly trends for graphical visualization.
- **Shared Redis Cache & Per-IP Rate Limiting**: Multi-worker Gunicorn instances share a Redis cache (`CACHE_TYPE=redis`) and per-IP rate limiter (`30/min` default), with thread-safe in-memory fallback for local dev.
- **AWS SSM Secret Management**: Supports loading `OPENWEATHER_API_KEY` directly from AWS Systems Manager Parameter Store (`AWS_SSM_PARAM_NAME`) so keys never live on disk in plaintext.
- **Structured JSON Logging & Health Checks**: Single-line JSON logs (`duration_ms`, `city`, `status`, `remote_addr`) for CloudWatch Logs, plus `/health` and `/api/health` probes.
- **Reverse Proxy & TLS Ready**: Includes `ProxyFix`, [deploy/nginx-weather-api.conf](deploy/nginx-weather-api.conf), and [deploy/weather-api.service](deploy/weather-api.service) for Nginx + Certbot + systemd.

## Quickstart (Local Ubuntu / Dev)
```bash
# 1. Setup on Ubuntu (pass --prod on EC2 to also install Redis, Nginx, Certbot)
./scripts/setup_ubuntu.sh

# 2. Configure environment
cp .env.example .env
# Edit .env and set OPENWEATHER_API_KEY (or DEMO_MODE=true)

# 3. Verify Weather API connection
python3 scripts/test_api_connection.py --city London

# 4. Run locally
python3 app.py

# Production (Gunicorn)
gunicorn -w 4 -b 127.0.0.1:5000 --timeout 30 --access-logfile - app:app
```

## Documentation & Deploy Configs
- [API Contract for Group 2](docs/API_CONTRACT.md)
- [Ubuntu VirtualBox & EC2 Production Hardening Guide](docs/SETUP_AND_DEPLOYMENT.md)
- [systemd Service Unit](deploy/weather-api.service)
- [Nginx Reverse Proxy Config](deploy/nginx-weather-api.conf)

## Running Tests
```bash
pytest -v
```
