"""Ligne de commande : `instapick run`, `mark-posted` et `annotate`."""
from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date
from pathlib import Path

import anthropic

from . import retouch
from .analyze import analyze_photo
from .annotations import load_annotations
from .caption import write_caption
from .crop import apply_crop, choose_format, compute_crop
from .export import export_post
from .history import History
from .metadata import open_image, read_metadata
from .models import Candidate
from .quality import assess, phash
from .scan import scan_library
from .select import select_photos

STATE_DIR = ".instapick"


def _export_one(c: Candidate, client, out: Path) -> tuple[Path, str, list[str]]:
    img = open_image(c.meta.path)
    fmt = choose_format(img.width, img.height, c.annotation, c.analysis)
    box = compute_crop(img.width, img.height, fmt, c.annotation.focus, c.analysis.subject_box)
    cropped, warnings = apply_crop(img, fmt, box)
    params = retouch.merge(retouch.auto_params(cropped), c.annotation.retouch)
    final = retouch.apply(cropped, params)
    cap = write_caption(client, c)
    if c.analysis.source == "fallback":
        warnings = [*warnings, "Analyse sans IA (mode dégradé)"]
    folder = export_post(final, cap, c, fmt, box, params, warnings, out)
    return folder, fmt, warnings


def run_pipeline(
    library: Path,
    out: Path,
    count: int,
    client: anthropic.Anthropic | None,
    dry_run: bool,
) -> list[Path]:
    library = Path(library)
    state = library / STATE_DIR
    state.mkdir(parents=True, exist_ok=True)

    photos = scan_library(library)
    metas = [m for m in (read_metadata(p) for p in photos) if m is not None]
    if not metas:
        print("Aucune photo exploitable trouvée dans la banque.")
        return []
    annotations = load_annotations(library, [m.path for m in metas])

    history = History(state / "history.json")
    # Les photos exclues ou déjà postées ne sont ni décodées ni analysées (appel payant).
    todo = [
        m for m in metas
        if annotations[m.path].post != "never" and not history.is_posted(m.sha256)
    ]

    # Toutes les analyses d'abord, puis les légendes des photos retenues.
    candidates: list[Candidate] = []
    for i, meta in enumerate(todo, 1):
        annotation = annotations[meta.path]
        print(f"Analyse {i}/{len(todo)} : {meta.path.name}")
        try:
            img = open_image(meta.path)
        except Exception as exc:  # fichier devenu illisible entre-temps
            print(f"Avertissement : {meta.path.name} ignorée ({exc})")
            continue
        analysis = analyze_photo(client, img, meta, annotation, state / "cache")
        candidates.append(Candidate(meta, annotation, assess(img), phash(img), analysis))

    selected = select_photos(candidates, count, history)
    if not selected:
        print("Aucune photo à poster : tout est déjà posté, exclu ou de trop faible qualité.")
        return []

    if dry_run:
        print("Classement (simulation, rien n'est écrit) :")
        for rank, c in enumerate(selected, 1):
            fmt = choose_format(c.meta.width, c.meta.height, c.annotation, c.analysis)
            print(f"{rank}. {c.meta.path.name} — format {fmt}, score {c.score:.2f}")
        return []

    created: list[Path] = []
    all_warnings: list[str] = []
    for c in selected:
        try:
            folder, fmt, warnings = _export_one(c, client, out)
        except Exception as exc:  # une photo en échec n'arrête pas les suivantes
            print(f"Avertissement : {c.meta.path.name} non exportée ({exc})")
            all_warnings.append(f"{c.meta.path.name} : export impossible ({exc})")
            continue
        created.append(folder)
        print(f"{c.meta.path.name} → {folder.name} (format {fmt}, score {c.score:.2f})")
        all_warnings += [f"{c.meta.path.name} : {w}" for w in warnings]

    if all_warnings:
        print("Avertissements :")
        for w in all_warnings:
            print(f"  - {w}")
    return created


def _make_client(no_ai: bool) -> anthropic.Anthropic | None:
    if no_ai:
        return None
    try:
        client = anthropic.Anthropic()
    except Exception:
        client = None
    # Sans clé, le SDK ne lève rien ici mais échoue à chaque requête : on le détecte sans appel réseau.
    if client is None or not (client.api_key or client.auth_token):
        print("Pas d'accès à l'API Claude : mode sans IA")
        return None
    return client


def _find_library(start_dir: Path) -> Path | None:
    start = Path(start_dir)
    for parent in [start, *start.parents]:
        if (parent / STATE_DIR).is_dir():
            return parent
    return None


def _cmd_run(args: argparse.Namespace) -> int:
    library = Path(args.library)
    if not library.is_dir():
        print(f"Banque introuvable : {library}", file=sys.stderr)
        return 1
    out = Path(args.out) if args.out else library.resolve().parent / "a-poster"
    run_pipeline(library, out, args.count, _make_client(args.no_ai), args.dry_run)
    return 0


def _cmd_annotate(args: argparse.Namespace) -> int:
    import webbrowser

    import uvicorn

    from .web.app import create_app

    library = Path(args.library)
    if not library.is_dir():
        print(f"Banque introuvable : {library}", file=sys.stderr)
        return 1
    out = Path(args.out) if args.out else library.resolve().parent / "a-poster"
    app = create_app(library, out, lambda: _make_client(False))
    if not args.no_browser:
        webbrowser.open(f"http://127.0.0.1:{args.port}/")
    uvicorn.run(app, host="127.0.0.1", port=args.port)
    return 0


def _cmd_mark_posted(args: argparse.Namespace) -> int:
    post_file = Path(args.dossier) / "post.json"
    try:
        post = json.loads(post_file.read_text(encoding="utf-8"))
        source, sha = post["source"], post["sha256"]
    except (OSError, ValueError, KeyError) as exc:
        print(f"post.json illisible dans {args.dossier} ({exc})", file=sys.stderr)
        return 1
    library = Path(args.library) if args.library else _find_library(Path(source).parent)
    if library is None:
        print(
            "Banque introuvable : aucun dossier .instapick au-dessus de la photo source. "
            "Indiquez-la avec --library.",
            file=sys.stderr,
        )
        return 1
    History(library / STATE_DIR / "history.json").mark_posted(sha, source, date.today())
    print(f"{Path(source).name} marquée comme postée.")
    return 0


def _positive_int(text: str) -> int:
    try:
        n = int(text)
    except ValueError:
        n = 0
    if n < 1:
        raise argparse.ArgumentTypeError(f"{text!r} : un entier strictement positif est attendu")
    return n


def main(argv: list[str] | None = None) -> int:
    # Console Windows (cp1252) redirigée : un caractère non représentable ne doit pas planter.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    logging.basicConfig(level=logging.WARNING, format="Avertissement : %(message)s")
    parser = argparse.ArgumentParser(prog="instapick")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="choisit, recadre, retouche et exporte des photos")
    run.add_argument("library", metavar="BANQUE")
    run.add_argument("--out", metavar="DOSSIER", help="défaut : BANQUE/../a-poster")
    run.add_argument("--count", type=_positive_int, default=3, metavar="N")
    run.add_argument("--no-ai", action="store_true", help="mode sans IA")
    run.add_argument("--dry-run", action="store_true", help="affiche le classement sans rien écrire")
    run.set_defaults(func=_cmd_run)

    annotate = sub.add_parser("annotate", help="ouvre l'interface web d'annotation")
    annotate.add_argument("library", metavar="BANQUE")
    annotate.add_argument("--port", type=int, default=8765)
    annotate.add_argument("--out", metavar="DOSSIER", help="défaut : BANQUE/../a-poster")
    annotate.add_argument("--no-browser", action="store_true", help="n'ouvre pas le navigateur")
    annotate.set_defaults(func=_cmd_annotate)

    mark = sub.add_parser("mark-posted", help="marque un post comme publié")
    mark.add_argument("dossier", metavar="DOSSIER_POST")
    mark.add_argument("--library", metavar="BANQUE")
    mark.set_defaults(func=_cmd_mark_posted)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
