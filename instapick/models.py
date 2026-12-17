"""Modèles partagés entre les étapes du pipeline."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from instapick.quality import QualityReport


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


class Analysis(BaseModel):
    subject_box: tuple[float, float, float, float] | None = None  # x0,y0,x1,y1 normalisés
    aesthetic: float = 5
    instagram_fit: float = 5
    suggested_format: Literal["portrait", "square", "landscape"] | None = None
    description: str = ""
    issues: list[str] = []
    source: Literal["claude", "locale", "fallback"] = "claude"


class Caption(BaseModel):
    text: str
    hashtags: list[str] = []  # sans '#', sans espaces


@dataclass
class Candidate:
    meta: PhotoMeta
    annotation: Annotation
    quality: QualityReport
    phash: str
    analysis: Analysis
    score: float = 0.0
