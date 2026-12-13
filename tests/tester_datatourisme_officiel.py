#!/usr/bin/env python3
"""DATAtourisme de secours (13/12/2026) : quand data.cquest.org ne répond plus, le robot lit le fichier officiel de
data.gouv.fr. Sans réseau ; les vrais fichiers du dépôt ne sont jamais modifiés (le robot est copié dans un dossier
temporaire)."""
import csv, json, os, pathlib, shutil, sys, tempfile, time, types
from datetime import datetime, timedelta

ICI = pathlib.Path(__file__).resolve()
FEED = pathlib.Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ICI.parents[1]
TMP = pathlib.Path(tempfile.mkdtemp(prefix="vivyo-dt-"))
COPIE = TMP / "events-feed"
(COPIE / "fr" / "cache").mkdir(parents=True)
for f in FEED.glob("*.py"):
    shutil.copy2(f, COPIE / f.name)
for f in ("robot_fr.py", "photos_google_fr.py", "villes.json", "departements.json"):
    shutil.copy2(FEED / "fr" / f, COPIE / "fr" / f)
sys.path.insert(0, str(COPIE / "fr"))
sys.path.insert(0, str(COPIE))
import robot_fr as R   # noqa: E402

ok = ko = 0


def verif(nom, cond):
    global ok, ko
    print(("OK   " if cond else "ÉCHEC ") + nom)
    ok, ko = ok + bool(cond), ko + (not cond)


maintenant = datetime.now(R.PARIS_TZ).replace(tzinfo=None, microsecond=0)
horizon = maintenant + timedelta(days=60)
J = lambda n: (maintenant + timedelta(days=n)).date().isoformat()
U = lambda i: f"0000000{i}-fce6-369b-b553-c8474656e14b"
AFFICHE = "https://cdt66.tourinsoft.com/upload/affiche.jpg"


def ancien(i, **kw):
    e = {"id": "dt-" + U(i), "title": f"Fête {i}", "category": "concert", "venue": "Salle connue", "city": "Rodez",
         "lat": 44.35, "lon": 2.57, "start": J(5) + "T20:30:00", "end": J(5) + "T23:00:00", "image": AFFICHE,
         "image_credit": "Mairie", "url": "https://www.rodez-tourisme.fr/x", "price_from": 8.0, "free": None,
         "hours": "À 20 h 30", "source": "DATAtourisme (offices de tourisme)", "summary": "s", "audience": [], "tags": []}
    e.update(kw)
    return e


(COPIE / "fr" / "villes" / "rodez").mkdir(parents=True)
(COPIE / "fr" / "departements" / "50").mkdir(parents=True)
(COPIE / "fr" / "villes" / "rodez" / "events.json").write_text(json.dumps({"events": [
    ancien(1), ancien(2, image_lieu=True, hours=None), ancien(7, title="Retiré par l'office")]}), encoding="utf-8")
(COPIE / "fr" / "departements" / "50" / "events.json").write_text(json.dumps({"events": [
    ancien(8, title="Manche à venir", lat=49.67, lon=-1.26), ancien(9, title="Manche passé", lat=49.67, lon=-1.26,
                                                                      start=J(-9) + "T10:00:00", end=J(-9) + "T23:00:00")]}), encoding="utf-8")

COLS = ["Nom_du_POI", "Categories_de_POI", "Latitude", "Longitude", "Adresse_postale", "Code_postal_et_commune",
        "Periodes_regroupees", "Contacts_du_POI", "Description", "URI_ID_du_POI"]
C = "https://www.datatourisme.fr/ontology/core#"


def ligne(i, titre=None, types_=C + "MusicEvent|http://schema.org/Event", periode=None, adresse="Château de la Tour 1 rue Haute",
          contacts="#https://www.rodez-tourisme.fr/agenda", lat="44.35", lon="2.57"):
    return [titre or f"Fête {i}", types_, lat, lon, adresse, "12000#Rodez", periode or f"{J(5)}<->{J(5)}", contacts, "Une fête.",
            f"https://data.datatourisme.fr/10/{U(i)}"]


lignes = [ligne(1), ligne(1), ligne(2), ligne(3, contacts="#https://casino-bidon.example/promo", adresse="12 rue des Lilas"),
          ligne(4, titre="Marché hebdomadaire", types_=C + "Market"), ligne(5, periode=f"{J(1)}<->{J(120)}"),
          ligne(6, lat="abc"), ligne(9, titre="<" * 200_000, lat="inf"), ligne(9, lat="nan")]
source = TMP / "source.csv"


def ecrire(entetes, donnees):
    with open(source, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(entetes)
        w.writerows(donnees)


_run = R.subprocess.run
R.DT_FICHIER, R.DT_CSV = TMP / "dt.json.gz", TMP / "dt.csv"
R.DT_CSV_MIN_LIGNES = 3
appels = []


def faux_run(cmd, **kw):
    if cmd and cmd[0] == "curl" and cmd[-1] in (R.DT_URL, R.DT_CSV_URL):
        appels.append(cmd)
        if cmd[-1] == R.DT_URL:
            return types.SimpleNamespace(returncode=7, stdout=b"", stderr=b"")
        R.DT_CSV.write_bytes(source.read_bytes() + b"\n" * 10_000_001)    # le robot refuse moins de 10 Mo
        return types.SimpleNamespace(returncode=0, stdout=b"", stderr=b"")
    return _run(cmd, **kw)


R.subprocess.run = faux_run
ecrire(COLS, lignes)
evs, ecartes, sans = R.datatourisme([R.FRANCE], maintenant, horizon)
par = {e["title"]: e for e in evs}
verif("le fichier complet en panne : le fichier officiel prend le relais", len(appels) == 2 and "Fête 1" in par)
verif("téléchargement : https seulement, redirections en https seulement, taille bornée",
      all("=https" in c and "--proto-redir" in c and "--max-filesize" in c for c in appels))
verif("une ligne en double ne fait qu'un événement", sum(e["title"] == "Fête 1" for e in evs) == 1)
f1 = par.get("Fête 1", {})
verif("une fiche déjà publiée garde son affiche, son prix, son heure et sa salle",
      f1.get("_images") == [AFFICHE] and f1.get("price_from") == 8.0 and f1.get("start", "").endswith("20:30:00")
      and f1.get("hours") == "À 20 h 30" and f1.get("venue") == "Salle connue")
verif("la photo d'un lieu n'est pas reprise comme affiche", par.get("Fête 2", {}).get("_images") == [])
f3 = par.get("Fête 3", {})
verif("un lien vers un site quelconque n'est pas publié ; une rue n'est pas un nom de salle",
      f3.get("url") is None and f3.get("venue") == "Rodez")
verif("heure inconnue : pas de « 10 h » inventé", f3.get("hours", "").startswith("Heure non précisée"))
verif("marché ordinaire écarté, période de 4 mois écartée, coordonnées illisibles sautées",
      "Marché hebdomadaire" not in par and "Fête 5" not in par and "Fête 6" not in par and ecartes == 1)
verif("zone absente du fichier (la Manche) : la fiche à venir reste, avec son département",
      par.get("Manche à venir", {}).get("_dep") == "50" and "Manche passé" not in par)
verif("zone couverte : une fiche retirée par l'office n'est pas ressuscitée", "Retiré par l'office" not in par)
verif("nom de salle en tête d'adresse", R._dt_salle("Château de la Tour 1 rue Haute") == "Château de la Tour"
      and R._dt_salle("Place du Breuil Théâtre") is None and R._dt_salle("") is None)


verif("une heure déjà publiée sans libellé (date unique) est gardée",
      par.get("Fête 2", {}).get("start", "").endswith("20:30:00") and par["Fête 2"]["hours"] is None)
debut_ = time.time()
R.texte("<" * 100_000, 200)
verif("un champ rempli de « < » ne bloque pas le robot", time.time() - debut_ < 1)


def refuse(entetes, donnees):
    ecrire(entetes, donnees)
    try:
        R.datatourisme([R.FRANCE], maintenant, horizon)
        return False
    except RuntimeError:
        return True


verif("colonnes changées : erreur (le passage précédent est gardé)", refuse(COLS[:-1] + ["Autre"], lignes))
verif("fichier tronqué : erreur (le passage précédent est gardé)", refuse(COLS, lignes[:1]))
R.DT_CSV_RETROUVES = (2, 0.7)
verif("fichier qui a perdu les fiches d'avant : erreur (le passage précédent est gardé)",
      refuse(COLS, [ligne(3), ligne(4), ligne(5), ligne(1)]))
R.DT_CSV_RETROUVES = (500, 0.7)
R.DT_CSV_MAX_FICHES = 2
verif("fichier anormalement gros : erreur", refuse(COLS, [ligne(1), ligne(2), ligne(3)]))
R.DT_CSV_MAX_FICHES = 100_000


def vieux_complet(cmd, **kw):
    if cmd and cmd[0] == "curl" and cmd[-1] == R.DT_URL:
        R.DT_FICHIER.write_bytes(b"\0" * 10_000_001)
        os.utime(R.DT_FICHIER, (time.time() - 9 * 86400,) * 2)
        return types.SimpleNamespace(returncode=0, stdout=b"", stderr=b"")
    return faux_run(cmd, **kw)


R.subprocess.run = vieux_complet
ecrire(COLS, lignes)
evs, _, _ = R.datatourisme([R.FRANCE], maintenant, horizon)
verif("fichier complet figé depuis 9 jours : le fichier officiel prend le relais", any(e["title"] == "Fête 1" for e in evs))

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{ok} OK, {ko} échec(s)")
sys.exit(1 if ko else 0)
