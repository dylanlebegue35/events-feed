#!/usr/bin/env python3
"""Hôtels, auberges de jeunesse et chambres d'hôtes de Belgique, pour « Dormir sur place » (app 1.7, 3/12/2026).

Source : OpenStreetMap (gratuit, licence ODbL : l'app écrit « © les contributeurs d'OpenStreetMap » sous la fiche).
Pas de note ni de photo : le nom, le type, l'adresse et le site. Les hôtels changent peu : on lance ce script à la main
(une fois par mois suffit), comme build_lieux_villes.py, puis on pousse hebergements.json.

    python3 build_hebergements.py            # écrit hebergements.json (refuse une liste anormalement courte)
    python3 build_hebergements.py --essai    # montre les chiffres sans rien écrire
    python3 build_hebergements.py --adresses # donne leur adresse aux hôtels qui n'en ont pas, SANS interroger OpenStreetMap

Chaque hôtel a son adresse vivyo.app/lieu/<adresse> (15/12/2026, un lien et un QR code pour tout le monde) : voir
adresses_hebergements.py. Elle est donnée ici, au moment où l'hôtel entre dans la liste, et ne change plus jamais.

Fichier à part (pas dans places.json) : les versions 1.3 à 1.6 de l'app lisent places.json et montreraient sinon les
hôtels dans leurs listes ; et places.json approche de la limite de 8 Mo que l'app accepte.
"""
import json
import math
import re
import subprocess
import sys
import time
import unicodedata
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "hebergements.json"
UA = "Vivyo-hebergements/1.0 (+https://vivyo.app)"
OVERPASS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter",
            "https://overpass.private.coffee/api/interpreter"]
REQUETE = ('[out:json][timeout:300];area["ISO3166-1"="BE"][admin_level=2]->.be;'
           '(nwr(area.be)["tourism"~"^(hotel|hostel|guest_house)$"]["name"];);out center tags;')
MINIMUM = 2000          # en dessous, la réponse est incomplète : on garde l'ancien fichier
LIBELLES = {"hotel": "Hôtel", "hostel": "Auberge de jeunesse", "guest_house": "Chambres d'hôtes"}
# fermé, à l'abandon, réservé (« access=private ») ou pas un vrai hébergement pour une sortie
FERME = re.compile(r"\b(closed|ferme|fermee|gesloten|geschlossen|abandoned|disused)\b", re.I)
GENERIQUES = {"hotel", "hôtel", "b&b", "b & b", "bed and breakfast", "gite", "gîte", "chambres d'hotes",
              "chambres d'hôtes", "guest house", "guesthouse", "hostel", "auberge", "vakantiewoning", "logies"}


def plat(s):
    t = unicodedata.normalize("NFKD", str(s or ""))
    return "".join(c for c in t if unicodedata.category(c) not in ("Mn", "Cf", "Cc")).casefold().strip()


def km(a, b, c, d):
    r = math.radians
    h = math.sin(r(c - a) / 2) ** 2 + math.cos(r(a)) * math.cos(r(c)) * math.sin(r(d - b) / 2) ** 2
    return 12742 * math.asin(math.sqrt(min(1.0, h)))


def overpass():
    """La liste brute ; si les 3 serveurs échouent ou répondent vide : erreur (on ne remplace jamais par une liste vide).
    Par curl, comme le reste du robot (le Python du Mac n'a pas toujours les certificats)."""
    dernier = None
    for url in OVERPASS:
        r = subprocess.run(["curl", "-s", "--max-time", "330", "-A", UA, "-H", "Accept: application/json",
                            "--data-urlencode", "data=" + REQUETE, url], capture_output=True)
        try:
            d = json.loads(r.stdout)
            if d.get("elements") and not d.get("remark"):
                return d["elements"]
            dernier = d.get("remark") or "réponse vide"
        except Exception as ex:          # serveur occupé : le suivant
            dernier = ex
        time.sleep(20)
    raise RuntimeError(f"OpenStreetMap indisponible ({dernier})")


def site(t):
    """Le site officiel, nettoyé : http(s) seulement, sans identifiant, ni adresse IP, ni paramètres de suivi
    (« ?checkInDate=2023-01-05&promotionCode=… » chez Radisson) ni ancre."""
    brut = (t.get("website") or t.get("contact:website") or "").split(";")[0].strip()
    if not brut:
        return None
    if not re.match(r"^https?://", brut, re.I):
        brut = "https://" + brut
    try:
        u = urllib.parse.urlsplit(brut)
    except ValueError:
        return None
    hote = (u.hostname or "").lower()
    if u.scheme.lower() not in ("http", "https") or not hote or "." not in hote or u.username or u.password:
        return None
    if hote == "localhost" or hote.endswith(".local") or re.fullmatch(r"[\d.]+", hote) or ":" in hote:
        return None
    propre = urllib.parse.urlunsplit((u.scheme.lower(), hote + (f":{u.port}" if u.port else ""), u.path or "/", "", ""))
    return propre if len(propre) <= 300 else None


def etoiles(t):
    m = re.match(r"^\s*([1-5])", str(t.get("stars") or ""))
    return int(m.group(1)) if m else None


def propre(s):
    """Sans caractères invisibles ni de contrôle (OpenStreetMap est modifiable par tout le monde : un nom piégé
    avec des caractères qui inversent le texte ne doit pas arriver dans l'app), espaces simples."""
    t = "".join(c for c in str(s or "") if unicodedata.category(c) not in ("Cf", "Cc", "Co", "Cs"))
    return re.sub(r"\s+", " ", t).strip()


def adresse(t):
    rue = " ".join(propre(x) for x in (t.get("addr:street"), t.get("addr:housenumber")) if x)
    ville = " ".join(propre(x) for x in (t.get("addr:postcode"), t.get("addr:city")) if x)
    return (", ".join(x for x in (rue, ville) if x) or None)


def communes():
    try:
        return [(c["nom"], c["lat"], c["lon"]) for c in json.loads((HERE / "communes.json").read_text())["communes"]
                if isinstance(c.get("nom"), str) and c.get("lat") is not None and c.get("lon") is not None]
    except Exception:
        return []


def construire(elements):
    villes = communes()
    import adresses_hebergements as ah
    lieux, ecartes = [], {"sans point": 0, "fermé ou privé": 0, "nom vague": 0, "doublon": 0, "texte suspect": 0}
    for e in elements:
        t = e.get("tags") or {}
        kind = t.get("tourism")
        nom = propre(t.get("name"))
        lat = e.get("lat", (e.get("center") or {}).get("lat"))
        lon = e.get("lon", (e.get("center") or {}).get("lon"))
        if kind not in LIBELLES or lat is None or lon is None:
            ecartes["sans point"] += 1
            continue
        if (FERME.search(plat(nom)) or t.get("access") in ("private", "no") or t.get("opening_hours") == "closed"
                or any(k.startswith(("disused:", "abandoned:", "was:")) for k in t)):
            ecartes["fermé ou privé"] += 1
            continue
        if len(nom) < 3 or plat(nom) in GENERIQUES:
            ecartes["nom vague"] += 1
            continue
        if ah.suspect(nom):          # lien, numéro de téléphone ou « vivyo » dans le nom : écarté (revue du 16/12/2026)
            ecartes["texte suspect"] += 1
            continue
        libelle = LIBELLES[kind]
        if kind == "hotel" and etoiles(t):
            libelle += f" {etoiles(t)} étoile" + ("s" if etoiles(t) > 1 else "")
        # la commune de communes.json d'abord (« Anvers », comme le reste de l'app), sinon celle de l'adresse
        ville = None
        if villes:
            proche = min(villes, key=lambda c: km(lat, lon, c[1], c[2]))
            ville = proche[0] if km(lat, lon, proche[1], proche[2]) <= 20 else None
        ville = ville or propre(t.get("addr:city"))
        adr = adresse(t) or ""
        if ah.suspect(adr):          # une adresse avec un lien ou un numéro : l'hôtel reste, sans adresse
            adr = ""
        if ah.suspect(ville):
            ville = None
        lieux.append({"id": f"osm-{e['type']}-{e['id']}", "name": nom[:120], "kind": kind, "kind_label": libelle,
                      "city": (ville or "")[:60] or None, "lat": round(float(lat), 6), "lon": round(float(lon), 6),
                      "address": adr[:300] or None, "website": site(t)})
    # le même hôtel noté deux fois (le bâtiment et un point) : même nom à moins de 150 m → on garde celui qui a un site
    lieux.sort(key=lambda p: (plat(p["name"]), p["website"] is None, p["id"]))
    gardes = []
    for p in lieux:
        if gardes and plat(gardes[-1]["name"]) == plat(p["name"]) and km(gardes[-1]["lat"], gardes[-1]["lon"], p["lat"], p["lon"]) < 0.15:
            ecartes["doublon"] += 1
            continue
        gardes.append(p)
    gardes.sort(key=lambda p: (p["city"] or "", p["name"]))
    return gardes, ecartes


def garder_photos(lieux, anciens):
    """9/12/2026 : les photos mises par le robot (build_events.py, photos_hebergements) restent sur la nouvelle liste : même
    identifiant ET même nom (un hôtel renommé sur OpenStreetMap n'est plus le même commerce). Seulement des liens https.
    Renvoie le nombre de photos gardées."""
    avant = {p.get("id"): p for p in anciens if isinstance(p, dict)}
    n = 0
    for p in lieux:
        a = avant.get(p["id"])
        if (a and a.get("name") == p["name"] and isinstance(a.get("image"), str) and a["image"].startswith("https://")
                and len(a["image"]) <= 2000 and not p.get("image")):
            p["image"] = a["image"]
            p["image_credit"] = a["image_credit"][:300] if isinstance(a.get("image_credit"), str) else None
            n += 1
    return n


def sites_refuses():
    """Domaines à vendre, rachetés ou libres (lieux_villes_revue.json → sites_refuses, 13/12)."""
    try:
        d = json.loads((HERE / "lieux_villes_revue.json").read_text(encoding="utf-8"))
        return {h for h in d.get("sites_refuses", []) if isinstance(h, str)}
    except Exception:
        return set()


def garder_adresses(lieux, anciens):
    """15/12/2026 : l'adresse d'un hôtel de la liste précédente (même identifiant) reste la sienne. Renvoie le nombre gardé."""
    import adresses_hebergements as ah
    avant = {p.get("id"): p.get("slug") for p in anciens if isinstance(p, dict)}
    n = 0
    for p in lieux:
        if ah.slug_valide(avant.get(p["id"])):
            p["slug"] = avant[p["id"]]
            n += 1
    return n


def adresses(lieux, essai=False):
    """15/12/2026 : chaque hôtel reçoit son adresse vivyo.app/lieu/<adresse>, avec la même règle que les lieux de places.json
    (nom-ville, jamais changée, jamais en double, mémoire dans hebergements_slugs.json). Sans places.json lisible on ne
    peut pas éviter les adresses des lieux : on s'arrête sans rien écrire."""
    import adresses_hebergements as ah
    import build_events as be
    try:
        par_id = ah.adresses_des_lieux(HERE / "places.json")
    except Exception as ex:
        sys.exit(f"places.json illisible ({type(ex).__name__}) : les adresses des hébergements ne sont pas faites.")
    if len(par_id) < 1000:
        sys.exit(f"places.json n'a que {len(par_id)} adresses de lieux (il en faut plus de 1000) : fichier incomplet, rien n'est fait.")
    try:
        registre = ah.lire_registre()
    except Exception as ex:
        sys.exit(f"hebergements_slugs.json illisible ({type(ex).__name__}) : on ne repart pas de zéro, les QR déjà imprimés changeraient.")
    avant = len(registre)
    nouvelles, gardees, partagees, deplacees = ah.attribuer(lieux, par_id, registre, be.slug_auto, be._couper_slug)
    if deplacees:
        print(f"  ATTENTION : {deplacees} hôtel(s) déplacé(s) vers une autre adresse (la sienne était devenue celle d'un lieu)")
    c = ah.controler(lieux, par_id)
    if any(c.values()):
        sys.exit(f"Adresses des hébergements incohérentes {c} : rien n'est écrit.")
    print(f"  adresses : {nouvelles} nouvelles, {gardees} gardées, {partagees} reprises d'un lieu de places.json "
          f"(mémoire : {avant} -> {len(registre)})")
    if not essai:
        ah.ecrire_registre(registre)


def texte(lieux, generated=None):
    """Une ligne par lieu, sans espaces de mise en page ni champs vides (comme places.json)."""
    lignes = [json.dumps({k: v for k, v in p.items() if v is not None}, ensure_ascii=False, separators=(",", ":")) for p in lieux]
    tete = json.dumps({"generated": generated or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                       "licence": "© les contributeurs d'OpenStreetMap (ODbL)"}, ensure_ascii=False, separators=(",", ":"))
    return tete[:-1] + ',"places":[\n' + ",\n".join(lignes) + "\n]}\n"


def seulement_adresses(essai):
    """--adresses : la liste actuelle, avec une adresse pour chaque hôtel qui n'en a pas (aucune requête OpenStreetMap)."""
    donnees = json.loads(OUT.read_text(encoding="utf-8"))
    lieux = [p for p in donnees["places"] if isinstance(p, dict)]
    avant = len(lieux)
    adresses(lieux, essai)
    t = texte(lieux, generated=donnees.get("generated"))
    assert len(json.loads(t)["places"]) == avant
    if essai:
        print(f"Essai : {len(t.encode()) // 1000} Ko, rien n'est écrit.")
        return
    OUT.write_text(t, encoding="utf-8")
    print(f"hebergements.json écrit ({len(t.encode()) // 1000} Ko).")


def main():
    essai = "--essai" in sys.argv
    if "--adresses" in sys.argv:
        return seulement_adresses(essai)
    lieux, ecartes = construire(overpass())
    refuses = sites_refuses()
    for p in lieux:                 # domaines relus et refusés : le lieu reste, sans son lien
        hote = (urllib.parse.urlsplit(p.get("website") or "").hostname or "").rstrip(".").removeprefix("www.")
        if hote in refuses:
            p["website"] = None
    par_type = {k: sum(1 for p in lieux if p["kind"] == k) for k in LIBELLES}
    print(f"{len(lieux)} hébergements gardés : {par_type} ; écartés : {ecartes}")
    print(f"  avec site : {sum(1 for p in lieux if p.get('website'))}, avec ville : {sum(1 for p in lieux if p.get('city'))}")
    if len(lieux) < MINIMUM:
        sys.exit(f"Liste trop courte ({len(lieux)} < {MINIMUM}) : hebergements.json n'est pas remplacé.")
    if OUT.exists():
        try:
            avant = len(json.loads(OUT.read_text())["places"])
        except Exception:
            avant = 0
        if avant and len(lieux) < 0.7 * avant:
            sys.exit(f"Liste bien plus courte qu'avant ({len(lieux)} contre {avant}) : hebergements.json n'est pas remplacé.")
    try:                                            # les photos Google déjà mises par le robot ne sont pas perdues
        gardees = garder_photos(lieux, json.loads(OUT.read_text())["places"]) if OUT.exists() else 0
    except Exception:
        gardees = 0
    print(f"  photos gardées de la liste précédente : {gardees}")
    try:                                            # l'adresse d'un hôtel déjà dans la liste ne change jamais
        garder_adresses(lieux, json.loads(OUT.read_text())["places"] if OUT.exists() else [])
    except Exception:
        pass
    adresses(lieux, essai)                          # les nouveaux hôtels reçoivent la leur (s'arrête si places.json est illisible)
    t = texte(lieux)
    json.loads(t)                                   # toujours un JSON valide
    if essai:
        print(f"Essai : {len(t.encode()) // 1000} Ko, rien n'est écrit.")
        return
    OUT.write_text(t, encoding="utf-8")
    print(f"hebergements.json écrit ({len(t.encode()) // 1000} Ko).")


if __name__ == "__main__":
    main()
