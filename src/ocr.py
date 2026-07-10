from __future__ import annotations

from PIL import Image

from src.config import OCRSettings


class OCRReader:
    def __init__(self, settings: OCRSettings) -> None:
        self.settings = settings
        self.last_error = ""
        if settings.tesseract_cmd:
            import pytesseract

            pytesseract.pytesseract.tesseract_cmd = settings.tesseract_cmd

    def read(self, image: Image.Image) -> str:
        self.last_error = ""
        if not self.settings.enabled:
            self.last_error = "OCR 已关闭"
            return ""

        try:
            import pytesseract

            prepared = _prepare_image(image)
            text = pytesseract.image_to_string(prepared, lang=self.settings.language).strip()
            if not text:
                self.last_error = "OCR 没有识别到文字，可能是截图区域不对，或 Tesseract 中文语言包未安装"
            return text
        except Exception as exc:
            self.last_error = f"OCR 调用失败：{exc}"
            return ""


def _prepare_image(image: Image.Image) -> Image.Image:
    gray = image.convert("L")
    scaled = gray.resize((gray.width * 2, gray.height * 2))
    return scaled.point(lambda pixel: 0 if pixel < 180 else 255)
