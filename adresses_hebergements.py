#!/usr/bin/env python3
"""Adresses vivyo.app/lieu/<adresse> des hébergements (hôtels, auberges, chambres d'hôtes) : un lien et un QR code pour
chacun (15/12/2026, demande de Dylan : « chaque lieu doit avoir son QR code et son lien »).

Les hébergements sont dans hebergements.json (fichier à part, fabriqué par build_hebergements.py). Ils partagent les
adresses /lieu/ des autres lieux (places.json) : le Worker vivyo-sorties et l'app cherchent d'abord dans places.json, puis
dans hebergements.json. Une adresse ne doit donc jamais désigner deux lieux différents, d'un fichier à l'autre non plus.

Règles (les mêmes que pour places.json, build_events.attribuer_slugs) :
- « nom-ville » (« hotel-le-pavillon-spa »), 40 caractères au plus, « -2 », « -3 »… si elle est prise ;
- une adresse donnée ne change plus jamais, même si l'hôtel est renommé sur OpenStreetMap : elle est notée dans
  hebergements_slugs.json (identifiant → adresse), qui n'oublie rien, même un hôtel disparu de la liste pendant un mois.
  Son adresse reste réservée : personne d'autre ne la reçoit, un QR imprimé ne tombe jamais sur un autre hôtel ;
- jamais l'adresse d'un lieu de places.json, sauf pour le même objet OpenStreetMap (même identifiant : un hôtel qui est
  aussi un restaurant garde la même adresse des deux côtés) ;
- places.json de son côté ne donne jamais une adresse déjà réservée ici (build_events.attribuer_slugs, « reservees »).

Ce module n'a besoin d'aucun réseau et n'importe rien du robot : slug_auto et _couper_slug lui sont donnés.
"""
import json
import unicodedata
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
HEBERGEMENTS = HERE / "hebergements.json"
REGISTRE = HERE / "hebergements_slugs.json"
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
MAX_SLUG = 40


def slug_valide(s):
    return isinstance(s, str) and 0 < len(s) <= MAX_SLUG and SLUG.fullmatch(s) is not None


def lire_registre(chemin=REGISTRE):
    """{identifiant: adresse}. Fichier absent : {} (première fois). Fichier illisible : erreur, jamais de départ à zéro
    par accident (les adresses déjà imprimées changeraient)."""
    chemin = Path(chemin)
    if not chemin.exists():
        return {}
    d = json.loads(chemin.read_text(encoding="utf-8"))
    s = d.get("slugs") if isinstance(d, dict) else None
    if not isinstance(s, dict):
        raise ValueError(f"{chemin.name} : pas de table « slugs »")
    out = {}
    for i, v in s.items():
        if isinstance(i, str) and i and slug_valide(v):
            out[i] = v
    return out


def ecrire_registre(registre, chemin=REGISTRE):
    """Une ligne par hôtel, triées : un changement se lit bien dans git."""
    lignes = ",\n".join(f"  {json.dumps(i, ensure_ascii=False)}: {json.dumps(registre[i])}" for i in sorted(registre))
    aide = ("Adresses vivyo.app/lieu/<adresse> des hébergements (adresses_hebergements.py, 15/12/2026) : identifiant "
            "OpenStreetMap -> adresse. Rien n'est jamais retiré ni changé : une adresse imprimée sur un QR code ne tombe "
            "pas sur un autre hôtel, même si l'hôtel disparaît d'OpenStreetMap un mois.")
    texte = '{\n "aide": ' + json.dumps(aide, ensure_ascii=False) + ',\n "slugs": {\n' + lignes + "\n }\n}\n"
    json.loads(texte)
    tmp = Path(str(chemin) + ".tmp")
    tmp.write_text(texte, encoding="utf-8")
    tmp.replace(chemin)


_SUSPECT = re.compile(
    r"https?:|www\.|\[\.\]|vivyo|(?:\d[ ().\-/_]{0,2}){9,}"
    r"|\b[a-z0-9-]{2,}\.(?:com|be|net|org|io|ly|me|gl|eu|fr|nl|de|app|xyz|info|shop|club|site|online|link|gg|to|co|do|uk|us|ru|cc|tk|ml"
    r"|top|biz|pro|page|live|store|tech|fun|vip|cn|in|es|it|ch|lu)\b", re.I)


def suspect(texte):
    """16/12/2026 (revue de sécurité) : le nom et l'adresse d'un hôtel viennent d'OpenStreetMap, que tout le monde peut
    modifier. Un texte avec un lien, un numéro de téléphone (9 chiffres ou plus) ou « vivyo » n'a pas sa place dans la liste.
    Même règle que `suspect` du Worker (worker.js)."""
    return isinstance(texte, str) and bool(_SUSPECT.search(unicodedata.normalize("NFKC", texte)))


def adresses_des_lieux(chemin):
    """{identifiant: adresse} des lieux de places.json (ceux qui ont une adresse valide)."""
    d = json.loads(Path(chemin).read_text(encoding="utf-8"))
    return {p["id"]: p["slug"] for p in d.get("places", []) if isinstance(p, dict) and isinstance(p.get("id"), str)
            and slug_valide(p.get("slug"))}


def attribuer(hotels, places_par_id, registre, slug_auto, couper):
    """Donne une adresse à chaque hôtel de la liste (clé « slug », modifie `hotels` et `registre`).
    Renvoie (nouvelles, gardees, partagees, deplacees) : adresses créées, adresses reprises de la mémoire ou du fichier,
    adresses reprises d'un lieu de places.json (même objet OpenStreetMap), et hôtels déplacés (déjà comptés dans « nouvelles »).
    Un lieu qui existe déjà garde son adresse : celles des lieux et de la mémoire sont réservées d'avance.
    16/12/2026 (revue de sécurité) : si l'adresse notée d'un hôtel est devenue celle d'un AUTRE lieu (course entre le robot et
    la génération, lieu revenu après une absence), c'est l'hôtel qui reçoit une autre adresse, jamais le lieu : sans cela le
    contrôle du robot restait rouge et la liste des hôtels ne pouvait plus se mettre à jour."""
    pris_lieux = set(places_par_id.values())
    proprietaire = {}                                   # adresse -> identifiant de l'hôtel à qui elle est notée
    for i in sorted(registre):
        proprietaire.setdefault(registre[i], i)
    for i in [i for i in registre if proprietaire.get(registre[i]) != i]:
        del registre[i]                                 # deux hôtels notés avec la même adresse : le premier la garde
    # une adresse déjà écrite dans hebergements.json mais absente de la mémoire (fichier fait avant la mémoire, ou
    # modifié à la main) est notée, si personne d'autre ne l'a
    for h in sorted(hotels, key=lambda h: h["id"]):
        s, i = h.get("slug"), h["id"]
        if i in registre or not slug_valide(s) or s in proprietaire:
            continue
        if s in pris_lieux and places_par_id.get(i) != s:
            continue                                    # c'est l'adresse d'un autre lieu
        registre[i] = s
        proprietaire[s] = i
    nouvelles = gardees = partagees = deplacees = 0
    for h in sorted(hotels, key=lambda h: h["id"]):
        i = h["id"]
        s = registre.get(i)
        if s is not None and s in pris_lieux and places_par_id.get(i) != s:
            del registre[i]                             # l'adresse notée est celle d'un autre lieu : l'hôtel en reçoit une autre
            if proprietaire.get(s) == i:
                del proprietaire[s]
            s = None
            deplacees += 1
        if s is not None:                               # déjà notée : elle ne change plus jamais
            h["slug"] = s
            gardees += 1
            continue
        s = places_par_id.get(i)
        if s is not None and s not in proprietaire:     # le même objet est aussi un lieu de places.json
            registre[i] = h["slug"] = s
            proprietaire[s] = i
            partagees += 1
            continue
        base = slug_auto(h.get("name"), h.get("city"))
        s, k = base, 2
        while s in pris_lieux or s in proprietaire:
            s = f"{couper(base, MAX_SLUG - len(str(k)) - 1)}-{k}"
            k += 1
        registre[i] = h["slug"] = s
        proprietaire[s] = i
        nouvelles += 1
    return nouvelles, gardees, partagees, deplacees


def controler(hotels, places_par_id):
    """Ce qui ne va pas, sans rien corriger : {« sans_adresse »: n, « invalides »: n, « en_double »: n,
    « prises_par_un_lieu »: n}. Tout doit valoir 0 (le robot l'écrit dans rapport.json)."""
    c = {"sans_adresse": 0, "invalides": 0, "en_double": 0, "prises_par_un_lieu": 0}
    vus = {}
    pris_lieux = {}
    for i, s in places_par_id.items():
        pris_lieux.setdefault(s, i)
    for h in hotels:
        s, i = h.get("slug"), h.get("id")
        if s is None:
            c["sans_adresse"] += 1
        elif not slug_valide(s):
            c["invalides"] += 1
        else:
            if s in vus and vus[s] != i:
                c["en_double"] += 1
            vus.setdefault(s, i)
            if s in pris_lieux and pris_lieux[s] != i:
                c["prises_par_un_lieu"] += 1
    return c


def reservees(hebergements=HEBERGEMENTS, registre=REGISTRE):
    """Toutes les adresses d'hébergements, à ne jamais donner à un nouveau lieu de places.json : celles du fichier ET de
    la mémoire (un hôtel disparu un mois garde la sienne). Renvoie (ensemble, erreur ou None)."""
    pris, erreur = set(), None
    try:
        pris.update(lire_registre(registre).values())
    except Exception as ex:
        erreur = f"{Path(registre).name} illisible ({type(ex).__name__})"
    try:
        d = json.loads(Path(hebergements).read_text(encoding="utf-8"))
        pris.update(p["slug"] for p in d.get("places", []) if isinstance(p, dict) and slug_valide(p.get("slug")))
    except FileNotFoundError:
        pass
    except Exception as ex:
        erreur = (erreur + " ; " if erreur else "") + f"{Path(hebergements).name} illisible ({type(ex).__name__})"
    return pris, erreur
