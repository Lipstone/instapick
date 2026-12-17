"""Retouche automatique et surcharges."""
import dataclasses
import math

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter, ImageOps

from instapick.models import RetouchParams

_RANGES = {
    "exposure": (-2.0, 2.0),
    "contrast": (0.0, 3.0),
    "saturation": (0.0, 3.0),
    "warmth": (-1.0, 1.0),
    "sharpen": (0.0, 2.0),
}


def auto_params(img: Image.Image) -> RetouchParams:
    mean_lum = float(np.asarray(img.convert("L"), dtype=np.float64).mean()) / 255.0
    exposure = math.log2(0.45 / max(mean_lum, 0.01))
    return RetouchParams(exposure=max(-0.7, min(0.7, exposure)))


def merge(auto: RetouchParams, overrides: dict[str, float | bool]) -> RetouchParams:
    values = {}
    for key, value in overrides.items():
        if key == "auto_level":
            values[key] = bool(value)
        elif key in _RANGES:
            number = float(value)
            if not math.isfinite(number):
                continue
            low, high = _RANGES[key]
            values[key] = max(low, min(high, number))
    return dataclasses.replace(auto, **values)


def apply(img: Image.Image, p: RetouchParams) -> Image.Image:
    out = img.convert("RGB")
    if p.auto_level:
        out = ImageOps.autocontrast(out, cutoff=0.5)
    if p.exposure != 0:
        gain = 2.0 ** p.exposure
        arr = np.asarray(out, dtype=np.float32) * gain
        out = Image.fromarray(np.clip(np.rint(arr), 0, 255).astype(np.uint8), "RGB")
    if p.contrast != 1:
        out = ImageEnhance.Contrast(out).enhance(p.contrast)
    if p.saturation != 1:
        out = ImageEnhance.Color(out).enhance(p.saturation)
    if p.warmth != 0:
        arr = np.asarray(out, dtype=np.float32)
        arr[..., 0] *= 1 + 0.1 * p.warmth
        arr[..., 2] *= 1 - 0.1 * p.warmth
        out = Image.fromarray(np.clip(np.rint(arr), 0, 255).astype(np.uint8), "RGB")
    if p.sharpen != 0:
        out = out.filter(ImageFilter.UnsharpMask(radius=2, percent=int(100 * p.sharpen), threshold=3))
    return out
