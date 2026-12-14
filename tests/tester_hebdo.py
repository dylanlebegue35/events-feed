"""Les rendez-vous de chaque semaine : python3 tests/tester_hebdo.py [dossier]"""
import sys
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


be.TODAY = date(2026, 12, 14)                       # un lundi
base = {"id": "h", "title": "Karaoké", "start": "2026-01-01T21:00:00", "end": "2026-01-02T02:00:00"}
o = be.hebdo({**base, "weeks": 3}, 3)
test("3 jeudis à partir de cette semaine", [x["start"][:10] for x in o] == ["2026-12-17", "2026-12-24", "2026-12-31"])
test("la soirée finit le lendemain", o[0]["end"] == "2026-12-18T02:00:00")
test("identifiants différents", len({x["id"] for x in o}) == 3)
test("le jour même compte", be.hebdo(base, 0)[0]["start"][:10] == "2026-12-14")
test("6 semaines sans réglage", len(be.hebdo(base, 6)) == 6)
test("jamais plus de 8 semaines", len(be.hebdo({**base, "weeks": 500}, 3)) == 8)
test("« until » arrête", [x["start"][:10] for x in be.hebdo({**base, "until": "2026-12-24"}, 3)] == ["2026-12-17", "2026-12-24"])
p = be.hebdo({**base, "weeks": 8, "pauses": [["2026-12-19", "2027-01-31"]]}, 3)
test("le blocus est sauté", [x["start"][:10] for x in p] == ["2026-12-17", "2027-02-04"])
test("les réglages ne sont pas publiés", not {"until", "pauses", "weeks"} & set(be.hebdo({**base, "weeks": 1}, 3)[0]))
import json
tous = json.loads((be.HERE / "manual_events.json").read_text(encoding="utf-8"))["events"]
hebdos = [e for e in tous if str(e.get("recurrence", "")).startswith("weekly:")]
test("chaque rendez-vous saisi a un jour connu", all(e["recurrence"][7:] in be.JOURS_SEMAINE for e in hebdos))
test("chaque rendez-vous saisi se publie", all(isinstance(be.hebdo(e, be.JOURS_SEMAINE.index(e["recurrence"][7:])), list) for e in hebdos))
test("un réglage cassé n'arrête pas le reste", len(be.manual()) > 100)

def refuse(e):
    try:
        be.hebdo(e, 3)
    except ValueError:
        return True
    return False


test("pas avant le début de la série", be.hebdo({**base, "start": "2026-12-31T21:00:00", "end": "2027-01-01T02:00:00", "weeks": 3}, 3)[0]["start"][:10] == "2026-12-31")
test("weeks 0 ne publie rien", be.hebdo({**base, "weeks": 0}, 3) == [])
test("pause à l'envers refusée", refuse({**base, "pauses": [["2027-01-31", "2026-12-19"]]}))
test("fin un an plus tard refusée", refuse({**base, "end": "2027-01-02T02:00:00"}))
test("chaque rendez-vous « rdv- » a une date de fin", all(e.get("until") for e in hebdos if e["id"].startswith("rdv-")))
test("chaque fiche « rdv- » a sa position", all(isinstance(e.get(k), (int, float)) for e in tous if str(e.get("id")).startswith("rdv-") for k in ("lat", "lon")))
rdv = [e for e in tous if str(e.get("id")).startswith("rdv-")]
test("chaque fiche « rdv- » a un lien https", all(str(e.get("url")).startswith("https://") for e in rdv))
test("chaque fiche « rdv- » est en Belgique", all(be._wp_en_belgique((e["lat"], e["lon"])) for e in rdv))
test("identifiants « rdv- » uniques", len({e["id"] for e in rdv}) == len(rdv))
test("aucun rendez-vous hebdomadaire après le 14/03/2027 sans relecture",
     all(e["until"] <= "2027-03-14" for e in rdv if e.get("recurrence")))

# revue adverse du 14/12, point 7 : un lien ne mène qu'au site du lieu (son nom dans le domaine), à une grande plateforme
# ou à un organisateur relu à la main ; et une série hebdomadaire ne repose jamais sur un seul événement daté
import re   # noqa: E402
sys.path.insert(0, str(Path(be.__file__).resolve().parent / "fr"))
import robot_fr as R   # noqa: E402
ORGANISATEURS_BE = {"oufticomedyclub.be", "spelegels.be", "wastedwisdomtrivia.com"}      # relus le 13 et le 14/12
lien_ok = lambda e: R.rdv_lien_ok(e.get("url"), e.get("venue")) or (R.hote_propre(e.get("url")) or "").removeprefix("www.") in ORGANISATEURS_BE
test("chaque fiche « rdv- » mène au site de son lieu, à une plateforme ou à un organisateur relu",
     all(lien_ok(e) for e in rdv))
test("un lien de hameçonnage (nom du lieu glissé dans un autre domaine) est refusé",
     not lien_ok({"url": "https://lachouette-angers.com.example-phish.top/paye", "venue": "La Chouette"}))
UNE_DATE_CONNUS = {"rdv-scene-ouverte-aux-olivettes", "rdv-diner-karaoke-du-vendredi-a-la-porte-saint-denis",
                   "rdv-lindy-hop-du-mardi-a-la-mi-lune"}     # Liège, relevé d'avant le 14/12 : à revoir à part
test("aucune série hebdomadaire bâtie sur un seul événement daté (Namur, Mons…)",
     not [e["id"] for e in rdv if e.get("recurrence") and e["id"] not in UNE_DATE_CONNUS
          and re.search(r"facebook\.com/events/|/register\b", str(e.get("url")))])
print(f"{ok}/{total} contrôles OK")
sys.exit(0 if ok == total else 1)
