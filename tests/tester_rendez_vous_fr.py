#!/usr/bin/env python3
"""Rendez-vous réguliers des villes françaises (fr/rendez_vous.json, 14/12/2026) : python3 tests/tester_rendez_vous_fr.py [dossier]
Sans réseau ; les vrais fichiers du dépôt ne sont jamais modifiés (le robot est copié dans un dossier temporaire)."""
import json, pathlib, shutil, sys, tempfile
from datetime import date, datetime, timedelta

ICI = pathlib.Path(__file__).resolve()
FEED = pathlib.Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ICI.parents[1]
TMP = pathlib.Path(tempfile.mkdtemp(prefix="vivyo-rdv-"))
COPIE = TMP / "events-feed"
(COPIE / "fr" / "cache").mkdir(parents=True)
for f in FEED.glob("*.py"):
    shutil.copy2(f, COPIE / f.name)
for f in ("robot_fr.py", "photos_google_fr.py", "villes.json", "departements.json", "rendez_vous.json"):
    shutil.copy2(FEED / "fr" / f, COPIE / "fr" / f)
sys.path.insert(0, str(COPIE / "fr"))
sys.path.insert(0, str(COPIE))
import robot_fr as R   # noqa: E402

ok = ko = 0


def verif(nom, cond):
    global ok, ko
    if not cond:
        print("ÉCHEC " + nom)
    ok, ko = ok + bool(cond), ko + (not cond)


maintenant = datetime(2026, 12, 14, 9, 0)
horizon = maintenant + timedelta(days=R.HORIZON_JOURS)
VRAI = json.loads((FEED / "fr" / "rendez_vous.json").read_text(encoding="utf-8"))["events"]

# 1) le vrai fichier
avant = R.be.TODAY
evs = R.rendez_vous_fr(maintenant, horizon)
verif("be.TODAY remis comme avant", R.be.TODAY == avant)
verif("des séances à venir", len(evs) > 100)
verif("identifiants uniques", len({e["id"] for e in evs}) == len(evs))
verif("toutes dans les 60 jours", all(maintenant.isoformat() <= e["end"] and e["start"] <= horizon.isoformat() for e in evs))
verif("liens https", all(str(e["url"]).startswith("https://") for e in VRAI))
verif("pas de rendez-vous hebdomadaire au-delà du 14/03/2027", all(e["until"] <= "2027-03-14" for e in VRAI if e.get("recurrence")))
verif("jamais plus de 3 semaines publiées d'avance", all(e.get("weeks") == 3 for e in VRAI if e.get("recurrence")))
propres = [R.propre(dict(e)) for e in evs]
verif("chaque séance passe le contrôle des fichiers de l'app (propre)", all(propres))
CHAMPS_APP = {"id", "title", "category", "venue", "city", "lat", "lon", "start", "end", "image", "url", "page_url", "summary",
              "price_from", "free", "hours", "audience", "tags", "source"}
verif("mêmes champs que les événements français existants", all(CHAMPS_APP <= set(p) for p in propres if p))
verif("aucun champ interne publié", not any(k.startswith("_") or k in ("until", "pauses", "weeks", "recurrence")
                                            for p in propres if p for k in p))
villes = R.villes()
hors = [e["id"] for e in evs if not R.villes_dans_le_rayon(e["lat"], e["lon"], villes)]
verif(f"chaque séance tombe dans une ville ouverte ({hors[:3]})", not hors)
verif("source citée", all(e["source"] == R.RDV_SOURCE for e in evs))
verif("le blind test des Ninkasi : un par salle, jamais fusionnés",
      len({e["venue"] for e in evs if "Blind test du lundi au Ninkasi" in e["title"] and e["start"][:10] == "2026-12-21"}) >= 7)

# 2) dépliage d'un rendez-vous de chaque semaine
base = {"id": "rdv-karaoke-test", "title": "Karaoké du jeudi", "category": "party", "venue": "Bar test", "city": "Lille",
        "lat": 50.6372, "lon": 3.0633, "start": "2026-12-17T21:00:00", "end": "2026-12-18T01:00:00",
        "url": "https://exemple.fr/", "recurrence": "weekly:thursday", "weeks": 3, "until": "2027-03-14",
        "pauses": [["2026-12-24", "2026-12-24"]], "address": "1 rue Test, 59000 Lille"}


def avec(*fiches, nom="rendez_vous.json"):
    R.RDV_FILE.write_text(json.dumps({"events": list(fiches)}), encoding="utf-8")
    return R.rendez_vous_fr(maintenant, horizon)


o = avec(base)
verif("3 jeudis, 24/12 sauté", [e["start"][:10] for e in o] == ["2026-12-17", "2026-12-31"])
verif("identifiant par date", o[0]["id"] == "rdv-karaoke-test-2026-12-17")
verif("soirée qui finit le lendemain", o[0]["end"] == "2026-12-18T01:00:00")
verif("département tiré du code postal", o[0]["_dep"] == "59")
verif("« until » arrête", [e["start"][:10] for e in avec(dict(base, until="2026-12-17"))] == ["2026-12-17"])
verif("date écrite sans « recurrence »", len(avec({k: v for k, v in base.items() if k not in ("recurrence", "weeks", "until", "pauses")})) == 1)
verif("date passée ignorée", avec({**{k: v for k, v in base.items() if k != "recurrence"}, "start": "2026-12-01T21:00:00",
                                    "end": "2026-12-01T23:00:00"}) == [])
verif("au-delà de 60 jours ignorée", avec({**{k: v for k, v in base.items() if k != "recurrence"}, "start": "2027-03-01T21:00:00",
                                            "end": "2027-03-01T23:00:00"}) == [])

# 3) une fiche cassée n'arrête pas les autres
casses = [dict(base, id="pas-rdv"), dict(base, id="rdv-x1", lat="nord"), dict(base, id="rdv-x2", start="hier"),
          dict(base, id="rdv-x3", recurrence="weekly:funday"), dict(base, id="rdv-x4", end="2026-12-20T01:00:00"),
          dict(base, id="rdv-x5", pauses=[["2027-01-31", "2026-12-19"]]), dict(base, id="rdv-x6", title=""),
          dict(base, id="rdv-x7", weeks="beaucoup"), "pas une fiche", None, 42,
          dict(base, id="rdv-x8", start="2026-12-17T21:00:00+01:00", end="2026-12-18T01:00:00+01:00")]
o = avec(*casses, dict(base, id="rdv-bon"))
verif(f"seule la bonne fiche reste ({sorted({e['id'][:8] for e in o})})", {e["id"].rsplit("-", 3)[0] for e in o} == {"rdv-bon"})
verif("piège dans le titre : pas un événement", avec(dict(base, title="Gagnez un iPhone, appelez le 06 12 34 56 78")) == []
      or not any(R.propre(dict(e)) for e in avec(dict(base, title="Gagnez un iPhone, appelez le 06 12 34 56 78"))))
verif("lien javascript: refusé par propre", R.propre(dict(avec(dict(base, url="javascript:alert(1)"))[0]))["url"] is None)
verif("catégorie inconnue → culture", avec(dict(base, category="bidon"))[0]["category"] == "culture")
verif("au plus RDV_MAX fiches lues", len(avec(*[dict(base, id=f"rdv-num{i}", weeks=1) for i in range(R.RDV_MAX + 50)])) == R.RDV_MAX)

# 4) fichier absent : rien ; illisible : erreur (le passage précédent est gardé par ecrire_zone)
R.RDV_FILE.write_text("{ pas du json", encoding="utf-8")
try:
    R.rendez_vous_fr(maintenant, horizon)
    verif("fichier illisible : erreur", False)
except Exception:
    verif("fichier illisible : erreur", True)
R.RDV_FILE.write_text(json.dumps({"events": "rien"}), encoding="utf-8")
try:
    R.rendez_vous_fr(maintenant, horizon)
    verif("« events » qui n'est pas une liste : erreur", False)
except Exception:
    verif("« events » qui n'est pas une liste : erreur", True)
R.RDV_FILE.unlink()
verif("fichier absent : rien", R.rendez_vous_fr(maintenant, horizon) == [])
verif("be.TODAY remis même après une erreur", R.be.TODAY == avant)

# 5) pas de doublon avec une autre source
e = {"id": "rdv-a", "title": "Blind test du lundi au Ninkasi Gerland", "lat": 45.73, "lon": 4.83, "start": "2026-12-21T20:30:00",
     "end": "2026-12-21T23:30:00", "source": R.RDV_SOURCE}
autre = {"id": "oa-1", "title": "Crazy Blind Test", "lat": 45.7305, "lon": 4.8302, "start": "2026-12-21T20:30:00",
         "end": "2026-12-21T23:00:00", "source": "OpenAgenda (Ninkasi)"}
verif("même soir, même salle, titre proche : déjà publié", R.rdv_deja_publie(e, [autre]))
verif("autre soir : pas un doublon", not R.rdv_deja_publie(e, [dict(autre, start="2026-12-22T20:30:00")]))
verif("même salle, autre spectacle : pas un doublon", not R.rdv_deja_publie(e, [dict(autre, title="Concert de Noël")]))
verif("autre salle à 2 km : pas un doublon", not R.rdv_deja_publie(e, [dict(autre, lat=45.75)]))
verif("un autre rendez-vous ne compte pas", not R.rdv_deja_publie(e, [dict(autre, source=R.RDV_SOURCE)]))
verif("fiche abîmée ignorée", not R.rdv_deja_publie(e, [{"title": "x"}, None, dict(autre, lat="?")]))

# 6) rendez-vous en panne : ceux du passage précédent restent
dossier = R.FR / "villes" / "test-rdv"
dossier.mkdir(parents=True)
garde = {"id": "rdv-vieux-2026-12-17", "title": "Jam du jeudi", "category": "concert", "venue": "Bar", "city": "Lille",
         "lat": 50.6372, "lon": 3.0633, "start": "2026-12-17T21:00:00", "end": "2026-12-17T23:00:00", "image": None,
         "url": "https://exemple.fr/", "page_url": None, "summary": "s", "price_from": None, "free": None, "hours": None,
         "audience": [], "tags": [], "source": R.RDV_SOURCE}
(dossier / "events.json").write_text(json.dumps({"events": [garde]}), encoding="utf-8")
r = R.ecrire_zone(dossier, "Test", [], {R.RDV_SOURCE}, [], maintenant)
verif("panne : la séance du passage précédent reste", r and [e["id"] for e in r[0]] == ["rdv-vieux-2026-12-17"])

# 7) agendas WordPress des salles (fr/agendas_wordpress.json), sans réseau
shutil.copy2(FEED / "fr" / "agendas_wordpress.json", COPIE / "fr" / "agendas_wordpress.json")
cfg = json.loads((COPIE / "fr" / "agendas_wordpress.json").read_text(encoding="utf-8"))["agendas"]
verif("agendas : liens https, positions en France", all(s["url"].startswith("https://") and R._en_france((s["lat"], s["lon"])) for s in cfg))
verif("agendas : chacun près d'une ville ouverte", all(R.villes_dans_le_rayon(s["lat"], s["lon"], villes) for s in cfg))
R.WP_FR_FILE.write_text(json.dumps({"agendas": [
    {"name": "Bar test (Lille)", "url": "https://bar.example", "city": "Lille", "venue": "Bar test", "lat": 50.63, "lon": 3.06, "dep": "59"},
    {"name": "Bar cassé (Lille)", "url": "https://casse.example", "city": "Lille", "venue": "Bar cassé", "lat": 50.63, "lon": 3.06},
    {"name": "Pas https", "url": "http://x.example", "city": "Lille", "venue": "X", "lat": 50.63, "lon": 3.06},
    {"name": "Hors de France", "url": "https://y.example", "city": "Liège", "venue": "Y", "lat": 50.63, "lon": 5.57}]}), encoding="utf-8")
lus = []


def faux_fetch(url, timeout=30):
    lus.append(url)
    if "casse" in url:
        return "<html>Accès refusé</html>"
    return json.dumps({"events": [
        {"title": "Karaoké du jeudi", "start_date": "2026-12-17 21:00:00", "end_date": "2026-12-17 23:59:00",
         "url": "https://bar.example/e/1", "venue": {"venue": "Bar test", "geo_lat": 43.6, "geo_lng": 1.44}},
        {"title": "Le flocon qui apprit à briller", "start_date": "2026-12-19 15:00:00", "end_date": "2026-12-19 16:00:00",
         "categories": [{"name": "Jeune public"}]},
        {"title": "Concert de mars", "start_date": "2027-03-30 20:00:00", "end_date": "2027-03-30 23:00:00"}]})


R.be.fetch = faux_fetch
evs, pannes = R.agendas_wordpress_fr(maintenant, horizon)
verif("agendas : seuls les agendas https en France sont lus", sorted(u.split("/")[2] for u in lus) == ["bar.example", "casse.example"])
verif("agendas : le karaoké est gardé, au lieu de l'agenda (la position du site à 800 km est ignorée)",
      [(e["title"], e["lat"], e["lon"]) for e in evs] == [("Karaoké du jeudi", 50.63, 3.06)])
verif("agendas : département du lieu", evs and evs[0]["_dep"] == "59")
verif("agendas : spectacle jeune public et date au-delà de 60 jours écartés", len(evs) == 1)
verif("agendas : l'agenda illisible est en panne (ses dates d'avant restent)", pannes == {"Bar cassé (Lille)"})
verif("agendas : l'affiche passe par le contrôle des images", evs and evs[0]["image"] is None and evs[0]["_images"] == [])
verif("agendas : chaque séance passe propre", all(R.propre(dict(e)) for e in evs))
R.WP_FR_FILE.write_text("{ cassé", encoding="utf-8")
verif("agendas : fichier illisible → rien, sans planter", R.agendas_wordpress_fr(maintenant, horizon) == ([], set()))

shutil.rmtree(TMP, ignore_errors=True)
print(f"{ok}/{ok + ko} contrôles OK")
sys.exit(1 if ko else 0)
