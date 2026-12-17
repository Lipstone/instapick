"""API FastAPI de l'interface d'annotation (locale, lecture seule du cache d'analyse)."""
from __future__ import annotations

import dataclasses
import io
from collections.abc import Callable
from pathlib import Path
from typing import Any

import anthropic
from fastapi import Body, FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from PIL import Image

from .. import retouch
from ..analyze import cache_path, latest_cached, read_cached
from ..annotations import (
    annotation_from_dict,
    annotation_to_dict,
    load_annotations,
    save_annotation,
)
from ..cli import STATE_DIR, run_pipeline
from ..crop import apply_crop, choose_format, compute_crop
from ..fsutil import write_atomic
from ..history import History
from ..local_ai import OllamaClient
from ..metadata import open_image, read_metadata
from ..models import Analysis, Annotation, PhotoMeta
from ..scan import scan_library

STATIC_DIR = Path(__file__).parent / "static"
THUMB_SIDE = 400
FULL_SIDE = 1600
_RETOUCH_KEYS = ("exposure", "contrast", "saturation", "warmth", "sharpen")


class RunRequest(BaseModel):
    count: int = Field(default=3, ge=1)
    no_ai: bool = False


def _jpeg(img: Image.Image, quality: int = 85) -> Response:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=quality)
    return Response(buf.getvalue(), media_type="image/jpeg")


def _fit(img: Image.Image, side: int) -> Image.Image:
    img = img.copy()
    img.thumbnail((side, side))
    return img


def create_app(
    library: Path,
    out: Path,
    client_factory: Callable[[], anthropic.Anthropic | OllamaClient | None],
) -> FastAPI:
    library = Path(library).resolve()
    out = Path(out)
    state = library / STATE_DIR
    app = FastAPI(title="instapick")
    index: dict[str, PhotoMeta] = {}

    def rescan() -> int:
        metas = (read_metadata(p) for p in scan_library(library))
        fresh: dict[str, PhotoMeta] = {}
        for m in metas:
            if m is not None:
                fresh.setdefault(m.sha256[:16], m)
        index.clear()
        index.update(fresh)
        return len(fresh)

    def relpath(meta: PhotoMeta) -> str:
        return meta.path.relative_to(library).as_posix()

    def get_meta(photo_id: str) -> PhotoMeta:
        meta = index.get(photo_id)  # jamais converti en chemin
        if meta is None:
            raise HTTPException(404, "Photo inconnue")
        return meta

    def annotation_of(meta: PhotoMeta) -> Annotation:
        return load_annotations(library, [meta.path])[meta.path]

    def analysis_of(meta: PhotoMeta, annotation: Annotation) -> Analysis | None:
        # Repli sur la dernière analyse connue : une légende modifiée n'efface pas l'analyse affichée.
        exact = read_cached(cache_path(state / "cache", meta, annotation))
        return exact or latest_cached(state / "cache", meta)

    def crop_of(meta, img, format, fx, fy, nofocus=False):
        annotation = annotation_of(meta)
        analysis = analysis_of(meta, annotation)
        fmt = format or choose_format(img.width, img.height, annotation, analysis)
        if fmt not in ("portrait", "square", "landscape", "story"):
            raise HTTPException(422, f"format invalide : {fmt}")
        if nofocus:  # point retiré dans l'interface, pas encore enregistré
            focus = None
        elif fx is not None and fy is not None:
            focus = (fx, fy)
        else:
            focus = annotation.focus
        box = compute_crop(img.width, img.height, fmt, focus, analysis.subject_box if analysis else None)
        return fmt, box

    def auto_retouch_of(img, fmt, box) -> dict:
        cropped, _ = apply_crop(img, fmt, box)
        return dataclasses.asdict(retouch.auto_params(cropped))

    rescan()

    @app.get("/api/photos")
    def list_photos():
        metas = list(index.items())
        annotations = load_annotations(library, [m.path for _, m in metas])
        history = History(state / "history.json")
        rows = []
        for pid, m in metas:
            a = annotations[m.path]
            rows.append({
                "id": pid,
                "relpath": relpath(m),
                "taken_at": m.taken_at.isoformat() if m.taken_at else None,
                "width": m.width,
                "height": m.height,
                "post": a.post,
                "annotated": bool(annotation_to_dict(a)),
                "posted": history.is_posted(m.sha256),
            })
        rows.sort(key=lambda r: (r["taken_at"] is None, r["taken_at"] or "", r["relpath"]))
        return rows

    @app.get("/api/photos/{photo_id}")
    def photo_detail(photo_id: str):
        meta = get_meta(photo_id)
        annotation = annotation_of(meta)
        analysis = analysis_of(meta, annotation)
        img = open_image(meta.path)
        fmt, box = crop_of(meta, img, None, None, None)
        return {
            "id": photo_id,
            "relpath": relpath(meta),
            "meta": {
                "taken_at": meta.taken_at.isoformat() if meta.taken_at else None,
                "gps": list(meta.gps) if meta.gps else None,
                "camera": meta.camera,
                "lens": meta.lens,
                "focal_mm": meta.focal_mm,
                "iso": meta.iso,
                "rating": meta.rating,
                "keywords": meta.keywords,
            },
            "annotation": annotation_to_dict(annotation),
            "analysis": analysis.model_dump() if analysis else None,
            # Même base que l'aperçu et l'export : l'exposition auto du cadre, pas de l'image entière.
            "auto_retouch": auto_retouch_of(img, fmt, box),
        }

    @app.get("/api/photos/{photo_id}/thumb")
    def thumb(photo_id: str):
        meta = get_meta(photo_id)
        cached = state / "thumbs" / f"{photo_id}.jpg"
        if cached.is_file():
            return FileResponse(cached, media_type="image/jpeg")
        resp = _jpeg(_fit(open_image(meta.path), THUMB_SIDE))
        write_atomic(cached, resp.body)
        return resp

    @app.get("/api/photos/{photo_id}/full")
    def full(photo_id: str):
        meta = get_meta(photo_id)
        return _jpeg(_fit(open_image(meta.path), FULL_SIDE))

    @app.get("/api/photos/{photo_id}/crop")
    def crop(
        photo_id: str,
        format: str | None = None,
        fx: float | None = None,
        fy: float | None = None,
        nofocus: bool = False,
    ):
        meta = get_meta(photo_id)
        img = open_image(meta.path)
        fmt, box = crop_of(meta, img, format, fx, fy, nofocus)
        return {"format": fmt, "box": list(box), "width": img.width, "height": img.height,
                "auto_retouch": auto_retouch_of(img, fmt, box)}

    @app.get("/api/photos/{photo_id}/preview")
    def preview(
        photo_id: str,
        format: str | None = None,
        fx: float | None = None,
        fy: float | None = None,
        exposure: float | None = None,
        contrast: float | None = None,
        saturation: float | None = None,
        warmth: float | None = None,
        sharpen: float | None = None,
        auto_level: bool | None = None,
        nofocus: bool = False,
    ):
        meta = get_meta(photo_id)
        img = open_image(meta.path)
        fmt, box = crop_of(meta, img, format, fx, fy, nofocus)
        cropped, _ = apply_crop(img, fmt, box)
        given = dict(exposure=exposure, contrast=contrast, saturation=saturation,
                     warmth=warmth, sharpen=sharpen, auto_level=auto_level)
        overrides = {k: v for k, v in given.items() if v is not None}
        params = retouch.merge(retouch.auto_params(cropped), overrides)
        return _jpeg(retouch.apply(cropped, params), quality=88)

    @app.put("/api/photos/{photo_id}/annotation")
    def put_annotation(photo_id: str, body: Any = Body(default=None)):
        meta = get_meta(photo_id)
        annotation, errors = annotation_from_dict(body)
        if errors:
            return JSONResponse({"errors": errors}, status_code=422)
        save_annotation(meta.path, annotation)
        return annotation_to_dict(annotation)

    @app.post("/api/run")
    def run(req: RunRequest):
        client = None if req.no_ai else client_factory()
        posts = run_pipeline(library, out, req.count, client, dry_run=False)
        rescan()
        return {"posts": [str(p) for p in posts]}

    @app.post("/api/rescan")
    def rescan_endpoint():
        return {"count": rescan()}

    @app.get("/")
    def root():
        return FileResponse(STATIC_DIR / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app
