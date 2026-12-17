"""Analyse esthétique par IA vision (Claude ou IA locale), avec cache disque et mode dégradé."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
from pathlib import Path

import anthropic
from PIL import Image
from pydantic import ValidationError

from .annotations import annotation_to_dict
from .fsutil import write_atomic
from .local_ai import OllamaClient
from .models import Analysis, Annotation, PhotoMeta

log = logging.getLogger(__name__)

MODEL = "claude-opus-5-5"
MAX_SIDE = 1568

PROMPT = (
    "Évalue cette photo pour une publication Instagram. Donne une note esthétique "
    "et une note d'adéquation à Instagram (de 0 à 10), le format conseillé "
    "(portrait, square ou landscape), une courte description, les défauts éventuels, "
    "et la boîte du sujet principal en coordonnées normalisées (x0, y0, x1, y1 entre 0 et 1, "
    "après redressement de l'image)."
)


def fallback_analysis(meta: PhotoMeta) -> Analysis:
    score = min(10.0, 5 + (meta.rating or 0))
    return Analysis(
        subject_box=None,
        aesthetic=score,
        instagram_fit=score,
        description=meta.title or "",
        source="fallback",
    )


# Seuls ces champs d'annotation éclairent l'analyse : les modifier relance Claude ;
# post, format, focus et retouche n'y changent rien (pas de nouvel appel payant).
_ANALYSIS_FIELDS = ("caption", "location", "tags")


def _analysis_annotation(annotation: Annotation) -> dict:
    d = annotation_to_dict(annotation)
    return {k: d[k] for k in _ANALYSIS_FIELDS if k in d}


def cache_path(cache_dir: Path, meta: PhotoMeta, annotation: Annotation, tag: str | None = None) -> Path:
    """`tag` distingue l'IA locale : son analyse n'est pas réutilisée quand Claude devient disponible."""
    blob = json.dumps(_analysis_annotation(annotation), sort_keys=True, ensure_ascii=False)
    digest = hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]
    suffix = f"-{tag}" if tag else ""
    return cache_dir / f"{meta.sha256}-{digest}{suffix}.json"


def read_cached(path: Path) -> Analysis | None:
    try:
        return Analysis.model_validate_json(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):  # ValidationError et UnicodeDecodeError sont des ValueError
        return None


def latest_cached(cache_dir: Path, meta: PhotoMeta) -> Analysis | None:
    """Analyse en cache la plus récente de la photo, quelle que soit l'annotation."""
    try:
        files = sorted(Path(cache_dir).glob(f"{meta.sha256}-*.json"),
                       key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return None
    for path in files:
        analysis = read_cached(path)
        if analysis is not None:
            return analysis
    return None


def _encode(img: Image.Image) -> str:
    img = img.convert("RGB")
    if max(img.size) > MAX_SIDE:
        img = img.copy()
        img.thumbnail((MAX_SIDE, MAX_SIDE))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _context(meta: PhotoMeta, annotation: Annotation) -> str:
    lines = [PROMPT, "", "Métadonnées :"]
    if meta.taken_at:
        lines.append(f"- date : {meta.taken_at.isoformat()}")
    if meta.gps:
        lines.append(f"- GPS : {meta.gps[0]:.5f}, {meta.gps[1]:.5f}")
    if meta.camera:
        lines.append(f"- appareil : {meta.camera}")
    if meta.focal_mm:
        lines.append(f"- focale : {meta.focal_mm} mm")
    if meta.keywords:
        lines.append(f"- mots-clés : {', '.join(meta.keywords)}")
    if meta.rating is not None:
        lines.append(f"- note : {meta.rating}/5")
    ann = _analysis_annotation(annotation)
    if ann:
        lines += ["", "Annotation de l'utilisateur :", json.dumps(ann, ensure_ascii=False)]
    return "\n".join(lines)


def _valid_box(box) -> bool:
    if box is None:
        return True
    x0, y0, x1, y1 = box
    return all(0 <= v <= 1 for v in box) and x0 < x1 and y0 < y1


def call_structured(client, output_format, effort: str, content: list, label: str):
    """Appel à sortie structurée (Claude, ou IA locale si `client` en offre un) ;
    renvoie None (avec avertissement) en cas d'échec ou de refus."""
    if isinstance(client, OllamaClient):
        return client.structured(output_format, content, label)
    try:
        response = client.beta.messages.parse(
            model=MODEL,
            max_tokens=16000,
            thinking={"type": "adaptive"},
            output_config={"effort": effort},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            messages=[{"role": "user", "content": content}],
            output_format=output_format,
        )
        if response.stop_reason == "refusal" or response.parsed_output is None:
            log.warning("Réponse refusée pour %s : mode dégradé", label)
            return None
        return response.parsed_output
    except (anthropic.AnthropicError, TypeError, ValidationError) as exc:
        # TypeError : le SDK la lève à la requête quand aucune clé n'est configurée.
        log.warning("Appel impossible pour %s (%s) : mode dégradé", label, exc)
        return None


def analyze_photo(
    client: anthropic.Anthropic | OllamaClient | None,
    img: Image.Image,
    meta: PhotoMeta,
    annotation: Annotation,
    cache_dir: Path,
) -> Analysis:
    if client is None:
        return fallback_analysis(meta)

    local = isinstance(client, OllamaClient)
    path = cache_path(cache_dir, meta, annotation, client.cache_tag if local else None)
    if path.exists():
        cached = read_cached(path)
        if cached is not None:
            return cached
        log.warning("Cache d'analyse illisible pour %s, nouvelle analyse", meta.path.name)

    content = [
        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": _encode(img)}},
        {"type": "text", "text": _context(meta, annotation)},
    ]
    analysis = call_structured(client, Analysis, "low", content, meta.path.name)
    if analysis is None:
        return fallback_analysis(meta)

    analysis = analysis.model_copy(update={"source": "locale" if local else "claude"})
    if not _valid_box(analysis.subject_box):
        analysis = analysis.model_copy(update={"subject_box": None})
    try:
        write_atomic(path, analysis.model_dump_json())
    except OSError as exc:
        log.warning("Impossible d'écrire le cache d'analyse pour %s (%s)", meta.path.name, exc)
    return analysis
