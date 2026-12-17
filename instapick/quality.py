"""Qualité technique (netteté, exposition) et détection de doublons."""
from __future__ import annotations

from dataclasses import dataclass

import imagehash
import numpy as np
from PIL import Image

ANALYSIS_WIDTH = 1024


@dataclass
class QualityReport:
    sharpness: float
    exposure: float
    clipped: float
    score: float


def _luminance(img: Image.Image) -> np.ndarray:
    gray = img.convert("L")
    if gray.width > ANALYSIS_WIDTH:
        height = max(1, round(gray.height * ANALYSIS_WIDTH / gray.width))
        gray = gray.resize((ANALYSIS_WIDTH, height), Image.Resampling.LANCZOS)
    return np.asarray(gray, dtype=np.float64)


def _laplacian_variance(lum: np.ndarray) -> float:
    if lum.shape[0] < 3 or lum.shape[1] < 3:
        return 0.0
    lap = (
        lum[:-2, 1:-1] + lum[2:, 1:-1] + lum[1:-1, :-2] + lum[1:-1, 2:] - 4 * lum[1:-1, 1:-1]
    )
    return float(lap.var())


def assess(img: Image.Image) -> QualityReport:
    lum = _luminance(img)
    sharpness = _laplacian_variance(lum)
    exposure = float(lum.mean() / 255)
    clipped = float(((lum <= 2) | (lum >= 253)).mean())
    score = 0.6 * min(sharpness / 300, 1) + 0.4 * (1 - min(abs(exposure - 0.45) / 0.45, 1))
    score *= 1 - clipped
    return QualityReport(sharpness, exposure, clipped, score)


def phash(img: Image.Image) -> str:
    return str(imagehash.phash(img))


def is_near_duplicate(a: str, b: str, max_distance: int = 8) -> bool:
    return imagehash.hex_to_hash(a) - imagehash.hex_to_hash(b) <= max_distance
