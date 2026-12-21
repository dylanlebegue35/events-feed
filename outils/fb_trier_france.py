"""Trie un relevé Facebook fait en France (lecture seule, dans le Chrome de Dylan) et écrit fr/facebook_fr.json,
que fr/robot_fr.py lit comme une source de plus.

    python3 outils/fb_trier_france.py ~/Vivyo-France/facebook/brut_AAAA-MM-JJ.json            # simulation, statistiques
    python3 outils/fb_trier_france.py ~/Vivyo-France/facebook/brut_AAAA-MM-JJ.json --liste    # la liste à relire à l'œil
    python3 outils/fb_trier_france.py ~/Vivyo-France/facebook/brut_AAAA-MM-JJ.json --write    # écrit fr/facebook_fr.json

Pour retirer une fiche : ajouter son identifiant dans fr/facebook_refus.json.

Le fichier brut : {"cartes": {id: {"v": ville cherchée, "t": lignes de la carte, "img": miniature}}}.
Règles (7/12/2026) : à venir dans les 60 jours, au moins 5 intéressés ou participants, pas annulé, pas en ligne, pas une
vente à domicile ni une réunion, et un lieu placé avec certitude (adresse ou lieu connu à moins de 45 km de la ville
cherchée) : sinon l'événement est écarté plutôt que posé au hasard. Aucune photo reprise de Facebook.
Lieux placés par le géocodeur officiel français (data.geopf.fr, gratuit, sans clé) : seuls les noms et adresses publics
des lieux lui sont envoyés.
"""
import json, re, subprocess, sys, time, unicodedata
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

ICI = Path(__file__).resolve().parent
FEED = ICI.parent
sys.path.insert(0, str(FEED))
sys.path.insert(0, str(FEED / "fr"))
import robot_fr as R      # noqa: E402  (mêmes règles : pas_une_sortie, catégories, plat, km, départements)

SORTIE = FEED / "fr" / "facebook_fr.json"
COMMUNES = Path.home() / "Vivyo-France" / "communes.json"
GEO_CACHE = Path.home() / "Vivyo-France" / "facebook" / "geocache_fr.json"
JOURS = {"lundi": 0, "mardi": 1, "mercredi": 2, "jeudi": 3, "vendredi": 4, "samedi": 5, "dimanche": 6}
MOIS = {"janv": 1, "févr": 2, "mars": 3, "avr": 4, "mai": 5, "juin": 6, "juil": 7, "août": 8, "sept": 9, "oct": 10,
        "nov": 11, "déc": 12}
NOM_JOUR = list(JOURS)
NOM_MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
            "novembre", "décembre"]
STATS = re.compile(r"int[ée]ress[ée]|participant|annul[ée]", re.I)
PAS_SORTIE_FB = re.compile(
    r"groupe de parole|cercle de (parole|pardon)|pri[èe]re|\bmesse\b|webinai?re?|\ben ligne\b|\bonline\b|visio|zoom\b|"
    r"assembl[ée]e g[ée]n[ée]rale|\bAG\b|permanence|d[ée]stockage|vente (priv[ée]e|[àa] domicile)|chogan|tupperware|"
    r"coffrets? (parfum|cadeau)|parfums? (g[ée]n[ée]rique|dupe)|r[ée]union d.information|s[ée]ance d.information|"
    r"portes? ouvertes? (formation|[ée]cole)|formation|certifi|coaching|business|entrepreneur|investi|crypto|trading|"
    r"mlm|opportunit[ée]|recrut|job ?dating|don d[ue] sang|collecte|vide[- ]?maison|annul|report[ée]|complet\b|"
    r"cours (de|d')|\bcours hebdo|poker|\bTPS\b|voyage|autocar|\ben car\b|s[ée]jour|croisi[èe]re|"
    r"clases de|ateliers? de gestion|nouvelle session|inscriptions?\b|syndical|cercle de silence", re.I)

# 14/12/2026 (relevé Corse) : lieux vérifiés à la main, que ni Vivyo ni le géocodeur ne trouvent par leur nom
# (Théâtre Sant'Angelo : rue Saint-Angelo ; Sacré-Cœur et Sainte-Lucie : OpenStreetMap)
LIEUX_SURS = {
    "Théâtre San Angelo": (42.69425, 9.45017, "Bastia"),
    "Église Sacré Coeur Ajaccio": (41.91655, 8.72927, "Ajaccio"),
    "Sainte-Lucie De Porto-Vecchio, France": (41.69980, 9.34758, "Zonza"),
    "Cathédrale Santa Maria Assunta Ajaccio": (41.91738, 8.73785, "Ajaccio"),
    "San Carlu Jean Baptiste Caraffa Bastia": (42.69520, 9.44774, "Bastia"),
    # amarrée « Port d'Aval, en face d'UniLaSalle » (son site) : position = le milieu de la rue du Port d'Aval (géocodeur officiel, 15/12)
    "Péniche Célestine Amiens": (49.898204, 2.293064, "Amiens"),
}
# gardée malgré peu d'intéressés sur cette page : le même marché de Noël en affiche 34 sur son autre page
GARDES_A_LA_MAIN = {"1075455905567623"}
# concerts à billets : Facebook n'affiche pas de compteur d'intéressés pour eux
BILLETTERIE = re.compile(r"^candlelight\b", re.I)

# la page Facebook ne donne pas de rubrique : quelques mots en plus des règles du robot
CATS_FB = [("workshop", r"^\W*(atelier|stage)s?\b"), ("party", r"bachata|salsa|kizomba|milonga|\bswing\b|r[ée]veillon|jour de l.an|new year"),
           # soirées pour les jeunes (priorité du 14/12) : sans ces mots, elles tombaient en « culture »
           ("party", r"\bdj\b|karaok|blind ?test|clubbing|after ?work|\bboum\b|techno|house music|reggaet[oó]n|[ée]tudiante?s?\b.*soir|soir[ée]e\b.*(étudiant|dansante|\bdj\b|club|mousse|[ée]lectro|fluo|bda|bde)"),
           ("geek", r"cluedo|puzzle|jeux de soci[ée]t[ée]"), ("concert", r"symphoni|orchestre|\bonl\b|\bcnsmd\b|candlelight|tribute")]


# salles dont le programme est fait de concerts : un titre « Miossec + Championne » (sans le mot « concert ») y reste un concert
SALLES_CONCERT = re.compile(r"lune des pirates|p[ée]niche c[ée]lestine|brewpub la filature", re.I)


def categorie_fb(titre, lieu=""):
    cat = next((c for c, rx in CATS_FB if re.search(rx, titre, re.I)), None) or R.categorie(titre)
    if cat == "culture" and re.search(r"comedy club|stand-?up|\bimpro", titre, re.I):
        return "theatre"
    if cat == "culture" and SALLES_CONCERT.search(lieu or ""):
        return "concert"
    return cat


def propre_lieu(lieu):
    """« 6 bd des Arènes , 30 000 Nîmes, France » → « 6 bd des Arènes » ; un nom de lieu reste entier."""
    s = re.sub(r"[,\s]+(France|FR)\s*$", "", lieu)
    s = re.sub(r"[,\s]+\d{2}\s?\d{3}\b.*$", "", s) if re.search(r"\D[,\s]+\d{2}\s?\d{3}\b", s) else s
    return re.sub(r"\s+([,.])", r"\1", s).strip(" ,.-") or lieu


def lignes(c):
    return [re.sub(r"[  ]", " ", str(x)).strip() for x in (c.get("t") or []) if str(x).strip() not in ("", "Voir les détails")]


def une_date(s, auj):
    low = s.lower().strip()
    if low.startswith("demain"):
        return auj + timedelta(days=1)
    if low.startswith("aujourd"):
        return auj
    m = re.match(r"ce (\w+)", low)
    if m and m.group(1) in JOURS:
        return auj + timedelta(days=(JOURS[m.group(1)] - auj.weekday()) % 7 or 7)
    m = re.search(r"(\d{1,2})(?:er)? ([a-zéû]+)\.?(?: (\d{4}))?", low)
    if not m:
        return None
    mois = MOIS.get(m.group(2)[:4]) or MOIS.get(m.group(2)[:3])
    if not mois:
        return None
    try:
        return date(int(m.group(3) or auj.year), mois, int(m.group(1)))     # Facebook écrit l'année si ce n'est pas la nôtre
    except ValueError:
        return None


def quand(s, auj):
    """(début, fin, heure connue ?) ou None. « En cours » : sans date de fin fiable, écarté."""
    autres = re.search(r"et (\d+) autres? dates?", s)
    if autres and int(autres.group(1)) > 6:
        return "récurrent"
    s = re.sub(r"\s+(CET|CEST|UTC[+−-]\d+)", "", s)
    s = re.sub(r"\s+et \d+ autres? dates?", "", s)
    h = re.search(r"à (\d{1,2}):(\d{2})", s)
    a, _, b = s.partition(" - ")
    d1 = une_date(a, auj)
    if not d1:
        return None
    d2 = une_date(b, auj) if b else None
    if d2 and d2 < d1:
        d2 = date(d2.year + 1, d2.month, d2.day)
    try:
        debut = datetime(d1.year, d1.month, d1.day, int(h.group(1)) if h else 10, int(h.group(2)) if h else 0)
    except ValueError:
        return None
    fin = datetime(d2.year, d2.month, d2.day, 22, 0) if d2 else debut + timedelta(hours=3)
    if (fin - debut).days > 45:
        return "récurrent"
    return debut, fin, bool(h)


def interet(stats):
    total = 0
    for rx in (r"(\d[\d.,]*\s?[Kk]?)\s*int[ée]ress", r"(\d[\d.,]*\s?[Kk]?)\s*participant"):
        m = re.search(rx, stats)
        if m:
            x = m.group(1).replace(" ", "").replace(",", ".")
            try:
                total += int(float(x[:-1]) * 1000) if x[-1] in "Kk" else int(float(x))
            except ValueError:
                pass
    return total


# ------------------------------------------------------------------ placer le lieu
def charger():
    global _geo
    _geo = json.loads(GEO_CACHE.read_text()) if GEO_CACHE.exists() else {}


def geocodeur(q, lat, lon):
    """Réponses du géocodeur officiel (adresses et lieux connus), autour de la ville cherchée."""
    cle = f"{q}|{lat:.2f},{lon:.2f}"
    if cle not in _geo:
        time.sleep(0.15)
        r = subprocess.run(["curl", "-s", "--max-time", "20", "--proto", "=https", "--max-filesize", "2000000", "-G",
                            "https://data.geopf.fr/geocodage/search", "--data-urlencode", f"q={q[:180]}", "--data",
                            f"limit=5&index=address,poi&lat={lat}&lon={lon}"], capture_output=True)
        try:
            res = []
            for f in json.loads(r.stdout)["features"]:
                p = f["properties"]
                un = lambda v: (v[0] if isinstance(v, list) and v else v) or ""
                res.append({"type": p.get("_type"), "score": p.get("score", 0), "nom": str(un(p.get("name") or p.get("toponym"))),
                            "commune": str(un(p.get("city"))), "cp": [str(x) for x in (p.get("postcode") if isinstance(p.get("postcode"), list) else [p.get("postcode")]) if x],
                            "genre": p.get("category") if isinstance(p.get("category"), list) else [p.get("category") or p.get("type")],
                            "lat": f["geometry"]["coordinates"][1], "lon": f["geometry"]["coordinates"][0]})
            _geo[cle] = res
        except Exception:
            return []                      # panne : pas gardée en mémoire
    return _geo[cle]


def mots(s):
    vides = {"de", "du", "des", "la", "le", "les", "l", "d", "a", "au", "aux", "et", "en", "sur", "saint", "st", "france"}
    return {m for m in re.split(r"[^a-z0-9]+", R.plat(s)) if len(m) > 1 and m not in vides}


def osm(q):
    """OpenStreetMap, pour les bars et salles que le géocodeur officiel ne connaît pas. 1 appel par seconde au plus ;
    seul le nom public du lieu est envoyé."""
    cle = f"osm|{q}"
    if cle not in _geo:
        time.sleep(1.1)
        r = subprocess.run(["curl", "-s", "--max-time", "20", "--proto", "=https", "--max-filesize", "500000", "-A",
                            "lecture-lieux/1.0", "-G", "https://nominatim.openstreetmap.org/search", "--data-urlencode",
                            f"q={q[:150]}", "--data", "format=jsonv2&limit=3&countrycodes=fr&addressdetails=1"], capture_output=True)
        try:
            res = []
            for x in json.loads(r.stdout):
                a = x.get("address") or {}
                res.append({"nom": x.get("name") or "", "cat": x.get("category") or "", "lat": float(x["lat"]),
                            "lon": float(x["lon"]), "commune": a.get("city") or a.get("town") or a.get("village") or ""})
            _geo[cle] = res
        except Exception:
            return []                      # panne : pas gardée en mémoire
    return _geo[cle]


def placer(lieu, ville, communes, noms_communes, lieux_connus):
    """(lat, lon, commune, précision) ou None. Jamais le centre-ville « au hasard »."""
    lat0, lon0 = ville["lat"], ville["lon"]
    proche = lambda la, lo: R.km(la, lo, lat0, lon0) <= 45
    if not lieu or re.search(r"\ben ligne\b|\bonline\b|zoom|visio", lieu, re.I):
        return None
    if re.search(r"\b(Monaco|Suisse|Switzerland|Gen[èe]ve|Italia|Italie|Italy|Ventimiglia|Vintimille|Belgique)\b", lieu):
        return None
    m_lieu = mots(lieu)
    if not m_lieu or m_lieu == mots(ville["nom"]):
        return None                        # « Nîmes, France » : la ville seule, pas un lieu
    for nom, (la, lo, commune) in LIEUX_SURS.items():
        if mots(nom) <= m_lieu and proche(la, lo):
            return la, lo, commune, "lieu vérifié à la main"
    # 1) un lieu que Vivyo connaît déjà (bar, salle, musée…), par son nom
    m_ville = mots(ville["nom"])
    for p in lieux_connus:
        mp = mots(p["name"])
        if mp and (mp == m_lieu or (len(mp) >= 2 and mp <= m_lieu) or mp - m_ville == m_lieu - m_ville != set()) \
                and proche(p["lat"], p["lon"]):
            return p["lat"], p["lon"], p.get("city") or ville["nom"], "lieu connu"
    # 2) une adresse (numéro ou code postal), ou une commune citée
    # « Bazaar St-So, 292 Rue Camille Guérin, Lille » : l'adresse seule est mieux comprise
    m_adr = re.search(r"\b\d{1,4}\s?(?:bis|ter)?\s*,?\s+(?:rue|avenue|av\.|boulevard|bd|place|chemin|route|quai|all[ée]e|impasse|cours)\b.*", lieu, re.I)
    if m_adr and m_adr.start() > 0:
        lieu = m_adr.group(0).replace("//", ",")
        m_lieu = mots(lieu)
    cp = re.search(r"\b(\d{2})\s?(\d{3})\b", lieu)
    adresse = bool(cp) or bool(re.search(r"\b(rue|avenue|av\.|boulevard|bd|place|chemin|route|quai|all[ée]e|impasse|cours|montée|esplanade|parvis|square|promenade)\b", lieu, re.I))
    cite = next((n for n, ms in noms_communes if ms and ms <= m_lieu), None)
    resultats = geocodeur(lieu if (cp or cite) else f"{lieu}, {ville['nom']}", lat0, lon0)
    for r_ in resultats:
        if not proche(r_["lat"], r_["lon"]):
            continue
        if cp and r_["cp"] and not any(c.startswith(cp.group(1)) for c in r_["cp"]):
            continue
        commune_ok = mots(r_["commune"]) <= (m_lieu | mots(ville["nom"])) and bool(mots(r_["commune"]))
        if r_["type"] == "address" and adresse and r_["score"] >= 0.55 and (commune_ok or cp):
            return r_["lat"], r_["lon"], r_["commune"] or ville["nom"], "adresse"
        if r_["type"] == "poi" and "commune" not in r_["genre"] and "administratif" not in r_["genre"]:
            mn = mots(r_["nom"]) - mots(ville["nom"])
            ml = m_lieu - mots(ville["nom"])
            if mn and ml and len(mn & ml) / len(mn | ml) >= 0.6 and r_["score"] >= 0.6:
                return r_["lat"], r_["lon"], r_["commune"] or ville["nom"], "lieu public"
    # 3) un bar ou une salle cité par son seul nom : OpenStreetMap, dans la ville cherchée, nom concordant
    if not adresse:
        ml = m_lieu - m_ville
        q = lieu if m_ville <= m_lieu else f"{lieu}, {ville['nom']}"
        for r_ in (osm(q) if ml else []):
            mn = mots(r_["nom"]) - m_ville
            if r_["cat"] in ("amenity", "leisure", "tourism", "shop", "club") and proche(r_["lat"], r_["lon"]) \
                    and mn and (mn <= ml or ml <= mn) and max(map(len, mn & ml)) >= 4:
                return r_["lat"], r_["lon"], r_["commune"] or ville["nom"], "lieu public"
    return None


def resume(cat, ville, debut, h, lieu):
    q = f"le {NOM_JOUR[debut.weekday()]} {debut.day}{'er' if debut.day == 1 else ''} {NOM_MOIS[debut.month - 1]}"
    if h:
        q += f" à {debut.hour} h" + (f" {debut.minute:02d}" if debut.minute else "")
    ou = f", {lieu}" if lieu and len(lieu) < 70 and R.plat(ville) not in R.plat(lieu) else ""
    return f"À {ville}{ou}, {q}. Toutes les infos sur la page Facebook de l'événement."[:220]


def trier(brut, auj, villes, communes, lieux_de, deja):
    """(événements gardés, raisons d'écart). lieux_de(slug) : lieux connus d'une ville ;
    deja : {(titre aplati, jour): [(lat, lon), …]} des autres sources."""
    cartes = brut.get("cartes") or {}
    horizon = auj + timedelta(days=R.HORIZON_JOURS)
    par_nom = {R.plat(v["nom"]): v for v in villes}
    raisons, garde, vus = Counter(), [], set()
    textes = Counter(tuple(lignes(c)) for c in cartes.values())
    for fid, c in cartes.items():
        t = lignes(c)
        if not re.fullmatch(r"\d{6,25}", str(fid)) or len(t) < 3 or len(t) > 4 or textes[tuple(t)] > 1:
            raisons["carte illisible"] += 1
            continue
        stats = t[-1] if STATS.search(t[-1]) else ""
        corps = t[1:-1] if stats else t[1:]
        if len(corps) != 2:
            raisons["sans lieu"] += 1
            continue
        # « 𝗖𝗜𝗡𝗘 » (lettres décoratives) → « CINE » : lisible et trouvable
        titre, lieu = R.texte(unicodedata.normalize("NFKC", corps[0]), 200), R.texte(unicodedata.normalize("NFKC", corps[1]), 160)
        if not titre or not lieu:
            raisons["carte illisible"] += 1
            continue
        titre = re.sub(r"\s*\|\s*Corsica\s*$", "", titre)    # la même annonce existe avec et sans ce suffixe
        # « …, Ajaccio, 20000, Corsica, FR » ou « …// 20200 » : écritures que le géocodeur français ne comprend pas
        lieu = re.sub(r",?\s*Corsica,\s*FR\s*$", "", lieu).replace("//", ",")
        q = quand(t[0], auj)
        if q == "récurrent":
            raisons["cours ou série (plus de 7 dates)"] += 1
            continue
        if not q:
            raisons["date illisible ou « en cours »"] += 1
            continue
        debut, fin, h = q
        if debut.date() < auj:
            raisons["passé"] += 1
            continue
        if debut.date() > horizon:
            raisons["dans plus de 60 jours"] += 1
            continue
        # "officiel" : carte lue sur la page Facebook du lieu lui-même (relevé par lieu) : pas de compteur d'intéressés à exiger
        if interet(stats) < 5 and not BILLETTERIE.search(titre) and str(fid) not in GARDES_A_LA_MAIN and not c.get("officiel"):
            raisons["moins de 5 intéressés"] += 1
            continue
        if R.fb_interdit(titre, lieu):          # avant le géocodeur : rien de personnel ne lui est envoyé
            raisons["contact, lien, fête privée ou accusation"] += 1
            continue
        if R.pas_une_sortie(titre) or PAS_SORTIE_FB.search(titre) or re.search(r"annul", stats, re.I):
            raisons["pas une sortie, annulé"] += 1
            continue
        ville = par_nom.get(R.plat(c.get("v") or ""))
        if not ville:
            raisons["ville cherchée inconnue"] += 1
            continue
        if f"fb-{fid}" in R.fb_refus():
            raisons["retiré à la main (facebook_refus.json)"] += 1
            continue
        cle = (re.sub(r"\W+", "", R.plat(titre)), debut.date().isoformat())
        autour = [(co["nom"], mots(co["nom"])) for co in communes
                  if R.km(co["centre"]["coordinates"][1], co["centre"]["coordinates"][0], ville["lat"], ville["lon"]) <= 45]
        autour.sort(key=lambda x: -len(x[1]))
        pos = placer(lieu, ville, communes, autour, lieux_de(ville["slug"]))
        if not pos:
            raisons["lieu pas placé avec certitude"] += 1
            continue
        lat, lon, commune, precision = pos
        # une adresse à numéro sans lieu public connu peut être un domicile : 10 intéressés au moins (5 ailleurs)
        if precision == "adresse" and re.match(r"^\s*\d", lieu) and interet(stats) < 10 and not c.get("officiel"):
            raisons["adresse seule avec moins de 10 intéressés"] += 1
            continue
        # même titre et même jour déjà connus à moins de 15 km (pas dans toute la France)
        if any(R.km(lat, lon, la, lo) <= 15 for la, lo in deja.get(cle, [])) or cle in vus:
            raisons["déjà connu d'une autre source"] += 1
            continue
        proche = min((co for co in communes if abs(co["centre"]["coordinates"][1] - lat) < 0.3 and abs(co["centre"]["coordinates"][0] - lon) < 0.4),
                     key=lambda co: R.km(lat, lon, co["centre"]["coordinates"][1], co["centre"]["coordinates"][0]), default=None)
        if not proche or R.km(lat, lon, proche["centre"]["coordinates"][1], proche["centre"]["coordinates"][0]) > 12:
            raisons["hors de France"] += 1
            continue
        vus.add(cle)
        cat = categorie_fb(titre, lieu)
        nom_lieu = propre_lieu(lieu)
        garde.append({
            "id": f"fb-{fid}", "title": titre, "category": cat, "venue": R.texte(nom_lieu, 120) or commune, "city": commune,
            "lat": round(float(lat), 6), "lon": round(float(lon), 6),
            "start": debut.isoformat(timespec="seconds"), "end": fin.isoformat(timespec="seconds"),
            "image": None, "image_credit": None, "url": f"https://www.facebook.com/events/{fid}/",
            "page_url": f"https://www.facebook.com/events/{fid}/", "summary": resume(cat, commune, debut, h, nom_lieu),
            "price_from": None, "free": None, "hours": None if h else "Heure non précisée (voir la page Facebook)",
            "audience": [], "tags": [], "source": "Facebook (relevé)", "_dep": proche.get("codeDepartement"), "_v": ville["slug"],
        })
    return garde, raisons


def main():
    brut = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    m = re.search(r"(\d{4}-\d{2}-\d{2})", Path(sys.argv[1]).name)
    auj = date.fromisoformat(m.group(1)) if m else date.today()
    charger()
    villes = R.villes()
    communes = json.loads(COMMUNES.read_text(encoding="utf-8"))
    communes = [c for c in communes if c.get("centre")]

    # ce qui est en ligne (copie ~/Vivyo-France/etat si elle existe, plus fraîche que la branche de travail)
    etat = Path.home() / "Vivyo-France" / "etat" / "fr"
    etat = etat if etat.exists() else FEED / "fr"

    def lieux_de(slug):
        d = R.lire_json(etat / "villes" / slug / "places.json", {})
        out = []
        for p in d.get("places") or []:
            try:
                out.append({**p, "lat": float(p["lat"]), "lon": float(p["lon"])})
            except (KeyError, TypeError, ValueError):
                continue
        return [p for p in out if p.get("name")]

    deja = {}
    for f in list((etat / "villes").glob("*/events.json")) + list((etat / "departements").glob("*/events.json")):
        for e in R.lire_json(f, {}).get("events") or []:
            if not str(e.get("id", "")).startswith("fb-"):
                deja.setdefault((re.sub(r"\W+", "", R.plat(e["title"])), str(e["start"])[:10]), []).append((float(e["lat"]), float(e["lon"])))
    garde, raisons = trier(brut, auj, villes, communes, lieux_de, deja)
    GEO_CACHE.parent.mkdir(parents=True, exist_ok=True)
    GEO_CACHE.write_text(json.dumps(_geo, ensure_ascii=False), encoding="utf-8")
    print(len(garde), "gardés sur", len(brut.get("cartes") or {}))
    for r_, n in raisons.most_common():
        print(f"  {n:5}  {r_}")
    if "--liste" in sys.argv:         # à relire à l'œil avant tout envoi
        for e in garde:
            print(f"{e['id']} {e['start'][:10]} {e['title'][:70]} | {e['venue'][:40]} | {e['city']}")
    if "--write" in sys.argv:
        # les villes relevées cette fois sont remplacées (une fiche annulée ou désormais refusée disparaît) ; les autres restent
        relevees = {v["slug"] for v in villes if R.plat(v["nom"]) in {R.plat(c.get("v") or "") for c in brut["cartes"].values()}}
        ancien = R.lire_json(SORTIE, {}).get("events") or []
        neufs, retires = {e["id"] for e in garde}, R.fb_refus()
        garde += [e for e in ancien if e["id"] not in neufs and e["id"] not in retires and e.get("_v") not in relevees
                  and str(e.get("end", "")) >= auj.isoformat()]
        garde.sort(key=lambda e: (e["start"], e["id"]))
        SORTIE.write_text(json.dumps({"releve": auj.isoformat(), "events": garde}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print("écrit :", SORTIE, len(garde), "événements")


if __name__ == "__main__":
    main()
