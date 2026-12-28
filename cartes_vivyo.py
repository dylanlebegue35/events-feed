"""Cartes Vivyo (28/12/2026) : une image légère par type de lieu, pour remplacer les photos Google qui ne se chargent pas.

Mêmes couleurs que la carte sans photo de l'app (Places.swift, Place.gradient) et une icône simple au centre.
Fabriquer les images (Pillow) : python3 cartes_vivyo.py
Le robot n'a besoin que des fonctions carte() et est_carte() (sans Pillow).
"""
import colorsys, pathlib, re

DOSSIER = pathlib.Path(__file__).resolve().parent / "cartes"
BASE = "https://raw.githubusercontent.com/dylanlebegue35/events-feed/main/cartes/"

# types de lieux → icône
ICONES = {
    "restaurant": "couverts", "brunch": "tasse", "bar": "verre", "brewery": "chope", "club": "note", "concert": "note",
    "karaoke": "note", "fitness": "haltere", "swimming": "vagues", "waterpark": "vagues", "kayak": "vagues",
    "wake": "vagues", "cinema": "clap", "museum": "colonnes", "sight": "colonnes", "theatre": "etoile",
    "insolite": "etoile", "escape": "cle", "climbing": "montagne", "adventure": "montagne", "cave": "montagne",
    "ski": "montagne", "padel": "raquette", "tennis": "raquette", "squash": "raquette", "bike": "velo",
    "bowling": "quilles", "petanque": "quilles", "billiards": "quilles", "park": "arbre", "zoo": "arbre",
    "horse": "arbre", "golf": "drapeau", "minigolf": "drapeau", "karting": "drapeau", "arcade": "manette",
    "laser": "cible", "paintball": "cible", "axe": "cible", "trampoline": "etoile", "icerink": "flocon",
    "sauna": "flocon", "sky": "montagne", "autre": "repere",
}


def carte(kind):
    """L'adresse de la carte d'un type de lieu."""
    return f"{BASE}{kind if kind in ICONES else 'autre'}.jpg"


def est_carte(url):
    """Une carte Vivyo n'est PAS une photo du lieu : jamais recopiée sur un événement ni comptée comme photo."""
    return isinstance(url, str) and bool(re.fullmatch(re.escape(BASE) + r"[a-z]+\.jpg", url))


def _teinte(kind):
    h = 0
    for c in kind:
        h = (h * 31 + ord(c)) % (1 << 64)
    return (h % 360) / 360


def _icone(d, nom, s):
    """Dessine l'icône en blanc dans un carré de côté 100 (s = échelle), centré sur l'image."""
    W = (255, 255, 255)

    def P(*pts):
        return [(cx + (x - 50) * s, cy + (y - 50) * s) for x, y in pts]

    def box(x0, y0, x1, y1):
        return [*P((x0, y0))[0], *P((x1, y1))[0]]

    def ligne(pts, ep=7):
        q = P(*pts)
        d.line(q, fill=W, width=int(ep * s), joint="curve")
        for x, y in (q[0], q[-1]):
            r = ep * s / 2
            d.ellipse([x - r, y - r, x + r, y + r], fill=W)

    def plein(*pts):
        d.polygon(P(*pts), fill=W)

    def rond(x, y, r, ep=None):
        d.ellipse(box(x - r, y - r, x + r, y + r), fill=None if ep else W, outline=W if ep else None,
                  width=int(ep * s) if ep else 0)

    cx, cy = d.im.size[0] / 2, d.im.size[1] / 2
    if nom == "couverts":
        for x in (26, 34, 42):
            ligne([(x, 10), (x, 34)], 4)
        ligne([(26, 36), (42, 36)], 7); ligne([(34, 38), (34, 90)], 9)
        plein((60, 8), (74, 22), (74, 56), (60, 56)); ligne([(65, 56), (65, 90)], 9)
    elif nom == "verre":
        plein((16, 14), (84, 14), (50, 52)); ligne([(50, 50), (50, 86)], 7); ligne([(30, 88), (70, 88)], 8)
    elif nom == "tasse":
        d.rounded_rectangle(box(18, 38, 70, 84), radius=12 * s, fill=W)
        d.arc(box(62, 46, 88, 72), -90, 90, fill=W, width=int(7 * s))
        for x in (32, 48):
            ligne([(x, 28), (x + 4, 20), (x, 12)], 5)
    elif nom == "chope":
        d.rounded_rectangle(box(22, 30, 66, 90), radius=6 * s, fill=W)
        d.arc(box(56, 42, 86, 74), -90, 90, fill=W, width=int(8 * s))
        for x in (28, 42, 56):
            rond(x, 27, 11)
    elif nom == "note":
        rond(28, 76, 13); rond(70, 66, 13); ligne([(39, 76), (39, 22), (81, 12), (81, 66)], 7)
    elif nom == "haltere":
        ligne([(28, 50), (72, 50)], 9)
        for x, h in ((24, 30), (13, 20), (76, 30), (87, 20)):
            ligne([(x, 50 - h / 1.4), (x, 50 + h / 1.4)], 9)
    elif nom == "vagues":
        for y in (30, 52, 74):
            ligne([(10, y), (23, y - 8), (37, y), (50, y + 8), (63, y), (77, y - 8), (90, y)], 7)
    elif nom == "clap":
        d.rounded_rectangle(box(14, 42, 86, 86), radius=6 * s, fill=W)
        plein((14, 30), (80, 12), (84, 24), (18, 42))
    elif nom == "colonnes":
        plein((10, 32), (50, 10), (90, 32))
        for x in (22, 41, 59, 78):
            ligne([(x, 42), (x, 76)], 8)
        ligne([(14, 88), (86, 88)], 9)
    elif nom == "etoile":
        plein((50, 8), (61, 38), (93, 39), (68, 59), (77, 90), (50, 72), (23, 90), (32, 59), (7, 39), (39, 38))
    elif nom == "cle":
        rond(32, 50, 19, 9); ligne([(52, 50), (90, 50), (90, 66)], 9); ligne([(76, 50), (76, 62)], 9)
    elif nom == "montagne":
        plein((6, 84), (38, 24), (70, 84)); plein((46, 84), (68, 44), (94, 84)); rond(74, 22, 8)
    elif nom == "raquette":
        d.ellipse(box(24, 6, 76, 64), outline=W, width=int(8 * s))
        for x in (40, 50, 60):
            ligne([(x, 18), (x, 52)], 3)
        ligne([(50, 66), (50, 92)], 11)
    elif nom == "velo":
        rond(24, 66, 19, 7); rond(76, 66, 19, 7)
        ligne([(24, 66), (42, 40), (68, 40), (50, 66), (24, 66)], 6); ligne([(76, 66), (64, 28), (54, 28)], 6)
    elif nom == "quilles":
        rond(34, 64, 24); rond(72, 26, 10); plein((66, 36), (78, 36), (86, 72), (80, 90), (64, 90), (58, 72))
    elif nom == "arbre":
        rond(50, 34, 26); rond(32, 50, 17); rond(68, 50, 17); ligne([(50, 56), (50, 90)], 10)
    elif nom == "drapeau":
        ligne([(30, 10), (30, 90)], 8); plein((34, 12), (80, 28), (34, 46)); ligne([(14, 90), (56, 90)], 8)
    elif nom == "manette":
        d.rounded_rectangle(box(8, 30, 92, 76), radius=23 * s, outline=W, width=int(8 * s))
        ligne([(24, 53), (40, 53)], 6); ligne([(32, 45), (32, 61)], 6); rond(66, 47, 5); rond(74, 59, 5)
    elif nom == "cible":
        rond(50, 50, 40, 8); rond(50, 50, 22, 7); rond(50, 50, 8)
    elif nom == "flocon":
        for a, b in (((50, 10), (50, 90)), ((15, 30), (85, 70)), ((15, 70), (85, 30))):
            ligne([a, b], 7)
    else:  # repère de carte
        rond(50, 38, 28); plein((25, 50), (75, 50), (50, 92))


def fabriquer(dossier=DOSSIER, taille=(1200, 900)):
    from PIL import Image, ImageDraw
    dossier.mkdir(exist_ok=True)
    L, H = taille[0] * 2, taille[1] * 2
    for kind, icone in ICONES.items():
        h = _teinte(kind)
        a = tuple(int(255 * v) for v in colorsys.hsv_to_rgb(h, 0.65, 0.85))
        b = tuple(int(255 * v) for v in colorsys.hsv_to_rgb((h + 0.12) % 1, 0.75, 0.65))
        m = tuple((x + y) // 2 for x, y in zip(a, b))
        petit = Image.new("RGB", (2, 2))
        petit.putdata([a, m, m, b])                    # dégradé en diagonale, comme dans l'app
        img = petit.resize((L, H), Image.BILINEAR)
        _icone(ImageDraw.Draw(img), icone, H * 0.0032)
        img.resize(taille, Image.LANCZOS).save(dossier / f"{kind}.jpg", quality=82, optimize=True, progressive=True)


if __name__ == "__main__":
    fabriquer()
    f = sorted(DOSSIER.glob("*.jpg"))
    print(len(f), "cartes,", sum(x.stat().st_size for x in f) // 1000, "Ko en tout, la plus lourde",
          max(x.stat().st_size for x in f) // 1000, "Ko")
