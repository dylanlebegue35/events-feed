#!/usr/bin/env python3
"""QR codes de Vivyo en Python pur (aucune bibliothèque, aucun téléchargement), 15/12/2026.

    from qr_svg import qr_svg, bloc_partage
    qr_svg("https://vivyo.app/lieu/betch")         # → <svg …> autonome, vert foncé #0A3D2A sur blanc
    bloc_partage("https://vivyo.app/lieu/betch")   # → le bloc « Partager cette page » (lien, boutons, QR)

    python3 qr_svg.py https://vivyo.app/pote > pote-qr.svg

Norme ISO 18004 : mode octets (UTF-8), versions 1 à 40, correction L, M, Q ou H, Reed-Solomon, 8 masques.
Le SVG est construit UNIQUEMENT à partir de la matrice de booléens : aucun texte venu d'un événement n'y entre.
Validé par marketing/qr/tester_qr.py (la reconnaissance de QR du Mac relit chaque code).
Une copie identique vit dans events-feed (le robot) ; la même chose en JavaScript dans sorties-worker/worker.js.
"""
import base64
import hashlib
import html
import re

# Tables de la norme (index = version, 0 inutilisé) : codes de correction par bloc et nombre de blocs.
_ECC = {
    "L": [0, 7, 10, 15, 20, 26, 18, 20, 24, 30, 18, 20, 24, 26, 30, 22, 24, 28, 30, 28, 28, 28, 28, 30, 30, 26, 28, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30],
    "M": [0, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26, 30, 22, 22, 24, 24, 28, 28, 26, 26, 26, 26, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28],
    "Q": [0, 13, 22, 18, 26, 18, 24, 18, 22, 20, 24, 28, 26, 24, 20, 30, 24, 28, 28, 26, 30, 28, 30, 30, 30, 30, 28, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30],
    "H": [0, 17, 28, 22, 16, 22, 28, 26, 26, 24, 28, 24, 28, 22, 24, 24, 30, 28, 28, 26, 28, 30, 24, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30],
}
_BLOCS = {
    "L": [0, 1, 1, 1, 1, 1, 2, 2, 2, 2, 4, 4, 4, 4, 4, 6, 6, 6, 6, 7, 8, 8, 9, 9, 10, 12, 12, 12, 13, 14, 15, 16, 17, 18, 19, 19, 20, 21, 22, 24, 25],
    "M": [0, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5, 5, 8, 9, 9, 10, 10, 11, 13, 14, 16, 17, 17, 18, 20, 21, 23, 25, 26, 28, 29, 31, 33, 35, 37, 38, 40, 43, 45, 47, 49],
    "Q": [0, 1, 1, 2, 2, 4, 4, 6, 6, 8, 8, 8, 10, 12, 16, 12, 17, 16, 18, 21, 20, 23, 23, 25, 27, 29, 34, 34, 35, 38, 40, 43, 45, 48, 51, 53, 56, 59, 62, 65, 68],
    "H": [0, 1, 1, 2, 4, 4, 4, 5, 6, 8, 8, 11, 11, 16, 16, 18, 16, 19, 21, 25, 25, 25, 34, 30, 32, 35, 37, 40, 42, 45, 48, 51, 54, 57, 60, 63, 66, 70, 74, 77, 81],
}
_FORMAT = {"L": 1, "M": 0, "Q": 3, "H": 2}
VERT = "#0A3D2A"     # le vert foncé des QR de Vivyo (app, plexis)
LIBELLES = {"fr": "QR code de cette page", "nl": "QR-code van deze pagina"}   # textes fixes, jamais une donnée


def _modules_bruts(v):
    """Nombre de modules qui portent des données (et la correction) dans la version v."""
    n = (16 * v + 128) * v + 64
    if v >= 2:
        a = v // 7 + 2
        n -= (25 * a - 10) * a - 55
        if v >= 7:
            n -= 36
    return n


def _mots_donnees(v, niveau):
    return _modules_bruts(v) // 8 - _ECC[niveau][v] * _BLOCS[niveau][v]


def _gf_mul(x, y):
    """Multiplication dans GF(256), polynôme 0x11D."""
    z = 0
    for i in range(7, -1, -1):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        z ^= ((y >> i) & 1) * x
    return z


def _rs_diviseur(degre):
    r = [0] * (degre - 1) + [1]
    racine = 1
    for _ in range(degre):
        for j in range(degre):
            r[j] = _gf_mul(r[j], racine)
            if j + 1 < degre:
                r[j] ^= r[j + 1]
        racine = _gf_mul(racine, 2)
    return r


def _rs_reste(donnees, diviseur):
    r = [0] * len(diviseur)
    for b in donnees:
        f = b ^ r.pop(0)
        r.append(0)
        for i, c in enumerate(diviseur):
            r[i] ^= _gf_mul(c, f)
    return r


def _positions_alignement(v):
    if v == 1:
        return []
    a = v // 7 + 2
    pas = 26 if v == 32 else (v * 4 + a * 2 + 1) // (a * 2 - 2) * 2
    cote = v * 4 + 17
    pos = [cote - 7 - i * pas for i in range(a - 1)]
    return [6] + pos[::-1]


def _penalite(m):
    n, p = len(m), 0
    for lignes in (m, [list(c) for c in zip(*m)]):
        for ligne in lignes:
            suite = 1
            for i in range(1, n + 1):
                if i < n and ligne[i] == ligne[i - 1]:
                    suite += 1
                else:
                    if suite >= 5:
                        p += 3 + suite - 5
                    suite = 1
            s = "0000" + "".join("1" if c else "0" for c in ligne) + "0000"
            for motif in ("10111010000", "00001011101"):
                i = s.find(motif)
                while i >= 0:
                    p += 40
                    i = s.find(motif, i + 1)
    for y in range(n - 1):
        for x in range(n - 1):
            if m[y][x] == m[y][x + 1] == m[y + 1][x] == m[y + 1][x + 1]:
                p += 3
    fonce, total = sum(map(sum, m)), n * n
    p += ((abs(fonce * 20 - total * 10) + total - 1) // total - 1) * 10
    return p


def _masque(k, x, y):
    return (
        (x + y) % 2 == 0, y % 2 == 0, x % 3 == 0, (x + y) % 3 == 0,
        (x // 3 + y // 2) % 2 == 0, x * y % 2 + x * y % 3 == 0,
        (x * y % 2 + x * y % 3) % 2 == 0, ((x + y) % 2 + x * y % 3) % 2 == 0,
    )[k]


def qr_matrice(texte, niveau="M"):
    """La matrice du QR code (liste de lignes de booléens, True = module foncé), sans la zone de silence."""
    if niveau not in _ECC:
        raise ValueError("niveau de correction : L, M, Q ou H")
    octets = texte.encode("utf-8")
    for v in range(1, 41):
        bits_compte = 8 if v <= 9 else 16
        if 4 + bits_compte + 8 * len(octets) <= _mots_donnees(v, niveau) * 8:
            break
    else:
        raise ValueError("texte trop long pour un QR code")
    capacite = _mots_donnees(v, niveau) * 8
    bits = [0, 1, 0, 0] + [(len(octets) >> i) & 1 for i in range(bits_compte - 1, -1, -1)]
    for o in octets:
        bits += [(o >> i) & 1 for i in range(7, -1, -1)]
    bits += [0] * min(4, capacite - len(bits))
    bits += [0] * (-len(bits) % 8)
    mots = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    pad = 0xEC
    while len(mots) < capacite // 8:
        mots.append(pad)
        pad ^= 0xEC ^ 0x11

    # blocs + Reed-Solomon, puis entrelacement
    nb, ecc = _BLOCS[niveau][v], _ECC[niveau][v]
    bruts = _modules_bruts(v) // 8
    courts, long_court = nb - bruts % nb, bruts // nb
    diviseur = _rs_diviseur(ecc)
    blocs, k = [], 0
    for i in range(nb):
        n = long_court - ecc + (0 if i < courts else 1)
        d = mots[k:k + n]
        k += n
        blocs.append((d, _rs_reste(d, diviseur)))
    final = []
    for i in range(long_court - ecc + 1):
        for d, _ in blocs:
            if i < len(d):
                final.append(d[i])
    for i in range(ecc):
        for _, e in blocs:
            final.append(e[i])

    # motifs fixes
    cote = v * 4 + 17
    m = [[False] * cote for _ in range(cote)]
    fixe = [[False] * cote for _ in range(cote)]

    def poser(x, y, val):
        m[y][x] = val
        fixe[y][x] = True

    for i in range(cote):
        poser(6, i, i % 2 == 0)
        poser(i, 6, i % 2 == 0)
    for cx, cy in ((3, 3), (cote - 4, 3), (3, cote - 4)):
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                if 0 <= cx + dx < cote and 0 <= cy + dy < cote:
                    poser(cx + dx, cy + dy, max(abs(dx), abs(dy)) not in (2, 4))
    al = _positions_alignement(v)
    for i, ax in enumerate(al):
        for j, ay in enumerate(al):
            if (i == 0 and j == 0) or (i == 0 and j == len(al) - 1) or (i == len(al) - 1 and j == 0):
                continue
            for dy in range(-2, 3):
                for dx in range(-2, 3):
                    poser(ax + dx, ay + dy, max(abs(dx), abs(dy)) != 1)

    def infos_format(masque):
        d = _FORMAT[niveau] << 3 | masque
        r = d
        for _ in range(10):
            r = (r << 1) ^ ((r >> 9) * 0x537)
        b = (d << 10 | r) ^ 0x5412
        bit = lambda i: (b >> i) & 1 == 1
        for i in range(6):
            poser(8, i, bit(i))
        poser(8, 7, bit(6))
        poser(8, 8, bit(7))
        poser(7, 8, bit(8))
        for i in range(9, 15):
            poser(14 - i, 8, bit(i))
        for i in range(8):
            poser(cote - 1 - i, 8, bit(i))
        for i in range(8, 15):
            poser(8, cote - 15 + i, bit(i))
        poser(8, cote - 8, True)

    infos_format(0)                     # réserve les cases (les vraies valeurs viennent après le choix du masque)
    if v >= 7:
        r = v
        for _ in range(12):
            r = (r << 1) ^ ((r >> 11) * 0x1F25)
        b = v << 12 | r
        for i in range(18):
            val = (b >> i) & 1 == 1
            a, c = cote - 11 + i % 3, i // 3
            poser(a, c, val)
            poser(c, a, val)

    # données, en zigzag de droite à gauche
    i = 0
    droite = cote - 1
    while droite >= 1:
        if droite == 6:
            droite = 5
        for vert in range(cote):
            for j in range(2):
                x = droite - j
                y = cote - 1 - vert if ((droite + 1) & 2) == 0 else vert
                if not fixe[y][x] and i < len(final) * 8:
                    m[y][x] = (final[i >> 3] >> (7 - (i & 7))) & 1 == 1
                    i += 1
        droite -= 2

    # le masque qui donne le code le plus facile à lire
    meilleur, choix = None, 0
    base = [ligne[:] for ligne in m]
    for k in range(8):
        for y in range(cote):
            for x in range(cote):
                m[y][x] = base[y][x] ^ (not fixe[y][x] and _masque(k, x, y))
        infos_format(k)
        p = _penalite(m)
        if meilleur is None or p < meilleur:
            meilleur, choix = p, k
    for y in range(cote):
        for x in range(cote):
            m[y][x] = base[y][x] ^ (not fixe[y][x] and _masque(choix, x, y))
    infos_format(choix)
    return m


def qr_svg(texte, niveau="M", cote_px=None, langue="fr"):
    """SVG autonome : un seul <path> (modules vert foncé) sur fond blanc, zone de silence de 4 modules.
    Rien du texte n'est recopié dans le SVG : seulement des nombres calculés depuis la matrice."""
    m = qr_matrice(texte, niveau)
    n = len(m) + 8
    d = []
    for y, ligne in enumerate(m):
        x = 0
        while x < len(ligne):
            if ligne[x]:
                debut = x
                while x < len(ligne) and ligne[x]:
                    x += 1
                d.append(f"M{debut + 4} {y + 4}h{x - debut}v1h-{x - debut}z")
            else:
                x += 1
    taille = f' width="{int(cote_px)}" height="{int(cote_px)}"' if cote_px else ""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n} {n}"{taille} role="img" '
            f'aria-label="{LIBELLES[langue]}" shape-rendering="crispEdges">'
            f'<rect width="{n}" height="{n}" fill="#fff"/><path fill="{VERT}" d="{"".join(d)}"/></svg>')


# ---------------------------------------------------------------- Bloc « Partager cette page » (15/12/2026)
# Le même bloc sur le site (site/*.html), les pages du robot (/sorties, /lieu, /evenement) et celles du Worker.
# Le script est figé : son empreinte sha256 est autorisée dans la CSP du Worker vivyo-sorties (script-src). Il ne lit
# que l'attribut data-lien, écrit par le générateur, et refuse toute adresse qui ne commence pas par https://vivyo.app/.
# Sans JavaScript, le lien et le QR restent visibles ; les boutons apparaissent seulement si le script tourne.
# NE PAS MODIFIER le script sans mettre à jour la même chaîne dans sorties-worker/worker.js (et le hachage de sa CSP) :
# les tests (tester_sorties.py) vérifient que tout est identique.
SCRIPT_PARTAGE = (
    '(function(){var b=document.querySelectorAll(".partage");for(var i=0;i<b.length;i++)(function(p){'
    'var l=p.getAttribute("data-lien")||"";if(l.indexOf("https://vivyo.app/")!==0)return;'
    'var c=p.querySelector(".partage-copier"),s=p.querySelector(".partage-natif"),o=p.querySelector(".partage-ok");'
    'function dire(a){if(o){o.textContent=p.getAttribute(a)||"";o.hidden=false;}}'
    'function secours(){var t=document.createElement("textarea"),ok=false;t.value=l;t.setAttribute("readonly","");'
    't.style.position="fixed";t.style.opacity="0";document.body.appendChild(t);t.select();'
    'try{ok=document.execCommand("copy");}catch(e){}document.body.removeChild(t);dire(ok?"data-ok":"data-ko");}'
    'if(c){c.hidden=false;c.addEventListener("click",function(){if(navigator.clipboard&&navigator.clipboard.writeText)'
    'navigator.clipboard.writeText(l).then(function(){dire("data-ok");},secours);else secours();});}'
    'if(s&&navigator.share){s.hidden=false;s.addEventListener("click",function(){navigator.share({url:l}).catch(function(){});});}'
    '})(b[i]);})();'
)

STYLE_PARTAGE = (
    ".partage{max-width:860px;margin:40px auto;padding:0 20px}"
    ".partage-carte{display:flex;gap:22px;align-items:center;background:#fff;border:1px solid #E3E6E4;"
    "border-radius:24px;padding:20px}"
    ".partage-qr{flex:0 0 128px;width:128px;height:128px}"
    ".partage-qr svg{display:block;width:100%;height:100%}"
    ".partage-texte{min-width:0;flex:1}"
    ".partage h2{font-size:19px;line-height:1.2;letter-spacing:-.02em;margin:0;padding:0;color:#1D1D1F;text-transform:none}"
    ".partage-aide{color:#6E6E73;font-size:15px;margin:6px 0 0;line-height:1.4}"
    ".partage-lien{display:inline-block;margin-top:10px;font-size:15px;font-weight:600;color:#0A7F55;"
    "word-break:break-all;text-decoration:none}"
    ".partage-boutons{display:flex;flex-wrap:wrap;gap:8px;margin-top:12px}"
    ".partage button{font:inherit;font-size:15px;font-weight:600;line-height:1;border:0;border-radius:999px;"
    "padding:11px 18px;cursor:pointer;background:#0A7F55;color:#fff;width:auto;display:inline-block}"
    ".partage button.partage-copier{background:#fff;color:#1D1D1F;box-shadow:inset 0 0 0 1px #D2D2D7}"
    ".partage button[hidden],.partage-ok[hidden]{display:none}"
    ".partage-ok{color:#0A7F55;font-size:14px;font-weight:600;margin:8px 0 0}"
    "@media(max-width:560px){.partage-carte{flex-direction:column;align-items:flex-start}"
    ".partage-qr{flex-basis:auto;width:160px;height:160px}}"
)

TEXTES = {
    "fr": {"titre": "Partager cette page", "partager": "Partager le lien", "copier": "Copier le lien",
           "ok": "Lien copié", "ko": "Copie impossible : touche le lien et garde le doigt dessus",
           "aide": "Colle le lien sur Instagram, Snapchat ou TikTok, ou fais scanner le QR code : il ouvre Vivyo, "
                   "ou l'App Store si l'app n'est pas installée.",
           # pages qui ne sont PAS des liens universels (accueil, pro, pages légales, /sorties) : le QR ouvre la page web
           "aide_web": "Colle le lien sur Instagram, Snapchat ou TikTok, ou fais scanner le QR code : il ouvre cette page."},
    "nl": {"titre": "Deel deze pagina", "partager": "Link delen", "copier": "Link kopiëren",
           "ok": "Link gekopieerd", "ko": "Kopiëren lukt niet: houd je vinger op de link",
           "aide": "Plak de link op Instagram, Snapchat of TikTok, of laat de QR-code scannen: hij opent Vivyo, "
                   "of de App Store als de app nog niet geïnstalleerd is.",
           "aide_web": "Plak de link op Instagram, Snapchat of TikTok, of laat de QR-code scannen: hij opent deze pagina."},
}

# l'adresse d'une page Vivyo : https://vivyo.app + un chemin simple (lettres, chiffres, - _ . ~ /) et au plus ?f=…
ADRESSE_PERMISE = re.compile(r"https://vivyo\.app/[A-Za-z0-9._~/-]{0,190}(?:\?f=[A-Za-z0-9-]{1,62})?")


def adresse_permise(adresse):
    if not isinstance(adresse, str) or not ADRESSE_PERMISE.fullmatch(adresse):     # fullmatch : pas de « \n » final
        return False
    chemin = adresse[len("https://vivyo.app/"):].split("?")[0]
    return not any(s in (".", "..") for s in chemin.split("/")) and "//" not in "/" + chemin


def hachage_script():
    """L'empreinte à mettre dans la CSP : 'sha256-…'."""
    return "sha256-" + base64.b64encode(hashlib.sha256(SCRIPT_PARTAGE.encode("utf-8")).digest()).decode("ascii")


def bloc_partage(adresse, langue="fr"):
    """Le bloc « Partager cette page » pour une adresse https://vivyo.app/… calculée par le générateur.
    Toute autre adresse est refusée (ValueError) : jamais un lien copié depuis une donnée d'événement."""
    if not adresse_permise(adresse):
        raise ValueError("adresse de partage refusée")
    t = TEXTES[langue]
    chemin = adresse[len("https://vivyo.app/"):]
    # seules /lieu/… et /evenement/… sont des liens universels qui ouvrent l'app : ailleurs, on ne promet pas l'app
    aide = t["aide"] if chemin.startswith(("lieu/", "evenement/")) else t["aide_web"]
    a = html.escape(adresse, quote=True)
    visible = html.escape(adresse[len("https://"):].removesuffix("/"), quote=True)    # « vivyo.app » pour l'accueil
    return (
        f'<section class="partage" data-lien="{a}" data-ok="{t["ok"]}" data-ko="{t["ko"]}" '
        f'aria-labelledby="partage-titre"><style>{STYLE_PARTAGE}</style>'
        f'<div class="partage-carte"><div class="partage-qr">{qr_svg(adresse, langue=langue)}</div>'
        f'<div class="partage-texte"><h2 id="partage-titre">{t["titre"]}</h2>'
        f'<p class="partage-aide">{html.escape(aide)}</p>'
        f'<a class="partage-lien" href="{a}">{visible}</a>'
        f'<div class="partage-boutons"><button type="button" class="partage-natif" hidden>{t["partager"]}</button>'
        f'<button type="button" class="partage-copier" hidden>{t["copier"]}</button></div>'
        f'<p class="partage-ok" role="status" hidden></p></div></div>'
        f"<script>{SCRIPT_PARTAGE}</script></section>"
    )


if __name__ == "__main__":
    import sys
    if len(sys.argv) != 2:
        sys.exit("Usage : python3 qr_svg.py <adresse>  (écrit le SVG sur la sortie)")
    print(qr_svg(sys.argv[1]))
