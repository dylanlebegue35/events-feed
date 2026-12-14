#!/usr/bin/env python3
"""Comedy Ket, 't Uilekot et Théâtre de Liège revenaient à zéro (13/12 19 h 41, 14/12 17 h 02) : une réponse illisible
de l'agenda WordPress, ou une page presque vide lue par l'IA, effaçait leurs dates. Maintenant les dates à venir de la
dernière lecture réussie restent. Sans réseau ni IA : python3 tests/tester_retour_a_zero.py [dossier]"""
import json, pathlib, sys, tempfile
from datetime import date

ICI = pathlib.Path(__file__).resolve()
FEED = pathlib.Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ICI.parents[1]
sys.path.insert(0, str(FEED))
import build_events as be   # noqa: E402

ok = ko = 0


def verif(nom, cond):
    global ok, ko
    if not cond:
        print("ÉCHEC " + nom)
    ok, ko = ok + bool(cond), ko + (not cond)


TMP = pathlib.Path(tempfile.mkdtemp(prefix="vivyo-zero-"))
be.HERE, be.OUT, be.PAGE_CACHE_FILE = TMP, TMP / "events.json", TMP / "pages_cache.json"
be.TODAY = date(2026, 12, 14)
be.geocode = lambda venue, city, world=False: (50.6406, 5.5768)
be.temps_ecoule = lambda limite=None: False
(TMP / "sources.json").write_text(json.dumps({
    "pages": [{"name": "Théâtre de Liège", "url": "https://www.theatredeliege.be", "city": "Liège", "venue": "Théâtre de Liège",
               "category_hint": "theatre"}],
    "agendas_wordpress": [{"name": "Le Comedy Ket (Bruxelles)", "url": "https://comedyket.be", "city": "Bruxelles",
                           "venue": "Comedy Ket", "category_hint": "theatre"}]}), encoding="utf-8")

# ---------------------------------------------------------------- 1) page presque vide (74 caractères)
lecture = [{"title": "Les Misérables", "start": "2026-12-18T20:00:00"}, {"title": "Hamlet", "start": "2027-01-09T20:00:00"},
           {"title": "Déjà joué", "start": "2026-12-01T20:00:00"}]
be.PAGE_CACHE_FILE.write_text(json.dumps({"https://www.theatredeliege.be": {"hash": "ancien", "day": "2026-12", "raw": lecture}}))
appels = []
be.fetch = lambda url, timeout=30: "<html>x</html>"
be.to_text = lambda page, url=None: "Just a moment... Enable JavaScript and cookies to continue" + " " * 14
be.read_page = lambda s, text: appels.append(text) or ([], "[]", {})
be.REPORT.clear()
evs = be.pages()
verif("page presque vide : l'IA n'est pas appelée (rien à payer)", not appels)
verif("page presque vide : les 2 dates à venir de la dernière lecture restent", sorted(e["title"] for e in evs) == ["Hamlet", "Les Misérables"])
verif("page presque vide : la date passée tombe", not any(e["title"] == "Déjà joué" for e in evs))
verif("page presque vide : signalé dans le rapport", any(not r.get("ok") and "presque vide" in r.get("erreur", "") for r in be.REPORT))
verif("page presque vide : la lecture gardée n'est pas effacée",
      json.loads(be.PAGE_CACHE_FILE.read_text())["https://www.theatredeliege.be"]["raw"] == lecture)

# une vraie page : lue normalement, la nouvelle lecture remplace l'ancienne
be.to_text = lambda page, url=None: "Programme de la saison. " * 200
be.read_page = lambda s, text: appels.append(text) or ([{"title": "Phèdre", "start": "2027-02-02T20:00:00"}], "[…]", {})
evs = be.pages()
verif("vraie page : relue par l'IA", len(appels) == 1)
verif("vraie page : la nouvelle lecture remplace l'ancienne", [e["title"] for e in evs] == ["Phèdre"])

# ---------------------------------------------------------------- 2) agenda WordPress illisible
be.OUT.write_text(json.dumps({"events": [
    {"id": "wp-le-comedy-ket-bruxelles-plateau-2026-12-17-1a2b3c4d", "title": "Plateau stand-up", "source": "Le Comedy Ket (Bruxelles)",
     "start": "2026-12-17T19:30:00", "end": "2026-12-17T21:00:00", "lat": 50.8374, "lon": 4.3492, "sponsored": True,
     "image": "https://lieu.example/photo.jpg", "image_lieu": True, "image_credit": "Photo : Comedy Ket"},
    {"id": "wp-le-comedy-ket-bruxelles-nocturne-2026-12-11-5e6f7a8b", "title": "La Nocturne", "source": "Le Comedy Ket (Bruxelles)",
     "start": "2026-12-11T22:15:00", "end": "2026-12-11T23:30:00", "lat": 50.8374, "lon": 4.3492},
    {"id": "web-autre-2026-12-17", "title": "Autre", "source": "Botanique (Bruxelles)", "start": "2026-12-17T20:00:00",
     "end": "2026-12-17T22:00:00", "lat": 50.85, "lon": 4.36}]}), encoding="utf-8")
be.fetch = lambda url, timeout=30: "<html>Accès refusé</html>"          # → « Expecting value »
be.REPORT.clear()
evs = be.wordpress_agendas()
verif("agenda illisible : la date à venir de la dernière lecture reste", [e["title"] for e in evs] == ["Plateau stand-up"])
verif("agenda illisible : pas la date passée, pas une autre source", len(evs) == 1)
verif("agenda illisible : la photo du lieu sera rechoisie, la mise en avant remise", evs and evs[0]["image"] is None
      and "sponsored" not in evs[0] and "image_credit" not in evs[0])
verif("agenda illisible : signalé dans le rapport", be.REPORT and not be.REPORT[-1]["ok"] and be.REPORT[-1]["gardes_du_passage_precedent"] == 1)
be.OUT.write_text("{ cassé", encoding="utf-8")
verif("events.json précédent illisible : rien, sans planter", be.wordpress_agendas() == [])

# agenda lisible : lu normalement
be.fetch = lambda url, timeout=30: json.dumps({"events": [{"title": "Scène ouverte du Ket", "start_date": "2026-12-21 19:00:00",
                                                           "end_date": "2026-12-21 21:00:00", "url": "https://comedyket.be/e/1"}]})
evs = be.wordpress_agendas()
verif("agenda lisible : lu normalement", [e["title"] for e in evs] == ["Scène ouverte du Ket"])

print(f"{ok}/{ok + ko} contrôles OK")
sys.exit(1 if ko else 0)
