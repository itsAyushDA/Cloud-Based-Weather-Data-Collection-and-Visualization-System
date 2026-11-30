# Group 2 Frontend & Visualization API Contract

Base URL (Local VirtualBox): `http://localhost:5000`  
Base URL (Amazon EC2): `http://<EC2_PUBLIC_IP>:5000` (or `http://<EC2_PUBLIC_IP>` behind Nginx)

All responses are JSON and include `"success": true | false`. CORS is enabled for `/api/*`.

---

## 1. Combined Weather & 5-Day Forecast (Primary Endpoint)

`GET /api/weather`

### Query Parameters
| Parameter | Required | Default | Description |
|---|---|---|---|
| `city` | Yes (unless `lat` & `lon` given) | — | City name, optionally with country code (e.g., `London`, `London,UK`, `Tokyo`) |
| `lat`, `lon` | Alternative to `city` | — | Geographic coordinates (e.g., `lat=51.5074&lon=-0.1278`) |
| `units` | No | `metric` | `metric` (°C, m/s) or `imperial` (°F, mph) |

### Example Request
```http
GET /api/weather?city=London&units=metric
```

### Example Success Response (`200 OK`)
```json
{
  "success": true,
  "data": {
    "location": {
      "city": "London",
      "country": "GB",
      "coordinates": { "lat": 51.5085, "lon": -0.1257 },
      "timezone_offset": 0
    },
    "units": "metric",
    "unit_labels": {
      "temperature": "°C",
      "wind_speed": "m/s",
      "pressure": "hPa",
      "humidity": "%"
    },
    "current": {
      "temperature": 14.2,
      "feels_like": 13.5,
      "temp_min": 12.8,
      "temp_max": 15.6,
      "humidity": 72,
      "pressure": 1014,
      "wind_speed": 4.6,
      "wind_direction": 230,
      "wind_cardinal": "SW",
      "clouds": 40,
      "visibility_km": 10.0,
      "condition": "Clouds",
      "description": "scattered clouds",
      "icon": "03d",
      "icon_url": "https://openweathermap.org/img/wn/03d@2x.png",
      "timestamp": "2026-11-29T07:30:00+00:00",
      "sunrise": "2026-11-29T07:41:00+00:00",
      "sunset": "2026-11-29T15:56:00+00:00"
    },
    "forecast": {
      "daily": [
        {
          "date": "2026-11-29",
          "day_name": "Sunday",
          "temp_min": 10.4,
          "temp_max": 15.1,
          "temp_avg": 12.8,
          "humidity_avg": 75,
          "wind_speed_avg": 4.2,
          "precipitation_probability": 60,
          "condition": "Rain",
          "description": "light rain",
          "icon": "10d",
          "icon_url": "https://openweathermap.org/img/wn/10d@2x.png"
        }
      ],
      "hourly": [
        {
          "timestamp": "2026-11-29T12:00:00+00:00",
          "local_time": "2026-11-29 12:00",
          "temperature": 14.0,
          "feels_like": 13.2,
          "humidity": 70,
          "pressure": 1015,
          "wind_speed": 4.1,
          "wind_direction": 220,
          "precipitation_probability": 20,
          "condition": "Clouds",
          "description": "broken clouds",
          "icon": "04d",
          "icon_url": "https://openweathermap.org/img/wn/04d@2x.png"
        }
      ]
    },
    "meta": {
      "source": "openweathermap",
      "cached": false,
      "fetched_at": "2026-11-29T07:30:01.123456+00:00"
    }
  }
}
```

### Visualization Mapping Tips for Group 2
- **Current Weather Cards**: `data.current.temperature`, `data.current.humidity`, `data.current.wind_speed`, `data.current.condition`, `data.current.icon_url`, `data.unit_labels`.
- **5-Day Temperature Trend / Min-Max Bar Chart**: map over `data.forecast.daily` using `date` / `day_name`, `temp_min`, `temp_max`, `temp_avg`.
- **Hourly Line Charts (Temperature, Humidity, Wind Speed, Rain Chance)**: map over `data.forecast.hourly` using `local_time` on the X-axis and `temperature`, `humidity`, `wind_speed`, `precipitation_probability` on the Y-axis.

---

## 2. Additional Endpoints

- `GET /api/weather/current?city=London&units=metric` — returns only `location`, `units`, `unit_labels`, `current`, `meta`.
- `GET /api/weather/forecast?city=London&units=metric` — returns only `location`, `units`, `unit_labels`, `forecast`, `meta`.
- `GET /api/cities/search?q=Lon&limit=5` — returns matching city suggestions (`name`, `state`, `country`, `lat`, `lon`, `display_name`) for search autocomplete.
- `GET /health` & `GET /api/health` — returns server health (`status: "ok" | "degraded"`), active cache backend (`"redis"` or `"memory"`), `cache_ok`, `api_key_configured`, and `demo_mode`.

### Rate Limiting Headers
Weather and city search endpoints enforce per-IP rate limiting (default `30` requests/minute) and return:
- `X-RateLimit-Limit`: configured requests per minute
- `X-RateLimit-Remaining`: remaining requests in the current 1-minute window
- `Retry-After` (on HTTP `429`): seconds until the window resets

---

## 3. Standardized Error Format

All errors return HTTP 4xx/5xx with:
```json
{
  "success": false,
  "error": {
    "code": "CITY_NOT_FOUND",
    "message": "Location 'Xyz123' was not found. Please check the city name and try again.",
    "status": 404
  }
}
```

| HTTP Status | `error.code` | Cause |
|---|---|---|
| `400` | `MISSING_LOCATION` | Neither `city` nor `lat`+`lon` was provided |
| `400` | `INVALID_PARAMETER` | Invalid `units`, out-of-range coordinates, or short `q` |
| `404` | `CITY_NOT_FOUND` | Unknown city name |
| `404` | `ROUTE_NOT_FOUND` | Invalid API URL path |
| `429` | `RATE_LIMIT_EXCEEDED` | Upstream weather API rate limit hit |
| `502` | `API_AUTH_ERROR` / `UPSTREAM_UNAVAILABLE` | Invalid API key or provider unreachable |
| `503` | `API_KEY_MISSING` | Server missing `OPENWEATHER_API_KEY` and `DEMO_MODE=false` |
| `504` | `UPSTREAM_TIMEOUT` | Upstream weather provider timed out |
