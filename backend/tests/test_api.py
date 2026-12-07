from datetime import datetime, timezone
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient
from main import app

client = TestClient(app)


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "healthy"


def test_prediction_validation_rejects_invalid_humidity():
    response = client.post("/predict", json={"temperature": 30, "humidity": 120, "wind": 10, "vegetation": 50})
    assert response.status_code == 422


def test_prediction_rejects_unknown_fields():
    response = client.post("/predict", json={"temperature": 30, "humidity": 40, "wind": 10, "vegetation": 50, "secret": 1})
    assert response.status_code == 422


def test_zones_contract():
    response = client.get("/zones")
    assert response.status_code == 200
    payload = response.json()
    assert payload["live"] is False
    assert len(payload["zones"]) > 0


def test_heatmap_does_not_fabricate_data_when_source_missing(monkeypatch):
    import routes.heatmap as heatmap
    monkeypatch.setattr(heatmap, "detect_fire", lambda *_args, **_kwargs: None)
    response = client.get("/heatmap")
    assert response.status_code == 503


def test_weather_returns_live_provider_data(monkeypatch):
    import routes.weather as weather

    monkeypatch.setattr(weather, "utc_now", lambda: datetime(2026, 10, 10, 10, 30, tzinfo=timezone.utc))

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "latitude": 37.5,
                "longitude": -119.5,
                "timezone": "GMT",
                "utc_offset_seconds": 0,
                "current_units": {},
                "current": {
                    "time": "2026-10-10T10:00",
                    "temperature_2m": 24.0,
                    "relative_humidity_2m": 18,
                    "precipitation": 0.0,
                    "surface_pressure": 990.0,
                    "cloud_cover": 5,
                    "wind_speed_10m": 12.0,
                },
            }

    monkeypatch.setattr(weather.httpx, "get", lambda *args, **kwargs: FakeResponse())
    response = client.get("/weather?latitude=37.5&longitude=-119.5")
    assert response.status_code == 200
    payload = response.json()
    assert payload["live"] is True
    assert payload["source"] == "Open-Meteo"
    assert payload["current"]["temperature_2m"] == 24.0


def test_weather_rejects_invalid_coordinates():
    response = client.get("/weather?latitude=91&longitude=0")
    assert response.status_code == 422


def test_current_prediction_uses_weather_provider(monkeypatch):
    import routes.predict as predict_route

    weather_payload = {
        "source": "Open-Meteo",
        "live": True,
        "time": "2026-10-10T10:00",
        "coordinates": {"latitude": 37.5, "longitude": -119.5},
        "current": {
            "temperature_2m": 31.0,
            "relative_humidity_2m": 22,
            "precipitation": 0.0,
            "surface_pressure": 990.0,
            "cloud_cover": 8,
            "wind_speed_10m": 18.0,
        },
    }
    monkeypatch.setattr(predict_route, "current_weather", lambda *_args, **_kwargs: weather_payload)
    monkeypatch.setattr(
        predict_route,
        "predict_fire_risk",
        lambda **kwargs: {
            "risk_score": 50.0,
            "risk_level": "Medium",
            "data_quality": "live_weather_partial_inputs",
            "inputs": kwargs,
        },
    )

    response = client.get("/predict/current?latitude=37.5&longitude=-119.5&vegetation=60")
    assert response.status_code == 200
    payload = response.json()
    assert payload["data_quality"] == "live_weather_partial_inputs"
    assert payload["weather_timestamp"] == weather_payload["time"]
    assert payload["alert_eligible"] is False
    assert payload["inputs"]["weather"]["surface_pressure"] == 990.0


def test_missing_image_never_generates_synthetic_hotspots(tmp_path):
    from services.opencv_service import detect_fire

    assert detect_fire(tmp_path / "not-present.jpg") is None


def test_fire_endpoint_requires_server_side_map_key(monkeypatch):
    import routes.fires as fires

    monkeypatch.delenv("FIRMS_MAP_KEY", raising=False)
    response = client.get("/fires")
    assert response.status_code == 503
    assert "FIRMS_MAP_KEY" in response.json()["detail"]


def test_fire_endpoint_rejects_invalid_bounding_box():
    response = client.get("/fires?west=10&east=-10&south=0&north=20")
    assert response.status_code == 422


def test_fire_endpoint_parses_provider_detections(monkeypatch):
    import routes.fires as fires

    monkeypatch.setenv("FIRMS_MAP_KEY", "test-key")
    monkeypatch.setattr(fires, "utc_now", lambda: datetime(2026, 10, 10, 11, 0, tzinfo=timezone.utc))

    class FakeResponse:
        text = "latitude,longitude,confidence,frp,acq_date,acq_time,satellite\n37.5,-119.5,h,12.4,2026-10-10,1015,N21\n37.5,-119.5,h,12.4,2026-10-09,1015,N21\n"

        def raise_for_status(self):
            return None

    monkeypatch.setattr(fires, "_download_csv", lambda _url: FakeResponse.text)
    response = client.get("/fires?west=-125&south=24&east=-66&north=50")
    assert response.status_code == 200
    payload = response.json()
    assert payload["live"] is True
    assert payload["count"] == 1
    assert payload["detections"][0]["latitude"] == 37.5
    assert payload["detections"][0]["confidence"] == "h"
    assert payload["detections"][0]["acquired_at"] == "2026-10-10T10:15:00+00:00"
    assert payload["stale_or_invalid_rows"] == 1


def test_api_responses_include_security_headers():
    response = client.get("/health")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert response.headers["content-security-policy"] == "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"
    assert response.headers["cache-control"] == "no-store"


def test_api_docs_are_disabled_by_default():
    assert client.get("/docs").status_code == 404


def test_weather_data_age_blocks_prediction_before_inference(monkeypatch):
    import routes.weather as weather
    import routes.predict as prediction
    monkeypatch.setattr(weather, "utc_now", lambda: datetime(2026, 10, 10, 12, 0, tzinfo=timezone.utc))

    class FakeResponse:
        def raise_for_status(self):
            pass

        def json(self):
            return {"utc_offset_seconds": 0, "current": {
                "time": "2026-10-10T08:00",
                "temperature_2m": 30, "relative_humidity_2m": 20,
                "precipitation": 0, "surface_pressure": 1000,
                "cloud_cover": 10, "wind_speed_10m": 20,
            }}

    monkeypatch.setattr(weather.httpx, "get", lambda *args, **kwargs: FakeResponse())
    def model_must_not_run(**kwargs):
        raise AssertionError("stale data must never reach the model")

    monkeypatch.setattr(prediction, "predict_fire_risk", model_must_not_run)
    response = client.get("/predict/current?latitude=37.5&longitude=-119.5&vegetation=60")
    assert response.status_code == 503
    assert "stale" in response.json()["detail"]


def test_fire_feed_distinguishes_empty_and_invalid(monkeypatch):
    import routes.fires as fires

    monkeypatch.setenv("FIRMS_MAP_KEY", "test-key")
    monkeypatch.setattr(fires, "utc_now", lambda: datetime(2026, 10, 10, 11, 0, tzinfo=timezone.utc))
    header = "latitude,longitude,confidence,frp,acq_date,acq_time,satellite\n"
    for text in ("Temporary upstream error", header + "bad,formed,row\n"):
        monkeypatch.setattr(fires, "_download_csv", lambda _url: text)
        response = client.get("/fires")
        assert response.status_code == 502
        assert "detections" not in response.json()

    monkeypatch.setattr(fires, "_download_csv", lambda _url: header)
    response = client.get("/fires")
    assert response.status_code == 200
    assert response.json()["detections"] == []


def test_fire_feed_does_not_silently_truncate(monkeypatch):
    import routes.fires as fires

    monkeypatch.setenv("FIRMS_MAP_KEY", "test-key")
    monkeypatch.setattr(fires, "MAX_FEED_ROWS", 1)
    monkeypatch.setattr(fires, "_download_csv", lambda _: (
        "latitude,longitude,confidence,frp,acq_date,acq_time\n"
        + "37.5,-119.5,h,12.4,2026-10-10,1015\n" * 2
    ))
    assert client.get("/fires").status_code == 502


def test_fire_feed_bounds_download(monkeypatch):
    from contextlib import contextmanager
    import pytest
    import routes.fires as fires

    stopped = []
    @contextmanager
    def stream(*args, **kwargs):
        class Response:
            def raise_for_status(self):
                pass

            def iter_bytes(self, *, chunk_size):
                yield b"123"
                yield b"45"
                raise AssertionError("Oversized feed must stop before additional reads")
        try:
            yield Response()
        finally:
            stopped.append(True)

    monkeypatch.setattr(fires, "MAX_FEED_BYTES", 4)
    monkeypatch.setattr(fires.httpx, "stream", stream)
    with pytest.raises(ValueError, match="size limit"):
        fires._download_csv("https://example.invalid")
    assert stopped == [True]
