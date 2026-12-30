"""Fit a local temperature-scaling value from held-out, labelled leaf images."""

import argparse
from pathlib import Path
from typing import Any

from PIL import Image, UnidentifiedImageError

from app.farmer_workspace import _load_plant_vision_runtime

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}
MIN_IMAGES_PER_CLASS = 5


def _validation_tensors(
    validation_dir: Path,
    torch: Any,
    processor: Any,
    model: Any,
) -> tuple[Any, Any, int]:
    label_to_id = {
        str(label): int(index)
        for label, index in model.config.label2id.items()
    }
    image_logits = []
    image_labels = []
    for class_dir in sorted(path for path in validation_dir.iterdir() if path.is_dir()):
        if class_dir.name not in label_to_id:
            raise ValueError(
                f"Validation folder '{class_dir.name}' is not an exact class label in the model."
            )
        files = sorted(
            path for path in class_dir.rglob("*")
            if path.is_file() and path.suffix.casefold() in IMAGE_SUFFIXES
        )
        if len(files) < MIN_IMAGES_PER_CLASS:
            raise ValueError(
                f"Class '{class_dir.name}' needs at least {MIN_IMAGES_PER_CLASS} validation images."
            )
        for image_path in files:
            try:
                with Image.open(image_path) as source:
                    image = source.convert("RGB")
            except (OSError, UnidentifiedImageError) as error:
                raise ValueError(f"Could not read validation image: {image_path.name}") from error
            inputs = processor(images=image, return_tensors="pt")
            with torch.inference_mode():
                image_logits.append(model(**inputs).logits[0].detach().cpu().unsqueeze(0))
            image_labels.append(label_to_id[class_dir.name])
    if len(set(image_labels)) < 2:
        raise ValueError("Provide labelled validation images for at least two model classes.")
    return (
        torch.cat(image_logits, dim=0),
        torch.tensor(image_labels, dtype=torch.long),
        len(image_labels),
    )


def fit_temperature(logits: Any, labels: Any, torch: Any) -> float:
    import torch.nn.functional as functional

    log_temperature = torch.nn.Parameter(torch.zeros((), dtype=logits.dtype))
    optimizer = torch.optim.LBFGS(
        [log_temperature],
        lr=0.1,
        max_iter=50,
        line_search_fn="strong_wolfe",
    )

    def closure() -> Any:
        optimizer.zero_grad()
        temperature = log_temperature.clamp(min=-4.6, max=4.6).exp()
        loss = functional.cross_entropy(logits / temperature, labels)
        loss.backward()
        return loss

    optimizer.step(closure)
    return float(log_temperature.detach().exp().item())


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Fit a temperature for the local PlantVillage classifier using held-out labelled images."
    )
    parser.add_argument("validation_dir", type=Path)
    arguments = parser.parse_args()
    if not arguments.validation_dir.is_dir():
        parser.error("validation_dir must be a directory of class-named subfolders.")

    runtime = _load_plant_vision_runtime()
    if runtime is None:
        parser.error(
            "The local model or optional dependencies are unavailable; install torch/transformers and cache the weights first."
        )
    torch, processor, model = runtime
    logits, labels, image_count = _validation_tensors(
        arguments.validation_dir,
        torch,
        processor,
        model,
    )
    temperature = fit_temperature(logits, labels, torch)
    print(
        f"Validation images: {image_count}; temperature: {temperature:.6f}\n"
        "Set PLANT_DISEASE_TEMPERATURE to this value and restart the API."
    )


if __name__ == "__main__":
    main()
