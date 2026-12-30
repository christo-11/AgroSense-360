"""Rights-gated MobileNetV2 fine-tuning for reviewed local crop-image datasets."""

import argparse
import json
import math
import random
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from PIL import Image, ImageEnhance, ImageOps, UnidentifiedImageError

from dataset_governance import (
    DatasetEligibilityError,
    approval_key,
    require_training_dataset,
    reviewer_allowlist,
)

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPOSITORY_ROOT = BACKEND_ROOT.parent
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}


def _image_files(class_dir: Path) -> list[Path]:
    return sorted(
        path
        for path in class_dir.rglob("*")
        if path.is_file() and path.suffix.casefold() in IMAGE_SUFFIXES
    )


def _scan_dataset(data_dir: Path) -> tuple[list[str], dict[str, list[Path]], dict[str, list[Path]]]:
    train_dir = data_dir / "train"
    val_dir = data_dir / "val"
    if not train_dir.is_dir() or not val_dir.is_dir():
        raise ValueError("--data-dir must contain both train/ and val/ directories.")

    def split_classes(split_dir: Path) -> dict[str, list[Path]]:
        classes: dict[str, list[Path]] = {}
        for class_dir in sorted(path for path in split_dir.iterdir() if path.is_dir()):
            files = _image_files(class_dir)
            if not files:
                raise ValueError(f"No supported images found in class folder {class_dir}.")
            classes[class_dir.name] = files
        return classes

    train_classes = split_classes(train_dir)
    val_classes = split_classes(val_dir)
    if len(train_classes) < 2:
        raise ValueError("At least two class folders are required.")
    if set(train_classes) != set(val_classes):
        missing_val = sorted(set(train_classes) - set(val_classes))
        missing_train = sorted(set(val_classes) - set(train_classes))
        raise ValueError(
            "train/ and val/ must contain the same exact class labels; "
            f"missing from val={missing_val}, missing from train={missing_train}."
        )
    return sorted(train_classes), train_classes, val_classes


def _make_dataset(
    torch: Any,
    processor: Any,
    classes: list[str],
    files_by_class: dict[str, list[Path]],
    *,
    augment: bool,
) -> Any:
    class_to_id = {label: index for index, label in enumerate(classes)}
    samples = [
        (path, class_to_id[label])
        for label in classes
        for path in files_by_class[label]
    ]

    class ImageFolderDataset(torch.utils.data.Dataset):
        def __len__(self) -> int:
            return len(samples)

        def __getitem__(self, index: int) -> tuple[Any, Any]:
            path, label = samples[index]
            try:
                with Image.open(path) as source:
                    image = source.convert("RGB")
            except (OSError, UnidentifiedImageError) as error:
                raise ValueError(f"Could not decode training image {path}.") from error

            if augment:
                if random.random() < 0.5:
                    image = ImageOps.mirror(image)
                image = image.rotate(
                    random.uniform(-12.0, 12.0),
                    resample=Image.Resampling.BILINEAR,
                    fillcolor=(0, 0, 0),
                )
                image = ImageEnhance.Brightness(image).enhance(random.uniform(0.9, 1.1))
                image = ImageEnhance.Contrast(image).enhance(random.uniform(0.9, 1.1))
                image = ImageEnhance.Color(image).enhance(random.uniform(0.9, 1.1))

            processed = processor(images=image, return_tensors="pt")
            return processed["pixel_values"].squeeze(0), torch.tensor(label, dtype=torch.long)

    return ImageFolderDataset()


def _metrics(expected: list[int], predicted: list[int], classes: list[str]) -> dict[str, Any]:
    matrix = [[0 for _ in classes] for _ in classes]
    for actual, guess in zip(expected, predicted):
        matrix[actual][guess] += 1

    per_class: dict[str, dict[str, float | int]] = {}
    f1_scores = []
    correct = 0
    for class_id, label in enumerate(classes):
        true_positive = matrix[class_id][class_id]
        false_positive = sum(matrix[row][class_id] for row in range(len(classes))) - true_positive
        false_negative = sum(matrix[class_id]) - true_positive
        precision = true_positive / (true_positive + false_positive) if true_positive + false_positive else 0.0
        recall = true_positive / (true_positive + false_negative) if true_positive + false_negative else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        support = sum(matrix[class_id])
        correct += true_positive
        f1_scores.append(f1)
        per_class[label] = {
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "support": support,
        }

    return {
        "accuracy": correct / len(expected) if expected else 0.0,
        "macro_f1": sum(f1_scores) / len(classes) if classes else 0.0,
        "per_class": per_class,
    }


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True, help="Directory containing train/ and val/ class folders.")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=BACKEND_ROOT / "models" / "agrosense_kerala_v1",
    )
    parser.add_argument("--base-model", default="google/mobilenet_v2_1.0_224")
    parser.add_argument("--epochs", type=int, default=5)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--lr", type=float, default=1e-4)
    parser.add_argument(
        "--rights-confirmed",
        action="store_true",
        help="Confirm rights to use the local training data; signed repository approval is also required.",
    )
    parser.add_argument("--dataset-id", required=True, help="Approved source id from the dataset inventory.")
    parser.add_argument("--provenance", type=Path, required=True, help="Signed-approval provenance sidecar JSON.")
    parser.add_argument(
        "--inventory",
        type=Path,
        default=REPOSITORY_ROOT / "data" / "metadata" / "source_inventory.json",
    )
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args(argv)
    if not args.rights_confirmed:
        parser.error("Training is blocked until you pass --rights-confirmed.")
    if args.epochs < 1 or args.batch_size < 1 or not math.isfinite(args.lr) or args.lr <= 0:
        parser.error("--epochs, --batch-size, and --lr must be positive.")
    return args


def main(argv: list[str] | None = None) -> None:
    args = _parse_args(argv)
    try:
        require_training_dataset(
            args.dataset_id,
            args.data_dir,
            args.provenance,
            args.inventory,
            reviewer_allowlist(REPOSITORY_ROOT),
            approval_key(REPOSITORY_ROOT),
        )
    except DatasetEligibilityError as error:
        raise SystemExit(f"Dataset rejected by the signed approval/provenance gate: {error}") from None

    try:
        classes, train_files, val_files = _scan_dataset(args.data_dir)
    except ValueError as error:
        raise SystemExit(str(error)) from None

    import torch
    from torch.utils.data import DataLoader
    from transformers import AutoModelForImageClassification, MobileNetV2ImageProcessor

    random.seed(args.seed)
    torch.manual_seed(args.seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(args.seed)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

    id2label = {index: label for index, label in enumerate(classes)}
    label2id = {label: index for index, label in id2label.items()}
    processor = MobileNetV2ImageProcessor.from_pretrained(args.base_model)
    model = AutoModelForImageClassification.from_pretrained(
        args.base_model,
        num_labels=len(classes),
        id2label=id2label,
        label2id=label2id,
        ignore_mismatched_sizes=True,
    )
    model.config.id2label = id2label
    model.config.label2id = label2id
    model.config.num_labels = len(classes)
    model.to(device)

    train_dataset = _make_dataset(torch, processor, classes, train_files, augment=True)
    val_dataset = _make_dataset(torch, processor, classes, val_files, augment=False)
    train_loader = DataLoader(train_dataset, batch_size=args.batch_size, shuffle=True, num_workers=0)
    val_loader = DataLoader(val_dataset, batch_size=args.batch_size, shuffle=False, num_workers=0)

    train_counts = Counter(
        class_id
        for class_id, label in enumerate(classes)
        for _ in train_files[label]
    )
    total_samples = sum(train_counts.values())
    class_weights = torch.tensor(
        [total_samples / (len(classes) * train_counts[class_id]) for class_id in range(len(classes))],
        dtype=torch.float32,
        device=device,
    )
    criterion = torch.nn.CrossEntropyLoss(weight=class_weights)
    optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr)

    for epoch in range(args.epochs):
        model.train()
        total_loss = 0.0
        for pixel_values, labels in train_loader:
            pixel_values = pixel_values.to(device)
            labels = labels.to(device)
            optimizer.zero_grad(set_to_none=True)
            loss = criterion(model(pixel_values=pixel_values).logits, labels)
            loss.backward()
            optimizer.step()
            total_loss += float(loss.item())
        print(f"epoch={epoch + 1}/{args.epochs} train_loss={total_loss / max(1, len(train_loader)):.4f}")

    model.eval()
    expected: list[int] = []
    predicted: list[int] = []
    with torch.inference_mode():
        for pixel_values, labels in val_loader:
            logits = model(pixel_values=pixel_values.to(device)).logits
            expected.extend(labels.tolist())
            predicted.extend(logits.argmax(dim=1).cpu().tolist())

    metrics = _metrics(expected, predicted, classes)
    train_counts_by_name = {
        label: len(train_files[label])
        for label in classes
    }
    val_counts_by_name = {
        label: len(val_files[label])
        for label in classes
    }
    args.output_dir.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(args.output_dir)
    processor.save_pretrained(args.output_dir)
    manifest = {
        "classes": classes,
        "image_counts": {"train": train_counts_by_name, "val": val_counts_by_name},
        "metrics": metrics,
        "base_model": args.base_model,
        "epochs": args.epochs,
        "batch_size": args.batch_size,
        "learning_rate": args.lr,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    (args.output_dir / "training_manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(
        f"validation_accuracy={metrics['accuracy']:.4f} "
        f"macro_f1={metrics['macro_f1']:.4f}"
    )
    print(json.dumps(metrics["per_class"], indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
