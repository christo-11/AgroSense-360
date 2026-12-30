"""Strict PlantVillage disease-to-biofertilizer knowledge base."""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ApplicationStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    step: int = Field(ge=1)
    timing: Literal["morning", "evening", "morning_or_evening", "as_needed"]
    instruction: str = Field(min_length=1)


class BioFertilizerPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    primary_biofertilizers: list[str] = Field(min_length=1)
    exact_dosage: str = Field(min_length=1)
    application_steps: list[ApplicationStep] = Field(min_length=3, max_length=4)
    agronomic_note: str = Field(min_length=1)


class LeafScanPrediction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    disease_key: str
    plant_name: str | None
    disease_name: str
    confidence: float = Field(ge=0.0, le=100.0)


class SprayWindow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["safe", "caution", "delay", "unavailable"]
    note: str = Field(min_length=1)


class LeafScanResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    analysis_mode: Literal["model", "color_fallback", "gemini_vision"]
    identification_source: Literal[
        "clip_and_disease_model",
        "clip_only",
        "disease_model_only",
        "color_fallback",
        "gemini_vision",
    ] = "color_fallback"
    status: Literal["healthy", "diseased", "uncertain", "fallback"]
    is_uncertain: bool
    is_calibrated: bool
    disease_key: str
    plant_name: str | None
    plant_part: Literal["leaf", "fruit", "stem", "whole_plant", "unknown"] | None = None
    disease_name: str
    visible_symptoms: str | None = None
    confidence: float = Field(ge=0.0, le=100.0)
    health_percentage: float | None = Field(default=None, ge=0.0, le=100.0)
    message: str | None = None
    top_predictions: list[LeafScanPrediction]
    biofertilizer_plan: BioFertilizerPlan | None = None
    spray_window: SprayWindow | None = None


PLANTVILLAGE_CLASS_KEYS = (
    "Apple Scab",
    "Apple with Black Rot",
    "Cedar Apple Rust",
    "Healthy Apple",
    "Healthy Blueberry Plant",
    "Cherry with Powdery Mildew",
    "Healthy Cherry Plant",
    "Corn (Maize) with Cercospora and Gray Leaf Spot",
    "Corn (Maize) with Common Rust",
    "Corn (Maize) with Northern Leaf Blight",
    "Healthy Corn (Maize) Plant",
    "Grape with Black Rot",
    "Grape with Esca (Black Measles)",
    "Grape with Isariopsis Leaf Spot",
    "Healthy Grape Plant",
    "Orange with Citrus Greening",
    "Peach with Bacterial Spot",
    "Healthy Peach Plant",
    "Bell Pepper with Bacterial Spot",
    "Healthy Bell Pepper Plant",
    "Potato with Early Blight",
    "Potato with Late Blight",
    "Healthy Potato Plant",
    "Healthy Raspberry Plant",
    "Healthy Soybean Plant",
    "Squash with Powdery Mildew",
    "Strawberry with Leaf Scorch",
    "Healthy Strawberry Plant",
    "Tomato with Bacterial Spot",
    "Tomato with Early Blight",
    "Tomato with Late Blight",
    "Tomato with Leaf Mold",
    "Tomato with Septoria Leaf Spot",
    "Tomato with Spider Mites or Two-spotted Spider Mite",
    "Tomato with Target Spot",
    "Tomato Yellow Leaf Curl Virus",
    "Tomato Mosaic Virus",
    "Healthy Tomato Plant",
)


_PLANT_NAME_PREFIXES = (
    "Black Pepper",
    "Cardamom",
    "Coconut",
    "Banana",
    "Mango",
    "Corn (Maize)",
    "Bell Pepper",
    "Apple",
    "Blueberry",
    "Cherry",
    "Grape",
    "Orange",
    "Peach",
    "Potato",
    "Raspberry",
    "Soybean",
    "Squash",
    "Strawberry",
    "Tomato",
)


def parse_plantvillage_label(label: str) -> tuple[str, str, bool]:
    """Return plant, disease display name, and healthy-class flag."""
    normalized = label.strip()
    if "___" in normalized:
        plant_name, disease_name = normalized.split("___", 1)
        plant_name = plant_name.replace("_(", " (").replace("_", " ").replace(", ", ", ")
        plant_name = " ".join(plant_name.split())
        disease_name = disease_name.replace("_", " ").strip()
        is_healthy = disease_name.casefold() == "healthy"
        if not is_healthy:
            disease_name = re.sub(
                r"\b([a-z])",
                lambda match: match.group(1).upper(),
                disease_name,
            )
        return plant_name, "Healthy" if is_healthy else disease_name, is_healthy

    if re.search(r"\bhealthy\b", normalized, flags=re.IGNORECASE):
        plant_name = normalized
        if plant_name.casefold().startswith("healthy "):
            plant_name = plant_name[len("Healthy "):]
        if plant_name.casefold().endswith(" plant"):
            plant_name = plant_name[:-len(" Plant")]
        return plant_name, "Healthy", True

    if normalized == "Cedar Apple Rust":
        return "Apple", normalized, False

    plant_name = next(
        (name for name in _PLANT_NAME_PREFIXES if normalized.startswith(name)),
        "",
    )
    if not plant_name:
        return normalized, normalized, False

    disease_name = normalized[len(plant_name):].strip()
    if disease_name.casefold().startswith("with "):
        disease_name = disease_name[5:].strip()
    return plant_name, disease_name, False


def _disease_plan(
    *,
    agents: tuple[str, ...],
    dosage: str,
    method: Literal["foliar", "soil"],
    note: str,
) -> BioFertilizerPlan:
    method_text = (
        "Mix with clean water and spray evenly on both leaf surfaces until wet."
        if method == "foliar"
        else "Mix the specified quantity into clean water and drench the crop root zone."
    )
    return BioFertilizerPlan(
        primary_biofertilizers=list(agents),
        exact_dosage=dosage,
        application_steps=[
            ApplicationStep(step=1, timing="morning_or_evening", instruction=method_text),
            ApplicationStep(step=2, timing="morning_or_evening", instruction="Repeat once every 7-10 days for 2-3 applications, or sooner only if a local officer advises it."),
            ApplicationStep(step=3, timing="as_needed", instruction="Observe treated plants and verify the diagnosis before a large-scale application."),
        ],
        agronomic_note=(
            note
            + " Do not mix live bio-agents with chemical fungicides or bactericides; maintain adequate soil moisture."
            + " This is preliminary screening, not a confirmed diagnosis."
        ),
    )


def _healthy_plan(crop: str) -> BioFertilizerPlan:
    return _disease_plan(
        agents=("Azospirillum", "Pseudomonas fluorescens", "VAM"),
        dosage="20g Azospirillum and 20g Pseudomonas fluorescens per litre of water; VAM 2kg mixed with 50kg well-decomposed FYM/compost",
        method="soil",
        note=(
            f"Use the {crop}-specific preventive plan only under local soil and cultivar guidance. "
            "Confirm dosage with a Krishi Bhavan agricultural officer before large-scale application."
        ),
    )


DISEASE_SOLUTIONS: dict[str, BioFertilizerPlan] = {}

for _class_key in PLANTVILLAGE_CLASS_KEYS:
    _plant_name, _, _is_healthy = parse_plantvillage_label(_class_key)
    if _is_healthy:
        DISEASE_SOLUTIONS[_class_key] = _healthy_plan(_plant_name)
    else:
        DISEASE_SOLUTIONS[_class_key] = _disease_plan(
            agents=("Pseudomonas fluorescens", "Trichoderma viride", "Bacillus subtilis"),
            dosage="20g Pseudomonas fluorescens or Trichoderma viride per litre of water; 2kg Bacillus subtilis mixed with 50kg well-decomposed FYM/compost",
            method="foliar",
            note="Use only after isolating severely affected leaves and confirming the PlantVillage class.",
        )


assert len(PLANTVILLAGE_CLASS_KEYS) == 38
assert set(DISEASE_SOLUTIONS) == set(PLANTVILLAGE_CLASS_KEYS)


def _kerala_healthy_plan(crop: str) -> BioFertilizerPlan:
    return BioFertilizerPlan(
        primary_biofertilizers=["Azospirillum", "VAM"],
        exact_dosage=(
            "Apply 20g Azospirillum per plant mixed with 2kg well-decomposed FYM/compost; "
            "apply 50g VAM per planting pit."
        ),
        application_steps=[
            ApplicationStep(step=1, timing="morning_or_evening", instruction=f"Apply the {crop} dose around the active root zone and cover lightly with moist soil."),
            ApplicationStep(step=2, timing="as_needed", instruction="Keep the treated root zone evenly moist; do not apply into standing water."),
            ApplicationStep(step=3, timing="as_needed", instruction="Repeat only at the locally recommended crop stage after checking the product label."),
        ],
        agronomic_note=(
            "Starter preventive template only. Confirm crop age, product viability and dosage with a "
            "Krishi Bhavan agricultural officer before field use; do not mix live bio-agents with chemical fungicides."
        ),
    )


def _kerala_disease_plan(
    crop: str,
    disease: str,
    *,
    method: Literal["foliar", "soil"],
) -> BioFertilizerPlan:
    agents = (
        ("Pseudomonas fluorescens", "Trichoderma viride")
        if method == "foliar"
        else ("Trichoderma viride", "Pseudomonas fluorescens")
    )
    dosage = (
        "20g Pseudomonas fluorescens per litre of water for foliar application; "
        "use Trichoderma viride at 20g per litre for a separate soil drench"
        if method == "foliar"
        else "20g Trichoderma viride per litre of water for soil drenching; use Pseudomonas fluorescens at 20g per litre as a separate application"
    )
    return _disease_plan(
        agents=agents,
        dosage=dosage,
        method=method,
        note=(
            f"Starter {crop} {disease} bio-agent template, not a confirmed diagnosis or guaranteed control. "
            "Verify the symptom, product label and crop-specific dose with a Krishi Bhavan agricultural officer."
        ),
    )


# Starter slots for Kerala-focused fine-tuned model labels. Confirm each dose locally before use.
KERALA_CROP_SOLUTIONS: dict[str, BioFertilizerPlan] = {
    "Healthy Mango Plant": _kerala_healthy_plan("Mango"),
    "Mango with Anthracnose": _kerala_disease_plan("Mango", "Anthracnose", method="foliar"),
    "Mango with Powdery Mildew": _kerala_disease_plan("Mango", "Powdery Mildew", method="foliar"),
    "Healthy Banana Plant": _kerala_healthy_plan("Banana"),
    "Banana with Sigatoka": _kerala_disease_plan("Banana", "Sigatoka", method="foliar"),
    "Healthy Coconut Plant": _kerala_healthy_plan("Coconut"),
    "Coconut with Yellow Leaf": _kerala_disease_plan("Coconut", "Yellow Leaf", method="soil"),
    "Healthy Black Pepper Plant": _kerala_healthy_plan("Black Pepper"),
    "Black Pepper with Quick Wilt": _kerala_disease_plan("Black Pepper", "Quick Wilt", method="soil"),
    "Healthy Cardamom Plant": _kerala_healthy_plan("Cardamom"),
    "Cardamom with Azhukal": _kerala_disease_plan("Cardamom", "Azhukal", method="soil"),
}

DISEASE_SOLUTIONS.update(KERALA_CROP_SOLUTIONS)

GENERAL_CROP_CARE_PLANS: dict[str, BioFertilizerPlan] = {}
for _class_key, _plan in DISEASE_SOLUTIONS.items():
    _plant_name, _, _is_healthy = parse_plantvillage_label(_class_key)
    if _is_healthy:
        GENERAL_CROP_CARE_PLANS.setdefault(_plant_name, _plan)

for _plant_name in (
    "Mango",
    "Orange",
    "Pineapple",
    "Grape",
    "Blueberry",
    "Strawberry",
    "Apple",
    "Banana",
    "Coconut",
    "Tomato",
    "Potato",
    "Bell Pepper",
    "Corn",
    "Black Pepper",
    "Cardamom",
    "Rice",
    "Rubber",
    "Cherry",
    "Peach",
    "Soybean",
    "Squash",
    "Raspberry",
):
    GENERAL_CROP_CARE_PLANS.setdefault(
        _plant_name,
        _healthy_plan(_plant_name),
    )


def general_care_plan_for(plant_name: str) -> BioFertilizerPlan | None:
    if not plant_name.strip():
        return None
    return GENERAL_CROP_CARE_PLANS.get(plant_name) or _healthy_plan(plant_name)
