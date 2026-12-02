"""Fiches d'événements complètes (« full data », demande de Dylan du 2/12/2026).

« Le but, c'est que chaque événement soit full data » : photo, date et horaires (début, fin si connue), prix bien
affiché, lien des billets, adresse. Ce module rassemble les règles, sans réseau (testables à part) :

- les prix lus dans les données structurées (schema.org « offers ») ou par l'IA : de X à Y €, prévente / sur place ;
- le lien des billets (billetterie connue, bouton « Billets » de Facebook, « offers.url ») ;
- l'heure de début et de fin, seulement quand une source la donne ;
- l'adresse du lieu ;
- les fiches Facebook lues sur le Mac (fiches_facebook.json, voir fiches_facebook.py).

Règle d'or : JAMAIS de prix inventé ni deviné. Un prix vient d'une source lue, sinon rien ; « Gratuit » seulement si la
source le dit. Les champs ajoutés à events.json (l'app 1.5 les ignore, la suivante les affiche) :
  price_max (prix le plus cher ; égal à price_from = prix unique), price_presale et price_door (les deux ou aucun),
  tickets (lien des billets ou de réservation, https), time_known (l'heure de début vient de la source),
  end_known (l'heure de fin vient de la source), address (rue, numéro, code postal, ville).
"""
import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
FICHES_FB = HERE / "fiches_facebook.json"

# Heures mises par défaut par le robot (10 h) ou par Facebook (minuit) : l'app écrit alors « horaire à confirmer ».
HEURES_PAR_DEFAUT = ("00:00", "10:00")

# Sites de billetterie ou de réservation : un lien vers eux est un lien « Billets ».
BILLETTERIES = re.compile(
    r"(^|\.)(ticketmaster\.[a-z.]+|paylogic\.com|utick\.(be|net)|ticketmatic\.com|infinitix\.be|weezevent\.com|"
    r"eventbrite\.[a-z.]+|billetweb\.fr|tickettailor\.com|buytickets\.at|feverup\.com|shotgun\.live|dice\.fm|eventix\.io|"
    r"yurplan\.com|helloasso\.com|eventside\.be|ra\.co|ticketswap\.[a-z]+|universe\.com|tickets\.[a-z0-9-]+\.[a-z]+|"
    r"shop\.[a-z0-9-]+\.[a-z]+|billetterie\.[a-z0-9-]+\.[a-z]+|eshop\.[a-z0-9-]+\.[a-z]+)$", re.I)
CHEMIN_BILLETS = re.compile(r"/(tickets?|billets?|billetterie|reserv|r[ée]servation|booking|book|bestel|kaarten|shop)(/|$|[-_?])", re.I)
# adresse « signée » (jeton, signature, clé) : GitHub refuse tout envoi qui en contient (vu par la session France le 1/12),
# et ce n'est pas à publier. Même liste que fr/robot_fr.py.
URL_SIGNEE = re.compile(r"[?&;#](secret|token|access_?token|sig|signature|x-amz-[a-z-]+|awsaccesskeyid|api_?key|key|auth|"
                        r"expires|policy|key-pair-id|credential|password|pwd)=", re.I)
PAS_UN_LIEN = re.compile(r"(^|\.)(facebook\.com|fb\.me|fb\.com|m\.me|instagram\.com|linktr\.ee|forms\.gle|youtube\.com)$", re.I)

PREVENTE = re.compile(r"pr[ée][- ]?vente|presale|pre[- ]sale|early ?bird|voorverkoop|\bvvk\b|vorverkauf", re.I)
SUR_PLACE = re.compile(r"sur place|[àa] la caisse|caisse du soir|at the door|\bdoor\b|aan de deur|\badd\b|kassa|abendkasse|jour m[êe]me", re.I)
# tarifs qui ne parlent pas au grand public : on ne les prend pas pour « le moins cher »
TARIF_SOCIAL = re.compile(r"article\s*27|art\.?\s*27|groupe|group|abonnement|subscription|membre|member|pmr|accompagnant|"
                          r"\bvip\b|premium|hospitality|forfait|parking|vestiaire|cloakroom|consigne|don\b|donation", re.I)
PRIX_MAX_PLAUSIBLE = 2000


def date_heure_locale(texte):
    """« 2026-12-31T18:00:00+00:00 » (heure universelle) → « 2026-12-31T19:00 », à l'heure de Belgique.
    Sans fuseau, l'heure est déjà locale. Sans heure ou illisible : None."""
    m = re.match(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", str(texte or "").strip())
    if not m:
        return None
    try:
        d = datetime.fromisoformat(str(texte).strip().replace("Z", "+00:00"))
    except ValueError:
        return m[0]
    if d.tzinfo:
        from zoneinfo import ZoneInfo
        d = d.astimezone(ZoneInfo("Europe/Brussels")).replace(tzinfo=None)
    return d.strftime("%Y-%m-%dT%H:%M")


def heure_inconnue(e):
    """Vrai si l'heure de début n'a pas été donnée par une source (10 h ou minuit par défaut)."""
    return (e.get("start") or "")[11:16] in HEURES_PAR_DEFAUT and not e.get("time_known")


def lien_web(url):
    """Un lien http(s) propre, passé en https, ou None. Jamais un autre schéma (tel:, sms:, une autre app)."""
    if not isinstance(url, str):
        return None
    url = url.strip()
    try:
        p = urlsplit(url)
    except ValueError:
        return None
    host = (p.hostname or "").lower()
    if p.scheme.lower() not in ("http", "https") or not p.netloc or len(url) > 500 or re.search(r"[\s\"'<>\\]", url) \
            or "@" in p.netloc or URL_SIGNEE.search(url):
        return None                                       # « https://vivyo.app@site-pirate.com » trompe l'œil
    if "." not in host or host == "localhost" or host.endswith((".local", ".internal")) or re.fullmatch(r"[\d.]+|\[?[0-9a-f:]+\]?", host):
        return None                                       # une adresse IP ou une machine interne n'est pas un site de billets
    return "https://" + url.split("://", 1)[1]


def lien_billets(url):
    """Le lien s'il mène à une billetterie ou à une réservation (sinon None)."""
    url = lien_web(url)
    if not url:
        return None
    p = urlsplit(url)
    host = p.netloc.lower().removeprefix("www.")
    if PAS_UN_LIEN.search(host):
        return None
    return url if BILLETTERIES.search(host) or CHEMIN_BILLETS.search(p.path or "") else None


def _nombre(x):
    try:
        v = float(str(x).replace(",", ".").replace("€", "").strip())
    except (TypeError, ValueError):
        return None
    return v if 0 <= v <= PRIX_MAX_PLAUSIBLE else None


def prix_des_offres(offers):
    """Prix lus dans les « offers » schema.org (Offer, AggregateOffer, liste…).
    Renvoie {price_from, price_max, price_presale, price_door, free, tickets} (champs absents si inconnus)."""
    offres = offers if isinstance(offers, list) else [offers]
    payants, prevente, sur_place, zero, tickets = [], [], [], False, None
    for o in offres:
        if not isinstance(o, dict):
            continue
        nom = " ".join(str(o.get(k) or "") for k in ("name", "category", "description"))
        if TARIF_SOCIAL.search(nom):
            continue
        bas = _nombre(o.get("lowPrice")) if o.get("lowPrice") is not None else _nombre(o.get("price"))
        haut = _nombre(o.get("highPrice"))
        if bas is None:
            continue
        if bas == 0 and not haut:
            zero = True
            continue
        payants += [p for p in (bas, haut) if p]
        if PREVENTE.search(nom):
            prevente.append(bas)
        elif SUR_PLACE.search(nom):
            sur_place.append(bas)
        tickets = tickets or lien_billets(o.get("url"))
    out = {}
    if payants:
        out["price_from"], out["price_max"] = min(payants), max(payants)
        if out["price_max"] > 4 * out["price_from"] and out["price_max"] - out["price_from"] > 40:
            out.pop("price_max")                          # « de 2 € à 153 € » : des forfaits ou des tables, pas une place → « Dès 2 € »
        if prevente and sur_place and min(prevente) <= min(sur_place):
            out["price_presale"], out["price_door"] = min(prevente), min(sur_place)
    elif zero:
        out["free"] = True
    if tickets:
        out["tickets"] = tickets
    return out


def prix_connu(e):
    return e.get("price_from") is not None or e.get("free") is True or bool(e.get("price_note"))


def appliquer_prix(e, got):
    """Ajoute un prix lu (données structurées, IA, autre fiche du même événement) sans jamais écraser un prix connu
    par un autre. Si le prix « à partir de » est le même, on complète : fourchette, prévente / sur place."""
    if not isinstance(got, dict):
        return False
    lo, hi = _nombre(got.get("price_from")), _nombre(got.get("price_max"))
    pre, door = _nombre(got.get("price_presale")), _nombre(got.get("price_door"))
    lo = lo if lo else None                               # 0 € n'est pas un prix : c'est « gratuit », et seulement si c'est écrit
    hi = hi if hi and lo and hi >= lo else None
    if hi and hi > 4 * lo and hi - lo > 40:
        hi = None                                         # « de 2 € à 153 € » : des forfaits ou des tables → « Dès 2 € »
    if not (pre and door and pre <= door):
        pre = door = None
    if lo and pre and door:
        lo, hi = min(lo, pre), max(hi or lo, door)
    if not prix_connu(e):
        if lo:
            e["price_from"], e["free"] = lo, False
        elif got.get("free") is True:
            e["free"], e["price_from"] = True, None
            return True
        else:
            return False
    elif e.get("price_from") is None or lo is None or abs(e["price_from"] - lo) > 0.001:
        return False                                      # deux sources ne disent pas la même chose : on garde la première
    if hi and not e.get("price_max"):
        e["price_max"] = hi
    if pre and door and not e.get("price_presale"):
        e["price_presale"], e["price_door"] = pre, door
    return True


def _hhmm(t):
    m = re.fullmatch(r"\s*(\d{1,2})[:hH.](\d{2})\s*", str(t or ""))
    return (int(m[1]), int(m[2])) if m and int(m[1]) < 24 and int(m[2]) < 60 else None


def appliquer_heure(e, heure, forcer=False):
    """L'heure de début donnée par une source (« 20:30 »), sur le jour déjà connu. Ne remplace qu'une heure par défaut ;
    la même heure confirme (time_known), une autre heure ne change rien (sauf forcer : la page de l'événement lui-même,
    plus récente que notre copie)."""
    h = _hhmm(heure)
    if not h:
        return False
    hhmm = f"{h[0]:02d}:{h[1]:02d}"
    if e["start"][11:16] == hhmm:
        e["time_known"] = True
        return True
    if not heure_inconnue(e) and not forcer:
        return False
    e["start"] = f"{e['start'][:10]}T{hhmm}:00"
    try:                                                  # la fin par défaut suit le début (jamais avant lui)
        if not e.get("end_known") and datetime.fromisoformat(e["end"]) <= datetime.fromisoformat(e["start"]):
            e["end"] = e["start"]
    except (TypeError, ValueError, KeyError):
        e["end"] = e["start"]
    e["time_known"] = True
    return True


def appliquer_fin(e, fin, forcer=False):
    """L'heure de fin donnée par une source : « 23:30 » (le jour même, ou le lendemain si avant le début) ou une date et
    heure complètes. Seulement pour un événement d'un jour (un « jusqu'au » de plusieurs jours garde sa date de fin)."""
    if (e.get("end_known") and not forcer) or not fin:
        return False
    try:
        debut = datetime.fromisoformat(e["start"])
        fin_avant = datetime.fromisoformat(e.get("end") or e["start"])
    except (TypeError, ValueError):
        return False
    if fin_avant - debut > timedelta(hours=36) and not forcer:
        return False
    h = _hhmm(fin)
    if h:
        f = debut.replace(hour=h[0], minute=h[1], second=0)
        f = f + timedelta(days=1) if f <= debut else f
        if f - debut > timedelta(hours=16):              # « 10:00 » pour une soirée qui commence à 20 h : douteux
            return False
    else:
        locale = date_heure_locale(fin)
        if not locale:
            return False                                  # une date sans heure ne dit pas quand ça finit
        f = datetime.fromisoformat(locale + ":00")
        if not debut < f <= debut + timedelta(days=120):
            return False
    e["end"], e["end_known"] = f.isoformat(timespec="seconds"), True
    return True


def nettoyer_adresse(a):
    if not isinstance(a, str):
        return None
    a = re.sub(r"\s+,", ",", re.sub(r"\s+", " ", a)).strip(" ,")        # « Grand Place 9 , 1435 » → « Grand Place 9, 1435 »
    a = re.sub(r",\s*(Belgium|Belgique|België|Belgien|BE)$", "", a, flags=re.I)
    return a if 6 <= len(a) <= 160 and re.search(r"\d", a) and re.search(r"[A-Za-zÀ-ÿ]{3}", a) else None


def adresse_schema(location):
    """« Rue X 12, 4000 Liège » depuis location.address (schema.org PostalAddress), ou None."""
    loc = location[0] if isinstance(location, list) and location else location
    if not isinstance(loc, dict):
        return None
    a = loc.get("address")
    if isinstance(a, str):
        return nettoyer_adresse(a)
    if not isinstance(a, dict):
        return None
    rue = str(a.get("streetAddress") or "").strip()
    ville = " ".join(str(a.get(k) or "").strip() for k in ("postalCode", "addressLocality")).strip()
    if not rue or not re.search(r"\d", rue) or rue.lower() == str(loc.get("name") or "").lower():
        return None                                       # « kafee zapoi » n'est pas une rue
    return nettoyer_adresse(f"{rue}, {ville}" if ville else rue)


def appliquer_adresse(e, adresse):
    a = nettoyer_adresse(adresse)
    if a and not e.get("address"):
        e["address"] = a
        return True
    return False


def appliquer_billets(e, url):
    t = lien_web(url)
    if not t or PAS_UN_LIEN.search(urlsplit(t).netloc.lower().removeprefix("www.")):
        return False
    if not e.get("tickets"):
        e["tickets"] = t
        return True
    return False


def _km(a, b):
    from math import asin, cos, radians, sin, sqrt
    la1, lo1, la2, lo2 = map(radians, (a[0], a[1], b[0], b[1]))
    h = sin((la2 - la1) / 2) ** 2 + cos(la1) * cos(la2) * sin((lo2 - lo1) / 2) ** 2
    return 12742 * asin(sqrt(h))


def appliquer_fiches_facebook(events, fiches=None):
    """Ce que dit la page publique de chaque événement Facebook (fiches_facebook.json, lu sur le Mac) :
    annulé → retiré ; heure de début et de fin ; lien des billets ; adresse ; position exacte.
    Renvoie (événements gardés, compteurs)."""
    if fiches is None:
        fiches = json.loads(FICHES_FB.read_text()) if FICHES_FB.exists() else {}
    n = {"fiches": 0, "annules": 0, "heures": 0, "fins": 0, "billets": 0, "adresses": 0, "positions": 0}
    out = []
    for e in events:
        f = fiches.get(e.get("id")) if re.fullmatch(r"fbx?-\d+", str(e.get("id") or "")) else None
        if not isinstance(f, dict) or not f.get("ok"):
            out.append(e)
            continue
        n["fiches"] += 1
        if str(f.get("start") or "")[:10] != e["start"][:10]:
            out.append(e)                                 # une autre date (événement répété) : on ne mélange pas
            continue
        if f.get("canceled") is True:
            n["annules"] += 1
            continue
        if appliquer_heure(e, str(f["start"])[11:16], forcer=True):   # la page de l'événement passe avant notre copie
            n["heures"] += 1
        try:                                              # une fin lointaine ne doit pas faire durer l'événement des semaines
            fin = datetime.fromisoformat(str(f.get("end")))
            longue = fin - datetime.fromisoformat(e["start"]) > timedelta(days=3) and fin > datetime.fromisoformat(e["end"])
        except (TypeError, ValueError, KeyError):
            longue = True
        if f.get("end") and not longue and appliquer_fin(e, f["end"], forcer=True):
            n["fins"] += 1
        if appliquer_billets(e, f.get("tickets")):
            n["billets"] += 1
            if "facebook.com" in (e.get("url") or ""):
                e["page_url"] = e.get("page_url") or e["url"]
                e["url"] = e["tickets"]                   # l'app 1.5 ouvre « Billetterie » sur la vraie billetterie
        if appliquer_adresse(e, f.get("address")):
            n["adresses"] += 1
        try:
            pos = [float(f["lat"]), float(f["lon"])]
            if (abs(pos[0] - e["lat"]) > 1e-4 or abs(pos[1] - e["lon"]) > 1e-4) and _km(pos, [e["lat"], e["lon"]]) < 15:
                e["lat"], e["lon"] = pos                  # l'épingle posée par l'organisateur, plutôt que notre recherche
                n["positions"] += 1
        except (KeyError, TypeError, ValueError):
            pass
        if not prix_connu(e) and isinstance(f.get("prix"), dict) and appliquer_prix(e, f["prix"]):
            n["prix"] = n.get("prix", 0) + 1              # écrit par l'organisateur dans sa description
        out.append(e)
    return out, n


def finir(e):
    """Dernière mise en ordre d'une fiche avant events.json : lien des billets déduit du lien principal, prix cohérents,
    pas de champ vide."""
    if not e.get("tickets"):
        t = lien_billets(e.get("url"))
        if t:
            e["tickets"] = t
    elif not lien_web(e["tickets"]):
        e.pop("tickets")
    if e.get("price_from") == 0 and e.get("free") is not True:
        e["price_from"] = None                            # 0 € sans « gratuit » écrit : on ne sait pas (l'app afficherait « Gratuit »)
    if e.get("free") is True:                          # gratuit : aucun montant à côté
        e["price_from"] = None
        for k in ("price_max", "price_presale", "price_door"):
            e.pop(k, None)
    lo, hi = e.get("price_from"), e.get("price_max")
    if hi is not None and (lo is None or hi < lo):
        e.pop("price_max")
    if not (e.get("price_presale") and e.get("price_door")) or e.get("price_from") is None:
        e.pop("price_presale", None)
        e.pop("price_door", None)
    for k in ("price_max", "price_presale", "price_door", "tickets", "address", "time_known", "end_known"):
        if e.get(k) in (None, False, ""):
            e.pop(k, None)
    return e


# ---------------------------------------------------------------- prix écrits dans une description (Facebook)
# Seulement des phrases claires de l'organisateur : « Entrée : 10 € », « PAF 5€ », « Prévente 8 € / Sur place 12 € »,
# « Entrée gratuite ». Une ligne qui parle de boissons, de vestiaire, de membres… n'est pas lue. Dans le doute : rien.
_MONTANT = r"(?:(\d{1,3}(?:[.,]\d{1,2})?)\s?(?:€|eur(?:o|os)?\b)|€\s?(\d{1,3}(?:[.,]\d{1,2})?))"
_MOTS_PRIX = re.compile(r"\b(entr[ée]es?|p\.?a\.?f\.?|prix|tarifs?|inkom|toegang|tickets?|billets?|admission|entry|entrance|kaarten?|ticketprijs)\b", re.I)
_PAS_LE_PRIX = re.compile(r"boisson|verre|drink|consommation|consumptie|bi[eè]re|bier|cocktail|vestiaire|garderobe|parking|caution|"
                          r"tombola|consigne|membre|member|lid\b|leden|article\s*27|groupe|bouteille|softs?\b|snack|repas|menu|"
                          r"r[ée]duction|korting|discount|remboursement|frais|kosten|max(imum)?\b|jusqu'?[àa]|tot\b", re.I)
_GRATUIT = re.compile(r"\b(entr[ée]e|acc[eè]s|inkom|toegang|admission|entry|entrance)\s*(:|-|est|is)?\s*(gratuite?|libre|gratis|vrij|free)\b|"
                      r"\b(gratis|vrije?)\s+(toegang|inkom)\b|\bfree\s+(entry|entrance|admission)\b", re.I)


def _montants(texte):
    return [float((a or b).replace(",", ".")) for a, b in re.findall(_MONTANT, texte)]


def prix_depuis_texte(texte):
    """Prix écrits en clair dans la description d'un événement. Renvoie {} (rien de sûr), {"free": True},
    {"price_from": x} (« Dès x € » : on ne sait pas s'il y a d'autres tarifs) ou {"price_presale": x, "price_door": y}."""
    if not isinstance(texte, str) or not texte.strip():
        return {}
    lignes = [l.strip() for l in re.split(r"[\n\r]+|(?<=[.!?])\s+(?=[A-ZÀ-Ý])", texte[:4000]) if l.strip()]
    montants, prevente, sur_place, gratuit, extrait = [], [], [], False, []
    for l in lignes:
        if _PAS_LE_PRIX.search(l):
            continue
        if _GRATUIT.search(l):
            gratuit = True
            extrait.append(l)
        # « 12 € en prévente » d'abord, puis « Prévente : 8 € » (sans passer une virgule : « prévente, 15 € sur place »)
        pv = re.search(_MONTANT + r"\s*(?:en\s+)?(?:pr[ée][- ]?vente|presale|voorverkoop|\bvvk\b)", l, re.I) \
            or re.search(r"(?:pr[ée][- ]?vente|presale|voorverkoop|\bvvk\b)[\s:=-]{0,6}" + _MONTANT, l, re.I)
        sp = re.search(_MONTANT + r"\s*(?:sur place|[àa] l'entr[ée]e|aan de deur|\badd\b|at the door|kassa)", l, re.I) \
            or re.search(r"(?:sur place|[àa] l'entr[ée]e|aan de deur|\badd\b|at the door|kassa)[\s:=-]{0,6}" + _MONTANT, l, re.I)
        if pv:
            prevente.append(float((pv[1] or pv[2]).replace(",", ".")))
        if sp:
            sur_place.append(float((sp[1] or sp[2]).replace(",", ".")))
        if _MOTS_PRIX.search(l) or pv or sp:
            m = [x for x in _montants(l) if 1 <= x <= 300]
            montants += m
            if m:
                extrait.append(l)
    cite = {"extrait": " / ".join(extrait)[:200]}         # la phrase lue, pour relire à l'œil
    if gratuit and not montants:
        return {"free": True, **cite}
    if gratuit or not montants:
        return {}                                         # « gratuit » et un montant dans le même texte : on ne tranche pas
    if len(set(prevente)) == 1 and len(set(sur_place)) == 1 and prevente[0] <= sur_place[0]:
        return {"price_presale": prevente[0], "price_door": sur_place[0], "price_from": prevente[0], **cite}
    if len(set(montants)) == 1 and re.search(r"\b(tarif|prix|price)\s+unique\b|\bunique\s*:|eenheidsprijs|einheitspreis", cite["extrait"], re.I):
        return {"price_from": montants[0], "price_max": montants[0], **cite}      # « Tarif unique : 22 € » → « 22 € »
    return {"price_from": min(montants), **cite}
