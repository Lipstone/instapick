from PIL import Image, ImageFilter

from instapick.quality import assess, is_near_duplicate, phash


def test_sharp_image_scores_higher_than_blurred(noise_image):
    assert assess(noise_image).score > assess(noise_image.filter(ImageFilter.GaussianBlur(6))).score


def test_black_and_white_images_score_low_on_exposure():
    for c in ((0, 0, 0), (255, 255, 255)):
        r = assess(Image.new("RGB", (800, 600), c))
        assert r.clipped > 0.9 and r.score < 0.2


def test_resized_copy_is_near_duplicate_but_other_image_is_not(noise_image, other_image):
    h = phash(noise_image)
    assert is_near_duplicate(h, phash(noise_image.resize((400, 300))))
    assert not is_near_duplicate(h, phash(other_image))
