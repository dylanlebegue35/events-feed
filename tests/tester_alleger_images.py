#!/usr/bin/env python3
"""Affiches allégées et miniatures (20/12/2026), sans réseau.

Utilisation : python3 tests/tester_alleger_images.py [dossier d'events-feed]
(avec Pillow : pip install pillow ; sans Pillow, seuls les contrôles « sans Pillow » tournent et le test le dit).

Ce qui est testé :
- alleger_images : PNG photo 3000×2000 → JPEG < 200 Ko, petit côté ≤ 1 200 et grand ≤ 2 000, jamais agrandi, progressif,
  4:2:0, sans EXIF ; JPEG déjà léger intact ; petite image 400 px refusée par le robot ; transparence sur fond blanc ;
  orientation EXIF appliquée ; bombe de décompression refusée ; miniature (petit côté ≤ 480, ≤ 30 Ko) ; idempotence ;
  jamais plus lourd ; sans Pillow (ImportError simulée) : octets d'origine, aucune erreur ;
- build_events : _ranger écrit le .jpg allégé + posters/m/…, compte les octets réellement écrits ; sans Pillow, comme avant ;
  _copie_existante et verifier après migration (.png → .jpg) ; une photo refusée en .png reste refusée en .jpg ;
  nettoyage des copies ext-* de 21 jours avec leur miniature, miniatures orphelines ; PHOTOS_TOTAL compte les miniatures ;
- alleger_depot : simulation n'écrit rien ; --ecrire allège, migre events.json, images_refusees.json, images_choisies.json,
  sorties_images.json, pages /sorties et « vues » de images_verifiees.json ; relancé, ne change plus rien ;
- le workflow installe Pillow avant le robot, sans bloquer s'il échoue.
Les vrais fichiers du dépôt ne sont jamais modifiés (tout se passe dans un dossier temporaire).
"""
import contextlib, hashlib, importlib, io, json, pathlib, random, shutil, sys, tempfile
from datetime import timedelta

ICI = pathlib.Path(__file__).resolve()
FEED = pathlib.Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ICI.parents[1]
sys.path.insert(0, str(FEED))
import alleger_images as A   # noqa: E402
import build_events as B     # noqa: E402

ok = ko = 0


def verif(nom, cond):
    global ok, ko
    print(("OK   " if cond else "ÉCHEC ") + nom)
    ok, ko = ok + bool(cond), ko + (not cond)


def empreinte_depot():
    """Ce qu'on vérifie à la fin : les vrais fichiers n'ont pas bougé."""
    fichiers = ["events.json", "images_refusees.json", "images_choisies.json", "images_verifiees.json", "sorties_images.json"]
    out = {f: hashlib.sha1((FEED / f).read_bytes()).hexdigest() for f in fichiers if (FEED / f).exists()}
    out["posters"] = sorted(p.name for p in (FEED / "posters").iterdir()) if (FEED / "posters").exists() else []
    return out


avant_depot = empreinte_depot()
TMP = pathlib.Path(tempfile.mkdtemp(prefix="vivyo-alleger-"))
RAW = B.RAW_BASE

# ------------------------------------------------------------------ sans Pillow (toujours testé)
vrai_pil = {k: v for k, v in sys.modules.items() if k == "PIL" or k.startswith("PIL.")}
for k in vrai_pil:
    sys.modules.pop(k)
sys.modules["PIL"] = None                       # « import PIL » lève ImportError
try:
    sans = importlib.reload(importlib.import_module("alleger_images"))
    faux_png = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + (3000).to_bytes(4, "big") + (2000).to_bytes(4, "big") + b"x" * 300_000
    g, e, m = sans.preparer(faux_png)
    verif("sans Pillow : disponible() est faux", sans.disponible() is False)
    verif("sans Pillow : octets d'origine, extension d'origine, pas de miniature", g is faux_png and e == ".png" and m is None)
    verif("sans Pillow : alleger/miniature/dimensions sans erreur", sans.alleger(faux_png) == (faux_png, ".png")
          and sans.miniature(faux_png) is None and sans.dimensions(faux_png) is None)
    # le robot sans Pillow : copie telle quelle, comme avant le 20/12
    B.alleger_images = sans
    B.POSTERS = TMP / "posters-sans"
    B.PHOTOS_CACHE_FILE = TMP / "images_verifiees-sans.json"
    ph = B._Photos()
    url = "https://exemple.be/affiche-sans-pillow.png"
    adr, d, why = ph._ranger(url, "200", faux_png)
    nom = B._nom_copie(url) + ".png"
    verif("sans Pillow : le robot copie le .png d'origine", adr == RAW + nom and (B.POSTERS / nom).read_bytes() == faux_png)
    verif("sans Pillow : aucune miniature, octets comptés = image", not (B.POSTERS / "m").exists() and ph.octets == len(faux_png))
finally:
    sys.modules.pop("PIL", None)
    sys.modules.update(vrai_pil)
    A = importlib.reload(A)
    B.alleger_images = A

if not A.disponible():
    print(f"\nPillow absent : seuls les contrôles sans Pillow ont tourné ({ok} OK, {ko} échec(s)). pip install pillow pour le reste.")
    shutil.rmtree(TMP, ignore_errors=True)
    sys.exit(1 if ko else 0)

from PIL import Image, ImageDraw, JpegImagePlugin   # noqa: E402

random.seed(20)


def photo(w, h, bruit=12):
    """Une « photo » : dégradés, formes, texte, un peu de bruit (comme une affiche)."""
    im = Image.new("RGB", (w, h))
    px = im.load()
    for y in range(0, h, 2):
        for x in range(0, w, 2):
            v = (x * 255 // w, y * 255 // h, (x + y) * 127 // (w + h) + random.randint(0, bruit))
            px[x, y] = v
            if x + 1 < w:
                px[x + 1, y] = v
            if y + 1 < h:
                px[x, y + 1] = v
                if x + 1 < w:
                    px[x + 1, y + 1] = v
    d = ImageDraw.Draw(im)
    for i in range(25):
        x, y = random.randint(0, w), random.randint(0, h)
        d.ellipse([x, y, x + w // 8, y + h // 8], fill=(random.randint(0, 255),) * 3)
    for i in range(10):
        d.text((w // 10, h // 12 * (i + 1)), "SOIREE VIVYO LIEGE 20/12", fill=(255, 255, 255))
    return im


def octets(im, fmt, **kw):
    out = io.BytesIO()
    im.save(out, fmt, **kw)
    return out.getvalue()


def ouvrir(b):
    im = Image.open(io.BytesIO(b))
    im.load()
    return im


# ------------------------------------------------------------------ alleger_images
png_lourd = octets(photo(3000, 2000), "PNG")
g, e, m = A.preparer(png_lourd)
im = ouvrir(g)
verif(f"PNG 3000×2000 ({len(png_lourd) // 1000} Ko) → JPEG ({len(g) // 1000} Ko < 200)", e == ".jpg" and im.format == "JPEG" and len(g) < 200_000)
verif(f"plafonds : petit côté ≤ 1 200, grand ≤ 2 000 ({im.size})", min(im.size) <= 1200 and max(im.size) <= 2000 and min(im.size) >= 960)
verif("proportions gardées", abs(im.size[0] / im.size[1] - 1.5) < 0.01)
verif("JPEG progressif", bool(im.info.get("progressive") or im.info.get("progression")))
verif("sous-échantillonnage 4:2:0", JpegImagePlugin.get_sampling(im) == 2)
verif("sans EXIF ni profil", not im.info.get("exif") and not im.getexif() and "icc_profile" not in im.info)
mi = ouvrir(m)
verif(f"miniature : petit côté ≤ 480, ≤ 30 Ko ({mi.size}, {len(m) // 1000} Ko)", min(mi.size) <= 480 and max(mi.size) <= 800 and len(m) <= 30_000)
verif("idempotent : l'image allégée repasse sans changer", A.preparer(g)[0] == g and A.preparer(g)[1] == ".jpg")

leger = octets(photo(800, 1000), "JPEG", quality=70)
verif(f"JPEG déjà léger ({len(leger) // 1000} Ko) : intact", len(leger) <= 200_000 and A.alleger(leger) == (leger, ".jpg"))
petit_png = octets(photo(900, 700), "PNG", optimize=True)
if len(petit_png) <= 200_000:
    verif("PNG léger dans les plafonds : intact (pas de perte)", A.alleger(petit_png) == (petit_png, ".png"))

petite = octets(photo(400, 300), "JPEG", quality=95)
verif("petite image 400 px : jamais agrandie", A.dimensions(A.alleger(petite)[0]) == (400, 300))

# jamais agrandie, même petite et lourde
moyen = octets(photo(1100, 700, bruit=255), "PNG")
gm, em, _ = A.preparer(moyen)
verif("jamais agrandie (1 100×700 reste ≤ 1 100×700)", A.dimensions(gm)[0] <= 1100 and A.dimensions(gm)[1] <= 700)
verif("jamais plus lourde", len(gm) <= len(moyen))

# un PNG lourd dont la moitié gauche est transparente
lourd_t = photo(2400, 1800, bruit=255).convert("RGBA")
masque = Image.new("L", lourd_t.size, 0)
ImageDraw.Draw(masque).rectangle([1200, 0, 2400, 1800], fill=255)
lourd_t.putalpha(masque)
gt, et, _ = A.preparer(octets(lourd_t, "PNG"))
it = ouvrir(gt).convert("RGB")
verif("PNG transparent : JPEG, partie transparente sur fond blanc", et == ".jpg" and min(it.getpixel((10, 10))) >= 245)

# orientation EXIF : stockée 2400×1600, à tourner de 90° (orientation 6) → portrait 1 200 × 1 800
paysage = photo(2400, 1600, bruit=200)
exif = Image.Exif()
exif[0x0112] = 6
exif[0x010F] = "Appareil de test"
be = octets(paysage, "JPEG", quality=95, exif=exif.tobytes())
ge, ee, _ = A.preparer(be)
ie = ouvrir(ge)
verif(f"EXIF rotatif appliqué ({ie.size}) puis retiré", ie.size[1] > ie.size[0] and not ie.getexif().get(0x0112) and not ie.getexif().get(0x010F))

bombe = octets(Image.new("1", (9000, 9000)), "PNG")         # 81 millions de pixels, quelques Ko
verif("bombe de décompression : pas décodée, octets intacts, pas de miniature", A.preparer(bombe) == (bombe, ".png", None))
verif("GIF / SVG / page HTML : refusés (octets intacts, pas de miniature)",
      all(A.preparer(x)[2] is None and A.preparer(x)[0] is x for x in (b"GIF89a" + b"\0" * 100, b"<svg xmlns='x'/>", b"<!doctype html><p>")))
verif("fichier abîmé : pas d'erreur", A.preparer(b"\xff\xd8\xff\xe0" + b"\0" * 50)[2] is None)

# ------------------------------------------------------------------ build_events : _ranger, verifier, migration, refus
B.POSTERS = TMP / "posters"
B.PHOTOS_CACHE_FILE = TMP / "images_verifiees.json"
B.HERE = TMP
B.PHOTOS_LIEUX_FILE = TMP / "photos_lieux_evenements.json"
B.REFUSED_IMAGES_FILE = TMP / "images_refusees.json"
ph = B._Photos()
url = "https://exemple.be/grande-affiche.png"
adr, d, why = ph._ranger(url, "200", png_lourd)
nom = B._nom_copie(url) + ".jpg"
ecrit = (B.POSTERS / nom).read_bytes()
mini = B.POSTERS / "m" / (B._nom_copie(url) + ".jpg")
verif("_ranger : copie allégée en .jpg, adresse en .jpg", adr == RAW + nom and len(ecrit) < 200_000 and not (B.POSTERS / (B._nom_copie(url) + ".png")).exists())
verif("_ranger : dimensions publiées = celles du .jpg", d == B.image_valable(ecrit)[1])
verif("_ranger : miniature posters/m/<nom>.jpg", mini.exists() and min(A.dimensions(mini.read_bytes())) <= 480)
verif("_ranger : octets comptés = grande + miniature réellement écrites", ph.octets == len(ecrit) + mini.stat().st_size == ph.total)
verif("_ranger : suivi « vues » sur le nom .jpg", ph.cache["vues"].get(nom) == B.TODAY.isoformat())
verif("_Photos.total compte les miniatures", B._Photos().total == len(ecrit) + mini.stat().st_size)
adr2, _, why2 = ph._ranger("https://exemple.be/minuscule.jpg", "200", petite)
verif("_ranger : petite image 400 px refusée comme avant", adr2 is None and "trop petite" in why2)
adr3, _, why3 = ph._ranger("https://exemple.be/bombe.png", "200", bombe)
verif("_ranger : bombe refusée (image démesurée)", adr3 is None and "démesurée" in why3)
ph.total = B.PHOTOS_TOTAL - 1000
verif("_ranger : plafond du dépôt atteint → copiée plus tard", ph._ranger("https://exemple.be/autre.png", "200", png_lourd)[2] == "pas vérifiée")

# migration : une ancienne copie .png remplacée par son .jpg
url_m = "https://exemple.be/ancienne.png"
base = B._nom_copie(url_m)
(B.POSTERS / (base + ".jpg")).write_bytes(g)
verif("_copie_existante trouve le .jpg après migration", B._copie_existante(url_m) == B.POSTERS / (base + ".jpg"))
ph = B._Photos()
verif("verifier (adresse d'origine) → adresse du .jpg, sans téléchargement", ph.verifier(url_m, telecharger=False)[0] == RAW + base + ".jpg")
verif("verifier (ancienne adresse .png du dépôt) → le .jpg", ph.verifier(RAW + base + ".png", telecharger=False)[0] == RAW + base + ".jpg")
(B.POSTERS / "ext-encore.png").write_bytes(octets(photo(900, 700), "PNG"))
(B.POSTERS / "ext-encore.jpg").write_bytes(leger)
verif("verifier : un .png toujours présent reste le .png", ph.verifier(RAW + "ext-encore.png", telecharger=False)[0] == RAW + "ext-encore.png")
verif("verifier : .png absent sans .jpg → refusée comme avant", ph.verifier(RAW + "ext-absente.png", telecharger=False)[0] is None)

# refus : refusée en .png, l'affiche allégée en .jpg reste refusée
(TMP / "images_refusees.json").write_text(json.dumps({"adresses": [RAW + base + ".png"], "adresse_contient": ["posters/ext-morceau-refuse.webp"]}))
evs = [{"id": "a", "title": "A", "image": RAW + base + ".jpg"}, {"id": "b", "title": "B", "image": RAW + "ext-morceau-refuse.jpg"}] + \
      [{"id": f"n{i}", "title": "N", "image": f"https://exemple.be/{i}.jpg"} for i in range(30)]
B.drop_refused_images(evs)
verif("refusée en .png → refusée en .jpg (adresse exacte)", evs[0]["image"] is None)
verif("refusée en .webp (morceau d'adresse) → refusée en .jpg", evs[1]["image"] is None)
refusees, morceaux, _ = B._refus_images()
verif("_refus_images : la jumelle .jpg est refusée aussi", RAW + base + ".jpg" in refusees and "posters/ext-morceau-refuse.jpg" in morceaux)

# revue de sécurité (20/12) : refus dans les DEUX sens, ancienne adresse normalisée avant le tri
(TMP / "images_refusees.json").write_text(json.dumps({"adresses": [RAW + base + ".jpg"], "adresse_contient": ["posters/ext-refus-morceau.jpg"]}))
evs = [{"id": "a", "title": "A", "image": RAW + base + ".png"}, {"id": "b", "title": "B", "image": RAW + base + ".webp"},
       {"id": "c", "title": "C", "image": RAW + "ext-refus-morceau.png"}] + \
      [{"id": f"n{i}", "title": "N", "image": f"https://exemple.be/{i}.jpg"} for i in range(40)]
B.drop_refused_images(evs)
verif("refus du .jpg + événement qui cite l'ancien .png → pas publiée", evs[0]["image"] is None)
verif("refus du .jpg + ancien .webp → pas publiée ; morceau .jpg → .png refusé aussi", evs[1]["image"] is None and evs[2]["image"] is None)
verif("les autres images ne sont pas touchées", all(e["image"] for e in evs[3:]))
refusees, morceaux, _ = B._refus_images()
verif("_refus_images : jumelles .png/.webp d'un refus en .jpg", {RAW + base + ".png", RAW + base + ".webp"} <= refusees
      and "posters/ext-refus-morceau.png" in morceaux)
evs = [{"id": "d", "title": "D", "image": RAW + "ext-autre.png"}] + [{"id": f"n{i}", "title": "N", "image": f"https://x.be/{i}.jpg"} for i in range(40)]
(TMP / "images_refusees.json").write_text(json.dumps({"adresses": [RAW + "ext-autre.jpg"]}))
B.drop_refused_images(evs)
verif("refus du .jpg + .png cité alors qu'aucun fichier n'existe → pas publiée", evs[0]["image"] is None)

# revue de sécurité : allègement dans un processus à part, délai, plantage, échec noté avant
verif("preparer_isole = preparer (même résultat, processus à part)", A.preparer_isole(png_lourd) == A.preparer(png_lourd))
verif("preparer_isole : délai dépassé → None, sans exception", A.preparer_isole(png_lourd, delai=0.001) is None)
import os, subprocess  # noqa: E402
os.environ["FAUX_API_KEY"], os.environ["INBOX_TOKEN_TEST"] = "secret", "secret"
env = A._env_sans_secrets()
verif("le processus d'allègement ne reçoit aucune clé", "FAUX_API_KEY" not in env and "INBOX_TOKEN_TEST" not in env and "PATH" in env)
vrai_run = A.subprocess.run
A.subprocess.run = lambda *a, **k: subprocess.CompletedProcess(a, -11, b"", b"")      # plantage C (SIGSEGV)
verif("preparer_isole : processus planté → None", A.preparer_isole(png_lourd) is None)
A.subprocess.run = lambda *a, **k: subprocess.CompletedProcess(a, 0, b"n'importe quoi", b"")
verif("preparer_isole : sortie illisible → None", A.preparer_isole(png_lourd) is None)
A.subprocess.run = lambda *a, **k: subprocess.CompletedProcess(a, -11, b"", b"")
ph = B._Photos()
url_p = "https://exemple.be/piegee.png"
adr_p, _, why_p = ph._ranger(url_p, "200", png_lourd)
verif("_ranger : allègement planté → image refusée, rien d'écrit, pas d'exception",
      adr_p is None and "illisible" in why_p and not B._copie_existante(url_p))
verif("_ranger : l'adresse reste en échec (pas rejouée à chaque passage)", url_p in ph.cache["echecs"] and ph._echec_recent(url_p))
A.subprocess.run = vrai_run
vu = {}
vrai_isole = A.preparer_isole
A.preparer_isole = lambda b, **k: (vu.setdefault("note", "https://exemple.be/suivie.png" in ph.cache["echecs"]), vrai_isole(b))[1]
adr_s, _, _ = ph._ranger("https://exemple.be/suivie.png", "200", png_lourd)
A.preparer_isole = vrai_isole
verif("_ranger : échec noté AVANT le décodage, effacé après succès", vu.get("note") is True and adr_s
      and "https://exemple.be/suivie.png" not in ph.cache["echecs"])
vrai_debut = B.DEBUT_ROBOT
B.DEBUT_ROBOT = 0
adr_t, _, why_t = ph._ranger("https://exemple.be/tard.png", "200", png_lourd)
B.DEBUT_ROBOT = vrai_debut
verif("_ranger : temps du passage écoulé → pas décodée, réessayée plus tard", why_t == "pas vérifiée" and "https://exemple.be/tard.png" not in ph.cache["echecs"])
tiff = octets(photo(900, 700), "TIFF")
verif("format autre que JPEG/PNG/WebP (TIFF) : jamais décodé", A.preparer(tiff) == (tiff, ".jpg", None))
# miniature périmée : l'affiche est réécrite sans nouvelle miniature → l'ancienne est effacée
(B.POSTERS / "m").mkdir(exist_ok=True)
(B.POSTERS / "m" / "fb-99.jpg").write_bytes(b"ancienne")
B._ecrire_miniature("fb-99.jpg", None)
verif("miniature pas refaite → l'ancienne est effacée", not (B.POSTERS / "m" / "fb-99.jpg").exists())

# nettoyage : copie ext-* inutilisée depuis 21 jours effacée avec sa miniature ; miniature orpheline effacée
(B.POSTERS / "m").mkdir(exist_ok=True)
for n in ("ext-vieille.jpg", "ext-recente.jpg", "fbx-123.jpg"):
    (B.POSTERS / n).write_bytes(leger)
    (B.POSTERS / "m" / n).write_bytes(b"mini")
(B.POSTERS / "m" / "sub-annulee.jpg").write_bytes(b"mini")
cache = {"vues": {"ext-vieille.jpg": (B.TODAY - timedelta(days=30)).isoformat(), "ext-recente.jpg": B.TODAY.isoformat()}}
B.PHOTOS_CACHE_FILE.write_text(json.dumps(cache))
with contextlib.redirect_stdout(io.StringIO()):
    B.photo_pour_chaque_evenement([])
verif("nettoyage : vieille copie ext-* effacée avec sa miniature", not (B.POSTERS / "ext-vieille.jpg").exists() and not (B.POSTERS / "m" / "ext-vieille.jpg").exists())
verif("nettoyage : copie récente gardée avec sa miniature", (B.POSTERS / "ext-recente.jpg").exists() and (B.POSTERS / "m" / "ext-recente.jpg").exists())
verif("nettoyage : miniature d'une affiche disparue effacée, celles des autres gardées",
      not (B.POSTERS / "m" / "sub-annulee.jpg").exists() and (B.POSTERS / "m" / "fbx-123.jpg").exists())
verif("le dossier posters/m n'est jamais pris pour une copie ext-*", (B.POSTERS / "m").is_dir())

# ------------------------------------------------------------------ alleger_depot (simulation, écriture, idempotence)
import alleger_depot as D   # noqa: E402
DEP = TMP / "depot"
(DEP / "posters").mkdir(parents=True)
(DEP / "sorties").mkdir()
(DEP / "posters" / "ext-aaaa.png").write_bytes(png_lourd)
(DEP / "posters" / "artiste-x.png").write_bytes(octets(photo(2000, 2600, bruit=60), "PNG"))
(DEP / "posters" / "fbx-1.jpg").write_bytes(octets(photo(2400, 3000, bruit=60), "JPEG", quality=97))
(DEP / "posters" / "fbx-2.jpg").write_bytes(leger)
(DEP / "posters" / "choisie-w.webp").write_bytes(octets(photo(2200, 1400, bruit=120), "WEBP", quality=100))
J = lambda n: RAW + n
fichiers = {
    "events.json": json.dumps({"generated": "x", "events": [{"id": "1", "image": J("ext-aaaa.png")}, {"id": "2", "image": J("fbx-1.jpg")},
                                                          {"id": "3", "image": J("choisie-w.webp")}, {"id": "4", "image": J("fbx-2.jpg")}]}, indent=2),
    "images_refusees.json": json.dumps({"adresses": [J("ext-aaaa.png"), "https://encine.be/storage/posters/poster-x_600.png"],
                                        "adresse_contient": ["posters/ext-aaaa.png"]}, indent=2),
    "images_choisies.json": json.dumps({"images": {"e1": J("artiste-x.png"), "e2": {"image": J("choisie-w.webp"), "credit": "c"}}}, indent=2),
    "sorties_images.json": json.dumps({J("ext-aaaa.png"): {"ok": True, "vu": "2026-12-19"}}, indent=0),
    "images_verifiees.json": json.dumps({"vues": {"ext-aaaa.png": "2026-12-19", "fbx-2.jpg": "2026-12-19"}}, indent=0, sort_keys=True),
    "sorties/liege.html": f'<img src="{J("ext-aaaa.png")}" alt="">',
}
for f, t in fichiers.items():
    (DEP / f).write_text(t, encoding="utf-8")


def etat(dossier):
    return {str(p.relative_to(dossier)): p.read_bytes() for p in sorted(dossier.rglob("*")) if p.is_file()}


avant = etat(DEP)
with contextlib.redirect_stdout(io.StringIO()) as sortie:
    rc = D.main(["--dossier", str(DEP), "--processus", "1"])
rapport = json.loads(sortie.getvalue().split("\n", 1)[1])
verif("alleger_depot : simulation n'écrit rien", etat(DEP) == avant and rc == 0)
verif("alleger_depot : la simulation annonce les changements", rapport["allegees"] >= 3 and rapport["png_webp_devenus_jpg"] >= 2)
with contextlib.redirect_stdout(io.StringIO()) as sortie:
    rc = D.main(["--dossier", str(DEP), "--processus", "1", "--ecrire"])
rapport = json.loads(sortie.getvalue().split("\n", 1)[1])
P = DEP / "posters"
verif("--ecrire : ext-aaaa.png → ext-aaaa.jpg lisible, ancien effacé", rc == 0 and not (P / "ext-aaaa.png").exists()
      and B.image_valable((P / "ext-aaaa.jpg").read_bytes())[0])
verif("--ecrire : .png placé à la main → .jpg ; .webp → .jpg", (P / "artiste-x.jpg").exists() and not (P / "artiste-x.png").exists()
      and (P / "choisie-w.jpg").exists() and not (P / "choisie-w.webp").exists())
verif("--ecrire : .jpg lourd placé à la main allégé EN PLACE (même nom)", (P / "fbx-1.jpg").stat().st_size < 200_000)
verif("--ecrire : .jpg déjà léger intact", (P / "fbx-2.jpg").read_bytes() == leger)
verif("--ecrire : une miniature par affiche", sorted(p.name for p in (P / "m").iterdir()) ==
      ["artiste-x.jpg", "choisie-w.jpg", "ext-aaaa.jpg", "fbx-1.jpg", "fbx-2.jpg"])
ev = (DEP / "events.json").read_text()
verif("events.json pointe vers les .jpg", J("ext-aaaa.jpg") in ev and J("choisie-w.jpg") in ev and ".png" not in ev and ".webp" not in ev)
verif("events.json : même mise en page (seules les adresses changent)",
      ev == fichiers["events.json"].replace("ext-aaaa.png", "ext-aaaa.jpg").replace("choisie-w.webp", "choisie-w.jpg"))
ref = json.loads((DEP / "images_refusees.json").read_text())
verif("images_refusees.json : la photo refusée reste refusée sous sa nouvelle adresse (adresse et morceau d'adresse)",
      J("ext-aaaa.jpg") in ref["adresses"] and ref["adresse_contient"] == ["posters/ext-aaaa.jpg"])
verif("images_refusees.json : une adresse d'un autre site (…/storage/posters/…png) n'est pas touchée",
      "https://encine.be/storage/posters/poster-x_600.png" in ref["adresses"])
ch = json.loads((DEP / "images_choisies.json").read_text())["images"]
verif("images_choisies.json : la photo choisie reste choisie (.jpg)", ch["e1"] == J("artiste-x.jpg") and ch["e2"]["image"] == J("choisie-w.jpg"))
verif("sorties_images.json et pages /sorties migrées", J("ext-aaaa.jpg") in json.loads((DEP / "sorties_images.json").read_text())
      and J("ext-aaaa.jpg") in (DEP / "sorties" / "liege.html").read_text())
vues = json.loads((DEP / "images_verifiees.json").read_text())["vues"]
verif("images_verifiees.json : « vues » migré (ext-aaaa.png → .jpg)", vues == {"ext-aaaa.jpg": "2026-12-19", "fbx-2.jpg": "2026-12-19"})
verif("rapport : affiches d'events.json plus légères", rapport["affiches_d_events_json"]["apres"]["Mo"] < rapport["affiches_d_events_json"]["avant"]["Mo"])
# refus côté robot sur ce dépôt migré
B.REFUSED_IMAGES_FILE = DEP / "images_refusees.json"
evs = [{"id": "a", "title": "A", "image": J("ext-aaaa.jpg")}] + [{"id": f"n{i}", "title": "N", "image": f"https://x.be/{i}.jpg"} for i in range(20)]
B.drop_refused_images(evs)
verif("après migration, le robot n'affiche pas la photo refusée", evs[0]["image"] is None)
# relancé : plus rien ne change
apres = etat(DEP)
with contextlib.redirect_stdout(io.StringIO()) as sortie:
    D.main(["--dossier", str(DEP), "--processus", "1", "--ecrire"])
r2 = json.loads(sortie.getvalue().split("\n", 1)[1])
verif("alleger_depot relancé : rien ne change (idempotent)", etat(DEP) == apres and r2["allegees"] == 0 and r2["png_webp_devenus_jpg"] == 0)
# une ancienne adresse .png revenue d'une autre branche : réparée au passage suivant
(DEP / "images_choisies.json").write_text(json.dumps({"images": {"e9": J("ext-aaaa.png")}}))
with contextlib.redirect_stdout(io.StringIO()):
    D.main(["--dossier", str(DEP), "--processus", "1", "--ecrire"])
verif("adresse .png revenue d'une autre branche : réécrite en .jpg", json.loads((DEP / "images_choisies.json").read_text())["images"]["e9"] == J("ext-aaaa.jpg"))

# ------------------------------------------------------------------ workflow
wf = (FEED / ".github" / "workflows" / "update.yml").read_text(encoding="utf-8")
i_pil, i_robot = wf.find("name: Installer Pillow"), wf.find("run: python3 -u build_events.py")
bloc = wf[i_pil:wf.find("- name:", i_pil)]              # l'étape Pillow seule, jusqu'à l'étape suivante
verif("workflow : Pillow installé avant le robot, sans bloquer s'il échoue",
      0 < i_pil < i_robot and "continue-on-error: true" in bloc and "pip install" in bloc)
verif("workflow : Pillow épinglé (.whl seulement, empreintes vérifiées), aucun secret dans l'étape",
      "--only-binary=:all:" in bloc and "--require-hashes -r .github/pillow.txt" in bloc and "secrets." not in bloc and "env:" not in bloc)
epingle = (FEED / ".github" / "pillow.txt").read_text()
verif(".github/pillow.txt : version exacte, uniquement des empreintes SHA-256",
      "pillow==13.0.0 " in epingle and epingle.count("--hash=sha256:") >= 10 and ">=" not in epingle)

verif("les vrais fichiers du dépôt n'ont pas bougé", empreinte_depot() == avant_depot)
shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{ok} OK, {ko} échec(s)")
sys.exit(1 if ko else 0)
