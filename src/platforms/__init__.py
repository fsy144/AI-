from __future__ import annotations

from src.config import Settings
from src.platforms.base import DesktopPlatform
from src.platforms.douyin import DouyinPlatform
from src.platforms.taobao import TaobaoPlatform
from src.platforms.xiaohongshu import XiaohongshuPlatform


def get_platform(name: str, settings: Settings) -> DesktopPlatform:
    mapping = {
        "xiaohongshu": XiaohongshuPlatform,
        "douyin": DouyinPlatform,
        "taobao": TaobaoPlatform,
    }
    return mapping[name](name=name, settings=settings)
