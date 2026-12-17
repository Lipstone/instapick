"""Historique des photos déjà postées (JSON)."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path


class History:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._posted: dict[str, dict[str, str]] = {}
        if self.path.exists():
            self._posted = json.loads(self.path.read_text(encoding="utf-8"))

    def is_posted(self, sha256: str) -> bool:
        return sha256 in self._posted

    def mark_posted(self, sha256: str, source: str, when: date) -> None:
        self._posted[sha256] = {"source": source, "date": when.isoformat()}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(self._posted, ensure_ascii=False, indent=2), encoding="utf-8"
        )
