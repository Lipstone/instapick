import json

import pytest

from PIL import Image

from instapick.cli import main, run_pipeline
from instapick.models import Analysis, Caption
from tests.conftest import FakeClient


def test_run_no_ai_end_to_end(tmp_path, make_photo):
    lib = tmp_path / "lib"
    for i in range(4):
        make_photo(f"lib/p{i}.jpg", size=(3000, 2000), color="noise")
    (lib / "p3.jpg.yaml").write_text("post: never\n")
    (lib / "p0.jpg.yaml").write_text("post: must\nformat: square\n")
    assert main(["run", str(lib), "--out", str(tmp_path / "out"), "--count", "2", "--no-ai"]) == 0
    posts = sorted((tmp_path / "out").iterdir())
    assert len(posts) == 2 and all(Image.open(p / "image.jpg").size[0] == 1080 for p in posts)
    meta = [json.loads((p / "post.json").read_text()) for p in posts]
    assert "p3.jpg" not in str(meta)
    assert any(m["format"] == "square" and m["source"].endswith("p0.jpg") for m in meta)


def test_mark_posted_excludes_photo_next_run(tmp_path, make_photo):
    lib = tmp_path / "lib"
    make_photo("lib/a.jpg", color="noise")
    main(["run", str(lib), "--out", str(tmp_path / "o1"), "--count", "1", "--no-ai"])
    post = next((tmp_path / "o1").iterdir())
    assert main(["mark-posted", str(post)]) == 0
    main(["run", str(lib), "--out", str(tmp_path / "o2"), "--count", "1", "--no-ai"])
    assert not (tmp_path / "o2").exists() or not any((tmp_path / "o2").iterdir())


def test_mark_posted_without_state_dir_fails(tmp_path, capsys):
    post = tmp_path / "post"
    post.mkdir()
    (post / "post.json").write_text(
        json.dumps({"source": str(tmp_path / "x" / "a.jpg"), "sha256": "ab"}), encoding="utf-8"
    )
    assert main(["mark-posted", str(post)]) == 1
    assert capsys.readouterr().err


def test_dry_run_writes_nothing(tmp_path, make_photo, capsys):
    make_photo("lib/a.jpg", color="noise")
    main(["run", str(tmp_path / "lib"), "--out", str(tmp_path / "out"), "--dry-run", "--no-ai"])
    assert not (tmp_path / "out").exists() and "a.jpg" in capsys.readouterr().out


def test_empty_library_exits_cleanly(tmp_path, capsys):
    (tmp_path / "lib").mkdir()
    assert main(["run", str(tmp_path / "lib"), "--no-ai"]) == 0
    assert "Aucune photo" in capsys.readouterr().out


def test_run_with_fake_client_uses_subject_box(tmp_path, make_photo):
    make_photo("lib/a.jpg", size=(4000, 3000), color="noise")
    client = FakeClient([
        Analysis(subject_box=(0.8, 0.2, 0.95, 0.8), aesthetic=8, instagram_fit=8,
                 suggested_format="square", description="", issues=[]),
        Caption(text="ok", hashtags=[]),
    ])
    run_pipeline(tmp_path / "lib", tmp_path / "out", 1, client, dry_run=False)
    post = json.loads(next((tmp_path / "out").iterdir()).joinpath("post.json").read_text())
    assert post["crop_box"][2] == 4000  # fenêtre poussée à droite pour garder le sujet


def test_make_client_without_credentials_is_none(monkeypatch, capsys):
    from instapick.cli import _make_client

    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    assert _make_client("claude") is None
    assert "Pas d'accès à l'API Claude : mode sans IA" in capsys.readouterr().out


def test_make_client_with_key(monkeypatch):
    from instapick.cli import _make_client

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    assert _make_client("claude") is not None


def test_export_failure_skips_photo_and_continues(tmp_path, make_photo, monkeypatch, capsys):
    import instapick.cli as cli

    for i in range(2):
        make_photo(f"lib/p{i}.jpg", size=(3000, 2000), color="noise")
    real = cli.export_post
    calls = []

    def flaky(*args, **kw):
        calls.append(1)
        if len(calls) == 1:
            raise OSError("disque plein")
        return real(*args, **kw)

    monkeypatch.setattr(cli, "export_post", flaky)
    created = run_pipeline(tmp_path / "lib", tmp_path / "out", 2, None, dry_run=False)
    out = capsys.readouterr().out
    assert len(created) == 1 and len(calls) == 2
    assert "disque plein" in out and "Avertissements" in out


def test_run_skips_never_and_posted_photos_before_analysis(tmp_path, make_photo, monkeypatch, capsys):
    from datetime import date

    import instapick.cli as cli
    from instapick.history import History
    from instapick.metadata import read_metadata

    lib = tmp_path / "lib"
    make_photo("lib/a.jpg", size=(1200, 900), color="noise")
    make_photo("lib/never.jpg", size=(1200, 900), color="noise")
    posted = make_photo("lib/posted.jpg", size=(1200, 900), color="noise")
    (lib / "never.jpg.yaml").write_text("post: never\n")
    History(lib / ".instapick/history.json").mark_posted(read_metadata(posted).sha256, str(posted), date(2026, 1, 1))
    opened = []
    real_open = cli.open_image
    monkeypatch.setattr(cli, "open_image", lambda p: (opened.append(p.name), real_open(p))[1])
    client = FakeClient([Analysis(aesthetic=7, instagram_fit=7), Caption(text="ok", hashtags=[])])
    run_pipeline(lib, tmp_path / "out", 3, client, dry_run=False)
    out = capsys.readouterr().out
    assert sum(1 for c in client.calls if c["output_format"] is Analysis) == 1
    assert "never.jpg" not in opened and "posted.jpg" not in opened
    assert "Analyse 1/1 : a.jpg" in out


def test_output_survives_cp1252_stdout(tmp_path, make_photo, monkeypatch):
    import io
    import sys

    make_photo("lib/a.jpg", color="noise")
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="cp1252", errors="strict"))
    assert main(["run", str(tmp_path / "lib"), "--out", str(tmp_path / "out"), "--no-ai"]) == 0
    sys.stdout.flush()
    assert b"a.jpg ? " in raw.getvalue()


@pytest.mark.parametrize("bad", ["0", "-2", "trois"])
def test_count_must_be_positive(tmp_path, capsys, bad):
    (tmp_path / "lib").mkdir()
    with pytest.raises(SystemExit) as exc:
        main(["run", str(tmp_path / "lib"), "--count", bad, "--no-ai"])
    assert exc.value.code == 2
    assert "entier strictement positif" in capsys.readouterr().err
