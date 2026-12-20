"""Affiches plus légères (20/12/2026). Dylan : « quand je capte mal le réseau, des photos ne chargent pas, ça fait cheap ».

Les affiches copiées dans posters/ faisaient 130 Ko en médiane, mais 626 Ko pour une sur dix et jusqu'à 6 Mo (surtout des
PNG). Ce module les ré-encode en JPEG léger, et fabrique une miniature (posters/m/<nom sans extension>.jpg, ~20 Ko) que
l'app affiche tout de suite, légèrement floue, avant le fondu vers la grande.

Règles :
- jamais agrandie ; orientation EXIF appliquée puis EXIF et métadonnées retirées ; transparence posée sur fond blanc ; sRGB ;
  JPEG progressif, optimisé, sous-échantillonnage 4:2:0 ;
- petit côté ≤ 1 200 px et grand côté ≤ 2 000 px : l'app recadre la photo pour remplir une carte haute de ~1 150 px, en
  dessous de 1 200 px de petit côté elle sortirait pixelisée ;
- cible < 200 Ko, essayée par paliers (1 200 px q80, q72, 1 080 px q72, 960 px q70) : le premier qui passe, sinon le dernier ;
- une image déjà ≤ 200 Ko et dans les plafonds n'est pas touchée (pas de perte à chaque passage), une image déjà allégée
  par ce module non plus (marque « vivyo-allege » dans le JPEG), et on ne la remplace que si elle maigrit d'au moins 10 % ;
- grand côté du résultat ≥ 500 px (en dessous, le robot et l'app la refusent : IMG_MIN_COTE) ; bombe de décompression
  refusée (plus de 40 millions de pixels, comme ImageGarde dans l'app) ; seulement JPEG, PNG et WebP (ni GIF, ni SVG, ni page).

Pillow est facultatif : sans lui (robot lancé sans l'étape « pip install pillow », Mac sans Pillow), tout marche comme
avant, les octets d'origine sont gardés tels quels et aucune miniature n'est faite. Aucune erreur ne remonte jamais d'ici.
"""
import io
import os
import re
import subprocess
import sys
import warnings

try:
    from PIL import Image, ImageOps
except ImportError:             # robot sans Pillow : on copie l'image telle quelle, comme avant
    Image = ImageOps = None

PETIT_COTE_MAX = 1200
GRAND_COTE_MAX = 2000
GRAND_COTE_MIN = 500            # IMG_MIN_COTE de build_events.py et de RemoteImage.swift
CIBLE_OCTETS = 200_000
PALIERS = ((1200, 80), (1200, 72), (1080, 72), (960, 70))     # (petit côté, qualité JPEG)
GAIN_MIN = 0.90                 # une image n'est remplacée que si elle maigrit d'au moins 10 % (216 Ko → 202 Ko en passant
                                # de 1 344 à 960 px de large : on garde l'originale, plus nette)
MINI_CIBLE = 30_000             # la miniature vise 15 à 30 Ko : sinon q60, puis 360 px q60 (l'app la montre floutée)
MINI_PALIERS = ((480, 800, 70), (480, 800, 60), (360, 600, 60))
MAX_PIXELS = 40_000_000         # ImageGarde (RemoteImage.swift) et IMG_MAX_PIXELS de build_events.py
MARQUE = b"vivyo-allege"        # commentaire JPEG : image déjà passée ici, on n'y retouche plus
EXT = {"jpeg": ".jpg", "png": ".png", "webp": ".webp"}

if Image is not None:
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS


def disponible():
    """Pillow est-il installé ?"""
    return Image is not None


def format_image(b):
    """« jpeg », « png » ou « webp » d'après les premiers octets ; None pour tout le reste (GIF, SVG, page HTML…)."""
    if b[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        return "webp"
    return None


def _ouvrir(b):
    """L'image décodée, tournée selon son EXIF, en RGB sRGB sur fond blanc ; (image, format, déjà_allégée) ou None."""
    fmt = format_image(b)
    if Image is None or fmt is None:
        return None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)     # au-delà de 40 Mpx : refusée, pas décodée
            im = Image.open(io.BytesIO(b), formats=["JPEG", "PNG", "WEBP"])     # aucun autre décodeur de Pillow
            if im.width * im.height > MAX_PIXELS:
                return None
            marque = fmt == "jpeg" and MARQUE in (im.info.get("comment") or b"")
            origine = im.size
            if fmt == "jpeg" and im.mode in ("RGB", "L"):
                # très grand JPEG : décodé directement à une taille réduite (2, 4 ou 8 fois), jamais sous 1 200 px de petit
                # côté : plus rapide et moins de mémoire pour le robot, sans rien perdre de ce qu'on garde
                im.draft(im.mode, (PETIT_COTE_MAX, PETIT_COTE_MAX))
            im.load()
            im = ImageOps.exif_transpose(im) or im
            icc = im.info.get("icc_profile")
            if im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info):
                im = im.convert("RGBA")
                fond = Image.new("RGBA", im.size, (255, 255, 255, 255))
                fond.alpha_composite(im)
                im = fond
            if icc:
                im = _vers_srgb(im, icc)
            if im.mode == "I;16" or im.mode == "I":
                im = im.point(lambda v: v / 256).convert("L")
            if im.mode != "RGB":
                im = im.convert("RGB")
            return im, fmt, marque, origine
    except Exception:            # fichier abîmé, bombe, format exotique : on n'y touche pas
        return None


def _vers_srgb(im, icc):
    """Couleurs converties en sRGB d'après le profil de l'image (Display P3, Adobe RGB, CMJN…) ; telle quelle sinon."""
    try:
        from PIL import ImageCms
        if im.mode not in ("RGB", "RGBA", "CMYK"):
            return im                               # gris, palette… : gardée telle quelle
        source = ImageCms.ImageCmsProfile(io.BytesIO(icc))
        return ImageCms.profileToProfile(im, source, ImageCms.createProfile("sRGB"),
                                         outputMode="RGBA" if im.mode == "RGBA" else "RGB")
    except Exception:
        return im


def _taille(w, h, petit_max, grand_max):
    """Nouvelles dimensions : petit côté ≤ petit_max, grand côté ≤ grand_max, jamais agrandie."""
    s = min(1.0, petit_max / min(w, h), grand_max / max(w, h))
    return max(1, round(w * s)), max(1, round(h * s))


def _jpeg(im, taille, qualite):
    if im.size != taille:
        im = im.resize(taille, Image.LANCZOS)
    out = io.BytesIO()
    im.save(out, "JPEG", quality=qualite, optimize=True, progressive=True, subsampling=2, comment=MARQUE)
    return out.getvalue()


def _dans_les_plafonds(w, h):
    return min(w, h) <= PETIT_COTE_MAX and max(w, h) <= GRAND_COTE_MAX


def preparer(b):
    """(grande, extension, miniature) pour ces octets : la grande allégée en JPEG (extension « .jpg ») ou les octets
    d'origine (avec leur extension) s'il n'y a rien à gagner, et la miniature JPEG (None sans Pillow ou si l'image ne se
    décode pas). Ne lève jamais d'erreur."""
    ouvert = _ouvrir(b)
    if ouvert is None:
        return b, EXT.get(format_image(b), ".jpg"), None
    im, fmt, marque, origine = ouvert
    mini = None
    try:
        for petit, grand, q in MINI_PALIERS:
            mini = _jpeg(im, _taille(*im.size, petit, grand), q)
            if len(mini) <= MINI_CIBLE:
                break
    except Exception:
        mini = None
    w, h = im.size
    ext = EXT[fmt]
    if marque or (len(b) <= CIBLE_OCTETS and _dans_les_plafonds(*origine)) or max(w, h) < GRAND_COTE_MIN:
        # déjà légère, déjà allégée ici (pas de nouvelle perte), ou trop petite pour l'app (refusée ailleurs, pas ici)
        return b, ext, mini
    grande = None
    try:
        for petit, q in PALIERS:
            # le grand côté suit le petit (2 000 px pour 1 200) : le résultat garde toujours au moins 960 px de grand côté
            grande = _jpeg(im, _taille(w, h, petit, GRAND_COTE_MAX * petit / PETIT_COTE_MAX), q)
            if len(grande) < CIBLE_OCTETS:
                break
    except Exception:
        grande = None
    if grande is None:
        return b, ext, mini
    if len(grande) > GAIN_MIN * len(b):
        return b, ext, mini                         # jamais plus lourde, et pas de perte (ni de pixels) pour un gain dérisoire
    return grande, ".jpg", mini


def alleger(b):
    """(octets, extension) : l'image allégée, ou les octets d'origine. Voir preparer."""
    grande, ext, _ = preparer(b)
    return grande, ext


def miniature(b):
    """La miniature JPEG (petit côté 480 px et grand côté 800 px au plus, q70 ; plus petite si elle dépasse 30 Ko), ou None."""
    return preparer(b)[2]


# Revue de sécurité du 20/12/2026 : une image piégée peut faire planter un décodeur écrit en C (libwebp, lcms2) ou le
# faire tourner des minutes (JPEG progressif à des milliers de passes). Le robot allège donc chaque image dans un processus
# à part : 20 s au plus, ~1 Go de mémoire au plus. Planté ou trop long : None (le robot refuse l'image), jamais d'exception.
DELAI_ISOLE = 20
MEMOIRE_ISOLE = 1 << 30


def _trame(*morceaux):
    return b"".join(len(m).to_bytes(8, "big") + m for m in morceaux)


def _lire_trame(b, n=3):
    out, i = [], 0
    for _ in range(n):
        if i + 8 > len(b):
            return None
        k = int.from_bytes(b[i:i + 8], "big")
        if i + 8 + k > len(b):
            return None
        out.append(b[i + 8:i + 8 + k])
        i += 8 + k
    return out if i == len(b) else None


def preparer_isole(b, delai=DELAI_ISOLE, memoire=MEMOIRE_ISOLE):
    """preparer(b) dans un processus à part (délai et mémoire limités) : (grande, extension, miniature), ou None si le
    processus a planté, dépassé le délai ou renvoyé n'importe quoi. Sans Pillow : rien à décoder, preparer() direct."""
    if Image is None:
        return preparer(b)
    try:
        r = subprocess.run([sys.executable, __file__, "--un", str(int(memoire))], input=b, capture_output=True, timeout=delai,
                           env=_env_sans_secrets(), cwd=os.path.dirname(os.path.abspath(__file__)))
    except (subprocess.TimeoutExpired, OSError, ValueError):
        return None
    if r.returncode != 0:
        return None
    t = _lire_trame(r.stdout)
    if t is None or t[1] not in (b".jpg", b".png", b".webp"):
        return None
    grande, ext, mini = t[0], t[1].decode(), t[2] or None
    if format_image(grande) is None or (mini is not None and format_image(mini) != "jpeg"):
        return None
    return grande, ext, mini


def _env_sans_secrets():
    """L'environnement du robot sans ses clés (ANTHROPIC_API_KEY, INBOX_TOKEN…) : l'enfant décode des images d'Internet."""
    return {k: v for k, v in os.environ.items() if not re.search(r"KEY|TOKEN|SECRET|PASS|AUTH|COOKIE|CRED", k, re.I)}


def _un(memoire):
    """Processus enfant de preparer_isole : octets sur l'entrée, trame (grande, extension, miniature) sur la sortie."""
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (memoire, memoire))      # Linux (robot) ; ignoré là où c'est impossible
    except (ImportError, ValueError, OSError):
        pass
    b = sys.stdin.buffer.read()
    grande, ext, mini = preparer(b)
    sys.stdout.buffer.write(_trame(grande, ext.encode(), mini or b""))
    sys.stdout.buffer.flush()


def dimensions(b):
    """(largeur, hauteur) après rotation EXIF, ou None."""
    ouvert = _ouvrir(b)
    return ouvert[0].size if ouvert else None


if __name__ == "__main__" and sys.argv[1:2] == ["--un"]:
    _un(int(sys.argv[2]) if len(sys.argv) > 2 else MEMOIRE_ISOLE)
