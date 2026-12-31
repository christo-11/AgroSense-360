import sys
from io import BytesIO
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.disease_solutions import (
    DISEASE_SOLUTIONS,
    KERALA_CROP_SOLUTIONS,
    BioFertilizerPlan,
    LeafScanResponse,
    PLANTVILLAGE_CLASS_KEYS,
    parse_plantvillage_label,
)
from app.main import app
from app import farmer_workspace
from app.farmer_workspace import PlantIdentification


def _response(status: str, **values):
    payload = {
        "analysis_mode": "model",
        "status": status,
        "is_uncertain": status == "uncertain",
        "is_calibrated": True,
        "disease_key": "Tomato___healthy",
        "plant_name": "Tomato",
        "disease_name": "Healthy",
        "confidence": 80.0,
        "health_percentage": 80.0,
        "message": None,
        "top_predictions": [
            {
                "disease_key": "Tomato___healthy",
                "plant_name": "Tomato",
                "disease_name": "Healthy",
                "confidence": 80.0,
            }
        ],
        "biofertilizer_plan": None,
    }
    payload.update(values)
    return LeafScanResponse.model_validate(payload)


def test_leaf_scanner_schema_variants():
    assert _response("healthy").status == "healthy"
    assert _response("diseased").status == "diseased"
    uncertain = _response("uncertain", confidence=59.9, is_uncertain=True)
    assert uncertain.confidence == 59.9
    fallback = LeafScanResponse.model_validate({
        "analysis_mode": "color_fallback",
        "status": "fallback",
        "is_uncertain": True,
        "is_calibrated": False,
        "disease_key": "",
        "plant_name": "",
        "disease_name": "Unconfirmed colour-pattern result",
        "confidence": 0.0,
        "health_percentage": None,
        "message": "No confirmed diagnosis.",
        "top_predictions": [],
        "biofertilizer_plan": None,
    })
    assert fallback.analysis_mode == "color_fallback"
    with pytest.raises(ValidationError):
        LeafScanResponse.model_validate({**_response("healthy").model_dump(), "confidence": 101})


def test_all_38_runtime_labels_have_plans_and_correct_status():
    assert len(PLANTVILLAGE_CLASS_KEYS) == 38
    assert set(PLANTVILLAGE_CLASS_KEYS).issubset(DISEASE_SOLUTIONS)
    healthy_labels = {
        "Healthy Apple",
        "Healthy Blueberry Plant",
        "Healthy Cherry Plant",
        "Healthy Corn (Maize) Plant",
        "Healthy Grape Plant",
        "Healthy Peach Plant",
        "Healthy Bell Pepper Plant",
        "Healthy Potato Plant",
        "Healthy Raspberry Plant",
        "Healthy Soybean Plant",
        "Healthy Strawberry Plant",
        "Healthy Tomato Plant",
    }
    for disease_key in PLANTVILLAGE_CLASS_KEYS:
        plan = DISEASE_SOLUTIONS[disease_key]
        assert plan.primary_biofertilizers
        assert plan.exact_dosage
        assert plan.application_steps
        assert plan.agronomic_note
        plant_name, disease_name, is_healthy = parse_plantvillage_label(disease_key)
        assert bool(disease_name)
        assert (disease_key in healthy_labels) is is_healthy
        assert plant_name
        diagnosis = farmer_workspace._ai_vision_diagnosis(
            [(disease_key, 1.0)],
            "softmax",
            identification_source="clip_and_disease_model",
            plant_part="leaf",
        )
        assert diagnosis.status == ("healthy" if is_healthy else "diseased")
        assert diagnosis.biofertilizer_plan is plan

    assert parse_plantvillage_label("Healthy Blueberry Plant") == (
        "Blueberry",
        "Healthy",
        True,
    )
    assert parse_plantvillage_label("Blueberry___healthy") == (
        "Blueberry",
        "Healthy",
        True,
    )


def test_confident_diseased_local_scan_has_health_percentage_without_healthy_candidate():
    diagnosis = farmer_workspace._ai_vision_diagnosis(
        [("Tomato with Early Blight", 0.85)],
        "softmax",
        identification_source="clip_and_disease_model",
        plant_part="leaf",
        identified_plant_name="Tomato",
    )

    assert diagnosis.status == "diseased"
    assert diagnosis.health_percentage == 15.0
    assert diagnosis.biofertilizer_plan is not None


def test_unknown_unsupported_prediction_is_uncertain_without_treatment():
    diagnosis = farmer_workspace._ai_vision_diagnosis(
        [("Unknown - Unsupported or Non-Leaf", 0.96)],
        "softmax",
    )

    assert diagnosis.status == "uncertain"
    assert diagnosis.is_uncertain is True
    assert diagnosis.plant_name is None
    assert diagnosis.health_percentage is None
    assert diagnosis.biofertilizer_plan is None
    assert "does not match a supported crop leaf" in diagnosis.message
    assert diagnosis.top_predictions[0].plant_name is None


def test_kerala_crop_starter_solutions_are_valid_plans():
    assert set(KERALA_CROP_SOLUTIONS) == {
        "Healthy Mango Plant",
        "Mango with Anthracnose",
        "Mango with Powdery Mildew",
        "Healthy Banana Plant",
        "Banana with Sigatoka",
        "Healthy Coconut Plant",
        "Coconut with Yellow Leaf",
        "Healthy Black Pepper Plant",
        "Black Pepper with Quick Wilt",
        "Healthy Cardamom Plant",
        "Cardamom with Azhukal",
    }
    for plan in KERALA_CROP_SOLUTIONS.values():
        assert isinstance(plan, BioFertilizerPlan)
        assert plan.primary_biofertilizers
        assert plan.exact_dosage
        assert plan.application_steps
        assert plan.agronomic_note
        assert "Krishi Bhavan" in plan.agronomic_note


@pytest.mark.parametrize(
    "plant_name",
    ["Mango", "Orange", "Pineapple", "Grape", "Strawberry"],
)
def test_clip_fruit_identification_is_not_overwritten_by_disease_model(monkeypatch, plant_name):
    monkeypatch.setattr(
        farmer_workspace,
        "_identify_with_clip",
        lambda _image: PlantIdentification(plant_name, "fruit", 0.91, True),
    )
    monkeypatch.setattr(
        farmer_workspace,
        "_predict_with_local_vision",
        lambda _image: pytest.fail("Leaf-only disease model must not run on a fruit."),
    )

    diagnosis = farmer_workspace._run_local_vision_pipeline(
        farmer_workspace.Image.new("RGB", (16, 16), "white")
    )

    assert diagnosis.plant_name == plant_name
    assert diagnosis.plant_part == "fruit"
    assert diagnosis.identification_source == "clip_only"
    assert diagnosis.disease_name == "General Identification"
    assert diagnosis.health_percentage is None


def test_stage_two_blueberry_mismatch_preserves_clip_crop(monkeypatch):
    monkeypatch.setattr(
        farmer_workspace,
        "_identify_with_clip",
        lambda _image: PlantIdentification("Apple", "leaf", 0.89, True),
    )
    monkeypatch.setattr(
        farmer_workspace,
        "_predict_with_local_vision",
        lambda _image: ([("Healthy Blueberry Plant", 0.91)], "softmax", ""),
    )

    diagnosis = farmer_workspace._run_local_vision_pipeline(
        farmer_workspace.Image.new("RGB", (16, 16), "white")
    )

    assert diagnosis.plant_name == "Apple"
    assert diagnosis.plant_part == "leaf"
    assert diagnosis.status == "uncertain"
    assert diagnosis.disease_name == "Disease model mismatch"
    assert diagnosis.health_percentage is None
    assert "maps to Blueberry" in diagnosis.message


def test_low_clip_crop_confidence_allows_confident_disease_prediction(monkeypatch):
    monkeypatch.setattr(
        farmer_workspace,
        "_identify_with_clip",
        lambda _image: PlantIdentification("Tomato", "leaf", 0.40, True),
    )
    monkeypatch.setattr(
        farmer_workspace,
        "_predict_with_local_vision",
        lambda _image: ([("Apple Scab", 0.82)], "softmax", ""),
    )

    diagnosis = farmer_workspace._run_local_vision_pipeline(
        farmer_workspace.Image.new("RGB", (16, 16), "white")
    )

    assert diagnosis.identification_source == "clip_and_disease_model"
    assert diagnosis.plant_name == "Apple"
    assert diagnosis.disease_name == "Scab"
    assert diagnosis.status == "diseased"
    assert diagnosis.biofertilizer_plan is not None
    assert "CLIP's crop estimate was Tomato" in diagnosis.message


def test_confident_unsupported_clip_crop_blocks_leaf_disease_model(monkeypatch):
    monkeypatch.setattr(
        farmer_workspace,
        "_identify_with_clip",
        lambda _image: PlantIdentification("Mango", "leaf", 0.35, True),
    )
    monkeypatch.setattr(
        farmer_workspace,
        "_predict_with_local_vision",
        lambda _image: pytest.fail("Confident unsupported crops must not run Stage 2."),
    )

    diagnosis = farmer_workspace._run_local_vision_pipeline(
        farmer_workspace.Image.new("RGB", (16, 16), "white")
    )

    assert diagnosis.identification_source == "clip_only"
    assert diagnosis.plant_name == "Mango"
    assert diagnosis.status == "uncertain"


def test_low_confidence_unsupported_clip_crop_can_defer_to_disease_model(monkeypatch):
    monkeypatch.setattr(
        farmer_workspace,
        "_identify_with_clip",
        lambda _image: PlantIdentification("Mango", "leaf", 0.34, True),
    )
    monkeypatch.setattr(
        farmer_workspace,
        "_predict_with_local_vision",
        lambda _image: ([("Potato with Late Blight", 0.88)], "softmax", ""),
    )

    diagnosis = farmer_workspace._run_local_vision_pipeline(
        farmer_workspace.Image.new("RGB", (16, 16), "white")
    )

    assert diagnosis.plant_name == "Potato"
    assert diagnosis.disease_name == "Late Blight"
    assert diagnosis.status == "diseased"
    assert diagnosis.biofertilizer_plan is not None
    assert "CLIP's crop estimate was Mango" in diagnosis.message


def test_leaf_prompts_describe_spotted_closeups():
    prompts = dict(farmer_workspace.CLIP_CROP_PROMPTS)

    for crop in ("Apple", "Potato", "Tomato", "Grape", "Orange"):
        assert "leaf" in prompts[crop].casefold()
        assert "close-up" in prompts[crop].casefold()


def test_transparent_png_pixels_are_composited_onto_white():
    transparent = farmer_workspace.Image.new("RGBA", (1, 1), (255, 0, 0, 0))

    rgb_image = farmer_workspace._image_to_rgb(transparent)

    assert rgb_image.mode == "RGB"
    assert rgb_image.getpixel((0, 0)) == (255, 255, 255)


def test_diagnose_rejects_non_image_mime_and_invalid_bytes():
    client = TestClient(app)
    non_image = client.post(
        "/api/diagnose",
        files={"file": ("notes.txt", b"not an image", "text/plain")},
    )
    assert non_image.status_code == 400

    invalid = client.post(
        "/api/diagnose",
        files={"file": ("leaf.png", b"not a png", "image/png")},
    )
    assert invalid.status_code == 400


def test_model_loader_uses_local_mobilenet_processor(monkeypatch):
    calls = []

    class Processor:
        @classmethod
        def from_pretrained(cls, model_path, *, local_files_only):
            calls.append(("processor", model_path, local_files_only))
            return cls()

    class Model:
        def to(self, device):
            calls.append(("device", device))

        def eval(self):
            calls.append(("eval",))

    class ModelLoader:
        @classmethod
        def from_pretrained(cls, model_path, *, local_files_only):
            calls.append(("model", model_path, local_files_only))
            return Model()

    monkeypatch.setattr(farmer_workspace, "_plant_vision_load_attempted", False)
    monkeypatch.setattr(farmer_workspace, "_plant_vision_runtime", None)
    monkeypatch.setattr(farmer_workspace, "_plant_vision_fallback_reason", "")
    monkeypatch.setattr(
        farmer_workspace,
        "get_settings",
        lambda: SimpleNamespace(plant_disease_model_path="cached-model"),
    )
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace())
    monkeypatch.setitem(
        sys.modules,
        "transformers",
        SimpleNamespace(
            MobileNetV2ImageProcessor=Processor,
            AutoModelForImageClassification=ModelLoader,
        ),
    )

    runtime = farmer_workspace._load_plant_vision_runtime()

    assert runtime is not None
    assert calls[:2] == [
        ("processor", "cached-model", True),
        ("model", "cached-model", True),
    ]


def test_model_loader_logs_non_missing_error_reason(monkeypatch, caplog):
    class Processor:
        @classmethod
        def from_pretrained(cls, _model_path, *, local_files_only):
            assert local_files_only is True
            raise ValueError("unsupported processor configuration")

    monkeypatch.setattr(farmer_workspace, "_plant_vision_load_attempted", False)
    monkeypatch.setattr(farmer_workspace, "_plant_vision_runtime", None)
    monkeypatch.setattr(farmer_workspace, "_plant_vision_fallback_reason", "")
    monkeypatch.setattr(
        farmer_workspace,
        "get_settings",
        lambda: SimpleNamespace(plant_disease_model_path="cached-model"),
    )
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace())
    monkeypatch.setitem(
        sys.modules,
        "transformers",
        SimpleNamespace(
            MobileNetV2ImageProcessor=Processor,
            AutoModelForImageClassification=SimpleNamespace(),
        ),
    )

    assert farmer_workspace._load_plant_vision_runtime() is None
    assert "unsupported processor configuration" in caplog.text
    assert "model_load_failed: ValueError" in farmer_workspace._plant_vision_fallback_reason


def test_clip_loader_uses_local_files_only(monkeypatch):
    calls = []

    class ClipProcessor:
        @classmethod
        def from_pretrained(cls, model_path, *, local_files_only):
            calls.append(("processor", model_path, local_files_only))
            return cls()

    class ClipModel:
        def to(self, device):
            calls.append(("device", device))

        def eval(self):
            calls.append(("eval",))

    class ClipModelLoader:
        @classmethod
        def from_pretrained(cls, model_path, *, local_files_only):
            calls.append(("model", model_path, local_files_only))
            return ClipModel()

    monkeypatch.setattr(farmer_workspace, "_clip_load_attempted", False)
    monkeypatch.setattr(farmer_workspace, "_clip_runtime", None)
    monkeypatch.setattr(farmer_workspace, "_clip_fallback_reason", "")
    monkeypatch.setattr(
        farmer_workspace,
        "get_settings",
        lambda: SimpleNamespace(clip_model_path="cached-clip"),
    )
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace())
    monkeypatch.setitem(
        sys.modules,
        "transformers",
        SimpleNamespace(CLIPProcessor=ClipProcessor, CLIPModel=ClipModelLoader),
    )

    runtime = farmer_workspace._load_clip_runtime()

    assert runtime is not None
    assert calls[:2] == [
        ("processor", "cached-clip", True),
        ("model", "cached-clip", True),
    ]


def _gemini_analysis(**overrides):
    payload = {
        "is_plant_or_produce": True,
        "plant_name": "Mango",
        "plant_part": "fruit",
        "status": "healthy",
        "disease_name": "Healthy",
        "confidence": 92.0,
        "health_percentage": 95.0,
        "visible_symptoms": "The mango fruit has smooth green skin with no obvious lesions.",
        "biofertilizer_plan": DISEASE_SOLUTIONS["Healthy Mango Plant"],
    }
    payload.update(overrides)
    return farmer_workspace.GeminiLeafAnalysis.model_validate(payload)


def _nested_schema_keys(value):
    if isinstance(value, dict):
        for key, nested_value in value.items():
            yield key
            yield from _nested_schema_keys(nested_value)
    elif isinstance(value, list):
        for item in value:
            yield from _nested_schema_keys(item)


def test_gemini_response_schema_strips_unsupported_keys_recursively():
    schema = farmer_workspace._gemini_response_schema()

    assert not {
        "additionalProperties",
        "additional_properties",
        "$schema",
    }.intersection(_nested_schema_keys(schema))


def _png_upload_bytes():
    image = farmer_workspace.Image.new("RGBA", (8, 8), (20, 90, 30, 128))
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.mark.parametrize(
    ("analysis", "expected_plant", "expected_part", "expected_status", "expected_disease"),
    [
        (_gemini_analysis(), "Mango", "fruit", "healthy", "Healthy"),
        (
            _gemini_analysis(
                plant_name="Apple",
                plant_part="leaf",
                status="diseased",
                disease_name="Apple Scab",
                confidence=87.0,
                health_percentage=42.0,
                visible_symptoms="Several round dark lesions are visible on the leaf surface.",
                biofertilizer_plan=DISEASE_SOLUTIONS["Apple Scab"],
            ),
            "Apple",
            "leaf",
            "diseased",
            "Apple Scab",
        ),
    ],
)
def test_gemini_structured_results_are_returned_inline(
    monkeypatch,
    analysis,
    expected_plant,
    expected_part,
    expected_status,
    expected_disease,
):
    monkeypatch.setattr(
        farmer_workspace,
        "get_settings",
        lambda: SimpleNamespace(gemini_api_key="test-gemini-key", gemini_api_enabled=True),
    )

    def fake_generate(image_bytes, mime_type):
        assert mime_type == "image/png"
        with farmer_workspace.Image.open(BytesIO(image_bytes)) as normalized:
            assert normalized.mode == "RGB"
        return SimpleNamespace(parsed=analysis, text=None)

    monkeypatch.setattr(farmer_workspace, "_generate_gemini_content", fake_generate)
    response = TestClient(app).post(
        "/api/diagnose",
        files={"file": ("leaf.png", _png_upload_bytes(), "image/png")},
    )

    assert response.status_code == 200
    result = LeafScanResponse.model_validate(response.json())
    assert result.analysis_mode == "gemini_vision"
    assert result.identification_source == "gemini_vision"
    assert result.is_calibrated is False
    assert result.plant_name == expected_plant
    assert result.plant_part == expected_part
    assert result.status == expected_status
    assert result.disease_name == expected_disease
    assert result.visible_symptoms == analysis.visible_symptoms
    assert result.biofertilizer_plan is not None
    assert "preliminary visual screening" in result.biofertilizer_plan.agronomic_note.casefold()
    assert "Krishi Bhavan" in result.biofertilizer_plan.agronomic_note


def test_gemini_uncertain_non_plant_has_no_health_or_plan():
    analysis = _gemini_analysis(
        is_plant_or_produce=False,
        plant_name=None,
        plant_part="unknown",
        status="uncertain",
        disease_name="Uncertain",
        health_percentage=None,
        visible_symptoms="No recognizable plant or produce is visible.",
        biofertilizer_plan=None,
    )

    result = farmer_workspace._map_gemini_analysis(analysis)

    assert result.status == "uncertain"
    assert result.is_uncertain is True
    assert result.plant_name is None
    assert result.health_percentage is None
    assert result.biofertilizer_plan is None
    assert result.message and "clear, well-lit close-up" in result.message


def test_gemini_diseased_result_without_plan_gets_matching_fallback():
    analysis = _gemini_analysis(
        plant_name="Mango",
        plant_part="leaf",
        status="diseased",
        disease_name="Anthracnose",
        confidence=88.0,
        health_percentage=38.0,
        visible_symptoms="Dark lesions are visible across the leaf.",
        biofertilizer_plan=None,
    )

    result = farmer_workspace._map_gemini_analysis(analysis)

    assert result.status == "diseased"
    assert isinstance(result.biofertilizer_plan, BioFertilizerPlan)
    assert result.biofertilizer_plan.primary_biofertilizers
    assert result.biofertilizer_plan.exact_dosage
    expected_plan = DISEASE_SOLUTIONS["Mango with Anthracnose"]
    assert result.biofertilizer_plan.primary_biofertilizers == expected_plan.primary_biofertilizers
    assert result.biofertilizer_plan.exact_dosage == expected_plan.exact_dosage


def test_gemini_request_uses_structured_json_and_configured_timeout(monkeypatch):
    calls = {}
    generated_response = SimpleNamespace(parsed=None, text="{}")

    class ImagePart:
        @staticmethod
        def from_bytes(*, data, mime_type):
            calls["image_part"] = (data, mime_type)
            return "image-part"

    def fake_client(**kwargs):
        calls["client"] = kwargs

        def generate_content(**request):
            calls["request"] = request
            return generated_response

        return SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))

    fake_types = SimpleNamespace(
        HttpOptions=lambda **kwargs: SimpleNamespace(**kwargs),
        Part=ImagePart,
        GenerateContentConfig=lambda **kwargs: SimpleNamespace(**kwargs),
    )
    monkeypatch.setitem(
        sys.modules,
        "google",
        SimpleNamespace(genai=SimpleNamespace(Client=fake_client)),
    )
    monkeypatch.setitem(sys.modules, "google.genai", SimpleNamespace(types=fake_types))
    monkeypatch.setattr(
        farmer_workspace,
        "get_settings",
        lambda: SimpleNamespace(
            gemini_api_key="test-key",
            gemini_api_enabled=True,
            gemini_vision_model="test-vision-model",
            gemini_timeout_seconds=12.5,
        ),
    )

    result = farmer_workspace._generate_gemini_content(b"image-bytes", "image/jpeg")

    assert result is generated_response
    assert calls["client"]["api_key"] == "test-key"
    assert calls["client"]["http_options"].timeout == 12_500
    assert calls["image_part"] == (b"image-bytes", "image/jpeg")
    assert calls["request"]["model"] == "test-vision-model"
    config = calls["request"]["config"]
    assert config.response_mime_type == "application/json"
    assert config.response_schema == farmer_workspace._gemini_response_schema()
    assert isinstance(config.response_schema, dict)
    assert config.temperature == 0.1


def test_gemini_failure_falls_back_without_leaking_api_key(monkeypatch, caplog):
    secret = "test-gemini-secret"
    monkeypatch.setattr(
        farmer_workspace,
        "get_settings",
        lambda: SimpleNamespace(gemini_api_key=secret, gemini_api_enabled=True),
    )

    def fail_gemini(*_args):
        raise RuntimeError(f"request failed with key {secret}")

    local_result = _response("healthy")
    monkeypatch.setattr(farmer_workspace, "_analyze_gemini_image", fail_gemini)
    monkeypatch.setattr(farmer_workspace, "_run_local_vision_pipeline", lambda _image: local_result)

    response = TestClient(app).post(
        "/api/diagnose",
        files={"file": ("leaf.png", _png_upload_bytes(), "image/png")},
    )

    assert response.status_code == 200
    assert response.json()["analysis_mode"] == "model"
    assert secret not in response.text
    assert secret not in caplog.text
    assert "[REDACTED]" in caplog.text


def test_missing_gemini_key_uses_local_pipeline(monkeypatch):
    monkeypatch.setattr(
        farmer_workspace,
        "get_settings",
        lambda: SimpleNamespace(gemini_api_key=" "),
    )
    monkeypatch.setattr(
        farmer_workspace,
        "_analyze_gemini_image",
        lambda *_args: pytest.fail("Gemini must not run without an API key."),
    )
    local_result = _response("healthy")
    monkeypatch.setattr(farmer_workspace, "_run_local_vision_pipeline", lambda _image: local_result)

    response = TestClient(app).post(
        "/api/diagnose",
        files={"file": ("leaf.png", _png_upload_bytes(), "image/png")},
    )

    assert response.status_code == 200
    assert response.json()["analysis_mode"] == "model"
