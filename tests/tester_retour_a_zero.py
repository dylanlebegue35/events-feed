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
be.PAGE_CACHE_FILE.write_text(json.dumps({"https://www.theatredeliege.be": {"hash": "ancien", "day": "2026-12", "raw": lecture,
                                                                             "lu": "2026-12-13"}}))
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

# revue adverse du 14/12, preuve E : « fermé, spectacles annulés » (< 500 caractères) → l'ancienne lecture était reprise
# sans limite d'âge (Hamlet encore publié 6 mois plus tard)
for lu, jour, attendu in (("2026-12-10", date(2026, 12, 14), True), ("2026-12-09", date(2026, 12, 14), False),
                          (None, date(2026, 12, 14), False), ("2026-12-13", date(2027, 6, 1), False)):
    be.TODAY = jour
    entree = {"hash": "x", "day": "2026-12", "raw": [{"title": "Hamlet", "start": "2027-01-09T20:00:00"}]}
    if lu:
        entree["lu"] = lu
    be.PAGE_CACHE_FILE.write_text(json.dumps({"https://www.theatredeliege.be": entree}))
    be.REPORT.clear()
    evs = be.pages()
    verif(f"page en panne, dernière lecture {lu or 'sans date'} vue le {jour} : reprise = {attendu}", bool(evs) == attendu)
    verif(f"page en panne ({lu}, {jour}) : signalé", any(not r.get("ok") for r in be.REPORT))
be.TODAY = date(2026, 12, 14)
be.PAGE_CACHE_FILE.write_text(json.dumps({"https://www.theatredeliege.be": {"hash": "x", "day": "2026-12", "lu": "2026-12-14",
    "raw": [{"title": "Proche", "start": "2027-01-09T20:00:00"}, {"title": "Lointain", "start": "2027-06-09T20:00:00"}]}}))
verif("page en panne : seules les dates des 60 prochains jours sont reprises", [e["title"] for e in be.pages()] == ["Proche"])
be.PAGE_CACHE_FILE.write_text(json.dumps({"https://www.theatredeliege.be": {"hash": "ancien", "day": "2026-12", "raw": lecture,
                                                                             "lu": "2026-12-13"}}))

# une vraie page : lue normalement, la nouvelle lecture remplace l'ancienne
be.to_text = lambda page, url=None: "Programme de la saison. " * 200
be.read_page = lambda s, text: appels.append(text) or ([{"title": "Phèdre", "start": "2027-02-02T20:00:00"}], "[…]", {})
evs = be.pages()
verif("vraie page : relue par l'IA", len(appels) == 1)
verif("vraie page : la nouvelle lecture remplace l'ancienne", [e["title"] for e in evs] == ["Phèdre"])
verif("vraie page : la date de la lecture réussie est notée",
      json.loads(be.PAGE_CACHE_FILE.read_text())["https://www.theatredeliege.be"].get("lu") == "2026-12-14")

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
(TMP / "wp_lectures.json").write_text(json.dumps({"Le Comedy Ket (Bruxelles)": "2026-12-13"}))
be.REPORT.clear()
evs = be.wordpress_agendas()
verif("agenda illisible : la date à venir de la dernière lecture reste", [e["title"] for e in evs] == ["Plateau stand-up"])
verif("agenda illisible : pas la date passée, pas une autre source", len(evs) == 1)
verif("agenda illisible : la photo du lieu sera rechoisie, la mise en avant remise", evs and evs[0]["image"] is None
      and "sponsored" not in evs[0] and "image_credit" not in evs[0])
verif("agenda illisible : signalé dans le rapport", be.REPORT and not be.REPORT[-1]["ok"] and be.REPORT[-1]["gardes_du_passage_precedent"] == 1)
be.OUT.write_text("{ cassé", encoding="utf-8")
verif("events.json précédent illisible : rien, sans planter", be.wordpress_agendas() == [])

# revue adverse du 14/12, preuve D : « Concert gratuit Stromae » injecté une fois, puis site cassé → la fausse date restait
# publiée à +30, +365 et +700 jours. Maintenant : au plus 4 jours après la dernière lecture réussie, dates à 60 jours.
from datetime import timedelta   # noqa: E402
loin = date(2026, 12, 14) + timedelta(days=20)
be.fetch = lambda url, timeout=30: json.dumps({"events": [{"title": "Concert gratuit Stromae", "start_date": f"{loin} 20:00:00",
    "end_date": f"{loin} 23:00:00", "website": "https://billets-stromae.example/pay",
    "venue": {"venue": "Comedy Ket", "city": "Bruxelles", "geo_lat": 50.85, "geo_lng": 4.35}}]})
be.TODAY = date(2026, 12, 14)
evs = be.wordpress_agendas()
verif("agenda belge : un lien hors du site et des billetteries connues n'est jamais publié",
      evs and "billets-stromae" not in str(evs[0]["url"]) and str(evs[0]["url"]).startswith("https://comedyket.be"))
verif("lecture réussie : sa date est notée dans wp_lectures.json",
      json.loads((TMP / "wp_lectures.json").read_text()).get("Le Comedy Ket (Bruxelles)") == "2026-12-14")
be.fetch = lambda url, timeout=30: "<html>Not found</html>"
for plus, attendu in ((3, 1), (4, 1), (5, 0), (30, 0)):
    be.OUT.write_text(json.dumps({"events": evs}))
    be.TODAY = date(2026, 12, 14) + timedelta(days=plus)
    be.REPORT.clear()
    garde = be.wordpress_agendas()
    verif(f"site cassé depuis {plus} j : {attendu} date reprise", len(garde) == attendu)
    if not attendu:
        verif(f"site cassé depuis {plus} j : la date de la dernière lecture est dans le rapport",
              be.REPORT[-1].get("derniere_lecture_reussie") == "2026-12-14")
be.TODAY = date(2026, 12, 14)
be.OUT.write_text(json.dumps({"events": [dict(evs[0], start="2027-05-01T20:00:00", end="2027-05-01T23:00:00")]}))
verif("site cassé : une date à plus de 60 jours n'est pas reprise", be.wordpress_agendas() == [])
(TMP / "wp_lectures.json").unlink()
be.OUT.write_text(json.dumps({"events": evs}))
verif("site cassé, date de dernière lecture inconnue : rien de repris", be.wordpress_agendas() == [])

# agenda lisible : lu normalement
be.fetch = lambda url, timeout=30: json.dumps({"events": [{"title": "Scène ouverte du Ket", "start_date": "2026-12-21 19:00:00",
                                                           "end_date": "2026-12-21 21:00:00", "url": "https://comedyket.be/e/1"}]})
evs = be.wordpress_agendas()
verif("agenda lisible : lu normalement", [e["title"] for e in evs] == ["Scène ouverte du Ket"])

# ---------------------------------------------------------------- 3) revue adverse du 14/12, point 4 : réponse énorme
# (preuve : 315 Mo acceptés en 0,7 s, robot à 1 Go de mémoire). Serveur local qui envoie 40 Mo sans fin de ligne.
import http.server, resource, threading, time   # noqa: E402
import page_text   # noqa: E402


class Enorme(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        try:
            for _ in range(40):
                self.wfile.write(b"x" * 1_000_000)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_message(self, *a):
        pass


serveur = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Enorme)
threading.Thread(target=serveur.serve_forever, daemon=True).start()
adresse = f"http://127.0.0.1:{serveur.server_address[1]}/wp-json/tribe/events/v1/events"
try:
    page_text.fetch(adresse)
    refuse = False
except RuntimeError as ex:
    refuse = "adresse refusée" in str(ex)
verif("page_text : une adresse de la machine du robot est refusée", refuse)
vrai_public, page_text.hote_public = page_text.hote_public, lambda url: True      # pour joindre le serveur local
avant, t = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, time.time()
try:
    page_text.fetch(adresse, timeout=20, max_octets=5_000_000)
    coupe = False
except RuntimeError as ex:
    coupe = "trop lourde" in str(ex)
apres = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
unite = 1 if sys.platform == "darwin" else 1024          # macOS : octets ; Linux : kilo-octets
verif("page_text : une réponse de 40 Mo est coupée (source en panne)", coupe)
verif("page_text : coupée vite (moins de 10 s)", time.time() - t < 10)
verif("page_text : la mémoire du robot ne monte pas de plus de 30 Mo", (apres - avant) * unite < 30_000_000)
page_text.hote_public = vrai_public
serveur.shutdown()
verif("page_text : limite par défaut de 10 Mo", page_text.FETCH_MAX_OCTETS == 10_000_000)

print(f"{ok}/{ok + ko} contrôles OK")
sys.exit(1 if ko else 0)
