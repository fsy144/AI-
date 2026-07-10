from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class RuntimeSettings:
    scan_interval_seconds: float
    paste_delay_seconds: float
    click_delay_seconds: float
    debug_screenshot_path: str


@dataclass(frozen=True)
class AISettings:
    enabled: bool
    model_env: str
    api_key_env: str
    temperature: float
    max_output_tokens: int
    system_prompt: str


@dataclass(frozen=True)
class OCRSettings:
    enabled: bool
    language: str
    tesseract_cmd: str


@dataclass(frozen=True)
class PlatformSettings:
    display_name: str
    regions: dict[str, list[int]]
    click_points: dict[str, list[int]]
    templates: dict[str, Any] = field(default_factory=dict)
    template_confidence: float = 0.84
    product_templates: dict[str, str] = field(default_factory=dict)
    product_template_confidence: float = 0.78
    product_text_keywords: dict[str, list[str]] = field(default_factory=dict)


@dataclass(frozen=True)
class Settings:
    runtime: RuntimeSettings
    ai: AISettings
    ocr: OCRSettings
    platforms: dict[str, PlatformSettings]


def load_settings(path: Path) -> Settings:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return Settings(
        runtime=_load_dataclass(RuntimeSettings, data["runtime"]),
        ai=_load_dataclass(AISettings, data["ai"]),
        ocr=_load_dataclass(OCRSettings, data["ocr"]),
        platforms={
            name: _load_dataclass(PlatformSettings, value)
            for name, value in data["platforms"].items()
        },
    )


def _load_dataclass(cls: type, data: dict[str, Any]):
    return cls(**data)
