"""Ligne de commande : `instapick run`, `mark-posted`, `annotate` et `installer-ia`."""
from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date
from pathlib import Path

import anthropic

from . import local_ai, retouch
from .analyze import analyze_photo
from .annotations import load_annotations
from .caption import write_caption
from .crop import apply_crop, choose_format, compute_crop
from .export import export_post
from .history import History
from .local_ai import OllamaClient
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
    client: anthropic.Anthropic | OllamaClient | None,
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


def _claude_client() -> anthropic.Anthropic | None:
    try:
        client = anthropic.Anthropic()
    except Exception:
        return None
    # Sans clé, le SDK ne lève rien ici mais échoue à chaque requête : on le détecte sans appel réseau.
    return client if (client.api_key or client.auth_token) else None


_NO_OLLAMA = (
    "IA locale Ollama introuvable : mode sans IA "
    "(pour une IA gratuite sur ce PC, lancez : instapick installer-ia)"
)


def _local_client(model: str) -> OllamaClient | None:
    status = local_ai.ollama_status(model)
    if status == "pret":
        return OllamaClient(model)
    if status == "sans-modele":
        print(f"Ollama est installé mais le modèle {model} manque : mode sans IA. "
              f"Pour l'installer, lancez : ollama pull {model}")
    elif status == "muet":
        print("Ollama ne répond pas : mode sans IA (redémarrez-le puis relancez)")
    else:
        print(_NO_OLLAMA)
    return None


def _make_client(ia: str = "auto", model: str | None = None) -> anthropic.Anthropic | OllamaClient | None:
    """Choisit l'IA : `auto` = Claude si une clé existe, sinon Ollama si le modèle est installé, sinon aucune."""
    if ia == "aucune":
        print("IA utilisée : aucune (mode sans IA)")
        return None
    if ia in ("auto", "claude"):
        client = _claude_client()
        if client is not None:
            print("IA utilisée : Claude")
            return client
        if ia == "claude":
            print("Pas d'accès à l'API Claude : mode sans IA")
            return None
    model = local_ai.model_name(model)
    client = _local_client(model)
    if client is not None:
        print(f"IA utilisée : IA locale Ollama ({model})")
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
    run_pipeline(library, out, args.count, _make_client(args.ia, args.model), args.dry_run)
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
    app = create_app(library, out, lambda: _make_client(args.ia, args.model))
    if not args.no_browser:
        webbrowser.open(f"http://127.0.0.1:{args.port}/")
    uvicorn.run(app, host="127.0.0.1", port=args.port)
    return 0


def _cmd_installer_ia(args: argparse.Namespace) -> int:
    model = local_ai.model_name(args.model)
    status = local_ai.ollama_status(model)
    if status == "muet":
        print("Ollama est installé mais ne répond pas. Redémarrez-le (quittez-le puis rouvrez-le), "
              "puis relancez : instapick installer-ia")
        return 1
    if status == "absent":
        print("Ollama est introuvable sur ce PC (pas installé ou pas lancé). Pour installer l'IA locale gratuite :")
        print(f"  1. Téléchargez Ollama : {local_ai.DOWNLOAD_URL}")
        print("  2. Installez-le (double-clic sur le fichier téléchargé), puis laissez-le ouvert.")
        print("  3. Relancez : instapick installer-ia")
        return 1
    if status == "pret":
        print(f"Le modèle {model} est déjà installé : l'IA locale est prête.")
        return 0
    print(f"Téléchargement du modèle {model} (plusieurs Go, cela peut prendre un moment)…")
    if not local_ai.pull_model(model):
        return 1
    print(f"Modèle {model} installé. Vous pouvez lancer : instapick run <dossier>")
    return 0


def _add_ai_options(p: argparse.ArgumentParser) -> None:
    p.add_argument("--ia", choices=["auto", "claude", "locale", "aucune"], default="auto",
                   help="IA à utiliser (défaut : auto = Claude si une clé existe, sinon IA locale Ollama, sinon aucune)")
    p.add_argument("--no-ai", dest="ia", action="store_const", const="aucune", help="mode sans IA (= --ia aucune)")
    p.add_argument("--model", metavar="MODELE",
                   help=f"modèle Ollama (défaut : variable {local_ai.MODEL_ENV}, sinon {local_ai.DEFAULT_MODEL})")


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
    _add_ai_options(run)
    run.add_argument("--dry-run", action="store_true", help="affiche le classement sans rien écrire")
    run.set_defaults(func=_cmd_run)

    annotate = sub.add_parser("annotate", help="ouvre l'interface web d'annotation")
    annotate.add_argument("library", metavar="BANQUE")
    annotate.add_argument("--port", type=int, default=8765)
    annotate.add_argument("--out", metavar="DOSSIER", help="défaut : BANQUE/../a-poster")
    annotate.add_argument("--no-browser", action="store_true", help="n'ouvre pas le navigateur")
    _add_ai_options(annotate)
    annotate.set_defaults(func=_cmd_annotate)

    mark = sub.add_parser("mark-posted", help="marque un post comme publié")
    mark.add_argument("dossier", metavar="DOSSIER_POST")
    mark.add_argument("--library", metavar="BANQUE")
    mark.set_defaults(func=_cmd_mark_posted)

    inst = sub.add_parser("installer-ia", help="installe le modèle de l'IA locale gratuite (Ollama)")
    inst.add_argument("--model", metavar="MODELE",
                      help=f"modèle Ollama (défaut : variable {local_ai.MODEL_ENV}, sinon {local_ai.DEFAULT_MODEL})")
    inst.set_defaults(func=_cmd_installer_ia)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
