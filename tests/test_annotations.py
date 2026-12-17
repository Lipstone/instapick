import yaml

from instapick.annotations import (
    annotation_from_dict,
    annotation_to_dict,
    load_annotations,
    save_annotation,
)
from instapick.models import Annotation


def test_root_file_and_sidecar_merge_with_sidecar_winning(tmp_path, make_photo):
    p = make_photo("trip/a.jpg")
    (tmp_path / "annotations.yaml").write_text("trip/a.jpg: {post: must, format: square, location: Biarritz}\n")
    (tmp_path / "trip/a.jpg.yaml").write_text("format: portrait\nfocus: [0.3, 0.6]\nretouch: {warmth: 0.2}\n")
    a = load_annotations(tmp_path, [p])[p]
    assert (a.post, a.format, a.location, a.focus) == ("must", "portrait", "Biarritz", (0.3, 0.6))
    assert a.retouch == {"warmth": 0.2}


def test_missing_annotations_give_empty_annotation(tmp_path, make_photo):
    p = make_photo("a.jpg")
    assert load_annotations(tmp_path, [p])[p] == Annotation()


def test_invalid_values_are_rejected_with_warning(tmp_path, make_photo, caplog):
    p = make_photo("a.jpg")
    (tmp_path / "a.jpg.yaml").write_text("format: panorama\nfocus: [2, 0.5]\npost: must\n")
    a = load_annotations(tmp_path, [p])[p]
    assert a.format is None and a.focus is None and a.post == "must"
    assert "panorama" in caplog.text


def test_save_then_load_round_trips(tmp_path, make_photo):
    p = make_photo("a.jpg")
    a = Annotation(post="must", format="story", focus=(0.2, 0.8), retouch={"exposure": 0.3}, caption="Été", tags=["mer"], location="Anglet")
    assert save_annotation(p, a) == tmp_path / "a.jpg.yaml"
    assert load_annotations(tmp_path, [p])[p] == a
    save_annotation(p, Annotation())
    assert not (tmp_path / "a.jpg.yaml").exists()


def test_annotation_for_unknown_file_warns(tmp_path, make_photo, caplog):
    p = make_photo("a.jpg")
    (tmp_path / "annotations.yaml").write_text("ghost.jpg: {post: must}\n")
    load_annotations(tmp_path, [p])
    assert "ghost.jpg" in caplog.text


def test_from_dict_reports_french_errors_and_keeps_valid_fields():
    a, errors = annotation_from_dict(
        {"post": "maybe", "format": "square", "focus": [0.5], "retouch": {"warmth": 0.1, "bogus": 1, "auto_level": "oui"},
         "tags": "mer", "caption": 12, "inconnu": 1}
    )
    assert a == Annotation(format="square", retouch={"warmth": 0.1})
    joined = " ".join(errors)
    for word in ("maybe", "focus", "bogus", "auto_level", "tags", "caption", "inconnu"):
        assert word in joined


def test_from_dict_normalises_types():
    a, errors = annotation_from_dict({"focus": [1, 0], "retouch": {"exposure": 1, "auto_level": False}, "tags": ["a", "b"]})
    assert errors == []
    assert a.focus == (1.0, 0.0) and isinstance(a.focus[0], float)
    assert a.retouch == {"exposure": 1.0, "auto_level": False}
    assert isinstance(a.retouch["exposure"], float)


def test_to_dict_omits_empty_fields_and_writes_focus_as_list():
    assert annotation_to_dict(Annotation()) == {}
    d = annotation_to_dict(Annotation(post="never", focus=(0.1, 0.2)))
    assert d == {"post": "never", "focus": [0.1, 0.2]}
    assert yaml.safe_load(yaml.safe_dump(d)) == d


def test_sidecar_with_invalid_yaml_is_ignored_with_warning(tmp_path, make_photo, caplog):
    p = make_photo("a.jpg")
    (tmp_path / "a.jpg.yaml").write_text("post: [unclosed\n")
    assert load_annotations(tmp_path, [p])[p] == Annotation()
    assert "a.jpg.yaml" in caplog.text


def test_save_annotation_is_atomic(tmp_path, monkeypatch):
    import os

    photo = tmp_path / "a.jpg"
    calls = []
    real = os.replace
    monkeypatch.setattr(os, "replace", lambda a, b: (calls.append(str(b)), real(a, b)))
    side = save_annotation(photo, Annotation(post="must"))
    assert calls == [str(side)] and side.read_text(encoding="utf-8") == "post: must\n"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.jpg.yaml"]
