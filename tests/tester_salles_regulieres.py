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
b.fetch_all = lambda url: [carte]
r = b.ab_blocks({"url": "https://www.abconcerts.be/fr/agenda", "category_hint": "concert"}, [])[0]
verif("AB : date, salle, lien", (r["start"], r["venue"], r["page_url"]) == ("2027-01-08", "AB Club", "https://www.abconcerts.be/fr/agenda/x"))
verif("AB : reporté écarté", r["gone"])
pages = {"https://a.be/1": '<a rel="next" href="/2">', "https://a.be/2": '<a rel="next" href="https://ailleurs.be/3">'}
page_text.fetch = lambda url: pages[url]
verif("pagination : jamais hors du site", len(page_text.fetch_all("https://a.be/1")) == 2)
print(f"{6 - len(ko)}/6 contrôles OK")
sys.exit(1 if ko else 0)
