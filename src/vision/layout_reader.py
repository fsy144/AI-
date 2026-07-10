from __future__ import annotations

import json
from collections import deque
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageOps

from src.config import OCRSettings
from src.vision.messages import DetectedMessage


IGNORE_TEXT = {
    "已读",
    "客服",
    "客服机器人",
    "来自问答库",
    "纠错",
    "点击添加备注",
    "按Enter发送消息",
    "发送",
}


class LayoutConversationReader:
    """Detect chat bubbles first, then run OCR inside each bubble.

    This is more reliable than OCR-ing the whole chat area because headers,
    timestamps, order panels, and toolbar text are ignored before OCR.
    """

    def __init__(
        self,
        settings: OCRSettings,
        customer_side: str = "left",
        split_x_ratio: float = 0.58,
        debug_dir: str = "logs",
    ) -> None:
        self.settings = settings
        self.customer_side = customer_side
        self.split_x_ratio = split_x_ratio
        self.debug_dir = Path(debug_dir)
        self.last_error = ""
        self._load_role_model(Path("models") / "role_model.json")

        if settings.tesseract_cmd:
            import pytesseract

            pytesseract.pytesseract.tesseract_cmd = settings.tesseract_cmd

    def read_messages(self, image: Image.Image) -> list[DetectedMessage]:
        self.last_error = ""
        if not self.settings.enabled:
            self.last_error = "OCR 已关闭"
            return []

        try:
            bubbles = self._detect_bubbles(image)
            messages = self._ocr_bubbles(image, bubbles)
            if not messages:
                self.last_error = "未识别到有效聊天气泡"
            self._save_debug_image(image, messages, bubbles)
            return messages
        except Exception as exc:
            self.last_error = f"气泡/OCR 识别失败：{exc}"
            return []

    def latest_customer_text(self, image: Image.Image) -> str:
        messages = self.read_messages(image)
        if not messages:
            return ""

        latest = max(messages, key=lambda item: item.bottom)
        if latest.role != "customer":
            self.last_error = "最新消息是客服回复，不需要回复"
            return ""
        return latest.text

    def _detect_bubbles(self, image: Image.Image) -> list[dict]:
        rgb = np.asarray(image.convert("RGB"))
        red = rgb[:, :, 0]
        green = rgb[:, :, 1]
        blue = rgb[:, :, 2]

        white_mask = (red > 245) & (green > 245) & (blue > 245)
        blue_mask = (red < 90) & (green > 95) & (green < 180) & (blue > 180)

        bubbles: list[dict] = []
        bubbles.extend(self._components_to_bubbles(white_mask, image.width, color="white"))
        bubbles.extend(self._components_to_bubbles(blue_mask, image.width, color="blue"))
        bubbles = self._dedupe_bubbles(bubbles)
        return sorted(bubbles, key=lambda item: (item["bbox"][1], item["bbox"][0]))

    def _components_to_bubbles(self, mask: np.ndarray, image_width: int, color: str) -> list[dict]:
        height, width = mask.shape
        visited = np.zeros(mask.shape, dtype=bool)
        bubbles: list[dict] = []

        for y in range(height):
            for x in range(width):
                if visited[y, x] or not mask[y, x]:
                    continue
                bbox, area = _flood_component(mask, visited, x, y)
                left, top, right, bottom = bbox
                box_width = right - left
                box_height = bottom - top

                # A bubble touching the capture edge is incomplete and produces
                # dangerous OCR guesses. Wait for a later scan instead.
                if top <= 1 or bottom >= height - 1:
                    continue
                if area < 80:
                    continue
                if box_width < 22 or box_height < 18:
                    continue
                if box_width > image_width * 0.75 or box_height > 140:
                    continue

                role = "agent" if color == "blue" else self._classify_role(image_width, left, right)
                bubbles.append({"bbox": bbox, "role": role, "color": color, "area": area})

        return bubbles

    def _ocr_bubbles(self, image: Image.Image, bubbles: list[dict]) -> list[DetectedMessage]:
        import pytesseract

        messages: list[DetectedMessage] = []
        for bubble in bubbles:
            left, top, right, bottom = _pad_bbox(bubble["bbox"], image.size, padding=8)
            crop = image.crop((left, top, right, bottom))
            prepared = _prepare_bubble(crop, color=bubble["color"])
            text = pytesseract.image_to_string(
                prepared,
                lang=self.settings.language,
                config="--psm 6",
            ).strip()
            text = _clean_text(text)
            if not _is_message_text(text):
                continue
            messages.append(
                DetectedMessage(
                    role=bubble["role"],
                    text=text,
                    bbox=(left, top, right, bottom),
                    confidence=80.0,
                )
            )
        return messages

    def _classify_role(self, width: int, left: int, right: int) -> str:
        center_x = (left + right) / 2
        is_left = center_x < width * self.split_x_ratio
        if self.customer_side == "left":
            return "customer" if is_left else "agent"
        return "customer" if not is_left else "agent"

    def _dedupe_bubbles(self, bubbles: list[dict]) -> list[dict]:
        kept: list[dict] = []
        for bubble in sorted(bubbles, key=lambda item: item["area"], reverse=True):
            if any(_iou(bubble["bbox"], other["bbox"]) > 0.6 for other in kept):
                continue
            kept.append(bubble)
        return kept

    def _load_role_model(self, path: Path) -> None:
        if not path.exists():
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("customer_side") in {"left", "right"}:
                self.customer_side = data["customer_side"]
            split = float(data.get("split_x_ratio", self.split_x_ratio))
            if 0.2 <= split <= 0.9:
                self.split_x_ratio = split
        except Exception:
            return

    def _save_debug_image(self, image: Image.Image, messages: list[DetectedMessage], bubbles: list[dict]) -> None:
        self.debug_dir.mkdir(parents=True, exist_ok=True)
        debug = image.copy().convert("RGB")
        draw = ImageDraw.Draw(debug)

        for bubble in bubbles:
            draw.rectangle(bubble["bbox"], outline="orange", width=1)

        for message in messages:
            color = "green" if message.role == "customer" else "blue"
            draw.rectangle(message.bbox, outline=color, width=3)
            draw.text((message.bbox[0], max(0, message.bbox[1] - 16)), message.role, fill=color)

        debug.save(self.debug_dir / "last_chat_detected.png")


def _flood_component(mask: np.ndarray, visited: np.ndarray, start_x: int, start_y: int) -> tuple[tuple[int, int, int, int], int]:
    queue = deque([(start_x, start_y)])
    visited[start_y, start_x] = True
    min_x = max_x = start_x
    min_y = max_y = start_y
    area = 0
    height, width = mask.shape

    while queue:
        x, y = queue.popleft()
        area += 1
        min_x = min(min_x, x)
        max_x = max(max_x, x)
        min_y = min(min_y, y)
        max_y = max(max_y, y)

        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if nx < 0 or ny < 0 or nx >= width or ny >= height:
                continue
            if visited[ny, nx] or not mask[ny, nx]:
                continue
            visited[ny, nx] = True
            queue.append((nx, ny))

    return (min_x, min_y, max_x + 1, max_y + 1), area


def _prepare_bubble(image: Image.Image, color: str) -> Image.Image:
    image = image.convert("RGB")
    pixels = np.asarray(image).copy()

    if color == "blue":
        blue_background = (pixels[:, :, 0] < 100) & (pixels[:, :, 1] > 90) & (pixels[:, :, 2] > 160)
        text_pixels = (~blue_background) & (pixels.mean(axis=2) > 130)
        prepared = np.full(pixels.shape[:2], 255, dtype=np.uint8)
        prepared[text_pixels] = 0
        gray = Image.fromarray(prepared)
        return gray.resize((gray.width * 3, gray.height * 3), Image.Resampling.LANCZOS)

    gray = Image.fromarray(pixels).convert("L")
    gray = ImageOps.autocontrast(gray)
    scaled = gray.resize((gray.width * 3, gray.height * 3), Image.Resampling.LANCZOS)
    return scaled.point(lambda pixel: 0 if pixel < 180 else 255)


def _pad_bbox(bbox: tuple[int, int, int, int], image_size: tuple[int, int], padding: int) -> tuple[int, int, int, int]:
    left, top, right, bottom = bbox
    width, height = image_size
    return (
        max(0, left - padding),
        max(0, top - padding),
        min(width, right + padding),
        min(height, bottom + padding),
    )


def _clean_text(text: str) -> str:
    lines = ["".join(line.split()) for line in text.splitlines() if line.strip()]
    return "\n".join(lines)


def _is_message_text(text: str) -> bool:
    compact = text.strip()
    if not compact:
        return False
    if compact in IGNORE_TEXT:
        return False
    if any(item in compact for item in IGNORE_TEXT):
        return False
    if _looks_like_ocr_noise(compact):
        return False
    return True


def _looks_like_ocr_noise(text: str) -> bool:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    joined = "".join(lines)
    if not joined:
        return True

    cjk_count = sum("\u4e00" <= char <= "\u9fff" for char in joined)
    digit_count = sum(char.isdigit() for char in joined)
    latin_count = sum(("a" <= char.lower() <= "z") for char in joined)

    if digit_count >= 3 and cjk_count == 0 and latin_count == 0:
        return False
    if cjk_count >= 2 and latin_count <= cjk_count:
        return False
    if len(lines) >= 3 and sum(len(line) <= 3 for line in lines) >= 3:
        return True
    if latin_count > cjk_count and cjk_count < 3:
        return True
    if len(joined) <= 2 and cjk_count == 0 and digit_count < 3:
        return True
    return False


def _iou(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
    left = max(a[0], b[0])
    top = max(a[1], b[1])
    right = min(a[2], b[2])
    bottom = min(a[3], b[3])
    if right <= left or bottom <= top:
        return 0.0
    intersection = (right - left) * (bottom - top)
    area_a = (a[2] - a[0]) * (a[3] - a[1])
    area_b = (b[2] - b[0]) * (b[3] - b[1])
    return intersection / (area_a + area_b - intersection)
