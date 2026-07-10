from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from PIL import Image


class TrainingSampleStore:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.image_dir = root / "images"
        self.label_path = root / "labels.jsonl"
        self.image_dir.mkdir(parents=True, exist_ok=True)

    def save(self, image: Image.Image, platform: str, note: str = "") -> Path:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        image_path = self.image_dir / f"{platform}_{stamp}.png"
        image.save(image_path)
        record = {
            "image": str(image_path),
            "platform": platform,
            "image_width": image.width,
            "image_height": image.height,
            "note": note,
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "labels": [],
        }
        with self.label_path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(record, ensure_ascii=False) + "\n")
        return image_path
