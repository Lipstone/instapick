"""Modèles partagés entre les étapes du pipeline."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Literal


@dataclass
class PhotoMeta:
    path: Path
    sha256: str
    width: int  # après rotation EXIF
    height: int  # après rotation EXIF
    taken_at: datetime | None = None
    gps: tuple[float, float] | None = None
    camera: str | None = None
    lens: str | None = None
    focal_mm: float | None = None
    iso: int | None = None
    keywords: list[str] = field(default_factory=list)
    rating: int | None = None
    title: str | None = None
    description: str | None = None


@dataclass
class RetouchParams:
    auto_level: bool = True
    exposure: float = 0.0  # EV
    contrast: float = 1.0
    saturation: float = 1.0
    warmth: float = 0.0  # -1..1
    sharpen: float = 0.5  # 0..2


@dataclass
class Annotation:
    post: Literal["must", "never"] | None = None
    format: Literal["portrait", "square", "landscape", "story"] | None = None
    focus: tuple[float, float] | None = None
    retouch: dict[str, float | bool] = field(default_factory=dict)
    caption: str | None = None
    tags: list[str] = field(default_factory=list)
    location: str | None = None
