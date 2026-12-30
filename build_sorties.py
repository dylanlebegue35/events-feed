#!/usr/bin/env python3
"""Fabrique les pages « Que faire à <ville> ce week-end ? » de vivyo.app à partir de events.json.

    python3 build_sorties.py                     # écrit sorties/<ville>.html, sorties/index.html, sorties/lieu/<slug>.html
                                                 # et sorties/evenement/<id>.html (événements des lieux qui ont un slug)
    python3 build_sorties.py --maintenant 2026-11-13T18:00   # pour tester un autre moment

Le robot lance ce script après build_events.py, 4 fois par jour. Le Worker vivyo-sorties sert
ensuite ces pages sous https://vivyo.app/sorties/<ville>.

Tout ce qui vient des événements (titres, lieux, liens) est échappé : ces textes viennent de pages
web lues par l'IA et ne doivent jamais pouvoir injecter du HTML dans vivyo.app.
"""
import argparse
import concurrent.futures
import html
import json
import math
import re
import ssl
import sys
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

# QR code et bloc « Partager cette page » (15/12/2026) : copie de marketing/qr/qr_svg.py (dépôt studio-apps),
# Python pur, rien à installer sur GitHub Actions. Le script du bloc est autorisé par son empreinte dans la CSP
# du Worker vivyo-sorties : ne pas modifier qr_svg.py ici sans refaire la même chose là-bas.
from qr_svg import bloc_partage

ICI = Path(__file__).resolve().parent
SORTIE = ICI / "sorties"
BRUXELLES = ZoneInfo("Europe/Brussels")
SITE = "https://vivyo.app"

# ville : (nom affiché, latitude, longitude, rayon en km). Une ville ajoutée ici doit aussi
# être ajoutée dans VILLES de sorties-worker/worker.js (dépôt studio-apps), sinon sa page reste en 404.
VILLES = {
    "liege": ("Liège", 50.6326, 5.5797, 12),
    "bruxelles": ("Bruxelles", 50.8467, 4.3525, 10),
    "namur": ("Namur", 50.4674, 4.8718, 12),
    "mons": ("Mons", 50.4542, 3.9567, 12),
    "charleroi": ("Charleroi", 50.4108, 4.4446, 12),
    "louvain-la-neuve": ("Louvain-la-Neuve", 50.6681, 4.6118, 8),
}

# France (30/12/2026) : les grandes villes qui avaient au moins 12 sorties chaque week-end de janvier. Leurs événements
# viennent de fr/villes/<ville>/events.json (robot_fr.py, une fois par jour). Même règle que plus haut : à ajouter aussi
# dans VILLES_FR de sorties-worker/worker.js. Une ville ne va jamais dans les deux listes.
VILLES_FR = {
    "paris": ("Paris", 48.8566, 2.3522, 12),
    "lyon": ("Lyon", 45.7578, 4.8320, 12),
    "marseille": ("Marseille", 43.2965, 5.3698, 12),
    "toulouse": ("Toulouse", 43.6045, 1.4440, 12),
    "bordeaux": ("Bordeaux", 44.8378, -0.5792, 12),
    "nantes": ("Nantes", 47.2184, -1.5536, 12),
    "lille": ("Lille", 50.6372, 3.0633, 12),
    "montpellier": ("Montpellier", 43.6109, 3.8772, 12),
    "rennes": ("Rennes", 48.1113, -1.6800, 12),
    "strasbourg": ("Strasbourg", 48.5734, 7.7521, 12),
    "metz": ("Metz", 49.1193, 6.1757, 12),
    "nancy": ("Nancy", 48.6921, 6.1844, 12),
}
PAGES = {**VILLES, **VILLES_FR}

CATEGORIES = {
    "concert": "Concert", "theatre": "Théâtre", "party": "Soirée", "fair": "Salon", "sport": "Sport",
    "food": "Gastronomie", "cinema": "Cinéma", "family": "En famille", "talks": "Rencontre",
    "workshop": "Atelier", "culture": "Culture", "outdoor": "Plein air", "festival": "Festival",
    "geek": "Geek", "flea": "Brocante", "expo": "Expo", "motorsport": "Sport auto", "wellness": "Bien-être",
}
JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre",
        "octobre", "novembre", "décembre"]
SECOURS = ICI / "fallback_images.json"          # photos libres de droit par catégorie (les mêmes que l'app)
CACHE_IMAGES = ICI / "sorties_images.json"      # photos déjà vérifiées : on ne les revérifie que tous les 2 jours
NAVIGATEUR = "Mozilla/5.0 (compatible; VivyoBot/1.0; +https://vivyo.app)"
HEURE_INCONNUE = "T10:00:00"   # le robot met 10 h quand la page ne donne pas l'heure
MAX_PAR_PAGE = 60
LIEUX = ICI / "places.json"     # les lieux qui ont une adresse courte (« slug ») ont leur page vivyo.app/lieu/<slug>
# 9/12/2026 : tous les lieux ont maintenant une adresse (liens des pubs Instagram), mais seuls ceux dont l'adresse est
# fixée à la main ici (partenaires, QR imprimés) ont une page fabriquée par le robot, avec leurs dates. Les autres :
# petite page faite à la volée par le Worker vivyo-sorties à partir de places.json (rien de plus dans le dépôt).
CHOISIS = ICI / "lieux_choisis.json"
APP_ID = "6833678212"
APP_STORE = f"https://apps.apple.com/be/app/id{APP_ID}"
APP_STORE_FRANCE = f"https://apps.apple.com/app/id{APP_ID}"    # sans pays : la boutique de la personne
FRANCE = ICI / "fr" / "villes"
MAX_PAR_LIEU = 40
JOURS_LIEU = 120               # les événements d'un lieu jusqu'à 4 mois à l'avance
MAX_EN_CE_MOMENT = 6


def e(texte):
    return html.escape(str(texte or ""), quote=True)


def lien_sur(url, https_seulement=False):
    """Uniquement http(s), sinon rien : un lien javascript: ou data: ne doit jamais sortir, ni « https://vivyo.app@site-pirate.com »
    (un identifiant devant le vrai site, qui trompe l'œil)."""
    if not isinstance(url, str) or len(url) > 2000:
        return None
    url = url.strip()
    ok = url.startswith("https://") or (not https_seulement and url.startswith("http://"))
    hote = re.split(r"[/?#]", url.split("://", 1)[-1])[0]
    return url if ok and hote and "@" not in hote and not any(c in '"<>\\ \n\r\t' or "\ud800" <= c <= "\udfff" for c in url) else None


COURRIEL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")


def texte(valeur, maxi):
    """Un texte propre : jamais autre chose qu'une chaîne, sans caractères de contrôle ni d'inversion
    du sens d'écriture, et pas plus long que maxi."""
    if not isinstance(valeur, str):
        return ""
    propre = "".join(" " if unicodedata.category(c) in ("Cc", "Cf", "Cs", "Zl", "Zp") else c for c in valeur)
    propre = " ".join(propre.split())
    return propre if len(propre) <= maxi else propre[:maxi - 1].rstrip() + "…"


def nombre(valeur, mini, maxi):
    if isinstance(valeur, bool) or not isinstance(valeur, (int, float)) or not math.isfinite(valeur):
        return None
    return valeur if mini <= valeur <= maxi else None


BELGIQUE_CADRE = (49, 52, 2, 7)       # latitudes puis longitudes acceptées
FRANCE_CADRE = (41, 52, -6, 10)


def nettoyer(brut, cadre=BELGIQUE_CADRE):
    """Recopie seulement les champs utiles, au bon type. Tout le reste est ignoré."""
    if not isinstance(brut, dict):
        return None
    ev = {
        "title": texte(brut.get("title"), 140),
        "venue": texte(brut.get("venue"), 100),
        "address": texte(brut.get("address"), 200),
        "city": texte(brut.get("city"), 60),
        "category": brut.get("category") if isinstance(brut.get("category"), str) else "",
        "lat": nombre(brut.get("lat"), *cadre[:2]),
        "lon": nombre(brut.get("lon"), *cadre[2:]),
        "start": brut.get("start") if isinstance(brut.get("start"), str) else "",
        "end": brut.get("end") if isinstance(brut.get("end"), str) else None,
        "url": brut.get("url") if isinstance(brut.get("url"), str) else None,
        "page_url": brut.get("page_url") if isinstance(brut.get("page_url"), str) else None,
        "image": brut.get("image") if isinstance(brut.get("image"), str) else None,
        "id": brut.get("id") if isinstance(brut.get("id"), str) else "",
        "image_credit": texte(brut.get("image_credit"), 160),
        "summary": COURRIEL.sub("", texte(brut.get("summary"), 300)).strip(),
        "free": brut.get("free") is True,
        "price_from": nombre(brut.get("price_from"), 0.01, 10000),
        "source": texte(brut.get("source"), 80),
        "hours": texte(brut.get("hours"), 2000),
    }
    return ev if ev["title"] and ev["lat"] is not None and ev["lon"] is not None and ev["start"] else None


def km(lat1, lon1, lat2, lon2):
    r = math.radians
    x = r(lon2 - lon1) * math.cos(r((lat1 + lat2) / 2))
    return 6371 * math.hypot(x, r(lat2 - lat1))


def lire_date(texte):
    try:
        d = datetime.fromisoformat(str(texte)[:19])
        d = d.replace(tzinfo=BRUXELLES) if d.tzinfo is None else d.astimezone(BRUXELLES)
        d + timedelta(days=4)   # une date au bord du calendrier ferait planter les calculs plus loin
        return d
    except (ValueError, TypeError, OverflowError):
        return None


def fenetre(maintenant):
    """Du vendredi 0 h au dimanche soir ; le week-end même, à partir de maintenant."""
    jour = maintenant.replace(hour=0, minute=0, second=0, microsecond=0)
    if maintenant.weekday() <= 3:
        debut = jour + timedelta(days=4 - maintenant.weekday())
    else:
        debut = jour - timedelta(days=maintenant.weekday() - 4)
    fin = debut + timedelta(days=3) - timedelta(seconds=1)
    return debut, fin


def jour_long(d):
    return f"{JOURS[d.weekday()]} {d.day}{'er' if d.day == 1 else ''} {MOIS[d.month - 1]}"


def heure(d):
    return f"{d.hour} h" if d.minute == 0 else f"{d.hour} h {d.minute:02d}"


def prix(ev):
    if ev.get("free") is True:
        return "Gratuit"
    p = ev.get("price_from")
    if p:
        return f"Dès {p:g} €".replace(".", ",")
    return ""


# ---- France : ce que les sources ouvertes ont de plus brouillon que le robot belge
PREFIXES_FR = re.compile(r"^(?:spectacle(?:, représentation)?|concert|théâtre|ateliers?, stages? de loisirs|exposition|"
                         r"festival|visite)\s+[-–:|]\s+", re.I)
TOURNEE = re.compile(r"\s*[-–,]\s*(?:la\s+)?tourn[ée]e\s*$", re.I)
PETITS_MOTS = {"de", "des", "du", "la", "le", "les", "et", "a", "au", "aux", "en", "sur", "sous", "d", "l"}
# un deuil n'est pas une sortie (vu à Lille le 30/12 : un rassemblement en mémoire d'une personne)
DEUIL = re.compile(r"\ben m[ée]moire d|\bobs[èe]ques\b|\bmarche blanche\b|\bfun[ée]railles\b", re.I)
MOTS_VIDES = PETITS_MOTS | {"concert", "spectacle", "soiree", "live", "avec", "un", "une"}
SIGLES = {"MJC", "BBC", "CCN", "TNP", "TNB", "TNS", "CDN", "MC", "DJ", "LGBT", "II", "III", "IV"}


def sans_crier(t):
    """« PALAIS DES CONGRES » → « Palais des Congres ». Un texte qui n'est pas tout en majuscules ne bouge pas."""
    if len(t) < 5 or t != t.upper():
        return t
    mots = re.split(r"([\s'’.-]+)", t)
    return "".join(m if m in SIGLES else m.lower() if i and m.lower() in PETITS_MOTS else m.capitalize()
                   for i, m in enumerate(mots))


def ranger_fr(ev):
    titre = TOURNEE.sub("", PREFIXES_FR.sub("", ev["title"])).strip()
    ev["title"] = sans_crier(titre[:1].upper() + titre[1:]) if len(titre) >= 3 else ev["title"]
    ev["venue"], ev["city"] = sans_crier(ev["venue"]), sans_crier(ev["city"])
    ev["image_credit"] = re.sub(r"^photo\s*:\s*", "", ev["image_credit"], flags=re.I)     # la page écrit déjà « Photo : »
    return ev


def _mots(titre):
    return {m for m in normaliser(titre).split() if m not in MOTS_VIDES and len(m) > 1}


UNE_DATE = re.compile(r"(?:lun|mar|mer|jeu|ven|sam|dim)\. (\d{1,2})(?: (janv|févr|mars|avr|mai|juin|juil|août|sept|oct|nov|déc)[a-zé]*)?")
MOIS_COURTS = {"janv": 1, "févr": 2, "mars": 3, "avr": 4, "mai": 5, "juin": 6, "juil": 7, "août": 8, "sept": 9, "oct": 10,
               "nov": 11, "déc": 12}


def dates_jouees(ev, debut):
    """« 3 dates : ven. 30, sam. 31 janv. et sam. 6 févr. » → les vrais jours. None si la fiche ne les donne pas toutes."""
    m = re.match(r"(\d{1,3}) dates? : ", ev["hours"])
    if not m:
        return None
    trouvees, mois, jours = UNE_DATE.findall(ev["hours"][m.end():]), None, []
    for jour, nom in reversed(trouvees):          # le mois n'est écrit qu'après le dernier jour de chaque mois
        mois = MOIS_COURTS.get(nom) if nom else mois
        if not mois:
            return None
        jours.append((mois, int(jour)))
    annee, avant, dates = debut.year, None, set()
    for mois, jour in reversed(jours):
        if avant and mois < avant:
            annee += 1
        avant = mois
        try:
            dates.add(datetime(annee, mois, jour).date())
        except ValueError:
            return None
    return dates if len(trouvees) == int(m.group(1)) and debut.date() in dates else None


def _reperes(item):
    """Ce qui sert à comparer deux fiches, calculé une seule fois par fiche."""
    ev = item["ev"]
    lieu = _mots(ev["venue"]) | _mots(ev["city"])
    mots = _mots(ev["title"])
    item["mots"] = mots - lieu or mots            # « Untel, Le République, Lille » : la salle n'est pas un point commun
    item["salle"] = _mots(ev["venue"]) - _mots(ev["city"]) - {"salle", "theatre", "centre", "espace", "bar", "cafe", "club"}
    item["nombres"] = set(re.findall(r"\d+", ev["title"]))


def _meme_sortie(a, b):
    """Le même spectacle vu par deux sources : même jour, même salle, et presque le même titre."""
    communs = a["mots"] & b["mots"]
    if a["jour"] != b["jour"] or not communs:
        return False
    if a["nombres"] and b["nombres"] and a["nombres"] != b["nombres"]:
        return False                              # « 3-5 ans » et « 6-10 ans »
    loin = km(a["ev"]["lat"], a["ev"]["lon"], b["ev"]["lat"], b["ev"]["lon"])
    if loin > 1.5 or loin > 0.3 and not a["salle"] & b["salle"]:
        return False
    if a["mots"] == b["mots"] and loin <= 0.3:
        return True
    if a["heure_connue"] and b["heure_connue"] and abs(a["debut"] - b["debut"]) > timedelta(minutes=45):
        return False
    court = min(len(a["mots"]), len(b["mots"]))
    if len(communs) == court and (court >= 2 or loin < 0.3 and len(min(communs)) >= 5):     # « Takfarinas (en concert) »
        return True
    if len(communs) >= 0.7 * len(a["mots"] | b["mots"]):
        return True
    # titres plus différents : seulement entre deux sources (une même source annonce deux ateliers voisins, pas deux fois le même)
    return a["ev"]["source"] != b["ev"]["source"] and loin < 0.3 and len(communs) >= 2 and 2 * len(communs) >= court


def sans_doublons(items):
    """Garde une fiche par sortie : l'officielle avant Facebook, puis celle qui a l'heure, l'affiche et un lien.
    Une fiche au titre fourre-tout ne peut pas en effacer plusieurs : ce qu'elle remplace doit aussi se ressembler."""
    def note(i):
        ev = i["ev"]
        return (not ev["source"].lower().startswith("facebook"), i["heure_connue"],
                bool(lien_sur(ev["image"], https_seulement=True)), bool(lien_sur(ev["url"] or ev["page_url"])))
    for item in items:
        _reperes(item)
    garde = {}                                    # par jour : [fiche gardée, celles qu'elle remplace]
    for item in sorted(items, key=note, reverse=True):
        groupes = garde.setdefault(item["jour"], [])
        groupe = next((g for g in groupes if all(_meme_sortie(item, x) for x in g)), None)
        if groupe:
            groupe.append(item)
        else:
            groupes.append([item])
    return [g[0] for groupes in garde.values() for g in groupes]


def equilibrer(items, maxi):
    """Trop de sorties pour une page (Paris) : une part égale pour chaque jour, au lieu d'un vendredi qui prend tout.
    Dans un jour, d'abord les sorties qui ont une affiche et une heure."""
    if len(items) <= maxi:
        return items
    jours = {}
    for i in items:
        jours.setdefault(i["jour"], []).append(i)
    for liste in jours.values():
        liste.sort(key=lambda i: (not lien_sur(i["ev"]["image"], https_seulement=True), not i["heure_connue"]))
    garde = []
    while len(garde) < maxi and any(jours.values()):
        for liste in jours.values():
            if liste and len(garde) < maxi:
                garde.append(liste.pop(0))
    return garde


def choisir(evenements, ville, maintenant):
    nom, lat, lon, rayon = PAGES[ville]
    france = ville in VILLES_FR
    debut, fin = fenetre(maintenant)
    weekend, en_ce_moment, vus = [], [], set()
    for brut in evenements:
        try:
            item = _choisir_un(brut, lat, lon, rayon, debut, fin, maintenant, vus, france)
        except Exception as erreur:   # une fiche bizarre ne doit jamais empêcher les autres pages
            print("Fiche ignorée :", type(erreur).__name__, file=sys.stderr)
            continue
        if item:
            (en_ce_moment if (item["fin"] - item["debut"]).days > 3 else weekend).append(item)
    if france:
        weekend, en_ce_moment = equilibrer(sans_doublons(weekend), MAX_PAR_PAGE), sans_doublons(en_ce_moment)
    weekend.sort(key=lambda i: (i["jour"], not i["heure_connue"], i["debut"], i["ev"]["title"]))
    if france:      # dans un jour, ce qui a une heure affichée d'abord ; ce qui court sur plusieurs jours ensuite
        weekend.sort(key=lambda i: (i["jour"], not i["heure_connue"] or i["debut"].date() != i["jour"]))
    en_ce_moment.sort(key=lambda i: i["fin"])
    return weekend[:MAX_PAR_PAGE], en_ce_moment[:MAX_EN_CE_MOMENT], debut, fin


def _choisir_un(brut, lat, lon, rayon, debut, fin, maintenant, vus, france=False):
    ev = nettoyer(brut, FRANCE_CADRE if france else BELGIQUE_CADRE)
    if not ev or km(lat, lon, ev["lat"], ev["lon"]) > rayon:
        return None
    s, f = lire_date(ev["start"]), lire_date(ev["end"] or ev["start"])
    if not s:
        return None
    f = max(f or s, s)
    connue = not ev["start"].endswith(HEURE_INCONNUE)
    if france:
        if DEUIL.search(ev["title"]) and ev["category"] not in ("concert", "theatre", "festival", "cinema"):
            return None
        ranger_fr(ev)
        if ev["start"][11:16] == "00:00" and (ev["category"] != "party" or f == s or (f.hour, f.minute) == (23, 59)):
            connue = False          # minuit pile : la source n'a pas donné l'heure (sauf une nuit en boîte, 0 h → 6 h)
        if s < debut and f < debut + timedelta(hours=8):
            return None             # la soirée de jeudi qui finit à 2 h n'est pas une sortie du vendredi
    fin_reelle = f if f > s else (s + timedelta(hours=3) if connue else s.replace(hour=23, minute=59))
    if s > fin or fin_reelle < max(debut, maintenant):
        return None
    jour = max(s.date(), max(debut, maintenant).date())
    jouees = dates_jouees(ev, s) if france else None
    if jouees:                      # « mer. 30 et sam. 2 » : le samedi, jamais le vendredi entre les deux
        jour = min((d for d in jouees if jour <= d <= fin.date()), default=None)
        if not jour:
            return None
    cle = (ev["title"].lower(), s.date(), ev["venue"].lower())
    if cle in vus:
        return None
    vus.add(cle)
    return {"ev": ev, "debut": s, "fin": f, "heure_connue": connue,
            "jour": jour}


def carte(item, ville_nom, photo):
    ev = item["ev"]
    titre = e(ev["title"].strip())
    cat = CATEGORIES.get(ev.get("category"), "Sortie")
    lieu = (ev.get("venue") or "").strip()
    ville_ev = (ev.get("city") or "").strip()
    if not lieu or lieu.lower() == ville_ev.lower():
        lieu = ville_ev or ville_nom
    elif ville_ev and ville_ev.lower() not in lieu.lower() and ville_ev.lower() != ville_nom.lower():
        lieu = f"{lieu}, {ville_ev}"
    infos = []
    if item["heure_connue"] and item["debut"].date() == item["jour"]:
        infos.append(heure(item["debut"]))
    infos.append(lieu)
    p = prix(ev)
    lien = lien_sur(ev.get("url") or ev.get("page_url"))
    image, credit = photo
    vignette = (f'<img class="vi" src="{e(image)}" alt="" width="88" height="88" loading="lazy" '
                f'referrerpolicy="no-referrer">') if image else f'<span class="vi vide">{e(cat[:1])}</span>'
    corps = (f'<p class="cat">{e(cat)}{" · " + e(p) if p else ""}</p>'
             f'<h3>{titre}</h3><p class="infos">{" · ".join(e(i) for i in infos)}</p>'
             + (f'<p class="credit">Photo : {e(credit)}</p>' if credit else ""))
    if lien:
        return (f'<li><a class="ev" href="{e(lien)}" target="_blank" rel="nofollow noopener">'
                f'{vignette}<div>{corps}<span class="voir">Voir l\'événement ↗</span></div></a></li>')
    return f'<li><div class="ev">{vignette}<div>{corps}</div></div></li>'


def charger_secours():
    try:
        donnees = json.loads(SECOURS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    secours = {}
    for cat, photos in (donnees.items() if isinstance(donnees, dict) else []):
        bonnes = [(lien_sur(ph.get("url"), https_seulement=True), texte(ph.get("credit"), 160))
                  for ph in photos if isinstance(ph, dict)]
        secours[cat] = [(u, c) for u, c in bonnes if u]
    return secours


def empreinte(texte_id):
    """La même que l'app (djb2) : un événement garde la même photo de secours partout."""
    h = 5381
    for octet in texte_id.encode("utf-8"):
        h = (h * 33 + octet) & 0xFFFFFFFFFFFFFFFF
    return h


def choisir_photos(items, secours, valides):
    """Une photo pour chaque sortie : la sienne si elle s'affiche, sinon une photo libre de droit de sa
    catégorie, avec son crédit, en évitant de montrer deux fois la même photo sur la page."""
    utilisees, photos = set(), []
    for item in items:
        ev = item["ev"]
        image = lien_sur(ev.get("image"), https_seulement=True)
        if image and image in valides and image not in utilisees:
            utilisees.add(image)
            photos.append((image, ev.get("image_credit") or ""))
            continue
        liste = secours.get(ev.get("category")) or [p for ps in secours.values() for p in ps]
        if not liste:
            photos.append((None, ""))
            continue
        depart = empreinte(ev.get("id") or ev["title"]) % len(liste)
        ordre = liste[depart:] + liste[:depart]
        choix = next((ph for ph in ordre if ph[0] not in utilisees), None)
        if not choix:   # toutes les photos de la catégorie sont déjà sur la page : on pioche ailleurs
            autres = [p for ps in secours.values() for p in ps]
            choix = next((ph for ph in autres if ph[0] not in utilisees), ordre[0])
        utilisees.add(choix[0])
        photos.append(choix)
    return photos


def _contexte_ssl():
    try:
        import certifi   # sur certains Mac, Python n'a pas les certificats du système
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


SSL = _contexte_ssl()


def _image_repond(url):
    try:
        with urlopen(Request(url, headers={"User-Agent": NAVIGATEUR, "Accept": "image/*"}), timeout=8, context=SSL) as r:
            return r.status == 200 and r.headers.get("Content-Type", "").startswith("image/") and len(r.read(64)) > 0
    except Exception:
        return False


def images_valides(urls, verifier, maintenant):
    """Les photos qui s'affichent vraiment. Une photo cassée ferait « pas fini » : on la remplace."""
    if not verifier:
        return set(urls)
    try:
        cache = json.loads(CACHE_IMAGES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    limite = (maintenant - timedelta(days=2)).isoformat()
    a_verifier = [u for u in urls if not (u in cache and cache[u].get("vu", "") >= limite)]
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
        for url, ok in zip(a_verifier, pool.map(_image_repond, a_verifier)):
            cache[url] = {"ok": ok, "vu": maintenant.isoformat(timespec="minutes")}
    cache = {u: v for u, v in cache.items() if v.get("vu", "") >= (maintenant - timedelta(days=14)).isoformat()}
    valides = {u for u in urls if cache.get(u, {}).get("ok")}
    if len(urls) >= 10 and len(valides) < 0.3 * len(urls):
        # presque tout « cassé » d'un coup : c'est la vérification qui est en panne, pas les photos
        print("Vérification des photos en panne : on garde les photos d'origine.", file=sys.stderr)
        return set(urls)
    CACHE_IMAGES.write_text(json.dumps(cache, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
    return valides


def date_ld(item, cle):
    d = item[cle]
    return d.date().isoformat() if not item["heure_connue"] else d.isoformat()


def evenement_ld(item, ville_nom, lieu=None, pays="BE"):
    ev = item["ev"]
    # sur les pages d'un lieu partenaire, le même filtre que le bouton « Voir l'événement » (lien_du_lieu)
    lien = (lien_du_lieu(lieu, ev.get("url")) or lien_du_lieu(lieu, ev.get("page_url"))) if lieu \
        else lien_sur(ev.get("url") or ev.get("page_url"))
    d = {
        "@type": "Event",
        "name": ev["title"].strip(),
        "startDate": date_ld(item, "debut"),
        "eventStatus": "https://schema.org/EventScheduled",
        "eventAttendanceMode": "https://schema.org/OfflineEventAttendanceMode",
        "location": {"@type": "Place", "name": (ev.get("venue") or ev.get("city") or ville_nom).strip(),
                     "address": {"@type": "PostalAddress", "addressLocality": (ev.get("city") or ville_nom).strip(),
                                 "addressCountry": pays}},
    }
    if item["fin"] > item["debut"]:
        d["endDate"] = date_ld(item, "fin")
    if lien:
        d["url"] = lien
    image = lien_sur(ev.get("image"), https_seulement=True)
    if image:
        d["image"] = [image]
    if ev.get("summary"):
        d["description"] = str(ev["summary"])[:300]
    if ev.get("free") is True:
        d["isAccessibleForFree"] = True
    elif ev.get("price_from"):
        d["offers"] = {"@type": "Offer", "price": ev["price_from"], "priceCurrency": "EUR"}
        if lien:
            d["offers"]["url"] = lien
    return d


def json_ld(donnees):
    # aucun « < », « > » ou « & » brut dans un <script> : un titre ne doit jamais pouvoir refermer la balise
    texte = json.dumps(donnees, ensure_ascii=False, separators=(",", ":"))
    return texte.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


STYLE = """
:root{--green:#0A7F55;--ink:#1D1D1F;--muted:#6E6E73;--soft:#F5F5F7;--line:#D2D2D7}
*{box-sizing:border-box;margin:0}
body{font-family:-apple-system,BlinkMacSystemFont,"SF Pro Text",Inter,"Helvetica Neue",Arial,sans-serif;color:var(--ink);background:#fff;-webkit-font-smoothing:antialiased;line-height:1.4}
a{color:inherit}
.nav{display:flex;justify-content:space-between;align-items:center;max-width:860px;margin:0 auto;padding:16px 20px}
.logo{font-weight:800;font-size:22px;letter-spacing:-.04em;text-decoration:none}
.nav .app{font-size:15px;font-weight:600;color:var(--green);text-decoration:none}
header.top{max-width:860px;margin:0 auto;padding:28px 20px 8px}
.kicker{font-size:16px;font-weight:600;color:var(--green)}
h1{font-size:clamp(34px,6vw,58px);line-height:1.04;font-weight:700;letter-spacing:-.04em;margin-top:6px}
.lead{color:var(--muted);font-size:clamp(18px,2.2vw,21px);margin-top:14px}
.maj{color:var(--muted);font-size:14px;margin-top:6px}
main{max-width:860px;margin:0 auto;padding:8px 20px 40px}
h2{font-size:clamp(24px,3.4vw,32px);letter-spacing:-.03em;margin:40px 0 10px}
ul.liste{list-style:none;padding:0}
ul.liste li{border-top:1px solid var(--line)}
.ev{display:flex;gap:16px;padding:16px 0;text-decoration:none;align-items:flex-start}
a.ev:hover h3{color:var(--green)}
.vi{flex:none;width:88px;height:88px;border-radius:14px;object-fit:cover;background:var(--soft)}
.vide{display:flex;align-items:center;justify-content:center;font-size:30px;font-weight:700;color:var(--green)}
.cat{font-size:13px;font-weight:600;color:var(--green);text-transform:uppercase;letter-spacing:.04em}
h3{font-size:19px;line-height:1.25;margin-top:3px;letter-spacing:-.01em}
.infos{color:var(--muted);font-size:15px;margin-top:4px}
.credit{color:#86868B;font-size:12px;margin-top:3px}
.voir{display:inline-block;font-size:14px;font-weight:600;color:var(--green);margin-top:6px}
.vide-msg{color:var(--muted);font-size:18px;padding:16px 0}
.app-cta{background:#000;color:#F5F5F7;border-radius:28px;padding:36px 28px;margin:48px 0 0;text-align:center}
.app-cta h2{text-transform:none;margin:0;color:#fff}
.app-cta p{color:#A1A1A6;font-size:18px;margin-top:10px}
.bouton{display:inline-block;margin-top:20px;background:var(--green);color:#fff;font-weight:600;font-size:17px;padding:14px 24px;border-radius:999px;text-decoration:none}
.villes{display:flex;flex-wrap:wrap;gap:10px;margin-top:14px;padding:0;list-style:none}
.villes a{display:inline-block;background:var(--soft);border-radius:999px;padding:10px 16px;font-weight:600;text-decoration:none}
.villes a:hover{color:var(--green)}
.note{color:var(--muted);font-size:14px;margin-top:28px}
.hero{display:block;width:100%;height:clamp(220px,42vw,380px);object-fit:cover;border-radius:24px;background:var(--soft);margin-bottom:22px}
.adresse{color:var(--muted);font-size:16px;margin-top:10px}
.resume{font-size:18px;margin-top:18px}
.boutons{margin-top:6px}
.boutons .bouton{margin-right:8px}
.bouton.secondaire{background:var(--soft);color:var(--ink)}
footer{border-top:1px solid var(--line);max-width:860px;margin:0 auto;padding:22px 20px 40px;color:var(--muted);font-size:14px;display:flex;flex-wrap:wrap;gap:8px 18px}
footer a{text-decoration:none}
@media (max-width:520px){.vi{width:72px;height:72px}h3{font-size:17px}}
"""


def page(titre, description, chemin, corps, ld, image=None, metas="", pays="Belgique"):
    # l'adresse de la page (canonique, lien et QR du bloc de partage) : toujours https://vivyo.app + un chemin
    # calculé ici (ville connue, slug ou identifiant vérifiés), jamais un lien venu d'un événement
    url = SITE + chemin
    # bandeau de Safari : « Ouvrir » si Vivyo est installé (l'app reçoit cette adresse), sinon « Obtenir »
    banniere = f'<meta name="apple-itunes-app" content="app-id={APP_ID}, app-argument={e(url)}">'
    image = lien_sur(image, https_seulement=True) or f"{SITE}/images/og-image.png"
    boutique, locale = (APP_STORE_FRANCE, "fr_FR") if pays == "France" else (APP_STORE, "fr_BE")
    return f"""<!doctype html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(titre)}</title>
<meta name="description" content="{e(description)}">
<link rel="canonical" href="{e(url)}">
<link rel="icon" href="/favicon.ico" sizes="48x48">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<meta property="og:type" content="website">
<meta property="og:title" content="{e(titre)}">
<meta property="og:description" content="{e(description)}">
<meta property="og:url" content="{e(url)}">
<meta property="og:image" content="{e(image)}">
{banniere}{metas}
<meta property="og:locale" content="{locale}">
<meta property="og:site_name" content="Vivyo">
<script type="application/ld+json">{json_ld(ld)}</script>
<style>{STYLE}</style>
</head>
<body>
<nav class="nav"><a class="logo" href="{SITE}/">vivyo</a><a class="app" href="{boutique}">Télécharger l'app</a></nav>
{corps}
{bloc_partage(url)}
<footer><span>© {datetime.now(BRUXELLES).year} Vivyo · {pays}</span><a href="{SITE}/">Accueil</a><a href="{SITE}/sorties">Toutes les villes</a><a href="{SITE}/pro">Organisateurs</a><a href="{SITE}/conditions">Conditions</a><a href="{SITE}/confidentialite">Confidentialité</a><a href="mailto:contact@vivyo.app">contact@vivyo.app</a><a href="https://www.instagram.com/vivyoapp" rel="me noopener">Instagram @vivyoapp</a><a href="https://www.tiktok.com/@vivyoapp" rel="me noopener">TikTok @vivyoapp</a><a href="https://www.facebook.com/Vivyo.officiel" rel="me noopener">Facebook</a></footer>
</body>
</html>
"""


def bloc_app(boutique=APP_STORE):
    return (f'<section class="app-cta"><h2>Toutes les sorties près de toi, dans une app.</h2>'
            f'<p>Vivyo est sur iPhone : la carte, tes favoris et les rappels, gratuitement.</p>'
            f'<a class="bouton" href="{boutique}">Télécharger Vivyo sur l\'App Store</a></section>')


def autres_villes(sauf=None):
    villes = VILLES_FR if sauf in VILLES_FR else VILLES
    liens = "".join(f'<li><a href="{SITE}/sorties/{v}">{e(villes[v][0])}</a></li>' for v in villes if v != sauf)
    return liens


# les sources ouvertes demandent à être nommées là où leurs données sont montrées
SOURCES_CITEES = ("OpenAgenda", "DATAtourisme", "Que faire à Paris", "Région Pays de la Loire", "Ticketmaster")


def sources_citees(items):
    vues = {s for i in items for s in SOURCES_CITEES if i["ev"]["source"].startswith(s)}
    return ", ".join(s for s in SOURCES_CITEES if s in vues)


def page_ville(ville, choix, secours, valides, maintenant):
    nom = PAGES[ville][0]
    france = ville in VILLES_FR
    pays, rythme = ("France", "tous les jours") if france else ("Belgique", "4 fois par jour")
    weekend, en_ce_moment, debut, fin = choix
    photos = dict(zip(map(id, weekend + en_ce_moment), choisir_photos(weekend + en_ce_moment, secours, valides)))
    dates = f"du {debut.day} au {fin.day} {MOIS[fin.month - 1]}" if debut.month == fin.month else \
        f"du {debut.day} {MOIS[debut.month - 1]} au {fin.day} {MOIS[fin.month - 1]}"
    n = len(weekend)
    titre = f"Que faire à {nom} ce week-end ? Sorties {dates} · Vivyo"
    description = (f"{n} sortie{'s' if n > 1 else ''} à {nom} ce week-end ({dates}) : concerts, soirées, théâtre, "
                   f"expos et bons plans. Le programme est mis à jour {rythme}.")
    jours = {}
    for item in weekend:
        jours.setdefault(item["jour"], []).append(item)
    sections = "".join(f'<h2>{e(jour_long(datetime.combine(j, datetime.min.time())).capitalize())}</h2>'
                       f'<ul class="liste">{"".join(carte(i, nom, photos[id(i)]) for i in items)}</ul>'
                       for j, items in jours.items())
    if not sections:
        sections = (f'<p class="vide-msg">Le programme de ce week-end à {e(nom)} arrive bientôt. '
                    f'Reviens jeudi : la page se met à jour toute seule.</p>')
    if en_ce_moment:
        sections += ('<h2>À voir en ce moment</h2><ul class="liste">'
                     + "".join(carte(i, nom, photos[id(i)]) for i in en_ce_moment) + "</ul>")
    maj = f"{jour_long(maintenant)} à {heure(maintenant)}"
    citees = sources_citees(weekend + en_ce_moment) if france else ""
    citees = f" Sources : {e(citees)} et les sites des lieux." if citees else ""
    corps = f"""<header class="top">
<p class="kicker">Sorties à {e(nom)}</p>
<h1>Que faire à {e(nom)} ce week-end ?</h1>
<p class="lead">{e(dates[0].upper() + dates[1:])} {fin.year} · {n} sortie{"s" if n > 1 else ""} : concerts, soirées, théâtre, expos et bons plans.</p>
<p class="maj">Mis à jour le {e(maj)}.</p>
</header>
<main>
{sections}
{bloc_app(APP_STORE_FRANCE if france else APP_STORE)}
<h2>Ce week-end, ailleurs en {pays}</h2>
<ul class="villes">{autres_villes(ville)}</ul>
<p class="note">Les infos viennent des organisateurs et de sources publiques. Les horaires et les prix peuvent changer : vérifie toujours sur la page de l'événement avant de te déplacer. Tu organises quelque chose à {e(nom)} ? <a href="{SITE}/pro">Fais-le connaître sur Vivyo</a>.{citees}</p>
</main>"""
    ld = {"@context": "https://schema.org", "@graph": [
        {"@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "Vivyo", "item": SITE + "/"},
            {"@type": "ListItem", "position": 2, "name": "Sorties", "item": SITE + "/sorties"},
            {"@type": "ListItem", "position": 3, "name": nom, "item": f"{SITE}/sorties/{ville}"}]},
        {"@type": "ItemList", "name": f"Sorties à {nom} ce week-end",
         "itemListElement": [{"@type": "ListItem", "position": k + 1, "item": evenement_ld(i, nom, pays="FR" if france else "BE")}
                             for k, i in enumerate(weekend)]}]}
    return page(titre, description, f"/sorties/{ville}", corps, ld, pays=pays), n


def page_index(comptes, maintenant):
    debut, fin = fenetre(maintenant)
    def lignes(villes):
        return "".join(f'<li><a href="{SITE}/sorties/{v}">{e(villes[v][0])}{f" · {comptes[v]}" if comptes.get(v) else ""}</a></li>'
                       for v in villes)
    dates = f"Du {debut.day} au {fin.day} {MOIS[fin.month - 1]}" if debut.month == fin.month else \
        f"Du {debut.day} {MOIS[debut.month - 1]} au {fin.day} {MOIS[fin.month - 1]}"
    corps = f"""<header class="top">
<p class="kicker">Sorties en Belgique et en France</p>
<h1>Que faire ce week-end ?</h1>
<p class="lead">{dates} : choisis ta ville. Concerts, soirées, théâtre, expos et bons plans, mis à jour tous les jours.</p>
</header>
<main>
<h2>En Belgique</h2>
<ul class="villes">{lignes(VILLES)}</ul>
<h2>En France</h2>
<ul class="villes">{lignes(VILLES_FR)}</ul>
{bloc_app(APP_STORE_FRANCE)}
</main>"""
    ld = {"@context": "https://schema.org", "@type": "CollectionPage", "name": "Que faire ce week-end en Belgique et en France ?",
          "url": SITE + "/sorties"}
    return page("Que faire ce week-end ? Sorties par ville, Belgique et France · Vivyo",
                "Les sorties du week-end à Liège, Bruxelles, Namur, Paris, Lyon, Lille, Nancy et dans 11 autres villes : "
                "concerts, soirées, théâtre et expos, mis à jour tous les jours.", "/sorties", corps, ld)


def normaliser(t):
    """« Scavée du Biéreau 2 » → « scavee du biereau 2 » : sans accents, sans ponctuation, en minuscules."""
    t = unicodedata.normalize("NFKD", str(t or "")).encode("ascii", "ignore").decode().lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", t).split())


def _contient(botte, aiguille):
    return bool(aiguille) and re.search(rf"(?<![a-z0-9]){re.escape(aiguille)}(?![a-z0-9])", botte) is not None


def est_chez(lieu, ev):
    """Un événement a lieu chez ce lieu : à moins de 3 km, et son lieu porte le nom exact du lieu (« Betch »,
    « Betch, Scavée… ») ou son adresse contient la rue et le numéro du lieu (« Scavée du Biéreau 2 »).
    Même règle que l'app (Places.swift, evenements(chez:)) : les deux doivent montrer les mêmes soirées."""
    if km(lieu["lat"], lieu["lon"], ev["lat"], ev["lon"]) > 3:
        return False
    nom = normaliser(lieu.get("name"))
    if len(nom) >= 3 and nom in (normaliser(ev["venue"]), normaliser(ev["venue"].split(",")[0])):
        return True
    rue = normaliser((lieu.get("address") or "").split(",")[0])
    return len(rue) >= 6 and any(c.isdigit() for c in rue) and _contient(normaliser(ev["venue"] + " " + ev["address"]), rue)


def evenements_du_lieu(lieu, evenements, maintenant):
    """Les prochains événements du lieu, du plus proche au plus lointain. Une fiche trouvée seulement par l'adresse
    (Facebook) qui commence à la même minute qu'une fiche au nom du lieu est un doublon : on la retire. Une fiche au nom
    du lieu n'est jamais retirée pour une autre (un faux événement ne peut pas faire disparaître une vraie soirée)."""
    limite = maintenant + timedelta(days=JOURS_LIEU)
    trouves = []
    for brut in evenements:
        try:
            ev = nettoyer(brut)
            if not ev or not est_chez(lieu, ev):
                continue
            s, f = lire_date(ev["start"]), lire_date(ev["end"] or ev["start"])
            if not s or s > limite:
                continue
            f = max(f or s, s)
            connue = not ev["start"].endswith(HEURE_INCONNUE)
            fin_reelle = f if f > s else (s + timedelta(hours=3) if connue else s.replace(hour=23, minute=59))
            if fin_reelle < maintenant:
                continue
            nomme = normaliser(lieu.get("name")) in (normaliser(ev["venue"]), normaliser(ev["venue"].split(",")[0]))
            trouves.append(({"ev": ev, "debut": s, "fin": f, "heure_connue": connue,
                             "jour": max(s.date(), maintenant.date())}, nomme))
        except Exception as erreur:      # une fiche bizarre ne doit jamais empêcher la page
            print("Fiche ignorée :", type(erreur).__name__, file=sys.stderr)
    trouves.sort(key=lambda x: (x[0]["debut"], not x[1], x[0]["ev"]["title"]))

    def moment(item):
        return item["debut"].replace(second=0, microsecond=0) if item["heure_connue"] \
            else (item["debut"].date(), item["ev"]["title"].lower())
    nommes = {moment(item) for item, nomme in trouves if nomme}
    vus, garde = set(), []
    for item, nomme in trouves:
        if not nomme and moment(item) in nommes:
            continue
        cle = (moment(item), item["ev"]["title"].lower()) if nomme else moment(item)
        if cle in vus:
            continue
        vus.add(cle)
        garde.append(item)
    return garde[:MAX_PAR_LIEU]


def slugs_choisis(chemin=CHOISIS):
    """Les adresses fixées à la main dans lieux_choisis.json, avec l'identifiant du lieu choisi ({slug: id}).
    Fichier illisible : aucune (jamais 9 000 pages d'un coup)."""
    try:
        donnees = json.loads(Path(chemin).read_text(encoding="utf-8"))
        return {c["slug"]: c.get("id") for c in donnees.get("lieux", []) if isinstance(c, dict) and isinstance(c.get("slug"), str)}
    except (OSError, ValueError, AttributeError, TypeError):
        return set()


def lieux_avec_page(chemin=LIEUX, choisis=CHOISIS):
    try:
        donnees = json.loads(Path(chemin).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    a_la_main = slugs_choisis(choisis)
    lieux = []
    for p in donnees.get("places", []) if isinstance(donnees, dict) else []:
        if not isinstance(p, dict):
            continue
        slug = p.get("slug")
        lat, lon = nombre(p.get("lat"), -90, 90), nombre(p.get("lon"), -180, 180)
        # l'adresse ET l'identifiant du lieu choisi à la main (9/12 : jamais une page partenaire pour un autre lieu)
        if isinstance(slug, str) and slug in a_la_main and a_la_main[slug] == p.get("id") and re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug) and len(slug) <= 40 \
                and lat is not None and lon is not None and texte(p.get("name"), 120):
            lieux.append({"slug": slug, "name": texte(p.get("name"), 120), "lat": lat, "lon": lon,
                          "kind_label": texte(p.get("kind_label"), 40), "city": texte(p.get("city"), 60),
                          "address": texte(p.get("address"), 200), "pitch": texte(p.get("pitch"), 300),
                          "image": lien_sur(p.get("image"), https_seulement=True),
                          "website": lien_sur(p.get("website"))})
    return lieux


def carte_lieu(item, photo, lieu=None):
    """Une ligne de la page d'un lieu : la date d'abord (le lieu, on le connaît déjà)."""
    ev = item["ev"]
    cat = CATEGORIES.get(ev.get("category"), "Sortie")
    quand = jour_long(item["debut"]).capitalize()
    if item["heure_connue"]:
        quand += f" · {heure(item['debut'])}"
    p = prix(ev)
    lien = lien_du_lieu(lieu, ev.get("url")) or lien_du_lieu(lieu, ev.get("page_url"))
    image, credit = photo
    vignette = (f'<img class="vi" src="{e(image)}" alt="" width="88" height="88" loading="lazy" '
                f'referrerpolicy="no-referrer">') if image else f'<span class="vi vide">{e(cat[:1])}</span>'
    corps = (f'<p class="cat">{e(cat)}{" · " + e(p) if p else ""}</p>'
             f'<h3>{e(ev["title"].strip())}</h3><p class="infos">{e(quand)}</p>'
             + (f'<p class="credit">Photo : {e(credit)}</p>' if credit else ""))
    if lien:
        return (f'<li><a class="ev" href="{e(lien)}" target="_blank" rel="nofollow noopener">'
                f'{vignette}<div>{corps}<span class="voir">Voir l\'événement ↗</span></div></a></li>')
    return f'<li><div class="ev">{vignette}<div>{corps}</div></div></li>'


def page_lieu(lieu, items, secours, valides, maintenant):
    nom, ville = lieu["name"], lieu["city"]
    photos = choisir_photos(items, secours, valides)
    n = len(items)
    titre = f"{nom}{' · ' + ville if ville else ''} : les prochaines soirées et événements · Vivyo"
    description = (f"Tous les événements à venir chez {nom}{' à ' + ville if ville else ''} : dates, horaires et prix, "
                   f"mis à jour 4 fois par jour sur Vivyo.")
    sous_titre = " · ".join(x for x in (lieu["kind_label"], ville) if x)
    hero = (f'<img class="hero" src="{e(lieu["image"])}" alt="{e(nom)}" referrerpolicy="no-referrer">'
            if lieu["image"] else "")
    if items:
        liste = f'<ul class="liste">{"".join(carte_lieu(i, ph, lieu) for i, ph in zip(items, photos))}</ul>'
    else:
        liste = (f'<p class="vide-msg">Pas encore de date annoncée chez {e(nom)}. '
                 f'Reviens bientôt : cette page se met à jour toute seule.</p>')
    site = (f' · <a href="{e(lieu["website"])}" rel="nofollow noopener">Leur site</a>' if lieu["website"] else "")
    maj = f"{jour_long(maintenant)} à {heure(maintenant)}"
    corps = f"""<header class="top">
{hero}
<p class="kicker">{e(sous_titre)}</p>
<h1>{e(nom)}</h1>
{f'<p class="lead">{e(lieu["pitch"])}</p>' if lieu["pitch"] else ""}
{f'<p class="adresse">{e(lieu["address"])}{site}</p>' if lieu["address"] or site else ""}
</header>
<main>
<h2>À venir chez {e(nom)}</h2>
{liste}
<p class="maj">{n} date{"s" if n > 1 else ""} · mis à jour le {e(maj)}.</p>
<section class="app-cta"><h2>{e(nom)} dans ta poche.</h2>
<p>Retrouve toutes leurs dates dans Vivyo, dis à tes potes que tu y vas et reçois un rappel le jour J. Gratuit.</p>
<a class="bouton" href="{APP_STORE}">Télécharger Vivyo sur l'App Store</a></section>
<p class="note">Les dates viennent de {e(nom)} et de sources publiques. Les horaires et les prix peuvent changer : vérifie sur la page de l'événement avant de te déplacer. Tu gères un lieu ? <a href="{SITE}/pro">Fais-le connaître sur Vivyo</a>.</p>
</main>"""
    ld = {"@context": "https://schema.org", "@graph": [
        {"@type": "Place", "name": nom, "url": f"{SITE}/lieu/{lieu['slug']}",
         "geo": {"@type": "GeoCoordinates", "latitude": lieu["lat"], "longitude": lieu["lon"]},
         **({"address": lieu["address"]} if lieu["address"] else {}),
         **({"image": lieu["image"]} if lieu["image"] else {})},
        {"@type": "ItemList", "name": f"À venir chez {nom}",
         "itemListElement": [{"@type": "ListItem", "position": k + 1, "item": evenement_ld(i, ville or nom, lieu)}
                             for k, i in enumerate(items)]}]}
    return page(titre, description, f"/lieu/{lieu['slug']}", corps, ld, image=lieu["image"])


ID_EVENEMENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,119}")
# Sur la page d'un lieu partenaire ou d'un de ses événements, le bouton « Voir l'événement » ne mène qu'au site du lieu,
# à Facebook ou à une billetterie connue : un faux événement publié à l'adresse du lieu ne doit pas pouvoir afficher
# un lien vers n'importe quel site sous le nom de Vivyo (deuxième avis du 3/12).
HOTES_SURS = ("facebook.com", "eventbrite.be", "eventbrite.com", "eventbrite.fr", "weezevent.com", "billetweb.fr",
              "shotgun.live", "ticketmaster.be", "ticketmaster.fr", "dice.fm", "yurplan.com", "helloasso.com", "ra.co",
              "universe.com", "ticketswap.be", "ticketswap.com", "paylogic.com", "seetickets.com", "ticketlab.be")
DUREE_MAX_EVENEMENT = timedelta(days=14)


def _hote(url):
    m = re.match(r"https?://([^/:?#]+)", url or "", re.I)
    return m.group(1).lower().removeprefix("www.") if m else ""


def lien_du_lieu(lieu, url):
    url = lien_sur(url)
    hote = _hote(url)
    if not url or not hote:
        return None
    site = _hote((lieu or {}).get("website"))
    surs = HOTES_SURS + ((site,) if site else ())
    return url if any(hote == h or hote.endswith("." + h) for h in surs) else None


def page_evenement(lieu, item, photo, maintenant):
    """vivyo.app/evenement/<id> : l'adresse du QR code d'un événement (affiche, plexi). Le Worker lit les deux balises
    vivyo-fin et vivyo-lieu : une fois l'événement passé, le QR renvoie vers les prochaines dates du lieu."""
    ev = item["ev"]
    nom, ville, slug = lieu["name"], lieu["city"], lieu["slug"]
    cat = CATEGORIES.get(ev.get("category"), "Sortie")
    quand = jour_long(item["debut"]).capitalize() + (f" · {heure(item['debut'])}" if item["heure_connue"] else "")
    p = prix(ev)
    fin = item["fin"] if item["fin"] > item["debut"] else (
        item["debut"] + timedelta(hours=3) if item["heure_connue"] else item["debut"].replace(hour=23, minute=59))
    fin = min(fin, item["debut"] + DUREE_MAX_EVENEMENT)       # jamais de page « éternelle » (fin en 2099)
    image, credit = photo
    image = image or lieu["image"]
    hero = f'<img class="hero" src="{e(image)}" alt="" referrerpolicy="no-referrer">' if image else ""
    lien = lien_du_lieu(lieu, ev.get("url")) or lien_du_lieu(lieu, ev.get("page_url"))
    boutons = (f'<a class="bouton" href="{e(lien)}" rel="nofollow noopener">Voir l\'événement ↗</a> ' if lien else "") + \
              f'<a class="bouton secondaire" href="{SITE}/lieu/{e(slug)}">Toutes les dates chez {e(nom)}</a>'
    titre = f"{ev['title'].strip()} · {nom}{', ' + ville if ville else ''} · Vivyo"
    description = f"{ev['title'].strip()} chez {nom}, {quand.lower()}. Toutes les infos et les autres dates sur Vivyo."
    corps = f"""<header class="top">
{hero}
<p class="kicker">{e(cat)} · {e(nom)}</p>
<h1>{e(ev["title"].strip())}</h1>
<p class="lead">{e(quand)}{" · " + e(p) if p else ""}</p>
{f'<p class="adresse">{e(lieu["address"])}</p>' if lieu["address"] else ""}
{f'<p class="credit">Photo : {e(credit)}</p>' if credit else ""}
</header>
<main>
{f'<p class="resume">{e(ev["summary"])}</p>' if ev.get("summary") else ""}
<p class="boutons">{boutons}</p>
<section class="app-cta"><h2>Dis à tes potes que tu y vas.</h2>
<p>Avec Vivyo, retrouve cette soirée, invite tes potes et reçois un rappel le jour J. Gratuit.</p>
<a class="bouton" href="{APP_STORE}">Télécharger Vivyo sur l'App Store</a></section>
<p class="note">Les infos viennent de {e(nom)} et de sources publiques. Les horaires et les prix peuvent changer : vérifie sur la page de l'événement avant de te déplacer.</p>
</main>"""
    ld = {"@context": "https://schema.org", **evenement_ld(item, ville or nom, lieu)}
    metas = (f'\n<meta name="vivyo-fin" content="{fin.isoformat(timespec="minutes")}">'
             f'\n<meta name="vivyo-lieu" content="{e(slug)}">')
    return page(titre, description, f"/evenement/{ev['id']}", corps, ld, image=image, metas=metas)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--maintenant", help="date et heure à simuler, ex. 2026-11-13T18:00")
    p.add_argument("--events", default=str(ICI / "events.json"))
    p.add_argument("--sortie", default=str(SORTIE))
    p.add_argument("--lieux", default=str(LIEUX))
    p.add_argument("--choisis", default=str(CHOISIS), help="lieux_choisis.json : les adresses qui ont une page")
    p.add_argument("--france", default=str(FRANCE), help="dossier des villes françaises (<ville>/events.json)")
    p.add_argument("--sans-verification", action="store_true", help="ne pas vérifier que les photos s'affichent (tests)")
    a = p.parse_args()
    maintenant = lire_date(a.maintenant) if a.maintenant else datetime.now(BRUXELLES)
    evenements = json.loads(Path(a.events).read_text(encoding="utf-8")).get("events", [])
    dossier = Path(a.sortie)
    dossier.mkdir(exist_ok=True)
    comptes, ratees, choix = {}, [], {}
    for ville in VILLES:
        try:
            choix[ville] = choisir(evenements, ville, maintenant)
        except Exception as erreur:
            ratees.append(f"{ville} ({type(erreur).__name__}: {erreur})")
    for ville in VILLES_FR:      # un fichier français absent ou abîmé : la page d'hier reste, les autres se font
        try:
            fiches = json.loads((Path(a.france) / ville / "events.json").read_text(encoding="utf-8"))["events"]
            choix[ville] = choisir(fiches, ville, maintenant)
        except Exception as erreur:
            ratees.append(f"{ville} ({type(erreur).__name__}: {erreur})")
    lieux, du_lieu = lieux_avec_page(a.lieux, a.choisis), {}
    for lieu in lieux:
        try:
            du_lieu[lieu["slug"]] = evenements_du_lieu(lieu, evenements, maintenant)
        except Exception as erreur:
            ratees.append(f"lieu {lieu['slug']} ({type(erreur).__name__}: {erreur})")
    def photos_de(villes):
        return {lien_sur(i["ev"].get("image"), https_seulement=True) for v in villes if v in choix
                for i in choix[v][0] + choix[v][1]} - {None}
    urls, urls_fr = photos_de(VILLES), photos_de(VILLES_FR)
    urls |= {lien_sur(i["ev"].get("image"), https_seulement=True) for items in du_lieu.values() for i in items}
    urls.discard(None)
    valides = images_valides(sorted(urls), not a.sans_verification, maintenant)
    try:      # à part : une panne des photos françaises ne change rien aux pages belges
        valides_fr = images_valides(sorted(urls_fr), not a.sans_verification, maintenant)
    except Exception as erreur:
        valides_fr = set()
        ratees.append(f"photos France ({type(erreur).__name__})")
    secours = charger_secours()
    for ville in choix:
        try:
            contenu, comptes[ville] = page_ville(ville, choix[ville], secours, valides_fr if ville in VILLES_FR else valides, maintenant)
            (dossier / f"{ville}.html").write_bytes(contenu.encode("utf-8"))   # encodé avant d'ouvrir : jamais de page vide
        except Exception as erreur:
            ratees.append(f"{ville} ({type(erreur).__name__}: {erreur})")
    for ville in VILLES:
        comptes.setdefault(ville, 0)
    print(f"Photos : {len(valides | valides_fr)} sur {len(urls | urls_fr)} s'affichent, les autres sont remplacées par une photo de secours.")
    (dossier / "index.html").write_text(page_index(comptes, maintenant), encoding="utf-8")
    pages_lieux = dossier / "lieu"
    pages_lieux.mkdir(exist_ok=True)
    for lieu in lieux:
        if lieu["slug"] not in du_lieu:
            continue
        try:
            contenu = page_lieu(lieu, du_lieu[lieu["slug"]], secours, valides, maintenant)
            (pages_lieux / f"{lieu['slug']}.html").write_text(contenu, encoding="utf-8")
        except Exception as erreur:
            ratees.append(f"lieu {lieu['slug']} ({type(erreur).__name__}: {erreur})")
    # une page par événement de ces lieux : vivyo.app/evenement/<id> (QR code d'une affiche ou d'un plexi)
    pages_ev = dossier / "evenement"
    pages_ev.mkdir(exist_ok=True)
    n_ev = 0
    for lieu in lieux:
        items = du_lieu.get(lieu["slug"]) or []
        for item, photo in zip(items, choisir_photos(items, secours, valides)):
            ev_id = item["ev"].get("id") or ""
            if not ID_EVENEMENT.fullmatch(ev_id):
                continue
            try:
                (pages_ev / f"{ev_id}.html").write_text(page_evenement(lieu, item, photo, maintenant), encoding="utf-8")
                n_ev += 1
            except Exception as erreur:
                ratees.append(f"événement {ev_id} ({type(erreur).__name__}: {erreur})")
    if n_ev:
        print(f"Pages événements : {n_ev}")
    # jamais d'effacement automatique : un QR code imprimé ne doit pas tomber sur « introuvable » à cause d'un
    # passage raté du robot. Pour retirer la page d'un lieu, effacer sorties/lieu/<slug>.html à la main.
    if du_lieu:
        print("Pages lieux :", ", ".join(f"{s} {len(i)}" for s, i in du_lieu.items()))
    print("Pages sorties :", ", ".join(f"{PAGES[v][0]} {n}" for v, n in comptes.items()))
    if ratees:
        print("Pages non refaites :", "; ".join(ratees), file=sys.stderr)
        sys.exit(1)   # l'étape apparaît en rouge dans GitHub, sans bloquer les événements


if __name__ == "__main__":
    main()
