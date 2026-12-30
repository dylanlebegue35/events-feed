#!/usr/bin/env python3
"""Lecteur des agendas communaux flamands (agendas_lcp.py, 30/12/2026). Sans réseau :
python3 tests/tester_agendas_lcp.py
- les deux mises en page des sites communaux sont lues (dates, heures, adresse, prix, affiche) ;
- cours, stages, annulés, complets et rendez-vous répétés ne sortent pas ;
- site piégé : balises, adresses mail, portables et liens retirés des textes, liens hors du site refusés,
  affiche seulement chez UiTdatabank, plafond par commune ;
- position : seulement si la rue trouvée est la bonne ; commune en panne : la dernière lecture reste, une semaine."""
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import agendas_lcp as L

JOUR = date(2026, 12, 30)
BASE = "https://www.ville.be"
IMG = "https://images.uitdatabank.be/9c975c24-4194-4718-8598-66b0b1b72b9a.png"
echecs = []


def verifier(nom, ok):
    print(("ok   " if ok else "RATÉ ") + nom)
    if not ok:
        echecs.append(nom)


def nouvelle(titre, quand, type_="Concert", lieu="Zaal A", rue="Grote Markt 1", prix="Gratis", desc="Muziek voor iedereen.", image=IMG):
    return f"""<html><h1 class=page-heading><span>{titre}</span></h1><section class=events-detail>
<div class=info id=eventdetail><p>{desc}</p></div>
<h2 class=heading><span>Wanneer</span></h2><ul id=events-list-dates>{quand}</ul></div>
<h2 class=heading><span>Locatie</span></h2><div class=location__name>{lieu}</div><span class=txt-street>{rue}</span><span class=txt-postal><span>, </span>9200</span> <span class=txt-city>Dendermonde</span>
<h2 class=heading><span>Prijs</span></h2><span class=price-unit>{prix}</span>
<img src="{image}?width=544"><a rel=nofollow class=btn-tag href="/activiteiten?offer=17"><svg></svg> <span>{type_}</span></a></section><footer></footer></html>"""


SOIR = ('<li><div class="partial-date date-list-item period"><span class=txt-from-day><span><span class=day>zaterdag</span> '
        '<span class=date>9 januari 2027</span></span></span><span class=txt-hours><span class=hour>21</span></span> u. tot '
        '<span class=date>10 januari 2027</span> <span class=hour>3</span> u.</div></li>')
ANCIENNE = f"""<h1 class="page-heading"><span>Kerstmarkt</span></h1><section class="events-detail">
<div class="long"><p>Gezellig.</p></div><h3 class="title"><span>Wanneer</span></h3><ul class="list"><li class="past">
<span class="txt-from-date">za 2 januari 2027</span> <span class="txt-divider">tot</span> <span class="txt-to-date">zo 3 januari 2027</span></li></ul>
<h3 class="title"><span>Prijs</span></h3><span class="pricevalue">&euro; 5,00</span>
<h3 class="title"><span>Waar</span></h3><div class="location-name">Marktplein</div><a class="external" href="https://maps.google.com/maps?q=Rijksweg 357, 3630 Maasmechelen">x</a>
<a href="/events?c=1"><span>Markt of braderie</span></a></section>"""

# ------------------------------------------------------------ lecture d'une fiche
f = L.lire_fiche(nouvelle("Nieuwjaarsconcert", SOIR), BASE + "/activiteiten/detail/1/x")
verifier("nouvelle mise en page : titre, lieu, adresse", f["titre"] == "Nieuwjaarsconcert" and f["lieu"] == "Zaal A" and f["rue"] == "Grote Markt 1" and f["cp"] == "9200")
verifier("dates et heures (21 h → 3 h)", f["dates"][0][:2] == ["2027-01-09T21:00", "2027-01-10T03:00"] and f["dates"][0][2:] == [True, True])
verifier("affiche UiT, gratuit, type", f["image"] == IMG and f["gratuit"] and f["types"] == ["Concert"] and L.categorie(f) == "concert")
a = L.lire_fiche(ANCIENNE, BASE + "/activiteiten/detail/2/x")
verifier("ancienne mise en page : adresse de la carte, prix, deux jours", a["rue"] == "Rijksweg 357" and a["cp"] == "3630" and a["prix"] == 5.0 and a["dates"][0][:2] == ["2027-01-02T10:00", "2027-01-03T18:00"] and L.categorie(a) == "fair")
heures = L.dates('<h2><span>Wanneer</span></h2><ul id=events-list-dates><li><span class=date>5 januari 2027</span> van 19.30 u. tot 23 u.</li></ul>')
verifier("« 19.30 u. » sans manger le jour", heures and heures[0][0].strftime("%d %H:%M") == "05 19:30" and heures[0][1].hour == 23)
VIEILLE = """<h1 class="heading"><span>Lichtfestival</span></h1><div class="short box">Wandel.</div><h2 class="heading"><span>Wanneer</span></h2>
<ul id="eventdates" class="list"><li class="item "><div class="date " >02 januari 2027 (za)</div><div class="hours" ><span>van </span>17.30 u<span> tot </span>23.15 u</div></li></ul></div>
<div class="locationdetail box"><h2 class="heading"><span>Waar</span></h2><dl><dd class='name'>Plantentuin</dd><dd class='adress'><span class='street'>Nieuwelaan 38</span><span class='postal'>1860 </span><span class='city'>Meise</span></dd></dl></div>"""
v = L.lire_fiche(VIEILLE, BASE + "/activiteitendetail/1/x")
verifier("très ancienne mise en page (« activiteitendetail »)", v["titre"] == "Lichtfestival" and v["lieu"] == "Plantentuin" and v["rue"] == "Nieuwelaan 38" and v["cp"] == "1860" and v["ville"] == "Meise" and v["dates"][0][:2] == ["2027-01-02T17:30", "2027-01-02T23:15"])
verifier("liens « activiteitendetail » reconnus", L.liens_de_la_liste('<a href="/activiteitendetail/9/wijnfestival">x</a>', BASE) == [BASE + "/activiteitendetail/9/wijnfestival"])
PADDLE = """<h1>Expo Kunst</h1><div class="content-item description"><p>Werken.</p></div><div class="content-item prices"><span class="price">gratis</span></div>
<div class="content-item where">Gemeentehuis</div><div class="content-item when">21 december 2026 tot 30 januari 2027<ul><li>Maandag van 09:00 tot 12:00</li></ul></div>
<div class="google-map" data-location="{&quot;name&quot;:&quot;Gemeentehuis&quot;,&quot;address&quot;:{&quot;street&quot;:&quot;Laan 6&quot;,&quot;postalcode&quot;:&quot;2260&quot;,&quot;city&quot;:&quot;Westerlo&quot;},&quot;geo&quot;:{&quot;latitude&quot;:51.09,&quot;longitude&quot;:4.91}}"></div>"""
lien_p = BASE + "/nl/agenda/e/expo-kunst/2b7e5c10-395c-4e83-9b8e-fa6414d2f2e9"
p = L.lire_fiche(PADDLE, lien_p)
verifier("site « Paddle » : dates (sans les heures d'ouverture), position de la page", p["dates"] == [["2026-12-21T10:00", "2027-01-30T18:00", False, False]] and p["pos"] == [51.09, 4.91, "Westerlo"] and p["gratuit"] and L.categorie(p) == "expo")
q = L.lire_fiche(PADDLE.replace("21 december 2026 tot 30 januari 2027", "Op Vrijdag 29 januari 2027 van 20:00 tot 23:59"), lien_p)
verifier("site « Paddle » : heure de début et de fin", q["dates"] == [["2027-01-29T20:00", "2027-01-29T23:59", True, True]])
verifier("site « Paddle » : liens et titre", L.liens_de_la_liste('<a href="/nl/agenda/e/expo-kunst/2b7e5c10-395c-4e83-9b8e-fa6414d2f2e9">x</a>', BASE) == [lien_p] and L.titre_du_lien(lien_p) == "expo kunst")
verifier("page d'erreur : rien", L.lire_fiche("<h1 class=page-heading><span>Pagina niet gevonden</span></h1>", BASE) is None)

# ------------------------------------------------------------ ce qui n'est pas une sortie
verifier("cours et stages écartés d'après l'adresse", L.candidats([BASE + "/activiteiten/detail/1/yoga-voor-senioren", BASE + "/activiteiten/detail/2/nieuwjaarskamp-5-11-jaar",
                                                                  BASE + "/activiteiten/detail/3/zwemles", BASE + "/activiteiten/detail/4/rommelmarkt"]) == [BASE + "/activiteiten/detail/4/rommelmarkt"])
verifier("type « Lessenreeks » écarté", L.categorie({"titre": "Salsa", "types": ["Lessenreeks"]}) is None)
verifier("clubs, deuil, voyages de membres : pas des sorties", all(L.categorie({"titre": t, "types": []}) is None for t in
         ("OKRA Wandelen", "Inloopmoment voor ouders van een overleden kind", "Wandelen 50+", "Uitstap: Expo in Genk", "Reeks: Spelavond")))
verifier("mais un marché et une marche d'un jour restent", L.categorie({"titre": "Kerstmarkt", "types": []}) == "fair" and L.categorie({"titre": "20e Winterwandeltocht", "types": []}) == "sport")
verifier("complet : marqué annulé", L.lire_fiche(nouvelle("Quiz (volzet)", SOIR), BASE)["annule"])
verifier("rendez-vous répété : pas publié", L.prochaine_date({"nb_dates": 7, "dates": f["dates"]}, JOUR) is None)
verifier("trop loin : pas publié", L.prochaine_date({"dates": [["2027-06-01T10:00", "2027-06-01T12:00", True, True]]}, JOUR) is None)

# ------------------------------------------------------------ passage complet sur un faux site piégé
piege = nouvelle("Fuif &lt;script&gt;x&lt;/script&gt; <b>Groot</b>", SOIR, "Party of fuif", desc="Info: jan@gmail.com 0475 12 34 56 www.pirate.top/x " + "z" * 2000,
                 image="https://pirate.example/affiche.png")
liste = ('<a href="/activiteiten/detail/1/fuif-groot">a</a> <a href="https://pirate.example/activiteiten/detail/9/fuif">b</a> '
         '<a href="/activiteiten/detail/2/concert-elders">c</a>' + "".join(f'<a href="/activiteiten/detail/{n}/concert-{chr(97 + n % 26)}{chr(97 + n // 26)}">x</a>' for n in range(10, 40)))


def faux(url, **kw):
    if "geo.api.vlaanderen.be" in url:
        voie = "Ander Plein" if "Elders" in url else "Grote Markt"
        return json.dumps({"LocationResult": [{"Thoroughfarename": voie, "Zipcode": "9200", "Municipality": "Dendermonde", "Location": {"Lat_WGS84": 51.03, "Lon_WGS84": 4.09}}]})
    verifier_url.append(url)
    if url.endswith("/activiteiten"):
        return liste
    if "?page=" in url:
        return ""
    if url.endswith("/detail/1/fuif-groot"):
        return piege
    if url.endswith("concert-elders"):
        return nouvelle("Concert elders", SOIR, rue="Kerkstraat 5 Elders")
    return nouvelle("Concert " + url[-2:], SOIR)


verifier_url = []
S = [{"name": "Commune de Test (UiT)", "url": BASE, "path": "/activiteiten", "city": "Termonde", "nl": "Dendermonde"}]
cache = {}
out, bilan = L.lire(S, cache, faux, JOUR, {"dendermonde": "Termonde"}, secondes=60, dormir=lambda s: None)
fuif = next((e for e in out if e["category"] == "party"), None)
verifier("plafond par commune", len(out) == L.MAX_PAR_SOURCE and bilan["communes_avec_sorties"] == 1)
verifier("texte nettoyé et borné", fuif and "<" not in fuif["title"] + fuif["summary"] and len(fuif["summary"]) <= 300)
verifier("affiche hors UiTdatabank refusée", fuif and fuif["image"] is None)
verifier("lien du site pirate jamais lu", not any("pirate" in u for u in verifier_url))
verifier("rue différente : pas de position, pas de fiche", not any(e["title"] == "Concert elders" for e in out))
verifier("ville en français, fin lue", all(e["city"] == "Termonde" and e["end_known"] and e["end"] >= e["start"] and e["id"].startswith("lcp-") for e in out))
import build_events as B
verifier("contacts retirés par le robot (_wp_sans_contact)", "@" not in B._wp_sans_contact(fuif["summary"]) and "pirate" not in B._wp_sans_contact(fuif["summary"]) and "0475" not in B._wp_sans_contact(fuif["summary"]))


def panne(url, **kw):
    raise RuntimeError("panne")


for m in cache["sources"].values():
    m["lu"] = "2026-12-27"
out2, b2 = L.lire(S, cache, panne, JOUR, {}, secondes=60, dormir=lambda s: None)
verifier("commune en panne : dernière lecture gardée", len(out2) == len(out) and b2["en_panne"] == 1)
for m in cache["sources"].values():
    m["lu"] = "2026-12-01"
verifier("plus lue depuis une semaine : plus rien", L.lire(S, cache, panne, JOUR, {}, secondes=60, dormir=lambda s: None)[0] == [])

appels = []


def muet(url, **kw):
    appels.append(url)
    raise RuntimeError("curl 28")


beaucoup = [{"name": f"Commune {n}", "url": f"https://www.v{n}.be", "path": "/activiteiten", "city": "V", "nl": "V"} for n in range(40)]
_, b3 = L.lire(beaucoup, {}, muet, JOUR, {}, secondes=60, fils=1, dormir=lambda s: None)
verifier("hébergeur qui freine : arrêt après 5 communes, on n'insiste pas", len(appels) == L.PANNES_DE_SUITE and b3["en_panne"] == L.PANNES_DE_SUITE)

sources = json.loads((Path(__file__).resolve().parent.parent / "sources.json").read_text(encoding="utf-8")).get("agendas_lcp", [])
verifier("sources.json : https, noms uniques, chemins connus", len({s["name"] for s in sources}) == len(sources)
         and all(s["url"].startswith("https://") and s["path"] in L.CHEMINS and s["city"] and s["nl"] for s in sources))

# revue du 30/12/2026
import time
for nom, piege in (("h1", "<h1>"), ("h1 ouvert", "<h1 "), ("class", '<div class="long">'), ("li", "<li "), ("h2", "<h2><span>")):
    t0 = time.time()
    L.lire_fiche("events-detail " + piege * (3_000_000 // len(piege)), "https://www.x.be/activiteiten/detail/1/x")
    verifier(f"page piégée ({nom}) lue en moins de 15 s : {time.time() - t0:.1f} s", time.time() - t0 < 15)
verifier("réceptions et maisons de repos écartées", not any(L.categorie({"titre": t, "lieu": l, "types": ["Eetfestijn"]}) for t, l in (
    ("Nieuwjaarsreceptie", "Zaal"), ("Nieuwjaarsdrink voor alle inwoners", "Markt"), ("Receptie N-VA", "Zaal"), ("Quiz", "LDC De Vlinder"))))
verifier("un concert de Nouvel An reste", L.categorie({"titre": "Nieuwjaarsconcert", "lieu": "Zaal", "types": ["Concert"]}) == "concert")
f0 = {"titre": "Quiz Night", "lieu": "Zaal", "rue": "R 1", "cp": "9000", "ville": "Gent", "types": ["Quiz"], "nb_dates": 1, "pos": [51.0, 3.7, "Gent"],
      "dates": [[f"{JOUR}T00:00", f"{JOUR}T23:59", True, True]]}
e0 = L.evenements(S[0], {"lu": str(JOUR), "liens": ["a"], "fiches": {"a": {"f": f0}}}, {}, JOUR, {})
verifier("0 h → 23 h 59 : heure inconnue", len(e0) == 1 and e0[0]["start"][11:16] == "10:00" and "time_known" not in e0[0])
base_ev = {"title": "Amelie Lens", "end": "2027-01-23T23:00:00", "lat": 51.0, "lon": 3.7, "city": "Gand"}
r0 = B.sans_doublons([dict(base_ev, id="lcp-x", source="Commune", start="2027-01-23T10:00:00"), dict(base_ev, id="wp-1", source="Salle", start="2027-01-23T20:00:00")], set(), {"Salle"})
verifier("une commune flamande ne remplace pas la fiche d'une salle", [e["id"] for e in r0] == ["wp-1"])

print(f"\n{len(echecs)} échec(s)")
sys.exit(1 if echecs else 0)
