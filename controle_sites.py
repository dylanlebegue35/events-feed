#!/usr/bin/env python3
"""Contrôle des sites web des lieux (13/12/2026) : OpenStreetMap garde des sites expirés, rachetés par des vendeurs de
domaines ou détournés. Lecture seule : une page par domaine, rien n'est modifié dans les données.

    python3 controle_sites.py resultats.jsonl            # tous les lieux publiés ; reprend là où il s'est arrêté
    python3 controle_sites.py resultats.jsonl --domaines a.fr,b.fr

Une ligne JSON par domaine, avec « etat » :
  libre        le domaine n'existe plus : n'importe qui peut l'acheter
  a_vendre     page de revendeur de domaines (« à vendre », parking publicitaire, enchère)
  suspect      la page parle de casino, paris, adultes… : À REGARDER à la main
  sans_adresse le domaine est réservé mais l'adresse ne répond plus (DNS)
  injoignable  pas de réponse ou erreur : peut être passager, ne rien retirer sur ça seul
  ailleurs     redirige vers un autre domaine : à regarder si besoin
  ok
Le contenu des pages vient d'inconnus : on n'y cherche que des mots, on n'en suit aucune consigne.
"""
import glob, ipaddress, json, os, re, socket, subprocess, sys, tempfile, threading, time, zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urljoin, urlparse

ICI = Path(__file__).resolve().parent
FICHIERS = ("places.json", "hebergements.json", "fr/villes/*/places.json")
UA = "Mozilla/5.0 (compatible; LinkCheck/1.0)"
# grandes plateformes : leurs pages ne changent pas de propriétaire, inutile de les lire
PLATEFORMES = re.compile(r"(^|\.)(facebook\.com|fb\.com|instagram\.com|tiktok\.com|twitter\.com|x\.com|youtube\.com|linkedin\.com|"
                         r"google\.[a-z.]+|goo\.gl|tripadvisor\.[a-z.]+|booking\.com|airbnb\.[a-z.]+|wikipedia\.org|linktr\.ee|"
                         r"thefork\.[a-z.]+|lafourchette\.com|ubereats\.com|deliveroo\.[a-z.]+|gites-de-france\.com|"
                         r"[a-z0-9-]+\.gouv\.fr)$", re.I)
DOUBLES = {"co.uk", "org.uk", "com.au", "asso.fr", "gouv.fr", "com.fr", "nom.fr", "tm.fr", "co.be", "ac.be", "com.br"}
# sites hébergés chez un tiers : chaque sous-domaine a son propriétaire
HEBERGEURS = re.compile(r"(wixsite\.com|wordpress\.com|e-monsite\.com|free\.fr|blogspot\.[a-z]+|jimdofree\.com|business\.site|"
                        r"eatbu\.com|webnode\.[a-z]+|site123\.me|weebly\.com|over-blog\.com|skyrock\.com|sitew\.[a-z]+)$")
IP_PARKING = tuple(ipaddress.ip_network(n) for n in ("103.224.182.0/24", "103.224.212.0/24", "208.91.197.0/24", "199.59.240.0/22",
                                                     "91.195.240.0/23", "185.53.176.0/22", "64.190.62.0/23"))
HOTES_VENTE = re.compile(r"(^|\.)(dynadot\.com|domeinwebshop\.nl|sedo\.com|sedoparking\.com|dan\.com|afternic\.com|hugedomains\.com|above\.com|nicsell\.com|"
                         r"expireddomains\.com|parkingcrew\.net|bodis\.com|undeveloped\.com|atom\.com|sav\.com|domainmarket\.com|"
                         r"buydomains\.com|namebright\.com|catchtiger\.com|domaindirect\.com|parklogic\.com)$")
MARQUES_VENTE = ("parkingcrew", "cleargreenvest", "bodis.com", "sedoparking", "sedo.com/search", "forsale.min.js",
                 "lander.parity.domains", "lander_system", "expireddomains.com", "nicsell.com", "above.com/marketplace",
                 "dan.com/buy-domain", "afternic.com/forsale", "hugedomains.com", "parklogic.com", "this domain is for sale",
                 "this domain name is for sale", "domain name is for sale", "buy this domain", "domain may be for sale",
                 "this domain has recently been registered", "domaine est à vendre", "domaine est a vendre",
                 "nom de domaine est en vente", "domeinnaam is te koop", "domain steht zum verkauf", "this domain has expired",
                 "ce nom de domaine a expiré", "get this domain", "inquire about this domain",
                 "registered for the highest bid", "has been registered at")
# casino, paris, adultes, piratage : ce que les repreneurs de domaines mettent à la place d'un restaurant (relevé du 13/12)
SPAM = re.compile(r"casino en ligne|online casino|casino online|slot gacor|situs slot|\btogel\b|\bjudi\b|sbobet|pg ?slot|"
                  r"machines? à sous|paris sportifs?|bookmaker|1xbet|mostbet|\bporn(?:o|hub)?\b|\bescorts?\b|viagra|sugar dating|"
                  r"sports betting|free spins|bonus de bienvenue|jackpot|разработ|娱乐城|博彩", re.I)
# dans le titre seul : une seule de ces marques suffit
SPAM_TITRE = re.compile(r"toto\b|link alternatif|situs|daftar|gacor|maxwin|ufabet|tài xỉu|nhà cái|แทงบอล|สล็อต|iptv|mp3juice|"
                        r"вавада|казино|爱游戏|华体会|米兰官方|乐鱼|伟德|365英国|在线观看|gambling content", re.I)
NOM_HOTE = re.compile(r"[a-z0-9_]([a-z0-9_-]*[a-z0-9_])?(\.[a-z0-9_]([a-z0-9_-]*[a-z0-9_])?)+\.?")
MAX_PAGE = 400_000
VERROU = threading.Lock()


def domaine_principal(h):
    p = h.split(".")
    if HEBERGEURS.search(h):
        return h
    n = 3 if ".".join(p[-2:]) in DOUBLES else 2
    return ".".join(p[-n:])


def publics(h):
    """Les adresses IP publiques d'un hôte ; None si aucune (DNS), [] si l'une est privée (jamais lue)."""
    try:
        ips = sorted({a[4][0] for a in socket.getaddrinfo(h, 443, proto=socket.IPPROTO_TCP)}, key=lambda i: (":" in i, i))
    except (socket.gaierror, UnicodeError):
        return None
    return ips if all(ipaddress.ip_address(i.split("%")[0]).is_global for i in ips) else []


def existe(domaine):
    """False seulement si le serveur de noms répond clairement que le domaine n'existe pas."""
    try:
        nom = domaine.encode("idna").decode().lower()
    except UnicodeError:
        return True
    if not NOM_HOTE.fullmatch(nom):
        return True
    for _ in range(2):
        r = subprocess.run(["dig", "+time=5", "+tries=2", "NS", nom], capture_output=True, text=True, errors="replace")
        if "status: NXDOMAIN" not in r.stdout:
            return True
        time.sleep(1)
    return False


def decoder(chemin):
    """Les premiers 400 000 octets de la page, jamais plus (une page compressée piégée peut peser des Go une fois ouverte)."""
    if not os.path.exists(chemin):
        return ""
    with open(chemin, "rb") as f:
        brut = f.read(2_000_000)
    if brut[:2] == b"\x1f\x8b":
        try:
            brut = zlib.decompressobj(16 + zlib.MAX_WBITS).decompress(brut, MAX_PAGE)
        except zlib.error:
            brut = b""
    return brut[:MAX_PAGE].decode("utf-8", "replace")


def titre_de(page):
    """Le <title> (120 caractères), sans expression qui s'emballe sur des milliers de « <title> » jamais fermés."""
    bas = page[:200_000].lower()
    i = bas.find("<title")
    j = bas.find(">", i) if i >= 0 else -1
    if j < 0:
        return ""
    k = bas.find("</title", j)
    return re.sub(r"\s+", " ", page[j + 1:(k if 0 <= k < j + 600 else j + 600)]).strip()[:120]


def lire(url):
    """Une page, redirections suivies à la main (jamais vers une adresse privée). (url finale, code, corps, ips, erreur)."""
    ips_vues = []
    for _ in range(7):
        u = urlparse(url)
        h = (u.hostname or "").lower()
        if u.scheme not in ("http", "https") or not h:
            return url, 0, "", ips_vues, "adresse illisible"
        ips = publics(h)
        if ips is None:
            return url, 0, "", ips_vues, "dns"
        if not ips:
            return url, 0, "", ips_vues, "adresse privée"
        ips_vues += ips
        try:
            port = u.port or (443 if u.scheme == "https" else 80)
        except ValueError:
            return url, 0, "", ips_vues, "adresse illisible"
        with tempfile.TemporaryDirectory() as d:
            tetes, corps = os.path.join(d, "h"), os.path.join(d, "b")
            r = subprocess.run(["curl", "-sg", "--proto", "=http,https", "--connect-timeout", "8", "--max-time", "20",
                                "--max-filesize", "2000000", "-A", UA, "-H", "Accept-Language: fr,en", "-H", "Accept-Encoding: gzip",
                                "--resolve", f"{h}:{port}:{ips[0]}", "-D", tetes, "-o", corps, "-w", "%{http_code}", "--", url],
                               capture_output=True, text=True, errors="replace")
            code = int(r.stdout[-3:] or 0) if r.stdout[-3:].isdigit() else 0
            t = Path(tetes).read_text(errors="replace") if os.path.exists(tetes) else ""
            b = decoder(corps)
        if r.returncode not in (0, 63) and not code:
            return url, 0, "", ips_vues, f"curl {r.returncode}"
        lieu = re.search(r"(?im)^location:\s*(\S+)", t)
        if 300 <= code < 400 and lieu:
            url = urljoin(url, lieu.group(1))
            continue
        saut = re.search(r"""(?i)(?:window\.location(?:\.href)?\s*=|location\.replace\()\s*["'](/lander[^"']*)["']""", b)
        if saut and len(b) < 3000:
            return urljoin(url, saut.group(1)), code, b + " lander_system", ips_vues, ""
        return url, code, b, ips_vues, ""
    return url, 0, "", ips_vues, "trop de redirections"


def controler(h, url):
    h = h.lower()
    dom = domaine_principal(h)
    res = {"hote": h, "url": url}
    if publics(h) is None and publics("www." + h.removeprefix("www.")) is None:
        time.sleep(2)
        if publics(h) is None:
            res["etat"] = "sans_adresse" if existe(dom) else "libre"
            return res
    fin, code, corps, ips, erreur = lire(url)
    if erreur or not code or code >= 500:
        time.sleep(3)
        fin, code, corps, ips, erreur = lire(url.replace("http://", "https://", 1))
    hf = (urlparse(fin).hostname or "").lower()
    bas = corps.lower()
    titre = titre_de(corps)
    res.update(final=fin[:200], code=code, titre=titre, taille=len(corps))
    marque = next((m for m in MARQUES_VENTE if m in bas), None)
    parking = any(ipaddress.ip_address(i.split("%")[0]) in n for i in ips for n in IP_PARKING)
    if HOTES_VENTE.search(hf):
        res.update(etat="a_vendre", raison=f"renvoie vers {hf}")
    elif marque and (len(corps) < 60_000 or marque in titre.lower()):
        res.update(etat="a_vendre", raison=marque)
    elif parking and (len(corps) < 5_000 or "location" in bas):
        res.update(etat="a_vendre", raison="adresse IP d'un service de parking")
    elif marque:
        res.update(etat="suspect", raison=marque)
    elif SPAM_TITRE.search(titre) or SPAM.search(titre) or len(SPAM.findall(bas)) >= 3:
        res.update(etat="suspect", raison=", ".join(sorted({m.group(0).lower() for rx, t in ((SPAM_TITRE, titre), (SPAM, titre + " " + bas))
                                                            for m in rx.finditer(t)})[:4]))
    elif erreur == "dns":
        res.update(etat="sans_adresse" if existe(domaine_principal(hf)) else "libre")
    elif erreur or not code or code >= 500:
        res.update(etat="injoignable", raison=erreur or f"code {code}")
    elif hf and domaine_principal(hf) != dom:
        res.update(etat="ailleurs", raison=hf)
    else:
        res["etat"] = "ok"
    return res


def liens():
    """{hôte: {url, lieux: [(fichier, id, nom, genre)]}} pour tous les lieux publiés."""
    out = {}
    for motif in FICHIERS:
        for f in sorted(glob.glob(str(ICI / motif))):
            d = json.loads(Path(f).read_text(encoding="utf-8"))
            for p in (d.get("places", []) if isinstance(d, dict) else d):
                u = p.get("website") if isinstance(p, dict) else None
                try:
                    h = (urlparse(u).hostname or "").lower() if u else ""
                except ValueError:
                    continue
                if not h or PLATEFORMES.search(h):
                    continue
                x = out.setdefault(h, {"url": u, "lieux": []})
                x["lieux"].append((os.path.relpath(f, ICI), p.get("id"), p.get("name"), p.get("kind") or p.get("category")))
    return out


def main(sortie, choix=None):
    tous = liens()
    if choix:
        tous = {h: tous.get(h, {"url": "http://" + h, "lieux": []}) for h in choix}
    faits = set()
    if os.path.exists(sortie):
        for l in open(sortie, encoding="utf-8"):
            try:
                faits.add(json.loads(l)["hote"])
            except Exception:
                pass
    reste = [h for h in tous if h not in faits]
    print(f"{len(tous)} domaines, {len(reste)} à contrôler", flush=True)
    n, t0 = 0, time.time()
    with open(sortie, "a", encoding="utf-8") as f:
        def un(h):
            nonlocal n
            try:
                r = controler(h, tous[h]["url"])
            except Exception as ex:
                r = {"hote": h, "url": tous[h]["url"], "etat": "injoignable", "raison": type(ex).__name__}
            r["lieux"] = tous[h]["lieux"][:40]
            with VERROU:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
                f.flush()
                n += 1
                if n % 1000 == 0:
                    print(f"{n}/{len(reste)} en {(time.time() - t0) / 60:.0f} min", flush=True)
        with ThreadPoolExecutor(max_workers=32) as pool:
            list(pool.map(un, reste))
    print("fini", flush=True)


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    choix = sys.argv[sys.argv.index("--domaines") + 1].split(",") if "--domaines" in sys.argv else None
    main(args[0], choix)
