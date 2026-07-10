from __future__ import annotations

import time
from abc import ABC
from pathlib import Path

import pyautogui
import pyperclip
from PIL import ImageDraw

ROOT = Path(__file__).resolve().parents[2]

from src.config import PlatformSettings, Settings
from src.training.samples import TrainingSampleStore
from src.vision.layout_reader import LayoutConversationReader
from src.vision.messages import DetectedMessage
from src.vision.template_matcher import TemplateMatcher


class DesktopPlatform(ABC):
    def __init__(self, name: str, settings: Settings) -> None:
        self.name = name
        self.settings = settings
        self.platform_settings: PlatformSettings = settings.platforms[name]
        self.reader = LayoutConversationReader(settings.ocr)
        self._last_read_error = ""
        self._last_messages: list[DetectedMessage] = []

    @property
    def display_name(self) -> str:
        return self.platform_settings.display_name

    def switch_to_unread_conversation(self) -> bool:
        """Open the first conversation carrying a red unread-count badge or '人工回复' mark."""
        if self._close_blocking_dialog():
            return False

        region = self.platform_settings.regions.get("conversation_list", [])
        if not _valid_region(region):
            return False

        screenshot = pyautogui.screenshot(region=_to_pyautogui_region(region))
        badges = _find_red_badges(screenshot)
        
        # 方法1：模板匹配找"人工回复"（最可靠）
        human_reply_marks = []
        template_path = ROOT / "assets" / "xiaohongshu" / "human_reply_mark.png"
        if template_path.is_file():
            matcher = TemplateMatcher(confidence=0.7)
            match = matcher.find(screenshot, template_path)
            if match:
                human_reply_marks.append((match.left, match.top, match.left + match.width, match.top + match.height))
        
        # 方法2：OCR找"人工回复"（备用）
        if not human_reply_marks:
            human_reply_marks = _find_human_reply_marks(screenshot, self.settings)
        
        # 合并所有需要处理的标记位置，按y坐标排序（从上到下处理）
        all_marks = []
        for badge in badges:
            all_marks.append((badge[1], 'badge', badge))
        for mark in human_reply_marks:
            all_marks.append((mark[1], 'human_reply', mark))
        
        self._save_conversation_debug(screenshot, badges, human_reply_marks)
        
        if not all_marks:
            return False

        left, top, right, _ = region
        # 取最上面的一个待处理会话
        all_marks.sort(key=lambda x: x[0])
        _, mark_type, mark = all_marks[0]
        
        if mark_type == 'badge':
            # 红色徽章，点击徽章所在行
            row_y = top + (mark[1] + mark[3]) // 2
        else:
            # "人工回复"标记，点击文字所在行
            row_y = top + (mark[1] + mark[3]) // 2
        
        row_x = left + int((right - left) * 0.55)
        pyautogui.click(row_x, row_y)
        time.sleep(max(0.8, self.settings.runtime.click_delay_seconds))
        self._last_read_error = ""
        return True

    def read_current_conversation(self) -> str:
        if self._close_blocking_dialog():
            self._last_read_error = "检测到文件选择窗口，已关闭并跳过本轮"
            return ""

        screenshot = self.capture_chat_screenshot()
        self._last_messages = self.reader.read_messages(screenshot)
        self._last_read_error = self.reader.last_error

        if not self._last_messages:
            return ""

        latest = max(self._last_messages, key=lambda item: item.bottom)
        if latest.role != "customer":
            self._last_read_error = "最新消息是客服回复，不需要再次回复"
            return ""
        return latest.text

    def read_current_messages(self) -> list[DetectedMessage]:
        screenshot = self.capture_chat_screenshot()
        self._last_messages = self.reader.read_messages(screenshot)
        self._last_read_error = self.reader.last_error
        return self._last_messages

    def capture_training_sample(self, note: str = "") -> Path:
        screenshot = self.capture_chat_screenshot()
        store = TrainingSampleStore(Path("training_data") / self.name)
        return store.save(screenshot, platform=self.name, note=note)

    def capture_chat_screenshot(self):
        region = self.platform_settings.regions["chat_history"]
        if not _valid_region(region):
            raise RuntimeError(f"{self.display_name} 的 chat_history 坐标还未配置")

        screenshot = pyautogui.screenshot(region=_to_pyautogui_region(region))
        self._save_debug_screenshot(screenshot)
        return screenshot

    def last_read_error(self) -> str:
        return self._last_read_error

    def fill_reply(self, text: str) -> None:
        self._close_blocking_dialog()
        point = self._reply_input_point()
        if not _valid_point(point):
            raise RuntimeError(f"{self.display_name} 的 input_box 坐标还未配置")

        pyautogui.press("esc")
        time.sleep(0.1)
        # The first click activates an inactive desktop app; the second focuses its editor.
        pyautogui.click(*point)
        time.sleep(0.2)
        pyautogui.click(*point)
        time.sleep(self.settings.runtime.click_delay_seconds)
        self._validate_reply_input_focus()
        if self._close_blocking_dialog():
            self._last_read_error = "点击输入框后弹出文件选择窗口，已关闭且未填入回复"
            raise RuntimeError(self._last_read_error)
        pyautogui.hotkey("ctrl", "a")
        time.sleep(0.1)
        pyperclip.copy(text)
        pyautogui.hotkey("ctrl", "v")
        if self._close_blocking_dialog():
            self._last_read_error = "粘贴时检测到文件选择窗口，已关闭且未填入回复"
            raise RuntimeError(self._last_read_error)
        time.sleep(self.settings.runtime.paste_delay_seconds)

    def _reply_input_point(self) -> list[int] | tuple[int, int]:
        return self.platform_settings.click_points["input_box"]

    def _validate_reply_input_focus(self) -> None:
        return None

    def send_reply(self) -> None:
        if self._close_blocking_dialog():
            self._last_read_error = "发送前检测到文件选择窗口，已关闭且未发送"
            return

        pyautogui.press("enter")

    def handoff_to_human(self) -> None:
        """Transfer the current conversation when supported by the platform."""
        raise RuntimeError(f"{self.display_name} 暂不支持自动转交人工")

    def current_product_id(self) -> str | None:
        return None

    def _save_debug_screenshot(self, screenshot) -> None:
        path_text = self.settings.runtime.debug_screenshot_path
        if not path_text:
            return
        path = Path(path_text)
        path.parent.mkdir(parents=True, exist_ok=True)
        screenshot.save(path)

    @staticmethod
    def _save_conversation_debug(
        screenshot, 
        badges: list[tuple[int, int, int, int]],
        human_reply_marks: list[tuple[int, int, int, int]] | None = None,
    ) -> None:
        debug = screenshot.copy()
        draw = ImageDraw.Draw(debug)
        width, height = debug.size
        
        # 画整个截图区域的外边框（黄色），证明截图和画框功能正常
        draw.rectangle((0, 0, width-1, height-1), outline=(255, 200, 0), width=2)
        
        # 绿色框标记红色未读徽章
        for left, top, right, bottom in badges:
            draw.rectangle((left, top, right, bottom), outline=(0, 200, 0), width=3)
            draw.text((left, top-15), "未读", fill=(0, 200, 0))
        
        # 蓝色框标记"人工回复"
        if human_reply_marks:
            for left, top, right, bottom in human_reply_marks:
                draw.rectangle((left, top, right, bottom), outline=(0, 100, 255), width=3)
                draw.text((left, top-15), "人工回复", fill=(0, 100, 255))
        
        # 在左上角标注识别结果数量
        total = len(badges) + len(human_reply_marks or [])
        draw.text((10, 10), f"待处理会话: {total}个 (绿:未读红点 蓝:人工回复)", fill=(255, 0, 0))
        
        path = Path("logs") / "last_conversation_detected.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        debug.save(path)

    def _close_blocking_dialog(self) -> bool:
        try:
            active = pyautogui.getActiveWindow()
        except Exception:
            return False

        if not active:
            return False

        title = (active.title or "").strip().lower()
        blocking_titles = {"打开", "open", "另存为", "save as"}
        if title in blocking_titles or "选择" in title or "文件" in title:
            pyautogui.press("esc")
            time.sleep(0.4)
            return True
        return False


def _to_pyautogui_region(region: list[int]) -> tuple[int, int, int, int]:
    left, top, right, bottom = region
    return left, top, right - left, bottom - top


def _valid_region(region: list[int]) -> bool:
    return len(region) == 4 and region[2] > region[0] and region[3] > region[1]


def _valid_point(point: list[int]) -> bool:
    return len(point) == 2 and point[0] > 0 and point[1] > 0


def _find_red_badges(image) -> list[tuple[int, int, int, int]]:
    """Find compact Xiaohongshu-style red unread badges in a list screenshot."""
    rgb = image.convert("RGB")
    width, height = rgb.size
    pixels = rgb.load()
    red_pixels: set[tuple[int, int]] = set()

    for y in range(height):
        for x in range(width):
            red, green, blue = pixels[x, y]
            if red >= 210 and green <= 135 and blue <= 165 and red - green >= 75 and red - blue >= 55:
                red_pixels.add((x, y))

    badges: list[tuple[int, int, int, int]] = []
    while red_pixels:
        start = red_pixels.pop()
        stack = [start]
        component = [start]
        while stack:
            x, y = stack.pop()
            for neighbor in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                if neighbor in red_pixels:
                    red_pixels.remove(neighbor)
                    stack.append(neighbor)
                    component.append(neighbor)

        xs = [point[0] for point in component]
        ys = [point[1] for point in component]
        left, right = min(xs), max(xs) + 1
        top, bottom = min(ys), max(ys) + 1
        box_width = right - left
        box_height = bottom - top
        fill_ratio = len(component) / (box_width * box_height)

        if (
            12 <= box_width <= 46
            and 12 <= box_height <= 46
            and 0.65 <= box_width / box_height <= 1.55
            and fill_ratio >= 0.28
            and len(component) >= 45
        ):
            badges.append((left, top, right, bottom))

    return badges


def _find_human_reply_marks(image, settings) -> list[tuple[int, int, int, int]]:
    """Find '人工回复' gray text marks in conversation list using OCR."""
    if not settings.ocr.enabled:
        return []
    
    try:
        import pytesseract
        import numpy as np
        from PIL import ImageEnhance, ImageFilter, Image
        
        # 配置tesseract路径
        if settings.ocr.tesseract_cmd:
            pytesseract.pytesseract.tesseract_cmd = settings.ocr.tesseract_cmd
        
        width, height = image.size
        img_rgb = np.array(image.convert('RGB'))
        
        # 专门筛选灰色文字区域：R≈G≈B，且亮度在100-200之间（小红书"人工回复"的灰色）
        # 其他颜色（红色徽章、白色背景、黑色用户名）都过滤掉
        gray_mask = np.zeros((height, width), dtype=np.uint8)
        for y in range(height):
            for x in range(width):
                r, g, b = img_rgb[y, x]
                # 灰色判断：三个通道差值小，且不是太黑也不是太白
                if (abs(int(r) - int(g)) < 25 
                    and abs(int(g) - int(b)) < 25 
                    and abs(int(r) - int(b)) < 25
                    and 100 < r < 200):
                    gray_mask[y, x] = 255
        
        # 转为PIL图像，做轻微增强
        img_gray_text = Image.fromarray(gray_mask)
        img_gray_text = img_gray_text.filter(ImageFilter.SHARPEN)
        
        marks = []
        target_text = "人工回复"
        
        # 用多种PSM模式识别，不限制字符集
        for psm in [6, 7, 11, 12]:
            data = pytesseract.image_to_data(
                img_gray_text,
                lang=settings.ocr.language,
                config=f"--psm {psm}",
                output_type=pytesseract.Output.DICT,
            )
            
            # 收集所有识别到的文字块
            for i, text in enumerate(data.get("text", [])):
                text = str(text).strip().replace(" ", "")
                if not text:
                    continue
                conf = int(data["conf"][i])
                # 置信度太低的跳过
                if conf < 30:
                    continue
                    
                left = int(data["left"][i])
                top = int(data["top"][i])
                w = int(data["width"][i])
                h = int(data["height"][i])
                
                # 模糊匹配各种可能的识别结果
                match = False
                if target_text in text:
                    match = True
                elif "人工" in text and "回复" in text:
                    match = True
                elif text in ["人工回复", "人工回", "人工复", "回复", "人回复"]:
                    match = True
                # 单字组合判断：同一行附近有"人""工""回""复"四个字
                elif len(text) >= 1 and text in ["人", "工", "回", "复"]:
                    # 查找附近是否有其他三个字
                    nearby_chars = []
                    for j, text2 in enumerate(data.get("text", [])):
                        text2 = str(text2).strip().replace(" ", "")
                        if j == i or not text2:
                            continue
                        left2 = int(data["left"][j])
                        top2 = int(data["top"][j])
                        # 同一行，水平距离不超过100像素
                        if abs(top2 - top) < h*2 and abs(left2 - left) < 100:
                            if text2 in ["人", "工", "回", "复", "人工", "回复"]:
                                nearby_chars.append(text2)
                    all_chars = text + "".join(nearby_chars)
                    if "人" in all_chars and "工" in all_chars and "回" in all_chars and "复" in all_chars:
                        match = True
                        # 扩大框选范围包含四个字
                        min_left = min(left, min(int(data["left"][j]) for j in range(len(data["text"])) if abs(int(data["top"][j]) - top) < h*2 and abs(int(data["left"][j]) - left) < 100))
                        max_right = max(left + w, max(int(data["left"][j]) + int(data["width"][j]) for j in range(len(data["text"])) if abs(int(data["top"][j]) - top) < h*2 and abs(int(data["left"][j]) - left) < 100))
                        left = min_left
                        w = max_right - min_left
                
                if match:
                    box_left = left - 8
                    box_top = top - 8
                    box_right = left + w + 8
                    box_bottom = top + h + 8
                    # 去重
                    duplicate = False
                    for existing in marks:
                        cx = (box_left + box_right) / 2
                        cy = (box_top + box_bottom) / 2
                        ex_cx = (existing[0] + existing[2]) / 2
                        ex_cy = (existing[1] + existing[3]) / 2
                        if abs(cx - ex_cx) < 30 and abs(cy - ex_cy) < 20:
                            duplicate = True
                            break
                    if not duplicate:
                        marks.append((box_left, box_top, box_right, box_bottom))
        
        return marks
    except Exception as e:
        return []
