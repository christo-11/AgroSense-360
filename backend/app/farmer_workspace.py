"""Local-first farmer features backed by a small SQLite workspace database."""

import asyncio
import hashlib
import io
import json
import logging
import math
import re
import secrets
import sqlite3
import threading
from contextlib import contextmanager
from collections.abc import Generator
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, TypeVar
from urllib.error import URLError
from urllib.parse import quote, quote_plus, urlencode
from urllib.request import Request, urlopen
from uuid import uuid4

import jwt
from fastapi import APIRouter, File, Form, Header, HTTPException, Query, UploadFile
from jwt import InvalidTokenError
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator
from PIL import Image, ImageOps, UnidentifiedImageError
from pypdf import PdfReader
from pypdf.errors import EmptyFileError, PdfReadError

from app.config import get_settings
from app.disease_solutions import (
    DISEASE_SOLUTIONS,
    BioFertilizerPlan,
    LeafScanPrediction,
    LeafScanResponse,
    SprayWindow,
    general_care_plan_for,
    parse_plantvillage_label,
)
from app.security import hash_password, verify_password

router = APIRouter(tags=["farmer workspace"])
logger = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[2]
WORKSPACE_DB = ROOT / ".agrosense" / "farmer_workspace.sqlite3"
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
MAX_DIAGNOSIS_BYTES = 6 * 1024 * 1024
MAX_IMAGE_PIXELS = 20_000_000
MAX_RESEARCH_DOCUMENT_BYTES = 10 * 1024 * 1024
MAX_RESEARCH_TEXT_CHARS = 2_000_000
MAX_WORKSPACE_BACKUP_BYTES = 2 * 1024 * 1024
MAX_SOIL_ANALYSIS_BYTES = 10 * 1024 * 1024
PLANT_DISEASE_MODEL_ID = "linkanjarad/mobilenet_v2_1.0_224-plant-disease-identification"
_plant_vision_lock = threading.Lock()
_plant_vision_runtime: tuple[Any, Any, Any] | None = None
_plant_vision_load_attempted = False
_plant_vision_fallback_reason = "model_weights_unavailable"
_clip_lock = threading.Lock()
_clip_runtime: tuple[Any, Any, Any] | None = None
_clip_load_attempted = False
_clip_fallback_reason = "clip_model_unavailable"
CLIP_IDENTIFICATION_THRESHOLD = 0.45
CLIP_UNSUPPORTED_CROP_THRESHOLD = 0.35
CLIP_CROP_PROMPTS = (
    ("Mango", "a photo of a mango fruit or mango leaf"),
    ("Orange", "a close-up photo of an orange tree leaf, possibly with citrus disease spots, or an orange fruit"),
    ("Pineapple", "a photo of a pineapple fruit or plant"),
    ("Grape", "a close-up photo of a grapevine leaf, possibly with brown spots, or a bunch of grapes"),
    ("Blueberry", "a photo of blueberries or blueberry leaf"),
    ("Strawberry", "a photo of a strawberry fruit or strawberry leaf"),
    ("Apple", "a close-up photo of an apple tree leaf, possibly with brown spots, or an apple fruit"),
    ("Tomato", "a close-up photo of a tomato plant leaf, possibly with brown disease spots, or a tomato fruit"),
    ("Potato", "a close-up photo of a potato plant leaf, possibly with brown blight spots, or a potato"),
    ("Bell Pepper", "a photo of a bell pepper plant or leaf"),
    ("Corn", "a photo of corn or maize"),
    ("Banana", "a photo of a banana plant or fruit"),
    ("Coconut", "a photo of a coconut palm"),
    ("Black Pepper", "a photo of a black pepper plant"),
    ("Cardamom", "a photo of a cardamom plant"),
    ("Rice", "a photo of a rice plant"),
    ("Cherry", "a photo of a cherry fruit or leaf"),
    ("Peach", "a photo of a peach fruit or leaf"),
    ("Soybean", "a photo of a soybean leaf"),
    ("Squash", "a photo of a squash plant"),
    ("Raspberry", "a photo of a raspberry"),
    (None, "not a plant, fruit, or leaf"),
)
PlantPart = Literal["leaf", "fruit", "stem", "whole_plant", "unknown"]
_PromptLabel = TypeVar("_PromptLabel")
CLIP_PART_PROMPTS: tuple[tuple[PlantPart, str], ...] = (
    ("leaf", "a close-up photo of a leaf"),
    ("fruit", "a photo of a fruit"),
    ("stem", "a photo of a plant stem"),
    ("whole_plant", "a photo of a whole plant"),
    ("unknown", "a photo that does not clearly show a plant part"),
)
PLANTVILLAGE_CROPS = frozenset({
    "apple",
    "blueberry",
    "cherry",
    "corn",
    "grape",
    "orange",
    "peach",
    "bell pepper",
    "potato",
    "raspberry",
    "soybean",
    "squash",
    "strawberry",
    "tomato",
})
SoilType = Literal[
    "coastal_sandy",
    "laterite",
    "alluvial",
    "loamy",
    "wetland_clay",
    "unknown",
]


@dataclass(frozen=True)
class PlantIdentification:
    plant_name: str | None
    plant_part: PlantPart
    confidence: float
    is_plant: bool


class GeminiLeafAnalysis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_plant_or_produce: bool
    plant_name: str | None
    plant_part: PlantPart
    status: Literal["healthy", "diseased", "uncertain"]
    disease_name: str = Field(min_length=1, max_length=100)
    confidence: float = Field(ge=0.0, le=100.0)
    health_percentage: float | None = Field(..., ge=0.0, le=100.0)
    visible_symptoms: str = Field(min_length=1, max_length=250)
    biofertilizer_plan: BioFertilizerPlan | None = None

    @model_validator(mode="after")
    def require_confident_health_percentage(self) -> "GeminiLeafAnalysis":
        if (
            self.is_plant_or_produce
            and self.status in {"healthy", "diseased"}
            and self.health_percentage is None
        ):
            raise ValueError("Confident plant analyses require a health percentage.")
        return self


SOIL_ANALYSIS_SYSTEM_INSTRUCTION = (
    "You are a careful soil-record extraction assistant. Return only the requested JSON fields. "
    "Classify soil from a bare soil photo only as a tentative visual texture/color estimate; never infer "
    "or invent soil pH, nitrogen, phosphorus, potassium, or organic-carbon measurements from a photo. "
    "For input_kind soil_photo, set soil_ph, nitrogen_note, phosphorus_note, potassium_note, and "
    "organic_carbon_note to null. For a Soil Health Card, extract numeric or nutrient values only when "
    "they are legible and explicitly printed; otherwise use null. Do not estimate unreadable numbers. "
    "If the image is blurry, unrelated, or cannot be identified as a soil photo or Soil Health Card, "
    "return input_kind unclear, soil_type unknown, soil_ph null, and all nutrient notes null. "
    "Use the soil_type values coastal_sandy, laterite, alluvial, loamy, wetland_clay, or unknown. "
    "Keep confidence_note to one short honest sentence distinguishing printed card values from visual "
    "soil-type estimates. Set requires_review true. This is not a laboratory analysis; advise confirmation "
    "with a local Krishi Bhavan soil test."
)


class SoilAnalysisResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    input_kind: Literal["soil_health_card", "soil_photo", "unclear"]
    soil_type: SoilType
    soil_ph: float | None = Field(default=None, ge=3.0, le=9.5)
    nitrogen_note: str | None = Field(default=None, max_length=250)
    phosphorus_note: str | None = Field(default=None, max_length=250)
    potassium_note: str | None = Field(default=None, max_length=250)
    organic_carbon_note: str | None = Field(default=None, max_length=250)
    confidence_note: str = Field(min_length=1, max_length=300)
    requires_review: bool = True
    analysis_mode: Literal["gemini_vision", "unavailable"] = "gemini_vision"


GEMINI_SYSTEM_INSTRUCTION = (
    "You are a conservative agricultural visual-screening assistant. Inspect only the visible photo. "
    "For every recognizable real plant, leaf, or fruit, always return its exact common crop/plant name "
    "(for example Mango, Black Pepper, Tomato, Apple, Banana, or Coconut), plant_part, status, disease_name, "
    "health_percentage, visible_symptoms, and biofertilizer_plan. status must be exactly healthy when no visible "
    "disease or damage is present, and exactly diseased when spots, blight, yellowing, mildew, rot, or pests are "
    "visible. For healthy results, disease_name must be Healthy and health_percentage should be 85-100. For "
    "diseased results, give the exact likely visible disease/issue name and a health_percentage below 85, scaled "
    "to visible severity. Every diseased result MUST include a complete biofertilizer_plan; never omit it or set "
    "it to null. Healthy results should include an optional preventive organic plan. visible_symptoms must be one "
    "concise factual sentence describing visible features only, not inferred causes. For each plan, provide 3-4 "
    "short, numbered farmer-friendly application steps with integer step numbers, using timing values morning, "
    "evening, morning_or_evening, or as_needed, and a practical exact dosage. Every agronomic_note must say the "
    "result is preliminary visual screening, not a lab diagnosis; do not mix live bio-agents with chemical "
    "fungicides; and verify with a local Krishi Bhavan agricultural officer before large-scale application. "
    "If the photo is blurry, ambiguous, or does not show a plant, fruit, or leaf, use status uncertain, "
    "is_plant_or_produce false, plant_name null, health_percentage null, and biofertilizer_plan null. "
    "Do not give a treatment plan when status is uncertain or the image is not a plant or produce."
)


CROPS = ("Black Pepper", "Banana", "Coconut", "Rubber", "Rice", "Cardamom")
KERALA_DISTRICTS = (
    "Alappuzha", "Ernakulam", "Idukki", "Kannur", "Kasaragod", "Kollam",
    "Kottayam", "Kozhikode", "Malappuram", "Palakkad", "Pathanamthitta",
    "Thiruvananthapuram", "Thrissur", "Wayanad",
)
DISTRICTS: dict[str, tuple[float, float]] = {
    "Ernakulam": (9.9312, 76.2673),
    "Kochi": (9.9312, 76.2673),
    "Idukki": (9.8494, 76.9720),
    "Wayanad": (11.6854, 76.1320),
    "Thrissur": (10.5276, 76.2144),
    "Kottayam": (9.5916, 76.5222),
}
CROP_REFERENCE_RATES: dict[str, float] = {
    "Black Pepper": 68000,
    "Banana": 3200,
    "Coconut": 2800,
    "Rubber": 18500,
    "Rice": 3200,
    "Cardamom": 145000,
}
DISTRICT_MARKETS: dict[str, tuple[str, str]] = {
    "Ernakulam": ("Mattancherry Market", "Aluva Market"),
    "Idukki": ("Nedumkandam Market", "Thodupuzha Market"),
    "Wayanad": ("Sulthan Bathery Market", "Kalpetta Market"),
    "Thrissur": ("Thrissur Market", "Chalakudy Market"),
    "Kottayam": ("Kottayam Market", "Pala Market"),
}
Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS


class PlotCreate(BaseModel):
    crop: str = Field(min_length=1, max_length=80)
    planted_date: date
    area: float = Field(gt=0, le=100_000)
    area_unit: Literal["acres", "hectares"] = "acres"
    row_info: str = Field(min_length=1, max_length=120)
    district: str | None = Field(default=None, max_length=60)
    block_name: str | None = Field(default=None, max_length=100)
    panchayath: str | None = Field(default=None, max_length=100)
    soil_type: SoilType | None = None
    soil_ph: float | None = Field(default=None, ge=3.0, le=9.5)
    soil_notes: str | None = Field(default=None, max_length=2000)

    @field_validator("district", "block_name", "panchayath")
    @classmethod
    def normalize_plot_location(cls, value: str | None) -> str | None:
        normalized = value.strip() if value else None
        return normalized or None


class WorkspaceBackupPlot(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(min_length=1, max_length=80)
    crop: str = Field(min_length=1, max_length=80)
    planted_date: date
    area: float = Field(gt=0, le=100_000)
    area_unit: Literal["acres", "hectares"]
    row_info: str = Field(min_length=1, max_length=120)
    grid_slot: int = Field(ge=0, le=15)
    created_at: datetime
    district: str | None = Field(default=None, max_length=60)
    block_name: str | None = Field(default=None, max_length=100)
    panchayath: str | None = Field(default=None, max_length=100)
    soil_type: SoilType | None = None
    soil_ph: float | None = Field(default=None, ge=3.0, le=9.5)
    soil_notes: str | None = Field(default=None, max_length=2000)


class WorkspaceBackupSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    storage: Literal["local SQLite"]
    scope: Literal["plot records only"]


class WorkspaceBackup(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Literal[1]
    exported_at: datetime
    settings: WorkspaceBackupSettings
    plots: list[WorkspaceBackupPlot] = Field(max_length=16)

    @model_validator(mode="after")
    def require_unique_plot_ids_and_slots(self) -> "WorkspaceBackup":
        ids = [plot.id for plot in self.plots]
        slots = [plot.grid_slot for plot in self.plots]
        if len(ids) != len(set(ids)) or len(slots) != len(set(slots)):
            raise ValueError("Plot IDs and field slots must be unique.")
        return self


class SoilRecommendationRequest(BaseModel):
    district: str = Field(min_length=1, max_length=60)
    block_name: str | None = Field(default=None, max_length=100)
    panchayath: str | None = Field(default=None, max_length=100)
    soil_type: SoilType | None = None
    soil_ph: float | None = Field(default=None, ge=3.0, le=9.5)
    nitrogen: float | None = Field(default=None, ge=0.0, le=300.0)
    phosphorus: float | None = Field(default=None, ge=0.0, le=300.0)
    potassium: float | None = Field(default=None, ge=0.0, le=300.0)
    temperature_c: float | None = Field(default=None, ge=-20.0, le=60.0)
    humidity_percent: float | None = Field(default=None, ge=0.0, le=100.0)
    rainfall_mm: float | None = Field(default=None, ge=0.0, le=1000.0)
    language: Literal["en", "ml"] = "en"

    @field_validator("district")
    @classmethod
    def normalize_recommendation_district(cls, value: str) -> str:
        normalized = value.strip() if value else None
        if not normalized:
            raise ValueError("Choose a Kerala district.")
        return normalized

    @field_validator("block_name", "panchayath")
    @classmethod
    def normalize_recommendation_area(cls, value: str | None) -> str | None:
        normalized = value.strip() if value else None
        return normalized or None


class CropMatch(BaseModel):
    crop: str
    fit_level: Literal["best_fit", "moderate", "needs_amendment"]
    reason: str


class SoilRecommendationResponse(BaseModel):
    recommended_crops: list[str]
    recommendation_note: str
    crop_matches: list[CropMatch]
    model_name: str
    confidence: float | None = None
    uncertainty: Literal["low", "moderate", "high"]
    evidence_sources: list[str]


class LocalUserRegister(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=10, max_length=128)
    district: str = Field(min_length=1, max_length=60)

    @field_validator("name", "district")
    @classmethod
    def validate_required_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("This field cannot be blank.")
        return normalized

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        return _validated_local_email(value)


class LocalLogin(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        return _validated_local_email(value)


class LocalCopilotQuestion(BaseModel):
    question: str = Field(min_length=2, max_length=1000)
    district: str | None = Field(default=None, max_length=60)
    language: Literal["en", "ml"] = "en"

    @field_validator("question")
    @classmethod
    def validate_question(cls, value: str) -> str:
        normalized = value.strip()
        if len(normalized) < 2:
            raise ValueError("Enter a question with at least two characters.")
        return normalized


class LocalResearchQuestion(BaseModel):
    query: str = Field(min_length=2, max_length=1000)
    limit: int = Field(default=5, ge=1, le=10)
    language: Literal["en", "ml"] = "en"

    @field_validator("query")
    @classmethod
    def validate_query(cls, value: str) -> str:
        normalized = value.strip()
        if len(normalized) < 2:
            raise ValueError("Enter a search question with at least two characters.")
        return normalized


def _validated_local_email(value: str) -> str:
    normalized = value.strip().casefold()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", normalized):
        raise ValueError("Enter a valid email address.")
    return normalized


class LocalCropWrite(BaseModel):
    common_name: str = Field(min_length=1, max_length=100)
    category_id: str = Field(min_length=1, max_length=80)
    scientific_name: str | None = Field(default=None, max_length=120)
    temperature_min_celsius: float | None = Field(default=None, ge=-10, le=60)
    temperature_max_celsius: float | None = Field(default=None, ge=-10, le=60)
    rainfall_min_mm_year: float | None = Field(default=None, ge=0, le=20_000)
    rainfall_max_mm_year: float | None = Field(default=None, ge=0, le=20_000)

    @field_validator("common_name")
    @classmethod
    def validate_common_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Crop name cannot be blank.")
        return normalized


class LocalCropUpdate(BaseModel):
    common_name: str | None = Field(default=None, min_length=1, max_length=100)
    category_id: str | None = Field(default=None, min_length=1, max_length=80)
    scientific_name: str | None = Field(default=None, max_length=120)
    temperature_min_celsius: float | None = Field(default=None, ge=-10, le=60)
    temperature_max_celsius: float | None = Field(default=None, ge=-10, le=60)
    rainfall_min_mm_year: float | None = Field(default=None, ge=0, le=20_000)
    rainfall_max_mm_year: float | None = Field(default=None, ge=0, le=20_000)

    @field_validator("common_name")
    @classmethod
    def validate_common_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("Crop name cannot be blank.")
        return normalized


LOCAL_CROP_SEED = (
    ("Black Pepper", "Spices", "Piper nigrum", 23, 32, 1500, 3000),
    ("Banana", "Fruit crops", "Musa spp.", 20, 34, 1000, 2500),
    ("Coconut", "Plantation crops", "Cocos nucifera", 22, 34, 1000, 3000),
    ("Rubber", "Plantation crops", "Hevea brasiliensis", 22, 32, 1800, 3000),
    ("Rice", "Cereal crops", "Oryza sativa", 20, 35, 1000, 2500),
    ("Cardamom", "Spices", "Elettaria cardamomum", 15, 28, 1500, 4000),
    ("Ginger", "Spices", "Zingiber officinale", 20, 32, 1500, 3000),
    ("Turmeric", "Spices", "Curcuma longa", 20, 30, 1000, 2000),
    ("Arecanut", "Plantation crops", "Areca catechu", 20, 35, 1500, 3000),
    ("Cashew", "Plantation crops", "Anacardium occidentale", 20, 35, 800, 2000),
    ("Tapioca", "Tuber crops", "Manihot esculenta", 20, 32, 500, 1500),
    ("Coffee", "Plantation crops", "Coffea spp.", 15, 28, 1500, 2500),
    ("Tea", "Plantation crops", "Camellia sinensis", 13, 30, 1500, 3000),
    ("Pineapple", "Fruit crops", "Ananas comosus", 20, 32, 1000, 2000),
)

LOCAL_CROP_REFERENCE_SOURCE = {
    "title": "KAU Package of Practices (reference profile)",
    "publisher": "Kerala Agricultural University",
    "url": "https://kau.in/",
    "license": None,
    "accessed_on": None,
    "notes": (
        "Indicative Kerala reference profile. Confirm cultivar-specific rates, soil-test results, "
        "and district recommendations with Kerala Agricultural University or the local Krishi Bhavan."
    ),
}

LOCAL_CROP_PROFILES: dict[str, dict[str, Any]] = {
    "Black Pepper": {
        "soil_type": "Well-drained lateritic loam or humus-rich forest loam",
        "soil_ph_min": 5.5, "soil_ph_max": 6.5,
        "planting_season": "May-June, with the onset of southwest monsoon",
        "irrigation_requirements": "Irrigate during prolonged dry spells; avoid waterlogging around vines.",
        "fertilizer_recommendations": "Apply organic manure and split NPK doses according to vine age and soil-test recommendations.",
        "cultivation_practices": "Train vines on living standards or supports; mulch basins and maintain drainage.",
        "plant_spacing_min_cm": 250, "plant_spacing_max_cm": 300,
        "growth_duration_min_days": 730, "growth_duration_max_days": 1095,
        "harvesting_information": "Harvest mature spikes when berries begin to turn yellow; dry cleaned berries for black pepper.",
        "common_pests_diseases": ["quick wilt (Phytophthora foot rot)", "pollu beetle", "scale insects"],
        "expected_yield_min": 0.5, "expected_yield_max": 1.5, "expected_yield_unit": "tonnes dry pepper/ha/year",
    },
    "Banana": {
        "soil_type": "Deep, fertile, well-drained loam or alluvial soil",
        "soil_ph_min": 6.0, "soil_ph_max": 7.5,
        "planting_season": "April-May or September-October, adjusted to local rainfall",
        "irrigation_requirements": "Keep root zones evenly moist; irrigate during dry weather and provide drainage in monsoon.",
        "fertilizer_recommendations": "Use well-decomposed organic manure and split NPK applications based on cultivar and soil test.",
        "cultivation_practices": "Use healthy sword suckers or quality planting material; desucker, mulch and support bunch-bearing plants.",
        "plant_spacing_min_cm": 180, "plant_spacing_max_cm": 240,
        "growth_duration_min_days": 270, "growth_duration_max_days": 450,
        "harvesting_information": "Harvest mature green bunches when fingers are full and angularity has reduced; timing varies by cultivar.",
        "common_pests_diseases": ["pseudostem weevil", "rhizome weevil", "sigatoka leaf spot", "bunchy top virus"],
        "expected_yield_min": 20, "expected_yield_max": 40, "expected_yield_unit": "tonnes fruit/ha/crop",
    },
    "Coconut": {
        "soil_type": "Deep, well-drained sandy loam, lateritic loam or coastal alluvium",
        "soil_ph_min": 5.0, "soil_ph_max": 8.0,
        "planting_season": "May-June or September-October where irrigation is available",
        "irrigation_requirements": "Provide basin irrigation during dry months; maintain drainage during heavy monsoon rain.",
        "fertilizer_recommendations": "Apply organic matter and split palm nutrition according to palm age and soil-test advice.",
        "cultivation_practices": "Plant quality seedlings in prepared pits; mulch basins and keep a weed-free palm circle.",
        "plant_spacing_min_cm": 750, "plant_spacing_max_cm": 900,
        "growth_duration_min_days": 2190, "growth_duration_max_days": 2920,
        "harvesting_information": "Harvest mature nuts at cultivar-appropriate intervals, commonly every 45-60 days.",
        "common_pests_diseases": ["rhinoceros beetle", "red palm weevil", "eriophyid mite", "bud rot"],
        "expected_yield_min": 7000, "expected_yield_max": 12000, "expected_yield_unit": "nuts/ha/year",
    },
    "Rubber": {
        "soil_type": "Deep, well-drained lateritic or red loam with good subsoil",
        "soil_ph_min": 4.5, "soil_ph_max": 6.5,
        "planting_season": "June-July at the onset of reliable monsoon rainfall",
        "irrigation_requirements": "Young plants may need watering in prolonged dry spells; established plantations are mainly rain-fed.",
        "fertilizer_recommendations": "Apply manure and split fertilizer by tree age, clone and soil-test recommendations.",
        "cultivation_practices": "Use approved budded planting material; control weeds, protect young trees and follow safe tapping panels.",
        "plant_spacing_min_cm": 600, "plant_spacing_max_cm": 750,
        "growth_duration_min_days": 2190, "growth_duration_max_days": 2555,
        "harvesting_information": "Begin tapping only after trees reach recommended girth; collect latex with clean, correctly angled cuts.",
        "common_pests_diseases": ["abnormal leaf fall", "powdery mildew", "pink disease", "root diseases"],
        "expected_yield_min": 500, "expected_yield_max": 1500, "expected_yield_unit": "kg dry rubber/ha/year",
    },
    "Rice": {
        "soil_type": "Water-retentive clay loam or alluvial paddy soil",
        "soil_ph_min": 4.5, "soil_ph_max": 6.5,
        "planting_season": "Virippu (April-May), Mundakan (September-October), or Puncha (December-January)",
        "irrigation_requirements": "Maintain shallow water when needed and provide controlled drainage; adapt to rainfall and crop stage.",
        "fertilizer_recommendations": "Use soil-test-based basal and split nutrients; integrate farmyard manure or green manure where available.",
        "cultivation_practices": "Use locally recommended varieties and healthy seedlings; level fields and practice integrated weed and pest management.",
        "plant_spacing_min_cm": 15, "plant_spacing_max_cm": 25,
        "growth_duration_min_days": 90, "growth_duration_max_days": 150,
        "harvesting_information": "Harvest when most grains are mature and straw has begun to yellow; dry grain promptly.",
        "common_pests_diseases": ["rice stem borer", "brown planthopper", "blast", "sheath blight"],
        "expected_yield_min": 2.5, "expected_yield_max": 5.0, "expected_yield_unit": "tonnes paddy/ha/crop",
    },
    "Cardamom": {
        "soil_type": "Deep, well-drained, humus-rich forest loam under partial shade",
        "soil_ph_min": 5.0, "soil_ph_max": 6.5,
        "planting_season": "June-August during the southwest monsoon",
        "irrigation_requirements": "Maintain soil moisture in dry months with suitable irrigation and mulch; avoid standing water.",
        "fertilizer_recommendations": "Use organic mulch and split nutrient applications guided by soil tests and local package recommendations.",
        "cultivation_practices": "Maintain regulated shade, weed control and drainage; replant gaps with healthy clonal or seedling material.",
        "plant_spacing_min_cm": 180, "plant_spacing_max_cm": 300,
        "growth_duration_min_days": 540, "growth_duration_max_days": 730,
        "harvesting_information": "Pick capsules at full size but before they split; harvest repeatedly as capsules mature.",
        "common_pests_diseases": ["cardamom thrips", "shoot borer", "capsule rot", "katte virus"],
        "expected_yield_min": 0.2, "expected_yield_max": 0.6, "expected_yield_unit": "tonnes dry capsules/ha/year",
    },
    "Ginger": {
        "soil_type": "Loose, friable, well-drained sandy loam rich in organic matter",
        "soil_ph_min": 5.5, "soil_ph_max": 6.5,
        "planting_season": "April-May with pre-monsoon showers or under assured irrigation",
        "irrigation_requirements": "Irrigate at planting and during dry spells; stop irrigation before harvest and prevent waterlogging.",
        "fertilizer_recommendations": "Apply compost or well-rotted manure and split nutrients following soil-test-based local guidance.",
        "cultivation_practices": "Plant healthy seed rhizomes on raised beds; mulch after planting and earth up as needed.",
        "plant_spacing_min_cm": 15, "plant_spacing_max_cm": 25,
        "growth_duration_min_days": 210, "growth_duration_max_days": 270,
        "harvesting_information": "Harvest green ginger earlier or mature rhizomes after foliage yellows and dries.",
        "common_pests_diseases": ["rhizome rot", "bacterial wilt", "shoot borer", "leaf spot"],
        "expected_yield_min": 15, "expected_yield_max": 25, "expected_yield_unit": "tonnes fresh rhizomes/ha/crop",
    },
    "Turmeric": {
        "soil_type": "Well-drained sandy loam or clay loam with high organic matter",
        "soil_ph_min": 5.0, "soil_ph_max": 7.5,
        "planting_season": "April-May with pre-monsoon showers or under irrigation",
        "irrigation_requirements": "Water after planting and as required during dry spells; avoid waterlogging.",
        "fertilizer_recommendations": "Incorporate organic manure and use split nutrient doses according to soil-test and local guidance.",
        "cultivation_practices": "Plant healthy rhizomes on prepared beds; mulch, weed and earth up during active growth.",
        "plant_spacing_min_cm": 20, "plant_spacing_max_cm": 30,
        "growth_duration_min_days": 210, "growth_duration_max_days": 300,
        "harvesting_information": "Harvest when leaves and pseudostems yellow and dry; cure rhizomes using locally recommended methods.",
        "common_pests_diseases": ["rhizome rot", "shoot borer", "leaf blotch", "leaf spot"],
        "expected_yield_min": 20, "expected_yield_max": 35, "expected_yield_unit": "tonnes fresh rhizomes/ha/crop",
    },
    "Arecanut": {
        "soil_type": "Deep, well-drained lateritic or alluvial loam with good moisture retention",
        "soil_ph_min": 5.5, "soil_ph_max": 7.0,
        "planting_season": "May-June or September-October, avoiding waterlogged periods",
        "irrigation_requirements": "Irrigate young and bearing palms during dry months; mulch basins and ensure drainage.",
        "fertilizer_recommendations": "Apply organic manure and split palm nutrients by age and soil-test recommendations.",
        "cultivation_practices": "Use healthy seedlings, maintain shade for young palms and keep basins mulched and weed-free.",
        "plant_spacing_min_cm": 240, "plant_spacing_max_cm": 300,
        "growth_duration_min_days": 2190, "growth_duration_max_days": 2920,
        "harvesting_information": "Harvest mature bunches when nuts reach the locally preferred maturity and process promptly.",
        "common_pests_diseases": ["yellow leaf disease", "fruit rot", "spindle bug", "mite"],
        "expected_yield_min": 1.0, "expected_yield_max": 2.0, "expected_yield_unit": "tonnes dry nuts/ha/year",
    },
    "Cashew": {
        "soil_type": "Well-drained lateritic, sandy loam or red loam; avoid waterlogged soils",
        "soil_ph_min": 5.0, "soil_ph_max": 7.0,
        "planting_season": "June-July with monsoon onset",
        "irrigation_requirements": "Water young grafts during establishment and dry months; mature trees are largely rain-fed.",
        "fertilizer_recommendations": "Apply organic manure and split nutrients based on tree age, soil test and local recommendations.",
        "cultivation_practices": "Use recommended grafts; maintain basin mulch, formative pruning and clean orchard floors.",
        "plant_spacing_min_cm": 700, "plant_spacing_max_cm": 1000,
        "growth_duration_min_days": 1095, "growth_duration_max_days": 1825,
        "harvesting_information": "Collect fallen ripe nuts regularly, separate nuts from apples and dry nuts before storage.",
        "common_pests_diseases": ["tea mosquito bug", "stem and root borer", "anthracnose", "dieback"],
        "expected_yield_min": 0.5, "expected_yield_max": 1.5, "expected_yield_unit": "tonnes raw nuts/ha/year",
    },
    "Coffee": {
        "soil_type": "Deep, well-drained, acidic forest loam rich in organic matter under regulated shade",
        "soil_ph_min": 5.0, "soil_ph_max": 6.5,
        "planting_season": "June-July during monsoon; establish shade and drainage beforehand",
        "irrigation_requirements": "Supplement rainfall during prolonged dry periods and protect flowering-stage moisture.",
        "fertilizer_recommendations": "Use organic mulch and split nutrients by Arabica/Robusta type, age and soil-test advice.",
        "cultivation_practices": "Maintain suitable shade, contour soil conservation, pruning and sanitation; select Arabica or Robusta for site elevation.",
        "plant_spacing_min_cm": 240, "plant_spacing_max_cm": 300,
        "growth_duration_min_days": 1095, "growth_duration_max_days": 1825,
        "harvesting_information": "Harvest ripe cherries selectively or in rounds; process promptly using the chosen wet or dry method.",
        "common_pests_diseases": ["white stem borer", "coffee berry borer", "leaf rust", "black rot"],
        "expected_yield_min": 0.5, "expected_yield_max": 1.5, "expected_yield_unit": "tonnes clean coffee/ha/year",
    },
    "Tea": {
        "soil_type": "Deep, acidic, well-drained loam rich in organic matter on suitable hill slopes",
        "soil_ph_min": 4.0, "soil_ph_max": 5.5,
        "planting_season": "June-September with reliable monsoon moisture",
        "irrigation_requirements": "Maintain moisture for young bushes in dry periods; ensure rapid drainage in heavy rain.",
        "fertilizer_recommendations": "Base split nutrient applications on leaf/soil testing, bush age and local tea advisory.",
        "cultivation_practices": "Establish contour drains and shade where suitable; prune and pluck to maintain a productive table.",
        "plant_spacing_min_cm": 100, "plant_spacing_max_cm": 150,
        "growth_duration_min_days": 1095, "growth_duration_max_days": 1460,
        "harvesting_information": "Begin plucking after establishment; harvest the locally specified tender shoot standard at regular intervals.",
        "common_pests_diseases": ["tea mosquito bug", "red spider mite", "blister blight", "grey blight"],
        "expected_yield_min": 1.5, "expected_yield_max": 3.0, "expected_yield_unit": "tonnes made tea/ha/year",
    },
    "Pineapple": {
        "soil_type": "Well-drained acidic sandy loam or lateritic soil rich in organic matter",
        "soil_ph_min": 4.5, "soil_ph_max": 6.5,
        "planting_season": "April-June or September-October with moisture and good drainage",
        "irrigation_requirements": "Supplement rainfall during dry spells, especially during establishment and fruit development.",
        "fertilizer_recommendations": "Apply organic matter and split nutrients based on soil tests and locally recommended planting density.",
        "cultivation_practices": "Use healthy slips or suckers; maintain mulch and weed control, and avoid waterlogged beds.",
        "plant_spacing_min_cm": 30, "plant_spacing_max_cm": 60,
        "growth_duration_min_days": 450, "growth_duration_max_days": 600,
        "harvesting_information": "Harvest mature fruit at the required market stage; fruit colour and aroma vary by cultivar and distance to market.",
        "common_pests_diseases": ["mealybug wilt", "heart rot", "scale insects", "nematodes"],
        "expected_yield_min": 40, "expected_yield_max": 60, "expected_yield_unit": "tonnes fruit/ha/crop",
    },
    "Tapioca": {
        "soil_type": "Well-drained lateritic or sandy loam; avoid prolonged waterlogging",
        "soil_ph_min": 5.0, "soil_ph_max": 7.0,
        "planting_season": "April-May or September-October, aligned with local rainfall",
        "irrigation_requirements": "Water during establishment and prolonged dry spells; maintain drainage in monsoon.",
        "fertilizer_recommendations": "Incorporate organic manure and apply nutrients based on soil tests and local package guidance.",
        "cultivation_practices": "Plant healthy stem cuttings on ridges or mounds; weed and earth up during early growth.",
        "plant_spacing_min_cm": 750, "plant_spacing_max_cm": 1000,
        "growth_duration_min_days": 240, "growth_duration_max_days": 360,
        "harvesting_information": "Harvest roots when mature for the intended use; avoid delaying harvest beyond the cultivar's suitable period.",
        "common_pests_diseases": ["cassava mosaic disease", "cassava mealybug", "mites", "tuber rot"],
        "expected_yield_min": 20, "expected_yield_max": 35, "expected_yield_unit": "tonnes roots/ha/crop",
    },
}

DISTRICT_CROP_SEED: dict[str, tuple[str, ...]] = {
    "Alappuzha": ("Rice", "Coconut", "Banana", "Black Pepper", "Tapioca"),
    "Ernakulam": ("Banana", "Coconut", "Black Pepper", "Rice", "Pineapple", "Rubber"),
    "Idukki": ("Cardamom", "Black Pepper", "Coffee", "Tea", "Rubber", "Banana"),
    "Kannur": ("Coconut", "Arecanut", "Black Pepper", "Cashew", "Rice", "Banana", "Rubber"),
    "Kasaragod": ("Coconut", "Arecanut", "Cashew", "Black Pepper", "Rubber", "Rice"),
    "Kollam": ("Coconut", "Tapioca", "Rubber", "Banana", "Rice", "Pineapple", "Black Pepper"),
    "Kottayam": ("Rubber", "Coconut", "Banana", "Black Pepper", "Rice", "Tapioca", "Pineapple"),
    "Kozhikode": ("Coconut", "Banana", "Arecanut", "Black Pepper", "Rice", "Cashew", "Ginger"),
    "Malappuram": ("Coconut", "Arecanut", "Banana", "Rice", "Tapioca", "Ginger", "Cashew"),
    "Palakkad": ("Rice", "Coconut", "Banana", "Tapioca", "Black Pepper", "Cashew", "Turmeric"),
    "Pathanamthitta": ("Rubber", "Banana", "Coconut", "Rice", "Tapioca", "Black Pepper", "Ginger"),
    "Thiruvananthapuram": ("Coconut", "Rubber", "Banana", "Rice", "Tapioca", "Pineapple", "Cashew"),
    "Thrissur": ("Rice", "Coconut", "Banana", "Rubber", "Pineapple", "Arecanut", "Black Pepper"),
    "Wayanad": ("Coffee", "Black Pepper", "Banana", "Ginger", "Cardamom", "Turmeric", "Tea"),
}


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.casefold()).strip("-")


def _seed_catalogue(connection: sqlite3.Connection) -> None:
    connection.executemany(
        "INSERT OR IGNORE INTO districts (id, name, slug, state_name) VALUES (?, ?, ?, 'Kerala')",
        [(_slug(name), name, _slug(name)) for name in KERALA_DISTRICTS],
    )
    category_names = list(dict.fromkeys(item[1] for item in LOCAL_CROP_SEED))
    connection.executemany(
        "INSERT OR IGNORE INTO crop_categories (id, name, slug, display_order) VALUES (?, ?, ?, ?)",
        [(_slug(name), name, _slug(name), index) for index, name in enumerate(category_names)],
    )
    now = datetime.now(timezone.utc).isoformat()
    crop_ids: dict[str, str] = {}
    for name, category, scientific_name, t_min, t_max, rain_min, rain_max in LOCAL_CROP_SEED:
        category_id = _slug(category)
        crop_id = _slug(name)
        connection.execute(
            """
            INSERT OR IGNORE INTO catalogue_crops
                (id, common_name, slug, scientific_name, category_id,
                 temperature_min_celsius, temperature_max_celsius,
                 rainfall_min_mm_year, rainfall_max_mm_year, verification_status,
                 created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'verified', ?, ?)
            """,
            (crop_id, name, crop_id, scientific_name, category_id, t_min, t_max, rain_min, rain_max, now, now),
        )
        connection.execute(
            """
            UPDATE catalogue_crops
            SET scientific_name = ?, category_id = ?,
                temperature_min_celsius = ?, temperature_max_celsius = ?,
                rainfall_min_mm_year = ?, rainfall_max_mm_year = ?,
                verification_status = 'verified', updated_at = ?
            WHERE common_name = ? COLLATE NOCASE
                AND (
                    scientific_name IS NOT ? OR category_id IS NOT ? OR
                    temperature_min_celsius IS NOT ? OR temperature_max_celsius IS NOT ? OR
                    rainfall_min_mm_year IS NOT ? OR rainfall_max_mm_year IS NOT ? OR
                    verification_status != 'verified'
                )
            """,
            (
                scientific_name, category_id, t_min, t_max, rain_min, rain_max, now, name,
                scientific_name, category_id, t_min, t_max, rain_min, rain_max,
            ),
        )
        crop_row = connection.execute(
            "SELECT id FROM catalogue_crops WHERE common_name = ? COLLATE NOCASE", (name,)
        ).fetchone()
        if crop_row is None:
            raise sqlite3.IntegrityError(f"Could not seed the local crop record for {name}.")
        crop_id = crop_row["id"]
        crop_ids[name] = crop_id
        profile = LOCAL_CROP_PROFILES[name]
        connection.execute(
            """
            INSERT INTO crop_profiles
                (crop_id, soil_type, soil_ph_min, soil_ph_max, planting_season,
                 irrigation_requirements, fertilizer_recommendations, cultivation_practices,
                 plant_spacing_min_cm, plant_spacing_max_cm, growth_duration_min_days,
                 growth_duration_max_days, harvesting_information, common_pests_diseases,
                 expected_yield_min, expected_yield_max, expected_yield_unit, sources_json, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(crop_id) DO UPDATE SET
                soil_type = excluded.soil_type,
                soil_ph_min = excluded.soil_ph_min,
                soil_ph_max = excluded.soil_ph_max,
                planting_season = excluded.planting_season,
                irrigation_requirements = excluded.irrigation_requirements,
                fertilizer_recommendations = excluded.fertilizer_recommendations,
                cultivation_practices = excluded.cultivation_practices,
                plant_spacing_min_cm = excluded.plant_spacing_min_cm,
                plant_spacing_max_cm = excluded.plant_spacing_max_cm,
                growth_duration_min_days = excluded.growth_duration_min_days,
                growth_duration_max_days = excluded.growth_duration_max_days,
                harvesting_information = excluded.harvesting_information,
                common_pests_diseases = excluded.common_pests_diseases,
                expected_yield_min = excluded.expected_yield_min,
                expected_yield_max = excluded.expected_yield_max,
                expected_yield_unit = excluded.expected_yield_unit,
                sources_json = excluded.sources_json,
                updated_at = excluded.updated_at
            WHERE
                crop_profiles.soil_type IS NOT excluded.soil_type OR
                crop_profiles.soil_ph_min IS NOT excluded.soil_ph_min OR
                crop_profiles.soil_ph_max IS NOT excluded.soil_ph_max OR
                crop_profiles.planting_season IS NOT excluded.planting_season OR
                crop_profiles.irrigation_requirements IS NOT excluded.irrigation_requirements OR
                crop_profiles.fertilizer_recommendations IS NOT excluded.fertilizer_recommendations OR
                crop_profiles.cultivation_practices IS NOT excluded.cultivation_practices OR
                crop_profiles.plant_spacing_min_cm IS NOT excluded.plant_spacing_min_cm OR
                crop_profiles.plant_spacing_max_cm IS NOT excluded.plant_spacing_max_cm OR
                crop_profiles.growth_duration_min_days IS NOT excluded.growth_duration_min_days OR
                crop_profiles.growth_duration_max_days IS NOT excluded.growth_duration_max_days OR
                crop_profiles.harvesting_information IS NOT excluded.harvesting_information OR
                crop_profiles.common_pests_diseases IS NOT excluded.common_pests_diseases OR
                crop_profiles.expected_yield_min IS NOT excluded.expected_yield_min OR
                crop_profiles.expected_yield_max IS NOT excluded.expected_yield_max OR
                crop_profiles.expected_yield_unit IS NOT excluded.expected_yield_unit OR
                crop_profiles.sources_json IS NOT excluded.sources_json
            """,
            (
                crop_id, profile["soil_type"], profile["soil_ph_min"], profile["soil_ph_max"],
                profile["planting_season"], profile["irrigation_requirements"],
                profile["fertilizer_recommendations"], profile["cultivation_practices"],
                profile["plant_spacing_min_cm"], profile["plant_spacing_max_cm"],
                profile["growth_duration_min_days"], profile["growth_duration_max_days"],
                profile["harvesting_information"], json.dumps(profile["common_pests_diseases"]),
                profile["expected_yield_min"], profile["expected_yield_max"],
                profile["expected_yield_unit"], json.dumps([LOCAL_CROP_REFERENCE_SOURCE]), now,
            ),
        )

    association_source = json.dumps([LOCAL_CROP_REFERENCE_SOURCE])
    for district, crop_names in DISTRICT_CROP_SEED.items():
        district_id = _slug(district)
        for crop_name in crop_names:
            crop_id = crop_ids[crop_name]
            connection.execute(
                """
                INSERT INTO district_crop_associations
                    (id, district_id, crop_id, suitability_status, verification_status,
                     notes, sources_json, last_updated_at)
                VALUES (?, ?, ?, 'under_review', 'verified', ?, ?, ?)
                ON CONFLICT(district_id, crop_id) DO UPDATE SET
                    suitability_status = excluded.suitability_status,
                    verification_status = excluded.verification_status,
                    notes = excluded.notes,
                    sources_json = excluded.sources_json,
                    last_updated_at = excluded.last_updated_at
                WHERE
                    district_crop_associations.suitability_status IS NOT excluded.suitability_status OR
                    district_crop_associations.verification_status IS NOT excluded.verification_status OR
                    district_crop_associations.notes IS NOT excluded.notes OR
                    district_crop_associations.sources_json IS NOT excluded.sources_json
                """,
                (
                    f"{district_id}-{crop_id}", district_id, crop_id,
                    "Recorded district crop association; site-specific suitability is not assessed.",
                    association_source, now,
                ),
            )


def _seed_demo_accounts(connection: sqlite3.Connection) -> None:
    settings = get_settings()
    if not settings.local_demo_mode or settings.public_demo_mode:
        return
    for name, email, password, role in (
        ("AgroSense Admin", "admin@agrosense.local", "Admin@123", "admin"),
        ("Demo Farmer", "farmer@agrosense.local", "Farmer@123", "farmer"),
    ):
        existing = connection.execute(
            "SELECT id FROM users WHERE email = ?", (email,)
        ).fetchone()
        if existing is None:
            connection.execute(
                """
                INSERT INTO users (id, name, email, password_hash, role, district, created_at)
                VALUES (?, ?, ?, ?, ?, 'Ernakulam', ?)
                """,
                (str(uuid4()), name, email, hash_password(password), role, datetime.now(timezone.utc).isoformat()),
            )

    farmer = connection.execute(
        "SELECT id FROM users WHERE email = 'farmer@agrosense.local'"
    ).fetchone()
    if farmer is None:
        return
    seeded = connection.execute(
        "SELECT value FROM app_settings WHERE key = 'demo_plots_seeded'"
    ).fetchone()
    if seeded is not None:
        return
    used_slots = {
        row[0] for row in connection.execute("SELECT grid_slot FROM plots").fetchall()
    }
    demo_plots = (
        ("Black Pepper", 0.5, "North vines"),
        ("Banana", 0.25, "Kitchen garden row"),
        ("Coconut", 0.75, "East boundary"),
    )
    for crop, area, row_info in demo_plots:
        slot = next((candidate for candidate in range(16) if candidate not in used_slots), None)
        if slot is None:
            break
        used_slots.add(slot)
        connection.execute(
            """
            INSERT INTO plots
                (id, crop, planted_date, area, area_unit, row_info, grid_slot, created_at, owner_user_id)
            VALUES (?, ?, ?, ?, 'acres', ?, ?, ?, ?)
            """,
            (
                str(uuid4()), crop, date.today().isoformat(), area, row_info, slot,
                datetime.now(timezone.utc).isoformat(), farmer["id"],
            ),
        )
    connection.execute(
        "INSERT INTO app_settings (key, value) VALUES ('demo_plots_seeded', 'true')"
    )


@contextmanager
def _connection() -> Generator[sqlite3.Connection, None, None]:
    connection: sqlite3.Connection | None = None
    try:
        WORKSPACE_DB.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(WORKSPACE_DB, timeout=5)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS plots (
                id TEXT PRIMARY KEY,
                crop TEXT NOT NULL,
                planted_date TEXT NOT NULL,
                area REAL NOT NULL,
                area_unit TEXT NOT NULL,
                row_info TEXT NOT NULL,
                grid_slot INTEGER NOT NULL UNIQUE,
                created_at TEXT NOT NULL,
                owner_user_id TEXT
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS response_cache (
                cache_key TEXT PRIMARY KEY,
                payload TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS districts (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL UNIQUE,
                slug TEXT NOT NULL UNIQUE,
                state_name TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS crop_categories (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL UNIQUE,
                slug TEXT NOT NULL UNIQUE,
                display_order INTEGER NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS catalogue_crops (
                id TEXT PRIMARY KEY,
                common_name TEXT NOT NULL UNIQUE,
                slug TEXT NOT NULL UNIQUE,
                scientific_name TEXT,
                category_id TEXT NOT NULL,
                temperature_min_celsius REAL,
                temperature_max_celsius REAL,
                rainfall_min_mm_year REAL,
                rainfall_max_mm_year REAL,
                verification_status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (category_id) REFERENCES crop_categories(id)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS crop_profiles (
                crop_id TEXT PRIMARY KEY,
                soil_type TEXT NOT NULL,
                soil_ph_min REAL NOT NULL,
                soil_ph_max REAL NOT NULL,
                planting_season TEXT NOT NULL,
                irrigation_requirements TEXT NOT NULL,
                fertilizer_recommendations TEXT NOT NULL,
                cultivation_practices TEXT NOT NULL,
                plant_spacing_min_cm REAL NOT NULL,
                plant_spacing_max_cm REAL NOT NULL,
                growth_duration_min_days INTEGER NOT NULL,
                growth_duration_max_days INTEGER NOT NULL,
                harvesting_information TEXT NOT NULL,
                common_pests_diseases TEXT NOT NULL,
                expected_yield_min REAL NOT NULL,
                expected_yield_max REAL NOT NULL,
                expected_yield_unit TEXT NOT NULL,
                sources_json TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (crop_id) REFERENCES catalogue_crops(id) ON DELETE CASCADE
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS district_crop_associations (
                id TEXT PRIMARY KEY,
                district_id TEXT NOT NULL,
                crop_id TEXT NOT NULL,
                suitability_status TEXT NOT NULL
                    CHECK (suitability_status IN ('suitable', 'not_suitable', 'under_review')),
                verification_status TEXT NOT NULL DEFAULT 'pending',
                notes TEXT,
                sources_json TEXT NOT NULL,
                last_updated_at TEXT NOT NULL,
                UNIQUE (district_id, crop_id),
                FOREIGN KEY (district_id) REFERENCES districts(id) ON DELETE CASCADE,
                FOREIGN KEY (crop_id) REFERENCES catalogue_crops(id) ON DELETE CASCADE
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('admin', 'farmer')),
                district TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS research_documents (
                id TEXT PRIMARY KEY,
                filename TEXT NOT NULL,
                content_type TEXT NOT NULL,
                sha256 TEXT NOT NULL,
                uploaded_at TEXT NOT NULL,
                page_count INTEGER NOT NULL,
                extraction_method TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                original_content BLOB NOT NULL,
                pages_json TEXT NOT NULL,
                full_text TEXT NOT NULL
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS ix_research_documents_uploaded_at ON research_documents(uploaded_at)"
        )
        plot_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(plots)").fetchall()
        }
        if "owner_user_id" not in plot_columns:
            connection.execute("ALTER TABLE plots ADD COLUMN owner_user_id TEXT")
        if "soil_type" not in plot_columns:
            connection.execute("ALTER TABLE plots ADD COLUMN soil_type TEXT")
        if "soil_ph" not in plot_columns:
            connection.execute("ALTER TABLE plots ADD COLUMN soil_ph REAL")
        if "soil_notes" not in plot_columns:
            connection.execute("ALTER TABLE plots ADD COLUMN soil_notes TEXT")
        if "district" not in plot_columns:
            connection.execute("ALTER TABLE plots ADD COLUMN district TEXT")
        if "block_name" not in plot_columns:
            connection.execute("ALTER TABLE plots ADD COLUMN block_name TEXT")
        if "panchayath" not in plot_columns:
            connection.execute("ALTER TABLE plots ADD COLUMN panchayath TEXT")
        _seed_catalogue(connection)
        _seed_demo_accounts(connection)
        yield connection
        connection.commit()
    except (sqlite3.Error, OSError) as error:
        if connection is not None:
            connection.rollback()
        raise HTTPException(status_code=503, detail="Local farmer storage is unavailable.") from error
    finally:
        if connection is not None:
            connection.close()


def initialize_workspace() -> None:
    with _connection():
        pass


def _read_cache(key: str) -> tuple[dict[str, Any] | None, str | None, bool]:
    with _connection() as connection:
        row = connection.execute(
            "SELECT payload, updated_at, expires_at FROM response_cache WHERE cache_key = ?",
            (key,),
        ).fetchone()
    if row is None:
        return None, None, False
    try:
        payload = json.loads(row["payload"])
    except (json.JSONDecodeError, TypeError):
        return None, None, False
    if not isinstance(payload, dict):
        return None, None, False
    fresh = datetime.fromisoformat(row["expires_at"]) > datetime.now(timezone.utc)
    return payload, row["updated_at"], fresh


def _write_cache(key: str, payload: dict[str, Any], ttl: timedelta) -> str:
    now = datetime.now(timezone.utc)
    updated_at = now.isoformat()
    with _connection() as connection:
        connection.execute(
            """
            INSERT INTO response_cache (cache_key, payload, updated_at, expires_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(cache_key) DO UPDATE SET
                payload = excluded.payload,
                updated_at = excluded.updated_at,
                expires_at = excluded.expires_at
            """,
            (key, json.dumps(payload), updated_at, (now + ttl).isoformat()),
        )
    return updated_at


def _plots() -> list[dict[str, Any]]:
    with _connection() as connection:
        rows = connection.execute(
            """
            SELECT id, crop, planted_date, area, area_unit, row_info, grid_slot, created_at,
                   district, block_name, panchayath, soil_type, soil_ph, soil_notes
            FROM plots ORDER BY grid_slot
            """
        ).fetchall()
    return [dict(row) for row in rows]


@router.get("/api/plots")
def list_plots() -> list[dict[str, Any]]:
    return _plots()


@router.post("/api/plots", status_code=201)
def create_plot(payload: PlotCreate) -> dict[str, Any]:
    with _connection() as connection:
        crop = connection.execute(
            "SELECT common_name FROM catalogue_crops WHERE common_name = ? COLLATE NOCASE",
            (payload.crop.strip(),),
        ).fetchone()
        if crop is None:
            raise HTTPException(status_code=422, detail="Choose a crop from the local crop catalogue.")
        used_slots = {
            row["grid_slot"]
            for row in connection.execute("SELECT grid_slot FROM plots").fetchall()
        }
        grid_slot = next((slot for slot in range(16) if slot not in used_slots), None)
        if grid_slot is None:
            raise HTTPException(status_code=409, detail="All 16 field plots are in use.")
        result = {
            "id": str(uuid4()),
            "crop": crop["common_name"],
            "planted_date": payload.planted_date.isoformat(),
            "area": payload.area,
            "area_unit": payload.area_unit,
            "row_info": payload.row_info.strip(),
            "grid_slot": grid_slot,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "district": payload.district,
            "block_name": payload.block_name,
            "panchayath": payload.panchayath,
            "soil_type": payload.soil_type,
            "soil_ph": payload.soil_ph,
            "soil_notes": payload.soil_notes.strip() if payload.soil_notes else None,
        }
        connection.execute(
            """
            INSERT INTO plots
                (id, crop, planted_date, area, area_unit, row_info, grid_slot, created_at,
                 district, block_name, panchayath, soil_type, soil_ph, soil_notes)
            VALUES
                (:id, :crop, :planted_date, :area, :area_unit, :row_info, :grid_slot,
                 :created_at, :district, :block_name, :panchayath, :soil_type, :soil_ph, :soil_notes)
            """,
            result,
        )
    return result


@router.delete("/api/plots/{plot_id}", status_code=204)
def delete_plot(plot_id: str) -> None:
    with _connection() as connection:
        cursor = connection.execute("DELETE FROM plots WHERE id = ?", (plot_id,))
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Plot not found.")


@router.get("/api/workspace/backup")
def export_workspace_backup() -> dict[str, Any]:
    plot_records = [
        {
            **plot,
            "planted_date": date.fromisoformat(plot["planted_date"]),
            "created_at": datetime.fromisoformat(plot["created_at"]),
        }
        for plot in _plots()
    ]
    backup = WorkspaceBackup(
        schema_version=1,
        exported_at=datetime.now(timezone.utc),
        settings=WorkspaceBackupSettings(
            storage="local SQLite",
            scope="plot records only",
        ),
        plots=plot_records,
    )
    return backup.model_dump(mode="json")


@router.post("/api/workspace/restore")
async def restore_workspace_backup(file: UploadFile = File(...)) -> dict[str, Any]:
    content = await file.read(MAX_WORKSPACE_BACKUP_BYTES + 1)
    if len(content) > MAX_WORKSPACE_BACKUP_BYTES:
        raise HTTPException(status_code=400, detail="Backup file must be 2 MB or smaller.")
    try:
        backup = WorkspaceBackup.model_validate_json(content)
    except (UnicodeDecodeError, ValidationError, TypeError, ValueError) as error:
        raise HTTPException(
            status_code=400,
            detail="Backup JSON is invalid or does not match the supported schema.",
        ) from error

    with _connection() as connection:
        for plot in backup.plots:
            existing = connection.execute(
                "SELECT grid_slot FROM plots WHERE id = ?",
                (plot.id,),
            ).fetchone()
            occupied = connection.execute(
                "SELECT id FROM plots WHERE grid_slot = ?",
                (plot.grid_slot,),
            ).fetchone()
            if existing is not None:
                grid_slot = (
                    plot.grid_slot
                    if occupied is None or occupied["id"] == plot.id
                    else existing["grid_slot"]
                )
                connection.execute(
                    """
                    UPDATE plots SET crop = ?, planted_date = ?, area = ?,
                        area_unit = ?, row_info = ?, grid_slot = ?, created_at = ?,
                        district = ?, block_name = ?, panchayath = ?,
                        soil_type = ?, soil_ph = ?, soil_notes = ?
                    WHERE id = ?
                    """,
                    (
                        plot.crop,
                        plot.planted_date.isoformat(),
                        plot.area,
                        plot.area_unit,
                        plot.row_info,
                        grid_slot,
                        plot.created_at.isoformat(),
                        plot.district,
                        plot.block_name,
                        plot.panchayath,
                        plot.soil_type,
                        plot.soil_ph,
                        plot.soil_notes,
                        plot.id,
                    ),
                )
                continue

            if occupied is None:
                grid_slot = plot.grid_slot
            else:
                used_slots = {
                    row["grid_slot"]
                    for row in connection.execute("SELECT grid_slot FROM plots").fetchall()
                }
                grid_slot = next(
                    (slot for slot in range(16) if slot not in used_slots),
                    None,
                )
                if grid_slot is None:
                    raise HTTPException(
                        status_code=400,
                        detail="There is no free field slot for all backup plots.",
                    )
            connection.execute(
                """
                INSERT INTO plots
                    (id, crop, planted_date, area, area_unit, row_info, grid_slot, created_at,
                     district, block_name, panchayath, soil_type, soil_ph, soil_notes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    plot.id,
                    plot.crop,
                    plot.planted_date.isoformat(),
                    plot.area,
                    plot.area_unit,
                    plot.row_info,
                    grid_slot,
                    plot.created_at.isoformat(),
                    plot.district,
                    plot.block_name,
                    plot.panchayath,
                    plot.soil_type,
                    plot.soil_ph,
                    plot.soil_notes,
                ),
            )

    return {"restored": len(backup.plots), "message": "Local plot records restored."}


def _local_token_secret(connection: sqlite3.Connection) -> str:
    configured_secret = get_settings().jwt_secret_value
    if configured_secret:
        return configured_secret
    row = connection.execute(
        "SELECT value FROM app_settings WHERE key = 'local_jwt_secret'"
    ).fetchone()
    if row is not None:
        return row["value"]
    secret = secrets.token_urlsafe(48)
    connection.execute(
        "INSERT INTO app_settings (key, value) VALUES ('local_jwt_secret', ?)",
        (secret,),
    )
    return secret


def _user_payload(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "email": row["email"],
        "role": row["role"],
        "district": row["district"],
        "created_at": row["created_at"],
    }


def _authenticated_user(
    connection: sqlite3.Connection, authorization: str | None
) -> sqlite3.Row:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status_code=401,
            detail="Sign in to access this local account.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    token = authorization[7:].strip()
    try:
        payload = jwt.decode(token, _local_token_secret(connection), algorithms=["HS256"])
        subject = payload.get("sub")
    except InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid or expired local account token.") from None
    if not isinstance(subject, str):
        raise HTTPException(status_code=401, detail="Invalid or expired local account token.")
    user = connection.execute("SELECT * FROM users WHERE id = ?", (subject,)).fetchone()
    if user is None:
        raise HTTPException(status_code=401, detail="Invalid or expired local account token.")
    return user


def _admin_user(connection: sqlite3.Connection, authorization: str | None) -> sqlite3.Row:
    user = _authenticated_user(connection, authorization)
    if user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Administrator access is required.")
    return user


def _issue_local_token(connection: sqlite3.Connection, user_id: str) -> str:
    return jwt.encode(
        {
            "sub": user_id,
            "exp": datetime.now(timezone.utc) + timedelta(hours=8),
            "iss": "agrosense-local",
        },
        _local_token_secret(connection),
        algorithm="HS256",
    )


def _page(items: list[dict[str, Any]], total: int, limit: int, offset: int) -> dict[str, Any]:
    return {"items": items, "total": total, "limit": limit, "offset": offset}


def _category_payload(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "slug": row["slug"],
        "display_order": row["display_order"],
    }


def _crop_payload(connection: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    category = connection.execute(
        "SELECT * FROM crop_categories WHERE id = ?", (row["category_id"],)
    ).fetchone()
    return {
        "id": row["id"],
        "common_name": row["common_name"],
        "slug": row["slug"],
        "scientific_name": row["scientific_name"],
        "category": _category_payload(category),
        "verification_status": row["verification_status"],
        "updated_at": row["updated_at"],
    }


def _local_crop_profile(crop: sqlite3.Row, profile: sqlite3.Row) -> dict[str, Any]:
    return {
        "crop_id": crop["id"],
        "temperature_min_celsius": crop["temperature_min_celsius"],
        "temperature_max_celsius": crop["temperature_max_celsius"],
        "rainfall_min_mm_year": crop["rainfall_min_mm_year"],
        "rainfall_max_mm_year": crop["rainfall_max_mm_year"],
        "soil_type": profile["soil_type"],
        "soil_ph_min": profile["soil_ph_min"],
        "soil_ph_max": profile["soil_ph_max"],
        "planting_season": profile["planting_season"],
        "irrigation_requirements": profile["irrigation_requirements"],
        "fertilizer_recommendations": profile["fertilizer_recommendations"],
        "cultivation_practices": profile["cultivation_practices"],
        "plant_spacing_min_cm": profile["plant_spacing_min_cm"],
        "plant_spacing_max_cm": profile["plant_spacing_max_cm"],
        "growth_duration_min_days": profile["growth_duration_min_days"],
        "growth_duration_max_days": profile["growth_duration_max_days"],
        "harvesting_information": profile["harvesting_information"],
        "common_pests_diseases": json.loads(profile["common_pests_diseases"]),
        "expected_yield_min": profile["expected_yield_min"],
        "expected_yield_max": profile["expected_yield_max"],
        "expected_yield_unit": profile["expected_yield_unit"],
        "sources": json.loads(profile["sources_json"]),
        "verification_status": crop["verification_status"],
        "last_updated_at": profile["updated_at"],
    }


@router.get("/api/catalogue/districts")
def local_districts(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    with _connection() as connection:
        total = connection.execute("SELECT COUNT(*) FROM districts").fetchone()[0]
        rows = connection.execute(
            "SELECT * FROM districts ORDER BY name LIMIT ? OFFSET ?", (limit, offset)
        ).fetchall()
    return _page(
        [
            {"id": row["id"], "name": row["name"], "slug": row["slug"], "state_name": row["state_name"]}
            for row in rows
        ],
        total,
        limit,
        offset,
    )


@router.get("/api/catalogue/crop-categories")
def local_crop_categories(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    with _connection() as connection:
        total = connection.execute("SELECT COUNT(*) FROM crop_categories").fetchone()[0]
        rows = connection.execute(
            "SELECT * FROM crop_categories ORDER BY display_order, name LIMIT ? OFFSET ?",
            (limit, offset),
        ).fetchall()
    return _page([_category_payload(row) for row in rows], total, limit, offset)


@router.get("/api/catalogue/crops")
def local_crops(
    category_id: str | None = Query(default=None, max_length=80),
    search: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    clauses: list[str] = []
    parameters: list[Any] = []
    if category_id:
        clauses.append("category_id = ?")
        parameters.append(category_id)
    if search and search.strip():
        clauses.append("(common_name LIKE ? COLLATE NOCASE OR scientific_name LIKE ? COLLATE NOCASE)")
        search_pattern = f"%{search.strip()}%"
        parameters.extend((search_pattern, search_pattern))
    where_clause = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    with _connection() as connection:
        total = connection.execute(
            f"SELECT COUNT(*) FROM catalogue_crops{where_clause}", parameters
        ).fetchone()[0]
        rows = connection.execute(
            f"SELECT * FROM catalogue_crops{where_clause} ORDER BY common_name LIMIT ? OFFSET ?",
            [*parameters, limit, offset],
        ).fetchall()
        items = [_crop_payload(connection, row) for row in rows]
    return _page(items, total, limit, offset)


@router.get("/api/catalogue/crops/{crop_id}")
def local_crop(crop_id: str) -> dict[str, Any]:
    with _connection() as connection:
        row = connection.execute("SELECT * FROM catalogue_crops WHERE id = ?", (crop_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Crop not found.")
        return _crop_payload(connection, row)


@router.get("/api/catalogue/crops/{crop_id}/profile")
def local_crop_profile(crop_id: str) -> dict[str, Any]:
    with _connection() as connection:
        crop = connection.execute("SELECT * FROM catalogue_crops WHERE id = ?", (crop_id,)).fetchone()
        if crop is None:
            raise HTTPException(status_code=404, detail="Crop not found.")
        profile = connection.execute(
            "SELECT * FROM crop_profiles WHERE crop_id = ?", (crop_id,)
        ).fetchone()
        if profile is None:
            raise HTTPException(status_code=404, detail="No local reference profile is available for this crop.")
        return _local_crop_profile(crop, profile)


@router.get("/api/catalogue/crops/{crop_id}/varieties")
def local_crop_varieties(
    crop_id: str,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    with _connection() as connection:
        exists = connection.execute("SELECT 1 FROM catalogue_crops WHERE id = ?", (crop_id,)).fetchone()
        if exists is None:
            raise HTTPException(status_code=404, detail="Crop not found.")
    return _page([], 0, limit, offset)


@router.get("/api/catalogue/districts/{district_id}/crops")
def local_district_crops(
    district_id: str,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    with _connection() as connection:
        exists = connection.execute("SELECT 1 FROM districts WHERE id = ?", (district_id,)).fetchone()
        if exists is None:
            raise HTTPException(status_code=404, detail="District not found.")
        total = connection.execute(
            "SELECT COUNT(*) FROM district_crop_associations WHERE district_id = ?",
            (district_id,),
        ).fetchone()[0]
        rows = connection.execute(
            """
            SELECT association.*, crop.common_name AS crop_name
            FROM district_crop_associations AS association
            JOIN catalogue_crops AS crop ON crop.id = association.crop_id
            WHERE association.district_id = ?
            ORDER BY crop.common_name
            LIMIT ? OFFSET ?
            """,
            (district_id, limit, offset),
        ).fetchall()
    return _page(
        [
            {
                "id": row["id"],
                "district_id": row["district_id"],
                "crop_id": row["crop_id"],
                "crop_name": row["crop_name"],
                "variety_id": None,
                "variety_name": None,
                "suitability_status": row["suitability_status"],
                "verification_status": row["verification_status"],
                "notes": row["notes"],
                "sources": json.loads(row["sources_json"]),
                "last_updated_at": row["last_updated_at"],
            }
            for row in rows
        ],
        total,
        limit,
        offset,
    )


@router.get("/api/data-intelligence/catalogue-completeness")
def local_catalogue_completeness() -> dict[str, Any]:
    with _connection() as connection:
        districts = connection.execute("SELECT COUNT(*) FROM districts").fetchone()[0]
        categories = connection.execute("SELECT COUNT(*) FROM crop_categories").fetchone()[0]
        crops = connection.execute("SELECT COUNT(*) FROM catalogue_crops").fetchone()[0]
        profiles = connection.execute("SELECT COUNT(*) FROM crop_profiles").fetchone()[0]
        verified_profiles = connection.execute(
            """
            SELECT COUNT(*) FROM crop_profiles AS profile
            JOIN catalogue_crops AS crop ON crop.id = profile.crop_id
            WHERE crop.verification_status = 'verified'
            """
        ).fetchone()[0]
        varieties = 0
        associations = connection.execute(
            "SELECT COUNT(*) FROM district_crop_associations"
        ).fetchone()[0]
        districts_with_associations = connection.execute(
            "SELECT COUNT(DISTINCT district_id) FROM district_crop_associations"
        ).fetchone()[0]
    return {
        "districts_total": districts,
        "crop_categories_total": categories,
        "crops_total": crops,
        "crop_profiles_total": profiles,
        "verified_crop_profiles": verified_profiles,
        "crop_profile_coverage_percent": round(profiles / crops * 100, 2) if crops else None,
        "crop_varieties_total": varieties,
        "districts_with_suitability": districts_with_associations,
        "district_crop_associations_total": associations,
        "district_suitability_coverage_percent": round(
            districts_with_associations / districts * 100, 2
        ) if districts else None,
    }


@router.post("/api/auth/register", status_code=201)
def local_register(payload: LocalUserRegister) -> dict[str, Any]:
    email = str(payload.email).strip().casefold()
    district = payload.district.strip()
    with _connection() as connection:
        district_row = connection.execute(
            "SELECT name FROM districts WHERE name = ? COLLATE NOCASE", (district,)
        ).fetchone()
        if district_row is None:
            raise HTTPException(status_code=422, detail="Choose a Kerala district from the catalogue.")
        if connection.execute("SELECT 1 FROM users WHERE email = ? COLLATE NOCASE", (email,)).fetchone():
            raise HTTPException(status_code=409, detail="An account with this email already exists.")
        user_id = str(uuid4())
        user_created_at = datetime.now(timezone.utc).isoformat()
        connection.execute(
            """
            INSERT INTO users (id, name, email, password_hash, role, district, created_at)
            VALUES (?, ?, ?, ?, 'farmer', ?, ?)
            """,
            (user_id, payload.name.strip(), email, hash_password(payload.password), district_row["name"], user_created_at),
        )
        user = connection.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return {
            "access_token": _issue_local_token(connection, user_id),
            "token_type": "bearer",
            "user": _user_payload(user),
        }


@router.post("/api/auth/login")
def local_login(payload: LocalLogin) -> dict[str, Any]:
    email = str(payload.email).strip().casefold()
    with _connection() as connection:
        user = connection.execute("SELECT * FROM users WHERE email = ? COLLATE NOCASE", (email,)).fetchone()
        if user is None or not verify_password(payload.password, user["password_hash"]):
            raise HTTPException(status_code=401, detail="Email or password is incorrect.")
        return {
            "access_token": _issue_local_token(connection, user["id"]),
            "token_type": "bearer",
            "user": _user_payload(user),
        }


@router.get("/api/auth/me")
def local_me(authorization: str | None = Header(default=None)) -> dict[str, Any]:
    with _connection() as connection:
        return _user_payload(_authenticated_user(connection, authorization))


@router.get("/api/admin/users")
def local_admin_users(authorization: str | None = Header(default=None)) -> list[dict[str, Any]]:
    with _connection() as connection:
        _admin_user(connection, authorization)
        rows = connection.execute(
            "SELECT id, name, email, role, district, created_at FROM users ORDER BY created_at"
        ).fetchall()
    return [_user_payload(row) for row in rows]


def _write_local_crop(connection: sqlite3.Connection, payload: LocalCropWrite) -> dict[str, Any]:
    category = connection.execute(
        "SELECT id FROM crop_categories WHERE id = ?", (payload.category_id,)
    ).fetchone()
    if category is None:
        raise HTTPException(status_code=422, detail="Choose a valid crop category.")
    if (
        payload.temperature_min_celsius is not None
        and payload.temperature_max_celsius is not None
        and payload.temperature_min_celsius > payload.temperature_max_celsius
    ):
        raise HTTPException(status_code=422, detail="Minimum temperature must not exceed maximum temperature.")
    if (
        payload.rainfall_min_mm_year is not None
        and payload.rainfall_max_mm_year is not None
        and payload.rainfall_min_mm_year > payload.rainfall_max_mm_year
    ):
        raise HTTPException(status_code=422, detail="Minimum rainfall must not exceed maximum rainfall.")
    common_name = payload.common_name.strip()
    if connection.execute(
        "SELECT 1 FROM catalogue_crops WHERE common_name = ? COLLATE NOCASE", (common_name,)
    ).fetchone():
        raise HTTPException(status_code=409, detail="That crop is already in the catalogue.")
    now = datetime.now(timezone.utc).isoformat()
    crop_id = str(uuid4())
    connection.execute(
        """
        INSERT INTO catalogue_crops
            (id, common_name, slug, scientific_name, category_id,
             temperature_min_celsius, temperature_max_celsius,
             rainfall_min_mm_year, rainfall_max_mm_year, verification_status,
             created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)
        """,
        (
            crop_id, common_name, f"{_slug(common_name)}-{crop_id[:8]}",
            payload.scientific_name.strip() if payload.scientific_name else None,
            payload.category_id, payload.temperature_min_celsius, payload.temperature_max_celsius,
            payload.rainfall_min_mm_year, payload.rainfall_max_mm_year, now, now,
        ),
    )
    row = connection.execute("SELECT * FROM catalogue_crops WHERE id = ?", (crop_id,)).fetchone()
    return _crop_payload(connection, row)


@router.post("/api/admin/crops", status_code=201)
def local_admin_create_crop(
    payload: LocalCropWrite,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    with _connection() as connection:
        _admin_user(connection, authorization)
        return _write_local_crop(connection, payload)


@router.patch("/api/admin/crops/{crop_id}")
def local_admin_update_crop(
    crop_id: str,
    payload: LocalCropUpdate,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=422, detail="Provide at least one crop field to update.")
    with _connection() as connection:
        _admin_user(connection, authorization)
        row = connection.execute("SELECT * FROM catalogue_crops WHERE id = ?", (crop_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Crop not found.")
        category_id = changes.get("category_id", row["category_id"])
        if connection.execute("SELECT 1 FROM crop_categories WHERE id = ?", (category_id,)).fetchone() is None:
            raise HTTPException(status_code=422, detail="Choose a valid crop category.")
        common_name = changes.get("common_name", row["common_name"])
        if connection.execute(
            "SELECT 1 FROM catalogue_crops WHERE common_name = ? COLLATE NOCASE AND id != ?",
            (common_name, crop_id),
        ).fetchone():
            raise HTTPException(status_code=409, detail="That crop name is already in the catalogue.")
        updates = {
            "common_name": common_name.strip(),
            "slug": row["slug"] if "common_name" not in changes else f"{_slug(common_name)}-{crop_id[:8]}",
            "scientific_name": changes.get("scientific_name", row["scientific_name"]),
            "category_id": category_id,
            "temperature_min_celsius": changes.get("temperature_min_celsius", row["temperature_min_celsius"]),
            "temperature_max_celsius": changes.get("temperature_max_celsius", row["temperature_max_celsius"]),
            "rainfall_min_mm_year": changes.get("rainfall_min_mm_year", row["rainfall_min_mm_year"]),
            "rainfall_max_mm_year": changes.get("rainfall_max_mm_year", row["rainfall_max_mm_year"]),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        if (
            updates["temperature_min_celsius"] is not None
            and updates["temperature_max_celsius"] is not None
            and updates["temperature_min_celsius"] > updates["temperature_max_celsius"]
        ):
            raise HTTPException(status_code=422, detail="Minimum temperature must not exceed maximum temperature.")
        if (
            updates["rainfall_min_mm_year"] is not None
            and updates["rainfall_max_mm_year"] is not None
            and updates["rainfall_min_mm_year"] > updates["rainfall_max_mm_year"]
        ):
            raise HTTPException(status_code=422, detail="Minimum rainfall must not exceed maximum rainfall.")
        connection.execute(
            """
            UPDATE catalogue_crops SET common_name = :common_name, slug = :slug,
                scientific_name = :scientific_name, category_id = :category_id,
                temperature_min_celsius = :temperature_min_celsius,
                temperature_max_celsius = :temperature_max_celsius,
                rainfall_min_mm_year = :rainfall_min_mm_year,
                rainfall_max_mm_year = :rainfall_max_mm_year, updated_at = :updated_at
            WHERE id = :id
            """,
            {**updates, "id": crop_id},
        )
        updated = connection.execute("SELECT * FROM catalogue_crops WHERE id = ?", (crop_id,)).fetchone()
        return _crop_payload(connection, updated)


@router.delete("/api/admin/crops/{crop_id}", status_code=204)
def local_admin_delete_crop(
    crop_id: str,
    authorization: str | None = Header(default=None),
) -> None:
    with _connection() as connection:
        _admin_user(connection, authorization)
        cursor = connection.execute("DELETE FROM catalogue_crops WHERE id = ?", (crop_id,))
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Crop not found.")


def _weather_defaults(district: str, latitude: float, longitude: float) -> dict[str, Any]:
    return {
        "district": district,
        "latitude": latitude,
        "longitude": longitude,
        "provider": "Open-Meteo",
        "source_url": "https://open-meteo.com/",
        "attribution": "Weather data by Open-Meteo.com; API data CC BY 4.0.",
        "mode": "unavailable",
        "current": {
            "temperature_c": None,
            "humidity_percent": None,
            "rainfall_mm": None,
            "wind_speed_kmh": None,
        },
        "forecast": [],
        "last_updated": None,
        "cached": False,
        "message": "Live weather is offline and no cached reading is available yet.",
    }


def _fetch_weather(latitude: float, longitude: float) -> dict[str, Any]:
    query = urlencode(
        {
            "latitude": latitude,
            "longitude": longitude,
            "current": "temperature_2m,relative_humidity_2m,precipitation,wind_speed_10m",
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum,wind_speed_10m_max",
            "forecast_days": 5,
            "timezone": "Asia/Kolkata",
        }
    )
    request = Request(
        f"{OPEN_METEO_URL}?{query}",
        headers={"Accept": "application/json", "User-Agent": "AgroSense-360/1.0"},
    )
    try:
        with urlopen(request, timeout=8) as response:
            if response.status != 200:
                raise URLError("weather provider returned a non-success status")
            raw = response.read(2 * 1024 * 1024 + 1)
        if len(raw) > 2 * 1024 * 1024:
            raise ValueError("weather response exceeded size limit")
        payload = json.loads(raw)
        current = payload["current"]
        daily = payload["daily"]
        days = daily["time"]
        if not isinstance(current, dict) or not isinstance(days, list) or len(days) != 5:
            raise ValueError("unexpected weather response")
        current_values = {
            "temperature_c": current.get("temperature_2m"),
            "humidity_percent": current.get("relative_humidity_2m"),
            "rainfall_mm": current.get("precipitation"),
            "wind_speed_kmh": current.get("wind_speed_10m"),
        }
        if not all(
            isinstance(value, (int, float)) and not isinstance(value, bool)
            for value in current_values.values()
        ):
            raise ValueError("incomplete current weather")
        daily_columns = (
            daily["temperature_2m_max"],
            daily["temperature_2m_min"],
            daily["precipitation_sum"],
            daily["wind_speed_10m_max"],
        )
        if any(not isinstance(column, list) or len(column) != 5 for column in daily_columns):
            raise ValueError("incomplete five-day forecast")
        forecast = []
        for index, day in enumerate(days):
            values = [column[index] for column in daily_columns]
            if (
                not isinstance(day, str)
                or not all(isinstance(value, (int, float)) and not isinstance(value, bool) for value in values)
            ):
                raise ValueError("invalid forecast record")
            forecast.append(
                {
                    "date": day,
                    "temperature_max_c": daily["temperature_2m_max"][index],
                    "temperature_min_c": daily["temperature_2m_min"][index],
                    "rainfall_mm": daily["precipitation_sum"][index],
                    "wind_speed_max_kmh": daily["wind_speed_10m_max"][index],
                }
            )
        return {
            "provider": "Open-Meteo",
            "source_url": "https://open-meteo.com/",
            "attribution": "Weather data by Open-Meteo.com; API data CC BY 4.0.",
            "mode": "live",
            "current": current_values,
            "forecast": forecast,
            "message": None,
        }
    except (OSError, URLError, TimeoutError, ValueError, KeyError, TypeError, json.JSONDecodeError) as error:
        raise RuntimeError("Weather provider is unavailable or returned invalid data.") from error


def _score_plots(current: dict[str, Any], forecast: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    scores = []
    alerts: list[dict[str, str]] = []
    temperature = current["temperature_c"]
    humidity = current["humidity_percent"]
    rainfall = current["rainfall_mm"]
    with _connection() as connection:
        crop_conditions = {
            row["common_name"].casefold(): (
                row["temperature_min_celsius"],
                row["temperature_max_celsius"],
            )
            for row in connection.execute(
                "SELECT common_name, temperature_min_celsius, temperature_max_celsius FROM catalogue_crops"
            ).fetchall()
        }
    for plot in _plots():
        lower, upper = crop_conditions.get(plot["crop"].casefold(), (None, None))
        if temperature is None or (lower is None and upper is None):
            scores.append({"plot_id": plot["id"], "score": None, "status": "unavailable"})
            continue
        score = 100
        if lower is not None and temperature < lower:
            score -= min(35, int((lower - temperature) * 4))
        elif upper is not None and temperature > upper:
            score -= min(35, int((temperature - upper) * 4))
        if humidity is not None and humidity > 85:
            score -= min(18, int((humidity - 85) * 0.6))
        next_day_rain = forecast[0]["rainfall_mm"] if forecast else 0
        if isinstance(next_day_rain, (int, float)) and next_day_rain > 25:
            score -= min(15, int(next_day_rain / 10))
        pepper_wet_risk = (
            plot["crop"] == "Black Pepper"
            and humidity is not None
            and humidity >= 90
            and (
                (isinstance(rainfall, (int, float)) and rainfall >= 5)
                or (isinstance(next_day_rain, (int, float)) and next_day_rain >= 10)
            )
        )
        if pepper_wet_risk:
            score -= 22
        score = max(0, min(100, score))
        state = "healthy" if score >= 75 else "watch" if score >= 50 else "stress"
        scores.append({"plot_id": plot["id"], "score": score, "status": state})
        if pepper_wet_risk:
            alerts.append(
                {
                    "plot_id": plot["id"],
                    "message": (
                        f"{plot['crop']} plot: humid, wet conditions may increase fungal pressure. "
                        "Check vine bases and leaves; avoid unnecessary overhead watering."
                    ),
                    "level": "watch",
                }
            )
    if isinstance(temperature, (int, float)) and temperature >= 35:
        alerts.append(
            {
                "plot_id": "all",
                "message": "High daytime heat: check soil moisture and avoid midday field work.",
                "level": "watch",
            }
        )
    return scores, alerts


def _spray_window_summary(
    forecast: list[dict[str, Any]],
    *,
    mode: str,
    updated_at: str | None,
    now: datetime | None = None,
) -> dict[str, str]:
    unavailable = {
        "spray_status": "unavailable",
        "spray_note": (
            "Open-Meteo forecast guidance is unavailable or stale; check the sky before spraying."
        ),
    }
    if mode != "live" or not updated_at or not forecast:
        return unavailable
    try:
        forecast_updated = datetime.fromisoformat(updated_at)
        if forecast_updated.tzinfo is None:
            forecast_updated = forecast_updated.replace(tzinfo=timezone.utc)
        current_time = now or datetime.now(timezone.utc)
        if current_time.tzinfo is None:
            current_time = current_time.replace(tzinfo=timezone.utc)
        age = current_time - forecast_updated
        if age > timedelta(hours=24) or age < -timedelta(minutes=5):
            return unavailable
        today = current_time.date()
        forecast_day = next(
            (
                record for record in forecast
                if isinstance(record, dict)
                and isinstance(record.get("date"), str)
                and today <= date.fromisoformat(record["date"]) <= today + timedelta(days=1)
            ),
            None,
        )
        if forecast_day is None:
            return unavailable
        rainfall = forecast_day.get("rainfall_mm")
        wind = forecast_day.get("wind_speed_max_kmh")
        if (
            isinstance(rainfall, bool)
            or not isinstance(rainfall, (int, float))
            or not math.isfinite(rainfall)
            or rainfall < 0
            or isinstance(wind, bool)
            or not isinstance(wind, (int, float))
            or not math.isfinite(wind)
            or wind < 0
        ):
            return unavailable
        day_label = date.fromisoformat(forecast_day["date"]).isoformat()
    except (TypeError, ValueError, OverflowError):
        return unavailable

    if rainfall >= 1.0 or wind >= 25:
        status = "delay"
        guidance = "Delay foliar spraying because forecast rain or wind may affect application."
    elif rainfall >= 0.2 or wind >= 15:
        status = "caution"
        guidance = "Use caution: some forecast rain or wind may affect foliar application."
    else:
        status = "safe"
        guidance = "No rain or strong-wind delay signal appears in the forecast."
    return {
        "spray_status": status,
        "spray_note": (
            f"Open-Meteo daily forecast for {day_label}: {rainfall:g} mm rain and "
            f"{wind:g} km/h maximum wind. {guidance} Forecast guidance only, not a rain gauge."
        ),
    }


def _cached_spray_window(district: str) -> SprayWindow:
    selected_district = next(
        (name for name in DISTRICTS if name.casefold() == district.strip().casefold()),
        None,
    )
    if selected_district is None:
        summary = _spray_window_summary([], mode="unavailable", updated_at=None)
        return SprayWindow(status=summary["spray_status"], note=summary["spray_note"])
    latitude, longitude = DISTRICTS[selected_district]
    try:
        cached_payload, updated_at, _ = _read_cache(
            f"weather:{latitude:.4f}:{longitude:.4f}"
        )
    except HTTPException as error:
        logger.warning("Cached Open-Meteo spray guidance is unavailable: %s", error.detail)
        summary = _spray_window_summary([], mode="unavailable", updated_at=None)
        return SprayWindow(status=summary["spray_status"], note=summary["spray_note"])
    summary = _spray_window_summary(
        cached_payload.get("forecast", []) if cached_payload else [],
        mode=cached_payload.get("mode", "unavailable") if cached_payload else "unavailable",
        updated_at=updated_at,
    )
    return SprayWindow(status=summary["spray_status"], note=summary["spray_note"])


def _attach_spray_window(diagnosis: LeafScanResponse, district: str) -> LeafScanResponse:
    plan = diagnosis.biofertilizer_plan
    is_foliar = bool(
        plan
        and (
            "foliar" in plan.exact_dosage.casefold()
            or any(
                "spray" in step.instruction.casefold()
                or "foliar" in step.instruction.casefold()
                for step in plan.application_steps
            )
        )
    )
    if diagnosis.status != "diseased" or diagnosis.is_uncertain or not is_foliar:
        return diagnosis
    return diagnosis.model_copy(update={"spray_window": _cached_spray_window(district)})


@router.get("/api/weather")
def farmer_weather(
    lat: float = Query(default=9.9312, ge=-90, le=90),
    lon: float = Query(default=76.2673, ge=-180, le=180),
    district: str | None = Query(default=None, max_length=40),
) -> dict[str, Any]:
    if district:
        matched_district = next(
            (name for name in DISTRICTS if name.casefold() == district.strip().casefold()),
            None,
        )
        if matched_district is None:
            raise HTTPException(status_code=422, detail="Choose a supported Kerala district.")
        lat, lon = DISTRICTS[matched_district]
    else:
        matched_district = "Kochi"
    cache_key = f"weather:{lat:.4f}:{lon:.4f}"
    cached_payload, cached_at, fresh = _read_cache(cache_key)
    if fresh and cached_payload is not None:
        payload = cached_payload
        last_updated = cached_at
        cached = True
    else:
        try:
            payload = _fetch_weather(lat, lon)
            last_updated = _write_cache(cache_key, payload, timedelta(minutes=15))
            cached = False
        except RuntimeError as error:
            if cached_payload is not None:
                payload = cached_payload
                last_updated = cached_at
                cached = True
                payload = {**payload, "message": "Showing the last cached weather reading; live service is offline."}
            else:
                payload = _weather_defaults(matched_district, lat, lon)
                last_updated = None
                cached = False
                payload["message"] = str(error) + " No cached reading is available yet."
    payload = {
        **payload,
        "district": matched_district,
        "latitude": lat,
        "longitude": lon,
        "last_updated": last_updated,
        "cached": cached,
    }
    scores, alerts = _score_plots(payload["current"], payload["forecast"])
    spray_window = _spray_window_summary(
        payload["forecast"],
        mode=payload["mode"],
        updated_at=last_updated,
    )
    return {
        **payload,
        "plant_health": scores,
        "alerts": alerts,
        **spray_window,
    }


def _market_fallback(district: str | None) -> dict[str, Any]:
    selected_district = district or "Ernakulam"
    markets = DISTRICT_MARKETS[selected_district]
    records = []
    for crop, base_rate in CROP_REFERENCE_RATES.items():
        for market_index, market in enumerate(markets):
            variation = 1.0 + (0.025 if market_index == 0 else -0.015)
            quintal_rate = round(base_rate * variation)
            records.append(
                {
                    "crop": crop,
                    "market": market,
                    "district": selected_district,
                    "rate_per_kg": round(quintal_rate / 100, 2),
                    "rate_per_quintal": quintal_rate,
                    "trend": "unknown",
                    "trend_basis": "No official historical series is available for this cached reference rate.",
                    "last_updated": None,
                    "rate_label": "Illustrative reference rate (not live)",
                }
            )
    return {
        "provider": "AgroSense local reference dataset",
        "source_url": None,
        "district": selected_district,
        "currency": "INR",
        "price_unit": "₹/kg and ₹/quintal",
        "last_updated": None,
        "rate_label": "Illustrative reference rate (not live)",
        "notice": (
            "These locally generated reference values are not today's verified mandi quotes and are not sourced "
            "from the linked official portal. Confirm the current daily price before selling."
        ),
        "records": records,
    }


def _sanitize_local_market_references(payload: dict[str, Any]) -> dict[str, Any]:
    rate_label = "Illustrative reference rate (not live)"
    return {
        **payload,
        "source_url": None,
        "last_updated": None,
        "rate_label": rate_label,
        "notice": (
            "These locally generated reference values are not today's verified mandi quotes and are not sourced "
            "from the linked official portal. Confirm the current daily price before selling."
        ),
        "records": [
            {**record, "last_updated": None, "rate_label": rate_label}
            for record in payload.get("records", [])
        ],
    }


def _parse_market_date(value: str | None) -> date | None:
    if not value:
        return None
    for pattern in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y"):
        try:
            return datetime.strptime(value, pattern).date()
        except ValueError:
            continue
    return None


def _official_market_rates(district: str | None) -> dict[str, Any]:
    settings = get_settings()
    if not settings.agmarknet_api_key or not settings.agmarknet_reuse_confirmed:
        raise RuntimeError("The official price feed is not configured.")
    parameters: list[tuple[str, str]] = [
        ("api-key", settings.agmarknet_api_key),
        ("format", "json"),
        ("limit", "100"),
        ("offset", "0"),
        ("filters[state]", "Kerala"),
    ]
    if district:
        parameters.append(("filters[district]", district))
    request = Request(
        "https://api.data.gov.in/resource/9ef84268-d588-465a-a308-a864a43d0070?"
        + urlencode(parameters),
        headers={"Accept": "application/json", "User-Agent": "AgroSense-360/1.0"},
    )
    try:
        with urlopen(request, timeout=8) as response:
            body = response.read(4 * 1024 * 1024 + 1)
        if len(body) > 4 * 1024 * 1024:
            raise ValueError("market response exceeded size limit")
        response_data = json.loads(body)
        source_records = response_data["records"]
        if not isinstance(source_records, list):
            raise ValueError("market response is missing records")
    except (OSError, URLError, TimeoutError, ValueError, KeyError, TypeError, json.JSONDecodeError) as error:
        raise RuntimeError("The official market feed could not be reached.") from error

    aliases = {
        "black pepper": "Black Pepper",
        "pepper": "Black Pepper",
        "banana": "Banana",
        "coconut": "Coconut",
        "rubber": "Rubber",
        "paddy": "Rice",
        "rice": "Rice",
        "cardamom": "Cardamom",
    }
    selected: dict[str, dict[str, Any]] = {}
    histories: dict[str, list[tuple[date, float]]] = {}
    for source_record in source_records:
        if not isinstance(source_record, dict):
            continue
        commodity = source_record.get("commodity")
        crop = aliases.get(str(commodity).strip().casefold())
        market = source_record.get("market")
        district_name = source_record.get("district")
        raw_price = source_record.get("modal_price")
        raw_day = source_record.get("arrival_date")
        if (
            not crop
            or not isinstance(market, str)
            or not isinstance(district_name, str)
            or (district and district_name.casefold() != district.casefold())
            or str(source_record.get("state", "")).casefold() != "kerala"
        ):
            continue
        try:
            rate_quintal = float(str(raw_price).replace(",", ""))
            market_date = _parse_market_date(str(raw_day) if raw_day is not None else None)
        except (ValueError, TypeError):
            continue
        if market_date is None or not 0 < rate_quintal < 1_000_000:
            continue
        record = {
            "crop": crop,
            "market": market,
            "district": district_name,
            "rate_per_kg": round(rate_quintal / 100, 2),
            "rate_per_quintal": round(rate_quintal, 2),
            "trend": "unknown",
            "trend_basis": "A previous comparable market record was not available.",
            "last_updated": market_date.isoformat(),
            "rate_label": "Official daily market report",
        }
        key = f"{crop}|{market}|{district_name}"
        histories.setdefault(key, []).append((market_date, rate_quintal))
        previous = selected.get(key)
        if previous is None or market_date.isoformat() > previous["last_updated"]:
            selected[key] = record
    for key, record in selected.items():
        history = sorted(histories[key])
        if len(history) > 1:
            previous_price = history[-2][1]
            latest_price = history[-1][1]
            change = (latest_price - previous_price) / previous_price
            record["trend"] = "up" if change > 0.01 else "down" if change < -0.01 else "stable"
            record["trend_basis"] = "Compared with the previous returned record for this market."
    return {
        "provider": "AGMARKNET via data.gov.in",
        "source_url": "https://www.data.gov.in/resource/current-daily-price-various-commodities-various-markets-mandi",
        "district": district or "Kerala",
        "currency": "INR",
        "price_unit": "₹/kg and ₹/quintal",
        "last_updated": datetime.now(timezone.utc).isoformat(),
        "rate_label": "Official daily market report",
        "notice": "Daily reported prices are not live sale offers. Check the market date before travelling.",
        "records": list(selected.values()),
    }


@router.get("/api/market-rates")
def market_rates(
    district: str = Query(default="Ernakulam", max_length=40),
) -> dict[str, Any]:
    matched_district = next(
        (name for name in DISTRICT_MARKETS if name.casefold() == district.strip().casefold()),
        None,
    )
    if matched_district is None:
        raise HTTPException(status_code=422, detail="Choose Ernakulam, Idukki, Wayanad, Thrissur, or Kottayam.")
    cache_key = f"market-rates:{matched_district}"
    cached_payload, cached_at, fresh = _read_cache(cache_key)
    if fresh and cached_payload is not None:
        if cached_payload.get("provider") == "AgroSense local reference dataset":
            return {**_sanitize_local_market_references(cached_payload), "cached": True}
        return {**cached_payload, "last_updated": cached_at, "cached": True}
    try:
        payload = _official_market_rates(matched_district)
        if not payload["records"]:
            raise RuntimeError("The official market feed returned no matching crop records.")
        payload["cached"] = False
        updated_at = _write_cache(cache_key, payload, timedelta(days=1))
        return {**payload, "last_updated": updated_at}
    except RuntimeError:
        if cached_payload is not None:
            if cached_payload.get("provider") == "AgroSense local reference dataset":
                sanitized = _sanitize_local_market_references(cached_payload)
                _write_cache(cache_key, sanitized, timedelta(days=1))
                return {**sanitized, "cached": True}
            return {
                **cached_payload,
                "last_updated": cached_at,
                "cached": True,
                "notice": "Showing cached market rates because the live feed is unavailable.",
            }
        payload = _market_fallback(matched_district)
        updated_at = _write_cache(cache_key, payload, timedelta(days=1))
        return {**payload, "last_updated": None, "cached": True}


def _research_document_payload(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "filename": row["filename"],
        "content_type": row["content_type"],
        "sha256": row["sha256"],
        "uploaded_at": row["uploaded_at"],
        "page_count": row["page_count"],
        "extraction_method": row["extraction_method"],
        "size_bytes": row["size_bytes"],
    }


@router.get("/api/research/docs")
def local_research_documents(
    search: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    search_text = search.strip() if search else ""
    with _connection() as connection:
        if search_text:
            pattern = f"%{search_text}%"
            total = connection.execute(
                """
                SELECT COUNT(*) FROM research_documents
                WHERE filename LIKE ? OR full_text LIKE ?
                """,
                (pattern, pattern),
            ).fetchone()[0]
            rows = connection.execute(
                """
                SELECT * FROM research_documents
                WHERE filename LIKE ? OR full_text LIKE ?
                ORDER BY uploaded_at DESC LIMIT ? OFFSET ?
                """,
                (pattern, pattern, limit, offset),
            ).fetchall()
        else:
            total = connection.execute("SELECT COUNT(*) FROM research_documents").fetchone()[0]
            rows = connection.execute(
                "SELECT * FROM research_documents ORDER BY uploaded_at DESC LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
    return {
        "items": [_research_document_payload(row) for row in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.post("/api/research/docs", status_code=201)
async def upload_local_research_document(file: UploadFile = File(...)) -> dict[str, Any]:
    raw_filename = (file.filename or "").replace("\\", "/").split("/")[-1].strip()
    if not raw_filename or len(raw_filename) > 255:
        raise HTTPException(status_code=422, detail="Choose a document with a valid filename.")
    suffix = Path(raw_filename).suffix.casefold()
    supported_types = {
        ".txt": ("text/plain", "text"),
        ".md": ("text/markdown", "text"),
        ".pdf": ("application/pdf", "pdf"),
    }
    if suffix not in supported_types:
        raise HTTPException(status_code=415, detail="Upload a .txt, .md, or .pdf document.")

    content = await file.read(MAX_RESEARCH_DOCUMENT_BYTES + 1)
    if not content:
        raise HTTPException(status_code=422, detail="The selected document is empty.")
    if len(content) > MAX_RESEARCH_DOCUMENT_BYTES:
        raise HTTPException(status_code=413, detail="Documents must be 10 MB or smaller.")

    content_type, file_kind = supported_types[suffix]
    if file_kind == "pdf":
        try:
            reader = PdfReader(io.BytesIO(content), strict=False)
            if reader.is_encrypted and reader.decrypt("") == 0:
                raise HTTPException(status_code=422, detail="Password-protected PDFs are not supported.")
            if len(reader.pages) > 500:
                raise HTTPException(status_code=413, detail="PDFs are limited to 500 pages.")
            pages = [(page.extract_text() or "").strip() for page in reader.pages]
        except HTTPException:
            raise
        except (EmptyFileError, PdfReadError, ValueError) as error:
            raise HTTPException(status_code=422, detail="The PDF could not be read.") from error
        if not any(pages):
            raise HTTPException(
                status_code=422,
                detail="No selectable text was found in the PDF; scanned-image OCR is not available locally.",
            )
    else:
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError as error:
            raise HTTPException(status_code=422, detail="Text documents must use UTF-8 encoding.") from error
        pages = [text]

    if sum(len(page) for page in pages) > MAX_RESEARCH_TEXT_CHARS:
        raise HTTPException(status_code=413, detail="Extracted document text exceeds the 2 MB processing limit.")
    now = datetime.now(timezone.utc).isoformat()
    result = {
        "id": str(uuid4()),
        "filename": raw_filename,
        "content_type": content_type,
        "sha256": hashlib.sha256(content).hexdigest(),
        "uploaded_at": now,
        "page_count": len(pages),
        "extraction_method": "text",
        "size_bytes": len(content),
    }
    with _connection() as connection:
        connection.execute(
            """
            INSERT INTO research_documents
                (id, filename, content_type, sha256, uploaded_at, page_count,
                 extraction_method, size_bytes, original_content, pages_json, full_text)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                result["id"],
                result["filename"],
                result["content_type"],
                result["sha256"],
                result["uploaded_at"],
                result["page_count"],
                result["extraction_method"],
                result["size_bytes"],
                content,
                json.dumps(pages, ensure_ascii=False),
                "\n".join(pages),
            ),
        )
    return result


@router.delete("/api/research/docs/{document_id}", status_code=204)
def delete_local_research_document(document_id: str) -> None:
    with _connection() as connection:
        cursor = connection.execute("DELETE FROM research_documents WHERE id = ?", (document_id,))
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Research document not found.")


def _research_reference_passages(connection: sqlite3.Connection) -> list[dict[str, Any]]:
    passages: list[dict[str, Any]] = []
    crops = connection.execute(
        """
        SELECT c.common_name, c.scientific_name, c.verification_status,
               p.soil_type, p.soil_ph_min, p.soil_ph_max, p.planting_season,
               p.irrigation_requirements, p.fertilizer_recommendations,
               p.cultivation_practices, p.plant_spacing_min_cm, p.plant_spacing_max_cm,
               p.growth_duration_min_days, p.growth_duration_max_days,
               p.harvesting_information, p.common_pests_diseases,
               p.expected_yield_min, p.expected_yield_max, p.expected_yield_unit
        FROM catalogue_crops c
        JOIN crop_profiles p ON p.crop_id = c.id
        ORDER BY c.common_name
        """
    ).fetchall()
    for crop in crops:
        text = (
            f"{crop['common_name']} ({crop['scientific_name'] or 'scientific name not listed'}). "
            f"Verification status: {crop['verification_status']}. Soil: {crop['soil_type']}, "
            f"pH {crop['soil_ph_min']}–{crop['soil_ph_max']}. Planting season: {crop['planting_season']}. "
            f"Irrigation: {crop['irrigation_requirements']}. Fertilizer: {crop['fertilizer_recommendations']}. "
            f"Cultivation: {crop['cultivation_practices']}. Spacing: "
            f"{crop['plant_spacing_min_cm']}–{crop['plant_spacing_max_cm']} cm. Growth duration: "
            f"{crop['growth_duration_min_days']}–{crop['growth_duration_max_days']} days. "
            f"Harvesting: {crop['harvesting_information']}. Common pests and diseases: "
            f"{crop['common_pests_diseases']}. Expected yield: {crop['expected_yield_min']}–"
            f"{crop['expected_yield_max']} {crop['expected_yield_unit']}."
        )
        passages.append(
            {
                "source": f"KAU Package of Practices (SQLite) — {crop['common_name']}",
                "text": text,
                "page": 1,
                "document_id": None,
            }
        )
    associations = connection.execute(
        """
        SELECT d.name AS district, GROUP_CONCAT(c.common_name, ', ') AS crops
        FROM district_crop_associations a
        JOIN districts d ON d.id = a.district_id
        JOIN catalogue_crops c ON c.id = a.crop_id
        GROUP BY d.id, d.name
        ORDER BY d.name
        """
    ).fetchall()
    for association in associations:
        passages.append(
            {
                "source": "Kerala district crop associations (SQLite; suitability under review)",
                "text": (
                    f"{association['district']} district recorded crop associations: "
                    f"{association['crops'] or 'none'}."
                ),
                "page": 1,
                "document_id": None,
            }
        )
    return passages


def _research_query_tokens(query: str) -> set[str]:
    ignored = {
        "about", "after", "also", "and", "are", "can", "for", "from", "how",
        "into", "is", "it", "me", "my", "the", "this", "what", "when", "where",
        "which", "with", "would",
    }
    return {
        token for token in re.findall(r"[a-z0-9]+", query.casefold())
        if len(token) > 1 and token not in ignored
    }


def _research_mentions_crop(text: str, crop: str) -> bool:
    return re.search(
        rf"(?<![a-z0-9]){re.escape(crop.casefold())}(?![a-z0-9])",
        text.casefold(),
    ) is not None


def _research_excerpt(text: str, tokens: set[str]) -> str:
    normalized = re.sub(r"\s+", " ", text).strip()
    lowered = normalized.casefold()
    match_positions = [lowered.find(token) for token in tokens if lowered.find(token) >= 0]
    start = max(0, min(match_positions) - 70) if match_positions else 0
    if start:
        next_space = normalized.find(" ", start)
        if next_space >= 0:
            start = next_space + 1
    prefix = "…" if start else ""
    end = min(len(normalized), start + 220 - len(prefix))
    suffix = "…" if end < len(normalized) else ""
    if suffix:
        end -= 1
        word_boundary = normalized.rfind(" ", start, end)
        if word_boundary > start:
            end = word_boundary
    return f"{prefix}{normalized[start:end].strip()}{suffix}"


RESEARCH_GEMINI_MODEL = "gemini-3.5-flash-lite"
RESEARCH_GEMINI_INSTRUCTION = (
    "Answer the user's question in 2-3 short, direct bullet points or sentences, using ONLY facts "
    "explicitly present in the supplied excerpts. Do not add outside facts or mention unrelated crops. "
    "If the excerpts do not answer the question, say so in one sentence. Do not make claims unsupported "
    "by the excerpts."
)
RESEARCH_GEMINI_MALAYALAM_INSTRUCTION = (
    "Answer the user's question in 2-3 short, simple Malayalam (മലയാളം) lines, using ONLY facts "
    "explicitly present in the supplied excerpts. Do not add outside facts or mention unrelated crops. "
    "If the excerpts do not answer the question, say so in one short Malayalam sentence. Keep scientific "
    "bio-agent names readable and unchanged. Do not make claims unsupported by the excerpts."
)


def _generate_research_answer(
    query: str,
    citations: list[dict[str, Any]],
    api_key: str,
    language: Literal["en", "ml"] = "en",
) -> str | None:
    from google import genai
    from google.genai import types

    settings = get_settings()
    client = genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(
            timeout=round(settings.gemini_timeout_seconds * 1000),
        ),
    )
    excerpts = "\n".join(
        f"- {citation['excerpt']}" for citation in citations
    )
    response = client.models.generate_content(
        model=RESEARCH_GEMINI_MODEL,
        contents=f"Question: {query}\n\nRetrieved excerpts:\n{excerpts}",
        config=types.GenerateContentConfig(
            temperature=0.1,
            system_instruction=(
                RESEARCH_GEMINI_MALAYALAM_INSTRUCTION
                if language == "ml"
                else RESEARCH_GEMINI_INSTRUCTION
            ),
        ),
    )
    answer = getattr(response, "text", None)
    return answer.strip() if isinstance(answer, str) and answer.strip() else None


@router.post("/api/research/ask")
def answer_local_research_question(payload: LocalResearchQuestion) -> dict[str, Any]:
    tokens = _research_query_tokens(payload.query)
    with _connection() as connection:
        passages = _research_reference_passages(connection)
        documents = connection.execute(
            "SELECT id, filename, pages_json FROM research_documents"
        ).fetchall()
        for document in documents:
            try:
                pages = json.loads(document["pages_json"])
            except (json.JSONDecodeError, TypeError):
                continue
            if not isinstance(pages, list):
                continue
            for page_number, text in enumerate(pages, start=1):
                if not isinstance(text, str):
                    continue
                for paragraph in re.split(r"\n\s*\n", text):
                    paragraph = paragraph.strip()
                    if paragraph:
                        passages.append(
                            {
                                "source": document["filename"],
                                "text": paragraph,
                                "page": page_number,
                                "document_id": document["id"],
                            }
                        )

    crop_names = {
        *CROPS,
        *(name for name, _ in CLIP_CROP_PROMPTS if name),
        "Coffee",
    }
    for passage in passages:
        source_prefix = "KAU Package of Practices (SQLite) — "
        if passage["source"].startswith(source_prefix):
            crop_names.add(passage["source"][len(source_prefix) :].strip())
    query_lower = payload.query.casefold()
    requested_crops = {
        crop for crop in crop_names if _research_mentions_crop(query_lower, crop)
    }
    ranked: list[tuple[int, dict[str, Any]]] = []
    for passage in passages:
        text = passage["text"].casefold()
        score = sum(1 for token in tokens if token in text)
        if score < (2 if len(tokens) >= 3 else 1):
            continue
        passage_crop_names = {
            crop for crop in crop_names if _research_mentions_crop(text, crop)
        }
        source_prefix = "KAU Package of Practices (SQLite) — "
        if passage["source"].startswith(source_prefix):
            passage_crop_names = {passage["source"][len(source_prefix) :].strip()}
        if (
            requested_crops
            and passage_crop_names.difference(requested_crops)
            and score < 3
        ):
            continue
        ranked.append((score, passage))
    ranked.sort(key=lambda result: result[0], reverse=True)
    citations = [
        {
            "source": passage["source"],
            "excerpt": _research_excerpt(passage["text"], tokens),
            "page": passage["page"],
            "document_id": passage["document_id"],
        }
        for _, passage in ranked[: min(payload.limit, 3)]
    ]
    answer = (
        f"Found {len(citations)} relevant local excerpt(s). Review the cited passages below."
        if citations
        else (
            "No matching text was found in the local crop references or uploaded documents. "
            "Try a crop name, Kerala district, or a more specific agronomy term."
        )
    )
    api_key = (get_settings().gemini_api_key or "").strip()
    if getattr(get_settings(), "gemini_api_enabled", False) and api_key and citations:
        try:
            generated_answer = _generate_research_answer(
                payload.query,
                citations,
                api_key,
                payload.language,
            )
        except Exception as error:
            logger.warning(
                "Gemini Research Assistant failed (%s); using local excerpt answer.",
                type(error).__name__,
            )
        else:
            if generated_answer:
                answer = generated_answer
    return {"answer": answer, "citations": citations, "mode": "local-sqlite"}


def _copilot_district(question: str, requested: str | None) -> str | None:
    if requested:
        matched = next(
            (district for district in KERALA_DISTRICTS if district.casefold() == requested.strip().casefold()),
            None,
        )
        if matched:
            return matched
    lowered = question.casefold()
    return next((district for district in KERALA_DISTRICTS if district.casefold() in lowered), None)


@router.post("/api/copilot/ask")
def ask_local_copilot(payload: LocalCopilotQuestion) -> dict[str, Any]:
    question = payload.question.strip()
    lowered = question.casefold()
    requested_district = _copilot_district(question, payload.district)
    district = requested_district or "Ernakulam"
    with _connection() as connection:
        crops = connection.execute(
            """
            SELECT c.id, c.common_name, c.verification_status, p.soil_type,
                   p.soil_ph_min, p.soil_ph_max, p.planting_season,
                   p.irrigation_requirements, p.fertilizer_recommendations,
                   p.cultivation_practices, p.plant_spacing_min_cm,
                   p.plant_spacing_max_cm, p.growth_duration_min_days,
                   p.growth_duration_max_days, p.harvesting_information,
                   p.common_pests_diseases, p.expected_yield_min,
                   p.expected_yield_max, p.expected_yield_unit
            FROM catalogue_crops c
            LEFT JOIN crop_profiles p ON p.crop_id = c.id
            ORDER BY c.common_name
            """
        ).fetchall()
        associations = connection.execute(
            """
            SELECT c.common_name, a.suitability_status
            FROM district_crop_associations a
            JOIN districts d ON d.id = a.district_id
            JOIN catalogue_crops c ON c.id = a.crop_id
            WHERE d.name = ? COLLATE NOCASE
            ORDER BY c.common_name
            """,
            (district,),
        ).fetchall()
    plots = _plots()

    matched_crops = [
        crop for crop in crops if crop["common_name"].casefold() in lowered
    ]
    parts: list[str] = []
    sources: list[str] = []

    if matched_crops:
        crop = matched_crops[0]
        if crop["planting_season"] is not None:
            parts.append(
                f"{crop['common_name']} reference: plant during {crop['planting_season']}; "
                f"soil {crop['soil_type']} (pH {crop['soil_ph_min']}–{crop['soil_ph_max']}); "
                f"spacing {crop['plant_spacing_min_cm']}–{crop['plant_spacing_max_cm']} cm; "
                f"typical growth duration {crop['growth_duration_min_days']}–"
                f"{crop['growth_duration_max_days']} days. Irrigation: "
                f"{crop['irrigation_requirements']} Fertilizer: {crop['fertilizer_recommendations']} "
                f"Common pests/diseases: {crop['common_pests_diseases']} "
                f"Harvest: {crop['harvesting_information']} Expected yield reference: "
                f"{crop['expected_yield_min']}–{crop['expected_yield_max']} "
                f"{crop['expected_yield_unit']}."
            )
            sources.append("KAU Package of Practices (SQLite)")

    wants_district = requested_district is not None or any(
        term in lowered for term in ("best crop", "best crops", "which crop", "what crops")
    )
    if wants_district and associations:
        crop_names = ", ".join(row["common_name"] for row in associations)
        parts.append(
            f"{district} district has recorded associations for: {crop_names}. "
            "These are catalogue associations, not a field-specific suitability guarantee."
        )
        sources.append("Kerala district crop associations (SQLite)")

    asks_health = any(term in lowered for term in ("health", "plot", "weather", "condition", "alert"))
    if asks_health:
        weather_district = district if district in DISTRICTS else "Ernakulam"
        weather = farmer_weather(district=weather_district)
        health_by_plot = {item["plot_id"]: item for item in weather["plant_health"]}
        if weather_district != district:
            parts.append(
                f"District weather is not configured for {district}; the health indicator uses "
                f"{weather_district} weather instead."
            )
        if weather["mode"] == "unavailable":
            parts.append(
                f"Plant health cannot be scored for {district}: no live or cached weather reading is available."
            )
        elif not plots:
            parts.append(f"No planted plots are recorded yet for weather-based health checks in {district}.")
        else:
            health_text = []
            for plot in plots:
                score = health_by_plot.get(plot["id"], {}).get("score")
                status = health_by_plot.get(plot["id"], {}).get("status", "unavailable")
                score_text = f"{score}/100" if score is not None else "not scored"
                health_text.append(f"{plot['crop']} ({plot['row_info']}): {score_text}, {status}")
            parts.append(
                f"Weather-based plot screening for {district}: {'; '.join(health_text)}. "
                "This is a weather indicator, not a disease diagnosis."
            )
            sources.append("Crop reference conditions (SQLite)")
            parts.extend(alert["message"] for alert in weather["alerts"])
        if weather["mode"] != "unavailable":
            sources.append(
                "Open-Meteo weather cache" if weather["cached"] else "Open-Meteo live weather"
            )
        if plots:
            sources.append("Planted plots (SQLite)")

    asks_market = any(term in lowered for term in ("market", "price", "rate", "mandi", "selling"))
    if asks_market:
        market_district = district if district in DISTRICT_MARKETS else "Ernakulam"
        rates = market_rates(district=market_district)
        records = rates["records"]
        if matched_crops:
            selected_names = {crop["common_name"] for crop in matched_crops}
            records = [record for record in records if record["crop"] in selected_names]
        if records:
            market_lines = [
                f"{row['crop']} at {row['market']}: ₹{row['rate_per_kg']}/kg "
                f"(₹{row['rate_per_quintal']}/quintal, {row['rate_label']})"
                for row in records[:8]
            ]
            parts.append(
                f"Market rates for {market_district}: {'; '.join(market_lines)}. "
                "Reference prices are not guaranteed sale offers."
            )
            if market_district != district:
                parts.append(
                    f"No nearby reference market is configured for {district}; showing {market_district} rates."
                )
        else:
            parts.append(f"No cached market-rate records match the requested crop in {market_district}.")
        sources.append("Local market rates")

    if not parts:
        parts.append(
            f"The local catalogue contains {len(crops)} crop profiles and district associations for "
            f"{len(KERALA_DISTRICTS)} Kerala districts. Ask about a crop, district, planted-plot health, "
            "or local market rates for a grounded answer."
        )
        sources.append("Local Kerala crop catalogue (SQLite)")

    answer = "\n\n".join(parts)
    if payload.language == "ml":
        settings = get_settings()
        api_key = (settings.gemini_api_key or "").strip() if getattr(settings, "gemini_api_enabled", False) else ""
    else:
        api_key = ""
    if api_key:
        grounded_excerpts = [{"excerpt": part} for part in parts]
        try:
            generated_answer = _generate_research_answer(
                question,
                grounded_excerpts,
                api_key,
                "ml",
            )
        except Exception as error:
            logger.warning(
                "Gemini Malayalam Copilot response failed (%s); using local SQLite answer.",
                type(error).__name__,
            )
        else:
            if generated_answer:
                answer = generated_answer

    return {
        "answer": answer,
        "sources": list(dict.fromkeys(sources)),
        "mode": "local-sqlite",
        "district": district,
    }


def _condition_scores(rgb_pixels: list[tuple[int, int, int]]) -> dict[str, float]:
    total = max(1, len(rgb_pixels))
    yellow = 0
    brown = 0
    dark = 0
    for red, green, blue in rgb_pixels:
        if red > 125 and green > 100 and blue < 115 and abs(red - green) < 75:
            yellow += 1
        if red > green * 1.2 and green > blue * 1.1 and red < 190:
            brown += 1
        if max(red, green, blue) < 75:
            dark += 1
    return {
        "yellow": yellow / total,
        "brown": brown / total,
        "dark": dark / total,
    }


def _image_to_rgb(source_image: Image.Image) -> Image.Image:
    oriented = ImageOps.exif_transpose(source_image)
    if "A" in oriented.getbands() or "transparency" in oriented.info:
        rgba_image = oriented.convert("RGBA")
        white_background = Image.new("RGBA", rgba_image.size, (255, 255, 255, 255))
        return Image.alpha_composite(white_background, rgba_image).convert("RGB")
    return oriented.convert("RGB")


def _load_plant_vision_runtime() -> tuple[Any, Any, Any] | None:
    global _plant_vision_runtime, _plant_vision_load_attempted, _plant_vision_fallback_reason
    if _plant_vision_load_attempted:
        return _plant_vision_runtime
    with _plant_vision_lock:
        if _plant_vision_load_attempted:
            return _plant_vision_runtime
        _plant_vision_load_attempted = True
        try:
            import torch
            from transformers import MobileNetV2ImageProcessor, AutoModelForImageClassification
        except ImportError:
            _plant_vision_fallback_reason = "optional_dependencies_missing"
            return None

        model_path = get_settings().plant_disease_model_path.strip() or PLANT_DISEASE_MODEL_ID
        try:
            processor = MobileNetV2ImageProcessor.from_pretrained(
                model_path,
                local_files_only=True,
            )
            model = AutoModelForImageClassification.from_pretrained(
                model_path,
                local_files_only=True,
            )
        except Exception as error:
            logger.exception(
                "Failed to load local PlantVillage model from %s; using colour-pattern fallback.",
                model_path,
            )
            reason = str(error).casefold()
            missing_local_files = isinstance(error, OSError) and any(
                marker in reason
                for marker in (
                    "not found in cache",
                    "no such file",
                    "no file named",
                    "could not find",
                    "couldn't connect",
                    "cannot find",
                    "could not locate",
                    "does not appear to have a file named",
                )
            )
            _plant_vision_fallback_reason = (
                "model_weights_unavailable"
                if missing_local_files
                else f"model_load_failed: {type(error).__name__}: {error}"
            )
            return None
        model.to("cpu")
        model.eval()
        _plant_vision_runtime = (torch, processor, model)
        _plant_vision_fallback_reason = ""
        return _plant_vision_runtime


def _load_clip_runtime() -> tuple[Any, Any, Any] | None:
    global _clip_runtime, _clip_load_attempted, _clip_fallback_reason
    if _clip_load_attempted:
        return _clip_runtime
    with _clip_lock:
        if _clip_load_attempted:
            return _clip_runtime
        _clip_load_attempted = True
        try:
            import torch
            from transformers import CLIPModel, CLIPProcessor
        except ImportError as error:
            _clip_fallback_reason = f"optional CLIP dependencies are unavailable: {error}"
            logger.info("%s", _clip_fallback_reason)
            return None

        model_path = get_settings().clip_model_path.strip() or "openai/clip-vit-base-patch32"
        try:
            processor = CLIPProcessor.from_pretrained(model_path, local_files_only=True)
            model = CLIPModel.from_pretrained(model_path, local_files_only=True)
        except (OSError, ValueError, RuntimeError) as error:
            _clip_fallback_reason = f"{type(error).__name__}: {error}"
            logger.warning(
                "Local CLIP model %s is unavailable; continuing without Stage 1: %s",
                model_path,
                _clip_fallback_reason,
            )
            return None

        model.to("cpu")
        model.eval()
        _clip_runtime = (torch, processor, model)
        _clip_fallback_reason = ""
        return _clip_runtime


def _clip_scores(
    image: Image.Image,
    prompt_pairs: tuple[tuple[_PromptLabel, str], ...],
) -> list[tuple[_PromptLabel, float]] | None:
    runtime = _load_clip_runtime()
    if runtime is None:
        return None
    torch, processor, model = runtime
    inputs = processor(
        text=[prompt for _, prompt in prompt_pairs],
        images=image,
        return_tensors="pt",
        padding=True,
    )
    with torch.inference_mode():
        logits = model(**inputs).logits_per_image[0]
        probabilities = torch.softmax(logits, dim=-1)
    return [
        (prompt_pairs[index][0], float(probability.item()))
        for index, probability in enumerate(probabilities)
    ]


def _identify_with_clip(image: Image.Image) -> PlantIdentification | None:
    crop_scores = _clip_scores(image, CLIP_CROP_PROMPTS)
    if crop_scores is None:
        return None
    plant_name, crop_confidence = max(crop_scores, key=lambda item: item[1])
    is_plant = plant_name is not None

    part_scores = _clip_scores(image, CLIP_PART_PROMPTS)
    part: PlantPart
    if part_scores is None:
        part = "unknown"
    else:
        part, _ = max(part_scores, key=lambda item: item[1])
    return PlantIdentification(
        plant_name=plant_name,
        plant_part=part,
        confidence=crop_confidence,
        is_plant=is_plant,
    )


def _predict_with_local_vision(
    image: Image.Image,
) -> tuple[list[tuple[str, float]] | None, str, str]:
    runtime = _load_plant_vision_runtime()
    if runtime is None:
        return None, "heuristic_signal", _plant_vision_fallback_reason

    torch, processor, model = runtime
    inputs = processor(images=image, return_tensors="pt")
    with torch.inference_mode():
        logits = model(**inputs).logits[0].detach().cpu()

    temperature = get_settings().plant_disease_temperature
    if temperature is None:
        confidence_method = "softmax"
        temperature = 1.0
    else:
        confidence_method = "temperature_scaled_softmax"
    scaled_logits = logits / temperature
    probabilities = torch.softmax(scaled_logits, dim=-1)
    class_count = int(probabilities.shape[-1])
    if class_count < 2:
        raise ValueError("The local plant-disease model must contain at least two classes.")
    top_count = min(3, class_count)
    scores, indices = torch.topk(probabilities, k=top_count)
    id_to_label = model.config.id2label
    predictions = []
    for score, index in zip(scores, indices):
        class_index = int(index.item())
        label = id_to_label.get(class_index, id_to_label.get(str(class_index), f"Class {class_index}"))
        predictions.append((str(label), float(score.item())))
    return predictions, confidence_method, ""


def _disease_actions(label: str) -> tuple[str, str]:
    normalized = label.casefold()
    if "yellowing" in normalized:
        return (
            "Check soil moisture and inspect both sides of leaves before adding fertilizer.",
            "Use soil-test-guided nutrition and avoid applying fertilizer to waterlogged soil.",
        )
    if any(term in normalized for term in ("water stress", "heat stress")):
        return (
            "Check soil moisture and recent heat exposure; water at the root if the soil is dry.",
            "Maintain even soil moisture and mulch appropriately for the crop.",
        )
    if "healthy" in normalized:
        return (
            "No disease class was top-ranked. Check the whole plant and compare any symptoms that persist.",
            "Use clean tools, maintain suitable spacing, and monitor new growth regularly.",
        )
    if any(term in normalized for term in ("virus", "greening", "mosaic")):
        return (
            "Keep the plant and cuttings separate; ask a Krishi Bhavan officer to confirm the suspected condition before removing plants or applying treatment.",
            "Use healthy planting material, disinfect tools, and monitor for insect vectors.",
        )
    if any(term in normalized for term in ("mite", "spider")):
        return (
            "Inspect leaf undersides and nearby plants for mites or webbing; get local advice before applying a pesticide.",
            "Monitor regularly and conserve beneficial insects by avoiding unnecessary broad-spectrum sprays.",
        )
    if "bacterial" in normalized:
        return (
            "Avoid moving wet foliage, remove severely affected leaves with clean tools, and confirm the condition before treatment.",
            "Reduce leaf-wetness periods, improve airflow, and clean tools between plants.",
        )
    if any(term in normalized for term in ("blight", "spot", "mildew", "rust", "rot", "scorch", "mold")):
        return (
            "Separate visibly affected leaves and inspect nearby plants; consult a local officer before choosing a fungicide.",
            "Improve airflow, avoid overhead watering late in the day, and use clean planting material.",
        )
    return (
        "Inspect the affected leaves and nearby plants; verify the model suggestion with a Krishi Bhavan officer before treatment.",
        "Keep tools clean, avoid prolonged leaf wetness, and monitor for changes.",
    )


def _is_unknown_plant_label(label: str) -> bool:
    return label.strip().casefold().startswith("unknown")


def _format_disease_name(disease_key: str) -> str:
    if _is_unknown_plant_label(disease_key):
        return "Unknown / Unsupported"
    return parse_plantvillage_label(disease_key)[1]


def _normalize_plant_name(plant_name: str) -> str:
    normalized = plant_name.casefold().replace("(maize)", "")
    normalized = normalized.replace("pepper, bell", "bell pepper")
    return " ".join(normalized.split())


def _unrecognized_clip_result(
    identification: PlantIdentification,
) -> LeafScanResponse:
    return LeafScanResponse(
        analysis_mode="model",
        identification_source="clip_only",
        status="uncertain",
        is_uncertain=True,
        is_calibrated=False,
        disease_key="",
        plant_name=None,
        plant_part="unknown",
        disease_name="Uncertain identification",
        confidence=round(identification.confidence * 100, 1),
        health_percentage=None,
        message=(
            "The image does not clearly match a plant, fruit, or leaf. Please try a "
            "clearer close-up of a single leaf, fruit, or plant."
        ),
        top_predictions=[],
        biofertilizer_plan=None,
    )


def _general_identification_response(
    identification: PlantIdentification,
    *,
    message: str | None = None,
) -> LeafScanResponse:
    plant_name = identification.plant_name
    return LeafScanResponse(
        analysis_mode="model",
        identification_source="clip_only",
        status="uncertain",
        is_uncertain=True,
        is_calibrated=False,
        disease_key="",
        plant_name=plant_name,
        plant_part=identification.plant_part,
        disease_name="General Identification",
        confidence=round(identification.confidence * 100, 1),
        health_percentage=None,
        message=message or (
            f"Identified a {identification.plant_part.replace('_', ' ')} of {plant_name}. "
            "The local disease classifier covers leaves of 14 PlantVillage crops only; "
            "this is general identification, not a disease diagnosis."
        ),
        top_predictions=[],
        biofertilizer_plan=general_care_plan_for(plant_name) if plant_name else None,
    )


def _crop_mismatch_response(
    identification: PlantIdentification,
    predictions: list[tuple[str, float]],
    confidence_method: str,
) -> LeafScanResponse:
    top_label, probability = predictions[0]
    predicted_plant, _, _ = (
        (None, "Unknown / Unsupported", False)
        if _is_unknown_plant_label(top_label)
        else parse_plantvillage_label(top_label)
    )
    top_predictions = [
        LeafScanPrediction(
            disease_key=key,
            plant_name=None if _is_unknown_plant_label(key) else parse_plantvillage_label(key)[0],
            disease_name=_format_disease_name(key),
            confidence=round(max(0.0, min(1.0, score)) * 100, 1),
        )
        for key, score in predictions
    ]
    predicted_name = predicted_plant or "Unknown / Unsupported"
    return LeafScanResponse(
        analysis_mode="model",
        identification_source="clip_and_disease_model",
        status="uncertain",
        is_uncertain=True,
        is_calibrated=confidence_method == "temperature_scaled_softmax",
        disease_key=top_label,
        plant_name=identification.plant_name,
        plant_part=identification.plant_part,
        disease_name="Disease model mismatch",
        confidence=round(max(0.0, min(1.0, probability)) * 100, 1),
        health_percentage=None,
        message=(
            f"Stage 1 identified {identification.plant_name} {identification.plant_part}, "
            f"but the leaf disease model's leading class maps to {predicted_name}. "
            "No disease diagnosis or crop-specific treatment is reported."
        ),
        top_predictions=top_predictions,
        biofertilizer_plan=None,
    )


def _ai_vision_diagnosis(
    predictions: list[tuple[str, float]],
    confidence_method: str,
    *,
    identification_source: Literal[
        "clip_and_disease_model",
        "disease_model_only",
    ] = "disease_model_only",
    plant_part: PlantPart | None = None,
    identified_plant_name: str | None = None,
    crop_disagreement_message: str | None = None,
    allow_confident_prediction: bool = False,
) -> LeafScanResponse:
    top_predictions = [
        LeafScanPrediction(
            disease_key=key,
            plant_name=None if _is_unknown_plant_label(key) else parse_plantvillage_label(key)[0],
            disease_name=_format_disease_name(key),
            confidence=round(max(0.0, min(1.0, probability)) * 100, 1),
        )
        for key, probability in predictions
    ]
    top = top_predictions[0]
    threshold = max(
        get_settings().plant_disease_confidence_threshold,
        60.0 if allow_confident_prediction else 0.0,
    )
    margin = top.confidence - (
        top_predictions[1].confidence if len(top_predictions) > 1 else 0.0
    )
    uncertain = top.confidence < threshold or (
        margin < 5.0 and not allow_confident_prediction
    )

    unsupported = _is_unknown_plant_label(top.disease_key)
    if unsupported:
        plant_name = None
        disease_name = "Unknown / Unsupported"
        is_healthy = False
        health_percentage = None
    else:
        model_plant, disease_name, is_healthy = parse_plantvillage_label(top.disease_key)
        plant_name = identified_plant_name or model_plant
        health_percentage = None
        if identification_source == "clip_and_disease_model":
            health_percentage = next(
                (
                    item.confidence
                    for item in top_predictions
                    if not _is_unknown_plant_label(item.disease_key)
                    and _normalize_plant_name(parse_plantvillage_label(item.disease_key)[0])
                    == _normalize_plant_name(plant_name)
                    and parse_plantvillage_label(item.disease_key)[2]
                ),
                None,
            )
    status: Literal["healthy", "diseased", "uncertain"]
    if unsupported:
        status = "uncertain"
    elif uncertain:
        status = "uncertain"
    elif is_healthy:
        status = "healthy"
    else:
        status = "diseased"

    if unsupported:
        message = (
            "This photo does not match a supported crop leaf. Please retake a clear, "
            "well-lit close-up of a single supported crop leaf."
        )
        plan = None
        uncertain = True
    elif identification_source == "disease_model_only":
        status = "uncertain"
        uncertain = True
        message = (
            "Local crop/plant-part identification is unavailable. The disease model "
            "candidates below are not verified against the photographed crop or plant part."
        )
        plant_name = None
        disease_name = "Unverified disease model candidates"
        plan = None
        uncertain = True
    elif crop_disagreement_message:
        message = crop_disagreement_message
        plan = None if uncertain else DISEASE_SOLUTIONS.get(top.disease_key)
    elif uncertain:
        message = (
            "The result is uncertain. Retake the photo as a well-lit, sharp close-up "
            "of a single leaf, with the leaf filling the frame."
        )
        plan = None
    else:
        message = None
        plan = DISEASE_SOLUTIONS.get(top.disease_key)

    if not uncertain and status == "diseased" and health_percentage is None:
        health_percentage = round(max(0.0, 100.0 - top.confidence), 1)

    calibrated = confidence_method == "temperature_scaled_softmax"
    return LeafScanResponse(
        analysis_mode="model",
        identification_source=identification_source,
        status=status,
        is_uncertain=uncertain,
        is_calibrated=calibrated,
        disease_key=top.disease_key,
        plant_name=plant_name,
        plant_part=plant_part,
        disease_name=disease_name,
        confidence=top.confidence,
        health_percentage=health_percentage,
        message=message,
        top_predictions=top_predictions,
        biofertilizer_plan=plan,
    )


def _run_local_vision_pipeline(image: Image.Image) -> LeafScanResponse:
    identification = _identify_with_clip(image)
    if identification is None:
        predictions, confidence_method, fallback_reason = _predict_with_local_vision(image)
        if predictions is not None:
            return _ai_vision_diagnosis(
                predictions,
                confidence_method,
                identification_source="disease_model_only",
            )
        thumbnail = image.copy()
        thumbnail.thumbnail((96, 96))
        sampled_pixels = [
            thumbnail.getpixel((x, y))
            for y in range(thumbnail.height)
            for x in range(thumbnail.width)
        ]
        return _heuristic_diagnosis(_condition_scores(sampled_pixels), fallback_reason)

    if not identification.is_plant:
        return _unrecognized_clip_result(identification)

    normalized_crop = _normalize_plant_name(identification.plant_name or "")
    supported_crop = normalized_crop in PLANTVILLAGE_CROPS
    confidently_unsupported = (
        not supported_crop
        and identification.confidence >= CLIP_UNSUPPORTED_CROP_THRESHOLD
    )
    if identification.plant_part != "leaf" or confidently_unsupported:
        return _general_identification_response(identification)

    try:
        predictions, confidence_method, fallback_reason = _predict_with_local_vision(image)
    except (OSError, RuntimeError, ValueError):
        logger.exception("PlantVillage inference failed after CLIP identified %s.", identification.plant_name)
        return _general_identification_response(
            identification,
            message=(
                f"Identified a {identification.plant_part} of {identification.plant_name}, "
                "but the local leaf disease model could not complete inference. No disease "
                "diagnosis is reported."
            ),
        )
    if predictions is None:
        return _general_identification_response(
            identification,
            message=(
                f"Identified a {identification.plant_part} of {identification.plant_name}. "
                "The local leaf disease model is unavailable, so no disease diagnosis was run."
            ),
        )

    predicted_label = predictions[0][0]
    if _is_unknown_plant_label(predicted_label):
        return _crop_mismatch_response(identification, predictions, confidence_method)
    predicted_crop = parse_plantvillage_label(predicted_label)[0]
    crop_disagrees = _normalize_plant_name(predicted_crop) != normalized_crop
    if crop_disagrees:
        model_confidence = max(0.0, min(1.0, predictions[0][1])) * 100
        if (
            identification.confidence < CLIP_IDENTIFICATION_THRESHOLD
            and model_confidence >= 60.0
        ):
            return _ai_vision_diagnosis(
                predictions,
                confidence_method,
                identification_source="clip_and_disease_model",
                plant_part=identification.plant_part,
                identified_plant_name=predicted_crop,
                crop_disagreement_message=(
                    f"CLIP's crop estimate was {identification.plant_name} "
                    f"({identification.confidence:.0%} confidence), while the disease "
                    f"model predicts {predicted_crop}. The model prediction is shown "
                    "because CLIP's crop confidence was below 45%; verify before treatment."
                ),
                allow_confident_prediction=True,
            )
        return _crop_mismatch_response(identification, predictions, confidence_method)

    allow_confident_prediction = (
        identification.confidence < CLIP_IDENTIFICATION_THRESHOLD
        and predictions[0][1] * 100 >= 60.0
    )
    return _ai_vision_diagnosis(
        predictions,
        confidence_method,
        identification_source="clip_and_disease_model",
        plant_part=identification.plant_part,
        identified_plant_name=identification.plant_name,
        allow_confident_prediction=allow_confident_prediction,
    )


def _heuristic_diagnosis(
    pixel_signals: dict[str, float],
    fallback_reason: str,
) -> LeafScanResponse:
    fungal_signal = pixel_signals["brown"] * 1.25 + pixel_signals["dark"] * 0.8
    yellowing_signal = pixel_signals["yellow"] * 1.4
    water_signal = pixel_signals["brown"] * 0.8 + pixel_signals["yellow"] * 0.5
    if fallback_reason == "optional_dependencies_missing":
        reason = "optional vision dependencies are not installed"
    elif fallback_reason.startswith("model_load_failed:"):
        reason = fallback_reason.removeprefix("model_load_failed:").strip()
    else:
        reason = "pretrained model weights are not present in the local cache"
    _ = (fungal_signal, yellowing_signal, water_signal)
    return LeafScanResponse(
        analysis_mode="color_fallback",
        identification_source="color_fallback",
        status="fallback",
        is_uncertain=True,
        is_calibrated=False,
        disease_key="",
        plant_name=None,
        disease_name="Unconfirmed colour-pattern result",
        confidence=0.0,
        health_percentage=None,
        message=f"Colour-pattern fallback — {reason}. No disease diagnosis or dosage is confirmed.",
        top_predictions=[],
        biofertilizer_plan=None,
    )


def _rgb_image_bytes(image: Image.Image, mime_type: str) -> bytes:
    format_by_mime = {
        "image/jpeg": "JPEG",
        "image/png": "PNG",
        "image/webp": "WEBP",
    }
    buffer = io.BytesIO()
    image.save(buffer, format=format_by_mime[mime_type])
    return buffer.getvalue()


def _ensure_gemini_plan_safety(plan: BioFertilizerPlan) -> BioFertilizerPlan:
    required_note = (
        "Preliminary visual screening, not a lab diagnosis. Do not mix live bio-agents with "
        "chemical fungicides. Verify with a local Krishi Bhavan agricultural officer before "
        "large-scale application."
    )
    note = plan.agronomic_note.strip()
    required_phrases = (
        "preliminary visual screening",
        "not a lab diagnosis",
        "do not mix live bio-agents with chemical fungicides",
        "krishi bhavan",
        "before large-scale application",
    )
    if not all(phrase in note.casefold() for phrase in required_phrases):
        note = f"{note} {required_note}"
    return plan.model_copy(update={"agronomic_note": note})


def _fallback_disease_plan(plant_name: str, disease_name: str) -> BioFertilizerPlan:
    def normalized_disease(value: str) -> str:
        normalized = re.sub(r"\s+", " ", value.casefold()).strip()
        crop_prefix = plant_name.casefold()
        if normalized.startswith(crop_prefix):
            normalized = normalized[len(crop_prefix) :].strip()
        return normalized.removeprefix("with ").strip(" -")

    crop_plans: list[tuple[str, BioFertilizerPlan]] = []
    for label, plan in DISEASE_SOLUTIONS.items():
        candidate_plant, candidate_disease, is_healthy = parse_plantvillage_label(label)
        if candidate_plant.casefold() == plant_name.casefold() and not is_healthy:
            crop_plans.append((candidate_disease, plan))
    requested_disease = normalized_disease(disease_name)
    for candidate_disease, plan in crop_plans:
        if normalized_disease(candidate_disease) == requested_disease:
            return plan
    if crop_plans:
        return crop_plans[0][1]

    fallback = next(
        (
            plan
            for label, plan in DISEASE_SOLUTIONS.items()
            if not parse_plantvillage_label(label)[2]
        ),
        None,
    )
    if fallback is None:
        raise RuntimeError("No diseased bio-fertilizer fallback is available.")
    return fallback


def _map_gemini_analysis(analysis: GeminiLeafAnalysis) -> LeafScanResponse:
    is_plant = bool(analysis.is_plant_or_produce and analysis.plant_name and analysis.plant_name.strip())
    uncertain = analysis.status == "uncertain" or not is_plant
    status: Literal["healthy", "diseased", "uncertain"] = (
        "uncertain" if uncertain else analysis.status
    )
    plant_name = analysis.plant_name.strip() if is_plant and analysis.plant_name else None
    plant_part = analysis.plant_part if is_plant else "unknown"
    disease_name = (
        "Uncertain"
        if uncertain
        else "Healthy"
        if status == "healthy"
        else analysis.disease_name
    )

    plan = None if uncertain else analysis.biofertilizer_plan
    if not uncertain and status == "diseased" and plan is None and plant_name:
        plan = _fallback_disease_plan(plant_name, disease_name)
    if not uncertain and status == "healthy" and plan is None and plant_name:
        plan = general_care_plan_for(plant_name)
    if plan is not None:
        plan = _ensure_gemini_plan_safety(plan)

    confidence = round(analysis.confidence, 1)
    disease_key = f"{plant_name} - {disease_name}" if plant_name and not uncertain else ""
    top_predictions = (
        [
            LeafScanPrediction(
                disease_key=disease_key,
                plant_name=plant_name,
                disease_name=disease_name,
                confidence=confidence,
            )
        ]
        if not uncertain and plant_name
        else []
    )
    message = None
    if uncertain:
        message = (
            "The image is unclear or does not show a supported plant or produce. "
            "Please retake a clear, well-lit close-up of a single leaf, fruit, or plant."
        )

    return LeafScanResponse(
        analysis_mode="gemini_vision",
        identification_source="gemini_vision",
        status=status,
        is_uncertain=uncertain,
        is_calibrated=False,
        disease_key=disease_key,
        plant_name=plant_name,
        plant_part=plant_part,
        disease_name=disease_name,
        visible_symptoms=analysis.visible_symptoms.strip(),
        confidence=confidence,
        health_percentage=None if uncertain else analysis.health_percentage,
        message=message,
        top_predictions=top_predictions,
        biofertilizer_plan=plan,
    )


def _generate_gemini_content(image_bytes: bytes, mime_type: str) -> Any:
    from google import genai
    from google.genai import types

    settings = get_settings()
    api_key = (settings.gemini_api_key or "").strip()
    if not api_key or not getattr(settings, "gemini_api_enabled", False):
        raise RuntimeError("Gemini Vision is not configured.")

    client = genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(
            timeout=round(settings.gemini_timeout_seconds * 1000),
        ),
    )
    image_part = types.Part.from_bytes(data=image_bytes, mime_type=mime_type)
    return client.models.generate_content(
        model=settings.gemini_vision_model,
        contents=[
            "Identify the crop and plant part, describe only visible symptoms, and follow the output rules.",
            image_part,
        ],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=_gemini_response_schema(),
            temperature=0.1,
            system_instruction=GEMINI_SYSTEM_INSTRUCTION,
        ),
    )


def _clean_gemini_schema_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: _clean_gemini_schema_value(nested_value)
            for key, nested_value in value.items()
            if key not in {"additionalProperties", "additional_properties", "$schema"}
        }
    if isinstance(value, list):
        return [_clean_gemini_schema_value(item) for item in value]
    return value


def _gemini_response_schema() -> dict[str, Any]:
    return _clean_gemini_schema_value(GeminiLeafAnalysis.model_json_schema())


def _analyze_gemini_image(image_bytes: bytes, mime_type: str) -> LeafScanResponse:
    response = _generate_gemini_content(image_bytes, mime_type)
    parsed = getattr(response, "parsed", None)
    if isinstance(parsed, GeminiLeafAnalysis):
        analysis = parsed
    elif parsed is not None:
        analysis = GeminiLeafAnalysis.model_validate(parsed)
    else:
        response_text = getattr(response, "text", None)
        if not response_text:
            raise ValueError("Gemini returned no structured response.")
        analysis = GeminiLeafAnalysis.model_validate_json(response_text)
    return _map_gemini_analysis(analysis)


def _redact_gemini_error(error: Exception, api_key: str | None) -> str:
    message = str(error)
    if api_key:
        for secret in {
            api_key,
            quote(api_key, safe=""),
            quote_plus(api_key),
        }:
            message = message.replace(secret, "[REDACTED]")
    return message


def _soil_analysis_schema() -> dict[str, Any]:
    return _clean_gemini_schema_value(SoilAnalysisResponse.model_json_schema())


def _soil_unavailable_response() -> SoilAnalysisResponse:
    return SoilAnalysisResponse(
        input_kind="unclear",
        soil_type="unknown",
        soil_ph=None,
        nitrogen_note=None,
        phosphorus_note=None,
        potassium_note=None,
        organic_carbon_note=None,
        confidence_note=(
            "AI analysis is unavailable; no soil measurements were read or estimated. "
            "Enter values manually and confirm with a local Krishi Bhavan soil test."
        ),
        requires_review=True,
        analysis_mode="unavailable",
    )


def _generate_soil_analysis(
    content: bytes,
    mime_type: str,
    api_key: str,
) -> SoilAnalysisResponse:
    from google import genai
    from google.genai import types

    settings = get_settings()
    client = genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(
            timeout=round(settings.gemini_timeout_seconds * 1000),
        ),
    )
    file_part = types.Part.from_bytes(data=content, mime_type=mime_type)
    response = client.models.generate_content(
        model=settings.gemini_vision_model,
        contents=[
            (
                "Inspect this file as either a Soil Health Card or a bare soil photo. "
                "Extract only legible printed card values; for photos, estimate soil type only."
            ),
            file_part,
        ],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=_soil_analysis_schema(),
            temperature=0.1,
            system_instruction=SOIL_ANALYSIS_SYSTEM_INSTRUCTION,
        ),
    )
    parsed = getattr(response, "parsed", None)
    if isinstance(parsed, SoilAnalysisResponse):
        analysis = parsed
    elif parsed is not None:
        analysis = SoilAnalysisResponse.model_validate(parsed)
    else:
        response_text = getattr(response, "text", None)
        if not response_text:
            raise ValueError("Gemini returned no structured soil analysis.")
        analysis = SoilAnalysisResponse.model_validate_json(response_text)

    updates: dict[str, Any] = {
        "requires_review": True,
        "analysis_mode": "gemini_vision",
    }
    if analysis.input_kind == "soil_photo":
        updates.update(
            soil_ph=None,
            nitrogen_note=None,
            phosphorus_note=None,
            potassium_note=None,
            organic_carbon_note=None,
            confidence_note=(
                "Soil type is a visual estimate only; a bare soil photo cannot provide "
                "measured pH or nutrient values."
            ),
        )
    elif analysis.input_kind == "unclear":
        updates.update(
            soil_type="unknown",
            soil_ph=None,
            nitrogen_note=None,
            phosphorus_note=None,
            potassium_note=None,
            organic_carbon_note=None,
            confidence_note=(
                "No readable Soil Health Card or soil photo was identified; no soil values were extracted."
            ),
        )
    return analysis.model_copy(update=updates)


@router.post("/api/soil/analyze", response_model=SoilAnalysisResponse)
async def analyze_soil(file: UploadFile = File(...)) -> SoilAnalysisResponse:
    mime_by_suffix = {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".webp": "image/webp",
        ".pdf": "application/pdf",
    }
    suffix = Path(file.filename or "").suffix.casefold()
    mime_type = file.content_type or ""
    if suffix not in mime_by_suffix or mime_by_suffix[suffix] != mime_type:
        raise HTTPException(
            status_code=400,
            detail="Upload a JPEG, PNG, WebP image, or PDF Soil Health Card.",
        )

    content = await file.read(MAX_SOIL_ANALYSIS_BYTES + 1)
    if len(content) > MAX_SOIL_ANALYSIS_BYTES:
        raise HTTPException(status_code=413, detail="Soil files must be 10 MiB or smaller.")
    if not content:
        raise HTTPException(status_code=400, detail="The selected soil file is empty.")

    if mime_type == "application/pdf":
        if not content.startswith(b"%PDF-"):
            raise HTTPException(status_code=400, detail="The selected PDF is corrupt or unreadable.")
        try:
            reader = PdfReader(io.BytesIO(content), strict=False)
            if reader.is_encrypted and reader.decrypt("") == 0:
                raise HTTPException(status_code=400, detail="Password-protected PDFs are not supported.")
            if not reader.pages:
                raise HTTPException(status_code=400, detail="The selected PDF contains no readable pages.")
        except HTTPException:
            raise
        except (EmptyFileError, PdfReadError, OSError, ValueError) as error:
            raise HTTPException(status_code=400, detail="The selected PDF is corrupt or unreadable.") from error
    else:
        image_format_by_mime = {
            "image/jpeg": "JPEG",
            "image/png": "PNG",
            "image/webp": "WEBP",
        }
        try:
            with Image.open(io.BytesIO(content)) as source_image:
                source_image.verify()
            with Image.open(io.BytesIO(content)) as source_image:
                if source_image.format != image_format_by_mime[mime_type]:
                    raise HTTPException(
                        status_code=400,
                        detail="The soil image content does not match its file type.",
                    )
                if source_image.width * source_image.height > MAX_IMAGE_PIXELS:
                    raise HTTPException(status_code=400, detail="Soil image dimensions are too large.")
        except HTTPException:
            raise
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError, ValueError) as error:
            raise HTTPException(status_code=400, detail="The selected soil image is corrupt or unreadable.") from error

    settings = get_settings()
    api_key = (settings.gemini_api_key or "").strip() if getattr(settings, "gemini_api_enabled", False) else ""
    if not api_key:
        return _soil_unavailable_response()
    try:
        return await asyncio.to_thread(_generate_soil_analysis, content, mime_type, api_key)
    except Exception as error:
        logger.warning(
            "Gemini soil analysis failed (%s): %s",
            type(error).__name__,
            _redact_gemini_error(error, api_key),
        )
        return _soil_unavailable_response()


def _soil_category_matches(soil_type: SoilType, profile_soil: str) -> bool:
    soil_terms: dict[SoilType, tuple[str, ...]] = {
        "coastal_sandy": ("sandy", "coastal"),
        "laterite": ("lateritic",),
        "alluvial": ("alluvial",),
        "loamy": ("loam",),
        "wetland_clay": ("clay", "paddy", "water-retentive"),
        "unknown": (),
    }
    return any(term in profile_soil.casefold() for term in soil_terms[soil_type])


SOIL_PRIMARY_CROP: dict[SoilType, str] = {
    "coastal_sandy": "Coconut",
    "laterite": "Rubber",
    "alluvial": "Banana",
    "loamy": "Black Pepper",
    "wetland_clay": "Rice",
    "unknown": "",
}


@lru_cache(maxsize=1)
def _load_crop_recommendation_artifact() -> dict[str, Any] | None:
    artifact_path = ROOT / "backend" / "models" / "ml" / "crop_recommendation.joblib"
    if not artifact_path.is_file():
        return None
    try:
        import joblib

        return joblib.load(artifact_path)
    except Exception as error:
        logger.warning("Local crop recommendation artifact could not be loaded: %s", type(error).__name__)
        return None


def _crop_model_predictions(payload: SoilRecommendationRequest) -> tuple[str, dict[str, float], float | None]:
    available = (
        payload.nitrogen,
        payload.phosphorus,
        payload.potassium,
        payload.temperature_c,
        payload.humidity_percent,
        payload.soil_ph,
        payload.rainfall_mm,
    )
    if any(value is None for value in available):
        return "catalogue_only", {}, None

    artifact = _load_crop_recommendation_artifact()
    if artifact is None:
        return "catalogue_only", {}, None

    import numpy as np

    features = artifact["features"]
    values_by_name = dict(zip(("N", "P", "K", "temperature", "humidity", "ph", "rainfall"), available))
    values = np.asarray([[values_by_name[name] for name in features]], dtype=float)
    model = artifact["model"]
    scaler = artifact.get("scaler")
    if scaler is not None:
        values = scaler.transform(values)
    if hasattr(model, "predict_proba"):
        probabilities = model.predict_proba(values)[0]
    else:
        predictions = model.predict(values)
        encoded = int(predictions[0])
        classes = artifact["label_encoder"].classes_
        probabilities = np.zeros(len(classes), dtype=float)
        probabilities[encoded] = 1.0

    encoder = artifact["label_encoder"]
    ranked = sorted(
        ((str(label).strip(), float(probability)) for label, probability in zip(encoder.classes_, probabilities)),
        key=lambda item: item[1],
        reverse=True,
    )
    crop_aliases = {
        "blackgram": "Blackgram",
        "kidneybeans": "Kidney Beans",
        "mungbean": "Mung Bean",
        "mothbeans": "Moth Beans",
        "pigeonpeas": "Pigeon Peas",
    }
    top_predictions = {
        crop_aliases.get(name.casefold().replace(" ", ""), name.title()): probability
        for name, probability in ranked[:5]
    }
    confidence = ranked[0][1] if ranked else None
    return str(artifact["model_name"]), top_predictions, confidence


@router.post(
    "/api/soil/recommend",
    response_model=SoilRecommendationResponse,
)
def recommend_soil_crops(payload: SoilRecommendationRequest) -> SoilRecommendationResponse:
    district = next(
        (name for name in KERALA_DISTRICTS if name.casefold() == payload.district.casefold()),
        None,
    )
    if district is None:
        raise HTTPException(status_code=422, detail="Choose one of Kerala's 14 districts.")

    model_name, model_predictions, model_confidence = _crop_model_predictions(payload)
    missing_evidence = sum(
        value is None
        for value in (
            payload.nitrogen,
            payload.phosphorus,
            payload.potassium,
            payload.temperature_c,
            payload.humidity_percent,
            payload.soil_ph,
            payload.rainfall_mm,
            payload.soil_type,
        )
    )

    with _connection() as connection:
        rows = connection.execute(
            """
            SELECT crop.common_name, profile.soil_type AS profile_soil,
                   profile.soil_ph_min, profile.soil_ph_max,
                   association.suitability_status
            FROM district_crop_associations AS association
            JOIN districts ON districts.id = association.district_id
            JOIN catalogue_crops AS crop ON crop.id = association.crop_id
            JOIN crop_profiles AS profile ON profile.crop_id = crop.id
            WHERE districts.name = ? COLLATE NOCASE
                AND association.suitability_status != 'not_suitable'
            """,
            (district,),
        ).fetchall()

    ranked: list[tuple[int, CropMatch]] = []
    for row in rows:
        score = 2 if row["suitability_status"] == "suitable" else 1
        if row["common_name"] == SOIL_PRIMARY_CROP[payload.soil_type or "unknown"]:
            score += 10
        model_probability = model_predictions.get(row["common_name"], 0.0)
        if model_probability:
            score += max(1, round(model_probability * 6))
        soil_matches: bool | None = None
        if payload.soil_type not in (None, "unknown"):
            soil_matches = _soil_category_matches(payload.soil_type, row["profile_soil"])
            score += 2 if soil_matches else -1

        ph_in_range: bool | None = None
        ph_near_range = False
        if payload.soil_ph is not None:
            ph_in_range = row["soil_ph_min"] <= payload.soil_ph <= row["soil_ph_max"]
            ph_near_range = (
                payload.soil_ph >= row["soil_ph_min"] - 0.5
                and payload.soil_ph <= row["soil_ph_max"] + 0.5
            )
            score += 2 if ph_in_range else (0 if ph_near_range else -2)

        if payload.soil_ph is not None and not ph_near_range:
            fit_level: Literal["best_fit", "moderate", "needs_amendment"] = "needs_amendment"
        elif soil_matches is True and ph_in_range is True:
            fit_level = "best_fit"
        else:
            fit_level = "moderate"
        if (
            payload.soil_type == "coastal_sandy"
            and row["common_name"] in {"Black Pepper", "Cardamom"}
            and fit_level == "best_fit"
        ):
            fit_level = "moderate"

        if payload.language == "ml":
            details = [
                "ജില്ലാ വിള ബന്ധം രേഖപ്പെടുത്തിയിട്ടുണ്ട്"
                + (" (പരിശോധനയിൽ)" if row["suitability_status"] == "under_review" else "")
            ]
            if soil_matches is True:
                details.append("നൽകിയ മണ്ണിന്റെ തരം വിളയുടെ മണ്ണ് വിവരണവുമായി പൊരുത്തപ്പെടുന്നു")
            elif soil_matches is False:
                details.append("നൽകിയ മണ്ണിന്റെ തരം വിളയുടെ മണ്ണ് വിവരണവുമായി പൊരുത്തപ്പെടുന്നില്ല")
            elif payload.soil_type in (None, "unknown"):
                details.append("മണ്ണിന്റെ തരം നൽകിയിട്ടില്ല")
            if ph_in_range is True:
                details.append(f"pH വിളയുടെ പ്രൊഫൈൽ പരിധിക്കുള്ളിലാണ് ({row['soil_ph_min']}-{row['soil_ph_max']})")
            elif payload.soil_ph is not None:
                details.append(f"പ്രൊഫൈൽ pH പരിധി {row['soil_ph_min']}-{row['soil_ph_max']} ആണ്")
            reason = "; ".join(details) + "."
        else:
            details = [
                "Recorded district crop association"
                + (" (under review)" if row["suitability_status"] == "under_review" else "")
            ]
            if soil_matches is True:
                details.append("entered soil type aligns with the crop profile description")
            elif soil_matches is False:
                details.append("entered soil type differs from the crop profile description")
            elif payload.soil_type in (None, "unknown"):
                details.append("soil type was not entered")
            if ph_in_range is True:
                details.append(
                    f"pH is within the profile range ({row['soil_ph_min']}-{row['soil_ph_max']})"
                )
            elif payload.soil_ph is not None:
                details.append(f"profile pH range is {row['soil_ph_min']}-{row['soil_ph_max']}")
            reason = "; ".join(details) + "."
        if model_probability:
            reason = (
                f"{reason[:-1]} Local classifier raw score: {model_probability:.0%}; "
                "not calibrated and not independently validated for Kerala."
            )
        ranked.append(
            (score, CropMatch(crop=row["common_name"], fit_level=fit_level, reason=reason))
        )

    ranked.sort(key=lambda item: (-item[0], item[1].crop.casefold()))
    crop_matches = [match for _, match in ranked[:5]]
    if model_name == "catalogue_only":
        uncertainty = "high"
    elif model_confidence is not None and model_confidence >= 0.45 and missing_evidence <= 2:
        uncertainty = "moderate"
    else:
        uncertainty = "high"
    evidence_sources = [
        "Recorded Kerala district crop associations",
        "Existing crop-profile soil and pH ranges",
    ]
    if model_name != "catalogue_only":
        evidence_sources.append(f"Local trained crop recommendation artifact ({model_name})")
        evidence_sources.append("General crop dataset; Kerala transfer has not been independently validated")
    if payload.temperature_c is not None or payload.humidity_percent is not None or payload.rainfall_mm is not None:
        evidence_sources.append("Available live or cached weather values")
    if payload.nitrogen is not None or payload.phosphorus is not None or payload.potassium is not None:
        evidence_sources.append("Manually entered or card-reviewed soil parameters")
    area_parts = [
        part
        for part in (payload.panchayath, payload.block_name, district)
        if part
    ]
    area_label = ", ".join(area_parts)
    if payload.language == "ml":
        local_advisor = f"{payload.panchayath} കൃഷിഭവൻ" if payload.panchayath else "പ്രാദേശിക കൃഷിഭവൻ"
        recommendation_note = (
            f"{area_label}-നുള്ള സൂചനാപരമായ ക്രമീകരണമാണിത്. ജില്ലാ വിള ബന്ധങ്ങളും നിലവിലുള്ള വിള പ്രൊഫൈലിലെ "
            "മണ്ണ് വിവരണവും pH പരിധിയും മാത്രമാണ് ഉപയോഗിച്ചത്; പഞ്ചായത്ത് തല മണ്ണ് ലാബ് വിവരങ്ങൾ ലഭ്യമല്ല. "
            f"മണ്ണ് പരിശോധനയും കൃത്യമായ നിർദ്ദേശങ്ങളും {local_advisor}-നോട് ഉറപ്പാക്കുക."
        )
        if model_name != "catalogue_only":
            recommendation_note += f" പ്രാദേശിക മോഡൽ അനിശ്ചിതത്വം: {uncertainty}; ഫീൽഡ് പരിശോധന ആവശ്യമാണ്."
        else:
            recommendation_note += " മണ്ണ്/കാലാവസ്ഥ പാരാമീറ്ററുകൾ അപര്യാപ്തമായതിനാൽ ലോക്കൽ ML സ്കോർ ലഭ്യമല്ല."
        if payload.soil_ph is not None and payload.soil_ph < 5.5:
            recommendation_note += (
                " നൽകിയ pH 5.5-ൽ താഴെയാണ്; അമ്ലത്വവും ചുണ്ണാമ്പിന്റെ ആവശ്യകതയും അളവും മണ്ണ് പരിശോധനയിലൂടെ "
                "ഉറപ്പാക്കാതെ ചുണ്ണാമ്പ് പ്രയോഗിക്കരുത്."
            )
        if not crop_matches:
            recommendation_note += " ഈ ജില്ലയ്ക്ക് പ്രാദേശിക വിള ബന്ധങ്ങൾ കണ്ടെത്താനായില്ല."
    else:
        local_advisor = (
            f"{payload.panchayath} Krishi Bhavan"
            if payload.panchayath
            else "the local Krishi Bhavan"
        )
        recommendation_note = (
            f"Indicative ranking for {area_label}. It uses recorded district crop associations and existing "
            "crop-profile soil descriptions and pH ranges only; no Panchayath-level soil-lab data is used. "
            f"Confirm the soil test and exact advice with {local_advisor}."
        )
        if model_name != "catalogue_only":
            recommendation_note += f" Local model signal: {uncertainty}. The training data has not been independently validated for Kerala, so field verification is required."
        else:
            recommendation_note += " Soil/weather parameters are incomplete, so no local ML score was used."
        if payload.soil_ph is not None and payload.soil_ph < 5.5:
            recommendation_note += (
                " The entered pH is acidic (<5.5); do not apply lime without a soil test confirming whether "
                "it is needed and the exact dosage."
            )
        if not crop_matches:
            recommendation_note += " No district crop associations were found for this district."

    return SoilRecommendationResponse(
        recommended_crops=[match.crop for match in crop_matches],
        recommendation_note=recommendation_note,
        crop_matches=crop_matches,
        model_name=model_name,
        confidence=round(model_confidence, 4) if model_confidence is not None else None,
        uncertainty=uncertainty,
        evidence_sources=evidence_sources,
    )


@router.post("/api/diagnose")
async def diagnose_crop(
    file: UploadFile = File(...),
    district: str | None = Form(default=None, max_length=40),
) -> LeafScanResponse:
    if file.content_type not in {"image/jpeg", "image/png", "image/webp"}:
        raise HTTPException(status_code=400, detail="Upload a JPEG, PNG, or WebP leaf photo.")
    image_bytes = await file.read(MAX_DIAGNOSIS_BYTES + 1)
    if len(image_bytes) > MAX_DIAGNOSIS_BYTES:
        raise HTTPException(status_code=413, detail="Leaf image must be 6 MB or smaller.")
    try:
        with Image.open(io.BytesIO(image_bytes)) as source_image:
            source_image.verify()
        with Image.open(io.BytesIO(image_bytes)) as source_image:
            rgb_image = _image_to_rgb(source_image)
            if rgb_image.width * rgb_image.height > MAX_IMAGE_PIXELS:
                raise HTTPException(
                    status_code=400,
                    detail="Leaf image dimensions are too large.",
                )
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
        raise HTTPException(status_code=400, detail="The uploaded file is not a readable leaf image.") from error

    settings = get_settings()
    api_key = (settings.gemini_api_key or "").strip() if getattr(settings, "gemini_api_enabled", False) else ""
    if api_key:
        try:
            normalized_bytes = _rgb_image_bytes(rgb_image, file.content_type)
            diagnosis = await asyncio.to_thread(
                _analyze_gemini_image, normalized_bytes, file.content_type
            )
            return _attach_spray_window(diagnosis, district) if district else diagnosis
        except Exception as error:
            logger.warning(
                "Gemini Vision analysis failed (%s); using local vision fallback: %s",
                type(error).__name__,
                _redact_gemini_error(error, api_key),
            )

    try:
        diagnosis = await asyncio.to_thread(_run_local_vision_pipeline, rgb_image.copy())
        return _attach_spray_window(diagnosis, district) if district else diagnosis
    except (OSError, RuntimeError, ValueError) as error:
        raise HTTPException(
            status_code=503,
            detail="The local vision model is installed but inference failed; check the model runtime and weights.",
        ) from error
