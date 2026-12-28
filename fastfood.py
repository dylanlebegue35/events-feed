#!/usr/bin/env python3
"""Friteries et fast-food de qualité (burgers) de Belgique et de France, depuis OpenStreetMap (12/12/2026).

Dylan : « Friterie de belgique et de france ainsi que tt ce qui est fast food quali, genre burgouz, huggys bar ».

- Friteries : toutes celles qu'OpenStreetMap connaît.
- Burgers en Belgique : les indépendants et les petites enseignes dont la cuisine principale est le burger et dont le nom le
  dit (pas les grandes chaînes, pas les snacks « kebab, pizza, burger »). Le filtre de notes du robot retire ensuite les mal
  notés, au fil des lectures.
- Burgers en France : aucune note gratuite n'existe, donc seulement des enseignes connues (ENSEIGNES_FR).

Ce sont des restos comme les autres (kind « restaurant ») : libellés « Friterie » et « Burgers », déjà connus de l'app.
Même principe que salles_sport.py : une récolte gardée dans fastfood.json, relue par le robot, sans appel payant.

    python3 fastfood.py                 récolte OpenStreetMap, vérifie les sites, écrit fastfood.json
    python3 fastfood.py depuis DOSSIER  même chose avec des réponses gardées (osm-BE-friteries.json…)
    python3 fastfood.py villes          ajoute ces restos aux fr/villes/<ville>/places.json
Après « villes », mêmes précautions que salles_sport.py : ne pas pousser pendant un passage « photos France » sur GitHub.
"""
import json
import os
import re
import sys
from datetime import datetime
import cartes_vivyo
from pathlib import Path

import salles_sport as ss

HERE = Path(__file__).resolve().parent
FICHIER = HERE / "fastfood.json"
MINIMUM = {"BE": 1500, "FR": 400}      # moins : réponse coupée ou serveur en panne, on garde la récolte précédente
MAXIMUM = {"BE": 9000, "FR": 8000}     # plus : des faux lieux ajoutés en masse
LIBELLES = ("Friterie", "Burgers", "Poké bowls", "Restaurant mexicain", "Poulet frit", "Pitas et kebabs", "Pizzeria", "Sandwicherie")
# 12/12/2026, Dylan : « mais les bonnes friterie hein ». Rien de nouveau n'est publié sans une note Google lue et bonne
# (build_events), sauf les adresses connues : grandes enseignes et friteries citées par la presse (fastfood_connus.json).
# En France il n'y a pas de notes : seulement les adresses connues.
NOTE_MIN, AVIS_MIN = 4.3, 50
CONNUS_FICHIER = HERE / "fastfood_connus.json"
TYPES = [("Poké bowls", {"poke", "poke_bowl"}), ("Restaurant mexicain", {"mexican", "burrito", "tacos"}),
         ("Poulet frit", {"chicken", "fried_chicken"}), ("Pitas et kebabs", {"kebab", "pita", "doner"}),
         ("Pizzeria", {"pizza"}), ("Sandwicherie", {"sandwich", "bagel", "deli"})]
# enseignes françaises de ces types : (motif du nom, libellé)
ENSEIGNES_FR_TYPES = [(re.compile(r"\bpokawa\b|\bpoke ?house\b"), "Poké bowls"), (re.compile(r"\bchipotle\b"), "Restaurant mexicain"),
                      (re.compile(r"\bberliner\b"), "Pitas et kebabs"),
                      (re.compile(r"\bbagelstein\b|\bbagel corner\b|\bcojean\b|\bexki\b"), "Sandwicherie")]

CUISINE_FRITE = {"friture", "frites", "fries", "french_fries", "friterie"}
NOM_FRITERIE = re.compile(r"\b(friterie|fritterie|friture|frituur|fritkot|friteke|fritzotte)\w*|\bfrit'?s?\b|\bfritu?ur\w*")
# Belgique : un « burger » doit aussi le dire dans son nom (OSM met « burger » sur beaucoup de snacks ordinaires)
NOM_BURGER = re.compile(r"burger|\bsmash|\bhuggy ?s\b|\bellis\b|manhattn|black ?(and |n )?white")
# les grandes chaînes (Dylan : « pas de chaînes bas de gamme ») et les snacks à tout faire
GRANDES_CHAINES = re.compile(
    r"mc ?donald|\bmc ?do\b|\bquick\b|burger ?king|\bkfc\b|domino|pizza ?hut|\bsubway\b|\bo ?tacos\b|\bpitaya\b|"
    r"popeyes|chicken ?street|pomme de pain|mie caline|\bpanos\b|point chaud|speed ?rabbit|class ?croute|french tacos|"
    r"buffalo ?grill|del ?arte|\bpaul\b|brioche doree|\bikea\b|carrefour|\btotal\b|\bshell\b|autogrill|\blunch ?garden\b")
PAS_UN_BURGER = {"kebab", "kebap", "pizza", "tacos", "pita", "chinese", "indian", "sushi"}
# France : des enseignes reconnues pour leurs burgers (aucune note gratuite pour juger les autres)
ENSEIGNES_FR = re.compile(
    r"\bbig fernand\b|\bpny\b|paris new ?york|les burgers de papa|\bblend\b.*burger|^blend$|five guys|king marcel|"
    r"le camion qui fume|huggy ?s bar|black ?(and |n )?white ?burger|\bmamie burger\b")


# mots qui ne distinguent pas un lieu d'un autre (« Friterie chez Momo » et « Chez Mama » ne sont pas le même)
MOTS_COMMUNS = set("friterie fritterie frituur fritkot friture frit frite frites fritz friet snack burger burgers smash chez pizza "
                   "grill food house the de la le les du des t het van den der bij en et bar restaurant brasserie au aux "
                   "resto fast friterij eethuis".split())
# enseignes : leur lien n'est gardé que sur leur domaine officiel (les autres enseignes connues : pas de lien)
DOMAINES = [(re.compile(r"\bhuggy ?s\b"), ("huggys.be",)), (re.compile(r"five guys"), ("fiveguys.fr", "fiveguys.be", "fiveguys.com")),
            (re.compile(r"big fernand"), ("bigfernand.com",)),
            (re.compile(r"\bpokawa\b"), ("pokawa.com", "pokawa.be")), (re.compile(r"poke ?house"), ("pokehouse.be", "poke-house.com")),
            (re.compile(r"bagelstein"), ("bagelstein.com",)), (re.compile(r"bagel corner"), ("bagelcorner.fr",)),
            (re.compile(r"\bcojean\b"), ("cojean.fr",)), (re.compile(r"\bexki\b"), ("exki.com", "exki.be", "exki.fr")),
            (re.compile(r"\bchipotle\b"), ("chipotle.fr", "chipotle.com"))]
# ces enseignes aussi : leur lien n'est gardé que sur leur domaine officiel (revue du 14/12)
ENSEIGNES_LIEN = re.compile(r"\bpokawa\b|poke ?house|bagelstein|bagel corner|\bcojean\b|\bexki\b|\bchipotle\b")
ENSEIGNES = re.compile(r"\bhuggy ?s\b|five guys|big fernand|\bpny\b|paris new ?york|burgers de papa|king marcel|camion qui fume|"
                       r"black ?(and |n )?white ?burger|\bellis\b|manhattn|mamie burger")
DOMAINE_LOUCHE = ss.DOMAINE_LOUCHE
REGIONS_FR = "ARA BFC BRE CVL GES HDF IDF NOR NAQ OCC PDL PAC 20R".split()


def mots(nom):
    return {m for m in ss.plat(nom).split() if len(m) >= 3 and m not in MOTS_COMMUNS}


def lien(nom, site, own_site):
    """Le site d'un resto ajouté, ou None : https, à son nom (un mot qui le distingue), jamais un domaine louche."""
    s = ss.site_sur(nom, site, own_site)
    if not s or DOMAINE_LOUCHE.search(ss.domaine(s)):
        return None
    s = ss.adresse_url(s)
    if ENSEIGNES.search(ss.plat(nom)) or ENSEIGNES_LIEN.search(ss.plat(nom)):
        return s if ss.chez_la_chaine(nom, s, DOMAINES) else None
    colle = re.sub(r"[^a-z0-9]", "", ss.domaine(s).rsplit(".", 1)[0])
    return s if any(m in colle for m in mots(nom)) else None


# adresses d'OpenStreetMap absentes de la liste officielle de l'enseigne (huggys.be, lu le 12/12/2026) : sans doute fermées
ECARTES = {"osm-node-3960326259", "osm-way-189887635"}


def _cuisines(t):
    return [c.strip().lower().replace(" ", "_") for c in str(t.get("cuisine") or "").split(";") if c.strip()]


def libelle(t, nom, pays):
    """« Friterie », « Burgers » ou None (le lieu n'est pas gardé)."""
    if t.get("amenity") not in ("fast_food", "restaurant"):
        return None
    cuisines, plat_nom = _cuisines(t), ss.plat(nom)
    if GRANDES_CHAINES.search(plat_nom) or GRANDES_CHAINES.search(ss.plat(t.get("brand"))):
        return None
    if set(cuisines) & CUISINE_FRITE and (cuisines[0] in CUISINE_FRITE or NOM_FRITERIE.search(plat_nom)):
        return "Friterie"
    if NOM_FRITERIE.search(plat_nom) and (t.get("amenity") == "fast_food" or "burger" in cuisines):
        return "Friterie"
    if "burger" in cuisines:
        if pays == "FR":
            return "Burgers" if ENSEIGNES_FR.search(plat_nom) else None
        if cuisines[0] == "burger" and not set(cuisines) & PAS_UN_BURGER and NOM_BURGER.search(plat_nom):
            return "Burgers"
    if pays == "FR":
        return next((lab for rx, lab in ENSEIGNES_FR_TYPES if rx.search(plat_nom)), None)
    if t.get("amenity") == "fast_food" and cuisines and "french_tacos" not in cuisines:
        return next((lab for lab, cles in TYPES if cuisines[0] in cles), None)
    return None


def bien_note(note, avis):
    """Le seuil d'un nouveau resto : NOTE_MIN et AVIS_MIN avis au moins."""
    return isinstance(note, (int, float)) and isinstance(avis, int) and note >= NOTE_MIN and avis >= AVIS_MIN


def cites():
    """Les adresses relues à la main, publiables sans note : {id: {"nom", "lat", "lon", "source"}} (presse, guides, enseignes)."""
    try:
        d = json.loads(CONNUS_FICHIER.read_text(encoding="utf-8"))["lieux"]
        return {k: v for k, v in d.items() if isinstance(v, dict) and str(v.get("source", "")).startswith("https://")}
    except Exception:
        return {}


def connu(r, presse=None):
    """Publiable sans note : seulement un identifiant relu à la main, qui porte toujours le même nom au même endroit.
    Jamais sur le nom seul : n'importe qui peut ajouter un faux « Huggy's » dans OpenStreetMap."""
    v = (cites() if presse is None else presse).get(r.get("id"))
    try:
        return bool(v) and ss.plat(r.get("name")) == ss.plat(v["nom"]) and ss.km((r["lat"], r["lon"]), (v["lat"], v["lon"])) < 0.3
    except Exception:
        return False


def meme_nom(a, b):
    """Pour un nouveau candidat : le nom Google porte TOUS les mots qui le distinguent, en mots entiers (sinon nom identique)."""
    ma, mb = mots(a), mots(b)
    return ss.plat(a) == ss.plat(b) or bool(ma) and ma <= mb


def fiche(el, pays, own_site):
    """Un resto au format de places.json, ou None."""
    import build_events as be
    t = el.get("tags") or {}
    nom = re.sub(r"\s+", " ", str(t.get("name") or t.get("brand") or "")).strip()
    lat = el.get("lat") or (el.get("center") or {}).get("lat")
    lon = el.get("lon") or (el.get("center") or {}).get("lon")
    if not (3 <= len(nom) <= 80) or lat is None or lon is None or ss.nom_suspect(nom) or be.RESTO_SKIP.search(nom):
        return None
    if t.get("access") in ("private", "no") or t.get("disused") == "yes" or t.get("abandoned") == "yes" \
            or any(k.startswith(("disused:", "abandoned:", "was:")) for k in t):
        return None
    if f"osm-{el.get('type')}-{el.get('id')}" in ECARTES:
        return None
    label = libelle(t, nom, pays)
    if not label:
        return None
    site = str(t.get("website") or t.get("contact:website") or "").strip()
    if site.startswith("http://"):
        site = site[7:]
    if site and not site.startswith("https://"):
        site = "https://" + site                     # liens https seulement
    rue = " ".join(x for x in (t.get("addr:street"), t.get("addr:housenumber")) if x)
    ville = " ".join(x for x in (t.get("addr:postcode"), t.get("addr:city")) if x)
    return {"id": f"osm-{el['type']}-{el['id']}", "name": nom, "kind": "restaurant", "kind_label": label,
            "city": str(t.get("addr:city") or "").strip()[:60],
            "address": ss.adresse_sure(", ".join(x for x in (rue, ville) if x) if rue else None),
            "lat": round(float(lat), 6), "lon": round(float(lon), 6), "website": lien(nom, site, own_site),
            "hours": ss.horaires_surs(t.get("opening_hours"))}


def _osm(pays, dossier=None):
    """Les éléments OpenStreetMap d'un pays (friteries et burgers), sans doublon d'identifiant."""
    requetes = {
        "friteries": ('nwr["amenity"~"^(fast_food|restaurant)$"]["cuisine"~"(friture|frites|fries|french_fries)",i](area.a);'
                      'nwr["amenity"="fast_food"]["name"~"friterie|frituur|fritkot|fritterie|frites",i](area.a);'),
        "burgers": 'nwr["amenity"~"^(fast_food|restaurant)$"]["cuisine"~"burger",i](area.a);',
    }
    if pays == "BE":            # les autres types de fast-food
        requetes["autres"] = 'nwr["amenity"="fast_food"]["cuisine"~"^(poke|mexican|burrito|tacos|chicken|fried_chicken|kebab|pita|doner|pizza|sandwich|bagel|deli)"](area.a);'
    else:                       # France : seulement les enseignes connues
        requetes["autres"] = ('nwr["amenity"~"^(fast_food|restaurant)$"]["name"~"Pokawa|Pok[eé] ?[Hh]ouse|Chipotle|Berliner|'
                              'Bagelstein|Bagel Corner|Cojean|Exki|EXKi"](area.a);')
    els = {}
    for nom, parties in requetes.items():
        if dossier:
            liste = json.loads((Path(dossier) / f"osm-{pays}-{nom}.json").read_text(encoding="utf-8"))
        else:
            zones = [f'area["ISO3166-2"="FR-{r}"]' for r in REGIONS_FR] if pays == "FR" else \
                [f'area["ISO3166-1"="{pays}"][admin_level=2]']
            liste = []
            for zone in zones:
                q = f'[out:json][timeout:180];{zone}->.a;({parties});out tags center;'
                for url in ss.SERVEURS * 3:
                    try:
                        d = ss._curl(url, "--data-urlencode", "data=" + q, delai=200)
                        if not d.get("remark"):
                            liste += d["elements"]
                            break
                    except Exception:
                        continue
                else:
                    raise RuntimeError(f"OpenStreetMap indisponible ({pays}, {nom})")
        for el in liste:
            els[(el.get("type"), el.get("id"))] = el
    return list(els.values())


def recolter(dossier=None, seuls=("BE", "FR")):
    import build_events as be
    donnees = {p: charger(p) for p in ("BE", "FR") if p not in seuls}          # l'autre pays reste tel quel
    if donnees and FICHIER.exists():
        brut = json.loads(FICHIER.read_text(encoding="utf-8"))                  # illisible : on s'arrête ici
        if any(brut.get(p) and not donnees[p] for p in donnees):
            raise RuntimeError("l'autre pays serait effacé : rien n'est écrit")
    for pays in seuls:
        fiches = ss.sans_doublons([f for f in (fiche(el, pays, be.own_site) for el in _osm(pays, dossier)) if f])
        boite = ss.BOITE[pays]
        fiches = [f for f in fiches if boite[0] <= f["lat"] <= boite[1] and boite[2] <= f["lon"] <= boite[3]]
        if not MINIMUM[pays] <= len(fiches) <= MAXIMUM[pays]:
            raise RuntimeError(f"{pays} : {len(fiches)} restos, hors des bornes : rien n'est écrit")
        anciens = {f["id"]: f.get("website") for f in charger(pays)}
        avant = set(anciens)
        if avant and os.environ.get("FASTFOOD_FORCER") != "1":
            ids = {f["id"] for f in fiches}
            if len(ids - avant) > 0.2 * len(avant) or len(avant - ids) > 0.3 * len(avant):
                raise RuntimeError(f"{pays} : {len(ids - avant)} restos nouveaux et {len(avant - ids)} disparus d'un coup : "
                                   "à regarder avant (FASTFOOD_FORCER=1 pour accepter), rien n'est écrit")
        ss.garder_domaine(fiches, anciens)
        avec = sum(1 for f in fiches if f["website"])
        ss.verifier_sites(fiches, be.own_site, chaines=DOMAINES, strict=True)
        if avec > 40 and sum(1 for f in fiches if f["website"]) < 0.4 * avec:
            raise RuntimeError(f"{pays} : plus de 60 % des sites ne répondent pas (réseau ?) : rien n'est écrit")
        (ss.communes_belges if pays == "BE" else ss.communes_francaises)(fiches)
        for f in fiches:
            f["city"] = ss.nom_commune(f["city"])
        donnees[pays] = fiches
        print(f"{pays} : {len(fiches)} restos ({sum(1 for f in fiches if f['kind_label'] == 'Friterie')} friteries), "
              f"{sum(1 for f in fiches if f['website'])} avec leur site")

    def lignes(fiches):
        return ",\n".join(json.dumps({k: v for k, v in f.items() if v}, ensure_ascii=False, separators=(",", ":")) for f in fiches)
    provisoire = FICHIER.with_name(FICHIER.name + ".tmp")
    provisoire.write_text(
        '{"generated":' + json.dumps(datetime.now().isoformat(timespec="seconds"))
        + ',"source":"© les contributeurs d\'OpenStreetMap (licence ODbL)","BE":[\n' + lignes(donnees["BE"])
        + '\n],"FR":[\n' + lignes(donnees["FR"]) + "\n]}\n", encoding="utf-8")
    provisoire.replace(FICHIER)


def charger(pays):
    """Les restos d'un pays, [] si le fichier manque ou est illisible (les autres lieux sont publiés quand même)."""
    boite = ss.BOITE[pays]
    try:
        liste = json.loads(FICHIER.read_text(encoding="utf-8"))[pays]
        return [f for f in liste if isinstance(f, dict) and isinstance(f.get("id"), str) and f["id"].startswith("osm-")
                and isinstance(f.get("name"), str) and not ss.NOM_REFUSE.search(f["name"])
                and f.get("kind") == "restaurant" and f.get("kind_label") in LIBELLES
                and isinstance(f.get("lat"), (int, float)) and isinstance(f.get("lon"), (int, float))
                and boite[0] <= f["lat"] <= boite[1] and boite[2] <= f["lon"] <= boite[3]][:MAXIMUM[pays]]
    except Exception as ex:
        print(f"Friteries et burgers illisibles ({type(ex).__name__}), ignorés", file=sys.stderr)
        return []


def a_ajouter(restos, lieux, own_site, voisins=()):
    """Les restos à ajouter à une liste de lieux. Jamais face à un lieu déjà là (dans « lieux », ou « voisins » : la liste
    publiée) : même identifiant, même nom à moins de 150 m, même site à moins de 150 m, ou un mot qui distingue les deux
    noms à moins de 80 m. Jamais de photo ni « partenaire » : les photos viennent ensuite, comme pour les autres restos."""
    ids = {p.get("id") for p in lieux}
    nouveaux = {r["id"] for r in restos}
    cases = {}                                              # carreaux d'environ 500 m
    for p in list(lieux) + [p for p in voisins if p.get("id") not in nouveaux]:
        if isinstance(p.get("lat"), (int, float)) and isinstance(p.get("lon"), (int, float)):
            cases.setdefault((int(p["lat"] * 200), int(p["lon"] * 200)), []).append(p)

    def deja_la(r, site):
        a, b = int(r["lat"] * 200), int(r["lon"] * 200)
        nom, m = ss.plat(r["name"]), mots(r["name"])
        for p in (p for i in (-1, 0, 1) for j in (-1, 0, 1) for p in cases.get((a + i, b + j), [])):
            d = ss.km((r["lat"], r["lon"]), (p["lat"], p["lon"]))
            if d >= 0.15:
                continue
            if ss.plat(p.get("name")) == nom or (site and p.get("website") and ss.domaine(p["website"]) == ss.domaine(site)
                                                  and not ENSEIGNES.search(nom)):
                return True
            if d < 0.08 and p.get("kind") in ("restaurant", "bar", "brunch") and m & mots(p.get("name")):
                return True
        return False

    out = []
    for r in restos:
        site = lien(r["name"], r.get("website"), own_site)
        if r["id"] in ids or deja_la(r, r.get("website")):
            continue
        ids.add(r["id"])
        cases.setdefault((int(r["lat"] * 200), int(r["lon"] * 200)), []).append(r)
        out.append({**r, "image": None, "image_credit": None, "partner": False, "website": site,
                    "hours": r.get("hours"), "address": r.get("address")})
    return out


def pour_ville(ville, lieux, restos, own_site):
    """Les restos à ajouter aux lieux d'une ville française, les plus proches du centre d'abord."""
    centre = (ville["lat"], ville["lon"])
    proches = sorted((r for r in restos if abs(r["lat"] - centre[0]) < 0.2 and ss.km(centre, (r["lat"], r["lon"])) <= ss.RAYON_FR_KM),
                     key=lambda r: ss.km(centre, (r["lat"], r["lon"])))
    presse = cites()
    # la commune d'un lieu voisin (300 m) l'emporte sur celle devinée à la récolte (le centre de commune le plus proche
    # trompe au bord des grandes villes : une adresse de Paris rangée « Montrouge »)
    voisins = [(p["lat"], p["lon"], p["city"]) for p in lieux
               if p.get("city") and isinstance(p.get("lat"), (int, float)) and isinstance(p.get("lon"), (int, float))]

    def commune(r):
        d, nom = min(((ss.km((r["lat"], r["lon"]), q), q[2]) for q in voisins
                      if abs(q[0] - r["lat"]) < 0.004 and abs(q[1] - r["lon"]) < 0.005), default=(9, None))
        return nom if d <= 0.3 else r.get("city") or ville["nom"]

    return [{**r, "city": commune(r)} for r in a_ajouter([r for r in proches if connu(r, presse)], lieux, own_site)]


def deja_publiees(fichier):
    """Ceux déjà dans un places.json (repli quand fastfood.json est absent ou abîmé)."""
    try:
        return [dict(p, image=None) if cartes_vivyo.est_carte(p.get("image")) else p
                for p in json.loads(Path(fichier).read_text(encoding="utf-8"))["places"]
                if p.get("kind") == "restaurant" and p.get("kind_label") in LIBELLES and str(p.get("id", "")).startswith("osm-")]
    except Exception:
        return []


def ajouter_aux_villes():
    """Ajoute ces restos dans fr/villes/<ville>/places.json, sans toucher aux lieux déjà là."""
    import build_events as be
    fr = HERE / "fr"
    restos = charger("FR")
    if len(restos) < MINIMUM["FR"]:
        raise RuntimeError("fastfood.json incomplet : fichiers des villes inchangés")
    total = ecrits = 0
    for v in json.loads((fr / "villes.json").read_text(encoding="utf-8"))["villes"]:
        f = fr / "villes" / v["slug"] / "places.json"
        if not re.fullmatch(r"[a-z0-9-]{2,40}", v["slug"]) or fr not in f.resolve().parents or not f.exists():
            continue
        avant = f.read_text(encoding="utf-8")
        lieux = json.loads(avant)["places"]
        neufs = [q for q in (be._safe_place(r) for r in pour_ville(v, lieux, restos, be.own_site)) if q]
        texte = be.places_texte(lieux + neufs)
        while neufs and len(texte.encode("utf-8")) > ss.TAILLE_MAX_VILLE:      # les plus éloignés partent d'abord
            neufs = neufs[:int(len(neufs) * 0.9)]
            texte = be.places_texte(lieux + neufs)
        if not neufs:
            continue
        total += len(neufs)
        provisoire = f.with_name(f.name + ".tmp")
        provisoire.write_text(texte, encoding="utf-8")
        provisoire.replace(f)
        ecrits += 1
    print(f"France : {total} fiches de friteries et burgers ajoutées dans {ecrits} fichiers de villes")


if __name__ == "__main__":
    if sys.argv[1:] == ["villes"]:
        ajouter_aux_villes()
    elif not sys.argv[1:]:
        recolter()
    elif len(sys.argv) in (3, 4) and sys.argv[1] == "depuis":                  # « depuis DOSSIER BE » : la Belgique seule
        recolter(sys.argv[2], tuple(sys.argv[3:]) or ("BE", "FR"))
    else:
        sys.exit("Usage : python3 fastfood.py [villes | depuis DOSSIER [BE|FR]]")
