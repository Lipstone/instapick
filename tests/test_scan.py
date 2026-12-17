from instapick.scan import scan_library


def test_scan_finds_images_recursively_and_skips_hidden(tmp_path, make_photo):
    make_photo("a.jpg"); make_photo("sub/b.JPEG"); make_photo(".instapick/c.jpg")
    (tmp_path / "notes.txt").write_text("x")
    (tmp_path / "a.MOV").write_bytes(b"")
    (tmp_path / "a.AAE").write_text("x")
    assert [p.name for p in scan_library(tmp_path)] == ["a.jpg", "b.JPEG"]
