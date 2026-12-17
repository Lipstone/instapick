"""Lecture EXIF / XMP d'une photo vers PhotoMeta."""
from __future__ import annotations

import hashlib
import logging
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageOps
from pillow_heif import register_heif_opener

from .models import PhotoMeta

register_heif_opener()
log = logging.getLogger(__name__)

EXIF_IFD = 0x8769
GPS_IFD = 0x8825


def open_image(path: Path) -> Image.Image:
    """Ouvre l'image, la redresse selon l'EXIF et la convertit en RGB."""
    with Image.open(path) as img:
        img.load()
        return ImageOps.exif_transpose(img).convert("RGB")


def _dms_to_deg(dms, ref) -> float:
    d, m, s = (float(x) for x in dms)
    deg = d + m / 60 + s / 3600
    return -deg if ref in ("S", "W") else deg


def _gps(exif) -> tuple[float, float] | None:
    g = exif.get_ifd(GPS_IFD)
    try:
        lat = _dms_to_deg(g[2], g[1])
        lon = _dms_to_deg(g[4], g[3])
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        return None
    return (lat, lon)


def _text(v) -> str | None:
    return v.strip() or None if isinstance(v, str) else None


def _find(node, key):
    """Premier élément nommé `key` (en profondeur) dans le dict XMP."""
    if isinstance(node, dict):
        if key in node:
            return node[key]
        for v in node.values():
            r = _find(v, key)
            if r is not None:
                return r
    elif isinstance(node, list):
        for v in node:
            r = _find(v, key)
            if r is not None:
                return r
    return None


def _li_list(v) -> list[str]:
    li = _find(v, "li")
    if li is None:
        return []
    if isinstance(li, (str, dict)):
        li = [li]
    out = []
    for x in li:
        t = _text(x)
        if t:
            out.append(t)
    return out


def _xmp(img: Image.Image) -> dict:
    try:
        return img.getxmp() or {}
    except Exception:  # XMP mal formé : on l'ignore
        return {}


def _lang_alt(v) -> str | None:
    li = _find(v, "li")
    if li is None:
        return _text(v)
    if isinstance(li, list):
        li = li[0] if li else None
    if isinstance(li, dict):
        li = li.get("text") or li.get("#text")
    return _text(li) if isinstance(li, str) else None


def read_metadata(path: Path) -> PhotoMeta | None:
    """Métadonnées de la photo, ou None (avec avertissement) si illisible."""
    path = Path(path)
    try:
        data = path.read_bytes()
        with Image.open(path) as img:
            img.load()
            exif = img.getexif()
            xmp = _xmp(img)
            orientation = exif.get(0x0112, 1)
            w, h = img.size
    except Exception as e:
        log.warning("Fichier illisible, ignoré : %s (%s)", path.name, e)
        return None
    if orientation in (5, 6, 7, 8):
        w, h = h, w

    sub = exif.get_ifd(EXIF_IFD)
    taken_at = None
    raw = sub.get(0x9003) or exif.get(0x0132)
    if raw:
        try:
            taken_at = datetime.strptime(str(raw), "%Y:%m:%d %H:%M:%S")
        except ValueError:
            pass
    focal = sub.get(0x920A)
    iso = sub.get(0x8827)
    if isinstance(iso, tuple):
        iso = iso[0] if iso else None
    model = exif.get(0x0110)
    lens = sub.get(0xA434)

    rating = _find(xmp, "Rating")
    try:
        rating = int(rating) if rating is not None else None
    except (TypeError, ValueError):
        rating = None

    return PhotoMeta(
        path=path,
        sha256=hashlib.sha256(data).hexdigest(),
        width=w,
        height=h,
        taken_at=taken_at,
        gps=_gps(exif),
        camera=str(model).strip() if model else None,
        lens=str(lens).strip() if lens else None,
        focal_mm=float(focal) if focal is not None else None,
        iso=int(iso) if iso is not None else None,
        keywords=_li_list(_find(xmp, "subject")),
        rating=rating,
        title=_lang_alt(_find(xmp, "title")),
        description=_lang_alt(_find(xmp, "description")),
    )
