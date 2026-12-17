"""Export d'un post prêt à publier : image sans métadonnées, légende, trace JSON."""
from __future__ import annotations

import json
from dataclasses import asdict
from datetime import date
from pathlib import Path

from PIL import Image

from .caption import render
from .models import Candidate, Caption, RetouchParams


def _post_dir(out_root: Path, c: Candidate) -> Path:
    day = c.meta.taken_at.date() if c.meta.taken_at else date.today()
    base = f"{day.isoformat()}_{c.meta.path.stem}"
    out_root.mkdir(parents=True, exist_ok=True)
    n = 1
    while True:
        path = out_root / (base if n == 1 else f"{base}-{n}")
        try:
            path.mkdir()
            return path
        except FileExistsError:
            n += 1


def export_post(
    img: Image.Image,
    cap: Caption,
    c: Candidate,
    fmt: str,
    box: tuple[int, int, int, int],
    params: RetouchParams,
    warnings: list[str],
    out_root: Path,
) -> Path:
    d = _post_dir(out_root, c)
    clean = Image.new("RGB", img.size)  # image neuve : aucune métadonnée héritée
    clean.paste(img.convert("RGB"))
    clean.save(d / "image.jpg", "JPEG", quality=92)
    (d / "caption.txt").write_text(render(cap), encoding="utf-8")
    post = {
        "source": str(c.meta.path.resolve()),
        "sha256": c.meta.sha256,
        "format": fmt,
        "crop_box": list(box),
        "retouch": asdict(params),
        "score": c.score,
        "analysis": c.analysis.model_dump(),
        "warnings": warnings,
    }
    (d / "post.json").write_text(json.dumps(post, ensure_ascii=False, indent=2), encoding="utf-8")
    return d
