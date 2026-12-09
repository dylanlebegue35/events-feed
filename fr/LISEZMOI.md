# Vivyo en France (dossier `fr/`)

Préparé à partir du 1/12/2026. **Pas encore dans l'app** : l'app (1.5) est réglée sur la Belgique. Le plan, les coûts, le
tableau d'avancement et ce que l'app devra changer sont dans `REPRISE/13-france.md` (dépôt studio-apps).

## Règle d'or
Rien de ce dossier ne touche la Belgique : le robot France n'écrit que dans `fr/` (contrôlé dans le code et par
`tester_france.py`), son passage GitHub est à part (`.github/workflows/update-fr.yml`, sa propre file `events-feed-fr`), et le
passage belge (`update.yml`) ne se relance pas quand `fr/` change.

## Les fichiers
| Fichier | Rôle | Qui l'écrit |
|---|---|---|
| `villes.json` | Les villes ouvertes (nom, centre, rayons, étape). Ajouter une ville = ajouter une ligne | à la main |
| `robot_fr.py` | Événements : OpenAgenda, Que faire à Paris, DATAtourisme, Pays de la Loire (fichier de la Région, ODbL ; noms des communes dans `communes_pdl.json`), relevé Facebook (`facebook_fr.json`, fait sur le Mac avec `outils/fb_trier_france.py`), Ticketmaster | — |
| `lieux_fr.py` | Lieux : OpenStreetMap, Wikidata, Commons (à relancer à la main, une fois par mois) | — |
| `tableau_fr.py` | Tableau d'avancement (ville, événements, lieux, photos) | — |
| `index.json` | Pour l'app : les villes et l'adresse de leurs fichiers | robot |
| `villes/<ville>/events.json` | Événements à 15 km de la ville (moins de 100 : complétée avec les plus proches jusqu'à 25 km, le rayon par défaut de l'app), **format de `events.json`** | robot, chaque jour |
| `villes/<ville>/places.json` | Lieux de la ville, **format de `places.json`** | `lieux_fr.py` |
| `lieux.json` | Tous les lieux avant découpage (pour relire et comparer) | `lieux_fr.py` |
| `images_refusees.json` | Affiches refusées à la relecture ; débuts de titres sans vraie affiche | à la main |
| `photos_choisies.json` | Photos Wikimedia Commons relues sur planche (9/12) : salles exactes (« noms » + moins de 1 km) et artistes (concerts et spectacles dont le titre est leur nom), pour les événements sans affiche | à la main |
| `lieux_revue.json` | Photos de lieux refusées, lieux exclus, clubs et saunas relus (`clubs_ok`, `saunas_ok`) | à la main |
| `photos_google_fr.py` | Photos Google des lieux sans photo, avec seulement des appels gratuits (« identifiants seulement ») ; GitHub, `.github/workflows/photos-fr.yml`, 4 fois par jour ; refus à la main : `lieux_revue.json` → `google_refusee` | GitHub |
| `rapport.json` | Ce qu'a fait le dernier passage | robot |
| `cache/images.json` | Images déjà vérifiées (gardé dans git : le robot de GitHub repart de zéro sinon) | robot |
| `cache/lieux.json` | Mémoire de `lieux_fr.py` (pas dans git) | `lieux_fr.py` |

## Commandes
```bash
python3 fr/robot_fr.py              # toutes les villes (30 s à 6 min)
python3 fr/robot_fr.py lille        # une seule ville
python3 fr/lieux_fr.py lille        # lieux d'une ville (environ 5 min : OpenStreetMap est lent)
python3 fr/tableau_fr.py            # le tableau pour REPRISE/13-france.md
python3 <studio-apps>/.claude/skills/securite-vivyo/scripts/tester_france.py ~/Vivyo-France/events-feed
```

## À savoir
- Les serveurs OpenStreetMap allemands étaient saturés le 1/12 : `lieux_fr.py` essaie d'abord `overpass.openstreetmap.fr`.
- Chaque nouvelle affiche et chaque nouvelle photo de lieu se relit à l'œil sur planche avant d'ouvrir la France dans l'app.
  Sauf les photos Google des lieux (comme en Belgique : regarder une photo Google est payé) : un échantillon est relu.
- `lieux_fr.py` réutilise les règles belges de `build_lieux_villes.py` (importées) et remplace en mémoire sa lecture des sites
  (`_site_dit`) par une lecture sûre : si on change ces fonctions belges, relancer `tester_france.py`.
