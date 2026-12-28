#!/usr/bin/env python3
"""conseils.json, le choix d'adresses par ville (28/12/2026) : python3 tests/tester_conseils.py
Sans réseau, aucun fichier modifié. Format et règles : un lieu qui existe chez nous, un besoin connu, une phrase courte,
au moins une source, aucun doublon."""
import json
import pathlib
import re
import sys
import unicodedata
from datetime import date

RACINE = pathlib.Path(__file__).resolve().parents[1]
BESOINS = {"cocktail", "biere", "vin", "danser", "potes", "date", "jouer", "manger", "calme", "petit-budget",
           "local", "brunch", "italien", "asiatique", "burger", "vegetarien", "pluie", "sport", "culture", "famille", "groupe"}
CATEGORIES = {"bar", "restaurant", "activite"}
RAYON_BE = {"Bruxelles": 7, "Anvers": 7, "Charleroi": 7, "Louvain": 5}   # km, 6 sinon
SEUIL = 15                       # une catégorie avec 15 lieux ou plus dans la ville reçoit un top 5

ok = ko = 0


def verif(nom, cond):
    global ok, ko
    if not cond:
        print("ÉCHEC " + nom)
    ok, ko = ok + bool(cond), ko + (not cond)


def slug(nom):
    t = unicodedata.normalize("NFD", nom.lower())
    return re.sub(r"[^a-z0-9]+", "-", "".join(c for c in t if unicodedata.category(c) != "Mn")).strip("-")


d = json.loads((RACINE / "conseils.json").read_text(encoding="utf-8"))
verif("version 1, date de mise à jour et villes", d.get("version") == 1 and date.fromisoformat(d["maj"]) and d.get("villes"))
noms = [v["nom"] for v in d["villes"]]
verif("aucune ville en double", len(noms) == len(set(noms)))
for v in d["villes"]:
    ville, conseils = v["nom"], v["conseils"]
    if v.get("pays") == "BE":
        # la Belgique n'a qu'un fichier de lieux : la ville, ce sont les lieux autour de son centre
        liste = [x for x in json.loads((RACINE / "places.json").read_text(encoding="utf-8"))["places"]
                 if (((x["lat"] - v["lat"]) * 111) ** 2 + ((x["lon"] - v["lon"]) * 70) ** 2) ** 0.5 <= RAYON_BE.get(ville, 6)]
        verif(f"{ville} : position en Belgique", 49.4 <= v["lat"] <= 51.6 and 2.5 <= v["lon"] <= 6.5)
    else:
        places = json.loads((RACINE / "fr" / "villes" / slug(ville) / "places.json").read_text(encoding="utf-8"))
        liste = places["places"] if isinstance(places, dict) else places
        verif(f"{ville} : position et pays", v.get("pays") == "FR" and 41 <= v["lat"] <= 51.2 and -5.5 <= v["lon"] <= 9.7)
    lieux = {x["id"]: x for x in liste}
    ids = [c["lieu"] for c in conseils]
    verif(f"{ville} : aucun lieu en double", len(ids) == len(set(ids)))
    categorie = lambda x: x["kind"] if x.get("kind") in ("bar", "restaurant") else "activite"
    verif(f"{ville} : catégories connues", all(c.get("categorie") in CATEGORIES for c in conseils))
    for cat in sorted(CATEGORIES):
        du_type = [c for c in conseils if c.get("categorie") == cat]
        ici = sum(categorie(x) == cat for x in liste)
        if ici < SEUIL:
            verif(f"{ville} / {cat} : moins de {SEUIL} lieux, pas de top", not du_type)
            continue
        verif(f"{ville} / {cat} : au moins 3 adresses ({len(du_type)})", len(du_type) >= 3)
        verif(f"{ville} / {cat} : rangs de 1 à {len(du_type)} sans trou",
              sorted(c["rang"] for c in du_type) == list(range(1, len(du_type) + 1)))
        top = [c for c in du_type if c.get("rang", 99) <= 5]
        verif(f"{ville} / {cat} : au moins 3 besoins principaux différents dans le top 5",
              len({c["besoins"][0] for c in top if c.get("besoins")}) >= 3)
        for c in top:
            domaines = {".".join(u.split("/")[2].split(".")[-2:]) for u in c.get("sources", []) if re.match(r"https?://", u)}
            verif(f"{ville} / {c.get('nom')} : top 5, deux sources indépendantes", len(domaines) >= 2)
        principaux = [c["besoins"][0] for c in du_type if c.get("besoins")]
        for b in sorted(set(principaux) - {"manger"}):
            verif(f"{ville} / {cat} : 3 choix au plus en « {b} » ({principaux.count(b)})", principaux.count(b) <= 3)
    for c in conseils:
        verif(f"{ville} / {c.get('nom')} : catégorie du lieu", c.get("lieu") in lieux and categorie(lieux[c["lieu"]]) == c.get("categorie"))
    for c in conseils:
        n = f"{ville} / {c.get('nom')}"
        verif(f"{n} : lieu connu chez nous", c.get("lieu") in lieux)
        verif(f"{n} : même nom que dans nos lieux",
              c.get("lieu") in lieux and slug(c["nom"]) == slug(lieux[c["lieu"]]["name"]))
        b = c.get("besoins") or []
        verif(f"{n} : besoins connus, sans doublon", bool(b) and set(b) <= BESOINS and len(b) == len(set(b)))
        phrase = (c.get("phrase") or {}).get("fr") or ""
        verif(f"{n} : phrase de 90 signes au plus ({len(phrase)})", 10 <= len(phrase) <= 90)
        verif(f"{n} : autres langues, 90 signes au plus", all(10 <= len(t) <= 90 for t in c["phrase"].values()))
        verif(f"{n} : pas de « meilleur »", "meilleur" not in phrase.lower())
        s = c.get("sources") or []
        verif(f"{n} : source web, ni Facebook ni Instagram", bool(s) and all(
            re.match(r"https?://", u) and not re.search(r"(facebook|instagram)\.com", u) for u in s))
        verif(f"{n} : date de vérification", bool(date.fromisoformat(c.get("verifie_le") or "")))

print(f"{ok} OK, {ko} échec(s)")
sys.exit(1 if ko else 0)
