from __future__ import annotations

import numpy as np
from PIL import Image

from src.config import OCRSettings


class SmartOCRReader:
    def __init__(self, settings: OCRSettings) -> None:
        self.settings = settings
        self.last_error = ""
        if settings.tesseract_cmd:
            import pytesseract
            pytesseract.pytesseract.tesseract_cmd = settings.tesseract_cmd

    def read_customer_message(self, image: Image.Image) -> str:
        """
        小红书客服专用：客户消息在右侧，客服消息在左侧
        修复：只提取图片右侧的客户消息
        """
        self.last_error = ""

        width, height = image.size
        print(f"[OCR调试] 截图尺寸: {width}x{height}")

        # ========== 修复1：只取图片右侧 60% 区域（客户消息都在右边） ==========
        right_start = int(width * 0.1)
        right_region = image.crop((right_start, 0, width, height))
        print(f"[OCR调试] 提取右侧区域: x={right_start} ~ {width}")

        right_region.save("logs/right_regions.png")

        # ========== 修复2：只取图片底部 40%（最新消息） ==========
        rw, rh = right_region.size
        if rh > 150:
            bottom_start = int(rh * 0.6)
            right_region = right_region.crop((0, bottom_start, rw, rh))
            print(f"[OCR调试] 提取底部区域: y={bottom_start} ~ {rh}")

        # OCR识别
        full_text = self._ocr_image(right_region)
        print(f"[OCR调试] 原始识别结果:\n{full_text}")

        # ========== 修复3：过滤掉输入框占位文字 ==========
        filter_keywords = {"发送消息", "Enter", "nter", "消息", "enter"}

        lines = []
        for line in full_text.splitlines():
            line = line.strip()
            if not line:
                continue
            if any(key in line for key in filter_keywords):
                print(f"[OCR调试] 过滤输入框文字: {line}")
                continue
            lines.append(line)

        print(f"[OCR调试] 过滤后有效行数: {len(lines)}")

        if not lines:
            self.last_error = "未识别到客户消息（可能暂无新消息）"
            return ""

        if len(lines) > 3:
            lines = lines[-3:]
            print(f"[OCR调试] 只保留最后3行（最新消息）")

        result = "\n".join(lines)
        print(f"[OCR调试] 最终提取客户消息:\n{result}")
        return result

    def _ocr_image(self, image: Image.Image) -> str:
        try:
            import pytesseract
            prepared = self._prepare_image(image)
            prepared.save("logs/ocr_Prepared.png")
            text = pytesseract.image_to_string(prepared, lang=self.settings.language).strip()
            return text
        except Exception as exc:
            self.last_error = f"OCR 失败：{exc}"
            print(f"[OCR错误] {exc}")
            return ""

    def _prepare_image(self, image: Image.Image) -> Image.Image:
        gray = image.convert("L")
        scaled = gray.resize((gray.width * 3, gray.height * 3), Image.Resampling.LANCZOS)
        return scaled.point(lambda pixel: 0 if pixel < 180 else 255)