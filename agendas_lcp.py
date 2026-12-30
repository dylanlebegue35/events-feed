"""Agendas des sites communaux flamands faits avec « Icordis » (LCP nv) : la commune y affiche son agenda UiT
(concerts, fêtes, marchés, brocantes, sport, expos, famille). Plus de 130 communes utilisent les mêmes pages
(« /activiteiten » puis « /activiteiten/detail/<n°>/<titre> », ou l'ancienne forme « /activiteitenoverzicht » puis
« /activiteitendetail/<n°>/<titre> ») : un seul lecteur, sans IA, sans clé et sans frais.
Branché dans sources.json, « agendas_lcp » (30/12/2026).

Le site est un tiers (il peut être piraté) : chaque champ est nettoyé et borné, les liens restent sur le domaine du site,
l'affiche n'est prise que chez UiTdatabank (puis recopiée par le robot), une fiche mal formée est sautée seule, le nombre
de fiches par commune est plafonné et la lecture est limitée dans le temps.

robots.txt de ces sites : les adresses avec « ? » sont interdites, sauf « ?page=n » ; les dossiers d'images aussi.
On ne lit donc que la liste (« ?page=n ») et les pages de détail, avec une seconde d'attente entre deux pages.

Même lecteur pour les sites communaux « Paddle » (Digitaal Vlaanderen : « /nl/agenda/zoeken » puis
« /nl/agenda/e/<titre>/<n° UiT> »), qui donnent en plus la position exacte du lieu ; leur robots.txt demande 10 s entre
deux pages (« delai » dans sources.json).

Doucement : tous les sites Icordis sont chez le même hébergeur, qui ne répond plus à qui lit trop vite (vu le 30/12 avec
32 communes à la fois). On lit peu de communes à la fois, on abandonne une commune après 2 échecs de suite, et toute
la lecture s'arrête après 5 communes en panne de suite ; on n'insiste jamais.

La mémoire (lcp_cache.json) garde les fiches lues : une page n'est relue que tous les quelques jours, et une commune
en panne garde ses dates de la dernière lecture."""
import concurrent.futures
import hashlib
import html
import json
import re
import threading
import time
import unicodedata
from datetime import datetime, timedelta
from urllib.parse import quote, urlsplit

MAX_PAR_SOURCE = 10         # fiches publiées par commune
HORIZON_JOURS = 45          # seulement les sorties qui commencent dans les 45 jours
DUREE_MAX_JOURS = 62        # « toute l'année » : pas une sortie
DATES_MAX = 6               # au-delà : rendez-vous répété (cours, permanence), pas une sortie
PAGES_LISTE = 8             # pages de liste lues par commune
PAGES_PADDLE = 5            # sites « Paddle » (10 s entre deux pages)
DETAILS_PAR_PASSAGE = 30    # pages de détail lues par commune et par passage
RELIRE_LISTE_JOURS = 2
RELIRE_FICHE_JOURS = 5
OUBLIER_JOURS = 7           # liste illisible depuis une semaine : plus rien de cette commune
ATTENTE = 1.0               # robots.txt : « Crawl-delay: 1 »
FILS = 4                    # communes lues en même temps, pour chacun des deux hébergeurs (Icordis, Paddle)
ECHECS_PAR_COMMUNE = 2      # deux pages de suite sans réponse : on laisse cette commune
PANNES_DE_SUITE = 5         # cinq communes de suite en panne : l'hébergeur freine, on arrête là
OCTETS_MAX = 3_000_000

CHEMINS = ("/activiteiten", "/events", "/kalender", "/activiteitenoverzicht", "/nl/agenda/zoeken", "/agenda/zoeken")
_DETAIL = re.compile(r"""href=["']?((?:https?://[^/"'\s>]+)?/(?:(?:(?:activiteiten|events|kalender)/detail|activiteitendetail)/\d{1,9}/[^"'\s>?#]{0,200}|"""
                     r"""(?:nl/)?agenda/e/[^"'\s>?#/]{1,200}/[0-9a-f-]{36}))""")
MOIS = {m: i + 1 for i, m in enumerate("januari februari maart april mei juni juli augustus september oktober november december".split())}
MOIS.update({"jan": 1, "feb": 2, "mrt": 3, "apr": 4, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "sept": 9, "okt": 10, "nov": 11, "dec": 12})
_DATE = re.compile(r"(?<!\d)(\d{1,2})\s+(" + "|".join(sorted(MOIS, key=len, reverse=True)) + r")\.?\s+(20\d\d)(?!\d)", re.I)
_HEURE = re.compile(r"(?<![\d.,€])([01]?\d|2[0-3])(?:\s?[:.u]\s?([0-5]\d))?(?![\d])")
_IMAGE = re.compile(r"https://images\.uitdatabank\.be/[0-9a-fA-F-]{36}\.(?:jpe?g|png)(?![\w])")

# Titres (adresse de la page comprise) qui ne sont pas une sortie : cours, permanences, stages, réunions, repas de service…
EXCLUS = re.compile(
    r"\b(cursus|lessen(reeks)?|les|initiatie(les|reeks)?|\w*(naai|zwem|dans|kook|teken|muziek|taal|fiets)les(sen)?|taalcaf\w*|zwemmen|lidmaatschap|inschrijv\w*|vergadering|gemeenteraad|raad(scommissie)?|zitdag|spreekuur|"
    r"bloed\w*|donor\w*|digi\w*|computer\w*|smartphone|infomoment|infoavond|info-?sessie|infodag|opendeur\w*|workshop\w*|atelier|"
    r"opleiding|vorming|\w*kamp(en)?|speelplein\w*|\w*vakantie\w*|activiteit(en)?|opvang|ouderen\w*|speelgoed\w*|uitleen\w*|yoga|zumba|pilates|fitness|tai-?chi|qi-?gong|"
    r"gym\w*|turnen|petanque|linedance|aqua\w*|zwemles\w*|dienstencentrum|buurt(maaltijd|restaurant)|maaltijd\w*|soep\w*|"
    r"koffie\w*|praat\w*|babbel\w*|repair|voorlees\w*|bibliotheek|bib|kaarting|kaarten|rummikub|bingo\s?senior|senioren\w*|"
    r"handwerk|brei\w*|haak\w*|mantelzorg\w*|lotgenoten\w*|hulp\w*|mediteren|meditatie|mindful\w*|lezing|nascholing|studiedag|"
    r"vacature|sluiting|gesloten|containerpark|recyclage\w*|inzameling\w*|ophaling|wekelijkse|abonnement\w*|"
    r"okra|neos|s-?plus|plussers|55-?p\w*|ldc|inloop\w*|overleden|rouw\w*|gezondheid\w*|bewegen|sportelclub|wandelclub|koken|"
    r"samenzijn|verkoop|uitstap|reeks|leden\w*|\w*kaarting|kaart(avond|namiddag)|ontmoeting\w*|samana|repetitie\w*|proefles\w*|bespreken|clubavond|eucharistie\w*|spel(len)?(namiddag|avond)\w*|kaart- en spel\w*|\w*schaak\w*|\w*schaken|sneukel\w*|"
    r"wzc|woonzorg\w*|nieuwjaars-?(receptie|drink|borrel)\w*|receptie|n-va|cd&v|vlaams belang|open vld|"      # réceptions de la commune ou d'un parti
    r"geannuleerd|afgelast|uitgesteld|uitverkocht|volzet|volboekt)\b|(?<!\d)\d{2} ?\+(?!\d)", re.I)
# Titres qui sont sûrement une sortie
BONS = re.compile(
    r"concert|optreden|live|festival|fuif|party|\bbal\b|\bdj\b|quiz|comedy|theater|toneel|musical|revue|show|cabaret|circus|"
    r"markt|braderie|rommel|brocante|jumble|beurs|kermis|feest|stoet|parade|carnaval|kerst|nieuwjaar|winter(bar|terras|dorp|tover)|"
    r"expo|tentoonstelling|film|cinema|jogging|\brun\b|loop|cross|wandel\w*tocht|fietstocht|toertocht|match|tornooi|drink|proeverij", re.I)

# Types UiT (liens « ?offer= » de la page) → catégorie Vivyo. None = pas une sortie.
TYPES = (
    (r"cursus|lessenreeks|kamp of vakantie|speelplein|lezing of congres|doorlopend|route|monument", None),
    (r"concert", "concert"), (r"festival", "festival"), (r"party of fuif", "party"),
    (r"theatervoorstelling|dans|voorstelling|comedy|circus", "theatre"), (r"film", "cinema"),
    (r"tentoonstelling", "expo"), (r"rommelmarkt|brocante", "flea"), (r"markt|braderie|beurs|kermis|feestelijkheid", "fair"),
    (r"eet- of drankfestijn", "food"), (r"spel of quiz", "culture"), (r"sportwedstrijd|sportactiviteit", "sport"),
    (r"begeleide uitstap|rondleiding", "culture"),
)
# Sans type lisible : la catégorie se déduit du titre.
PAR_TITRE = (
    (r"rommelmarkt|brocante", "flea"), (r"concert|optreden|jazz|blues|koor\b|harmonie|fanfare", "concert"),
    (r"festival", "festival"), (r"fuif|party|\bbal\b|\bdj\b", "party"), (r"theater|toneel|musical|comedy|cabaret|revue|circus", "theatre"),
    (r"expo|tentoonstelling", "expo"), (r"film|cinema", "cinema"), (r"markt|braderie|beurs|kermis|stoet|feest|kerst|nieuwjaars(receptie|drink|borrel)|winter(bar|terras|dorp|tover)", "fair"),
    (r"jogging|\brun\b|loop|cross|tocht|match|tornooi|wandel|duik\b", "sport"), (r"proeverij|eetfestijn|foodtruck|bbq|barbecue", "food"),
    (r"quiz", "culture"),
)


def _texte(v, n):
    """Du texte seulement : sans balise ni caractère invisible, de longueur bornée."""
    if not isinstance(v, str):
        return ""
    v = re.sub(r"<(script|style|svg)\b.*?(</\1>|$)", " ", v[:20000], flags=re.S | re.I)
    v = html.unescape(re.sub(r"<[^<>]*>", " ", v))
    v = re.sub(r"<[A-Za-z/!][^<>]*(>|$)", " ", v)
    v = "".join(" " if unicodedata.category(c) in ("Cc", "Zl", "Zp") else "" if unicodedata.category(c) in ("Cf", "Cs") else c for c in v)
    return re.sub(r"\s+", " ", v).strip()[:n]


def normal(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def liens_de_la_liste(page, base):
    """Adresses des fiches d'une page de liste, dans l'ordre, sur le site lui-même seulement."""
    hote = (urlsplit(base).hostname or "").removeprefix("www.")
    out, vus = [], set()
    for lien in _DETAIL.findall(page or "")[:2000]:      # liste géante d'un site piraté : bornée
        lien = html.unescape(lien)
        if lien.startswith("/"):
            lien = base.rstrip("/") + lien
        u = urlsplit(lien)
        if u.scheme not in ("http", "https") or (u.hostname or "").removeprefix("www.") != hote or u.username or u.port:
            continue
        if not lien.isprintable() or len(lien) > 300 or re.search(r"""["'<>\\\s]""", lien):
            continue
        if lien not in vus:
            vus.add(lien)
            out.append(lien)
    return out


def titre_du_lien(lien):
    morceaux = lien.rstrip("/").split("/")
    if re.fullmatch(r"[0-9a-f-]{36}", morceaux[-1]):        # « Paddle » : le titre est avant le numéro UiT
        morceaux = morceaux[:-1]
    return morceaux[-1].replace("-", " ")


def candidats(liens):
    """Fiches à lire : celles dont le titre n'est pas un cours ou une permanence, les sorties évidentes d'abord."""
    vus, bons, autres = set(), [], []
    for lien in liens:
        t = titre_du_lien(lien)
        if EXCLUS.search(t):
            continue
        cle = re.sub(r"\d+", "", t).strip() or t       # la même activité répétée : une seule fiche
        if cle in vus:
            continue
        vus.add(cle)
        (bons if BONS.search(t) else autres).append(lien)
    return bons + autres


def _apres_titre(page, mots, taille=3000):
    """Le bloc qui suit un intertitre (« Waar », « Prijs »…), jusqu'à l'intertitre suivant."""
    m = re.search(r"<h[23][^<>]{0,500}>\s*(?:<span[^<>]{0,500}>)?\s*(?:%s)\s*(?:</span>)?\s*</h[23]>" % mots, page)
    if not m:
        return ""
    bloc = page[m.end():m.end() + taille]
    fin = re.search(r"<h[23]\b|<footer\b", bloc)
    return bloc[:fin.start()] if fin else bloc


def _bloc_dates(page):
    m = re.search(r"""id=["']?(?:events-list-dates|eventdates)["']?[^<>]{0,500}>""", page)
    if m:
        bloc = page[m.end():m.end() + 20000]
    else:
        bloc = _apres_titre(page, "Wanneer", 20000)
        u = re.search(r"<ul\b[^<>]{0,500}>", bloc)
        bloc = bloc[u.end():] if u else ""
    fin = re.search(r"</ul>", bloc)
    return bloc[:fin.start()] if fin else bloc


def _instants(texte):
    """[(date, (h, min) ou None, (h, min) ou None), …] : les jours d'une ligne de dates avec les heures qui suivent."""
    dates = list(_DATE.finditer(texte))
    out = []
    for i, m in enumerate(dates):
        suite = texte[m.end():dates[i + 1].start() if i + 1 < len(dates) else len(texte)]
        heures = [(int(h), int(mn or 0)) for h, mn in _HEURE.findall(suite[:80])][:2]
        try:
            jour = datetime(int(m.group(3)), MOIS[m.group(2).lower()], int(m.group(1)))
        except ValueError:
            continue
        out.append((jour, heures[0] if heures else None, heures[1] if len(heures) > 1 else None))
    return out


def dates(page):
    """[(début, fin, heure connue, fin connue), …] d'après le bloc « Wanneer »."""
    out = []
    lignes = re.findall(r"<li\b[^<>]{0,500}>(.*?)(?=<li\b|$)", _bloc_dates(page), re.S)
    for ligne in lignes[:60]:
        out += dates_d_une_ligne(_texte(ligne, 400))
    return sorted(out)


def dates_d_une_ligne(texte):
    """[(début, fin, heure connue, fin connue)] d'une ligne « … 2027 van 14:00 tot 15:00 », ou [] si aucune date."""
    for inst in (_instants(texte),):
        if not inst:
            return []
        jour, h1, h2 = inst[0]
        debut = jour.replace(hour=h1[0], minute=h1[1]) if h1 else jour.replace(hour=10)
        fin_connue = False
        if len(inst) > 1:                              # « … tot zondag 3 januari 20 u. »
            jour2, h3, _ = inst[-1]
            fin = jour2.replace(hour=h3[0], minute=h3[1]) if h3 else jour2.replace(hour=18)
            fin_connue = bool(h3)
        elif h2:
            fin = jour.replace(hour=h2[0], minute=h2[1])
            if fin <= debut:
                fin += timedelta(days=1)               # « de 21 à 3 heures »
            fin_connue = True
        else:
            fin = debut + timedelta(hours=3)
        return [(debut, fin, bool(h1), fin_connue)] if fin >= debut else []


def _paddle(page):
    """Fiche d'un site « Paddle » : la position exacte est dans la page (bloc de la carte)."""
    def bloc(nom):
        m = re.search(r'class="content-item %s">(.{0,8000}?)</div>' % nom, page, re.S)
        return m.group(1) if m else ""

    h1 = re.search(r"<h1[^<>]{0,500}>(.{0,3000}?)</h1>", page, re.S)
    titre = _texte(h1.group(1), 160) if h1 else ""
    quand = []
    for morceau in re.split(r"<br\s*/?>|\bOp\b", re.split(r"<ul\b", bloc("when"))[0])[:60]:   # les heures d'ouverture ne sont pas des dates
        quand += dates_d_une_ligne(_texte(morceau, 300))
    carte = re.search(r'class="google-map" data-location="([^"]{5,1500})"', page)
    try:
        d = json.loads(html.unescape(carte.group(1)))
        adresse, geo = d.get("address") or {}, d.get("geo") or {}
        lat, lon = float(geo["latitude"]), float(geo["longitude"])
    except Exception:
        return None
    if not titre or not quand or not (50.6 <= lat <= 51.6 and 2.4 <= lon <= 6.0):
        return None
    prix_txt = _texte(bloc("prices"), 300)
    gratis = bool(re.search(r"\bgratis\b", prix_txt, re.I)) and "€" not in prix_txt
    prix = re.search(r"€\s*(\d{1,4}(?:[.,]\d{1,2})?)", prix_txt)
    desc = _texte(bloc("description"), 600)
    image = _IMAGE.search(page[h1.start():])
    ville = _texte(adresse.get("city"), 60)
    return {
        "titre": titre, "lieu": _texte(d.get("name"), 90), "rue": _texte(adresse.get("street"), 90),
        "cp": _texte(adresse.get("postalcode"), 4), "ville": ville, "pos": [round(lat, 6), round(lon, 6), ville], "types": [],
        "resume": desc, "image": image.group(0) if image else None,
        "annule": bool(re.search(r"\b(geannuleerd|afgelast|uitverkocht|volzet|volboekt|uitgesteld)\b", f"{titre} {desc[:200]}", re.I)),
        "nb_dates": len(quand), "gratuit": gratis, "prix": float(prix.group(1).replace(",", ".")) if prix and not gratis else None,
        "dates": [[a.isoformat(timespec="minutes"), b.isoformat(timespec="minutes"), h, k] for a, b, h, k in sorted(quand)][:DATES_MAX + 1],
    }


def lire_fiche(page, lien):
    """Ce que dit une page de détail, nettoyé et borné, ou None si ce n'est pas une fiche lisible."""
    # revue du 30/12 : des milliers d'espaces après un « <h2> » bloquaient le robot entier (temps quadratique)
    page = re.sub(r"\s+", " ", (page or "")[:600_000])
    if page and "/agenda/e/" in lien:
        return _paddle(page)
    if not page or not any(m in page for m in ("events-detail", "event-detail", "events-list-dates", 'id="eventdates"')):
        return None
    h1 = next((m for m in re.finditer(r"<h1\b([^<>]{0,500})>(.{0,3000}?)</h1>", page, re.S) if "logo" not in m.group(1) + m.group(2)[:60]), None)
    titre = _texte(re.split(r"""<span[^>]*class=["']?icon-fly""", h1.group(2))[0], 160) if h1 else ""
    quand = dates(page)
    if not titre or not quand:
        return None
    corps = page[h1.start():]
    pied = corps.find("<footer")
    corps = corps[:pied] if pied > 0 else corps

    lieu = _apres_titre(page, "Waar|Locatie")

    def classe(nom):
        m = re.search(r"""class=["']?(?:location(?:-|__)%s|txt-%s|%s)["']?[^<>]{0,500}>(.*?)</""" % (nom, nom, nom), lieu, re.S)
        return _texte(m.group(1), 90) if m else ""

    nom = classe("name")
    rue = _texte((re.search(r"""class=["']?(?:txt-)?street["']?[^<>]{0,500}>(.*?)</span>""", lieu, re.S) or [None, ""])[1], 90)
    ville = _texte((re.search(r"""class=["']?(?:txt-)?city["']?[^<>]{0,500}>(.*?)</span>""", lieu, re.S) or [None, ""])[1], 60)
    cp = (re.search(r"""class=["']?(?:txt-)?postal["']?[^<>]{0,500}>(?:\s*<span>[^<]*</span>)?\s*(\d{4})""", lieu) or [None, ""])[1]
    if not rue:                                          # ancienne mise en page : l'adresse est dans le lien vers la carte
        m = re.search(r"""maps\.google\.com/maps\?q=([^"'<>]{3,200})""", lieu)
        adresse = _texte(html.unescape(m.group(1)), 200) if m else ""
        m = re.match(r"(.*?),?\s*(\d{4})\s+([^()]+?)\s*(?:\(([^()]*)\))?$", adresse)
        if m:
            rue, cp, ville = m.group(1).strip(" ,"), m.group(2), (m.group(4) or m.group(3)).strip()

    types = []
    for m in re.finditer(r"""href=["']?/(?:activiteiten|events|kalender)\?(?:offer|c|category)=[^<>]{0,500}>(.{0,400}?)</a>""", corps, re.S):
        t = _texte(m.group(1), 60)
        if t and t not in types:
            types.append(t)

    prix_txt = _texte(_apres_titre(page, "Prijs", 1500), 300)
    desc = ""
    for motif in (r"""id=["']?eventdetail["']?[^<>]{0,500}>(.{0,8000}?)</div>""", r"""class=["'](?:long|short)["'][^<>]{0,500}>(.{0,8000}?)</div>""",
                  r"""class=(?:long|short)\b[^<>]{0,500}>(.{0,8000}?)</div>""", r"""class=["']short box["'][^<>]{0,500}>(.{0,8000}?)</div>""", r"""<h2[^<>]{0,500}>\s*<span>Wat</span>\s*</h2>(.{0,8000}?)(?=<h2\b)"""):
        m = re.search(motif, corps, re.S)
        if m:
            desc = _texte(m.group(1), 600)
            if desc:
                break
    image = _IMAGE.search(corps)
    annule = bool(re.search(r"EventCancelled|EventPostponed|>\s*(Geannuleerd|Afgelast|Uitverkocht|Volzet|Volboekt|Uitgesteld)\b", corps, re.I)
                  or re.search(r"\b(geannuleerd|afgelast|uitverkocht|volzet|volboekt)\b", f"{titre} {desc[:200]}", re.I))
    gratis = bool(re.search(r"\bgratis\b|\bvrije (toegang|inkom)\b", prix_txt, re.I)) and "€" not in prix_txt
    prix = re.search(r"€\s*(\d{1,4}(?:[.,]\d{1,2})?)", prix_txt)
    return {
        "titre": titre, "lieu": nom, "rue": rue, "cp": cp, "ville": re.sub(r"\s*\(.*\)", "", ville), "types": types[:5],
        "resume": desc, "image": image.group(0) if image else None, "annule": annule, "nb_dates": len(quand),
        "gratuit": gratis, "prix": float(prix.group(1).replace(",", ".")) if prix and not gratis else None,
        "dates": [[d.isoformat(timespec="minutes"), f.isoformat(timespec="minutes"), h, k] for d, f, h, k in quand
                  if f.year >= 2020][:DATES_MAX + 1],
    }


def categorie(f):
    """Catégorie Vivyo d'une fiche, ou None quand ce n'est pas une sortie."""
    titre = f.get("titre", "")
    types = " | ".join(f.get("types") or []).lower()
    if EXCLUS.search(titre) or re.search(r"cursus|lessenreeks|kamp of vakantie|speelplein", types) \
            or re.search(r"\b(ldc|wzc|woonzorg\w*|dienstencentrum)\b", f.get("lieu") or "", re.I):
        return None
    if "route" in types and f.get("nb_dates", 1) == 1 and BONS.search(titre) and not re.search(r"cursus|lessenreeks|kamp|lezing", types):
        return "sport"                                   # « Nieuwjaarstocht » : un départ, un jour
    for motif, cat in TYPES:
        if re.search(motif, types):
            if cat == "sport" and re.search("sportactiviteit", types) and not BONS.search(titre):
                return None                              # entraînement de club, sport libre : pas une sortie
            if cat == "fair" and re.search(r"rommelmarkt|brocante", titre, re.I):
                return "flea"
            return cat
    for motif, cat in PAR_TITRE:
        if re.search(motif, titre, re.I):
            return cat
    return None


def a_venir(f, aujourd_hui):
    """Vrai s'il reste une date à venir (même au-delà des 45 jours : la fiche reste en mémoire)."""
    return f.get("nb_dates", 1) <= DATES_MAX and any(d[1][:10] >= aujourd_hui.isoformat() for d in f.get("dates") or [])


def prochaine_date(f, aujourd_hui):
    """La prochaine date à publier (début, fin, heure connue, fin connue), ou None."""
    if f.get("nb_dates", 1) > DATES_MAX:
        return None
    for d, fin, h, k in f.get("dates") or []:
        debut, fin = datetime.fromisoformat(d), datetime.fromisoformat(fin)
        if fin.date() < aujourd_hui or debut.date() > aujourd_hui + timedelta(days=HORIZON_JOURS):
            continue
        if fin < debut or (fin - debut).days > DUREE_MAX_JOURS:
            continue
        return debut, fin, h, k
    return None


# ------------------------------------------------------------ position : géocodeur officiel de la Flandre (sans clé)
GEOCODEUR = "https://geo.api.vlaanderen.be/geolocation/v4/Location?q="


def position(rue, cp, ville, fetch):
    """([lat, lon], commune) d'une adresse, seulement si la rue (et le code postal) trouvés sont bien ceux demandés."""
    if not rue or not (cp or ville):
        return None
    rue_simple = re.split(r"[,/(]| z ?/ ?n\b| zn\b", rue, flags=re.I)[0].strip()
    sans_numero = re.sub(r"\s+\d.*$", "", rue_simple)                  # numéro absent du registre : la rue seule
    sans_initiale = re.sub(r"^(?:[A-Za-z]{1,2}\.\s*)+", "", sans_numero)   # « A. Nelissenlaan »
    voulu = normal(rue_simple)
    for essai in dict.fromkeys([rue_simple, sans_numero, sans_initiale]):
        if len(essai) < 4:
            continue
        q = f"{essai}, {cp} {ville}".strip()
        res = json.loads(fetch(GEOCODEUR + quote(q), timeout=15, max_octets=200_000)).get("LocationResult") or []
        for r in res[:3]:
            voie = normal(r.get("Thoroughfarename"))
            if not voie or not re.search(r"(^| )%s($| )" % re.escape(voie), voulu):
                continue
            if cp and r.get("Zipcode") and str(r["Zipcode"]) != cp:
                continue
            loc = r.get("Location") or {}
            try:
                lat, lon = float(loc["Lat_WGS84"]), float(loc["Lon_WGS84"])
            except (KeyError, TypeError, ValueError):
                continue
            if 50.6 <= lat <= 51.6 and 2.4 <= lon <= 6.0:
                return [round(lat, 6), round(lon, 6), _texte(r.get("Municipality"), 60)]
    return None


# ------------------------------------------------------------ lecture d'une commune
def lire_source(s, memo, geo, verrou, fetch, aujourd_hui, fini, dormir=time.sleep):
    """Met à jour la mémoire d'une commune (liste puis fiches). memo = sa mémoire, modifiée sur place."""
    base = s["url"].rstrip("/")
    chemin = s.get("path") if s.get("path") in CHEMINS else "/activiteiten"
    jour = aujourd_hui.isoformat()
    limite_liste = (aujourd_hui - timedelta(days=RELIRE_LISTE_JOURS)).isoformat()
    fiches = memo.setdefault("fiches", {})
    paddle = chemin.endswith("agenda/zoeken")
    try:
        attente = min(10.0, max(ATTENTE, float(s.get("delai") or ATTENTE)))
    except (TypeError, ValueError):
        attente = ATTENTE

    echecs = [0]

    def page(url):
        if echecs[0] >= ECHECS_PAR_COMMUNE:
            raise RuntimeError("le site ne répond plus : relu à un prochain passage")
        try:
            t = fetch(url, timeout=15, max_octets=OCTETS_MAX)
        except Exception:
            echecs[0] += 1
            raise
        finally:
            dormir(attente)
        echecs[0] = 0
        return t

    if not memo.get("lu") or memo["lu"] <= limite_liste:
        liens, coupee = [], False
        for n in range(1, (PAGES_PADDLE if paddle else PAGES_LISTE) + 1):
            if fini():
                coupee = True
                break
            try:
                nouveaux = [l for l in liens_de_la_liste(page(base + chemin + (f"?page={n - 1 if paddle else n}" if n > 1 else "")), base) if l not in liens]
            except Exception:
                if n == 1:
                    raise
                coupee = True
                break
            if not nouveaux:
                break
            liens += nouveaux
        if not liens:
            raise RuntimeError("aucune activité dans la liste")
        if coupee:                                       # liste incomplète : les fiches déjà connues restent
            liens += [l for l in fiches if l not in liens]
        memo["liens"], memo["lu"] = candidats(liens)[:150], jour
    liens = memo.get("liens") or []
    for l in list(fiches):
        if l not in liens:
            del fiches[l]                                # plus dans la liste : annulée ou passée
    limite_fiche = (aujourd_hui - timedelta(days=RELIRE_FICHE_JOURS)).isoformat()
    bonnes, lues = 0, 0
    for lien in liens:
        if bonnes >= MAX_PAR_SOURCE + 2:
            break
        vu = fiches.get(lien)
        if vu is None or vu.get("lu", "") <= limite_fiche and vu.get("f"):
            if lues >= DETAILS_PAR_PASSAGE or fini() or echecs[0] >= ECHECS_PAR_COMMUNE:
                if vu is None:
                    continue
            else:
                lues += 1
                try:
                    f = lire_fiche(page(lien), lien)
                except Exception:
                    f = vu.get("f") if vu else None
                    if vu is None:
                        continue                         # page en panne : réessayée au passage suivant
                garder = f and not f["annule"] and categorie(f) and a_venir(f, aujourd_hui)
                vu = fiches[lien] = {"lu": jour, "f": f if garder else None}
        f = vu.get("f")
        if not f or not prochaine_date(f, aujourd_hui):
            continue
        if f.get("pos"):
            bonnes += 1
            continue
        cle = "|".join(normal(f.get(k)) for k in ("rue", "cp", "ville"))
        with verrou:
            connu = cle in geo
        if not connu and not fini():
            try:
                pos = position(f.get("rue"), f.get("cp"), f.get("ville"), fetch)
                with verrou:
                    geo[cle] = pos
                connu = True
            except Exception:
                pass
        if connu and geo.get(cle):
            bonnes += 1
    return lues


def evenements(s, memo, geo, aujourd_hui, noms_fr):
    """Les fiches publiées d'une commune, d'après sa mémoire (aucun accès au réseau)."""
    out, vus = [], set()
    limite = (aujourd_hui - timedelta(days=OUBLIER_JOURS)).isoformat()
    if not memo.get("lu") or memo["lu"] < limite:
        return out
    fiches = memo.get("fiches") or {}
    for lien in memo.get("liens") or []:
        if len(out) >= MAX_PAR_SOURCE:
            break
        try:
            f = (fiches.get(lien) or {}).get("f")
            if not f or f.get("annule"):
                continue
            cat, quand = categorie(f), prochaine_date(f, aujourd_hui)
            pos = f.get("pos") or geo.get("|".join(normal(f.get(k)) for k in ("rue", "cp", "ville")))
            if not cat or not quand or not pos:
                continue
            debut, fin, heure, fin_connue = quand
            if (debut.hour, debut.minute, fin.hour, fin.minute) == (0, 0, 23, 59):      # « 0 h → 23 h 59 » : heure inconnue
                debut, fin, heure, fin_connue = debut.replace(hour=10), fin.replace(hour=18, minute=0), False, False
            titre = _texte(f["titre"], 160)
            lieu = _texte(f.get("lieu"), 90) or _texte(f.get("rue"), 90)
            ville = noms_fr.get(normal(pos[2])) or noms_fr.get(normal(f.get("ville"))) or s["city"]
            if (normal(titre), debut.date()) in vus:
                continue
            vus.add((normal(titre), debut.date()))
            base = re.sub(r"[^a-z0-9]+", "-", normal(f"{s['city']}-{titre}"))[:56].strip("-")
            empreinte = hashlib.sha256(f"{titre}|{debut.isoformat()}|{lieu}".encode()).hexdigest()[:8]
            e = {
                "id": f"lcp-{base}-{debut.date()}-{empreinte}", "title": titre, "category": cat, "venue": lieu, "city": ville,
                "lat": float(pos[0]), "lon": float(pos[1]),
                "start": debut.isoformat(timespec="seconds"), "end": fin.isoformat(timespec="seconds"),
                # « fit=max » : réduite si elle est très grande, jamais agrandie
                "image": f["image"] + "?width=1400&height=1800&fit=max" if f.get("image") and _IMAGE.fullmatch(f["image"]) else None,
                "page_url": lien, "url": lien, "summary": _texte(f.get("resume"), 400)[:300].rstrip(),
                "price_from": None if f.get("gratuit") else f.get("prix"), "free": True if f.get("gratuit") else None,
                "audience": [], "tags": [_texte(t, 40) for t in (f.get("types") or [])[:4] if t != "Type onbepaald"],
                "address": ", ".join(x for x in (_texte(f.get("rue"), 90), f"{f.get('cp', '')} {f.get('ville', '')}".strip()) if x),
                "source": s["name"],
            }
            if heure:
                e["time_known"] = True
            if fin_connue:
                e["end_known"] = True
            out.append(e)
        except Exception:
            continue
    return out


def lire(sources, cache, fetch, aujourd_hui, noms_fr, secondes=300, fils=FILS, dormir=time.sleep):
    """Lit les communes dues (les plus anciennes d'abord) pendant « secondes » au plus, puis publie toutes celles en mémoire.
    Renvoie (événements, compte rendu). cache est modifié sur place : {"sources": {nom: mémoire}, "geo": {adresse: position}}."""
    memos, geo = cache.setdefault("sources", {}), cache.setdefault("geo", {})
    debut = time.monotonic()
    fini = lambda: time.monotonic() - debut > secondes
    verrou = threading.Lock()
    actives = [s for s in sources if s.get("enabled", True) and str(s.get("url", "")).startswith("https://") and s.get("name")]
    memoire = lambda s: memos.get(s["name"]) or {}
    ordre = sorted(actives, key=lambda s: max(str(memoire(s).get("lu") or ""), str(memoire(s).get("echec") or "")))
    pannes, lues = {}, [0]

    def une(s, suite):
        if fini() or suite[0] >= PANNES_DE_SUITE:
            return
        memo = json.loads(json.dumps(memoire(s)))
        try:
            n = lire_source(s, memo, geo, verrou, fetch, aujourd_hui, fini, dormir)
        except Exception as ex:
            with verrou:
                pannes[s["name"]] = str(ex)[:120]
                suite[0] += 1
                memos[s["name"]] = dict(memoire(s), echec=aujourd_hui.isoformat())   # elle repasse après les autres
            return
        with verrou:
            suite[0] = 0
            memo.pop("echec", None)
            memos[s["name"]] = memo
            lues[0] += n

    def groupe(liste):                       # un hébergeur : peu de communes à la fois, arrêt s'il freine
        suite = [0]
        with concurrent.futures.ThreadPoolExecutor(max(1, fils)) as ex:
            list(ex.map(lambda s: une(s, suite), liste))

    paddle = [s for s in ordre if str(s.get("path", "")).endswith("agenda/zoeken")]
    with concurrent.futures.ThreadPoolExecutor(2) as ex:
        list(ex.map(groupe, [[s for s in ordre if s not in paddle], paddle]))
    out = []
    for s in actives:
        out += evenements(s, memos.get(s["name"]) or {}, geo, aujourd_hui, noms_fr)
    noms = {s["name"] for s in actives}
    for nom in [n for n in memos if n not in noms]:
        del memos[nom]
    bilan = {"source": "Agendas communaux flamands (LCP)", "ok": True, "communes": len(actives), "fiches_lues": lues[0],
             "publies": len(out), "communes_avec_sorties": len({e["source"] for e in out}), "en_panne": len(pannes),
             "pannes": dict(sorted(pannes.items())[:10]), "secondes": round(time.monotonic() - debut)}
    return out, bilan
