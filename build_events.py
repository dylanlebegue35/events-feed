#!/usr/bin/env python3
"""Robot qui rassemble les événements de plusieurs sources dans events.json.

Sources :
  1. Spa-Francorchamps : lecture du calendrier officiel (connecteur sur mesure)
  2. Pages web de sources.json : une IA lit chaque page et en extrait les événements
     (sauf les salles « regular » dont la page est bien rangée : AB, Trix, Botanique, lues directement, sans IA)
     (et les agendas WordPress « The Events Calendar » de sources.json, lus directement, sans IA)
  3. manual_events.json : événements vérifiés à la main
  4. Propositions envoyées depuis l'app et acceptées par Dylan (boîte Cloudflare, variable INBOX_TOKEN)

Variables d'environnement : ANTHROPIC_API_KEY (pour l'étape 2, sinon ignorée).
Usage : python3 build_events.py
"""
import base64, hashlib, html, json, os, re, subprocess, sys, tempfile, time, unicodedata
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path
from urllib.parse import quote, urljoin

from page_text import fetch, fetch_all, to_text

HERE = Path(__file__).resolve().parent
OUT = HERE / "events.json"
GEOCACHE = HERE / "geocache.json"
MODEL = os.environ.get("EXTRACTION_MODEL", "claude-haiku-5-5")     # 8/11/2026 : dix fois moins cher que Haiku 4.5, réflexion activée par défaut
CATEGORIES = ["concert", "festival", "party", "theatre", "expo", "cinema", "culture", "sport", "motorsport",
              "outdoor", "food", "flea", "fair", "family", "wellness", "workshop", "talks", "geek"]
CATEGORY_HELP = ("concert=concerts · festival=festivals de musique ou d'arts · party=soirées, clubs, bals · "
                 "theatre=théâtre, humour, danse, cirque, opéra · expo=expositions, musées · cinema=films · "
                 "culture=patrimoine, visites, conférences culturelles · sport=sport, courses, matchs · "
                 "motorsport=sport auto/moto · outdoor=nature, balades, randonnées · food=gastronomie, marchés alimentaires · "
                 "flea=brocantes, vide-greniers · fair=foires, fêtes foraines, marchés de Noël · family=activités enfants/famille · "
                 "wellness=yoga, bien-être · workshop=ateliers, stages · talks=conférences, rencontres, salons · geek=jeux, gaming, BD")
TODAY = date.today()
REPORT = []   # une ligne par source : combien d'événements, ou quelle erreur


def clean(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


# ============================================================ géocodage (OpenStreetMap)
_geo = json.loads(GEOCACHE.read_text()) if GEOCACHE.exists() else {}


def geocode(venue, city, world=False):
    """world=True : pour les propositions venues d'ailleurs (Paris, Lille…) on ne force pas la Belgique."""
    key = f"{venue}|{city}".lower() + ("|world" if world else "")
    if key in _geo:
        return _geo[key]
    result = None
    queries = ([f"{venue}, {city}"] if venue else []) + [city] if world else \
        ([f"{venue}, {city}, Belgique"] if venue else []) + [f"{city}, Belgique"]
    for q in queries:
        time.sleep(1.1)  # Nominatim : 1 requête par seconde maximum
        extra = "&countrycodes=be,fr,nl,lu,de,gb" if world else ""
        r = subprocess.run(["curl", "-s", "--max-time", "20", "-A", "StudioAppsBot/1.0 (events-feed)",
                            f"https://nominatim.openstreetmap.org/search?format=json&limit=1{extra}&q={quote(q)}"],
                           capture_output=True)
        try:
            hit = json.loads(r.stdout)[0]
            result = [float(hit["lat"]), float(hit["lon"])]
            break
        except Exception:
            continue
    _geo[key] = result
    GEOCACHE.write_text(json.dumps(_geo, ensure_ascii=False, indent=1))
    return result


# ============================================================ 1. Spa-Francorchamps
SPA = "https://www.spa-francorchamps.be"
MONTHS = {m: i + 1 for i, m in enumerate(
    ["JANUARY", "FEBRUARY", "MARCH", "APRIL", "MAY", "JUNE", "JULY", "AUGUST", "SEPTEMBER", "OCTOBER",
     "NOVEMBER", "DECEMBER"])}
EVENT_HREF = re.compile(r'href="(/en/events/(race|event|trackday)/(\d+)_([^"]+))"')


def spa_calendar_days():
    cal = fetch(f"{SPA}/en/next-events")
    found = {}
    sections = re.split(r'<header id="([A-Z]+)(\d{4})"', cal)
    for i in range(1, len(sections), 3):
        month, year, body = MONTHS[sections[i]], int(sections[i + 1]), sections[i + 2]
        for td in re.findall(r"<td[^>]*>(.*?)</td>", body, re.S):
            num = re.search(r'evts-calendar__number">(\d+)<', td)
            if not num:
                continue
            day = date(year, month, int(num.group(1)))
            for path, kind, eid, _s in EVENT_HREF.findall(td):
                found.setdefault(eid, {"path": path, "kind": kind, "dates": []})["dates"].append(day)
    parts = re.split(r"<h1>(\d{2}/\d{2}/\d{4})</h1>", cal)
    for i in range(1, len(parts), 2):
        day = datetime.strptime(parts[i], "%d/%m/%Y").date()
        for path, kind, eid, _s in EVENT_HREF.findall(parts[i + 1].split("</div></div></div>")[0]):
            e = found.setdefault(eid, {"path": path, "kind": kind, "dates": []})
            if day not in e["dates"]:
                e["dates"].append(day)
    return found


def spa_home_races():
    home = fetch(f"{SPA}/en")
    return {eid: {"path": p, "kind": k, "dates": []} for p, k, eid, _s in EVENT_HREF.findall(home) if k == "race"}


def spa():
    found = spa_calendar_days()
    for eid, e in spa_home_races().items():
        found.setdefault(eid, e)
    out = []
    for eid, e in found.items():
        if e["kind"] == "trackday" and eid != "795":
            continue
        try:
            page = fetch(SPA + e["path"])
        except Exception as ex:
            print("  ! page illisible", e["path"], ex, file=sys.stderr)
            continue
        h1 = re.search(r"<h1[^>]*>(.*?)</h1>", page, re.S)
        title = clean(h1.group(1)) if h1 else e["path"].split("_")[-1].replace("-", " ").title()
        runs = []
        for d in sorted(set(e["dates"])):
            if runs and (d - runs[-1][1]).days <= 1:
                runs[-1][1] = d
            else:
                runs.append([d, d])
        if not runs:
            text = clean(re.sub(r"<script.*?</script>|<style.*?</style>", "", page, flags=re.S))
            m = re.search(r"(\d{1,2})\s*(?:-|–|to)\s*(\d{1,2})\s+([A-Za-z]+)\s+(20\d\d)", text)
            if m and m.group(3).upper() in MONTHS:
                mo, y = MONTHS[m.group(3).upper()], int(m.group(4))
                runs = [[date(y, mo, int(m.group(1))), date(y, mo, int(m.group(2)))]]
        img = next((u for u in re.findall(r'(/assets/[^"\' )]+\.(?:jpg|jpeg))', page)
                   if "icons" not in u and "calendar" not in u), None)
        tick = next(iter(re.findall(r'href="(https?://[^"]*(?:ticket|billet)[^"]*)"', page)), None) \
            or "https://eshop.spa-francorchamps.be/"
        paras = [clean(p) for p in re.findall(r"<p[^>]*>(.*?)</p>", page, re.S)]
        summary = next((p for p in paras if len(p) > 90 and "cookie" not in p.lower()), "")
        for start, end in runs:
            if end < TODAY or (start - TODAY).days > 400:
                continue
            out.append({
                "id": f"spa-{eid}-{start.isoformat()}", "title": title,
                "category": "sport" if "marathon" in title.lower() else "motorsport",
                "venue": "Circuit de Spa-Francorchamps", "city": "Stavelot", "lat": 50.4372, "lon": 5.9714,
                "start": start.isoformat() + "T10:00:00", "end": end.isoformat() + "T18:00:00",
                "image": SPA + img if img else None, "url": tick,
                "summary": summary[:400] or "Événement au Circuit de Spa-Francorchamps.",
                "source": "spa-francorchamps.be",
            })
    return out


# ============================================================ 2. Pages lues par l'IA
PROMPT = """Tu extrais les ÉVÉNEMENTS À VENIR (sorties, concerts, spectacles, sport, marchés, foires, expositions, fêtes…) d'une page web.
Date du jour : {today}. Source : {name} ({url}). Ville par défaut : {city}.

Règles strictes :
- N'invente rien. Si une info n'est pas sur la page, mets null.
- Garde uniquement les événements qui ont lieu à partir d'aujourd'hui.
- "start" et "end" au format AAAA-MM-JJ ou AAAA-MM-JJTHH:MM (heure locale). Si l'année manque, déduis-la du contexte (prochaine occurrence).
- "image" : uniquement une URL d'image qui illustre CET événement sur la page (pas un logo ni une icône), sinon null.
- "page_url" : le lien de la PAGE DE L'ÉVÉNEMENT sur le site de la source (pas un site de billetterie externe), tel qu'il apparaît sur la page, sinon null.
- "ticket_url" : le lien de la billetterie / réservation s'il y en a un, sinon null.
- "category" : une seule valeur parmi {cats}. Sens : {cat_help}.
- "audience" : une seule valeur parmi student (soirée/événement pensé pour étudiants ou cercles étudiants), young (surtout 18-30 ans : clubs, concerts rock/électro/rap, festivals, afterworks), adult, family (enfants/parents), senior, all (tout public). Si rien n'indique le public, "all".
- "tags" : jusqu'à 4 mots-clés courts en français parmi : soirée, afterwork, entre potes, en plein air, gratuit, étudiant, romantique, découverte, sportif, créatif, gourmand. Seulement s'ils sont justifiés par la page.
- "summary" : une phrase en français, 200 caractères maximum, tirée de la page.
- "price_from" : prix d'entrée minimum en euros (nombre) si indiqué, sinon null. "free" : true seulement si la page dit gratuit / entrée libre.
- "venue" : nom du lieu si indiqué, sinon null.

Réponds UNIQUEMENT avec un tableau JSON (aucun texte autour), de la forme :
[{{"title":"","start":"","end":null,"venue":null,"city":"","category":"","image":null,"page_url":null,"ticket_url":null,"audience":"all","tags":[],"summary":"","price_from":null,"free":null}}]
Si la page ne contient aucun événement à venir, réponds [].

PAGE :
{page}"""


LAST_STOP = None      # pourquoi l'IA s'est arrêtée à son dernier appel ("max_tokens" = réponse coupée)


def call_claude(prompt, images=None):
    """images : liste de (type_mime, octets) à joindre au message (affiches, captures d'écran)."""
    global LAST_STOP
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise RuntimeError("ANTHROPIC_API_KEY absente")
    content = [{"type": "image", "source": {"type": "base64", "media_type": mt,
                                             "data": base64.b64encode(data).decode()}}
               for mt, data in (images or [])] + [{"type": "text", "text": prompt}]
    body = {"model": MODEL, "max_tokens": 16000, "messages": [{"role": "user", "content": content}]}
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(body, f)
        path = f.name
    r = subprocess.run(["curl", "-s", "--max-time", "240", "https://api.anthropic.com/v1/messages",
                        "-H", f"x-api-key: {key}", "-H", "anthropic-version: 2023-06-01",
                        "-H", "content-type: application/json", "-d", f"@{path}"], capture_output=True)
    os.unlink(path)
    data = json.loads(r.stdout)
    if "content" not in data:
        raise RuntimeError(f"réponse API inattendue : {str(data)[:200]}")
    LAST_STOP = data.get("stop_reason")
    if LAST_STOP == "refusal":            # le modèle décline : on garde la dernière lecture plutôt qu'une réponse vide
        raise RuntimeError("le modèle a refusé de lire cette page")
    return "".join(b.get("text", "") for b in data["content"])


def parse_json_array(text):
    """Lit un tableau JSON, même si la réponse de l'IA est coupée : on garde chaque objet complet."""
    start = text.find("[")
    if start < 0:
        return []
    try:
        return json.loads(text[start:text.rindex("]") + 1])
    except Exception:
        pass
    out, dec, i = [], json.JSONDecoder(), start + 1
    while True:
        m = re.compile(r"\s*,?\s*").match(text, i)
        i = m.end()
        if i >= len(text) or text[i] != "{":
            break
        try:
            obj, i = dec.raw_decode(text, i)
        except Exception:
            break
        out.append(obj)
    return out


PAGE_CACHE_FILE = HERE / "pages_cache.json"


def split_page(text, size, overlap=500):
    """Page trop longue : des morceaux coupés entre deux lignes, qui se chevauchent pour qu'aucun événement ne soit coupé en deux."""
    parts, cur, n = [], [], 0
    for line in text.splitlines():
        if cur and n + len(line) > size:
            parts.append("\n".join(cur))
            tail, t = [], 0
            for old in reversed(cur):
                if t + len(old) > overlap:
                    break
                tail.insert(0, old)
                t += len(old) + 1
            cur, n = tail, t
        cur.append(line)
        n += len(line) + 1
    if cur:
        parts.append("\n".join(cur))
    return parts


def read_page(s, text):
    """Fait lire la page par l'IA, en plusieurs morceaux si "chunk_chars" le demande : sa réponse a une longueur limitée,
    la fin d'une longue liste serait perdue. Si un morceau échoue, l'erreur remonte et la dernière lecture complète reste valable."""
    parts = split_page(text, s["chunk_chars"]) if s.get("chunk_chars") else [text]
    raw, answers, seen, cut = [], [], set(), 0
    for part in parts:
        answer = call_claude(PROMPT.format(
            today=TODAY.isoformat(), name=s["name"], url=s["url"], city=s.get("city", ""),
            cats=", ".join(CATEGORIES), cat_help=CATEGORY_HELP, page=part))
        cut += LAST_STOP == "max_tokens"
        answers.append(answer)
        for r in parse_json_array(answer):
            k = (re.sub(r"\W+", "", str(r.get("title") or "").lower()), str(r.get("start"))[:10])
            if k not in seen:
                seen.add(k)
                raw.append(r)
    return raw, "\n".join(answers), {"morceaux": len(parts), "reponses_coupees": cut}


def forum_blocks(text):
    """Le Forum : chaque spectacle de la page = titre, date, puis le lien « Réservation », qui contient la date et l'heure exactes."""
    lines, out, prev = text.splitlines(), [], 0
    for i, line in enumerate(lines):
        m = re.search(r"\[Réservation\]\((https://www\.leforum\.be/spectacle_(\d{4})(\d\d)(\d\d)(\d\d)(\d\d)\.html)\)", line)
        if not m or i < 2:
            continue
        img = next((re.search(r"\((https?://[^)]+)\)", x) for x in lines[prev:i] if "SlideFront" in x), None)
        out.append({"title": lines[i - 2].strip(), "start": "{}-{}-{}T{}:{}".format(*m.groups()[1:]),
                    "page_url": m.group(1), "image": img.group(1).replace(" ", "%20") if img else None})
        prev = i
    return out


def align_forum(raw, text):
    """Sur une longue liste, l'IA peut décaler titres et dates d'un cran : date, heure, lien et image viennent de la page ;
    l'IA n'apporte que le reste (catégorie, résumé, public), retrouvé par le titre. Un spectacle retiré de la page disparaît aussitôt."""
    def words(t):
        t = unicodedata.normalize("NFKD", str(t or "")).encode("ascii", "ignore").decode().lower()
        return re.findall(r"[a-z0-9]+", t)
    known = [(words(r.get("title")), r) for r in raw]
    exact = {"".join(w): r for w, r in reversed(known)}
    out, seen = [], set()
    for b in forum_blocks(text):
        w = words(b["title"])
        ai = exact.get("".join(w))
        if ai is None:                    # titre reformulé par l'IA : le plus proche, s'il partage l'essentiel des mots
            score, best = max(((len(set(w) & set(k)) / max(1, min(len(set(w)), len(set(k)))), r) for k, r in known),
                              key=lambda x: x[0], default=(0, None))
            ai = best if score >= 0.6 and len(set(w)) >= 2 else None
        title = (ai or b)["title"]
        k = ("".join(words(title)), b["start"][:10])
        if k in seen:                     # deux séances le même jour : une seule fiche
            continue
        seen.add(k)
        out.append({**(ai or {}), **b, "title": title, "end": None, "ticket_url": None})
    return out


# ------------------------------------------------------------ salles à page régulière : lues sans IA
# AB, Trix, Botanique ("regular" dans sources.json) : titre, date, salle, lien et genre sont écrits proprement sur la page ;
# heure, prix, résumé et photo sur la page de chaque événement. L'IA n'a rien à ajouter : elle coûterait et pourrait décaler des titres.
FR_MONTHS = {"jan": 1, "fev": 2, "mar": 3, "avr": 4, "mai": 5, "juin": 6, "juil": 7, "jul": 7, "aou": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12}
CANCELLED = re.compile(r"\b(annulée?|reportée?|geannuleerd|afgelast|uitgesteld|cancelled|canceled|postponed)\b", re.I)
AB_KINDS = {"Concert": "concert", "Party": "party", "Festival": "festival", "Projection": "cinema", "Atelier": "workshop",
            "Talk": "talks", "Interview": "talks", "Présentation": "talks", "Présentation de livre": "talks"}
BOTANIQUE_KINDS = {"Concert": "concert", "Exposition": "expo"}
BOTANIQUE_GONE = re.compile(r"\|\s*(annul|report)", re.I)      # « Girl Group | reporté »
TRIX_CARD = r'<a class="date-list-item[^"]*" href="([^"]+)">(.*?)</a>'


def _fr_date(day, month, year):
    """« 6 », « déc », « 2026 » ou « 26 » → 2026-12-06. Un mois inconnu lève une erreur : mieux vaut la dernière lecture qu'une fausse date."""
    m = unicodedata.normalize("NFKD", month).encode("ascii", "ignore").decode().lower().rstrip(".")
    return date(2000 + int(year) % 100, FR_MONTHS.get(m) or FR_MONTHS[m[:3]], int(day)).isoformat()


def _grab(pattern, text):
    m = re.search(pattern, text, re.S)
    return clean(m.group(1)) if m else ""


def ab_blocks(s, old):
    """AB : l'agenda tient sur plusieurs pages, chaque fiche dit « ven 6 nov '26 → AB Club », titre, phrase, genre et statut.
    On le lit dans l'ordre « Vient d'arriver » : en ordre chronologique, les concerts du même jour changent de page à chaque ouverture."""
    out = []
    for page in fetch_all(s["url"]):
        cards = re.findall(r'<a href="(/fr/agenda/[^"]+)" class="content-card[^"]*"[^>]*>(.*?)</a>', page, re.S)
        if not cards:
            raise RuntimeError("une page de l'agenda n'a aucune fiche")
        for href, body in cards:
            when = re.search(r"content-card__media__label[^>]*>\s*\w+\.? (\d{1,2}) (\S+) '(\d\d)\s*(.*?)</div>", body, re.S)
            if not when:
                raise RuntimeError(f"date illisible : {href}")
            title = re.sub(r"\+\s*\+", "+", _grab(r'content-card__title">(.*?)</strong>', body))
            at = re.search(r" @ (.+)$", title)        # « Gelukkig Zijn Sessie @ Nekkersdal » : la salle n'est que dans le titre
            status = _grab(r"content-card__info__ticketlink[^>]*>(.*?)</span>", body)
            img = re.search(r'<img[^>]+src="([^"]+)"', body)
            out.append({"title": title, "start": _fr_date(*when.groups()[:3]), "end": None,
                        "venue": clean(when.group(4)) or (at.group(1) if at else None),
                        "page_url": urljoin(s["url"], href), "image": img.group(1) if img else None,
                        "summary": _grab(r"content-card__info__summary[^>]*>(.*?)</p>", body),
                        "category": AB_KINDS.get(_grab(r"content-card__info_event-category[^>]*>(.*?)</span>", body), s.get("category_hint")),
                        "free": status.startswith("Gratuit") or None, "gone": bool(CANCELLED.search(status))})
    return out


def trix_blocks(s, old):
    """Trix : le programme tient sur plusieurs pages, chaque fiche porte sa date (<time datetime=…>) ; le filtre du site dit festival ou atelier."""
    kinds = {}
    for kind in ("festival", "workshop"):
        for page in fetch_all(f"{s['url']}?type%5B%5D={kind}"):
            kinds.update((href, kind) for href, _ in re.findall(TRIX_CARD, page, re.S))
    out = []
    for page in fetch_all(s["url"]):
        cards = re.findall(TRIX_CARD, page, re.S)
        if not cards:
            raise RuntimeError("une page du programme n'a aucune fiche")
        for href, body in cards:
            times = re.findall(r'<time\b[^>]*\bdatetime="([^"]+)"', body)
            status = _grab(r"event-card__status[^>]*>(.*?)</span>", body)
            img = re.search(r'<img[^>]+src="([^"]+)"', body)
            out.append({"title": _grab(r'date-list-item__title">(.*?)</h3>', body), "start": times[0][:10],
                        "end": times[1][:19] if len(times) > 1 else None, "venue": None,
                        "page_url": urljoin(s["url"], href), "image": img.group(1) if img else None,
                        "category": kinds.get(href, s.get("category_hint")),
                        "free": status == "Gratis" or None, "gone": bool(CANCELLED.search(status))})
    return out


def botanique_blocks(s, old):
    """Botanique : son robots.txt interdit aux robots les pages du bouton « Load More » (?page=). On ne lit que ses pages d'aperçu, autorisées :
    les prochains concerts (calendrier) et les dernières annonces. Ce qui n'y figure plus reste en mémoire jusqu'à sa date, sauf s'il devait
    figurer au calendrier et n'y est pas : il a été retiré. Sans ces pages interdites, un concert annoncé depuis longtemps n'apparaît qu'en
    entrant dans le calendrier, une dizaine de jours avant."""
    found, horizon = {}, ""
    for url in [s["url"]] + s.get("also", []):
        for card in re.split(r"(?=<div data-history-node-id=)", fetch(url))[1:]:
            about = re.search(r'about="(/fr/(?:concert|exposition)/[^"]+)"', card)
            days = re.findall(r'node-date__day">(\d+)<.*?node-date__month">([^<]+)<.*?node-date__year">(\d+)<', card, re.S)
            if not about or not days:
                continue
            link = urljoin(s["url"], about.group(1))
            start = _fr_date(*days[0])
            if url == s["url"]:
                horizon = max(horizon, start)
            title = _grab(r"<h[23][^>]*>(.*?)</h[23]>", card)
            img = re.search(r'<img[^>]+src="([^"]+)"', card)
            found.setdefault(link, {
                "title": title, "start": start, "end": _fr_date(*days[1]) if len(days) > 1 else None,
                "venue": _grab(r'location-list">\s*<li>(.*?)</li>', card) or None, "page_url": link,
                "image": urljoin(s["url"], img.group(1)) if img else None,
                "category": BOTANIQUE_KINDS.get(_grab(r'node-type-event__type">\s*<span>(.*?)</span>', card), s.get("category_hint")),
                "gone": bool(BOTANIQUE_GONE.search(title) or CANCELLED.search(_grab(r'node-type-event__status[^>]*>(.*?)</div>', card)))})
    if not horizon:
        raise RuntimeError("le calendrier n'a aucune fiche")
    kept = [{**r, "remembered": True, "gone": False} for r in old if r.get("page_url") not in found and r["start"][:10] >= horizon]
    return list(found.values()) + kept


def _ld_details(page, price_pattern):
    """Page d'un événement de l'AB ou de Trix : données structurées (heure, résumé, photo), et le prix normal, écrit dans un tableau."""
    ld = next(iter(_jsonld_events(page)), {})
    hour = re.search(r'"startDate":\s*"[^"]*?T(\d\d:\d\d)', page)   # « 2026-11-06CET19:00:00+0100 », lu même si le reste du bloc est mal formé
    price = re.search(price_pattern, page, re.S)
    place = re.search(r'"location":\s*\{[^}]*"name":\s*"([^"]+)"', page)
    return {"time": hour.group(1) if hour else None, "summary": ld.get("description"), "image": ld.get("image"),
            "price": float(price.group(1).replace(",", ".")) if price else None, "place": html.unescape(place.group(1)) if place else None}


def ab_details(page):
    return _ld_details(page, r"<dt>Tickets</dtd?>\s*<dd>€\s*([\d.,]+)")


def trix_details(page):
    """Le prix normal est la première ligne du tableau (« Ticket », « Inschrijving », « Combiticket »…), ou « Gratis »."""
    facts = _ld_details(page, r'event-properties__prices">(?:(?!</table>).)*?€\s*([\d.,]+)')
    if re.search(r'event-properties__prices">\s*<tr>\s*<th>[^<]*</th>\s*<td>\s*Gratis', page):
        facts["price"] = 0
    return facts


def botanique_details(page):
    """Page d'un événement du Botanique : pas de données structurées, mais toujours les mêmes blocs."""
    hour = re.search(r'node-type-event__doors">.*?<span>(\d\d:\d\d)</span>', page, re.S)
    price = re.search(r'pricing-details__costs">\s*Ticket\s*<span.*?pricing-details__amount">([\d.,]+)', page, re.S)
    day = re.search(r'node-type-event__when">\s*<h4>[^<]*</h4>\s*<span>\S+ (\d{1,2}) (\S+), (\d{4})</span>', page)
    photos = re.search(r'node-type-event__main_image">\s*<img[^>]*srcset="([^"]+)"', page)
    sizes = [p.split() for p in photos.group(1).split(", ")] if photos else []
    image = next((p[0] for p in sizes if p[-1] == "1300w"), sizes[-1][0] if sizes else None)
    return {"time": hour.group(1) if hour else None, "price": float(price.group(1).replace(",", ".")) if price else None,
            "summary": _grab(r'node-type-event__intro">(.*?)</div>', page) or None,
            "image": urljoin("https://botanique.be/", html.unescape(image)) if image else None,
            "day": _fr_date(*day.groups()) if day else None,
            "gone": bool(BOTANIQUE_GONE.search(_grab(r"<h1[^>]*>(.*?)</h1>", page)))}


REGULAR = {"ab": (ab_blocks, ab_details), "trix": (trix_blocks, trix_details), "botanique": (botanique_blocks, botanique_details)}


def read_regular(s, cache):
    """Lit une salle à page régulière. Page illisible ou liste soudain deux fois plus courte : une erreur remonte et la dernière lecture reste valable.
    La page de chaque événement est gardée 14 jours et lue au plus "detail_pages_per_run" par passage, les plus proches d'abord."""
    blocks_of, details_of = REGULAR[s["regular"]]
    today = TODAY.isoformat()
    old = [r for r in (cache.get(s["url"]) or {}).get("raw") or [] if (r.get("end") or r.get("start") or "")[:10] >= today]
    uniq = {(b["page_url"], b["start"][:10]): b for b in reversed(blocks_of(s, old))}      # même lien, deux dates : deux soirées
    blocks = sorted(uniq.values(), key=lambda b: b["start"])
    alive = [b for b in blocks if not b["gone"] and (b.get("end") or b["start"])[:10] >= today]
    if len(alive) < len(old) / 2:
        raise RuntimeError(f"seulement {len(alive)} fiches sur la page, contre {len(old)} au passage précédent")
    raw, read, no_time = [], 0, 0
    for b in alive:
        link = b["page_url"]
        info = _pages_info.get(link) or {}
        facts = info.get("facts")
        if (facts is None or (TODAY - date.fromisoformat(info["t"])).days > 14) and read < s.get("detail_pages_per_run", 20):
            read += 1
            try:
                facts = details_of(fetch(link, timeout=15))
                _pages_info[link] = {"t": today, "ld": [], "og": None, "ai": {}, "facts": facts}
            except Exception as ex:
                print(f"  ! page de {b['title']} : {ex}", file=sys.stderr)
        facts = facts or {}
        if b.get("remembered") and facts.get("gone"):
            continue
        day = (facts.get("day") if b.get("remembered") else None) or b["start"][:10]
        no_time += not facts.get("time")
        price = facts.get("price")
        free = True if b.get("free") or price == 0 else None
        raw.append({"title": b["title"], "start": f"{day}T{facts.get('time') or ('10:00' if b.get('category') == 'expo' else '20:00')}",
                    "end": b.get("end"), "venue": b.get("venue") or facts.get("place"), "page_url": link, "ticket_url": None,
                    "image": facts.get("image") or b.get("image"), "summary": facts.get("summary") or b.get("summary") or "",
                    "category": b.get("category"), "price_from": price or None, "free": free, "tags": ["gratuit"] if free else []})
    cache[s["url"]] = {"day": today[:7], "raw": raw}
    return raw, {"lecture": "page, sans IA", "fiches_sur_la_page": len(raw), "annulees_ou_reportees": sum(b["gone"] for b in blocks),
                 "gardees_en_memoire": sum(1 for b in alive if b.get("remembered")), "pages_evenement_lues": read, "sans_heure_pour_l_instant": no_time}


def pages():
    cfg = json.loads((HERE / "sources.json").read_text())["pages"]
    cache = json.loads(PAGE_CACHE_FILE.read_text()) if PAGE_CACHE_FILE.exists() else {}
    out = []
    for s in cfg:
        if not s.get("enabled", True):
            continue
        try:
            if s.get("regular"):                  # page régulière : tout vient de la page, sans IA
                raw, read_info = read_regular(s, cache)
                answer, text = "", ""
            else:
                text = to_text(fetch(s["url"]), s["url"])
                basis, lines, read_info = text, None, {}
                if s.get("ignore_lines"):             # bandeau tiré au hasard à chaque ouverture : ce n'est pas un changement de la page
                    kept = [l for l in text.splitlines() if not re.match(s["ignore_lines"], l.strip())]
                    text = "\n".join(kept)
                    lines = sorted({l.strip() for l in kept if l.strip()})
                    basis = "\n".join(lines)
                digest = hashlib.sha256((PROMPT + basis + MODEL + s.get("category_hint", "")).encode()).hexdigest()
                hit = cache.get(s["url"])
                month = TODAY.isoformat()[:7]
                unchanged = hit and hit.get("day") == month and (
                    hit.get("hash") == digest
                    or (lines and hit.get("lines") and set(lines) <= set(hit["lines"])))   # seules des lignes ont disparu (spectacle passé) : rien à relire
                if unchanged:
                    raw, answer = hit["raw"], ""      # page inchangée ce mois-ci : pas d'appel à l'IA
                    if s.get("align") == "forum":
                        raw = hit["raw"] = align_forum(raw, text)
                else:
                    raw, answer, read_info = read_page(s, text)
                    if s.get("align") == "forum":
                        raw = align_forum(raw, text)
                    cache[s["url"]] = {"hash": digest, "day": month, "raw": raw}
                    if lines:
                        cache[s["url"]]["lines"] = lines
        except Exception as ex:
            print(f"  ! {s['name']} : {ex}", file=sys.stderr)
            old = cache.get(s["url"])
            if not (old and old.get("raw")):
                REPORT.append({"source": s["name"], "ok": False, "erreur": str(ex)[:300]})
                continue
            # L'IA ou le site est indisponible : on garde la dernière lecture réussie plutôt que de vider l'app.
            raw, answer, text = old["raw"], "", ""
            REPORT.append({"source": s["name"], "ok": False, "erreur": "lecture indisponible, dernière lecture réutilisée : " + str(ex)[:200]})
        n, skipped = 0, 0
        for r in raw:
            try:
                title, start = (r.get("title") or "").strip(), r.get("start")
                if not title or not start:
                    skipped += 1
                    continue
                sd = datetime.fromisoformat(start if "T" in start else start + "T10:00:00")
                ed = datetime.fromisoformat(r["end"] if r.get("end") and "T" in r["end"]
                                            else (r["end"] + "T20:00:00" if r.get("end") else sd.isoformat()))
                if ed.date() < TODAY:
                    skipped += 1
                    continue
                if s.get("ignore_titles") and re.search(s["ignore_titles"], title):
                    skipped += 1              # publication du site, pas un événement (« Agenda 2026 »)
                    continue
                venue = r.get("venue") or s.get("venue")
                if s.get("venue_halls") and re.match(s["venue_halls"], venue or ""):
                    venue = s["venue"]        # une salle du lieu (« Rotonde », « AB Club ») n'est pas une adresse
                city = r.get("city") or s.get("city") or ""
                pos = geocode(s.get("venue_addresses", {}).get(venue, venue), city)      # salle inconnue d'OpenStreetMap : son adresse
                center = geocode(None, city) if city else None
                if pos and center and _km(pos, center) > 15:
                    pos = center              # homonyme ailleurs : mieux vaut le centre de la ville qu'un lieu à 35 km
                if not pos:
                    skipped += 1
                    continue
                slug = re.sub(r"[^a-z0-9]+", "-", f"{s['name']}-{title}-{sd.date()}".lower())
                if s.get("regular") and len(slug) > 80:   # titre très long : deux dates du même spectacle doivent rester deux fiches
                    slug = f"{slug[:69]}-{sd.date()}"
                out.append({
                    "id": "web-" + slug[:80],
                    "title": title,
                    "category": r.get("category") if r.get("category") in CATEGORIES else s.get("category_hint", "culture"),
                    "venue": venue or city, "city": city, "lat": pos[0], "lon": pos[1],
                    "start": sd.isoformat(timespec="seconds"), "end": ed.isoformat(timespec="seconds"),
                    "image": r.get("image"), "page_url": r.get("page_url"),
                    "url": r.get("ticket_url") or r.get("page_url") or r.get("url") or s["url"],
                    "summary": (r.get("summary") or "")[:300],
                    "price_from": r.get("price_from"), "free": r.get("free"),
                    "audience": [r["audience"]] if r.get("audience") not in (None, "", "all") else [],
                    "tags": [t for t in (r.get("tags") or []) if isinstance(t, str)][:4],
                    "source": s["name"],
                })
                n += 1
            except Exception as ex:
                print(f"  ! événement ignoré ({r.get('title')}): {ex}", file=sys.stderr)
        print(f"  {s['name']}: {n} événements")
        PAGE_CACHE_FILE.write_text(json.dumps(cache, ensure_ascii=False))
        if REPORT and REPORT[-1].get("source") == s["name"] and not REPORT[-1].get("ok"):
            REPORT[-1].update({"gardes": n, "ecartes": skipped})       # repli : on complète la ligne déjà écrite
        else:
            REPORT.append({"source": s["name"], "ok": True, "page_caracteres": len(text), "ia_a_trouve": 0 if s.get("regular") else len(raw),
                           "gardes": n, "ecartes": skipped, **read_info,
                           "extrait_reponse_ia": answer[:200] if not raw else ""})
    return out


# ============================================================ 3. Événements manuels
def manual():
    out = []
    for e in json.loads((HERE / "manual_events.json").read_text())["events"]:
        e = dict(e)
        if e.get("recurrence") == "weekly:sunday":
            start = datetime.fromisoformat(e["start"])
            dur = datetime.fromisoformat(e["end"]) - start
            d = TODAY + timedelta(days=(6 - TODAY.weekday()) % 7)  # prochain dimanche
            for k in range(6):
                day = d + timedelta(weeks=k)
                s = datetime.combine(day, start.time())
                out.append({**e, "id": f"{e['id']}-{day}", "start": s.isoformat(timespec="seconds"),
                            "end": (s + dur).isoformat(timespec="seconds")})
        elif datetime.fromisoformat(e["end"]).date() >= TODAY:
            out.append(e)
    return out



# ============================================================ 4. Lieux d'activités (OpenStreetMap)
OVERPASS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter",
            "https://overpass.private.coffee/api/interpreter"]
CENTER = (50.6326, 5.5797)  # Liège
# (clé OSM, valeur) -> (type d'activité, libellé)
PLACE_KINDS = {
    ("leisure", "bowling_alley"): ("bowling", "Bowling"),
    ("leisure", "escape_game"): ("escape", "Escape game"),
    ("sport", "karting"): ("karting", "Karting"),
    ("sport", "laser_tag"): ("laser", "Laser game"),
    ("leisure", "trampoline_park"): ("trampoline", "Trampoline park"),
    ("sport", "climbing"): ("climbing", "Escalade"),
    ("sport", "billiards"): ("billiards", "Billard"),
    ("leisure", "amusement_arcade"): ("arcade", "Salle d'arcade"),
    ("leisure", "miniature_golf"): ("minigolf", "Mini-golf"),
    ("amenity", "nightclub"): ("club", "Club"),
    ("leisure", "water_park"): ("waterpark", "Parc aquatique"),
    ("tourism", "theme_park"): ("park", "Parc de loisirs"),
    ("tourism", "zoo"): ("zoo", "Parc animalier"),
}


def places(radius=50000):
    around = f"(around:{radius},{CENTER[0]},{CENTER[1]})"
    body = "".join(f'nwr{around}["{k}"="{v}"];' for (k, v) in PLACE_KINDS)
    query = f"[out:json][timeout:60];({body});out tags center;"
    data = None
    for url in OVERPASS:
        r = subprocess.run(["curl", "-s", "--max-time", "90", "-A", "StudioAppsBot/1.0 (events-feed)",
                            "-H", "Accept: application/json", url, "--data-urlencode", "data=" + query],
                           capture_output=True)
        try:
            data = json.loads(r.stdout)
            break
        except Exception:
            continue
    if data is None:
        raise RuntimeError("OpenStreetMap indisponible")
    out, seen = [], set()
    for el in data.get("elements", []):
        t = el.get("tags", {})
        name = t.get("name")
        lat = el.get("lat") or el.get("center", {}).get("lat")
        lon = el.get("lon") or el.get("center", {}).get("lon")
        if not name or lat is None or re.search(r"casino|poker|paris|loto", name, re.I):
            continue
        kind = next((PLACE_KINDS[(k, v)] for (k, v) in PLACE_KINDS if t.get(k) == v), None)
        if not kind or (name.lower(), kind[0]) in seen:
            continue
        # un rocher en pleine nature n'est pas une sortie « sans attendre » : seulement les salles d'escalade
        if kind[0] == "climbing" and not (t.get("leisure") in ("sports_centre", "fitness_centre")
                                          or t.get("indoor") == "yes" or "building" in t):
            continue
        seen.add((name.lower(), kind[0]))
        site = t.get("website") or t.get("contact:website")
        if kind[0] in ("zoo", "park") and not site:
            continue        # sans site : souvent une petite ferme ou une plaine de jeux, pas une sortie
        if site and not site.startswith("http"):
            site = "https://" + site
        out.append({
            "id": f"osm-{el['type']}-{el['id']}", "name": name, "kind": kind[0], "kind_label": kind[1],
            "city": t.get("addr:city") or "", "lat": lat, "lon": lon, "website": site,
            "hours": t.get("opening_hours"), "image": None,
        })
    return out



CHOSEN_PLACES = HERE / "lieux_choisis.json"
CITY_PLACES = HERE / "lieux_villes.json"      # généré par build_lieux_villes.py


def in_belgium(lat, lon):
    """Le point est-il en Belgique ? (Nominatim, une fois par lieu, gardé dans geocache.json)
    À 50 km de Liège, OpenStreetMap donne aussi Maastricht et Aix-la-Chapelle : Belgique d'abord."""
    key = f"pays|{lat:.3f},{lon:.3f}"
    if key not in _geo:
        time.sleep(1.1)  # Nominatim : 1 requête par seconde maximum
        r = subprocess.run(["curl", "-s", "--max-time", "20", "-A", "StudioAppsBot/1.0 (events-feed)",
                            f"https://nominatim.openstreetmap.org/reverse?format=json&zoom=3&lat={lat}&lon={lon}"],
                           capture_output=True)
        try:
            _geo[key] = json.loads(r.stdout)["address"]["country_code"]
        except Exception:
            return True             # dans le doute on garde, et on redemandera au prochain passage
    return _geo[key] == "be"

# ============================================================ Google Maps (Places API, clé GOOGLE_PLACES_KEY)
# Une fois par semaine : 1) les bars les mieux notés de chaque ville de google_places.json ;
# 2) une photo Google pour les lieux qui n'en ont pas, et on écarte ceux que Google dit fermés définitivement.
# Les photos passent par le Worker vivyo-inbox (la clé n'est jamais dans l'app), avec un plafond par jour.
# Google interdit de garder ses données : on ne garde que l'identifiant Google, le reste est relu chaque semaine.
GOOGLE_CONFIG = HERE / "google_places.json"
GOOGLE_STORE = HERE / "google_store.json"
GOOGLE_API = "https://places.googleapis.com/v1/places:searchText"


def _google_search(key, body, fields):
    r = subprocess.run(["curl", "-s", "--max-time", "30", "-X", "POST", GOOGLE_API, "-H", "Content-Type: application/json",
                        "-H", f"X-Goog-Api-Key: {key}", "-H", f"X-Goog-FieldMask: {fields}", "-d", json.dumps(body)],
                       capture_output=True)
    data = json.loads(r.stdout.decode("utf-8", errors="ignore") or "{}")
    if "error" in data:
        raise RuntimeError(data["error"].get("message", "erreur Google")[:200])
    return data


def _google_photo(place, proxy):
    """Première photo du lieu (adresse du Worker) et son auteur, à afficher avec « Google Maps ».
    Un auteur dont le nom contient un lien ou un numéro (pub, hameçonnage) : on prend la photo suivante."""
    for ph in (place.get("photos") or [])[:3]:
        name = str(ph.get("name") or "")
        if not re.fullmatch(r"places/[\w-]+/photos/[\w-]+", name):
            continue
        author = ", ".join(str(a.get("displayName", "")) for a in ph.get("authorAttributions", []) if a.get("displayName"))
        author = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", author)).strip()[:60]
        if re.search(r"https?:|www\.|@|\d[\d .\-/]{6,}\d|\b[a-z0-9-]{2,}\.(com|be|net|org|io|ly|me|fr|nl|eu|app|xyz|shop|link)\b", author, re.I):
            continue
        return f"{proxy}?ref={quote(name, safe='/')}", (f"{author} · Google Maps" if author else "Google Maps")
    return None, None


def _google_ok(url):
    """Photo Google servie par NOTRE Worker (et pas une adresse qui contient seulement « /photo?ref= »)."""
    try:
        proxy = json.loads(GOOGLE_CONFIG.read_text()).get("photo_proxy", "")
    except Exception:
        return False
    return bool(proxy) and isinstance(url, str) and url.startswith(proxy + "?ref=places/") and not re.search(r'[\s"<>]', url)


def _meme_nom(a, b):
    """Le résultat Google porte-t-il le nom du lieu ? (un mot propre au lieu en commun, sinon les noms identiques)"""
    ta, pb = distinctive_tokens(a), _plain(b)
    if ta:
        return any(_plain(t) in pb for t in ta)
    return _plain(a).strip() == pb.strip()


def google_places(lieux):
    key = os.environ.get("GOOGLE_PLACES_KEY")
    cfg = json.loads(GOOGLE_CONFIG.read_text()) if GOOGLE_CONFIG.exists() else {}
    store = json.loads(GOOGLE_STORE.read_text()) if GOOGLE_STORE.exists() else {"last_run": None, "bars": [], "photos": {}}
    last = store.get("last_run")
    due = not last or (datetime.now() - datetime.fromisoformat(last)) >= timedelta(days=cfg.get("min_days_between_runs", 7))
    if cfg.get("enabled") and key and due:
        proxy = cfg["photo_proxy"]
        # noté tout de suite : si Google tombe en panne au milieu, on ne recommence pas 4 fois par jour (la facture)
        store["last_run"] = datetime.now().isoformat(timespec="seconds")
        GOOGLE_STORE.write_text(json.dumps(store, ensure_ascii=False, indent=1), encoding="utf-8")
        try:
            # 1) les bars les mieux notés, ville par ville
            bars = []
            fields = ("places.id,places.displayName,places.formattedAddress,places.location,places.rating,places.userRatingCount,"
                      "places.businessStatus,places.primaryTypeDisplayName,places.websiteUri,places.photos,nextPageToken")
            for c in cfg["cities"]:
                dlat, dlon = c["radius_m"] / 111000, c["radius_m"] / (111000 * 0.64)
                found, seen = [], set()
                for kind in cfg.get("types", ["bar"]):
                    body = {"textQuery": f"{kind.replace('_', ' ')} {c['name']}", "includedType": kind, "languageCode": "fr",
                            "regionCode": "BE", "pageSize": 20,
                            "locationRestriction": {"rectangle": {"low": {"latitude": c["lat"] - dlat, "longitude": c["lon"] - dlon},
                                                                  "high": {"latitude": c["lat"] + dlat, "longitude": c["lon"] + dlon}}}}
                    for _ in range(3):                      # 3 pages de 20 au plus
                        data = _google_search(key, body, fields)
                        for g in data.get("places", []):
                            if g["id"] not in seen:
                                seen.add(g["id"])
                                found.append(g)
                        if not data.get("nextPageToken"):
                            break
                        body["pageToken"] = data["nextPageToken"]
                        time.sleep(2)
                m, prior = cfg.get("min_reviews", 100), 4.2
                good = [g for g in found if g.get("businessStatus") == "OPERATIONAL" and g.get("photos")
                        and g.get("userRatingCount", 0) >= m and g.get("rating", 0) >= cfg.get("min_rating", 4.3)]
                # note « juste » : un 4,9 sur 30 avis ne passe pas devant un 4,6 sur 2 000
                good.sort(key=lambda g: -(g["userRatingCount"] * g["rating"] + 2 * m * prior) / (g["userRatingCount"] + 2 * m))
                for g in good[:c["top"]]:
                    img, credit = _google_photo(g, proxy)
                    bars.append({"id": "g-" + g["id"], "google_id": g["id"], "name": g["displayName"]["text"], "kind": "bar",
                                 "kind_label": (g.get("primaryTypeDisplayName") or {}).get("text") or "Bar", "city": c["name"],
                                 "address": g.get("formattedAddress"), "lat": g["location"]["latitude"], "lon": g["location"]["longitude"],
                                 "website": g.get("websiteUri"), "hours": None, "image": img, "image_credit": credit, "pitch": None})
                REPORT.append({"source": f"Google : bars de {c['name']}", "ok": True, "trouves": len(found), "gardes": min(len(good), c["top"])})
            store["bars"] = bars
            # 2) une photo pour les lieux qui n'en ont pas (et les lieux fermés pour de bon). D'abord ceux jamais cherchés,
            #    les bars de Liège en tête ; puis on relit les plus anciens (une référence de photo Google peut expirer).
            #    Les photos déjà trouvées sont gardées d'une semaine à l'autre.
            fields = "places.id,places.displayName,places.location,places.businessStatus,places.photos"
            sans = [p for p in lieux if not p.get("image")]
            tous = {p["id"] for p in lieux}
            today = datetime.now().date()
            # mémoire : gardée pour tout lieu encore publié (ou vu il y a moins de 90 jours : OSM peut répondre à moitié)
            photos = {k: v for k, v in store.get("photos", {}).items() if isinstance(v, dict)
                      and (k in tous or str(v.get("seen", "")) >= (today - timedelta(days=90)).isoformat())}
            rang = {"bar": 0, "club": 1, "brunch": 2, "brewery": 3, "concert": 4, "karaoke": 5}
            jamais = sorted((p for p in sans if p["id"] not in photos),
                            key=lambda p: (p.get("city") != "Liège", rang.get(p.get("kind"), 9)))
            anciens = sorted((p for p in sans if p["id"] in photos), key=lambda p: str(photos[p["id"]].get("seen", "")))
            budget = cfg.get("max_photo_lookups", 120)
            relire = [p for p in anciens if str(photos[p["id"]].get("seen", "")) < (today - timedelta(days=21)).isoformat()][:30]
            lot = jamais[:budget - len(relire)] + relire          # une part réservée à la relecture des plus anciennes
            lot += [p for p in anciens if p not in lot][:budget - len(lot)]
            for n, p in enumerate(lot):
                if n and n % 20 == 0:                               # sauvegarde en route : rien n'est payé deux fois
                    store["photos"] = photos
                    GOOGLE_STORE.write_text(json.dumps(store, ensure_ascii=False, indent=1), encoding="utf-8")
                data = _google_search(key, {"textQuery": f"{p['name']}, {p.get('address') or p.get('city') or ''}", "languageCode": "fr",
                                            "regionCode": "BE", "pageSize": 1,
                                            "locationBias": {"circle": {"center": {"latitude": p["lat"], "longitude": p["lon"]}, "radius": 300}}},
                                      fields)
                g = (data.get("places") or [None])[0]
                loc = (g or {}).get("location") or {}
                if (not g or loc.get("latitude") is None or _km([p["lat"], p["lon"]], [loc["latitude"], loc["longitude"]]) > 0.15
                        or not _meme_nom(p["name"], ((g.get("displayName") or {}).get("text")) or "")):
                    # pas sûr que ce soit le même lieu (trop loin, autre nom) : on ne prend rien ; une photo déjà trouvée
                    # n'est pas effacée par une seule réponse ratée
                    old = photos.get(p["id"]) or {"image": None, "image_credit": None, "closed": False}
                    photos[p["id"]] = dict(old, seen=today.isoformat())
                    continue
                img, credit = _google_photo(g, proxy)
                photos[p["id"]] = {"image": img, "image_credit": credit, "closed": g.get("businessStatus") == "CLOSED_PERMANENTLY",
                                   "seen": today.isoformat()}
            store["photos"] = photos
            REPORT.append({"source": "Google : photos des lieux", "ok": True, "trouvees": sum(1 for x in photos.values() if x.get("image"))})
            GOOGLE_STORE.write_text(json.dumps(store, ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception as ex:
            REPORT.append({"source": "Google Maps", "ok": False, "erreur": str(ex).replace(key, "***")[:300]})
            if "photos" in locals():                       # garder ce qui a déjà été payé
                store["photos"] = photos
                GOOGLE_STORE.write_text(json.dumps(store, ensure_ascii=False, indent=1), encoding="utf-8")
    # appliquer la dernière lecture de Google (même entre deux passages)
    out = []
    try:
        refus_google = {r for r in _review().get("photo_google_refusee", []) if isinstance(r, str)}   # vues et refusées
    except Exception:
        refus_google = set()
    vieux = (datetime.now().date() - timedelta(days=45)).isoformat()   # référence de photo peut-être expirée
    stock = store.get("photos") if isinstance(store.get("photos"), dict) else {}
    for p in lieux:
        g = stock.get(p["id"])
        g = g if isinstance(g, dict) else {}
        if g.get("closed") is True:
            continue                                        # fermé définitivement selon Google
        if (not p.get("image") and _google_ok(g.get("image")) and p["id"] not in refus_google
                and str(g.get("seen", "")) >= vieux):
            p["image"], p["image_credit"] = g["image"], (g.get("image_credit") if isinstance(g.get("image_credit"), str) else "Google Maps")
        out.append(p)
    for b in [b for b in store.get("bars", []) if isinstance(b, dict) and _google_ok(b.get("image"))]:
        # un bar déjà choisi à la main garde sa fiche (et prend la photo s'il n'en a pas)
        twin = next((p for p in out if p["kind"] == "bar" and _km([p["lat"], p["lon"]], [b["lat"], b["lon"]]) < 0.08), None)
        if twin:
            if not twin.get("image"):
                twin["image"], twin["image_credit"] = b["image"], b["image_credit"]
        else:
            out.append(dict(b))
    return out


PLACE_TEXT = {"name": 120, "kind": 30, "kind_label": 40, "city": 60, "address": 200, "hours": 400, "pitch": 300,
              "offer": 160, "image_credit": 120}


def _safe_place(p):
    """Dernier contrôle avant places.json, que l'app télécharge : un seul lieu mal formé (nom manquant, latitude en
    texte…) ferait échouer la lecture de tout le fichier dans l'app, et la liste serait vide pour tout le monde.
    Les données viennent en partie d'OpenStreetMap ou de Wikidata, modifiables par n'importe qui :
    seulement des liens web normaux, pas de lien ni de numéro glissé dans un nom, des horaires ou une adresse."""
    try:
        lat, lon = float(p["lat"]), float(p["lon"])
    except Exception:
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180) or lat != lat or lon != lon:
        return None
    q = {"id": p.get("id"), "lat": lat, "lon": lon, "partner": p.get("partner") is True}
    for f, n in PLACE_TEXT.items():
        v = p.get(f)
        if isinstance(v, str):      # caractères invisibles ou qui retournent le texte (U+202E…) : retirés
            v = "".join(" " if unicodedata.category(ch) in ("Cc", "Zl", "Zp") else "" if unicodedata.category(ch) == "Cf" else ch
                        for ch in v)
        q[f] = re.sub(r"\s+", " ", v).strip()[:n] or None if isinstance(v, str) else None
    if not isinstance(q["id"], str) or not q["id"] or not q["name"] or not q["kind"] or not q["kind_label"]:
        return None
    if not re.fullmatch(r"[a-z_]{2,30}", q["kind"]):
        return None
    junk = re.compile(r"https?:|www\.|@|\[\.\]|\+?\d[\d .\-/]{8,}\d", re.I)
    # adresse web sans « https » (« bit.ly/abc », « promo-bar.com ») glissée dans un nom, une adresse, des horaires
    bare = re.compile(r"\b[a-z0-9-]{2,}\.(?:com|be|net|org|io|ly|me|gl|eu|fr|nl|de|app|xyz|info|shop|club|site|online|link|gg|to)\b", re.I)
    wide = lambda s: unicodedata.normalize("NFKC", s)        # « ｈｔｔｐｓ： » pleine largeur = « https: »
    if junk.search(wide(q["name"])) or bare.search(wide(q["name"])):
        return None
    for f in ("address", "hours", "image_credit", "kind_label", "city"):
        if q[f] and (re.search(r"https?:|www\.|\[\.\]", wide(q[f]), re.I) or (f != "image_credit" and bare.search(wide(q[f])))):
            q[f] = None if f != "kind_label" else "Lieu"
    if q["hours"] and junk.search(wide(q["hours"])):
        q["hours"] = None
    q["city"] = q["city"] or ""
    for f, schemes in (("website", ("https://", "http://")), ("instagram", ("https://",)), ("image", ("https://",))):
        v = p.get(f)
        q[f] = v if isinstance(v, str) and v.startswith(schemes) and not re.search(r'[\s"<>]', v) and len(v) < 2000 else None
    if q["instagram"] and not re.match(r"https://(www\.)?instagram\.com/", q["instagram"]):
        q["instagram"] = None
    return q


def build_places():
    """Lieux sans date (« Quand tu veux » dans l'app) : ceux choisis à la main d'abord (bars, partenaires),
    puis ceux trouvés sur OpenStreetMap. Écrit places.json."""
    out_file = HERE / "places.json"
    prev = json.loads(out_file.read_text())["places"] if out_file.exists() else []
    chosen = [c for c in (json.loads(CHOSEN_PLACES.read_text())["lieux"] if CHOSEN_PLACES.exists() else [])
              if c.get("name") and c.get("lat") is not None and c.get("lon") is not None]
    try:
        osm = places()
    except Exception as ex:
        print(f"Lieux d'activités: OpenStreetMap en échec ({ex}), on garde la liste précédente", file=sys.stderr)
        try:              # la liste précédente contient aussi les lieux des guides : on ne reprend que ceux du robot
            guides = {v.get("id") for v in json.loads(CITY_PLACES.read_text())["lieux"]}
        except Exception:
            guides = set()
        osm = [dict(p, image=None, image_credit=None) if _google_ok(p.get("image")) else p
               for p in prev if p["id"].startswith("osm-") and p["id"] not in guides]   # photo Google : relue par google_places
    osm = [p for p in osm if in_belgium(p["lat"], p["lon"])]
    GEOCACHE.write_text(json.dumps(_geo, ensure_ascii=False, indent=1))
    # guides des villes (build_lieux_villes.py : musées, incontournables, bars de Liège, activités), avec leur photo relue.
    # Ceux sans photo sont aussi publiés (l'app les montre avec une carte Vivyo, après ceux qui ont une photo) ; le robot
    # ne leur cherche jamais de photo lui-même : elle se choisit à l'œil dans build_lieux_villes.py.
    try:
        villes = json.loads(CITY_PLACES.read_text())["lieux"] if CITY_PLACES.exists() else []
    except Exception as ex:
        print(f"Lieux des villes illisibles ({ex}), ignorés", file=sys.stderr)
        villes = []
    # le même lieu OSM dans le guide d'une ville : on garde la version du guide (ville, adresse, photo relue)
    in_guides = {v.get("id") for v in villes}
    osm = [p for p in osm if p["id"] not in in_guides]
    # même nom à moins de 300 m (Planckendael : zoo d'OpenStreetMap et incontournable de Wikidata) : une seule fiche
    named = [(str(v.get("name", "")).lower(), v["lat"], v["lon"]) for v in villes
             if v.get("lat") is not None and v.get("lon") is not None]
    osm = [p for p in osm if not any(str(p.get("name", "")).lower() == n and _km([p["lat"], p["lon"]], [la, lo]) < 0.3
                                     for n, la, lo in named)]
    # un lieu choisi remplace le même lieu trouvé sur OpenStreetMap (même type, à moins de 300 m)
    lieux = chosen + [p for p in osm if not any(p["kind"] == c["kind"] and _km([p["lat"], p["lon"]], [c["lat"], c["lon"]]) < 0.3
                                                for c in chosen)]
    known = {p["id"] for p in lieux}
    for v in villes:
        if v.get("id") in known or v.get("lat") is None or v.get("lon") is None:
            continue
        if (v.get("image") and not str(v["image"]).startswith("https://")) or (v.get("website") and not str(v["website"]).startswith(("https://", "http://"))):
            continue          # liens douteux : on n'affiche pas
        # même lieu qu'un lieu choisi à la main : même type à moins de 300 m (bars : même point, 10 m, car ils se suivent dans
        # une rue ; build_lieux_villes.py a déjà retiré les bars de même nom)
        if any(v["kind"] == p["kind"] and _km([v["lat"], v["lon"]], [p["lat"], p["lon"]]) < (0.01 if v["kind"] == "bar" else 0.3)
               for p in chosen):
            continue
        lieux.append(v)
        known.add(v["id"])
    lieux = google_places(lieux)        # bars les mieux notés et photos Google (si la clé est là)
    # photo du site officiel déjà trouvée : on la reprend (les photos libres et Google, elles, sont revérifiées)
    old = {p["id"]: p for p in prev if p.get("image") and "wikimedia.org" not in p["image"] and "/photo?ref=" not in p["image"]}
    # site venu d'OpenStreetMap ou de Wikidata (modifiables par n'importe qui) : gardé seulement s'il est bien celui du lieu,
    # sinon le bouton « Site » de l'app pourrait ouvrir la page de n'importe qui
    for p in lieux:
        if str(p.get("id", "")).startswith(("osm-", "wd-")) and p.get("website") and not own_site(p.get("name"), p["website"]):
            p["website"] = None
    site_reads = 0
    refused = {r for r in _review().get("photo_refusee", []) if isinstance(r, str)}   # relues à l'œil : logo, plan, mauvais lieu…
    picked = _review().get("photo_site")       # photo du site choisie à l'œil sur une planche (build_lieux_villes.py)
    picked = picked if isinstance(picked, dict) else {}
    for p in lieux:          # photo du site officiel, sinon photo libre du lieu précis, sinon rien (l'app montre une icône)
        if _google_ok(p.get("image")):
            continue          # photo Google Maps (par notre serveur) : les refus ci-dessous visaient la photo du site ;
                              # une photo Google refusée à l'œil va dans « photo_google_refusee » (lieux_villes_revue.json)
        if p.get("id") in picked and not str(p.get("id")).startswith("vivyo-"):
            if p.get("image") != picked[p["id"]]:
                p["image"] = None      # jamais un autre choix automatique à la place (c'était un logo, une affiche…)
            continue
        if p.get("id") in refused and not str(p.get("id")).startswith("vivyo-"):
            p["image"] = None
            continue
        if p.get("image") or p.get("id") in in_guides:
            continue          # lieu des guides sans photo : pas de choix automatique (relu à l'œil seulement)
        if p["id"] in old and p.get("photo_site") is not False:
            p["image"] = old[p["id"]]["image"]
            continue
        # "photo_site": false = l'image du site est un logo ou du texte (vu à l'œil) : on ne la reprend pas
        if p.get("website") and p.get("photo_site") is not False and own_site(p["name"], p["website"]) and site_reads < 80:
            site_reads += 1          # plafond : des centaines de faux lieux ne doivent pas faire tourner le robot pendant des heures
            try:
                img = best_image(fetch(p["website"], timeout=15), p["website"])
                p["image"] = img if img and is_image(img) else None
            except Exception:
                pass
        if not p.get("image"):
            got = venue_photo(p["name"], p.get("city", ""))
            if got:
                p["image"], p["image_credit"] = got
    seen = set()
    lieux = [q for q in (_safe_place(p) for p in lieux) if q and not (q["id"] in seen or seen.add(q["id"]))]
    out_file.write_text(json.dumps({"generated": datetime.now().isoformat(timespec="seconds"), "places": lieux},
                                   ensure_ascii=False, indent=1), encoding="utf-8")
    n_villes = sum(1 for p in lieux if p["id"] in {v.get("id") for v in villes})
    print(f"Lieux : {len(chosen)} choisis à la main, {n_villes} des guides de villes, {len(lieux) - len(chosen) - n_villes} OpenStreetMap")
    return lieux



# ============================================================ 5. Boîte de dépôt (affiches et captures d'écran)
INBOX = HERE / "inbox"
POSTERS = HERE / "posters"
INBOX_STORE = HERE / "inbox_events.json"
RAW_BASE = "https://raw.githubusercontent.com/dylanlebegue35/events-feed/main/posters/"
IMG_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif"}

INBOX_NOTE = ("Les informations sont dans l'IMAGE jointe (affiche, flyer ou capture d'écran d'une page d'événement, "
              "souvent Facebook). Lis tout le texte visible : titre, date, heure, lieu, prix, public visé. "
              "Ignore les éléments d'interface (boutons, compteurs d'invités). "
              "Si l'année manque, déduis la prochaine occurrence. Une affiche peut annoncer plusieurs dates : "
              "fais un événement par date.")


def inbox():
    """Lit les images et textes déposés dans inbox/, crée les événements, range les fichiers traités."""
    store = json.loads(INBOX_STORE.read_text()) if INBOX_STORE.exists() else []
    files = sorted(p for p in INBOX.iterdir()
                   if p.is_file() and not p.name.startswith(".") and (p.suffix.lower() in IMG_TYPES or p.suffix.lower() == ".txt"))
    for p in files:
        try:
            images, page = None, ""
            if p.suffix.lower() in IMG_TYPES:
                data = p.read_bytes()
                if len(data) > 4_500_000:
                    raise RuntimeError("image trop lourde (plus de 4,5 Mo)")
                images = [(IMG_TYPES[p.suffix.lower()], data)]
                page = INBOX_NOTE
            else:
                page = INBOX_NOTE.replace("l'IMAGE jointe", "le TEXTE ci-dessous") + "\n\n" + p.read_text(errors="ignore")[:20000]
            answer = call_claude(PROMPT.format(today=TODAY.isoformat(), name="Dépôt", url="(dépôt)", city="Liège",
                                               cats=", ".join(CATEGORIES), cat_help=CATEGORY_HELP, page=page), images)
            raw = parse_json_array(answer)
            poster_url = None
            if images:
                POSTERS.mkdir(exist_ok=True)
                target = POSTERS / re.sub(r"[^A-Za-z0-9._-]+", "-", p.name)
                p.replace(target)
                poster_url = RAW_BASE + target.name
            else:
                (INBOX / "done").mkdir(exist_ok=True)
                p.replace(INBOX / "done" / p.name)
            n = 0
            for r in raw:
                ev = event_from_ai(r, "Dépôt", poster_url)
                if ev:
                    store.append(ev)
                    n += 1
            REPORT.append({"source": f"Dépôt : {p.name}", "ok": True, "ia_a_trouve": len(raw), "gardes": n})
        except Exception as ex:
            print(f"  ! dépôt {p.name} : {ex}", file=sys.stderr)
            REPORT.append({"source": f"Dépôt : {p.name}", "ok": False, "erreur": str(ex)[:300]})
    # on garde les événements à venir, sans doublons
    seen, keep = set(), []
    for e in store:
        k = (re.sub(r"\W+", "", e["title"].lower()), e["start"][:10])
        if k in seen or datetime.fromisoformat(e["end"]).date() < TODAY:
            continue
        seen.add(k)
        keep.append(e)
    INBOX_STORE.write_text(json.dumps(keep, ensure_ascii=False, indent=1), encoding="utf-8")
    return keep


# ============================================================ propositions envoyées depuis l'app (boîte Cloudflare)
INBOX_URL = os.environ.get("INBOX_URL", "https://vivyo-inbox.dylanlebegue35.workers.dev")
SUBMITTED_STORE = HERE / "submitted_events.json"
ACK_FILE = Path(tempfile.gettempdir()) / "vivyo_ack.json"


def _box(path, payload=None):
    """Appelle la boîte de réception (mot de passe : variable INBOX_TOKEN, jamais écrit dans un fichier)."""
    cmd = ["curl", "-s", "--max-time", "30", "-H", f"Authorization: Bearer {os.environ['INBOX_TOKEN']}"]
    if payload is not None:
        cmd += ["-X", "POST", "-H", "Content-Type: application/json", "-d", json.dumps(payload)]
    r = subprocess.run(cmd + ["--", INBOX_URL + path], capture_output=True)
    if r.returncode != 0:
        raise RuntimeError(f"boîte de réception injoignable (curl {r.returncode})")
    data = json.loads(r.stdout.decode("utf-8"))
    if isinstance(data, dict) and data.get("error"):
        raise RuntimeError(f"boîte de réception : {data['error']}")
    return data


def _km(a, b):
    from math import asin, cos, radians, sin, sqrt
    la1, lo1, la2, lo2 = map(radians, (a[0], a[1], b[0], b[1]))
    h = sin((la2 - la1) / 2) ** 2 + cos(la1) * cos(la2) * sin((lo2 - lo1) / 2) ** 2
    return 12742 * asin(sqrt(h))


def event_from_submission(it):
    """Une proposition acceptée par Dylan devient une entrée de events.json (ou None)."""
    start = datetime.fromisoformat(it["start"].replace("Z", "+00:00")).astimezone(ZoneInfo("Europe/Brussels")).replace(tzinfo=None)
    end = start + timedelta(hours=3)
    if end.date() < TODAY:
        return None
    city, venue = (it.get("city") or "").strip(), (it.get("venue") or "").strip() or None
    city_pos = geocode(None, city, world=True)
    pos = geocode(venue, city, world=True) if venue else None
    if pos and city_pos and _km(pos, city_pos) > 25:     # un homonyme à l'autre bout du pays : on garde la ville
        pos = None
    pos = pos or city_pos
    if not pos:
        raise RuntimeError(f"lieu introuvable : {venue or ''} {city}")
    poster_url = None
    if it.get("image"):
        POSTERS.mkdir(exist_ok=True)
        name = re.sub(r"[^A-Za-z0-9._-]+", "-", f"sub-{it['id']}.jpg")
        (POSTERS / name).write_bytes(base64.b64decode(it["image"]))
        poster_url = RAW_BASE + name
    price = re.search(r"\d+(?:[.,]\d+)?", it.get("price") or "")
    link = it.get("link") or ""
    return {
        "id": "sub-" + it["id"],
        "title": it["title"],
        "category": it.get("category") if it.get("category") in CATEGORIES else "culture",
        "venue": venue or city, "city": city, "lat": pos[0], "lon": pos[1],
        "start": start.isoformat(timespec="seconds"), "end": end.isoformat(timespec="seconds"),
        "image": poster_url, "page_url": link if link.startswith("http") else None,
        "url": link if link.startswith("http") else None,
        "summary": (it.get("details") or "")[:300],
        "price_from": None if it.get("free") or not price else float(price.group().replace(",", ".")),
        "free": True if it.get("free") else None,
        "audience": [], "tags": [],
        "source": "Proposé via l'app",
    }


def submissions():
    """Récupère les propositions acceptées dans la boîte et les ajoute aux événements."""
    store = json.loads(SUBMITTED_STORE.read_text()) if SUBMITTED_STORE.exists() else []
    if not os.environ.get("INBOX_TOKEN"):
        REPORT.append({"source": "Propositions de l'app", "ok": False, "erreur": "INBOX_TOKEN absent : ignorées"})
        return store
    known, ack, n = {e["id"] for e in store}, [], 0
    for it in _box("/accepted"):
        ack.append(it["id"])
        if "sub-" + it["id"] in known:
            continue
        try:
            ev = event_from_submission(it)
            if ev:
                store.append(ev)
                n += 1
        except Exception as ex:
            print(f"  ! proposition {it.get('title')} : {ex}", file=sys.stderr)
            REPORT.append({"source": f"Proposition : {it.get('title')}", "ok": False, "erreur": str(ex)[:300]})
    store = [e for e in store if datetime.fromisoformat(e["end"]).date() >= TODAY]
    SUBMITTED_STORE.write_text(json.dumps(store, ensure_ascii=False, indent=1), encoding="utf-8")
    ACK_FILE.write_text(json.dumps(ack))     # on ne vide la boîte qu'une fois le travail bien enregistré (étape suivante)
    REPORT.append({"source": "Propositions de l'app", "ok": True, "recues": len(ack), "nouvelles": n})
    return store


def acknowledge():
    """Vide de la boîte les propositions déjà enregistrées (appelé après l'envoi sur GitHub)."""
    if not (os.environ.get("INBOX_TOKEN") and ACK_FILE.exists()):
        return
    ids = json.loads(ACK_FILE.read_text())
    if ids:
        print("boîte vidée :", _box("/ack", {"ids": ids}))


# ============================================================ événements publics Facebook, via un service tiers (Apify)
# ATTENTION : lire Facebook par programme est contre le règlement de Meta. Le service tiers peut s'arrêter, ou Meta peut
# réagir. Rien de ceci n'utilise un compte Facebook. Désactivable en un mot : "enabled": false dans facebook_searches.json.
FB_CONFIG = HERE / "facebook_searches.json"
FB_STORE = HERE / "facebook_events.json"
FB_CITIES = json.loads(FB_CONFIG.read_text()).get("cities", []) if FB_CONFIG.exists() else []
FB_CATEGORY = {"MUSIC": "concert", "NIGHTLIFE": "party", "PARTY": "party", "COMEDY": "theatre", "THEATER": "theatre",
               "ART": "expo", "FOOD_AND_DRINK": "food", "SPORTS": "sport", "FAMILY": "family", "FILM": "cinema",
               "FITNESS_AND_WELLNESS": "wellness", "WORKSHOP": "workshop", "CLASSES": "workshop", "GAMING": "geek"}
FB_PARTY = re.compile(r"soir[ée]e|party|club|\bdj\b|afterwork|techno|rave|bal\b|\btd\b|cantus|guindaille", re.I)
FB_STUDENT = re.compile(r"[ée]tudiant|cercle|bapt[eê]me|\bbleus?\b|\btd\b|cantus|guindaille|erasmus|campus", re.I)
FB_FREE = re.compile(r"gratuit|entr[ée]e libre|free entry|\bfree\b|vrij toegang|gratis", re.I)


def _fb_event(it, query):
    """Un résultat du service tiers devient une entrée de events.json (ou None)."""
    if it.get("isCanceled") or it.get("isPast") or it.get("isOnline") or not it.get("name") or not it.get("id"):
        return None
    start_raw = it.get("utcStartDate") or it.get("startTime")
    if not start_raw:
        return None
    start = datetime.fromisoformat(str(start_raw).replace("Z", "+00:00"))
    start = (start.astimezone(ZoneInfo("Europe/Brussels")) if start.tzinfo else start).replace(tzinfo=None)
    end_raw = it.get("utcEndDate")
    try:
        end = datetime.fromisoformat(str(end_raw).replace("Z", "+00:00"))
        end = (end.astimezone(ZoneInfo("Europe/Brussels")) if end.tzinfo else end).replace(tzinfo=None)
    except Exception:
        end = start + timedelta(hours=3)
    if end < start or end - start > timedelta(days=3):
        end = start + timedelta(hours=3)
    if end.date() < TODAY:
        return None
    loc = it.get("location") or {}
    city = (loc.get("city") or "").strip() or next((c for c in FB_CITIES if c.lower() in (query or "").lower()), (query or "").strip())
    city = re.sub(r",\s*(Belgium|Belgique|België|France|Nederland|Netherlands)$", "", city, flags=re.I)
    venue = (loc.get("name") or "").strip() or None
    if loc.get("latitude") and loc.get("longitude"):
        pos = [float(loc["latitude"]), float(loc["longitude"])]
    else:
        pos = geocode(venue, city, world=True) or geocode(None, city, world=True)
    if not pos:
        return None
    text = f"{it['name']} {it.get('description') or ''}"
    cats = [c.upper() for c in (it.get("discoveryCategories") or []) if isinstance(c, str)]
    category = next((FB_CATEGORY[c] for c in cats if c in FB_CATEGORY), None)
    if FB_PARTY.search(it["name"]):
        category = "party"
    category = category or "culture"
    audience = ["student"] if FB_STUDENT.search(text) else (["young"] if category == "party" else [])
    ext = [x for x in (it.get("externalLinks") or []) if isinstance(x, str) and x.startswith("http")]
    return {
        "id": "fb-" + str(it["id"]),
        "title": clean(it["name"])[:140],
        "category": category,
        "venue": venue or city, "city": city, "lat": pos[0], "lon": pos[1],
        "start": start.isoformat(timespec="seconds"), "end": end.isoformat(timespec="seconds"),
        "image": it.get("imageUrl"),
        "page_url": it.get("url"),
        "url": ext[0] if ext else it.get("url"),
        "summary": clean(it.get("description") or "")[:300],
        "price_from": None, "free": True if FB_FREE.search(text + " " + str(it.get("ticketsInfo") or "")) else None,
        "audience": audience, "tags": [],
        "source": "Facebook (événement public)",
    }


def _fb_rehost(ev):
    """L'adresse de l'image Facebook expire en quelques jours : on garde une copie dans posters/."""
    url = ev.get("image")
    if not url or url.startswith(RAW_BASE):
        return
    POSTERS.mkdir(exist_ok=True)
    name = f"{ev['id']}.jpg"
    r = subprocess.run(["curl", "-sL", "--max-time", "30", "--", url], capture_output=True)
    if r.returncode == 0 and 3_000 < len(r.stdout) < 4_000_000 and r.stdout[:3] in (b"\xff\xd8\xff", b"\x89PN", b"RIF"):
        (POSTERS / name).write_bytes(r.stdout)
        ev["image"] = RAW_BASE + name
    else:
        ev["image"] = None


FB_CLASSIFY_PROMPT = """Tu aides une app de sorties (Belgique, France). Voici des résultats de recherche d'événements Facebook.
Pour CHAQUE élément, réponds avec un objet JSON :
- "id" : l'identifiant donné
- "keep" : false si ce n'est PAS un vrai événement où des gens se retrouvent à une date précise : revente de billets d'attractions
  ou de visites touristiques (GetYourGuide…), « louer un atelier », publicité, annonce commerciale, cours en ligne. Sinon true.
- "category" : une seule valeur parmi {cats}
- "audience" : une seule valeur parmi student (soirée ou événement pensé pour étudiants, cercles, TD, baptêmes),
  young (surtout 18-30 ans : clubs, concerts rock/électro/rap, afterworks), adult, family, senior, all (tout public).
Sois strict sur "student" : seulement si c'est clairement pour des étudiants.
Catégories : {cat_help}
Réponds UNIQUEMENT par un tableau JSON.

{items}"""


def fb_classify(events):
    """Une IA trie les résultats : vrais événements ou non, catégorie, public visé. Ne touche qu'aux événements pas encore triés."""
    todo = [e for e in events if not e.get("classified")]
    if not todo or not os.environ.get("ANTHROPIC_API_KEY"):
        return events
    verdict = {}
    for i in range(0, len(todo), 40):
        batch = todo[i:i + 40]
        lines = "\n".join(json.dumps({"id": e["id"], "titre": e["title"], "lieu": e["venue"], "ville": e["city"],
                                       "texte": e["summary"][:160]}, ensure_ascii=False) for e in batch)
        try:
            raw = parse_json_array(call_claude(FB_CLASSIFY_PROMPT.format(cats=", ".join(CATEGORIES), cat_help=CATEGORY_HELP, items=lines)))
            verdict.update({r["id"]: r for r in raw if isinstance(r, dict) and r.get("id")})
        except Exception as ex:
            print(f"  ! tri Facebook : {ex}", file=sys.stderr)
    out = []
    for e in events:
        v = verdict.get(e["id"])
        if v is not None:
            if v.get("keep") is False:
                continue
            if v.get("category") in CATEGORIES:
                e["category"] = v["category"]
            e["audience"] = [v["audience"]] if v.get("audience") in ("student", "young", "adult", "family", "senior") else []
            e["classified"] = True
        out.append(e)
    return out


def fb_extension_posters(cfg, store, token):
    """Les événements relevés avec l'extension n'ont pas d'affiche : on demande au service tiers ces événements précis
    (par leur lien) et on copie l'affiche tout de suite. Payant (~0,003 $ par événement) : "posters_per_run" à 0 = arrêté.
    "posters_file" : seuls les événements de cette liste sont demandés. "posters_budget_usd" : plafond total, jamais dépassé."""
    tried = set(store.get("posters_tried") or [])
    only = set(json.loads((HERE / cfg["posters_file"]).read_text())) if cfg.get("posters_file") else None
    todo = []
    for e in json.loads((HERE / "manual_events.json").read_text())["events"]:
        fid = e["id"][4:] if e["id"].startswith("fbx-") else None
        if (fid and (only is None or e["id"] in only) and not e.get("image") and e["id"] not in tried and datetime.fromisoformat(e["end"]).date() >= TODAY
                and not (POSTERS / f"fb-{fid}.jpg").exists() and not (POSTERS / f"{e['id']}.jpg").exists()):
            todo.append(e)
    todo = todo[:cfg["posters_per_run"]]
    per_event = cfg.get("cost_usd_per_event", 0.004)
    spent = store.get("posters_usd", 0)
    if cfg.get("posters_budget_usd") is not None:       # on compte le maximum possible avant l'appel : même en cas de panne, le plafond tient
        todo = todo[:max(0, int((cfg["posters_budget_usd"] - spent + 1e-9) / per_event))]
    if not todo:
        return
    store["posters_usd"] = round(spent + len(todo) * per_event, 3)
    payload = {"startUrls": [{"url": f"https://www.facebook.com/events/{e['id'][4:]}/"} for e in todo], "maxEvents": len(todo)}
    cap = round(len(todo) * per_event, 2)
    r = subprocess.run(
        ["curl", "-s", "--max-time", "290", "-X", "POST", "-H", "Content-Type: application/json", "-d", json.dumps(payload),
         f"https://api.apify.com/v2/acts/{cfg.get('actor', 'alfalfa~facebook-events-scraper')}/run-sync-get-dataset-items"
         f"?token={token}&maxTotalChargeUsd={cap}&timeout=280"], capture_output=True)
    items = json.loads(r.stdout.decode("utf-8", errors="ignore") or "[]")
    if not isinstance(items, list):
        raise RuntimeError(str(items)[:200])
    if not items:                                       # rien reçu (délai dépassé…) : ces événements restent à faire
        REPORT.append({"source": "Facebook : affiches de l'extension", "ok": False, "demandes": len(todo), "recus": 0, "plafond_cumule_usd": store["posters_usd"]})
        return
    by_id = {str(it.get("id")): it for it in items if isinstance(it, dict)}
    ok = 0
    for e in todo:
        it = by_id.get(e["id"][4:])
        if it and it.get("imageUrl"):
            ev = {"id": e["id"], "image": it["imageUrl"]}
            _fb_rehost(ev)
            ok += bool(ev["image"])
        tried.add(e["id"])
    store["posters_tried"] = sorted(tried)
    REPORT.append({"source": "Facebook : affiches de l'extension", "ok": True, "demandes": len(todo), "recus": len(items), "copiees": ok, "plafond_cumule_usd": store["posters_usd"]})


def facebook():
    cfg = json.loads(FB_CONFIG.read_text()) if FB_CONFIG.exists() else {}
    store = json.loads(FB_STORE.read_text()) if FB_STORE.exists() else {"last_run": None, "events": []}
    cities = cfg.get("cities") or []
    centers = [p for p in (geocode(None, c, world=True) for c in cities) if p]
    radius = cfg.get("max_km_from_city", 45)

    def tidy(events):
        """On garde l'à-venir, près d'une de nos villes (la recherche de Facebook déborde parfois très loin), puis l'IA trie."""
        up = [e for e in events if datetime.fromisoformat(e["end"]).date() >= TODAY]
        if centers:
            up = [e for e in up if any(_km([e["lat"], e["lon"]], c) <= radius for c in centers)]
        return fb_classify(up)

    token = os.environ.get("APIFY_TOKEN")
    if cfg.get("enabled") and token and cfg.get("posters_per_run", 0) > 0:
        try:
            fb_extension_posters(cfg, store, token)
        except Exception as ex:
            print(f"  ! affiches de l'extension : {str(ex).replace(token, '***')}", file=sys.stderr)
    if not cfg.get("enabled") or not token:
        store["events"] = tidy(store["events"])
        FB_STORE.write_text(json.dumps(store, ensure_ascii=False, indent=1), encoding="utf-8")
        REPORT.append({"source": "Facebook (service tiers)", "ok": True, "etat": "désactivé", "gardes": len(store["events"])})
        return store["events"]
    last = store.get("last_run")
    extra = cfg.get("extra_queries") or []
    fresh = [q for q in extra if q not in store.get("extra_done", [])]
    due = not last or (datetime.now() - datetime.fromisoformat(last)) >= timedelta(days=cfg.get("min_days_between_runs", 7))
    if not due and not fresh:
        store["events"] = tidy(store["events"])
        FB_STORE.write_text(json.dumps(store, ensure_ascii=False, indent=1), encoding="utf-8")
        REPORT.append({"source": "Facebook (service tiers)", "ok": True, "etat": "pas encore l'heure", "gardes": len(store["events"])})
        return store["events"]
    known, new_ids = {e["id"] for e in store["events"]}, set()
    queries = (cfg.get("queries") or [f"{k} {c}".strip() for c in cities for k in (cfg.get("keywords") or [""])]) + extra if due else fresh
    spent_cap = cfg.get("max_cost_usd_per_query", 0.30)
    for q in queries:
        try:
            payload = {"searchQueries": [q], "maxEvents": cfg.get("max_events_per_query", 40)}
            r = subprocess.run(
                ["curl", "-s", "--max-time", "290", "-X", "POST", "-H", "Content-Type: application/json", "-d", json.dumps(payload),
                 f"https://api.apify.com/v2/acts/{cfg.get('actor', 'alfalfa~facebook-events-scraper')}/run-sync-get-dataset-items"
                 f"?token={token}&maxTotalChargeUsd={spent_cap}&timeout=280"], capture_output=True)
            items = json.loads(r.stdout.decode("utf-8", errors="ignore") or "[]")
            if not isinstance(items, list):
                raise RuntimeError(str(items)[:200].replace(token, "***"))
            got = 0
            for it in items:
                ev = _fb_event(it, q)
                if ev and ev["id"] not in known:
                    _fb_rehost(ev)          # tout de suite : l'adresse de l'affiche donnée par Facebook expire en quelques jours
                    store["events"].append(ev)
                    known.add(ev["id"])
                    new_ids.add(ev["id"])
                    got += 1
            REPORT.append({"source": f"Facebook : {q}", "ok": True, "recus": len(items), "nouveaux": got})
        except Exception as ex:
            print(f"  ! facebook {q} : {str(ex).replace(token, '***')}", file=sys.stderr)
            REPORT.append({"source": f"Facebook : {q}", "ok": False, "erreur": str(ex).replace(token, "***")[:300]})
    store["events"] = tidy(store["events"])
    for i in new_ids - {e["id"] for e in store["events"]}:      # écarté par le tri : on ne garde pas son affiche
        (POSTERS / f"{i}.jpg").unlink(missing_ok=True)
    store["extra_done"] = sorted(set(store.get("extra_done", [])) | {q for q in queries if q in extra})
    if due:
        store["last_run"] = datetime.now().isoformat(timespec="seconds")
    FB_STORE.write_text(json.dumps(store, ensure_ascii=False, indent=1), encoding="utf-8")
    return store["events"]


WP_CATEGORY = [(r"concert|live|jam|blues|rock|jazz|\brap\b", "concert"), (r"soir[ée]e|\bdj\b|techno|house|party|f[êe]te|rave", "party"),
               (r"expo|vernissage|galerie", "expo"), (r"com[ée]d(ie|y)|stand.?up|th[ée][âa]tre|impro|spectacle", "theatre"),
               (r"atelier|workshop", "workshop"), (r"march[ée]|brocante", "flea")]


def wordpress_agendas():
    """Agendas des sites WordPress qui utilisent « The Events Calendar » (ex. Le Hangar à Liège) :
    une liste propre, lue sans IA et sans frais. À brancher dans sources.json, « agendas_wordpress »."""
    out = []
    for s in json.loads((HERE / "sources.json").read_text()).get("agendas_wordpress", []):
        if not s.get("enabled", True):
            continue
        try:
            api = s["url"].rstrip("/") + f"/wp-json/tribe/events/v1/events?per_page=50&start_date={TODAY.isoformat()}"
            items = json.loads(fetch(api, timeout=25)).get("events", [])
            for it in items:
                title = html.unescape(it.get("title") or "").strip()
                sd = datetime.fromisoformat(it["start_date"].replace(" ", "T"))
                ed = datetime.fromisoformat((it.get("end_date") or it["start_date"]).replace(" ", "T"))
                if not title or ed.date() < TODAY or re.match(r"(ferm[ée]|fermeture|closed)\b", title, re.I):
                    continue                # « Fermé » : un jour de fermeture, pas un événement
                v = it.get("venue") or {}
                venue, city = html.unescape(v.get("venue") or s["venue"]), v.get("city") or s["city"]
                pos = [float(v["geo_lat"]), float(v["geo_lng"])] if v.get("geo_lat") and v.get("geo_lng") else geocode(venue, city)
                if not pos:
                    continue
                cats = " ".join(c.get("name", "") for c in it.get("categories", []))
                category = next((c for pat, c in WP_CATEGORY if re.search(pat, f"{title} {cats}", re.I)), s.get("category_hint", "culture"))
                cost = html.unescape(it.get("cost") or "")
                free = bool(re.search(r"gratuit|free|libre", cost, re.I))
                price = re.search(r"\d+(?:[.,]\d+)?", cost)
                summary = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", it.get("description") or ""))).strip()
                out.append({
                    "id": "wp-" + re.sub(r"[^a-z0-9]+", "-", f"{s['name']}-{title}-{sd.date()}".lower())[:80],
                    "title": title, "category": category, "venue": venue, "city": city, "lat": pos[0], "lon": pos[1],
                    "start": sd.isoformat(timespec="seconds"), "end": ed.isoformat(timespec="seconds"),
                    "image": (it.get("image") or {}).get("url") or None, "page_url": it.get("url"),
                    "url": it.get("website") or it.get("url"), "summary": summary[:300],
                    "price_from": None if free or not price else float(price.group().replace(",", ".")), "free": free or None,
                    "audience": [], "tags": [c.get("name") for c in it.get("categories", []) if c.get("name")][:4],
                    "source": s["name"],
                })
            REPORT.append({"source": s["name"], "ok": True, "recus": len(items)})
        except Exception as ex:
            REPORT.append({"source": s["name"], "ok": False, "erreur": str(ex)[:300]})
    return out


def event_from_ai(r, source_name, poster_url=None, default_city="", default_venue=None, hint="culture"):
    """Transforme la réponse de l'IA pour un événement en entrée du fichier events.json (ou None)."""
    title, start = (r.get("title") or "").strip(), r.get("start")
    if not title or not start:
        return None
    sd = datetime.fromisoformat(start if "T" in start else start + "T10:00:00")
    end = r.get("end")
    ed = datetime.fromisoformat(end if end and "T" in end else (end + "T23:00:00" if end else sd.isoformat()))
    if ed.date() < TODAY:
        return None
    venue = r.get("venue") or default_venue
    city = r.get("city") or default_city or "Liège"
    pos = geocode(venue, city)
    if not pos:
        return None
    return {
        "id": "web-" + re.sub(r"[^a-z0-9]+", "-", f"{source_name}-{title}-{sd.date()}".lower())[:80],
        "title": title,
        "category": r.get("category") if r.get("category") in CATEGORIES else hint,
        "venue": venue or city, "city": city, "lat": pos[0], "lon": pos[1],
        "start": sd.isoformat(timespec="seconds"), "end": ed.isoformat(timespec="seconds"),
        "image": poster_url or r.get("image"), "page_url": r.get("page_url"),
        "url": r.get("ticket_url") or r.get("page_url") or r.get("url"),
        "summary": (r.get("summary") or "")[:300],
        "price_from": r.get("price_from"), "free": r.get("free"),
        "audience": [r["audience"]] if r.get("audience") not in (None, "", "all") else [],
        "tags": [t for t in (r.get("tags") or []) if isinstance(t, str)][:4],
        "source": source_name,
    }



# ============================================================ photos libres de droit (Wikimedia Commons)
IMG_CACHE_FILE = HERE / "image_cache.json"
_img_cache = json.loads(IMG_CACHE_FILE.read_text()) if IMG_CACHE_FILE.exists() else {}
# Wikimedia fait attendre quand on lui demande beaucoup (~6 s par recherche en moyenne) : on lui accorde au plus
# 3 minutes par passage pour rester sous les 25 minutes du robot. Le cache est enregistré à chaque passage,
# donc les photos se complètent au fil des passages.
IMAGE_LOOKUP_SECONDS = 180
_lookup_spent = 0.0
_desc = {}   # texte décrivant chaque photo (titre + description), pour vérifier le lieu
OK_LICENSES = re.compile(r"^(CC0|CC BY|CC BY-SA|Public domain|PD|Attribution)", re.I)
BAD_TITLE = re.compile(r"logo|map|carte|plan|diagram|schema|svg|flag|drapeau|coat|blason|poster|affiche|screenshot|icon|televis|broadcast|engraving|gravure|portrait|manuscript|stamp|coin|painting|drawing", re.I)

def commons_images(query, n=8, min_w=900, require=None, generic=False):
    """Plusieurs photos libres pour une recherche : liste de (url, crédit). Résultats mémorisés."""
    key = "L|" + query + ("|" + ",".join(require) if require else "") + ("|g" if generic else "")
    if key in _img_cache:
        for x in _img_cache[key]:
            if len(x) > 2:
                _desc[x[0]] = x[2]
        return [tuple(x[:2]) for x in _img_cache[key]]
    global _lookup_spent
    if _lookup_spent >= IMAGE_LOOKUP_SECONDS:
        return []                                    # temps du passage épuisé : on réessaiera au prochain
    started = time.time()
    try:
        return _commons_search(key, query, n, min_w, require, generic)
    finally:
        _lookup_spent += time.time() - started


def _commons_search(key, query, n, min_w, require, generic):
    params = ("action=query&format=json&generator=search&gsrnamespace=6&gsrlimit=30&prop=imageinfo"
              "&iiprop=url|size|extmetadata&iiurlwidth=1000&gsrsearch=" + quote(query + " filetype:bitmap"))
    body = None
    for wait in (0, 6, 20, 45):
        time.sleep(wait)
        r = subprocess.run(["curl", "-s", "--max-time", "25", "-A", "StudioAppsBot/1.0 (events-feed; contact via GitHub dylanlebegue35)",
                            "-w", "\nHTTP %{http_code}", "https://commons.wikimedia.org/w/api.php?" + params], capture_output=True)
        text = r.stdout.decode("utf-8", "ignore")
        if text.rsplit("\nHTTP", 1)[-1].strip() == "200":
            body = text.rsplit("\nHTTP", 1)[0]
            break
    time.sleep(1.3)
    if body is None:
        return []
    found, seen_artists = [], set()
    try:
        pages_ = sorted(json.loads(body).get("query", {}).get("pages", {}).values(), key=lambda p: p.get("index", 99))
        for p in pages_:
            ii = (p.get("imageinfo") or [{}])[0]
            meta = ii.get("extmetadata", {})
            lic = meta.get("LicenseShortName", {}).get("value", "")
            w, h = ii.get("width", 0), ii.get("height", 0)
            if not ii.get("thumburl") or not OK_LICENSES.match(lic) or BAD_TITLE.search(p.get("title", "")):
                continue
            if w < min_w or h < 500 or w < h * 1.1:
                continue
            said = (p.get("title", "") + "\n" + meta.get("ObjectName", {}).get("value", "") + " "
                    + re.sub(r"<[^>]+>", " ", meta.get("ImageDescription", {}).get("value", ""))).lower()
            if require and not any(tok in said for tok in require):
                continue
            if generic and query.lower() not in said:
                continue
            artist = re.sub(r"<[^>]+>", "", meta.get("Artist", {}).get("value", "")).strip() or "auteur inconnu"
            if re.search(r"\b1[0-8]\d\d\b|mercator|atlas|teynard|imprimerie|lithograph|etching", artist + " " + said[:300], re.I):
                continue                                     # œuvre ou photo ancienne : pas pour une app de sorties
            if artist in seen_artists:                   # variété : pas dix photos du même photographe
                continue
            seen_artists.add(artist)
            found.append((ii["thumburl"], f"{artist[:60]} / Wikimedia Commons, {lic}"))
            _desc[ii["thumburl"]] = said
            if len(found) >= n:
                break
    except Exception:
        found = []
    _img_cache[key] = [[u, c, _desc.get(u, "")] for u, c in found]
    IMG_CACHE_FILE.write_text(json.dumps(_img_cache, ensure_ascii=False, indent=1))
    return found


GENERIC_WORDS = set("le la les de du des d l un une et au aux en sur the of and escape game karting bowling club salle studio rock bloc dalle partie centrale gauche droite face ouest est nord sud massif "
                    "centre center parc park liege liège belgique belgium mini golf laser trampoline arcade billard pub bar".split())


def distinctive_tokens(name):
    """Mots propres au lieu (ex. « Rocher de Ham » -> rocher, ham) : sans mots génériques."""
    words = re.findall(r"[a-zA-Zà-ÿ]{3,}", (name or "").lower())
    return [w for w in words if w not in GENERIC_WORDS]


def _plain(s):
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()


def venue_photo(name, city):
    """Photo libre du lieu précis, ou rien. Le nom du fichier doit contenir tous les mots propres au lieu, et la photo
    doit être située dans la ville ou en Belgique : jamais l'« illustration » d'un autre lieu (un bowling américain…)."""
    tokens = distinctive_tokens(name)
    if not tokens or not any(len(t) >= 6 for t in tokens):
        return None
    # tous les mots du nom, même « mini-golf » ou « rocher » : une photo du village de Crisnée n'est pas son mini-golf
    words = [w for w in re.findall(r"[a-zA-Zà-ÿ]{3,}", name.lower()) if w not in ("les", "des", "une", "aux", "sur", "the", "and")]
    region = [_plain(w) for w in re.findall(r"[a-zA-Zà-ÿ]{4,}", city or "")] + ["liege", "belgi", "wallon", "bruxelles", "brussel"]
    for url, credit in commons_images(f'"{name}" {city}'.strip(), n=4, require=tokens):
        title, _, rest = _plain(_desc.get(url, "")).partition("\n")
        if all(_plain(w) in title for w in words) and any(w in title + rest for w in region):
            return url, credit
    return None


# ============================================================ photos manquantes
BAD_IMG = re.compile(r"logo|favicon|icon|sprite|flag|avatar|placeholder|blank|pixel|spinner|loader|banner-cookie|\.svg|\.gif|qtranslate|cropped-|site-icon|apple-touch|thumb-?\d{2,3}x\d{2,3}", re.I)
# l'og:image des pages Facebook (lookaside.fbsbx.com) n'est pas une image : une petite page HTML qui renvoie
# vers facebook.com/photo.php (il faut un compte). On ne la garde jamais ; l'app montre alors la photo de la catégorie.
FB_FAKE_IMG = re.compile(r"lookaside\.(fbsbx|facebook)\.com|static\.xx\.fbcdn\.net/rsrc\.php", re.I)   # + image de l'interface


def best_image(page, base):
    """Photo la plus probable d'une page d'événement : og:image, sinon première vraie image du contenu."""
    img = _best_image(page, base)
    if img and FB_FAKE_IMG.search(img):
        return None
    return img.replace("http://", "https://", 1) if img else img          # l'iPhone refuse les images non sécurisées


def _strip_blocks(page, tags=("script", "style", "nav", "footer", "header")):
    """Retire les blocs <script>…</script> etc. en un seul passage (pas de regex : une page piégée remplie de
    « <script » jamais fermés ferait tourner une regex pendant des heures et bloquerait le robot)."""
    low, out, i = page.lower(), [], 0
    while True:
        starts = [(low.find("<" + t, i), t) for t in tags]
        starts = [(k, t) for k, t in starts if k >= 0]
        if not starts:
            out.append(page[i:])
            break
        k, t = min(starts)
        out.append(page[i:k])
        end = low.find("</" + t + ">", k)
        if end < 0:
            break                                   # jamais fermé : on ignore le reste de la page
        i = end + len(t) + 3
        out.append(" ")
    return "".join(out)


def _best_image(page, base):
    from urllib.parse import urljoin
    page = page[:1_500_000]                          # une page de plusieurs Mo n'est pas une page normale
    head = page[:300_000]
    for pat in (r'<meta[^>]{1,1500}property=["\']og:image["\'][^>]{0,1500}content=["\']([^"\']{1,1000})',
                r'<meta[^>]{1,1500}content=["\']([^"\']{1,1000})["\'][^>]{0,1500}property=["\']og:image["\']',
                r'<meta[^>]{1,1500}name=["\']twitter:image["\'][^>]{0,1500}content=["\']([^"\']{1,1000})'):
        m = re.search(pat, head, re.I)
        if m:
            img = urljoin(base, html.unescape(m.group(1)))
            if not BAD_IMG.search(img):
                return img
    body = _strip_blocks(page)
    cands = re.findall(r'(?:src|data-src|data-lazy-src|content)=["\']([^"\'\s]{1,800}\.(?:jpe?g|png|webp)(?:\?[^"\'\s]{0,300})?)["\']', body, re.I)
    for srcset in re.findall(r'srcset=["\']([^"\']{1,6000})["\']', body, re.I):  # la plus grande version
        parts = [p.strip().split(" ") for p in srcset.split(",") if p.strip()]
        parts = [(p[0], int(p[1][:-1])) for p in parts if len(p) > 1 and p[1].endswith("w") and p[1][:-1].isdigit()]
        if parts:
            cands.insert(0, max(parts, key=lambda x: x[1])[0])
    for c in cands:
        img = urljoin(base, html.unescape(c))
        if not BAD_IMG.search(img) and re.search(r"upload|image|media|photo|affiche|visuel|cache", img, re.I):
            return img
    # dernier recours : n'importe quelle image de la page (hors logos, miniatures et icônes),
    # en préférant les fichiers « originaux » sans suffixe -300x200
    anywhere = re.findall(r'https?://[^"\'\s)<>]{1,800}\.(?:jpe?g|png|webp)(?:\?[^"\'\s)<>]{0,300})?', page, re.I)
    anywhere = [u for u in dict.fromkeys(anywhere) if not BAD_IMG.search(u) and not re.search(r"-\d{2,3}x\d{2,3}\.", u)]
    return anywhere[0] if anywhere else None


def _site_host(url):
    """Nom de domaine d'un lien web normal, sinon None (identifiant « x@ », port, schéma bizarre, adresse IP…)."""
    from urllib.parse import urlsplit
    try:
        u = urlsplit(url or "")
        if u.scheme not in ("http", "https") or u.username or u.password or u.port not in (None, 80, 443) or not u.hostname:
            return None
    except ValueError:
        return None
    h = u.hostname.lower().rstrip(".")
    return h if re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", h) and not re.fullmatch(r"[\d.]+", h) else None


_REVIEW = None


def _review():
    """Relecture à l'œil (lieux_villes_revue.json) : photos refusées, domaines officiels relus…"""
    global _REVIEW
    if _REVIEW is None:
        try:
            _REVIEW = json.loads((HERE / "lieux_villes_revue.json").read_text())
            _REVIEW = _REVIEW if isinstance(_REVIEW, dict) else {}
        except Exception as ex:
            print(f"! lieux_villes_revue.json illisible ({ex}) : photos refusées et sites relus ignorés", file=sys.stderr)
            _REVIEW = {}
    return _REVIEW


def _sites_ok():
    """Domaines relus à la main (« sites_ok ») : sites officiels dont le nom ne ressemble pas à celui du lieu
    (« mas.be » pour le Museum aan de Stroom, « www.gent.be »…)."""
    return {s for s in _review().get("sites_ok", []) if isinstance(s, str)}


def own_site(name, url):
    """Le site est-il celui du lieu ? Son domaine (pas un sous-domaine en plus, ni ce qui suit « ? », « # » ou « @ »)
    doit contenir un mot propre au lieu, ou être un domaine relu à la main : « rbcesneux.be » (un club de basket)
    n'est pas le site du Mini-golf du Panorama, et « cantillon.site-piege.com » n'est pas celui de Cantillon.
    Les liens d'OpenStreetMap et de Wikidata sont modifiables par n'importe qui : c'est ce contrôle qui les filtre."""
    h = _site_host(url)
    if not h:
        return False
    if h in _sites_ok():
        return True
    parts = h.split(".")
    label = parts[-3] if len(parts) >= 3 and parts[-2] in ("co", "com", "org", "net", "ac", "gov", "edu") else parts[-2]
    label = re.sub(r"[^a-z0-9]", "", _plain(label))
    return any(_plain(t) in label for t in distinctive_tokens(name))


def is_image(url):
    """L'adresse renvoie-t-elle vraiment une image ? (et pas une page d'erreur ou de connexion)"""
    r = subprocess.run(["curl", "-sL", "-o", "/dev/null", "--max-time", "10", "-r", "0-2047", "-w", "%{http_code} %{content_type}",
                        "--proto", "=http,https", "--proto-redir", "=http,https", "--max-redirs", "3", "--", url],
                       capture_output=True, text=True)
    code, _, ctype = r.stdout.partition(" ")
    return code in ("200", "206") and ctype.startswith("image/")


# ============================================================ fiches plus complètes (pages des billetteries)
# Beaucoup de billetteries (Paylogic, Utick, Ticketmatic, sites des salles…) décrivent l'événement en données
# structurées (JSON-LD schema.org) : prix, description, photo, heure. On les lit, sans IA et sans frais.
# Pas Facebook (il faut un compte) ni Ticketmaster (protégé contre les robots : on ne force pas).
PAGES_INFO = HERE / "pages_info.json"
_pages_info = json.loads(PAGES_INFO.read_text()) if PAGES_INFO.exists() else {}
SKIP_PAGES = re.compile(r"https?://([a-z0-9-]+\.)*(facebook\.com|fb\.me|ticketmaster\.[a-z.]+)/", re.I)


def _plain_tokens(t):
    words = re.findall(r"[a-z0-9]+", unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower())
    stop = {"de", "du", "la", "le", "les", "des", "et", "a", "au", "aux", "en", "l", "d", "the", "of", "and", "un", "une"}
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words if w not in stop}


def _jsonld_events(page):
    found = []
    for block in re.findall(r"<script[^>]+application/ld\+json[^>]*>(.*?)</script>", page, re.S | re.I):
        try:
            stack = [json.loads(html.unescape(block.strip()))]
        except Exception:
            continue
        while stack:
            d = stack.pop()
            if isinstance(d, list):
                stack.extend(d)
            elif isinstance(d, dict):
                if "@graph" in d:
                    stack.extend(d["@graph"] if isinstance(d["@graph"], list) else [d["@graph"]])
                types = d.get("@type") if isinstance(d.get("@type"), list) else [d.get("@type")]
                if any(isinstance(t, str) and t.endswith("Event") for t in types):
                    offers = d.get("offers") if isinstance(d.get("offers"), list) else [d.get("offers")]
                    prices = []
                    for o in offers:
                        for k in ("lowPrice", "price"):
                            try:
                                prices.append(float(str((o or {}).get(k)).replace(",", ".")))
                                break
                            except (TypeError, ValueError, AttributeError):
                                pass
                    img = d.get("image")
                    img = (img[0] if isinstance(img, list) and img else img)
                    img = img.get("url") if isinstance(img, dict) else img
                    paid = [x for x in prices if x > 0]
                    found.append({"name": html.unescape(str(d.get("name") or "")), "start": str(d.get("startDate") or ""),
                                  "price": min(paid) if paid else None,
                                  "free": (not paid) and (d.get("isAccessibleForFree") in (True, "true", "True") or (prices and max(prices) == 0)),
                                  "description": re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", str(d.get("description") or "")))).strip()[:500],
                                  "image": img if isinstance(img, str) and img.startswith("http") else None})
    return found


AI_PAGE_PROMPT = """Voici le texte d'une page web (billetterie ou site d'une salle). Pour l'événement « {title} » du {day},
réponds UNIQUEMENT par un objet JSON :
{{"price_from": le prix le moins cher en euros (nombre, prévente comprise) ou null,
  "free": true si l'entrée est gratuite, sinon false, ou null si la page ne le dit pas,
  "summary": 2 phrases factuelles en français (280 caractères maximum) qui disent ce qu'on va voir ou faire, ou null,
  "time": l'heure de début "HH:MM" ou null}}
Ne devine rien : mets null si l'information n'est pas sur la page.

PAGE :
{text}"""


def enrich_from_pages(events, limit=300, ai_limit=25):
    """Complète prix, description, photo et heure à partir de la page de l'événement (gardée 14 jours).
    D'abord les données structurées (gratuit) ; sinon l'IA lit la page, au plus ai_limit pages par passage, Liège d'abord."""
    fetched = asked = 0
    use_ai = bool(os.environ.get("ANTHROPIC_API_KEY"))
    regular = {s["name"] for s in json.loads((HERE / "sources.json").read_text())["pages"] if s.get("regular")}
    for e in sorted(events, key=lambda x: _km([x["lat"], x["lon"]], CENTER)):
        if e.get("source") in regular:    # déjà complété sur sa page, sans IA ni visites en plus (read_regular)
            continue
        link = e.get("url") or e.get("page_url")
        known_price = e.get("price_from") is not None or e.get("free")
        if not link or SKIP_PAGES.match(link) or (known_price and e.get("image") and len(e.get("summary") or "") >= 120):
            continue
        info, page = _pages_info.get(link), None
        if not info or (date.today() - date.fromisoformat(info["t"])).days > 14:
            if fetched >= limit:
                continue
            fetched += 1
            try:
                page = fetch(link, timeout=15)
            except Exception:
                continue
            og = best_image(page, link)
            info = {"t": date.today().isoformat(), "ld": _jsonld_events(page), "og": og if og and is_image(og) else None, "ai": {}}
            _pages_info[link] = info
        # l'événement de la page qui correspond (même jour, ou titre proche) ; s'il n'y en a qu'un, c'est lui
        mine, cands = _plain_tokens(e["title"]), info["ld"]
        match = next((c for c in cands if c["start"][:10] == e["start"][:10] and (mine & _plain_tokens(c["name"]) or len(cands) == 1)), None)
        if match is None and len(cands) == 1 and mine & _plain_tokens(cands[0]["name"]):
            match = cands[0]
        if match:
            if not known_price and match["price"] is not None:
                e["price_from"], e["free"] = match["price"], False
            elif not known_price and match["free"]:
                e["free"], e["price_from"] = True, None
            if len(match["description"]) > len(e.get("summary") or "") and len(match["description"]) >= 60:
                e["summary"] = match["description"][:300]
            if not e.get("image") and match["image"]:
                e["image"] = match["image"].replace("http://", "https://", 1)
            t = re.match(r"(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})", match["start"])
            if t and t[1] == e["start"][:10] and e["start"][11:16] == "00:00" and t[2] != "00:00":
                e["start"] = f"{t[1]}T{t[2]}:00"          # l'heure, quand on ne l'avait pas
        # toujours pas de prix : l'IA lit la page (une seule fois par événement)
        key = f"{e['title']}|{e['start'][:10]}"
        ai = info.setdefault("ai", {})
        if use_ai and key not in ai and asked < ai_limit and e.get("price_from") is None and not e.get("free"):
            try:
                page = page or fetch(link, timeout=15)
                asked += 1
                answer = call_claude(AI_PAGE_PROMPT.format(title=e["title"], day=e["start"][:10], text=to_text(page, link, limit=12000)))
                got = json.loads(answer[answer.index("{"):answer.rindex("}") + 1])
                ai[key] = {k: got.get(k) for k in ("price_from", "free", "summary", "time")}
            except Exception:
                ai[key] = {}
        got = ai.get(key) or {}
        if e.get("price_from") is None and not e.get("free"):
            if isinstance(got.get("price_from"), (int, float)) and got["price_from"] > 0:
                e["price_from"], e["free"] = float(got["price_from"]), False
            elif got.get("free") is True:
                e["free"], e["price_from"] = True, None
        if isinstance(got.get("summary"), str) and len(got["summary"]) > len(e.get("summary") or "") and len(got["summary"]) >= 60:
            e["summary"] = got["summary"][:300]
        if isinstance(got.get("time"), str) and re.fullmatch(r"\d{2}:\d{2}", got["time"]) and e["start"][11:16] == "00:00":
            e["start"] = f"{e['start'][:10]}T{got['time']}:00"
        if not e.get("image") and info.get("og"):
            e["image"] = info["og"]
    PAGES_INFO.write_text(json.dumps(_pages_info, ensure_ascii=False), encoding="utf-8")
    REPORT.append({"source": "Pages des billetteries", "ok": True, "pages_lues": fetched, "pages_lues_par_ia": asked})


def _richness(e):
    """Pour choisir la meilleure fiche entre deux doublons."""
    return (e.get("source") == "manuel", bool(e.get("image")), e.get("price_from") is not None or bool(e.get("free")),
            len(e.get("summary") or ""), bool(e.get("url")))


def _same_event(a, b):
    ta, tb = _plain_tokens(a["title"]), _plain_tokens(b["title"])
    if not ta or not tb:
        return False
    km = _km([a["lat"], a["lon"]], [b["lat"], b["lon"]])
    if a["start"] == b["start"] and km < 1 and all("forum" in (x.get("venue") or "").lower() for x in (a, b)):
        return True                       # le Forum n'a qu'une grande salle : même heure = même spectacle, même si le titre diffère
    if ta == tb:
        return km < 2
    if (ta <= tb or tb <= ta) and min(len(ta), len(tb)) >= 2:
        return km < 1                     # « Brocanterie Brabanthal » et « Brocanterie Brabanthal Leuven »
    return len(ta & tb) / len(ta | tb) >= 0.7 and km < 0.5


def merge_duplicates(events):
    """Même jour, même endroit, titre presque identique : une seule fiche, la plus complète, enrichie de l'autre."""
    out, by_day, merged = [], {}, 0
    for e in events:
        day = by_day.setdefault(e["start"][:10], [])
        twin = next((o for o in day if _same_event(o, e)), None)
        if twin is None:
            day.append(e)
            out.append(e)
            continue
        merged += 1
        best, other = (e, twin) if _richness(e) > _richness(twin) else (twin, e)
        if other["id"].startswith("web-le-forum"):      # le titre français du site, pas celui de la billetterie (« Swan Lake »)
            best["title"] = other["title"]
        for k in ("image", "image_credit", "url", "page_url", "end"):
            if not best.get(k) and other.get(k):
                best[k] = other[k]
        if best.get("price_from") is None and not best.get("free"):
            best["price_from"], best["free"] = other.get("price_from"), other.get("free")
        if len(other.get("summary") or "") > len(best.get("summary") or ""):
            best["summary"] = other["summary"]
        if best is e:                     # la nouvelle fiche remplace l'ancienne, à la même place
            out[out.index(twin)] = e
            day[day.index(twin)] = e
    REPORT.append({"source": "Doublons fusionnés", "ok": True, "fusionnes": merged})
    return out


# ============================================================ assemblage
# ============================================================ Ticketmaster (clé gardée côté robot, jamais dans l'app)
TM_HUBS = [("Liège", 50.6326, 5.5797), ("Bruxelles", 50.8503, 4.3517), ("Namur", 50.4674, 4.8720),
           ("Charleroi", 50.4108, 4.4446), ("Gand", 51.0543, 3.7174), ("Anvers", 51.2194, 4.4025), ("Arlon", 49.6833, 5.8167)]   # Belgique d'abord ; d'autres pays quand on les développera
TM_SEGMENTS = ["Music", "Sports", "Arts & Theatre", "Miscellaneous"]


def _tm_category(segment, genre):
    g, s = genre.lower(), segment.lower()
    has = lambda *w: any(x in g for x in w)
    if has("motor", "racing"):
        return "motorsport"
    if s == "music":
        if has("festival"):
            return "festival"
        return "party" if has("dance", "electronic", "club", "dj") else "concert"
    if s == "sports":
        return "sport"
    if s == "film":
        return "cinema"
    if s == "arts & theatre":
        return "expo" if has("fine art", "museum", "exhibit", "photograph") else "theatre"
    if has("fair", "fête"):
        return "fair"
    if has("festival"):
        return "festival"
    if has("family", "children", "kids"):
        return "family"
    if has("gaming", "esport", "comic", "convention"):
        return "geek"
    if has("lecture", "seminar", "talk", "conference"):
        return "talks"
    return "culture"


def ticketmaster():
    key = (os.environ.get("TICKETMASTER_KEY") or "").strip()   # un copier-coller ajoute parfois un saut de ligne
    if not key:
        raise RuntimeError("TICKETMASTER_KEY absente")
    found, errors, answered = {}, [], 0
    for city, lat, lon in TM_HUBS:
        for seg in TM_SEGMENTS:
            url = ("https://app.ticketmaster.com/discovery/v2/events.json?apikey=" + quote(key) +
                   f"&latlong={lat},{lon}&radius=60&unit=km&countryCode=BE&size=100&sort=date,asc&locale=*&classificationName={quote(seg)}")  # Belgique seulement : le rayon déborde sur la France, le Luxembourg, etc.
            raw = subprocess.run(["curl", "-s", "--max-time", "30", url], capture_output=True, text=True).stdout
            time.sleep(0.4)
            try:
                data = json.loads(raw)
            except Exception:
                errors.append(f"réponse illisible : {raw[:120]!r}")
                continue
            # Ticketmaster répond par {"fault": {...}} ou {"errors": [...]} quand il refuse (clé invalide, limite atteinte…)
            fault = (data.get("fault") or {}).get("faultstring") or "; ".join(e.get("detail") or e.get("code") or "" for e in data.get("errors") or [])
            if fault:
                errors.append(fault)
                continue
            answered += 1
            items = data.get("_embedded", {}).get("events", [])
            for it in items:
                try:
                    venue = it["_embedded"]["venues"][0]
                    la, lo = float(venue["location"]["latitude"]), float(venue["location"]["longitude"])
                    start = it["dates"]["start"].get("dateTime") or (it["dates"]["start"]["localDate"] + "T20:00:00Z")
                    sd = datetime.fromisoformat(start.replace("Z", "+00:00")).astimezone(ZoneInfo("Europe/Brussels")).replace(tzinfo=None)
                except Exception:
                    continue
                if sd.date() < TODAY:
                    continue
                cl = (it.get("classifications") or [{}])[0]
                imgs = sorted(it.get("images") or [], key=lambda i: i.get("width") or 0)
                big = [i for i in imgs if (i.get("width") or 0) >= 640]
                img = (next((i for i in big if i.get("ratio") == "16_9"), None) or (big[0] if big else None) or (imgs[-1] if imgs else {})).get("url")
                prices = [p["min"] for p in it.get("priceRanges") or [] if p.get("min") is not None]
                title = it["name"].strip()
                base = title.split(" - ")[0].strip()
                k = (re.sub(r"\W+", "", base.lower()), (venue.get("name") or "").lower())
                ev = {
                    "id": "tm-" + it["id"], "title": base, "category": _tm_category((cl.get("segment") or {}).get("name", ""), (cl.get("genre") or {}).get("name", "")),
                    "venue": venue.get("name") or city, "city": (venue.get("city") or {}).get("name") or city, "lat": la, "lon": lo,
                    "start": sd.isoformat(timespec="seconds"), "end": sd.isoformat(timespec="seconds"),
                    "image": img, "url": it.get("url"), "summary": (it.get("info") or it.get("pleaseNote") or "")[:300],
                    "price_from": min(prices) if prices else None, "free": None, "audience": [], "tags": [], "source": "Ticketmaster",
                }
                if k in found:                       # même spectacle sur plusieurs dates : une seule fiche, « jusqu'au » la dernière
                    first = found[k]
                    if ev["start"] < first["start"]:
                        ev["end"] = max(first["end"], ev["end"]); found[k] = ev
                    else:
                        first["end"] = max(first["end"], ev["end"])
                else:
                    found[k] = ev
    if errors:
        why = " | ".join(sorted(set(errors)))
        if not answered:                     # toutes les requêtes refusées : on le dit clairement au lieu de « 0 événements »
            raise RuntimeError(f"Ticketmaster refuse toutes les requêtes : {why}")
        print(f"Ticketmaster : {len(errors)} requêtes refusées ({why})", file=sys.stderr)
    return list(found.values())


SPONSORS_FILE = HERE / "sponsors.json"


def apply_sponsors(events):
    """Événements mis en avant par les organisateurs : l'app les affiche en tête avec l'étiquette « Sponsorisé »."""
    try:
        sponsors = json.loads(SPONSORS_FILE.read_text(encoding="utf-8"))["sponsors"]
    except FileNotFoundError:
        return
    ids = {s["id"] for s in sponsors if s.get("jusqu_au", "9999-12-31") >= TODAY.isoformat()}
    n = 0
    for e in events:
        if e["id"] in ids:
            e["sponsored"] = True
            n += 1
    print(f"Sponsorisés: {n} (sur {len(ids)} en cours dans sponsors.json)")


def main():
    events = []
    for name, fn in [("Spa-Francorchamps", spa), ("Manuel", manual), ("Pages web (IA)", pages), ("Agendas WordPress", wordpress_agendas), ("Dépôt", inbox), ("Propositions de l'app", submissions), ("Facebook (service tiers)", facebook), ("Ticketmaster", ticketmaster)]:
        try:
            got = fn()
            print(f"{name}: {len(got)} événements")
            events += got
        except Exception as ex:
            print(f"{name}: ÉCHEC ({ex})", file=sys.stderr)
    seen, uniq = set(), []
    for e in sorted(events, key=lambda x: x["start"]):
        k = (re.sub(r"\W+", "", e["title"].lower()), e["start"][:10])
        if k not in seen:
            seen.add(k)
            uniq.append(e)
    uniq = merge_duplicates(uniq)
    try:
        old = {e["id"]: e for e in json.loads(OUT.read_text())["events"]
               if e.get("image") and not FB_FAKE_IMG.search(e["image"]) and "wikimedia.org" not in e["image"]}
        for e in uniq:                  # on ne reprend que les vraies affiches : les photos libres sont revérifiées
            prev = old.get(e["id"])
            if not e.get("image") and prev:
                e["image"] = prev["image"]
    except Exception:
        pass
    for e in uniq:
        if FB_FAKE_IMG.search(e.get("image") or ""):
            e["image"] = None
        elif re.search(r"\.fbcdn\.net/", e.get("image") or ""):
            _fb_rehost(e)           # adresse Facebook signée, qui expire : on en garde une copie, ou rien si elle a expiré
        # événement relevé par l'extension : si le service tiers a déjà copié son affiche, on la reprend
        for name in (f"fb-{e['id'][4:]}.jpg", f"{e['id']}.jpg") if e["id"].startswith("fbx-") and not e.get("image") else ():
            if (POSTERS / name).exists():
                e["image"] = RAW_BASE + name
                break
    enrich_from_pages(uniq, limit=300)              # prix, description, photo, heure ; ~0,5 s par page, gardé 14 jours
    for e in uniq:              # sinon : photo libre du lieu précis, ou rien (l'app montre la photo vérifiée de la catégorie)
        if not e.get("image"):
            got = venue_photo(e.get("venue"), e.get("city", ""))
            if got:
                e["image"], e["image_credit"] = got
    try:
        build_places()
    except Exception as ex:
        print(f"Lieux : ÉCHEC ({ex}), on garde la liste précédente", file=sys.stderr)
    (HERE / "rapport.json").write_text(json.dumps(
        {"genere": datetime.now().isoformat(timespec="seconds"), "sources": REPORT,
         "avec_image": sum(1 for e in uniq if e.get("image")), "total": len(uniq)},
        ensure_ascii=False, indent=2), encoding="utf-8")
    # fallback_images.json (photos de catégorie) est choisi et vérifié à l'œil : le robot n'y touche plus
    apply_sponsors(uniq)
    OUT.write_text(json.dumps({"generated": datetime.now().isoformat(timespec="seconds"), "events": uniq},
                              ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"écrit : {OUT.name}, {len(uniq)} événements")


if __name__ == "__main__":
    if "--ack" in sys.argv:
        acknowledge()
    else:
        main()
