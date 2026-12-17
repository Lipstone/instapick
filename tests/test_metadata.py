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
