#!/usr/bin/env python3
"""Photos Google gratuites du robot belge et photos des hôtels (8/12/2026), sans réseau ni clé.

Utilisation : python3 tests/tester_photos_gratuites.py [dossier d'events-feed]

Ce qui est testé (faux réseau : chaque appel à Google est noté, rien ne sort de la machine) :
- avec « photos_gratuites » : seulement les deux appels gratuits (masques « places.id » et « photos »), jamais la recherche
  payante, la clé seulement dans l'en-tête, regionCode BE ; deux recherches d'accord sinon rien ;
- une photo déjà trouvée n'est jamais perdue ni remplacée par celle d'un autre lieu ; sa référence ancienne est relue
  par la même fiche (1 appel) ; « closed » gardé tel quel ; refus à la main respectés ; nom trop vague pas cherché ;
- hôtels : ceux que l'app propose d'abord (5 plus proches à 3 km), hebergements.json garde tous ses hôtels et tous leurs
  champs, photos remises après une réécriture à la main, taille sous la limite de l'app, panne et temps du robot respectés ;
- sans le réglage : l'ancien fonctionnement (recherche payante du rattrapage), hebergements.json jamais touché ;
- le workflow enregistre hebergements.json et hebergements_photos.json (git add -A).
Les vrais fichiers du dépôt ne sont jamais modifiés (tout se passe dans un dossier temporaire).
"""
import contextlib, io, json, os, pathlib, shutil, sys, tempfile, time, urllib.error, urllib.request
from datetime import datetime, timedelta

ICI = pathlib.Path(__file__).resolve()
FEED = pathlib.Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ICI.parents[1]
sys.path.insert(0, str(FEED))
import build_events as B   # noqa: E402

ok = ko = 0


def verif(nom, cond):
    global ok, ko
    print(("OK   " if cond else "ÉCHEC ") + nom)
    ok, ko = ok + bool(cond), ko + (not cond)


avant_depot = {p: p.read_bytes() for p in (FEED / "hebergements.json", FEED / "google_store.json", FEED / "google_places.json")
               if p.exists()}
TMP = pathlib.Path(tempfile.mkdtemp(prefix="vivyo-photos-gratuites-"))
PROXY = "https://vivyo-inbox.dylanlebegue35.workers.dev/photo"
CLE = "CLE-TEST-NE-DOIT-JAMAIS-SORTIR-42"
JOUR = datetime.now().date()
il_y_a = lambda j: (JOUR - timedelta(days=j)).isoformat()

sauve = {k: getattr(B, k) for k in ("GOOGLE_CONFIG", "GOOGLE_STORE", "HEBERGEMENTS", "HEBERGEMENTS_PHOTOS", "_REVIEW",
                                    "DEBUT_ROBOT", "_google_search", "GRATUIT_PAR_SECONDE")}
B.GOOGLE_CONFIG, B.GOOGLE_STORE = TMP / "google_places.json", TMP / "google_store.json"
B.HEBERGEMENTS, B.HEBERGEMENTS_PHOTOS = TMP / "hebergements.json", TMP / "hebergements_photos.json"
B.GRATUIT_PAR_SECONDE = 10_000
B.DEBUT_ROBOT = time.time()
payants = []
B._google_search = lambda key, body, fields: (payants.append(fields), {"places": []})[1]

# ------------------------------------------------------------------ faux Google
envoyes, panne = [], {"code": None}
# nom → (id de la recherche dans le carré, id de la recherche « nom, ville »)
TABLE = {"Le Fossile": ("ChIJfossile0001", "ChIJfossile0001"), "Chez Voisin": ("ChIJvoisin00001", "ChIJautre000001"),
         "Musée Perdu": ("ChIJmauvais001", "ChIJautre000002"),
         "Hôtel Proche Un": ("ChIJhotel00001", "ChIJhotel00001"), "Hôtel Proche Deux": ("ChIJhotel00002", "ChIJhotel00002"),
         "Hôtel Proche Trois": ("ChIJhotel00003", "ChIJhotel00003"), "Hôtel Proche Quatre": ("ChIJhotel00004", "ChIJhotel00004"),
         "Hôtel Proche Cinq": ("ChIJhotel00005", "ChIJhotel00005"), "Hôtel Sixième": ("ChIJhotel00006", "ChIJhotel00006"),
         "Hôtel Lointain": ("ChIJhotel00007", "ChIJhotel00007"), "Hôtel Refusé": ("ChIJhotel00008", "ChIJhotel00008"),
         "Auberge Voisine": ("ChIJaubvois001", "ChIJautre000003")}
PHOTOS = {gid: [{"name": f"places/{gid}/photos/PH1", "authorAttributions": [{"displayName": "Marie"}]}]
          for a, _ in TABLE.values() for gid in [a]}
PHOTOS["ChIJvieux000001"] = [{"name": "places/ChIJvieux000001/photos/NEUVE", "authorAttributions": [{"displayName": "Jean"}]}]
DISPARUS = {"ChIJperdu000001"}


class _Rep:
    def __init__(self, data): self.data = json.dumps(data).encode()
    def read(self, n=-1): return self.data
    def __enter__(self): return self
    def __exit__(self, *a): return False


def faux_urlopen(req, timeout=None):
    corps = json.loads(req.data) if req.data else None
    envoyes.append({"url": req.full_url, "masque": req.get_header("X-goog-fieldmask"), "cle": req.get_header("X-goog-api-key"),
                    "corps": corps, "methode": req.get_method()})
    if panne["code"]:
        raise urllib.error.HTTPError(req.full_url, panne["code"], "non", {}, None)
    if corps is not None:
        a, b = TABLE.get(corps["textQuery"].split(",")[0], (None, None))
        gid = a if "locationRestriction" in corps else b
        return _Rep({"places": [{"id": gid}]} if gid else {})
    gid = req.full_url.rsplit("/", 1)[1]
    if gid in DISPARUS:
        raise urllib.error.HTTPError(req.full_url, 404, "non", {}, None)
    return _Rep({"photos": PHOTOS.get(gid, [])})


def seulement_gratuits(liste):
    return bool(liste) and all((e["url"] == "https://places.googleapis.com/v1/places:searchText" and e["masque"] == "places.id"
                                and e["methode"] == "POST") or
                               (e["url"].startswith("https://places.googleapis.com/v1/places/") and e["masque"] == "photos"
                                and e["methode"] == "GET" and e["corps"] is None) for e in liste)


def config(**kw):
    c = {"enabled": True, "photo_proxy": PROXY, "cities": [], "photos_par_passage": 3}
    c.update(kw)
    B.GOOGLE_CONFIG.write_text(json.dumps(c, ensure_ascii=False), encoding="utf-8")


lieu = lambda i, nom, kind="museum", **kw: dict({"id": f"osm-node-{i}", "name": nom, "kind": kind, "kind_label": kind,
                                                 "city": "Liège", "lat": 50.64 + i / 10000, "lon": 5.57, "image": None}, **kw)
img = lambda gid, ph="ANCIENNE": f"{PROXY}?ref=places/{gid}/photos/{ph}"

_urlopen = urllib.request.urlopen
urllib.request.urlopen = faux_urlopen
os.environ["GOOGLE_PLACES_KEY"] = CLE
journal = io.StringIO()
try:
    # ============================================================== 1. lieux, avec « photos_gratuites »
    config(photos_gratuites=True)
    stock = {"osm-node-1": {"image": img("ChIJvieux000001"), "image_credit": "Paul · Google Maps", "closed": False, "seen": il_y_a(40)},
             "osm-node-2": {"image": img("ChIJferme000001"), "image_credit": "Google Maps", "closed": True, "seen": il_y_a(40)},
             "osm-node-3": {"image": img("ChIJperdu000001"), "image_credit": "Luc · Google Maps", "closed": False, "seen": il_y_a(40)},
             "osm-node-4": {"image": img("ChIJrecent00001"), "image_credit": "Google Maps", "closed": False, "seen": il_y_a(3)},
             "osm-node-9": {"image": img("ChIJrefuse00001"), "image_credit": "Google Maps", "closed": False, "seen": il_y_a(40)}}
    B.GOOGLE_STORE.write_text(json.dumps({"last_run": datetime.now().isoformat(timespec="seconds"), "bars": [], "photos": stock}))
    B._REVIEW = {"photo_google_refusee": ["osm-node-9", "osm-node-10"]}
    lieux = [lieu(1, "Château Vieux"), lieu(2, "Bar Fermé", "bar"), lieu(3, "Musée Perdu"), lieu(4, "Salle Récente"),
             lieu(5, "Le Fossile", "restaurant"), lieu(6, "Chez Voisin", "restaurant"), lieu(7, "Le Bar", "bar"),
             lieu(8, "Galerie Belle", image="https://upload.wikimedia.org/x.jpg"), lieu(9, "Musée Refusé"), lieu(10, "Le Refus Neuf", "bar")]
    with contextlib.redirect_stdout(journal), contextlib.redirect_stderr(journal):
        sortie = {p["id"]: p for p in B.google_places([dict(p) for p in lieux])}
    st = json.loads(B.GOOGLE_STORE.read_text())["photos"]
    verif("lieux : seulement les deux appels gratuits sont partis (adresse, masque, méthode)", seulement_gratuits(envoyes))
    verif("lieux : la recherche payante (_google_search) n'est jamais appelée", payants == [])
    verif("lieux : aucun champ payant demandé (nom, position, note, photos dans une recherche)",
          not any(m in json.dumps(envoyes) for m in ("displayName", "location\"", "rating", "formattedAddress", "places.photos", "businessStatus")))
    verif("lieux : la clé part seulement dans l'en-tête", all(e["cle"] == CLE and CLE not in e["url"] and CLE not in json.dumps(e["corps"])
                                                             for e in envoyes))
    verif("lieux : les recherches visent la Belgique (regionCode BE)",
          all(e["corps"]["regionCode"] == "BE" for e in envoyes if e["corps"]))
    verif("lieux : deux recherches d'accord → la photo du lieu, avec son auteur",
          sortie["osm-node-5"].get("image") == img("ChIJfossile0001", "PH1") and sortie["osm-node-5"]["image_credit"] == "Marie · Google Maps")
    verif("lieux : deux recherches en désaccord → pas de photo, et ses photos ne sont même pas demandées",
          not sortie["osm-node-6"].get("image") and not any("ChIJvoisin" in e["url"] or "ChIJautre" in e["url"] for e in envoyes)
          and st["osm-node-6"]["image"] is None)
    verif("lieux : une référence de plus de 30 jours est relue par la même fiche (1 appel), « closed » gardé",
          sum(1 for e in envoyes if "ChIJvieux000001" in e["url"]) == 1 and st["osm-node-1"]["image"] == img("ChIJvieux000001", "NEUVE")
          and st["osm-node-1"]["seen"] == JOUR.isoformat() and st["osm-node-1"]["closed"] is False
          and sortie["osm-node-1"]["image"] == img("ChIJvieux000001", "NEUVE"))
    verif("lieux : fiche disparue et nouvelle recherche ratée → la photo déjà trouvée reste (essai noté, date gardée)",
          st["osm-node-3"]["image"] == img("ChIJperdu000001") and st["osm-node-3"]["seen"] == il_y_a(40)
          and st["osm-node-3"]["essai"] == JOUR.isoformat() and sortie["osm-node-3"]["image"] == img("ChIJperdu000001"))
    verif("lieux : un lieu fermé selon Google reste fermé (rien relu, toujours écarté)",
          st["osm-node-2"]["closed"] is True and "osm-node-2" not in sortie and not any("ChIJferme" in e["url"] for e in envoyes))
    verif("lieux : une référence récente n'est pas relue", not any("ChIJrecent" in e["url"] for e in envoyes))
    verif("lieux : photo refusée à la main → ni relue, ni cherchée, ni mise",
          not any("Refus" in json.dumps(e["corps"] or {}, ensure_ascii=False) or "ChIJrefuse" in e["url"] for e in envoyes)
          and not sortie["osm-node-9"].get("image") and "osm-node-10" not in st)
    verif("lieux : un nom trop vague (« Le Bar ») n'est pas cherché",
          not any(e["corps"] and e["corps"]["textQuery"] in ("Le Bar", "Le Bar, Liège") for e in envoyes))
    verif("lieux : une photo relue à l'œil n'est ni cherchée ni remplacée",
          sortie["osm-node-8"]["image"] == "https://upload.wikimedia.org/x.jpg" and not any("Galerie" in json.dumps(e["corps"] or {}) for e in envoyes))
    verif("lieux : aucune photo déjà trouvée n'est perdue dans google_store.json",
          all(st[k].get("image") for k, v in stock.items() if v.get("image")))
    verif("lieux : la clé n'est ni dans google_store.json ni dans le journal",
          CLE not in B.GOOGLE_STORE.read_text() and CLE not in journal.getvalue() and CLE not in json.dumps(B.REPORT, ensure_ascii=False))
    n1 = len(envoyes)
    with contextlib.redirect_stdout(io.StringIO()):
        B.google_places([dict(p) for p in lieux])
    verif("lieux : au passage suivant, rien n'est redemandé (sauf l'essai raté, pas avant 7 jours)", len(envoyes) == n1)
    # semaine due : les listes « top » restent payantes, mais l'étape 2 payante des photos est sautée
    s = json.loads(B.GOOGLE_STORE.read_text())
    s["last_run"] = "2020-01-01T00:00:00"
    B.GOOGLE_STORE.write_text(json.dumps(s))
    config(photos_gratuites=True, cities=[{"name": "Liège", "lat": 50.64, "lon": 5.57, "radius_m": 2000, "top": 5}],
           jours_villes=29)
    payants.clear()
    B.ouvrir_budget(f"{B._mois_google()} 50 50 50")      # 25/12/2026 : sans budget réservé, aucune recherche payante
    with contextlib.redirect_stdout(io.StringIO()):
        B.google_places([dict(p) for p in lieux] + [lieu(20, "Planétarium Neuf")])
    verif("semaine : les listes « top » gardent leur recherche (payante), mais aucune recherche payante de photo",
          len(payants) == 1 and "rating" in payants[0]
          and json.loads(B.GOOGLE_STORE.read_text())["last_run"][:10] == JOUR.isoformat())
    verif("semaine : le lieu nouveau est cherché par les appels gratuits", any(e["corps"] and e["corps"]["textQuery"] == "Planétarium Neuf"
                                                                             for e in envoyes[n1:]))
    config(photos_gratuites=True)
    # panne
    s = json.loads(B.GOOGLE_STORE.read_text())
    panne["code"] = 429
    with contextlib.redirect_stdout(io.StringIO()):
        sortie_p = {p["id"]: p for p in B.google_places([dict(p) for p in lieux] + [lieu(21, "Moulin Inconnu"), lieu(22, "Abbaye Inconnue")])}
    panne["code"] = None
    st_p = json.loads(B.GOOGLE_STORE.read_text())["photos"]
    verif("lieux : quota dépassé (429) → arrêt propre, photos déjà trouvées toujours là, erreur notée sans la clé",
          sortie_p["osm-node-5"].get("image") and all(st_p[k].get("image") == v.get("image") for k, v in s["photos"].items())
          and any(r.get("source") == "Google : photos des lieux (gratuit)" and "429" in str(r.get("erreur")) for r in B.REPORT)
          and CLE not in json.dumps(B.REPORT, ensure_ascii=False))
    # temps du robot
    n2 = len(envoyes)
    B.DEBUT_ROBOT = time.time() - 27 * 60
    with contextlib.redirect_stdout(io.StringIO()):
        B.google_places([dict(p) for p in lieux] + [lieu(23, "Tour Tardive")])
    B.DEBUT_ROBOT = time.time()
    verif("lieux : après 25 min de robot, aucun appel (le passage finit à temps)", len(envoyes) == n2)
    # garde-fou du module : un masque payant ne part jamais
    G = B._google_gratuit()
    refuse = []
    for url, masque, corps in (("https://places.googleapis.com/v1/places:searchText", "places.id,places.photos", {"textQuery": "x"}),
                               ("https://places.googleapis.com/v1/places/ChIJfossile0001", "photos,rating", None)):
        try:
            G.appel(url, masque, corps, cle=CLE)
            refuse.append(False)
        except G.Panne:
            refuse.append(True)
    verif("garde-fou : un masque payant est refusé avant de partir", all(refuse) and len(envoyes) == n2)
    src = pathlib.Path(B.__file__).read_text(encoding="utf-8")
    corps_gratuit = src[src.index("def _google_gratuit"):src.index("# ============================================================ Notes Google")]
    verif("garde-fou : le chemin gratuit n'appelle jamais _google_search, _google_appel ni curl",
          "_google_search(" not in corps_gratuit and "_google_appel(" not in corps_gratuit and "curl" not in corps_gratuit
          and "subprocess" not in corps_gratuit)

    # ============================================================== 2. hôtels
    envoyes.clear()
    ev = {"id": "e1", "lat": 50.5, "lon": 4.5}
    dlat = lambda km: 50.5 + km / 111.2
    hotels = [{"id": f"osm-node-{100 + i}", "name": nom, "kind": "hotel", "kind_label": "Hôtel", "city": "Ville",
               "lat": round(dlat(km), 6), "lon": 4.5, "website": "https://hotel.example/", "address": f"Rue {i}"}
              for i, (nom, km) in enumerate([("Hôtel Lointain", 3.5), ("Hôtel Proche Un", 0.2), ("Hôtel Proche Deux", 0.4),
                                             ("Hôtel Proche Trois", 0.6), ("Hôtel Proche Quatre", 0.8), ("Hôtel Proche Cinq", 1.0),
                                             ("Hôtel Sixième", 1.2), ("Hôtel Refusé", 0.1), ("Auberge Voisine", 2.0)])]
    hotels.append({"id": "osm-node-200", "name": "Gîte Photo", "kind": "guest_house", "kind_label": "Chambres d'hôtes",
                   "lat": 50.5, "lon": 4.5, "image": "https://gite.example/photo.jpg", "image_credit": "Le gîte"})
    tete = '{"generated":"2026-12-03T18:34:12Z","licence":"© les contributeurs d\'OpenStreetMap (ODbL)","places":[\n'
    fichier_main = tete + ",\n".join(json.dumps(h, ensure_ascii=False, separators=(",", ":")) for h in hotels) + "\n]}\n"
    B.HEBERGEMENTS.write_text(fichier_main, encoding="utf-8")
    prio = B.hebergements_prioritaires(hotels, [ev, dict(ev, id="e2"), {"id": "e3", "lat": None}])
    verif("hôtels : proposables = les 5 plus proches à 3 km au plus (pas le 6e, pas celui à 3,5 km)",
          prio == {"osm-node-101", "osm-node-102", "osm-node-103", "osm-node-200", "osm-node-107"})
    B._REVIEW = {"photo_google_refusee": ["osm-node-107"]}
    config(photos_gratuites=True, hebergements_par_passage=3)
    with contextlib.redirect_stdout(io.StringIO()):
        B.photos_hebergements([ev])
    lus = {p["id"]: p for p in json.loads(B.HEBERGEMENTS.read_text())["places"]}
    cherches = [e["corps"]["textQuery"] for e in envoyes if e["corps"] and "locationRestriction" in e["corps"]]
    verif("hôtels : seulement les deux appels gratuits, regionCode BE, clé dans l'en-tête seulement",
          seulement_gratuits(envoyes) and all(e["corps"]["regionCode"] == "BE" for e in envoyes if e["corps"])
          and all(e["cle"] == CLE and CLE not in e["url"] for e in envoyes))
    verif("hôtels : au plus « hebergements_par_passage », les proposables d'abord, jamais un refusé ni un hôtel qui a sa photo",
          cherches == ["Hôtel Proche Un", "Hôtel Proche Deux", "Hôtel Proche Trois"])
    verif("hôtels : photo mise (lien de notre Worker, https, auteur crédité)",
          lus["osm-node-101"].get("image") == img("ChIJhotel00001", "PH1") and lus["osm-node-101"]["image_credit"] == "Marie · Google Maps")
    original = {h["id"]: h for h in hotels}
    verif("hôtels : aucun hôtel perdu, tous les champs gardés, seuls image et image_credit ajoutés",
          len(lus) == len(hotels) and all({k: v for k, v in lus[i].items() if k not in ("image", "image_credit")}
                                          == {k: v for k, v in h.items() if k not in ("image", "image_credit")} for i, h in original.items()))
    verif("hôtels : la photo à lui d'un hôtel n'est jamais touchée", lus["osm-node-200"]["image"] == "https://gite.example/photo.jpg"
          and lus["osm-node-200"]["image_credit"] == "Le gîte")
    t1 = B.HEBERGEMENTS.read_text()
    verif("hôtels : en-tête (generated, licence) gardé, une ligne par hôtel", t1.startswith(tete) and t1.count("\n") == len(hotels) + 2)
    mem = json.loads(B.HEBERGEMENTS_PHOTOS.read_text())["photos"]
    verif("hôtels : mémoire à part (hebergements_photos.json), sans la clé", set(mem) == {"osm-node-101", "osm-node-102", "osm-node-103"}
          and CLE not in B.HEBERGEMENTS_PHOTOS.read_text() and CLE not in t1)
    config(photos_gratuites=True, hebergements_par_passage=500)
    with contextlib.redirect_stdout(io.StringIO()):
        B.photos_hebergements([ev])
    lus = {p["id"]: p for p in json.loads(B.HEBERGEMENTS.read_text())["places"]}
    mem = json.loads(B.HEBERGEMENTS_PHOTOS.read_text())["photos"]
    verif("hôtels : au passage suivant, les autres (même pas proposables) ; désaccord → rien",
          lus["osm-node-100"].get("image") and not lus["osm-node-108"].get("image") and mem["osm-node-108"]["statut"] == "pas_sur"
          and not lus["osm-node-107"].get("image") and "osm-node-107" not in mem)
    n3 = len(envoyes)
    # build_hebergements.py réécrit le fichier (sans photos) : le passage suivant, même sans clé, les remet
    os.environ.pop("GOOGLE_PLACES_KEY", None)
    B.HEBERGEMENTS.write_text(fichier_main, encoding="utf-8")
    with contextlib.redirect_stdout(io.StringIO()):
        B.photos_hebergements([ev])
    t2 = B.HEBERGEMENTS.read_text()
    verif("hôtels : après une réécriture à la main, les photos reviennent (sans clé, sans appel)",
          len(envoyes) == n3 and json.loads(t2)["places"][1].get("image") == img("ChIJhotel00001", "PH1"))
    with contextlib.redirect_stdout(io.StringIO()):
        B.photos_hebergements([ev])
    verif("hôtels : rien de changé → le fichier est identique", B.HEBERGEMENTS.read_text() == t2)
    B._REVIEW = {"photo_google_refusee": ["osm-node-101"]}
    with contextlib.redirect_stdout(io.StringIO()):
        B.photos_hebergements([ev])
    lus = {p["id"]: p for p in json.loads(B.HEBERGEMENTS.read_text())["places"]}
    verif("hôtels : photo refusée ensuite à la main → retirée du fichier (la mémoire la garde)",
          not lus["osm-node-101"].get("image") and "image_credit" not in lus["osm-node-101"]
          and json.loads(B.HEBERGEMENTS_PHOTOS.read_text())["photos"]["osm-node-101"]["statut"] == "ok")
    B._REVIEW = {"photo_google_refusee": ["osm-node-107"]}
    os.environ["GOOGLE_PLACES_KEY"] = CLE
    # vieille référence : relue par la même fiche (1 appel) ; panne : rien de perdu
    m = json.loads(B.HEBERGEMENTS_PHOTOS.read_text())
    m["photos"]["osm-node-101"]["seen"] = il_y_a(40)
    m["photos"]["osm-node-102"]["seen"] = il_y_a(40)
    B.HEBERGEMENTS_PHOTOS.write_text(json.dumps(m, ensure_ascii=False))
    panne["code"] = 503
    with contextlib.redirect_stdout(io.StringIO()):
        B.photos_hebergements([ev])
    panne["code"] = None
    m2 = json.loads(B.HEBERGEMENTS_PHOTOS.read_text())["photos"]
    lus = {p["id"]: p for p in json.loads(B.HEBERGEMENTS.read_text())["places"]}
    verif("hôtels : panne de Google (503) → arrêt propre, mémoire et photos intactes",
          m2["osm-node-101"]["ref"] == m["photos"]["osm-node-101"]["ref"] and lus["osm-node-102"].get("image")
          and any(r.get("source") == "Google : photos des hôtels (gratuit)" and "503" in str(r.get("erreur")) for r in B.REPORT))
    n4 = len(envoyes)
    with contextlib.redirect_stdout(io.StringIO()):
        B.photos_hebergements([ev])
    verif("hôtels : référence de plus de 30 jours relue par sa fiche seulement (1 appel chacune, aucune recherche)",
          len(envoyes) == n4 + 2 and all(e["corps"] is None for e in envoyes[n4:]))
    n5 = len(envoyes)
    m = json.loads(B.HEBERGEMENTS_PHOTOS.read_text())
    m["photos"]["osm-node-103"]["seen"] = il_y_a(40)
    B.HEBERGEMENTS_PHOTOS.write_text(json.dumps(m, ensure_ascii=False))
    B.DEBUT_ROBOT = time.time() - 28 * 60
    with contextlib.redirect_stdout(io.StringIO()):
        B.photos_hebergements([ev])
    B.DEBUT_ROBOT = time.time()
    verif("hôtels : après 27 min de robot, aucun appel, mais les photos restent appliquées",
          len(envoyes) == n5 and json.loads(B.HEBERGEMENTS.read_text())["places"][2].get("image"))
    # taille : jamais au-delà de la limite donnée
    d = json.loads(B.HEBERGEMENTS.read_text())
    B.appliquer_photos_hebergements(d, {}, set(), PROXY, prio)          # mémoire vide : nos photos Google retirées
    base = len(B._texte_hebergements(d).encode())
    mem = B._lire_memoire_hebergements()
    mises = B.appliquer_photos_hebergements(d, mem, set(), PROXY, prio, limite=base + 150)
    verif("hôtels : la taille reste sous la limite (photos en trop laissées de côté, les proposables d'abord)",
          mises == 1 and len(B._texte_hebergements(d).encode()) <= base + 150
          and next(p for p in d["places"] if p.get("image", "").startswith(PROXY))["id"] in prio)

    # ============================================================== 3. sans le réglage : l'ancien fonctionnement
    envoyes.clear()
    payants.clear()
    config()                                            # pas de « photos_gratuites »
    B.GOOGLE_STORE.write_text(json.dumps({"last_run": datetime.now().isoformat(timespec="seconds"), "bars": [], "photos": {}}))
    B.HEBERGEMENTS.write_text(fichier_main, encoding="utf-8")
    B.HEBERGEMENTS_PHOTOS.unlink()
    with contextlib.redirect_stdout(io.StringIO()):
        B.google_places([lieu(30, "Château Ancien"), lieu(31, "Moulin Ancien")])
        r = B.photos_hebergements([ev])
    verif("sans le réglage : le rattrapage garde sa recherche payante d'avant, aucun appel gratuit",
          len(payants) == 2 and all(f == "places.id,places.displayName,places.location,places.businessStatus,places.photos" for f in payants)
          and envoyes == [])
    verif("sans le réglage : hebergements.json n'est pas touché, pas de mémoire des hôtels",
          r is None and B.HEBERGEMENTS.read_text() == fichier_main and not B.HEBERGEMENTS_PHOTOS.exists())
    config(photos_gratuites=False)
    with contextlib.redirect_stdout(io.StringIO()):
        r = B.photos_hebergements([ev])
    verif("« photos_gratuites »: false = comme sans le réglage", r is None and envoyes == [] and B.HEBERGEMENTS.read_text() == fichier_main)
    # ============================================================== 4. revue de sécurité du 9/12
    # lieu renommé sur OpenStreetMap : un autre commerce (ni l'ancienne photo, ni « fermé ») ; entrée sans nom : inchangée
    envoyes.clear()
    config(photos_gratuites=True)
    B._REVIEW = {"photo_google_refusee": []}
    B.GOOGLE_STORE.write_text(json.dumps({"last_run": datetime.now().isoformat(timespec="seconds"), "bars": [], "photos": {
        "osm-node-40": {"image": img("ChIJancien00001"), "image_credit": "X · Google Maps", "closed": True, "seen": il_y_a(3),
                        "nom": "Ancien Café Truc"},
        "osm-node-41": {"image": img("ChIJsansnom0001"), "image_credit": "Google Maps", "closed": True, "seen": il_y_a(3)},
        "osm-node-42": {"image": img("ChIJmemenom0001"), "image_credit": "Google Maps", "closed": False, "seen": il_y_a(3),
                        "nom": "Château Même"},
        "osm-node-43": {"image": img("ChIJrenom000001"), "image_credit": "Y · Google Maps", "closed": False, "seen": il_y_a(3),
                        "nom": "Vieux Nom Bidule"}}}))
    lieux_r = [lieu(40, "Nouveau Resto Machin", "restaurant"), lieu(41, "Bar Sans Nom Noté", "bar"), lieu(42, "Château Même"),
               lieu(43, "Le Fossile", "restaurant")]
    with contextlib.redirect_stdout(io.StringIO()):
        sortie_r = {p["id"]: p for p in B.google_places([dict(p) for p in lieux_r])}
    st_r = json.loads(B.GOOGLE_STORE.read_text())["photos"]
    verif("renommé : plus caché comme « fermé », sans l'ancienne photo, cherché comme un lieu neuf ; nom noté",
          "osm-node-40" in sortie_r and not sortie_r["osm-node-40"].get("image") and st_r["osm-node-40"]["closed"] is False
          and st_r["osm-node-40"]["nom"] == "Nouveau Resto Machin"
          and any(e["corps"] and e["corps"]["textQuery"] == "Nouveau Resto Machin" for e in envoyes))
    verif("renommé : la nouvelle fiche trouvée remplace l'ancienne photo (celle de l'autre commerce)",
          sortie_r["osm-node-43"].get("image") == img("ChIJfossile0001", "PH1") and st_r["osm-node-43"]["nom"] == "Le Fossile")
    verif("entrée notée sans nom : pas « renommée » (toujours fermée, pas recherchée) ; même nom : photo gardée",
          "osm-node-41" not in sortie_r and st_r["osm-node-41"]["closed"] is True
          and not any(e["corps"] and "Sans Nom" in e["corps"]["textQuery"] for e in envoyes)
          and sortie_r["osm-node-42"].get("image") == img("ChIJmemenom0001"))
    # hôtels renommés et noms génériques
    envoyes.clear()
    h_r = [{"id": "osm-node-300", "name": "Hôtel Nouveau Machin", "kind": "hotel", "kind_label": "Hôtel", "city": "Spa", "lat": 50.49, "lon": 5.86},
           {"id": "osm-node-301", "name": "Bed & Breakfast", "kind": "guest_house", "kind_label": "Chambres d'hôtes", "city": "Spa", "lat": 50.49, "lon": 5.87},
           {"id": "osm-node-302", "name": "Hôtel Spa", "kind": "hotel", "kind_label": "Hôtel", "city": "Spa", "lat": 50.49, "lon": 5.88},
           {"id": "osm-node-303", "name": "L'Auberge", "kind": "hostel", "kind_label": "Auberge de jeunesse", "city": "Spa", "lat": 50.49, "lon": 5.89}]
    B.HEBERGEMENTS.write_text(tete + ",\n".join(json.dumps(h, ensure_ascii=False, separators=(",", ":")) for h in h_r) + "\n]}\n", encoding="utf-8")
    B._ecrire_memoire_hebergements({"osm-node-300": {"statut": "ok", "nom": "Ancien Hôtel Truc", "ref": "places/ChIJancienH0001/photos/A",
                                                     "credit": "Google Maps", "seen": il_y_a(3)}})
    with contextlib.redirect_stdout(io.StringIO()):
        B.photos_hebergements([])
    lus = {p["id"]: p for p in json.loads(B.HEBERGEMENTS.read_text())["places"]}
    mem = B._lire_memoire_hebergements()
    textes = [e["corps"]["textQuery"] for e in envoyes if e["corps"]]
    verif("hôtel renommé : pas l'ancienne photo, cherché de nouveau, nouveau nom noté",
          not lus["osm-node-300"].get("image") and "Hôtel Nouveau Machin" in textes and mem["osm-node-300"]["nom"] == "Hôtel Nouveau Machin"
          and mem["osm-node-300"]["statut"] != "ok")
    verif("hôtels au nom générique (« Bed & Breakfast », « Hôtel Spa » à Spa, « L'Auberge ») jamais cherchés",
          not any(x.split(",")[0] in ("Bed & Breakfast", "Hôtel Spa", "L'Auberge") for x in textes)
          and not B.nom_hotel_cherchable("Hôtel Liège", "Liège") and not B.nom_hotel_cherchable("Chambres d'hôtes", "")
          and B.nom_hotel_cherchable("Hotel Ibis", "Liège") and B.nom_hotel_cherchable("B&B Les Tilleuls", "Spa"))
    # lecture coupée (http.client) : arrêt propre, mémoire sauvegardée
    import http.client

    class _Coupee(_Rep):
        def read(self, n=-1): raise http.client.IncompleteRead(b"{")

    vrai_faux = urllib.request.urlopen
    urllib.request.urlopen = lambda req, timeout=None: (envoyes.append({"url": req.full_url}), _Coupee({}))[1]
    B._ecrire_memoire_hebergements({})
    rep_av = len(B.REPORT)
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            B.photos_hebergements([])
        plante = False
    except Exception:
        plante = True
    urllib.request.urlopen = vrai_faux
    verif("lecture coupée (IncompleteRead) : arrêt propre du lot, mémoire écrite, erreur notée",
          not plante and json.loads(B.HEBERGEMENTS_PHOTOS.read_text())["photos"] == {}
          and any("IncompleteRead" in str(r.get("erreur")) for r in B.REPORT[rep_av:]))
finally:
    urllib.request.urlopen = _urlopen
    os.environ.pop("GOOGLE_PLACES_KEY", None)
    for k, v in sauve.items():
        setattr(B, k, v)

# ============================================================== 4. vrais fichiers du dépôt (lecture seule)
vrai = json.loads((FEED / "hebergements.json").read_text(encoding="utf-8"))
evs = json.loads((FEED / "events.json").read_text(encoding="utf-8"))["events"]
prio = B.hebergements_prioritaires(vrai["places"], evs)
print(f"     (hôtels proposables aujourd'hui : {len(prio)} sur {len(vrai['places'])})")
verif("vrais fichiers : des hôtels proposables trouvés autour des événements", 0 < len(prio) <= len(vrai["places"]))
# le réglage « photos_google_publiees » du vrai fichier ne concerne pas ce contrôle de taille (tester_photos_repli.py le teste)
_cfg = TMP / "google_places_reel.json"
_cfg.write_text(json.dumps(dict(json.loads(B.GOOGLE_CONFIG.read_text()), photos_google_publiees=True)), encoding="utf-8")
B.GOOGLE_CONFIG = _cfg
plein = {p["id"]: {"statut": "ok", "nom": p["name"], "seen": JOUR.isoformat(), "credit": "Jean-Baptiste Dupont · Google Maps",
                   "ref": f"places/ChIJ{'x' * 23}/photos/{'A' * 420}"} for p in vrai["places"]}
copie = json.loads(json.dumps(vrai))
mises = B.appliquer_photos_hebergements(copie, plein, set(), PROXY, prio)
taille = len(B._texte_hebergements(copie).encode())
print(f"     (avec une photo pour chaque hôtel : {taille // 1000} Ko)")
verif("vrais fichiers : une photo pour CHAQUE hôtel tient sous la limite du robot (6 Mo) et de l'app (8 Mo)",
      mises == len(vrai["places"]) - sum(1 for p in vrai["places"] if p.get("image") and not str(p["image"]).startswith(PROXY))
      and taille <= B.HEBERGEMENTS_MAX_OCTETS < 8_000_000)
verif("vrais fichiers : chaque lien de photo reste sous la limite de l'app (2 000 caractères)",
      all(len(p["image"]) <= 2000 for p in copie["places"] if p.get("image")))
wf = (FEED / ".github" / "workflows" / "update.yml")
w = wf.read_text(encoding="utf-8") if wf.exists() else ""
gi = (FEED / ".gitignore").read_text(encoding="utf-8") if (FEED / ".gitignore").exists() else ""
verif("workflow : enregistre tout (git add -A), donc hebergements.json et hebergements_photos.json ; rien d'ignoré",
      "git add -A" in w and "hebergements" not in gi)
apres_depot = {p: p.read_bytes() for p in avant_depot}
verif("les vrais fichiers du dépôt ne sont pas modifiés par ce test", apres_depot == avant_depot)
import re as _re, subprocess as _sp   # noqa: E402
src_b = pathlib.Path(B.__file__).read_text(encoding="utf-8")
verif("clé masquée AVANT de couper un message d'erreur (jamais « [:200].replace(clé…) »)",
      not _re.search(r"\)\[:\d+\]\.replace\(", src_b))
verif("workflow : pilote « garder » déclaré avant l'enregistrement, et .gitattributes le donne à hebergements.json",
      "git config merge.garder.driver true" in w and w.index("git config merge.garder.driver true") < w.index("git pull --rebase")
      and "hebergements.json merge=garder" in (FEED / ".gitattributes").read_text(encoding="utf-8"))
# dépôt d'essai : Dylan pousse une liste régénérée pendant que le robot tourne
D = TMP / "git"
D.mkdir(parents=True, exist_ok=True)
g = lambda dossier, *a: _sp.run(["git", "-C", str(dossier), *a], capture_output=True, text=True)
try:
    nu, dylan, robot = D / "origine.git", D / "dylan", D / "robot"
    _sp.run(["git", "init", "-q", "--bare", "-b", "main", str(nu)], check=True)
    _sp.run(["git", "clone", "-q", str(nu), str(dylan)], check=True, capture_output=True)
    for d_ in (dylan,):
        g(d_, "config", "user.name", "essai"); g(d_, "config", "user.email", "essai@example.invalid")
    shutil.copy2(FEED / ".gitattributes", dylan / ".gitattributes")
    (dylan / "hebergements.json").write_text('{"places":[\n{"id":"a","name":"A"}\n]}\n')
    (dylan / "events.json").write_text('{"events":[]}\n')
    g(dylan, "add", "-A"); g(dylan, "commit", "-qm", "départ"); g(dylan, "push", "-q", "origin", "main")
    _sp.run(["git", "clone", "-q", str(nu), str(robot)], check=True, capture_output=True)
    g(robot, "config", "user.name", "events-bot"); g(robot, "config", "user.email", "bot@example.invalid")
    g(robot, "config", "merge.garder.driver", "true")
    (robot / "hebergements.json").write_text('{"places":[\n{"id":"a","name":"A","image":"https://x/photo?ref=places/p/photos/q"}\n]}\n')
    (robot / "events.json").write_text('{"events":[{"id":"robot"}]}\n')
    g(robot, "add", "-A"); g(robot, "commit", "-qm", "passage du robot")
    (dylan / "hebergements.json").write_text('{"places":[\n{"id":"a","name":"A"},\n{"id":"b","name":"B"}\n]}\n')
    g(dylan, "add", "-A"); g(dylan, "commit", "-qm", "liste régénérée"); g(dylan, "push", "-q", "origin", "main")
    premier = g(robot, "push", "-q")
    tire = g(robot, "pull", "--rebase", "origin", "main")
    pousse = g(robot, "push", "-q")
    g(dylan, "pull", "-q")
    verif("dépôt d'essai : liste poussée pendant le passage → le passage est enregistré, la liste de Dylan reste",
          premier.returncode != 0 and tire.returncode == 0 and pousse.returncode == 0
          and '"id":"robot"' in (dylan / "events.json").read_text() and '"id":"b"' in (dylan / "hebergements.json").read_text())
except (OSError, _sp.CalledProcessError) as ex:
    verif(f"dépôt d'essai : git indisponible ({type(ex).__name__})", False)
# build_hebergements.py garde les photos du robot (même identifiant et même nom)
import build_hebergements as H   # noqa: E402
neufs = [{"id": "a", "name": "A"}, {"id": "b", "name": "B renommé"}, {"id": "c", "name": "C"}]
anciens = [{"id": "a", "name": "A", "image": "https://w/photo?ref=places/p/photos/q", "image_credit": "Marie · Google Maps"},
           {"id": "b", "name": "B", "image": "https://w/photo?ref=places/p2/photos/q", "image_credit": "Google Maps"},
           {"id": "c", "name": "C", "image": "javascript:alert(1)"}]
verif("build_hebergements.py : photos gardées pour le même hôtel (même nom), jamais pour un renommé ni un lien douteux",
      H.garder_photos(neufs, anciens) == 1 and neufs[0]["image"].startswith("https://") and neufs[0]["image_credit"] == "Marie · Google Maps"
      and not neufs[1].get("image") and not neufs[2].get("image"))
shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{ok} OK / {ko} échec(s)")
sys.exit(1 if ko else 0)
