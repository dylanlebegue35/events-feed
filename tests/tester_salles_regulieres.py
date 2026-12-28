#!/usr/bin/env python3
"""Salles lues sans IA (AB, Trix, Botanique) : contrôles hors ligne, sur de fausses pages."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import build_events as b, page_text

ko = []
def verif(nom, ok):
    if not ok:
        ko.append(nom); print("ÉCHEC", nom)

verif("date en français", b._fr_date("6", "déc", "26") == "2026-12-06")
verif("date : juillet et juin distincts", (b._fr_date("1", "juil.", "2027"), b._fr_date("1", "juin", "2027")) == ("2027-07-01", "2027-06-01"))
try:
    b._fr_date("1", "brumaire", "26"); verif("mois inconnu refusé", False)
except KeyError:
    pass
carte = ('<a href="/fr/agenda/x" class="content-card big"><div class="content-card__media__label">ven. 8 jan \'27 <svg></svg> AB Club</div>'
         '<strong class="content-card__title">Essai</strong><span class="content-card__info__ticketlink">Reporté</span></a>')
b.fetch_all = lambda url, **k: [carte]
r = b.ab_blocks({"url": "https://www.abconcerts.be/fr/agenda", "category_hint": "concert"}, [])[0]
verif("AB : date, salle, lien", (r["start"], r["venue"], r["page_url"]) == ("2027-01-08", "AB Club", "https://www.abconcerts.be/fr/agenda/x"))
verif("AB : reporté écarté", r["gone"])
pages = {"https://a.be/1": '<a rel="next" href="/2">', "https://a.be/2": '<a rel="next" href="https://ailleurs.be/3">'}
page_text.fetch = lambda url: pages[url]
verif("pagination : jamais hors du site", len(page_text.fetch_all("https://a.be/1")) == 2)
# pages piégées (revue du 28/12) : le temps reste court, le prix reste un nombre
import time
for nom, lecture in (("AB", b.ab_blocks), ("Trix", b.trix_blocks)):
    for piege in ('<a href="/fr/agenda/x" class="content-card">' * 3000, "<a " * 40000 + '<img ' * 40000):
        b.fetch_all = lambda url, **k: [piege]
        t = time.time()
        try:
            lecture({"url": "https://a.be/p"}, [])
        except RuntimeError:
            pass
        verif(f"{nom} : page piégée lue en moins de 10 s", time.time() - t < 10)
t = time.time()
for details in (b.ab_details, b.trix_details, b.botanique_details):
    details('"location": {' * 20000 + 'event-properties__prices">' * 20000 + 'node-type-event__doors">' * 20000 + "<h1" * 50000)
verif("pages d'événement piégées lues en moins de 10 s", time.time() - t < 10)
verif("prix démesuré refusé (jamais « Infinity » dans events.json)",
      b.ab_details("<dt>Tickets</dt><dd>€ " + "9" * 400 + "</dd>")["price"] is None)
verif("prix normal lu", b.ab_details("<dt>Tickets</dt><dd>€ 24,50</dd>")["price"] == 24.5)
print(f"{13 - len(ko)}/13 contrôles OK")
sys.exit(1 if ko else 0)
