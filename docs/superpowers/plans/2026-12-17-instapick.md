# Instapick Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Un outil (CLI + interface web locale d'annotation) qui choisit dans une banque de photos lesquelles poster sur Instagram, les recadre, les retouche et prépare un dossier prêt à poster (image + légende), guidé par les annotations et les métadonnées.

**Architecture:** Paquet Python `instapick` en pipeline linéaire : scan → métadonnées + annotations → analyse (qualité locale + Claude vision, en cache) → sélection → recadrage → retouche → légende → export. Chaque étape est un module pur testable ; seuls `analyze.py` et `caption.py` appellent l'API, via un client injecté (faux client dans les tests). Sans clé API, le pipeline tourne en mode dégradé (`--no-ai`). L'annotation se fait dans une interface web locale (FastAPI + une page HTML/JS sans étape de build) qui lit et écrit les mêmes fichiers YAML voisins que le pipeline.

**Tech Stack:** Python 3.12, Pillow + pillow-heif, defusedxml (XMP), numpy, imagehash, PyYAML, pydantic v2, anthropic (SDK officiel), argparse, FastAPI + uvicorn (interface locale), HTML/CSS/JS sans framework, pytest + httpx (TestClient).

**Spec:** `docs/superpowers/specs/2026-12-17-instapick-design.md`

## Global Constraints

- Python `>=3.12` ; projet décrit dans `pyproject.toml`, script console `instapick = "instapick.cli:main"`.
- Modèle Claude : `claude-opus-5-5`, `thinking={"type": "adaptive"}`, `output_config={"effort": "low"}` pour l'analyse, `"medium"` pour la légende ; `fallbacks="default"` avec `betas=["server-side-fallback-2026-07-01"]` ; vérifier `stop_reason == "refusal"` avant de lire la réponse.
- Sorties structurées via `client.messages.parse(..., output_format=<PydanticModel>)` → `response.parsed_output`.
- Formats Instagram exacts : `portrait` 4:5 → 1080×1350 ; `square` 1:1 → 1080×1080 ; `landscape` 1.91:1 → 1080×566 ; `story` 9:16 → 1080×1920.
- Export : JPEG sRGB, `quality=92`, **aucun bloc EXIF/XMP/GPS** dans le fichier exporté.
- Toute coordonnée normalisée (focus, boîte sujet) est exprimée **après** `ImageOps.exif_transpose`.
- Les annotations du fichier voisin `photo.jpg.yaml` l'emportent sur `annotations.yaml`.
- Le dossier d'état est `<banque>/.instapick/` (cache d'analyse `cache/<sha256>.json`, historique `history.json`) ; il est ignoré par le scan.
- Textes utilisateur (légendes, messages CLI, interface) en français.
- Le serveur d'annotation écoute uniquement sur `127.0.0.1` (port par défaut 8765) et ne sert que des fichiers trouvés par `scan_library` (identifiant = 16 premiers caractères hex du sha256).
- Le dépôt Git ne contient jamais de photos ni d'état : `.gitignore` couvre `.instapick/`, `a-poster/`, `*.jpg *.jpeg *.png *.heic *.heif` hors `tests/`, `.venv/`, `__pycache__/`.
- Extensions ignorées sans avertissement : `.mov .aae` (Live Photos et retouches Apple).

## Review Focus

1. **Photo iPhone verticale (EXIF orientation 6/8)** : le recadrage et le focus doivent s'appliquer à l'image redressée, jamais à l'image brute couchée → test `test_crop_uses_exif_transposed_image` (Task 4).
2. **Fuite de la position GPS** dans l'image exportée : l'export ne doit contenir aucune métadonnée → test `test_export_strips_all_metadata` (Task 8).
3. **Fichier corrompu, vide ou format non pris en charge** dans la banque : ignoré avec un avertissement, le run continue → test `test_scan_and_metadata_skip_unreadable_files` (Task 1).
4. **API Claude en échec** (erreur réseau, 429, refus) au milieu d'un run : la photo passe en mode dégradé, le run termine → test `test_analyze_falls_back_on_api_error_and_refusal` (Task 6).
5. **Requête vers un fichier hors banque** dans l'interface (identifiant inventé ou `../`) : réponse 404, aucun fichier lu ni écrit hors de la banque → test `test_unknown_or_traversal_id_is_404` (Task 10).

---

## File Structure

```
pyproject.toml
instapick/
  __init__.py
  models.py       # dataclasses/pydantic partagés (PhotoMeta, Annotation, RetouchParams, Analysis, Candidate, Caption)
  scan.py         # découverte des fichiers images
  metadata.py     # EXIF / XMP → PhotoMeta
  annotations.py  # annotations.yaml + sidecars → Annotation
  quality.py      # netteté, exposition, phash
  history.py      # photos déjà postées
  analyze.py      # analyse Claude vision + cache + mode dégradé
  select.py       # score et sélection
  crop.py         # choix du format, calcul et application du recadrage
  retouch.py      # retouche auto + surcharges
  caption.py      # légende Claude + repli sans IA
  export.py       # dossier de post
  cli.py          # commandes run / mark-posted / annotate
  web/
    app.py        # API FastAPI de l'interface d'annotation
    static/index.html, app.js, style.css  # interface (sans build)
tests/
  conftest.py     # fabrique d'images synthétiques avec EXIF, FakeClient
  test_*.py       # un fichier par module
```

---

### Task 1: Squelette, modèles, scan et métadonnées

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `instapick/__init__.py`, `instapick/models.py`, `instapick/scan.py`, `instapick/metadata.py`, `tests/conftest.py`
- Test: `tests/test_scan.py`, `tests/test_metadata.py`

**Interfaces:**
- Produces:
  - `models.PhotoMeta` (dataclass) : `path: Path`, `sha256: str`, `width: int`, `height: int` (après rotation EXIF), `taken_at: datetime | None`, `gps: tuple[float, float] | None`, `camera: str | None`, `lens: str | None`, `focal_mm: float | None`, `iso: int | None`, `keywords: list[str]`, `rating: int | None`, `title: str | None`, `description: str | None`
  - `scan.scan_library(root: Path) -> list[Path]` — triés, extensions `.jpg .jpeg .png .heic .heif` insensibles à la casse, ignore les dossiers cachés (dont `.instapick`).
  - `metadata.open_image(path: Path) -> Image.Image` — ouvre (HEIC via `pillow_heif.register_heif_opener()`), applique `ImageOps.exif_transpose`, convertit en RGB.
  - `metadata.read_metadata(path: Path) -> PhotoMeta | None` — `None` + `logging.warning` si illisible.
  - `tests/conftest.py` : fixture `make_photo(tmp_path)` → `make(name, size=(1200, 900), color: tuple[int,int,int] | Literal["noise"] = (120, 120, 120), exif: dict | None = None, orientation: int | None = None, xmp: str | None = None) -> Path` (crée les sous-dossiers, `"noise"` = bruit aléatoire à graine fixe dérivée du nom) ; fixtures `noise_image` et `other_image` (deux images de bruit 800×600, graines différentes) ; constantes `XMP_SAMPLE` (mots-clés `plage`, `coucher`, note 4) et `XMP_RATING_4` (note 4 seule).

- [ ] **Step 1: Write the failing tests**

```python
def test_scan_finds_images_recursively_and_skips_hidden(tmp_path, make_photo):
    make_photo("a.jpg"); make_photo("sub/b.JPEG"); make_photo(".instapick/c.jpg")
    (tmp_path / "notes.txt").write_text("x"); (tmp_path / "a.MOV").write_bytes(b""); (tmp_path / "a.AAE").write_text("x")
    assert [p.name for p in scan_library(tmp_path)] == ["a.jpg", "b.JPEG"]

def test_read_metadata_extracts_exif_and_gps(make_photo):
    p = make_photo("a.jpg", exif={"DateTimeOriginal": "2026:07:14 18:30:00", "Model": "iPhone 16",
                                   "GPS": (48.8584, 2.2945), "ISOSpeedRatings": 100, "FocalLength": 26.0})
    m = read_metadata(p)
    assert m.taken_at == datetime(2026, 7, 14, 18, 30)
    assert m.gps == pytest.approx((48.8584, 2.2945), abs=1e-4)
    assert (m.camera, m.iso, m.focal_mm) == ("iPhone 16", 100, 26.0)

def test_read_metadata_swaps_dimensions_for_rotated_photo(make_photo):
    m = read_metadata(make_photo("v.jpg", size=(1200, 900), orientation=6))
    assert (m.width, m.height) == (900, 1200)

def test_read_metadata_reads_xmp_keywords_and_rating(make_photo):
    m = read_metadata(make_photo("x.jpg", xmp=XMP_SAMPLE))  # dc:subject = [plage, coucher], xmp:Rating = 4
    assert m.keywords == ["plage", "coucher"] and m.rating == 4

def test_scan_and_metadata_skip_unreadable_files(tmp_path, make_photo, caplog):
    make_photo("ok.jpg"); (tmp_path / "broken.jpg").write_bytes(b"not an image")
    metas = [read_metadata(p) for p in scan_library(tmp_path)]
    assert [m.path.name for m in metas if m] == ["ok.jpg"]
    assert "broken.jpg" in caplog.text
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_scan.py tests/test_metadata.py -v`
Expected: FAIL (ImportError `instapick.scan`)

- [ ] **Step 3: Implement** `pyproject.toml` (deps du Tech Stack, `[project.optional-dependencies] dev = ["pytest"]`), `models.PhotoMeta`, `scan_library`, `open_image`, `read_metadata`. EXIF via `img.getexif()` + `get_ifd(0x8769)` (Exif) et `get_ifd(0x8825)` (GPS, conversion DMS → degrés décimaux avec signe selon `GPSLatitudeRef`/`GPSLongitudeRef`). XMP via `img.getxmp()`. `sha256` sur les octets du fichier.

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_scan.py tests/test_metadata.py -v`
Expected: PASS (5 tests)

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml .gitignore instapick tests
git commit -m "feat: scan de la banque et lecture des métadonnées"
```

---

### Task 2: Annotations

**Files:**
- Create: `instapick/annotations.py`; Modify: `instapick/models.py`
- Test: `tests/test_annotations.py`

**Interfaces:**
- Consumes: `scan.scan_library`
- Produces:
  - `models.RetouchParams` (dataclass) : `auto_level: bool = True`, `exposure: float = 0.0` (EV), `contrast: float = 1.0`, `saturation: float = 1.0`, `warmth: float = 0.0` (−1..1), `sharpen: float = 0.5` (0..2)
  - `models.Annotation` (dataclass, tous optionnels) : `post: Literal["must","never"] | None`, `format: Literal["portrait","square","landscape","story"] | None`, `focus: tuple[float, float] | None`, `retouch: dict[str, float | bool]` (surcharges partielles), `caption: str | None`, `tags: list[str]`, `location: str | None`
  - `annotations.annotation_from_dict(d: dict) -> tuple[Annotation, list[str]]` — valide champ par champ ; renvoie l'annotation (champs invalides à `None`/vides) et la liste des erreurs en français. Utilisée par le chargeur et par l'API (Task 10).
  - `annotations.annotation_to_dict(a: Annotation) -> dict` — omet les champs `None` et les listes/dicts vides.
  - `annotations.load_annotations(root: Path, photos: list[Path]) -> dict[Path, Annotation]` — une entrée par photo (Annotation vide si rien).
  - `annotations.save_annotation(photo: Path, a: Annotation) -> Path` — écrit `photo.<ext>.yaml` (`yaml.safe_dump(annotation_to_dict(a), allow_unicode=True, sort_keys=False)`) ; supprime le fichier voisin si l'annotation est vide.

- [ ] **Step 1: Write the failing tests**

```python
def test_root_file_and_sidecar_merge_with_sidecar_winning(tmp_path, make_photo):
    p = make_photo("trip/a.jpg")
    (tmp_path / "annotations.yaml").write_text("trip/a.jpg: {post: must, format: square, location: Biarritz}\n")
    (tmp_path / "trip/a.jpg.yaml").write_text("format: portrait\nfocus: [0.3, 0.6]\nretouch: {warmth: 0.2}\n")
    a = load_annotations(tmp_path, [p])[p]
    assert (a.post, a.format, a.location, a.focus) == ("must", "portrait", "Biarritz", (0.3, 0.6))
    assert a.retouch == {"warmth": 0.2}

def test_missing_annotations_give_empty_annotation(tmp_path, make_photo):
    p = make_photo("a.jpg")
    assert load_annotations(tmp_path, [p])[p] == Annotation()

def test_invalid_values_are_rejected_with_warning(tmp_path, make_photo, caplog):
    p = make_photo("a.jpg")
    (tmp_path / "a.jpg.yaml").write_text("format: panorama\nfocus: [2, 0.5]\npost: must\n")
    a = load_annotations(tmp_path, [p])[p]
    assert a.format is None and a.focus is None and a.post == "must"
    assert "panorama" in caplog.text

def test_save_then_load_round_trips(tmp_path, make_photo):
    p = make_photo("a.jpg")
    a = Annotation(post="must", format="story", focus=(0.2, 0.8), retouch={"exposure": 0.3}, caption="Été", tags=["mer"], location="Anglet")
    assert save_annotation(p, a) == tmp_path / "a.jpg.yaml"
    assert load_annotations(tmp_path, [p])[p] == a
    save_annotation(p, Annotation())
    assert not (tmp_path / "a.jpg.yaml").exists()

def test_annotation_for_unknown_file_warns(tmp_path, make_photo, caplog):
    p = make_photo("a.jpg")
    (tmp_path / "annotations.yaml").write_text("ghost.jpg: {post: must}\n")
    load_annotations(tmp_path, [p])
    assert "ghost.jpg" in caplog.text
```

- [ ] **Step 2: Run tests** — `pytest tests/test_annotations.py -v` → FAIL (ImportError)
- [ ] **Step 3: Implement** `load_annotations` avec `yaml.safe_load` ; les clés de `annotations.yaml` sont des chemins relatifs à `root` en `/`. Valeur invalide = champ ignoré + warning, le reste de l'annotation est conservé. Clés de `retouch` inconnues ignorées avec warning.
- [ ] **Step 4: Run tests** — `pytest tests/test_annotations.py -v` → PASS (5 tests)
- [ ] **Step 5: Commit** — `git add instapick tests && git commit -m "feat: chargement des annotations"`

---

### Task 3: Qualité technique, doublons et historique

**Files:**
- Create: `instapick/quality.py`, `instapick/history.py`
- Test: `tests/test_quality.py`, `tests/test_history.py`

**Interfaces:**
- Consumes: `metadata.open_image`
- Produces:
  - `quality.QualityReport` (dataclass) : `sharpness: float` (variance du laplacien sur luminance réduite à 1024 px de large), `exposure: float` (luminance moyenne 0..1), `clipped: float` (part de pixels ≤2 ou ≥253), `score: float` (0..1)
  - `quality.assess(img: Image.Image) -> QualityReport`
  - `quality.phash(img: Image.Image) -> str` (hex de `imagehash.phash`)
  - `quality.is_near_duplicate(a: str, b: str, max_distance: int = 8) -> bool`
  - `history.History(path: Path)` avec `is_posted(sha256: str) -> bool`, `mark_posted(sha256: str, source: str, when: date) -> None` (écrit le JSON immédiatement)

- [ ] **Step 1: Write the failing tests**

```python
def test_sharp_image_scores_higher_than_blurred(noise_image):
    assert assess(noise_image).score > assess(noise_image.filter(ImageFilter.GaussianBlur(6))).score

def test_black_and_white_images_score_low_on_exposure():
    for c in ((0, 0, 0), (255, 255, 255)):
        r = assess(Image.new("RGB", (800, 600), c))
        assert r.clipped > 0.9 and r.score < 0.2

def test_resized_copy_is_near_duplicate_but_other_image_is_not(noise_image, other_image):
    h = phash(noise_image)
    assert is_near_duplicate(h, phash(noise_image.resize((400, 300))))
    assert not is_near_duplicate(h, phash(other_image))

def test_history_persists_between_instances(tmp_path):
    History(tmp_path / "h.json").mark_posted("abc", "a.jpg", date(2026, 12, 17))
    assert History(tmp_path / "h.json").is_posted("abc")
    assert not History(tmp_path / "h.json").is_posted("zzz")
```

- [ ] **Step 2: Run tests** — `pytest tests/test_quality.py tests/test_history.py -v` → FAIL
- [ ] **Step 3: Implement.** `score = 0.6 * min(sharpness / 300, 1) + 0.4 * (1 - min(abs(exposure - 0.45) / 0.45, 1))`, puis multiplié par `(1 - clipped)`. Laplacien en numpy (noyau 3×3 `[[0,1,0],[1,-4,1],[0,1,0]]`). `History` crée le dossier parent s'il manque ; fichier absent = historique vide.
- [ ] **Step 4: Run tests** → PASS (4 tests)
- [ ] **Step 5: Commit** — `git commit -m "feat: qualité technique, phash et historique"`

---

### Task 4: Recadrage

**Files:**
- Create: `instapick/crop.py`
- Test: `tests/test_crop.py`

**Interfaces:**
- Consumes: `models.Annotation`, `models.Analysis` (défini en Task 6 ; ici on ne lit que `analysis.subject_box: tuple[float,float,float,float] | None` et `analysis.suggested_format: str | None` — déclarer `Analysis` dans `models.py` dès cette tâche avec ces champs plus ceux listés en Task 6)
- Produces:
  - `crop.FORMATS: dict[str, tuple[int, int]] = {"portrait": (1080, 1350), "square": (1080, 1080), "landscape": (1080, 566), "story": (1080, 1920)}`
  - `crop.choose_format(width: int, height: int, annotation: Annotation, analysis: Analysis | None) -> str` — priorité : `annotation.format` > `analysis.suggested_format` (si ≠ `story`) > `portrait` si `height >= width`, `square` si ratio < 1.5, sinon `landscape`. `story` seulement si demandé par annotation.
  - `crop.compute_crop(width: int, height: int, fmt: str, focus: tuple[float, float] | None, subject_box: tuple[float, float, float, float] | None) -> tuple[int, int, int, int]` — boîte en pixels (gauche, haut, droite, bas).
  - `crop.apply_crop(img: Image.Image, fmt: str, box: tuple[int,int,int,int]) -> tuple[Image.Image, list[str]]` — renvoie l'image et une liste d'avertissements.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("fmt", ["portrait", "square", "landscape", "story"])
def test_crop_has_exact_ratio_and_stays_inside(fmt):
    l, t, r, b = compute_crop(4000, 3000, fmt, None, None)
    tw, th = FORMATS[fmt]
    assert 0 <= l < r <= 4000 and 0 <= t < b <= 3000
    assert abs((r - l) / (b - t) - tw / th) < 0.01

def test_crop_is_maximal_and_centered_by_default():
    assert compute_crop(4000, 3000, "square", None, None) == (500, 0, 3500, 3000)

def test_focus_point_moves_window_and_clamps_to_edge():
    assert compute_crop(4000, 3000, "square", (0.05, 0.5), None)[0] == 0
    assert compute_crop(4000, 3000, "square", (0.7, 0.5), None) == (1000, 0, 4000, 3000)  # centre x=2800 → fenêtre ramenée contre le bord droit

def test_subject_box_is_kept_whole_when_it_fits():
    l, t, r, b = compute_crop(4000, 3000, "square", None, (0.70, 0.2, 0.95, 0.8))
    assert l <= 2800 and r >= 3800

def test_annotation_focus_beats_subject_box():
    assert compute_crop(4000, 3000, "square", (0.0, 0.5), (0.7, 0.2, 0.95, 0.8))[0] == 0

def test_choose_format_priorities():
    assert choose_format(4000, 3000, Annotation(format="story"), None) == "story"
    assert choose_format(4000, 3000, Annotation(), Analysis(suggested_format="square")) == "square"
    assert choose_format(3000, 4000, Annotation(), None) == "portrait"
    assert choose_format(6000, 2000, Annotation(), None) == "landscape"

def test_apply_crop_resizes_to_target():
    img, warns = apply_crop(Image.new("RGB", (4000, 3000)), "portrait", compute_crop(4000, 3000, "portrait", None, None))
    assert img.size == (1080, 1350) and warns == []

def test_crop_never_upscales_small_images():
    img, warns = apply_crop(Image.new("RGB", (800, 600)), "square", (100, 0, 700, 600))
    assert img.size == (600, 600) and any("1080" in w for w in warns)

def test_crop_uses_exif_transposed_image(make_photo):
    p = make_photo("v.jpg", size=(1200, 900), orientation=6)   # photo verticale 900×1200 une fois redressée
    img = open_image(p)
    out, _ = apply_crop(img, "portrait", compute_crop(*img.size, "portrait", None, None))
    assert img.size == (900, 1200) and out.size[1] > out.size[0]
```

- [ ] **Step 2: Run tests** — `pytest tests/test_crop.py -v` → FAIL
- [ ] **Step 3: Implement.** Fenêtre de taille maximale au ratio cible dans l'image ; centre = `focus` sinon centre de `subject_box` sinon centre image ; si la boîte sujet est plus petite que la fenêtre, décaler la fenêtre le minimum nécessaire pour l'inclure entièrement ; puis clamp aux bords. `apply_crop` : `img.crop(box)` puis `resize(FORMATS[fmt], Image.LANCZOS)` seulement si la largeur recadrée ≥ 1080, sinon garder la taille et ajouter l'avertissement `"Image source trop petite : {w} px de large (cible 1080 px)"`.
- [ ] **Step 4: Run tests** → PASS (12 tests)
- [ ] **Step 5: Commit** — `git commit -m "feat: recadrage aux formats Instagram"`

---

### Task 5: Retouche automatique

**Files:**
- Create: `instapick/retouch.py`
- Test: `tests/test_retouch.py`

**Interfaces:**
- Consumes: `models.RetouchParams`, `Annotation.retouch`
- Produces:
  - `retouch.auto_params(img: Image.Image) -> RetouchParams` — `exposure = clamp(log2(0.45 / max(mean_lum, 0.01)), -0.7, 0.7)` ; autres champs par défaut.
  - `retouch.merge(auto: RetouchParams, overrides: dict[str, float | bool]) -> RetouchParams`
  - `retouch.apply(img: Image.Image, p: RetouchParams) -> Image.Image` — ordre : auto_level (`ImageOps.autocontrast(cutoff=0.5)`), exposition (gain `2**exposure` en numpy uint8 avec clip), contraste (`ImageEnhance.Contrast`), saturation (`ImageEnhance.Color`), chaleur (R × (1+0.1·w), B × (1−0.1·w)), netteté (`ImageFilter.UnsharpMask(radius=2, percent=int(100*sharpen), threshold=3)`).

- [ ] **Step 1: Write the failing tests**

```python
def test_dark_image_gets_positive_exposure_capped():
    assert auto_params(Image.new("RGB", (100, 100), (10, 10, 10))).exposure == pytest.approx(0.7)

def test_well_exposed_image_is_left_almost_unchanged():
    assert abs(auto_params(Image.new("RGB", (100, 100), (115, 115, 115))).exposure) < 0.05

def test_overrides_win_over_auto():
    p = merge(RetouchParams(exposure=0.5), {"exposure": -0.2, "auto_level": False})
    assert (p.exposure, p.auto_level, p.contrast) == (-0.2, False, 1.0)

def test_apply_brightens_and_warms(noise_image):
    dark = noise_image.point(lambda v: v // 3)
    out = apply(dark, RetouchParams(auto_level=False, exposure=0.7, warmth=1.0, sharpen=0))
    r, g, b = [np.asarray(out)[..., i].mean() for i in range(3)]
    assert np.asarray(out).mean() > np.asarray(dark).mean() and r > b

def test_neutral_params_are_identity(noise_image):
    neutral = RetouchParams(auto_level=False, exposure=0, contrast=1, saturation=1, warmth=0, sharpen=0)
    assert np.array_equal(np.asarray(apply(noise_image, neutral)), np.asarray(noise_image))
```

- [ ] **Step 2: Run tests** — `pytest tests/test_retouch.py -v` → FAIL
- [ ] **Step 3: Implement** les trois fonctions (chaque étape est sautée quand son paramètre est neutre, pour garantir l'identité).
- [ ] **Step 4: Run tests** → PASS (5 tests)
- [ ] **Step 5: Commit** — `git commit -m "feat: retouche automatique surchargeable"`

---

### Task 6: Analyse Claude avec cache et mode dégradé

**Files:**
- Create: `instapick/analyze.py`; Modify: `instapick/models.py`, `tests/conftest.py` (ajout `FakeClient`)
- Test: `tests/test_analyze.py`

**Interfaces:**
- Consumes: `PhotoMeta`, `Annotation`, `metadata.open_image`
- Produces:
  - `models.Analysis` (pydantic `BaseModel`, sert de schéma de sortie ; tous les champs ont une valeur par défaut) : `subject_box: tuple[float, float, float, float] | None = None` (x0,y0,x1,y1 normalisés), `aesthetic: float = 5` (0–10), `instagram_fit: float = 5` (0–10), `suggested_format: Literal["portrait","square","landscape"] | None = None`, `description: str = ""`, `issues: list[str] = []`, `source: Literal["claude","fallback"] = "claude"`
  - `analyze.MODEL = "claude-opus-5-5"`
  - `analyze.analyze_photo(client: anthropic.Anthropic | None, img: Image.Image, meta: PhotoMeta, annotation: Annotation, cache_dir: Path) -> Analysis`
  - `analyze.fallback_analysis(meta: PhotoMeta) -> Analysis` — `aesthetic = instagram_fit = 5 + (rating or 0)` borné à 10, `subject_box=None`, `source="fallback"`, `description = meta.title or ""`.
  - `conftest.FakeClient(responses: list[Analysis | Exception | "refusal"])` exposant `.messages.parse(**kw)` qui enregistre `kw` dans `.calls`.

- [ ] **Step 1: Write the failing tests**

```python
def test_analysis_is_requested_with_image_metadata_and_annotation(tmp_path, make_photo):
    p = make_photo("a.jpg", size=(4000, 3000)); meta = read_metadata(p)
    client = FakeClient([Analysis(subject_box=(0.1, 0.1, 0.5, 0.9), aesthetic=8, instagram_fit=7,
                                  suggested_format="portrait", description="phare", issues=[])])
    a = analyze_photo(client, open_image(p), meta, Annotation(caption="phare au couchant"), tmp_path / "cache")
    kw = client.calls[0]
    assert kw["model"] == "claude-opus-5-5" and kw["output_format"] is Analysis
    content = kw["messages"][0]["content"]
    assert content[0]["type"] == "image" and "phare au couchant" in content[1]["text"]
    assert max(Image.open(io.BytesIO(base64.b64decode(content[0]["source"]["data"]))).size) <= 1568
    assert a.aesthetic == 8 and a.source == "claude"

def test_second_call_uses_cache(tmp_path, make_photo):
    p = make_photo("a.jpg"); meta = read_metadata(p); client = FakeClient([SAMPLE_ANALYSIS])
    analyze_photo(client, open_image(p), meta, Annotation(), tmp_path / "cache")
    analyze_photo(client, open_image(p), meta, Annotation(), tmp_path / "cache")
    assert len(client.calls) == 1

def test_no_client_means_fallback(tmp_path, make_photo):
    meta = read_metadata(make_photo("a.jpg", xmp=XMP_RATING_4))
    a = analyze_photo(None, open_image(meta.path), meta, Annotation(), tmp_path / "cache")
    assert a.source == "fallback" and a.instagram_fit == 9

def test_analyze_falls_back_on_api_error_and_refusal(tmp_path, make_photo, caplog):
    p = make_photo("a.jpg"); meta = read_metadata(p)
    for resp in (anthropic.APIConnectionError(request=httpx.Request("POST", "https://x")), "refusal"):
        a = analyze_photo(FakeClient([resp]), open_image(p), meta, Annotation(), tmp_path / f"c{id(resp)}")
        assert a.source == "fallback"
    assert "a.jpg" in caplog.text
    assert not any((tmp_path).rglob("*.json"))  # un repli n'est jamais mis en cache
```

- [ ] **Step 2: Run tests** — `pytest tests/test_analyze.py -v` → FAIL
- [ ] **Step 3: Implement** `analyze_photo` : clé de cache `meta.sha256` + hash de l'annotation (une annotation modifiée relance l'analyse). Image réduite à 1568 px max (côté long), encodée JPEG qualité 85, base64. Message : bloc image puis bloc texte contenant les métadonnées utiles (date, lieu/GPS, appareil, focale, mots-clés, note) et l'annotation, et la consigne en français (évaluer pour Instagram, donner la boîte du sujet principal en coordonnées normalisées). Appel `client.messages.parse(model=MODEL, max_tokens=16000, thinking={"type": "adaptive"}, output_config={"effort": "low"}, betas=["server-side-fallback-2026-07-01"], fallbacks="default", messages=..., output_format=Analysis)` — si le SDK installé refuse `betas/fallbacks` sur `messages.parse`, passer par `client.beta.messages.parse`. `stop_reason == "refusal"` ou toute `anthropic.APIError` → `logging.warning` avec le nom du fichier + `fallback_analysis(meta)`, non mis en cache. Boîte sujet invalide (hors 0–1 ou x0≥x1) → remplacée par `None`.
- [ ] **Step 4: Run tests** → PASS (4 tests)
- [ ] **Step 5: Commit** — `git commit -m "feat: analyse Claude vision avec cache et repli"`

---

### Task 7: Sélection

**Files:**
- Create: `instapick/select.py`; Modify: `instapick/models.py`
- Test: `tests/test_select.py`

**Interfaces:**
- Consumes: `PhotoMeta`, `Annotation`, `Analysis`, `QualityReport`, `quality.is_near_duplicate`, `History`
- Produces:
  - `models.Candidate` (dataclass) : `meta: PhotoMeta`, `annotation: Annotation`, `quality: QualityReport`, `phash: str`, `analysis: Analysis`, `score: float = 0.0`
  - `select.score(c: Candidate) -> float` = `0.5 * fit/10 + 0.3 * aesthetic/10 + 0.2 * quality.score + 0.05 * (rating or 0)`
  - `select.select_photos(cands: list[Candidate], count: int, history: History, min_quality: float = 0.15) -> list[Candidate]`

- [ ] **Step 1: Write the failing tests**

```python
def test_never_and_already_posted_are_excluded(history):
    history.mark_posted("old", "old.jpg", date(2026, 1, 1))
    picked = select_photos([cand("never", post="never"), cand("old", sha="old"), cand("ok")], 3, history)
    assert [c.meta.path.name for c in picked] == ["ok"]

def test_must_comes_first_even_with_low_score(history):
    assert select_photos([cand("hi", fit=9), cand("must", fit=1, post="must")], 1, history)[0].meta.path.name == "must"

def test_must_bypasses_min_quality(history):
    assert select_photos([cand("m", post="must", qscore=0.0)], 1, history)

def test_low_quality_excluded(history):
    assert select_photos([cand("blur", qscore=0.05)], 1, history) == []

def test_near_duplicates_keep_only_best(history):
    a, b = cand("a", fit=6, phash=H1), cand("b", fit=8, phash=H1_NEAR)
    assert [c.meta.path.name for c in select_photos([a, b], 2, history)] == ["b"]

def test_returns_fewer_when_library_is_small(history):
    assert len(select_photos([cand("a")], 5, history)) == 1

def test_order_is_by_score_desc(history):
    names = [c.meta.path.name for c in select_photos([cand("lo", fit=3), cand("hi", fit=9), cand("mid", fit=6)], 3, history)]
    assert names == ["hi", "mid", "lo"]
```

(`cand(name, fit=5, aesthetic=5, qscore=0.5, post=None, phash=<unique>, sha=name)` et `history` sont des helpers/fixtures du fichier de test ; le premier test s'écrit avec ces helpers.)

- [ ] **Step 2: Run tests** — `pytest tests/test_select.py -v` → FAIL
- [ ] **Step 3: Implement.** Filtrer (`never`, historique, `quality.score < min_quality` sauf `must`), calculer `score`, trier `must` d'abord puis score décroissant, parcourir en écartant tout candidat quasi-doublon d'un déjà retenu, s'arrêter à `count`.
- [ ] **Step 4: Run tests** → PASS (7 tests)
- [ ] **Step 5: Commit** — `git commit -m "feat: sélection des photos à poster"`

---

### Task 8: Légende et export

**Files:**
- Create: `instapick/caption.py`, `instapick/export.py`; Modify: `instapick/models.py`, `tests/conftest.py` (fixture `make_candidate(path=None, annotation=Annotation(), keywords=[])` → `Candidate` dont `taken_at = 2026-07-14 18:30`, analyse et qualité neutres)
- Test: `tests/test_caption.py`, `tests/test_export.py`

**Interfaces:**
- Consumes: `Candidate`, `Analysis`, `RetouchParams`, `analyze.MODEL`, `FakeClient`
- Produces:
  - `models.Caption` (pydantic) : `text: str`, `hashtags: list[str]` (sans `#`, sans espaces)
  - `caption.write_caption(client: anthropic.Anthropic | None, c: Candidate) -> Caption` — même schéma d'appel que Task 6 avec `effort: "medium"` et `output_format=Caption`. Repli (pas de client, erreur, refus) : `text = annotation.caption or analysis.description or ""`, `hashtags = annotation.tags + meta.keywords` dédupliqués.
  - `caption.render(c: Caption) -> str` → texte, ligne vide, puis `#tag` séparés par des espaces ; au plus 30 hashtags ; texte tronqué à 2200 caractères au total.
  - `export.export_post(img: Image.Image, cap: Caption, c: Candidate, fmt: str, box: tuple[int,int,int,int], params: RetouchParams, warnings: list[str], out_root: Path) -> Path` — crée `out_root/<AAAA-MM-JJ>_<nom-source-sans-ext>/` (date = `taken_at` ou date du jour) contenant `image.jpg`, `caption.txt`, `post.json` (`source`, `sha256`, `format`, `crop_box`, `retouch` (asdict), `score`, `analysis` (model_dump), `warnings`). Suffixe `-2`, `-3`… si le dossier existe.

- [ ] **Step 1: Write the failing tests**

```python
def test_caption_prompt_contains_location_date_and_annotation(make_candidate):
    c = make_candidate(annotation=Annotation(location="Biarritz", caption="dernier bain", tags=["surf"]))
    client = FakeClient([Caption(text="Dernier bain à Biarritz", hashtags=["surf", "biarritz"])])
    cap = write_caption(client, c)
    prompt = client.calls[0]["messages"][0]["content"]
    assert all(s in str(prompt) for s in ("Biarritz", "dernier bain", "surf", "2026-07-14"))
    assert cap.hashtags == ["surf", "biarritz"]

def test_caption_fallback_uses_annotation_and_keywords(make_candidate):
    c = make_candidate(annotation=Annotation(caption="Coucher", tags=["mer"]), keywords=["mer", "plage"])
    assert write_caption(None, c) == Caption(text="Coucher", hashtags=["mer", "plage"])

def test_render_limits_hashtags_and_length():
    out = render(Caption(text="x" * 3000, hashtags=[f"t{i}" for i in range(40)]))
    assert len(out) <= 2200 and out.count("#") <= 30

def test_export_writes_three_files(tmp_path, make_candidate):
    d = export_post(Image.new("RGB", (1080, 1350)), Caption(text="hi", hashtags=["a"]), make_candidate(),
                    "portrait", (0, 0, 10, 10), RetouchParams(), [], tmp_path)
    assert sorted(p.name for p in d.iterdir()) == ["caption.txt", "image.jpg", "post.json"]
    assert json.loads((d / "post.json").read_text())["format"] == "portrait"

def test_export_strips_all_metadata(tmp_path, make_photo, make_candidate):
    src = make_photo("gps.jpg", exif={"GPS": (48.85, 2.29), "Model": "iPhone 16"})
    img = open_image(src)
    d = export_post(img, Caption(text="", hashtags=[]), make_candidate(path=src), "square", (0, 0, 1, 1), RetouchParams(), [], tmp_path)
    out = Image.open(d / "image.jpg")
    assert len(out.getexif()) == 0 and "exif" not in out.info and "xmp" not in out.info

def test_export_does_not_overwrite_existing_post(tmp_path, make_candidate):
    args = (Image.new("RGB", (10, 10)), Caption(text="", hashtags=[]), make_candidate(), "square", (0, 0, 1, 1), RetouchParams(), [], tmp_path)
    assert export_post(*args) != export_post(*args)
```

- [ ] **Step 2: Run tests** — `pytest tests/test_caption.py tests/test_export.py -v` → FAIL
- [ ] **Step 3: Implement.** Export : recréer une image neuve (`Image.new` + `paste`, ou `img.copy()` puis `img.info.clear()`) et `save(..., "JPEG", quality=92, exif=b"", icc_profile=None)` pour n'emporter aucune métadonnée. Consigne de légende : en français, ton naturel, 1 à 3 phrases, sans inventer de lieu absent des données.
- [ ] **Step 4: Run tests** → PASS (6 tests)
- [ ] **Step 5: Commit** — `git commit -m "feat: légende et export du post"`

---

### Task 9: CLI et pipeline de bout en bout

**Files:**
- Create: `instapick/cli.py`, `README.md`
- Test: `tests/test_cli.py`

**Interfaces:**
- Consumes: toutes les fonctions précédentes.
- Produces:
  - `cli.run_pipeline(library: Path, out: Path, count: int, client: anthropic.Anthropic | None, dry_run: bool) -> list[Path]` — renvoie les dossiers créés (ou, en `dry_run`, une liste vide après affichage du classement).
  - `cli.main(argv: list[str] | None = None) -> int` — sous-commandes :
    - `instapick run BANQUE [--out DOSSIER (défaut: BANQUE/../a-poster)] [--count N (défaut 3)] [--no-ai] [--dry-run]`
    - `instapick mark-posted DOSSIER_POST [--library BANQUE]` — lit `post.json`, inscrit `sha256` dans `BANQUE/.instapick/history.json` (la banque par défaut est déduite de `source`).
  - Client : `anthropic.Anthropic()` sauf `--no-ai` ; si la création ou le premier appel échoue faute d'identifiants, message en français « Pas d'accès à l'API Claude : mode sans IA » et `client=None`.

- [ ] **Step 1: Write the failing tests**

```python
def test_run_no_ai_end_to_end(tmp_path, make_photo):
    lib = tmp_path / "lib"
    for i in range(4): make_photo(f"lib/p{i}.jpg", size=(3000, 2000), color="noise")
    (lib / "p3.jpg.yaml").write_text("post: never\n")
    (lib / "p0.jpg.yaml").write_text("post: must\nformat: square\n")
    assert main(["run", str(lib), "--out", str(tmp_path / "out"), "--count", "2", "--no-ai"]) == 0
    posts = sorted((tmp_path / "out").iterdir())
    assert len(posts) == 2 and all(Image.open(p / "image.jpg").size[0] == 1080 for p in posts)
    meta = [json.loads((p / "post.json").read_text()) for p in posts]
    assert "p3.jpg" not in str(meta) and any(m["format"] == "square" and m["source"].endswith("p0.jpg") for m in meta)

def test_mark_posted_excludes_photo_next_run(tmp_path, make_photo):
    lib = tmp_path / "lib"; make_photo("lib/a.jpg", color="noise")
    main(["run", str(lib), "--out", str(tmp_path / "o1"), "--count", "1", "--no-ai"])
    post = next((tmp_path / "o1").iterdir())
    assert main(["mark-posted", str(post)]) == 0
    main(["run", str(lib), "--out", str(tmp_path / "o2"), "--count", "1", "--no-ai"])
    assert not (tmp_path / "o2").exists() or not any((tmp_path / "o2").iterdir())

def test_dry_run_writes_nothing(tmp_path, make_photo, capsys):
    make_photo("lib/a.jpg", color="noise")
    main(["run", str(tmp_path / "lib"), "--out", str(tmp_path / "out"), "--dry-run", "--no-ai"])
    assert not (tmp_path / "out").exists() and "a.jpg" in capsys.readouterr().out

def test_empty_library_exits_cleanly(tmp_path, capsys):
    (tmp_path / "lib").mkdir()
    assert main(["run", str(tmp_path / "lib"), "--no-ai"]) == 0
    assert "Aucune photo" in capsys.readouterr().out

def test_run_with_fake_client_uses_subject_box(tmp_path, make_photo, monkeypatch):
    make_photo("lib/a.jpg", size=(4000, 3000), color="noise")
    client = FakeClient([Analysis(subject_box=(0.8, 0.2, 0.95, 0.8), aesthetic=8, instagram_fit=8,
                                  suggested_format="square", description="", issues=[]),
                         Caption(text="ok", hashtags=[])])
    run_pipeline(tmp_path / "lib", tmp_path / "out", 1, client, dry_run=False)
    post = json.loads(next((tmp_path / "out").iterdir()).joinpath("post.json").read_text())
    assert post["crop_box"][2] == 4000   # fenêtre poussée à droite pour garder le sujet
```

- [ ] **Step 2: Run tests** — `pytest tests/test_cli.py -v` → FAIL
- [ ] **Step 3: Implement** `run_pipeline` dans l'ordre : `scan_library` → `read_metadata` (None ignorés) → `load_annotations` → pour chaque photo : `open_image`, `assess`, `phash`, `analyze_photo` → `Candidate` → `select_photos` → pour chaque sélection : `choose_format`, `compute_crop` (focus de l'annotation, `subject_box` de l'analyse), `apply_crop`, `retouch.apply(merge(auto_params(img), annotation.retouch))`, `write_caption`, `export_post`. Afficher en français une ligne par post (source, format, score) et la liste des avertissements. `README.md` : installation (`pip install -e .`), authentification (`ant auth login`, ou variable `ANTHROPIC_API_KEY`), format des annotations (copier la section Entrées de la spec), exemples de commandes.
- [ ] **Step 4: Run all tests** — `pytest -v` → PASS (toute la suite)
- [ ] **Step 5: Commit** — `git commit -m "feat: commande instapick run et mark-posted"`

---

### Task 10: API de l'interface d'annotation

**Files:**
- Create: `instapick/web/__init__.py`, `instapick/web/app.py`; Modify: `instapick/cli.py`, `pyproject.toml` (deps `fastapi`, `uvicorn`, dev `httpx`)
- Test: `tests/test_web_api.py`

**Interfaces:**
- Consumes: `scan_library`, `read_metadata`, `open_image`, `load_annotations`, `annotation_from_dict`, `annotation_to_dict`, `save_annotation`, `History`, `choose_format`, `compute_crop`, `apply_crop`, `auto_params`, `merge`, `retouch.apply`, `cli.run_pipeline`, cache d'analyse de Task 6 (lecture seule : ne jamais appeler Claude depuis ces endpoints, sauf `/api/run`)
- Produces:
  - `web.app.create_app(library: Path, out: Path, client_factory: Callable[[], anthropic.Anthropic | None]) -> FastAPI`. L'index `{id: Path}` est construit au démarrage et reconstruit par `POST /api/rescan`.
  - Endpoints (JSON en snake_case) :
    - `GET /api/photos` → `[{id, relpath, taken_at, width, height, post, annotated: bool, posted: bool}]` triés par `taken_at` puis `relpath`
    - `GET /api/photos/{id}` → `{id, relpath, meta: {taken_at, gps, camera, lens, focal_mm, iso, rating, keywords}, annotation: annotation_to_dict(...), analysis: dict | null, auto_retouch: asdict(auto_params(img))}`
    - `GET /api/photos/{id}/thumb` → JPEG, côté long 400 px (mis en cache dans `.instapick/thumbs/<id>.jpg`)
    - `GET /api/photos/{id}/full` → JPEG, côté long 1600 px, redressé EXIF
    - `GET /api/photos/{id}/crop?format=&fx=&fy=` → `{format, box: [l, t, r, b], width, height}` en pixels de l'image redressée ; `format` absent = `choose_format(...)`
    - `GET /api/photos/{id}/preview?format=&fx=&fy=&exposure=&contrast=&saturation=&warmth=&sharpen=&auto_level=` → JPEG final (recadrage + retouche), paramètres absents = auto
    - `PUT /api/photos/{id}/annotation` corps = dict d'annotation → 200 + annotation enregistrée, ou 422 `{errors: [...]}` sans rien écrire
    - `POST /api/run` corps `{count: int = 3, no_ai: bool = false}` → `{posts: [chemins]}`
    - `POST /api/rescan` → `{count: int}`
    - `GET /` et `/static/*` → fichiers de `instapick/web/static/`
  - CLI : `instapick annotate BANQUE [--port 8765] [--out DOSSIER] [--no-browser]` → `uvicorn.run(app, host="127.0.0.1", port=port)` après `webbrowser.open(f"http://127.0.0.1:{port}/")` (sauf `--no-browser`).

- [ ] **Step 1: Write the failing tests**

```python
@pytest.fixture
def api(tmp_path, make_photo):
    make_photo("lib/a.jpg", size=(4000, 3000), color="noise"); make_photo("lib/sub/b.jpg", size=(3000, 4000), color="noise")
    return TestClient(create_app(tmp_path / "lib", tmp_path / "out", lambda: None))

def ids(api): return {p["relpath"]: p["id"] for p in api.get("/api/photos").json()}

def test_list_photos(api):
    assert set(ids(api)) == {"a.jpg", "sub/b.jpg"}

def test_put_annotation_writes_sidecar_and_updates_list(api, tmp_path):
    i = ids(api)["a.jpg"]
    r = api.put(f"/api/photos/{i}/annotation", json={"post": "must", "format": "square", "focus": [0.8, 0.5]})
    assert r.status_code == 200 and (tmp_path / "lib/a.jpg.yaml").exists()
    row = next(p for p in api.get("/api/photos").json() if p["id"] == i)
    assert row["annotated"] and row["post"] == "must"
    assert api.get(f"/api/photos/{i}").json()["annotation"]["focus"] == [0.8, 0.5]

def test_invalid_annotation_is_422_and_writes_nothing(api, tmp_path):
    r = api.put(f"/api/photos/{ids(api)['a.jpg']}/annotation", json={"format": "panorama"})
    assert r.status_code == 422 and "panorama" in str(r.json()) and not (tmp_path / "lib/a.jpg.yaml").exists()

def test_unknown_or_traversal_id_is_404(api):
    for bad in ("0000000000000000", "..%2F..%2Fetc%2Fpasswd", "../a.jpg"):
        assert api.get(f"/api/photos/{bad}/full").status_code == 404
        assert api.put(f"/api/photos/{bad}/annotation", json={}).status_code == 404

def test_crop_follows_focus_and_preview_has_target_size(api):
    i = ids(api)["a.jpg"]
    assert api.get(f"/api/photos/{i}/crop", params={"format": "square", "fx": 1.0, "fy": 0.5}).json()["box"] == [1000, 0, 4000, 3000]
    img = Image.open(io.BytesIO(api.get(f"/api/photos/{i}/preview", params={"format": "portrait"}).content))
    assert img.size == (1080, 1350)

def test_thumb_is_small(api):
    img = Image.open(io.BytesIO(api.get(f"/api/photos/{ids(api)['sub/b.jpg']}/thumb").content))
    assert max(img.size) <= 400

def test_run_endpoint_exports_posts(api, tmp_path):
    assert len(api.post("/api/run", json={"count": 1, "no_ai": True}).json()["posts"]) == 1
    assert any((tmp_path / "out").iterdir())

def test_annotate_command_binds_localhost(monkeypatch, tmp_path):
    seen = {}
    monkeypatch.setattr("uvicorn.run", lambda app, host, port: seen.update(host=host, port=port))
    (tmp_path / "lib").mkdir()
    assert main(["annotate", str(tmp_path / "lib"), "--no-browser"]) == 0
    assert seen == {"host": "127.0.0.1", "port": 8765}
```

- [ ] **Step 2: Run tests** — `pytest tests/test_web_api.py -v` → FAIL (ImportError `instapick.web.app`)
- [ ] **Step 3: Implement** `create_app` et la sous-commande `annotate`. L'identifiant est cherché tel quel dans l'index, jamais converti en chemin. Les endpoints image font le travail lourd en `def` (pas `async def`) pour que FastAPI les exécute dans un thread. `analysis` = contenu du fichier de cache de Task 6 s'il existe, sinon `null`. `/api/run` appelle `run_pipeline(library, out, count, None if no_ai else client_factory(), dry_run=False)` puis reconstruit l'index.
- [ ] **Step 4: Run tests** → PASS (8 tests)
- [ ] **Step 5: Commit** — `git add instapick tests pyproject.toml && git commit -m "feat: API locale de l'interface d'annotation"`

---

### Task 11: Page d'annotation

**Files:**
- Create: `instapick/web/static/index.html`, `instapick/web/static/app.js`, `instapick/web/static/style.css`; Modify: `README.md` (section « Annoter mes photos »)
- Test: `tests/test_web_page.py` + vérification manuelle dans le navigateur

**Interfaces:**
- Consumes: uniquement les endpoints de Task 10.
- Produces: la page décrite dans la spec, section « Interface d'annotation ». Identifiants DOM fixés (les tests et la vérification manuelle s'en servent) : `#gallery`, `#filters`, `#detail`, `#photo` (image + `#crop-frame` superposé), `#preview`, `#meta`, `#analysis`, `#post-buttons`, `#format-buttons`, `#retouch` (un `input[type=range]` par champ de `RetouchParams`, plus une case `auto_level`), `#caption`, `#tags`, `#location`, `#save`, `#run`, `#status`.

- [ ] **Step 1: Write the failing test**

```python
def test_page_and_assets_are_served(api):
    html = api.get("/").text
    for el in ("gallery", "filters", "detail", "photo", "crop-frame", "preview", "retouch", "caption", "tags", "location", "save", "run"):
        assert f'id="{el}"' in html
    assert api.get("/static/app.js").status_code == 200 and api.get("/static/style.css").status_code == 200
    assert 'lang="fr"' in html
```

(réutiliser la fixture `api` de Task 10 en la déplaçant dans `tests/conftest.py`)

- [ ] **Step 2: Run test** — `pytest tests/test_web_page.py -v` → FAIL (404 sur `/`)
- [ ] **Step 3: Implement** la page. Comportements à respecter :
  - Clic sur `#photo` → `focus = [x / largeur affichée, y / hauteur affichée]` ; le cadre `#crop-frame` est redessiné depuis `GET /crop` (mise à l'échelle box → pixels affichés).
  - Tout changement de format, focus ou curseur rafraîchit `#preview` via `GET /preview` avec un délai anti-rebond de 300 ms.
  - Les curseurs démarrent sur la valeur de l'annotation, sinon sur `auto_retouch` ; seules les valeurs modifiées par l'utilisateur partent dans `retouch` à l'enregistrement. Bouton « Réinitialiser » = retour à l'auto.
  - Quitter une fiche modifiée sans enregistrer → enregistrement automatique (pas de boîte de dialogue).
  - Erreur 422 → messages affichés dans `#status`, rien d'autre ne change.
  - Raccourcis clavier de la spec, inactifs quand le focus est dans un champ texte.
  - `#run` demande le nombre de posts et la case « sans IA » dans un petit formulaire en ligne, puis liste les dossiers créés dans `#status`.
- [ ] **Step 4: Run test** → `pytest tests/test_web_page.py -v` → PASS
- [ ] **Step 5: Vérifier dans le navigateur** — `instapick annotate tests/sample-library --no-browser` (créer `tests/sample-library/` avec 3 petites photos libres de droits ou générées, dont une verticale avec orientation EXIF 6), ouvrir `http://127.0.0.1:8765/`, puis vérifier : la galerie affiche les 3 vignettes à l'endroit ; un clic dans l'image déplace le cadre ; un curseur d'exposition change l'aperçu ; `Ctrl+S` crée le `.yaml` voisin ; la galerie montre le badge « annotée » ; « Préparer les posts » sans IA crée les dossiers.
- [ ] **Step 6: Run full suite** — `pytest -v` → PASS
- [ ] **Step 7: Commit** — `git add instapick tests README.md && git commit -m "feat: page d'annotation dans le navigateur"`

