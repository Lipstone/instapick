# instapick

Outil qui choisit dans une banque de photos lesquelles poster sur Instagram, les recadre, les retouche et prépare la légende, guidé par vos annotations et par les métadonnées des photos.

- Spec : [docs/superpowers/specs/2026-12-17-instapick-design.md](docs/superpowers/specs/2026-12-17-instapick-design.md)
- Plan d'implémentation : [docs/superpowers/plans/2026-12-17-instapick.md](docs/superpowers/plans/2026-12-17-instapick.md)

## Installation

```
python -m venv .venv
.venv/Scripts/activate        # Windows ; sous Linux/macOS : source .venv/bin/activate
pip install -e ".[dev]"
```

## Authentification

L'analyse et les légendes utilisent l'API Claude. Connectez-vous avec `ant auth login`, ou définissez la variable d'environnement `ANTHROPIC_API_KEY`. Sans accès (ou avec `--no-ai`), l'outil tourne en mode dégradé sans IA.

## Banque de photos

Un dossier (récursif) où vous copiez vos photos iCloud. Formats : JPEG, PNG, HEIC. Les fichiers `.MOV` et `.AAE` sont ignorés ; un fichier illisible (par exemple non téléchargé depuis iCloud) est ignoré avec un avertissement. L'état de l'outil est stocké dans `BANQUE/.instapick/` (cache d'analyse, historique).

## Annotations

Optionnelles. Elles sont enregistrées dans un fichier voisin `photo.jpg.yaml`, modifiable à la main ; un fichier `annotations.yaml` à la racine de la banque (clé = chemin relatif) est aussi lu, et le fichier voisin l'emporte. Champs :

- `post`: `must` | `never`
- `format`: `portrait` | `square` | `landscape` | `story`
- `focus`: `[x, y]` point d'intérêt, coordonnées normalisées 0–1 (origine en haut à gauche, après rotation EXIF)
- `retouch`: surcharges de retouche (`exposure`, `contrast`, `saturation`, `warmth`, `sharpen`, `auto_level`)
- `caption`: idée ou texte de légende
- `tags`: liste de hashtags/mots-clés
- `location`: nom de lieu en clair

Exemple :

```yaml
post: must
format: square
focus: [0.7, 0.4]
retouch: {exposure: 0.3, warmth: 0.2}
caption: Coucher de soleil sur la plage
tags: [plage, été]
location: Biarritz
```

## Annoter mes photos

```
instapick annotate BANQUE                   # ouvre http://127.0.0.1:8765/ dans le navigateur
instapick annotate BANQUE --port 9000 --no-browser
```

Le serveur écoute uniquement sur `127.0.0.1` et ne sert que les photos de la banque. L'interface (en français) lit et écrit les mêmes fichiers `photo.jpg.yaml` que l'outil en ligne de commande.

- **Galerie** : vignettes avec badges (à poster, à ne pas poster, annotée, déjà postée) et filtres.
- **Fiche photo** : un clic sur l'image place le point d'intérêt et le cadre de recadrage se met à jour ; choix du format, curseurs de retouche avec aperçu final en direct, légende, hashtags, lieu. Quitter une fiche modifiée l'enregistre automatiquement.
- **Clavier** : `←` / `→` photo précédente / suivante, `M` à poster, `N` ne pas poster, `A` auto, `1`–`4` format (portrait, carré, paysage, story), `Ctrl+S` enregistrer, `Échap` retour à la galerie. Les raccourcis à une touche sont inactifs dans un champ de texte.
- **Préparer les posts** : lance la sélection et l'export (nombre de posts, avec ou sans IA) et liste les dossiers créés.

Pour essayer l'interface sans vos photos : `python tests/make_sample_library.py` puis `instapick annotate tests/sample-library`.

## Utilisation

```
instapick run BANQUE                        # 3 posts dans BANQUE/../a-poster
instapick run BANQUE --count 5 --out D:\a-poster
instapick run BANQUE --no-ai                # sans appel à l'API Claude
instapick run BANQUE --dry-run              # affiche le classement, n'écrit rien
instapick mark-posted a-poster/2026-07-14_IMG_0001   # ne plus reproposer cette photo
```

Chaque post est un dossier contenant `image.jpg` (sRGB, qualité 92, sans aucune métadonnée EXIF/GPS), `caption.txt` et `post.json`. Après publication, `mark-posted` déduit la banque de la photo source (`--library BANQUE` pour la préciser).
