#!/usr/bin/env python3
"""Retire de fr/rendez_vous.json les fiches qui ne peuvent plus jamais sortir (28/12/2026) : une date passée depuis plus
d'un jour, ou un rendez-vous de chaque semaine dont « until » est passé. Le robot lit au plus RDV_MAX fiches.

  python3 fr/purger_rendez_vous.py            montre ce qui partirait, sans rien écrire
  python3 fr/purger_rendez_vous.py --ecrire   réécrit le fichier

Une fiche illisible (date absente ou mal écrite) est gardée : à corriger à la main, jamais à effacer en silence."""
import json
import pathlib
import sys
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

FICHIER = pathlib.Path(__file__).resolve().parent / "rendez_vous.json"
MARGE = timedelta(days=1)


def passee(fiche, aujourd_hui):
    """Vrai seulement si la fiche est à coup sûr terminée."""
    limite = aujourd_hui - MARGE
    try:
        if fiche.get("recurrence"):
            return bool(fiche.get("until")) and date.fromisoformat(fiche["until"]) < limite
        return datetime.fromisoformat(str(fiche["end"])).date() < limite
    except (AttributeError, KeyError, TypeError, ValueError):
        return False


def purger(donnees, aujourd_hui):
    """(données sans les fiches passées, fiches retirées) ; l'original n'est pas modifié."""
    retirees = [x for x in donnees["events"] if passee(x, aujourd_hui)]
    gardees = [x for x in donnees["events"] if not passee(x, aujourd_hui)]
    return {**donnees, "events": gardees}, retirees


def main(arguments):
    texte = FICHIER.read_text(encoding="utf-8")
    donnees = json.loads(texte)
    propre, retirees = purger(donnees, datetime.now(ZoneInfo("Europe/Paris")).date())
    print(f"{len(donnees['events'])} fiches, {len(retirees)} passées, {len(propre['events'])} gardées")
    if "--ecrire" in arguments and retirees:
        fin = "\n" if texte.endswith("\n") else ""
        FICHIER.write_text(json.dumps(propre, ensure_ascii=False, indent=1) + fin, encoding="utf-8", newline="\n")
        print("fichier réécrit")


if __name__ == "__main__":
    main(sys.argv[1:])
