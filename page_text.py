"""Transforme une page web en texte lisible par une IA : texte + liens + images utiles."""
import html, re, subprocess, time
from urllib.parse import urljoin, urlsplit

# Secondes à attendre entre deux visites d'un même site. Botanique : c'est son robots.txt qui le demande (Crawl-delay: 10).
WAIT_BETWEEN_VISITS = {"botanique.be": 10, "abconcerts.be": 1, "trixonline.be": 1}
_last_visit = {}


FETCH_MAX_OCTETS = 10_000_000     # une page d'agenda fait moins de 3 Mo ; au-delà, c'est une erreur ou une attaque


# Secondes à attendre entre deux visites d'un même site. Botanique : c'est son robots.txt qui le demande (Crawl-delay: 10).
WAIT_BETWEEN_VISITS = {"botanique.be": 10, "abconcerts.be": 1, "trixonline.be": 1}
_last_visit = {}


def hote_public(url):
    """Le nom de domaine pointe-t-il vers Internet (jamais la machine du robot ni son réseau interne) ?"""
    import ipaddress, socket
    from urllib.parse import urlsplit
    try:
        infos = socket.getaddrinfo(urlsplit(url).hostname, 443, proto=socket.IPPROTO_TCP)
        ips = {ipaddress.ip_address(i[4][0].split("%")[0]) for i in infos}
    except (OSError, ValueError, UnicodeError, TypeError):
        return False
    return bool(ips) and all(ip.is_global for ip in ips)


def fetch(url, timeout=30, max_octets=None):
    """Texte d'une page (http ou https). Revue adverse du 14/12, point 4 : sans limite, un site piraté envoyait 315 Mo
    en 0,7 s et le robot montait à 1 Go de mémoire (plusieurs Go en 25 s : passage entier perdu). La réponse est coupée
    au-delà de FETCH_MAX_OCTETS (erreur : la source est traitée comme en panne), jamais d'adresse interne, de protocole
    autre que http(s) ni de « [1-9999] » développé par curl (-g)."""
    limite = int(max_octets or FETCH_MAX_OCTETS)
    if not str(url).startswith(("http://", "https://")) or not hote_public(url):
        raise RuntimeError(f"adresse refusée : {url}")
    host = (urlsplit(url).hostname or "").removeprefix("www.")
    if host in WAIT_BETWEEN_VISITS:
        if host in _last_visit:
            time.sleep(max(0, _last_visit[host] + WAIT_BETWEEN_VISITS[host] - time.monotonic()))
        _last_visit[host] = time.monotonic()
    p = subprocess.Popen(["curl", "-sLg", "--proto", "=http,https", "--proto-redir", "=http,https", "--max-redirs", "5",
                          "--connect-timeout", "10", "--max-time", str(timeout), "--max-filesize", str(limite), "-A",
                          "Mozilla/5.0 (compatible; StudioAppsBot/1.0; +events-feed)", "--", url],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        corps = p.stdout.read(limite + 1)
        if len(corps) > limite:
            p.kill()
            raise RuntimeError(f"réponse trop lourde (plus de {limite // 1_000_000} Mo) pour {url}")
        p.wait(timeout=timeout + 5)
    finally:
        if p.poll() is None:
            p.kill()
        p.stdout.close()
        p.wait()
    if p.returncode == 63:
        raise RuntimeError(f"réponse trop lourde (plus de {limite // 1_000_000} Mo) pour {url}")
    if p.returncode != 0:
        raise RuntimeError(f"curl {p.returncode} pour {url}")
    return corps.decode("utf-8", errors="ignore")


BLOCS_SANS_TEXTE = ("script", "style", "noscript", "svg", "nav", "footer", "header")
_OUVRE_BLOC = re.compile(r"<(" + "|".join(BLOCS_SANS_TEXTE) + r")\b", re.I)
_FERME_BLOC = {t: re.compile(r"</" + t + ">", re.I) for t in BLOCS_SANS_TEXTE}
_BALISE_A = re.compile(r"<a[^<>]*>", re.I)
_BALISE_IMG = re.compile(r"<img[^<>]*>", re.I)
_BALISE_META = re.compile(r"<meta[^<>]*", re.I)
_FERME_LIEN = re.compile(r"</a>", re.I)


def _joindre(base, lien):
    """urljoin, sans jamais planter : une adresse impossible (« http://[x ») ferait tomber toute la page."""
    try:
        return urljoin(base, lien)
    except ValueError:
        return ""


def _attribut(balise, nom):
    """Valeur du dernier attribut « nom » d'une balise (comme l'ancienne regex gourmande), sinon None.
    Cherché dans la seule balise, déjà coupée au premier « < » ou « > » : jamais au-delà."""
    vals = re.findall(r"(?:" + nom + r')=["\']([^"\'<>]+)["\']', balise[2:], re.I)
    return vals[-1] if vals else None


def _sans_blocs(page):
    """Retire <script>…</script>, <nav>…</nav>… en un seul passage. Revue du 15/12 : la regex « <nav\\b.*?</nav> »
    relisait toute la page à chaque « <nav » jamais fermé (80 Ko piégés : 5 s, 1 Mo : plusieurs minutes, 10 Mo : des
    heures, robot bloqué sans que le délai de curl n'y puisse rien). Comme avant, un bloc jamais fermé reste dans le texte."""
    out, i, sans_fin = [], 0, set()
    while True:
        m = _OUVRE_BLOC.search(page, i)
        if not m:
            out.append(page[i:])
            return "".join(out)
        t = m.group(1).lower()
        f = None if t in sans_fin else _FERME_BLOC[t].search(page, m.end())
        if not f:                       # jamais fermé : plus la peine de chercher la fin de ce bloc-là
            sans_fin.add(t)
            out.append(page[i:m.end()])
            i = m.end()
            continue
        out.append(page[i:m.start()] + " ")
        i = f.end()


def _liens(page, base):
    """[texte](url) pour chaque lien, en un seul passage (même raison : « (.*?)</a> » relisait la page à chaque lien)."""
    out, i, pos = [], 0, 0
    while True:
        m = _BALISE_A.search(page, pos)
        href = _attribut(m.group(), "href") if m else None
        if m and not href:              # <a> sans lien (ancre…) : laissé tel quel
            pos = m.end()
            continue
        f = _FERME_LIEN.search(page, m.end()) if m else None
        if not f:                       # plus de lien fermé dans la suite de la page
            out.append(page[i:])
            return "".join(out)
        texte = re.sub(r"<[^<>]+>", " ", page[m.end():f.start()]).strip()
        out.append(f"{page[i:m.start()]} [{texte}]({_joindre(base, href)}) ")
        i = pos = f.end()


def _image_principale(page):
    for m in _BALISE_META.finditer(page):
        b = m.group()
        p = re.search(r'property=["\']og:image["\']', b, re.I)
        if p:
            c = re.findall(r'content=["\']([^"\'<>]+)', b[p.end() + 1:], re.I)   # écrit après « property » (comme avant)
            if c:
                return c[-1]
    return None


def _image_en_texte(m, base):
    src = _attribut(m.group(), "data-src|src")
    return f" ![img]({_joindre(base, src)}) " if src else m.group()


TO_TEXT_MAX_HTML = 4_000_000            # au-delà, la page est coupée (la plus grosse page lue, Marché Gare, fait 1,8 Mo)


def fetch_all(url, max_pages=60):
    """Toutes les pages d'un agenda, en suivant le lien « page suivante » (rel="next"). Seulement si le site l'autorise."""
    pages = []
    while url and len(pages) < max_pages:
        pages.append(fetch(url))
        tag = re.search(r'<a\b[^>]*\brel="next"[^>]*>', pages[-1])
        href = re.search(r'href="([^"]+)"', tag.group(0)) if tag else None
        suite = urljoin(url, html.unescape(href.group(1))) if href else None
        url = suite if suite and urlsplit(suite).hostname == urlsplit(url).hostname else None   # jamais hors du site
    return pages


def to_text(page, base, limit=60000):
    """Texte d'une page. Toutes les recherches restent proportionnelles à la taille de la page (revue du 15/12) :
    une balise s'arrête au premier « < » ou « > », jamais au bout d'une page piégée."""
    page = page[:TO_TEXT_MAX_HTML]
    page = _sans_blocs(page)
    og = _image_principale(page)
    # garde les liens et images sous forme [texte](url) / ![](url)
    page = _BALISE_IMG.sub(lambda m: _image_en_texte(m, base), page)
    page = _liens(page, base)
    text = html.unescape(re.sub(r"<[^<>]+>", "\n", page))
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text).strip()
    head = f"[image principale de la page : {_joindre(base, og)}]\n" if og else ""
    return (head + text)[:limit]
