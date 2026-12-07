"""Live current weather from Open-Meteo.

This endpoint reports provider data only. It does not itself produce an official
fire warning or imply that the static monitoring zones are live.
"""
import math

import httpx
from fastapi import APIRouter, HTTPException, Query

from services.freshness import WEATHER_MAX_AGE, is_fresh, parse_weather_utc, utc_now

router = APIRouter(prefix="/weather", tags=["Weather"])
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"


@router.get("")
def current_weather(
    latitude: float = Query(..., ge=-90, le=90),
    longitude: float = Query(..., ge=-180, le=180),
):
    params = {
        "latitude": latitude,
        "longitude": longitude,
        "current": "temperature_2m,relative_humidity_2m,precipitation,surface_pressure,cloud_cover,wind_speed_10m",
        "timezone": "GMT",
    }
    try:
        response = httpx.get(OPEN_METEO_URL, params=params, timeout=8.0)
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError):
        raise HTTPException(status_code=502, detail="Weather provider is temporarily unavailable")

    current = payload.get("current") if isinstance(payload, dict) else None
    if not isinstance(current, dict) or not current.get("time"):
        raise HTTPException(status_code=502, detail="Weather provider returned an invalid response")

    required = (
        "temperature_2m",
        "relative_humidity_2m",
        "precipitation",
        "surface_pressure",
        "cloud_cover",
        "wind_speed_10m",
    )
    try:
        timestamp = parse_weather_utc(current["time"])
        if payload.get("utc_offset_seconds", 0) != 0:
            raise ValueError("Provider returned non-UTC data")
    except (ValueError, TypeError, OverflowError):
        raise HTTPException(status_code=502, detail="Weather provider returned an invalid timestamp")
    if not is_fresh(timestamp, now=utc_now(), max_age=WEATHER_MAX_AGE):
        raise HTTPException(status_code=503, detail="Weather observation is stale or in the future; prediction withheld")
    if any(not isinstance(current.get(key), (int, float)) or not math.isfinite(current[key]) for key in required):
        raise HTTPException(status_code=502, detail="Weather provider returned incomplete current conditions")

    return {
        "source": "Open-Meteo",
        "live": True,
        "coordinates": {
            "latitude": payload.get("latitude", latitude),
            "longitude": payload.get("longitude", longitude),
        },
        "time": timestamp.isoformat(),
        "timezone": "UTC",
        "units": payload.get("current_units", {}),
        "current": {key: current[key] for key in required},
        "disclaimer": "Weather observations/model estimates are not an official wildfire alert. Use local emergency authorities for safety decisions.",
    }
