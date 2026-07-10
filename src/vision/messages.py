from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DetectedMessage:
    role: str
    text: str
    bbox: tuple[int, int, int, int]
    confidence: float

    @property
    def bottom(self) -> int:
        return self.bbox[3]

