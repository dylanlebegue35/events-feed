#!/usr/bin/env python3
"""Tableau d'avancement de la France (pour REPRISE/13-france.md) : python3 fr/tableau_fr.py
Lit fr/villes/<ville>/events.json et places.json ; n'écrit rien."""
import json
from datetime import date
from pathlib import Path

FR = Path(__file__).resolve().parent
ACT = {"bowling", "escape", "karting", "laser", "trampoline", "climbing", "padel", "icerink", "billiards", "arcade", "minigolf",
       "waterpark", "park", "zoo", "sky", "paintball", "axe", "adventure", "kayak", "wake", "ski", "cave", "tennis", "swimming",
       "golf", "horse", "squash", "petanque", "bike"}
lignes = ["| Ville | Événements | dont avec photo | Lieux | Activités | Bars | Restos | Musées + incontournables | Lieux avec photo | Date |",
          "|---|---|---|---|---|---|---|---|---|---|"]
tot = [0] * 8
for v in json.loads((FR / "villes.json").read_text())["villes"]:
    d = FR / "villes" / v["slug"]
    ev = json.loads((d / "events.json").read_text())["events"] if (d / "events.json").exists() else []
    pl = json.loads((d / "places.json").read_text())["places"] if (d / "places.json").exists() else []
    n = [len(ev), sum(1 for e in ev if e.get("image")), len(pl), sum(1 for p in pl if p["kind"] in ACT),
         sum(1 for p in pl if p["kind"] == "bar"), sum(1 for p in pl if p["kind"] == "restaurant"),
         sum(1 for p in pl if p["kind"] in ("museum", "sight")), sum(1 for p in pl if p.get("image"))]
    tot = [a + b for a, b in zip(tot, n)]
    lignes.append(f"| {v['nom']} | " + " | ".join(f"{x:,}".replace(",", " ") for x in n) + f" | {date.today().strftime('%d/%m/%Y')} |")
lignes.append("| **Total** | " + " | ".join(f"**{x:,}**".replace(",", " ") for x in tot) + " | |")
print("\n".join(lignes))
