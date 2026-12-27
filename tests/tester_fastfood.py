#!/usr/bin/env python3
"""Friteries, burgers et salles de niche (12/12/2026) : fiches piégées d'OpenStreetMap, fichier abîmé, allègement. Sans réseau.
    python3 tests/tester_fastfood.py [dossier du robot]"""
import json
import sys
import tempfile
from pathlib import Path

DOSSIER = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]).resolve()
sys.path[:0] = [str(DOSSIER), str(DOSSIER / "fr")]
import build_events as be
import fastfood as F
import salles_sport as S

ok = total = 0


def test(nom, cond):
    global ok, total
    total += 1
    ok += bool(cond)
    if not cond:
        print("  ÉCHEC :", nom)


def el(**tags):
    return {"type": "node", "id": 1, "lat": 50.63, "lon": 5.57, "tags": tags}


def f(pays="BE", **tags):
    return F.fiche(el(**tags), pays, be.own_site)


def s(**tags):
    return S.fiche(el(**tags), be.own_site)


FF = {"amenity": "fast_food"}

# --- friteries
test("friterie par sa cuisine", f(name="Chez Momo", cuisine="friture", **FF)["kind_label"] == "Friterie")
test("friterie par son nom seul", f(name="Frituur 't Pleintje", **FF)["kind_label"] == "Friterie")
test("friterie qui vend aussi des burgers", f(name="Friterie de la Gare", cuisine="burger;friture", **FF)["kind_label"] == "Friterie")
test("kind resto", f(name="Fritkot Max", **FF)["kind"] == "restaurant")
test("un bar n'est pas une friterie", f(name="Friterie", amenity="bar") is None)
# --- burgers
test("burger place belge", f(name="Smash Burger Co", cuisine="burger", **FF)["kind_label"] == "Burgers")
test("Huggy's Bar", f(name="Huggy's Bar", cuisine="burger", amenity="restaurant")["kind_label"] == "Burgers")
for chaine in ("McDonald's", "Quick", "Burger King", "KFC", "O'Tacos", "Buffalo Grill"):
    test("grande chaîne écartée : " + chaine, f(name=chaine, cuisine="burger", **FF) is None and f("FR", name=chaine, cuisine="burger", **FF) is None)
test("chaîne cachée sous un autre nom (tag brand)", f(name="Burger de la Place", brand="McDonald's", cuisine="burger", **FF) is None)
test("snack kebab-burger écarté", f(name="Kebab Burger House", cuisine="burger;kebab", **FF) is None)
test("snack ordinaire sans « burger » dans le nom", f(name="La Baguette Magique", cuisine="burger", **FF) is None)
test("France : indépendant sans note écarté", f("FR", name="Burger du Coin", cuisine="burger", **FF) is None)
test("France : enseigne connue gardée", f("FR", name="Big Fernand", cuisine="burger", **FF)["kind_label"] == "Burgers")
# --- fiches piégées
test("accès privé / fermé", f(name="Friterie X", access="private", **FF) is None and f(name="Friterie X", disused="yes", **FF) is None)
test("sans position", F.fiche({"type": "way", "id": 2, "tags": {"name": "Friterie", "amenity": "fast_food"}}, "BE", be.own_site) is None)
test("nom avec adresse web", f(name="Friterie www.piege.top", **FF) is None)
test("lien javascript refusé", f(name="Friterie Max", website="javascript://friteriemax.be/%0Aalert(1)", **FF)["website"] is None)
test("site d'un autre : retiré", f(name="Friterie Max", website="https://promo-casino.example", **FF)["website"] is None)
test("horaires en texte libre retirés", f(name="Friterie Max", opening_hours="appelez le 0900", **FF)["hours"] is None)
# --- ajout aux lieux
base = {"id": "osm-node-9", "name": "Friterie Max", "kind": "restaurant", "kind_label": "Friterie", "lat": 50.63, "lon": 5.57,
        "city": "Liège", "image": "https://exemple.be/x.jpg", "partner": True, "website": "https://autre.example"}
a = F.a_ajouter([dict(base)], [], be.own_site)
test("ni photo, ni partenaire, ni site douteux", len(a) == 1 and a[0]["image"] is None and a[0]["partner"] is False and a[0]["website"] is None)
test("déjà là par son identifiant", F.a_ajouter([dict(base)], [{"id": "osm-node-9"}], be.own_site) == [])
test("même nom à côté", F.a_ajouter([dict(base)], [{"id": "x", "name": "FRITERIE MAX", "lat": 50.6301, "lon": 5.5701}], be.own_site) == [])
ville = {"nom": "Lille", "lat": 50.63, "lon": 3.06}
import tempfile as _tf, json as _js
_avant = F.CONNUS_FICHIER
F.CONNUS_FICHIER = Path(_tf.mkdtemp()) / "c.json"
F.CONNUS_FICHIER.write_text(_js.dumps({"lieux": {"osm-node-11": {"nom": "Big Fernand", "lat": 50.64, "lon": 3.06, "source": "https://bigfernand.com"}}}))
r = F.pour_ville(ville, [], [{**base, "name": "Big Fernand", "id": "osm-node-10", "lat": 48.0, "lon": 3.06}, {**base, "name": "Big Fernand", "id": "osm-node-11", "lat": 50.64, "lon": 3.06, "city": ""}],
                 be.own_site)
test("France : seulement les restos proches, nom de la ville", [x["id"] for x in r] == ["osm-node-11"] and r[0]["city"] == "Lille")
# --- allègement : les nouveaux partent avant tout lieu déjà là
vieux = [{"id": f"osm-node-{i}", "name": f"Resto {i}", "kind": "restaurant", "kind_label": "Restaurant", "lat": 50.6, "lon": 5.5}
         for i in range(40)]
neufs = [{**vieux[0], "id": f"osm-node-{100 + i}", "name": f"Friterie {i}", "image": "https://exemple.be/x.jpg", "rating": 4.8}
         for i in range(40)]
taille = lambda lieux: sum(len(json.dumps(q, ensure_ascii=False, separators=(",", ":")).encode()) + 2 for q in lieux) + 200
garde, n = be.alleger_places(vieux + neufs, limite=taille(vieux + neufs) - 500, dabord={p["id"] for p in neufs})
ids = {p["id"] for p in garde}
test("allègement : les nouveaux partent d'abord, les lieux déjà là restent", n > 0 and all(p["id"] in ids for p in vieux))
garde, n = be.alleger_places(vieux + neufs, limite=10_000_000, dabord={p["id"] for p in neufs})
test("sous la limite : rien n'est retiré", n == 0 and len(garde) == 80)
# --- fichier fastfood.json abîmé ou piégé
vrai = F.FICHIER
with tempfile.TemporaryDirectory() as d:
    F.FICHIER = Path(d) / "absent.json"
    test("fichier absent", F.charger("BE") == [])
    F.FICHIER = Path(d) / "abime.json"
    F.FICHIER.write_text("{pas du json", encoding="utf-8")
    test("fichier abîmé", F.charger("BE") == [])
    bon = {**base, "partner": False, "image": None, "website": None}
    F.FICHIER.write_text(json.dumps({"BE": [bon, {**bon, "id": "vivyo-1"}, {**bon, "id": "osm-node-3", "kind": "bar"},
                                            {**bon, "id": "osm-node-4", "kind_label": "Sponsorisé"},
                                            {**bon, "id": "osm-node-5", "lat": 40.0}, "texte"]}), encoding="utf-8")
    test("fiches piégées du fichier écartées", [x["id"] for x in F.charger("BE")] == ["osm-node-9"])
F.FICHIER = vrai
# --- revue de sécurité du 12/12 : faux jumeaux, faux sites, noms trompeurs
moi = {**base, "partner": False, "image": None, "website": None, "name": "Friterie chez Nico"}
voisin = lambda **k: {"id": "g-1", "kind": "restaurant", "lat": 50.6302, "lon": 5.5701, **k}
test("« chez » en commun ne fait pas un jumeau", len(F.a_ajouter([dict(moi)], [voisin(name="Chez Mama")], be.own_site)) == 1)
test("même mot propre à côté : pas ajouté", F.a_ajouter([dict(moi)], [voisin(name="Chez Nico")], be.own_site) == [])
test("déjà publié (fiche Google) : pas ajouté", F.a_ajouter([dict(moi)], [], be.own_site, voisins=[voisin(name="Nico Frites")]) == [])
test("sa propre fiche d'hier ne le bloque pas", len(F.a_ajouter([dict(moi)], [], be.own_site, voisins=[dict(moi)])) == 1)
vol = {**moi, "name": "Friterie Ma Campagne", "website": "https://macampagne.be"}
test("faux lieu qui reprend le site du voisin : pas ajouté",
     F.a_ajouter([dict(vol)], [voisin(name="Ma Campagne", website="https://www.macampagne.be")], be.own_site) == [])
test("jamais jumeau d'une fiche Google, notés après les autres", "not in AJOUTS_RAPIDES" in (DOSSIER / "build_events.py").read_text()
     and 'p["id"] in AJOUTS_RAPIDES' in (DOSSIER / "build_events.py").read_text())
test("le mot du métier ne suffit pas", F.lien("Friterie de la Gare", "https://friterie-livraison.be", be.own_site) is None)
test("domaine louche", F.lien("Friterie Pleintje", "https://pleintje.top", be.own_site) is None)
test("site à son nom gardé", F.lien("Frituur 't Pleintje", "https://www.pleintje.be", be.own_site) == "https://www.pleintje.be")
test("faux Huggy's / Five Guys", F.lien("Huggy's Bar", "https://huggys-promo.be", be.own_site) is None
     and F.lien("Five Guys", "https://fiveguys-offre.fr", be.own_site) is None)
test("vrai Huggy's", F.lien("Huggys Namur", "https://www.huggys.be/fr", be.own_site))
refus = lambda url, *a, **k: ("403", b"", url)
test("site qui refuse le robot : retiré hors enseigne officielle",
     S.examiner_site("Friterie Pleintje", "https://pleintje.be", be.own_site, refus, F.re.compile("casino"), F.DOMAINES, True) is None)
for nom in ("Frituur Gratis Frietjes", "Friterie Vivyo Officielle", "McD\u043enald's Burger", "Frituur 0\u20e34\u20e3"):
    test("nom trompeur refusé : " + ascii(nom), f(name=nom, **FF) is None)
test("téléphone dans l'adresse / les horaires", f(name="Friterie Max", opening_hours="+32:478:12:34:56", **{"addr:street": "Tel 0478 12 34 56 rue", **FF})["hours"] is None
     and f(name="Friterie Max", **{"addr:street": "Tel 0478 12 34 56 rue", **FF})["address"] is None)
test("France : « smash » d'un inconnu écarté", f("FR", name="Smash Chez Tom", cuisine="burger", **FF) is None)
test("salle de bal écartée", s(name="Danszaal Dreamdance", leisure="dance") is None)

# --- les autres types de fast-food
test("poké, mexicain, kebab, pizza, sandwich, poulet", [f(name="Chez Ali", cuisine=c, **FF)["kind_label"] for c in
     ("poke", "mexican", "kebab", "pizza", "sandwich", "chicken")] == ["Poké bowls", "Restaurant mexicain", "Pitas et kebabs",
     "Pizzeria", "Sandwicherie", "Poulet frit"])
test("french tacos et chaînes écartés", f(name="Le Tacos", cuisine="french_tacos", **FF) is None and f(name="O'Tacos", cuisine="tacos", **FF) is None
     and f(name="Panos", cuisine="sandwich", **FF) is None and f(name="Popeyes", cuisine="chicken", **FF) is None)
test("France : kebab inconnu écarté, enseigne gardée", f("FR", name="Kebab du Coin", cuisine="kebab", **FF) is None
     and f("FR", name="Pokawa", cuisine="poke", **FF)["kind_label"] == "Poké bowls")
test("seuil : 4,3 et 50 avis", F.bien_note(4.3, 50) and not F.bien_note(4.2, 500) and not F.bien_note(4.9, 49) and not F.bien_note(None, None))
def liste(*l):
    return {x["id"]: {"nom": x["name"], "lat": x["lat"], "lon": x["lon"], "source": "https://exemple.be"} for x in l}


vrai = {"id": "osm-node-1", "name": "Huggy's Namur", "lat": 50.46, "lon": 4.86}
test("connu : identifiant relu, même nom, même endroit", F.connu(dict(vrai), liste(vrai)))
test("faux « Huggy's » d'OSM : pas connu", not F.connu({**vrai, "id": "osm-node-9"}, liste(vrai)))
test("lieu relu puis renommé ou déplacé : plus connu", not F.connu({**vrai, "name": "Casino Jo"}, liste(vrai))
     and not F.connu({**vrai, "lat": 50.47}, liste(vrai)))
test("note d'un voisin refusée", not F.meme_nom("Friterie", "Friterie Tchantchès") and not F.meme_nom("Snack Ali", "Alibaba Kebab"))
test("note du bon lieu acceptée", F.meme_nom("Frituur De Bosrand", "De Bosrand") and F.meme_nom("Friterie", "Friterie"))
v2 = {"nom": "Lille", "lat": 50.63, "lon": 3.06}
autre = {**base, "id": "osm-node-12", "lat": 50.63, "lon": 3.06, "name": "Friterie Inconnue"}
test("France : une inconnue sans note n'est pas publiée", F.pour_ville(v2, [], [dict(autre)], be.own_site) == [])
F_CONNUS = F.CONNUS_FICHIER
test("candidats publiés seulement bien notés", "p.get(\"id\") not in en_attente or fastfood.bien_note" in (DOSSIER / "build_events.py").read_text())

src = (DOSSIER / "build_events.py").read_text()
test("candidats : petite part réservée chaque mois, pas relus avant 90 jours",
     'max_candidats_par_mois", 300' in src and 'str(memo[p["id"]].get("t", "")) < vieux' in src and "candidats_mois=0" in src)

# --- la dépense : plafond habituel, et rallonge seulement pour les candidats
import json as J, os, tempfile
from datetime import datetime
from zoneinfo import ZoneInfo


def lectures(rallonge):
    d = Path(tempfile.mkdtemp())
    mois = datetime.now(ZoneInfo("America/Los_Angeles")).strftime("%Y-%m")
    cfg = {"enabled": True, "kinds": ["restaurant"], "par_passage": 50, "max_details_par_mois": 10}
    if rallonge:
        cfg["rallonge"] = {"mois": mois if rallonge == "ce mois" else "2000-01", "lectures": 5}
    (d / "c.json").write_text(J.dumps({"notes": cfg}))
    (d / "n.json").write_text(J.dumps({"mois": mois, "details_mois": 10, "recherches_mois": 0, "lieux": {}}))
    lus = []
    def faux(key, url, champs, corps=None):
        if corps:
            nom = corps["textQuery"].split(",")[0]
            return {"places": [{"id": "gid_" + "".join(c for c in nom if c.isalnum()) + "_x" * 6, "displayName": {"text": nom},
                                "location": {"latitude": 50.6, "longitude": 5.5}}]}
        lus.append(url)
        return {"displayName": {"text": url.split("gid_")[1].split("_x")[0]}, "rating": 4.6, "userRatingCount": 90, "businessStatus": "OPERATIONAL"}
    avant = be.GOOGLE_CONFIG, be.GOOGLE_NOTES, be._google_appel, be._sauvegardes_en_panne
    be.GOOGLE_CONFIG, be.GOOGLE_NOTES, be._google_appel, be._sauvegardes_en_panne = d / "c.json", d / "n.json", faux, lambda: False
    os.environ["GOOGLE_PLACES_KEY"] = "essai"
    noms = ["Ancienne", "Nouvelle", "Autre"]
    lieux = [{"id": "osm-node-%d" % i, "kind": "restaurant", "kind_label": "Friterie", "name": n, "city": "Liège", "lat": 50.6, "lon": 5.5}
             for i, n in enumerate(noms)]
    be.EN_ATTENTE.clear(); be.EN_ATTENTE.update({"osm-node-1", "osm-node-2"})
    be.ouvrir_budget(f"{be._mois_google()} 50 50 50")     # 25/12/2026 : sans budget réservé, aucune lecture payante
    try:
        be.google_notes(lieux)
    finally:
        be.ouvrir_budget(None)
        be.GOOGLE_CONFIG, be.GOOGLE_NOTES, be._google_appel, be._sauvegardes_en_panne = avant
        os.environ.pop("GOOGLE_PLACES_KEY", None); be.EN_ATTENTE.clear()
    return len(lus)


test("plafond du mois atteint, sans rallonge : rien n'est payé", lectures(None) == 0)
test("rallonge d'un autre mois : rien", lectures("autre") == 0)
test("rallonge : les deux candidats seulement", lectures("ce mois") == 2)
test("rallonge : recherches dans les 5 000 gratuites", "min(normal_r + extra, max(normal_r, 5000))" in src)

# --- le morceau du robot, exécuté pour de vrai (faux Google) : qui est publié ?
import textwrap
code = src[src.index("    rapides = fastfood.charger(\"BE\")"):src.index("        restos_cartes(lieux)")]
code = textwrap.dedent(code[:code.rindex("    try:")])
import copy
nouveaux = [{**base, "id": "osm-node-%d" % i, "name": n, "lat": 50.60 + i / 100, "lon": 5.5, "kind_label": "Friterie", "website": None}
            for i, n in enumerate(["Huggy's Test", "Friterie Citée", "Friterie Inconnue", "Friterie Excellente", "Friterie Moyenne"], 1)]


def notes(l):
    for p in l:
        if p["id"] in ("osm-node-4", "osm-node-5"):
            p["rating"], p["reviews"] = (4.6, 120) if p["id"] == "osm-node-4" else (4.1, 300)
    return l


F.CONNUS_FICHIER = Path(tempfile.mkdtemp()) / "c.json"
F.CONNUS_FICHIER.write_text(J.dumps({"lieux": liste(*nouveaux[:2])}))
avant = F.charger, F.MINIMUM, be.GOOGLE_NOTES
F.charger, F.MINIMUM, be.GOOGLE_NOTES = lambda pays: copy.deepcopy(nouveaux), {"BE": 1, "FR": 1}, Path("/nulle/part.json")


def passage(prev):
    ns = {**vars(be), "fastfood": F, "prev": prev, "lieux": [{"id": "vivyo-1", "name": "Le Lieu", "kind": "bar", "lat": 51.0, "lon": 4.0}],
          "REPORT": [], "google_places": lambda l: l, "google_notes": notes, "restos_published": lambda: True}
    exec(code, ns)
    return {p["id"] for p in ns["lieux"]}, ns["REPORT"]


ids, rapport = passage([])
F.charger, F.MINIMUM, be.GOOGLE_NOTES = avant
test("publiés : relues et bien notée ; ni l'inconnue ni la moyenne", ids == {"vivyo-1", "osm-node-1", "osm-node-2", "osm-node-4"})
test("compte dans le rapport du robot", rapport and rapport[-1]["publies"] == 3 and rapport[-1]["en_attente_de_note"] == 2)

# --- salles de niche
sc = {"leisure": "sports_centre"}
test("club de boxe", s(name="Go Box", sport="boxing", **sc))
test("studio de yoga", s(name="Yoga Room", sport="yoga", **sc))
test("école de danse", s(name="Dansstudio Terpsichore", leisure="dance") and s(name="Ecole de danse Léa", amenity="dancing_school"))
test("hall communal multisports écarté", s(name="Le Cercle", sport="judo;basketball", **sc) is None)
test("hall des sports écarté", s(name="Hall des sports de Ans", sport="judo", **sc) is None)
test("dancing (boîte) écarté", s(name="Dancing Le Paradis", leisure="dance") is None)
test("dancing school gardé", s(name="Dancing School Marie", leisure="dance"))
test("escalade : sa propre catégorie", s(name="Bloc Shop", sport="climbing", **sc) is None)
test("un resto avec un tag sport n'est pas une salle", s(name="Le Ring", sport="boxing", amenity="restaurant") is None)
test("salle classique toujours gardée", s(name="Iron Temple", leisure="fitness_centre") and s(name="Box 24", sport="crossfit", **sc))


# --- France : une nouvelle salle de niche doit être confirmée par son site (13/12/2026)
page = lambda corps, code="200": (lambda url, n, timeout=15: (code, corps.encode(), ""))
test("niche : boxe en salle de sport", S.est_niche({"leisure": "sports_centre", "sport": "boxing"}) and S.est_niche({"leisure": "dance"}))
test("niche : pas la salle de fitness déclarée, mais tout centre sportif", not S.est_niche({"leisure": "fitness_centre", "sport": "yoga"})
     and S.est_niche({"leisure": "sports_centre", "sport": "crossfit"}))
salle = lambda i, nom: {"id": i, "name": nom, "website": None}
test("niche : sans site, complexe public ou fiche écartée : retirés ; les autres salles restent",
     [f["id"] for f in S.confirmer_niches([salle("a", "Go Box"), salle("b", "Palais des Sports"), salle(next(iter(S.ECARTEES)), "X"),
                                           salle("c", "Iron Temple")], {"a", "b", next(iter(S.ECARTEES))})] == ["c"])
test("confirmée : la page parle de boxe (accents et balises)", S.site_confirme("https://a.fr", page("<p>Cours de <b>Boxe</b> Tha\u00ef et karat\u00e9</p>")))
test("confirmée : description de la page", S.site_confirme("https://a.fr", page('<meta name="description" content="Studio de Yoga">')))
test("pas confirmée : page sans discipline", not S.site_confirme("https://a.fr", page("<p>Agence immobilière</p>")))
test("pas confirmée : le mot caché dans un script", not S.site_confirme("https://a.fr", page("<script>var yoga=1</script><p>Bienvenue</p>")))
test("pas confirmée : site fermé aux robots, ou pas de site",
     not S.site_confirme("https://a.fr", page("yoga", "403")) and not S.site_confirme(None, page("yoga")))

# revue du 14/12 : faux domaines, page piégée, changement de site
for nom, site in (("Art K Danse", "https://smart-paiement.fr"), ("Espace Danse", "https://espace-membre-securise.com"),
                  ("Judo Club", "https://judo-billetterie.fr"), ("Yoga Zen", "https://yoga-promo-free.fr"),
                  ("Le Cercle", "https://cercle-crypto.fr"), ("Studio Danse", "https://danse-cadeaux.shop")):
    test(f"lien de salle refusé : {nom} -> {site}", S.lien_salle(nom, site, be.own_site) is None)
for nom, site in (("Gym 11", "https://gym11.be"), ("So-Fit Sportcenter", "https://so-fit.be"),
                  ("Performing Arts Research and Training Studios", "https://parts.be"), ("Studio Rivoli", "https://rivoli-danse.fr")):
    test(f"lien de salle gardé : {nom}", S.domaine_au_nom(nom, site))
for nom, site in (("Pokawa", "https://pokawa-offre-speciale.fr"), ("Bagelstein", "https://bagelstein-cartecadeau.com"),
                  ("Exki", "https://exki-gagnant.fr")):
    test(f"enseigne : faux domaine refusé ({nom})", F.lien(nom, site, be.own_site) is None)
test("adresse avec accents encodée", S.adresse_url("https://a.fr/île") == "https://a.fr/%C3%AEle")
import time
for piege in ("<script>" * 60000, "<meta content" * 40000, "<" * 500000, "<title" * 80000):
    t0 = time.time()
    S.site_confirme("https://a.fr", page(piege))
    S.examiner_site("A", "https://a.fr", lambda n, u: True, page(piege), __import__("re").compile("casino"))
    test(f"page piégée lue vite ({piege[:12]}…)", time.time() - t0 < 3)
fiches = [{"id": "a", "name": "A", "website": "https://pirate.fr"}, {"id": "b", "name": "B", "website": "https://nouveau.fr"}]
S.garder_domaine(fiches, {"a": "https://ancien.fr"})
test("un changement de site n'est pas suivi tout seul", [x["website"] for x in fiches] == ["https://ancien.fr", "https://nouveau.fr"])

print(f"{ok}/{total} contrôles OK")
sys.exit(0 if ok == total else 1)
