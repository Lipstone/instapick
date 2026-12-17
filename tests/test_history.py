from datetime import date

from instapick.history import History


def test_history_persists_between_instances(tmp_path):
    History(tmp_path / "h.json").mark_posted("abc", "a.jpg", date(2026, 12, 17))
    assert History(tmp_path / "h.json").is_posted("abc")
    assert not History(tmp_path / "h.json").is_posted("zzz")


import pytest


@pytest.mark.parametrize("content", [b"{pas du json", b"\xff\xfe\x00garbage", b"[1, 2]"])
def test_damaged_history_is_backed_up_and_reset(tmp_path, caplog, content):
    path = tmp_path / "h.json"
    path.write_bytes(content)
    h = History(path)
    assert not h.is_posted("abc")
    assert (tmp_path / "h.json.bak").read_bytes() == content
    assert "history.json" in caplog.text or "h.json" in caplog.text
    h.mark_posted("abc", "a.jpg", date(2026, 12, 17))
    assert History(path).is_posted("abc")


def test_history_write_is_atomic(tmp_path, monkeypatch):
    import os

    path = tmp_path / "h.json"
    History(path).mark_posted("abc", "a.jpg", date(2026, 12, 17))
    calls = []
    real = os.replace
    monkeypatch.setattr(os, "replace", lambda a, b: (calls.append((a, b)), real(a, b)))
    History(path).mark_posted("def", "b.jpg", date(2026, 12, 17))
    assert calls and str(calls[0][1]) == str(path)
    assert History(path).is_posted("abc") and History(path).is_posted("def")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["h.json"]
