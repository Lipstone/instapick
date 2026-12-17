from datetime import datetime

import pytest

from instapick.metadata import open_image, read_metadata
from instapick.scan import scan_library
from tests.conftest import XMP_SAMPLE


def test_read_metadata_extracts_exif_and_gps(make_photo):
    p = make_photo("a.jpg", exif={"DateTimeOriginal": "2026:07:14 18:30:00", "Model": "iPhone 16",
                                   "GPS": (48.8584, 2.2945), "ISOSpeedRatings": 100, "FocalLength": 26.0})
    m = read_metadata(p)
    assert m.taken_at == datetime(2026, 7, 14, 18, 30)
    assert m.gps == pytest.approx((48.8584, 2.2945), abs=1e-4)
    assert (m.camera, m.iso, m.focal_mm) == ("iPhone 16", 100, 26.0)


def test_read_metadata_swaps_dimensions_for_rotated_photo(make_photo):
    m = read_metadata(make_photo("v.jpg", size=(1200, 900), orientation=6))
    assert (m.width, m.height) == (900, 1200)


def test_open_image_applies_exif_transpose(make_photo):
    assert open_image(make_photo("v.jpg", size=(1200, 900), orientation=6)).size == (900, 1200)


def test_read_metadata_reads_xmp_keywords_and_rating(make_photo):
    m = read_metadata(make_photo("x.jpg", xmp=XMP_SAMPLE))
    assert m.keywords == ["plage", "coucher"] and m.rating == 4


def test_scan_and_metadata_skip_unreadable_files(tmp_path, make_photo, caplog):
    make_photo("ok.jpg"); (tmp_path / "broken.jpg").write_bytes(b"not an image")
    (tmp_path / "empty.jpg").write_bytes(b"")
    metas = [read_metadata(p) for p in scan_library(tmp_path)]
    assert [m.path.name for m in metas if m] == ["ok.jpg"]
    assert "broken.jpg" in caplog.text and "empty.jpg" in caplog.text


def test_nan_rationals_are_dropped(make_photo):
    import json

    from PIL.TiffImagePlugin import IFDRational

    nan = IFDRational(0, 0)
    p = make_photo("n.jpg", exif={"FocalLength": nan, "ISOSpeedRatings": 100})
    m = read_metadata(p)
    assert m is not None and m.focal_mm is None and m.iso == 100
    json.dumps(m.focal_mm, allow_nan=False)


def test_nan_gps_is_dropped(make_photo, monkeypatch):
    from PIL import Image
    from PIL.TiffImagePlugin import IFDRational

    real = Image.Exif.get_ifd

    def fake(self, tag):
        if tag == 0x8825:
            z = IFDRational(0, 0)
            return {1: "N", 2: (z, z, z), 3: "E", 4: (z, z, z)}
        return real(self, tag)

    monkeypatch.setattr(Image.Exif, "get_ifd", fake)
    assert read_metadata(make_photo("g.jpg")).gps is None


def test_raising_ifd_does_not_abort(make_photo, monkeypatch, caplog):
    from PIL import Image

    def boom(self, tag):
        raise ValueError("IFD corrompu")

    p = make_photo("b.jpg", exif={"Model": "iPhone 16", "GPS": (48.85, 2.29), "FocalLength": 26.0})
    monkeypatch.setattr(Image.Exif, "get_ifd", boom)
    m = read_metadata(p)
    assert m is not None and m.camera == "iPhone 16" and m.gps is None and m.focal_mm is None


def test_bad_field_values_are_ignored(make_photo, monkeypatch):
    from PIL import Image

    real = Image.Exif.get_ifd

    def fake(self, tag):
        if tag == 0x8769:
            return {0x920A: "pas un nombre", 0x8827: "beaucoup", 0x9003: 12}
        return real(self, tag)

    monkeypatch.setattr(Image.Exif, "get_ifd", fake)
    m = read_metadata(make_photo("c.jpg"))
    assert m is not None and (m.focal_mm, m.iso) == (None, None)


def test_nan_focal_does_not_break_photo_detail(tmp_path, make_photo):
    from fastapi.testclient import TestClient
    from PIL.TiffImagePlugin import IFDRational

    from instapick.web.app import create_app

    make_photo("lib/n.jpg", exif={"FocalLength": IFDRational(0, 0)})
    api = TestClient(create_app(tmp_path / "lib", tmp_path / "out", lambda: None))
    pid = api.get("/api/photos").json()[0]["id"]
    assert api.get(f"/api/photos/{pid}").status_code == 200
