#!/usr/bin/env python3
"""L'adresse vivyo.app/lieu/<nom-ville> de chaque lieu français (12/12/2026), comme en Belgique.

    python3 fr/adresses_fr.py                        # donne une adresse aux lieux qui n'en ont pas (puis commit de fr/)
    python3 fr/adresses_fr.py --verifier             # rien n'est écrit : dit s'il manque des adresses (code 1)
    python3 fr/adresses_fr.py --chercher "le truc" --ville lille     # le lien d'un lieu (mails, QR)

Le registre, fr/adresses/00.json à 3f.json : {"<slug>": ["<id du lieu>", "<ville du fichier>", lat, lon]}. C'est lui
qui fait foi : une adresse donnée ne change plus et ne passe jamais à un autre lieu, même si le lieu change de nom ou
disparaît (il garde alors sa dernière ville). OpenStreetMap recrée parfois un lieu sous un autre identifiant (un point
redessiné en bâtiment) : le nouveau reprend l'adresse s'il a le même nom, à moins de 150 m. Il est découpé en 64 morceaux pour que le Worker vivyo-sorties
n'en lise qu'un seul (≈ 60 Ko), puis le seul fichier de la ville : jamais les 60 000 lieux d'un coup.
Le champ « slug » des fr/villes/<ville>/places.json (lu par l'app) en est la copie.

Jamais en conflit avec la Belgique : les adresses de places.json et de lieux_choisis.json sont réservées ici, et
build_events.py réserve à son tour celles de ce registre.
"""
import json
import math
import re
import sys
from pathlib import Path

FR = Path(__file__).resolve().parent            # …/events-feed/fr
RACINE = FR.parent
sys.path.insert(0, str(RACINE))
import build_events as be                         # noqa: E402  (slug_auto, _safe_place, places_texte : comme en Belgique)

NB_PAQUETS = 64                # à garder identique dans sorties-worker/worker.js (dépôt studio-apps)
# au-delà, un fichier de ville n'est pas réécrit (l'app 1.9 lit jusqu'à 16 Mo pour la France, le Worker jusqu'à 15 Mo)
TAILLE_MAX_FICHIER = 9_000_000
MEME_LIEU_METRES = 150
# En plus des mots interdits en Belgique : les arnaques courantes en France (un nom OpenStreetMap peut être inventé)
MOTS_INTERDITS_FR = {"ameli", "amende", "amendes", "antai", "chronopost", "colissimo", "impot", "impots", "remboursement", "urssaf"}


def paquet(slug):
    """Le morceau du registre où chercher une adresse : FNV-1a 32 bits, le même calcul que dans le Worker."""
    h = 0x811C9DC5
    for octet in slug.encode("utf-8"):
        h = ((h ^ octet) * 0x01000193) & 0xFFFFFFFF
    return f"{h % NB_PAQUETS:02x}"


def adresse_valide(s):
    return isinstance(s, str) and len(s) <= 40 and bool(be.SLUG_LIEU.fullmatch(s))


def interdit(s):
    return be.slug_interdit(s) or bool(MOTS_INTERDITS_FR & set(s.split("-")))


def proposee(p):
    """« nom-ville », sans les mots interdits."""
    s = be.slug_auto(p.get("name"), p.get("city"))
    return be.slug_auto("", p.get("city")) if interdit(s) else s


def metres(a, b, c, d):
    return math.hypot(a - c, (b - d) * math.cos(math.radians(a))) * 111_320


def lire_registre(dossier=None):
    """{slug: [id, ville, lat, lon]}. Un morceau illisible arrête tout : on ne redonne jamais une adresse faute de l'avoir lue."""
    registre = {}
    for f in sorted((dossier or FR / "adresses").glob("*.json")):
        for slug, v in json.loads(f.read_text(encoding="utf-8")).items():
            if (adresse_valide(slug) and isinstance(v, list) and len(v) == 4 and all(isinstance(x, str) for x in v[:2])
                    and all(isinstance(x, (int, float)) for x in v[2:])):
                registre[slug] = v
            else:
                raise SystemExit(f"Registre abîmé : {f.name}, entrée {slug!r}")
    return registre


def texte_paquet(entrees):
    lignes = [json.dumps(k) + ":" + json.dumps(v, ensure_ascii=False, separators=(",", ":")) for k, v in sorted(entrees.items())]
    return "{\n" + ",\n".join(lignes) + "\n}\n"


def adresses_belges(racine=None):
    """Toutes les adresses belges : celles publiées (places.json) et celles fixées à la main (QR imprimés)."""
    racine = racine or RACINE
    prises = set()
    for nom, cle in (("places.json", "places"), ("lieux_choisis.json", "lieux")):
        donnees = json.loads((racine / nom).read_text(encoding="utf-8"))      # illisible : on s'arrête
        prises |= {p["slug"] for p in donnees.get(cle, []) if isinstance(p, dict) and isinstance(p.get("slug"), str)}
    # les pages de partenaires restent en ligne même si le lieu a quitté la liste : le Worker les sert en premier
    return prises | {f.stem for f in (racine / "sorties" / "lieu").glob("*.html")}


def lire_villes(fr=None):
    """[(ville, chemin, date, lieux)] dans l'ordre de villes.json (un lieu présent dans deux villes est rangé dans la
    première)."""
    fr = fr or FR
    ordre = [v["slug"] for v in json.loads((fr / "villes.json").read_text(encoding="utf-8"))["villes"]]
    autres = sorted(d.name for d in (fr / "villes").iterdir() if d.is_dir() and d.name not in set(ordre))
    villes = []
    for ville in ordre + autres:
        f = fr / "villes" / ville / "places.json"
        if f.exists():
            donnees = json.loads(f.read_text(encoding="utf-8"))
            villes.append((ville, f, donnees.get("generated"), donnees["places"]))
    return villes


def attribuer(villes, registre, belges):
    """Complète le registre avec les lieux de `villes` et pose leur « slug ». Renvoie (nouvelles, perdues)."""
    premier = {}                                       # id → (ville, lieu)
    for ville, _, _, lieux in villes:
        for p in lieux:
            premier.setdefault(p["id"], (ville, p))
    perdues = []
    for slug in sorted(registre):
        if slug in belges or interdit(slug):           # prise par un lieu belge entre-temps, ou mot interdit ajouté depuis
            perdues.append((slug, registre.pop(slug)[0]))
    par_id = {v[0]: slug for slug, v in registre.items()}
    pris = belges | set(registre)
    nouveaux = [i for i in sorted(premier) if i not in par_id]       # ordre des identifiants : toujours le même résultat
    # un lieu recréé sous un autre identifiant : même nom (au numéro près), même endroit → il reprend son adresse
    orphelines = {}
    for slug, v in registre.items():
        if v[0] not in premier:
            orphelines.setdefault(re.sub(r"-[0-9]+$", "", slug), []).append(slug)
    for i in nouveaux:
        ville, p = premier[i]
        base = proposee(p)
        proches = sorted((metres(registre[s][2], registre[s][3], p["lat"], p["lon"]), s)
                         for s in orphelines.get(base, []) + orphelines.get(re.sub(r"-[0-9]+$", "", base), [])
                         if registre[s][0] not in premier)
        if proches and proches[0][0] < MEME_LIEU_METRES:
            slug = proches[0][1]
            registre[slug][0] = i
            par_id[i] = slug
    nouvelles = 0
    for i in nouveaux:
        if i in par_id:
            continue
        ville, p = premier[i]
        base = proposee(p)
        slug, k = base, 2
        while slug in pris:
            slug = f"{be._couper_slug(base, 40 - len(str(k)) - 1)}-{k}"
            k += 1
        registre[slug] = [i, ville, round(p["lat"], 4), round(p["lon"], 4)]
        par_id[i] = slug
        pris.add(slug)
        nouvelles += 1
    for v in registre.values():
        if v[0] in premier:
            ville, p = premier[v[0]]
            v[1:] = [ville, round(p["lat"], 4), round(p["lon"], 4)]
    for _, _, _, lieux in villes:
        for p in lieux:
            p["slug"] = par_id[p["id"]]
    return nouvelles, perdues


def poser(lieux, registre=None):
    """Remet sur des lieux fraîchement fabriqués (lieux_fr.py) l'adresse qu'ils avaient déjà."""
    par_id = {v[0]: slug for slug, v in (lire_registre() if registre is None else registre).items()}
    for p in lieux:
        if p.get("id") in par_id:
            p["slug"] = par_id[p["id"]]
    return lieux


def a_ecrire(villes, registre, fr=None):
    """{chemin: texte} des seuls fichiers qui changent. Tout est préparé avant d'écrire quoi que ce soit."""
    fr = fr or FR
    fichiers = {}
    for ville, f, genere, lieux in villes:
        propres = [q for q in (be._safe_place(p) for p in lieux) if q]
        texte = be.places_texte(propres, genere if isinstance(genere, str) else None)
        if len(texte.encode("utf-8")) > TAILLE_MAX_FICHIER:
            raise SystemExit(f"{ville} : places.json dépasserait {TAILLE_MAX_FICHIER // 1_000_000} Mo, rien n'est écrit")
        if texte != f.read_text(encoding="utf-8"):
            fichiers[f] = texte
    paquets = {f"{n:02x}": {} for n in range(NB_PAQUETS)}
    for slug, v in registre.items():
        paquets[paquet(slug)][slug] = v
    for nom, entrees in paquets.items():
        f = fr / "adresses" / f"{nom}.json"
        texte = texte_paquet(entrees)
        if not f.exists() or f.read_text(encoding="utf-8") != texte:
            fichiers[f] = texte
    return fichiers


def donner(verifier=False, fr=None, racine=None):
    fr = fr or FR
    villes, registre = lire_villes(fr), lire_registre(fr / "adresses")
    nouvelles, perdues = attribuer(villes, registre, adresses_belges(racine or fr.parent))
    fichiers = a_ecrire(villes, registre, fr)
    for slug, i in perdues:
        print(f"! /lieu/{slug} est devenue belge ou interdite : le lieu français {i} reçoit une autre adresse", file=sys.stderr)
    print(f"Adresses des lieux de France : {len(registre)} au registre, {nouvelles} nouvelles, "
          f"{len(fichiers)} fichiers {'à écrire' if verifier else 'écrits'}")
    if not verifier:
        (fr / "adresses").mkdir(exist_ok=True)
        for f, texte in fichiers.items():
            tmp = f.with_suffix(".tmp")
            tmp.write_text(texte, encoding="utf-8")
            tmp.replace(f)
    return nouvelles, len(fichiers)


def chercher(bout, ville=None):
    """Affiche le lien des lieux dont le nom contient ces mots."""
    mots = be.slug_texte(bout).split("-")
    vus = []
    for v, _, _, lieux in lire_villes():
        if ville and be.slug_texte(ville) not in (v, be.slug_texte(v)):
            continue
        for p in lieux:
            if p.get("slug") and all(m in be.slug_texte(p.get("name")) for m in mots) and p["id"] not in vus:
                vus.append(p["id"])
                print(f"{p.get('name')} · {p.get('kind_label')} · {p.get('city')}\n  https://vivyo.app/lieu/{p['slug']}")
                if len(vus) >= 10:
                    return
    if not vus:
        print("Aucun lieu trouvé (essaie un bout plus court du nom).")


if __name__ == "__main__":
    args = sys.argv[1:]
    if "--chercher" in args:
        bout = args[args.index("--chercher") + 1]
        chercher(bout, args[args.index("--ville") + 1] if "--ville" in args else None)
    else:
        nouvelles, changes = donner(verifier="--verifier" in args)
        sys.exit(1 if "--verifier" in args and changes else 0)
