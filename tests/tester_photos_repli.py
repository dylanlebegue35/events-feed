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
verif("France : carte Vivyo à la place de la photo Google", n == 1 and B.cartes.est_carte(lieux[0]["image"]) and not lieux[0]["image_credit"])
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

# cartes Vivyo (28/12) : à la place des liens morts, jamais comptées comme photos ; sonde Google (réglage « auto »)
import types                      # noqa: E402
config(False)
a = B.avec_cartes([{"id": "1", "kind": "bar", "image": court, "image_credit": "Google Maps"}, {"id": "2", "kind": "inconnu", "image": long_},
                   {"id": "3", "kind": "bar", "image": autre, "image_credit": "B"}, {"id": "4", "kind": "bar"}])
verif("carte du type, sans crédit", a[0]["image"] == B.cartes.carte("bar") and "image_credit" not in a[0])
verif("type inconnu : carte « autre »", a[1]["image"].endswith("/cartes/autre.jpg"))
verif("vraie photo inchangée ; lieu sans image : carte aussi", a[2]["image"] == autre and a[3]["image"] == B.cartes.carte("bar"))
verif("salle de sport sans image : pas de carte", not B.avec_cartes([{"id": "5", "kind": "fitness"}])[0].get("image"))
verif("relue : la carte n'est pas une photo", B.sans_cartes(a)[0]["image"] is None and B.sans_cartes(a)[2]["image"] == autre)
verif("fausse carte d'un autre serveur : pas reconnue", not B.cartes.est_carte("https://pirate.example/cartes/bar.jpg"))
verif("chaque carte annoncée existe et pèse moins de 40 Ko",
      all((FEED / "cartes" / f"{k}.jpg").stat().st_size < 40_000 for k in B.cartes.ICONES))


def sonde(codes, avant, echecs=2):
    config("auto")
    (B.GOOGLE_CONFIG.parent / B.GOOGLE_ETAT).write_text(json.dumps({"servies": avant, "echecs": echecs}))
    B._lire_table_photos = lambda *a: {str(i): [f"places/ChIJabc{i}/photos/x", "2026-12-28"] for i in range(5)}
    suite = list(codes)
    appels = []

    def faux(cmd, **kw):
        appels.append(cmd)
        return types.SimpleNamespace(stdout=suite.pop(0))
    vrai, B.subprocess.run = B.subprocess.run, faux
    try:
        B.sonder_photos_google()
    finally:
        B.subprocess.run = vrai
    return B.photos_google_publiees(), len(appels)


verif("sonde : 3e passage en 502 → cartes", sonde(["502", "502", "502"], True) == (False, 3))
verif("sonde : un premier passage en 502 ne change rien", sonde(["502", "502", "502"], True, 0)[0] is True)
verif("sonde : une photo servie → photos Google de retour, un seul appel", sonde(["200"], False) == (True, 1))
verif("sonde : plafond du jour (429) → on ne change rien", sonde(["429", "429", "429"], True)[0] is True
      and sonde(["429", "429", "429"], False)[0] is False)
verif("sonde : réseau coupé → on ne change rien", sonde(["000", "000", "000"], False)[0] is False)

# images françaises allégées chez leur hébergeur (28/12)
import robot_fr as R              # noqa: E402
u = "https://cdt31.media.tourinsoft.eu/upload/a.jpg"
verif("tourinsoft : taille demandée, une seule fois", R.alleger(u) == u + "?width=1200" and R.alleger(R.alleger(u)) == u + "?width=1200")
verif("openagenda : version moyenne", R.alleger("https://img.openagenda.com/main/x.full.image.jpg").endswith("/x.base.image.jpg"))
verif("autres adresses inchangées", R.alleger("https://ex.fr/media.tourinsoft.eu/a.jpg") == "https://ex.fr/media.tourinsoft.eu/a.jpg"
      and R.alleger(None) is None)

verif("tourinsoft : un refus vaut pour l'adresse réduite", R.cle_image(u + "?width=1200") == R.cle_image(u))

print(f"\n{ok}/{ok + ko} OK")
sys.exit(1 if ko else 0)
