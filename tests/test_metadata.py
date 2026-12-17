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


def _swapped_primaries_profile() -> bytes:
    """Profil RVB non sRGB : primaires rouge et bleue échangées (sRGB modifié)."""
    import struct

    from PIL import ImageCms

    b = bytearray(ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes())
    entries = {bytes(b[132 + 12 * i:136 + 12 * i]): 132 + 12 * i
               for i in range(struct.unpack(">I", b[128:132])[0])}
    r, bl = entries[b"rXYZ"], entries[b"bXYZ"]
    b[r + 4:r + 12], b[bl + 4:bl + 12] = b[bl + 4:bl + 12], b[r + 4:r + 12]
    return bytes(b)


def test_open_image_converts_embedded_profile_to_srgb(tmp_path):
    from PIL import Image

    p = tmp_path / "p3.jpg"
    Image.new("RGB", (8, 8), (255, 0, 0)).save(p, quality=95, icc_profile=_swapped_primaries_profile())
    img = open_image(p)
    r, g, b = img.getpixel((4, 4))
    assert b > 200 and r < 50  # « rouge » du profil = bleu en sRGB
    assert img.mode == "RGB" and "icc_profile" not in img.info


def test_open_image_ignores_broken_profile(tmp_path):
    from PIL import Image

    p = tmp_path / "bad.jpg"
    Image.new("RGB", (8, 8), (255, 0, 0)).save(p, quality=95, icc_profile=b"pas un profil icc")
    r, g, b = open_image(p).getpixel((4, 4))
    assert r > 200 and b < 50


def test_export_of_profiled_photo_has_no_icc(tmp_path, make_candidate):
    from PIL import Image

    from instapick.export import export_post
    from instapick.models import Caption, RetouchParams

    p = tmp_path / "p3.jpg"
    Image.new("RGB", (8, 8), (255, 0, 0)).save(p, icc_profile=_swapped_primaries_profile())
    d = export_post(open_image(p), Caption(text=""), make_candidate(path=p), "square", (0, 0, 8, 8),
                    RetouchParams(), [], tmp_path / "out")
    assert "icc_profile" not in Image.open(d / "image.jpg").info
