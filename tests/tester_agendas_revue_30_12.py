"""Attaques du deuxième avis du 30/12 sur les agendas communaux (sans réseau)."""
import json, sys, time
from datetime import date
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import agendas_lcp, build_events as b

ko = []
def voit(nom, ok):
    print(("OK   " if ok else "ECHEC"), nom)
    if not ok:
        ko.append(nom)

# 1. une page piégée ne bloque plus le robot
for nom, piege in (("espaces", "<h2>" + " " * 590_000), ("retours", "<h2>\n<span>\n" + "\n " * 290_000),
                   ("titres", "<h1>" * 140_000), ("classes", "<div class=short>" * 34_000)):
    page = '<div class="events-detail"><h1>Concert</h1><div id="eventdates"><ul><li>12 januari 2027 20u</li></ul></div>' + piege
    t = time.time()
    agendas_lcp.lire_fiche(page, "https://x.be/nl/activiteiten/detail/1/x")
    voit(f"page piégée ({nom}) lue en {time.time() - t:.1f} s", time.time() - t < 15)
t = time.time()
agendas_lcp.liens_de_la_liste("".join(f'href="/activiteiten/detail/{i}/a" ' for i in range(100_000)), "https://x.be")
voit(f"liste géante en {time.time() - t:.1f} s", time.time() - t < 5)

# 2. une commune ne prend pas la fiche d'une autre
def ev(i, source, titre, heure="20:00:00", **k):
    return {"id": i, "source": source, "title": titre, "start": "2027-01-12T" + heure, "end": "2027-01-12T23:00:00",
            "lat": 50.6, "lon": 5.5, "city": "X", "venue": "Salle", **k}
u = b.sans_doublons([ev("imio-a", "A", "Marché de Noël artisanal", "00:05:00", tickets="https://a.be/x"),
                     ev("imio-b", "B", "Marché de Noël artisanal")], set())
voit("même titre à une autre heure : les deux communes restent", len(u) == 2)
u = b.sans_doublons([ev("imio-a", "A", "Grand concert de Nouvel An gratuit"), ev("imio-b", "B", "Concert de Nouvel An", tickets=None),
                     ev("x1", "Salle", "Concert Nouvel An")], set())
voit("titre fourre-tout : il n'efface ni l'autre commune ni la salle", sorted(e["id"] for e in u) == ["imio-a", "x1"])
u = b.sans_doublons([ev("imio-a", "A", "Concert de Nouvel An"), ev("x1", "Salle", "Concert de Nouvel An")], set())
voit("vrai doublon commune / salle : une seule fiche, celle de la salle", len(u) == 1 and u[0]["id"] == "x1")

# 8. textes
for v in ("gagne-ton-billet.be", "billets.shop maintenant", "0903·12·345"):
    voit(f"texte nettoyé : {v}", v.split()[0] not in b._wp_sans_contact("Fête " + v))
for v in ("Saint-Jean-Geest", "Concert à 20.30", "Ciné-club : L'été.", "Liège-Bastogne-Liège"):
    voit(f"texte gardé : {v}", b._wp_sans_contact(v) == v)
print("tout est bon" if not ko else f"{len(ko)} échec(s)")
sys.exit(1 if ko else 0)
