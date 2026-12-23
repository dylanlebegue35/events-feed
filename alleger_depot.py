#!/usr/bin/env python3
"""Allège d'un coup toutes les affiches déjà dans posters/ (20/12/2026). À lancer à la main sur le Mac, jamais par le robot.

Utilisation (Pillow nécessaire : pip install pillow) :
    python3 alleger_depot.py            simulation : rien n'est écrit, le rapport dit ce qui changerait
    python3 alleger_depot.py --ecrire   applique
Options : --limite N (seulement les N premiers fichiers, pour essayer), --processus N (4 par défaut), --dossier CHEMIN.

Ce qu'il fait, dans cet ordre :
1. les affiches utilisées par events.json, puis celles citées par les autres fichiers (manual_events.json,
   images_choisies.json…), puis toutes les autres : chacune est allégée par alleger_images.py (JPEG ≤ 200 Ko visés,
   jamais agrandie), et reçoit sa miniature posters/m/<nom sans extension>.jpg ;
2. un .jpg allégé garde son nom (même adresse) ; un .png ou un .webp allégé devient <même nom>.jpg, et l'ancien fichier
   n'est effacé qu'après avoir relu le .jpg (vraie image que l'app affichera) ;
3. migration des adresses : dans TOUS les fichiers .json et .html du dépôt (events.json, images_refusees.json,
   images_choisies.json, sorties_images.json, pages /sorties…), chaque adresse …/posters/<nom>.png|webp devenue .jpg est
   réécrite (une photo refusée reste refusée, une photo choisie reste choisie) ; le suivi « vues » de images_verifiees.json
   (clé = nom du fichier) suit aussi, sinon le robot effacerait la copie comme inutilisée ;
4. rapport avant/après : nombre de fichiers, Mo, médiane, p90, max, fichiers de plus de 200 et 500 Ko.
Relancé, il ne change plus rien (les affiches allégées portent une marque, les miniatures existent déjà). Il répare aussi
les adresses .png/.webp revenues d'une autre branche après une fusion.
"""
import argparse, json, os, pathlib, re, statistics, sys
from concurrent.futures import ProcessPoolExecutor

ICI = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ICI))
import alleger_images as A      # noqa: E402

RAW_POSTERS = "events-feed/main/posters/"
# …/events-feed/main/posters/<nom> (adresse complète) ou "posters/<nom> (morceau d'adresse, adresse_contient des refus) ;
# jamais …/storage/posters/… d'un autre site
REF = re.compile(r"(" + re.escape(RAW_POSTERS) + r'|(?<=")posters/)([A-Za-z0-9][A-Za-z0-9._-]{0,150})')
IMG = re.compile(r"\.(?:jpe?g|png|webp)$", re.I)
CONVERTIBLE = re.compile(r"\.(?:png|webp)$", re.I)
IMG_MIN_COTE = 500                                  # build_events.IMG_MIN_COTE (copié : pas d'import du gros robot ici)
IMG_MAX_OCTETS = 8_000_000
EXCLUS = {".git", "posters", "photos_lieux", "photo_refs", "__pycache__", "node_modules"}


def fichiers_texte(racine):
    """Tous les .json et .html du dépôt, hors posters/ et dossiers d'images."""
    for dossier, sous, fichiers in os.walk(racine):
        sous[:] = [s for s in sous if s not in EXCLUS and not s.startswith(".")]
        for f in fichiers:
            if f.endswith((".json", ".html")):
                yield pathlib.Path(dossier) / f


def references(racine):
    """{nom de fichier de posters/ : nombre de citations} pour events.json d'une part, tous les autres fichiers de l'autre."""
    evenements, autres = {}, {}
    for f in fichiers_texte(racine):
        try:
            texte = f.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        cible = evenements if f == racine / "events.json" else autres
        for m in REF.finditer(texte):
            cible[m[2]] = cible.get(m[2], 0) + 1
    return evenements, autres


def _lisible(b):
    """L'app affichera-t-elle ces octets ? (JPEG/PNG/WebP qui se décode, grand côté ≥ 500 px, pas trop lourd)."""
    if len(b) > IMG_MAX_OCTETS:
        return False
    d = A.dimensions(b)
    return bool(d) and max(d) >= IMG_MIN_COTE


def traiter(chemin):
    """Travail d'un processus : (nom, taille d'avant, grande ou None si inchangée, extension, miniature ou None)."""
    b = pathlib.Path(chemin).read_bytes()
    grande, ext, mini = A.preparer(b)
    if grande == b or not _lisible(grande):
        return pathlib.Path(chemin).name, len(b), None, None, mini
    return pathlib.Path(chemin).name, len(b), grande, ext, mini


def stats(tailles):
    t = sorted(tailles)
    if not t:
        return {"fichiers": 0, "Mo": 0, "mediane_Ko": 0, "p90_Ko": 0, "max_Ko": 0, "plus_de_200_Ko": 0, "plus_de_500_Ko": 0}
    return {"fichiers": len(t), "Mo": round(sum(t) / 1e6, 1), "mediane_Ko": round(statistics.median(t) / 1000),
            "p90_Ko": round(t[min(len(t) - 1, int(0.9 * len(t)))] / 1000), "max_Ko": round(t[-1] / 1000),
            "plus_de_200_Ko": sum(1 for x in t if x > 200_000), "plus_de_500_Ko": sum(1 for x in t if x > 500_000)}


def migrer_texte(texte, correspondance):
    """Réécrit …/posters/<ancien nom> en …/posters/<nouveau nom> ; (texte, nombre de remplacements)."""
    n = 0

    def rep(m):
        nonlocal n
        nouveau = correspondance.get(m[2])
        if not nouveau:
            return m[0]
        n += 1
        return m[1] + nouveau
    return REF.sub(rep, texte), n


def _sans_doublon(paires):
    """object_pairs_hook : refuse un objet JSON où la migration aurait créé deux fois la même clé."""
    cles = [k for k, _ in paires]
    if len(cles) != len(set(cles)):
        raise ValueError("clé en double après migration : " + next(k for k in cles if cles.count(k) > 1)[:120])
    return dict(paires)


def migrer_fichiers(racine, correspondance, ecrire):
    """Migration des adresses dans tous les .json/.html ; {fichier : remplacements}. Un fichier qui ne se relirait plus
    (JSON cassé, clé en double) n'est pas écrit et figure dans le rapport."""
    bilan, erreurs = {}, {}
    if not correspondance:
        return bilan, erreurs
    for f in fichiers_texte(racine):
        try:
            texte = f.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if "posters/" not in texte:
            continue
        nouveau, n = migrer_texte(texte, correspondance)
        if not n:
            continue
        if f.suffix == ".json":
            try:
                json.loads(nouveau, object_pairs_hook=_sans_doublon)
            except ValueError as ex:
                erreurs[str(f.relative_to(racine))] = str(ex)[:200]
                continue
        bilan[str(f.relative_to(racine))] = n
        if ecrire:
            f.write_text(nouveau, encoding="utf-8")
    return bilan, erreurs


def migrer_vues(racine, correspondance, ecrire):
    """images_verifiees.json : « vues » est indexé par nom de fichier (ext-….png) ; même format que le robot."""
    f = racine / "images_verifiees.json"
    try:
        cache = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    vues = cache.get("vues")
    if not isinstance(vues, dict):
        return 0
    n = 0
    for ancien, nouveau in correspondance.items():
        if ancien in vues:
            jour = vues.pop(ancien)
            vues[nouveau] = max(str(jour), str(vues.get(nouveau, "")))
            n += 1
    if n and ecrire:
        f.write_text(json.dumps(cache, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
    return n


def _ecrire_atomique(chemin, octets):
    tmp = chemin.with_name(chemin.name + ".tmp-allege")
    tmp.write_bytes(octets)
    os.replace(tmp, chemin)


def main(argv=None):
    p = argparse.ArgumentParser(description="Allège les affiches de posters/ (simulation par défaut).")
    p.add_argument("--ecrire", action="store_true", help="appliquer (sinon : simulation)")
    p.add_argument("--limite", type=int, default=0, help="seulement les N premiers fichiers (essai)")
    p.add_argument("--processus", type=int, default=4)
    p.add_argument("--dossier", default=str(ICI), help="dossier events-feed (par défaut : celui du script)")
    a = p.parse_args(argv)
    if not A.disponible():
        print("Pillow n'est pas installé : pip install pillow (rien n'a été fait).")
        return 1
    racine = pathlib.Path(a.dossier).resolve()
    posters = racine / "posters"
    ecrire = a.ecrire
    print(("ÉCRITURE" if ecrire else "SIMULATION (rien n'est écrit ; --ecrire pour appliquer)") + f" dans {racine}")

    evenements, autres = references(racine)
    tous = sorted(f for f in posters.iterdir() if f.is_file() and IMG.search(f.name))
    rang = lambda f: (0 if f.name in evenements else 1 if f.name in autres else 2, f.name)
    tous.sort(key=rang)
    if a.limite:
        tous = tous[:a.limite]
    noms_existants = {f.name for f in posters.iterdir() if f.is_file()}
    avant = {f.name: f.stat().st_size for f in tous}

    apres, correspondance, minis = {}, {}, {}
    conflits, illisibles, changees, inchangees = [], [], 0, 0
    # --processus 1 : tout dans ce processus (tests) ; sinon plusieurs processus en parallèle
    pool = ProcessPoolExecutor(a.processus) if a.processus > 1 else None
    resultats = pool.map(traiter, [str(f) for f in tous], chunksize=8) if pool else map(traiter, [str(f) for f in tous])
    try:
        for nom, taille, grande, ext, mini in resultats:
            mini_chemin = posters / "m" / (pathlib.Path(nom).stem + ".jpg")
            if grande is None:
                apres[nom] = taille
                inchangees += 1
                if mini and not mini_chemin.exists():
                    minis[nom] = len(mini)
                    if ecrire:
                        mini_chemin.parent.mkdir(exist_ok=True)
                        _ecrire_atomique(mini_chemin, mini)
                elif mini_chemin.exists():
                    minis[nom] = mini_chemin.stat().st_size
                continue
            nouveau = nom if not CONVERTIBLE.search(nom) else CONVERTIBLE.sub(".jpg", nom)
            if nouveau != nom and nouveau in noms_existants:
                conflits.append(nom)            # un autre fichier porte déjà ce nom : on ne touche à rien
                apres[nom] = taille
                continue
            if ecrire:
                # écrit à côté, relu sur le disque, puis seulement mis à la place (et l'ancien .png/.webp effacé)
                tmp = posters / (nouveau + ".tmp-allege")
                tmp.write_bytes(grande)
                if not _lisible(tmp.read_bytes()):
                    tmp.unlink(missing_ok=True)
                    illisibles.append(nom)      # l'ancien fichier reste tel quel
                    apres[nom] = taille
                    continue
                os.replace(tmp, posters / nouveau)
                if nouveau != nom:
                    (posters / nom).unlink()
                if mini:
                    mini_chemin.parent.mkdir(exist_ok=True)
                    _ecrire_atomique(mini_chemin, mini)
            if nouveau != nom:
                correspondance[nom] = nouveau
                noms_existants.add(nouveau)
            apres[nouveau] = len(grande)
            if mini:
                minis[nouveau] = len(mini)
            changees += 1
    finally:
        if pool:
            pool.shutdown()

    # adresses .png/.webp encore citées alors que seul le .jpg existe (passage précédent, autre branche fusionnée)
    for nom in set(evenements) | set(autres):
        jpg = CONVERTIBLE.sub(".jpg", nom)
        if jpg != nom and nom not in correspondance and not (posters / nom).exists() and (posters / jpg).exists():
            correspondance[nom] = jpg
    bilan, erreurs = migrer_fichiers(racine, correspondance, ecrire)
    vues = migrer_vues(racine, correspondance, ecrire)

    utilisees_avant = [avant[n] for n in evenements if n in avant]
    utilisees_apres = [apres[correspondance.get(n, n)] for n in evenements if correspondance.get(n, n) in apres]
    rapport = {
        "mode": "écriture" if ecrire else "simulation",
        "fichiers_traites": len(tous), "allegees": changees, "inchangees": inchangees,
        "png_webp_devenus_jpg": len(correspondance), "conflits_de_nom": conflits, "relus_illisibles": illisibles,
        "miniatures": {"nombre": len(minis), "Mo": round(sum(minis.values()) / 1e6, 1),
                       "mediane_Ko": round(statistics.median(minis.values()) / 1000) if minis else 0},
        "affiches_d_events_json": {"avant": stats(utilisees_avant), "apres": stats(utilisees_apres)},
        "tout_posters": {"avant": stats(avant.values()), "apres": stats(apres.values())},
        "adresses_migrees": bilan, "fichiers_non_migres": erreurs, "vues_migrees": vues,
    }
    print(json.dumps(rapport, ensure_ascii=False, indent=1))
    return 1 if erreurs or illisibles else 0


if __name__ == "__main__":
    sys.exit(main())
