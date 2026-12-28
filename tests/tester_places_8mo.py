"""places.json reste sous la limite des apps (8 000 000 octets), en perdant le moins possible (28/12/2026).
Lancer : python3 tests/tester_places_8mo.py [places.json]   (sans fichier : 12 000 lieux inventés)"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import build_events as be

rates = 0
def test(nom, ok, detail=""):
    global rates
    rates += not ok
    print(("OK    " if ok else "RATÉ  ") + nom + (f"  ({detail})" if detail else ""))

APP = 8_000_000                                                       # BundledEvents.swift : data.count < 8 000 000
OBLIGATOIRES = ("id", "name", "kind", "kind_label", "lat", "lon")     # PlacesFeed.Item, toutes versions
octets = lambda t: len(t.encode("utf-8"))
lire = lambda t: json.loads(t)["places"]

if len(sys.argv) > 1:
    base = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))["places"]
else:
    base = [{"id": f"osm-node-{i}", "lat": 50.1234567 + i / 1e5, "lon": 4.7654321, "partner": i == 7, "slug": f"resto-{i}", "name": f"Resto numéro {i}",
             "kind": "restaurant" if i % 5 else "museum", "kind_label": "Restaurant italien", "city": "Liège", "image": "https://exemple.be/" + "x" * 260 + ".jpg",
             "rating": 4.0 + (i % 10) / 10, "reviews": i, "hours": None} for i in range(12_000)]
def gonfler(cible):
    """La liste, complétée par des copies de vrais lieux jusqu'à dépasser `cible` octets."""
    l, k = [dict(p) for p in base], 0
    t = octets(be.places_texte(l))
    while t <= cible:
        p = dict(base[k % len(base)], id=f"osm-node-9{k:09d}", slug=f"copie-{k}", partner=False)
        l.append(p); k += 1
        t += len(json.dumps({c: v for c, v in p.items() if v is not None}, ensure_ascii=False, separators=(",", ":")).encode()) + 2
    return l

# --- sous le seuil : rien ne change
petit = base[:2000]
garde, n = be.alleger_places(petit)
test("sous le seuil : aucun lieu retiré, liste intacte", n == 0 and garde is petit)
test("sous le seuil : « partner: false » et coordonnées entières toujours écrits",
     lire(be.places_texte(petit)) == [{k: v for k, v in p.items() if v is not None} for p in petit])
# --- juste au-dessus : version légère, aucun lieu retiré
juste = gonfler(be.PLACES_MAX_OCTETS + 100_000)
garde, n = be.alleger_places(juste)
texte = be.places_texte(garde)
lus = lire(texte)
test("juste au-dessus : aucun lieu retiré", n == 0 and len(lus) == len(juste), f"{len(juste)} lieux")
test("juste au-dessus : le fichier tient", octets(texte) <= be.PLACES_MAX_OCTETS, f"{octets(texte)} octets")
avant = {p["id"]: p for p in juste}
test("champs obligatoires toujours là", all(p.get(c) is not None for p in lus for c in OBLIGATOIRES))
test("position au mètre près", all(abs(p[c] - avant[p["id"]][c]) <= 0.0000051 for p in lus for c in ("lat", "lon")))
test("partenaires gardés, « false » enlevé", all(p.get("partner", False) == (avant[p["id"]].get("partner") is True) for p in lus)
     and not any(p.get("partner") is False for p in lus))
test("tout le reste identique", all({k: v for k, v in p.items() if k not in ("lat", "lon", "partner")}
                                    == {k: v for k, v in avant[p["id"]].items() if v is not None and k not in ("lat", "lon", "partner")} for p in lus))
test("la liste d'origine n'est pas modifiée", any(p.get("partner") is False for p in garde))
# --- très au-dessus : les moins sûrs partent, et seulement en dernier recours
gros = gonfler(9_500_000)
garde, n = be.alleger_places(gros)
texte = be.places_texte(garde)
test("très au-dessus : des lieux partent et le fichier tient", n > 0 and octets(texte) <= be.PLACES_MAX_OCTETS < APP, f"{n} retirés, {octets(texte)} octets")
test("très au-dessus : pas plus que nécessaire", octets(texte) > be.PLACES_MAX_OCTETS - 5_000)
ids = {p["id"] for p in garde}
libre = ("restaurant", "bar", "brunch", "fitness")
test("jamais un partenaire, un lieu choisi à la main ni un autre type de lieu", all(p["id"] in ids for p in gros
     if p.get("partner") is True or str(p["id"]).startswith(("vivyo-", "ajout-")) or p["kind"] not in libre))

print("TOUT PASSE" if not rates else f"{rates} RATÉ(S)")
sys.exit(1 if rates else 0)
