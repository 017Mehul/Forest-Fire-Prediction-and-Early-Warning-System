"""NASA FIRMS near-real-time satellite fire detections.

Requires FIRMS_MAP_KEY in the server environment. Never expose the key to the
browser. If the key is missing or the provider fails, return an explicit error.
"""
import csv
import io
import os
import math

import httpx
from fastapi import APIRouter, HTTPException, Query

from services.freshness import FIRMS_MAX_AGE, is_fresh, parse_firms_utc, utc_now

router = APIRouter(prefix="/fires", tags=["Satellite Fire Detections"])
MAX_FEED_BYTES = 2 * 1024 * 1024
MAX_FEED_ROWS = 5000
FIRMS_REQUIRED_COLUMNS = {"latitude", "longitude", "acq_date", "acq_time", "confidence", "frp"}
FIRMS_BASE_URL = "https://firms.modaps.eosdis.nasa.gov/api/area/csv"


def _download_csv(url: str) -> str:
    # Limit decoded bytes too, even when upstream compresses the response.
    content = bytearray()
    with httpx.stream("GET", url, timeout=12.0, follow_redirects=False) as response:
        response.raise_for_status()
        for chunk in response.iter_bytes(chunk_size=16 * 1024):
            if len(content) + len(chunk) > MAX_FEED_BYTES:
                raise ValueError("Satellite feed exceeds size limit")
            content.extend(chunk)
    return content.decode("utf-8-sig")


@router.get("")
def get_fire_detections(
    west: float = Query(-125.0, ge=-180, le=180),
    south: float = Query(24.0, ge=-90, le=90),
    east: float = Query(-66.0, ge=-180, le=180),
    north: float = Query(50.0, ge=-90, le=90),
):
    if west >= east or south >= north:
        raise HTTPException(status_code=422, detail="Invalid bounding box: west < east and south < north are required")

    map_key = os.getenv("FIRMS_MAP_KEY", "").strip()
    if not map_key:
        raise HTTPException(status_code=503, detail="NASA FIRMS is not configured; set FIRMS_MAP_KEY on the server")

    area = f"{west},{south},{east},{north}"
    url = f"{FIRMS_BASE_URL}/{map_key}/VIIRS_NOAA21_NRT/{area}/1"
    try:
        reader = csv.DictReader(io.StringIO(_download_csv(url), newline=""), strict=True)
        columns = reader.fieldnames or []
        if not FIRMS_REQUIRED_COLUMNS.issubset(columns) or len(columns) != len(set(columns)):
            raise ValueError("Satellite feed is missing a valid header")
        rows = []
        for row in reader:
            if len(rows) >= MAX_FEED_ROWS:
                raise ValueError("Satellite feed exceeds row limit; request a smaller area")
            rows.append(row)
    except (httpx.HTTPError, csv.Error, ValueError):
        raise HTTPException(status_code=502, detail="NASA FIRMS is temporarily unavailable or returned invalid data")

    now = utc_now()
    detections = []
    stale_or_invalid = 0
    valid_rows = 0
    for row in rows:
        try:
            lat = float(row["latitude"])
            lon = float(row["longitude"])
            confidence = (row["confidence"] or "").strip().lower()
            frp = float(row["frp"])
            timestamp = parse_firms_utc(row["acq_date"], row["acq_time"])
            if (None in row or not math.isfinite(frp) or frp < 0 or
                    not (-90 <= lat <= 90 and -180 <= lon <= 180) or
                    confidence not in {"l", "n", "h"}):
                raise ValueError("Invalid hotspot row")
            valid_rows += 1
            if not is_fresh(timestamp, now=now, max_age=FIRMS_MAX_AGE):
                stale_or_invalid += 1
                continue
            if not (south <= lat <= north and west <= lon <= east):
                continue
            detections.append({
                "latitude": lat,
                "longitude": lon,
                "confidence": confidence,
                "frp": frp,
                "acquired_at": timestamp.isoformat(),
                "satellite": row.get("satellite"),
                "source": "NASA FIRMS VIIRS NOAA-21 NRT",
            })
        except (KeyError, TypeError, ValueError):
            stale_or_invalid += 1
            continue

    if rows and not valid_rows:
        raise HTTPException(status_code=502, detail="NASA FIRMS returned no valid observations")
    detections.sort(key=lambda detection: detection["acquired_at"], reverse=True)
    return {
        "source": "NASA FIRMS VIIRS NOAA-21 NRT",
        "live": True,
        "retrieved_at": now.isoformat(),
        "count": len(detections),
        "stale_or_invalid_rows": stale_or_invalid,
        "detections": detections,
        "disclaimer": "Satellite hotspot detections are not proof of an active wildfire and are not official emergency warnings.",
    }
