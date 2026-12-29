#!/usr/bin/env python3
"""Purge des fiches passées de fr/rendez_vous.json (28/12/2026) : python3 tests/tester_purge_rendez_vous.py
Sans réseau, sur des fiches inventées : aucun fichier du dépôt n'est modifié."""
import pathlib
import sys
from datetime import date

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "fr"))
from purger_rendez_vous import passee, purger   # noqa: E402

ok = ko = 0


def verif(nom, cond):
    global ok, ko
    if not cond:
        print("ÉCHEC " + nom)
    ok, ko = ok + bool(cond), ko + (not cond)


J = date(2026, 12, 28)
verif("date finie avant-hier : retirée", passee({"end": "2026-12-26T23:00:00"}, J))
verif("date finie hier : gardée (marge d'un jour)", not passee({"end": "2026-12-27T05:00:00"}, J))
verif("date à venir : gardée", not passee({"end": "2027-01-30T05:00:00"}, J))
verif("chaque semaine, until passé : retiré", passee({"recurrence": "weekly:friday", "until": "2026-12-18",
                                                      "end": "2026-11-06T23:00:00"}, J))
verif("chaque semaine, until à venir : gardé même avec une première date ancienne",
      not passee({"recurrence": "weekly:friday", "until": "2027-03-26", "end": "2026-10-02T23:00:00"}, J))
verif("chaque semaine sans until : gardé", not passee({"recurrence": "weekly:friday", "end": "2026-10-02T23:00:00"}, J))
for casse in ({}, {"end": "bientôt"}, {"end": None}, {"recurrence": "weekly:friday", "until": "?"}, "texte", None):
    verif(f"fiche illisible gardée : {casse!r}", not passee(casse, J))
avant = {"_aide": "a", "events": [{"id": "a", "end": "2026-01-01T00:00:00"}, {"id": "b", "end": "2027-01-01T00:00:00"}]}
apres, retirees = purger(avant, J)
verif("purge : seule la fiche passée part, le reste du fichier reste",
      [x["id"] for x in apres["events"]] == ["b"] and [x["id"] for x in retirees] == ["a"] and apres["_aide"] == "a")
verif("purge : l'original n'est pas modifié", len(avant["events"]) == 2)
verif("purge : la relancer ne retire plus rien", purger(apres, J)[1] == [])

print(f"{ok} OK, {ko} échec(s)")
sys.exit(1 if ko else 0)
