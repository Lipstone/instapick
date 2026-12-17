import pytest
from PIL import Image

from instapick.crop import FORMATS, apply_crop, choose_format, compute_crop
from instapick.metadata import open_image
from instapick.models import Analysis, Annotation


@pytest.mark.parametrize("fmt", ["portrait", "square", "landscape", "story"])
def test_crop_has_exact_ratio_and_stays_inside(fmt):
    l, t, r, b = compute_crop(4000, 3000, fmt, None, None)
    tw, th = FORMATS[fmt]
    assert 0 <= l < r <= 4000 and 0 <= t < b <= 3000
    assert abs((r - l) / (b - t) - tw / th) < 0.01


def test_crop_is_maximal_and_centered_by_default():
    assert compute_crop(4000, 3000, "square", None, None) == (500, 0, 3500, 3000)


def test_focus_point_moves_window_and_clamps_to_edge():
    assert compute_crop(4000, 3000, "square", (0.05, 0.5), None)[0] == 0
    assert compute_crop(4000, 3000, "square", (0.7, 0.5), None) == (1000, 0, 4000, 3000)


def test_subject_box_is_kept_whole_when_it_fits():
    l, t, r, b = compute_crop(4000, 3000, "square", None, (0.70, 0.2, 0.95, 0.8))
    assert l <= 2800 and r >= 3800


def test_annotation_focus_beats_subject_box():
    assert compute_crop(4000, 3000, "square", (0.0, 0.5), (0.7, 0.2, 0.95, 0.8))[0] == 0


def test_choose_format_priorities():
    assert choose_format(4000, 3000, Annotation(format="story"), None) == "story"
    assert choose_format(4000, 3000, Annotation(), Analysis(suggested_format="square")) == "square"
    assert choose_format(3000, 4000, Annotation(), None) == "portrait"
    assert choose_format(6000, 2000, Annotation(), None) == "landscape"


def test_apply_crop_resizes_to_target():
    img, warns = apply_crop(Image.new("RGB", (4000, 3000)), "portrait", compute_crop(4000, 3000, "portrait", None, None))
    assert img.size == (1080, 1350) and warns == []


def test_crop_never_upscales_small_images():
    img, warns = apply_crop(Image.new("RGB", (800, 600)), "square", (100, 0, 700, 600))
    assert img.size == (600, 600) and any("1080" in w for w in warns)


def test_crop_uses_exif_transposed_image(make_photo):
    p = make_photo("v.jpg", size=(1200, 900), orientation=6)
    img = open_image(p)
    out, _ = apply_crop(img, "portrait", compute_crop(*img.size, "portrait", None, None))
    assert img.size == (900, 1200) and out.size[1] > out.size[0]
