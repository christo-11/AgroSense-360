from io import BytesIO
from datetime import datetime, timedelta, timezone
import json
import sqlite3
import sys
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import farmer_workspace
from app import database
from app.main import app


def test_plot_crud_persists_in_local_sqlite(tmp_path, monkeypatch):
    monkeypatch.setattr(farmer_workspace, "WORKSPACE_DB", tmp_path / "farmer.sqlite3")
    client = TestClient(app)
    for existing in client.get("/api/plots").json():
        assert client.delete(f"/api/plots/{existing['id']}").status_code == 204
    assert client.get("/api/health").json() == {"status": "ok"}
    for origin in ("http://localhost:5175", "http://127.0.0.1:8900"):
        preflight = client.options(
            "/api/health",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "GET",
            },
        )
        assert preflight.headers["access-control-allow-origin"] == origin

    created = client.post(
        "/api/plots",
        json={
            "crop": "Black Pepper",
            "planted_date": "2026-06-01",
            "area": 0.5,
            "area_unit": "acres",
            "row_info": "North row",
            "district": "Ernakulam",
            "block_name": "Alangad",
            "panchayath": "Karumalloor",
            "soil_type": "coastal_sandy",
            "soil_ph": 5.2,
            "soil_notes": "N: low; Organic carbon: 0.8%",
        },
    )
    assert created.status_code == 201
    plot = created.json()
    assert plot["grid_slot"] == 0
    assert plot["district"] == "Ernakulam"
    assert plot["block_name"] == "Alangad"
    assert plot["panchayath"] == "Karumalloor"
    assert plot["soil_type"] == "coastal_sandy"
    assert plot["soil_ph"] == 5.2
    assert plot["soil_notes"] == "N: low; Organic carbon: 0.8%"
    assert client.get("/api/plots").json() == [plot]

    deleted = client.delete(f"/api/plots/{plot['id']}")
    assert deleted.status_code == 204
    assert client.get("/api/plots").json() == []


def test_plot_location_survives_workspace_backup_restore_and_accepts_legacy_backup(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(farmer_workspace, "WORKSPACE_DB", tmp_path / "farmer.sqlite3")
    client = TestClient(app)
    for existing in client.get("/api/plots").json():
        client.delete(f"/api/plots/{existing['id']}")
    created = client.post(
        "/api/plots",
        json={
            "crop": "Black Pepper",
            "planted_date": "2026-06-01",
            "area": 0.5,
            "area_unit": "acres",
            "row_info": "North row",
            "district": "Ernakulam",
            "block_name": "Alangad",
            "panchayath": "Karumalloor",
        },
    )
    assert created.status_code == 201
    backup = client.get("/api/workspace/backup").json()
    assert backup["plots"][0]["district"] == "Ernakulam"
    assert backup["plots"][0]["block_name"] == "Alangad"
    assert backup["plots"][0]["panchayath"] == "Karumalloor"

    client.delete(f"/api/plots/{created.json()['id']}")
    restored = client.post(
        "/api/workspace/restore",
        files={"file": ("backup.json", json.dumps(backup).encode(), "application/json")},
    )
    assert restored.status_code == 200
    restored_plot = client.get("/api/plots").json()[0]
    assert restored_plot["district"] == "Ernakulam"
    assert restored_plot["block_name"] == "Alangad"
    assert restored_plot["panchayath"] == "Karumalloor"

    legacy_plot = dict(backup["plots"][0])
    for location_field in ("district", "block_name", "panchayath"):
        legacy_plot.pop(location_field)
    legacy_backup = {**backup, "plots": [legacy_plot]}
    legacy_restore = client.post(
        "/api/workspace/restore",
        files={"file": ("legacy-backup.json", json.dumps(legacy_backup).encode(), "application/json")},
    )
    assert legacy_restore.status_code == 200
    legacy_restored_plot = client.get("/api/plots").json()[0]
    assert legacy_restored_plot["district"] is None
    assert legacy_restored_plot["block_name"] is None
    assert legacy_restored_plot["panchayath"] is None


def test_soil_crop_ranking_uses_district_soil_type_and_ph(tmp_path, monkeypatch):
    monkeypatch.setattr(farmer_workspace, "WORKSPACE_DB", tmp_path / "farmer.sqlite3")
    client = TestClient(app)
    acidic = client.post(
        "/api/soil/recommend",
        json={
            "district": "Ernakulam",
            "block_name": "Alangad",
            "panchayath": "Karumalloor",
            "soil_type": "laterite",
            "soil_ph": 4.8,
            "language": "en",
        },
    )
    same_soil_normal_ph = client.post(
        "/api/soil/recommend",
        json={
            "district": "Ernakulam",
            "soil_type": "laterite",
            "soil_ph": 6.2,
            "language": "en",
        },
    )
    different_soil_same_ph = client.post(
        "/api/soil/recommend",
        json={
            "district": "Ernakulam",
            "soil_type": "wetland_clay",
            "soil_ph": 6.2,
            "language": "en",
        },
    )
    malayalam = client.post(
        "/api/soil/recommend",
        json={
            "district": "Ernakulam",
            "panchayath": "Karumalloor",
            "soil_type": "laterite",
            "soil_ph": 4.8,
            "language": "ml",
        },
    )

    assert acidic.status_code == 200
    assert same_soil_normal_ph.status_code == 200
    assert different_soil_same_ph.status_code == 200
    assert malayalam.status_code == 200
    acidic_result = acidic.json()
    normal_ph_result = same_soil_normal_ph.json()
    different_soil_result = different_soil_same_ph.json()
    assert acidic_result["recommended_crops"] == [
        match["crop"] for match in acidic_result["crop_matches"]
    ]
    assert acidic_result["recommended_crops"] != normal_ph_result["recommended_crops"]
    assert normal_ph_result["recommended_crops"] != different_soil_result["recommended_crops"]
    assert any(match["fit_level"] == "needs_amendment" for match in acidic_result["crop_matches"])
    assert "pH is acidic" in acidic_result["recommendation_note"]
    assert "Karumalloor Krishi Bhavan" in acidic_result["recommendation_note"]
    assert "soil test" in acidic_result["recommendation_note"]
    assert "കൃഷിഭവൻ" in malayalam.json()["recommendation_note"]
    assert "അമ്ലത്വ" in malayalam.json()["recommendation_note"]


def test_coastal_sandy_recommends_coconut_without_black_pepper_best_fit():
    response = TestClient(app).post(
        "/api/soil/recommend",
        json={
            "district": "Ernakulam",
            "soil_type": "coastal_sandy",
            "soil_ph": 6.2,
            "language": "en",
        },
    )

    assert response.status_code == 200
    result = response.json()
    assert result["recommended_crops"][0] == "Coconut"
    black_pepper = next(
        match for match in result["crop_matches"] if match["crop"] == "Black Pepper"
    )
    assert black_pepper["fit_level"] != "best_fit"


def _soil_pdf_upload_bytes():
    from pypdf import PdfWriter

    content = BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.write(content)
    return content.getvalue()


def _mock_soil_genai(monkeypatch, parsed_result):
    calls = {}

    class SoilPart:
        @staticmethod
        def from_bytes(*, data, mime_type):
            calls["file_part"] = (data, mime_type)
            return "soil-file-part"

    class SoilClient:
        def __init__(self, **kwargs):
            calls["client"] = kwargs
            self.models = SimpleNamespace(generate_content=self.generate_content)

        def generate_content(self, **kwargs):
            calls["request"] = kwargs
            return SimpleNamespace(parsed=parsed_result, text=None)

    fake_types = SimpleNamespace(
        HttpOptions=lambda **kwargs: SimpleNamespace(**kwargs),
        Part=SoilPart,
        GenerateContentConfig=lambda **kwargs: SimpleNamespace(**kwargs),
    )
    monkeypatch.setitem(
        sys.modules,
        "google",
        SimpleNamespace(genai=SimpleNamespace(Client=SoilClient)),
    )
    monkeypatch.setitem(sys.modules, "google.genai", SimpleNamespace(types=fake_types))
    monkeypatch.setattr(
        farmer_workspace,
        "get_settings",
        lambda: SimpleNamespace(
            gemini_api_key="test-soil-key",
            gemini_api_enabled=True,
            gemini_timeout_seconds=10.0,
            gemini_vision_model="gemini-3.5-flash-lite",
        ),
    )
    return calls


def test_soil_health_card_extracts_printed_values_with_gemini(monkeypatch):
    parsed = {
        "input_kind": "soil_health_card",
        "soil_type": "loamy",
        "soil_ph": 6.4,
        "nitrogen_note": "Low (printed value: 180 kg/ha)",
        "phosphorus_note": "Medium (printed value: 22 kg/ha)",
        "potassium_note": "High (printed value: 310 kg/ha)",
        "organic_carbon_note": "0.72% (printed on card)",
        "confidence_note": "The card values are legible; soil type is copied from the printed profile.",
        "requires_review": True,
        "analysis_mode": "gemini_vision",
    }
    calls = _mock_soil_genai(monkeypatch, parsed)
    response = TestClient(app).post(
        "/api/soil/analyze",
        files={"file": ("soil-card.pdf", _soil_pdf_upload_bytes(), "application/pdf")},
    )

    assert response.status_code == 200
    result = response.json()
    assert result["input_kind"] == "soil_health_card"
    assert result["soil_type"] == "loamy"
    assert result["soil_ph"] == 6.4
    assert result["nitrogen_note"] == parsed["nitrogen_note"]
    assert result["phosphorus_note"] == parsed["phosphorus_note"]
    assert result["potassium_note"] == parsed["potassium_note"]
    assert result["organic_carbon_note"] == parsed["organic_carbon_note"]
    assert result["requires_review"] is True
    assert calls["request"]["model"] == "gemini-3.5-flash-lite"
    assert calls["file_part"][1] == "application/pdf"
    assert calls["request"]["config"].response_schema == farmer_workspace._soil_analysis_schema()
    assert calls["request"]["config"].response_mime_type == "application/json"


def test_bare_soil_photo_never_returns_numeric_soil_measurements(monkeypatch):
    parsed = {
        "input_kind": "soil_photo",
        "soil_type": "coastal_sandy",
        "soil_ph": 6.2,
        "nitrogen_note": "Nitrogen: 180 kg/ha",
        "phosphorus_note": "Phosphorus: 22 kg/ha",
        "potassium_note": "Potassium: 310 kg/ha",
        "organic_carbon_note": "Organic carbon: 0.72%",
        "confidence_note": "Soil type is visually estimated from the photo.",
        "requires_review": False,
        "analysis_mode": "gemini_vision",
    }
    _mock_soil_genai(monkeypatch, parsed)
    image = Image.new("RGB", (20, 20), (150, 100, 60))
    content = BytesIO()
    image.save(content, format="PNG")

    response = TestClient(app).post(
        "/api/soil/analyze",
        files={"file": ("bare-soil.png", content.getvalue(), "image/png")},
    )

    assert response.status_code == 200
    result = response.json()
    assert result["input_kind"] == "soil_photo"
    assert result["soil_type"] == "coastal_sandy"
    assert result["soil_ph"] is None
    assert result["nitrogen_note"] is None
    assert result["phosphorus_note"] is None
    assert result["potassium_note"] is None
    assert result["organic_carbon_note"] is None
    assert result["requires_review"] is True


def test_soil_analysis_without_api_key_returns_manual_fallback(monkeypatch):
    monkeypatch.setattr(
        farmer_workspace,
        "get_settings",
        lambda: SimpleNamespace(gemini_api_key=None),
    )
    image = Image.new("RGB", (8, 8), "brown")
    content = BytesIO()
    image.save(content, format="JPEG")

    response = TestClient(app).post(
        "/api/soil/analyze",
        files={"file": ("soil.jpg", content.getvalue(), "image/jpeg")},
    )

    assert response.status_code == 200
    result = response.json()
    assert result["analysis_mode"] == "unavailable"
    assert result["soil_type"] == "unknown"
    assert result["soil_ph"] is None
    assert "enter values manually" in result["confidence_note"].lower()


def test_soil_analysis_gemini_failure_is_sanitized_and_non_blocking(monkeypatch, caplog):
    secret = "test-soil-api-secret"
    monkeypatch.setattr(
        farmer_workspace,
        "get_settings",
        lambda: SimpleNamespace(gemini_api_key=secret, gemini_api_enabled=True),
    )

    def fail_analysis(*_args):
        raise RuntimeError(f"request failed with key {secret}")

    monkeypatch.setattr(farmer_workspace, "_generate_soil_analysis", fail_analysis)
    image = Image.new("RGB", (8, 8), "brown")
    content = BytesIO()
    image.save(content, format="JPEG")

    response = TestClient(app).post(
        "/api/soil/analyze",
        files={"file": ("soil.jpg", content.getvalue(), "image/jpeg")},
    )

    assert response.status_code == 200
    assert response.json()["analysis_mode"] == "unavailable"
    assert secret not in response.text
    assert secret not in caplog.text
    assert "[REDACTED]" in caplog.text


def test_soil_analysis_rejects_bad_types_corrupt_files_and_oversized_uploads(monkeypatch):
    client = TestClient(app)
    unsupported = client.post(
        "/api/soil/analyze",
        files={"file": ("soil.txt", b"soil", "text/plain")},
    )
    corrupt = client.post(
        "/api/soil/analyze",
        files={"file": ("soil.png", b"not an image", "image/png")},
    )
    monkeypatch.setattr(farmer_workspace, "MAX_SOIL_ANALYSIS_BYTES", 4)
    oversized = client.post(
        "/api/soil/analyze",
        files={"file": ("soil.png", b"12345", "image/png")},
    )

    assert unsupported.status_code == 400
    assert corrupt.status_code == 400
    assert oversized.status_code == 413


def test_weather_returns_explicit_empty_fallback_when_offline(tmp_path, monkeypatch):
    monkeypatch.setattr(farmer_workspace, "WORKSPACE_DB", tmp_path / "farmer.sqlite3")
    monkeypatch.setattr(
        farmer_workspace,
        "_fetch_weather",
        lambda _latitude, _longitude: (_ for _ in ()).throw(RuntimeError("provider offline")),
    )

    response = TestClient(app).get("/api/weather?district=Ernakulam")

    assert response.status_code == 200
    result = response.json()
    assert result["mode"] == "unavailable"
    assert result["current"]["temperature_c"] is None
    assert result["last_updated"] is None
    assert len(result["plant_health"]) == 3
    assert all(item["score"] is None for item in result["plant_health"])


def test_weather_uses_persisted_cache_when_live_provider_is_offline(tmp_path, monkeypatch):
    monkeypatch.setattr(farmer_workspace, "WORKSPACE_DB", tmp_path / "farmer.sqlite3")
    cache_key = "weather:9.9312:76.2673"
    payload = {
        "provider": "Open-Meteo",
        "source_url": "https://open-meteo.com/",
        "attribution": "Weather data by Open-Meteo.com.",
        "mode": "live",
        "current": {
            "temperature_c": 30,
            "humidity_percent": 70,
            "rainfall_mm": 0,
            "wind_speed_kmh": 8,
        },
        "forecast": [],
        "message": None,
    }
    cached_at = farmer_workspace._write_cache(
        cache_key,
        payload,
        timedelta(seconds=-1),
    )
    monkeypatch.setattr(
        farmer_workspace,
        "_fetch_weather",
        lambda _latitude, _longitude: (_ for _ in ()).throw(RuntimeError("provider offline")),
    )

    response = TestClient(app).get("/api/weather")

    assert response.status_code == 200
    result = response.json()
    assert result["cached"] is True
    assert result["last_updated"] == cached_at
    assert "last cached weather reading" in result["message"]


def test_weather_scores_planted_pepper_and_emits_wet_weather_alert(tmp_path, monkeypatch):
    monkeypatch.setattr(farmer_workspace, "WORKSPACE_DB", tmp_path / "farmer.sqlite3")
    client = TestClient(app)
    plot = client.post(
        "/api/plots",
        json={
            "crop": "Black Pepper",
            "planted_date": "2026-06-01",
            "area": 0.5,
            "area_unit": "acres",
            "row_info": "North row",
        },
    ).json()
    monkeypatch.setattr(
        farmer_workspace,
        "_fetch_weather",
        lambda _latitude, _longitude: {
            "provider": "Open-Meteo",
            "source_url": "https://open-meteo.com/",
            "attribution": "Weather data by Open-Meteo.com.",
            "mode": "live",
            "current": {
                "temperature_c": 28,
                "humidity_percent": 96,
                "rainfall_mm": 1,
                "wind_speed_kmh": 7,
            },
            "forecast": [{"date": "2026-12-18", "rainfall_mm": 15}],
            "message": None,
        },
    )

    response = client.get("/api/weather?district=Ernakulam")

    assert response.status_code == 200
    result = response.json()
    health = next(item for item in result["plant_health"] if item["plot_id"] == plot["id"])
    assert health["status"] == "watch"
    assert any("fungal pressure" in item["message"] for item in result["alerts"])


def test_spray_window_uses_fresh_forecast_values_only():
    now = datetime(2026, 12, 18, 8, tzinfo=timezone.utc)
    forecast = [{
        "date": "2026-12-18",
        "rainfall_mm": 0.0,
        "wind_speed_max_kmh": 8.0,
    }]

    safe = farmer_workspace._spray_window_summary(
        forecast,
        mode="live",
        updated_at=now.isoformat(),
        now=now,
    )
    rainy = farmer_workspace._spray_window_summary(
        [{**forecast[0], "rainfall_mm": 3.5}],
        mode="live",
        updated_at=now.isoformat(),
        now=now,
    )
    missing = farmer_workspace._spray_window_summary(
        [],
        mode="unavailable",
        updated_at=None,
        now=now,
    )
    stale = farmer_workspace._spray_window_summary(
        forecast,
        mode="live",
        updated_at=(now - timedelta(hours=25)).isoformat(),
        now=now,
    )

    assert safe["spray_status"] == "safe"
    assert "Open-Meteo" in safe["spray_note"]
    assert rainy["spray_status"] == "delay"
    assert "rain" in rainy["spray_note"]
    assert missing["spray_status"] == "unavailable"
    assert "check the sky" in missing["spray_note"]
    assert stale["spray_status"] == "unavailable"


def test_workspace_backup_exports_only_plot_records_not_secrets(tmp_path, monkeypatch):
    monkeypatch.setattr(farmer_workspace, "WORKSPACE_DB", tmp_path / "farmer.sqlite3")
    client = TestClient(app)
    with farmer_workspace._connection() as connection:
        connection.execute("DELETE FROM plots")
    plot = client.post(
        "/api/plots",
        json={
            "crop": "Black Pepper",
            "planted_date": "2026-06-01",
            "area": 0.5,
            "area_unit": "acres",
            "row_info": "North row",
        },
    ).json()
    with farmer_workspace._connection() as connection:
        connection.execute(
            "INSERT INTO users (id, name, email, password_hash, role, district, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("user-1", "Farmer", "farmer@example.test", "password-hash-secret", "farmer", "Ernakulam", "2026-01-01"),
        )
        connection.execute(
            "INSERT OR REPLACE INTO app_settings (key, value) VALUES (?, ?)",
            ("local_jwt_secret", "jwt-secret-value"),
        )

    response = client.get("/api/workspace/backup")

    assert response.status_code == 200
    result = response.json()
    assert result["schema_version"] == 1
    assert result["settings"]["scope"] == "plot records only"
    assert [item["id"] for item in result["plots"]] == [plot["id"]]
    assert "owner_user_id" not in result["plots"][0]
    for secret in ("password-hash-secret", "jwt-secret-value", "farmer@example.test"):
        assert secret not in response.text


def test_workspace_restore_is_idempotent_and_rejects_duplicate_or_invalid_plots(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(farmer_workspace, "WORKSPACE_DB", tmp_path / "farmer.sqlite3")
    client = TestClient(app)
    with farmer_workspace._connection() as connection:
        connection.execute("DELETE FROM plots")
    client.post(
        "/api/plots",
        json={
            "crop": "Black Pepper",
            "planted_date": "2026-06-01",
            "area": 0.5,
            "area_unit": "acres",
            "row_info": "North row",
        },
    )
    backup = client.get("/api/workspace/backup").json()
    backup_file = ("agrosense-backup.json", json.dumps(backup).encode(), "application/json")

    first_restore = client.post("/api/workspace/restore", files={"file": backup_file})
    second_restore = client.post("/api/workspace/restore", files={"file": backup_file})

    assert first_restore.status_code == 200
    assert second_restore.status_code == 200
    assert len(client.get("/api/plots").json()) == 1

    duplicate = json.loads(json.dumps(backup))
    duplicate["plots"].append(dict(duplicate["plots"][0]))
    duplicate_file = ("duplicate.json", json.dumps(duplicate).encode(), "application/json")
    invalid = {**backup, "unexpected_secret": "must-not-be-accepted"}
    invalid_file = ("invalid.json", json.dumps(invalid).encode(), "application/json")
    duplicate_response = client.post("/api/workspace/restore", files={"file": duplicate_file})
    invalid_response = client.post("/api/workspace/restore", files={"file": invalid_file})

    assert duplicate_response.status_code == 400
    assert duplicate_response.json()["detail"] == (
        "Backup JSON is invalid or does not match the supported schema."
    )
    assert invalid_response.status_code == 400
    assert invalid_response.json()["detail"] == (
        "Backup JSON is invalid or does not match the supported schema."
    )
    assert len(client.get("/api/plots").json()) == 1

    oversized_file = (
        "oversized.json",
        b" " * (farmer_workspace.MAX_WORKSPACE_BACKUP_BYTES + 1),
        "application/json",
    )
    oversized_response = client.post(
        "/api/workspace/restore",
        files={"file": oversized_file},
    )
    assert oversized_response.status_code == 400
    assert oversized_response.json()["detail"] == "Backup file must be 2 MB or smaller."


def test_uninitialized_legacy_database_returns_service_unavailable(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'empty.sqlite3'}")
    monkeypatch.setattr(database, "SessionLocal", sessionmaker(bind=engine))

    response = TestClient(app).get("/api/v1/districts")

    assert response.status_code == 503
    assert response.json()["detail"] == "The configured database is unavailable or not initialized."
    engine.dispose()


def test_market_rates_are_labelled_when_using_local_reference_data(tmp_path, monkeypatch):
    monkeypatch.setattr(farmer_workspace, "WORKSPACE_DB", tmp_path / "farmer.sqlite3")
    monkeypatch.setattr(
        farmer_workspace,
        "_official_market_rates",
        lambda _district: (_ for _ in ()).throw(RuntimeError("feed unavailable")),
    )

    response = TestClient(app).get("/api/market-rates?district=Idukki")

    assert response.status_code == 200
    result = response.json()
    assert result["rate_label"] == "Illustrative reference rate (not live)"
    assert result["last_updated"] is None
    assert result["source_url"] is None
    assert "not today's verified mandi quotes" in result["notice"]
    assert {record["crop"] for record in result["records"]} == set(farmer_workspace.CROPS)
    assert all(record["trend"] == "unknown" for record in result["records"])
    assert all(round(record["rate_per_kg"] * 100) == record["rate_per_quintal"] for record in result["records"])


def test_expired_local_market_cache_drops_generated_source_date_and_url(tmp_path, monkeypatch):
    monkeypatch.setattr(farmer_workspace, "WORKSPACE_DB", tmp_path / "farmer.sqlite3")
    farmer_workspace.initialize_workspace()
    legacy = farmer_workspace._market_fallback("Idukki")
    legacy["source_url"] = "https://agmarknet.gov.in/"
    legacy["last_updated"] = datetime.now(timezone.utc).isoformat()
    legacy["rate_label"] = "Cached reference rate"
    legacy["records"] = [
        {**record, "last_updated": legacy["last_updated"], "rate_label": "Cached reference rate"}
        for record in legacy["records"]
    ]
    farmer_workspace._write_cache("market-rates:Idukki", legacy, timedelta(seconds=-1))
    monkeypatch.setattr(
        farmer_workspace,
        "_official_market_rates",
        lambda _district: (_ for _ in ()).throw(RuntimeError("feed unavailable")),
    )

    response = TestClient(app).get("/api/market-rates?district=Idukki")

    assert response.status_code == 200
    result = response.json()
    assert result["rate_label"] == "Illustrative reference rate (not live)"
    assert result["last_updated"] is None
    assert result["source_url"] is None
    assert all(record["last_updated"] is None for record in result["records"])


def test_diagnose_explicitly_falls_back_when_local_model_weights_are_missing(monkeypatch):
    settings = farmer_workspace.get_settings()
    monkeypatch.setattr(
        farmer_workspace,
        "get_settings",
        lambda: settings.model_copy(update={"gemini_api_key": None}),
    )
    monkeypatch.setattr(farmer_workspace, "_identify_with_clip", lambda _image: None)
    monkeypatch.setattr(
        farmer_workspace,
        "_predict_with_local_vision",
        lambda _image: (None, "heuristic_signal", "model_weights_unavailable"),
    )
    image = Image.new("RGB", (48, 48), (35, 155, 70))
    for x in range(12, 24):
        for y in range(12, 24):
            image.putpixel((x, y), (155, 125, 62))
    content = BytesIO()
    image.save(content, format="PNG")

    response = TestClient(app).post(
        "/api/diagnose",
        files={"file": ("leaf.png", content.getvalue(), "image/png")},
    )

    assert response.status_code == 200
    result = response.json()
    assert result["analysis_mode"] == "color_fallback"
    assert result["status"] == "fallback"
    assert result["is_uncertain"] is True
    assert result["is_calibrated"] is False
    assert result["biofertilizer_plan"] is None
    assert result["top_predictions"] == []
    assert "colour-pattern fallback" in result["message"].lower()


def test_diagnose_returns_top_two_local_vision_classes_and_temperature_scaled_scores(monkeypatch):
    settings = farmer_workspace.get_settings()
    monkeypatch.setattr(
        farmer_workspace,
        "get_settings",
        lambda: settings.model_copy(update={"gemini_api_key": None}),
    )
    monkeypatch.setattr(
        farmer_workspace,
        "_identify_with_clip",
        lambda _image: farmer_workspace.PlantIdentification("Tomato", "leaf", 0.9, True),
    )
    monkeypatch.setattr(
        farmer_workspace,
        "_predict_with_local_vision",
        lambda _image: (
            [("Tomato with Early Blight", 0.72), ("Healthy Tomato Plant", 0.18), ("Tomato with Late Blight", 0.05)],
            "temperature_scaled_softmax",
            "",
        ),
    )
    image = Image.new("RGB", (48, 48), (35, 155, 70))
    content = BytesIO()
    image.save(content, format="PNG")

    response = TestClient(app).post(
        "/api/diagnose",
        files={"file": ("leaf.png", content.getvalue(), "image/png")},
    )

    assert response.status_code == 200
    result = response.json()
    assert result["analysis_mode"] == "model"
    assert result["status"] == "diseased"
    assert result["is_uncertain"] is False
    assert result["is_calibrated"] is True
    assert result["disease_key"] == "Tomato with Early Blight"
    assert result["plant_name"] == "Tomato"
    assert result["disease_name"] == "Early Blight"
    assert result["health_percentage"] == 18.0
    assert len(result["top_predictions"]) == 3
    assert result["biofertilizer_plan"] is not None


def test_local_vision_inference_applies_temperature_to_real_model_logits(monkeypatch):
    torch = pytest.importorskip("torch")

    class FakeProcessor:
        def __call__(self, images, return_tensors):
            assert images.size == (48, 48)
            assert return_tensors == "pt"
            return {}

    class FakeModel:
        config = SimpleNamespace(id2label={0: "Class A", 1: "Class B", 2: "Class C"})

        def __call__(self, **_inputs):
            return SimpleNamespace(logits=torch.tensor([[4.0, 2.0, 1.0]]))

    monkeypatch.setattr(
        farmer_workspace,
        "_load_plant_vision_runtime",
        lambda: (torch, FakeProcessor(), FakeModel()),
    )
    monkeypatch.setattr(
        farmer_workspace,
        "get_settings",
        lambda: SimpleNamespace(plant_disease_temperature=2.0),
    )

    predictions, method, fallback_reason = farmer_workspace._predict_with_local_vision(
        Image.new("RGB", (48, 48), (35, 155, 70))
    )

    assert fallback_reason == ""
    assert method == "temperature_scaled_softmax"
    assert predictions is not None
    assert [label for label, _ in predictions] == ["Class A", "Class B", "Class C"]
    assert predictions[0][1] == pytest.approx(0.6285, abs=0.001)
    assert predictions[1][1] == pytest.approx(0.2312, abs=0.001)


def _login(client, email, password):
    response = client.post("/api/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200
    return response.json()["access_token"]


def test_local_demo_accounts_and_seeded_farmer_plots(tmp_path, monkeypatch):
    monkeypatch.setattr(farmer_workspace, "WORKSPACE_DB", tmp_path / "farmer.sqlite3")
    with TestClient(app) as client:
        with sqlite3.connect(farmer_workspace.WORKSPACE_DB) as connection:
            assert connection.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 2
            assert connection.execute("SELECT COUNT(*) FROM plots").fetchone()[0] == 3
    client = TestClient(app)
    for email, password, expected_role in (
        ("admin@agrosense.local", "Admin@123", "admin"),
        ("farmer@agrosense.local", "Farmer@123", "farmer"),
    ):
        token = _login(client, email, password)
        current = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert current.status_code == 200
        assert current.json()["role"] == expected_role
    plots = client.get("/api/plots").json()
    assert {plot["crop"] for plot in plots} >= {"Black Pepper", "Banana", "Coconut"}


def test_local_farmer_registration_and_admin_only_crop_management(tmp_path, monkeypatch):
    monkeypatch.setattr(farmer_workspace, "WORKSPACE_DB", tmp_path / "farmer.sqlite3")
    client = TestClient(app)
    farmer_token = _login(client, "farmer@agrosense.local", "Farmer@123")
    admin_token = _login(client, "admin@agrosense.local", "Admin@123")
    assert client.get(
        "/api/admin/users", headers={"Authorization": f"Bearer {admin_token}"}
    ).status_code == 200
    assert client.get(
        "/api/admin/users", headers={"Authorization": f"Bearer {farmer_token}"}
    ).status_code == 403

    registration = client.post(
        "/api/auth/register",
        json={
            "name": "New Farmer",
            "email": "new-farmer@example.test",
            "password": "FarmerPass123",
            "district": "Wayanad",
        },
    )
    assert registration.status_code == 201
    assert registration.json()["user"]["role"] == "farmer"

    payload = {
        "common_name": "Test Yam",
        "category_id": "tuber-crops",
        "scientific_name": "Dioscorea test",
        "temperature_min_celsius": 18,
        "temperature_max_celsius": 30,
        "rainfall_min_mm_year": 900,
        "rainfall_max_mm_year": 1800,
    }
    invalid_ranges = client.post(
        "/api/admin/crops",
        json={**payload, "temperature_min_celsius": 35, "temperature_max_celsius": 20},
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert invalid_ranges.status_code == 422
    assert client.post(
        "/api/admin/crops", json=payload, headers={"Authorization": f"Bearer {farmer_token}"}
    ).status_code == 403
    created = client.post(
        "/api/admin/crops", json=payload, headers={"Authorization": f"Bearer {admin_token}"}
    )
    assert created.status_code == 201
    crop_id = created.json()["id"]
    catalogue = client.get("/api/catalogue/crops?search=Test%20Yam").json()
    assert catalogue["total"] == 1
    assert catalogue["items"][0]["id"] == crop_id

    edited = client.patch(
        f"/api/admin/crops/{crop_id}",
        json={**payload, "common_name": "Test Yam Updated"},
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert edited.status_code == 200
    assert edited.json()["common_name"] == "Test Yam Updated"
    planted = client.post(
        "/api/plots",
        json={
            "crop": "Test Yam Updated",
            "planted_date": "2026-06-01",
            "area": 0.2,
            "area_unit": "acres",
            "row_info": "Admin test plot",
        },
    )
    assert planted.status_code == 201

    rates = client.get("/api/market-rates?district=Ernakulam")
    assert rates.status_code == 200
    assert rates.json()["rate_label"] == "Illustrative reference rate (not live)"

    assert client.delete(
        f"/api/admin/crops/{crop_id}", headers={"Authorization": f"Bearer {admin_token}"}
    ).status_code == 204
    assert client.get("/api/catalogue/crops?search=Test%20Yam").json()["total"] == 0


def test_local_catalogue_seeds_complete_verified_profiles_and_all_districts(tmp_path, monkeypatch):
    monkeypatch.setattr(farmer_workspace, "WORKSPACE_DB", tmp_path / "farmer.sqlite3")
    profile_fields = (
        "soil_type",
        "soil_ph_min",
        "soil_ph_max",
        "planting_season",
        "irrigation_requirements",
        "fertilizer_recommendations",
        "cultivation_practices",
        "plant_spacing_min_cm",
        "plant_spacing_max_cm",
        "growth_duration_min_days",
        "growth_duration_max_days",
        "harvesting_information",
        "common_pests_diseases",
        "expected_yield_min",
        "expected_yield_max",
        "expected_yield_unit",
    )
    client = TestClient(app)
    crop_page = client.get("/api/catalogue/crops?limit=100").json()
    assert crop_page["total"] == 14
    assert {crop["common_name"] for crop in crop_page["items"]} == {
        "Black Pepper", "Banana", "Coconut", "Rubber", "Rice", "Cardamom",
        "Ginger", "Turmeric", "Arecanut", "Cashew", "Coffee", "Tea",
        "Pineapple", "Tapioca",
    }

    for crop in crop_page["items"]:
        assert crop["verification_status"] == "verified"
        profile = client.get(f"/api/catalogue/crops/{crop['id']}/profile").json()
        assert profile["verification_status"] == "verified"
        assert all(profile[field] not in (None, "", []) for field in profile_fields)
        assert profile["sources"][0]["title"] == "KAU Package of Practices (reference profile)"

    district_page = client.get("/api/catalogue/districts?limit=100").json()
    assert district_page["total"] == 14
    for district in district_page["items"]:
        associations = client.get(
            f"/api/catalogue/districts/{district['id']}/crops?limit=100"
        ).json()
        assert associations["total"] > 0
        assert all(item["verification_status"] == "verified" for item in associations["items"])
        assert all(item["suitability_status"] == "under_review" for item in associations["items"])

    completeness = client.get("/api/data-intelligence/catalogue-completeness").json()
    assert completeness["verified_crop_profiles"] == 14
    assert completeness["districts_with_suitability"] == 14
    assert completeness["district_crop_associations_total"] > 0


def test_catalogue_startup_migration_updates_existing_pending_seed_rows(tmp_path, monkeypatch):
    database_path = tmp_path / "existing-farmer.sqlite3"
    monkeypatch.setattr(farmer_workspace, "WORKSPACE_DB", database_path)
    with sqlite3.connect(database_path) as connection:
        connection.execute(
            "CREATE TABLE crop_categories (id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, slug TEXT NOT NULL UNIQUE, display_order INTEGER NOT NULL)"
        )
        connection.execute(
            """
            CREATE TABLE catalogue_crops (
                id TEXT PRIMARY KEY, common_name TEXT NOT NULL UNIQUE, slug TEXT NOT NULL UNIQUE,
                scientific_name TEXT, category_id TEXT NOT NULL,
                temperature_min_celsius REAL, temperature_max_celsius REAL,
                rainfall_min_mm_year REAL, rainfall_max_mm_year REAL,
                verification_status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            INSERT INTO crop_categories (id, name, slug, display_order)
            VALUES ('spices', 'Spices', 'spices', 0)
            """
        )
        connection.execute(
            """
            INSERT INTO catalogue_crops
                (id, common_name, slug, scientific_name, category_id,
                 temperature_min_celsius, temperature_max_celsius,
                 rainfall_min_mm_year, rainfall_max_mm_year, verification_status,
                 created_at, updated_at)
            VALUES ('black-pepper', 'Black Pepper', 'black-pepper', 'Piper nigrum',
                    'spices', 23, 32, 1500, 3000, 'pending', '2025-01-01', '2025-01-01')
            """
        )

    farmer_workspace.initialize_workspace()
    with farmer_workspace._connection() as connection:
        seeded_status = connection.execute(
            "SELECT verification_status FROM catalogue_crops WHERE id = 'black-pepper'"
        ).fetchone()[0]
        profile_count = connection.execute("SELECT COUNT(*) FROM crop_profiles").fetchone()[0]
        profile_updated_at = connection.execute(
            "SELECT updated_at FROM crop_profiles WHERE crop_id = 'black-pepper'"
        ).fetchone()[0]
        association_count = connection.execute(
            "SELECT COUNT(*) FROM district_crop_associations"
        ).fetchone()[0]
    farmer_workspace.initialize_workspace()
    with farmer_workspace._connection() as connection:
        assert seeded_status == "verified"
        assert profile_count == 14
        assert connection.execute("SELECT COUNT(*) FROM crop_profiles").fetchone()[0] == profile_count
        assert connection.execute(
            "SELECT updated_at FROM crop_profiles WHERE crop_id = 'black-pepper'"
        ).fetchone()[0] == profile_updated_at
        assert connection.execute(
            "SELECT COUNT(*) FROM district_crop_associations"
        ).fetchone()[0] == association_count


def test_local_catalogue_and_data_intelligence_counts_are_seeded(tmp_path, monkeypatch):
    monkeypatch.setattr(farmer_workspace, "WORKSPACE_DB", tmp_path / "farmer.sqlite3")
    client = TestClient(app)
    districts = client.get("/api/catalogue/districts?limit=100").json()
    crops = client.get("/api/catalogue/crops?limit=100").json()
    catalogue = client.get("/api/data-intelligence/catalogue-completeness").json()
    assert districts["total"] == 14
    assert {"Black Pepper", "Ginger", "Turmeric", "Arecanut", "Cashew", "Tapioca"} <= {
        crop["common_name"] for crop in crops["items"]
    }
    assert catalogue["districts_total"] == 14
    assert catalogue["crops_total"] == crops["total"]


def test_local_copilot_answers_from_crop_and_district_records(tmp_path, monkeypatch):
    monkeypatch.setattr(farmer_workspace, "WORKSPACE_DB", tmp_path / "farmer.sqlite3")
    client = TestClient(app)

    crop_response = client.post(
        "/api/copilot/ask",
        json={"question": "How to grow Black Pepper?"},
    )
    assert crop_response.status_code == 200
    crop_result = crop_response.json()
    assert "Black Pepper reference" in crop_result["answer"]
    assert "plant during" in crop_result["answer"]
    assert "KAU Package of Practices (SQLite)" in crop_result["sources"]

    district_response = client.post(
        "/api/copilot/ask",
        json={"question": "Best crops for Ernakulam?"},
    )
    assert district_response.status_code == 200
    district_result = district_response.json()
    assert "Banana" in district_result["answer"]
    assert "Kerala district crop associations (SQLite)" in district_result["sources"]


def test_local_ai_endpoints_accept_malayalam_and_keep_english_default(tmp_path, monkeypatch):
    monkeypatch.setattr(farmer_workspace, "WORKSPACE_DB", tmp_path / "farmer.sqlite3")
    monkeypatch.setattr(
        farmer_workspace,
        "get_settings",
        lambda: SimpleNamespace(
            local_demo_mode=False,
            public_demo_mode=False,
            gemini_api_key="test-key",
            gemini_api_enabled=True,
        ),
    )
    generation_languages = []

    def fake_grounded_answer(_query, _citations, _api_key, language="en"):
        generation_languages.append(language)
        return "മലയാള മറുപടി" if language == "ml" else "English grounded answer"

    monkeypatch.setattr(
        farmer_workspace,
        "_generate_research_answer",
        fake_grounded_answer,
    )
    client = TestClient(app)

    research_en = client.post(
        "/api/research/ask",
        json={"query": "Black Pepper spacing support"},
    )
    research_ml = client.post(
        "/api/research/ask",
        json={"query": "Black Pepper spacing support", "language": "ml"},
    )
    copilot_en = client.post(
        "/api/copilot/ask",
        json={"question": "How to grow Black Pepper?"},
    )
    copilot_ml = client.post(
        "/api/copilot/ask",
        json={"question": "How to grow Black Pepper?", "language": "ml"},
    )

    assert all(
        response.status_code == 200
        for response in (research_en, research_ml, copilot_en, copilot_ml)
    )
    assert research_en.json()["answer"] == "English grounded answer"
    assert research_ml.json()["answer"] == "മലയാള മറുപടി"
    assert copilot_en.json()["answer"].startswith("Black Pepper reference")
    assert copilot_ml.json()["answer"] == "മലയാള മറുപടി"
    assert generation_languages == ["en", "ml", "ml"]


def test_local_copilot_uses_weather_and_market_functions(tmp_path, monkeypatch):
    monkeypatch.setattr(farmer_workspace, "WORKSPACE_DB", tmp_path / "farmer.sqlite3")
    monkeypatch.setattr(
        farmer_workspace,
        "_fetch_weather",
        lambda _latitude, _longitude: {
            "provider": "Open-Meteo",
            "source_url": "https://open-meteo.com/",
            "attribution": "Weather data by Open-Meteo.com.",
            "mode": "live",
            "current": {
                "temperature_c": 28,
                "humidity_percent": 96,
                "rainfall_mm": 1,
                "wind_speed_kmh": 7,
            },
            "forecast": [{"date": "2026-06-02", "rainfall_mm": 15}],
            "message": None,
        },
    )
    monkeypatch.setattr(
        farmer_workspace,
        "_official_market_rates",
        lambda district: farmer_workspace._market_fallback(district),
    )
    client = TestClient(app)
    client.post(
        "/api/plots",
        json={
            "crop": "Black Pepper",
            "planted_date": "2026-06-01",
            "area": 0.5,
            "area_unit": "acres",
            "row_info": "North row",
        },
    )

    health = client.post("/api/copilot/ask", json={"question": "Check my plot health"})
    assert health.status_code == 200
    assert "weather-based plot screening" in health.json()["answer"].lower()
    assert "Open-Meteo live weather" in health.json()["sources"]

    market = client.post("/api/copilot/ask", json={"question": "Today's market rates"})
    assert market.status_code == 200
    assert "₹" in market.json()["answer"]
    assert "Local market rates" in market.json()["sources"]


def test_local_research_upload_search_and_delete_document(tmp_path, monkeypatch):
    monkeypatch.setattr(farmer_workspace, "WORKSPACE_DB", tmp_path / "farmer.sqlite3")
    client = TestClient(app)

    upload = client.post(
        "/api/research/docs",
        files={"file": ("pepper-notes.md", b"Black Pepper needs support standards and good drainage.", "text/markdown")},
    )
    assert upload.status_code == 201
    document = upload.json()
    assert document["filename"] == "pepper-notes.md"
    assert document["content_type"] == "text/markdown"
    assert document["page_count"] == 1

    listed = client.get("/api/research/docs").json()
    assert listed["total"] == 1
    assert listed["items"][0]["id"] == document["id"]
    assert client.get("/api/research/docs?search=drainage").json()["total"] == 1

    answer = client.post(
        "/api/research/ask",
        json={"query": "Black Pepper drainage and support"},
    )
    assert answer.status_code == 200
    citations = answer.json()["citations"]
    assert any(item["source"] == "pepper-notes.md" for item in citations)
    assert any("KAU Package of Practices (SQLite)" in item["source"] for item in citations)
    assert any("support standards" in item["excerpt"] for item in citations)

    deleted = client.delete(f"/api/research/docs/{document['id']}")
    assert deleted.status_code == 204
    assert client.get("/api/research/docs").json()["total"] == 0
    assert client.delete(f"/api/research/docs/{document['id']}").status_code == 404


def test_local_research_rejects_unsupported_and_invalid_documents(tmp_path, monkeypatch):
    monkeypatch.setattr(farmer_workspace, "WORKSPACE_DB", tmp_path / "farmer.sqlite3")
    client = TestClient(app)

    unsupported = client.post(
        "/api/research/docs",
        files={"file": ("notes.docx", b"not supported", "application/octet-stream")},
    )
    assert unsupported.status_code == 415
    invalid_text = client.post(
        "/api/research/docs",
        files={"file": ("notes.txt", b"\xff\xfe", "text/plain")},
    )
    assert invalid_text.status_code == 422

    reference_answer = client.post(
        "/api/research/ask",
        json={"query": "Black Pepper planting season"},
    )
    assert reference_answer.status_code == 200
    assert any(
        "KAU Package of Practices (SQLite)" in item["source"]
        for item in reference_answer.json()["citations"]
    )


def test_local_research_filters_unrelated_crops_and_trims_top_three(tmp_path, monkeypatch):
    monkeypatch.setattr(farmer_workspace, "WORKSPACE_DB", tmp_path / "farmer.sqlite3")
    monkeypatch.setattr(
        farmer_workspace,
        "get_settings",
        lambda: SimpleNamespace(
            local_demo_mode=False,
            public_demo_mode=False,
            gemini_api_key=None,
        ),
    )
    client = TestClient(app)
    for filename, text in (
        (
            "pepper-notes.md",
            "Black Pepper irrigation, spacing, support and soil management. " * 20,
        ),
        (
            "coffee-notes.md",
            "Coffee irrigation and spacing need careful crop management. " * 20,
        ),
    ):
        response = client.post(
            "/api/research/docs",
            files={"file": (filename, text.encode(), "text/markdown")},
        )
        assert response.status_code == 201

    response = client.post(
        "/api/research/ask",
        json={"query": "Black Pepper irrigation spacing support"},
    )

    assert response.status_code == 200
    citations = response.json()["citations"]
    assert 0 < len(citations) <= 3
    assert all("coffee" not in item["source"].casefold() for item in citations)
    assert all("coffee" not in item["excerpt"].casefold() for item in citations)
    assert all(len(item["excerpt"]) <= 220 for item in citations)
    assert response.json()["answer"].startswith("Found ")


def test_local_research_uses_concise_gemini_answer_and_falls_back_on_failure(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(farmer_workspace, "WORKSPACE_DB", tmp_path / "farmer.sqlite3")
    monkeypatch.setattr(
        farmer_workspace,
        "get_settings",
        lambda: SimpleNamespace(
            local_demo_mode=False,
            public_demo_mode=False,
            gemini_api_key="test-key",
            gemini_api_enabled=True,
            gemini_timeout_seconds=12.5,
        ),
    )
    calls = {}

    class FakeClient:
        def __init__(self, **kwargs):
            calls["client"] = kwargs
            self.models = SimpleNamespace(generate_content=self.generate_content)

        def generate_content(self, **kwargs):
            calls["request"] = kwargs
            return SimpleNamespace(text="- Black Pepper needs support.\n- Keep soil well drained.")

    fake_types = SimpleNamespace(
        HttpOptions=lambda **kwargs: SimpleNamespace(**kwargs),
        GenerateContentConfig=lambda **kwargs: SimpleNamespace(**kwargs),
    )
    monkeypatch.setitem(
        sys.modules,
        "google",
        SimpleNamespace(genai=SimpleNamespace(Client=FakeClient)),
    )
    monkeypatch.setitem(sys.modules, "google.genai", SimpleNamespace(types=fake_types))
    client = TestClient(app)
    uploaded = client.post(
        "/api/research/docs",
        files={
            "file": (
                "pepper-notes.md",
                b"Black Pepper support method: use a trellis and well-drained soil.",
                "text/markdown",
            )
        },
    )
    assert uploaded.status_code == 201

    response = client.post(
        "/api/research/ask",
        json={"query": "Black Pepper support method"},
    )

    assert response.status_code == 200
    assert response.json()["answer"] == (
        "- Black Pepper needs support.\n- Keep soil well drained."
    )
    assert calls["request"]["model"] == "gemini-3.5-flash-lite"
    prompt = calls["request"]["contents"]
    assert "Black Pepper support method" in prompt
    assert "use a trellis" in prompt
    assert "coffee" not in prompt.casefold()
    assert calls["request"]["config"].system_instruction == (
        farmer_workspace.RESEARCH_GEMINI_INSTRUCTION
    )

    def fail_generate_content(**_kwargs):
        raise RuntimeError("Gemini is unavailable")

    monkeypatch.setattr(
        FakeClient,
        "generate_content",
        lambda self, **kwargs: fail_generate_content(**kwargs),
    )
    fallback = client.post(
        "/api/research/ask",
        json={"query": "Black Pepper support method"},
    )

    assert fallback.status_code == 200
    assert fallback.json()["answer"].startswith("Found ")
    assert fallback.json()["citations"]
