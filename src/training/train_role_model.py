from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def train_role_model(dataset_root: Path, output_path: Path) -> dict[str, Any]:
    examples = _load_examples(dataset_root)
    if not examples:
        raise RuntimeError(
            "没有可训练的标签。请先在 labels.jsonl 中补充 labels，格式："
            '{"bbox":[left,top,right,bottom],"role":"customer"}'
        )

    best: dict[str, Any] | None = None
    for customer_side in ("left", "right"):
        for step in range(35, 76):
            split_x_ratio = step / 100
            correct = 0
            for example in examples:
                predicted = _predict(example["image_width"], example["bbox"], customer_side, split_x_ratio)
                if predicted == example["role"]:
                    correct += 1
            accuracy = correct / len(examples)
            candidate = {
                "customer_side": customer_side,
                "split_x_ratio": split_x_ratio,
                "accuracy": accuracy,
                "examples": len(examples),
            }
            if best is None or candidate["accuracy"] > best["accuracy"]:
                best = candidate

    assert best is not None
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(best, ensure_ascii=False, indent=2), encoding="utf-8")
    return best


def _load_examples(dataset_root: Path) -> list[dict[str, Any]]:
    label_path = dataset_root / "labels.jsonl"
    if not label_path.exists():
        return []

    examples: list[dict[str, Any]] = []
    for line in label_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        labels = record.get("labels", [])
        image_width = int(record.get("image_width") or 0)
        if image_width <= 0:
            image_width = _read_image_width(record.get("image"))
        for label in labels:
            role = label.get("role")
            bbox = label.get("bbox")
            if role in {"customer", "agent"} and _valid_bbox(bbox) and image_width > 0:
                examples.append({"image_width": image_width, "bbox": bbox, "role": role})
    return examples


def _read_image_width(path_text: str | None) -> int:
    if not path_text:
        return 0
    try:
        from PIL import Image

        with Image.open(path_text) as image:
            return image.width
    except Exception:
        return 0


def _valid_bbox(value: Any) -> bool:
    return isinstance(value, list) and len(value) == 4 and value[2] > value[0]


def _predict(width: int, bbox: list[int], customer_side: str, split_x_ratio: float) -> str:
    center_x = (bbox[0] + bbox[2]) / 2
    is_left = center_x < width * split_x_ratio
    if customer_side == "left":
        return "customer" if is_left else "agent"
    return "customer" if not is_left else "agent"
