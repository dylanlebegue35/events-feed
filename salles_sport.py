#!/usr/bin/env python3
"""Salles de sport de Belgique et de France (10/12/2026, demande de Dylan), depuis OpenStreetMap.

    python3 salles_sport.py            # récolte et réécrit salles_sport.json (à relancer à la main, une fois par mois)
    python3 salles_sport.py depuis D   # pareil, à partir de réponses OpenStreetMap déjà gardées (D/osm-BE.json, D/osm-FR.json)
    python3 salles_sport.py villes     # ajoute les salles françaises aux fichiers fr/villes/<ville>/places.json

Pour envoyer sur GitHub des fichiers de villes réécrits : repartir de la dernière version d'origin, relancer « villes »,
et pousser hors des passages « photos France » (2 h 13, 8 h 13, 14 h 13, 20 h 13 à Bruxelles, jusqu'à 50 min).

Les robots ne font que LIRE salles_sport.json : aucun appel réseau à chaque passage, et aucune photo n'est jamais
cherchée pour une salle (ni Google, ni son site) : l'app montre une carte Vivyo.
Données : © les contributeurs d'OpenStreetMap, licence ODbL. N'importe qui peut modifier OpenStreetMap : le site web
n'est gardé que s'il porte bien le nom de la salle, que sa page ne parle ni de casino, ni de porno, ni de domaine à
vendre, et qu'il ne renvoie pas ailleurs ; chaque fiche repasse par build_events._safe_place.
"""
import json, math, os, re, subprocess, sys, unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import cartes_vivyo
from pathlib import Path
from urllib.parse import quote
from urllib.parse import urlencode

HERE = Path(__file__).resolve().parent
FICHIER = HERE / "salles_sport.json"
UA = "StudioAppsBot/1.0 (events-feed)"
SERVEURS = ["https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter",
            "https://overpass.kumi.systems/api/interpreter"]
MINIMUM = {"BE": 500, "FR": 3000}      # moins : réponse coupée ou serveur en panne, on garde la récolte précédente
MAXIMUM = {"BE": 3000, "FR": 15000}    # plus : des faux lieux ajoutés en masse
BOITE = {"BE": (49.4, 51.6, 2.4, 6.5), "FR": (41.2, 51.2, -5.3, 9.7)}
RAYON_FR_KM = 10                       # salles d'une ville française : à 10 km du centre au plus
TAILLE_MAX_VILLE = 7_800_000           # les apps ne lisent pas un places.json de plus de 8 Mo (12/12 : photos de Paris)
LIBELLE = "Salle de sport"             # un seul libellé : l'app s'en sert comme titre de rubrique
# grandes chaînes : seulement leur vrai site (OpenStreetMap est modifiable par n'importe qui, « basic-fit-promo.com » passerait)
CHAINES = [(re.compile(r"\bbasic ?fit\b"), ("basic-fit.com", "basic-fit.be", "basic-fit.fr")),
           (re.compile(r"\bfitness ?park\b"), ("fitnesspark.fr", "fitnesspark.pf", "fitnesspark.be", "fitnesspark.com")),
           (re.compile(r"\bon ?air\b"), ("onair-fitness.fr", "onair-fitness.com")),
           (re.compile(r"\bjims\b"), ("jims.be",)),
           (re.compile(r"\bneoness\b"), ("neoness.fr",)),
           (re.compile(r"\bkeep ?cool\b"), ("keepcool.fr",)),
           (re.compile(r"\borange bleue\b"), ("lorangebleue.fr",)),
           (re.compile(r"\bmagic ?form\b"), ("magic-form.fr",)),
           (re.compile(r"\bappart ?fitness\b|\bl appart\b"), ("lappartfitness.com", "l-appart.net")),
           (re.compile(r"\bvita ?liberte\b"), ("vitaliberte.fr",)),
           (re.compile(r"\bliberty ?gym\b"), ("libertygym.fr",)),
           (re.compile(r"\bgiga ?fit\b"), ("gigafit.fr",)),
           (re.compile(r"\belancia\b"), ("elancia.fr",)),
           (re.compile(r"\bbodyhit\b"), ("bodyhit.fr",)),
           (re.compile(r"\bwefit\b"), ("wefit.club",)),
           (re.compile(r"\banytime fitness\b"), ("anytimefitness.fr", "anytimefitness.be", "anytimefitness.com", "anytimefitness.nl"))]
# nom publicitaire, injurieux ou qui contient une adresse web : la salle n'est pas gardée
NOM_REFUSE = re.compile(
    r"vivyo|gratis|korting|\bactie\b|winactie|gratuit|cadeau|\bpromo\b|whats ?app|telegram|crypto|bonus|\biphone\b|connard|salope|encul|\bpute|\bmerde|\bnique\b|"
    r"[a-z0-9-]{2,}\.(?:ru|top|win|xyz|shop|vip|bet|cc|tk|biz|pro|store|live|click|buzz|icu|info|online|site)\b", re.I)
# horaires : seulement le vocabulaire des horaires d'OpenStreetMap (pas de texte libre)
HORAIRES = re.compile(r"(?:\b(?:Mo|Tu|We|Th|Fr|Sa|Su|PH|SH|Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec|off|closed|open|"
                      r"sunrise|sunset|week|easter)\b|[0-9 :;,+\-\u2013/\[\]()|])+")
# la page refuse les robots mais s'ouvre dans un navigateur : le lien est gardé
REFUSE_LES_ROBOTS = {"401", "403", "405", "429", "503"}
# pas une salle où l'on s'inscrit : appareils en plein air, kiné, beauté, et le reste à écarter
PAS_UNE_SALLE = re.compile(
    r"outdoor fitness|fitness outdoor|street ?workout|parcours (de )?(sante|fitness)|\bagres\b|beweegtuin|finnenpiste|"
    r"\bkine\b|kinesi(the|tera)|physio|osteopat|massage|institut de beaute|esthetique|solarium|amincis|\bminceur\b|"
    r"\bsex|erotic|libertin|casino|poker|\behpad\b|revalidat|\bferme\b definitivement|baby ?gym|aqua ?baby")


def nom_suspect(nom):
    """Publicité, injure, adresse web, faux « officiel », ou lettres déguisées (cyrillique, grec, chiffres entourés)."""
    return bool(NOM_REFUSE.search(nom)) or any(unicodedata.name(c, "").startswith(("CYRILLIC", "GREEK", "COMBINING ENCLOSING"))
                                               for c in nom)


def adresse_sure(a):
    """Pas de numéro de téléphone ni de compte « @ » glissé dans une adresse."""
    return None if not a or re.search(r"@|(?:\d[ .\-/]?){8,}", a) else a


def horaires_surs(h):
    return h if isinstance(h, str) and len(h) <= 120 and HORAIRES.fullmatch(h) and not re.search(r"\+ ?\d|\d{5}", h) else None


def domaine(url):
    """Le domaine d'un lien https, sans « www. »."""
    return str(url or "").lower().split("//")[-1].split("/")[0].split("?")[0].removeprefix("www.")


def chez_la_chaine(nom, site, chaines):
    """Vrai si le nom est celui d'une enseigne connue et le lien est sur son domaine officiel."""
    d = domaine(site)
    return any(rx.search(plat(nom)) and (d in off or d.endswith(tuple("." + o for o in off))) for rx, off in chaines)


# Revue du 14/12 : un mot courant (« danse », « yoga »…) ne suffit pas à prouver qu'un site est celui de la salle
# (n'importe qui peut acheter un domaine qui le contient, puis le mettre sur OpenStreetMap).
MOTS_SPORT = set("danse dance dans dansschool yoga pilates judo dojo karate boxe boxing kick kickboxing fight crossfit gym gymnase "
                 "fitness pole espace ecole academie academy academia atelier art arts maison sport sports club studio salle "
                 "center centre cercle flamenco salsa forme bien etre energie corps mouvement team training combat martial "
                 "martiaux school ville chez mon ton son les des aux the and pour avec".split())
DOMAINE_LOUCHE = re.compile(r"\.(ru|top|win|xyz|shop|vip|bet|cc|tk|biz|pro|store|live|click|buzz|icu|info|online|site)$")


def domaine_au_nom(nom, site):
    """Le domaine porte-t-il vraiment le nom : un mot à lui, le nom entier, ses initiales, ou exactement un bout du nom."""
    d = domaine(site)
    colle = re.sub(r"[^a-z0-9]", "", d.rsplit(".", 1)[0])
    mots = plat(nom).split()
    if not colle or not mots or DOMAINE_LOUCHE.search(d):
        return False
    if "crossfit" in plat(nom) and (d == "crossfit.com" or d.endswith(".crossfit.com")):
        return True                                                     # annuaire officiel des salles affiliées
    entier = "".join(mots)
    if any(len(m) >= 4 and m not in MOTS_SPORT and m in colle for m in mots) or (len(entier) >= 7 and entier in colle):
        return True
    initiales = "".join(m[0] for m in mots if m not in ("and", "et", "de", "des", "du", "la", "le", "les", "the", "of", "for", "l", "d"))
    if len(colle) >= 4 and colle in (entier, initiales):
        return True
    return len(colle) >= 5 and any(colle == "".join(mots[i:j]) for i in range(len(mots)) for j in range(i + 2, len(mots) + 1))


def adresse_url(s):
    """Une adresse avec des accents est encodée (les vieux iPhone n'ouvrent pas le bouton sinon)."""
    return quote(s, safe=":/?&=#%-._~+,;@!$'()*") if s and not s.isascii() else s


def lien_salle(nom, site, own_site):
    s = site_sur(nom, site, own_site)
    if not s or any(rx.search(plat(nom)) for rx, _ in CHAINES):          # chaîne : son domaine officiel est déjà imposé
        return s
    return adresse_url(s) if domaine_au_nom(nom, s) else None


def garder_domaine(fiches, anciens):
    """Un lieu déjà publié qui change de site n'est pas suivi tout seul (tout le monde peut modifier OpenStreetMap)."""
    for f in fiches:
        avant = anciens.get(f["id"])
        if avant and f.get("website") and domaine(avant) != domaine(f["website"]):
            print(f"À relire : {f['name']} change de site ({domaine(avant)} -> {domaine(f['website'])}), ancien gardé")
            f["website"] = avant


def sans_scripts(page):
    """La page sans ses blocs <script> et <style> (une boucle : une expression bloquait des minutes sur une page piégée)."""
    bas, bouts, i = page.lower(), [], 0
    for m in re.finditer(r"<(script|style)\b", bas):
        if m.start() < i:
            continue
        bouts.append(page[i:m.start()])
        fin = bas.find("</" + m.group(1), m.end())
        if fin < 0:
            return " ".join(bouts)
        fin = bas.find(">", fin)
        i = len(page) if fin < 0 else fin + 1
    bouts.append(page[i:])
    return " ".join(bouts)


def plat(s):
    s = unicodedata.normalize("NFKD", str(s or "").lower())
    return re.sub(r"[^a-z0-9]+", " ", "".join(c for c in s if not unicodedata.combining(c))).strip()


def km(a, b):
    p = math.pi / 180
    x = math.sin((b[0] - a[0]) * p / 2) ** 2 + math.cos(a[0] * p) * math.cos(b[0] * p) * math.sin((b[1] - a[1]) * p / 2) ** 2
    return 12742 * math.asin(math.sqrt(x))


def site_sur(nom, site, own_site):
    """Le site de la salle s'il porte bien son nom ; pour une grande chaîne, seulement son domaine officiel. Sinon None."""
    if not isinstance(site, str) or not site.startswith("https://") or not own_site(nom, site):
        return None
    for rx, domaines in CHAINES:
        if rx.search(plat(nom)):
            m = re.match(r"https://([a-z0-9.-]+)(?::\d+)?(?:[/?#]|$)", site, re.I)
            hote = m.group(1).lower() if m else ""
            return site if any(hote == d or hote.endswith("." + d) for d in domaines) else None
    return site


def examiner_site(nom, site, own_site, lire, detourne, chaines=None, strict=False):
    """Le lien à garder après avoir ouvert la page (site, ou None) : retiré si le site est mort, s'il parle de casino, de
    paris, de porno ou de domaine à vendre, ou s'il renvoie vers un site qui ne porte pas le nom de la salle."""
    trace = []
    try:
        code, corps, _ = lire(site, 500_000, timeout=15, trace=trace)
        if code in ("000", "hôte refusé") and not site.startswith("https://www."):      # certificat posé sur « www » seulement
            site, trace = "https://www." + site[len("https://"):], []
            code, corps, _ = lire(site, 500_000, timeout=15, trace=trace)
    except Exception:
        return None
    if trace and not site_sur(nom, trace[-1], own_site):
        return None
    if code != "200":
        # robots refusés ou panne du serveur : le domaine est toujours le sien (un domaine racheté répond, lui)
        # strict (friteries et burgers) : un site qui refuse le robot n'est gardé que sur un domaine officiel d'enseigne
        if strict and not chez_la_chaine(nom, site, chaines or CHAINES):
            return None
        return site if code in REFUSE_LES_ROBOTS or re.fullmatch(r"5\d\d", code) else None
    page = corps.decode("utf-8", "ignore")
    page = page[:200_000]
    titre = re.search(r"<title[^<>]{0,200}>(.{0,300}?)</title>", page, re.S | re.I)
    desc = re.search(r"<meta[^<>]{0,200}name=[\"']description[\"'][^<>]{0,200}content=[\"']([^\"'<>]{0,500})", page, re.I)
    texte = " ".join(m.group(1) for m in (titre, desc) if m)[:2000]
    dans_le_nom = {m.group(0).lower() for m in detourne.finditer(nom)}
    return None if any(m.group(0).lower() not in dans_le_nom for m in detourne.finditer(texte)) else site


def verifier_sites(fiches, own_site, chaines=None, strict=False):
    """Ouvre le site de chaque salle (lecture sûre de robot_fr) et retire les liens douteux. Les domaines officiels des
    grandes chaînes (CHAINES) ne sont pas relus : ils sont imposés."""
    sys.path.insert(0, str(HERE / "fr"))
    import robot_fr
    from lieux_fr import DETOURNE
    chaines = CHAINES if chaines is None else chaines
    a_lire = [f for f in fiches if f["website"] and not any(rx.search(plat(f["name"])) for rx, _ in chaines)]
    with ThreadPoolExecutor(max_workers=16) as pool:
        gardes = list(pool.map(lambda f: examiner_site(f["name"], f["website"], own_site, robot_fr.telecharger_sur, DETOURNE, chaines, strict), a_lire))
    for f, site in zip(a_lire, gardes):
        f["website"] = site
    print(f"Sites ouverts : {len(a_lire)}, liens retirés (mort, racheté ou qui renvoie ailleurs) : {sum(1 for s in gardes if not s)}")


def nom_commune(c):
    """« PARIS », « Lyon 6e Arrondissement », « BLAGNAC » → « Paris », « Lyon », « Blagnac »."""
    c = re.sub(r"\s+", " ", str(c or "")).strip()
    m = re.match(r"^(paris|lyon|marseille)(\s*\d.*|\s+cedex.*)?$", c, re.I)
    if m:
        return m.group(1).title()
    c = re.sub(r"\s+cedex\b.*$", "", c, flags=re.I)
    return (c.title() if c.isupper() or c.islower() else c)[:60]


def _curl(url, *args, delai=60):
    r = subprocess.run(["curl", "-s", "--max-time", str(delai), "--proto", "=https", "--max-filesize", "30000000", "-A", UA,
                        "-H", "Accept: application/json", url, *args], capture_output=True)
    return json.loads(r.stdout)


# salles « de niche » (12/12/2026, Dylan : « je veux aussi les salles un peu niche ») : boxe et sports de combat, danse,
# yoga, pilates. L'escalade a déjà sa catégorie. Une salle n'est gardée que si TOUS ses sports sont dans ces listes : les
# halls de sport communaux (basket, volley…) restent dehors.
NICHE = ("boxing", "kickboxing", "muay_thai", "mma", "mixed_martial_arts", "martial_arts", "judo", "jiu_jitsu", "jiu-jitsu",
         "brazilian_jiu_jitsu", "karate", "taekwondo", "aikido", "capoeira", "krav_maga", "wrestling", "self_defence", "kendo",
         "yoga", "pilates", "dance", "dancing", "pole_dance", "calisthenics")
FITNESS = ("fitness", "crossfit", "weightlifting", "bodybuilding")
PAS_UNE_NICHE = re.compile(r"^(le |la )?dancing\b(?! school| studio| center| centre| academ)|sporthal|sport ?centrum|sports? ?hall|"
                           r"centre sportif|complexe (sportif|omnisport)|hall (des|de|omni)|omnisport|gymnase|discotheque|"
                           r"night ?club|ecole (communale|primaire|maternelle)|salle (des fetes|polyvalente|communale)|maison de quartier")


ECOLE_DE_DANSE = re.compile(r"school|ecole|academ|studio|dansschool|balletschool|conservatoire|danscentrum|ballet|cours de")


def _niche_refusee(t, nom):
    """Vrai si ce n'est ni une salle de sport classique ni une vraie salle de niche."""
    sports = {x.strip() for x in str(t.get("sport") or "").split(";") if x.strip()}
    if not (t.get("leisure") or t.get("amenity") or t.get("club")):
        return False                                # type inconnu : la requête ne renvoie que des salles
    if t.get("leisure") == "fitness_centre" or (t.get("leisure") == "sports_centre" and sports & set(FITNESS)):
        return False
    danse = t.get("leisure") == "dance" or t.get("amenity") == "dancing_school"
    if not (danse or t.get("leisure") == "sports_centre" or t.get("club") == "sport"):
        return True
    if (not sports and not danse) or sports - set(NICHE) - set(FITNESS):
        return True
    if danse and not (t.get("amenity") == "dancing_school" or t.get("dance:teaching") == "yes" or ECOLE_DE_DANSE.search(plat(nom))):
        return True
    return bool(PAS_UNE_NICHE.search(plat(nom)))


# France (13/12/2026) : aucune note pour juger, une NOUVELLE salle de niche n'est publiée que si son site la confirme
DISCIPLINES = re.compile(r"\b(boxe|boxing|kick ?box\w*|muay|mma|arts martiaux|martial arts|judo|ju ?jitsu|jiu ?jitsu|jjb|karate|"
                         r"taekwondo|aikido|capoeira|krav ?maga|lutte|self ?defen[cs]e|kendo|yoga|pilates|danses?|dance|ballet|"
                         r"pole ?dance|calisthenics|crossfit|fitness|musculation)\b")


# complexes publics et salles omnisports que PAS_UNE_NICHE ne voit pas (France)
PAS_UNE_NICHE_FR = re.compile(r"palais des sports|salles? (des |de )?sports?\b|multi ?sports?\b|halle (des|aux) sports|centre aquatique|"
                              r"piscine|conservatoire")
# écartées à la relecture du 13/12/2026 : amicales et centres culturels ou chorégraphiques, pas des salles où s'inscrire à un sport
ECARTEES = {
    # 14/12 : nom qui ne dit pas une salle de sport (bien-être, cabaret, spectacle)
    "osm-node-7906234581", "osm-node-12262653468", "osm-node-12993905842", "osm-node-3554423513",
    "osm-node-12282010023", "osm-node-5932722213", "osm-node-8108973052",
    "osm-node-13634009443",   # Conservatoire de Musique et de Danse du Tarn
    "osm-node-12947113495",   # VIADANSE Centre Chorégraphique National de Franche-Comté à Belfort
    "osm-way-183020358",   # AELT
    "osm-node-13720942777",   # Conservatoire de Musique et de Danse du Tarn
    "osm-node-5404297183",   # Maison de la Famille
    "osm-node-5118025425",   # Le Pacifique
    "osm-node-2717019131",   # Conservatoire A. Honegger: Annexe Danse
    "osm-node-13184707251",   # Gazelec Sports Côte d'Azur
    "osm-way-85669854",   # L'Oiseau-Lyre
    "osm-node-1736145945",   # La Fabrique de Talents
}


def est_niche(t):
    """Vrai pour tout ce qui n'est pas une salle de fitness déclarée (centre sportif, école de danse, club), d'après
    les étiquettes OpenStreetMap."""
    return t.get("leisure") != "fitness_centre" and bool(t.get("leisure") or t.get("amenity") or t.get("club"))


def site_confirme(site, lire):
    """Vrai si la page du site s'ouvre et parle d'une de ces disciplines. Au moindre doute : faux."""
    if not site:
        return False
    try:
        code, corps, _ = lire(site, 500_000, timeout=15)
        if code in ("000", "hôte refusé") and not site.startswith("https://www."):
            code, corps, _ = lire("https://www." + site[len("https://"):], 500_000, timeout=15)
    except Exception:
        return False
    if code != "200":
        return False
    page = sans_scripts(corps.decode("utf-8", "ignore")[:200_000])
    metas = " ".join(re.findall(r"<meta[^<>]{0,300}content=[\"']([^\"'<>]{0,500})", page, re.I))
    return bool(DISCIPLINES.search(plat(metas + " " + re.sub(r"<[^<>]{0,2000}>", " ", page))))


def confirmer_niches(fiches, a_confirmer):
    """Retire les salles de niche (identifiants « a_confirmer ») dont le site ne confirme pas la discipline."""
    sys.path.insert(0, str(HERE / "fr"))
    import robot_fr
    lot = [f for f in fiches if f["id"] in a_confirmer]
    exclues = {f["id"] for f in lot if f["id"] in ECARTEES or PAS_UNE_NICHE.search(plat(f["name"]))
               or PAS_UNE_NICHE_FR.search(plat(f["name"]))}
    lot = [f for f in lot if f["id"] not in exclues]
    with ThreadPoolExecutor(max_workers=16) as pool:
        ok = list(pool.map(lambda f: site_confirme(f["website"], robot_fr.telecharger_sur), lot))
    refusees = {f["id"] for f, bon in zip(lot, ok) if not bon}
    print(f"Salles de niche : {len(lot)} à confirmer, {len(lot) - len(refusees)} confirmées par leur site")
    return [f for f in fiches if f["id"] not in refusees | exclues]


def osm(pays, dossier=None):
    if dossier:
        d = json.loads((Path(dossier) / f"osm-{pays}.json").read_text(encoding="utf-8"))
        els = d["elements"]
        if d.get("remark") or len(els) < MINIMUM[pays]:          # « remark » : réponse coupée en route
            raise RuntimeError(f"réponse gardée trop courte ({pays})")
        return els
    q = (f'[out:json][timeout:240];area["ISO3166-1"="{pays}"][admin_level=2]->.a;(nwr["leisure"="fitness_centre"](area.a);'
         f'nwr["leisure"="sports_centre"]["sport"~"(^|;) ?({"|".join(FITNESS + NICHE)})(;|$)"](area.a);'
         f'nwr["club"="sport"]["sport"~"(^|;) ?({"|".join(NICHE)})(;|$)"]["name"](area.a);'
         'nwr["leisure"="dance"]["name"](area.a);nwr["amenity"="dancing_school"]["name"](area.a););out tags center;')
    for url in SERVEURS:
        try:
            d = _curl(url, "--data-urlencode", "data=" + q, delai=300)
            els = d["elements"]
        except Exception:
            continue
        if not d.get("remark") and len(els) >= MINIMUM[pays]:
            return els
    raise RuntimeError(f"OpenStreetMap indisponible ou réponse trop courte ({pays})")


def fiche(el, own_site):
    """Une salle au format de places.json, ou None."""
    t = el.get("tags") or {}
    nom = re.sub(r"\s+", " ", str(t.get("name") or t.get("brand") or "")).strip()
    lat = el.get("lat") or (el.get("center") or {}).get("lat")
    lon = el.get("lon") or (el.get("center") or {}).get("lon")
    if not (3 <= len(nom) <= 80) or lat is None or lon is None or PAS_UNE_SALLE.search(plat(nom)) or nom_suspect(nom):
        return None
    if _niche_refusee(t, nom):
        return None
    if t.get("access") in ("private", "no") or t.get("disused") == "yes" or t.get("abandoned") == "yes" \
            or any(k.startswith(("disused:", "abandoned:", "was:")) for k in t):
        return None
    site = str(t.get("website") or t.get("contact:website") or "").strip()
    if site.startswith("http://"):
        site = site[7:]
    if site and not site.startswith("https://"):
        site = "https://" + site                     # liens https seulement
    rue = " ".join(x for x in (t.get("addr:street"), t.get("addr:housenumber")) if x)
    ville = " ".join(x for x in (t.get("addr:postcode"), t.get("addr:city")) if x)
    return {"id": f"osm-{el['type']}-{el['id']}", "name": nom, "kind": "fitness", "kind_label": LIBELLE,
            "city": str(t.get("addr:city") or "").strip()[:60],
            "address": adresse_sure(", ".join(x for x in (rue, ville) if x) if rue else None),
            "lat": round(float(lat), 6), "lon": round(float(lon), 6),
            "website": lien_salle(nom, site, own_site),
            "hours": horaires_surs(t.get("opening_hours"))}


def sans_doublons(fiches):
    """Même nom à moins de 150 m (contour et point d'une même salle) : la fiche la plus complète est gardée."""
    gardees, par_nom = [], {}
    for f in sorted(fiches, key=lambda x: (-sum(1 for v in x.values() if v), x["id"])):
        memes = par_nom.setdefault(plat(f["name"]), [])
        if any(km((f["lat"], f["lon"]), (g["lat"], g["lon"])) < 0.15 for g in memes):
            continue
        memes.append(f)
        gardees.append(f)
    return sorted(gardees, key=lambda x: x["id"])


def communes_belges(fiches):
    """La commune de chaque salle belge : son adresse si c'est le nom d'une commune, sinon le centre le plus proche."""
    communes = json.loads((HERE / "communes.json").read_text(encoding="utf-8"))["communes"]
    noms = {plat(c["nom"]): c for c in communes}
    for f in fiches:
        c = noms.get(plat(f["city"]))
        if c and km((f["lat"], f["lon"]), (c["lat"], c["lon"])) > 15:
            c = None
        c = c or min(communes, key=lambda c: km((f["lat"], f["lon"]), (c["lat"], c["lon"])))
        # les 19 communes de la Région bruxelloise : « Bruxelles », comme les autres lieux (sinon absentes de sa page ville)
        f["city"] = "Bruxelles" if c.get("region") == "Bruxelles" else c["nom"]


def communes_francaises(fiches):
    """La commune de chaque salle : son adresse si c'est le nom d'une commune, sinon le centre de commune le plus proche
    (une seule requête à l'API de l'État, geo.api.gouv.fr, gratuite et sans clé). Jamais le texte libre d'OpenStreetMap :
    en cas d'échec, la salle prendra le nom de la ville où elle est publiée."""
    try:
        liste = _curl("https://geo.api.gouv.fr/communes?" + urlencode({"fields": "nom,centre", "format": "json"}), delai=240)
        communes = [(c["centre"]["coordinates"][1], c["centre"]["coordinates"][0], str(c["nom"])[:60])
                    for c in liste if isinstance(c.get("centre"), dict) and c.get("nom")]
        if len(communes) < 30000:
            raise ValueError("liste trop courte")
    except Exception as ex:
        print(f"Communes françaises indisponibles ({type(ex).__name__})", file=sys.stderr)
        for f in fiches:
            f["city"] = ""
        return
    cases = {}                                              # carreaux de 0,2 degré : pas 35 000 calculs par salle
    for c in communes:
        cases.setdefault((int(c[0] * 5), int(c[1] * 5)), []).append(c)
    noms = {plat(n): n for _, _, n in communes}
    for f in fiches:
        officiel = noms.get(plat(nom_commune(f["city"])))
        if officiel:
            f["city"] = officiel
            continue
        f["city"] = ""
        a, b = int(f["lat"] * 5), int(f["lon"] * 5)
        voisines = [c for i in (-1, 0, 1) for j in (-1, 0, 1) for c in cases.get((a + i, b + j), [])]
        if voisines:
            f["city"] = min(voisines, key=lambda c: km((f["lat"], f["lon"]), (c[0], c[1])))[2]


def recolter(dossier=None, seuls=("BE", "FR")):
    import build_events as be
    donnees = {p: charger(p) for p in ("BE", "FR") if p not in seuls}          # l'autre pays reste tel quel
    if donnees and FICHIER.exists():
        brut = json.loads(FICHIER.read_text(encoding="utf-8"))                  # illisible : on s'arrête ici
        if any(brut.get(p) and not donnees[p] for p in donnees):
            raise RuntimeError("l'autre pays serait effacé : rien n'est écrit")
    for pays in seuls:
        els = osm(pays, dossier)
        niches = {f"osm-{el.get('type')}-{el.get('id')}" for el in els if est_niche(el.get("tags") or {})}
        fiches = sans_doublons([f for f in (fiche(el, be.own_site) for el in els) if f])
        # l'app n'ouvre pas l'outre-mer : les salles hors de la métropole ne sont pas gardées
        fiches = [f for f in fiches if BOITE[pays][0] <= f["lat"] <= BOITE[pays][1] and BOITE[pays][2] <= f["lon"] <= BOITE[pays][3]]
        if not MINIMUM[pays] <= len(fiches) <= MAXIMUM[pays]:
            raise RuntimeError(f"{pays} : {len(fiches)} salles, hors des bornes : rien n'est écrit")
        anciens = {f["id"]: f.get("website") for f in charger(pays)}
        avant = set(anciens)
        if avant and os.environ.get("SALLES_FORCER") != "1":
            ids = {f["id"] for f in fiches}
            if len(ids - avant) > 0.2 * len(avant) or len(avant - ids) > 0.3 * len(avant):
                raise RuntimeError(f"{pays} : {len(ids - avant)} salles nouvelles et {len(avant - ids)} disparues d'un coup : "
                                   "à regarder avant (SALLES_FORCER=1 pour accepter), rien n'est écrit")
        garder_domaine(fiches, anciens)
        verifier_sites([f for f in fiches if f["id"] not in avant], be.own_site, strict=True)   # nouveau : le site doit s'ouvrir
        verifier_sites([f for f in fiches if f["id"] in avant], be.own_site)
        if pays == "FR":                                        # les salles déjà publiées restent
            fiches = confirmer_niches(fiches, niches - avant)
            if len(fiches) < MINIMUM[pays]:
                raise RuntimeError(f"{pays} : {len(fiches)} salles après confirmation : rien n'est écrit")
        (communes_belges if pays == "BE" else communes_francaises)(fiches)
        for f in fiches:
            f["city"] = nom_commune(f["city"])
        donnees[pays] = fiches
        print(f"{pays} : {len(fiches)} salles, {sum(1 for f in fiches if f['website'])} avec leur site, "
              f"{sum(1 for f in fiches if f['hours'])} avec leurs horaires")
    def lignes(fiches):
        return ",\n".join(json.dumps({k: v for k, v in f.items() if v}, ensure_ascii=False, separators=(",", ":")) for f in fiches)
    provisoire = FICHIER.with_name(FICHIER.name + ".tmp")
    provisoire.write_text(
        '{"generated":' + json.dumps(datetime.now().isoformat(timespec="seconds"))
        + ',"source":"© les contributeurs d\'OpenStreetMap (licence ODbL)","BE":[\n' + lignes(donnees["BE"])
        + '\n],"FR":[\n' + lignes(donnees["FR"]) + "\n]}\n", encoding="utf-8")
    provisoire.replace(FICHIER)


def charger(pays):
    """Les salles d'un pays, [] si le fichier manque ou est illisible (les autres lieux sont publiés quand même)."""
    try:
        liste = json.loads(FICHIER.read_text(encoding="utf-8"))[pays]
        return [f for f in liste if isinstance(f, dict) and isinstance(f.get("id"), str) and isinstance(f.get("name"), str)
                and not NOM_REFUSE.search(f["name"]) and f.get("kind") == "fitness" and isinstance(f.get("lat"), (int, float)) and isinstance(f.get("lon"), (int, float))
                and BOITE[pays][0] <= f["lat"] <= BOITE[pays][1] and BOITE[pays][2] <= f["lon"] <= BOITE[pays][3]
                ][:MAXIMUM[pays]]
    except Exception as ex:
        print(f"Salles de sport illisibles ({type(ex).__name__}), ignorées", file=sys.stderr)
        return []


def deja_publiees(fichier):
    """Les salles déjà présentes dans un places.json (repli quand salles_sport.json est absent ou abîmé)."""
    try:
        return [dict(p, image=None) if cartes_vivyo.est_carte(p.get("image")) else p    # une carte n'est pas une photo
                for p in json.loads(Path(fichier).read_text(encoding="utf-8"))["places"] if p.get("kind") == "fitness"]
    except Exception:
        return []


def a_ajouter(salles, lieux, own_site):
    """Les salles à ajouter à une liste de lieux : ni déjà là (identifiant, ou même nom à moins de 150 m), ni avec un site
    qui n'est pas le leur. Jamais de photo, jamais « partenaire »."""
    ids = {p.get("id") for p in lieux}
    noms = {}
    for p in lieux:
        if isinstance(p.get("lat"), (int, float)) and isinstance(p.get("lon"), (int, float)):
            noms.setdefault(plat(p.get("name")), []).append((p["lat"], p["lon"]))
    sites = {}
    for p in lieux:
        if p.get("website") and isinstance(p.get("lat"), (int, float)) and isinstance(p.get("lon"), (int, float)):
            sites.setdefault(domaine(p["website"]), []).append((p["lat"], p["lon"]))
    out = []
    for s in salles:
        if s["id"] in ids or any(km((s["lat"], s["lon"]), q) < 0.15 for q in noms.get(plat(s["name"]), [])):
            continue
        if s.get("website") and not any(rx.search(plat(s["name"])) for rx, _ in CHAINES) \
                and any(km((s["lat"], s["lon"]), q) < 0.15 for q in sites.get(domaine(s["website"]), [])):
            continue
        ids.add(s["id"])
        out.append({**s, "kind_label": LIBELLE, "image": None, "image_credit": None, "partner": False,
                    "website": lien_salle(s["name"], s.get("website"), own_site)})
    return out


def pour_ville(ville, lieux, salles, own_site):
    """Les salles françaises à ajouter aux lieux d'une ville, les plus proches du centre d'abord."""
    centre = (ville["lat"], ville["lon"])
    proches = sorted((s for s in salles if abs(s["lat"] - centre[0]) < 0.2 and km(centre, (s["lat"], s["lon"])) <= RAYON_FR_KM),
                     key=lambda s: km(centre, (s["lat"], s["lon"])))
    # la commune du lieu voisin (déjà vérifiée par son contour officiel) l'emporte sur celle devinée à la récolte
    cases = {}
    for p in lieux:
        if p.get("city") and isinstance(p.get("lat"), (int, float)) and isinstance(p.get("lon"), (int, float)):
            cases.setdefault((int(p["lat"] * 200), int(p["lon"] * 200)), []).append((p["lat"], p["lon"], p["city"]))

    def commune(s):
        a, b = int(s["lat"] * 200), int(s["lon"] * 200)
        pres = [(km((s["lat"], s["lon"]), q), q[2]) for i in (-1, 0, 1) for j in (-1, 0, 1) for q in cases.get((a + i, b + j), [])]
        d, nom = min(pres, default=(9, None))
        return nom if d <= 0.3 else s.get("city") or ville["nom"]

    return [{**s, "city": commune(s)} for s in a_ajouter(proches, lieux, own_site)]


def ajouter_aux_villes():
    """Ajoute (ou remplace) les salles dans fr/villes/<ville>/places.json, sans toucher aux autres lieux."""
    import build_events as be
    fr = HERE / "fr"
    salles = charger("FR")
    if len(salles) < MINIMUM["FR"]:
        raise RuntimeError("salles_sport.json incomplet : fichiers des villes inchangés")
    total = ecrits = 0
    for v in json.loads((fr / "villes.json").read_text(encoding="utf-8"))["villes"]:
        f = fr / "villes" / v["slug"] / "places.json"
        if not re.fullmatch(r"[a-z0-9-]{2,40}", v["slug"]) or fr not in f.resolve().parents or not f.exists():
            continue
        avant = f.read_text(encoding="utf-8")
        lieux = [p for p in json.loads(avant)["places"] if p.get("kind") != "fitness"]
        neuves = [q for q in (be._safe_place(s) for s in pour_ville(v, lieux, salles, be.own_site)) if q]
        texte = be.places_texte(lieux + neuves)
        while neuves and len(texte.encode("utf-8")) > TAILLE_MAX_VILLE:      # les plus éloignées partent d'abord
            neuves = neuves[:int(len(neuves) * 0.9)]
            texte = be.places_texte(lieux + neuves)
        total += len(neuves)
        sans_date = lambda t: re.sub(r'^\{"generated":"[^"]*"', "", t, count=1)
        if sans_date(avant) != sans_date(texte):
            f.write_text(texte, encoding="utf-8")
            ecrits += 1
    print(f"France : {total} fiches de salles dans {ecrits} fichiers de villes modifiés")


if __name__ == "__main__":
    if sys.argv[1:] == ["villes"]:
        ajouter_aux_villes()
    elif not sys.argv[1:]:
        recolter()
    elif len(sys.argv) in (3, 4) and sys.argv[1] == "depuis":                  # « depuis DOSSIER BE » : la Belgique seule
        recolter(sys.argv[2], tuple(sys.argv[3:]) or ("BE", "FR"))
    else:
        sys.exit("Usage : python3 salles_sport.py [villes | depuis DOSSIER [BE|FR]]")
