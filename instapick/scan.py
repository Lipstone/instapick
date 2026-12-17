"""Découverte des fichiers images d'une banque de photos."""
from __future__ import annotations

import os
from pathlib import Path

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".heic", ".heif"}


def scan_library(root: Path) -> list[Path]:
    """Liste triée des images sous `root`, dossiers cachés exclus.

    Les autres extensions (.mov, .aae, ...) sont ignorées sans avertissement.
    """
    root = Path(root)
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for name in filenames:
            if Path(name).suffix.lower() in IMAGE_EXTENSIONS:
                found.append(Path(dirpath) / name)
    return sorted(found)
