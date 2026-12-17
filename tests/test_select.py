import hashlib
from datetime import date
from pathlib import Path

import pytest

from instapick.history import History
from instapick.models import Analysis, Annotation, Candidate, PhotoMeta
from instapick.quality import QualityReport
from instapick.select import score, select_photos

H1 = "ffff0000ffff0000"
H1_NEAR = "fffe0000ffff0001"  # 2 bits d'écart


def _unique_phash(name: str) -> str:
    return hashlib.sha256(name.encode()).hexdigest()[:16]


def cand(name, fit=5, aesthetic=5, qscore=0.5, post=None, phash=None, sha=None, rating=None):
    return Candidate(
        meta=PhotoMeta(path=Path(f"{name}.jpg"), sha256=sha or name, width=100, height=100, rating=rating),
        annotation=Annotation(post=post),
        quality=QualityReport(sharpness=1.0, exposure=0.5, clipped=0.0, score=qscore),
        phash=phash or _unique_phash(name),
        analysis=Analysis(instagram_fit=fit, aesthetic=aesthetic),
    )


@pytest.fixture
def history(tmp_path):
    return History(tmp_path / "history.json")


def names(picked):
    return [c.meta.path.stem for c in picked]


def test_never_and_already_posted_are_excluded(history):
    history.mark_posted("old", "old.jpg", date(2026, 1, 1))
    picked = select_photos([cand("never", post="never"), cand("old", sha="old"), cand("ok")], 3, history)
    assert names(picked) == ["ok"]


def test_must_comes_first_even_with_low_score(history):
    assert select_photos([cand("hi", fit=9), cand("must", fit=1, post="must")], 1, history)[0].meta.path.name == "must.jpg"


def test_must_bypasses_min_quality(history):
    assert select_photos([cand("m", post="must", qscore=0.0)], 1, history)


def test_low_quality_excluded(history):
    assert select_photos([cand("blur", qscore=0.05)], 1, history) == []


def test_near_duplicates_keep_only_best(history):
    a, b = cand("a", fit=6, phash=H1), cand("b", fit=8, phash=H1_NEAR)
    assert names(select_photos([a, b], 2, history)) == ["b"]


def test_returns_fewer_when_library_is_small(history):
    assert len(select_photos([cand("a")], 5, history)) == 1


def test_order_is_by_score_desc(history):
    picked = select_photos([cand("lo", fit=3), cand("hi", fit=9), cand("mid", fit=6)], 3, history)
    assert names(picked) == ["hi", "mid", "lo"]


def test_score_formula_and_assigned(history):
    c = cand("s", fit=8, aesthetic=6, qscore=0.5, rating=4)
    assert score(c) == pytest.approx(0.4 + 0.18 + 0.1 + 0.2)
    assert select_photos([c], 1, history)[0].score == pytest.approx(score(c))
