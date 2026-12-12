#!/usr/bin/env python3
"""Adresses des lieux de France (12/12/2026), sans réseau : python3 tests/tester_adresses_fr.py [dossier d'events-feed]

Une adresse donnée ne change plus et ne passe jamais à un autre lieu ; jamais une adresse belge ; la Belgique ne reprend
jamais une adresse française ; les morceaux du registre sont ceux que le Worker ira lire. Dossiers temporaires seulement.
"""
import json, pathlib, sys, tempfile

FEED = pathlib.Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FEED / "fr"))
sys.path.insert(0, str(FEED))
import adresses_fr as a                            # noqa: E402
import build_events as be                          # noqa: E402

echecs, faits = [], 0


def verifie(nom, ok):
    global faits
    faits += 1
    if not ok:
        echecs.append(nom)


def lieu(i, nom, ville, **kw):
    return dict(id=i, name=nom, kind="bar", kind_label="Bar", city=ville, lat=50.6, lon=3.06, partner=False, **kw)


def monde(villes, belges=("le-central-lille",), choisis=("betch",)):
    racine = pathlib.Path(tempfile.mkdtemp(prefix="vivyo-adresses-"))
    fr = racine / "fr"
    (fr / "villes").mkdir(parents=True)
    (fr / "villes.json").write_text(json.dumps({"villes": [{"slug": v} for v in villes]}))
    for v, lieux in villes.items():
        poser(fr, v, lieux)
    (racine / "places.json").write_text(json.dumps({"places": [{"slug": s} for s in belges]}))
    (racine / "lieux_choisis.json").write_text(json.dumps({"lieux": [{"slug": s} for s in choisis]}))
    return fr


def poser(fr, ville, lieux):
    (fr / "villes" / ville).mkdir(exist_ok=True)
    (fr / "villes" / ville / "places.json").write_text(be.places_texte(lieux, "2026-12-12T00:00:00"), encoding="utf-8")


def slugs(fr, ville):
    return {p["id"]: p.get("slug") for p in json.loads((fr / "villes" / ville / "places.json").read_text())["places"]}


fr = monde({"lille": [lieu("b", "Le Central", "Lille"), lieu("a", "Le Central", "Lille"), lieu("c", "Betch", ""),
                      lieu("d", "Vivyo Officiel", "Lille"), lieu("e", "constructor", "")],
            "roubaix": [lieu("a", "Le Central", "Lille")]})
a.donner(fr=fr)
s = slugs(fr, "lille")
verifie("jamais l'adresse belge, ordre des identifiants", s["a"] == "le-central-lille-2" and s["b"] == "le-central-lille-3")
verifie("jamais l'adresse d'un QR imprimé", s["c"] == "betch-2")
verifie("mots interdits", s["d"] == "lieu-lille")
verifie("même lieu dans deux villes : une adresse", slugs(fr, "roubaix")["a"] == s["a"])
r = a.lire_registre(fr / "adresses")
verifie("registre : première ville", r["le-central-lille-2"][:2] == ["a", "lille"])
verifie("chaque adresse dans son morceau",
        all(k in json.loads((fr / "adresses" / (a.paquet(k) + ".json")).read_text()) for k in r))
verifie("même calcul que le Worker (FNV-1a)", a.paquet("a") == f"{0xe40c292c % 64:02x}")
verifie("rien à refaire au deuxième passage", a.donner(fr=fr) == (0, 0))

# le lieu change de nom : l'adresse reste ; il disparaît : elle n'est donnée à personne ; il revient : il la reprend
poser(fr, "lille", [lieu("a", "Nouveau Nom", "Lille"), dict(lieu("f", "Le Central", "Lille"), lat=50.9)])
poser(fr, "roubaix", [])
a.donner(fr=fr)
s = slugs(fr, "lille")
r = a.lire_registre(fr / "adresses")
verifie("renommé : même adresse", s["a"] == "le-central-lille-2")
verifie("disparu : adresse gardée, avec sa dernière ville", r["le-central-lille-3"][:2] == ["b", "lille"])
verifie("disparu : jamais reprise", s["f"] == "le-central-lille-4")
poser(fr, "roubaix", [lieu("b", "Le Central", "Lille")])
a.donner(fr=fr)
verifie("revenu : la sienne", slugs(fr, "roubaix")["b"] == "le-central-lille-3"
        and a.lire_registre(fr / "adresses")["le-central-lille-3"][:2] == ["b", "roubaix"])
verifie("poser() remet l'adresse sur une fiche refaite",
        a.poser([lieu("a", "x", "y")], a.lire_registre(fr / "adresses"))[0]["slug"] == "le-central-lille-2")

# recréé sous un autre identifiant au même endroit : même adresse ; loin de là : une nouvelle
poser(fr, "roubaix", [lieu("b2", "Le Central", "Lille")])
a.donner(fr=fr)
verifie("recréé au même endroit : l'adresse suit", slugs(fr, "roubaix")["b2"] == "le-central-lille-3")
poser(fr, "roubaix", [dict(lieu("b3", "Le Central", "Lille"), lat=50.7)])
a.donner(fr=fr)
verifie("même nom ailleurs : autre adresse", slugs(fr, "roubaix")["b3"] not in ("le-central-lille-2", "le-central-lille-3"))
poser(fr, "roubaix", [lieu("g", "Remboursement Ameli", "Lille")])
a.donner(fr=fr)
verifie("arnaque française : jamais dans l'adresse", slugs(fr, "roubaix")["g"].startswith("lieu-lille")
        or slugs(fr, "roubaix")["g"] == "lille")
(fr.parent / "sorties" / "lieu").mkdir(parents=True)
(fr.parent / "sorties" / "lieu" / "vieux-partenaire.html").write_text("page")
verifie("page d'un ancien partenaire réservée", "vieux-partenaire" in a.adresses_belges(fr.parent))

# morceau abîmé : on s'arrête sans rien écrire (sinon des adresses seraient redonnées)
(fr / "adresses" / "00.json").write_text("{pas du json")
avant = (fr / "villes" / "lille" / "places.json").read_text()
try:
    a.donner(fr=fr)
    verifie("registre abîmé refusé", False)
except (ValueError, SystemExit):
    verifie("registre abîmé refusé", (fr / "villes" / "lille" / "places.json").read_text() == avant)

# la Belgique : un lieu nouveau ne prend pas une adresse française, un lieu déjà publié garde la sienne
lieux = [dict(id="be-1", name="Chez Léa", city="Mons", slug=None), dict(id="be-2", name="Le Zinc", city="Mons", slug=None)]
be.attribuer_slugs(lieux, [{"id": "be-2", "slug": "le-zinc-mons"}], {"chez-lea-mons", "le-zinc-mons"})
verifie("Belgique : adresse française évitée", lieux[0]["slug"] == "chez-lea-mons-2")
verifie("Belgique : adresse déjà publiée gardée", lieux[1]["slug"] == "le-zinc-mons")

print(f"{faits - len(echecs)}/{faits} contrôles réussis")
for e in echecs:
    print("ÉCHEC :", e)
sys.exit(1 if echecs else 0)
