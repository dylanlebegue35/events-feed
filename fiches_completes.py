"""Combien de fiches d'événements sont complètes ? (« full data », demande de Dylan du 2/12/2026)

Compte, par source, la part des événements de events.json qui ont : une photo, l'heure de début, l'heure (ou le jour)
de fin, un prix (gratuit compris), un lien de réservation ou de billetterie (pas seulement Facebook) et une adresse
précise (pas le centre de la ville). Rien n'est modifié.

    python3 fiches_completes.py [events.json] [--json]
"""
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).parent
CHAMPS = ("photo", "debut", "fin", "prix", "reservation", "adresse")
NOMS = {"photo": "Photo", "debut": "Heure de début", "fin": "Fin", "prix": "Prix",
        "reservation": "Lien billets / résa", "adresse": "Adresse"}
# pas un lien de réservation : la page Facebook (déjà le lien « source »), un raccourci, une messagerie
PAS_RESA = re.compile(r"(^|\.)(facebook\.com|fb\.me|m\.me|instagram\.com|linktr\.ee|youtube\.com|forms\.gle|urls\.fr)$", re.I)


def _heure(s):
    return (s or "")[11:16]


def champs(e, centres):
    """Les 6 champs, vrais ou faux, pour un événement."""
    d = {}
    d["photo"] = bool(e.get("image"))
    # l'app n'affiche pas 10 h (heure par défaut du robot) ni minuit (Facebook sans heure) : « horaire à confirmer »
    d["debut"] = _heure(e.get("start")) not in ("", "00:00", "10:00")
    try:
        s, f = datetime.fromisoformat(e["start"]), datetime.fromisoformat(e.get("end") or e["start"])
        # fin par défaut du robot : début + 3 h (Facebook, propositions), ou rien (= début)
        d["fin"] = f > s and (f - s).total_seconds() != 3 * 3600
    except (TypeError, ValueError):
        d["fin"] = False
    d["prix"] = e.get("free") is True or e.get("price_from") is not None or bool(e.get("price_note")) or e.get("price_max") is not None
    host = urlsplit(e.get("tickets") or e.get("url") or "").netloc.lower().removeprefix("www.")
    d["reservation"] = bool(host) and not PAS_RESA.search(host)
    centre = centres.get((e.get("city") or "").strip().lower())
    pos = (round(e["lat"], 5), round(e["lon"], 5))
    d["adresse"] = bool(e.get("address")) or (centre is not None and pos != centre) or (centre is None and e.get("venue") != e.get("city"))
    return d


def compter(events, geocache):
    centres = {k[5:]: (round(v[0], 5), round(v[1], 5)) for k, v in geocache.items()
               if k.startswith("none|") and isinstance(v, list) and len(v) == 2}
    par_source = {}
    for e in events:
        src = e.get("source") or "?"
        src = "Facebook (extension)" if src.startswith("Facebook (extension") else src
        c = par_source.setdefault(src, {"total": 0, **{k: 0 for k in CHAMPS}})
        c["total"] += 1
        for k, v in champs(e, centres).items():
            c[k] += v
    tout = {"total": 0, **{k: 0 for k in CHAMPS}}
    for c in par_source.values():
        for k in tout:
            tout[k] += c[k]
    return tout, dict(sorted(par_source.items(), key=lambda x: -x[1]["total"]))


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    chemin = Path(args[0]) if args else HERE / "events.json"
    events = json.loads(chemin.read_text())["events"]
    geo = json.loads((HERE / "geocache.json").read_text()) if (HERE / "geocache.json").exists() else {}
    tout, par_source = compter(events, geo)
    if "--json" in sys.argv:
        print(json.dumps({"tout": tout, "sources": par_source}, ensure_ascii=False, indent=1))
        return
    pc = lambda n, t: f"{round(100 * n / t):>3} %" if t else "  –  "
    print(f"{'Source':38} {'Fiches':>6}  " + "  ".join(f"{NOMS[k][:11]:>11}" for k in CHAMPS))
    for src, c in [("TOUT", tout)] + list(par_source.items()):
        print(f"{src[:38]:38} {c['total']:>6}  " + "  ".join(f"{pc(c[k], c['total']):>11}" for k in CHAMPS))


if __name__ == "__main__":
    main()
