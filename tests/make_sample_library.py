"""Génère tests/sample-library : 3 petites photos synthétiques pour essayer l'interface.

Usage : python tests/make_sample_library.py
- paysage.jpg : paysage dégradé, sans métadonnées
- vertical.jpg : portrait iPhone (pixels couchés + EXIF orientation 6)
- gps.jpg : carré avec date, appareil et position GPS (Biarritz)
"""
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).parent / "sample-library"


def _deg(value: float) -> tuple[int, int, float]:
    value = abs(value)
    d = int(value)
    m = int((value - d) * 60)
    return d, m, round((value - d - m / 60) * 3600, 4)


def _scene(size: tuple[int, int], top, bottom, sun) -> Image.Image:
    w, h = size
    img = Image.new("RGB", size)
    px = ImageDraw.Draw(img)
    for y in range(h):
        t = y / (h - 1)
        px.line([(0, y), (w, y)], fill=tuple(round(a + (b - a) * t) for a, b in zip(top, bottom)))
    r = min(w, h) // 8
    cx, cy = int(w * sun[0]), int(h * sun[1])
    px.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(250, 226, 160))
    px.polygon([(0, h), (0, int(h * 0.8)), (int(w * 0.35), int(h * 0.68)), (int(w * 0.7), int(h * 0.82)), (w, int(h * 0.72)), (w, h)], fill=(28, 36, 44))
    return img


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)

    _scene((1200, 800), (70, 110, 170), (240, 170, 120), (0.7, 0.4)).save(OUT / "paysage.jpg", "JPEG", quality=85)

    # Capteur couché 1200x800 + orientation 6 => affichée en 800x1200 (vertical)
    exif = Image.Exif()
    exif[0x0112] = 6
    _scene((1200, 800), (40, 60, 110), (200, 120, 110), (0.3, 0.5)).save(OUT / "vertical.jpg", "JPEG", quality=85, exif=exif)

    exif = Image.Exif()
    exif[0x0110] = "iPhone 15 Pro"
    sub = exif.get_ifd(0x8769)
    sub[0x9003] = "2026:07:14 19:42:10"
    sub[0x8827] = 50
    sub[0x920A] = 6.8
    gps = exif.get_ifd(0x8825)
    gps[1], gps[2], gps[3], gps[4] = "N", _deg(43.4832), "W", _deg(-1.5586)
    _scene((1000, 1000), (90, 140, 150), (230, 190, 130), (0.5, 0.35)).save(OUT / "gps.jpg", "JPEG", quality=85, exif=exif)


if __name__ == "__main__":
    main()
