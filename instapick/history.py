"""Historique des photos déjà postées (JSON)."""
from __future__ import annotations

import json
import logging
import os
from datetime import date
from pathlib import Path

from .fsutil import write_atomic

log = logging.getLogger(__name__)


class History:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._posted: dict[str, dict[str, str]] = {}
        if self.path.exists():
            self._posted = self._load()

    def _load(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
            problem = "un dictionnaire JSON est attendu"
        except (ValueError, OSError) as exc:
            problem = str(exc)
        backup = self.path.with_name(self.path.name + ".bak")
        try:
            os.replace(self.path, backup)
            saved = f"copie de sauvegarde : {backup.name}"
        except OSError:
            saved = "copie de sauvegarde impossible"
        log.warning(
            "Historique illisible (%s : %s), %s ; on repart d'un historique vide",
            self.path.name, problem, saved,
        )
        return {}

    def is_posted(self, sha256: str) -> bool:
        return sha256 in self._posted

    def mark_posted(self, sha256: str, source: str, when: date) -> None:
        self._posted[sha256] = {"source": source, "date": when.isoformat()}
        write_atomic(self.path, json.dumps(self._posted, ensure_ascii=False, indent=2))
