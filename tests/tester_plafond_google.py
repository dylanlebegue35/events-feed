#!/usr/bin/env python3
"""Budget Google du robot belge (25/12/2026) : jamais au-delà du gratuit. Sans réseau ni clé, environ une minute.

Utilisation : python3 tests/tester_plafond_google.py [dossier d'events-feed]

Avec les VRAIS réglages, une horloge simulée et un faux GitHub (ce qui n'est pas « enregistré » est perdu, comme en vrai) :
- 4 mois normaux : jamais plus que le gratuit, et chaque commune et chaque ville est relue avant 30 jours ;
- 2 mois où un passage sur trois plante APRÈS avoir dépensé, puis un mois où tout plante : toujours sous le gratuit ;
- réservation pas enregistrée, réglage ou compteur abîmé, minuit de fin de mois en Californie : aucun appel de trop ;
- réponses vides ou erreurs de Google : bars, restos, brunchs et communes restent dans l'app ;
- un lieu fermé ou mal noté ne revient pas tout seul ; une vraie bonne lecture, ou un nouveau nom, le remet ;
- l'étape « Réserver » d'update.yml, exécutée pour de vrai sur un dépôt d'essai (envoi accepté, en retard, refusé).
Les vrais fichiers du dépôt ne sont jamais modifiés.
"""
import collections, contextlib, io, json, os, pathlib, random, shutil, subprocess, sys, tempfile, time, types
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


VRAI = json.loads((FEED / "google_places.json").read_text())
FICHIERS = ("google_places.json", "google_store.json", "google_notes.json", "google_budget.json")
avant = {n: (FEED / n).read_bytes() for n in FICHIERS}
TMP = pathlib.Path(tempfile.mkdtemp(prefix="vivyo-budget-"))
B.GOOGLE_CONFIG, B.GOOGLE_STORE, B.GOOGLE_NOTES, B.BUDGET_FICHIER = (TMP / n for n in FICHIERS)
B.HERE = TMP                                        # rapport.json du faux dépôt
os.environ["GOOGLE_PLACES_KEY"] = "CLE-TEST"
os.environ["GITHUB_ACTIONS"] = "true"
B._photos_gratuites = lambda *a: None
B._review = lambda: {}
B.temps_ecoule = lambda limite=None: False
B.time.sleep = lambda s: None
# mêmes données, sans la mise en page (indent) : l'essai va dix fois plus vite
B.json = types.SimpleNamespace(**vars(json))
B.json.dumps = lambda o, **k: json.dumps(o, **dict(k, indent=None))


class Horloge(datetime):
    t = datetime(2027, 1, 1, 11, 37)

    @classmethod
    def now(cls, tz=None):
        return cls.t.replace(tzinfo=B.ZoneInfo("UTC")).astimezone(tz) if tz else cls.t        # GitHub est à l'heure UTC


B.datetime = Horloge
appels, etat = collections.Counter(), {"ferme": False, "vide": False, "avance": None}
mois_reel = lambda: Horloge.now(B.ZoneInfo("America/Los_Angeles")).strftime("%Y-%m")
NOMS, NOTES, ETATS = {}, {}, {}


def faux_google(key, url, champs, corps=None):
    """Tout passe par ici, comme en vrai. Compte chaque appel dans la catégorie que Google facture."""
    quoi = "details" if corps is None else "listes" if "rating" in champs else "recherches"
    appels[mois_reel(), quoi] += 1
    if etat["avance"]:
        Horloge.t += etat["avance"]
    if etat["ferme"]:
        raise RuntimeError("This API method requires billing to be enabled")
    if quoi == "details":
        g = url.split("/")[-1].split("?")[0]
        if g in ETATS and ETATS[g] is None:
            return None                             # fiche disparue (404)
        return {"id": g, "displayName": {"text": NOMS.get(g, "x")}, "rating": NOTES.get(g, 4.6), "userRatingCount": 200,
                "businessStatus": ETATS.get(g, "OPERATIONAL")}
    n = corps["textQuery"]
    if quoi == "recherches":
        n = n.split(",")[0]
        return {"places": [{"id": "ChIJ" + n.replace(" ", "") + "00000", "displayName": {"text": n}, "location": {"latitude": 50.6, "longitude": 5.5}}]}
    if etat["vide"]:
        return {}
    r = corps["locationRestriction"]["rectangle"]
    base = "ChIJ" + "".join(c for c in n if c.isalnum()) + corps.get("pageToken", "")
    return {"places": [{"id": f"{base}{i}", "displayName": {"text": f"{n} {i}"}, "rating": 4.6, "userRatingCount": 300,
                        "businessStatus": "OPERATIONAL", "photos": [{"name": "places/ChIJx/photos/P"}],
                        "location": {"latitude": (r["low"]["latitude"] + r["high"]["latitude"]) / 2,
                                     "longitude": (r["low"]["longitude"] + r["high"]["longitude"]) / 2}} for i in range(1)],
            "nextPageToken": corps.get("pageToken", "") + "S"}


B._google_appel = faux_google
LIEUX = [dict(kind="restaurant", city="Liège", lat=50.6, lon=5.5, address=None, id=f"osm-{i}", name=f"Resto Numero {i}") for i in range(1200)]
NOMS.update({"ChIJ" + p["name"].replace(" ", "") + "00000": p["name"] for p in LIEUX})


def passage(cfg=None, plante=False, reserve=True, lieux=(), notes=False):
    """Un passage complet : réservation enregistrée (ou pas), lectures, puis enregistrement (ou plantage : tout est perdu)."""
    B.GOOGLE_CONFIG.write_text(json.dumps(cfg or VRAI))
    B.ouvrir_budget(None)
    if reserve:
        texte = B.reserver_budget()                 # enregistré sur GitHub : survit au plantage
        B.ouvrir_budget(texte)
    enregistre = {n: (TMP / n).read_bytes() for n in FICHIERS}
    B.REPORT.clear()
    with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
        sortie = B.google_places([])
        if notes:
            sortie = B.google_notes([dict(p) for p in lieux])
        B.rendre_budget()
    if plante:
        for n, b in enregistre.items():
            (TMP / n).write_bytes(b)
    else:
        (TMP / "rapport.json").write_text(json.dumps({"genere": Horloge.t.isoformat()}))
    return sortie


vrai_store = json.loads(avant["google_store.json"])
COUPES = {k: set(v.split()) for k, v in VRAI["communes"]["sans_recherche"].items()}
COMMUNES = {k: {"seen": v["seen"], "lieux": [dict(id=f"g-{k}-{i}", kind="bar" if k in COUPES["restaurant"] else "restaurant", name=f"{k} {i}") for i in range(4)]}
            for k, v in vrai_store["communes"].items()}
SANS = COUPES["bar"] & COUPES["restaurant"]             # communes sans aucune recherche : plus de liste, c'est voulu


def depart(budget=None, t=None, notes=None, **plus):
    if t:
        Horloge.t = t
    s = {"last_run": "2026-12-24T12:05:26", "bars": [], "restaurants": [], "brunchs": [], "photos": {}, "communes": json.loads(json.dumps(COMMUNES))}
    if t and t < datetime(2027, 1, 2):              # au départ, la vraie date des listes (24/12/2026)
        s.update({k: [dict(vrai_store[k][0])] for k in ("bars", "restaurants", "brunchs")})     # un seul lieu : l'essai va plus vite
    s.update(plus)
    B.GOOGLE_STORE.write_text(json.dumps(s))
    B.GOOGLE_NOTES.write_text(json.dumps({"lieux": notes or {}}))
    B.BUDGET_FICHIER.write_bytes(avant["google_budget.json"] if budget is None else json.dumps(budget).encode())
    (TMP / "rapport.json").write_text(json.dumps({"genere": (Horloge.t - timedelta(hours=6)).isoformat()}))
    appels.clear()
    etat.update(ferme=False, vide=False, avance=None)
    B.EN_ATTENTE.clear(); B.AJOUTS_RAPIDES.clear()


lire = lambda: json.loads(B.GOOGLE_STORE.read_text())
VRAI_GRATUIT = {"listes": 1000, "details": 1000, "recherches": 5000}          # les tarifs de Google lus le 25/12/2026
sous_le_gratuit = lambda: bool(appels) and all(n <= VRAI_GRATUIT[quoi] for (_, quoi), n in appels.items())
par_mois = lambda quoi: {m: n for (m, q), n in sorted(appels.items()) if q == quoi}

verif("maximums du code sous le gratuit de Google", all(B.GRATUIT_GOOGLE[k] < VRAI_GRATUIT[k] for k in VRAI_GRATUIT))
verif("photos des lieux par les appels gratuits", VRAI["photos_gratuites"] is True)

# ---- décembre 2026 : le gratuit du mois est déjà mangé (google_budget.json livré « plein »)
depart(t=datetime(2026, 12, 26, 11, 37))
passage(lieux=LIEUX[:50], notes=True)
verif("décembre 2026 : aucun appel payant", sum(appels.values()) == 0)

# pour les longues simulations : la lecture seule, sans la fusion des listes avec les lieux (lente, et sans aucun appel)
LECTURE = dict(VRAI, communes=dict(VRAI["communes"], publier=False))

# ---- 4 mois normaux (une seule lecture des listes par jour est permise : un passage par jour suffit)
depart(t=datetime(2027, 1, 1, 9, 37))
ages, villes, debut = [], [], time.time()
while Horloge.t < datetime(2027, 5, 1):
    passage(LECTURE)
    s, jour = lire(), Horloge.t.date()
    ages.append((jour, max((jour - datetime.fromisoformat(v["seen"]).date()).days for v in s["communes"].values())))
    villes.append((jour - datetime.fromisoformat(s.get("villes_vues") or max(b["note_vue"] for b in s["bars"])).date()).days)
    Horloge.t += timedelta(hours=24)
print("     recherches de listes par mois :", par_mois("listes"), f"({time.time() - debut:.0f} s)")
verif("4 mois normaux : sous le gratuit", sous_le_gratuit())
verif("chaque commune relue avant 30 jours (après les 4 premiers jours de janvier)", max(a for j, a in ages if j > datetime(2027, 1, 4).date()) <= 30)
verif("les grandes villes relues avant 32 jours", max(villes) <= 31)
print("     âge le plus vieux : communes", max(a for j, a in ages if j > datetime(2027, 1, 4).date()), "jours, villes", max(villes), "jours")

# ---- la vraie vie : 3 passages par jour, des passages ratés (1 sur 20, comme en décembre 2026), un passage de nuit trop lent
def cachees():
    """Les communes dont la liste a plus de 30 jours (l'app ne les montre plus)."""
    return sum(v["seen"] < (Horloge.t.date() - timedelta(days=30)).isoformat() for v in lire()["communes"].values())


def vie(perdu, lent=lambda heure: False, fin=datetime(2027, 5, 1)):
    depart(t=datetime(2027, 1, 1))
    jour, pire, jours = Horloge.t, 0, 0
    while jour < fin:
        for h in (2, 12, 21):
            Horloge.t = jour.replace(hour=h, minute=30)
            if Horloge.t < datetime(2027, 1, 1, 9):
                continue
            B.temps_ecoule = lambda limite=None, l=lent(h): l
            passage(LECTURE, plante=perdu())
        if jour > datetime(2027, 1, 5):
            n = cachees()
            pire, jours = max(pire, n), jours + (n > 0)
        jour += timedelta(days=1)
    B.temps_ecoule = lambda limite=None: False
    return pire, jours


for graine in (1, 2, 3):
    hasard = random.Random(graine)
    pire, jours = vie(lambda: hasard.random() < 0.05)
    verif(f"1 passage sur 20 raté, 4 mois, tirage {graine} : sous le gratuit, et presque rien ne disparaît "
          f"({jours} jour(s) avec des communes cachées, {pire} au pire) {par_mois('listes')}", sous_le_gratuit() and jours <= 5 and pire <= 80)
pire, jours = vie(lambda: False, lambda heure: heure == 2, datetime(2027, 3, 1))
verif(f"passage de nuit toujours trop lent : un autre passage du jour lit les listes ({pire} commune cachée)", sous_le_gratuit() and pire == 0)

# ---- un passage sur trois plante après avoir dépensé, avec les notes
depart(t=datetime(2027, 1, 1, 9, 37))
i = 0
while Horloge.t < datetime(2027, 3, 1):
    passage(LECTURE, plante=i % 3 == 2, lieux=LIEUX, notes=True)
    i += 1
    Horloge.t += timedelta(hours=12)
print("     un passage sur trois planté :", dict(sorted(appels.items())))
verif("un passage sur trois planté, 2 mois : sous le gratuit", sous_le_gratuit())
depart(t=datetime(2027, 2, 2, 5, 37))
while Horloge.t < datetime(2027, 3, 1, 5):
    passage(LECTURE, plante=True, lieux=LIEUX, notes=True)
    Horloge.t += timedelta(hours=6)
verif(f"tout plante pendant un mois : sous le gratuit, et presque plus rien n'est demandé {dict(sorted(appels.items()))}",
      sous_le_gratuit() and sum(par_mois("listes").values()) <= 600)

# ---- garde-fous
plein = lambda **k: dict({"mois": "2027-02", "listes": 0, "details": 0, "recherches": 0}, **k)
F = datetime(2027, 2, 3, 11, 37)
depart(t=F); passage(reserve=False, lieux=LIEUX[:50], notes=True)
verif("réservation pas enregistrée : aucun appel payant, et les listes restent", sum(appels.values()) == 0 and len(lire()["communes"]) > 500)
for nom, cfg, budget in (("réglage écrit en texte", dict(VRAI, listes={"max_recherches_par_mois": "980"}), None),
                         ("réglage absent", {k: v for k, v in VRAI.items() if k != "listes"}, None),
                         ("compteur abîmé", None, plein(listes="abc")), ("compteur négatif", None, plein(listes=-5000)),
                         ("mois futur", None, plein(mois="2028-01")), ("mois mal écrit", None, plein(mois="02/2027")),
                         ("budget du mois déjà pris", None, plein(listes=980))):
    depart(t=F, budget=budget); passage(cfg)
    verif(f"{nom} : aucune recherche de liste", sum(par_mois("listes").values()) == 0)
depart(t=F, budget=plein(listes=300)); passage(dict(VRAI, listes={"max_recherches_par_mois": 9800}, notes=dict(VRAI["notes"], max_details_par_mois=99999)))
verif("réglage à 9 800 par erreur : le maximum du code tient", B._lire_budget("2027-02")["listes"] <= 980)
depart(t=F, budget=plein(listes=975)); passage()
verif("5 recherches restantes : 5 au plus, aucune ville lue à moitié", 0 < sum(appels.values()) <= 5 and "villes_vues" not in lire())
depart(t=F)
B.BUDGET_FICHIER.unlink(); passage()
verif("compteur disparu : aucun appel ce mois-ci", sum(appels.values()) == 0)
depart(t=F); (TMP / "rapport.json").write_text(json.dumps({"genere": "2027-02-01T05:00:00"})); passage()
verif("robot qui n'enregistre plus depuis 30 h : aucun appel", sum(appels.values()) == 0)
for texte in ("2027-02 99999 1 1", "2027-02 -5 1 1", "2027-02", "", None, "2027-02 1 1 1; rm"):
    B.ouvrir_budget(texte)
    verif(f"GOOGLE_BUDGET = {texte!r} : rien à dépenser", B.BUDGET["listes"] == 0 and B.BUDGET["mois"] is None)
verif("ancien chemin payant des photos : compté lui aussi", '_depenser("recherches")\n        data = _google_search' in (FEED / "build_events.py").read_text())

# ---- minuit en Californie (8 h UTC) au milieu du passage, à la fin du mois
depart(t=datetime(2027, 2, 1, 7, 50), budget=dict(plein(), mois="2027-01"))
etat["avance"] = timedelta(seconds=20)
passage()
verif(f"fin de mois au milieu du passage : tout s'arrête à minuit {dict(sorted(appels.items()))}", par_mois("listes").get("2027-02", 0) <= 1 < par_mois("listes")["2027-01"])

# ---- Google en panne
depart(t=F); etat["ferme"] = True
for _ in range(20):
    passage(); Horloge.t += timedelta(days=1)
verif(f"compte Google fermé 20 jours : 4 essais par jour au plus ({sum(appels.values())}), rien n'est effacé", sum(appels.values()) <= 80
      and all(v["lieux"] for k, v in lire()["communes"].items() if k not in SANS))
etat["ferme"] = False
for _ in range(4):
    passage(); Horloge.t += timedelta(days=1)
verif("compte rouvert : villes et communes relues dans les 4 jours", len(lire()["bars"]) > 0 and any(v["seen"] >= "2027-02-23" for v in lire()["communes"].values()))
tops = lambda genre, mot: [dict(id=f"g-{mot}{v}{i}", kind=genre, name=f"{mot} {v} {i}", city=v, lat=50 + i / 10, lon=4.0, note_vue="2027-01-20",
                                image=VRAI["photo_proxy"] + "?ref=places/ChIJx/photos/P") for v in ("Liège", "Namur") for i in range(6)]
depart(t=F, bars=tops("bar", "Bar"), restaurants=tops("restaurant", "Resto"), brunchs=tops("brunch", "Brunch"))
etat["vide"] = True
for _ in range(4):
    passage(); Horloge.t += timedelta(days=1)
s = lire()
verif("réponses vides 4 jours : bars, restos et brunchs des villes gardés", all(len(s[k]) == 12 for k in ("bars", "restaurants", "brunchs")))
verif(f"réponses vides 4 jours : aucune commune vidée, et on s'arrête après 5 ({sum(appels.values())} appels)",
      all(v["lieux"] for k, v in s["communes"].items() if k not in SANS) and sum(appels.values()) <= 84 * 2 + 40)
depart(t=F)
vrai_top = B._google_top
B._google_top = lambda key, proxy, cfg, kind, *a, **k: (_ for _ in ()).throw(RuntimeError("ville refusée")) if kind == "bar" and not k.get("quiet") else vrai_top(key, proxy, cfg, kind, *a, **k)
passage()
B._google_top = vrai_top
s = lire()
verif("bars en erreur : restos, brunchs et communes lus quand même", len(s["restaurants"]) > 0 and len(s["brunchs"]) > 0
      and any(v["seen"] == F.date().isoformat() for v in s["communes"].values()))

# ---- cinq communes en tête qui ne donnent plus rien, ou que Google refuse : elles ne bloquent pas les autres
def tete_malade(reponse):
    depart(t=F)
    s = lire()
    s["villes_vues"] = "2027-02-01"
    for v in s["communes"].values():
        v["seen"] = "2027-01-06"
    tete = [c for c, types_ in B._communes_a_lire(VRAI, s) if types_][:5]
    for c in tete:
        s["communes"][c["qid"]]["seen"] = "2027-01-04"
    B.GOOGLE_STORE.write_text(json.dumps(s))
    noms = {c["nom"] for c in tete}
    B._google_appel = lambda k, u, ch, corps=None: reponse(k, u, ch, corps) if corps and corps.get("textQuery", "").split(" ", 1)[-1] in noms else faux_google(k, u, ch, corps)
    for _ in range(25):
        passage(LECTURE); Horloge.t += timedelta(days=1)
    B._google_appel = faux_google
    s = lire()["communes"]
    return sum(v["seen"] >= "2027-02-03" for v in s.values()), [s[c["qid"]] for c in tete]


def refuse(*a):
    appels[mois_reel(), "listes"] += 1
    raise B._Refus("HTTP 400")


n, malades = tete_malade(lambda *a: {})
verif(f"5 communes vides en tête : les autres sont relues ({n} en 25 jours), et on y croit à la 3e fois", n >= 300 and all(not v["lieux"] for v in malades))
n, malades = tete_malade(refuse)
verif(f"5 communes refusées par Google en tête : les autres sont relues ({n} en 25 jours), les leurs gardées", n >= 300 and all(v["lieux"] for v in malades))

# ---- notes : les lieux écartés ne reviennent pas tout seuls
base = dict(kind="restaurant", city="Liège", lat=50.6, lon=5.5, address=None)
trois = [dict(base, id="osm-m", name="Mauvais Resto"), dict(base, id="osm-f", name="Resto Ferme"), dict(base, id="osm-b", name="Bon Resto")]
NOMS.update({"ChIJmauvais01": "Mauvais Resto", "ChIJferme0001": "Resto Ferme", "ChIJbon0000001": "Bon Resto"})
NOTES["ChIJmauvais01"], ETATS["ChIJferme0001"] = 3.2, "CLOSED_PERMANENTLY"
memo0 = {"osm-m": {"g": "ChIJmauvais01", "t": "2027-01-05", "r": 3.2, "n": 200, "s": "OPERATIONAL"},
         "osm-f": {"g": "ChIJferme0001", "t": "2027-01-05", "s": "CLOSED_PERMANENTLY"},
         "osm-b": {"g": "ChIJbon0000001", "t": "2027-01-05", "r": 4.6, "n": 200, "s": "OPERATIONAL"}}
memo = lambda: json.loads(B.GOOGLE_NOTES.read_text())["lieux"]
ids = lambda sortie: sorted(p["id"] for p in sortie)


def noter(jour, lieux=trois, budget=True, vues=None):
    Horloge.t = datetime.fromisoformat(jour + "T11:00:00")
    mois = jour[:7]
    B.GOOGLE_STORE.write_text(json.dumps({"last_run": Horloge.t.isoformat(), "bars": [], "photos": {}, "notes_vues": vues or {}}))
    B.BUDGET_FICHIER.write_text(json.dumps({"mois": mois, "listes": 980, "details": 0 if budget else 950, "recherches": 0 if budget else 4800}))
    (TMP / "rapport.json").write_text(json.dumps({"genere": Horloge.t.isoformat()}))
    return ids(p for p in passage(lieux=lieux, notes=True) if p["id"] in ("osm-m", "osm-f", "osm-b"))


depart(t=F, notes=memo0)
verif("notes fraîches : le mal noté et le fermé sont retirés", noter("2027-01-20", budget=False) == ["osm-b"])
verif("60 jours après, plus de budget : ils ne reviennent pas, le bon reste", noter("2027-03-20", budget=False) == ["osm-b"])
verif("plus aucune note de plus de 30 jours gardée (règle de Google)", all(set(m) <= {"g", "t", "x"} for m in memo().values()) and "x" not in memo()["osm-b"])
verif("absents 5 mois (panne d'OpenStreetMap), puis de retour : toujours écartés",
      noter("2027-08-20", [trois[2]], budget=False) == ["osm-b"] and noter("2027-08-21", budget=False) == ["osm-b"])
ETATS["ChIJferme0001"] = None
verif("fiche Google du lieu fermé disparue : il reste écarté", noter("2027-08-22") == ["osm-b"] and memo()["osm-f"]["g"] is None and memo()["osm-f"]["x"])
renomme = [trois[0], dict(trois[1], name="Pizzeria Bella Napoli"), trois[2]]
verif("un nouveau commerce au même endroit, sous un autre nom, n'est pas caché", noter("2027-08-23", renomme, budget=False) == ["osm-b", "osm-f"])
verif("une liste montre le mal noté à 4,4 : il revient, sans lecture payée",
      noter("2027-10-01", budget=False, vues={"ChIJmauvais01": "4.4|250|OPERATIONAL|2027-09-30|Mauvais Resto"}) == ["osm-b", "osm-f", "osm-m"])
verif("une note vue pour un autre nom est ignorée", noter("2027-12-01", budget=False, vues={"ChIJmauvais01": "2.0|250|OPERATIONAL|2027-11-30|Totalement Autre Chose"})
      == ["osm-b", "osm-f", "osm-m"])

# ---- l'étape « Réserver » d'update.yml, pour de vrai, sur un dépôt d'essai
yml = (FEED / ".github/workflows/update.yml").read_text()
bloc = yml.split("- name: Réserver le budget Google du passage", 1)[1].split("\n      - name:", 1)[0]
script = "\n".join(l[10:] for l in bloc.split("run: |\n", 1)[1].splitlines())
verif("update.yml : seulement sur main, sans secret, avant la lecture", "github.ref == 'refs/heads/main'" in bloc and "secrets." not in bloc
      and yml.index("Réserver le budget") < yml.index("GOOGLE_PLACES_KEY"))
env = {k: v for k, v in os.environ.items() if k not in ("GOOGLE_PLACES_KEY", "GITHUB_ACTIONS")}
env.update(GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1", GITHUB_ENV=str(TMP / "github_env"))
git = lambda ou, *a: subprocess.run(["git", "-C", str(ou), *a], capture_output=True, text=True, env=env)


def essai(cas):
    d = TMP / cas
    d.mkdir()
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(d / "github")], env=env, check=True)
    subprocess.run(["git", "clone", "-q", str(d / "github"), str(d / "robot")], env=env, check=True, capture_output=True)
    robot = d / "robot"
    # un faux robot : la vraie réservation est essayée plus haut ; ici, seulement le chemin Git
    (robot / "build_events.py").write_text("import json; json.dump({'listes': 134}, open('google_budget.json', 'w')); print('2027-02 134 150 150')")
    (robot / "google_budget.json").write_text("{}")
    for a in (("config", "user.name", "x"), ("config", "user.email", "x@x"), ("checkout", "-q", "-B", "main"), ("add", "-A"), ("commit", "-qm", "depart"), ("push", "-qu", "origin", "main")):
        git(robot, *a)
    if cas == "retard":                             # un robot de la France enregistre entre-temps
        subprocess.run(["git", "clone", "-q", str(d / "github"), str(d / "france")], env=env, capture_output=True)
        (d / "france" / "fr.txt").write_text("fr")
        for a in (("config", "user.name", "x"), ("config", "user.email", "x@x"), ("add", "-A"), ("commit", "-qm", "fr"), ("push", "-q", "origin", "main")):
            git(d / "france", *a)
    if cas == "refuse":
        crochet = d / "github" / "hooks" / "pre-receive"
        crochet.write_text("#!/bin/sh\nexit 1\n"); crochet.chmod(0o755)
    (TMP / "github_env").write_text("")
    r = subprocess.run(["bash", "-e", "-c", script], cwd=robot, env=env, capture_output=True, text=True)
    en_ligne = git(d / "github", "show", "main:google_budget.json").stdout
    return r.returncode, (TMP / "github_env").read_text(), "134" in en_ligne, git(robot, "status").stdout


for cas, attendu in (("normal", True), ("retard", True), ("refuse", False)):
    code, recu, en_ligne, st = essai(cas)
    verif(f"envoi {cas} : budget donné seulement s'il est enregistré", ("GOOGLE_BUDGET=2027-02 134 150 150" in recu) == attendu == en_ligne
          and (code == 0) == attendu and "rebase in progress" not in st)

verif("les vrais fichiers n'ont pas bougé", all((FEED / n).read_bytes() == b for n, b in avant.items()))
shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{ok} OK, {ko} échec(s)")
sys.exit(1 if ko else 0)
