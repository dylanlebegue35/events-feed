"""Transforme une page web en texte lisible par une IA : texte + liens + images utiles."""
import html, re, subprocess, time
from urllib.parse import urljoin, urlsplit

# Secondes à attendre entre deux visites d'un même site. Botanique : c'est son robots.txt qui le demande (Crawl-delay: 10).
WAIT_BETWEEN_VISITS = {"botanique.be": 10, "abconcerts.be": 1, "trixonline.be": 1}
_last_visit = {}


def fetch(url, timeout=30):
    host = (urlsplit(url).hostname or "").removeprefix("www.")
    if host in WAIT_BETWEEN_VISITS:
        if host in _last_visit:
            time.sleep(max(0, _last_visit[host] + WAIT_BETWEEN_VISITS[host] - time.monotonic()))
        _last_visit[host] = time.monotonic()
    r = subprocess.run(["curl", "-sL", "--max-time", str(timeout), "-A",
                        "Mozilla/5.0 (compatible; StudioAppsBot/1.0; +events-feed)", "--", url], capture_output=True)
    if r.returncode != 0:
        raise RuntimeError(f"curl {r.returncode} pour {url}")
    return r.stdout.decode("utf-8", errors="ignore")


def fetch_all(url, max_pages=60):
    """Toutes les pages d'un agenda, en suivant le lien « page suivante » (rel="next"). Seulement si le site l'autorise."""
    pages = []
    while url and len(pages) < max_pages:
        pages.append(fetch(url))
        tag = re.search(r'<a\b[^>]*\brel="next"[^>]*>', pages[-1])
        href = re.search(r'href="([^"]+)"', tag.group(0)) if tag else None
        url = urljoin(url, html.unescape(href.group(1))) if href else None
    return pages


def to_text(page, base, limit=60000):
    page = re.sub(r"<(script|style|noscript|svg|nav|footer|header)\b.*?</\1>", " ", page, flags=re.S | re.I)
    og = re.search(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)', page, re.I)
    # garde les liens et images sous forme [texte](url) / ![](url)
    page = re.sub(r'<img[^>]+(?:data-src|src)=["\']([^"\']+)["\'][^>]*>',
                  lambda m: f" ![img]({urljoin(base, m.group(1))}) ", page, flags=re.I)
    page = re.sub(r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',
                  lambda m: f" [{re.sub('<[^>]+>', ' ', m.group(2)).strip()}]({urljoin(base, m.group(1))}) ",
                  page, flags=re.S | re.I)
    text = html.unescape(re.sub(r"<[^>]+>", "\n", page))
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text).strip()
    head = f"[image principale de la page : {urljoin(base, og.group(1))}]\n" if og else ""
    return (head + text)[:limit]
