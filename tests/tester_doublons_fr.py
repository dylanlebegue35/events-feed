#!/usr/bin/env python3
"""Doublons entre sources (robot France) : le même spectacle une seule fois, deux spectacles différents jamais fondus."""
import sys
from pathlib import Path
R = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(R / "fr"), str(R)]
import robot_fr as r

ok = ko = 0


def verifier(nom, vrai):
    global ok, ko
    ok, ko = ok + bool(vrai), ko + (not vrai)
    print(("OK   " if vrai else "ÉCHEC ") + nom)


def f(i, title, venue, lat, lon, source, start="2027-01-08T20:00:00", image=None):
    return {"id": i, "title": title, "venue": venue, "city": "Nancy", "lat": lat, "lon": lon, "start": start,
            "source": source, "image": image}


rang = lambda x: {"Ticketmaster": 0, "DATAtourisme": 2, "OpenAgenda": 4}[x["source"]]
dt = f("dt-1", "Spectacle, représentation - Les Années 80", "Zénith du Grand Nancy", 48.7161, 6.1706, "DATAtourisme")
oa = f("oa-1", "Les Annees 80", "Zenith de Nancy", 48.7055, 6.1963, "OpenAgenda", image="https://x.fr/a.jpg")
tm = f("tm-1", "Les Annees 80, la Tournee", "ZENITH DE NANCY", 48.7120, 6.1445, "Ticketmaster")
out = r.sans_doublons_sources([dt, oa, tm], rang)
verifier("Les Années 80 : trois sources, une fiche", [e["id"] for e in out] == ["tm-1"])
verifier("la fiche gardée reprend l'image", out[0]["image"] == "https://x.fr/a.jpg")
a = f("dt-2", "Spectacle - Amine Radi - La Suivette", "Salle Poirel", 48.6931, 6.1794, "DATAtourisme")
b = f("oa-2", "Amine Radi - La Suivette - Tournée", "Salle et Galerie Poirel", 48.6903, 6.1774, "OpenAgenda")
verifier("Amine Radi : une fiche", len(r.sans_doublons_sources([a, b], rang)) == 1)


def deux(nom, x, y):
    verifier(nom, len(r.sans_doublons_sources([x, y], rang)) == 2)


deux("matinée et soirée gardées", tm, {**oa, "start": "2027-01-08T15:00:00"})
deux("autre jour gardé", tm, {**oa, "start": "2027-01-09T20:00:00"})
deux("autre salle loin gardée", tm, {**oa, "venue": "Salle Poirel", "lat": 48.69, "lon": 6.18})
deux("même titre dans une autre ville gardé", tm, {**oa, "lat": 48.58, "lon": 7.75, "venue": "Zénith de Strasbourg"})
deux("titres différents à la même heure gardés", tm, {**oa, "title": "Holiday on Ice"})
deux("partie 1 et partie 2 gardées", {**tm, "title": "Marathon Seigneur 1"}, {**oa, "title": "Marathon Seigneur 2"})
deux("deux fiches d'une même source gardées", oa, {**oa, "id": "oa-3"})
# revue du 30/12/2026 : une fausse fiche ouverte à tous n'efface pas les fiches officielles
off = [f(f"rdv-{n}", t, s, 48.70 + n / 1000, 6.18, r.RDV_SOURCE) for n, (t, s) in enumerate((("Lac des cygnes", "Opéra"), ("Roméo et Juliette", "Poirel"), ("Carmina Burana", "Zénith")))]
faux = {**f("oa-9", "Lac cygnes Roméo Juliette Carmina Burana", "Zénith", 48.72, 6.18, "OpenAgenda", image="https://x.fr/faux.jpg"), "start": "2027-01-08T00:00:00"}
vrai_rang = lambda x: {"Ticketmaster": 0, "DATAtourisme": 2, r.RDV_SOURCE: 4, "OpenAgenda": 5}[x["source"]]
out = r.sans_doublons_sources(off + [faux], vrai_rang)
verifier("fiche fourre-tout : les trois vraies séances restent", {"rdv-0", "rdv-1", "rdv-2"} <= {e["id"] for e in out})
verifier("elle ne leur donne pas son image", not any(e["image"] == "https://x.fr/faux.jpg" for e in out if e["id"].startswith("rdv")))
print(f"{ok} OK, {ko} échec(s)")
sys.exit(1 if ko else 0)
