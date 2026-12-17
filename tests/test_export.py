import json

from PIL import Image

from instapick.export import export_post
from instapick.metadata import open_image
from instapick.models import Caption, RetouchParams


def test_export_writes_three_files(tmp_path, make_candidate):
    d = export_post(Image.new("RGB", (1080, 1350)), Caption(text="hi", hashtags=["a"]), make_candidate(),
                    "portrait", (0, 0, 10, 10), RetouchParams(), [], tmp_path)
    assert sorted(p.name for p in d.iterdir()) == ["caption.txt", "image.jpg", "post.json"]
    post = json.loads((d / "post.json").read_text())
    assert post["format"] == "portrait"
    assert d.name == "2026-07-14_IMG_0001"
    assert post["source"] == "/photos/IMG_0001.jpg"


def test_export_strips_all_metadata(tmp_path, make_photo, make_candidate):
    src = make_photo("gps.jpg", exif={"GPS": (48.85, 2.29), "Model": "iPhone 16"})
    img = open_image(src)
    d = export_post(img, Caption(text="", hashtags=[]), make_candidate(path=src), "square", (0, 0, 1, 1), RetouchParams(), [], tmp_path)
    out = Image.open(d / "image.jpg")
    assert len(out.getexif()) == 0 and "exif" not in out.info and "xmp" not in out.info
    assert "icc_profile" not in out.info
    raw = (d / "image.jpg").read_bytes()
    assert b"Exif" not in raw and b"http://ns.adobe.com/xap" not in raw


def test_export_does_not_overwrite_existing_post(tmp_path, make_candidate):
    args = (Image.new("RGB", (10, 10)), Caption(text="", hashtags=[]), make_candidate(), "square", (0, 0, 1, 1), RetouchParams(), [], tmp_path)
    a, b = export_post(*args), export_post(*args)
    assert a != b and b.name.endswith("-2")
