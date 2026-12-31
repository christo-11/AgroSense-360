from pathlib import Path

from app.config import get_settings

ARTIFACT_DIR = Path(__file__).resolve().parents[1] / "models" / "ml"


def _artifact_status(filename: str, detail: str) -> dict[str, str | bool]:
    available = (ARTIFACT_DIR / filename).is_file()
    return {
        "configured": available,
        "status": "configured" if available else "unavailable",
        "detail": detail if available else "The existing local artifact is not available on this installation.",
    }


def integration_status() -> dict[str, dict[str, str | bool]]:
    settings = get_settings()
    sentinel_ready = bool(settings.sentinel_hub_client_id and settings.sentinel_hub_client_secret)
    agmarknet_ready = bool(settings.agmarknet_api_key and settings.agmarknet_reuse_confirmed)
    open_meteo_enabled = settings.open_meteo_noncommercial_enabled
    return {
        "sentinel_2": {
            "configured": False,
            "status": "unavailable",
            "detail": (
                "Credentials are present, but imagery retrieval and processing are not integrated; no satellite results are available."
                if sentinel_ready
                else (
                    "Configure SENTINEL_HUB_CLIENT_ID and SENTINEL_HUB_CLIENT_SECRET for authorized access. "
                    "Imagery processing is not integrated, so no satellite results are available."
                )
            ),
        },
        "soilgrids": {
            "configured": False,
            "status": "unavailable",
            "detail": (
                "SoilGrids requests are not integrated. No soil values are returned; field estimates also "
                "need authorized, georeferenced soil samples for validation."
            ),
        },
        "weather": {
            "configured": open_meteo_enabled,
            "status": "configured" if open_meteo_enabled else "unavailable",
            "detail": (
                (
                    "Open-Meteo current conditions and forecasts are enabled for qualifying non-commercial "
                    "research. Values are model estimates, not ground observations; CC BY 4.0 attribution is required."
                )
                if open_meteo_enabled
                else (
                    "NASA POWER historical estimates are separate. Enable OPEN_METEO_NONCOMMERCIAL_ENABLED=true "
                    "only for qualifying non-commercial research to request current conditions and forecasts."
                )
            ),
        },
        "agmarknet": {
            "configured": agmarknet_ready,
            "status": "configured" if agmarknet_ready else "unavailable",
            "detail": (
                "AGMARKNET daily price retrieval is configured through data.gov.in."
                if agmarknet_ready
                else (
                    (
                        "AGMARKNET_API_KEY is configured. Live price retrieval remains disabled until "
                        "AGMARKNET_REUSE_CONFIRMED=true is set after verifying the resource-specific reuse terms "
                        "and attribution."
                    )
                    if settings.agmarknet_api_key
                    else (
                        "Configure AGMARKNET_API_KEY and set AGMARKNET_REUSE_CONFIRMED=true only after verifying "
                        "the resource-specific reuse terms and attribution."
                    )
                )
            ),
        },
        "gemini_vision": {
            "configured": False,
            "status": "unavailable",
            "detail": (
                "Gemini credentials may be present, but external requests are disabled. Current provider API terms "
                "require API users to be at least 18 and restrict clients intended for or likely to be accessed by "
                "people under 18. Local soil and leaf fallbacks remain available where supported."
            ),
        },
    }


def model_status() -> dict[str, dict[str, str | bool]]:
    return {
        "crop_recommendation": _artifact_status(
            "crop_recommendation.joblib",
            "Local indicative crop ranking uses the supplied N, P, K, pH, temperature, humidity and rainfall values. "
            "Scores are not calibrated probabilities and require field verification.",
        ),
        "soil_classification": _artifact_status(
            "soil_classification.joblib",
            "The local soil-classification artifact is present and expects district, climate, elevation, pH and "
            "organic-carbon inputs. It is not wired to the farmer-facing inference workflow, does not classify "
            "pixels from soil photos, and does not replace a soil test.",
        ),
        "yield_prediction": _artifact_status(
            "yield_prediction.joblib",
            "The local yield artifact is present but not wired to the farmer-facing inference workflow. It needs a "
            "complete crop, season, state, soil, weather and area feature record before an indicative estimate can be calculated.",
        ),
        "market_forecasting": _artifact_status(
            "market_forecasting.joblib",
            "The local time-series artifact is present, ends in 2025 and is not wired to farmer-facing forecasts. "
            "It is retained for research only; live market APIs remain authoritative.",
        ),
        "agricultural_risk": _artifact_status(
            "risk_isolation_forest.joblib",
            "The local anomaly artifact is present but not wired to farmer-facing risk inference. It needs its full "
            "weather, soil and yield input set; an anomaly is not a diagnosis.",
        ),
        "disease_model": {
            "configured": False,
            "status": "unavailable",
            "detail": (
                "No validated crop disease model is deployed. Assessment requires plot-linked crop images or "
                "field observations with expert-confirmed labels and authorized use."
            ),
        },
        "copilot": {
            "configured": True,
            "status": "ready",
            "detail": (
                "Local SQLite retrieval and templated farming guidance are available and cite their reference records. "
                "No external retrieval index or generative language-model provider is configured."
            ),
        },
    }
