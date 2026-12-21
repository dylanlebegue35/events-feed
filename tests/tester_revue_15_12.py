#!/usr/bin/env python3
"""Revue de sécurité du 15/12/2026 (nuit : 42 agendas WordPress de plus, 1 051 événements manuels). Sans réseau :
python3 tests/tester_revue_15_12.py [dossier]
- to_text : une page piégée de 10 Mo (« <nav » ou liens jamais fermés…) se lit en quelques secondes, plus en heures,
  et le texte d'une page normale ne change pas ;
- agendas WordPress : balises écrites « &lt;div&gt; » retirées, portables et adresses mail retirés des résumés,
  plus de nouvelle lecture après 18 min (la dernière lecture réussie est gardée) ;
- sources.json : agendas en https, réglages « ignore_titles » valides ;
- manual_events.json : liens http(s), images https hors réseaux sociaux et jamais la page elle-même, prix plausibles."""
import json, pathlib, re, sys, tempfile, time
from datetime import date
from urllib.parse import urlsplit

ICI = pathlib.Path(__file__).resolve()
FEED = pathlib.Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ICI.parents[1]
sys.path.insert(0, str(FEED))
import build_events as be   # noqa: E402
import page_text            # noqa: E402

ok = ko = 0


def verif(nom, cond):
    global ok, ko
    print(("OK   " if cond else "ÉCHEC ") + nom)
    ok, ko = ok + bool(cond), ko + (not cond)


# ---------------------------------------------------------------- 1) to_text : pages piégées et page normale
for nom, motif in (("« <nav » jamais fermé", "<nav "), ("« <script> » jamais fermé", "<script>"),
                   ("liens jamais fermés", '<a href="x">'), ("« href= » répétés sans « > »", "<a href='x'href='x'"),
                   ("images sans « > »", '<img src="x" '), ("« og:image » répété", "<meta property='og:image' "),
                   ("« < » seuls", "<")):
    page = (motif * (10_000_000 // len(motif) + 1))[:10_000_000]
    t = time.time()
    page_text.to_text(page, "https://lieu.be")
    verif(f"to_text, 10 Mo de {nom} : moins de 8 s ({time.time() - t:.1f} s)", time.time() - t < 8)

page = ('<html><head><meta property="og:image" content="/a.jpg"><script>var x="<a href=\'z\'>";</script></head><body>'
        '<nav><a href="/menu">Menu</a></nav><h1>Concert</h1><img data-src="/p.jpg" src="data:x"><p>Prix : 10 &euro;</p>'
        '<a name="haut">ancre</a><a href="/billets" class="b"><span>Billets</span></a><NAV>jamais fermé<footer>Bas</footer>'
        '</body></html>')
attendu = ('[image principale de la page : https://lieu.be/a.jpg]\nConcert\n ![img](data:x) \nPrix : 10 €\nancre\n'
           ' [Billets](https://lieu.be/billets) \njamais fermé')     # le texte que donnait l'ancienne version
verif("to_text : une page normale donne le même texte qu'avant", page_text.to_text(page, "https://lieu.be/e/1") == attendu)

# ---------------------------------------------------------------- 2) textes des agendas WordPress
verif("agenda : balises écrites en toutes lettres (&lt;div&gt;) retirées du résumé",
      be._wp_texte('Bande annonce &lt;div class=&quot;wp-block&quot;&gt;Un film&lt;/div&gt; &lt;figure class=&quot;wp', 300)
      == "Bande annonce Un film")
verif("agenda : « < 12 ans » et « 3 > 2 » restent (ce ne sont pas des balises)",
      be._wp_texte("Entrée < 12 ans : gratuit, <b>Concert</b> &amp; bar", 300) == "Entrée < 12 ans : gratuit, Concert & bar")
for brut in ("Infos : 0479 24 98 68", "Réservation 0485/57 20 81", "Tél. +32 471 63 09 09", "0456/30.34.26",
             "Contact : 0479 249 868", "écrire à jean.dupont@gmail.com"):
    net = be._wp_sans_contact(brut)
    verif(f"agenda : contact privé retiré du résumé ({brut[-14:]})", not re.search(r"\d{2}\s?\d{2}\s?\d{2}$|@", net))
verif("agenda : dates, prix et téléphone fixe d'un centre culturel gardés",
      be._wp_sans_contact("Le 04/12/2026 à 20h, 12 €, 081 22 33 44") == "Le 04/12/2026 à 20h, 12 €, 081 22 33 44")

TMP = pathlib.Path(tempfile.mkdtemp(prefix="vivyo-revue-15-12-"))
be.HERE, be.OUT = TMP, TMP / "events.json"
be.TODAY = date(2026, 12, 15)
be.geocode = lambda venue, city, world=False: (50.6406, 5.5768)
(TMP / "sources.json").write_text(json.dumps({"agendas_wordpress": [{"name": "Centre culturel test", "url": "https://cc.example",
    "city": "Liège", "venue": "CC", "category_hint": "culture"}]}), encoding="utf-8")
(TMP / "wp_lectures.json").write_text(json.dumps({"Centre culturel test": "2026-12-15"}), encoding="utf-8")
ancien = {"id": "wp-cc-concert-2026-12-20-1a2b3c4d", "title": "Concert", "source": "Centre culturel test",
          "start": "2026-12-20T20:00:00", "end": "2026-12-20T22:00:00", "lat": 50.64, "lon": 5.57}
be.OUT.write_text(json.dumps({"events": [ancien]}), encoding="utf-8")
lus = []
be.fetch = lambda url, timeout=30: lus.append(url) or json.dumps({"events": [{"title": "Atelier", "start_date": "2026-12-22 14:00:00",
    "description": "Inscriptions au 0479 24 98 68 ou atelier@hotmail.com, places limitées",
    "venue": {"venue": "CC", "city": "Liège", "geo_lat": 50.64, "geo_lng": 5.57}}]})
be.temps_ecoule = lambda limite=None: True
be.REPORT.clear()
evs = be.wordpress_agendas()
verif("agenda après 18 min : aucune nouvelle lecture", not lus)
verif("agenda après 18 min : les dates de la dernière lecture réussie restent", [e["title"] for e in evs] == ["Concert"])
verif("agenda après 18 min : signalé dans le rapport", be.REPORT and not be.REPORT[-1]["ok"] and "temps" in be.REPORT[-1]["erreur"])
be.temps_ecoule = lambda limite=None: False
evs = be.wordpress_agendas()
verif("agenda dans les temps : lu normalement", lus and [e["title"] for e in evs] == ["Atelier"])
verif("agenda : le portable et l'adresse mail ne sont pas dans le résumé publié",
      evs and "0479" not in evs[0]["summary"] and "@" not in evs[0]["summary"] and "places limitées" in evs[0]["summary"])
lus.clear()
be.temps_ecoule = lambda limite=None: True
be.wordpress_agendas(sources=[{"name": "Agenda FR", "url": "https://fr.example", "city": "Lille", "venue": "X"}],
                     dans_le_pays=lambda pos: True)
verif("robot France : sa propre gestion du temps n'est pas changée", lus == ["https://fr.example/wp-json/tribe/events/v1/events"
      f"?per_page=50&start_date={be.TODAY.isoformat()}"])

# ---------------------------------------------------------------- 3) les fichiers du dépôt
sources = json.loads((FEED / "sources.json").read_text(encoding="utf-8"))
agendas = sources.get("agendas_wordpress", [])
verif("sources.json : chaque agenda WordPress est en https", all(str(s.get("url", "")).startswith("https://") for s in agendas))
verif("sources.json : pas deux agendas du même nom (wp_lectures.json est rangé par nom)",
      len({s["name"] for s in agendas}) == len(agendas))
mauvais = []
for s in agendas:
    try:
        re.compile(s.get("ignore_titles") or "")
    except re.error:
        mauvais.append(s["name"])
verif(f"sources.json : réglages « ignore_titles » valides {mauvais or ''}", not mauvais)

RESEAUX = re.compile(r"(^|\.)(instagram\.com|cdninstagram\.com|fbcdn\.net|facebook\.com|fbsbx\.com|googleusercontent\.com|"
                     r"gstatic\.com|ggpht\.com|tiktokcdn\.com|pinimg\.com|twimg\.com)$")
LIEN = re.compile(r"https?://[^\s\"'<>\\]+")
defauts = {"lien": [], "image": [], "image = page": [], "image d'un réseau social": [], "prix": []}
for e in json.loads((FEED / "manual_events.json").read_text(encoding="utf-8"))["events"]:
    for k in ("url", "page_url", "tickets"):
        if e.get(k) is not None and not (isinstance(e[k], str) and LIEN.fullmatch(e[k])):
            defauts["lien"].append(e.get("id"))
    img = e.get("image")
    if img is not None:
        if not (isinstance(img, str) and LIEN.fullmatch(img) and img.startswith("https://")):
            defauts["image"].append(e.get("id"))
        elif img in (e.get("url"), e.get("page_url")):
            defauts["image = page"].append(e.get("id"))
        elif RESEAUX.search((urlsplit(img).hostname or "").lower()):
            defauts["image d'un réseau social"].append(e.get("id"))
    p = e.get("price_from")
    if p is not None and (isinstance(p, bool) or not isinstance(p, (int, float)) or not 0 <= p <= 1000):
        defauts["prix"].append(e.get("id"))
for nom, ids in defauts.items():
    verif(f"manual_events.json : aucun défaut « {nom} » {ids[:5] if ids else ''}", not ids)

print(f"\n{ok} OK / {ko} échec(s)")
sys.exit(1 if ko else 0)
