#!/usr/bin/env python3
"""Photos Google des lieux de France, sans rien payer (2/12/2026, REPRISE/13-france.md dans studio-apps).

Pour chaque lieu de fr/villes/<ville>/places.json qui n'a pas de photo à lui (relue à l'œil) :
  1. Google cherche son nom dans un carré d'environ 300 m autour du point OpenStreetMap ;
  2. Google cherche « nom, ville », sans carré ;
  si les deux réponses désignent la même fiche Google, c'est bien ce lieu (un voisin du carré ne sort pas pour son nom
  dans toute la ville) ; 3. on lit la liste de ses photos et on garde la première (son auteur est crédité).

Ces trois appels demandent seulement des identifiants (« Text Search Essentials IDs Only » et « Place Details
Essentials IDs Only » : gratuits et sans limite chez Google, pages de tarifs lues le 2/12/2026). Les masques sont figés
ci-dessous (MASQUE_RECHERCHE, MASQUE_FICHE) et appel() refuse tout autre masque : un champ payant ajouté par erreur
(displayName, location, rating…) ne part jamais. tester_france.py le vérifie.
La photo elle-même n'est téléchargée que par le Worker vivyo-inbox (/photo), quand quelqu'un la regarde dans l'app :
rien avant l'ouverture de la France, et plafonné par GOOGLE_PHOTOS_PER_DAY (Cloudflare).

N'écrit QUE dans fr/ : fr/cache/google_photos.json et fr/villes/<ville>/places.json. Une photo de lieu relue à l'œil
n'est jamais remplacée. Une photo Google refusée à la main : fr/lieux_revue.json → « google_refusee » {id du lieu: raison}.
La clé vient du secret GitHub GOOGLE_PLACES_KEY (jamais écrite, jamais affichée). Sans clé : on applique seulement ce
qui est déjà trouvé (c'est ce que fait lieux_fr.py sur le Mac).
"""
import hashlib, http.client, json, math, os, re, sys, threading, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

FR = Path(__file__).resolve().parent
RACINE = FR.parent
sys.path.insert(0, str(RACINE))
import build_events as be            # noqa: E402  (_google_photo, _safe_place, places_texte : les mêmes règles qu'en Belgique)
import salles_sport                  # noqa: E402  (taille maximale d'un fichier de ville)

URL_RECHERCHE = "https://places.googleapis.com/v1/places:searchText"
URL_FICHE = "https://places.googleapis.com/v1/places/"
MASQUE_RECHERCHE = "places.id"       # Text Search Essentials (IDs Only) : gratuit, sans limite
MASQUE_FICHE = "photos"              # Place Details Essentials (IDs Only) : gratuit, sans limite
ID_GOOGLE = re.compile(r"[A-Za-z0-9_-]{10,300}")
PROXY_DEFAUT = "https://vivyo-inbox.dylanlebegue35.workers.dev/photo"

CACHE_FILE = FR / "cache" / "google_photos.json"
REVUE_FILE = FR / "lieux_revue.json"
VILLES_FILE = FR / "villes.json"
TAILLE_MAX = salles_sport.TAILLE_MAX_VILLE - 50_000   # les photos s'arrêtent un peu avant la taille maximale d'un fichier de ville
MINUTES = float(os.environ.get("PHOTOS_GOOGLE_MINUTES", "50"))
MAX_APPELS = 20_000                  # par passage, quoi qu'il arrive (gratuit, mais on reste raisonnable)
APPELS_PAR_SECONDE = 4               # 240 par minute : loin du quota par minute de Google (partagé avec la Belgique)
# Passages belges (update.yml : 4 h 37, 10 h 37, 16 h 37, 22 h 37 UTC, 40 min au plus, parfois retardés par GitHub) : la même
# clé Google, le même quota par minute. Pendant ces fenêtres, on ne cherche RIEN (deuxième avis de la revue du 2/12).
FENETRES_BELGES = [(h * 60 + 20, h * 60 + 110) for h in (4, 10, 16, 22)]     # de h:20 à h+1:50, en minutes UTC
RELIRE_JOURS = {"ok": 30, "sans_photo": 30, "introuvable": 90, "pas_sur": 90}
# qui reçoit sa photo en premier : activités entre potes, musées et salles, bars, puis restos
RANG = {"salle": 1.5, "museum": 1, "sight": 1, "theatre": 1, "cinema": 1, "concert": 1,
        "bar": 2, "pub": 2, "club": 2, "brewery": 2, "karaoke": 2, "wine_bar": 2, "brunch": 3, "restaurant": 4, "fitness": 5}


class Panne(Exception):
    """Clé refusée, quota, réseau coupé, réponse illisible : on s'arrête (la suite au passage suivant)."""


class Refus(Exception):
    """Google refuse CETTE demande (HTTP 400 : nom bizarre…) : on saute le lieu."""


# Salles des événements sans affiche (2/12/2026) : la même recherche gratuite, avec le nom de la salle et la position de
# l'événement. Jamais un point de rendez-vous (randonnées RandoDate, « Parking de… », « Départ… ») ni une adresse de rue.
SALLE_NON = re.compile(r"^\s*(parking|rdv\b|rendez[- ]vous|d[ée]part|devant\b|centre[- ]ville|en ligne|lieu (à|a) (pr[ée]ciser|d[ée]finir)|"
                       r"divers|plusieurs|sur place|commune\b|village\b|ville\b)", re.I)


def cle_salle(nom, lat, lon):
    base = f"{re.sub(r'[^a-z0-9]+', '', be._plain(nom))}|{round(float(lat), 3)}|{round(float(lon), 3)}"
    return "salle-" + hashlib.sha1(base.encode()).hexdigest()[:16]


MAX_SALLES = 2_500                   # par passage : une source piégée (mille salles inventées) n'affame jamais les bars et restos


_noms_villes = None


def noms_villes():
    """Les noms des villes ouvertes, « à plat » : une « salle » qui porte le nom d'une ville n'est pas une salle (deuxième avis
    du 3/12 : sans nom de lieu, les sources mettent la commune, et Google renverrait la mairie ou un commerce)."""
    global _noms_villes
    if _noms_villes is None:
        _noms_villes = {be._plain(v.get("nom") or "") for v in lire(VILLES_FILE, {}).get("villes", []) if isinstance(v, dict)} - {""}
    return _noms_villes


def salle_valable(e):
    """Un événement dont on peut chercher la salle : sans affiche à lui, une vraie salle nommée (pas le nom de sa ville)."""
    v = (e.get("venue") or "").strip() if isinstance(e.get("venue"), str) else ""
    img = e.get("image")
    if img and not (e.get("image_lieu") and est_google(img)):
        return False
    plat = be._plain(v)
    ville = be._plain(e.get("city")) if isinstance(e.get("city"), str) else ""
    return (bool(v) and "RandoDate" not in str(e.get("source") or "") and not be.VENUE_RUE.match(v)
            and not SALLE_NON.match(v) and bool(be.distinctive_tokens(v)) and plat != ville and plat not in noms_villes())


def salles():
    """Les salles des événements sans affiche (villes et départements) : {clé: lieu à chercher}."""
    out = {}
    for f in sorted((FR / "villes").glob("*/events.json")) + sorted((FR / "departements").glob("*/events.json")):
        for e in (lire(f, {}) or {}).get("events") or []:
            try:
                if isinstance(e, dict) and salle_valable(e):
                    k = cle_salle(e["venue"], e["lat"], e["lon"])
                    out.setdefault(k, {"id": k, "name": e["venue"].strip()[:120], "lat": float(e["lat"]), "lon": float(e["lon"]),
                                       "city": e.get("city") if isinstance(e.get("city"), str) else "", "kind": "salle"})
            except (TypeError, ValueError, KeyError):
                continue
    return out


def photo_salle(e, cache, refus):
    """Pour robot_fr.py : la photo Google déjà trouvée de la salle d'un événement sans affiche → (adresse, crédit) ou None."""
    try:
        if not salle_valable(e):
            return None
        k = cle_salle(e["venue"], e["lat"], e["lon"])
    except (TypeError, ValueError, KeyError):
        return None
    v = cache.get(k)
    if not v or v.get("statut") != "ok" or v.get("nom") != e["venue"].strip()[:120] or k in refus:
        return None
    ref = v.get("ref")
    if not (isinstance(ref, str) and re.fullmatch(r"places/[\w-]+/photos/[\w-]+", ref)):
        return None
    if not be.photos_google_publiees():
        return None
    return f"{proxy()}?ref={ref}", v.get("credit") or "Google Maps"


def proxy():
    try:
        p = json.loads((RACINE / "google_places.json").read_text()).get("photo_proxy") or ""
    except Exception:
        p = ""
    return p if re.fullmatch(r"https://vivyo-inbox\.[a-z0-9-]+\.workers\.dev/photo", p) else PROXY_DEFAUT


def minutes_avant_belgique(maintenant=None):
    """0 si un passage belge peut tourner maintenant, sinon le nombre de minutes avant la prochaine fenêtre belge."""
    t = maintenant or datetime.now(timezone.utc)
    m = t.hour * 60 + t.minute
    for debut, fin in FENETRES_BELGES:
        if debut <= m < fin or debut <= m + 1440 < fin:
            return 0
    return min((debut - m) % 1440 for debut, _ in FENETRES_BELGES)


def est_google(url):
    """Photo Google mise par CE module (adresse de notre Worker), et pas une photo relue à l'œil."""
    return (isinstance(url, str) and url.startswith(proxy() + "?ref=places/")) or be.cartes.est_carte(url)


# ------------------------------------------------------------------ appels à Google (seulement des identifiants)
class Compteur:
    """Cadence (APPELS_PAR_SECONDE) et plafond (MAX_APPELS) partagés par les fils de travail."""
    def __init__(self):
        self.verrou, self.prochain, self.n = threading.Lock(), time.monotonic(), 0

    def prendre(self):
        with self.verrou:
            if self.n >= MAX_APPELS:
                raise Panne("plafond d'appels du passage atteint")
            self.n += 1
            t = max(self.prochain, time.monotonic())
            self.prochain = t + 1 / APPELS_PAR_SECONDE
        time.sleep(max(0.0, t - time.monotonic()))


COMPTEUR = Compteur()


def appel(url, masque, corps=None, cle=None):
    """Un appel à Google Places, avec un des deux masques gratuits ; tout autre masque est refusé avant de partir.
    Fiche disparue (404) : None. HTTP 400 : Refus. Le reste (403 clé ou quota, 429, 5xx, réseau) : Panne.
    La clé ne part que dans l'en-tête, jamais dans l'adresse ni dans un message."""
    recherche = url == URL_RECHERCHE and masque == MASQUE_RECHERCHE and corps is not None
    lecture = (url.startswith(URL_FICHE) and masque == MASQUE_FICHE and corps is None
               and bool(ID_GOOGLE.fullmatch(url[len(URL_FICHE):])))
    if not (recherche or lecture):
        raise Panne("appel refusé (seuls les deux appels gratuits sont permis)")
    cle = cle or os.environ.get("GOOGLE_PLACES_KEY") or ""
    if not cle:
        raise Panne("pas de clé")
    COMPTEUR.prendre()
    req = urllib.request.Request(url, data=json.dumps(corps).encode() if corps is not None else None, method="POST" if corps is not None else "GET",
                                 headers={"X-Goog-Api-Key": cle, "X-Goog-FieldMask": masque, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            data = json.loads(r.read(2_000_000).decode("utf-8", "ignore") or "{}")
    except urllib.error.HTTPError as e:
        if e.code == 404 and corps is None:
            return None
        if e.code == 400:
            raise Refus("HTTP 400")
        raise Panne(f"HTTP {e.code}")
    except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError, ValueError) as e:   # lecture coupée : Panne
        raise Panne(type(e).__name__)
    if not isinstance(data, dict) or "error" in data:
        raise Panne("réponse refusée")
    return data


def premier_id(data):
    places = (data or {}).get("places") or []
    gid = places[0].get("id") if places and isinstance(places[0], dict) else None
    return gid if isinstance(gid, str) and ID_GOOGLE.fullmatch(gid) else None


def fiche(gid, cle=None):
    """La liste des photos d'une fiche Google (identifiants seulement) → entrée du cache."""
    if not isinstance(gid, str) or not ID_GOOGLE.fullmatch(gid):
        return {"statut": "pas_sur"}
    f = appel(URL_FICHE + gid, MASQUE_FICHE, cle=cle)
    if f is None:
        return {"statut": "introuvable"}
    img, credit = be._google_photo(f, proxy())
    if not img:
        return {"statut": "sans_photo", "gid": gid}
    return {"statut": "ok", "gid": gid, "ref": img.split("?ref=", 1)[1], "credit": credit}


def chercher(p, nom_ville, cle=None, region="FR"):
    """Le lieu sur Google, s'il y est sûrement (deux recherches d'accord), puis ses photos.
    region : « FR » (ce robot) ou « BE » (8/12/2026 : le robot belge, build_events.py, s'en sert aussi pour ses lieux et
    ses hôtels, avec les mêmes appels gratuits) ; toute autre valeur redevient « FR »."""
    region = region if region in ("FR", "BE") else "FR"
    lat, lon = float(p["lat"]), float(p["lon"])
    dlat = 0.00135                                           # ~150 m de chaque côté
    dlon = dlat / max(0.2, math.cos(math.radians(lat)))
    a = appel(URL_RECHERCHE, MASQUE_RECHERCHE, {
        "textQuery": p["name"], "languageCode": "fr", "regionCode": region, "pageSize": 1,
        "locationRestriction": {"rectangle": {"low": {"latitude": lat - dlat, "longitude": lon - dlon},
                                              "high": {"latitude": lat + dlat, "longitude": lon + dlon}}}}, cle=cle)
    ida = premier_id(a)
    if not ida:
        return {"statut": "introuvable"}
    b = appel(URL_RECHERCHE, MASQUE_RECHERCHE, {
        "textQuery": f"{p['name']}, {p.get('city') or nom_ville}", "languageCode": "fr", "regionCode": region, "pageSize": 1},
        cle=cle)
    if premier_id(b) != ida:
        return {"statut": "pas_sur"}
    return fiche(ida, cle=cle)


# ------------------------------------------------------------------ fichiers
def lire(path, defaut):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return defaut


def lire_cache():
    c = lire(CACHE_FILE, {})
    lieux = c.get("lieux") if isinstance(c, dict) else None
    return {k: v for k, v in (lieux or {}).items() if isinstance(k, str) and isinstance(v, dict)}


def ecrire_cache(cache, resume=None):
    """Une ligne par lieu : les changements restent lisibles sur GitHub. Seulement des données vérifiées."""
    lignes = []
    for k in sorted(cache):
        v = cache[k]
        if not re.fullmatch(r"[\w-]{1,80}", k) or v.get("statut") not in RELIRE_JOURS:
            continue
        ref = v.get("ref")
        if v["statut"] == "ok" and not (isinstance(ref, str) and re.fullmatch(r"places/[\w-]+/photos/[\w-]+", ref)):
            continue
        propre = {c: v[c] for c in ("statut", "jour", "nom", "gid", "ref", "credit") if isinstance(v.get(c), str)}
        lignes.append(json.dumps(k) + ":" + json.dumps(propre, ensure_ascii=False, separators=(",", ":")))
    aide = ("Photos Google des lieux de France (fr/photos_google_fr.py) : fiche Google trouvée par deux recherches d'accord, "
            "appels « identifiants seulement » (gratuits). statut ok / sans_photo / introuvable / pas_sur ; relu après "
            "30 ou 90 jours. Refuser une photo à la main : fr/lieux_revue.json → google_refusee.")
    texte = ('{"_aide":' + json.dumps(aide, ensure_ascii=False) + ',"_dernier_passage":' +
             json.dumps(resume or lire(CACHE_FILE, {}).get("_dernier_passage") or {}, ensure_ascii=False) +
             ',"lieux":{\n' + ",\n".join(lignes) + "\n}}\n")
    CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = CACHE_FILE.with_suffix(".tmp")
    tmp.write_text(texte, encoding="utf-8")
    tmp.replace(CACHE_FILE)


def refusees():
    r = lire(REVUE_FILE, {}).get("google_refusee") or {}
    return set(r) if isinstance(r, dict) else set()


def a_relire(v, nom, aujourd_hui):
    """Faut-il (re)demander à Google ? Jamais cherché, nom changé sur OpenStreetMap, ou trop ancien."""
    if not v or v.get("nom") != nom:
        return True
    try:
        jour = date.fromisoformat(v.get("jour", ""))
    except ValueError:
        return True
    return jour < aujourd_hui - timedelta(days=RELIRE_JOURS.get(v.get("statut"), 30))


def appliquer(lieux, cache=None, refus=None, taille_max=TAILLE_MAX):
    """Met la photo Google trouvée sur chaque lieu qui n'a pas de photo à lui, dans l'ordre RANG, tant que le fichier
    de la ville reste sous taille_max. Une photo relue à l'œil n'est jamais touchée ; une photo Google qui n'est plus
    confirmée (ou refusée à la main) est retirée. Renvoie le nombre de photos Google mises."""
    cache = lire_cache() if cache is None else cache
    refus = refusees() if refus is None else refus
    px = proxy()
    for p in lieux:
        if est_google(p.get("image")):
            p["image"] = p["image_credit"] = None
    taille = len(be.places_texte([q for q in (be._safe_place(x) for x in lieux) if q]).encode("utf-8"))
    n = 0
    for p in sorted(lieux, key=lambda q: RANG.get(q.get("kind"), 0)):         # tri stable : l'ordre du fichier ensuite
        v = cache.get(p.get("id"))
        if (p.get("image") or not v or v.get("statut") != "ok" or v.get("nom") != p.get("name")
                or p.get("id") in refus):
            continue
        img = f"{px}?ref={v['ref']}"
        credit = v.get("credit") or "Google Maps"
        if not be.photos_google_publiees():       # 28/12 : Google ne les sert plus, la carte Vivyo à la place
            img, credit = be.cartes.carte(p.get("kind")), None
        ajout = len(img) + len((credit or "").encode("utf-8")) + 30
        if taille + ajout > taille_max:
            continue
        p["image"], p["image_credit"] = img, credit
        taille += ajout
        n += 1
    return n


def ecrire_ville(dossier, lieux):
    """Réécrit places.json au même format que lieux_fr.py (be._safe_place, photos d'abord), en gardant sa date
    (« generated ») : un fichier inchangé n'est pas réécrit."""
    f = dossier / "places.json"
    if FR not in f.resolve().parents:
        return False
    ancien = f.read_text(encoding="utf-8") if f.exists() else ""
    genere = (lire(f, {}) or {}).get("generated")
    lieux = sorted(lieux, key=lambda p: not p.get("image"))
    ok, vus = [], set()
    for p in lieux:
        q = be._safe_place(p)
        if q and q["id"] not in vus:
            vus.add(q["id"])
            ok.append(q)
    texte = be.places_texte(ok, genere if isinstance(genere, str) else None)
    if texte == ancien or len(texte.encode("utf-8")) > salles_sport.TAILLE_MAX_VILLE:
        return False
    f.write_text(texte, encoding="utf-8")
    return True


# ------------------------------------------------------------------ passage
def main():
    debut = time.monotonic()
    fin = debut + MINUTES * 60
    aujourd_hui = date.today()
    cache = lire_cache()
    villes = [v for v in lire(VILLES_FILE, {}).get("villes", []) if re.fullmatch(r"[a-z0-9-]{2,40}", v.get("slug", ""))]
    par_ville = {}
    for v in villes:
        d = FR / "villes" / v["slug"]
        par_ville[v["slug"]] = (d, (lire(d / "places.json", {}) or {}).get("places") or [])
    refus = refusees()
    cle = os.environ.get("GOOGLE_PLACES_KEY") or ""
    resume = {"jour": aujourd_hui.isoformat(), "cherches": 0, "trouves": 0, "arret": None}

    libre = minutes_avant_belgique()
    if cle and not libre:
        print("un passage belge peut tourner maintenant (même clé Google) : on ne cherche rien", flush=True)
        resume["arret"] = "fenêtre belge"
    elif cle:
        fin = min(fin, time.monotonic() + (libre - 5) * 60)      # on s'arrête 5 min avant la prochaine fenêtre belge
        # le lot : les lieux sans photo à eux, dans l'ordre RANG puis l'ordre des villes (Lille, Paris…)
        lot, vus = [], set()
        for i, v in enumerate(villes):
            for p in par_ville[v["slug"]][1]:
                pid, nom = p.get("id"), p.get("name")
                if (not isinstance(pid, str) or pid in vus or not nom or (p.get("image") and not est_google(p["image"]))
                        or pid in refus or not be.distinctive_tokens(nom) or not a_relire(cache.get(pid), nom, aujourd_hui)):
                    continue
                vus.add(pid)
                lot.append((RANG.get(p.get("kind"), 0), i, p, v["nom"]))
        n_lieux = len(lot)
        for k, sa in salles().items():            # les salles des événements sans affiche, entre les musées et les bars
            if len(lot) - n_lieux >= MAX_SALLES:
                break
            if k not in refus and a_relire(cache.get(k), sa["name"], aujourd_hui):
                lot.append((RANG["salle"], len(villes), sa, sa["city"] or "France"))
        lot.sort(key=lambda x: (x[0], x[1]))
        print(f"{len(lot)} lieux à chercher sur Google (appels gratuits), dont {len(lot) - n_lieux} salles d'événements", flush=True)
        arret = threading.Event()
        verrou = threading.Lock()

        def un(x):
            _, _, p, nom_ville = x
            if arret.is_set() or time.monotonic() > fin:
                return
            ancien = cache.get(p["id"])
            try:
                if ancien and ancien.get("nom") == p["name"] and ancien.get("gid"):
                    e = fiche(ancien["gid"], cle=cle)             # déjà trouvé : on relit seulement ses photos
                    if e["statut"] == "introuvable":
                        e = chercher(p, nom_ville, cle=cle)
                else:
                    e = chercher(p, nom_ville, cle=cle)
            except Refus:
                e = {"statut": "pas_sur"}
            except Panne as err:
                if not arret.is_set():
                    resume["arret"] = str(err)[:80]
                    print(f"  arrêt : {str(err)[:80]}", flush=True)
                arret.set()
                return
            e.update(jour=aujourd_hui.isoformat(), nom=p["name"])
            with verrou:
                cache[p["id"]] = e
                resume["cherches"] += 1
                resume["trouves"] += e["statut"] == "ok"
                if resume["cherches"] % 500 == 0:
                    ecrire_cache(cache, resume)
                    print(f"  {resume['cherches']} cherchés, {resume['trouves']} photos", flush=True)

        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(un, lot))
        if not resume["arret"] and time.monotonic() > fin:
            resume["arret"] = "temps du passage écoulé (la suite au prochain)"
    if not cle:
        print("pas de clé GOOGLE_PLACES_KEY : on applique seulement les photos déjà trouvées", flush=True)
        resume["arret"] = "pas de clé"
    resume["minutes"] = round((time.monotonic() - debut) / 60, 1)
    resume["appels"] = COMPTEUR.n
    resume["photos_connues"] = sum(1 for v in cache.values() if v.get("statut") == "ok")
    ecrire_cache(cache, resume)

    mises = ecrites = 0
    for slug, (d, lieux) in par_ville.items():
        if not lieux:
            continue
        mises += appliquer(lieux, cache, refus)
        ecrites += ecrire_ville(d, lieux)
    print(f"{resume['cherches']} lieux cherchés ({resume['appels']} appels gratuits, {resume['minutes']} min), "
          f"{resume['trouves']} photos trouvées ; {mises} photos Google mises, {ecrites} fichiers de villes réécrits", flush=True)


if __name__ == "__main__":
    main()
