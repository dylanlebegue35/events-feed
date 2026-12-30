"""Agendas communaux iMio (agendas_imio) : sans réseau. python3 tests/tester_agendas_imio.py"""
import json, sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import build_events as b

SITE = "https://www.exemple-commune.be"
S = {"name": "Agenda communal d'Exemple", "url": SITE, "agenda": "/agenda", "city": "Exemple", "lat": 50.5, "lon": 5.5}
JOUR = date(2026, 12, 30)


def fiche(n, titre, debut="2027-01-10T19:00:00+00:00", fin="2027-01-10T21:00:00+00:00", **k):
    return {"UID": f"{n:032x}", "title": titre, "start": debut, "end": fin, "latitude": 50.5, "longitude": 5.5,
            "category": None, "whole_day": False, "open_end": False, **k}


FICHES = [
    fiche(1, "Concert d'hiver <script>x</script>", category="concert_festival"),
    fiche(2, "Collecte de sang"), fiche(3, "Grand loto des écoles"), fiche(4, "Théâtre wallon ANNULÉ"),
    fiche(5, "Vieux concert", "2026-12-01T19:00:00+00:00", "2026-12-01T21:00:00+00:00"),
    fiche(6, "Brocante d'été", "2027-07-10T07:00:00+00:00", "2027-07-10T15:00:00+00:00"),        # au-delà de l'horizon
    fiche(7, "Marché de Noël", "2027-01-02T23:00:00+00:00", "2027-01-04T22:59:00+00:00", whole_day=True),
    fiche(8, "Soirée jeux de société", "2027-01-15T19:00:00+00:00", "2027-01-15T19:00:00+00:00", open_end=True),
    fiche(9, "Sans position ni rue", latitude=None, longitude=None),
    {"UID": "../../x", "title": "Identifiant piégé", "start": "2027-01-10T19:00:00+00:00"},
    {"UID": f"{11:032x}", "title": "Date illisible", "start": "bientôt"},
    fiche(12, "Concours de v&oelig;ux du bourgmestre"), fiche(13, "Spectacle complet"),
]
FICHES += [fiche(20 + i, "Repair Café", f"2027-01-{11 + i:02}T13:00:00+00:00", f"2027-01-{11 + i:02}T15:00:00+00:00") for i in range(6)]

DETAIL = {"street": "Rue Haute", "number": "3", "zipcode": "4000", "city": "EXEMPLE", "free_entry": True,
          "text": {"data": "<p>Venez &lt;b&gt;nombreux&lt;/b&gt; ! Infos : jean@gmail.com ou 0470 12 34 56, https://piege.xyz/a</p>"},
          "ticket_url": "https://piege.example.net/billets", "event_url": "javascript:alert(1)"}
demandes = []


def lire(url):
    demandes.append(url)
    assert url.startswith(SITE + "/agenda/@results?"), url          # jamais une autre adresse que celle de la commune
    if "UID=" in url:
        uid = url.split("UID=")[1].split("&")[0]
        return json.dumps({"items": [dict(DETAIL, UID=uid)]})
    return json.dumps({"items": FICHES if url.endswith("b_start=0") else []})


b.REPORT.clear()
out = b.agendas_imio([S], lire=lire, situer=lambda *a: None, aujourd_hui=JOUR)
titres = [e["title"] for e in out]
assert titres.count("Repair Café") == 3, titres                      # rendez-vous répété : 3 dates au plus
assert sorted(set(titres)) == ["Concert d'hiver x", "Marché de Noël", "Repair Café", "Soirée jeux de société"], titres
c = next(e for e in out if e["title"].startswith("Concert"))
assert c["start"] == "2027-01-10T20:00:00" and c["end"] == "2027-01-10T22:00:00" and c["end_known"], c      # heure belge
assert c["category"] == "concert" and c["address"] == "Rue Haute 3, 4000 EXEMPLE" and c["free"] is True, c
assert c["image"] is None and "tickets" not in c and c["url"] == c["page_url"], c
assert c["page_url"] == f"{SITE}/agenda/concert-d-hiver-x?u={1:032x}", c["page_url"]
for interdit in ("@", "0470", "piege", "<", "&lt;"):
    assert interdit not in c["summary"], c["summary"]
m = next(e for e in out if e["title"] == "Marché de Noël")
assert m["category"] == "fair" and m["start"] == "2027-01-03T10:00:00" and m["end"] == "2027-01-04T23:00:00" and "end_known" not in m, m
s = next(e for e in out if e["title"].startswith("Soirée"))
assert s["end"] == "2027-01-15T23:00:00" and "end_known" not in s, s                                        # fin inconnue : +3 h
assert all(e["end"] >= e["start"] and e["source"] == S["name"] for e in out)
assert len({e["id"] for e in out}) == len(out)
assert b.REPORT[-1]["ok"] is True, b.REPORT[-1]

# une réponse illisible : la commune est notée en panne, sans rien faire planter
b.REPORT.clear()
assert b.agendas_imio([S], lire=lambda u: "{}", situer=lambda *a: None, aujourd_hui=JOUR) == []
assert b.REPORT[-1]["ok"] is False, b.REPORT

# plafond par commune
beaucoup = [fiche(100 + i, f"Concert {i}") for i in range(20)]
pages = lambda u: json.dumps({"items": [dict(DETAIL, UID=u.split("UID=")[1].split("&")[0])]} if "UID=" in u else
                             {"items": [dict(x, UID=f"{int(x['UID'], 16) + 1000 * int(u.split('=')[-1]):032x}", title=x["title"] + u.split('=')[-1]) for x in beaucoup]})
out = b.agendas_imio([S], lire=pages, situer=lambda *a: None, aujourd_hui=JOUR)
assert len(out) == b.IMIO_MAX_PAR_SOURCE, len(out)

# adresses de sources.json : toutes en https, sur le site de la commune, jamais le serveur central
for x in json.loads((b.HERE / "sources.json").read_text(encoding="utf-8")).get("agendas_imio", []):
    assert x["url"].startswith("https://") and "enwallonie" not in x["url"] and (x.get("recherche") or x["agenda"].startswith("/")), x
# anciens sites (Plone « @search ») : une seule demande, adresse du lieu, affiche du site seulement, une nouvelle par passage
def vieux(n, titre, **k):
    return {"UID": f"{n:032x}", "title": titre, "start": "2027-01-10T19:00:00+00:00", "end": "2027-01-10T21:00:00+00:00",
            "coordinates": "POINT (5.5 50.5)", "@id": f"{SITE}/agenda/{n}", "location": {"title": "Salle des fêtes", "street": "Rue Haute",
            "number": "3", "zip_code": "4000", "city": "Exemple"}, "image": {"download": f"{SITE}/a/{n}/@@images/x.jpeg"}, **k}


P = dict(S, recherche=True)
reponse = [vieux(1, "Bal aux lampions"), vieux(2, "Marche gourmande"), vieux(3, "Café lecture", start="2026-10-03T08:00:00+00:00",
           recurrence="RRULE:FREQ=MONTHLY"), vieux(4, "Exposition photo", image={"download": "https://ailleurs.example.net/x.jpg"},
           **{"@id": "https://ailleurs.example.net/page", "coordinates": ""})]
appels = []
out = b.agendas_imio([P], lire=lambda u: appels.append(u) or json.dumps({"items": reponse}), situer=lambda *a: [50.5, 5.5], aujourd_hui=JOUR)
assert len(appels) == 1 and "/@search?portal_type=Event" in appels[0], appels
assert sorted(e["title"] for e in out) == ["Bal aux lampions", "Exposition photo", "Marche gourmande"], out
bal = next(e for e in out if e["title"].startswith("Bal"))
assert bal["venue"] == "Salle des fêtes" and bal["address"] == "Rue Haute 3, 4000 Exemple" and bal["page_url"] == f"{SITE}/agenda/1", bal
assert sum(1 for e in out if e["image"]) == 1, out                              # une seule nouvelle affiche par passage
expo = next(e for e in out if e["title"].startswith("Expo"))
assert expo["image"] is None and expo["page_url"].startswith(SITE), expo        # rien d'un autre site

# lieu écrit d'un bloc : la rue et le numéro suffisent à situer ; sans eux, la sortie est laissée (on n'invente pas)
ecrit = [vieux(5, "Soirée contes", location="Espace Culture - Rue de Romsée 18 à Fléron", coordinates=""),
         vieux(6, "Soirée jeux", location="Bibliothèque communale", coordinates="")]
out = b.agendas_imio([P], lire=lambda u: json.dumps({"items": ecrit}), situer=lambda *a: [50.5, 5.5], aujourd_hui=JOUR)
assert [(e["venue"], e["address"]) for e in out] == [("Espace Culture", "Rue de Romsée 18, Fléron")], out

# le nettoyage final garde la page de la sortie (« ?u= »), et l'agenda d'une commune ne remplace pas une fiche déjà là
page = f"{SITE}/agenda/bal?u={1:032x}"
e = {"source": S["name"], "page_url": page, "url": f"{SITE}/x?u=https://ailleurs.example.net", "title": "Bal", "venue": "Salle"}
b.nettoyer_agendas([e], {S["name"]: SITE})
assert e["page_url"] == page and e["url"] == SITE, e
commun = {"title": "Cirque en duo", "start": "2027-01-23T09:00:00", "end": "2027-01-23T10:00:00", "lat": 50.5, "lon": 5.5, "city": "Exemple"}
reste = b.sans_doublons([dict(commun, id="imio-a", source=S["name"]), dict(commun, id="fbx-1", source="Facebook (extension)", start="2027-01-23T13:00:00")],
                        set(), {S["name"]})
assert [x["id"] for x in reste] == ["fbx-1"], reste

# revue du 30/12/2026 : même titre à la même heure dans deux communes éloignées, les deux restent ; adresses en nombre borné
A, B2 = dict(P, name="Commune A", city="Huy"), dict(P, name="Commune B", city="Arlon", url="https://www.autre.be", lat=49.68, lon=5.81)
f1 = lambda u: json.dumps({"items": [vieux(11, "Concert de Nouvel An", coordinates="POINT (5.24 50.52)") if u.startswith(SITE)
                                     else vieux(12, "Concert de Nouvel An", coordinates="POINT (5.81 49.68)")]})
assert len(b.agendas_imio([A, B2], lire=f1, situer=lambda *a: None, aujourd_hui=JOUR)) == 2
f2 = lambda u: json.dumps({"items": [vieux(11 if u.startswith(SITE) else 12, "Concert de Nouvel An", coordinates="POINT (5.24 50.52)")]})
assert len(b.agendas_imio([A, B2], lire=f2, situer=lambda *a: None, aujourd_hui=JOUR)) == 1
cherchees = []
loin = [vieux(20 + n, f"Soirée {chr(97 + n)}", coordinates="", location={"title": "Salle", "street": f"Rue inventée {chr(97 + n)}", "number": "3", "zip_code": "4000", "city": "Exemple"}) for n in range(20)]
b.agendas_imio([P], lire=lambda u: json.dumps({"items": loin}), situer=lambda *a: cherchees.append(a), aujourd_hui=JOUR)
assert len(cherchees) == b.IMIO_ADRESSES, len(cherchees)
assert b._imio_categorie("Marche guidée aux flambeaux", None) == "outdoor" and b._imio_categorie("Marché de Noël", None) == "fair"

print("agendas iMio : tout est bon")
