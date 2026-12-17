"""Annotations : `annotations.yaml` à la racine et fichiers voisins `photo.jpg.yaml`."""
from __future__ import annotations

import logging
from dataclasses import fields
from pathlib import Path

import yaml

from .fsutil import write_atomic
from .models import Annotation, RetouchParams

log = logging.getLogger(__name__)

POSTS = ("must", "never")
FORMATS = ("portrait", "square", "landscape", "story")
_RETOUCH_DEFAULTS = {f.name: f.default for f in fields(RetouchParams)}
_KNOWN_KEYS = {f.name for f in fields(Annotation)}


def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def annotation_from_dict(d: dict) -> tuple[Annotation, list[str]]:
    """Valide champ par champ ; les champs invalides sont ignorés et signalés."""
    a = Annotation()
    errors: list[str] = []
    if not isinstance(d, dict):
        return a, ["l'annotation doit être un dictionnaire"]

    for key in d:
        if key not in _KNOWN_KEYS:
            errors.append(f"champ inconnu ignoré : {key}")

    post = d.get("post")
    if post is not None:
        if post in POSTS:
            a.post = post
        else:
            errors.append(f"post invalide : {post!r} (attendu : must ou never)")

    fmt = d.get("format")
    if fmt is not None:
        if fmt in FORMATS:
            a.format = fmt
        else:
            errors.append(f"format invalide : {fmt!r} (attendu : {', '.join(FORMATS)})")

    focus = d.get("focus")
    if focus is not None:
        if (
            isinstance(focus, (list, tuple))
            and len(focus) == 2
            and all(_is_number(v) and 0 <= v <= 1 for v in focus)
        ):
            a.focus = (float(focus[0]), float(focus[1]))
        else:
            errors.append(f"focus invalide : {focus!r} (attendu : [x, y] entre 0 et 1)")

    retouch = d.get("retouch")
    if retouch is not None:
        if isinstance(retouch, dict):
            for k, v in retouch.items():
                if k not in _RETOUCH_DEFAULTS:
                    errors.append(f"réglage de retouche inconnu ignoré : {k}")
                elif isinstance(_RETOUCH_DEFAULTS[k], bool):
                    if isinstance(v, bool):
                        a.retouch[k] = v
                    else:
                        errors.append(f"retouche {k} invalide : {v!r} (attendu : true ou false)")
                elif _is_number(v):
                    a.retouch[k] = float(v)
                else:
                    errors.append(f"retouche {k} invalide : {v!r} (attendu : un nombre)")
        else:
            errors.append(f"retouche invalide : {retouch!r} (attendu : un dictionnaire)")

    caption = d.get("caption")
    if caption is not None:
        if isinstance(caption, str):
            a.caption = caption
        else:
            errors.append(f"caption invalide : {caption!r} (attendu : du texte)")

    tags = d.get("tags")
    if tags is not None:
        if isinstance(tags, list) and all(isinstance(t, str) for t in tags):
            a.tags = list(tags)
        else:
            errors.append(f"tags invalides : {tags!r} (attendu : une liste de textes)")

    location = d.get("location")
    if location is not None:
        if isinstance(location, str):
            a.location = location
        else:
            errors.append(f"location invalide : {location!r} (attendu : du texte)")

    return a, errors


def annotation_to_dict(a: Annotation) -> dict:
    """Dictionnaire sérialisable ; omet les champs `None` et les listes/dicts vides."""
    d: dict = {}
    if a.post is not None:
        d["post"] = a.post
    if a.format is not None:
        d["format"] = a.format
    if a.focus is not None:
        d["focus"] = [a.focus[0], a.focus[1]]
    if a.retouch:
        d["retouch"] = dict(a.retouch)
    if a.caption is not None:
        d["caption"] = a.caption
    if a.tags:
        d["tags"] = list(a.tags)
    if a.location is not None:
        d["location"] = a.location
    return d


def _read_yaml(path: Path):
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as e:
        log.warning("Annotations illisibles dans %s : %s", path, e)
        return None


def _parse(raw, label: str) -> Annotation:
    if raw is None:
        return Annotation()
    a, errors = annotation_from_dict(raw)
    for err in errors:
        log.warning("%s : %s", label, err)
    return a


def _merge(base: Annotation, over: Annotation) -> Annotation:
    """Les champs renseignés de `over` l'emportent ; la retouche est fusionnée clé par clé."""
    return Annotation(
        post=over.post if over.post is not None else base.post,
        format=over.format if over.format is not None else base.format,
        focus=over.focus if over.focus is not None else base.focus,
        retouch={**base.retouch, **over.retouch},
        caption=over.caption if over.caption is not None else base.caption,
        tags=over.tags or base.tags,
        location=over.location if over.location is not None else base.location,
    )


def _sidecar(photo: Path) -> Path:
    return photo.with_name(photo.name + ".yaml")


def load_annotations(root: Path, photos: list[Path]) -> dict[Path, Annotation]:
    root = Path(root)
    by_rel = {p.relative_to(root).as_posix(): p for p in photos}

    root_entries: dict[str, Annotation] = {}
    root_file = root / "annotations.yaml"
    if root_file.is_file():
        data = _read_yaml(root_file)
        if isinstance(data, dict):
            for key, raw in data.items():
                rel = str(key).replace("\\", "/")
                if rel not in by_rel:
                    log.warning("annotations.yaml : fichier inconnu ignoré : %s", rel)
                    continue
                root_entries[rel] = _parse(raw, f"annotations.yaml [{rel}]")
        elif data is not None:
            log.warning("annotations.yaml : un dictionnaire est attendu, fichier ignoré")

    result: dict[Path, Annotation] = {}
    for rel, photo in by_rel.items():
        a = root_entries.get(rel, Annotation())
        side = _sidecar(photo)
        if side.is_file():
            a = _merge(a, _parse(_read_yaml(side), side.name))
        result[photo] = a
    return result


def save_annotation(photo: Path, a: Annotation) -> Path:
    """Écrit `photo.<ext>.yaml` ; supprime le fichier voisin si l'annotation est vide."""
    side = _sidecar(Path(photo))
    d = annotation_to_dict(a)
    if not d:
        side.unlink(missing_ok=True)
        return side
    write_atomic(side, yaml.safe_dump(d, allow_unicode=True, sort_keys=False))
    return side
