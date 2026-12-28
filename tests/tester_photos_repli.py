#!/usr/bin/env python3
"""« photos_google_publiees » : false = plus aucun lien de photo Google publié (28/12/2026), sans réseau ni clé.

Utilisation : python3 tests/tester_photos_repli.py [dossier d'events-feed]
"""
import json, pathlib, sys, tempfile

FEED = pathlib.Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FEED))
sys.path.insert(0, str(FEED / "fr"))
import build_events as B          # noqa: E402
import photos_google_fr as G      # noqa: E402

ok = ko = 0


def verif(nom, cond):
    global ok, ko
    print(("OK   " if cond else "ÉCHEC ") + nom)
    ok, ko = ok + bool(cond), ko + (not cond)


proxy = json.loads(B.GOOGLE_CONFIG.read_text())["photo_proxy"]
long_, court = proxy + "?ref=places/ChIJabc/photos/xyz", proxy[: -len("/photo")] + "/p/0123456789abcdef"
autre = "https://raw.githubusercontent.com/dylanlebegue35/events-feed/main/posters/a.jpg"
faux = "https://pirate.example/photo?ref=places/ChIJabc/photos/xyz"


def config(valeur):
    f = pathlib.Path(tempfile.mkdtemp()) / "google_places.json"
    c = {"photo_proxy": proxy}
    if valeur is not None:
        c["photos_google_publiees"] = valeur
    f.write_text(json.dumps(c))
    B.GOOGLE_CONFIG = f


config(None)
verif("sans le réglage : publiées (rien ne change)", B.photos_google_publiees())
config(True)
verif("true : publiées", B.photos_google_publiees())
config(False)
verif("false : plus publiées", not B.photos_google_publiees())

entree = [{"id": "1", "image": long_, "image_credit": "X · Google Maps"},
          {"id": "2", "image": court, "image_credit": "Google Maps", "image_lieu": True},
          {"id": "3", "image": autre, "image_credit": "Lieu"},
          {"id": "4", "image": faux}, {"id": "5", "image": None}]
copie = json.dumps(entree)
s = B.sans_photos_google(entree)
verif("lien long retiré avec son crédit", s[0] == {"id": "1", "image": None})
verif("lien court retiré avec crédit et image_lieu", s[1] == {"id": "2", "image": None})
verif("autre photo et son crédit gardés", s[2] == entree[2])
verif("adresse qui imite /photo?ref= laissée telle quelle (pas la nôtre)", s[3] == entree[3])
verif("la liste d'origine n'est pas modifiée", json.dumps(entree) == copie)

# hôtels : les anciennes photos Google partent, les autres restent, aucune n'est remise
data = {"places": [{"id": "h1", "name": "A", "image": long_, "image_credit": "Google Maps"},
                   {"id": "h2", "name": "B", "image": autre, "image_credit": "B"}]}
mem = {"h1": {"nom": "A", "statut": "ok", "ref": "places/ChIJabc/photos/xyz", "seen": "2026-12-27"}}
n = B.appliquer_photos_hebergements(data, mem, set(), proxy)
verif("hôtels : photo Google retirée", n == 0 and "image" not in data["places"][0] and "image_credit" not in data["places"][0])
verif("hôtels : photo relue gardée", data["places"][1]["image"] == autre)

# France : lieux et salles (le module lit la même fonction)
G.proxy = lambda: proxy
lieux = [{"id": "a", "name": "Chez A", "kind": "restaurant", "lat": 48.0, "lon": 2.0, "image": long_, "image_credit": "Google Maps"},
         {"id": "b", "name": "Chez B", "kind": "bar", "lat": 48.0, "lon": 2.0, "image": autre, "image_credit": "B"}]
cache = {"a": {"statut": "ok", "nom": "Chez A", "ref": "places/ChIJabc/photos/xyz"}}
n = G.appliquer(lieux, cache, set())
verif("France : photo Google retirée du lieu", n == 0 and not lieux[0]["image"] and not lieux[0]["image_credit"])
verif("France : photo relue gardée", lieux[1]["image"] == autre)
salle = {"venue": "Salle des Lilas", "lat": 48.0, "lon": 2.0, "city": "Paris"}
cle = G.cle_salle(salle["venue"], salle["lat"], salle["lon"])
cs = {cle: {"statut": "ok", "nom": "Salle des Lilas", "ref": "places/ChIJabc/photos/xyz"}}
verif("France : pas de photo Google de salle", G.photo_salle(salle, cs, set()) is None)
config(True)
verif("France : réglage remis à true, la photo de salle revient (test utile)",
      G.photo_salle(salle, cs, set()) is not None)
verif("France : réglage remis à true, la photo du lieu revient", G.appliquer(lieux, cache, set()) == 1)

# revue du 28/12 : les références restent notées (la liste passée à photo_refs/ garde ses liens), et un événement France
# repris d'un passage précédent (source en panne) ne garde pas son lien Google
config(False)
src = (FEED / "build_events.py").read_text(encoding="utf-8")
verif("photo_refs/ reçoit la liste avec ses liens (rien n'est retiré de « lieux » avant)",
      "lieux = sans_photos_google(lieux)" not in src and "places_texte(lieux if photos_google_publiees() else" in src)
import datetime, robot_fr as R      # noqa: E402
d = pathlib.Path(tempfile.mkdtemp())
demain = (datetime.datetime.now() + datetime.timedelta(1)).replace(microsecond=0).isoformat()
(d / "events.json").write_text(json.dumps({"events": [{"id": "tm-1", "title": "Concert des Lilas", "category": "concert",
    "venue": "Salle des Lilas", "city": "Paris", "lat": 48.0, "lon": 2.0, "start": demain, "end": demain,
    "source": "Ticketmaster", "image": long_, "image_credit": "Google Maps", "url": "https://exemple.fr/a"}]}), encoding="utf-8")
R.FR = d.resolve().parent          # le robot n'écrit que sous fr/ : ici, le dossier temporaire
R.ecrire_zone(d, "essai", [], {"Ticketmaster"}, [], datetime.datetime.now())
relu = json.loads((d / "events.json").read_text(encoding="utf-8"))["events"]
verif("France : événement repris sans son lien Google", len(relu) == 1 and not relu[0].get("image"))

print(f"\n{ok}/{ok + ko} OK")
sys.exit(1 if ko else 0)
