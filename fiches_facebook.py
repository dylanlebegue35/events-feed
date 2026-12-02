"""Fiches complètes pour les événements Facebook (« full data », 2/12/2026).

La page publique d'un événement Facebook, lue SANS compte, dit souvent : le lien des billets (bouton « Billets »),
l'heure de fin (« de 18:00 à 03:00 », « du 4 déc. 18:00 au 6 déc. 17:00 »), l'adresse et la position exactes,
et si l'événement est annulé. Ce script lit chaque page une fois, doucement (une page à la fois, une pause entre deux),
et garde ce qu'il trouve dans fiches_facebook.json. build_events.py l'applique à chaque passage (appliquer_fiches_facebook).

Il tourne sur le Mac : Facebook montre souvent une page de connexion aux serveurs (GitHub). Gratuit, sans compte,
lecture seule. Rien n'est deviné : un champ absent de la page reste vide.

    python3 fiches_facebook.py [--max 400] [--pause 1.5] [--relire-apres 10] [--workers 3] [--ratees]
"""
import html
import json
import random
import re
import subprocess
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import fiches                                            # prix_depuis_texte : les prix écrits dans la description
VERSION = 2                                              # v2 (2/12) : prix lus dans la description
FICHES = HERE / "fiches_facebook.json"
BRUXELLES = ZoneInfo("Europe/Brussels")
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
MOIS = {"janv": 1, "févr": 2, "fevr": 2, "mars": 3, "avr": 4, "mai": 5, "juin": 6, "juil": 7, "août": 8, "aout": 8,
        "sept": 9, "oct": 10, "nov": 11, "déc": 12, "dec": 12}
MOIS_LONGS = {"janvier": 1, "février": 2, "mars": 3, "avril": 4, "mai": 5, "juin": 6, "juillet": 7, "août": 8,
              "septembre": 9, "octobre": 10, "novembre": 11, "décembre": 12}


def _blocs_json(page):
    for bloc in re.findall(r'<script type="application/json"[^>]*>(.*?)</script>', page, re.S):
        try:
            yield json.loads(bloc)
        except ValueError:
            continue


def _dicts(d):
    pile = [d]
    while pile:
        x = pile.pop()
        if isinstance(x, dict):
            yield x
            pile.extend(x.values())
        elif isinstance(x, list):
            pile.extend(x)


def lien_billets(url):
    """Le lien du bouton « Billets », sans le détour de Facebook (l.facebook.com/l.php?u=…) ni les traceurs. http(s) seulement."""
    if not isinstance(url, str) or not url.strip():
        return None
    url = url.strip()
    p = urlsplit(url)
    if p.netloc.endswith("facebook.com") and p.path.startswith("/l.php"):
        url = (parse_qs(p.query).get("u") or [""])[0]
        p = urlsplit(url)
    if p.scheme not in ("http", "https") or not p.netloc or re.search(r"(^|\.)(facebook\.com|fb\.me|fb\.com)$", p.netloc, re.I):
        return None
    garde = "&".join(x for x in p.query.split("&") if x and not re.match(r"(fbclid|utm_[a-z]+)=", x))
    url = urlunsplit(("https", p.netloc, p.path or "/", garde, ""))     # https : l'app n'ouvre jamais un lien en clair
    return fiches.lien_web(url)                           # pas de lien signé (jeton…), pas de « site@ailleurs »


def _heure(h):
    m = re.fullmatch(r"(\d{1,2})[:h](\d{2})", h.strip())
    return (int(m[1]), int(m[2])) if m and int(m[1]) < 24 and int(m[2]) < 60 else None


def fin_depuis_phrase(phrase, debut):
    """L'heure de fin écrite par Facebook, en heure de Belgique, ou None si la page n'en donne pas.
    « Lundi 7 décembre 2026 de 16:00 à 17:30 CET » ; « … de 21:00 à 03:00 » (le lendemain) ;
    « du 4 déc. 18:00 au 6 déc. 17:00 CET » ; « du 30 déc. 2026 22:00 au 1 janv. 2027 06:00 »."""
    if not phrase or not debut:
        return None
    p = html.unescape(phrase).replace("\xa0", " ").replace(" ", " ")
    m = re.search(r"\bde (\d{1,2}[:h]\d{2}) à (\d{1,2}[:h]\d{2})\b", p)
    if m:
        h = _heure(m[2])
        if not h:
            return None
        fin = debut.replace(hour=h[0], minute=h[1], second=0)
        return fin + timedelta(days=1) if fin <= debut else fin
    m = re.search(r"\bau (\d{1,2}) ([a-zéû]+)\.?(?: (\d{4}))? (\d{1,2}[:h]\d{2})\b", p)
    if m:
        mois = MOIS.get(m[2][:4].rstrip(".")) or MOIS.get(m[2][:3]) or MOIS_LONGS.get(m[2])
        h = _heure(m[4])
        if not mois or not h:
            return None
        an = int(m[3]) if m[3] else debut.year + (1 if mois < debut.month else 0)
        try:
            fin = datetime(an, mois, int(m[1]), h[0], h[1])
        except ValueError:
            return None
        return fin if debut < fin <= debut + timedelta(days=120) else None
    return None


def _adresse(place):
    """Une vraie adresse (« Rue des Martyrs 16, 6700 Arlon ») ; un simple nom de lieu ou de ville ne compte pas."""
    if not isinstance(place, dict):
        return None
    for k in ("contextual_name", "name"):
        t = re.sub(r"\s+", " ", str(place.get(k) or "")).strip()
        t = re.sub(r",\s*(Belgium|Belgique|België|Belgien)$", "", t, flags=re.I)
        if 6 <= len(t) <= 160 and (re.search(r"\b\d{4}\b", t) or re.search(r"\b\d{1,4}[a-zA-Z]?\b", t) and "," in t):
            return t
    return None


def lire_page(page, num=None):
    """Ce que dit la page d'un événement. None si ce n'est pas la page d'un événement (connexion demandée, page fermée…)
    ou si elle parle d'un autre événement que num (un événement répété garde num comme parent)."""
    principal, autres, lieux = None, [], []
    for bloc in _blocs_json(page):
        for d in _dicts(bloc):
            if isinstance(d.get("event_place"), dict):
                lieux.append(d["event_place"])
            if "day_time_sentence" in d and principal is None:
                principal = d
            elif "event_buy_ticket_url" in d or "comet_neighboring_siblings" in d or "end_timestamp" in d:
                autres.append(d)
    if principal is None or not principal.get("start_timestamp"):
        return None
    if num and str(principal.get("id")) != str(num) and f'"{num}"' not in json.dumps(principal):
        return None                                       # la carte d'un autre événement, pas le nôtre
    eid = principal.get("id")
    meme = [d for d in autres if d.get("id") == eid]
    def champ(k):
        for d in [principal] + meme:
            if d.get(k) not in (None, "", {}):
                return d[k]
        return None
    debut = datetime.fromtimestamp(int(principal["start_timestamp"]), BRUXELLES).replace(tzinfo=None)
    fin = None
    for d in autres:                      # événement répété : chaque date a son heure de fin
        if d.get("id") == eid and d.get("end_timestamp") and d.get("start_timestamp") == principal["start_timestamp"]:
            fin = datetime.fromtimestamp(int(d["end_timestamp"]), BRUXELLES).replace(tzinfo=None)
    fin = fin if fin and debut < fin <= debut + timedelta(days=120) else fin_depuis_phrase(principal.get("day_time_sentence"), debut)
    lieu = champ("event_place") or {}
    # la position est parfois seulement sur une autre copie du même lieu, plus loin dans la page
    pos = next((l["location"] for l in [lieu] + lieux if isinstance(l.get("location"), dict) and l.get("id") == lieu.get("id")), None)
    desc = champ("event_description")
    desc = desc.get("text") if isinstance(desc, dict) else desc
    return {
        "start": debut.isoformat(timespec="seconds"),
        "end": fin.isoformat(timespec="seconds") if fin else None,
        "tickets": lien_billets(champ("event_buy_ticket_url")),
        "address": _adresse(lieu),
        "lat": round(float(pos["latitude"]), 6) if pos and pos.get("latitude") else None,
        "lon": round(float(pos["longitude"]), 6) if pos and pos.get("longitude") else None,
        "prix": fiches.prix_depuis_texte(desc) or None,
        "canceled": principal.get("is_canceled") is True,
    }


def fiches_lien_ok(url):
    return fiches.lien_web(url) is not None


def telecharger(num):
    r = subprocess.run(["curl", "-sL", "--proto", "=https", "--max-time", "25", "-A", UA,
                        "-H", "Accept-Language: fr-BE,fr;q=0.9", "-H", "Accept: text/html,application/xhtml+xml",
                        "-H", "Sec-Fetch-Mode: navigate", "-H", "Sec-Fetch-Site: none", "-H", "Sec-Fetch-Dest: document",
                        "--", f"https://www.facebook.com/events/{num}/"], capture_output=True)
    return r.stdout.decode("utf-8", errors="ignore") if r.returncode == 0 else ""


def main():
    arg = lambda nom, defaut: type(defaut)(sys.argv[sys.argv.index(nom) + 1]) if nom in sys.argv else defaut
    # 500 pages au plus par lancement, une fois par jour : le 3/12, après ~3 000 pages en une soirée, Facebook a répondu
    # « Error 400 » à ce Mac pendant quelques heures (la récolte des affiches en Chrome passe par la même connexion)
    maxi, pause, relire = arg("--max", 500), arg("--pause", 1.5), arg("--relire-apres", 10)
    fiches = json.loads(FICHES.read_text()) if FICHES.exists() else {}
    aujourdhui = date.today()
    ids = [e["id"] for e in json.loads((HERE / "events.json").read_text())["events"]
           if re.fullmatch(r"fbx?-\d{5,25}", e["id"]) and e["end"][:10] >= aujourdhui.isoformat()]
    def a_lire(i):
        f = fiches.get(i)
        if not f:
            return True
        age = (aujourdhui - date.fromisoformat(f["t"])).days
        if f.get("ok") and f.get("v", 1) < VERSION:
            return True                                   # lue par une version plus ancienne : relue une fois
        if not f.get("ok") and "--ratees" in sys.argv:
            return True                                   # relire tout de suite les pages ratées
        return age >= (2 if not f.get("ok") else relire)      # page illisible : on réessaie dans 2 jours
    todo = sorted((i for i in ids if a_lire(i)), key=lambda i: i in fiches)[:maxi]    # jamais lues d'abord
    print(f"{len(ids)} événements Facebook, {len(todo)} pages à lire", flush=True)
    rates_de_suite = lus = 0
    workers = max(1, min(3, arg("--workers", 1)))        # 3 pages à la fois au plus : on reste discret
    from concurrent.futures import ThreadPoolExecutor

    def une(i):
        time.sleep(pause + random.random())
        num = i.split("-", 1)[1]
        try:
            page = telecharger(num)
            return i, (lire_page(page, num) if page else None)
        except Exception:                                 # une valeur inattendue : cette page seulement est ratée
            return i, None

    with ThreadPoolExecutor(workers) as ex:
        for n, (i, info) in enumerate(ex.map(une, todo), 1):
            if info is None:
                rates_de_suite += 1
                if not (fiches.get(i) or {}).get("ok"):      # une relecture ratée garde la bonne fiche d'avant
                    fiches[i] = {"t": aujourdhui.isoformat(), "ok": False}
                if rates_de_suite >= 8:       # Facebook demande de se connecter : on s'arrête, on ne force jamais
                    print("8 pages illisibles de suite : arrêt (Facebook demande peut-être une connexion)", flush=True)
                    ex.shutdown(wait=False, cancel_futures=True)
                    break
            else:
                rates_de_suite = 0
                lus += 1
                fiches[i] = {"t": aujourdhui.isoformat(), "ok": True, "v": VERSION, **{k: v for k, v in info.items() if v not in (None, False)}}
            if n % 25 == 0:
                FICHES.write_text(json.dumps(fiches, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
                print(f"  {n}/{len(todo)} pages, {lus} lues", flush=True)
    # on ne garde que les événements encore à venir, et jamais un lien signé (GitHub refuserait l'envoi)
    gardes = set(ids)
    fiches = {k: v for k, v in fiches.items() if k in gardes}
    for f in fiches.values():
        if f.get("tickets") and not fiches_lien_ok(f["tickets"]):
            f.pop("tickets")
    FICHES.write_text(json.dumps(fiches, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
    ok = [f for f in fiches.values() if f.get("ok")]
    print(f"fini : {lus} pages lues ; en tout {len(ok)} fiches : {sum(1 for f in ok if f.get('tickets'))} liens de billets, "
          f"{sum(1 for f in ok if f.get('end'))} heures de fin, {sum(1 for f in ok if f.get('address'))} adresses, "
          f"{sum(1 for f in ok if f.get('canceled'))} annulés")


if __name__ == "__main__":
    main()
