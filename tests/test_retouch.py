import numpy as np
import pytest
from PIL import Image

from instapick.models import RetouchParams
from instapick.retouch import apply, auto_params, merge


def test_dark_image_gets_positive_exposure_capped():
    assert auto_params(Image.new("RGB", (100, 100), (10, 10, 10))).exposure == pytest.approx(0.7)


def test_well_exposed_image_is_left_almost_unchanged():
    assert abs(auto_params(Image.new("RGB", (100, 100), (115, 115, 115))).exposure) < 0.05


def test_overrides_win_over_auto():
    p = merge(RetouchParams(exposure=0.5), {"exposure": -0.2, "auto_level": False})
    assert (p.exposure, p.auto_level, p.contrast) == (-0.2, False, 1.0)


def test_merge_clamps_out_of_range_and_ignores_non_finite():
    auto = RetouchParams(exposure=0.4, sharpen=0.5)
    p = merge(auto, {"exposure": 9, "contrast": -5, "saturation": 99,
                     "warmth": -7, "sharpen": float("nan")})
    assert (p.exposure, p.contrast, p.saturation, p.warmth) == (2.0, 0.0, 3.0, -1.0)
    assert p.sharpen == 0.5
    q = merge(auto, {"exposure": float("inf"), "sharpen": 50})
    assert (q.exposure, q.sharpen) == (0.4, 2.0)


def test_apply_brightens_and_warms(noise_image):
    dark = noise_image.point(lambda v: v // 3)
    out = apply(dark, RetouchParams(auto_level=False, exposure=0.7, warmth=1.0, sharpen=0))
    r, g, b = [np.asarray(out)[..., i].mean() for i in range(3)]
    assert np.asarray(out).mean() > np.asarray(dark).mean() and r > b


def test_neutral_params_are_identity(noise_image):
    neutral = RetouchParams(auto_level=False, exposure=0, contrast=1, saturation=1, warmth=0, sharpen=0)
    assert np.array_equal(np.asarray(apply(noise_image, neutral)), np.asarray(noise_image))
