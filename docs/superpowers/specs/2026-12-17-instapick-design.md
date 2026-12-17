# Instapick — spec (v1)

> Rédigée à partir de l'objectif du projet, mise à jour le 2026-12-17 avec les réponses de Rémy : code hébergé sur GitHub, annotation dans l'application, photos iCloud copiées sur le PC. Les points marqués **[hypothèse]** restent à valider.

## Objectif
Un outil (ligne de commande + interface web locale) qui parcourt une banque de photos fournie par Rémy, choisit lesquelles poster sur Instagram, les recadre, applique des retouches automatiques, et prépare un dossier « prêt à poster » par photo (image + légende). Les annotations de Rémy et les métadonnées des photos guident chaque étape.

## Entrées
- **Banque de photos** : un dossier sur le PC Windows de Rémy (récursif), dans lequel il copie ses photos iCloud. Formats : JPEG, PNG, HEIC (format natif iPhone). Les fichiers `.MOV` des Live Photos et `.AAE` (retouches Photos d'Apple) sont ignorés. Un fichier iCloud non téléchargé (simple raccourci « à la demande ») est illisible : il est ignoré avec un avertissement.
- **Métadonnées lues** : date de prise de vue, GPS, appareil, objectif, focale, ISO, orientation EXIF, mots-clés XMP (`dc:subject`), note XMP (`xmp:Rating` 0–5), titre/description.
- **Annotations** (optionnelles) : saisies dans l'interface d'annotation (voir plus bas). Elles sont enregistrées dans un fichier voisin `photo.jpg.yaml`, qui reste modifiable à la main ; un fichier `annotations.yaml` à la racine (clé = chemin relatif) est aussi lu, et le fichier voisin l'emporte. Champs :
  - `post`: `must` | `never`
  - `format`: `portrait` | `square` | `landscape` | `story`
  - `focus`: `[x, y]` point d'intérêt, coordonnées normalisées 0–1 (origine en haut à gauche, après rotation EXIF)
  - `retouch`: surcharges de retouche (`exposure`, `contrast`, `saturation`, `warmth`, `sharpen`, `auto_level`)
  - `caption`: idée ou texte de légende
  - `tags`: liste de hashtags/mots-clés
  - `location`: nom de lieu en clair

## Interface d'annotation
`instapick annotate BANQUE` démarre un petit serveur web local (adresse `127.0.0.1` uniquement, port 8765 par défaut) et ouvre le navigateur. Tout est en français.
- **Galerie** : vignettes de toute la banque, avec un badge par état (à poster, à ne pas poster, annotée, déjà postée) et des filtres sur ces états.
- **Fiche photo** : grande image avec le cadre de recadrage dessiné par-dessus ; un clic sur l'image place le point d'intérêt (`focus`). À côté : métadonnées (date, lieu GPS, appareil, objectif, note), analyse Claude si elle existe déjà.
- **Réglages** : boutons À poster / Ne pas poster / Auto ; choix du format (portrait, carré, paysage, story) ; curseurs de retouche (exposition, contraste, saturation, chaleur, netteté, niveaux auto) avec aperçu final 1080 px mis à jour en direct ; champs légende, hashtags, lieu ; bouton Enregistrer.
- **Navigation au clavier** : ←/→ photo précédente/suivante, `M` à poster, `N` ne pas poster, `A` auto, `1`–`4` format, `Ctrl+S` enregistrer.
- **Bouton « Préparer les posts »** : lance la sélection et l'export (nombre de posts, avec ou sans IA) et affiche les dossiers créés.

## Traitement
1. **Analyse** de chaque photo : qualité technique (netteté, exposition), empreinte perceptuelle (doublons), et analyse visuelle par Claude (`claude-opus-5-5`) : sujet principal (boîte), note esthétique 0–10, adéquation Instagram 0–10, format conseillé, défauts. Résultats mis en cache par photo. Sans clé API, IA locale gratuite via Ollama (`gemma3:4b` par défaut) si elle est installée ; sinon, ou en cas d'échec : mode dégradé sans IA. Choix forcé avec `--ia {auto,claude,locale,aucune}`.
2. **Sélection** de N photos (`--count`, défaut 3) : `post: never` et photos déjà postées exclues ; `post: must` passent en premier ; sinon classement par score ; un seul exemplaire par groupe de quasi-doublons.
3. **Recadrage** aux formats Instagram : portrait 4:5 (1080×1350), carré 1:1 (1080×1080), paysage 1.91:1 (1080×566), story 9:16 (1080×1920). Centrage : `focus` de l'annotation, sinon sujet détecté par Claude, sinon centre.
4. **Retouche automatique** légère (niveaux, exposition, contraste, saturation, balance, netteté), surchargeable par l'annotation.
5. **Légende** en français générée par Claude à partir de l'analyse, des métadonnées (date, lieu) et des annotations ; hashtags inclus.
6. **Export** : un dossier par post avec `image.jpg` (sRGB, qualité 92, **sans aucune métadonnée EXIF/GPS**), `caption.txt`, `post.json` (source, format, recadrage, retouches, scores).
7. **Historique** : `instapick mark-posted <dossier>` enregistre la photo comme postée pour ne plus la reproposer.

## Hébergement
Code dans un dépôt GitHub privé `instapick`. Les photos, le dossier d'état `.instapick/` et les posts exportés ne sont jamais versionnés (`.gitignore`).

## Hors périmètre v1
- Publication automatique sur Instagram (API Graph : compte pro + hébergement d'images requis). **[hypothèse : v2]**
- Carrousels multi-photos. **[hypothèse : v2]**
- Interface autre que l'interface web locale (pas d'application de bureau ni mobile).
- Synchronisation directe avec iCloud : Rémy copie les photos dans le dossier.
