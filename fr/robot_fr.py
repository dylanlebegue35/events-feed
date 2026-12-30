#!/usr/bin/env python3
"""Robot France de Vivyo (1/12/2026) : les événements des villes françaises de fr/villes.json.

Écrit SEULEMENT dans le dossier fr/ : jamais events.json, places.json ni aucun fichier de la Belgique.
Il tourne dans son propre passage GitHub (.github/workflows/update-fr.yml), à part du passage belge.

Sources (toutes gratuites, sans compte) :
  1. OpenAgenda (jeu de données public d'Opendatasoft, Licence Ouverte) : agendas des villes, salles, médiathèques…
  2. Que faire à Paris (open data de la Ville de Paris, ODbL) : l'agenda officiel de Paris
  3. Ticketmaster (même clé gratuite que la Belgique, secret TICKETMASTER_KEY ; sans clé, cette source est sautée)

Pour chaque ville : fr/villes/<ville>/events.json, au même format que events.json (l'app le lit déjà),
plus fr/index.json (les villes et leurs fichiers) et fr/rapport.json (ce qu'a fait le passage).
Photos (règle n° 1 de Dylan) : la propre affiche de l'événement, vérifiée comme l'app la verra (vraie image, 500 px au
moins) ; sinon la vraie photo de son lieu (même nom, moins de 300 m, dans les lieux relus de la ville) ; sinon la carte Vivyo.

Usage : python3 fr/robot_fr.py            (toutes les villes)
        python3 fr/robot_fr.py lille paris (seulement ces villes ; les autres gardent leur fichier)
"""
import csv
import hashlib, html, json, os, re, subprocess, sys, tempfile, time, unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import quote, urlencode, urlsplit
from zoneinfo import ZoneInfo

FR = Path(__file__).resolve().parent            # …/events-feed/fr
RACINE = FR.parent
sys.path.insert(0, str(RACINE))
import build_events as be                         # noqa: E402  (fonctions sans effet de bord : images, doublons, Ticketmaster)

VILLES_FILE = FR / "villes.json"
DEPARTEMENTS_FILE = FR / "departements.json"      # étape 4 : le reste de la France, département par département
INDEX_FILE = FR / "index.json"
RAPPORT_FILE = FR / "rapport.json"
CACHE_IMAGES = FR / "cache" / "images.json"
REFUS_FILE = FR / "images_refusees.json"
RAW_FR = "https://raw.githubusercontent.com/dylanlebegue35/events-feed/main/fr/"
PARIS_TZ = ZoneInfo("Europe/Paris")
UA = "VivyoBot/1.0 (+https://vivyo.app)"

DEBUT = time.time()
FIN_SOURCES = 12 * 60          # plus de nouvelle lecture des sources après 12 min
FIN_IMAGES = 22 * 60           # plus de vérification d'image après 22 min
HORIZON_JOURS = 60             # les événements des 60 prochains jours (comme le relevé Facebook belge)
MAX_PAR_VILLE = 4000           # garde-fou : une source piégée ne gonfle pas le fichier de l'app
MAX_PAR_AGENDA = 600            # un même agenda OpenAgenda, au plus, dans un fichier
MAX_OCTETS_VILLE = 6_000_000   # l'app ne lit pas plus de 8 Mo (BundledEvents.swift) : marge
IMAGES_PAR_PASSAGE = 8000      # vérifications d'images au plus par passage (le premier en fait ~5 000, les suivants quelques centaines)
CATEGORIES = set(be.CATEGORIES)
RAPPORT = {"sources": [], "villes": {}, "departements": {}, "images": {}}


def ecoule(limite):
    return time.time() - DEBUT > limite


def note(source, **kw):
    if "erreur" in kw:            # le rapport est public : pas d'adresse signée ni de texte arbitraire d'une source
        erreur = str(kw["erreur"])
        for cle in ((os.environ.get(v) or "").strip() for v in ("TICKETMASTER_KEY", "ANTHROPIC_API_KEY")):
            if cle:               # ceinture en plus : les clés du passage ne sont jamais recopiées
                erreur = erreur.replace(cle, "***").replace(quote(cle), "***")
        kw["erreur"] = re.sub(r"[^\w\s:().,'/=+-]", " ", URL_SIGNEE.sub(" [adresse retirée] ", erreur))[:200]
    RAPPORT["sources"].append(dict(source=source, **kw))
    print(f"[{(time.time() - DEBUT) / 60:.1f} min] {source} : " + ", ".join(f"{k}={v}" for k, v in kw.items()), flush=True)


def plat(s):
    """Texte comparable : sans accents, minuscules."""
    t = unicodedata.normalize("NFKD", str(s or ""))
    return "".join(c for c in t if unicodedata.category(c) not in ("Mn", "Cf", "Cc")).casefold()


def texte(s, n=600):
    """Texte propre (sans HTML, sans caractères invisibles), coupé à n caractères au mot près."""
    s = html.unescape(re.sub(r"<[^<>]+>", " ", str(s or "")))
    s = "".join(" " if unicodedata.category(c) in ("Cc", "Zl", "Zp") else "" if unicodedata.category(c) == "Cf" else c for c in s)
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) > n:
        s = s[:n].rsplit(" ", 1)[0].rstrip(" ,;:") + "…"
    return s


def lire_json(path, defaut):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return defaut


def ecrire_json(path, data, indent=1, trie=False):
    path = Path(path)
    if FR not in path.resolve().parents:
        raise ValueError(f"le robot France n'écrit que dans fr/ ({path})")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=indent, sort_keys=trie), encoding="utf-8")
    tmp.replace(path)


def curl_json(url, timeout=120, tries=2, headers=(), max_octets=150000000):
    """Réponse JSON d'une adresse https (curl, comme le robot belge : rien à installer)."""
    last = None
    for k in range(tries):
        cmd = ["curl", "-sg", "--compressed", "--proto", "=https", "--proto-redir", "=https", "--max-time", str(timeout),
               "--max-filesize", str(int(max_octets)), "-A", UA]
        for h in headers:
            cmd += ["-H", h]
        r = subprocess.run(cmd + ["--", url], capture_output=True)
        try:
            return json.loads(r.stdout)
        except Exception as ex:
            last = f"réponse illisible ({len(r.stdout)} octets, curl {r.returncode})"   # jamais le contenu (publié)
            time.sleep(5 * (k + 1))
    raise RuntimeError(last)


def km(a_lat, a_lon, b_lat, b_lon):
    return be._km([a_lat, a_lon], [b_lat, b_lon])


# ============================================================ villes
def villes():
    out = []
    for v in lire_json(VILLES_FILE, {}).get("villes", []):
        if re.fullmatch(r"[a-z0-9-]{2,40}", str(v.get("slug", ""))) and isinstance(v.get("lat"), (int, float)) \
                and isinstance(v.get("lon"), (int, float)) and v.get("nom"):
            out.append(v)
    return out


def ville_la_plus_proche(lat, lon, vs):
    """La ville dont le centre est le plus proche, si l'événement est dans son rayon ; sinon None."""
    best = min(vs, key=lambda v: km(lat, lon, v["lat"], v["lon"]), default=None)
    if best and km(lat, lon, best["lat"], best["lon"]) <= best.get("rayon_evenements_km", 15):
        return best
    return None


# toute la France métropolitaine (Corse comprise) : pour lire les sources nationales en une fois
FRANCE = {"slug": "france", "nom": "", "lat": 46.6, "lon": 2.5, "rayon_evenements_km": 1100}
CODE_DEP = re.compile(r"0[1-9]|[1-8]\d|9[0-5]|2[AB]")


def departements():
    """Les départements de métropole (fr/departements.json) : le « reste » de la France, hors des villes ouvertes."""
    return [d for d in lire_json(DEPARTEMENTS_FILE, {}).get("departements", [])
            if isinstance(d, dict) and CODE_DEP.fullmatch(str(d.get("code", ""))) and d.get("nom")]


def code_departement(insee=None, cp=None):
    """« 59 », « 2A »… depuis le code INSEE de la commune, sinon le code postal (Corse : 20000-20199 = 2A, sinon 2B)."""
    s_ = str(insee or "").strip().upper()
    if re.fullmatch(r"(2[AB]|\d{2})\d{3}", s_):
        c = s_[:2]
    else:
        s_ = str(cp or "").strip()
        if not re.fullmatch(r"\d{5}", s_):
            return None
        c = s_[:2] if s_[:2] != "20" else ("2A" if int(s_) < 20200 else "2B")
    return c if CODE_DEP.fullmatch(c) else None


def villes_dans_le_rayon(lat, lon, vs):
    """Toutes les villes dont le rayon couvre ce point : comme OpenAgenda (cherché ville par ville), un concert entre Paris et
    Noisy-le-Grand va dans les deux fichiers (1/12, étape 2 : avant, seulement dans la ville la plus proche)."""
    return [v for v in vs if km(lat, lon, v["lat"], v["lon"]) <= v.get("rayon_evenements_km", 15)]


# Petites villes (7/12, « les trous ») : l'app montre 25 km par défaut, les fichiers des villes s'arrêtaient à 15 km. Une
# ville qui a moins de PLANCHER_VILLE événements chez elle est complétée avec les plus proches, jusqu'à 25 km ; les autres
# ne changent pas.
RAYON_COMPLEMENT_KM = 25
PLANCHER_VILLE = 100
# n'importe qui peut ouvrir un agenda OpenAgenda et placer ses « événements » juste après 15 km : un même agenda n'apporte
# que PAR_AGENDA_COMPLEMENT événements à une petite ville (deuxième avis du 7/12)
PAR_AGENDA_COMPLEMENT = 20


def completer(v, liste, reserve):
    """Les événements à ajouter à une petite ville : les plus proches entre son rayon et 25 km, jusqu'à PLANCHER_VILLE."""
    cle = lambda e: (re.sub(r"\W+", "", plat(e["title"])), str(e["start"])[:10])
    vus = {cle(e) for e in liste}
    if len(vus) >= PLANCHER_VILLE:
        return []
    rayon = v.get("rayon_evenements_km", 15)
    autour = []
    for e in reserve:
        try:
            lat, lon = float(e["lat"]), float(e["lon"])
        except Exception:
            continue
        if abs(lat - v["lat"]) > 0.25:
            continue
        d = km(v["lat"], v["lon"], lat, lon)
        if rayon < d <= RAYON_COMPLEMENT_KM:
            autour.append((d, str(e["start"]), str(e["id"]), e))
    ajouts, par_agenda = [], {}
    for *_, e in sorted(autour, key=lambda x: x[:3]):
        if len(vus) >= PLANCHER_VILLE:
            break
        src = str(e.get("source", ""))
        if src.startswith("OpenAgenda") and par_agenda.get(src, 0) >= PAR_AGENDA_COMPLEMENT:
            continue
        if cle(e) not in vus:
            vus.add(cle(e))
            par_agenda[src] = par_agenda.get(src, 0) + 1
            ajouts.append({**e, "_images": list(e.get("_images") or [])})
    return ajouts


def ranger(e, vs, par_ville):
    """Range une copie de l'événement dans chaque ville proche ; nombre de villes."""
    vv = villes_dans_le_rayon(e["lat"], e["lon"], vs)
    for v in vv:
        par_ville[v["slug"]].append({**e, "_images": list(e.get("_images") or [])})
    return len(vv)


# ============================================================ ce qui n'est pas une sortie
# Emploi, démarches, santé, cultes, réunions, en ligne… : visible dans OpenAgenda (France Travail publie 54 « événements »
# autour de Lille le 1/12), mais personne n'ouvre Vivyo pour ça.
PAS_UNE_SORTIE = re.compile(
    r"france travail|p[ôo]le emploi|recrutement|recrute\b|job ?dating|jobdating|forum (de l')?emploi|salon (de l')?emploi|"
    r"\bcv\b|candidature|entretien d'embauche|aides? [àa] l'emploi|demandeurs? d'emploi|cr[ée]ation d'entreprise|"
    r"cr[ée]er (son|votre) entreprise|reconversion|alternance|apprentissage\b|insertion professionnelle|webinaire|webinar|"
    r"don du sang|collecte de sang|vaccination|d[ée]pistage|permanence|consultation juridique|conseil municipal|"
    r"conseil communautaire|r[ée]union (publique|d'information)|enqu[êe]te publique|concertation|"
    r"\bmesse\b|c[ée]l[ée]bration eucharistique|eucharistie|v[êe]pres|catéchisme|catechisme|culte\b|adoration|"
    r"groupe de parole|aidants?\b|alcooliques anonymes|atelier m[ée]moire|cours de fran[çc]ais langue|\bfle\b|"
    r"inscriptions? (aux|pour les|scolaires)|portes ouvertes (du|de l'|d'un) (lyc[ée]e|coll[eè]ge|[ée]cole|cfa|universit)|"
    r"fermeture (exceptionnelle|annuelle)|ferm[ée] au public|annul[ée]e?s?\b|report[ée]e?\b|complet\b|"
    r"cercle de parole|d[ée]marches administratives|d[ée]claration de (travaux|revenus|imp[ôo]ts)|propri[ée]taires? bailleurs?|"
    r"imp[ôo]ts?\b|surendettement|mutuelle|retraite\b|professeurs en entreprise|rencontres? entreprises|networking|"
    r"petit[- ]d[ée]jeuner (des|d'|de l')entrepr|chefs? d'entreprise|cours d'(anglais|espagnol|allemand|italien|arabe|"
    r"chinois|n[ée]erlandais|portugais|russe|japonais|langue)|cours de langue|initiation [àa] la langue|"
    # relecture des planches du 1/12 : ce qui n'est pas une sortie pour le public de Vivyo
    r"s[ée]niors?\b|a[îi]n[ée]s\b|aide num[ée]rique|colis de no[ëe]l|distribution (du|de|des) colis|\bsoldes\b|photovolta|"
    r"projet solaire|adaptation du logement|balade thermique|r[ée]novation [ée]nerg|opportunit[ée]s de financement|"
    r"financement (europ|de projet)|m[ée]tiers de l'industrie|(explorez les|d[ée]couverte des|forum des|mondial des) m[ée]tiers|"
    r"paris sports? (proximit[ée]|familles?|dimanches?)|paris sportives|consultation des livres|ateliers? [ée]ducatifs?|"
    r"paris emploi|points? emploi|bien vieillir|avenir professionnel|r[ée]fl[ée]chir [àa] mon avenir|arr[êe]t de travail|"
    r"secteur de l'industrie|s'orienter|orientation professionnelle|e-commerce|boutique en ligne|\bpme\b|\btpe\b|vos donn[ée]es|"
    r"accompagnement scolaire|aide aux devoirs|soutien scolaire|[ée]crivain public|cycle (de )?\d+ cours|"
    r"effectivit[ée] des droits|pr[ée]sentation des m[ée]tiers|m[ée]tiers et (des )?emplois|que choisir|siemens|adopt ai|"
    r"entrepreneurs?\b|\bmdph\b|stablecoin|cryptomonnaie|cellule d'entraide|ateliers? (de )?conversation|"
    r"s'informer sur|salon de l'orientation|secours populaire|d[ée]posez (des|vos) |parentalit[ée]|[êe]tre parent|parents expatri|devenez b[ée]n[ée]vole|b[ée]n[ée]volat|d[ée]stockage|ventes? priv[ée]es?|estimation gratuite|d[ée]velopper (son|votre) entreprise|futurs? (p[èe]res|parents|mamans)|"
    r"gestion et administration|gagnez des places|jeu[- ]concours|salons? de l'[ée]tudiant|concours et pr[ée]pas|parcoursup|post-bac|"
    r"remportez des (places|billets)|juridique|pour l'emploi|projet d'entreprise|couveuse|stage (de )?math[ée]matiques|"
    r"coll[ée]giens|finance pour|aide informatique|sos cyber|faire une recherche sur|^formation\s*:|fran[çc]ais langue [ée]trang|dsden|cycle de \d+ stages|"
    r"^agenda (de|des|du) |^programme |^guide des |concept-store|soutien num[ée]rique|cours d'informatique|services en ligne|"
    r"acc[èe]s au droit|^[àa] d[ée]terminer$|formation civique|service civique|salon professionnel|licence professionnelle|"
    r"intervention qualit|l'industrie\b|french tech|tr[ée]sorerie|vers l'emploi|retour [àa] l'emploi|probl[èe]mes d'ordinateur|coup de pouce num[ée]rique|formation aux associations|conseils? d'achat|caf[ée] des parents|\bcaue\b|"
    r"semaine th[ée]matique des m[ée]tiers|m[ée]tiers de la tech|[ée]picerie solidaire|point information|forum de l'accueil|"
    r"modes? de garde|son logement|s[ée]ances? hebdomadaires?|police municipale|pr[ée]vention des chutes|"
    r"s'installer en agriculture|atelier d'informatique|locataires|paniers de l[ée]gumes|recherche d'emploi|rencontres de quartier|"
    r"charte des bonnes pratiques|habitat participatif|foire aux questions|pr[ée]vention routi[èe]re|parents en action|appel [àa] projets|vinitech|d[ée]chets verts|broyage|atelier informatique|agricaf[ée]s|formation pro|forindustrie|financer mon projet|devenir entrepreneur|studyrama|terminales|arnaques|recherche exposants|portes ouvertes solidaire|don de plasma|distribution de (composteurs|broyat)|accompagnement [àa] l'emploi|rencontre ton m[ée]tier|r[ée]duisez vos factures|eco-gestes|salons et forums|logiciel libre|r[ée]paration v[ée]lo",
    re.I)
AGENDAS_EXCLUS = re.compile(r"france travail|p[ôo]le emploi|mission locale|cap emploi|apec\b|pr[ée]fecture|"
                            r"dioc[eè]se|paroisse|"
                            # RandoDate (retiré le 7/12, choix de Dylan) : rencontres pour célibataires recopiées dans
                            # presque toutes les villes (2 520 lignes sur 30 030), sans description
                            r"randodate", re.I)


# Relecture des 90 villes de l'étape 2 (1/12) : orientation, métiers, industrie, numérique d'aide, séminaires, marchés
# de tous les jours, réunions… Les marchés de Noël, de créateurs, nocturnes ou gourmands restent des sorties.
PAS_UNE_SORTIE_2 = re.compile(
    r"nuit de l'orientation|pour l'orientation|d[ée]couverte des m[ée]tiers|m[ée]tiers de l'industrie|semaine de l'industrie|"
    r"industry tour|journ[ée]e industrie|visite (d'|de l')?entreprise|visite de l'usine|acad[ée]mie industrielle|"
    r"espace m[ée]tiers|hub des m[ée]tiers|table m[ée]tiers?|forum (mobilit|entreprises)|salon des formations|"
    r"salon (du lyc[ée]en|de l'[ée]tudiant)|portes ouvertes (de l'|du |des )?(efea|[ée]cole|lyc[ée]e|coll[èe]ge|cfa|ifsi|campus|universit|p[ôo]le formation)|"
    r"remise des dipl[ôo]mes|visite [ée]cole|nos fili[èe]res|\buimm\b|p[ôo]le formation|permanence emploi|d[ée]couvrez vos potentiels|"
    r"ateliers? business|rencontre avec un professionnel|caf[ée] des partenaires|afterwork inter|entreprendre en duo|"
    r"en entreprise\b|organisez un [ée]v[ée]nement|coworking|innovation talks|fabrique d'innovation|keynote|"
    r"s[ée]minaire|colloque national|journ[ée]e d'[ée]tude|journ[ée]e annuelle|journ[ée]es m[ée]dicales|workshop multidisciplinaire|"
    r"plateformes? de recherche|donn[ée]es de recherche|spatialisation|[ée]valuer les valeurs|assises de|"
    r"rencontres? techniques?|journ[ée]es diversification|\bsival\b|r[ée]seau compost|station d'[ée]puration|place des comp[ée]tences|"
    r"assembl[ée]e g[ée]n[ée]rale|rencontre (mensuelle|annuelle) des|r[ée]union de quartiers?|\[?coordination\b|parlement (normand|europ)|"
    r"semaine d'information|stand d'infos?|marquage (de |des )?v[ée]los?|welcome desk|"
    r"aide informatique|initiation au num[ée]rique|rdv num[ée]rique|autour du num[ée]rique|visa num[ée]rique|"
    r"ateliers? num[ée]riques? (adultes|d'initiation)|premiers pas en informatique|d[ée]buter avec un ordinateur|"
    r"sos (paperasse|smartphone)|d[ée]clics ?:|rendez-vous num[ée]riques|accompagnement aux r[ée]visions|wikip[ée]dia|"
    r"cybers[ée]curit[ée]|cybersecurity|attaque cyber|\btoeic\b|\bvae\b|validation des acquis|"
    r"appel [àa] (collecte|b[ée]n[ée]voles)|collecte (num[ée]rique|de v[êe]tements)|don de sang|premiers secours|"
    r"pr[ée]vention jeunes|lieu d'accueil enfants?-parents?|accueil de loisirs|centre de loisirs|tri-troc|"
    r"guid'asso|pour les associations|meubl[ée]s de tourisme|offre march[ée]|expertises? avec un commissaire|"
    r"r[ée]novation de patrimoine|ap[ée]ro-r[ée]no|balades? thermiques?|mode de chauffage|mieux vivre avec|soin de mes pieds|"
    r"c[ée]r[ée]monie patriotique|comm[ée]moration|\bG ?I$|"
    r"^march[ée]s?$|^march[ée] bio$|^march[ée] (-|place\b)(?!.*(no[ëe]l|cr[ée]ateur|artisan|nocturne|gourmand))|"
    r"march[ée]s hebdomadaires|^\d+ - march[ée]s|march[ée] dominical|march[ée] de fruits et l[ée]gumes|"
    r"^(?!.*(no[ëe]l|hiver|cr[ée]at|artisan|nocturne|gourmand|gourmet|f[êe]te|truffe|gras\b|terroir|pays\b|art))march[ée] ((traditionnel|de plein vent|des halles|bio)\b|(d'|de |du )[\w'-]+( [\w'-]+)?$)|"
    r"^(?!.*(no[ëe]l|cr[ée]ateur|artisan|nocturne|gourmand)).*march[ée].*\b(lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche)s? et (le )?(lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche)|"
    r"^(?!.*(no[ëe]l|cr[ée]ateur|artisan|nocturne|gourmand)).*march[ée].*tous les (lundis|mardis|mercredis|jeudis|vendredis|samedis|dimanches)",
    re.I)


# Relecture des départements (étape 4, 1/12) : 5 455 affiches de toute la France, ~1 000 refusées. Ateliers numériques et
# d'aide, orientation, réparation, portes ouvertes d'écoles et d'entreprises, réunions, cérémonies, marchés ordinaires…
PAS_UNE_SORTIE_3 = re.compile(
    r"intervention entreprise|prise en main d|rencontres? flash producteurs|rencontre scolaire|v[œo]e?ux (du maire|aux)|"
    r"c[ée]r[ée]monie (des v[œo]e?ux|et repas|patriotique|d'hommage)|hommage aux morts|journ[ée]e (nationale )?d'hommage|"
    r"quinzaine commerciale|caf[ée] (transmission|num[ée]rique|infos|partenaires|parents|des parents|m[ée]moire|r[ée]paration|papote|repair)|"
    r"transmission reprise|r[ée]ussir sa transmission|rendez-vous de la transmission|pathologies (de la|des) maisons?|allaitement|"
    r"jeu des commer[çc]ants|exploration des formations|choix professionnels|vente de viande|petit d[ée]jeuner num[ée]rique|"
    r"coiffeuse itin[ée]rante|outils num[ée]riques|\bmon argent\b|vente directe|[êe]tre visible sur|cercle d'(hommes|femmes)|"
    r"gestes qui sauvent|d[ée]fenses immunitaires|activit[ée]s physiques mod[ée]r[ée]es|aidance|\baidants?\b|assistants? de vie|"
    r"parcours d'[ée]changes et de soutien|r[ée]union de sensibilisation|immersion industrielle|le plus gros pollueur|"
    r"d[ée]ch[èe]terie|site de compostage|connaissance du territoire|trouve ton entreprise|mobilit[ée]s actives|"
    r"distribution de \d+ arbres|id[ée]es,? des m[ée]tiers|comp[ée]tences (&|et) m[ée]tiers|m[ée]tiers de l'agricul|"
    r"rdv du num[ée]rique|atelier formation (&|et) d[ée]veloppement|^mairie d|agence postale|actes mobiles|france services|"
    r"conciliat(eur|ion) de justice|\badil\b|^biblioth[èe]que municipale$|ateliers? informatiques?|ateliers? num[ée]riques?|"
    r"l'alimentation des tout.petits|d[ée]couvrir linux|temps de rencontre parents|l'appli qui|lieu d'accueil enfants|"
    r"comment choisir|planning des (sessions|cours)|sophrologie|s'informer avant de se former|horaires d'ouverture|"
    r"commerces ambulants|mem'hop|agenda des [ée]v[èe]nements|repair'? ?caf[ée]|r.?a.?pair caf[ée]|mission locale|"
    r"ateliers d'orientation|agriculture lotoise|semaine th[ée]matique|d[ée]couverte du m[ée]tier|assistant(e)? dentaire|"
    r"pension box|march[ée] (biologique|paysan|aux veaux|bi-hebdomadaire|bi-mensuel|du frais|aux produits de bouche|sous les [ée]toiles)|"
    r"venez d[ée]couvrir la soci[ée]t[ée]|^emma[üu]s$|initiation gratuite et sans engagement|forum [ée]cophyto|"
    r"projet d'installation|soir[ée]e d'information et d'[ée]change|une nouvelle science|yoga pr[ée]natal|portage de documents|"
    r"faire appel au m[ée]c[ée]nat|collecte d'archives|ma[îi]triser l'ia|\blaep\b|la maison des 1000 premiers jours|"
    r"g[ée]n[ée]rer une photographie|pr[ée]sentation des formations|caf'?[ée]changes?|foire mensuelle|formez[- ]vous au m[ée]tier|"
    r"pratique num[ée]rique|seconde vie [àa] vos (anciens )?ordinateurs|boutique solidaire|friperie solidaire|ouverture de la boutique|"
    r"r[ée]paration (du |de )?v[ée]lo|auto-r[ée]paration|ateliers? de co-r[ée]paration|cr[ée]er mon espace sant[ée]|"
    r"engager sa compagnie|am[ée]nagement et plaidoyer|ouvre(nt)? (ses|leurs) portes|vente de jus|vente [àa] la ferme|"
    r"locations? de v[ée]los|cap sur le num[ée]rique|atelier groupe de parents|exister sans s'excuser|rencontres professionnelles|"
    r"femmes (&|et) industrie|comit[ée] animation|repas des a[îi]n[ée]s|visitez .* site de|stage de 3[èe]me|bootcamp financement|"
    r"\bjpo\b|journ[ée]es? portes ouvertes|soir[ée]e portes ouvertes|portes ouvertes (au |du )?lyc[ée]e|^marche active$|"
    r"lancement de la semaine|animations \+ de 60 ans|moment d'[ée]changes|guide au caf[ée]|rencontre-r[ée]gionale-recherche|"
    r"agroforesterie, un levier|club nature ado|rendez-vous de la simplicit[ée]|salon de la cr[ée]ation d'entreprise|"
    r"troph[ée]es de l'[ée]conomie|sensibilisation contre|forum sap|bricobus|bus de l'entrepreneuriat|ventes? de composteurs|"
    r"prenons l'[âa]ge du bon c[ôo]t[ée]|autonomie num[ée]rique|s'orienter vers|maladie d'alzheimer|pr[ée]pare ton job|"
    r"testeurs de jeux|collecte de papiers|communication non violente|boutures faciles|vision board|matin[ée]e des pros|"
    r"cantine associative|papotages et tri|^march[ée] hebdomadaire$|^march[ée] traditionnel|"
    r"^(?!.*no[ëe]l)march[ée] (de |d'|du ).+ - (lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche)|"
    # relecture du 2/12 (après le premier passage avec Ticketmaster sur 100 villes) : options Ticketmaster vendues à part
    # (« PARKING », « PACKAGE VIP / MEET&GREET… »), orientation et emploi (ERIP, Épide), centres de loisirs (ALSH)…
    r"^parking\b|^package\b|\berip\b|\b[ée]pide\b|lettre de motivation|information collective|exploration des m[ée]tiers|"
    r"mes comp[ée]tences|d[ée]velopp?ement des comp[ée]tences|\balsh\b|votre avis compte|^info[- ]droits$|s[ée]ance coiffure",
    re.I)


def pas_une_sortie(titre, agenda="", mots=()):
    return bool(PAS_UNE_SORTIE.search(titre or "") or PAS_UNE_SORTIE_2.search(titre or "") or PAS_UNE_SORTIE_3.search(titre or "")
                or AGENDAS_EXCLUS.search(agenda or "")
                or any(PAS_UNE_SORTIE.search(m) for m in mots if re.search(r"emploi|recrut|travail", m, re.I)))


# ============================================================ catégories
# Même liste que la Belgique (build_events.CATEGORIES, lue par l'app). Ordre : du plus précis au plus vague.
REGLES_CATEGORIE = [
    ("flea", r"brocante|vide[- ]?greniers?|braderie|puces\b|bourse aux (jouets|v[êe]tements|livres)|vide[- ]?dressing|troc"),
    ("fair", r"march[ée] de no[ëe]l|village de no[ëe]l|f[êe]te foraine|foire\b|kermesse|ducasse|march[ée] artisanal|"
             r"march[ée] de cr[ée]ateurs|f[êe]te de (la|quartier|village)|illuminations|f[êe]te des lumi[èe]res|carnaval|d[ée]fil[ée]"),
    ("motorsport", r"rallye|moto ?cross|karting|course auto|grand prix|circuit automobile|salon de l'auto"),
    ("festival", r"\bfestival\b|\bfest\b"),
    ("cinema", r"cin[ée]ma|cin[ée]-|\bfilm|projection|court[- ]m[ée]trage|documentaire|avant-premi[èe]re|[ée]crans?\b"),
    ("concert", r"concert|\blive\b|r[ée]cital|chorale|chœur|choeur|orchestre|symphon|philharmon|jazz|\brap\b|hip[- ]?hop|"
                r"\brock\b|\bpop\b|m[ée]tal|reggae|chanson|musique (classique|de chambre)|quatuor|trio\b|piano|gospel|"
                r"spectacle musical|showcase|fanfare|\bscène ouverte|open mic"),
    ("theatre", r"th[ée][âa]tre|spectacle|humour|humoriste|stand[- ]?up|one[- ]?(wo)?man|com[ée]die|danse|ballet|cirque|"
                r"op[ée]ra|marionnettes?|clown|magie|magicien|impro|cabaret|mime|conte musical"),
    ("party", r"soir[ée]e|clubbing|\bdj\b|techno|\bhouse\b|[ée]lectro|\brave\b|afterwork|\bbal\b|guinguette|"
              r"karaok[ée]|blind ?test|\bparty\b|nuit (blanche|[ée]lectro|du)|dancefloor|apéro"),
    ("expo", r"exposition|\bexpo\b|vernissage|galerie|biennale|r[ée]trospective|accrochage|art contemporain|photographies?"),
    ("outdoor", r"randonn[ée]e|balade|promenade|sortie nature|nature\b|marche (nordique|d[ée]couverte)|jardin|for[êe]t|"
                r"observation des (oiseaux|[ée]toiles)|v[ée]lo\b|cueillette"),
    ("geek", r"jeux? vid[ée]o|gaming|e-?sport|jeux? de soci[ée]t[ée]|ludoth[èe]que|escape|manga|\bbd\b|bande dessin[ée]e|"
             r"cosplay|geek|jeu de r[ôo]le|lan party|r[ée]alit[ée] virtuelle"),
    ("food", r"d[ée]gustation|gastronom|food|cuisine|\bvins?\b|œnolog|oenolog|bi[èe]res?\b|brunch|repas|banquet|"
             r"march[ée] gourmand|chocolat|fromage|street ?food|cours de cuisine"),
    ("sport", r"\bmatch\b|tournoi|course\b|\btrail\b|marathon|semi-marathon|\bfoot|basket|handball|rugby|volley|tennis|"
              r"natation|patinoire|escalade|yoga|fitness|zumba|boxe|judo|\bsport"),
    ("wellness", r"m[ée]ditation|bien-[êe]tre|sophrologie|relaxation|qi ?gong|tai[- ]chi|r[ée]flexologie|sant[ée]"),
    ("workshop", r"atelier|stage\b|\bcours\b|initiation|masterclass|formation|tuto|diy|fabrique|couture|tricot|dessin"),
    ("talks", r"conf[ée]rence|rencontre|d[ée]bat|table ronde|caf[ée][- ]philo|lecture|dédicace|d[ée]dicace|salon\b|"
              r"colloque|s[ée]minaire|t[ée]moignage|club de lecture|causerie"),
    ("culture", r"visite|patrimoine|mus[ée]e|histoire|monument|ch[âa]teau|architecture|biblioth[èe]que|m[ée]diath[èe]que"),
]
REGLES_CATEGORIE = [(c, re.compile(rx, re.I)) for c, rx in REGLES_CATEGORIE]
ENFANTS = re.compile(r"jeune public|enfants?\b|famille|en famille|d[èe]s \d+ ans|[àa] partir de [1-9] ans|\b[0-9]-[0-9]{1,2} ans|"
                     r"b[ée]b[ée]s?|tout-petits|heure du conte|contes? pour|marmots|kids", re.I)


def categorie(titre, mots=(), description="", age_max=None):
    """Une des catégories de l'app : d'abord d'après le titre, sinon les mots-clés, sinon le début de la description."""
    if isinstance(age_max, int) and age_max <= 12:
        return "family"
    enfants = ENFANTS.search((titre or "") + " " + " ".join(mots or ()))
    vague = None
    for txt in (titre or "", " ; ".join(mots or ()), (description or "")[:300]):
        for cat, rx in REGLES_CATEGORIE:
            if rx.search(txt):
                if cat in ("theatre", "workshop", "culture", "cinema") and enfants:
                    return "family"
                if cat == "culture":         # « visite », « musée » : on regarde si le reste dit mieux (« exposition »…)
                    vague = vague or cat
                    break
                return cat
    return "family" if enfants else (vague or "culture")


# ============================================================ dates
def heure_locale(s):
    """« 2026-12-03T19:00:00+01:00 » → datetime de Paris sans fuseau (le format d'events.json)."""
    d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    return (d.astimezone(PARIS_TZ) if d.tzinfo else d).replace(tzinfo=None, microsecond=0)


def heure_murale(s):
    """Que faire à Paris : l'heure écrite est la bonne, son fuseau est faux en hiver (« 15:00+02:00 » en décembre) :
    on garde l'heure telle qu'écrite."""
    return datetime.fromisoformat(str(s)[:19])


JOURS = ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."]
MOIS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]


def resume_dates(seances):
    """Quelques dates : « Aussi les sam. 5 et ven. 12 déc. » (dans « hours », comme « Chaque dimanche matin » en Belgique)."""
    jours = sorted({d.date() for d, _ in seances})
    if len(jours) <= 1 or len(jours) > 6:
        return None
    morceaux = [f"{JOURS[j.weekday()]} {j.day}" + (f" {MOIS[j.month - 1]}" if k == len(jours) - 1 or jours[k + 1].month != j.month else "")
                for k, j in enumerate(jours)]
    return f"{len(jours)} dates : " + ", ".join(morceaux[:-1]) + " et " + morceaux[-1]


def choisir_seances(seances, maintenant, horizon):
    """(début, fin, texte des dates) à partir des séances (début, fin) ; None si rien d'ici l'horizon."""
    a_venir = sorted((d, f or d) for d, f in seances if (f or d) >= maintenant)
    if not a_venir or a_venir[0][0] > horizon:
        return None
    debut = a_venir[0][0]
    fin = max(f for _, f in a_venir)
    # séance déjà commencée (expo du jour) : on garde son heure de début, l'app affiche « jusqu'au … »
    return debut, fin, resume_dates(a_venir)


# ============================================================ 1. OpenAgenda (Opendatasoft, sans clé)
OA_URL = "https://public.opendatasoft.com/api/explore/v2.1/catalog/datasets/evenements-publics-openagenda/exports/json"
OA_CHAMPS = ("uid,title_fr,description_fr,keywords_fr,conditions_fr,image,originalimage,imagecredits,timings,firstdate_begin,"
             "lastdate_end,location_name,location_address,location_city,location_coordinates,location_countrycode,"
             "location_website,canonicalurl,registration,status,attendancemode,age_min,age_max,originagenda_title,"
             "location_insee,location_postalcode")


def _oa_id(x):
    v = x if isinstance(x, (str, int)) else None
    return str(v) if v is not None and re.fullmatch(r"[0-9]{1,12}", str(v)) else None


def _jsonish(v):
    if isinstance(v, (list, dict)) or v is None:
        return v
    try:
        return json.loads(v)
    except Exception:
        return None


def openagenda(ville, maintenant, horizon):
    """Une ville (rayon autour de son centre) ou, avec ville=None, toute la France en une requête (13 600 événements en
    7 s le 1/12 : plus rapide que 100 requêtes ville par ville)."""
    where = f"lastdate_end >= now() AND firstdate_begin <= now(days={HORIZON_JOURS}) AND location_countrycode = \"FR\""
    if ville is not None:
        where = (f"within_distance(location_coordinates, geom'POINT({ville['lon']} {ville['lat']})', "
                 f"{ville.get('rayon_evenements_km', 15)}km) AND " + where)
    ville = ville or FRANCE
    url = OA_URL + "?" + urlencode({"where": where, "select": OA_CHAMPS})
    rows = curl_json(url, timeout=180)
    if not isinstance(rows, list):
        raise RuntimeError(f"réponse inattendue ({str(rows)[:120]})")
    out, ecartes = [], 0
    retires = fb_refus()
    for x in rows:
        uid = _oa_id(x.get("uid"))
        titre = texte(x.get("title_fr"), 200)
        c = x.get("location_coordinates") or {}
        if not uid or not titre or not isinstance(c, dict):
            continue
        try:
            lat, lon = float(c["lat"]), float(c["lon"])
        except Exception:
            continue
        statut = (_jsonish(x.get("status")) or {}).get("id") if isinstance(_jsonish(x.get("status")), dict) else None
        presence = (_jsonish(x.get("attendancemode")) or {}).get("id") if isinstance(_jsonish(x.get("attendancemode")), dict) else None
        if statut in (4, 5, 6) or presence == 2:
            continue                  # reporté, complet, annulé, ou seulement en ligne
        mots = [texte(m, 60) for m in (x.get("keywords_fr") or []) if isinstance(m, str)][:20]
        agenda = texte(x.get("originagenda_title"), 120)
        # « Fêtes de fin d'année » du Loiret : chaque exposant d'un marché publié comme un « événement » (1/12)
        if pas_une_sortie(titre, agenda, mots) or re.search(r"offres des artisans et producteurs", str(x.get("description_fr") or ""), re.I):
            ecartes += 1
            continue
        seances = []
        for t in _jsonish(x.get("timings")) or []:
            try:
                seances.append((heure_locale(t["begin"]), heure_locale(t["end"])))
            except Exception:
                continue
        if not seances:
            try:
                seances = [(heure_locale(x["firstdate_begin"]), heure_locale(x["lastdate_end"]))]
            except Exception:
                continue
        q = choisir_seances(seances, maintenant, horizon)
        if not q:
            continue
        debut, fin, dates = q
        cond = plat(x.get("conditions_fr"))
        gratuit = True if re.search(r"gratuit|entree libre|acces libre|libre et gratuit", cond) else None
        prix = None
        m = re.search(r"(\d{1,3}(?:[.,]\d{1,2})?)\s*(?:€|euros?)", cond)
        if m and not gratuit:
            prix = float(m.group(1).replace(",", "."))
        # n'importe qui peut ouvrir un agenda sur OpenAgenda et y mettre un lien « billetterie » vers un faux site : le bouton
        # de l'app mène donc à la page de l'événement sur OpenAgenda (qui affiche la billetterie), jamais à un lien libre
        page = x.get("canonicalurl") if re.match(r"https://openagenda\.com/[A-Za-z0-9_~./-]{1,300}$", str(x.get("canonicalurl") or "")) else None
        lien = None
        age_max = x.get("age_max") if isinstance(x.get("age_max"), int) else None
        desc = texte(x.get("description_fr"), 500)
        if "oa-" + uid in retires:    # retirée à la main (fr/facebook_refus.json) : annulée, reportée, fausse
            continue
        out.append({
            "id": "oa-" + uid, "title": titre,
            "category": categorie(titre, mots, desc, age_max),
            "venue": texte(x.get("location_name"), 120) or texte(x.get("location_city"), 60) or ville["nom"],
            "city": texte(x.get("location_city"), 60) or ville["nom"], "lat": lat, "lon": lon,
            "start": debut.isoformat(), "end": fin.isoformat(),
            # l'image « originale » (souvent 1 200 à 3 800 px) si elle passe dans l'app, sinon l'image « base » (700 px)
            "_images": [u for u in (x.get("originalimage"), x.get("image")) if isinstance(u, str)],
            "image": None, "image_credit": texte(x.get("imagecredits"), 100) or None,
            "url": lien or page, "page_url": page,
            "summary": desc or (f"{titre} à {texte(x.get('location_city'), 60) or ville['nom']}."
                                if texte(x.get('location_city'), 60) or ville['nom'] else titre),
            "price_from": prix, "free": gratuit, "hours": dates, "audience": [], "tags": [],
            "source": "OpenAgenda" + (f" ({agenda})" if agenda else ""),
            "_dep": code_departement(x.get("location_insee"), x.get("location_postalcode")),
        })
    return out, ecartes


# ============================================================ 2. Que faire à Paris (open data de la Ville de Paris)
QFAP_URL = "https://opendata.paris.fr/api/explore/v2.1/catalog/datasets/que-faire-a-paris-/exports/json"
QFAP_CAT = [("Enfants", "family"), ("Concert", "concert"), ("Spectacle musical", "concert"), ("Festival", "festival"),
            ("Théâtre", "theatre"), ("Danse", "theatre"), ("Humour", "theatre"), ("Cirque", "theatre"), ("Expo", "expo"),
            ("Art contemporain", "expo"), ("Photo", "expo"), ("Ecrans", "cinema"), ("Nuit", "party"), ("Gourmand", "food"),
            ("Balade urbaine", "outdoor"), ("Nature", "outdoor"), ("Sport", "sport"), ("Atelier", "workshop"),
            ("Conférence", "talks"), ("Littérature", "talks"), ("Salon", "talks"), ("Santé", "wellness"), ("BD", "geek")]


QFAP_RUBRIQUE = re.compile(r"^(l'agenda|agenda|les [ée]v[èe]nements d|saison|programme|programmation|projections gratuites dans|"
                           r"d[ée]couvrez les activit|que faire [àa] paris|o[ùu] faire|toutes les)|le calendrier|toute la programmation|"
                           r"tout le programme", re.I)


def que_faire_a_paris(maintenant, horizon):
    where = f"date_end >= now() AND date_start <= now(days={HORIZON_JOURS})"
    rows = curl_json(QFAP_URL + "?" + urlencode({"where": where}), timeout=180)
    if not isinstance(rows, list):
        raise RuntimeError(f"réponse inattendue ({str(rows)[:120]})")
    out, ecartes = [], 0
    for x in rows:
        ident = str(x.get("id") or "")
        titre = texte(x.get("title"), 200)
        ll = x.get("lat_lon") or {}
        if not re.fullmatch(r"[0-9]{1,12}", ident) or not titre or not isinstance(ll, dict):
            continue
        try:
            lat, lon = float(ll["lat"]), float(ll["lon"])
        except Exception:
            continue
        if (not texte(x.get("address_name")) and not x.get("occurrences")) or QFAP_RUBRIQUE.search(titre):
            ecartes += 1             # article de la rubrique (« Où faire du foot gratuitement à Paris », « L'agenda du CRR ») :
            continue                 # pas de lieu, ou une liste d'événements, pas un événement
        titre = re.sub(r"^On a vu,? on a aim[ée]\s*[«\"]\s*(.+?)\s*[»\"]\s*,?\s*", r"\1 : ", titre).rstrip(" :") or titre
        tags = [t.strip() for t in str(x.get("qfap_tags") or "").split(";") if t.strip()]
        if pas_une_sortie(titre, "", tags) or "Solidarité" in tags and re.search(r"collecte|distribution|b[ée]n[ée]vol", titre, re.I):
            ecartes += 1
            continue
        seances = []
        for occ in str(x.get("occurrences") or "").split(";"):
            if "_" in occ:
                a, b = occ.split("_", 1)
                try:
                    seances.append((heure_murale(a), heure_murale(b)))
                except Exception:
                    pass
        if not seances:
            try:
                seances = [(heure_murale(x["date_start"]), heure_murale(x["date_end"]))]
            except Exception:
                continue
        q = choisir_seances(seances, maintenant, horizon)
        if not q:
            continue
        debut, fin, dates = q
        desc = texte(x.get("lead_text") or x.get("description"), 500)
        cat = next((c for t, c in QFAP_CAT if t in tags), None)
        if cat is None or (cat == "family" and "adultes" in str(x.get("audience") or "") and "enfants" not in str(x.get("audience") or "")):
            cat = categorie(titre, [t for t in tags if t != "Enfants"], desc)
        gratuit = True if str(x.get("price_type") or "").startswith("gratuit") else None
        prix = None
        m = re.search(r"(\d{1,3}(?:[.,]\d{1,2})?)\s*(?:€|euros?)", texte(x.get("price_detail"), 300))
        if m and not gratuit:
            prix = float(m.group(1).replace(",", "."))
        page = x.get("url") if str(x.get("url") or "").startswith("https://www.paris.fr/") else None
        lien = x.get("access_link") if str(x.get("access_link") or "").startswith("https://") else None
        out.append({
            "id": "qfap-" + ident, "title": titre, "category": cat,
            "venue": texte(x.get("address_name"), 120) or texte(x.get("address_street"), 120) or "Paris",
            "city": re.sub(r"^Paris( France| \d+)?$", "Paris", texte(x.get("address_city"), 60) or "Paris"),
            "lat": lat, "lon": lon, "start": debut.isoformat(), "end": fin.isoformat(),
            "_images": [u for u in (x.get("cover_url"),) if isinstance(u, str)],
            "image": None, "image_credit": texte(x.get("cover_credit"), 100) or None,
            "url": lien or page, "page_url": page, "summary": desc or f"{titre} à Paris.",
            "price_from": prix, "free": gratuit, "hours": dates, "audience": [], "tags": [],
            "source": "Que faire à Paris (Ville de Paris, ODbL)",
        })
    return out, ecartes


# ============================================================ 2 bis. DATAtourisme (offices de tourisme, Licence Ouverte)
# L'export quotidien complet (JSON-LD, ~100 Mo compressé) publié sur data.gouv.fr par data.cquest.org. Le fichier simple
# (CSV) n'a ni image ni heure : on lit donc le complet, objet par objet, sans tout charger en mémoire.
# Les images de banques d'images sont écartées. Depuis le 1/12 (étape 2), un événement sans image est gardé aussi :
# il prend la photo de son lieu, sinon la carte Vivyo (règle de Dylan) ; sans lui, les villes moyennes restaient vides
# (Toulon 13 événements, Sète 1). Les marchés hebdomadaires, messes et démarches restent écartés (pas_une_sortie).
DT_URL = "https://data.cquest.org/datatourisme/evenements.json.gz"
DT_FICHIER = Path(tempfile.gettempdir()) / "vivyo_datatourisme_evenements.json.gz"
# 13/12 : data.cquest.org ne répond plus depuis le 11/12. Repli : le fichier officiel « fêtes et manifestations » d'ADN
# Tourisme sur data.gouv.fr (CSV, Licence Ouverte 2.0, refait chaque nuit, sans compte). Il n'a ni photo, ni prix, ni
# heure : une fiche déjà publiée garde les siens (même identifiant), les nouvelles prennent la photo du lieu.
DT_CSV_URL = "https://www.data.gouv.fr/api/1/datasets/r/2c6023f2-ffce-4c1a-9728-bdc020e463b5"
DT_CSV = Path(tempfile.gettempdir()) / "vivyo_datatourisme_fetes.csv"
DT_CSV_MIN_LIGNES = 30_000     # 109 000 le 13/12 : un fichier tronqué ou changé ne remplace pas le passage précédent
DT_CSV_MAX_FICHES = 100_000    # 26 000 le 13/12 : au-delà, le fichier est piégé ou a changé de forme
DT_CSV_RETROUVES = (500, 0.7)  # à partir de 500 fiches à venir déjà publiées, au moins 70 % doivent être dans le fichier
DT_AGE_MAX = 5 * 86400         # fichier complet plus vieux que ça (serveur figé) : le fichier officiel à la place
DT_COLONNES = {"Nom_du_POI", "Categories_de_POI", "Latitude", "Longitude", "Adresse_postale", "Code_postal_et_commune",
               "Periodes_regroupees", "Contacts_du_POI", "Description", "URI_ID_du_POI"}
RUE = r"(rue|avenue|av\.|bd|boulevard|place|chemin|route|quai|all[ée]es?|impasse|cours|esplanade|parvis|lieu[- ]dit)\b"
# photos de banques d'images (règle de Dylan : jamais de photo « stock »). Canva n'en fait pas partie : c'est souvent
# l'outil qui a servi à faire la vraie affiche ; ces visuels-là se jugent sur planche.
BANQUE_IMAGES = re.compile(r"pixabay|unsplash|freepi[ck]|shutterstock|ado[bn]e ?stock|istock|getty|pexels|123rf|"
                           r"depositphotos|dreamstime|fotolia|stock ?photo|\bstock\b|alamy|bigstock|envato|vecteezy|rawpixel", re.I)
# 9/12 : le crédit ne suffit pas, le nom du fichier trahit aussi la banque d'images (« …-unsplash.jpg »,
# « christmas-market-6879085-1280.jpg » de Pixabay, « pexels-… ») : 30 photos de banque étaient dans les fichiers du 9/12
BANQUE_FICHIER = re.compile(r"(^|[^a-z])(pixabay|unsplash|freepik|shutterstock|adobestock|istock|getty|pexels|123rf|depositphotos|"
                            r"dreamstime|fotolia|alamy|bigstock|envato|vecteezy|rawpixel)([^a-z]|$)|"
                            r"^[a-z]+(-[a-z]+)*-\d{6,8}[-_](1280|1920|960|640)([-_]\d+)*\.(jpe?g|png|webp)$", re.I)


def image_de_banque(u):
    """Le nom du fichier d'une image dit qu'elle vient d'une banque d'images (Unsplash, Pixabay, Pexels…)."""
    nom = str(u or "").split("?", 1)[0].rstrip("/").rsplit("/", 1)[-1]
    return bool(BANQUE_FICHIER.search(nom))


# 9/12 : certains offices de tourisme servent la même photo en plusieurs tailles ; la plus grande d'abord, la taille
# donnée par la source ensuite (si la grande n'existe pas, l'image d'origine est vérifiée au tour suivant)
GRANDES_VERSIONS = [(re.compile(r"^(https?://medias\.hit\.enaveyron\.fr/fiches/\d+/images/[\w-]+/)(?:[1-9]\d{2}|1[01]\d{2})\.webp$"),
                     r"\g<1>1200.webp")]


def grandes_versions(u):
    out = [rx.sub(rep, u) for rx, rep in GRANDES_VERSIONS if rx.match(u)]
    return list(dict.fromkeys(out + [u]))
DT_TYPES = [("Festival", "festival"), ("ScreeningEvent", "cinema"), ("MusicEvent", "concert"), ("Concert", "concert"),
            ("TheaterEvent", "theatre"), ("ShowEvent", "theatre"), ("DanceEvent", "theatre"), ("ComedyEvent", "theatre"),
            ("ExhibitionEvent", "expo"), ("Exhibition", "expo"), ("SportsEvent", "sport"), ("SportsCompetition", "sport"),
            ("GarageSale", "flea"), ("FleaMarket", "flea"), ("ChristmasMarket", "fair"), ("Carnival", "fair"),
            ("FairOrShow", "fair"), ("ChildrensEvent", "family"), ("FoodEvent", "food"), ("Market", "food"),
            ("WorkshopEvent", "workshop"), ("Course", "workshop"), ("Conference", "talks"), ("Visit", "culture")]


def _dt_objets(path):
    """Les événements du fichier JSON-LD, un par un (le fichier est indenté : un objet par bloc « },{ »)."""
    import gzip
    buf = None
    with gzip.open(path, "rt", encoding="utf-8") as f:
        while True:
            ligne = f.readline(1_000_000)           # jamais une ligne entière de taille inconnue en mémoire
            if not ligne:
                return
            if not ligne.endswith("\n"):            # ligne géante (fichier abîmé ou piégé) : sautée, avec son objet
                while ligne and not ligne.endswith("\n"):
                    ligne = f.readline(1_000_000)
                buf = ["{"] if buf is not None else None
                continue
            s = ligne.rstrip("\n")
            if buf is None:
                if s.endswith('"@graph": [{'):
                    buf = ["{"]
                continue
            if s == "    },{" or s.startswith("    }]"):
                buf.append("}")
                try:
                    o = json.loads("\n".join(buf))
                    if _profondeur(o) <= 40:        # un objet imbriqué à l'infini ferait planter la lecture récursive
                        yield o
                except Exception:
                    pass
                buf = ["{"]
                if s.startswith("    }]"):
                    return
            else:
                buf.append(s)
                if len(buf) > 20000:            # ~ 1 Mo : un événement fait quelques centaines de lignes
                    buf = ["{"]                 # objet géant (fichier abîmé ou piégé) : sauté jusqu'au suivant


def _profondeur(o):
    """Profondeur d'imbrication d'un objet JSON (sans récursion)."""
    pile, prof = [(o, 1)], 0
    while pile:
        x, d = pile.pop()
        prof = max(prof, d)
        if d > 60:
            return d
        if isinstance(x, dict):
            pile += [(v, d + 1) for v in x.values()]
        elif isinstance(x, list):
            pile += [(v, d + 1) for v in x]
    return prof


def _trouve(o, cle, acc=None):
    acc = [] if acc is None else acc
    if isinstance(o, dict):
        for k, v in o.items():
            if k == cle:
                acc.append(v)
            _trouve(v, cle, acc)
    elif isinstance(o, list):
        for x in o:
            _trouve(x, cle, acc)
    return acc


def _val(v):
    return v.get("@value") if isinstance(v, dict) else v


def _liste(v):
    return v if isinstance(v, list) else ([] if v is None else [v])


def _fr(v):
    for x in _liste(v):
        if isinstance(x, dict) and x.get("@language", "fr") == "fr" and x.get("@value"):
            return x["@value"]
        if isinstance(x, str):
            return x
    return None


# DATAtourisme est un graphe JSON-LD : un nœud (point GPS, adresse, horaires, photo, contact) n'est détaillé qu'à sa
# première apparition, ensuite il ne reste que {"@id": …}. Lu objet par objet, près d'un événement sur deux n'avait pas de
# coordonnées et était sauté sans être compté (9/12). Une première passe retient les nœuds détaillés, la seconde les remet.
DT_BRANCHES = ("isLocatedAt", "hasMainRepresentation", "hasRepresentation", "schema:offers", "hasContact")
# Tailles comptées en clés, éléments de liste et paquets de 50 caractères (deuxième avis du 9/12 : un nombre de nœuds ne
# protégeait ni la mémoire ni le temps). Vrai fichier : plus gros nœud 4 800, tous les nœuds 7 millions.
DT_POIDS_NOEUD = 20_000
DT_POIDS_TOTAL = 21_000_000
DT_BUDGET = 60_000          # ce qu'un seul événement peut recopier
DT_PROFONDEUR = 30


def _dt_poids(x, limite):
    """La taille d'une valeur, sans récursion ; on arrête de compter dès que la limite est dépassée."""
    n, pile = 0, [x]
    while pile and n <= limite:
        y = pile.pop()
        if isinstance(y, str):
            n += len(y) // 50
        elif isinstance(y, (dict, list)):
            n += len(y)
            if n <= limite:
                pile.extend(y)
                if isinstance(y, dict):
                    pile.extend(y.values())
    return n


def _dt_noeuds(path):
    """Les nœuds détaillés du fichier, par « @id ». Un « @id » détaillé deux fois de façon différente n'est jamais utilisé :
    aucun dans le vrai fichier, ce serait une fiche qui cherche à déplacer ou réécrire celles des autres."""
    noeuds, ambigus, total = {}, set(), 0
    for n_obj, o in enumerate(_dt_objets(path)):
        if n_obj % 500 == 0 and ecoule(FIN_SOURCES + 5 * 60):
            raise RuntimeError("temps écoulé en lisant DATAtourisme")
        pile = [o[k] for k in DT_BRANCHES if k in o]
        while pile:
            x = pile.pop()
            if isinstance(x, dict):
                i = x.get("@id")
                if isinstance(i, str) and len(x) > 1 and len(i) <= 300:
                    if i in noeuds:
                        if noeuds[i] != x:
                            ambigus.add(i)
                    elif total <= DT_POIDS_TOTAL:
                        poids = _dt_poids(x, DT_POIDS_NOEUD)
                        if poids <= DT_POIDS_NOEUD:
                            noeuds[i] = x
                            total += poids
                pile.extend(v for v in x.values() if isinstance(v, (dict, list)))
            elif isinstance(x, list):
                pile.extend(v for v in x if isinstance(v, (dict, list)))
    for i in ambigus:
        del noeuds[i]
    return noeuds, total > DT_POIDS_TOTAL


def _dt_complet(x, noeuds, budget, vus=(), prof=0):
    """La branche avec ses références remplacées par le détail ; bornée (boucles, profondeur, quantité recopiée)."""
    if budget[0] <= 0 or prof > DT_PROFONDEUR or not isinstance(x, (dict, list)):
        return x
    if isinstance(x, dict):
        i = x.get("@id")
        if isinstance(i, str):
            if len(x) == 1:
                if i in vus or i not in noeuds:
                    return x
                x = noeuds[i]
            vus = vus + (i,)
    if len(x) >= budget[0]:                       # trop gros pour ce qui reste : pas recopié du tout
        budget[0] = 0
        return x
    budget[0] -= 1 + len(x) + sum(len(v) // 50 for v in (x.values() if isinstance(x, dict) else x) if isinstance(v, str))
    if isinstance(x, list):
        return [_dt_complet(v, noeuds, budget, vus, prof + 1) for v in x]
    return {k: _dt_complet(v, noeuds, budget, vus, prof + 1) for k, v in x.items()}


def _dt_tarif(offres):
    """(prix à partir de, gratuit). « Gratuit » seulement s'il n'y a aucun prix au-dessus de 0 : un tarif gratuit pour les
    enfants ne rend pas l'événement gratuit (deuxième avis du 9/12 : « La Clinique du Docteur Gérard », 6 €)."""
    def nombres(cle):
        for m in _trouve(offres, cle):
            try:
                n = float(_val(m))
            except Exception:
                continue
            if 0 <= n < 100_000:
                yield n
    bas = list(nombres("schema:minPrice")) + list(nombres("schema:price"))
    payants = [n for n in bas if n > 0]
    if payants:
        return min(payants), None
    if any(n > 0 for n in nombres("schema:maxPrice")):
        return None, None
    tout = json.dumps(offres or {})
    # un tarif réduit ou enfant, ou un plein tarif sans montant, annonce une entrée payante
    if "kb:ReducedRate" in tout or "kb:ChildRate" in tout or ("kb:BaseRateFullRate" in tout and 0 not in bas):
        return None, None
    return None, (True if "kb:Free" in tout or 0 in bas else None)


def _dt_ecarte(titre, types):
    """Pas une sortie : démarche, messe, ou marché ordinaire (type « Market » des offices : « Marché à Beynat », « Marché
    Uzerchois ») ; les marchés de Noël, de créateurs, nocturnes, gourmands ou de producteurs de pays en restent une."""
    marche_ordinaire = re.search(r"(^|[\s:#])Market\b", types) and not re.search(
        r"no[ëe]l|cr[ée]ateur|artisan|nocturne|gourmand|producteurs de pays|truffe|foie gras|gras\b|f[êe]te|festi|brocante|puces", titre, re.I)
    return bool(pas_une_sortie(titre) or marche_ordinaire
                or re.search(r"\bmarch[ée] (hebdomadaire|alimentaire|de produits|du (lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche))", titre, re.I))


def _dt_site(site, *noms):
    """Seulement le site de l'événement ou du lieu, d'un office de tourisme ou d'une collectivité."""
    if site and not any(be.own_site(nom, site) for nom in noms if nom) and not re.match(
            r"https://([a-z0-9-]+\.)*([a-z0-9-]*(tourisme|tourism|mairie|ville|metropole|agglo)[a-z0-9-]*\.fr|[a-z0-9-]+\.gouv\.fr)/", site, re.I):
        return None                  # un lien vers n'importe quel autre site n'est pas publié
    return site


def _dt_telecharger(url, fichier):
    r = subprocess.run(["curl", "-sfLR", "--proto", "=https", "--proto-redir", "=https", "--max-redirs", "5",
                        "--connect-timeout", "20", "--max-time", "300", "--max-filesize", "300000000",
                        "-A", UA, "-o", str(fichier), "--", url], capture_output=True)
    if r.returncode != 0 or not fichier.exists() or fichier.stat().st_size < 10_000_000:
        raise RuntimeError(f"téléchargement impossible (curl {r.returncode})")


def datatourisme(vs, maintenant, horizon):
    """Le fichier complet (photos, heures, prix) ; s'il ne répond pas ou n'est plus refait, le fichier officiel."""
    try:
        _dt_telecharger(DT_URL, DT_FICHIER)
        if time.time() - DT_FICHIER.stat().st_mtime > DT_AGE_MAX:
            raise RuntimeError("fichier complet plus refait depuis plus de 5 jours")
    except RuntimeError as ex:
        note("DATAtourisme : fichier officiel de data.gouv.fr à la place", raison=str(ex)[:80])
        return datatourisme_officiel(vs, maintenant, horizon)
    out, ecartes, sans_image = [], 0, 0
    noeuds, plein = _dt_noeuds(DT_FICHIER)
    lus, sans_point, coupes = 0, 0, 0
    for n_obj, o in enumerate(_dt_objets(DT_FICHIER)):
        if n_obj % 2000 == 0 and ecoule(FIN_SOURCES + 5 * 60):
            raise RuntimeError("temps écoulé en lisant DATAtourisme")   # le passage précédent est gardé
        budget = [DT_BUDGET]
        for k in DT_BRANCHES:
            if k in o:
                o[k] = _dt_complet(o[k], noeuds, budget)
        lus += 1
        coupes += budget[0] <= 0
        try:
            lat = float(_val(_trouve(o.get("isLocatedAt"), "schema:latitude")[0]))
            lon = float(_val(_trouve(o.get("isLocatedAt"), "schema:longitude")[0]))
        except Exception:
            sans_point += 1
            continue
        ville = ville_la_plus_proche(lat, lon, vs)
        if not ville:
            continue
        titre = texte(_fr(o.get("rdfs:label")), 200)
        ident = str(o.get("@id") or "").rsplit("/", 1)[-1]
        if not titre or not re.fullmatch(r"[0-9a-f-]{36}", ident):
            continue
        debuts = sorted(str(_val(x))[:10] for x in _liste(o.get("schema:startDate")))
        fins = sorted(str(_val(x))[:10] for x in _liste(o.get("schema:endDate")))
        heure = next((str(_val(h))[:5] for h in _trouve(o.get("isLocatedAt"), "schema:opens") if re.match(r"\d\d:\d\d", str(_val(h)))), None)
        seances = []
        for a, b in zip(debuts, fins or debuts):
            try:
                d = datetime.fromisoformat(a + "T" + (heure or "10:00") + ":00")
                f = datetime.fromisoformat(b + "T23:00:00")
                if (f - d).days <= 45:             # une « période » de 6 mois n'est pas un événement (horaires d'un lieu)
                    seances.append((d, max(f, d)))
            except Exception:
                continue
        q = choisir_seances(seances, maintenant, horizon)
        if not q:
            continue
        types = " ".join(str(t) for t in _liste(o.get("@type")))
        desc = texte(_fr(o.get("rdfs:comment")) or _fr(_trouve(o.get("owl:topObjectProperty"), "dc:description")), 500)
        if _dt_ecarte(titre, types):
            ecartes += 1
            continue
        images = []
        for rep in _trouve(o, "hasMainRepresentation") + _trouve(o, "hasRepresentation"):
            for r_ in _liste(rep):
                credit = " ".join(str(c) for c in _trouve(r_, "credits"))
                if BANQUE_IMAGES.search(credit):
                    continue
                # un « locator » peut être une liste d'adresses (9/12 : « [{'@value': …}, …] » était lu comme un texte)
                for loc in _trouve(r_, "ebucore:locator"):
                    for v_ in _liste(loc):
                        u = str(_val(v_) or "")
                        if u.startswith(("https://", "http://")) and not any(u == x for x, _ in images):
                            images.append((u, texte(credit, 100) or None))
        if not images:
            sans_image += 1                    # gardé : photo du lieu, sinon carte Vivyo
        cat = next((c for t, c in DT_TYPES if re.search(r"(^|[\s:#])" + t + r"\b", types)), None) or categorie(titre, (), desc)
        adr = _trouve(o.get("isLocatedAt"), "schema:address")
        rues = [texte(x, 120) for a in adr for x in _liste(a.get("schema:streetAddress") if isinstance(a, dict) else None)]
        commune = next((texte(a.get("schema:addressLocality"), 60) for a in adr if isinstance(a, dict) and a.get("schema:addressLocality")), "")
        cp = next((str(_val(a.get("schema:postalCode"))) for a in adr if isinstance(a, dict) and a.get("schema:postalCode")), None)
        commune = re.sub(r"\s+\d+(er|e|ème)? Arrondissement$", "", commune or ville["nom"], flags=re.I)
        lieu = next((r_ for r_ in rues if r_ and not re.match(r"^\d|^(rue|avenue|bd|boulevard|place|chemin|route|quai|allée|impasse)\b", r_, re.I)), None)
        site = next((str(h) for h in _trouve(o.get("hasContact"), "foaf:homepage") if str(h).startswith("https://")), None)
        site = _dt_site(site, titre, lieu, commune)
        prix, gratuit = _dt_tarif(o.get("schema:offers"))
        debut, fin, dates = q
        if not heure and not dates:
            dates = "Heure non précisée (voir l'office de tourisme)"   # sinon l'app affiche un « 10:00 » inventé
        out.append({
            "id": "dt-" + ident, "title": titre, "category": cat, "venue": lieu or commune, "city": commune,
            "lat": lat, "lon": lon, "start": debut.isoformat(), "end": fin.isoformat(),
            "_images": [g for u, _ in images[:2] for g in grandes_versions(u)], "image": None,
            "image_credit": images[0][1] if images else None,
            "url": site, "page_url": None, "summary": desc or (f"{titre} à {commune}." if commune else titre),
            "price_from": prix, "free": gratuit, "hours": dates, "audience": [], "tags": [],
            "source": "DATAtourisme (offices de tourisme)",
            "_dep": code_departement(None, cp),
        })
    # un défaut de forme du fichier ne doit plus passer inaperçu (la moitié des fiches sautées sans une ligne, jusqu'au 9/12)
    if plein or coupes or (lus > 1000 and sans_point > lus // 5):
        note("Offices de tourisme : forme du fichier à regarder", fiches=lus, sans_point_gps=sans_point,
             references_pas_toutes_lues=coupes, memoire_des_references_pleine=plein)
    return out, ecartes, sans_image


def _dt_deja_publies():
    """Les fiches DATAtourisme du passage précédent, par identifiant (villes et départements) : ce que le fichier officiel
    n'a pas (affiche, heure, prix) vient d'elles."""
    deja = {}
    for f in sorted([*FR.glob("villes/*/events.json"), *FR.glob("departements/*/events.json")]):
        d = lire_json(f, {})
        for e in (d.get("events", []) if isinstance(d, dict) else []):
            if not (isinstance(e, dict) and str(e.get("source", "")).startswith("DATAtourisme") and isinstance(e.get("id"), str)):
                continue
            if f.parent.parent.name == "departements":
                e["_dep"] = f.parent.name
            vieux = deja.get(e["id"])
            if vieux is None or (e.get("image") and not e.get("image_lieu") and (not vieux.get("image") or vieux.get("image_lieu"))):
                deja[e["id"]] = e    # la copie qui a sa propre affiche d'abord
    return deja


def _dt_salle(adresse):
    """Le nom de lieu en tête de l'adresse (« Château de la Péraudière 1 impasse… »), jamais une rue."""
    a = texte(adresse, 200)
    if re.match(r"\d|" + RUE, a, re.I):
        return None
    a = re.split(r"\s+(?=\d|" + RUE + ")", a, maxsplit=1, flags=re.I)[0].strip(" ,;-")
    return a if 3 <= len(a) <= 80 else None


def datatourisme_officiel(vs, maintenant, horizon):
    _dt_telecharger(DT_CSV_URL, DT_CSV)
    deja = _dt_deja_publies()
    csv.field_size_limit(1_000_000)
    out, ecartes, sans_image, lignes = [], 0, 0, 0
    vus, couvert = set(), set()     # fiches en double dans le fichier (45 000 lignes le 13/12) ; zones qu'il couvre
    with open(DT_CSV, encoding="utf-8-sig", newline="", errors="replace") as f:
        lecteur = csv.DictReader(f)
        if not DT_COLONNES <= set(lecteur.fieldnames or []):
            raise RuntimeError("format du fichier officiel changé")
        for x in lecteur:
            lignes += 1
            if lignes % 2000 == 0 and ecoule(FIN_SOURCES + 5 * 60):
                raise RuntimeError("temps écoulé en lisant DATAtourisme")
            try:
                lat, lon = float(x["Latitude"]), float(x["Longitude"])
            except Exception:
                continue
            if not (41 <= lat <= 51.2 and -5.5 <= lon <= 9.7):     # « inf » arrêtait tout le repli
                continue
            ville = ville_la_plus_proche(lat, lon, vs)
            if not ville:
                continue
            couvert.add((round(lat * 10), round(lon * 10)))
            titre = texte(str(x["Nom_du_POI"] or "")[:1000], 200)
            ident = str(x["URI_ID_du_POI"] or "").rsplit("/", 1)[-1]
            if not titre or ident in vus or not re.fullmatch(r"[0-9a-f-]{36}", ident):
                continue
            vus.add(ident)
            seances = []
            for periode in str(x["Periodes_regroupees"] or "")[:6000].split("|")[:200]:
                a, _, b = periode.partition("<->")
                try:
                    d = datetime.fromisoformat(a.strip()[:10] + "T10:00:00")
                    fin_ = datetime.fromisoformat((b.strip() or a.strip())[:10] + "T23:00:00")
                except Exception:
                    continue
                if (fin_ - d).days <= 45:          # comme le fichier complet : une « période » de 6 mois n'est pas un événement
                    seances.append((d, max(fin_, d)))
            q = choisir_seances(seances, maintenant, horizon)
            if not q:
                continue
            types = str(x["Categories_de_POI"] or "").replace("|", " ")[:2000]
            if _dt_ecarte(titre, types):
                ecartes += 1
                continue
            desc = texte(str(x["Description"] or "")[:5000], 500)
            cp, _, commune = str(x["Code_postal_et_commune"] or "").partition("#")
            commune = re.sub(r"\s+\d+(er|e|ème)? Arrondissement$", "", texte(commune[:200], 60) or ville["nom"], flags=re.I)
            vieux = deja.get("dt-" + ident) or {}
            lieu = vieux.get("venue") or _dt_salle(str(x["Adresse_postale"] or "")[:1000])
            site = vieux.get("url") or _dt_site(next(iter(re.findall(r"https://[^|#\s\"<>]{4,300}", str(x["Contacts_du_POI"] or "")[:3000])), None),
                                                titre, lieu, commune)
            debut, fin, dates = q
            heure_sure = False
            if str(vieux.get("start", ""))[:10] == debut.date().isoformat() and not str(vieux.get("hours") or "").startswith("Heure non"):
                try:
                    a, b = datetime.fromisoformat(vieux["start"]), datetime.fromisoformat(vieux["end"])
                    if b.date() == fin.date():
                        debut, fin, dates, heure_sure = a, b, vieux.get("hours"), True
                except Exception:
                    pass
            if not heure_sure and not dates:
                dates = "Heure non précisée (voir l'office de tourisme)"
            affiche = vieux.get("image") if not vieux.get("image_lieu") else None
            if not affiche:
                sans_image += 1
            cat = vieux.get("category") or next((c for t, c in DT_TYPES if re.search(r"(^|[\s:#])" + t + r"\b", types)), None) \
                or categorie(titre, (), desc)
            out.append({
                "id": "dt-" + ident, "title": titre, "category": cat, "venue": lieu or commune, "city": commune,
                "lat": lat, "lon": lon, "start": debut.isoformat(), "end": fin.isoformat(),
                "_images": [affiche] if affiche else [], "image": None,
                "image_credit": vieux.get("image_credit") if affiche else None,
                "url": site, "page_url": None, "summary": desc or (f"{titre} à {commune}." if commune else titre),
                "price_from": vieux.get("price_from"), "free": vieux.get("free"), "hours": dates, "audience": [], "tags": [],
                "source": "DATAtourisme (offices de tourisme)",
                "_dep": code_departement(None, cp.strip()[:10] or None),
            })
            if len(out) > DT_CSV_MAX_FICHES:
                raise RuntimeError("fichier officiel anormalement gros")
    if lignes < DT_CSV_MIN_LIGNES:
        raise RuntimeError(f"fichier officiel trop court ({lignes} lignes)")
    # une zone absente du fichier officiel (la Manche entière le 13/12) ne perd pas ce qu'on avait : les fiches du passage
    # précédent encore à venir restent là où le fichier n'a rien à 10-20 km à la ronde
    attendues = []
    for ident, e in deja.items():
        try:
            c = (round(float(e["lat"]) * 10), round(float(e["lon"]) * 10))
        except Exception:
            continue
        if str(e.get("end", "")) >= maintenant.isoformat() and c in couvert:
            attendues.append(ident[3:] in vus)
    if len(attendues) >= DT_CSV_RETROUVES[0] and sum(attendues) < DT_CSV_RETROUVES[1] * len(attendues):
        raise RuntimeError(f"fichier officiel incomplet ({sum(attendues)} fiches sur {len(attendues)} retrouvées)")
    gardes = 0
    for ident, e in deja.items():
        try:
            c = (round(float(e["lat"]) * 10), round(float(e["lon"]) * 10))
        except Exception:
            continue
        if ident[3:] in vus or str(e.get("end", "")) < maintenant.isoformat() \
                or any((c[0] + a, c[1] + b) in couvert for a in (-1, 0, 1) for b in (-1, 0, 1)):
            continue
        affiche = e.get("image") if not e.get("image_lieu") else None
        g = {k: v for k, v in e.items() if k != "image_lieu"}
        g.update(_images=[affiche] if affiche else [], image=None, image_credit=e.get("image_credit") if affiche else None)
        out.append(g)
        gardes += 1
    if gardes:
        note("DATAtourisme : zones absentes du fichier officiel, fiches d'avant gardées", evenements=gardes)
    return out, ecartes, sans_image


# ============================================================ 2 ter. Pays de la Loire (offices de tourisme de la région, ODbL)
# 7/12/2026 : fichier quotidien de la Région des Pays de la Loire (data.paysdelaloire.fr, licence ODbL), « Offre touristique :
# fêtes et manifestations ». Une bonne part n'arrive pas dans DATAtourisme (Le Mans : +221 événements, Saumur : +64, Sablé,
# La Flèche, Baugé…). Ni photo ni description : photo du lieu, sinon carte Vivyo. Pas de Vendée dans ce fichier.
PDL_URL = ("https://data.paysdelaloire.fr/api/explore/v2.1/catalog/datasets/"
           "234400034_070-002_offre-touristique-fetes_et_manifestations-rpdl/exports/json")
PDL_SOURCE = "Pays de la Loire (offices de tourisme, ODbL)"
DEPS_PDL = ("44", "49", "53", "72", "85")
PDL_MIN = 500
PDL_CATEGORIES = {"Concert": "concert", "Spectacle": "theatre", "Théâtre": "theatre", "Danse (spectacle)": "theatre",
                  "Cirque": "theatre", "Exposition": "expo", "Cinéma": "cinema", "Festival": "festival",
                  "Manifestation sportive": "sport", "Rallye": "motorsport", "Randonnée": "outdoor", "Conférence": "talks",
                  "Stages-Atelier-Jeux": "workshop", "Contes et lectures": "family", "Brocantes & vide-greniers": "flea",
                  "Foire ou salon": "fair", "Animations de Noël": "fair", "Fêtes populaires": "fair",
                  "Feux d'artifice": "fair", "Visites et sorties à thèmes": "culture", "Sortie nature / environnement": "outdoor"}


def _pdl_seances(granule):
    """« 20/12/2026||23/12/2026||10:30||18:00||||,… » → [(début, fin)] ; une période de plus de 45 jours n'est pas un
    événement (horaires d'un lieu), comme pour DATAtourisme."""
    seances = []
    for periode in str(granule or "").split(",")[:200]:
        p = periode.split("||")
        try:
            d1 = datetime.strptime(p[0].strip(), "%d/%m/%Y")
            d2 = datetime.strptime(p[1].strip(), "%d/%m/%Y") if len(p) > 1 and p[1].strip() else d1
        except Exception:
            continue
        h1 = p[2].strip() if len(p) > 2 and re.fullmatch(r"\d\d:\d\d", p[2].strip()) else None
        h2 = p[3].strip() if len(p) > 3 and re.fullmatch(r"\d\d:\d\d", p[3].strip()) else None
        try:
            debut = datetime.fromisoformat(f"{d1.date().isoformat()}T{h1 or '10:00'}:00")
            fin = datetime.fromisoformat(f"{d2.date().isoformat()}T{h2 or '23:00'}:00")
        except Exception:
            continue
        if (fin - debut).days <= 45:
            seances.append((debut, max(fin, debut), bool(h1)))
    return seances


def pays_de_la_loire(maintenant, horizon):
    # 3 Mo et 3 446 fiches, lus en 3 s le 7/12 : jamais plus de 2 min, 30 Mo ou 8 000 fiches (deuxième avis du 7/12)
    donnees = curl_json(PDL_URL, timeout=60, max_octets=30000000)
    if not isinstance(donnees, list) or len(donnees) < 300:
        raise RuntimeError(f"fichier inattendu ({len(donnees) if isinstance(donnees, list) else type(donnees).__name__})")
    noms = (lire_json(FR / "communes_pdl.json", {}) or {}).get("communes") or {}
    out, ecartes, vus = [], 0, set()
    for x in donnees[:8000]:
        if not isinstance(x, dict):
            continue
        try:
            lat, lon = float(x.get("latitude")), float(x.get("longitude"))
        except Exception:
            continue
        if not (46.2 <= lat <= 48.6 and -2.7 <= lon <= 0.95):       # la région, rien d'autre
            continue
        titre = texte(x.get("nomoffre"), 200)
        if not titre:
            continue
        seances = _pdl_seances(x.get("ouverturegranule"))
        q = choisir_seances([(d, f) for d, f, _ in seances], maintenant, horizon)
        if not q:
            continue
        jours = {d.date() for d, _, _ in seances}
        etendue = (max(f for _, f, _ in seances).date() - min(d for d, _, _ in seances).date()).days + 1
        if etendue > 45 and len(jours) > 0.6 * etendue:
            ecartes += 1      # chaque jour pendant des mois (« Rendez-vous nature en Anjou », 12/08 → 31/12) : des horaires
            continue
        if re.search(r"appel [àa] (participation|candidatures?|b[ée]n[ée]voles|projets?)|recherche (de )?(b[ée]n[ée]voles|exposants)", titre, re.I):
            ecartes += 1
            continue
        rubrique = str(x.get("categorie") or "")
        marche_ordinaire = rubrique == "Marché" and not re.search(
            r"no[ëe]l|cr[ée]ateur|artisan|nocturne|gourmand|producteurs de pays|truffe|f[êe]te|festi|brocante|puces", titre, re.I)
        if pas_une_sortie(titre) or marche_ordinaire or re.search(
                r"^\s*\[?\(?(annul|report)|\bmarch[ée] (hebdomadaire|alimentaire|de produits|du (lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche))", titre, re.I):
            ecartes += 1
            continue
        insee = str(x.get("codeinseecommune") or "")
        commune = texte(noms.get(insee) or x.get("commune"), 60) or ""   # « LA FLECHE » → « La Flèche »
        commune = commune.title() if commune.isupper() else commune
        cle = (re.sub(r"\W+", "", plat(titre)), insee, q[0].date().isoformat())
        if cle in vus:
            continue
        vus.add(cle)
        lieu = next((texte(x.get(k), 120) for k in ("adresse1", "adresse2", "adresse3") if x.get(k) and not re.match(
            r"^\d|^(rue|avenue|av\.|bd|boulevard|place|pl\.|chemin|route|quai|allée|impasse|lieu-dit|cours)\b", str(x.get(k)), re.I)), None)
        site = str(x.get("commweb") or "").strip()
        # le titre ne valide pas le lien (deuxième avis du 7/12) : celui qui dépose la fiche écrit les deux (« Concert
        # Carrefour » + carrefour-gagnez.com) ; 213 liens d'organisateurs sur 922 perdus, l'événement reste
        if not site.startswith("https://") or not (any(be.own_site(nom, site) for nom in (lieu, commune) if nom) or re.match(
                r"https://([a-z0-9-]+\.)*([a-z0-9-]*(tourisme|tourism|mairie|ville|metropole|agglo)[a-z0-9-]*\.fr|[a-z0-9-]+\.gouv\.fr)/", site, re.I)):
            site = None              # un lien vers n'importe quel autre site n'est pas publié (comme DATAtourisme)
        gratuit = True if str(x.get("tarifgratuit") or "").lower() == "oui" else None
        debut, fin, dates = q
        if not dates and not any(h for d, f, h in seances if d == debut):
            dates = "Heure non précisée (voir l'office de tourisme)"
        ident = hashlib.sha1("|".join(cle).encode()).hexdigest()[:16]
        out.append({
            "id": "pdl-" + ident, "title": titre, "category": PDL_CATEGORIES.get(rubrique) or categorie(titre),
            "venue": lieu or commune, "city": commune, "lat": lat, "lon": lon,
            "start": debut.isoformat(), "end": fin.isoformat(), "_images": [], "image": None, "image_credit": None,
            "url": site, "page_url": None, "summary": f"{titre} à {commune}." if commune else titre,
            "price_from": None, "free": gratuit, "hours": dates, "audience": [], "tags": [],
            "source": PDL_SOURCE, "_dep": code_departement(insee or None, str(x.get("codepostal") or "") or None),
        })
    return out, ecartes


# ============================================================ 2 quater. Facebook (relevé fait à la main sur le Mac)
# 7/12/2026 (Dylan : « Relevé Facebook ») : pour les villes sans source ouverte (Nice, Nîmes, Toulon, la Corse…), les
# événements publics relevés en lecture seule puis triés par outils/fb_trier_france.py. Le robot ne lit jamais Facebook :
# seulement ce fichier, et il revérifie chaque fiche (lien de l'événement et rien d'autre, aucune photo).
FB_FILE = FR / "facebook_fr.json"
FB_SOURCE = "Facebook (relevé)"
FB_REFUS_FILE = FR / "facebook_refus.json"      # {"ids": ["fb-123", …]} : retirer une fiche (demande, erreur, annulation)
# n'importe qui crée un événement Facebook avec le titre et l'adresse qu'il veut (deuxième avis du 7/12) : ni contact, ni
# lien, ni paiement, ni fête privée chez quelqu'un, ni accusation contre une personne
FB_INTERDIT = re.compile(
    r"(?<!\d)\d(?:[\s.,_/-]?\d){8,}|@\w{3,}|\w@\w+\.\w|https?://|\bwww\.|"
    r"\b[a-z0-9-]{2,}\.(com|fr|org|net|be|eu|events?|shop|top|ru|io|me|info|link|xyz|app|page|site|club|biz|co)\b|"
    r"\b(lydia|paylib|paypal|whats ?app|telegram|snap(chat)?|iban|virement|digicode|interphone)\b|\binsta(gram)?\s*:|"
    r"anniversaire de|mon anniv|pot de d[ée]part|cr[ée]maill[èe]re|baby ?shower|\bevjf\b|\bevg\b|enterrement de vie|"
    r"open ?bar chez|soir[ée]e chez moi|\bchez moi\b|\bappartement\b|\bappt\b|\b\d+(er|e|ème) [ée]tage\b|"
    r"voleu(r|se)|arnaqueu|\bescroc|balance (ton|ta)\b|p[ée]dophile|connard|salope|\bpute\b", re.I)


def fb_refus():
    # fichier absent : rien à retirer ; fichier abîmé : erreur (sinon toutes les fiches retirées reviendraient en silence)
    f = Path(FB_REFUS_FILE)
    d = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    return {str(i) for i in ((d.get("ids") if isinstance(d, dict) else None) or [])}


def fb_interdit(*textes):
    return any(FB_INTERDIT.search(unicodedata.normalize("NFKC", str(t or ""))) for t in textes)


def facebook_fr(maintenant, horizon):
    d = lire_json(FB_FILE, {})
    out, retires = [], fb_refus()
    for x in ((d.get("events") if isinstance(d, dict) else None) or [])[:6000]:
        try:
            num = re.fullmatch(r"fb-(\d{6,25})", str(x["id"])).group(1)
            debut, fin = datetime.fromisoformat(str(x["start"])), datetime.fromisoformat(str(x["end"]))
            lat, lon = float(x["lat"]), float(x["lon"])
            titre = texte(x["title"], 200)
            if not titre or fin < maintenant or debut > horizon or (fin - debut).days > 45 or pas_une_sortie(titre):
                continue
            if f"fb-{num}" in retires or fb_interdit(x["title"], x.get("venue"), x.get("city"), x.get("summary")):
                continue
            lien = f"https://www.facebook.com/events/{num}/"
            out.append({
                "id": f"fb-{num}", "title": titre, "category": str(x.get("category") or "culture"),
                "venue": texte(x.get("venue"), 120) or texte(x.get("city"), 60), "city": texte(x.get("city"), 60) or "",
                "lat": lat, "lon": lon, "start": debut.isoformat(), "end": fin.isoformat(),
                "_images": [], "image": None, "image_credit": None, "url": lien, "page_url": lien,
                "summary": texte(x.get("summary"), 300) or titre, "price_from": None, "free": None,
                "hours": texte(x.get("hours"), 80), "audience": [], "tags": [], "source": FB_SOURCE,
                "_dep": str(x.get("_dep") or "")[:3] or None,
            })
        except Exception:
            continue
    return out


# ============================================================ 2 quinquies. Rendez-vous réguliers (relevés à la main)
# 14/12/2026 : karaokés, blind tests, jams, stand-up… vérifiés sur le site ou la page officielle du lieu. « weekly:<jour> »
# se déplie avec la fonction belge (build_events.hebdo : « weeks », « until », « pauses ») ; sans « recurrence », une
# date écrite par le lieu. Le fichier est écrit à la main : il est quand même contrôlé fiche par fiche.
RDV_FILE = FR / "rendez_vous.json"
RDV_SOURCE = "Site officiel du lieu"
RDV_MAX = 5000                 # fiches lues au plus (145 le 14/12, 1 316 le 15/12 ; au-delà, signalé dans le rapport)
RDV_ID = re.compile(r"rdv-[a-z0-9-]{3,100}")
# fr/rendez_vous.json est écrit à partir de recherches faites par des IA : un lien n'est publié que s'il mène au site du lieu
# (son nom dans le domaine), à une grande plateforme, ou à un organisateur relu à la main (revue adverse du 14/12, point 7 :
# « https://lachouette-angers.com.example-phish.top/paye » passait, seul « https » était vérifié)
RDV_PLATEFORMES = {"facebook.com", "meetup.com", "instagram.com", "shotgun.live", "helloasso.com", "billetweb.fr",
                   "eventbrite.fr", "eventbrite.com", "eventbrite.be"}
RDV_ORGANISATEURS = {"lechabada.com", "institut-national-musichall.com", "grenobleswing.fr", "mundolingo.org"}   # organisateurs relus le 14/12
# nuit du 15/12 : sites officiels des stations et offices de tourisme de ski, et trois salles au nom de domaine différent
# de leur enseigne (Le PIC à Clermont, BBC à Nancy, Cité musicale de Metz), plus la Ville de Colmar (Le Grillen)
RDV_ORGANISATEURS |= {"courchevel.com", "font-romeu.fr", "superbesse.com", "alpedhuez.com", "avoriaz.com", "cauterets.com",
                      "chamonix.com", "chamrousse.com", "chatel.com", "flaine.com", "la-plagne.com", "laclusaz.com",
                      "lafoliedouce.com", "legrandbornand.com", "les2alpes.com", "lesarcs.com", "lesbelleville.fr",
                      "lesgets.com", "lesorres.com", "megeve-tourisme.fr", "meribel.net", "morzine-avoriaz.com",
                      "pyrenees-ariegeoises.com", "saintlary.com", "sancy.com", "serre-chevalier.com", "tignes.net",
                      "valdisere.com", "vars.com", "pic.life", "bbcnancy.fr", "citemusicale-metz.fr", "colmar.fr"}
# nuit du 15/12, vague 2 : festival de jazz de Briançon, Archipel (Perpignan, salle El Médiator), Camji (Niort, « Moulin du Roc »)
RDV_ORGANISATEURS |= {"altitudejazz.com", "theatredelarchipel.org", "camji.com"}
# 16/12 : offices de tourisme officiels (Côte d'Azur : Auron et Isola 2000 ; Provence Verte : Brignoles)
RDV_ORGANISATEURS |= {"explorenicecotedazur.com", "cotedazurfrance.fr", "la-provence-verte.net"}
# 20/12 : sites officiels de Péronne, Maubeuge, Bastia (office de tourisme) et Bagnols-sur-Cèze
RDV_ORGANISATEURS |= {"ville-peronne.fr", "ville-maubeuge.fr", "bastia-tourisme.com", "bagnolssurceze.fr"}
# 17/12 : office de tourisme de Provins (patinoire, concert de Noël, ateliers de la Grange aux Dîmes)
RDV_ORGANISATEURS |= {"provins.net", "aubenas-vals.com", "sisteron-alpesprovencales.fr", "ajaccio-tourisme.com", "tourisme-centrecorse.corsica", "portivechju.corsica", "pays-saint-flour.fr", "ville-ambert.fr"}   # + 8 sites officiels de la récolte du 17/12 (sancy.com et serre-chevalier.com y étaient déjà)
# 21/12 : offices de tourisme (Nîmes et Gard, Compiègne, Poitiers, Mulhouse), agglomération de Compiègne, Grand Poitiers, villes de Saint-Étienne et Thiers
RDV_ORGANISATEURS |= {"nimes-tourisme.com", "tourismegard.com", "agglo-compiegne.fr", "compiegne-pierrefonds.fr", "visitpoitiers.fr", "grandpoitiers.fr", "tourisme-mulhouse.com", "saint-etienne.fr", "ville-thiers.fr"}
# 22/12 : Ariège Pyrénées Tourisme (Ax-les-Thermes) et Alpes de Haute Provence Tourisme (Digne, Manosque)
RDV_ORGANISATEURS |= {"ariegepyrenees.com", "tourisme-alpes-haute-provence.com"}
# 30/12 (nuit) : sites officiels (villes, offices de tourisme, théâtres publics, clubs) des recherches ville par ville
RDV_ORGANISATEURS |= {"angers-sco.fr", "arpajon91.fr", "bernaynormandie.fr", "cavalairesurmer.fr", "chateauvallon-liberte.fr",
                      "cinema-combourg.fr", "condom.org", "conservatoire-nice.org", "controis-en-sologne.fr", "dourdan.fr",
                      "entrelacs-savoie.fr", "guichenpontrean.fr", "hac.football", "halluin.fr", "isere.fr",
                      "isula.corsica", "joigny-tourisme.com", "lac-annecy.com", "lehavre.fr", "lemalesherbois.fr",
                      "lequai-angers.eu", "lesherbiers.fr", "lorientbretagnesudtourisme.fr", "mairie-larbresle.fr", "mairie-villemur-sur-tarn.fr",
                      "musee-matisse-nice.org", "nice.fr", "nicecarnaval.com", "olc54.fr", "opera-nice.org",
                      "orleansloiretbasket.fr", "paysdefayence.com", "paysdegex-montsjura.com", "pontcharra.fr", "quercycaussadais.fr",
                      "questembert-communaute.fr", "rctoulon.com", "sainte-maxime.fr", "saintjeandemaurienne.fr", "scenenationaledorleans.fr",
                      "scenesetcines.fr", "sortiracombourg.fr", "stade-de-reims.com", "strasbourg.eu", "tdb-cdn.com",
                      "theatre-francis-gag.org", "theatre-francois-ponsard.fr", "theatredespenitents.fr", "thonescoeurdesvallees.com", "tnn.fr",
                      "tns.fr", "toulon.fr", "vallet.fr", "valognes.fr", "ville-ab2s.fr",
                      "ville-albert.fr", "ville-bormes.fr", "ville-castelsarrasin.fr", "ville-chantonnay.fr", "ville-embrun.fr",
                      "ville-gravelines.fr", "ville-laigle.fr", "ville-liffre.bzh", "ville-nangis.fr", "ville-pont-audemer.fr",
                      "ville-romilly-sur-seine.fr", "ville-roussillon-isere.fr", "ville-tergnier.fr", "ville-terrasson.fr"}
# 30/12 (nuit 5 h, France) : offices de tourisme dont l'agenda officiel a été relu ville par ville
RDV_ORGANISATEURS |= {"saint-nazaire-tourisme.com", "antibesjuanlespins.com", "versailles-tourisme.com", "perpignan.fr"}


def hote_propre(url):
    """Le nom de domaine (minuscules) d'un lien https propre : sans identifiant, sans port inhabituel, jamais une adresse IP."""
    try:
        u = urlsplit(str(url or ""))
        h, port = (u.hostname or "").lower(), u.port
    except ValueError:
        return None
    if u.scheme != "https" or u.username or u.password or port not in (None, 443) or len(str(url)) > 500 \
            or re.search(r"[\s\"'<>\\]", str(url)) \
            or not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,63}", h):
        return None
    return h


def meme_site(url, site):
    """Le lien est-il sur le domaine de « site » (sous-domaines compris : billetterie.lecargo.fr pour lecargo.fr) ?"""
    h, base = hote_propre(url), hote_propre(site)
    if not h or not base:
        return False
    base = base[4:] if base.startswith("www.") else base
    return h == base or h.endswith("." + base)


# revue de sécurité du 15/12 (nuit) : « nom du lieu dans le domaine » acceptait n'importe quelle extension
# (« lachouette-gratuit.top/paye » pour La Chouette, « comedy.xyz » pour un comedy club) et les domaines en punycode
# (sosies visuels) ; une plateforme acceptait aussi ses redirecteurs (« l.facebook.com/l.php?u=… »)
RDV_EXTENSIONS = {"fr", "com", "org", "net", "eu", "info", "coop", "bar", "pub", "corsica", "bzh", "paris", "alsace", "camp",
                  "life", "live", "art", "club", "be", "ch", "lu", "de", "es", "it", "mc",
                  "brussels", "gent", "vlaanderen", "nl"}         # la Belgique relit ses rendez-vous avec la même règle (tests/tester_hebdo.py)


def rdv_lien_ok(url, venue):
    h = hote_propre(url)
    if not h:
        return False
    labels = h.split(".")
    if any(x.startswith("xn--") for x in labels):
        return False
    racine = ".".join(labels[-2:])
    if racine in RDV_PLATEFORMES:
        return h in (racine, "www." + racine)
    if racine in RDV_ORGANISATEURS:
        return True
    if labels[-1] not in RDV_EXTENSIONS:
        return False
    nom = re.sub(r"[^a-z0-9]", "", labels[-2])
    mots = [w for w in re.findall(r"[a-z0-9]+", plat(venue)) if len(w) >= 4]
    compact = re.sub(r"[^a-z0-9]", "", plat(venue))
    return len(nom) >= 4 and (any(w in nom for w in mots) or bool(compact) and (compact in nom or nom in compact))


# revue de sécurité du 15/12 (nuit) : 8 séances de Malraux (Chambéry) avaient la position de la place François-Mitterrand de
# La Roche-sur-Yon (géocodage sur le seul nom de rue) et seraient sorties en Vendée. Une position loin du département de son
# code postal, ou loin de la ville ouverte qui porte le nom de sa « city », est une erreur : la fiche est sautée.
RDV_ECART_DEP_KM = 150         # du centre du département (pondéré par la population) au bout du plus grand : ~120 km
RDV_ECART_VILLE_KM = 25        # stations de ski comprises (centre de station : 6 km au plus, 15/12)


def rdv_position_ok(s, lat, lon, vs, deps):
    cp = re.search(r"\b\d{5}\b", str(s.get("address") or ""))
    dep = deps.get(code_departement(cp=cp.group(0))) if cp else None
    if dep and km(lat, lon, float(dep["lat"]), float(dep["lon"])) > RDV_ECART_DEP_KM:
        return False
    nom = plat(s.get("city"))
    memes = [v for v in vs if nom and plat(v["nom"]) == nom]
    return not memes or min(km(lat, lon, v["lat"], v["lon"]) for v in memes) <= RDV_ECART_VILLE_KM


def rendez_vous_fr(maintenant, horizon):
    """Les séances à venir des rendez-vous de fr/rendez_vous.json. Une fiche cassée est sautée seule ; un fichier présent
    mais illisible lève une erreur (ses rendez-vous du passage précédent restent alors en place)."""
    if not RDV_FILE.exists():
        return []
    d = json.loads(RDV_FILE.read_text(encoding="utf-8"))
    fiches = d.get("events") if isinstance(d, dict) else None
    if not isinstance(fiches, list):
        raise ValueError("rendez_vous.json sans liste « events »")
    if len(fiches) > RDV_MAX:
        note("Rendez-vous réguliers : fiches au-delà de RDV_MAX, ignorées", ok=False, evenements=len(fiches) - RDV_MAX)
    vs = villes()
    deps = {str(x["code"]): x for x in departements() if isinstance(x.get("lat"), (int, float)) and isinstance(x.get("lon"), (int, float))}
    out, vus = [], set()
    aujourd_hui, be.TODAY = be.TODAY, maintenant.date()      # hebdo compte les semaines à partir d'aujourd'hui (Paris)
    try:
        for x in fiches[:RDV_MAX]:
            try:
                if not isinstance(x, dict) or not RDV_ID.fullmatch(str(x.get("id"))):
                    continue
                rec = str(x.get("recurrence") or "")
                if rec:
                    if not rec.startswith("weekly:") or rec[7:] not in be.JOURS_SEMAINE:
                        continue
                    seances = be.hebdo(x, be.JOURS_SEMAINE.index(rec[7:]))
                else:
                    seances = [x]
                for s in seances:
                    debut, fin = datetime.fromisoformat(str(s["start"])), datetime.fromisoformat(str(s["end"]))
                    if debut.tzinfo or fin.tzinfo or fin < maintenant or debut > horizon or not debut <= fin <= debut + timedelta(hours=24):
                        continue
                    lat, lon = float(s["lat"]), float(s["lon"])
                    titre = texte(s.get("title"), 200)
                    if not titre or s["id"] in vus or pas_une_sortie(titre) or not rdv_lien_ok(s.get("url"), s.get("venue")) \
                            or not rdv_position_ok(s, lat, lon, vs, deps):
                        continue
                    page = s.get("page_url") if rdv_lien_ok(s.get("page_url"), s.get("venue")) else s.get("url")
                    vus.add(s["id"])
                    cp = re.search(r"\b\d{5}\b", str(s.get("address") or ""))
                    prix = s.get("price_from")
                    out.append({
                        "id": s["id"], "title": titre,
                        "category": s.get("category") if s.get("category") in CATEGORIES else "culture",
                        "venue": texte(s.get("venue"), 120) or texte(s.get("city"), 60), "city": texte(s.get("city"), 60),
                        "lat": lat, "lon": lon, "start": debut.isoformat(timespec="seconds"), "end": fin.isoformat(timespec="seconds"),
                        "_images": [], "image": None, "image_credit": None, "url": s.get("url"), "page_url": page,
                        "summary": texte(s.get("summary"), 300) or titre,
                        "price_from": float(prix) if isinstance(prix, (int, float)) and not isinstance(prix, bool) else None,
                        "free": s.get("free") if isinstance(s.get("free"), bool) else None,
                        "price_note": texte(s.get("price_note"), 80) or None, "hours": texte(s.get("hours"), 80) or None,
                        "address": texte(s.get("address"), 160) or None,
                        "audience": ["young"], "tags": [t for t in (s.get("tags") or []) if isinstance(t, str)][:4],
                        "source": RDV_SOURCE, "_dep": code_departement(cp=cp.group(0)) if cp else None,
                    })
            except Exception:
                continue
    finally:
        be.TODAY = aujourd_hui
    return out


# Agendas WordPress (« The Events Calendar ») de salles et bars : lus sans IA ni frais par la fonction belge. Aucune de ces
# API ne donne de coordonnées (14/12) : chaque agenda a la position fixe de son lieu (seulement des agendas d'un seul lieu).
WP_FR_FILE = FR / "agendas_wordpress.json"


def _en_france(pos):
    try:
        return 41 <= float(pos[0]) <= 51.2 and -5.5 <= float(pos[1]) <= 9.7
    except (TypeError, ValueError, IndexError, OverflowError):
        return False


WP_FR_DUREE_MAX = timedelta(days=3)   # une soirée, un week-end de festival : jamais une « date » affichée deux mois de suite


def agendas_wordpress_fr_config():
    """Les agendas valables de fr/agendas_wordpress.json : https, en France, près d'une ville ouverte."""
    return [s for s in (lire_json(WP_FR_FILE, {}).get("agendas") or []) if isinstance(s, dict) and s.get("enabled", True)
            and hote_propre(s.get("url")) and _en_france((s.get("lat"), s.get("lon")))
            and villes_dans_le_rayon(float(s["lat"]), float(s["lon"]), villes())]      # Liège passe le cadre de la France


def agendas_wordpress_fr(maintenant, horizon):
    """(événements, agendas en panne : leur fiche de config). Un agenda en panne garde ses dates du passage précédent
    (ecrire_zone), seulement dans les villes autour de son lieu.
    Chaque agenda n'a qu'UN lieu (revue adverse du 14/12, point 1 : un site piraté publiait une « soirée gratuite » à la
    Halle Tony Garnier de Lyon depuis l'agenda d'un bar de Dijon, avec un lien de paiement) : la salle, la ville et la
    position sont celles de la config ; une date que le site place à plus de 2 km de SON lieu, ou dans une autre salle
    sans position (sauf ses salles intérieures, « salles » dans la config), est jetée ; les liens restent sur le domaine du site ; une date dure 3 jours au plus."""
    cfg = agendas_wordpress_fr_config()
    par_nom = {s["name"]: s for s in cfg}
    avant = len(be.REPORT)
    evs = be.wordpress_agendas(sources=cfg, dans_le_pays=_en_france,
                               situer=lambda s, lieu, ville: (float(s["lat"]), float(s["lon"])))
    pannes = [par_nom[r["source"]] for r in be.REPORT[avant:] if not r.get("ok") and r.get("source") in par_nom]
    out, ailleurs = [], 0
    for e in evs:
        try:
            s = par_nom[e["source"]]
            lat, lon = float(s["lat"]), float(s["lon"])
            debut, fin = datetime.fromisoformat(e["start"]), datetime.fromisoformat(e["end"])
            pos_du_site = (float(e["lat"]), float(e["lon"])) != (lat, lon)
            salle_ok = plat(e.get("venue")) == plat(s["venue"]) or _mots_proches(e.get("venue") or "", s["venue"]) \
                or any(isinstance(x, str) and len(x) >= 4 and plat(x) in plat(e.get("venue")) for x in s.get("salles") or [])
            if km(float(e["lat"]), float(e["lon"]), lat, lon) > 2 or not (salle_ok or pos_du_site):
                ailleurs += 1
                continue
            mots = " ".join(e.get("tags") or [])
            if fin < maintenant or debut > horizon or fin - debut > WP_FR_DUREE_MAX \
                    or pas_une_sortie(e["title"], mots=e.get("tags") or ()) or ENFANTS.search(f"{e['title']} {mots}"):
                continue
            page = e.get("page_url") if meme_site(e.get("page_url"), s["url"]) else s["url"]
            lien = e.get("url") if meme_site(e.get("url"), s["url"]) else page
            image = e.get("image")
            out.append({**e, "title": texte(e["title"], 200), "venue": texte(s["venue"], 120), "city": texte(s["city"], 60),
                        "lat": lat, "lon": lon, "url": lien, "page_url": page,
                        "address": texte(s.get("address"), 160) or None,
                        "_images": [image] if image else [], "image": None,
                        "image_credit": None, "hours": None, "audience": [], "_dep": str(s.get("dep") or "") or None})
        except Exception:
            continue
    if ailleurs:
        note("Agendas WordPress : dates hors du lieu de l'agenda, jetées", ok=False, evenements=ailleurs)
    return out, pannes


# Agendas HTML de salles lus par l'IA (14/12/2026) : même lecture et mêmes garde-fous que les agendas belges
# (build_events.agendas_ia : une lecture par jour, plafond d'appels, salle/ville/position de la config, liens du site).
AGENDAS_IA_FILE = FR / "agendas_ia.json"
AGENDAS_IA_CACHE = FR / "cache" / "agendas_ia.json"   # enregistré avec fr/ par update-fr.yml
AGENDAS_IA_PLAFOND = 18        # appels à l'IA par jour au plus (17 agendas, un appel chacun) : 0,18 $ par jour dans le pire cas
AGENDAS_IA_SECONDES = 6 * 60   # plus de nouvelle lecture après 6 min dans cette étape (≈ 3 min d'habitude)


_NOMS_AGENDAS_IA = None


def noms_agendas_ia():
    """Noms de tous les agendas de fr/agendas_ia.json (ouverts ou non) : leurs dates, même reprises du fichier d'avant,
    ne remplacent jamais celles d'une autre source (ecrire_zone)."""
    global _NOMS_AGENDAS_IA
    if _NOMS_AGENDAS_IA is None:
        try:
            _NOMS_AGENDAS_IA = frozenset(str(s["name"]) for s in (lire_json(AGENDAS_IA_FILE, {}).get("agendas") or [])
                                         if isinstance(s, dict) and s.get("name"))
        except Exception:
            _NOMS_AGENDAS_IA = frozenset()
    return _NOMS_AGENDAS_IA


def agendas_ia_fr_config():
    """Les agendas valables de fr/agendas_ia.json : https, en France, près d'une ville ouverte."""
    return [s for s in (lire_json(AGENDAS_IA_FILE, {}).get("agendas") or []) if be.agenda_ia_valable(s)
            and s.get("enabled", True) and hote_propre(s.get("url")) and _en_france((s.get("lat"), s.get("lon")))
            and villes_dans_le_rayon(float(s["lat"]), float(s["lon"]), villes())]


def agendas_ia_fr(maintenant, horizon, rdv=()):
    """Les dates des agendas lus par l'IA, au format du robot France. Sans clé ANTHROPIC_API_KEY, aucune page n'est lue
    (la dernière lecture de 4 jours au plus est reprise). Une date qu'un rendez-vous vérifié publie déjà (même salle, même
    soir) est sautée."""
    cfg = agendas_ia_fr_config()
    cache = lire_json(AGENDAS_IA_CACHE, {})
    cache = cache if isinstance(cache, dict) else {}
    evs, lignes = be.agendas_ia(cfg, cache, lambda: ecrire_json(AGENDAS_IA_CACHE, cache, indent=0, trie=True),
                                plafond=AGENDAS_IA_PLAFOND, a_lire=lambda s, i: True, secondes=AGENDAS_IA_SECONDES,
                                fini=lambda: ecoule(FIN_SOURCES + 6 * 60), cle=bool(os.environ.get("ANTHROPIC_API_KEY")),
                                aujourd_hui=maintenant.date())
    par_nom = {s["name"]: s for s in cfg}
    out, deja = [], 0
    for e in evs:
        try:
            s = par_nom[e["source"]]
            debut, fin = datetime.fromisoformat(e["start"]), datetime.fromisoformat(e["end"])
            mots = e.get("tags") or ()
            if fin < maintenant or debut > horizon or pas_une_sortie(e["title"], mots=mots) \
                    or ENFANTS.search(f"{e['title']} {' '.join(mots)}"):
                continue
            if any(be.meme_soiree(e, r) for r in rdv):
                deja += 1
                continue
            image = e.get("image")
            out.append({**e, "title": texte(e["title"], 200), "venue": texte(e["venue"], 120), "city": texte(s["city"], 60),
                        "summary": texte(e.get("summary"), 300) or texte(e["title"], 200),
                        "_images": [image] if image else [], "image": None, "image_credit": None, "hours": None,
                        "_dep": str(s.get("dep") or "") or None})
        except Exception:
            continue
    return out, lignes, deja


def _mots_proches(a, b):
    ta, tb = be._plain_tokens(a), be._plain_tokens(b)
    return bool(ta and tb) and len(ta & tb) / min(len(ta), len(tb)) >= 0.5


def rdv_deja_publie(e, liste):
    """La même soirée vient déjà d'une autre source (Que faire à Paris, OpenAgenda…) : même jour, même salle (moins de
    150 m) et titre proche, ou le même événement au sens de build_events._same_event."""
    for o in liste:
        try:
            if str(o.get("source", "")) == RDV_SOURCE or str(o["start"])[:10] != e["start"][:10]:
                continue
            if be._same_event(e, o) or (km(e["lat"], e["lon"], float(o["lat"]), float(o["lon"])) < 0.15
                                        and _mots_proches(e["title"], o["title"])):
                return True
        except Exception:
            continue
    return False


# ============================================================ 3. Ticketmaster (clé gardée côté robot, jamais dans l'app)
TM_PAS = 0.25                  # au plus 4 départs de requêtes par seconde (limite de Ticketmaster : 5)
_tm_dernier = [0.0]
TM_MAX_REQUETES = 1500         # par passage (~800 attendues) : le quota du jour (5 000) est partagé avec la Belgique
_tm_envois = [0]               # chaque essai envoyé compte dans ce quota


def _tm_demande(url):
    """Une requête Ticketmaster : (données, None) ou (None, cause). La cause est toujours un mot à nous : le texte de
    Ticketmaster peut contenir la clé (« Identifier : … ») et le rapport du robot est public."""
    cause = "autre refus"
    for essai in range(3):
        attente = _tm_dernier[0] + TM_PAS - time.time()
        if attente > 0:
            time.sleep(attente)
        _tm_dernier[0] = time.time()
        _tm_envois[0] += 1
        raw = subprocess.run(["curl", "-s", "--max-time", "20", url], capture_output=True, text=True, errors="replace").stdout
        try:
            data = json.loads(raw)
            faute = str((data.get("fault") or {}).get("faultstring") or "; ".join(
                str(e.get("detail") or e.get("code") or "") for e in data.get("errors") or [])).lower()
        except Exception:
            cause = "réponse illisible"
        else:
            if not faute:
                return data, None
            if "quota" in faute:
                return None, "quota du jour atteint"          # inutile d'insister, et la Belgique a la même clé
            if "spike" not in faute and "rate limit" not in faute:
                return None, "autre refus"
            cause = "trop de demandes"
        if essai < 2:
            time.sleep((1, 3)[essai])
    return None, cause


def _tm_page(data):
    """(spectacles, nombre de pages) d'une réponse, quelle que soit sa forme : une réponse bizarre pour une ville ne doit
    pas faire tomber Ticketmaster pour toute la France."""
    emb, page = data.get("_embedded"), data.get("page")
    items = emb.get("events") if isinstance(emb, dict) else None
    try:
        pages = int(page.get("totalPages") or 1)
    except Exception:
        pages = 1
    return [it for it in items if isinstance(it, dict)] if isinstance(items, list) else [], pages


def _tm_voulu(it):
    """Comme le filtre « classificationName » de Ticketmaster : un des niveaux du classement est dans notre liste."""
    voulus = {s.lower() for s in be.TM_SEGMENTS}
    return any(isinstance(c, dict) and any(isinstance(c.get(k), dict) and str(c[k].get("name") or "").lower() in voulus
                                           for k in ("segment", "genre", "subGenre", "type", "subType"))
               for c in (it["classifications"] if isinstance(it.get("classifications"), list) else []))


def ticketmaster_fr(vs, maintenant, horizon):
    """(événements, bilan) ; bilan = villes pas lues en entier (« ratees »), nombre de requêtes et causes des échecs.
    8/12 : quatre requêtes par ville (~1 600 par passage) frôlaient les 12 minutes de lecture et, avec plusieurs passages le
    même jour, le quota du jour (5 000) : des villes perdaient leurs spectacles. Une seule requête suffit quand une ville a
    200 résultats au plus."""
    key = (os.environ.get("TICKETMASTER_KEY") or "").strip()
    if not key:
        raise RuntimeError("TICKETMASTER_KEY absente (normal sur le Mac : la clé ne vit que dans GitHub)")
    found, causes, ratees, vus, compte = {}, {}, set(), set(), {"requetes": 0, "reponses": 0}
    _tm_envois[0] = 0
    fin_iso = (maintenant + timedelta(days=HORIZON_JOURS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    stop = None
    # un jour dans un sens, un jour dans l'autre : si le temps manquait, ce ne seraient pas toujours les mêmes villes
    for v in (list(vs) if maintenant.toordinal() % 2 == 0 else list(vs)[::-1]):
        if not stop and ecoule(FIN_SOURCES):
            stop = "temps écoulé"
        if not stop and max(compte["requetes"], _tm_envois[0]) >= TM_MAX_REQUETES:
            stop = "plafond de requêtes"
        if stop:
            ratees.add(v["slug"])
            causes[stop] = causes.get(stop, 0) + 1
            continue
        base = ("https://app.ticketmaster.com/discovery/v2/events.json?apikey=" + quote(key) +
                f"&latlong={v['lat']},{v['lon']}&radius={int(v.get('rayon_evenements_km', 15))}&unit=km&countryCode=FR"
                f"&size=200&sort=date,asc&locale=*&endDateTime={fin_iso}")

        def lire(suite):
            # aussi entre deux requêtes d'une grande ville : ni le temps ni le plafond ne sont dépassés
            if ecoule(FIN_SOURCES):
                data, cause = None, "temps écoulé"
            elif max(compte["requetes"], _tm_envois[0]) >= TM_MAX_REQUETES:
                data, cause = None, "plafond de requêtes"
            else:
                data, cause = _tm_demande(base + suite)
                compte["requetes"] += 1
            if cause:
                causes[cause] = causes.get(cause, 0) + 1
                ratees.add(v["slug"])
            else:
                compte["reponses"] += 1
            return data, cause

        items, arret = [], ("quota du jour atteint", "temps écoulé", "plafond de requêtes")
        data, cause = lire("&page=0")
        premiers, pages = _tm_page(data) if data is not None else ([], 0)
        if data is not None and pages <= 1:
            items = [it for it in premiers if _tm_voulu(it)]
        elif data is not None:                       # grande ville : genre par genre (Paris : plus de 200 par genre)
            for seg in be.TM_SEGMENTS:
                for page in range(3):
                    data, cause = lire(f"&page={page}&classificationName={quote(seg)}")
                    if data is None:
                        break
                    suite, pages = _tm_page(data)
                    items += suite
                    if page + 1 >= pages:
                        break
                if cause in arret:
                    break
        if cause in arret:
            stop = cause
        for it in items:
            vus.add("tm-" + str(it.get("id", ""))[:60])     # vu aujourd'hui, même écarté (annulé…) : jamais repris d'hier
            try:
                ev = _tm_evenement(it, v, maintenant)
            except Exception:
                continue
            if not ev:
                continue
            k = (re.sub(r"\W+", "", plat(ev["title"])), plat(ev["venue"]))
            if k in found:                           # même spectacle sur plusieurs dates : une fiche, « jusqu'au » la dernière
                first = found[k]
                if ev["start"] < first["start"]:
                    ev["end"] = max(first["end"], ev["end"])
                    found[k] = ev
                else:
                    first["end"] = max(first["end"], ev["end"])
            else:
                found[k] = ev
    if causes and not compte["reponses"]:
        raise RuntimeError("Ticketmaster refuse toutes les requêtes : " + ", ".join(sorted(causes)))
    return list(found.values()), {"ratees": ratees, "vus": vus, "requetes": max(compte["requetes"], _tm_envois[0]),
                                  "causes": causes}


def reprendre_tm(v, frais, villes_lues, refusees, maintenant, vus=frozenset()):
    """Pour une ville pas lue en entier : ses spectacles Ticketmaster du passage précédent, à venir, qu'aucune ville lue ne
    couvre (une ville lue les aurait retrouvés). Sans cela, ils disparaissaient jusqu'au passage suivant."""
    cle = lambda e: (re.sub(r"\W+", "", plat(e.get("title"))), plat(e.get("venue")))
    ids, cles = {e["id"] for e in frais} | set(vus), {cle(e) for e in frais}
    sans_affiche = _titres_sans_affiche()
    out = []
    for e in lire_json(FR / "villes" / v["slug"] / "events.json", {}).get("events", []):
        try:
            lat, lon = float(e["lat"]), float(e["lon"])
            if (e["source"] != "Ticketmaster" or str(e["end"]) < maintenant.isoformat() or pas_une_sortie(e["title"])
                    or e["id"] in ids or cle(e) in cles
                    or km(v["lat"], v["lon"], lat, lon) > v.get("rayon_evenements_km", 15)
                    or villes_dans_le_rayon(lat, lon, villes_lues)):
                continue
        except Exception:
            continue
        if e.get("image") and (cle_image(e["image"]) in refusees or (not e.get("image_lieu") and (
                BANQUE_IMAGES.search(e.get("image_credit") or "") or (sans_affiche and sans_affiche.search(plat(e["title"])))))):
            e = {**e, "image": None, "image_credit": None}
        out.append(e)
    return out


def _tm_evenement(it, ville, maintenant):
    try:
        venue = it["_embedded"]["venues"][0]
        la, lo = float(venue["location"]["latitude"]), float(venue["location"]["longitude"])
        start = it["dates"]["start"].get("dateTime") or (it["dates"]["start"]["localDate"] + "T20:00:00Z")
        sd = heure_locale(start)
    except Exception:
        return None
    if sd < maintenant - timedelta(hours=6) or (it.get("dates", {}).get("status", {}).get("code") in ("cancelled", "postponed")):
        return None
    titre = texte(it.get("name"), 200)
    parts = re.split(r"\s*\|\s*(?=be.at\b|premium\b|vip\b|hospitality\b|pack\b|forfait\b)", titre, maxsplit=1, flags=re.I)
    titre, forfait = parts[0].strip(), len(parts) > 1
    base = titre.split(" - ")[0].strip() or titre
    if not base or pas_une_sortie(base):
        return None
    cl = (it.get("classifications") or [{}])[0]
    imgs = [i for i in it.get("images") or [] if isinstance(i, dict)]
    if forfait:
        imgs = []                    # photo d'un salon VIP, la même pour tous les concerts (relecture belge du 30/11)
    if not imgs:
        atts = [a for a in (it.get("_embedded") or {}).get("attractions") or [] if isinstance(a, dict)] or [{}]
        artiste = next((a for a in atts if be._plain_tokens(a.get("name") or "") & be._plain_tokens(base)), atts[0])
        imgs = [i for i in artiste.get("images") or [] if isinstance(i, dict)]
    imgs = sorted(imgs, key=lambda i: -(i.get("width") or 0))
    images = [i["url"] for i in imgs if i.get("ratio") == "16_9" and (i.get("width") or 0) >= 640] + \
             [i["url"] for i in imgs if (i.get("width") or 0) >= 640]
    prix = [p["min"] for p in it.get("priceRanges") or [] if isinstance(p, dict) and isinstance(p.get("min"), (int, float))]
    return {
        "id": "tm-" + str(it.get("id", ""))[:60], "title": base,
        "category": be._tm_category((cl.get("segment") or {}).get("name", ""), (cl.get("genre") or {}).get("name", "")),
        "venue": texte(venue.get("name"), 120) or ville["nom"],
        "city": texte((venue.get("city") or {}).get("name"), 60) or ville["nom"], "lat": la, "lon": lo,
        "start": sd.isoformat(), "end": sd.isoformat(),
        "_images": list(dict.fromkeys(u for u in images if isinstance(u, str)))[:3], "image": None, "image_credit": None,
        "url": it.get("url") if re.match(r"https://(www\.)?(ticketmaster\.(fr|com|be|nl|de|co\.uk)|livenation\.fr)/", str(it.get("url") or "")) else None,
        "page_url": None,
        "summary": texte(it.get("info") or it.get("pleaseNote") or f"{base} à {ville['nom']}, {texte(venue.get('name'), 80)}.", 300),
        "price_from": min(prix) if prix else None, "free": None, "hours": None, "audience": [], "tags": [],
        "source": "Ticketmaster",
    }


# ============================================================ images (règle n° 1 de Dylan)
# Adresse « signée » (clé, jeton, signature ou date d'expiration dans l'adresse : X-Amz-Signature, secret=, token=…) :
# jamais gardée, ni dans un fichier ni en mémoire. Elle expire (la photo disparaîtrait de l'app) et GitHub refuse
# d'enregistrer ce qui ressemble à une clé (envoi bloqué le 1/12 par la photo d'un théâtre et une image d'AssoConnect).
URL_SIGNEE = re.compile(r"[?&;#](secret|token|access_?token|sig|signature|x-amz-[a-z-]+|awsaccesskeyid|api_?key|key|auth|"
                        r"expires|policy|key-pair-id|credential|password|pwd)=", re.I)
_cache_images = {u: v for u, v in lire_json(CACHE_IMAGES, {}).items() if not URL_SIGNEE.search(u)}


def _ips_publiques(hote):
    """Les adresses IP d'un nom de domaine, si TOUTES sont sur Internet (jamais la machine du robot ni son réseau)."""
    import ipaddress, socket
    try:
        ips = [i[4][0].split("%")[0] for i in socket.getaddrinfo(hote, 443, proto=socket.IPPROTO_TCP)]
        return ips if ips and all(ipaddress.ip_address(ip).is_global for ip in ips) else None
    except (OSError, ValueError, UnicodeError):
        return None


def telecharger_sur(url, n, plage=False, timeout=20, sauts=3, trace=None):
    """(code HTTP, premiers octets, en-têtes) d'une adresse https, sans jamais atteindre le réseau interne :
    chaque redirection est suivie à la main et revérifiée, l'adresse IP contrôlée est figée (--resolve) pour que le nom
    de domaine ne puisse pas changer d'adresse entre le contrôle et la lecture, et « [1-999] » n'est jamais développé (-g).
    Revue de sécurité du 1/12/2026 (deuxième avis)."""
    from urllib.parse import urljoin, urlsplit
    for _ in range(sauts + 1):
        if isinstance(url, str) and re.match(r"https?://[^/?#]+$", url.strip()):
            url = url.strip() + "/"          # « https://arkose.com » (redirection sans chemin)
        url = be._adresse_https(url)
        if not url or re.search(r"[\[\]{}]", url):
            return "adresse refusée", b"", ""
        if trace is not None:
            trace.append(url)               # les adresses vraiment visitées (salles_sport.py : où mène une redirection)
        hote = urlsplit(url).hostname
        ips = _ips_publiques(hote)
        if not ips:
            return "hôte refusé", b"", ""
        ip = ips[0] if ":" not in ips[0] else f"[{ips[0]}]"
        with tempfile.NamedTemporaryFile() as h:
            try:
                p = subprocess.Popen(["curl", "-sg", "--proto", "=https", "--connect-timeout", "5", "--max-time", str(timeout),
                                      "--resolve", f"{hote}:443:{ip}", "-D", h.name, "--compressed"]
                                     + (["-r", f"0-{n - 1}"] if plage else [])
                                     + ["-A", "Mozilla/5.0 (compatible; VivyoBot/1.0; +https://vivyo.app)", "--", url],
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                body = p.stdout.read(n)
                p.kill()
                p.communicate(timeout=30)
                entetes = Path(h.name).read_text(errors="ignore")
            except Exception:
                return "000", b"", ""
        statuts = re.findall(r"(?m)^HTTP/[0-9.]+\s+(\d{3})", entetes)
        code = statuts[-1] if statuts else "000"
        lieu = re.findall(r"(?im)^location:\s*(\S+)", entetes)
        if code in ("301", "302", "303", "307", "308") and lieu:
            url = urljoin(url, lieu[-1].strip())
            continue
        return code, body, entetes
    return "trop de redirections", b"", ""


def page_sure(url, n=3_000_000):
    """Le texte d'une page web (site d'un lieu), lu sans risque pour le réseau interne ; "" si impossible."""
    code, body, _ = telecharger_sur(url, n, timeout=15)
    return body.decode("utf-8", "ignore") if code == "200" else ""


def _entete(url, n=196_608):
    """(code HTTP, premiers octets, taille totale ou None) d'une image en https, sans la télécharger en entier."""
    code, body, entetes = telecharger_sur(url, n, plage=True)
    total = None
    m = re.findall(r"(?im)^content-range:\s*bytes\s+\d+-\d+/(\d+)", entetes)
    if m:
        total = int(m[-1])
    else:
        m = re.findall(r"(?im)^content-length:\s*(\d+)", entetes)
        if m and code == "200":
            total = int(m[-1])
    return code, body, total


def verifier_image(url):
    """{"ok": bool, "w", "h", "raison", "jour"} : ce que l'app fera de cette image. Gardé 14 jours (refus : 3 jours)."""
    if URL_SIGNEE.search(url):
        return {"ok": False, "raison": "adresse signée", "jour": date.today().isoformat()}   # jamais mise en mémoire
    v = _cache_images.get(url)
    aujourd_hui = date.today().isoformat()
    if isinstance(v, dict) and v.get("jour", "") >= (date.today() - timedelta(days=14 if v.get("ok") else 3)).isoformat():
        return v
    code, body, total = _entete(url)
    if code not in ("200", "206") or not body:
        v = {"ok": False, "raison": f"HTTP {code}", "jour": aujourd_hui}
        # 3/12 : un refus passager (trop de demandes, serveur en panne, délai dépassé) n'est pas gardé en mémoire ; sinon
        # Wikimedia, qui freine un moment, retirait pour 3 jours des photos bonnes et déjà relues
        if code in ("429", "000", "") or str(code).startswith("5"):
            v["passager"] = True
            return v
    else:
        ok, d = be.image_valable(body, total)
        v = {"ok": True, "w": d[1], "h": d[2], "jour": aujourd_hui} if ok else {"ok": False, "raison": d, "jour": aujourd_hui}
    _cache_images[url] = v
    return v


# « raw.githubusercontent.com/…/events-feed/main/fr/../../autre/depot/x.png » passerait la liste ci-dessous : refusé
CHEMIN_PIEGE = re.compile(r"/\.\.?(/|$)|%2e|%2f|//|\\\\", re.I)
HOTES_IMAGES = re.compile(r"^https://([a-z0-9-]+\.)*(img\.openagenda\.com|cdn\.openagenda\.com|cibul\.s3\.amazonaws\.com|"
                          r"cdn\.paris\.fr|static\.apidae-tourisme\.com|[a-z0-9-]+\.media\.tourinsoft\.eu|"
                          r"opendata\.tourisme-alsace\.info|opendata\.sitlor\.fr|[a-z0-9-]+\.decibelles-data\.media|"
                          # 9/12 : les serveurs d'images d'autres offices de tourisme de DATAtourisme (Pyrénées-Orientales,
                          # Tourism System). Relecture de toutes leurs images le 9/12 : Aveyron (medias.hit.enaveyron.fr, 49 %
                          # refusées) et Constellation (cnstlltn.com, 40 %) donnent trop d'affiches de texte, de logos et de
                          # clipart : pas autorisés ; Pyrénées-Orientales 19 %, Tourism System 31 %, refus notés un par un
                          r"cdt[0-9]{2,3}\.tourinsoft\.com|medias\.tourism-system\.com|"
                          r"s1\.ticketm\.net|media\.ticketmaster\.[a-z.]+|upload\.wikimedia\.org|thumb\.wikimedia\.org)/|"
                          r"^https://raw\.githubusercontent\.com/dylanlebegue35/events-feed/main/(fr|posters|photos_lieux)/", re.I)
IMG_PAR_DEFAUT = re.compile(r"/(?:[^/?#]*[-_])?(?:default|placeholder|fallback|logo|og[-_]?image|share|sharing|social)"
                            r"(?:[-_][^/?#]*)?\.(?:jpe?g|png|webp)", re.I)


def _titres_sans_affiche():
    """fr/images_refusees.json, « titres » : débuts de titres dont l'image n'est jamais la vraie affiche (relecture à l'œil)."""
    t = lire_json(REFUS_FILE, {}).get("titres", []) if REFUS_FILE.exists() else []
    t = [re.escape(plat(x)) for x in t if isinstance(x, str) and 2 < len(x) < 120]
    return re.compile("^(" + "|".join(t) + ")") if t else None


def cle_image(u):
    """La même image sous ses différentes tailles (OpenAgenda : « .full.image. », « .base.image. ») : un refus vaut pour toutes."""
    u = re.sub(r"\.(full|base|thumb)\.image\.", ".image.", str(u or ""))
    u = re.sub(r"^(https?://[^/?]+\.media\.tourinsoft\.eu/[^?]+)\?width=1200$", r"\1", u)
    return re.sub(r"^(https?://medias\.hit\.enaveyron\.fr/fiches/\d+/images/[\w-]+/)\d{3,4}\.webp$", r"\g<1>taille.webp", u)


def choisir_images(evenements, refusees):
    """Pour chaque événement : sa propre affiche si l'app peut l'afficher (500 px au moins, vraie image, pas trop lourde).
    Une image partagée par plusieurs événements différents (logo d'un agenda) n'est pas une affiche."""
    usage = {}
    for e in evenements:
        # Ticketmaster : toutes les images proposées, pas seulement la première (il met la même photo passe-partout, foule de
        # concert ou rideau rouge, en 2e ou 3e image de centaines d'artistes : 618 spectacles pour une seule, relecture du 2/12)
        # mais seulement ses images « de catégorie » (/dam/c/) : la vraie photo d'un artiste (/dam/a/) peut servir à ses
        # 3 offres (concert, « PRESTATION … », forfait) sans être un passe-partout (Chelsea Wolfe, 2/12)
        prises = e["_images"][:1] + ([u for u in e["_images"][1:] if "/dam/c/" in u] if e.get("source") == "Ticketmaster" else [])
        for u in dict.fromkeys(cle_image(be._adresse_https(x) or x) for x in prises):
            usage.setdefault(u, set()).add(re.sub(r"\W+", "", plat(e["title"]))[:40])
    generiques = {u for u, titres in usage.items() if len(titres) >= 3}
    sans_affiche = _titres_sans_affiche()
    for e in evenements:
        if BANQUE_IMAGES.search(e.get("image_credit") or "") or (sans_affiche and sans_affiche.search(plat(e["title"]))):
            e["_images"] = []        # photo de banque d'images : jamais (la photo du lieu ou la carte Vivyo à la place)
        cands = [u for u in e["_images"] if be._adresse_https(u) and HOTES_IMAGES.match(be._adresse_https(u))
                 and not CHEMIN_PIEGE.search(be._adresse_https(u).split("://", 1)[1])
                 and cle_image(be._adresse_https(u)) not in generiques
                 and cle_image(u) not in refusees and cle_image(be._adresse_https(u)) not in refusees  # refus noté en https
                 and not IMG_PAR_DEFAUT.search(u) and not be.FB_FAKE_IMG.search(u) and not image_de_banque(u)]
        e["_cands"] = [be._adresse_https(u) for u in cands]
    frais = lambda u: isinstance(_cache_images.get(u), dict) and _cache_images[u].get("jour", "") >= \
        (date.today() - timedelta(days=14 if _cache_images[u].get("ok") else 3)).isoformat()
    faites = 0
    # tour 1 : la première image de chaque événement ; tour 2 : la suivante pour ceux dont la première ne passe pas
    for tour in range(3):
        lot = []
        for e in evenements:
            for u in e["_cands"]:
                if not frais(u):
                    lot.append(u)
                    break
                if _cache_images[u].get("ok"):
                    break
        lot = list(dict.fromkeys(lot))[:max(0, IMAGES_PAR_PASSAGE - faites)]
        if not lot or ecoule(FIN_IMAGES):
            break
        with ThreadPoolExecutor(max_workers=12) as pool:
            for _ in pool.map(lambda u: None if ecoule(FIN_IMAGES) else verifier_image(u), lot):
                faites += 1
    ok = 0
    for e in evenements:
        for u in e.pop("_cands"):
            v = _cache_images.get(u)
            if isinstance(v, dict) and v.get("ok"):
                e["image"] = u
                ok += 1
                break
        e.pop("_images", None)
        if not e.get("image"):
            e["image_credit"] = None
    RAPPORT["images"] = {"verifiees_ce_passage": faites, "generiques_ecartees": len(generiques),
                         "avec_affiche": ok, "total": len(evenements)}
    return generiques


# 9/12/2026 : rapprocher une salle de spectacle et son lieu relu malgré une écriture différente. Ticketmaster place ses
# salles à 300-400 m du point OpenStreetMap (« COMEDIE TRIOMPHE » à 390 m de « Comédie Triomphe », « BOURSE DU TRAVAIL »
# à Lyon : 330 m) et les écrit autrement (« ZENITH - SAINT ETIENNE » / « Zénith Saint-Étienne Métropole »). Seulement pour
# les lieux qui sont des salles, des musées ou des monuments (jamais un bar ou un resto qui porte un nom voisin : « Le
# Montorgueil » resto n'est pas « LE MONTORGUEIL - SCENE DES HALLES ») ; le nom de la commune seul ne compte jamais.
KINDS_SALLES = {"theatre", "concert", "cinema", "museum", "sight", "zoo", "club"}
ARTICLE = re.compile(r"^(le|la|les|l|the)\s+")
MOTS_VIDES = {"de", "du", "des", "la", "le", "les", "l", "d", "et", "a", "au", "aux", "en", "sur", "the", "of", "and", "salle",
              "espace", "theatre", "centre", "center", "scene", "scenes", "complexe", "auditorium", "metropole", "ville"}


def _nom_court(s):
    """« LE CADRAN - PALAIS DES CONGRES » → « cadran » ; « L'Embarcadère » → « embarcadere » (sans article ni précision)."""
    t = re.split(r"\s+[-–—/|]\s+|\s*[,(]", plat(s or ""))[0]
    t = re.sub(r"[’'`]", " ", t)
    t = ARTICLE.sub("", re.sub(r"[^\w\s]+", " ", t).strip())
    return re.sub(r"\W+", "", t)


def _mots(s):
    return {w[:-1] if len(w) > 4 and w.endswith("s") else w
            for w in re.findall(r"[a-z0-9]+", be._plain(plat(s or "")).replace("'", " ")) if w not in MOTS_VIDES and len(w) >= 2}


# 9/12 (relecture) : un nom voisin ne suffit pas quand le lieu dit autre chose que la salle : « Vieux-Saint-Vincent » n'est
# pas la cathédrale Saint-Vincent, le « CGR Saint-Louis » n'est pas le théâtre Saint-Louis, l'église Saint-Pierre n'est pas
# le bar « Le Saint-Pierre ». Un mot de genre (église, cinéma, bar…) ou une précision (vieux, petit…) du lieu doit être
# aussi dans le nom de la salle.
QUALIFS = {"vieux", "vieil", "vieille", "ancien", "ancienne", "nouveau", "nouvel", "nouvelle", "petit", "petite", "grand", "grande"}
GENRES = {"culte": {"eglise", "cathedrale", "basilique", "chapelle", "abbaye", "abbatiale", "temple", "collegiale", "prieure"},
          "musee": {"musee", "museum", "museo"},
          "cinema": {"cinema", "cine", "cgr", "pathe", "gaumont", "megarama", "kinepolis", "ugc", "mk2", "cineville", "cinemas"},
          "theatre": {"theatre", "opera", "comedie"},
          "bar": {"bar", "pub", "brasserie", "cafe", "bistrot", "bistro", "restaurant", "resto", "taverne", "cave"},
          "chateau": {"chateau", "manoir", "palais"},
          "sport": {"stade", "piscine", "gymnase", "patinoire"}}


def _tous_mots(s):
    return set(re.findall(r"[a-z0-9]+", be._plain(plat(s or "")).replace("'", " ")))


def nom_contradictoire(venue, lieu):
    """Le nom du lieu porte une précision ou un genre que la salle n'a pas."""
    mv, ml = _tous_mots(venue), _tous_mots(lieu)
    if (ml & QUALIFS) - mv:
        return True
    genres = lambda m: {g for g, mots in GENRES.items() if m & mots}
    return bool(genres(ml) - genres(mv))


def meme_salle(venue, ville, p, distance):
    """Le lieu relu p est-il la salle « venue » d'un événement, à distance km ? Garanti par le nom ET la position."""
    if distance >= 0.7:
        return False
    nv, np_ = re.sub(r"\W+", "", plat(venue)), re.sub(r"\W+", "", plat(p.get("name")))
    if nv == np_:
        return distance < (0.7 if p.get("kind") in KINDS_SALLES else 0.3)
    if p.get("kind") not in KINDS_SALLES or distance >= 0.5:
        return False
    if nom_contradictoire(venue, p.get("name")):
        return False
    mv, mp, mville = _mots(venue), _mots(p.get("name")), _mots(ville)
    propres = mv - mville
    if not propres:                        # « Baugé » n'est pas le « Château de Baugé »
        return False
    if _nom_court(venue) and len(_nom_court(venue)) >= 4 and _nom_court(venue) == _nom_court(p.get("name")):
        return True
    return len(propres) >= 2 and mv <= mp          # tous les mots de la salle sont dans le nom du lieu


# 9/12/2026 (Dylan : « tu dois me trouver des photos… on reste strict ») : des photos de Wikimedia Commons (licence libre,
# auteur et licence dans le crédit), choisies sur planche, une à une :
#  - « salles » : la salle exacte (Zénith, Transbordeur…), reconnue par Wikidata à sa position, pour les événements dont la
#    salle porte exactement un des noms notés (« noms », tels que les sources l'écrivent) et à moins de 1 km de la salle ;
#  - « artistes » : l'artiste précis (Wikidata : une personne ou un groupe, du spectacle), pour les concerts et spectacles
#    dont le titre est son nom (« ROMAN DODUIK - PREMIÈRE DAME » → Roman Doduik), jamais pour un autre genre d'événement.
# Jamais à la place d'une vraie affiche ; un refus à la main se note dans fr/images_refusees.json (« images »).
CHOISIES_FILE = FR / "photos_choisies.json"
COMMONS = re.compile(r"^https://(upload|thumb)\.wikimedia\.org/wikipedia/commons/[\w%./()~,'!*+-]+$")
CATEGORIES_ARTISTES = {"concert", "theatre", "festival", "party"}
# relecture du 9/12 : « Laurent Voulzy - Tribute », « Booder: hommage », « Les plus grandes chansons de… » ne sont pas
# l'artiste lui-même : jamais sa photo
HOMMAGE = re.compile(r"\b(tributes?|tribut|hommages?|homages?|covers?|reprises?|revival|chante|chantent|chantera|"
                     r"story|stories|exp[eé]riences?|sosies?)\b", re.I)
# un crédit Commons : auteur et licence libre, jamais un lien, un numéro ou une messagerie (propre() le viderait)
LICENCE_LIBRE = re.compile(r"(\bCC0\b|\bCC BY(-SA)? \d(\.\d)?\b|domaine public|public domain)", re.I)
_choisies = None


def _nom_plat(s):
    return re.sub(r"\W+", "", plat(s or ""))


def lire_choisies():
    """Les photos relues, vérifiées (adresse Commons, crédit, position) ; un fichier abîmé ne donne rien."""
    global _choisies
    if _choisies is None:
        d = lire_json(CHOISIES_FILE, {}) if CHOISIES_FILE.exists() else {}
        d = d if isinstance(d, dict) else {}
        refus = {cle_image(u) for u in (lire_json(REFUS_FILE, {}) or {}).get("images", []) if isinstance(u, str)} \
            if REFUS_FILE.exists() else set()
        valable = lambda x: (isinstance(x, dict) and isinstance(x.get("image"), str) and COMMONS.match(x["image"])
                             and not CHEMIN_PIEGE.search(x["image"].split("://", 1)[1]) and cle_image(x["image"]) not in refus
                             and isinstance(x.get("image_credit"), str) and 3 <= len(x["image_credit"]) <= 110
                             and LICENCE_LIBRE.search(x["image_credit"]) and not credit_piege(x["image_credit"]))
        def du_site(x):
            """30/12 : la photo d'une salle prise sur son site officiel (« site »), relue sur planche. Seulement en https,
            avec une adresse sans piège ni jeton, sur un site qui porte le nom de la salle (be.own_site)."""
            u, s, nom = x.get("image"), x.get("site"), x.get("nom")
            return (isinstance(u, str) and isinstance(s, str) and isinstance(nom, str) and len(u) <= 500
                    and re.fullmatch(r"https://[^\s\\\"'<>\[\]{}@]+", u) is not None and be._adresse_https(u) == u
                    and not URL_SIGNEE.search(u) and not CHEMIN_PIEGE.search(u.split("://", 1)[1])
                    and cle_image(u) not in refus and be.own_site(nom, s) and not credit_piege(nom))
        salles, artistes = {}, {}
        for x in d.get("salles") or []:
            if isinstance(x, dict) and "site" in x:
                if not du_site(x):
                    continue
                x = dict(x, image_credit="site officiel")
            elif not valable(x):
                continue
            if isinstance(x.get("lat"), (int, float)) and isinstance(x.get("lon"), (int, float)):
                for nom in x.get("noms") or []:
                    if isinstance(nom, str) and len(_nom_plat(nom)) >= 4:
                        salles.setdefault(_nom_plat(nom), []).append(x)
        for x in d.get("artistes") or []:
            if valable(x) and isinstance(x.get("nom"), str) and len(_nom_plat(x["nom"])) >= 4:
                artistes[_nom_plat(x["nom"])] = x
        _choisies = (salles, artistes)
    return _choisies


def credit_piege(c):
    """Un crédit que propre() viderait (lien, numéro, messagerie) : la photo n'est alors jamais prise."""
    c = unicodedata.normalize("NFKC", c or "")
    return bool(LIEN_OU_NUMERO.search(c) or LIEN_NU.search(c) or CONTACT.search(c))


def artiste_du_titre(titre):
    """« ROMAN DODUIK - PREMIÈRE DAME » → « romandoduik » ; « Vianney (supplémentaire) » → « vianney »."""
    t = re.split(r"\s+[-–—|:/]\s+|\s*[:(\[]|\s+[-–—]\s*$", str(titre or ""))[0]
    return _nom_plat(t)


def photos_choisies(evenements):
    salles, artistes = lire_choisies()
    n = 0
    for e in evenements:
        if e.get("image"):
            continue
        a = artistes.get(artiste_du_titre(e.get("title"))) if (e.get("category") in CATEGORIES_ARTISTES
                                                               and not HOMMAGE.search(plat(e.get("title")))) else None
        if a:
            e["image"] = a["image"]
            e["image_credit"] = f"Photo : {a['nom']} · {a['image_credit']}"
            n += 1
            continue
        if not isinstance(e.get("venue"), str) or be.VENUE_RUE.match(e["venue"]):
            continue
        for s in salles.get(_nom_plat(e["venue"]), []):
            if km(e["lat"], e["lon"], s["lat"], s["lon"]) < 1.0:
                e["image"], e["image_lieu"] = s["image"], True
                e["image_credit"] = f"Photo : {s.get('nom') or e['venue'].strip()} · {s['image_credit']}"
                n += 1
                break
    return n


def photos_des_lieux(evenements, lieux):
    """Sans affiche : la vraie photo de son lieu (même nom, à moins de 300 m ; une salle : même nom à moins de 700 m, ou
    nom voisin à moins de 500 m, voir meme_salle), relue dans les lieux de la ville.
    Jamais pour une adresse de rue, jamais une photo de catégorie."""
    # d'abord la photo de l'artiste ou de la salle relue à l'œil (fr/photos_choisies.json, 9/12/2026)
    n = photos_choisies(evenements)
    refus = {cle_image(u) for u in (lire_json(REFUS_FILE, {}) or {}).get("images", []) if isinstance(u, str)} \
        if REFUS_FILE.exists() else set()
    grille = {}
    for p in lieux:
        if (p.get("image") and p.get("name") and isinstance(p.get("lat"), (int, float)) and isinstance(p.get("lon"), (int, float))
                and cle_image(p["image"]) not in refus):
            grille.setdefault((round(p["lat"], 2), round(p["lon"], 2)), []).append(p)
    for e in evenements:
        if e.get("image") or be.VENUE_RUE.match(e.get("venue") or "") or not (e.get("venue") or "").strip():
            continue
        proches = sorted(((km(e["lat"], e["lon"], p["lat"], p["lon"]), i, p) for dx in (-0.01, 0, 0.01) for dy in (-0.01, 0, 0.01)
                          for i, p in enumerate(grille.get((round(e["lat"] + dx, 2), round(e["lon"] + dy, 2)), []))),
                         key=lambda x: (x[0], x[1]))
        exacts = [x for x in proches if re.sub(r"\W+", "", plat(x[2]["name"])) == re.sub(r"\W+", "", plat(e["venue"]))]
        for d, _, p in exacts + [x for x in proches if x not in exacts]:      # le même nom d'abord, puis le plus proche
            # au-delà du même nom à moins de 300 m (la règle d'avant), seulement une photo relue : jamais une photo Google
            elargi = not (re.sub(r"\W+", "", plat(p["name"])) == re.sub(r"\W+", "", plat(e["venue"])) and d < 0.3)
            if be.cartes.est_carte(p["image"]) or ("workers.dev/photo" in str(p["image"])
                                                   and (elargi or not be.photos_google_publiees())):
                continue
            if meme_salle(e["venue"], e.get("city") or "", p, d):
                e["image"], e["image_lieu"] = p["image"], True
                credit = p.get("image_credit") or ""
                e["image_credit"] = f"Photo : {p['name']}" + (f" · {credit}" if credit else "")
                n += 1
                break
    # sinon la photo Google de sa salle, trouvée par fr/photos_google_fr.py avec des appels gratuits (2/12/2026)
    try:
        import photos_google_fr as pg
        cache_g, refus_g = pg.lire_cache(), pg.refusees()
    except Exception as ex:                                   # le cache illisible ne bloque jamais les événements
        print(f"  ! photos des salles : {type(ex).__name__}", file=sys.stderr)
        return n
    for e in evenements:
        if e.get("image"):
            continue
        r = pg.photo_salle(e, cache_g, refus_g)
        if r:
            e["image"], e["image_lieu"] = r[0], True
            e["image_credit"] = f"Photo : {e['venue'].strip()} · {r[1]}"
            n += 1
    return n


# ============================================================ titres en majuscules (3/12/2026)
# 6 083 titres sur 32 805 étaient tout en majuscules (Ticketmaster, offices de tourisme) : « MON MARI EST ENCEINTE »,
# « MARCHÉ DE NOËL ». On les écrit comme un titre : une majuscule à chaque mot, sauf les petits mots (« Marché de Noël »),
# en gardant les sigles (DJ, NTM, PV, VIP…), les chiffres romains et les mots avec des chiffres (UB40, 2026).
PETITS_MOTS = {"de", "du", "des", "la", "le", "les", "et", "à", "au", "aux", "en", "sur", "sous", "par", "pour", "avec", "un", "une",
               "ou", "a", "of", "the", "and", "in", "on", "at", "for", "to", "van", "der", "den", "het", "y", "e", "con", "del"}
SIGLES = {"VIP", "DJ", "DJS", "MC", "AC/DC", "IAM", "NTM", "PNL", "SCH", "BD", "USA", "UK", "FC", "CD", "TV", "OK", "ABBA", "ACDC", "UB40",
          "RnB", "LGBT", "LGBTQ", "LGBTQIA", "SNCF", "RATP", "OM", "PSG", "OL", "LOSC", "NBA", "NFL", "UFC", "WWE", "BTS", "SDM", "JSX", "TNT",
          "AI", "IA", "ASMR", "XXL", "XL", "BBQ", "CE1", "CE2", "CM1", "CM2", "CP", "EP", "LP", "UEFA", "FIFA", "MMA", "RAP", "R&B"}
ABREGES = {"ST", "STE", "MR", "MME", "MLLE", "DR", "CIE", "MM", "BD"}        # « ST-PIERRE » → « St-Pierre »
ELISIONS = re.compile(r"^(l|d|j|n|s|c|m|t|qu|jusqu|lorsqu|puisqu)(['’])(.+)$", re.I)


def en_majuscules(t):
    lettres = [c for c in t if c.isalpha()]
    return len(lettres) >= 4 and sum(c.isupper() for c in lettres) / len(lettres) > 0.8


def casse_douce(t):
    """« LYNDA LEMAY & JEAN-FELIX LALANNE » → « Lynda Lemay & Jean-Felix Lalanne » ; « MARCHÉ DE NOËL » → « Marché de Noël »."""
    morceaux = re.split(r"([\s\-/+&:;,.!?()\[\]«»\"“”…–—|]+)", t)      # l'apostrophe reste dans le mot (« L’ESCLAVAGE »)
    sortie, debut = [], True
    for m in morceaux:
        if not m or not any(c.isalnum() for c in m):
            sortie.append(m)
            if re.search(r"[:–—|(\[«“‘!?\"]|\s-\s", m):
                debut = True                                  # après « : », « – », « ( » : une majuscule
            continue
        tete = re.match(r"^[‘’'`]*", m).group(0)                  # guillemets simples collés au mot : « ‘PV »
        queue = re.search(r"[‘’'`]*$", m[len(tete):]).group(0)
        m = m[len(tete):len(m) - len(queue)] if queue else m[len(tete):]
        haut = m.upper()
        if not m:
            sortie.append(tete + queue)
            continue
        if any(c.isdigit() for c in m) or haut in SIGLES or re.fullmatch(r"[IVX]{2,6}", haut) or (
                haut not in ABREGES and len(m) <= 4 and m.isalpha() and not re.search(r"[AEIOUYÀÂÄÉÈÊËÎÏÔÖÙÛÜŸ]", haut)):
            sortie.append(tete + m + queue)
        else:
            bas = m.lower()
            el = ELISIONS.match(bas)
            if el:
                pre = el.group(1) + el.group(2)
                suite = el.group(3) if el.group(1) in ("qu", "jusqu", "lorsqu", "puisqu") else el.group(3)[:1].upper() + el.group(3)[1:]
                mot = (pre.capitalize() if debut else pre) + suite
            elif not debut and bas in PETITS_MOTS:
                mot = bas
            else:
                mot = bas[:1].upper() + bas[1:]
            sortie.append(tete + mot + queue)
        debut = False
    t = "".join(sortie)
    return re.sub(r"(?i)\bac/dc\b", "AC/DC", re.sub(r"(?i)\br&b\b", "R&B", t))


# ============================================================ dernier contrôle (comme _safe_place pour les lieux)
LIEN_OU_NUMERO = re.compile(r"https?:\S*|www\.\S+|\S+@\S+\.\w+|\+?\d[\d .\-/·•_]{8,}\d", re.I)
LIEN_NU = re.compile(r"\b[a-z0-9-]{2,}\.(?:com|fr|be|net|org|io|ly|me|gl|eu|app|xyz|info|shop|site|online|link|gg|to|top|cc|co|"
                     r"click|ru|cn|su|tv|biz|live|store|fun|club|vip|win|bet|ws|pw|icu|sbs|cfd|lol|buzz|mobi)(?:/\S*)?\b", re.I)
# revue de sécurité du 1/12 (étape 4) : contact par messagerie ou pseudo, typique des arnaques
CONTACT = re.compile(r"whats ?app|telegram|t\.me/|snapchat|\bsnap ?:|(?<![\w.])@[a-z0-9_.]{3,}", re.I)
TELEPHONE = re.compile(r"\+\d[\d\s.\-()]{7,}\d|(?<!\d)0[1-9](?:[\s.\-]?\d{2}){4}(?!\d)")    # 15/12 : +33 6 12…, 06 12 34 56 78


def propre(e):
    """Un événement mal formé ferait échouer la lecture de tout le fichier dans l'app : on le retire."""
    try:
        e["lat"], e["lon"] = float(e["lat"]), float(e["lon"])
        datetime.fromisoformat(e["start"]), datetime.fromisoformat(e["end"])
    except Exception:
        return None
    if not (41 <= e["lat"] <= 51.2 and -5.5 <= e["lon"] <= 9.7):
        return None                  # hors de France métropolitaine
    if not e.get("id") or len(e["id"]) > 120 or not e.get("title") or e.get("category") not in CATEGORIES:
        return None
    for f in ("url", "page_url", "image"):
        v = e.get(f)
        e[f] = v if isinstance(v, str) and v.startswith("https://") and len(v) < 1500 and not re.search(r'[\s"<>\\]', v) \
            and not URL_SIGNEE.search(v) else None
    for f, n in (("title", 200), ("venue", 120), ("city", 60), ("summary", 600), ("hours", 120), ("image_credit", 160)):
        if e.get(f) is not None:
            e[f] = texte(e[f], n) or None
    if e.get("title") and en_majuscules(e["title"]):
        e["title"] = casse_douce(e["title"])
    large = lambda t: unicodedata.normalize("NFKC", t or "")          # « ｈｔｔｐｓ » pleine largeur = « https »
    if LIEN_OU_NUMERO.search(large(e["title"])) or LIEN_NU.search(large(e["title"])) or CONTACT.search(large(e["title"])):
        return None                  # « Gagnez un iPhone : appelez le 06… » : pas un événement, une arnaque
    piege = lambda t: LIEN_OU_NUMERO.search(large(t)) or LIEN_NU.search(large(t)) or CONTACT.search(large(t))
    for f in ("venue", "city", "hours"):
        if e.get(f) and piege(e[f]):
            e[f] = None
    # revue de sécurité du 15/12 (nuit) : « price_note » (affiché à la place du prix), « address » et les étiquettes échappaient
    # à ce contrôle : une fiche écrite par une IA ou un agenda piraté y glissait « Paiement par WhatsApp +33 6… » ou un lien.
    # Un prix « 10 / 12 / 15 € » reste : seuls un lien, une adresse mail, une messagerie ou un numéro de téléphone font retirer le champ.
    contact = lambda t: re.search(r"https?:|www\.|\S@\S+\.\w", large(t), re.I) or LIEN_NU.search(large(t)) \
        or CONTACT.search(large(t)) or TELEPHONE.search(large(t))
    for f, n in (("price_note", 80), ("address", 160)):
        if e.get(f) is not None:
            e[f] = texte(e[f], n) or None
            if e[f] and contact(e[f]):
                e[f] = None
    if "tags" in e:
        e["tags"] = [t for t in (texte(t, 40) for t in (e["tags"] if isinstance(e["tags"], list) else [])[:12] if isinstance(t, str))
                     if t and not contact(t)][:4]
    # crédit photo : « @photographe » ou « studio.com » est une vraie signature d'auteur ; un numéro, un lien, une messagerie
    # ou un domaine « .top/.ru… » ne l'est pas
    c_ = large(e.get("image_credit"))
    if c_ and (LIEN_OU_NUMERO.search(c_) or re.search(r"whats ?app|telegram|t\.me/|snapchat", c_, re.I)
               or any(m.group(0).rsplit(".", 1)[-1].split("/")[0].lower() not in ("com", "fr", "org", "net", "be", "eu")
                      for m in LIEN_NU.finditer(c_))):
        e["image_credit"] = None
        # 9/12 : une photo dont la licence exige le crédit (Wikimedia Commons, photo de lieu) ne sort jamais sans lui ;
        # l'affiche propre d'un événement, donnée par sa source, reste
        if e.get("image_lieu") or "wikimedia.org/" in str(e.get("image") or ""):
            e["image"] = None
    # « source » montre le nom de l'agenda (libre sur OpenAgenda) : piégé, on ne garde que le nom de la source
    if e.get("source") and piege(str(e["source"])):
        e["source"] = str(e["source"]).split(" (")[0][:40]
    if e.get("summary"):
        e["summary"] = re.sub(r"\s{2,}", " ", CONTACT.sub("", LIEN_NU.sub("", LIEN_OU_NUMERO.sub("", large(e["summary"]))))).strip(" .,;:-") or None
    e["city"] = e.get("city") or ""
    e["venue"] = e.get("venue") or e["city"]
    if e.get("price_from") is not None and not (0 <= e["price_from"] <= 2000):
        e["price_from"] = None
    return {k: v for k, v in e.items() if not k.startswith("_")}


# ============================================================ assemblage
def alleger(url):
    """28/12/2026 : images françaises trop lourdes (jusqu'à plusieurs Mo). L'hébergeur d'origine sait envoyer plus petit :
    on lui demande cette taille (rien n'est copié chez nous). Il n'agrandit jamais une petite image."""
    if not isinstance(url, str):
        return url
    hote = urlsplit(url).netloc.lower()
    if hote.endswith(".media.tourinsoft.eu") and "?" not in url:
        return url + "?width=1200"
    if hote == "img.openagenda.com" and ".full.image." in url:
        return url.replace(".full.image.", ".base.image.")
    return url


# Le même spectacle vu par deux sources (30/12 : « Les Années 80 » trois fois le même soir au Zénith de Nancy, placé jusqu'à
# 4 km d'écart selon la source) : la distance seule ne suffit pas, on compare aussi l'heure, le nom de la salle et le titre.
MOTS_GENERIQUES_TITRE = {"spectacle", "representation", "concert", "tournee", "tour", "live", "show", "en", "a", "au", "aux",
                         "le", "la", "les", "l", "de", "du", "des", "d", "et", "un", "une"}
MOTS_GENERIQUES_SALLE = {"salle", "theatre", "espace", "centre", "culturel", "galerie", "complexe", "grand", "le", "la",
                         "les", "l", "de", "du", "des", "d", "et"}


def _mots_utiles(texte_brut, generiques):
    return {w for w in re.findall(r"[a-z0-9]+", plat(texte_brut)) if w not in generiques}


def meme_spectacle(a, b):
    """Même jour, heures à 45 min au plus, même salle (nom proche à moins de 5 km, ou moins de 300 m) et même titre."""
    try:
        if a["start"][:10] != b["start"][:10]:
            return False
        ha, hb = a["start"][11:16], b["start"][11:16]
        if "00:00" not in (ha, hb) and ha and hb \
                and abs(int(ha[:2]) * 60 + int(ha[3:]) - int(hb[:2]) * 60 - int(hb[3:])) > 45:
            return False
        ta, tb = _mots_utiles(a["title"], MOTS_GENERIQUES_TITRE), _mots_utiles(b["title"], MOTS_GENERIQUES_TITRE)
        if not ta or not tb or {w for w in ta if w.isdigit()} != {w for w in tb if w.isdigit()}:
            return False
        communs = ta & tb
        if not (ta == tb or (communs == min(ta, tb, key=len) and len(communs) >= 2) or len(communs) >= 0.7 * len(ta | tb)):
            return False
        if "00:00" in (ha, hb) and ha != hb and ta != tb:
            return False                      # heure inconnue : seulement si le titre est le même, jamais un titre fourre-tout
        d = km(float(a["lat"]), float(a["lon"]), float(b["lat"]), float(b["lon"]))
        if d < 0.3:
            return True
        ville = _mots_utiles(f"{a.get('city')} {b.get('city')}", MOTS_GENERIQUES_SALLE)
        sa = _mots_utiles(a.get("venue") or "", MOTS_GENERIQUES_SALLE) - ville
        sb = _mots_utiles(b.get("venue") or "", MOTS_GENERIQUES_SALLE) - ville
        return d < 5 and bool(sa & sb)
    except (KeyError, TypeError, ValueError):
        return False


def sans_doublons_sources(liste, rang):
    """Une seule fiche par spectacle vu par deux sources différentes : la plus sûre (rang le plus bas), à rang égal celle
    qui a une image ; elle reprend l'image de l'autre si elle n'en a pas. Deux fiches d'une même source restent."""
    garde, par_jour, absorbes = [], {}, {}
    for e in sorted(liste, key=lambda x: (rang(x), not (x.get("image") or x.get("_images")), x["start"], x["id"])):
        jour = par_jour.setdefault(e["start"][:10], [])
        double = next((o for o in jour if o.get("source") != e.get("source") and meme_spectacle(o, e)
                       and all(meme_spectacle(x, e) for x in absorbes.get(o["id"], []))), None)
        if double is None:
            jour.append(e)
            garde.append(e)
        else:
            absorbes.setdefault(double["id"], []).append(e)
            pres = km(float(double["lat"]), float(double["lon"]), float(e["lat"]), float(e["lon"])) < 0.3
            for champ in ("image", "_images", "image_credit") if pres or rang(e) < 5 else ():
                if not (double.get("image") or double.get("_images")) and e.get(champ):
                    double.update({c: e.get(c) for c in ("image", "_images", "image_credit") if c in e})
    return sorted(garde, key=lambda x: (x["start"], x["id"]))


def ecrire_zone(dossier, nom, evs, echecs_zone, lieux, maintenant, encore_ici=None, lieux_voisins=()):
    """Doublons, photos du lieu, contrôle et écriture du fichier d'une ville ou d'un département ; la liste écrite, ou None.
    encore_ici(e) : pour un département, faux pour un événement du fichier d'avant qui est maintenant près d'une ville ouverte."""
    # un agenda écarté depuis le dernier passage ne compte plus : ni repris quand OpenAgenda est en panne, ni attendu par
    # le contrôle de chute brutale (sinon les zones où il faisait l'essentiel de la liste resteraient figées)
    retires = fb_refus()          # une fiche retirée à la main ne revient pas par le passage précédent
    precedent = [e for e in lire_json(dossier / "events.json", {}).get("events", [])
                 if not (str(e.get("source", "")).startswith("OpenAgenda (") and AGENDAS_EXCLUS.search(e["source"]))
                 and e.get("id") not in retires]
    if not be.photos_google_publiees():      # événements repris du passage précédent : sans leur lien Google mort
        precedent, evs = be.sans_photos_google(precedent), be.sans_photos_google(evs)
    # une source en panne : ses événements du passage précédent restent (s'ils ne sont pas passés)
    echecs_ici = set()             # les sources en panne qui avaient vraiment des dates ici
    for src in echecs_zone:
        garde = [e for e in precedent if str(e.get("source", "")).startswith(src) and e.get("end", "") >= maintenant.isoformat()]
        evs = evs + garde
        if garde:
            echecs_ici.add(src)
            note(f"{src} {nom} (passage précédent gardé)", evenements=len(garde))
    if echecs_ici:
        # un rendez-vous régulier et la même soirée reprise d'un agenda en panne (ou l'inverse) : une seule fiche (revue
        # adverse du 14/12, point 5 : « Open mic stand-up du mardi au Loko » et « LOKO OPEN MIC » le même soir)
        autres = [e for e in evs if e.get("source") != RDV_SOURCE]
        evs = [e for e in evs if e.get("source") != RDV_SOURCE or not rdv_deja_publie(e, autres)]
    vus, uniq = {}, []
    # à titre et jour égaux, la fiche gardée est celle de la source la plus fiable (Ticketmaster, Que faire à Paris,
    # offices de tourisme), jamais celle d'un agenda OpenAgenda ouvert à tous (revue de sécurité du 1/12, étape 4)
    # 15/12 (revue adverse, point 4) : une date d'un agenda lu par l'IA passe après toutes les autres, n'efface jamais la
    # fiche d'une autre source ni celle d'un autre agenda ailleurs (même titre, même jour : jetée seulement à moins de 2 km
    # d'une fiche d'une autre source, sinon gardée à son propre endroit)
    noms_ia = noms_agendas_ia()
    de_ia = lambda x: x.get("source") in noms_ia
    rang = lambda x: 8 if de_ia(x) else next((k for k, src in enumerate(("Ticketmaster", "Que faire à Paris", "DATAtourisme",
                                                                          "Pays de la Loire", RDV_SOURCE, "OpenAgenda", "Facebook"))
                                              if str(x.get("source", "")).startswith(src)), 7)
    for e in evs:
        if e.get("image"):
            e["image"] = alleger(e["image"])
    for e in sorted(evs, key=lambda x: (x["start"][:10], rang(x), x["start"], x["id"])):
        k = (re.sub(r"\W+", "", plat(e["title"])), e["start"][:10])
        if de_ia(e):
            autre = vus.get(k)
            try:
                if autre is not None and be._km([autre["lat"], autre["lon"]], [e["lat"], e["lon"]]) < 2:
                    continue
                k += (round(float(e["lat"]), 3), round(float(e["lon"]), 3))
            except (KeyError, TypeError, ValueError):
                continue
        if k not in vus:
            vus[k] = e
            uniq.append(e)
    uniq.sort(key=lambda x: (x["start"], x["id"]))
    # une fiche Facebook (créée par n'importe qui) ne se fond jamais dans la fiche d'une autre source et ne la remplace
    # jamais : « … - billets » au même endroit prenait la place de la fiche officielle (deuxième avis du 7/12) ; une date
    # d'un agenda lu par l'IA non plus (15/12), et elle ne se fond pas non plus dans une fiche Facebook
    de_fb = lambda x: str(x.get("source", "")).startswith("Facebook")
    ias = [e for e in uniq if de_ia(e)]
    fbs = [e for e in uniq if de_fb(e) and not de_ia(e)]
    uniq = sans_doublons_sources(be.merge_duplicates([e for e in uniq if not de_fb(e) and not de_ia(e)]), rang)
    if fbs:
        par_jour = {}
        for e in uniq:
            par_jour.setdefault(e["start"][:10], []).append(e)
        uniq += [f for f in be.merge_duplicates(fbs) if not any(be._same_event(o, f) or meme_spectacle(o, f) for o in par_jour.get(f["start"][:10], []))]
        uniq.sort(key=lambda x: (x["start"], x["id"]))
    if ias:
        par_jour = {}
        for e in uniq:
            par_jour.setdefault(e["start"][:10], []).append(e)
        uniq += [f for f in ias if not any(be._same_event(o, f) or meme_spectacle(o, f) for o in par_jour.get(f["start"][:10], []))]
        uniq.sort(key=lambda x: (x["start"], x["id"]))
    # n'importe qui peut ouvrir un agenda OpenAgenda : un seul agenda ne peut pas remplir tout un fichier et en chasser les
    # autres événements (revue de sécurité du 1/12, étape 4 ; le plus gros agenda réel, Shotgun à Paris, en a 289)
    par_agenda, garde = {}, []
    for e in uniq:
        src = str(e.get("source", ""))
        if src.startswith("OpenAgenda"):
            par_agenda[src] = par_agenda.get(src, 0) + 1
            if par_agenda[src] > MAX_PAR_AGENDA:
                continue
        garde.append(e)
    uniq = garde
    n_lieu = photos_des_lieux(uniq, list(lieux) + list(lieux_voisins))    # voisins : pour une petite ville complétée
    ids, propres = set(), []
    for e in uniq:
        q = propre(dict(e))
        if q and q["id"] not in ids:
            ids.add(q["id"])
            propres.append(q)
    propres = propres[:MAX_PAR_VILLE]
    texte_fichier = json.dumps({"generated": datetime.now(PARIS_TZ).replace(tzinfo=None).isoformat(timespec="seconds"),
                                "events": propres}, ensure_ascii=False, indent=1)
    while len(texte_fichier.encode("utf-8")) > MAX_OCTETS_VILLE and len(propres) > 50:
        # trop gros (inondation d'une source ?) : on garde les dates les plus proches plutôt que de figer la zone
        note(f"{nom} : fichier trop gros, raccourci", ok=False, octets=len(texte_fichier.encode("utf-8")), evenements=len(propres))
        propres = propres[:int(len(propres) * 0.8)]
        texte_fichier = json.dumps({"generated": datetime.now(PARIS_TZ).replace(tzinfo=None).isoformat(timespec="seconds"),
                                    "events": propres}, ensure_ascii=False, indent=1)
    if len(texte_fichier.encode("utf-8")) > MAX_OCTETS_VILLE:
        return None
    # comparé à ce que le fichier d'avant devrait encore contenir : ses événements pas encore passés et, pour un département,
    # pas passés depuis dans une ville ouverte. Avant (7/12) : comparé au fichier entier, chaque nouvelle ville figeait pour
    # toujours le fichier de son département (24 départements figés depuis l'ouverture des villes 101 à 400, le 3/12).
    retires = fb_refus()
    attendus = [e for e in precedent if str(e.get("end") or e.get("start") or "") >= maintenant.isoformat()
                and e.get("id") not in retires and (encore_ici is None or encore_ici(e))]
    if attendus and len(propres) < 0.4 * len(attendus) and not echecs_ici:
        # chute brutale sans panne visible : on garde le fichier d'avant et on le signale (à regarder à la main)
        note(f"{nom} : chute brutale ({len(attendus)} → {len(propres)}), fichier précédent gardé", ok=False)
        return None
    if FR not in (dossier / "events.json").resolve().parents:
        raise ValueError(f"le robot France n'écrit que dans fr/ ({dossier})")
    dossier.mkdir(parents=True, exist_ok=True)
    (dossier / "events.json").write_text(texte_fichier + "\n", encoding="utf-8")
    avec = sum(1 for e in propres if e.get("image"))
    return propres, {"evenements": len(propres), "avec_photo": avec, "photo_du_lieu": n_lieu, "sans_photo": len(propres) - avec,
                     "lieux": len(lieux), "sources": {src: sum(1 for e in propres if e["source"].startswith(src))
                                                      for src in ("OpenAgenda", "Que faire à Paris", "DATAtourisme",
                                                                  "Pays de la Loire", "Ticketmaster", "Facebook", RDV_SOURCE)}}


def main(choix=()):
    tout = villes()
    a_faire = [v for v in tout if not choix or v["slug"] in choix]
    complet = not choix
    maintenant = datetime.now(PARIS_TZ).replace(tzinfo=None, microsecond=0)
    horizon = maintenant + timedelta(days=HORIZON_JOURS)
    refus = lire_json(REFUS_FILE, {})
    refusees = {cle_image(u) for u in refus.get("images", []) if isinstance(u, str)} if isinstance(refus, dict) else set()
    par_ville = {v["slug"]: [] for v in a_faire}
    echecs = {v["slug"]: set() for v in a_faire}
    # étape 4 : ce qui n'est près d'aucune ville ouverte va dans le fichier de son département (seulement au passage complet)
    deps = departements() if complet else []
    par_dep = {d["code"]: [] for d in deps}
    echecs_dep = {d["code"]: set() for d in deps}

    def ranger_tout(e):
        """Dans chaque ville proche ; sinon (près d'aucune ville ouverte) dans son département. Nombre de fichiers."""
        n = ranger(e, a_faire, par_ville)
        if not villes_dans_le_rayon(e["lat"], e["lon"], tout) and e.get("_dep") in par_dep:
            par_dep[e["_dep"]].append({**e, "_images": list(e.get("_images") or [])})
            n += 1
        return n

    def panne(src, villes_touchees=None):
        for s_ in (villes_touchees if villes_touchees is not None else echecs):
            echecs[s_].add(src)
        if villes_touchees is None:
            for d in echecs_dep:
                echecs_dep[d].add(src)

    def panne_agenda(s_):
        """Un agenda d'UN lieu en panne : seulement les villes autour de lui et son département (revue adverse du 14/12,
        point 3 : la panne d'un bar de Dijon coupait le garde-fou « chute brutale » dans les 400 villes)."""
        try:
            autour = [v["slug"] for v in villes_dans_le_rayon(float(s_["lat"]), float(s_["lon"]), a_faire)]
        except Exception:
            return
        panne(str(s_["name"]), autour)
        if str(s_.get("dep") or "") in echecs_dep:
            echecs_dep[str(s_["dep"])].add(str(s_["name"]))

    # 1) OpenAgenda, toute la France en une requête
    t = time.time()
    try:
        evs, ecartes = openagenda(None, maintenant, horizon)
        n = sum(1 for e in evs if ranger_tout(e))
        note("OpenAgenda (France)", evenements=len(evs), ranges=n, pas_des_sorties=ecartes, secondes=round(time.time() - t))
    except Exception as ex:
        panne("OpenAgenda")
        note("OpenAgenda (France)", ok=False, erreur=str(ex)[:200])
    # 2) Que faire à Paris (Paris et les villes voisines : Versailles, Noisy-le-Grand, Sarcelles…)
    autour_de_paris = [v["slug"] for v in a_faire if km(v["lat"], v["lon"], 48.8566, 2.3522) <= 35]
    if autour_de_paris:
        t = time.time()
        try:
            evs, ecartes = que_faire_a_paris(maintenant, horizon)
            evs = [e for e in evs if ranger_tout(e)]
            note("Que faire à Paris", evenements=len(evs), pas_des_sorties=ecartes, secondes=round(time.time() - t))
        except Exception as ex:
            panne("Que faire à Paris", autour_de_paris)
            note("Que faire à Paris", ok=False, erreur=str(ex)[:200])
    # 2 bis) DATAtourisme (toute la France : chaque ville proche, sinon le département)
    if not ecoule(FIN_SOURCES):
        t = time.time()
        try:
            evs, ecartes, sans_image = datatourisme([FRANCE], maintenant, horizon)
            n = sum(1 for e in evs if ranger_tout(e))
            note("DATAtourisme", evenements=len(evs), ranges=n, pas_des_sorties=ecartes, dont_sans_affiche=sans_image,
                 secondes=round(time.time() - t))
        except Exception as ex:
            panne("DATAtourisme")
            note("DATAtourisme", ok=False, erreur=str(ex)[:200])
    else:
        panne("DATAtourisme")
    # 2 ter) Pays de la Loire (fichier quotidien de la Région : Le Mans, Saumur, Sablé, La Flèche… ; chaque ville proche,
    # sinon le département). En panne, seules les villes et les départements de la région gardent le passage précédent.
    villes_pdl = [v["slug"] for v in a_faire if 46.0 <= v["lat"] <= 48.8 and -2.9 <= v["lon"] <= 1.2]
    if villes_pdl or any(c in par_dep for c in DEPS_PDL):
        def panne_pdl():
            panne("Pays de la Loire", villes_pdl)
            for c in DEPS_PDL:
                if c in echecs_dep:
                    echecs_dep[c].add("Pays de la Loire")
        if not ecoule(FIN_SOURCES):
            t = time.time()
            try:
                evs, ecartes = pays_de_la_loire(maintenant, horizon)
                if len(evs) < PDL_MIN:      # 2 102 le 7/12 : un format changé donnerait 0 sans erreur (deuxième avis du 7/12)
                    raise RuntimeError(f"trop peu d'événements ({len(evs)}), passage précédent gardé")
                n = sum(1 for e in evs if ranger_tout(e))
                note("Pays de la Loire", evenements=len(evs), ranges=n, pas_des_sorties=ecartes, secondes=round(time.time() - t))
            except Exception as ex:
                panne_pdl()
                note("Pays de la Loire", ok=False, erreur=str(ex)[:200])
        else:
            panne_pdl()
    # 2 quater) Facebook : le fichier du dernier relevé (les événements passés tombent tout seuls)
    try:
        evs = facebook_fr(maintenant, horizon)
        if evs:
            n = sum(1 for e in evs if ranger_tout(e))
            note("Facebook (relevé)", evenements=len(evs), ranges=n)
    except Exception as ex:
        panne("Facebook")
        note("Facebook (relevé)", ok=False, erreur=str(ex)[:200])
    # 2 quinquies) agendas WordPress des salles et bars (fr/agendas_wordpress.json), sans IA
    if not ecoule(FIN_SOURCES):
        t = time.time()
        try:
            evs, pannes = agendas_wordpress_fr(maintenant, horizon)
            for s_ in pannes:
                panne_agenda(s_)
            n = sum(1 for e in evs if ranger_tout(e))
            note("Agendas WordPress", evenements=len(evs), ranges=n, en_panne=sorted(s_["name"] for s_ in pannes),
                 secondes=round(time.time() - t))
        except Exception as ex:
            for s_ in agendas_wordpress_fr_config():
                panne_agenda(s_)
            note("Agendas WordPress", ok=False, erreur=str(ex)[:200])
    else:                                           # plus le temps : les dates du passage précédent restent
        for s_ in agendas_wordpress_fr_config():
            panne_agenda(s_)
    # 3) Ticketmaster (cherché ville par ville, rangé dans chaque ville proche)
    t = time.time()
    tm_ratees, tm_vus = set(), set()
    try:
        evs, bilan = ticketmaster_fr(a_faire, maintenant, horizon)
        tm_ratees, tm_vus = bilan["ratees"], bilan.get("vus", set())
        n = sum(1 for e in evs if ranger(e, a_faire, par_ville))
        note("Ticketmaster", evenements=n, requetes=bilan["requetes"], villes_pas_lues=len(tm_ratees),
             causes=bilan["causes"], secondes=round(time.time() - t))
    except Exception as ex:
        for s in echecs:
            echecs[s].add("Ticketmaster")
        note("Ticketmaster", ok=False, erreur=str(ex)[:200])
    # 3 bis) rendez-vous réguliers relevés à la main : après toutes les sources, pour ne pas doubler une soirée qu'un
    # agenda publie déjà (même jour, même salle, titre proche)
    try:
        evs, deja, n = rendez_vous_fr(maintenant, horizon), 0, 0
        for e in evs:
            if any(rdv_deja_publie(e, par_ville[v["slug"]]) for v in villes_dans_le_rayon(e["lat"], e["lon"], a_faire)):
                deja += 1
                continue
            n += 1 if ranger_tout(e) else 0
        note("Rendez-vous réguliers (fr/rendez_vous.json)", evenements=len(evs), ranges=n, deja_publies=deja)
    except Exception as ex:
        evs = []
        panne(RDV_SOURCE)
        note("Rendez-vous réguliers (fr/rendez_vous.json)", ok=False, erreur=str(ex)[:200])
    # 3 ter) agendas HTML de salles lus par l'IA (fr/agendas_ia.json), une fois par jour, après Ticketmaster (qui s'arrête à
    # FIN_SOURCES) et après les rendez-vous (une même soirée n'est publiée qu'une fois, par le rendez-vous vérifié)
    t = time.time()
    try:
        evs_ia, lignes, deja = agendas_ia_fr(maintenant, horizon, rdv=evs)
        n = sum(1 for e in evs_ia if ranger_tout(e))
        for l_ in lignes:
            if not l_.get("ok"):
                print(f"  ! {l_.get('source')} : {l_.get('erreur')}", file=sys.stderr)
        bilan = lignes[-1] if lignes else {}
        note("Agendas lus par l'IA (fr/agendas_ia.json)", evenements=len(evs_ia), ranges=n, deja_publies=deja,
             appels_ia_du_jour=bilan.get("appels_ia_du_jour"), sans_cle=bilan.get("sans_cle"),
             en_panne=sorted(str(l_.get("source")) for l_ in lignes[:-1] if not l_.get("ok")), secondes=round(time.time() - t))
    except Exception as ex:
        for s_ in agendas_ia_fr_config():
            panne_agenda(s_)
        note("Agendas lus par l'IA (fr/agendas_ia.json)", ok=False, erreur=str(ex)[:200])

    # petites villes complétées jusqu'à 25 km avec ce que le passage a déjà lu (seulement au passage complet, où l'on a tout)
    completees = {}
    if complet:
        reserve = {}
        for liste in (*par_ville.values(), *par_dep.values()):
            for e in liste:
                reserve.setdefault(e["id"], e)
        try:
            ajouts = {v["slug"]: completer(v, par_ville[v["slug"]], reserve.values()) for v in a_faire}
            for slug, a in ajouts.items():
                if a:
                    par_ville[slug] += a
                    completees[slug] = len(a)
            note("Petites villes complétées jusqu'à 25 km", villes=len(completees), evenements=sum(completees.values()))
        except Exception as ex:                 # le complément ne doit jamais empêcher d'écrire les villes
            note("Petites villes complétées jusqu'à 25 km", ok=False, erreur=str(ex)[:200])
    # les photos de lieux des villes : un événement venu d'à côté garde la photo de sa salle
    photos_partout = []
    for v in tout if completees else ():
        try:                                    # un fichier de lieux abîmé ne doit pas arrêter le passage
            photos_partout += [p for p in lire_json(FR / "villes" / v["slug"] / "places.json", {}).get("places", [])
                               if p.get("image") and p.get("name") and isinstance(p.get("lat"), (int, float))
                               and isinstance(p.get("lon"), (int, float))]
        except Exception as ex:
            print(f"  ! lieux de {v['slug']} illisibles : {type(ex).__name__}", file=sys.stderr)

    # 4) photos (une seule passe pour tout), puis un fichier par ville et par département
    tous = [e for evs in par_ville.values() for e in evs] + [e for evs in par_dep.values() for e in evs]
    choisir_images(tous, refusees)
    # après le choix des images (ces fiches ont déjà la leur) : les villes que Ticketmaster n'a pas pu lire gardent les leurs
    if tm_ratees:
        villes_lues = [v for v in a_faire if v["slug"] not in tm_ratees]
        reprises = 0
        for v in a_faire:
            if v["slug"] not in tm_ratees:
                continue
            try:                                        # une reprise ratée ne doit pas empêcher d'écrire les villes
                gardes = reprendre_tm(v, par_ville[v["slug"]], villes_lues, refusees, maintenant, tm_vus)
            except Exception as ex:
                print(f"  ! reprise Ticketmaster de {v['slug']} impossible : {type(ex).__name__}", file=sys.stderr)
                continue
            par_ville[v["slug"]] += gardes
            reprises += len(gardes)
        note("Ticketmaster (villes pas lues : spectacles du passage précédent gardés)", villes=len(tm_ratees), evenements=reprises)
    ecrire_json(CACHE_IMAGES, {u: v for u, v in _cache_images.items()
                               if isinstance(v, dict) and v.get("jour", "") >= (date.today() - timedelta(days=30)).isoformat()}, indent=0, trie=True)
    ancien = lire_json(INDEX_FILE, {}) if INDEX_FILE.exists() else {}
    index = {x.get("slug"): x for x in ancien.get("villes", []) if isinstance(x, dict)}
    index_dep = {x.get("code"): x for x in ancien.get("departements", []) if isinstance(x, dict)}
    for v in a_faire:
        s = v["slug"]
        dossier = FR / "villes" / s
        lieux = lire_json(dossier / "places.json", {}).get("places", [])
        voisins = [p for p in photos_partout if abs(p["lat"] - v["lat"]) <= 0.25
                   and km(v["lat"], v["lon"], p["lat"], p["lon"]) <= RAYON_COMPLEMENT_KM + 1] if s in completees else []
        r = ecrire_zone(dossier, v["nom"], par_ville[s], echecs[s], lieux, maintenant, lieux_voisins=voisins)
        if not r:
            continue
        propres, RAPPORT["villes"][s] = r
        index[s] = {"slug": s, "nom": v["nom"], "lat": v["lat"], "lon": v["lon"],
                    "rayon_km": v.get("rayon_evenements_km", 15), "evenements": len(propres), "lieux": len(lieux),
                    "events": RAW_FR + f"villes/{s}/events.json",
                    "places": RAW_FR + f"villes/{s}/places.json" if lieux else None}
        if s in completees:
            index[s]["complete_jusqu_a_km"] = RAYON_COMPLEMENT_KM
    def hors_des_villes(e):
        """Un événement du fichier d'avant d'un département qui n'est toujours près d'aucune ville ouverte."""
        try:
            return not villes_dans_le_rayon(float(e["lat"]), float(e["lon"]), tout)
        except Exception:
            return True

    for d in deps:
        c = d["code"]
        dossier = FR / "departements" / c
        r = ecrire_zone(dossier, d["nom"], par_dep[c], echecs_dep[c], [], maintenant, encore_ici=hors_des_villes)
        if not r:
            continue
        propres, RAPPORT["departements"][c] = r
        index_dep[c] = {"code": c, "nom": d["nom"], "lat": d.get("lat"), "lon": d.get("lon"), "evenements": len(propres),
                        "events": RAW_FR + f"departements/{c}/events.json"}
    ordre = {v["slug"]: i for i, v in enumerate(tout)}
    codes = [d["code"] for d in departements()]
    ecrire_json(INDEX_FILE, {"generated": datetime.now(PARIS_TZ).replace(tzinfo=None).isoformat(timespec="seconds"),
                             "pays": "FR",
                             "_aide": "Villes et départements de France de Vivyo (pas encore ouverts dans l'app : REPRISE/13-france.md). "
                                      "Chaque ville a ses fichiers, au format de events.json et places.json. Un département "
                                      "contient les événements qui ne sont près d'aucune ville ouverte (à moins de son « rayon_km »). Une ville "
                                      "peu fournie est complétée jusqu'à « complete_jusqu_a_km » : un événement peut alors être aussi "
                                      "dans un autre fichier, avec le même « id ».",
                             "villes": sorted((x for x in index.values() if x.get("slug") in ordre), key=lambda x: ordre[x["slug"]]),
                             "departements": [index_dep[c] for c in codes if c in index_dep]})
    RAPPORT["genere"] = datetime.now(PARIS_TZ).replace(tzinfo=None).isoformat(timespec="seconds")
    RAPPORT["minutes"] = round((time.time() - DEBUT) / 60, 1)
    ecrire_json(RAPPORT_FILE, RAPPORT)
    print(f"fini en {RAPPORT['minutes']} min")


if __name__ == "__main__":
    main(set(a for a in sys.argv[1:] if not a.startswith("-")))
