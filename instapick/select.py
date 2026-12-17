"""Score et sélection des photos à poster."""
from __future__ import annotations

from instapick.history import History
from instapick.models import Candidate
from instapick.quality import is_near_duplicate


def score(c: Candidate) -> float:
    return (
        0.5 * c.analysis.instagram_fit / 10
        + 0.3 * c.analysis.aesthetic / 10
        + 0.2 * c.quality.score
        + 0.05 * (c.meta.rating or 0)
    )


def select_photos(
    cands: list[Candidate], count: int, history: History, min_quality: float = 0.15
) -> list[Candidate]:
    eligible = []
    for c in cands:
        if c.annotation.post == "never" or history.is_posted(c.meta.sha256):
            continue
        if c.annotation.post != "must" and c.quality.score < min_quality:
            continue
        c.score = score(c)
        eligible.append(c)
    eligible.sort(key=lambda c: (c.annotation.post != "must", -c.score))

    picked: list[Candidate] = []
    for c in eligible:
        if len(picked) >= count:
            break
        if any(is_near_duplicate(c.phash, p.phash) for p in picked):
            continue
        picked.append(c)
    return picked
