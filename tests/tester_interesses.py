"""Nombre d'intéressés Facebook (champs `interested` et `interested_at`) : python3 tests/tester_interesses.py [dossier]"""
import json, sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()))
import build_events as be

ok = total = 0


def test(nom, cond):
    global ok, total
    total += 1
    ok += bool(cond)
    if not cond:
        print("  ÉCHEC :", nom)


def champs(e):
    return (e.get("interested"), e.get("interested_at"))


# --- l'aide : les deux champs ou aucun, jamais 0 pour « inconnu »
test("chiffre + date valides gardés", champs(be.interesses_valides({"interested": 300, "interested_at": "2026-12-17"})) == (300, "2026-12-17"))
test("1 intéressé gardé", be.interesses_valides({"interested": 1, "interested_at": "2026-12-20"}).get("interested") == 1)
for nom, e in [("0 = inconnu : retiré", {"interested": 0, "interested_at": "2026-12-17"}),
               ("négatif retiré", {"interested": -4, "interested_at": "2026-12-17"}),
               ("vrai/faux retiré", {"interested": True, "interested_at": "2026-12-17"}),
               ("texte retiré", {"interested": "300", "interested_at": "2026-12-17"}),
               ("décimal retiré", {"interested": 3.5, "interested_at": "2026-12-17"}),
               ("sans date : les deux retirés", {"interested": 300}),
               ("date illisible : les deux retirés", {"interested": 300, "interested_at": "17/12/2026"}),
               ("date avec heure : les deux retirés", {"interested": 300, "interested_at": "2026-12-17T10:00:00"}),
               ("date seule : les deux retirés", {"interested_at": "2026-12-17"})]:
    r = be.interesses_valides(dict(e))
    test(nom, "interested" not in r and "interested_at" not in r)
test("une fiche sans champ reste sans champ", champs(be.interesses_valides({"id": "x"})) == (None, None))

# --- les fiches du robot : jamais 0 ni de champ à moitié rempli dans manual_events.json
M = json.loads((Path(be.HERE) / "manual_events.json").read_text(encoding="utf-8"))["events"]
avec = [e for e in M if "interested" in e or "interested_at" in e]
test("des fiches portent le chiffre", len(avec) > 0)
test("toutes ont les deux champs", all("interested" in e and "interested_at" in e for e in avec))
test("tous les chiffres sont des entiers ≥ 1", all(type(e["interested"]) is int and e["interested"] >= 1 for e in avec))
test("toutes les dates sont AAAA-MM-JJ", all(be._JOUR_RELEVE.match(e["interested_at"]) for e in avec))
test("seulement des sorties Facebook (fbx-)", all(str(e["id"]).startswith("fbx-") for e in avec))

# --- fusion de doublons : le chiffre Facebook reste sur la fiche retenue
be.TODAY = date(2026, 12, 20)
base = {"title": "Concert de Noël", "lat": 50.45, "lon": 5.97, "start": "2027-01-09T20:00:00", "end": "2027-01-09T23:00:00", "venue": "Salle X", "city": "Spa"}
fb = {**base, "id": "fbx-1", "source": "Facebook (extension)", "interested": 120, "interested_at": "2026-12-17"}
site = {**base, "id": "web-1", "source": "Billetterie", "image": "https://exemple.be/a.jpg", "summary": "Un concert pour les fêtes de fin d'année."}
for ordre in ((fb, site), (site, fb)):
    r = be.merge_duplicates([dict(x) for x in ordre])
    test("fiche fusionnée en une seule", len(r) == 1)
    test("le chiffre Facebook est sur la fiche retenue", champs(r[0]) == (120, "2026-12-17"))
    test("la fiche retenue est bien la plus riche", r[0]["id"] == "web-1")
fb2 = {**fb, "id": "fbx-2", "interested": 300, "interested_at": "2026-12-20"}
r = be.merge_duplicates([dict(fb), dict(fb2)])
test("deux fiches Facebook : le plus grand chiffre est gardé", len(r) == 1 and champs(r[0]) == (300, "2026-12-20"))
r = be.merge_duplicates([dict(site), {**fb, "interested": 0}])
test("un 0 n'est jamais recopié", len(r) == 1 and "interested" not in r[0] and "interested_at" not in r[0])
r = be.merge_duplicates([dict(site), {**base, "id": "web-2", "source": "Autre site"}])
test("sans chiffre nulle part, aucun champ", len(r) == 1 and "interested" not in r[0])

print(f"{ok}/{total} contrôles OK")
sys.exit(0 if ok == total else 1)
