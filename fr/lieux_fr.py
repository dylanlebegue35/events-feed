#!/usr/bin/env python3
"""Lieux des villes de France pour Vivyo (1/12/2026) : bars, restos par cuisine, activités entre potes, musées,
incontournables, clubs, cinémas, salles de concert, théâtres. Même mécanique que la Belgique (build_lieux_villes.py),
mêmes règles (clubs réservés aux membres écartés, piscines d'hôtel, bornes de vélos…), mais :
  - n'écrit QUE dans fr/ (fr/lieux.json et fr/villes/<ville>/places.json) ;
  - cherche ville par ville (rayon de la ville pour les bars, restos, musées ; ACT_KM pour les activités) ;
  - ne touche à aucun fichier de la Belgique (le cache des lieux est fr/cache/lieux.json).

Sources libres et gratuites, sans compte ni clé : OpenStreetMap (ODbL), Wikidata (CC0), Wikimedia Commons.
Photos : Commons (photo Wikidata du lieu précis), sinon photo du site officiel du lieu ; jamais pour un bar ou un resto
(logos, menus) ; jamais Google, Facebook ni Instagram. Tout se relit à l'œil sur planche (fr/lieux_revue.json).

À relancer à la main, une fois par mois suffit : python3 fr/lieux_fr.py [ville …]
"""
import json, re, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse

FR = Path(__file__).resolve().parent
RACINE = FR.parent
sys.path.insert(0, str(RACINE))
import build_events as be            # noqa: E402
import build_lieux_villes as blv     # noqa: E402  (règles des activités, Wikidata, Commons, photos des sites)
from regles_lieux import libelle_resto, fusionner_doublons   # noqa: E402

# le cache de build_lieux_villes devient celui de la France : on ne lit ni n'écrit jamais lieux_villes_cache.json
blv.CACHE_FILE = FR / "cache" / "lieux.json"
blv.CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
try:
    blv._cache = {k: v for k, v in json.loads(blv.CACHE_FILE.read_text()).items() if not k.startswith("ok|")}
except Exception:
    blv._cache = {}
blv.REVIEW_FILE = FR / "lieux_revue.json"      # (build_lieux_villes ne s'en sert que dans son main, jamais appelé ici)
import robot_fr                      # noqa: E402  (lecture sûre des pages : page_sure, revue de sécurité du 1/12/2026)
import photos_google_fr              # noqa: E402  (photos Google déjà trouvées sur GitHub, appels gratuits)
import salles_sport                  # noqa: E402  (salles de sport : salles_sport.json, sans photo)
import fastfood                      # noqa: E402  (friteries et burgers : fastfood.json)


def _site_dit_sur(site):
    """Comme build_lieux_villes._site_dit (peut-on louer un terrain, faire une balade, louer un vélo ?), mais la page est
    lue avec robot_fr.page_sure : https seulement, chaque redirection revérifiée, jamais le réseau interne du Mac."""
    if re.match(r"https://(www\.)?playtomic\.(com|io)/clubs?/", site):
        return {"location": True, "balade": False, "velo": False}
    cle = "dit|" + site
    vu = blv._cache.get(cle)
    if isinstance(vu, dict) and vu.get("sur") and str(vu.get("jour", "")) >= (datetime.now().date() - timedelta(days=30)).isoformat():
        return vu
    page = blv._sans_scripts(robot_fr.page_sure(site))
    flags = {"location": bool(blv.LOCATION.search(page)), "balade": bool(blv.BALADE.search(page)),
             "velo": bool(blv.VELO_LOC.search(page)), "jour": datetime.now().date().isoformat(), "sur": True}
    blv._cache[cle] = flags
    return flags


def photo_du_site(nom, site):
    """La photo principale du site officiel du lieu (lue sans risque), à relire ensuite sur planche."""
    cle = "sitesur|" + site
    if cle in blv._cache:
        return blv._cache[cle]
    img = None
    if be.own_site(nom, site):
        page = robot_fr.page_sure(site)
        try:
            img = be.best_image(page, site) if page else None
        except Exception:
            img = None
    blv._cache[cle] = img
    return img


# site racheté par un casino, un site porno ou un vendeur de noms de domaine (1/12, étape 2 : 7 clubs sur 138, dont un
# site porno vietnamien à la place d'une boîte de Bayonne ; ~300 restos sur 15 700). Mots entiers : « spécialiste » contient
# « cialis », « Casino de Paris » est une salle, « sexy », « cours Sextius » et Pornic sont innocents. Le lieu reste, sans son lien ni la photo de son site.
DETOURNE = re.compile(r"casinos?\b(?! (de|du|d'|barri[eè]re|th[ée][âa]tre)\b)|\bslots? (online|gacor|gratuit)|machines? à sous en ligne|"
                      r"jackpot|poker (en ligne|online)|betting|bookmaker|\bporn(o|hub)?\b|pornograph|\bxxx\b|\bsex[eo]?\b|\bphim\b|\bescorts?\b|"
                      r"\bviagra\b|\bcialis\b|domain (is )?(for sale|available)|domaine (est )?(à|a) vendre|buy this domain|"
                      r"parked (domain|free|by)|domain (is )?parked|hostinger dns|dovendi|\bsedo\b|afternic|cryptomonnaie|"
                      r"\btogel\b|\bgacor\b|\bjudi\b|\bsitus\b|chicken road|bonus sans d[ée]p[ôo]t", re.I)


def site_detourne(nom, site):
    """Vrai si la page d'accueil du site parle de casino, de porno ou de domaine à vendre (et pas le nom du lieu :
    le Casino Barrière garde son site). Lue sans risque (robot_fr.page_sure), mémorisée 30 jours."""
    cle = "detourne|" + site
    vu = blv._cache.get(cle)
    if isinstance(vu, dict) and str(vu.get("jour", "")) >= (datetime.now().date() - timedelta(days=30)).isoformat():
        return bool(vu.get("oui"))
    try:
        page = robot_fr.page_sure(site) or ""
    except Exception:
        page = ""
    t = re.search(r"<title[^>]*>(.*?)</title>", page, re.S | re.I)
    d = re.search(r"<meta[^>]+name=[\"']description[\"'][^>]+content=[\"']([^\"']*)", page, re.I)
    texte = " ".join(m.group(1) for m in (t, d) if m)[:2000]
    dans_le_nom = {m.group(0).lower() for m in DETOURNE.finditer(nom or "")}
    oui = any(m.group(0).lower() not in dans_le_nom for m in DETOURNE.finditer(texte))
    blv._cache[cle] = {"oui": oui, "jour": datetime.now().date().isoformat()}
    return oui


blv._site_dit = _site_dit_sur        # les règles des activités (regles_activite) lisent les sites de cette façon-là

VILLES_FILE = FR / "villes.json"
OUT = FR / "lieux.json"
REVUE_FILE = FR / "lieux_revue.json"
ACT_KM = 15                     # activités entre potes : jusqu'à 15 km du centre (l'app « À faire autour » va à 30 km)
OVERPASS = ["https://overpass.openstreetmap.fr/api/interpreter", "https://overpass-api.de/api/interpreter",
            "https://overpass.kumi.systems/api/interpreter", "https://overpass.private.coffee/api/interpreter"]
AREA = 'area["ISO3166-1"="FR"][admin_level=2]->.fr;'
RESTOS_MAX = 12_000             # Paris en a ~9 800 à 6 km (1/12/2026) ; au-delà, des faux lieux
BARS_MAX = 3_000
# en France, « regional » et « local » sont la cuisine française (en Belgique : « Cuisine belge »)
CUISINE_FR = {"Cuisine belge": "Cuisine française"}
# lieux de ville : (clé, valeur) d'OSM_KINDS qui ne sont pas des activités (musées, théâtres, clubs, cinémas, salles, karaokés)
VILLE_KINDS = {kv: k for kv, k in blv.OSM_KINDS.items() if k[0] not in blv.ACT_KINDS}
ACT_OSM = {kv: k for kv, k in blv.OSM_KINDS.items() if k[0] in blv.ACT_KINDS}


def villes(choix=()):
    vs = json.loads(VILLES_FILE.read_text())["villes"]
    return [v for v in vs if not choix or v["slug"] in choix]


def _demande(url, req):
    # un serveur injoignable ne doit pas faire attendre 11 minutes (1/12 : deux serveurs ne répondaient pas)
    r = subprocess.run(["curl", "-s", "--connect-timeout", "20", "--max-time", "620", "-A", blv.UA,
                        "-H", "Accept: application/json", "--data-urlencode", "data=[out:json][timeout:600];" + req, url],
                       capture_output=True)
    try:
        return json.loads(r.stdout)
    except Exception:
        raise RuntimeError(f"réponse illisible ({r.stdout[:100]!r})")


# requête témoin : des restos autour de Notre-Dame de Paris, cherchés dans la carte de France ; un serveur qui n'en
# trouve aucun n'a pas cette carte (piège belge du 25/11), et ses réponses vides ne valent rien
SONDE = AREA + 'node(area.fr)(around:500,48.8530,2.3499)["amenity"="restaurant"];out ids 3;'
_carte_ok = {}


def a_la_carte(url):
    if url not in _carte_ok:
        try:
            _carte_ok[url] = bool(_demande(url, SONDE).get("elements"))
        except Exception:
            return False          # pas de réponse : on ne sait pas (on redemandera la prochaine fois)
    return _carte_ok[url]


def overpass(requete, nom):
    """Réponse d'Overpass ; le serveur français d'abord (les serveurs allemands étaient saturés le 1/12).
    Une réponse vide n'est crue que si tous les serveurs disent la même chose (piège belge du 25/11 : un serveur à qui
    il manque la carte du pays répond « 0 lieu » sans erreur), ou si le serveur qui la donne a prouvé qu'il a la carte de
    France (requête témoin). 3/12 : trois serveurs sur quatre saturés ou éteints, et les petites villes sans bar ni
    monument dans OSM restaient sans aucun lieu."""
    vide = lambda d: "elements" in d and not d["elements"] and not d.get("remark")
    vides, last = 0, None
    for url in OVERPASS:
        try:
            d = _demande(url, requete)
            if d.get("elements") and not d.get("remark"):
                return d["elements"]
            if vide(d):
                vides += 1
                if "(area.fr)" in requete and a_la_carte(url):
                    return []
            last = d.get("remark") or "réponse vide"
        except Exception as ex:
            last = ex
        time.sleep(10)
    if vides == len(OVERPASS):
        return []
    raise RuntimeError(f"OpenStreetMap indisponible ({nom} : {last})")


def _cache_osm(cle, requete, nom):
    jour = datetime.now().strftime("%Y-%m-%d")
    c = blv._cache.get(cle)
    if isinstance(c, dict) and c.get("day") == jour:
        return c["elements"]
    els = overpass(requete, nom)
    blv._cache[cle] = {"day": jour, "elements": els}
    blv.save_cache()
    return els


def osm_ville(v):
    """Trois requêtes par ville : les restos, les bars, puis tout le reste (lieux de ville et activités)."""
    lat, lon, r = v["lat"], v["lon"], int(v["rayon_ville_km"] * 1000)
    a = int(ACT_KM * 1000)
    restos = _cache_osm(f"osm|{v['slug']}|restos", f'{AREA}(nwr(area.fr)(around:{r},{lat},{lon})["amenity"="restaurant"]["name"];);out tags center;',
                        f"restos de {v['nom']}")
    bars = _cache_osm(f"osm|{v['slug']}|bars", f'{AREA}(' + "".join(
        f'nwr(area.fr)(around:{r},{lat},{lon})["{k}"="{val}"]["name"];' for (k, val) in blv.BAR_KINDS) + ");out tags center;",
                      f"bars de {v['nom']}")
    st = []
    for (k, val), kind in VILLE_KINDS.items():
        rr = r if kind[0] in blv.IN_TOWN else a
        st.append(f'nwr(area.fr)(around:{rr},{lat},{lon})["{k}"="{val}"];')
    for (k, val), kind in ACT_OSM.items():
        st.append(f'nwr(area.fr)(around:{a},{lat},{lon})["{k}"~"(^|;){val}(;|$)"]["name"]' + ('["tourism"]' if kind[0] == "cave" else "") + ";")
    st.append(f'way(area.fr)(around:{a},{lat},{lon})["leisure"="pitch"]["sport"~"(^|;)(padel|tennis)(;|$)"];')
    st.append(f'nwr(area.fr)(around:{a},{lat},{lon})["leisure"~"^(sports_centre|sports_hall)$"]["name"];')
    st.append(f'nwr(area.fr)(around:{a},{lat},{lon})["club"~"^(sport|tennis|padel)$"]["name"];')
    st.append(f'nwr(area.fr)(around:{a},{lat},{lon})["amenity"~"^(bar|pub|cafe|restaurant)$"]["name"~"bowling|snooker|billard|pool",i];')
    autres = _cache_osm(f"osm|{v['slug']}|autres", AREA + "(" + "".join(st) + ");out tags bb center;", f"lieux de {v['nom']}")
    vis = "".join(f'nwr(area.fr)(around:{r},{lat},{lon})[{f}]["wikidata"];' for f in (
        '"tourism"="attraction"', '"historic"', '"place"="square"', '"leisure"="park"', '"building"="cathedral"',
        '"tourism"="viewpoint"', '"man_made"="tower"]["tourism"'))
    visites = _cache_osm(f"osm|{v['slug']}|visites", AREA + "(" + vis + ");out tags center;", f"monuments de {v['nom']}")
    return restos, bars, autres, visites


def _site(t):
    site = t.get("website") or t.get("contact:website") or t.get("url")
    if site and not str(site).startswith("http"):
        site = "https://" + str(site)
    return site


# Règles en plus pour la France (1/12/2026, relecture de Lille) :
# - vélos en libre-service : V'Lille, Vélib', Vélo'v… (une borne, pas une sortie) ;
# - une salle de sport municipale avec un mur d'escalade, une piste de bowling ou un billard de club n'est pas une sortie :
#   le nom doit dire l'activité, ou le site officiel (sûr) doit être là.
VELOS_PARTAGES = re.compile(r"v'?lille|velib|v[ée]lo'?v\b|v[ée]l[ôo] ?toulouse|v[³3]|vcub|bicloo|naolib|v[ée]lomagg|"
                            r"v[ée]lhop|v[ée]lo ?bleu|le ?v[ée]lo\b|levelo|ilevia|smoove|nextbike|cristolib|velivert|"
                            r"star ?le v[ée]lo|tcl|tisseo|keolis|transpole|lime|dott|tier|pony|cityscoot|bird", re.I)
NOM_DIT = {"climbing": re.compile(r"escalade|grimp|bloc|climb|vertical|arkose|hapik|block|boulder|mur", re.I),
           "bowling": re.compile(r"bowling|quilles", re.I),
           "billiards": re.compile(r"billard|snooker|pool|147", re.I),
           "trampoline": re.compile(r"trampo|jump|saut", re.I),
           "laser": re.compile(r"laser|lazer", re.I),
           "karting": re.compile(r"kart", re.I)}


def classer(el, v, terrains, trouves):
    """La même suite de règles que build_lieux_villes.osm_places (Belgique), pour un lieu OSM d'une ville de France.
    Renvoie la fiche, ou None si ce n'est pas une sortie ouverte à tous."""
    t = el.get("tags", {})
    nm = (t.get("name:fr") or t.get("name") or "").strip()
    plat_, plon = blv._centre(el)
    ref = f"{el.get('type')}/{el.get('id')}"
    if ref in terrains:
        t = dict(t, sport=";".join(x for x in [t.get("sport")] + sorted(terrains[ref]) if x))
    texts = " | ".join(str(t.get(f) or "") for f in ("name", "name:fr", "name:en", "alt_name", "brand"))
    if not nm or plat_ is None or blv.SKIP_NAME.search(blv._flat(texts)) or t.get("access") in ("private", "no", "members"):
        return None
    if blv.SCRIPTS.search(texts) or any(t.get(k) == val for (k, val) in blv.NEVER_TAGS):
        return None
    kind = next((blv.OSM_KINDS[(k, val)] for (k, val) in blv.OSM_KINDS
                 if (blv._tag(t, k, val) if blv.OSM_KINDS[(k, val)][0] in blv.ACT_KINDS else t.get(k) == val)), None)
    if not kind and t.get("amenity") in blv.NAME_KIND_AMENITIES:
        kind = next((k for rx, k in blv.NAME_KINDS if rx.search(nm)), None)
    if not kind:
        kind = next((blv.BAR_KINDS[(k, val)] for (k, val) in blv.BAR_KINDS if t.get(k) == val), None)
    if not kind:
        return None
    k0 = kind[0]
    d = be._km([plat_, plon], [v["lat"], v["lon"]])
    if (k0 in blv.IN_TOWN or k0 == "bar") and d > v["rayon_ville_km"] + 0.5:
        return None
    if k0 == "sauna" and (t.get("lgbtq") in ("primary", "only") or t.get("male") == "only"
                          or t.get("nudism") == "obligatory" or blv.SAUNA_SKIP.search(blv._flat(texts))):
        return None
    if t.get("disused") or t.get("abandoned") or "disused:amenity" in t:
        return None
    if k0 in ("kayak", "wake", "paintball", "ski") and blv.CLUB_NAME.search(blv._flat(texts)):
        return None
    club_txt = blv._flat(t.get("name") or "") if k0 == "padel" and "padel" in blv._flat(t.get("name") or "") else blv._flat(texts)
    if k0 in ("billiards", "bowling", "climbing") and blv.TENNIS_CLUB.search(club_txt):
        return None
    site = _site(t) or trouves.get(f"osm-{el['type']}-{el['id']}")
    sur = bool(site) and (site in trouves.values() or be.own_site(nm, site)
                          or bool(re.match(r"https://(www\.)?playtomic\.(com|io)/clubs?/", site)))
    if k0 in blv.ACT_KINDS:
        kind = blv.regles_activite(kind, t, nm, texts, club_txt, site if sur else None, site)
        if not kind:
            return None
        k0 = kind[0]
        bets = blv.KIDS_OR_BETS.search(blv._flat(texts))
        if bets and not (bets.group(0) == "circus" and k0 == "bowling"):
            return None
    if k0 == "cave" and t.get("tourism") not in ("attraction", "museum") and t.get("fee") not in ("yes",):
        return None
    if k0 == "ski" and t.get("landuse") != "winter_sports" and t.get("leisure") not in ("sports_centre",):
        return None
    if k0 == "climbing" and not (t.get("leisure") in ("sports_centre", "fitness_centre") or t.get("indoor") == "yes" or "building" in t):
        return None
    if k0 == "sauna" and t.get("amenity") == "public_bath" and t.get("bath:type") not in (None, "thermal", "hammam", "onsen"):
        return None
    if k0 == "bike" and (VELOS_PARTAGES.search(blv._flat(" ".join(str(t.get(x) or "") for x in ("network", "brand", "operator", "name", "website"))))
                         or not sur):
        return None                  # borne de vélos en libre-service, ou loueur sans site officiel
    if k0 in NOM_DIT and not NOM_DIT[k0].search(blv._flat(nm)) and not sur:
        return None                  # salle de sport municipale, club : le nom ne dit pas l'activité et pas de site sûr
    if k0 in blv.NEEDS_SITE and not site and not (k0 == "padel" and "padel" in blv._flat(nm) and not blv.TENNIS_CLUB.search(blv._flat(nm))):
        return None
    commune = t.get("addr:city") if d > v["rayon_ville_km"] + 1 else None
    pid = f"osm-{el['type']}-{el['id']}"
    review = k0 not in blv.NEEDS_REVIEW and k0 != "sauna" and any(t.get(k) == val for (k, val) in blv.REVIEW_TAGS)
    return {"_review": review, "id": pid, "name": nm, "kind": k0, "kind_label": kind[1],
            "city": commune or v["nom"], "address": blv.osm_address(t), "lat": plat_, "lon": plon,
            "website": site, "hours": t.get("opening_hours"), "image": None, "wikidata": t.get("wikidata"),
            "_ville": v["slug"], "_dist": round(d, 2)}


def communes(lieux):
    """La commune où se trouve chaque lieu (contour officiel), par l'API de l'État geo.api.gouv.fr (gratuite, sans clé).
    Gardée en cache par carreau de 100 m ; en cas d'échec, le lieu garde le nom de sa ville."""
    from urllib.parse import urlencode
    def cle(x):
        return f"commune|{round(x['lat'], 3)}|{round(x['lon'], 3)}"
    a_faire = sorted({cle(x) for x in lieux if cle(x) not in blv._cache})

    def demande(k):
        _, la, lo = k.split("|")
        try:
            r = subprocess.run(["curl", "-s", "--max-time", "20", "-A", blv.UA, "https://geo.api.gouv.fr/communes?" +
                                urlencode({"lat": la, "lon": lo, "fields": "nom", "format": "json"})], capture_output=True)
            d = json.loads(r.stdout)
            return k, (d[0]["nom"] if isinstance(d, list) and d and isinstance(d[0].get("nom"), str) else "")
        except Exception:
            return k, None
    with ThreadPoolExecutor(max_workers=8) as pool:
        for i, (k, nom) in enumerate(pool.map(demande, a_faire)):
            if nom is not None:
                blv._cache[k] = nom[:60]
            if i % 2000 == 1999:
                blv.save_cache()
    blv.save_cache()
    for x in lieux:
        nom = blv._cache.get(cle(x))
        if nom:
            x["city"] = nom


def restos(els, v):
    out, vus = [], set()
    for el in els:
        if len(out) >= RESTOS_MAX:
            break
        t = el.get("tags", {})
        name = (t.get("name") or "").strip()
        lat = el.get("lat") or (el.get("center") or {}).get("lat")
        lon = el.get("lon") or (el.get("center") or {}).get("lon")
        if not name or lat is None or lon is None or be.RESTO_SKIP.search(name) or t.get("access") in ("private", "no"):
            continue
        if t.get("disused") or t.get("abandoned") or blv.SCRIPTS.search(name) or blv.FERME.search(blv._flat(name)):
            continue
        cle = (name.lower(), round(lat, 3), round(lon, 3))
        if cle in vus:
            continue
        vus.add(cle)
        cuisines = [c.strip() for c in (t.get("cuisine") or "").split(";") if c.strip()]
        label = libelle_resto(cuisines, name)
        if "belgian" not in cuisines:
            label = CUISINE_FR.get(label, label)
        site = (t.get("website") or t.get("contact:website") or "").strip() or None
        if site and not re.match(r"https?://", site, re.I):
            site = "https://" + site
        rue = " ".join(x for x in (t.get("addr:street"), t.get("addr:housenumber")) if x)
        ville = " ".join(x for x in (t.get("addr:postcode"), t.get("addr:city")) if x)
        out.append({"id": f"osm-{el['type']}-{el['id']}", "name": name[:120], "kind": "restaurant", "kind_label": label,
                    "city": v["nom"], "address": ", ".join(x for x in (rue, ville) if x) or None,
                    "lat": lat, "lon": lon, "website": site, "hours": t.get("opening_hours"), "image": None, "_ville": v["slug"]})
    return out


# ------------------------------------------------------------------ Wikidata (musées et incontournables, ville par ville)
MUSEES_Q = """SELECT ?item ?itemLabel ?coord ?image ?site ?links WHERE {
  SERVICE wikibase:around { ?item wdt:P625 ?coord . bd:serviceParam wikibase:center "Point(%LON% %LAT%)"^^geo:wktLiteral .
                            bd:serviceParam wikibase:radius "%R%" . }
  ?item wdt:P31/wdt:P279* wd:Q33506 .
  FILTER NOT EXISTS { ?item wdt:P576 ?end } FILTER NOT EXISTS { ?item wdt:P3999 ?closed }
  OPTIONAL { ?item wdt:P18 ?image } OPTIONAL { ?item wdt:P856 ?site }
  ?item wikibase:sitelinks ?links .
  SERVICE wikibase:label { bd:serviceParam wikibase:language "fr,en". } }"""


def musees(v):
    q = MUSEES_Q.replace("%LON%", str(v["lon"])).replace("%LAT%", str(v["lat"])).replace("%R%", str(v["rayon_ville_km"] + 1))
    items = {}
    for r in blv.sparql(q):
        qid = r["item"]["value"].rsplit("/", 1)[-1]
        lat, lon = blv.wd_coord(r["coord"]["value"])
        label = r["itemLabel"]["value"]
        if lat is None or re.fullmatch(r"Q[0-9]+", label) or blv.NOT_VISIT.search(label):
            continue
        it = items.setdefault("wd-" + qid, {"id": "wd-" + qid, "name": label[0].upper() + label[1:], "kind": "museum",
                                            "kind_label": "Musée", "city": v["nom"], "address": None, "lat": lat, "lon": lon,
                                            "website": None, "hours": None, "image": None, "_images": [],
                                            "_links": int(r["links"]["value"]), "_ville": v["slug"]})
        if "image" in r and r["image"]["value"] not in it["_images"]:
            it["_images"].append(r["image"]["value"])
        if "site" in r and not it["website"]:
            it["website"] = r["site"]["value"]
    return items


def incontournables(v, n_max):
    minlinks = 15 if v["slug"] == "paris" else 8
    q = (blv.SIGHTS_Q.replace("%LON%", str(v["lon"])).replace("%LAT%", str(v["lat"])).replace("%R%", str(v["rayon_ville_km"] + 1))
         .replace("%MIN%", str(minlinks)).replace('"fr,nl,en"', '"fr,en"'))
    out, n = {}, 0
    for r in blv.sparql(q):
        label, classes = r["itemLabel"]["value"], r["classes"]["value"]
        if re.fullmatch(r"Q[0-9]+", label) or not blv.SIGHT_OK.search(classes) or blv.SIGHT_NO.search(classes):
            continue
        if re.search(r"church building", classes, re.I) and not re.search(r"cathedral|basilica|abbey|heritage", classes, re.I) \
                and int(r["links"]["value"]) < 30:
            continue
        plat_, plon = blv.wd_coord(r["coord"]["value"])
        if plat_ is None:
            continue
        qid = r["item"]["value"].rsplit("/", 1)[-1]
        if any(x["name"].lower() == label.lower() and be._km([x["lat"], x["lon"]], [plat_, plon]) < 0.3 for x in out.values()):
            continue
        out["wd-" + qid] = {"id": "wd-" + qid, "name": label[0].upper() + label[1:], "kind": "sight",
                            "kind_label": "Incontournable", "city": v["nom"], "address": None, "lat": plat_, "lon": plon,
                            "website": r.get("site", {}).get("value"), "hours": None, "image": None,
                            "_images": [r["image"]["value"]], "_links": int(r["links"]["value"]), "_ville": v["slug"]}
        n += 1
        if n >= n_max:
            break
    return out


VISITES_Q = """SELECT ?item ?itemLabel ?links (SAMPLE(?img) AS ?image) (SAMPLE(?s) AS ?site)
  (GROUP_CONCAT(DISTINCT ?cl; separator="|") AS ?classes) WHERE {
  VALUES ?item { %QIDS% }
  ?item wdt:P18 ?img ; wikibase:sitelinks ?links .
  FILTER NOT EXISTS { ?item wdt:P576 ?end }
  OPTIONAL { ?item wdt:P856 ?s }
  OPTIONAL { ?item wdt:P31 ?c . ?c rdfs:label ?cl FILTER(LANG(?cl)="en") }
  SERVICE wikibase:label { bd:serviceParam wikibase:language "fr,en". }
} GROUP BY ?item ?itemLabel ?links"""
VISITE_NON = re.compile(r"railway|station|metro|tram|school|university|hospital|government|office|company|organization|"
                        r"museum|gallery|stadium|arena|cemetery|prison|barracks|hotel|restaurant|shop\b|street|road|"
                        r"commune|municipality|department|district|neighbo|skyscraper|bridge|war memorial|grave|tomb|"
                        r"plaque|statue|bust|sculpture|stele|boundary|marker|well\b|cross\b|wayside", re.I)


def incontournables_osm(els, v, deja, n_max):
    """Les lieux d'OSM qui se visitent (place, monument, attraction, parc) et qui ont une page Wikidata avec photo,
    classés par nombre de langues de Wikipédia : les plus connus de la ville."""
    pos = {}
    for el in els:
        q = (el.get("tags") or {}).get("wikidata")
        la, lo = blv._centre(el)
        if isinstance(q, str) and re.fullmatch(r"Q[0-9]{1,12}", q) and la is not None and "wd-" + q not in deja:
            pos[q] = (la, lo)
    lignes = []
    qids = sorted(pos)
    for i in range(0, len(qids), 120):
        try:
            lignes += blv.sparql(VISITES_Q.replace("%QIDS%", " ".join("wd:" + q for q in qids[i:i + 120])))
        except Exception as ex:
            print(f"  ! Wikidata (monuments) : {ex}", file=sys.stderr)
    mini = 10 if v["slug"] == "paris" else 4
    out = {}
    for r in sorted(lignes, key=lambda r: -int(r["links"]["value"])):
        qid = r["item"]["value"].rsplit("/", 1)[-1]
        label, classes, links = r["itemLabel"]["value"], r.get("classes", {}).get("value", ""), int(r["links"]["value"])
        if links < mini or re.fullmatch(r"Q[0-9]+", label) or VISITE_NON.search(classes) or qid not in pos:
            continue
        if re.search(r"church building|chapel|parish", classes, re.I) and not re.search(r"cathedral|basilica|abbey", classes, re.I) and links < 25:
            continue
        la, lo = pos[qid]
        if any(be._km([x["lat"], x["lon"]], [la, lo]) < 0.05 for x in list(deja.values()) + list(out.values())):
            continue
        out["wd-" + qid] = {"id": "wd-" + qid, "name": label[0].upper() + label[1:], "kind": "sight",
                            "kind_label": "Incontournable", "city": v["nom"], "address": None, "lat": la, "lon": lo,
                            "website": r.get("site", {}).get("value"), "hours": None, "image": None,
                            "_images": [r["image"]["value"]], "_links": links, "_ville": v["slug"]}
        if len(out) >= n_max:
            break
    return out


_MOTS_MUSEE = re.compile(r"\b(mus[ée]e|maison|de|du|des|d|l|la|le|les|lille|paris|marseille|lyon)\b")


def sans_doublons_wikidata(ville):
    """Deux pages Wikidata pour le même lieu (« Hospice Comtesse » et « Musée de l'Hospice Comtesse ») : on garde la plus connue."""
    wd = sorted((x for x in ville.values() if x["id"].startswith("wd-")), key=lambda x: -x.get("_links", 0))
    for i, a in enumerate(wd):
        for b in wd[i + 1:]:
            if a["id"] not in ville or b["id"] not in ville or be._km([a["lat"], a["lon"]], [b["lat"], b["lon"]]) > 0.12:
                continue
            na, nb = (re.sub(r"\s+", " ", _MOTS_MUSEE.sub(" ", re.sub(r"[^a-z0-9 ]", " ", blv._flat(x["name"])))).strip() for x in (a, b))
            if na and nb and (na in nb or nb in na):
                ville.pop(b["id"], None)


# ------------------------------------------------------------------ assemblage
def main(choix=()):
    debut = time.time()
    vs = villes(choix)
    revue = json.loads(REVUE_FILE.read_text()) if REVUE_FILE.exists() else {}
    trouves = {k: u for k, u in (revue.get("sites_trouves") or {}).items()
               if isinstance(k, str) and isinstance(u, str) and re.match(r"https://[^\s\"<>]+$", u)}
    ancien = json.loads(OUT.read_text()) if OUT.exists() else {}
    # les clubs, karaokés et saunas pas encore relus sont gardés à part (« en_attente ») : sans ça, une relance sans
    # ville (« aucune ») les perdait avant qu'on ait pu les accepter (1/12, étape 2)
    precedent = ancien.get("lieux", []) + ancien.get("en_attente", [])
    # un lieu peut compter pour deux villes proches (une activité entre Nice et Antibes) : il est rangé par « ville|id »,
    # pour que la deuxième ville ne le retire pas de la première (1/12, étape 2)
    cle = lambda p: f"{p['_ville']}|{p['id']}"
    lieux = {cle(p): p for p in precedent if p.get("_ville") not in {v["slug"] for v in vs}}   # les autres villes restent
    resume = {}
    for v in vs:
        t0 = time.time()
        print(f"{v['nom']}…", flush=True)
        try:
            els_restos, els_bars, els_autres, els_visites = osm_ville(v)
        except Exception as ex:
            print(f"  ! {v['nom']} : {ex} (la ville garde ses lieux précédents)", file=sys.stderr)
            lieux.update({cle(p): p for p in precedent if p.get("_ville") == v["slug"]})
            continue
        terrains = blv._terrains(els_autres)
        ville = {}
        try:
            ville.update(incontournables(v, 30 if v["slug"] == "paris" else 15))
            ville.update(musees(v))
            n_max = (30 if v["slug"] == "paris" else 15) - sum(1 for x in ville.values() if x["kind"] == "sight")
            if n_max > 0:
                ville.update(incontournables_osm(els_visites, v, ville, n_max))
            sans_doublons_wikidata(ville)
        except Exception as ex:
            print(f"  ! Wikidata {v['nom']} : {ex}", file=sys.stderr)
        wd = {x["id"][3:] for x in ville.values()}
        n_osm = 0
        for el in els_autres + els_bars:
            p = classer(el, v, terrains, trouves)
            if not p:
                continue
            q = p.pop("wikidata", None)
            if q and "wd-" + q in ville:           # le même musée dans Wikidata : la fiche Wikidata prend l'adresse et le site
                w = ville["wd-" + q]
                w["address"] = w["address"] or p["address"]
                w["hours"] = w["hours"] or p["hours"]
                w["website"] = w["website"] or p["website"]
                continue
            if q and re.fullmatch(r"Q[0-9]{1,12}", q):
                p["_wikidata"] = q
            dup = next((x for x in ville.values() if x["kind"] == p["kind"] and (
                blv._same_place(x["name"], p["name"], be._km([x["lat"], x["lon"]], [p["lat"], p["lon"]])) if p["kind"] == "bar"
                else be._km([x["lat"], x["lon"]], [p["lat"], p["lon"]]) < 0.15
                or (p["kind"] in blv.ACT_KINDS and be._km([x["lat"], x["lon"]], [p["lat"], p["lon"]]) < 1.0 and blv._meme_activite(x, p)))), None)
            if dup:
                dup["address"] = dup["address"] or p["address"]
                dup["hours"] = dup["hours"] or p["hours"]
                continue
            ville[p["id"]] = p
            n_osm += 1
        bars = sum(1 for x in ville.values() if x["kind"] == "bar")
        if bars > BARS_MAX:
            print(f"  ! {bars} bars : plafond {BARS_MAX}", file=sys.stderr)
        rs = restos(els_restos, v)
        ville.update({r["id"]: r for r in rs if r["id"] not in ville})
        # photos Commons des lieux OSM reliés à Wikidata (salles, cinémas, théâtres…)
        wd_imgs = blv.wikidata_photos(x.get("_wikidata") for x in ville.values() if x.get("_wikidata"))
        for x in ville.values():
            q = x.pop("_wikidata", None)
            if q and wd_imgs.get(q):
                x["_images"] = wd_imgs[q]
        for x in ville.values():
            x["_ville"] = v["slug"]
        lieux.update({cle(x): x for x in ville.values()})
        resume[v["slug"]] = {"osm": n_osm, "restos": len(rs), "wikidata": len(wd), "secondes": round(time.time() - t0)}
        print(f"  {resume[v['slug']]}", flush=True)
        time.sleep(3)

    print(f"Communes de {len(lieux)} lieux…", flush=True)
    communes(list(lieux.values()))

    # revue à l'œil : exclus, photos refusées, photo Commons ou du site choisie à la main
    exclus = set(revue.get("exclus", []))
    for k in [k for k, x in lieux.items() if x["id"] in exclus]:
        lieux.pop(k)
    # sites relus et refusés (13/12, étape 8 : domaines à vendre, rachetés, libres ou morts) : le lieu reste, sans son
    # lien ni la photo venue de ce site
    sites_refuses = set(revue.get("sites_refuses", []))
    hote = lambda u: (urlparse(u or "").hostname or "").removeprefix("www.")
    for x in lieux.values():
        if x.get("website") and hote(x["website"]) in sites_refuses:
            x["website"] = None
        for k in ("image", "photo_proposee"):
            if x.get(k) and hote(x[k]) in sites_refuses:
                x[k], x["image_credit"] = None, None
    refusees = set(revue.get("photo_refusee", []))
    choisies = revue.get("photo_choisie") or {}
    for x in lieux.values():
        f = choisies.get(x["id"])
        if isinstance(f, str) and f.startswith("http://commons.wikimedia.org/wiki/Special:FilePath/"):
            x["_images"] = [f] + [u for u in x.get("_images", []) if u != f]
    site_choisi = {k: u for k, u in (revue.get("photo_site") or {}).items()
                   if isinstance(k, str) and isinstance(u, str) and re.match(r"https://[^\s\"<>]+$", u) and not blv.LOCAL_HOST.match(u)}

    # photos : Commons d'abord (les deux premières images Wikidata), puis le site officiel (pas pour les bars et les restos)
    fichiers = [u for x in lieux.values() for u in x.get("_images", [])[:2]]
    meta = blv.commons_meta(fichiers)
    a_lire, deja_lus = [], set()
    par_id = {}
    for x in lieux.values():
        par_id.setdefault(x["id"], []).append(x)
    for x in lieux.values():
        if x["id"] in site_choisi:
            x["image"], x["image_credit"] = site_choisi[x["id"]], None
            continue
        if x["id"] in refusees:
            x["image"] = None
            continue
        if not x.get("image") and x.get("photo_proposee"):          # photo trouvée avant, en attente de relecture
            x["image"], x["image_credit"] = x["photo_proposee"], x.get("credit_propose")
        for u in x.get("_images", [])[:2]:
            m = meta.get(u)
            if m:
                x["image"], x["image_credit"] = m["url"], m["credit"]
                break
        if not x.get("image") and x.get("website") and x["kind"] not in ("restaurant", "bar") and x["id"] not in deja_lus:
            deja_lus.add(x["id"])                  # le même lieu dans deux villes : son site n'est lu qu'une fois
            a_lire.append(x)
    print(f"Photos des sites officiels : {len(a_lire)} sites à lire…", flush=True)

    def lire(x):
        try:
            return x["id"], photo_du_site(x["name"], x["website"])
        except Exception:
            return x["id"], None
    with ThreadPoolExecutor(max_workers=12) as pool:
        for k, (pid, img) in enumerate(pool.map(lire, a_lire)):
            if img and pid not in refusees:
                for x in par_id.get(pid, []):
                    if not x.get("image"):
                        x["image"] = img
            if k % 200 == 199:
                blv.save_cache()
                print(f"  {k + 1} sites lus", flush=True)
    blv.save_cache()

    # sites rachetés (casino, porno, domaine à vendre) : le lien et la photo du site partent
    noms = {}
    for x in lieux.values():
        if x.get("website"):
            noms.setdefault(x["website"], x["name"])
    with ThreadPoolExecutor(max_workers=16) as pool:
        detournes = {s for s, oui in zip(noms, pool.map(lambda s: site_detourne(noms[s], s), list(noms))) if oui}
    blv.save_cache()
    for x in lieux.values():
        if x.get("website") in detournes:
            x["website"] = None
            if x.get("image") and not re.match(r"https://(upload|thumb)\.wikimedia\.org/", x["image"]):
                x["image"], x["image_credit"] = None, None
    print(f"Sites rachetés (casino, porno, domaine à vendre) : {len(detournes)} sur {len(noms)}, liens retirés", flush=True)

    # chaque photo est vérifiée comme l'app la verra (vraie image JPEG, PNG ou WebP, 500 px au moins) : même contrôle
    # et même mémoire que les affiches des événements (fr/robot_fr.py)
    import robot_fr
    a_verifier = sorted({x["image"] for x in lieux.values() if x.get("image")})
    with ThreadPoolExecutor(max_workers=12) as pool:
        verdicts = dict(zip(a_verifier, pool.map(robot_fr.verifier_image, a_verifier)))
    robot_fr.ecrire_json(robot_fr.CACHE_IMAGES, robot_fr._cache_images, indent=0, trie=True)
    for x in lieux.values():
        v = verdicts.get(x["image"], {}) if x.get("image") else {}
        # une photo qui ne répond pas pour un moment (Wikimedia qui freine, 3/12) n'est pas perdue : relue, elle reste ;
        # pas encore relue, elle passe par la planche comme les autres (une photo perdue ici ne revenait jamais)
        if x.get("image") and not v.get("ok") and not v.get("passager"):
            x["image"], x["image_credit"] = None, None
    print(f"Photos vérifiées : {sum(1 for v in verdicts.values() if v.get('ok'))} bonnes sur {len(verdicts)}", flush=True)

    # porte de relecture (1/12, étape 2) : une photo n'est publiée que si elle a été relue à l'œil (fr/lieux_revue.json,
    # « photo_relue » : id → adresse). Les autres attendent la planche (fr/cache/photos_a_relire.json), sans être perdues.
    relues = {k: u for k, u in (revue.get("photo_relue") or {}).items() if isinstance(u, str)}
    a_relire, vus_relire = [], set()
    for x in lieux.values():
        x.pop("photo_proposee", None)
        x.pop("credit_propose", None)
        if x.get("image") and relues.get(x["id"]) != x["image"] and site_choisi.get(x["id"]) != x["image"]:
            x["photo_proposee"], x["credit_propose"] = x["image"], x.get("image_credit")
            x["image"], x["image_credit"] = None, None
            if x["id"] not in vus_relire:
                vus_relire.add(x["id"])
                a_relire.append({k: x.get(k) for k in ("id", "_ville", "kind", "name", "photo_proposee", "credit_propose", "website")})
    (FR / "cache" / "photos_a_relire.json").write_text(json.dumps(a_relire, ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"{len(a_relire)} photos de lieux en attente de relecture (fr/cache/photos_a_relire.json)", flush=True)

    # contrôle final, plafonds, ordre ; clubs, karaokés et saunas seulement après relecture à la main
    sortie, en_attente = [], []
    n_kind = {}
    for x in lieux.values():
        if x["id"].startswith(("osm-", "wd-")) and x.get("website") and not be.own_site(x["name"], x["website"]):
            x["website"] = None
        if x["kind"] == "sauna" and x["id"] not in revue.get("saunas_ok", []):
            en_attente.append(x)
            continue
        if (x["kind"] in blv.NEEDS_REVIEW or x.get("_review")) and x["id"] not in revue.get("clubs_ok", []):
            en_attente.append(x)
            continue
        cle = (x["_ville"], x["kind"])
        n_kind[cle] = n_kind.get(cle, 0) + 1
        if x["kind"] not in ("restaurant", "bar") and n_kind[cle] > blv.MAX_PER_KIND:
            continue
        sortie.append(x)
    ordre = {v["slug"]: i for i, v in enumerate(json.loads(VILLES_FILE.read_text())["villes"])}
    sortie.sort(key=lambda x: (ordre.get(x["_ville"], 99), x["kind"], -x.get("_links", 0), x["name"]))
    propres = []
    for x in sortie:
        y = {k: val for k, val in x.items() if not k.startswith("_") or k == "_ville"}
        y.pop("_review", None)
        y.update({"partner": False})
        propres.append(y)
    OUT.write_text(json.dumps({"generated": datetime.now().isoformat(timespec="seconds"),
                               "_aide": "Généré par fr/lieux_fr.py (OpenStreetMap + Wikidata + Commons). Ne pas modifier à la main : "
                                        "les relectures vont dans fr/lieux_revue.json.",
                               "lieux": propres,
                               "en_attente": [{k: val for k, val in x.items() if not k.startswith("_") or k in ("_ville", "_review")}
                                              for x in en_attente]}, ensure_ascii=False, indent=0), encoding="utf-8")
    # un fichier par ville, au format de places.json (be._safe_place : le même contrôle que la Belgique)
    salles = salles_sport.charger("FR")
    rapides = fastfood.charger("FR")
    for v in json.loads(VILLES_FILE.read_text())["villes"]:
        les = [p for p in propres if p.get("_ville") == v["slug"]]
        if not les:
            continue
        les, fusions = fusionner_doublons(les, be.own_site)
        if fusions and fusions[0][2].startswith("garde-fou"):
            les = [p for p in propres if p.get("_ville") == v["slug"]]
        # photos Google trouvées sur GitHub (photos_google_fr.py) : seulement là où il n'y a pas de photo relue à l'œil
        # les salles de sport AVANT les photos : elles comptent dans la taille du fichier, et n'ont jamais de photo
        deja = salles if len(salles) >= salles_sport.MINIMUM["FR"] else salles_sport.deja_publiees(FR / "villes" / v["slug"] / "places.json")
        les = list(les) + salles_sport.pour_ville(v, les, deja, be.own_site)
        photos_google_fr.appliquer(les)
        # friteries et burgers APRÈS les photos : ils ne font jamais perdre sa photo à un lieu déjà là (revue du 12/12)
        connus = rapides if len(rapides) >= fastfood.MINIMUM["FR"] else fastfood.deja_publiees(FR / "villes" / v["slug"] / "places.json")
        rapides_ville = fastfood.pour_ville(v, les, connus, be.own_site)
        les = list(les) + rapides_ville
        # ordre : ceux qui ont une photo d'abord (l'app les montre avant les cartes Vivyo)
        les.sort(key=lambda p: (not p.get("image"),))
        vus, ok = set(), []
        for p in les:
            q = be._safe_place(p)
            if q and q["id"] not in vus:
                vus.add(q["id"])
                ok.append(q)
        txt = be.places_texte(ok)
        en_trop = [r["id"] for r in rapides_ville]      # trop gros : les friteries et burgers les plus éloignés partent d'abord
        while en_trop and len(txt.encode("utf-8")) > salles_sport.TAILLE_MAX_VILLE:
            retires, en_trop = set(en_trop[int(len(en_trop) * 0.9):]), en_trop[:int(len(en_trop) * 0.9)]
            ok = [p for p in ok if p["id"] not in retires]
            txt = be.places_texte(ok)
        if len(txt.encode("utf-8")) > salles_sport.TAILLE_MAX_VILLE:
            print(f"  ! {v['nom']} : places.json trop gros ({len(txt.encode('utf-8')) // 1000} Ko), pas écrit", file=sys.stderr)
            continue
        d = FR / "villes" / v["slug"]
        if not re.fullmatch(r"[a-z0-9-]{2,40}", v["slug"]) or FR not in (d / "places.json").resolve().parents:
            print(f"  ! ville refusée : {v['slug']!r}", file=sys.stderr)
            continue
        d.mkdir(parents=True, exist_ok=True)
        # un fichier dont seule la date change n'est pas réécrit (sinon chaque récolte touche toutes les villes et se
        # heurte aux enregistrements des photos Google faits sur GitHub)
        sans_date = lambda t: re.sub(r'^\{"generated":"[^"]*"', "", t, count=1)
        ancien = (d / "places.json").read_text(encoding="utf-8") if (d / "places.json").exists() else None
        if ancien is None or sans_date(ancien) != sans_date(txt):
            (d / "places.json").write_text(txt, encoding="utf-8")
        par_type = {}
        for p in ok:
            par_type[p["kind"]] = par_type.get(p["kind"], 0) + 1
        print(f"{v['nom']} : {len(ok)} lieux, {sum(1 for p in ok if p.get('image'))} avec photo, "
              f"{len(txt.encode('utf-8')) // 1000} Ko · " + ", ".join(f"{k} {n}" for k, n in sorted(par_type.items(), key=lambda kv: -kv[1])[:12]))
    print(f"{len(en_attente)} clubs, karaokés ou saunas en attente de relecture (fr/lieux_revue.json : clubs_ok, saunas_ok)")
    (FR / "cache" / "en_attente.json").write_text(json.dumps(
        [{k: x.get(k) for k in ("id", "_ville", "kind", "name", "website", "address")} for x in en_attente],
        ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"fini en {int(time.time() - debut)} s")


if __name__ == "__main__":
    main(set(a for a in sys.argv[1:] if not a.startswith("-")))
