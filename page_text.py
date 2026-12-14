"""Transforme une page web en texte lisible par une IA : texte + liens + images utiles."""
import html, re, subprocess
from urllib.parse import urljoin


FETCH_MAX_OCTETS = 10_000_000     # une page d'agenda fait moins de 3 Mo ; au-delà, c'est une erreur ou une attaque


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
