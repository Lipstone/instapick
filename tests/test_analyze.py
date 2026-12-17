import base64
import io

import anthropic
import httpx
import pytest
from PIL import Image

from instapick.analyze import analyze_photo, cache_path
from instapick.annotations import annotation_to_dict
from instapick.metadata import open_image, read_metadata
from instapick.models import Analysis, Annotation

from .conftest import XMP_RATING_4, FakeClient

SAMPLE_ANALYSIS = Analysis(aesthetic=7, instagram_fit=6, description="x")


def test_analysis_is_requested_with_image_metadata_and_annotation(tmp_path, make_photo):
    p = make_photo("a.jpg", size=(4000, 3000))
    meta = read_metadata(p)
    client = FakeClient([Analysis(subject_box=(0.1, 0.1, 0.5, 0.9), aesthetic=8, instagram_fit=7,
                                  suggested_format="portrait", description="phare", issues=[])])
    a = analyze_photo(client, open_image(p), meta, Annotation(caption="phare au couchant"), tmp_path / "cache")
    kw = client.calls[0]
    assert kw["model"] == "claude-opus-5-5" and kw["output_format"] is Analysis
    assert kw["betas"] == ["server-side-fallback-2026-07-01"] and kw["fallbacks"] == "default"
    assert kw["thinking"] == {"type": "adaptive"} and kw["output_config"] == {"effort": "low"}
    content = kw["messages"][0]["content"]
    assert content[0]["type"] == "image" and "phare au couchant" in content[1]["text"]
    assert max(Image.open(io.BytesIO(base64.b64decode(content[0]["source"]["data"]))).size) <= 1568
    assert a.aesthetic == 8 and a.source == "claude"


def test_second_call_uses_cache(tmp_path, make_photo):
    p = make_photo("a.jpg")
    meta = read_metadata(p)
    client = FakeClient([SAMPLE_ANALYSIS])
    analyze_photo(client, open_image(p), meta, Annotation(), tmp_path / "cache")
    analyze_photo(client, open_image(p), meta, Annotation(), tmp_path / "cache")
    assert len(client.calls) == 1


def test_changed_annotation_reruns_analysis(tmp_path, make_photo):
    p = make_photo("a.jpg")
    meta = read_metadata(p)
    client = FakeClient([SAMPLE_ANALYSIS, SAMPLE_ANALYSIS])
    analyze_photo(client, open_image(p), meta, Annotation(), tmp_path / "cache")
    analyze_photo(client, open_image(p), meta, Annotation(caption="autre"), tmp_path / "cache")
    assert len(client.calls) == 2
    assert cache_path(tmp_path / "cache", meta, Annotation()) != cache_path(
        tmp_path / "cache", meta, Annotation(caption="autre"))


def test_no_client_means_fallback(tmp_path, make_photo):
    meta = read_metadata(make_photo("a.jpg", xmp=XMP_RATING_4))
    a = analyze_photo(None, open_image(meta.path), meta, Annotation(), tmp_path / "cache")
    assert a.source == "fallback" and a.instagram_fit == 9


def test_analyze_falls_back_on_api_error_and_refusal(tmp_path, make_photo, caplog):
    p = make_photo("a.jpg")
    meta = read_metadata(p)
    errors = (anthropic.APIConnectionError(request=httpx.Request("POST", "https://x")), "refusal")
    for i, resp in enumerate(errors):
        a = analyze_photo(FakeClient([resp]), open_image(p), meta, Annotation(), tmp_path / f"c{i}")
        assert a.source == "fallback"
    assert "a.jpg" in caplog.text
    assert not any(tmp_path.rglob("*.json"))  # un repli n'est jamais mis en cache


def test_invalid_subject_box_is_dropped(tmp_path, make_photo):
    p = make_photo("a.jpg")
    meta = read_metadata(p)
    bad = Analysis(subject_box=(0.6, 0.1, 0.4, 0.9))
    a = analyze_photo(FakeClient([bad]), open_image(p), meta, Annotation(), tmp_path / "cache")
    assert a.subject_box is None and a.source == "claude"


def test_analyze_falls_back_on_any_sdk_failure(tmp_path, make_photo):
    # Sans clé, le SDK lève TypeError au moment de la requête.
    p = make_photo("a.jpg")
    meta = read_metadata(p)
    for i, exc in enumerate((TypeError("Could not resolve authentication method"), anthropic.AnthropicError("x"))):
        a = analyze_photo(FakeClient([exc]), open_image(p), meta, Annotation(), tmp_path / f"c{i}")
        assert a.source == "fallback"


def test_non_utf8_cache_is_ignored(tmp_path, make_photo, caplog):
    p = make_photo("a.jpg")
    meta = read_metadata(p)
    path = cache_path(tmp_path / "cache", meta, Annotation())
    path.parent.mkdir(parents=True)
    path.write_bytes(b"\xff\xfe\xfa pas de l'utf-8")
    client = FakeClient([SAMPLE_ANALYSIS])
    a = analyze_photo(client, open_image(p), meta, Annotation(), tmp_path / "cache")
    assert a.source == "claude" and len(client.calls) == 1 and "a.jpg" in caplog.text


def test_unwritable_cache_only_warns(tmp_path, make_photo, caplog):
    p = make_photo("a.jpg")
    meta = read_metadata(p)
    blocker = tmp_path / "cache"
    blocker.write_text("un fichier, pas un dossier")
    a = analyze_photo(FakeClient([SAMPLE_ANALYSIS]), open_image(p), meta, Annotation(), blocker)
    assert a.source == "claude" and "cache" in caplog.text.lower()


def test_non_content_annotation_edits_keep_cache(tmp_path, make_photo):
    p = make_photo("a.jpg")
    meta = read_metadata(p)
    client = FakeClient([SAMPLE_ANALYSIS])
    base = Annotation(caption="phare")
    analyze_photo(client, open_image(p), meta, base, tmp_path / "cache")
    edited = Annotation(caption="phare", post="must", format="square", focus=(0.2, 0.3),
                        retouch={"exposure": 0.5})
    a = analyze_photo(client, open_image(p), meta, edited, tmp_path / "cache")
    assert len(client.calls) == 1 and a.source == "claude"
    assert cache_path(tmp_path / "cache", meta, base) == cache_path(tmp_path / "cache", meta, edited)


def test_location_and_tags_change_cache_key(tmp_path, make_photo):
    meta = read_metadata(make_photo("a.jpg"))
    keys = {cache_path(tmp_path, meta, a) for a in
            (Annotation(), Annotation(location="Biarritz"), Annotation(tags=["surf"]))}
    assert len(keys) == 3


def test_latest_cached_returns_newest_analysis_of_photo(tmp_path, make_photo):
    import os

    from instapick.analyze import latest_cached

    meta = read_metadata(make_photo("a.jpg"))
    cache = tmp_path / "cache"
    assert latest_cached(cache, meta) is None
    old = cache_path(cache, meta, Annotation(caption="v1"))
    new = cache_path(cache, meta, Annotation(caption="v2"))
    cache.mkdir()
    old.write_text(Analysis(description="ancienne").model_dump_json())
    new.write_text(Analysis(description="récente").model_dump_json())
    os.utime(old, (1, 1))
    (cache / "zz-not-this-photo.json").write_text(Analysis(description="autre").model_dump_json())
    assert latest_cached(cache, meta).description == "récente"
