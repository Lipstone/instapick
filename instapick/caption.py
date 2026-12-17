"""Légende Instagram par IA (Claude ou IA locale), avec repli sans IA."""
from __future__ import annotations

import json
import logging

import anthropic

from .analyze import call_structured
from .annotations import annotation_to_dict
from .local_ai import OllamaClient
from .models import Candidate, Caption

log = logging.getLogger(__name__)

MAX_HASHTAGS = 30
MAX_LENGTH = 2200

PROMPT = (
    "Écris la légende Instagram de cette photo, en français, sur un ton naturel, "
    "en 1 à 3 phrases, puis propose des hashtags (sans '#', sans espaces). "
    "N'invente aucun lieu absent des données ci-dessous."
)


def clean_hashtags(tags: list[str]) -> list[str]:
    seen: dict[str, None] = {}
    for tag in tags:
        tag = "".join(tag.lstrip("#").split())
        if tag:
            seen.setdefault(tag)
    return list(seen)


def _fallback(c: Candidate) -> Caption:
    return Caption(
        text=c.annotation.caption or c.analysis.description or "",
        hashtags=clean_hashtags(c.annotation.tags + c.meta.keywords),
    )


def _context(c: Candidate) -> str:
    lines = [PROMPT, "", "Données :"]
    if c.meta.taken_at:
        lines.append(f"- date : {c.meta.taken_at.date().isoformat()}")
    if c.meta.gps:
        lines.append(f"- GPS : {c.meta.gps[0]:.5f}, {c.meta.gps[1]:.5f}")
    if c.meta.keywords:
        lines.append(f"- mots-clés : {', '.join(c.meta.keywords)}")
    if c.analysis.description:
        lines.append(f"- description : {c.analysis.description}")
    ann = annotation_to_dict(c.annotation)
    if ann:
        lines += ["", "Annotation de l'utilisateur :", json.dumps(ann, ensure_ascii=False)]
    return "\n".join(lines)


def write_caption(client: anthropic.Anthropic | OllamaClient | None, c: Candidate) -> Caption:
    if client is None:
        return _fallback(c)
    cap = call_structured(client, Caption, "medium", [{"type": "text", "text": _context(c)}], c.meta.path.name)
    if cap is None:
        return _fallback(c)
    return Caption(text=cap.text, hashtags=clean_hashtags(cap.hashtags))


def render(c: Caption) -> str:
    """Texte puis hashtags ; au-delà de 2 200 caractères on coupe d'abord le texte,
    puis on retire des hashtags entiers en fin de liste : jamais de hashtag tronqué."""
    tags = [f"#{t}" for t in c.hashtags[:MAX_HASHTAGS]]
    while tags and len(" ".join(tags)) > MAX_LENGTH:
        tags.pop()
    block = " ".join(tags)
    text = c.text.strip()
    if block:
        room = MAX_LENGTH - len(block) - 2  # 2 = ligne vide entre texte et hashtags
        text = text[:room].rstrip() if room > 0 else ""
        return f"{text}\n\n{block}" if text else block
    return text[:MAX_LENGTH]
