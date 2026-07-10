from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw


@dataclass(frozen=True)
class TemplateMatch:
    left: int
    top: int
    width: int
    height: int
    confidence: float
    scale: float

    @property
    def center(self) -> tuple[int, int]:
        return self.left + self.width // 2, self.top + self.height // 2


class TemplateMatcher:
    """Locate UI templates with multi-scale OpenCV template matching."""

    SCALES = (0.60, 0.70, 0.80, 0.90, 1.00, 1.10, 1.20, 1.35, 1.50, 1.70)

    def __init__(self, confidence: float = 0.84) -> None:
        self.confidence = confidence

    def find(
        self,
        screenshot: Image.Image,
        template_path: Path,
        region: tuple[int, int, int, int] | None = None,
    ) -> TemplateMatch | None:
        cv2 = _load_cv2()
        template = _read_image_grayscale(template_path, cv2)
        if float(template.std()) < 3:
            raise RuntimeError(f"按钮模板内容过于单一，请重新截图并保留少量边缘背景：{template_path}")

        screen = cv2.cvtColor(np.asarray(screenshot.convert("RGB")), cv2.COLOR_RGB2GRAY)
        offset_x = offset_y = 0
        if region:
            offset_x, offset_y, width, height = region
            screen = screen[offset_y : offset_y + height, offset_x : offset_x + width]

        best: TemplateMatch | None = None
        source_height, source_width = template.shape
        for scale in self.SCALES:
            width = round(source_width * scale)
            height = round(source_height * scale)
            if width < 8 or height < 8 or width > screen.shape[1] or height > screen.shape[0]:
                continue
            interpolation = cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC
            resized = cv2.resize(template, (width, height), interpolation=interpolation)
            result = cv2.matchTemplate(screen, resized, cv2.TM_CCOEFF_NORMED)
            _, score, _, location = cv2.minMaxLoc(result)
            candidate = TemplateMatch(
                left=offset_x + location[0],
                top=offset_y + location[1],
                width=width,
                height=height,
                confidence=float(score),
                scale=scale,
            )
            if best is None or candidate.confidence > best.confidence:
                best = candidate

        return best if best and best.confidence >= self.confidence else None

    def wait_for(
        self,
        screenshot_factory,
        template_path: Path,
        region: tuple[int, int, int, int] | None = None,
        timeout: float = 4.0,
    ) -> tuple[TemplateMatch, Image.Image]:
        deadline = time.monotonic() + timeout
        last_screen = None
        while time.monotonic() < deadline:
            last_screen = screenshot_factory()
            match = self.find(last_screen, template_path, region)
            if match:
                return match, last_screen
            time.sleep(0.2)
        raise RuntimeError(f"在界面中找不到按钮模板：{template_path.name}")

    def wait_for_any(
        self,
        screenshot_factory,
        template_paths: list[Path],
        region: tuple[int, int, int, int] | None = None,
        timeout: float = 4.0,
    ) -> tuple[TemplateMatch, Image.Image, Path]:
        """Wait until any template is visible and return the strongest match."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            screenshot = screenshot_factory()
            candidates = []
            for path in template_paths:
                match = self.find(screenshot, path, region)
                if match:
                    candidates.append((match, path))
            if candidates:
                match, path = max(candidates, key=lambda item: item[0].confidence)
                return match, screenshot, path
            time.sleep(0.2)
        names = ", ".join(path.name for path in template_paths)
        raise RuntimeError(f"在界面中找不到任何转交原因模板：{names}")

    def wait_until_gone(
        self,
        screenshot_factory,
        template_path: Path,
        region: tuple[int, int, int, int] | None = None,
        timeout: float = 4.0,
    ) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.find(screenshot_factory(), template_path, region) is None:
                return True
            time.sleep(0.2)
        return False


def save_match_debug(image: Image.Image, match: TemplateMatch, path: Path) -> None:
    debug = image.copy()
    draw = ImageDraw.Draw(debug)
    draw.rectangle(
        (match.left, match.top, match.left + match.width, match.top + match.height),
        outline=(255, 0, 0),
        width=3,
    )
    draw.text((match.left, max(0, match.top - 18)), f"{match.confidence:.3f} x{match.scale:.2f}", fill=(255, 0, 0))
    path.parent.mkdir(parents=True, exist_ok=True)
    debug.save(path)


def _load_cv2():
    try:
        import cv2
    except ImportError as exc:
        raise RuntimeError("缺少 OpenCV，请先运行：py -m pip install -r requirements.txt") from exc
    return cv2


def _read_image_grayscale(path: Path, cv2):
    """Read through Python so OpenCV works with Chinese Windows paths."""
    try:
        encoded = np.frombuffer(path.read_bytes(), dtype=np.uint8)
    except OSError as exc:
        raise RuntimeError(f"无法读取按钮模板文件：{path}（{exc}）") from exc

    image = cv2.imdecode(encoded, cv2.IMREAD_GRAYSCALE)
    if image is None:
        raise RuntimeError(f"按钮模板不是有效的 PNG 图片：{path}")
    return image
