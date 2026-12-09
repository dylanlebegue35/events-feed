#!/usr/bin/env python3
"""Photos des événements de France (9/12/2026), sans réseau.

Utilisation : python3 tests/tester_photos_fr.py [dossier d'events-feed]

Ce qui est testé (faux réseau : aucune image n'est téléchargée, rien ne sort de la machine) :
- DATAtourisme : une adresse d'image donnée en liste est lue ; la grande version (Aveyron, 1 200 px) est essayée d'abord,
  la taille d'origine ensuite ; une photo de banque d'images (crédit) n'est jamais prise ;
- serveurs d'images ajoutés (Pyrénées-Orientales, Tourism System) acceptés, leurs imitations refusées ; Aveyron et
  Constellation refusés (relecture du 9/12 : 49 % et 40 % d'images refusées) ; « Chemin des crèches » sans vraie affiche ;
- banque d'images reconnue au nom du fichier (Unsplash, Pexels, Pixabay « market-3860952_960_720.jpg »), sans fausse alerte ;
- une affiche refusée à la main l'est sous toutes ses tailles ;
- photo du lieu : une salle Ticketmaster placée à 390 m de son lieu relu, ou écrite autrement (« ZENITH - SAINT ETIENNE »),
  reçoit sa photo ; jamais un bar ou un resto au nom voisin, jamais le château pour le nom de la commune, jamais au-delà de
  700 m, jamais un centre commercial pour le cinéma du même nom ;
- photos relues (fr/photos_choisies.json) : la salle seulement sous un nom noté et à moins de 1 km ; l'artiste seulement
  pour un concert ou un spectacle dont le titre est son nom ; adresse Wikimedia Commons seulement ; jamais à la place
  d'une vraie affiche ; refus à la main respectés ; fichier abîmé sans effet ; jamais pour un hommage (tribute, reprise,
  story, experience…) ; crédit avec licence libre et sans lien, sinon rien ; une image ne sort jamais avec un crédit vidé ;
- relecture du 9/12 : « Vieux-Saint-Vincent », « CGR Saint-Louis », église Saint-Pierre jamais pris pour la salle voisine ;
  le rapprochement élargi ne diffuse jamais une photo Google ; photo de lieu refusée à la main jamais donnée ; la photo
  Commons relue d'une salle passe avant une photo de lieu jamais relue.
Les vrais fichiers du dépôt ne sont jamais modifiés (le robot est copié dans un dossier temporaire).
"""
import gzip, json, pathlib, shutil, sys, tempfile, types
from datetime import datetime, timedelta

ICI = pathlib.Path(__file__).resolve()
FEED = pathlib.Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ICI.parents[1]
TMP = pathlib.Path(tempfile.mkdtemp(prefix="vivyo-photos-fr-"))
COPIE = TMP / "events-feed"
(COPIE / "fr" / "cache").mkdir(parents=True)
for f in FEED.glob("*.py"):
    shutil.copy2(f, COPIE / f.name)
for f in ("robot_fr.py", "photos_google_fr.py", "villes.json", "departements.json", "images_refusees.json", "photos_choisies.json"):
    if (FEED / "fr" / f).exists():
        shutil.copy2(FEED / "fr" / f, COPIE / "fr" / f)
sys.path.insert(0, str(COPIE / "fr"))
sys.path.insert(0, str(COPIE))
import robot_fr as R   # noqa: E402

ok = ko = 0


def verif(nom, cond):
    global ok, ko
    print(("OK   " if cond else "ÉCHEC ") + nom)
    ok, ko = ok + bool(cond), ko + (not cond)


# ------------------------------------------------------------------ 1. DATAtourisme : les images que la source donne vraiment
maintenant = datetime.now(R.PARIS_TZ).replace(tzinfo=None)
jour = (maintenant + timedelta(days=5)).date().isoformat()
AV = "https://medias.hit.enaveyron.fr/fiches/100099/images/1462281_8ce3e3d5-a288-4bd6-a7ea-ee02d46e3995/600.webp"


def dt_objet(i, reps):
    return {"@id": f"https://data.datatourisme.fr/10/0000000{i}-fce6-369b-b553-c8474656e14b", "@type": ["schema:Event", "MusicEvent"],
            "rdfs:label": {"@value": f"Concert numéro {i}", "@language": "fr"},
            "schema:startDate": {"@value": jour}, "schema:endDate": {"@value": jour},
            "isLocatedAt": {"schema:geo": {"schema:latitude": {"@value": "44.35"}, "schema:longitude": {"@value": "2.57"}},
                            "schema:address": {"schema:addressLocality": "Rodez", "schema:postalCode": "12000"}},
            "hasMainRepresentation": reps}


rep = lambda locs, credit="Mairie": {"ebucore:hasAnnotation": {"credits": credit},
                                     "ebucore:hasRelatedResource": {"ebucore:locator": locs}}
objets = [dt_objet(1, rep([{"@value": "https://cdt66.tourinsoft.com/upload/affiche-1.jpg", "@type": "xsd:anyURI"},
                           {"@value": "https://cdt66.tourinsoft.com/upload/affiche-2.jpg", "@type": "xsd:anyURI"}])),
          dt_objet(2, rep({"@value": AV, "@type": "xsd:anyURI"})),
          dt_objet(3, rep({"@value": "https://cdt66.tourinsoft.com/upload/concert.jpg"}, credit="Adobe Stock"))]
g = TMP / "dt.json.gz"
with gzip.open(g, "wt", encoding="utf-8") as f:
    f.write('{\n  "@graph": [{\n' + "\n    },{\n".join("\n".join("      " + l for l in json.dumps(o, indent=1).splitlines()[1:-1])
                                                    for o in objets) + "\n    }]\n}\n")
_run = R.subprocess.run
R.DT_FICHIER = TMP / "dt_copie.json.gz"


def faux_run(cmd, **kw):
    """Le « téléchargement » de DATAtourisme : notre petit fichier, complété de zéros (le robot refuse moins de 10 Mo ;
    gzip ignore les zéros après la fin du flux)."""
    if cmd and cmd[0] == "curl" and R.DT_URL in cmd:
        R.DT_FICHIER.write_bytes(g.read_bytes() + b"\0" * 10_000_001)
        return types.SimpleNamespace(returncode=0, stdout=b"", stderr=b"")
    return _run(cmd, **kw)


R.subprocess.run = faux_run
try:
    evs, _, sans = R.datatourisme([R.FRANCE], maintenant, maintenant + timedelta(days=60))
finally:
    R.subprocess.run = _run
par_id = {e["title"]: e for e in evs}
verif("DATAtourisme : une liste d'adresses d'images est lue (les deux affiches)",
      par_id.get("Concert numéro 1", {}).get("_images") == ["https://cdt66.tourinsoft.com/upload/affiche-1.jpg",
                                                          "https://cdt66.tourinsoft.com/upload/affiche-2.jpg"])
verif("DATAtourisme : l'Aveyron donne d'abord sa version de 1 200 px, puis la taille d'origine",
      par_id.get("Concert numéro 2", {}).get("_images") == [AV.replace("/600.webp", "/1200.webp"), AV])
verif("DATAtourisme : une photo créditée « Adobe Stock » n'est jamais prise", par_id.get("Concert numéro 3", {}).get("_images") == [])

# ------------------------------------------------------------------ 2. serveurs d'images et banques d'images
H = lambda u: bool(R.HOTES_IMAGES.match(u))
verif("serveurs ajoutés acceptés (Pyrénées-Orientales, Tourism System)",
      all(H(u) for u in ("https://cdt66.tourinsoft.com/upload/a.jpg", "https://medias.tourism-system.com/d/d/1_a.jpg")))
verif("serveurs retirés après relecture (Aveyron 49 %, Constellation 40 % d'images refusées) : jamais acceptés",
      not H(AV) and not H("https://cnstlltn.com/1024x768/x/a.jpg"))
_sa = R._titres_sans_affiche()
verif("« Chemin des crèches » : l'illustration commune à toutes les communes n'est jamais prise pour une affiche",
      bool(_sa and _sa.search(R.plat("Chemin des Crèches - Boulzicourt"))))
verif("imitations de ces serveurs refusées",
      not any(H(u) for u in ("https://cdt66.tourinsoft.com.piege.example/a.jpg", "https://medias.hit.enaveyron.fr.evil.example/a.jpg",
                             "https://faux-cnstlltn.com/a.jpg", "http://cdt66.tourinsoft.com/upload/a.jpg", "https://tourinsoft.com/a.jpg")))
banque = ("https://x.media.tourinsoft.eu/upload/annie-spratt-QKo-op-gR9I-unsplash.jpg",
          "https://x.media.tourinsoft.eu/upload/Generique-festival-musique-unsplash--1--3.jpg",
          "https://x.media.tourinsoft.eu/upload/pexels-betosval-16566938.jpg",
          "https://x.media.tourinsoft.eu/upload/christmas-market-6879085-1280.jpg",
          "https://x.media.tourinsoft.eu/upload/vinyl-2397021-960-720.jpg",
          "https://x.media.tourinsoft.eu/upload/market-3860952_960_720.jpg",
          "https://x.media.tourinsoft.eu/upload/danse-fotolia--1--2.jpg")
verif("banque d'images reconnue au nom du fichier (Unsplash, Pexels, Pixabay, Fotolia)", all(R.image_de_banque(u) for u in banque))
verif("pas de fausse alerte (Stockholm, affiche datée, photo d'appareil, page de PDF)",
      not any(R.image_de_banque(u) for u in ("https://a.fr/Stockholm-quartet.jpg", "https://a.fr/affiche-noel-2026-1.jpg",
                                             "https://a.fr/IMGP2915-2.jpg", "https://a.fr/878689_spectacle_page-0001.jpg",
                                             "https://a.fr/Gren-Seme.jpg", "https://a.fr/20261121-1280.jpg")))

# ------------------------------------------------------------------ 3. choix des images (faux téléchargement)
GRAND = AV.replace("/600.webp", "/1200.webp")
reponses = {}


def faux_verifier(u):
    v = reponses.get(u, {"ok": True, "w": 1200, "h": 800})
    R._cache_images[u] = dict(v, jour=datetime.now().date().isoformat())
    return R._cache_images[u]


R.verifier_image = faux_verifier
# le mécanisme des grandes versions reste (si un serveur de ce genre revient) : essayé avec l'Aveyron réautorisé pour le test
_hotes = R.HOTES_IMAGES
R.HOTES_IMAGES = __import__("re").compile(_hotes.pattern.replace("medias\\.tourism-system", "medias\\.hit\\.enaveyron\\.fr|medias\\.tourism-system"), _hotes.flags)
ev = lambda i, imgs, src="DATAtourisme (offices de tourisme)": {"id": f"dt-{i}", "title": f"Fête {i}", "source": src,
                                                                  "_images": list(imgs), "image_credit": "Mairie"}
R._cache_images.clear()
e1, e2, e3 = ev(1, [GRAND, AV]), ev(2, ["https://x.media.tourinsoft.eu/upload/christmas-market-6879085-1280.jpg"]), \
    ev(3, ["https://cdt66.tourinsoft.com/upload/affiche.jpg"])
R.choisir_images([e1, e2, e3], set())
verif("choix : la grande version est prise quand elle existe", e1["image"] == GRAND)
verif("choix : une image de banque (nom du fichier) n'est jamais prise", e2.get("image") is None)
verif("choix : une affiche d'un serveur ajouté est prise", e3["image"] == "https://cdt66.tourinsoft.com/upload/affiche.jpg")
R._cache_images.clear()
reponses[GRAND] = {"ok": False, "raison": "HTTP 404"}
e1 = ev(1, [GRAND, AV])
R.choisir_images([e1], set())
verif("choix : sans grande version (404), la taille d'origine est prise", e1["image"] == AV)
R._cache_images.clear()
reponses.clear()
e1 = ev(1, [GRAND, AV])
R.choisir_images([e1], {R.cle_image(GRAND)})
verif("choix : une affiche refusée à la main l'est sous toutes ses tailles (la petite ne revient pas)", e1.get("image") is None)
R.HOTES_IMAGES = _hotes

# ------------------------------------------------------------------ 4. photo du lieu : même salle, écrite autrement ou placée à côté
import math   # noqa: E402


def a_cote(lat, lon, metres, cap=0):
    return lat + metres / 111_320 * math.cos(math.radians(cap)), lon + metres / (111_320 * math.cos(math.radians(lat))) * math.sin(math.radians(cap))


import photos_google_fr as PG   # noqa: E402
PG.lire_cache = lambda: {}
BASE = (45.4396, 4.3878)


def essai(venue, lieu, metres, kind="theatre", city="Saint-Étienne"):
    la, lo = a_cote(*BASE, metres, 45)
    e = {"id": "tm-1", "title": "Spectacle", "venue": venue, "city": city, "lat": BASE[0], "lon": BASE[1], "image": None,
         "source": "Ticketmaster"}
    p = {"name": lieu, "kind": kind, "lat": la, "lon": lo, "image": "https://upload.wikimedia.org/a.jpg", "image_credit": "X"}
    R.photos_des_lieux([e], [p])
    return e.get("image") == p["image"]


verif("lieu : même nom, salle placée à 390 m par Ticketmaster → photo de la salle", essai("COMEDIE TRIOMPHE", "Comédie Triomphe", 390))
verif("lieu : même nom mais à 800 m → rien", not essai("COMEDIE TRIOMPHE", "Comédie Triomphe", 800))
verif("lieu : un bar du même nom à 390 m → rien (300 m pour un bar, comme avant)", not essai("Le Fil", "Le Fil", 390, kind="bar"))
verif("lieu : un bar du même nom à 200 m → photo (comme avant)", essai("Le Fil", "Le Fil", 200, kind="bar"))
verif("lieu : « ZENITH - SAINT ETIENNE » = « Zénith Saint-Étienne Métropole »",
      essai("ZENITH - SAINT ETIENNE", "Zénith Saint-Étienne Métropole", 300, city="St Etienne"))
verif("lieu : « LE CADRAN - PALAIS DES CONGRES » = « Le Cadran », « QUATTRO » = « Le Quattro »",
      essai("LE CADRAN - PALAIS DES CONGRES", "Le Cadran", 200) and essai("QUATTRO", "Le Quattro", 200))
verif("lieu : jamais un resto au nom voisin (« LE MONTORGUEIL - SCENE DES HALLES » / resto « Le Montorgueil »)",
      not essai("LE MONTORGUEIL - SCENE DES HALLES", "Le Montorgueil", 100, kind="restaurant"))
verif("lieu : jamais le château pour le nom de la commune (« Baugé » / « Château de Baugé »)",
      not essai("Baugé", "Château de Baugé", 100, kind="sight", city="Baugé-en-Anjou"))
verif("lieu : jamais le cinéma pour le centre commercial du même nom",
      not essai("Centre commercial Le Méridien", "Le Méridien", 100, kind="cinema"))
verif("lieu : un seul mot en commun ne suffit pas (« LE PALACE DE MONTATAIRE » / « Le Palace »)",
      not essai("LE PALACE DE MONTATAIRE", "Le Palace", 100, city="Montataire"))
verif("lieu : nom voisin mais à 600 m → rien", not essai("ZENITH - SAINT ETIENNE", "Zénith Saint-Étienne Métropole", 600, city="St Etienne"))
verif("lieu : une adresse de rue n'est jamais une salle", not essai("12 rue de la Comédie", "Comédie Triomphe", 50))
verif("lieu : la cathédrale Saint-Vincent n'est pas le « Vieux-Saint-Vincent »",
      not essai("Cathédrale Saint-Vincent", "Vieux-Saint-Vincent", 150, kind="sight", city="Mâcon")
      and not essai("Saint-Vincent", "Vieux-Saint-Vincent", 150, kind="sight", city="Mâcon"))
verif("lieu : le théâtre Saint-Louis n'est pas le cinéma « CGR Saint-Louis » voisin",
      not essai("Théâtre Saint-Louis", "CGR Saint-Louis", 150, kind="cinema", city="Pau"))
verif("lieu : le bar « Le Saint-Pierre » n'est pas l'église Saint-Pierre",
      not essai("Le Saint-Pierre", "Église Saint-Pierre", 100, kind="sight", city="Toulouse"))


def essai_img(venue, lieu, metres, image, kind="theatre"):
    la, lo = a_cote(*BASE, metres, 45)
    e = {"id": "tm-2", "title": "Spectacle", "venue": venue, "city": "Saint-Étienne", "lat": BASE[0], "lon": BASE[1], "image": None,
         "source": "Ticketmaster"}
    R.photos_des_lieux([e], [{"name": lieu, "kind": kind, "lat": la, "lon": lo, "image": image, "image_credit": "X"}])
    return e.get("image")


GOOGLE = "https://vivyo-inbox.dylanlebegue35.workers.dev/photo?ref=places/abc/photos/def"
verif("lieu : le rapprochement élargi ne diffuse jamais une photo Google (jamais relue) ; à moins de 300 m, comme avant",
      essai_img("COMEDIE TRIOMPHE", "Comédie Triomphe", 390, GOOGLE) is None
      and essai_img("ZENITH - SAINT ETIENNE", "Zénith Saint-Étienne Métropole", 200, GOOGLE) is None
      and essai_img("COMEDIE TRIOMPHE", "Comédie Triomphe", 200, GOOGLE) == GOOGLE)
REFUSEE = "https://www.le-fil.com/wp-content/uploads/2026/09/web_baratin.jpg"
verif("lieu : une photo de lieu refusée à la main (atelier d'enfants du Fil) n'est jamais donnée à un événement",
      essai_img("LE FIL", "Le Fil", 100, REFUSEE) is None)

# ------------------------------------------------------------------ 5. photos relues (fr/photos_choisies.json)
IMG_S = "https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/Transbordeur.jpg/1280px-Transbordeur.jpg"
IMG_A = "https://upload.wikimedia.org/wikipedia/commons/thumb/c/cd/Vianney_2019.jpg/1280px-Vianney_2019.jpg"
choisies = {"salles": [{"nom": "Le Transbordeur", "noms": ["LE TRANSBORDEUR"], "lat": 45.7787, "lon": 4.8595, "image": IMG_S,
                        "image_credit": "Auteur / Wikimedia Commons, CC BY-SA 4.0"},
                       {"nom": "Piège", "noms": ["LA SALLE PIEGE"], "lat": 45.0, "lon": 4.0, "image": "https://pixel-espion.example/a.jpg",
                        "image_credit": "X / Y"},
                       {"nom": "Piège 2", "noms": ["LA SALLE PIEGE 2"], "lat": 45.0, "lon": 4.0,
                        "image": "https://upload.wikimedia.org/wikipedia/commons/../../x.jpg", "image_credit": "X / Y"}],
            "artistes": [{"nom": "Vianney", "image": IMG_A, "image_credit": "Auteur / Wikimedia Commons, CC BY-SA 4.0"}]}
R.CHOISIES_FILE = TMP / "photos_choisies.json"
R.CHOISIES_FILE.write_text(json.dumps(choisies), encoding="utf-8")
R.REFUS_FILE = TMP / "refus.json"
R.REFUS_FILE.write_text(json.dumps({"images": []}), encoding="utf-8")
R._choisies = None
base = {"id": "tm-9", "title": "Concert", "category": "concert", "venue": "LE TRANSBORDEUR", "city": "Villeurbanne",
        "lat": 45.7790, "lon": 4.8600, "image": None, "source": "Ticketmaster"}


def choisie(**kw):
    e = dict(base, **kw)
    R.photos_choisies([e])
    return e.get("image")


verif("relues : la salle exacte, même nom, à 50 m → sa photo Commons", choisie() == IMG_S)
verif("relues : même nom mais à 3 km (une autre salle) → rien", choisie(lat=45.80, lon=4.89) is None)
verif("relues : un nom voisin ne suffit pas (« TRANSBORDEUR CLUB ») → rien", choisie(venue="TRANSBORDEUR CLUB") is None)
verif("relues : jamais à la place d'une vraie affiche", choisie(image="https://img.openagenda.com/main/a.jpg") == "https://img.openagenda.com/main/a.jpg")
verif("relues : l'artiste du titre (« VIANNEY - TOURNÉE 2027 ») pour un concert → sa photo, avant celle de la salle",
      choisie(title="VIANNEY - TOURNÉE 2027") == IMG_A and choisie(title="Vianney (supplémentaire)") == IMG_A)
verif("relues : jamais l'artiste pour un autre genre (atelier « Vianney ») ni pour un titre plus long (« Vianney et ses amis »)",
      choisie(title="Vianney", category="workshop") == IMG_S and choisie(title="Vianney et ses amis") == IMG_S)
verif("relues : une adresse hors de Wikimedia Commons ou avec « .. » n'est jamais prise",
      choisie(venue="LA SALLE PIEGE", lat=45.0, lon=4.0) is None and choisie(venue="LA SALLE PIEGE 2", lat=45.0, lon=4.0) is None)
verif("relues : jamais la photo de l'artiste pour un hommage, une reprise, une « story » ou une « experience »",
      all(choisie(title=t) == IMG_S for t in ("Vianney - Tribute", "VIANNEY : HOMMAGE", "Vianney (hommage)", "Vianney Cover Band",
                                              "Vianney - Reprises", "Vianney Story", "Vianney Experience", "Vianney - L'Expérience")))
lieu_relu = {"name": "Le Transbordeur", "kind": "concert", "lat": 45.7791, "lon": 4.8601, "image": "https://exemple.fr/jamais-relue.jpg"}
e_ = dict(base)
R.photos_des_lieux([e_], [lieu_relu])
verif("relues : la photo Commons relue de la salle passe avant une photo de lieu jamais relue", e_.get("image") == IMG_S)
mauvais = {"salles": [], "artistes": [
    {"nom": "Avec Lien", "image": IMG_A, "image_credit": "vl-media / https://vl-media.fr/ / Wikimedia Commons, CC BY 3.0"},
    {"nom": "Sans Licence", "image": IMG_A, "image_credit": "Auteur / Wikimedia Commons"},
    {"nom": "Licence Non Libre", "image": IMG_A, "image_credit": "Auteur / Wikimedia Commons, tous droits réservés"},
    {"nom": "Bon Credit", "image": IMG_A, "image_credit": "Auteur / Wikimedia Commons, CC0"}]}
R.CHOISIES_FILE.write_text(json.dumps(mauvais), encoding="utf-8")
R._choisies = None
verif("relues : crédit avec un lien, sans licence ou licence non libre → photo jamais prise ; CC0 accepté",
      choisie(title="Avec Lien") is None and choisie(title="Sans Licence") is None and choisie(title="Licence Non Libre") is None
      and choisie(title="Bon Credit") == IMG_A)
R.CHOISIES_FILE.write_text(json.dumps(choisies), encoding="utf-8")
R._choisies = None
_p = {"id": "tm-9", "title": "Concert", "category": "concert", "venue": "Salle", "city": "Lyon", "lat": 45.7, "lon": 4.8,
      "start": "2026-12-20T20:00:00", "end": "2026-12-20T23:00:00", "summary": "ok", "source": "Ticketmaster", "image": IMG_A}
q1 = R.propre(dict(_p, image_credit="Photo : X · vl-media / https://vl-media.fr/, CC BY 3.0"))
q2 = R.propre(dict(_p, image_credit="Photo : X · Auteur / Wikimedia Commons, CC BY 3.0"))
verif("propre : une image ne sort jamais avec un crédit vidé (lien dans le crédit → ni crédit ni image) ; crédit propre gardé",
      q1 and q1["image"] is None and q1["image_credit"] is None and q2 and q2["image"] == IMG_A and q2["image_credit"])
AFF = "https://cdt66.tourinsoft.com/upload/affiche.jpg"
q3 = R.propre(dict(_p, image=AFF, image_credit="Mairie, réservations au 06 12 34 56 78"))
q4 = R.propre(dict(_p, image="https://exemple.fr/salle.jpg", image_lieu=True, image_credit="Photo : Salle · www.arnaque.top"))
verif("propre : l'affiche propre d'un événement (sa source) reste si son crédit est vidé ; une photo de lieu, non",
      q3 and q3["image"] == AFF and q3["image_credit"] is None and q4 and q4["image"] is None)
R.REFUS_FILE.write_text(json.dumps({"images": [IMG_S]}), encoding="utf-8")
R._choisies = None
verif("relues : une photo refusée à la main ne revient pas", choisie() is None)
R.CHOISIES_FILE.write_text("{pas du json", encoding="utf-8")
R._choisies = None
verif("relues : un fichier abîmé ne donne rien (et ne bloque pas le robot)", choisie() is None)

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{ok} OK / {ko} échec(s)")
sys.exit(1 if ko else 0)
