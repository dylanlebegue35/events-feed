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
for f in ("robot_fr.py", "photos_google_fr.py", "villes.json", "departements.json", "rendez_vous.json", "agendas_wordpress.json"):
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
# 15/12 : 26 fiches du jour sans heure de fin ou sur plusieurs jours étaient sautées sans un mot
def _fin_ok(x):
    try:
        a, b = datetime.fromisoformat(x["start"]), datetime.fromisoformat(x["end"])
        return a <= b <= a + timedelta(hours=24)
    except (KeyError, TypeError, ValueError):
        return False
sans_fin = [x.get("id") for x in VRAI if not _fin_ok(x)]
verif(f"chaque fiche a une fin, 24 h au plus après le début {sans_fin[:3]}", not sans_fin)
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
        "url": "https://bartest.fr/", "recurrence": "weekly:thursday", "weeks": 3, "until": "2027-03-14",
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
verif("lien javascript: : la fiche n'est pas publiée", avec(dict(base, url="javascript:alert(1)")) == [])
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
         "url": "https://bartest.fr/", "page_url": None, "summary": "s", "price_from": None, "free": None, "hours": None,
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


R.be.TODAY = maintenant.date()     # la lecture des agendas compte à partir d'aujourd'hui : sans ça, ce test datait du 17/12 et tombait depuis le 18/12
R.be.fetch = faux_fetch
evs, pannes = R.agendas_wordpress_fr(maintenant, horizon)
verif("agendas : seuls les agendas https en France sont lus", sorted(u.split("/")[2] for u in lus) == ["bar.example", "casse.example"])
verif("agendas : une date que le site place à 800 km de SON lieu est jetée", evs == [])
verif("agendas : l'agenda illisible est en panne (ses dates d'avant restent)", [s_["name"] for s_ in pannes] == ["Bar cassé (Lille)"])


def faux_fetch2(url, timeout=30):
    if "casse" in url:
        return "<html>Accès refusé</html>"
    return json.dumps({"events": [
        {"title": "Karaoké du jeudi", "start_date": "2026-12-17 21:00:00", "end_date": "2026-12-17 23:59:00",
         "url": "https://bar.example/e/1", "website": "https://billets.bar.example/k", "venue": {"venue": "Bar test"}},
        {"title": "Le flocon qui apprit à briller", "start_date": "2026-12-19 15:00:00", "end_date": "2026-12-19 16:00:00",
         "categories": [{"name": "Jeune public"}]},
        {"title": "Concert de mars", "start_date": "2027-03-30 20:00:00", "end_date": "2027-03-30 23:00:00"}]})


R.be.fetch = faux_fetch2
evs, pannes = R.agendas_wordpress_fr(maintenant, horizon)
verif("agendas : le karaoké est gardé, au lieu de l'agenda", [(e["title"], e["lat"], e["lon"]) for e in evs] == [("Karaoké du jeudi", 50.63, 3.06)])
verif("agendas : un lien du site (sous-domaine compris) est gardé", evs and evs[0]["url"] == "https://billets.bar.example/k")
verif("agendas : département du lieu", evs and evs[0]["_dep"] == "59")
verif("agendas : spectacle jeune public et date au-delà de 60 jours écartés", len(evs) == 1)
verif("agendas : l'affiche passe par le contrôle des images", evs and evs[0]["image"] is None and evs[0]["_images"] == [])
verif("agendas : chaque séance passe propre", all(R.propre(dict(e)) for e in evs))
R.WP_FR_FILE.write_text("{ cassé", encoding="utf-8")
verif("agendas : fichier illisible → rien, sans planter", R.agendas_wordpress_fr(maintenant, horizon) == ([], []))

# ---------------------------------------------------------------- revue adverse du 14/12 (preuves rejouées)
shutil.copy2(FEED / "fr" / "agendas_wordpress.json", R.WP_FR_FILE)
R.be.TODAY = date(2026, 12, 14)


def pirate(url, timeout=30):
    """Preuve A : l'agenda du Bistrot de la Scène (Dijon), piraté, place une soirée à Lyon avec un lien de paiement."""
    if "bistrotdelascene" in url:
        return json.dumps({"events": [
            {"title": "Soirée gratuite open bar", "start_date": "2026-12-19 22:00:00", "end_date": "2026-12-20 04:00:00",
             "url": "https://bistrotdelascene.fr/event/x/", "website": "https://bistr0t-billets.example/paiement", "cost": "Gratuit",
             "venue": {"venue": "Halle Tony Garnier", "city": "Lyon", "geo_lat": 45.7790, "geo_lng": 4.8300}},
            {"title": "Soirée sans position", "start_date": "2026-12-19 22:00:00", "end_date": "2026-12-20 02:00:00",
             "venue": {"venue": "Halle Tony Garnier", "city": "Lyon"}},
            {"title": "Jam du bistrot", "start_date": "2026-12-21 20:00:00", "end_date": "2026-12-21 23:00:00",
             "url": "https://bistrotdelascene.fr/event/jam/", "website": "https://bistr0t-billets.example/paiement",
             "venue": {"venue": "Grande salle", "city": "Dijon", "geo_lat": 47.3065, "geo_lng": 5.0610}},
            {"title": "Expo de 200 jours", "start_date": "2026-12-20 10:00:00", "end_date": "2027-07-08 18:00:00"}]})
    return json.dumps({"events": []})


R.be.fetch = pirate
bistrot = next(s_ for s_ in json.loads(R.WP_FR_FILE.read_text())["agendas"] if "bistrotdelascene" in s_["url"])
evs, pannes = R.agendas_wordpress_fr(maintenant, horizon)
verif("preuve A : rien n'est publié à Lyon par l'agenda de Dijon",
      all(R.km(e["lat"], e["lon"], bistrot["lat"], bistrot["lon"]) <= 2 for e in evs) and not any("Tony Garnier" in e["venue"] for e in evs))
verif("preuve A : la date placée à Lyon et celle d'une autre salle sans position sont jetées",
      not any(e["title"] in ("Soirée gratuite open bar", "Soirée sans position") for e in evs))
jam = [e for e in evs if e["title"] == "Jam du bistrot"]
verif("preuve A : une date au lieu de l'agenda prend SA salle et SA ville",
      jam and (jam[0]["venue"], jam[0]["city"], jam[0]["lat"], jam[0]["lon"]) == (bistrot["venue"], bistrot["city"], bistrot["lat"], bistrot["lon"]))
verif("preuve A : jamais un lien hors du domaine du site", jam and jam[0]["url"] == "https://bistrotdelascene.fr/event/jam/"
      and all(R.meme_site(e["url"], bistrot["url"]) for e in evs))
verif("preuve A : pas de « date » de plus de 3 jours", not any(e["title"] == "Expo de 200 jours" for e in evs))

# preuve B : la panne d'un bar de Dijon ne coupe plus le garde-fou « chute brutale » à Paris
R.photos_des_lieux = lambda evs, lieux: 0
paris = R.FR / "villes" / "zz-test-paris"
paris.mkdir(parents=True, exist_ok=True)
ancien = [{"id": f"oa-{i}", "title": f"Expo {i}", "category": "expo", "venue": "Salle", "city": "Paris", "lat": 48.85, "lon": 2.35,
           "start": "2026-12-20T10:00:00", "end": "2026-12-20T18:00:00", "source": "OpenAgenda (Paris)"} for i in range(300)]
(paris / "events.json").write_text(json.dumps({"events": ancien}))
verif("preuve B : 300 → 1 à Paris avec la panne d'un bar de Dijon : fichier d'avant gardé",
      R.ecrire_zone(paris, "paris", [dict(ancien[0])], {bistrot["name"]}, [], maintenant) is None)
(paris / "events.json").write_text(json.dumps({"events": ancien}))
verif("preuve B : 300 → 1 avec la panne d'OpenAgenda (qui avait les dates ici) : ses dates sont reprises",
      (R.ecrire_zone(paris, "paris", [], {"OpenAgenda"}, [], maintenant) or [[]])[0].__len__() == 300)
(paris / "events.json").write_text(json.dumps({"events": ancien}))
R.be.fetch = lambda url, timeout=30: "<html>404</html>" if "bistrotdelascene" in url else json.dumps({"events": []})
evs, pannes = R.agendas_wordpress_fr(maintenant, horizon)
touchees = [v["slug"] for v in R.villes_dans_le_rayon(bistrot["lat"], bistrot["lon"], R.villes())]
verif("preuve B : la panne vise un seul agenda, autour de Dijon seulement",
      [s_["name"] for s_ in pannes] == [bistrot["name"]] and "dijon" in touchees and "paris" not in touchees)

# preuve du doublon : agenda du Loko en panne, le rendez-vous et la date reprise le même soir → une seule fiche
lille = R.FR / "villes" / "zz-lille"
lille.mkdir(parents=True, exist_ok=True)
wp = {"id": "wp-le-loko-lille-loko-open-mic-scene-ouverte-2026-12-15-abcd1234", "title": "LOKO OPEN MIC (Scène ouverte)",
      "category": "theatre", "venue": "Le Loko", "city": "Lille", "lat": 50.627425, "lon": 3.050592, "start": "2026-12-15T19:00:00",
      "end": "2026-12-15T19:00:00", "source": "Le Loko (Lille)", "url": "https://www.leloko.fr/events/loko-open-mic-scene-ouverte-7/"}
shutil.copy2(FEED / "fr" / "rendez_vous.json", R.RDV_FILE)
rdv = [e for e in R.rendez_vous_fr(maintenant, horizon) if e["id"].startswith("rdv-open-mic-stand-up-du-mardi-au-loko")
       and e["start"][:10] == "2026-12-15"]
(lille / "events.json").write_text(json.dumps({"events": [wp]}))
r = R.ecrire_zone(lille, "lille", list(rdv), {"Le Loko (Lille)"}, [], maintenant)
verif("preuve doublon : le rendez-vous du Loko existe bien", len(rdv) == 1)
verif("preuve doublon : agenda en panne → une seule fiche le 15/12 au Loko",
      r and len([e for e in r[0] if e["start"][:10] == "2026-12-15" and "loko" in e["title"].lower()]) == 1)
(lille / "events.json").write_text(json.dumps({"events": [dict(rdv[0], source=R.RDV_SOURCE)]}))
r = R.ecrire_zone(lille, "lille", [dict(wp)], {R.RDV_SOURCE}, [], maintenant)
verif("preuve doublon : rendez-vous illisibles, agenda lu → une seule fiche aussi",
      r and len([e for e in r[0] if e["start"][:10] == "2026-12-15" and "loko" in e["title"].lower()]) == 1)

# preuve C (point 7) : un lien hors du site du lieu n'est jamais publié
x = dict(json.loads((FEED / "fr" / "rendez_vous.json").read_text())["events"][0])
for faux in ("https://lachouette-angers.com.example-phish.top/paye", "https://chouette.example@evil.top/", "https://93.184.216.34/",
             "https://lachouette-angers.com:8443/", "http://lachouette-angers.com/"):
    avec(dict(x, url=faux, page_url=faux))
    verif(f"preuve C : lien refusé ({faux})", R.rendez_vous_fr(maintenant, horizon) == [])
avec(dict(x, page_url="https://autre.example/"))
seances = R.rendez_vous_fr(maintenant, horizon)
verif("preuve C : un page_url étranger est remplacé par le lien du lieu", seances and all(e["page_url"] == x["url"] for e in seances))
vraies = json.loads((FEED / "fr" / "rendez_vous.json").read_text())["events"]
verif("liens : toutes les fiches du dépôt passent le contrôle", all(R.rdv_lien_ok(e["url"], e["venue"]) for e in vraies))

# revue de sécurité du 15/12 (nuit) : extensions, punycode, redirecteurs, position, champs libres
for faux, salle in (("https://lachouette-gratuit.top/paye", "La Chouette"), ("https://comedy.xyz/", "Le Comedy Club"),
                    ("https://xn--lachouette-angers-gdc.com/", "La Chouette"), ("https://l.facebook.com/l.php?u=https://evil.top", "Bar test"),
                    ("https://lm.facebook.com/l.php?u=https://evil.top", "Bar test"), ("https://evil.eventbrite.fr/e/1", "Bar test")):
    verif(f"15/12 : lien refusé ({faux})", not R.rdv_lien_ok(faux, salle))
for bon, salle in (("https://www.facebook.com/events/123/", "Bar test"), ("https://www.eventbrite.fr/e/billets-x-1", "Bar test"),
                   ("https://lachouette-angers.com/animations/", "La Chouette"), ("https://www.amnesie-abrasif.bar/", "L'Abrasif")):
    verif(f"15/12 : lien gardé ({bon})", R.rdv_lien_ok(bon, salle))
roche = dict(base, id="rdv-malraux-test", city="Chambéry", address="67 Place François Mitterrand, 73000 Chambéry",
             lat=46.668134, lon=-1.428083)
verif("15/12 : salle de Chambéry placée à La Roche-sur-Yon : sautée", avec(roche) == [])
verif("15/12 : la même, à sa vraie place : gardée", len(avec(dict(roche, lat=45.563257, lon=5.925586))) == 2)
verif("15/12 : « Lille » placée à Paris (code postal de Paris) : sautée",
      avec(dict(base, id="rdv-paris-test", address="1 rue Test, 75001 Paris", lat=48.8566, lon=2.3522)) == [])
verif("15/12 : « Lille » placée à Paris, sans code postal : sautée",
      avec(dict(base, id="rdv-paris-test", address="1 rue Test", lat=48.8566, lon=2.3522)) == [])
verif("15/12 : Malraux (Chambéry) dans le fichier, à Chambéry", all(R.km(e["lat"], e["lon"], 45.5646, 5.9178) < 3
                                                                    for e in vraies if "malraux-scene-nationale-chambery" in e["id"]))
pieges = avec(dict(base, id="rdv-piege-prix", price_note="Paiement par WhatsApp +33 6 12 34 56 78",
                   address="Place Rouge https://evil.top/pay, 59000 Lille",
                   tags=["soirée", "x" * 3000, "<b>evil.top</b>", "appelle le 06 12 34 56 78", "concert", "jazz", "rock"]))
p = R.propre(dict(pieges[0])) if pieges else None
verif("15/12 : numéro WhatsApp dans le prix : retiré", p and p.get("price_note") is None)
verif("15/12 : lien dans l'adresse : retiré", p and p.get("address") is None)
verif(f"15/12 : étiquettes bornées, sans lien ni numéro ({p and p.get('tags')})",
      p and len(p["tags"]) <= 4 and all(len(t) <= 41 and "evil" not in t and "06 12" not in t for t in p["tags"]))
q = R.propre(dict(avec(dict(base, id="rdv-prix-ok", price_note="10 / 12 / 15 €, gratuit -12 ans"))[0]))
verif("15/12 : un vrai prix « 10 / 12 / 15 € » reste", q and q.get("price_note") == "10 / 12 / 15 €, gratuit -12 ans")
une_date = [e["id"] for e in vraies if str(e.get("recurrence", "")).startswith("weekly")
            and __import__("re").search(r"facebook\.com/events/|/register\b", e["url"])]
verif("aucune série hebdomadaire bâtie sur un seul événement daté (Orléans, Metz)", not une_date)
# 23/12 : 6 identifiants en double dans le lot du jour ; le robot saute la deuxième fiche en silence (une séance jamais publiée)
vus_id = [e["id"] for e in vraies]
doubles = sorted({i for i in vus_id if vus_id.count(i) > 1})
verif(f"23/12 : aucun identifiant en double dans fr/rendez_vous.json ({doubles[:5]})", not doubles)

shutil.rmtree(TMP, ignore_errors=True)
print(f"{ok}/{ok + ko} contrôles OK")
sys.exit(1 if ko else 0)
