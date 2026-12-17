import io

from PIL import Image

from instapick.cli import main


def ids(api):
    return {p["relpath"]: p["id"] for p in api.get("/api/photos").json()}


def test_list_photos(api):
    assert set(ids(api)) == {"a.jpg", "sub/b.jpg"}


def test_put_annotation_writes_sidecar_and_updates_list(api, tmp_path):
    i = ids(api)["a.jpg"]
    r = api.put(f"/api/photos/{i}/annotation", json={"post": "must", "format": "square", "focus": [0.8, 0.5]})
    assert r.status_code == 200 and (tmp_path / "lib/a.jpg.yaml").exists()
    row = next(p for p in api.get("/api/photos").json() if p["id"] == i)
    assert row["annotated"] and row["post"] == "must"
    assert api.get(f"/api/photos/{i}").json()["annotation"]["focus"] == [0.8, 0.5]


def test_invalid_annotation_is_422_and_writes_nothing(api, tmp_path):
    r = api.put(f"/api/photos/{ids(api)['a.jpg']}/annotation", json={"format": "panorama"})
    assert r.status_code == 422 and "panorama" in str(r.json()) and not (tmp_path / "lib/a.jpg.yaml").exists()


def test_unknown_or_traversal_id_is_404(api):
    for bad in ("0000000000000000", "..%2F..%2Fetc%2Fpasswd", "../a.jpg"):
        assert api.get(f"/api/photos/{bad}/full").status_code == 404
        assert api.put(f"/api/photos/{bad}/annotation", json={}).status_code == 404


def test_crop_follows_focus_and_preview_has_target_size(api):
    i = ids(api)["a.jpg"]
    assert api.get(f"/api/photos/{i}/crop", params={"format": "square", "fx": 1.0, "fy": 0.5}).json()["box"] == [1000, 0, 4000, 3000]
    img = Image.open(io.BytesIO(api.get(f"/api/photos/{i}/preview", params={"format": "portrait"}).content))
    assert img.size == (1080, 1350)


def test_thumb_is_small(api):
    img = Image.open(io.BytesIO(api.get(f"/api/photos/{ids(api)['sub/b.jpg']}/thumb").content))
    assert max(img.size) <= 400


def test_run_endpoint_exports_posts(api, tmp_path):
    assert len(api.post("/api/run", json={"count": 1, "no_ai": True}).json()["posts"]) == 1
    assert any((tmp_path / "out").iterdir())


def test_annotate_command_binds_localhost(monkeypatch, tmp_path):
    seen = {}
    monkeypatch.setattr("uvicorn.run", lambda app, host, port: seen.update(host=host, port=port))
    (tmp_path / "lib").mkdir()
    assert main(["annotate", str(tmp_path / "lib"), "--no-browser"]) == 0
    assert seen == {"host": "127.0.0.1", "port": 8765}


def test_run_endpoint_survives_sdk_type_error(tmp_path, make_photo):
    from fastapi.testclient import TestClient

    from instapick.web.app import create_app
    from tests.conftest import FakeClient

    make_photo("lib/a.jpg", size=(1200, 900), color="noise")
    errors = [TypeError("Could not resolve authentication method") for _ in range(5)]
    app = TestClient(create_app(tmp_path / "lib", tmp_path / "out", lambda: FakeClient(errors)))
    r = app.post("/api/run", json={"count": 1, "no_ai": False})
    assert r.status_code == 200 and len(r.json()["posts"]) == 1


def test_damaged_history_does_not_break_list(api, tmp_path):
    (tmp_path / "lib/.instapick").mkdir(parents=True, exist_ok=True)
    (tmp_path / "lib/.instapick/history.json").write_text("{cassé", encoding="utf-8")
    r = api.get("/api/photos")
    assert r.status_code == 200 and len(r.json()) == 2


def test_detail_shows_previous_analysis_after_caption_edit(api, tmp_path):
    from instapick.analyze import cache_path
    from instapick.metadata import read_metadata
    from instapick.models import Analysis, Annotation

    meta = read_metadata(tmp_path / "lib/a.jpg")
    path = cache_path(tmp_path / "lib/.instapick/cache", meta, Annotation())
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(Analysis(description="phare", subject_box=(0.8, 0.1, 0.95, 0.9)).model_dump_json())
    i = ids(api)["a.jpg"]
    api.put(f"/api/photos/{i}/annotation", json={"post": "must", "format": "square"})
    assert api.get(f"/api/photos/{i}").json()["analysis"]["description"] == "phare"
    api.put(f"/api/photos/{i}/annotation", json={"caption": "nouvelle légende"})
    assert api.get(f"/api/photos/{i}").json()["analysis"]["description"] == "phare"
    box = api.get(f"/api/photos/{i}/crop", params={"format": "square"}).json()["box"]
    assert box[2] == 4000  # cadre poussé vers le sujet de l'analyse de repli


def test_thumb_cache_is_written_atomically(api, tmp_path, monkeypatch):
    import os

    calls = []
    real = os.replace
    monkeypatch.setattr(os, "replace", lambda a, b: (calls.append(str(b)), real(a, b)))
    i = ids(api)["a.jpg"]
    assert api.get(f"/api/photos/{i}/thumb").status_code == 200
    cached = tmp_path / "lib/.instapick/thumbs" / f"{i}.jpg"
    assert calls == [str(cached)] and cached.is_file()
    assert [p.name for p in cached.parent.iterdir()] == [cached.name]


def _half_dark(tmp_path):
    import numpy as np

    arr = np.full((900, 2400, 3), 230, dtype=np.uint8)
    arr[:, :1200] = 20  # moitié gauche sombre, moitié droite claire
    (tmp_path / "lib").mkdir(exist_ok=True)
    Image.fromarray(arr, "RGB").save(tmp_path / "lib/h.jpg", quality=95)


def test_crop_returns_auto_retouch_of_the_crop(tmp_path):
    import dataclasses

    from fastapi.testclient import TestClient

    from instapick import retouch
    from instapick.crop import apply_crop
    from instapick.metadata import open_image
    from instapick.web.app import create_app

    _half_dark(tmp_path)
    app = TestClient(create_app(tmp_path / "lib", tmp_path / "out", lambda: None))
    i = app.get("/api/photos").json()[0]["id"]
    img = open_image(tmp_path / "lib/h.jpg")
    results = {}
    for fx in (0.0, 1.0):
        data = app.get(f"/api/photos/{i}/crop", params={"format": "square", "fx": fx, "fy": 0.5}).json()
        cropped, _ = apply_crop(img, "square", tuple(data["box"]))
        assert data["auto_retouch"] == dataclasses.asdict(retouch.auto_params(cropped))
        results[fx] = data["auto_retouch"]["exposure"]
    assert results[0.0] > results[1.0]  # cadre sombre : exposition auto plus forte

    default = app.get(f"/api/photos/{i}/crop").json()
    assert app.get(f"/api/photos/{i}").json()["auto_retouch"] == default["auto_retouch"]


def test_crop_can_ignore_saved_focus(api):
    i = ids(api)["a.jpg"]
    api.put(f"/api/photos/{i}/annotation", json={"focus": [1.0, 0.5]})
    assert api.get(f"/api/photos/{i}/crop", params={"format": "square"}).json()["box"] == [1000, 0, 4000, 3000]
    r = api.get(f"/api/photos/{i}/crop", params={"format": "square", "nofocus": "true"})
    assert r.json()["box"] == [500, 0, 3500, 3000]
    assert api.get(f"/api/photos/{i}/preview", params={"format": "square", "nofocus": "true"}).status_code == 200
