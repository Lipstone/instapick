"""Modèles partagés entre les étapes du pipeline."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path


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
