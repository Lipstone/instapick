"""Recadrage aux formats Instagram."""
from __future__ import annotations

from PIL import Image

from .models import Analysis, Annotation

FORMATS: dict[str, tuple[int, int]] = {
    "portrait": (1080, 1350),
    "square": (1080, 1080),
    "landscape": (1080, 566),
    "story": (1080, 1920),
}
TARGET_WIDTH = 1080


def choose_format(width: int, height: int, annotation: Annotation, analysis: Analysis | None) -> str:
    if annotation.format:
        return annotation.format
    if analysis and analysis.suggested_format and analysis.suggested_format != "story":
        return analysis.suggested_format
    if height >= width:
        return "portrait"
    return "square" if width / height < 1.5 else "landscape"


def compute_crop(
    width: int,
    height: int,
    fmt: str,
    focus: tuple[float, float] | None,
    subject_box: tuple[float, float, float, float] | None,
) -> tuple[int, int, int, int]:
    """Fenêtre maximale au ratio du format, centrée sur le focus, le sujet ou l'image."""
    tw, th = FORMATS[fmt]
    ratio = tw / th
    if width / height > ratio:
        h, w = height, min(width, round(height * ratio))
    else:
        w, h = width, min(height, round(width / ratio))

    if focus is not None:
        cx, cy = focus[0] * width, focus[1] * height
    elif subject_box is not None:
        cx = (subject_box[0] + subject_box[2]) / 2 * width
        cy = (subject_box[1] + subject_box[3]) / 2 * height
    else:
        cx, cy = width / 2, height / 2

    left = max(0, min(width - w, round(cx - w / 2)))
    top = max(0, min(height - h, round(cy - h / 2)))
    return left, top, left + w, top + h


def apply_crop(
    img: Image.Image, fmt: str, box: tuple[int, int, int, int]
) -> tuple[Image.Image, list[str]]:
    cropped = img.crop(box)
    if cropped.width >= TARGET_WIDTH:
        return cropped.resize(FORMATS[fmt], Image.LANCZOS), []
    return cropped, [
        f"Image source trop petite : {cropped.width} px de large (cible {TARGET_WIDTH} px)"
    ]
