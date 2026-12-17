from datetime import date

from instapick.history import History


def test_history_persists_between_instances(tmp_path):
    History(tmp_path / "h.json").mark_posted("abc", "a.jpg", date(2026, 12, 17))
    assert History(tmp_path / "h.json").is_posted("abc")
    assert not History(tmp_path / "h.json").is_posted("zzz")
