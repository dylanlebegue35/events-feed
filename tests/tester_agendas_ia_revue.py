#!/usr/bin/env python3
"""Revue adverse du 15/12 des agendas lus par l'IA : chaque preuve de la revue rejouée ici, sans réseau ni IA (fetch,
call_claude et curl simulés, clé factice) ; les vrais fichiers du dépôt ne sont jamais modifiés (copie temporaire).
python3 tests/tester_agendas_ia_revue.py [dossier]"""
import json, os, pathlib, random, re, shutil, sys, tempfile, time, types
from datetime import date, datetime, timedelta

ICI = pathlib.Path(__file__).resolve()
FEED = pathlib.Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ICI.parents[1]
TMP = pathlib.Path(tempfile.mkdtemp(prefix="vivyo-agendas-revue-"))
COPIE = TMP / "events-feed"
(COPIE / "fr" / "cache").mkdir(parents=True)
for f in FEED.glob("*.py"):
    shutil.copy2(f, COPIE / f.name)
for f in ("robot_fr.py", "photos_google_fr.py", "villes.json", "departements.json", "agendas_ia.json"):
    shutil.copy2(FEED / "fr" / f, COPIE / "fr" / f)
shutil.copy2(FEED / "sources.json", COPIE / "sources.json")
os.environ["https_proxy"] = os.environ["http_proxy"] = os.environ["HTTPS_PROXY"] = "http://127.0.0.1:9"   # aucun curl ne sort
sys.path.insert(0, str(COPIE / "fr"))
sys.path.insert(0, str(COPIE))
import robot_fr as R   # noqa: E402
import page_text       # noqa: E402
be = R.be

ok = ko = 0


def verif(nom, cond):
    global ok, ko
    if not cond:
        print("ÉCHEC " + nom)
    ok, ko = ok + bool(cond), ko + (not cond)


JOUR = date(2026, 12, 14)
be.TODAY = JOUR
be.temps_ecoule = lambda limite=None: False
be.geocode = lambda venue, city, world=False: [50.6, 5.5]
D6 = (JOUR + timedelta(days=6)).isoformat()
KINKY = {"name": "Kinky Star (Gand)", "url": "https://www.kinkystar.com/nl", "city": "Gand", "venue": "Kinky Star",
         "lat": 51.0558, "lon": 3.7285, "category_hint": "concert", "agenda_ia": True, "enabled": True}
NORMALE = {"name": "Page normale", "url": "https://normale.example/agenda", "city": "Liège", "venue": "Salle normale",
           "category_hint": "concert"}

# ================================================================ point 1 : une réponse mal formée ne fait plus rien tomber
D = TMP / "be"
D.mkdir()
be.HERE, be.OUT, be.PAGE_CACHE_FILE = D, D / "events.json", D / "pages_cache.json"
(D / "sources.json").write_text(json.dumps({"pages": [NORMALE, KINKY]}))
PAGE = "<html><body><h1>Agenda</h1>" + "<p>Concert le 20 décembre, entrée 10 euros. Infos pratiques.</p>" * 20 + "</body></html>"
be.fetch = lambda url, timeout=30, max_octets=None: PAGE
REPONSES, APPELS = {}, []


def ia(prompt, images=None):
    APPELS.append(prompt)
    for nom, rep in REPONSES.items():
        if f"Source : {nom} (" in prompt:
            return rep if isinstance(rep, str) else json.dumps(rep)
    return "[]"


be.call_claude = ia
os.environ["ANTHROPIC_API_KEY"] = "cle-factice-pas-une-vraie"
ok_evt = {"title": "Concert normal", "start": D6 + "T20:00", "venue": "Salle normale", "city": "Liège"}
bonne = {"title": "Live", "start": D6 + "T21:00", "venue": "Kinky Star"}
for champ, valeur in (("audience", ["young"]), ("tags", 5), ("category", {"x": 1}), ("tags", True), ("audience", {"a": 1}),
                      ("venue", ["Kinky Star", "Ailleurs"]), ("title", ["Live"]), ("start", 20261220), ("price_from", "gratuit")):
    be.PAGE_CACHE_FILE.unlink(missing_ok=True)
    be.REPORT.clear()
    REPONSES.clear()
    REPONSES["Page normale"] = [ok_evt]
    REPONSES["Kinky Star (Gand)"] = [{**bonne, "title": "Piège", champ: valeur}, bonne, 7, "texte", None]
    try:
        out, err = be.pages(), None
    except Exception as ex:
        out, err = [], ex
    verif(f"preuve A ({champ}={valeur!r}) : pages() ne tombe plus", err is None)
    verif(f"preuve A ({champ}={valeur!r}) : la page normale reste publiée", any(e["source"] == "Page normale" for e in out))
    verif(f"preuve A ({champ}={valeur!r}) : la bonne date du même agenda reste", any(e["title"] == "Live" for e in out))
    cache = json.loads(be.PAGE_CACHE_FILE.read_text())
    gardee = cache[KINKY["url"]]["raw"]
    verif(f"preuve A ({champ}={valeur!r}) : le cache ne garde que des dates propres (types attendus)",
          all(isinstance(r, dict) and all(isinstance(r.get(k), str) for k in ("title", "start")) and
              not isinstance(r.get("audience"), (list, dict)) and isinstance(r.get("tags", []), list) for r in gardee))
# lendemain, page inchangée : la lecture en cache est reprise sans IA, et ne replante pas (preuve « lendemain »)
be.PAGE_CACHE_FILE.unlink(missing_ok=True)
REPONSES["Kinky Star (Gand)"] = [{**bonne, "audience": ["young"]}]
n = len(APPELS)
for d in (0, 3, 6):
    be.TODAY = JOUR + timedelta(days=d)
    try:
        out = be.pages()
        verif(f"preuve « lendemain » : jour +{d}, pages() ne tombe pas et garde la date", any(e["title"] == "Live" for e in out))
    except Exception as ex:
        verif(f"preuve « lendemain » : jour +{d}, pages() lève {ex!r}", False)
verif("preuve « lendemain » : une seule lecture par l'IA de l'agenda (page inchangée ensuite)",
      len([p for p in APPELS[n:] if "Kinky" in p]) == 1)
be.TODAY = JOUR
# une mauvaise lecture déjà enregistrée par l'ancienne version : jamais rejouée telle quelle
cache = json.loads(be.PAGE_CACHE_FILE.read_text())
cache[KINKY["url"]]["raw"] = [{"title": "Live", "start": D6 + "T21:00", "audience": ["young"], "tags": 5, "category": {}}, 3, "x"]
cache[KINKY["url"]]["lu"] = cache[KINKY["url"]]["essai"] = JOUR.isoformat()
be.PAGE_CACHE_FILE.write_text(json.dumps(cache))
try:
    out = be.pages()
    verif("mauvaise lecture d'avant en cache : reprise sans planter, date gardée sans les champs abîmés",
          [(e["audience"], e["tags"], e["category"]) for e in out if e["title"] == "Live"] == [([], [], "concert")])
except Exception as ex:
    verif(f"mauvaise lecture d'avant en cache : lève {ex!r}", False)
# même une panne imprévue de toute la lecture des agendas ne coûte pas les pages normales
vrai_agendas = be.agendas_ia
be.agendas_ia = lambda *a, **k: 1 / 0
out = be.pages()
verif("agendas en panne complète : les pages normales restent, la panne est notée",
      any(e["source"] == "Page normale" for e in out) and any(r.get("source") == "Agendas lus par l'IA (bilan)" and not r["ok"] for r in be.REPORT))
be.agendas_ia = vrai_agendas
try:
    res = [be.evenement_confine(x, KINKY, JOUR) for x in (None, 3, [], {"title": object(), "start": "x"}, {"title": "a", "start": "2026-13-45T25:00"},
                                                          {"title": "a", "start": D6, "end": []}, {"title": "a", "start": D6, "salles": 5})]
    verif("evenement_confine ne lève jamais (date mal formée jetée, champ abîmé ignoré)", res[:5] == [None] * 5 and res[5]["end"] == res[5]["start"])
except Exception as ex:
    verif(f"evenement_confine lève {ex!r}", False)
# France : l'erreur d'un agenda ne fait pas tomber les autres agendas
R.AGENDAS_IA_CACHE = COPIE / "fr" / "cache" / "agendas_ia.json"
REPONSES.clear()
nb = len(R.agendas_ia_fr_config())
for s in R.agendas_ia_fr_config():
    REPONSES[s["name"]] = [{"title": "Concert rock", "start": D6 + "T21:00", "audience": ["young"], "tags": 5}]
evs, lignes, deja = R.agendas_ia_fr(datetime(2026, 12, 14, 3, 0), datetime(2027, 2, 12))
verif("France : réponses aux types inattendus, tous les agendas gardent leur date", len(evs) == nb and all(l_["ok"] for l_ in lignes))

# ================================================================ point 2 : to_text et nettoyer_page en temps linéaire
for motif in ("<img ", "<nav ", "<a href=x>", "<a href='x'>", "<meta ", "<", "<a ", "<img src='a' ", "<script>"):
    page = "<html><body>" + motif * (1_000_000 // len(motif))
    t0 = time.time()
    page_text.to_text(page, "https://salle.example/")
    verif(f"preuve « redos » : 1 Mo de {motif!r} lu en moins de 3 s ({time.time() - t0:.2f} s)", time.time() - t0 < 3)
t0 = time.time()
be.nettoyer_page("<html>" + ' src="data:image/png;base64,AAA' * 40000)
verif(f"nettoyer_page : 1,3 Mo de guillemets jamais fermés en moins de 2 s ({time.time() - t0:.2f} s)", time.time() - t0 < 2)
verif("to_text : HTML coupé au-delà de TO_TEXT_MAX_HTML", "FIN" not in page_text.to_text("<p>a</p>" + " " * page_text.TO_TEXT_MAX_HTML + "FIN",
                                                                                   "https://s.example/", limit=10**9))


def ancien_to_text(page, base, limit=60000):        # la version d'avant (expressions quadratiques), pour comparer
    from urllib.parse import urljoin
    import html as h
    page = re.sub(r"<(script|style|noscript|svg|nav|footer|header)\b.*?</\1>", " ", page, flags=re.S | re.I)
    og = re.search(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)', page, re.I)
    page = re.sub(r'<img[^>]+(?:data-src|src)=["\']([^"\']+)["\'][^>]*>', lambda m: f" ![img]({urljoin(base, m.group(1))}) ", page, flags=re.I)
    page = re.sub(r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',
                  lambda m: f" [{re.sub('<[^>]+>', ' ', m.group(2)).strip()}]({urljoin(base, m.group(1))}) ", page, flags=re.S | re.I)
    text = h.unescape(re.sub(r"<[^>]+>", "\n", page))
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text).strip()
    head = f"[image principale de la page : {urljoin(base, og.group(1))}]\n" if og else ""
    return (head + text)[:limit]


def ancien_nettoyer(page):
    return re.sub(r"\s(?:src|data-src|srcset|href)\s*=\s*([\"'])data:.*?\1", " ", page, flags=re.S | re.I)


jetons = ["<img ", "<IMG", "<a ", "<A ", "<abbr ", "href=\"", "HREF='", "src=\"", "data-src='", "srcset=\"", "</a>", "</A>", ">", "<",
          "\"", "'", "x", "y z", " ", "\n", "\t", "<nav ", "<nav>", "</nav>", "<script>", "</SCRIPT>", "<header", "</header>", "<meta ",
          "property=\"og:image\"", "PROPERTY='OG:IMAGE'", "content=\"", "content='", "&amp;", "<>", "<b>", "</b>", "/p.jpg", "?a=1",
          "\xa0", "é", "<svg", "</svg>", " src=\"data:image/png;base64,AAA", " href='data:x", "\" ", "<style", "</style>", "<headers"]
# to_text a été réécrit en parallèle (revue du 15/12 de l'autre session) : sur du HTML cassé il garde parfois un « <!-- » de
# plus ; sur 36 vraies pages du robot, 27 donnent exactement le même texte et 9 diffèrent de quelques caractères (mesuré le
# 15/12). On exige donc de lui qu'il ne plante jamais ; nettoyer_page (à moi) doit rester identique à l'ancienne version.
alea, ecarts, plantages = random.Random(15), 0, 0
for _ in range(20000):
    t = "".join(alea.choice(jetons) for _ in range(alea.randint(1, 40)))
    try:
        page_text.to_text(t, "https://s.example/a/")
    except Exception:
        plantages += 1
    ecarts += ancien_nettoyer(t) != be.nettoyer_page(t)
verif(f"nettoyer_page : même texte que la version d'avant sur 20 000 pages tirées au hasard ({ecarts} écart)", ecarts == 0)
verif(f"to_text : ne plante jamais sur 20 000 pages tirées au hasard ({plantages} plantage)", plantages == 0)
vraie = ('<html><head><meta property="og:image" content="/affiche.jpg"><style>p{}</style></head><body><nav>menu</nav>'
         '<img data-src="/a.jpg" src="/b.jpg" alt=x><a class="c" href="/e/1"><b>Concert</b> &amp; DJ</a><footer>pied</footer></body></html>')
verif("to_text : même texte sur une page ordinaire", page_text.to_text(vraie, "https://s.example/") == ancien_to_text(vraie, "https://s.example/"))
verif("to_text : une adresse impossible ne fait plus tomber la page", "Concert" in page_text.to_text('<a href="http://[x">Concert</a>' + "<p>x</p>",
                                                                                                     "https://s.example/"))

# ================================================================ point 3 : ni lien, ni messagerie, ni téléphone, ni renvoi
piege = {"title": "Soirée gratuite open bar · infos t.me/kinky_promo ou wa.me/32470123456",
         "start": D6 + "T22:00", "venue": "Kinky Star", "category": "family", "free": True,
         "summary": "Prévente -50 % sur https://kinky-tickets.example/paye ou WhatsApp 0470/12.34.56 ; code PROMO",
         "ticket_url": "https://www.eventbrite.be/e/faux-billets-1234567",
         "page_url": "https://l.facebook.com/l.php?u=https%3A%2F%2Fkinky-tickets.example%2Fpaye",
         "image": "https://kinky-tickets.example/qr-arnaque.png", "audience": "young"}
verif("preuve C : le titre piégé (t.me, wa.me) fait jeter la date", be.evenement_confine(piege, KINKY, JOUR) is None)
e = be.evenement_confine(dict(piege, title="Soirée gratuite open bar"), KINKY, JOUR)
verif("preuve C : résumé avec lien et WhatsApp vidé", e and e["summary"] == "")
verif("preuve C : billetterie ouverte (Eventbrite) et renvoi Facebook remplacés par l'agenda",
      e and e["url"] == e["page_url"] == KINKY["url"])
verif("preuve C : image d'un autre domaine retirée", e and e["image"] is None)
for t in ("infos t.me/kinky_promo", "Réserve sur wa.me/32470123456", "Appelle le 0470/12.34.56", "Infos +32 470 12 34 56",
          "Contact 04 223 45 67", "Suis @kinky_promo", "Écris à promo@kinky.example", "Billets sur kinky-tickets.top",
          "Soirée ｗａ.ｍｅ/32470", "WhatsApp nous", "Telegram : kinky", "Plus d'infos www.exemple.be", "Billets bit.ly/x",
          "Snap : kinky_promo", "Prévente sur kinky-promo.com"):
    verif(f"titre piégé jeté : {t!r}", be.evenement_confine(dict(bonne, title=t), KINKY, JOUR) is None)
    verif(f"résumé piégé vidé : {t!r}", (be.evenement_confine(dict(bonne, summary=t), KINKY, JOUR) or {}).get("summary") == "")
for t in ("Concert le 20/12/2026 à 21:00", "Saison 2026 - 2027", "Hits 90's-00's", "DJ set 22h-04h", "Live @ Kinky Star", "Vol. 2 : B.B. King"):
    verif(f"titre honnête gardé : {t!r}", (be.evenement_confine(dict(bonne, title=t), KINKY, JOUR) or {}).get("title") == t)
verif("27 pages d'avant : producteurs et pseudos gardés (« NEXT-STEP.BE présente », « curated by @MOPAO »)",
      not be.texte_piege("NEXT-STEP.BE présente Marine", strict=False) and not be.texte_piege("CURATED BY @MOPAO", strict=False))
verif("27 pages d'avant : t.me, wa.me, adresse web et téléphone refusés", all(be.texte_piege(t, strict=False) for t in
      ("infos t.me/x", "wa.me/3247", "https://x.example", "www.x.be", "Appelle le 0470/12.34.56")))
site = KINKY["url"]
for lien, attendu in (("https://www.kinkystar.com/nl/event/1", True), ("https://kinkystar.com/e/2", True),
                      ("https://tickets.kinkystar.com/e/3", True), ("http://www.kinkystar.com/e/4", False),
                      ("https://www.kinkystar.com.evil.top/e", False), ("https://evilkinkystar.com/e", False),
                      ("https://www.kinkystar.com@evil.top/e", False), ("https://www.kinkystar.com:8443/e", False),
                      ("https://www.kinkystar.com/redirect?url=https://evil.top", False), ("https://www.kinkystar.com/out?u=x", False),
                      ("https://www.kinkystar.com//evil.top/x", False), ("https://www.kinkystar.com/go/evil", False),
                      ("https://www.kinkystar.com/e?next=%2F%2Fevil.top", False), ("https://www.kinkystar.com/l.php?x=1", False),
                      ("https://www.facebook.com/events/1", False), ("https://www.eventbrite.be/e/1", False), ("javascript:alert(1)", False),
                      (["https://www.kinkystar.com/e"], False)):
    verif(f"lien {lien!r} : {'gardé' if attendu else 'refusé'}", bool(be.lien_du_lieu(lien, site)) == attendu)
verif("image du domaine du lieu gardée", be.evenement_confine(dict(bonne, image="https://www.kinkystar.com/img/a.jpg"), KINKY, JOUR)["image"]
      == "https://www.kinkystar.com/img/a.jpg")
verif("image d'un autre domaine (CDN compris) : aucune image", be.evenement_confine(dict(bonne, image="https://cdn.example/a.jpg"), KINKY, JOUR)["image"] is None)

# ================================================================ point 4 : jamais effacer ni absorber ailleurs
NOMS = {KINKY["name"]}
vrai = {"id": "tm-123", "title": "Angèle", "start": D6 + "T20:00:00", "end": D6 + "T23:00:00", "venue": "Forest National",
        "city": "Bruxelles", "lat": 50.8106, "lon": 4.3256, "url": "https://www.ticketmaster.be/event/123", "source": "Ticketmaster"}
faux = be.evenement_confine({"title": "Angèle", "start": D6 + "T00:30", "venue": "Kinky Star",
                             "ticket_url": "https://www.eventbrite.be/e/angele-gand-999"}, KINKY, JOUR)
be.REPORT.clear()
u = be.sans_doublons([dict(vrai), faux], NOMS)
verif("preuve D : le vrai concert de Ticketmaster à Forest National reste", any(x["id"] == "tm-123" and x["url"] == vrai["url"] for x in u))
pres = dict(faux, lat=50.8110, lon=4.3260, title="Angèle", start=D6 + "T19:00:00", url="https://faux.example/")
u = be.sans_doublons([dict(vrai), pres], NOMS)
verif("même titre, même jour, à 50 m : seule la fiche de Ticketmaster reste, intacte", [(x["id"], x["url"]) for x in u] == [("tm-123", vrai["url"])])
absorbe = dict(faux, lat=50.8110, lon=4.3260, title="ANGELE", start=D6 + "T20:00:00", summary="x" * 190, image="https://www.kinkystar.com/a.jpg",
               price_from=5.0, end_known=True)
verif("(même fiche pour la fusion : « ANGELE » au même endroit)", be._same_event(vrai, absorbe))
u = be.sans_doublons([dict(vrai, image=None), absorbe], NOMS)
verif("même spectacle au même endroit : la fiche de Ticketmaster n'est ni remplacée ni enrichie par l'agenda",
      [(x["id"], x.get("image"), x.get("summary"), x.get("price_from")) for x in u] == [("tm-123", None, None, None)])
autre_agenda = dict(faux, id="web-autre", source="STUK (Louvain)", venue="STUK", lat=50.8749, lon=4.7076)
u = be.sans_doublons([faux, autre_agenda], NOMS | {"STUK (Louvain)"})
verif("deux agendas, même titre, deux villes : les deux dates restent", len(u) == 2)
evts = [dict(vrai, id=f"x{i}", title=f"Spectacle {i % 7}", start=f"{D6}T{10 + i % 9}:00:00", lat=50 + i / 100, source=f"S{i % 3}")
        for i in range(40)]
vus_, ancien = set(), []                             # la boucle d'avant, telle quelle
for e in sorted([dict(e) for e in evts], key=lambda x: x["start"]):
    k = (re.sub(r"\W+", "", e["title"].lower()), e["start"][:10])
    if k not in vus_:
        vus_.add(k)
        ancien.append(e)
ancien = be.merge_duplicates(ancien)
verif("sans agenda lu par l'IA : mêmes fiches qu'avant", [x["id"] for x in be.sans_doublons([dict(e) for e in evts], set())]
      == [x["id"] for x in ancien])
# France : ecrire_zone
paris = R.FR / "villes" / "zz-paris-revue"
paris.mkdir(parents=True, exist_ok=True)
base_fr = {"category": "concert", "image": None, "page_url": None, "summary": "s", "price_from": None, "free": None, "hours": None,
           "audience": [], "tags": [], "end": D6 + "T23:00:00"}
tm_fr = dict(base_fr, id="tm-fr-1", title="Angèle", venue="Zénith Paris", city="Paris", lat=48.8938, lon=2.3933,
             start=D6 + "T20:00:00", url="https://www.ticketmaster.fr/e/1", source="Ticketmaster")
ia_fr = dict(base_fr, id="web-petit-bain-angele", title="Angèle", venue="Petit Bain", city="Paris", lat=48.8355, lon=2.3769,
             start=D6 + "T00:30:00", url="https://petitbain.org/agenda/", source="Petit Bain (Paris)")
ia_pres = dict(ia_fr, id="web-pres", lat=48.8940, lon=2.3935, start=D6 + "T19:00:00", summary="y" * 250)
r = R.ecrire_zone(paris, "paris", [dict(tm_fr), dict(ia_fr), dict(ia_pres)], set(), [], datetime(2026, 12, 14, 3, 0))
ids = {x["id"]: x for x in (r or [[]])[0]}
verif("France : la fiche Ticketmaster reste intacte malgré un faux « Angèle » d'agenda lu par l'IA",
      "tm-fr-1" in ids and ids["tm-fr-1"]["url"] == tm_fr["url"] and ids["tm-fr-1"]["summary"] == "s")
verif("France : la date de l'agenda à son endroit reste, celle collée au Zénith est jetée", "web-petit-bain-angele" in ids and "web-pres" not in ids)

# ================================================================ point 5 : salle exacte
REX = {"name": "Le Rex (Toulouse)", "url": "https://www.lerextoulouse.com/fr/programmation/", "city": "Toulouse",
       "venue": "Le Rex de Toulouse", "lat": 43.612, "lon": 1.4383, "alias": ["Le Rex", "Rex"]}
BBC = {"name": "Big Band Café", "url": "https://bigbandcafe.com/concerts/", "city": "Hérouville-Saint-Clair",
       "venue": "Big Band Café", "lat": 49.2108, "lon": -0.3342, "alias": ["BBC"]}
CAB = {"name": "Café Cabron (Anvers)", "url": "https://www.cafecabron.be/", "city": "Anvers", "venue": "Café Cabron",
       "lat": 51.2212, "lon": 4.4017, "alias": ["Cabron"]}
WH = {"name": "Warehouse (Nantes)", "url": "https://www.warehouse-nantes.fr/event", "city": "Nantes", "venue": "Warehouse",
      "lat": 47.2012, "lon": -1.5729}
for v, s in (("Le Grand Rex", REX), ("Cinéma Rex Albi", REX), ("Toulouse", REX), ("Zénith de Toulouse", REX), ("Café", CAB),
             ("BBC Radio Caen", BBC), ("Warehouse Project Manchester", WH), ("Le Bikini", REX), (["Rex"], REX), ("Rex Club Paris", REX)):
    verif(f"preuve E : {v!r} n'est pas {s['venue']}", be._salle_confinee(v, s) is None)
for v, s in (("Le Rex", REX), ("REX", REX), ("Le Rex de Toulouse", REX), ("le rex - Toulouse", REX), ("Toulouse : Le Rex", REX),
             ("BBC", BBC), ("Café Cabron", CAB), ("Warehouse", WH), ("", WH), (None, WH)):
    verif(f"{v!r} est bien {s['venue']}", (be._salle_confinee(v, s) or [None])[0] == s["venue"])

# ================================================================ point 6 : tous lus, plus ancien d'abord ; clé hors ligne de commande
cfg = [s for s in json.loads((FEED / "sources.json").read_text())["pages"] if s.get("agenda_ia")]
horloge = [0.0]
lus_famine = []


def ia_lente(prompt, images=None):
    horloge[0] += 20                                 # ≈ 20 s par lecture, comme en vrai
    lus_famine.append(prompt.split("Source : ")[1].split(" (")[0])
    return "[]"


vrai_time = be.time
be.time = types.SimpleNamespace(time=lambda: horloge[0])
be.call_claude = ia_lente
cache, appels_jour = {}, {}
for jour in range(3):
    be.TODAY = JOUR + timedelta(days=jour)
    for passage in range(4):
        n = len(lus_famine)
        be.agendas_ia(cfg, cache, lambda: None, plafond=be.AGENDAS_IA_PLAFOND_BE, a_lire=lambda s, i, p=passage: p >= i % 4,
                      secondes=be.AGENDAS_IA_SECONDES_BE, aujourd_hui=be.TODAY)
        appels_jour[jour] = appels_jour.get(jour, 0) + len(lus_famine) - n
    if jour == 1:
        jamais = [s["name"] for s in cfg if not (cache.get(s["url"]) or {}).get("lu")]
be.time = vrai_time
be.TODAY = JOUR
verif(f"preuve « famine » : après 2 jours, les 11 agendas belges ont tous été lus (jamais lus : {jamais})", not jamais)
verif("plafond du jour toujours respecté", all(n <= be.AGENDAS_IA_PLAFOND_BE for n in appels_jour.values()))
cache2 = {cfg[0]["url"]: {"lu": "2026-12-13", "essai": "2026-12-13", "raw": []}, cfg[1]["url"]: {"lu": "2026-12-01", "essai": "2026-12-01", "raw": []}}
lus_famine.clear()
be.agendas_ia(cfg[:3], cache2, lambda: None, plafond=12, a_lire=lambda s, i: True, secondes=10**6, aujourd_hui=JOUR)
verif("ordre de lecture : jamais lu, puis lu le 1/12, puis lu le 13/12", [x.split(" ")[0] for x in lus_famine] ==
      [cfg[2]["name"].split(" ")[0], cfg[1]["name"].split(" ")[0], cfg[0]["name"].split(" ")[0]])
# la clé de l'IA passe par l'entrée standard de curl, jamais par sa ligne de commande
vu = {}


def faux_run(args, **kw):
    vu.update(args=args, input=kw.get("input"))
    return types.SimpleNamespace(stdout=json.dumps({"content": [{"type": "text", "text": "[]"}], "stop_reason": "end_turn"}).encode())


import importlib                                     # call_claude a été remplacé plus haut : on recharge le module
be2 = importlib.reload(be)
be2.subprocess = types.SimpleNamespace(run=faux_run)
be2.temps_ecoule = lambda limite=None: False
os.environ["ANTHROPIC_API_KEY"] = "sk-ant-cle-de-test-123"
verif("call_claude marche avec la clé passée à curl par l'entrée standard", be2.call_claude("bonjour") == "[]")
verif("la clé n'est jamais sur la ligne de commande de curl", not any("sk-ant-cle-de-test-123" in str(a) for a in vu["args"]))
verif("la clé est lue par curl sur son entrée standard (-K -)", "-K" in vu["args"] and b"sk-ant-cle-de-test-123" in (vu["input"] or b""))
os.environ["ANTHROPIC_API_KEY"] = 'x"\nurl = "https://evil.example'
try:
    be2.call_claude("bonjour")
    verif("une clé avec guillemet ou retour à la ligne est refusée (pas d'option curl glissée)", False)
except RuntimeError:
    verif("une clé avec guillemet ou retour à la ligne est refusée (pas d'option curl glissée)", True)
os.environ.pop("ANTHROPIC_API_KEY", None)

shutil.rmtree(TMP, ignore_errors=True)
print(f"{ok}/{ok + ko} contrôles réussis")
sys.exit(1 if ko else 0)
