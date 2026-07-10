from __future__ import annotations

import time
from pathlib import Path

import pyautogui

from src.platforms.base import (
    DesktopPlatform,
    _valid_region,
    _to_pyautogui_region,
    _find_red_badges,
    _find_human_reply_marks,
)
from src.vision.template_matcher import TemplateMatcher, save_match_debug


ROOT = Path(__file__).resolve().parents[2]


class XiaohongshuPlatform(DesktopPlatform):
    def __init__(self, name, settings) -> None:
        super().__init__(name, settings)
        self._current_product_id: str | None = None
        self._visible_product_matches = []
        self._visible_product_text_mentions = []
        self._last_chat_screenshot = None

    def switch_to_unread_conversation(self) -> bool:
        """小红书专属：先OCR定位"待人工回复"分组，再展开并点击分组内第一个会话。

        改进逻辑：
        1. OCR 先找"待人工回复"文字，确认分组存在并精确定位
        2. 在文字左侧小范围检测箭头，判断折叠/展开状态
        3. 折叠则点击展开
        4. 只在分组标题下方查找会话标记，点击最上面的
        """
        if self._close_blocking_dialog():
            return False

        region = self.platform_settings.regions.get("conversation_list", [])
        if not _valid_region(region):
            return False

        screenshot = pyautogui.screenshot(region=_to_pyautogui_region(region))

        # 第一步：OCR 找"待人工回复"分组标题
        header_bbox = self._find_pending_group_header(screenshot)
        if header_bbox is None:
            # 没有找到"待人工回复"分组，可能全部处理完了
            return False

        header_left, header_top, header_right, header_bottom = header_bbox

        # 第二步：在标题左侧检测箭头状态，折叠则展开
        self._ensure_group_expanded(screenshot, region, header_bbox)

        # 第三步：重新截图，在分组内容范围内查找待处理会话
        screenshot = pyautogui.screenshot(region=_to_pyautogui_region(region))
        badges = _find_red_badges(screenshot)

        # 模板匹配找"人工回复"标记
        human_reply_marks = []
        template_path = ROOT / "assets" / "xiaohongshu" / "human_reply_mark.png"
        if template_path.is_file():
            matcher = TemplateMatcher(confidence=0.7)
            match = matcher.find(screenshot, template_path)
            if match:
                human_reply_marks.append((match.left, match.top, match.left + match.width, match.top + match.height))

        # OCR 备用找"人工回复"
        if not human_reply_marks:
            human_reply_marks = _find_human_reply_marks(screenshot, self.settings)

        # 合并所有标记
        all_marks = []
        for badge in badges:
            all_marks.append((badge[1], 'badge', badge))
        for mark in human_reply_marks:
            all_marks.append((mark[1], 'human_reply', mark))

        self._save_conversation_debug(screenshot, badges, human_reply_marks)

        if not all_marks:
            return False

        all_marks.sort(key=lambda x: x[0])

        # 只保留分组标题下方的标记（标题底部以下留10像素余量）
        content_top = header_bottom + 10
        valid_marks = [m for m in all_marks if m[0] >= content_top]

        if not valid_marks:
            return False

        # 取最上面的有效会话
        _, mark_type, mark = valid_marks[0]

        left, top, right, _ = region
        row_y = top + (mark[1] + mark[3]) // 2
        row_x = left + int((right - left) * 0.55)
        pyautogui.click(row_x, row_y)
        time.sleep(max(0.8, self.settings.runtime.click_delay_seconds))
        self._last_read_error = ""
        self._current_product_id = None
        return True

    def _find_pending_group_header(self, screenshot) -> tuple[int, int, int, int] | None:
        """用 OCR 在截图中查找"待人工回复"分组标题，返回 bbox (left, top, right, bottom)。

        只取最靠上的匹配，因为分组标题肯定在列表顶部。
        """
        if not self.settings.ocr.enabled:
            return None

        try:
            import pytesseract
            import numpy as np

            if self.settings.ocr.tesseract_cmd:
                pytesseract.pytesseract.tesseract_cmd = self.settings.ocr.tesseract_cmd

            data = pytesseract.image_to_data(
                screenshot,
                lang=self.settings.ocr.language,
                config="--psm 6",
                output_type=pytesseract.Output.DICT,
            )
        except Exception:
            return None

        candidates = []
        for i, text in enumerate(data.get("text", [])):
            text = str(text).strip().replace(" ", "")
            if not text:
                continue
            conf = int(data["conf"][i])
            if conf < 30:
                continue

            left = int(data["left"][i])
            top = int(data["top"][i])
            w = int(data["width"][i])
            h = int(data["height"][i])

            # 模糊匹配：包含"待人工回复"或"人工回复"
            matched = False
            if "待人工回复" in text:
                matched = True
            elif "人工回复" in text and ("待" in text or len(text) >= 4):
                matched = True
            # 拆字匹配：同一行附近有"待""人""工""回""复"
            elif len(text) == 1 and text in "待人工回复":
                nearby = self._find_nearby_chars(data, i, text, max_dist=80)
                combined = text + "".join(nearby)
                if "人" in combined and "工" in combined and "回" in combined and "复" in combined:
                    matched = True
                    # 扩大范围
                    min_left = min(left, min(int(data["left"][j]) for j in range(len(data["text"]))
                                            if abs(int(data["top"][j]) - top) < h * 2
                                            and abs(int(data["left"][j]) - left) < 80))
                    max_right = max(left + w, max(int(data["left"][j]) + int(data["width"][j])
                                                  for j in range(len(data["text"]))
                                                  if abs(int(data["top"][j]) - top) < h * 2
                                                  and abs(int(data["left"][j]) - left) < 80))
                    left = min_left
                    w = max_right - min_left

            if matched:
                # 过滤掉太靠上的（顶部 40 像素内是标签栏"当前会话/全部会话"，不是分组标题）
                if top >= 40:
                    candidates.append((top, left, left + w, top + h))

        if not candidates:
            return None

        # 取最靠上的（y 最小的）
        candidates.sort(key=lambda x: x[0])
        return candidates[0]

    @staticmethod
    def _find_nearby_chars(data, current_idx, current_char, max_dist=80) -> list[str]:
        """查找 OCR 结果中与当前字同一行附近的其他字。"""
        nearby = []
        top = int(data["top"][current_idx])
        left = int(data["left"][current_idx])
        h = int(data["height"][current_idx])

        for j, other_text in enumerate(data.get("text", [])):
            if j == current_idx:
                continue
            other_text = str(other_text).strip()
            if not other_text:
                continue
            other_top = int(data["top"][j])
            other_left = int(data["left"][j])
            if abs(other_top - top) < h * 2 and abs(other_left - left) < max_dist:
                nearby.append(other_text)
        return nearby

    def _ensure_group_expanded(self, screenshot, region: list[int], header_bbox: tuple[int, int, int, int]) -> None:
        """在分组标题左侧检测箭头，若折叠则点击展开。

        箭头在文字左侧，限定在标题高度范围内的左侧区域检测，
        不会匹配到其他分组的箭头。
        """
        collapsed_template = ROOT / "assets" / "xiaohongshu" / "arrow_collapsed.png"
        expanded_template = ROOT / "assets" / "xiaohongshu" / "arrow_expanded.png"

        header_left, header_top, header_right, header_bottom = header_bbox
        header_height = header_bottom - header_top

        # 箭头检测区域：标题左侧 50 像素宽，与标题同高
        arrow_region_left = max(0, header_left - 60)
        arrow_region_top = max(0, header_top - 5)
        arrow_region_width = header_left - arrow_region_left + 10
        arrow_region_height = header_height + 10
        arrow_region = (arrow_region_left, arrow_region_top, arrow_region_width, arrow_region_height)

        matcher = TemplateMatcher(confidence=0.6)  # 小区域检测，置信度可稍低

        # 先检测折叠箭头（向右 >）
        collapsed_match = matcher.find(screenshot, collapsed_template, region=arrow_region)
        if collapsed_match:
            # 折叠状态，点击标题文字展开
            left, top, _right, _bottom = region
            click_x = left + (header_left + header_right) // 2
            # 点击文字下半部分，避免偏上点到标签栏
            click_y = top + header_top + int(header_height * 0.7)
            pyautogui.click(click_x, click_y)
            time.sleep(max(0.6, self.settings.runtime.click_delay_seconds))
            return

        # 再检测展开箭头（向下 ∨），确认是展开状态
        expanded_match = matcher.find(screenshot, expanded_template, region=arrow_region)
        if expanded_match:
            # 已经展开，不操作
            return

        # 箭头都没检测到，保守尝试点击标题文字（宁可展开也不要折叠）
        left, top, _right, _bottom = region
        click_x = left + (header_left + header_right) // 2
        click_y = top + header_top + int(header_height * 0.7)
        pyautogui.click(click_x, click_y)
        time.sleep(max(0.6, self.settings.runtime.click_delay_seconds))

    def capture_chat_screenshot(self):
        window = _find_xiaohongshu_window()
        if window is None:
            screenshot = super().capture_chat_screenshot()
        else:
            # The center chat column changes with the eva window size. Keep the
            # capture above the editor so the newest customer bubble is complete.
            left = window.left + round(window.width * 0.285)
            top = window.top + round(window.height * 0.14)
            right = window.left + round(window.width * 0.65)
            bottom = window.top + round(window.height * 0.76)
            screenshot = pyautogui.screenshot(region=(left, top, right - left, bottom - top))
            self._save_debug_screenshot(screenshot)
        self._last_chat_screenshot = screenshot
        self._recognize_product(screenshot)
        return screenshot

    def read_current_conversation(self) -> str:
        text = super().read_current_conversation()
        if not text or not self._last_messages:
            return text

        latest = max(self._last_messages, key=lambda item: item.bottom)
        for match, product_id in self._visible_product_matches:
            if _message_is_inside_product_card(latest.bbox, match):
                self._current_product_id = product_id
                return "【产品链接】"

        customer_product_id = self._product_id_from_customer_text(text)
        if customer_product_id:
            self._current_product_id = customer_product_id
            return text

        self._recognize_product_text_mentions()
        nearest_product_id = self._product_id_from_nearest_card(latest.bbox)
        if nearest_product_id:
            self._current_product_id = nearest_product_id
            if _looks_like_product_badge_text(text):
                return "【产品链接】"
            return text

        text_product_id = self._product_id_from_card_text(text)
        if text_product_id:
            self._current_product_id = text_product_id
            return "【产品链接】"
        return text

    def _product_id_from_card_text(self, text: str) -> str | None:
        """Recognize a partially visible product card from its OCR title."""
        compact = _compact_text(text)
        if "phatma" not in compact and "pnz" not in compact:
            return None
        return self._product_id_from_keywords(compact)

    def _product_id_from_customer_text(self, text: str) -> str | None:
        """Let explicit product names in the customer's question update context."""
        return self._product_id_from_keywords(_compact_text(text))

    def _product_id_from_keywords(self, compact_text: str) -> str | None:
        for product_id, keywords in self.platform_settings.product_text_keywords.items():
            normalized_keywords = [_compact_text(keyword) for keyword in keywords]
            if any(keyword and keyword in compact_text for keyword in normalized_keywords):
                return product_id
        return None

    def current_product_id(self) -> str | None:
        return self._current_product_id

    def _reply_input_point(self) -> tuple[int, int] | list[int]:
        """Locate the editor from the live app window instead of stale screen coordinates."""
        window = _find_xiaohongshu_window()
        if window is None:
            raise RuntimeError("找不到小红书客服窗口（窗口标题应为 eva 或包含 Phatma）")

        x = window.left + round(window.width * 0.47)
        bottom_margin = max(80, round(window.height * 0.10))
        y = window.top + window.height - bottom_margin
        return x, y

    def _validate_reply_input_focus(self) -> None:
        try:
            active = pyautogui.getActiveWindow()
        except Exception as exc:
            raise RuntimeError(f"无法确认输入框焦点：{exc}") from exc
        title = (active.title or "").strip().lower() if active else ""
        if title != "eva" and "phatma" not in title:
            raise RuntimeError(f"点击输入框后客服窗口未获得焦点，当前窗口：{title or '未知'}")

    def _recognize_product(self, screenshot) -> None:
        self._visible_product_matches = []
        configured = self.platform_settings.product_templates
        available = [
            (product_id, ROOT / path)
            for product_id, path in configured.items()
            if (ROOT / path).is_file()
        ]
        if not available:
            return

        matcher = TemplateMatcher(self.platform_settings.product_template_confidence)
        matches = []
        for product_id, path in available:
            match = matcher.find(screenshot, path)
            if match:
                matches.append((match, product_id, path))
        if not matches:
            return

        self._visible_product_matches = [(match, product_id) for match, product_id, _path in matches]
        match, _product_id, _path = max(matches, key=lambda item: item[0].confidence)
        save_match_debug(screenshot, match, ROOT / "logs" / "last_product_detected.png")

    def _recognize_product_text_mentions(self) -> None:
        self._visible_product_text_mentions = []
        screenshot = self._last_chat_screenshot
        if screenshot is None or not self.settings.ocr.enabled:
            return

        try:
            import pytesseract

            data = pytesseract.image_to_data(
                screenshot,
                lang=self.settings.ocr.language,
                config="--psm 6",
                output_type=pytesseract.Output.DICT,
            )
        except Exception:
            return

        grouped: dict[tuple[int, int, int], list[int]] = {}
        for index, raw_text in enumerate(data.get("text", [])):
            if not str(raw_text).strip():
                continue
            key = (
                int(data["block_num"][index]),
                int(data["par_num"][index]),
                int(data["line_num"][index]),
            )
            grouped.setdefault(key, []).append(index)

        mentions = []
        for indexes in grouped.values():
            line_text = "".join(str(data["text"][index]).strip() for index in indexes)
            product_id = self._product_id_from_card_text(line_text) or self._product_id_from_keywords(_compact_text(line_text))
            if not product_id:
                continue

            left = min(int(data["left"][index]) for index in indexes)
            top = min(int(data["top"][index]) for index in indexes)
            right = max(int(data["left"][index]) + int(data["width"][index]) for index in indexes)
            bottom = max(int(data["top"][index]) + int(data["height"][index]) for index in indexes)
            mentions.append(((left, top, right, bottom), product_id))

        self._visible_product_text_mentions = mentions

    def _product_id_from_nearest_card(self, latest_bbox: tuple[int, int, int, int]) -> str | None:
        latest_left, latest_top, latest_right, latest_bottom = latest_bbox
        latest_top = latest_bbox[1]
        candidates: list[tuple[int, str]] = []

        for match, product_id in self._visible_product_matches:
            match_bottom = match.top + match.height
            vertically_overlaps = latest_bottom >= match.top - 20 and latest_top <= match_bottom + 80
            horizontally_near = latest_right >= match.left - 40 and latest_left <= match.left + match.width + 360
            if vertically_overlaps and horizontally_near:
                candidates.append((0, product_id))
                continue

            distance = latest_top - match_bottom
            if -20 <= distance <= 420:
                candidates.append((abs(distance), product_id))

        for bbox, product_id in self._visible_product_text_mentions:
            card_left, card_top, card_right, card_bottom = bbox
            vertically_overlaps = latest_bottom >= card_top - 20 and latest_top <= card_bottom + 120
            horizontally_near = latest_right >= card_left - 80 and latest_left <= card_right + 260
            if vertically_overlaps and horizontally_near:
                candidates.append((0, product_id))
                continue

            distance = latest_top - bbox[3]
            if -20 <= distance <= 420:
                candidates.append((abs(distance), product_id))

        if not candidates:
            return None
        return min(candidates, key=lambda item: item[0])[1]

    def handoff_to_human(self) -> None:
        """Find and click every handoff control from image templates."""
        template_paths = self._handoff_template_paths()
        matcher = TemplateMatcher(self.platform_settings.template_confidence)
        region = _window_region(_find_xiaohongshu_window())

        try:
            self._find_and_click(matcher, template_paths["handoff_button"], "01_handoff_button", region)
            reason_match = self._find_any_and_click(
                matcher,
                template_paths["handoff_reason_options"],
                "02_handoff_reason",
                region,
            )
            self._find_any_and_click(
                matcher,
                template_paths["handoff_reason_options"],
                "03_handoff_reason_option",
                _region_below(reason_match.top + reason_match.height, region),
            )
            self._find_and_click(matcher, template_paths["handoff_confirm"], "04_handoff_confirm", region)

            if not matcher.wait_until_gone(
                pyautogui.screenshot,
                template_paths["handoff_confirm"],
                region=region,
                timeout=4.0,
            ):
                raise RuntimeError("点击确认转交后按钮仍然存在，转交未完成")
        except Exception as exc:
            if isinstance(exc, RuntimeError):
                raise
            raise RuntimeError(f"小红书自动转交操作失败：{exc}") from exc

    def _handoff_template_paths(self) -> dict[str, Path | list[Path]]:
        required = ("handoff_button", "handoff_confirm")
        configured = self.platform_settings.templates
        missing_config = [name for name in required if not configured.get(name)]
        option_values = configured.get("handoff_reason_options")
        if not isinstance(option_values, list) or len(option_values) != 5:
            missing_config.append("handoff_reason_options（必须配置5张）")
        if missing_config:
            raise RuntimeError(f"未配置按钮模板：{', '.join(missing_config)}")

        paths: dict[str, Path | list[Path]] = {name: ROOT / configured[name] for name in required}
        option_paths = [ROOT / value for value in option_values]
        paths["handoff_reason_options"] = option_paths
        all_paths = [path for path in paths.values() if isinstance(path, Path)] + option_paths
        missing_files = [str(path) for path in all_paths if not path.is_file()]
        if missing_files:
            raise RuntimeError("缺少按钮模板图片：\n" + "\n".join(missing_files))
        return paths

    def _find_and_click(
        self,
        matcher: TemplateMatcher,
        template_path: Path,
        debug_name: str,
        region: tuple[int, int, int, int] | None,
    ):
        match, screenshot = matcher.wait_for(
            pyautogui.screenshot,
            template_path,
            region=region,
            timeout=4.0,
        )
        save_match_debug(screenshot, match, ROOT / "logs" / f"handoff_{debug_name}.png")
        pyautogui.click(*match.center)
        time.sleep(max(0.5, self.settings.runtime.click_delay_seconds))
        return match

    def _find_any_and_click(
        self,
        matcher: TemplateMatcher,
        template_paths: list[Path],
        debug_name: str,
        region: tuple[int, int, int, int] | None,
    ):
        match, screenshot, _matched_path = matcher.wait_for_any(
            pyautogui.screenshot,
            template_paths,
            region=region,
            timeout=4.0,
        )
        save_match_debug(screenshot, match, ROOT / "logs" / f"handoff_{debug_name}.png")
        pyautogui.click(*match.center)
        time.sleep(max(0.5, self.settings.runtime.click_delay_seconds))
        return match


def _find_xiaohongshu_window():
    candidates = []
    try:
        for window in pyautogui.getAllWindows():
            title = (window.title or "").strip().lower()
            if (title == "eva" or "phatma" in title) and window.width >= 500 and window.height >= 400:
                candidates.append(window)
    except Exception:
        return None
    return max(candidates, key=lambda item: item.width * item.height, default=None)


def _window_region(window) -> tuple[int, int, int, int] | None:
    if window is None:
        return None
    screen = pyautogui.size()
    left = max(0, window.left)
    top = max(0, window.top)
    right = min(screen.width, window.left + window.width)
    bottom = min(screen.height, window.top + window.height)
    if right <= left or bottom <= top:
        return None
    return left, top, right - left, bottom - top


def _region_below(top: int, window_region: tuple[int, int, int, int] | None):
    screen = pyautogui.size()
    if window_region is None:
        return 0, top, screen.width, max(1, screen.height - top)
    left, window_top, width, height = window_region
    bottom = window_top + height
    return left, top, width, max(1, bottom - top)


def _message_is_inside_product_card(bbox, match) -> bool:
    """Return true when OCR text belongs to a matched product-link card."""
    center_x = (bbox[0] + bbox[2]) / 2
    center_y = (bbox[1] + bbox[3]) / 2
    padding_x = max(8, match.width * 0.05)
    padding_y = max(8, match.height * 0.05)
    return (
        match.left - padding_x <= center_x <= match.left + match.width + padding_x
        and match.top - padding_y <= center_y <= match.top + match.height + padding_y
    )


def _compact_text(text: str) -> str:
    """Normalize OCR/product text for loose keyword matching."""
    return "".join(str(text).lower().split())


def _looks_like_product_badge_text(text: str) -> bool:
    """Return true when OCR picked product-card labels instead of a real customer message."""
    compact = _compact_text(text)
    if not compact:
        return False

    badge_keywords = (
        "180天最低价",
        "天最低价",
        "退货包运费",
        "退货包运",
        "极速退款",
        "旗舰店",
        "店播",
        "phatma",
        "pnz",
    )
    if any(keyword in compact for keyword in badge_keywords):
        return True
    if "最低价" in compact and any(char.isdigit() for char in compact):
        return True
    return compact.startswith("¥") or compact.startswith("￥")
