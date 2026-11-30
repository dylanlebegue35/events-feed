"""Lieux permanents des grandes villes belges (« city trip ») pour l'onglet « Quand tu veux » de Vivyo.

Sources libres et gratuites, sans compte ni clé :
- Wikidata (CC0) : musées et incontournables, avec leur photo Wikimedia Commons (auteur et licence gardés) ;
- OpenStreetMap (ODbL, « © OpenStreetMap ») : activités (padel, escalade, bowling, karting, saunas, patinoires…),
  clubs, cinémas, salles de concert, théâtres,
  adresses et horaires ;
- les lieux choisis à la main (bars, brunchs, insolites) restent dans lieux_choisis.json.
Jamais Google Maps, Facebook ou Instagram : copier leurs données est interdit.

Règle de Dylan : un lieu sans vraie photo du lieu n'est pas affiché par l'app. On garde donc seulement
la photo du site officiel du lieu ou une photo Commons du lieu précis, vérifiée (c'est bien une image).

Écrit lieux_villes.json, que build_events.py (build_places) ajoute à places.json. À relancer de temps en temps
(une fois par mois suffit) : python3 build_lieux_villes.py
"""
import json
import re
import subprocess
import sys
import time
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote, unquote

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
from build_events import best_image, own_site, is_image, OK_LICENSES, BAD_TITLE, _km  # noqa: E402

OUT = HERE / "lieux_villes.json"
CACHE_FILE = HERE / "lieux_villes_cache.json"
REVIEW_FILE = HERE / "lieux_villes_revue.json"
UA = "VivyoLieux/1.0 (+https://vivyo.app)"

# Grandes villes : centre et rayon « en ville » (km). Les activités (karting, padel…) vont jusqu'à ACT_KM.
CITIES = [
    ("Bruxelles", 50.8467, 4.3525, 7.5), ("Anvers", 51.2194, 4.4025, 6), ("Gand", 51.0543, 3.7174, 5.5),
    ("Bruges", 51.2093, 3.2247, 4.5), ("Liège", 50.6326, 5.5797, 6), ("Namur", 50.4674, 4.8718, 5),
    ("Charleroi", 50.4108, 4.4446, 6), ("Mons", 50.4542, 3.9567, 4.5), ("Louvain", 50.8798, 4.7005, 4.5),
    ("Louvain-la-Neuve", 50.6681, 4.6118, 3.5), ("Malines", 51.0259, 4.4776, 4.5), ("Hasselt", 50.9307, 5.3325, 4.5),
    ("Ostende", 51.2154, 2.9286, 4.5), ("Courtrai", 50.8279, 3.2649, 4.5), ("Tournai", 50.6056, 3.3878, 4.5),
    # villes moyennes et touristiques (un guide n'apparaît dans l'app qu'à partir de 8 lieux avec photo)
    ("Genk", 50.9650, 5.5000, 4.5), ("Alost", 50.9378, 4.0403, 4), ("Saint-Nicolas", 51.1650, 4.1430, 4),
    ("Verviers", 50.5891, 5.8623, 4), ("Arlon", 49.6833, 5.8167, 3.5), ("Wavre", 50.7170, 4.6010, 3.5),
    ("Nivelles", 50.5980, 4.3290, 3), ("Turnhout", 51.3227, 4.9447, 4), ("Roulers", 50.9469, 3.1227, 4),
    ("La Louvière", 50.4800, 4.1870, 4), ("Ypres", 50.8503, 2.8850, 3.5), ("Knokke", 51.3495, 3.2870, 4),
    ("Spa", 50.4920, 5.8640, 3), ("Dinant", 50.2606, 4.9122, 3), ("Durbuy", 50.3530, 5.4560, 2.5),
    ("Waterloo", 50.7150, 4.3990, 3),
]
ACT_KM = 12

# (clé OSM, valeur) -> (type, libellé). Mêmes types que build_events.places(), plus padel, saunas, patinoires, piscines.
OSM_KINDS = {
    ("tourism", "museum"): ("museum", "Musée"),
    ("leisure", "bowling_alley"): ("bowling", "Bowling"),
    ("leisure", "escape_game"): ("escape", "Escape game"),
    ("sport", "karting"): ("karting", "Karting"),
    ("sport", "laser_tag"): ("laser", "Laser game"),
    ("leisure", "trampoline_park"): ("trampoline", "Trampoline park"),
    ("sport", "climbing"): ("climbing", "Escalade"),
    ("sport", "padel"): ("padel", "Padel"),
    ("leisure", "sauna"): ("sauna", "Sauna & spa"),
    ("amenity", "public_bath"): ("sauna", "Sauna & spa"),
    ("leisure", "ice_rink"): ("icerink", "Patinoire"),
    ("sport", "billiards"): ("billiards", "Billard"),
    ("leisure", "amusement_arcade"): ("arcade", "Salle d'arcade"),
    ("leisure", "miniature_golf"): ("minigolf", "Mini-golf"),
    ("leisure", "water_park"): ("waterpark", "Parc aquatique"),
    ("tourism", "theme_park"): ("park", "Parc de loisirs"),
    ("tourism", "zoo"): ("zoo", "Parc animalier"),
    ("tourism", "aquarium"): ("zoo", "Parc animalier"),
    ("amenity", "nightclub"): ("club", "Club"),
    ("amenity", "cinema"): ("cinema", "Cinéma"),
    ("amenity", "music_venue"): ("concert", "Salle de concert"),
    ("amenity", "theatre"): ("theatre", "Théâtre"),
    ("amenity", "karaoke_box"): ("karaoke", "Karaoké"),
    # activités entre potes ajoutées le 25/11/2026 (« À faire autour », idée de Dylan) : cherchées dans toute la Belgique
    ("sport", "10pin"): ("bowling", "Bowling"),
    ("sport", "skydiving"): ("sky", "Chute libre en soufflerie"),
    ("sport", "paintball"): ("paintball", "Paintball & airsoft"),
    ("sport", "airsoft"): ("paintball", "Paintball & airsoft"),
    ("sport", "axe_throwing"): ("axe", "Lancer de haches"),
    ("leisure", "high_ropes_course"): ("adventure", "Accrobranche & luge d'été"),
    ("sport", "climbing_adventure"): ("adventure", "Accrobranche & luge d'été"),
    ("attraction", "summer_toboggan"): ("adventure", "Accrobranche & luge d'été"),
    ("attraction", "alpine_coaster"): ("adventure", "Accrobranche & luge d'été"),
    ("aerialway", "zip_line"): ("adventure", "Accrobranche & luge d'été"),
    ("sport", "canoe"): ("kayak", "Kayak & bateaux"),
    ("rental", "canoe"): ("kayak", "Kayak & bateaux"),
    ("rental", "kayak"): ("kayak", "Kayak & bateaux"),
    ("amenity", "boat_rental"): ("kayak", "Kayak & bateaux"),
    ("sport", "water_ski"): ("wake", "Téléski nautique"),
    ("sport", "wakeboarding"): ("wake", "Téléski nautique"),
    ("landuse", "winter_sports"): ("ski", "Ski & luge"),
    ("sport", "skiing"): ("ski", "Ski & luge"),
    ("natural", "cave_entrance"): ("cave", "Grottes à visiter"),
    ("sport", "footgolf"): ("minigolf", "Footgolf"),
    # 30/11/2026, Dylan : « tu mets ta loc ou une ville (Namur…) et boum, t'as les bowlings, les padels, les tennis en
    # location, le billard, l'arcade, le kayak… autour ». Ce qu'il cherche quand il est « touriste à Namur ».
    ("sport", "9pin"): ("bowling", "Bowling"),
    ("sport", "snooker"): ("billiards", "Billard"),
    ("rental", "sup"): ("kayak", "Stand-up paddle"),
    ("rental", "stand_up_paddleboard"): ("kayak", "Stand-up paddle"),
    ("sport", "stand_up_paddleboarding"): ("kayak", "Stand-up paddle"),
    ("sport", "tennis"): ("tennis", "Tennis"),
    ("leisure", "swimming_pool"): ("swimming", "Piscine"),
    ("sport", "swimming"): ("swimming", "Piscine"),
    ("leisure", "golf_course"): ("golf", "Golf"),
    ("golf", "driving_range"): ("golf", "Practice de golf"),
    ("sport", "golf"): ("golf", "Golf"),
    ("leisure", "horse_riding"): ("horse", "Équitation"),
    ("sport", "equestrian"): ("horse", "Équitation"),
    ("sport", "squash"): ("squash", "Squash"),
    ("sport", "badminton"): ("squash", "Badminton"),
    ("sport", "boules"): ("petanque", "Pétanque"),
    ("sport", "petanque"): ("petanque", "Pétanque"),
    ("amenity", "bicycle_rental"): ("bike", "Location de vélos"),
    ("service:bicycle:rental", "yes"): ("bike", "Location de vélos"),
    ("rental", "bicycle"): ("bike", "Location de vélos"),
    ("rental", "mtb"): ("bike", "Location de VTT"),
    ("rental", "ebike"): ("bike", "Location de vélos"),
}
# Cafés et bars qui sont en fait un bowling ou une salle de billard (« Taverne-bowling du Plateau », « Snooker Time ») :
# OpenStreetMap ne leur met souvent pas le tag du sport. Reconnus par leur nom.
NAME_KINDS = [(re.compile(r"bowling", re.I), ("bowling", "Bowling")),
              (re.compile(r"snooker|billard|biljart|\bpool ?(hall|house|bar)\b", re.I), ("billiards", "Billard"))]
NAME_KIND_AMENITIES = ("bar", "pub", "cafe", "restaurant")
# Ces activités-là sont cherchées en UNE fois dans toute la Belgique (pas seulement à 12 km des grandes villes), puis
# rangées dans la grande ville la plus proche (à 12 km au plus) ou, sinon, dans la commune la plus proche (communes.json).
ACT_KINDS = {"bowling", "escape", "karting", "laser", "trampoline", "climbing", "padel", "icerink", "billiards", "arcade",
             "minigolf", "waterpark", "park", "zoo", "sky", "paintball", "axe", "adventure", "kayak", "wake", "ski", "cave",
             # 30/11/2026 : nouveaux types (l'app les connaît à partir de la version qui suit la 1.4.1 : TYPES-POUR-APP.md)
             "tennis", "swimming", "golf", "horse", "squash", "petanque", "bike"}
# Location de terrains (tennis, padel, squash) : un club peut être réservé à ses membres. On garde un club quand son site
# montre qu'on peut réserver sans être membre (Playtomic, « réserver un terrain », « niet-leden »…) ; sinon, il est écarté.
LOCATION = re.compile(r"playtomic|matchi\.(se|com)|padelmates|"
                      r"location (de|des|d'un) (terrains?|courts?|pistes?)|lou(er|ez) (un|des|nos|votre) (terrain|court|piste)|"
                      r"terrains? (de \w+ )?[àa] louer|courts? [àa] louer|"
                      r"(terrein|terreinen|baan|banen|veld|court)s? (te )?huren|huur (een|je|uw) (terrein|baan|veld|court)|"
                      r"verhuur van (terreinen|banen|velden)|"
                      r"non[- ]membres?|sans (être|etre) membre|niet[- ]leden|zonder lidmaatschap|gastspeler|"
                      r"ouvert [àa] tous|accessible [àa] tous|open voor iedereen|open to everyone|non-members", re.I)
# Location de vélos : dit clairement sur le site (un magasin de vélos ne loue pas toujours)
VELO_LOC = re.compile(r"location (de |d')?(v[ée]los?|vtt|e-?bikes?)|lou(er|ez) (un|des|votre) (v[ée]lo|vtt)|v[ée]los? [àa] louer|"
                      r"fietsverhuur|fiets(en)? (te )?huren|huur (een|je|uw) fiets|e-?bike ?verhuur|verhuur van fietsen|"
                      r"bike rental|rent a bike|bikes? for rent|fahrradverleih|fahrrad mieten", re.I)
# Équitation : seulement les centres où l'on peut venir faire une balade ou une initiation (pas les pensions pour chevaux,
# les élevages ni les clubs) : le site doit le dire.
BALADE = re.compile(r"balades?\b|promenades?\b|randonn[ée]es?\b|initiation|bapt[êe]me|"
                    r"buitenrit|bosrit|strandrit|wandelrit|proefles|tocht(en)? te paard|paardrijtocht|"
                    r"trail ?ride|horse ?ride|ausritt|wanderritt", re.I)
HORSE_SKIP = re.compile(r"\bstal\b|stallen|stables?\b|stud\b|pension|fokkerij|[ée]levage|sellerie|th[ée]rap|coaching|"
                        r"pon(e)?y|ruitersclub|rijvereniging|landelijke|paardensport|horse ?shop|veterin|dressage|hippo|"
                        r"mar[ée]chal|hoefsmid|transport", re.I)
# piscines : celles d'un camping, d'un hôtel ou d'un parc de vacances sont pour leurs clients
POOL_NAME = re.compile(r"piscine|zwembad|schwimm|\bbad\b|bad$|baden|bains|aqua|nautique|natation|\bpool\b|bassin|"
                       r"sportoase|lago|calypso|olympi", re.I)
POOL_SKIP = re.compile(r"sunclass|center ?parcs|sunparks|landal|roompot|vakantie|camping|domaine de|resort|holiday|"
                       r"village de vacances|\bfit\b|coach|aquagym|b[ée]b[ée]s? nageurs|zwemschool|swim ?school|instructie|"
                       r"instituut|college|kollege|campus|universit|[ée]ducation physique|natura ?2000|"
                       r"zwemclub|swim(ming)? club|club de natation|cercle de natation|natation club|beluga|dauphins?\b|"
                       r"petit mousse|petit bleu|jonge dolfijnen", re.I)
# un bassin d'un complexe (« Koud buitenbad », « Overdekt zwembad ») : le complexe, lui, a son vrai nom
POOL_GENERIC = re.compile(r"^(koud|verwarmd|overdekt|openlucht|klein|groot|petit|grand)?\s*(buitenbad|binnenbad|zwembad|piscine|"
                          r"bassin|instructiebad|recreatiebad|peuterbad|pierebad|kinderbad|pataugeoire)$", re.I)
# baignade dans un lac ou un étang (en été) : ce n'est pas une piscine
BAIGNADE = re.compile(r"baignade|zwemvijver|zwemzone|zwemplas|\bplas\b|\blac\b|meer\b|[ée]tangs?\b|vijver|plage", re.I)
# vélos en libre-service (Villo!, Blue-bike…) : une borne, pas une sortie ; points vélo des gares, bibliothèques de vélos
BIKE_NETWORK = re.compile(r"villo|velo antwerpen|^velo$|blue-?bike|donkey|hoppin|hoppy|li ?bia ?v[ée]lo|libiavelo|swapfiets|"
                          r"mobit|urbee|billy|pony|dott|lime|bolt|cambio|remorquable|fietsambassade|nextbike|mobiel|de lijn", re.I)
BIKE_SKIP = re.compile(r"fietspunt|fietsbieb|fietsdepot|herstelpunt|fietsenstalling|parking|stalling|op wielekes|"
                       r"student|uhasselt|fietsatelier|decathlon|outlet|"
                       r"h[ôo]tel|\bb ?& ?b\b|g[îi]te|chambres? d'h[ôo]tes?|vakantie|camping|appartement|apartment|logies|guest ?house", re.I)
# golf : les clubs royaux et les cercles sont pour leurs membres
GOLF_SKIP = re.compile(r"royal|koninklijk|cercle|\bparcours\b|^parcours|members|championship course|executive course|"
                       r"^course\b|pitch (&|and) putt course", re.I)
# tennis et padel : ni un magasin, une école, ni un club privé (David Lloyd, Aspria)…
COURT_SKIP = re.compile(r"academy|acad[ée]mie|kids|enfants?|cordage|bespan|shop|winkel|magasin|david lloyd|aspria", re.I)
# … ni un stade, un circuit, un club de foot ou d'aviron qui a des courts à côté, sauf si son nom dit padel ou tennis
# (« Padelclub Circuit Zolder », « Racing Wetteren Tennis & Padel » sont de vrais clubs)
COURT_OTHER = re.compile(r"rugby|football|voetbal|\bkfc\b|\bfc\b|athl[ée]ti|circuit|racing|v[ée]lodrome|stadion|stadium|"
                         r"nautique|aviron|rowing|roeiclub|yacht", re.I)
# fermé pour de bon (le nom le dit), ou nom vide
FERME = re.compile(r"\((gesloten|ferm[ée]e?|closed|geschlossen)\)|d[ée]finitivement ferm|definitief gesloten|permanently closed", re.I)
# un terrain de club numéroté (« Court 1 », « Terrain 3 », « Baan 2 ») n'est pas un lieu
PITCH_NUMBER = re.compile(r"^\s*(court|terrain|baan|veld|piste|padel|tennis|squash|pitch|field)\s*(n°|nr\.?|#)?\s*\w{0,2}\d+\w?\s*$", re.I)
# un club (membres seulement) n'est pas une sortie : kayak, ski nautique, paintball
CLUB_NAME = re.compile(r"\bclub\b|royal|cercle|vereniging|\bkcc?\b|\bvzw\b|\basbl\b|kano|kajak ?club|kayak ?club|ski ?club|"
                       r"school|ecole|organisatie", re.I)
# padel : les salles de padel s'appellent souvent « Padel Club » (ouvertes à tous) ; les clubs de tennis, eux, sont pour leurs membres
TENNIS_CLUB = re.compile(r"tennis ?club|tennisclub|\bk?t\.?c\.?(?=\s|$)|\bk?t\.?p\.?c\b|\bthc\b|hockey|maccabi|lawn|"
                         r"royal|\bbc\b|billard club|bowling club|biljartclub|sport club", re.I)
# fermes pour enfants, plaines de jeux, salles de jeux d'argent : pas une sortie entre potes
KIDS_OR_BETS = re.compile(r"kinderboerderij|boerderij|hoeve|kippen|ferme p[ée]dagogique|asinerie|speel(dorp|tuin|park|plein)|"
                          r"plaine de jeux|springkast|ladbrokes|napoleon ?games|betfirst|golden ?palace|circus|jackpot|"
                          r"biblioth[eè]que|cafetaria", re.I)
# tous les bars (OpenStreetMap) seulement dans ces villes, jusqu'à ce rayon (km) : ailleurs, les bars sont choisis à la main
BAR_CITIES = {"Liège": 6.5}
BAR_KINDS = {("amenity", "bar"): ("bar", "Bar"), ("amenity", "pub"): ("bar", "Bar"), ("amenity", "biergarten"): ("bar", "Bar")}
IN_TOWN = {"museum", "theatre"}  # ces types-là : seulement « en ville » ; les autres : jusqu'à ACT_KM
# sans site web : souvent privé, fermé ou minuscule
NEEDS_SITE = {"padel", "sauna", "zoo", "park", "billiards", "club", "cinema", "concert", "theatre", "karaoke",
              "sky", "paintball", "axe", "adventure", "kayak", "wake", "ski", "cave",
              "tennis", "golf", "horse", "squash", "petanque", "bike"}     # piscines : voir POOL_NAME
# s'applique au texte « à plat » (sans accents ni caractères invisibles, voir _flat) : « Str<invisible>ip » ne passe pas
SKIP_NAME = re.compile(r"casino|poker|paris sportifs|loto|prive|private|ecole|school|schule|lycee|athenee|institut|"
                       r"\bhotel\b(?! de ville)|fitness|basic.fit|kinesith|\bkine\b|thermes? de|(?<![a-z])sex|massage|"
                       r"strip|gentlem[ae]n|go-?go|peep|swing|libertin|echangis|erot|lap ?danc|cabaret priv|porn|xxx|"
                       r"bdsm|fetish|escort|bordel|bordeel|playboy|adult|hostess|\bseks|naakt|pole ?danc|table ?danc|red ?light|darkroom|"
                       r"cruising|lingerie|cam ?girl|naturis|men only|\bnazi|hitler|fuck", re.I)
# tags OSM qui demandent une relecture à la main, quel que soit le type retenu (un club qui se dit aussi « bowling »…)
REVIEW_TAGS = {("amenity", "nightclub"), ("amenity", "karaoke_box"), ("leisure", "sauna"), ("amenity", "public_bath"),
               ("leisure", "adult_gaming_centre"), ("amenity", "hookah_lounge")}
NEVER_TAGS = {("amenity", "stripclub"), ("amenity", "swingerclub"), ("amenity", "brothel"), ("shop", "erotic"),
              ("amenity", "love_hotel"), ("amenity", "casino"), ("amenity", "gambling")}
# types où l'alcool et la nuit dominent : affichés seulement une fois relus à la main (lieux_villes_revue.json, « clubs_ok »)
NEEDS_REVIEW = {"club", "karaoke"}
MAX_PER_KIND = 250                  # lieux d'un même type dans une même ville, au plus
SAUNA_SKIP = re.compile(r"gay|for men|hommes", re.I)
SCRIPTS = re.compile(r"[\u0370-\u03ff\u0400-\u04ff]")    # grec, cyrillique : « Ѕtrip » avec un S cyrillique   # saunas de rencontre (seulement pour les saunas)


def _flat(text):
    """Texte comparable : compatibilité Unicode (ｓｅｘ → sex), sans accents ni caractères invisibles, en minuscules."""
    t = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(c for c in t if unicodedata.category(c) not in ("Mn", "Cf", "Cc")).casefold()

_cache = json.loads(CACHE_FILE.read_text()) if CACHE_FILE.exists() else {}
# une image vérifiée peut être remplacée ensuite par son site : on revérifie toutes les images à chaque passage
_cache = {k: v for k, v in _cache.items() if not k.startswith("ok|")}


def save_cache():
    CACHE_FILE.write_text(json.dumps(_cache, ensure_ascii=False, indent=0))


def curl_json(url, data=None, tries=3, timeout=180):
    for k in range(tries):
        cmd = ["curl", "-s", "--max-time", str(timeout), "-A", UA, "-H", "Accept: application/json"]
        cmd += ["--data-urlencode", "data=" + data, url] if data else [url]
        r = subprocess.run(cmd, capture_output=True)
        try:
            return json.loads(r.stdout)
        except Exception:
            time.sleep(10 * (k + 1))
    raise RuntimeError(f"pas de réponse lisible de {url[:60]}")


def nearest_city(lat, lon, max_km=None):
    best = min(CITIES, key=lambda c: _km([lat, lon], [c[1], c[2]]))
    d = _km([lat, lon], [best[1], best[2]])
    limit = best[3] if max_km is None else max_km
    return (best[0], d) if d <= limit else (None, d)


# ------------------------------------------------------------------ OpenStreetMap
OVERPASS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter",
            "https://overpass.private.coffee/api/interpreter"]


def osm_city(name, lat, lon, town_km):
    key = f"osm|{name}"
    if key in _cache and _cache[key].get("day") == datetime.now().strftime("%Y-%m-%d"):
        return _cache[key]["elements"]
    stmts = []
    for (k, v), (kind, _) in OSM_KINDS.items():
        if kind in ACT_KINDS:
            continue             # cherchées une seule fois pour toute la Belgique (osm_belgium)
        r = town_km if kind in IN_TOWN else ACT_KM
        stmts.append(f'nwr(area.be)(around:{int(r * 1000)},{lat},{lon})["{k}"="{v}"];')
    if name in BAR_CITIES:
        for (k, v) in BAR_KINDS:
            stmts.append(f'nwr(area.be)(around:{int(BAR_CITIES[name] * 1000)},{lat},{lon})["{k}"="{v}"];')
    q = '[out:json][timeout:170];area["ISO3166-1"="BE"][admin_level=2]->.be;(' + "".join(stmts) + ");out tags center;"
    last = None
    vides = 0
    for url in OVERPASS:
        try:
            data = curl_json(url, q, tries=2)
            if "elements" in data and data["elements"] and not data.get("remark"):
                _cache[key] = {"day": datetime.now().strftime("%Y-%m-%d"), "elements": data["elements"]}
                save_cache()
                return data["elements"]
            # Réponse vide : un serveur à qui il manque la carte de la Belgique répond « 0 lieu » sans erreur
            # (le 25/11, Hasselt, Ypres et Waterloo ont ainsi perdu tous leurs lieux). On essaie le serveur suivant.
            if "elements" in data and not data["elements"] and not data.get("remark"):
                vides += 1
            last = data.get("remark") or "réponse vide"
        except Exception as ex:
            last = ex
        time.sleep(15)
    if vides == len(OVERPASS):
        return []            # tous les serveurs disent « rien » : c'est vraiment vide
    raise RuntimeError(f"OpenStreetMap indisponible pour {name} ({last})")


# les types d'avant le 30/11/2026 : leur requête reste la même (elle passe bien) ; les nouveaux sont demandés à part
TYPES_25_11 = {"bowling", "escape", "karting", "laser", "trampoline", "climbing", "padel", "icerink", "billiards", "arcade",
               "minigolf", "waterpark", "park", "zoo", "sky", "paintball", "axe", "adventure", "kayak", "wake", "ski", "cave"}


def osm_belgium():
    """Les activités entre potes de toute la Belgique (une fois par jour au plus, gardées en cache). Quatre requêtes
    légères plutôt qu'une lourde (le 30/11, la requête unique dépassait les 10 minutes des serveurs) ; si une seule
    échoue sur les 3 serveurs, rien n'est rendu (erreur) : une liste à moitié vide ne doit jamais remplacer la bonne."""
    key = "osm|Belgique|activites"
    if key in _cache and _cache[key].get("day") == datetime.now().strftime("%Y-%m-%d"):
        return _cache[key]["elements"]

    def stmts(kinds):
        # « sport=karting;10pin » : une valeur peut en contenir plusieurs, séparées par « ; ». Seulement les lieux qui ont un
        # nom (sans nom, ce n'est pas une sortie ; et il y a des milliers de piscines de jardin dans OpenStreetMap)
        return "".join(f'nwr(area.be)["{k}"~"(^|;){v}(;|$)"]["name"]' + ('["tourism"]' if kind == "cave" else "") + ";"
                       for (k, v), (kind, _) in OSM_KINDS.items() if kind in kinds)    # grottes : seulement celles qu'on visite
    parts = [
        ("activités", stmts(TYPES_25_11)),
        ("nouvelles activités", stmts(ACT_KINDS - TYPES_25_11)),
        # les terrains de padel et de tennis n'ont souvent pas de nom ; le centre sportif qui les entoure, si. On demande
        # les deux, avec leur emprise (« bb »), pour savoir quels centres ont des terrains (voir _terrains)
        ("terrains de padel et de tennis", 'way(area.be)["leisure"="pitch"]["sport"~"(^|;)(padel|tennis)(;|$)"];'
                                           'nwr(area.be)["leisure"~"^(sports_centre|sports_hall)$"]["name"];'
                                           'nwr(area.be)["club"~"^(sport|tennis|padel)$"]["name"];'),
        ("cafés-bowlings et billards", 'nwr(area.be)["amenity"~"^(bar|pub|cafe|restaurant)$"]["name"~"bowling|snooker|billard|biljart|pool",i];'),
    ]
    els, vus = [], set()
    for nom, st in parts:
        q = '[out:json][timeout:600];area["ISO3166-1"="BE"][admin_level=2]->.be;(' + st + ");out tags bb;"
        data, last = None, None
        for url in OVERPASS:
            try:
                d = curl_json(url, q, tries=2, timeout=660)
                if "elements" in d and d["elements"] and not d.get("remark"):
                    data = d
                    break
                last = d.get("remark") or "réponse vide"
            except Exception as ex:
                last = ex
            time.sleep(30)
        if data is None:
            raise RuntimeError(f"OpenStreetMap indisponible pour la Belgique ({nom} : {last})")
        print(f"  Belgique, {nom} : {len(data['elements'])} éléments")
        for e in data["elements"]:
            if (e.get("type"), e.get("id")) not in vus:
                vus.add((e.get("type"), e.get("id")))
                els.append(e)
    _cache[key] = {"day": datetime.now().strftime("%Y-%m-%d"), "elements": els}
    save_cache()
    return els


def _tag(t, k, v):
    """La valeur du tag k contient v (« sport=karting;10pin » contient « karting »)."""
    return v in [x.strip() for x in str(t.get(k) or "").split(";")]


def _centre(el):
    """Le point d'un lieu : un nœud a lat/lon ; un chemin ou une relation, son centre (« center ») ou le milieu de son emprise."""
    if el.get("lat") is not None and el.get("lon") is not None:
        return el["lat"], el["lon"]
    c = el.get("center") or {}
    if c.get("lat") is not None and c.get("lon") is not None:
        return c["lat"], c["lon"]
    b = el.get("bounds") or {}
    try:
        return (float(b["minlat"]) + float(b["maxlat"])) / 2, (float(b["minlon"]) + float(b["maxlon"])) / 2
    except (KeyError, TypeError, ValueError):
        return None, None


def _terrains(els):
    """Les centres sportifs nommés qui ont, dans leur emprise, des terrains de padel ou de tennis sans nom :
    {"way/123": {"padel", "tennis"}}. Le plus petit centre qui contient le terrain l'emporte (un club dans un grand parc)."""
    def emprise(e):
        b = e.get("bounds") or {}
        try:
            return float(b["minlat"]), float(b["minlon"]), float(b["maxlat"]), float(b["maxlon"])
        except (KeyError, TypeError, ValueError):
            return None
    centres = []
    for e in els:
        t = e.get("tags", {})
        if t.get("name") and (t.get("leisure") in ("sports_centre", "sports_hall") or t.get("club") in ("sport", "tennis", "padel")):
            b = emprise(e)
            propres = {x.strip() for x in str(t.get("sport") or "").split(";") if x.strip()}
            if propres and not propres & {"tennis", "padel", "multi", "squash", "badminton", "racquet", "table_tennis"}:
                continue             # un club de foot, un circuit, un stade : ses courts voisins ne font pas de lui un tennis
            if b and (b[2] - b[0]) < 0.01 and (b[3] - b[1]) < 0.015:         # plus d'1 km de large : pas un club
                centres.append(((b[2] - b[0]) * (b[3] - b[1]), b, f"{e.get('type')}/{e.get('id')}"))
    centres.sort()
    grille = {}
    for c in centres:                                                     # rangés par carreau de 0,05° pour aller vite
        b = c[1]
        for i in range(int(b[0] * 20), int(b[2] * 20) + 1):
            for j in range(int(b[1] * 20), int(b[3] * 20) + 1):
                grille.setdefault((i, j), []).append(c)
    out = {}
    for p in els:
        t = p.get("tags", {})
        if t.get("leisure") != "pitch" or t.get("name"):
            continue
        sports = {s for s in ("padel", "tennis") if _tag(t, "sport", s)}
        la, lo = _centre(p)
        if not sports or la is None:
            continue
        dedans = [c for c in grille.get((int(la * 20), int(lo * 20)), []) if c[1][0] <= la <= c[1][2] and c[1][1] <= lo <= c[1][3]]
        if dedans:
            out.setdefault(min(dedans)[2], set()).update(sports)
    return out


def _sans_scripts(page, limite=400_000):
    """La page sans ses scripts ni ses styles, en un seul passage (une expression « <script.*?</script> » mettait des heures
    sur une page piégée pleine de « <script » jamais fermés : revue de sécurité du 30/11/2026)."""
    page = page[:limite]
    low = page.lower()
    morceaux, pos = [], 0
    for m in re.finditer(r"<(script|style|noscript)\b", low):
        if m.start() < pos:
            continue
        morceaux.append(page[pos:m.start()])
        fin = low.find("</" + m.group(1), m.end())
        fin = low.find(">", fin) if fin >= 0 else -1
        pos = len(page) if fin < 0 else fin + 1
    morceaux.append(page[pos:])
    return " ".join(morceaux)


def _site_dit(site):
    """Ce que dit la page d'accueil du site officiel : {"location": on peut réserver un terrain sans être membre,
    "balade": on peut venir faire une balade ou une initiation à cheval, "velo": on y loue des vélos}. Lu une fois, gardé en cache."""
    if re.match(r"https://(www\.)?playtomic\.(com|io)/clubs?/", site):
        return {"location": True, "balade": False, "velo": False}   # page de réservation Playtomic : ouverte à tous
    key = "dit|" + site
    vu = _cache.get(key)
    if isinstance(vu, dict) and str(vu.get("jour", "")) >= (datetime.now().date() - timedelta(days=30)).isoformat():
        return vu                    # relu tous les 30 jours : un club peut ouvrir (ou fermer) ses terrains
    flags = {"location": False, "balade": False, "velo": False}
    if not LOCAL_HOST.match(site):
        r = subprocess.run(["curl", "-sL", "--max-time", "15", "--max-redirs", "3", "--proto", "=http,https", "--proto-redir",
                            "=http,https", "--max-filesize", "3000000", "-A", "Mozilla/5.0 (Vivyo)", "--", site], capture_output=True)
        # le texte et les liens (un bouton « Réserver » mène souvent à Playtomic), sans les scripts ni les styles
        page = _sans_scripts(r.stdout.decode("utf-8", "ignore"))
        flags = {"location": bool(LOCATION.search(page)), "balade": bool(BALADE.search(page)), "velo": bool(VELO_LOC.search(page))}
    flags["jour"] = datetime.now().date().isoformat()
    _cache[key] = flags
    return flags


_COMMUNES = None


def nearest_commune(lat, lon, max_km=20):
    global _COMMUNES
    if _COMMUNES is None:
        try:
            _COMMUNES = [(c["nom"], c["lat"], c["lon"]) for c in json.loads((HERE / "communes.json").read_text())["communes"]
                         if isinstance(c.get("nom"), str) and c.get("lat") is not None and c.get("lon") is not None]
        except Exception:
            _COMMUNES = []
    best = min(_COMMUNES, key=lambda c: _km([lat, lon], [c[1], c[2]]), default=None)
    return best[0] if best and _km([lat, lon], [best[1], best[2]]) <= max_km else None


_FILLER = re.compile(r"\b(le|la|les|l|the|de|du|des|het|de|cafe|bar|pub|brasserie|taverne)\b")


def _same_place(a, b, km):
    """Même lieu : au même point (moins de 30 m), ou un nom qui se recoupe à moins de 300 m (« Le Cabinet » / « Cabinet »)."""
    if km < 0.01:
        return True
    if km >= 0.3:
        return False
    x, y = (re.sub(r"\s+", " ", _FILLER.sub(" ", re.sub(r"[^a-z0-9 ]", " ", _flat(n)))).strip() for n in (a, b))
    short, long_ = sorted((x, y), key=len)
    return bool(short) and (x == y or (len(short) >= 5 and len(short) >= 0.5 * len(long_) and short in long_))


def _meme_activite(a, b):
    """Deux fiches d'une même activité : même nom (sans accents ni ponctuation) ou même site (hors réseaux sociaux)."""
    nom = lambda x: re.sub(r"[^a-z0-9]", "", _flat(x.get("name")))
    if nom(a) and nom(a) == nom(b):
        return True
    from regles_lieux import PLATEFORMES, _site
    def page(x):                     # même domaine ET même page (deux salles sur le site de la commune : deux lieux)
        h, chemin = _site(x.get("website"))
        return (h, chemin) if h and not PLATEFORMES.search(h) and not re.search(r"sport\.vlaanderen|wallonie\.be", h) else None
    return page(a) is not None and page(a) == page(b)


def osm_address(t):
    street = " ".join(x for x in (t.get("addr:street"), t.get("addr:housenumber")) if x)
    town = " ".join(x for x in (t.get("addr:postcode"), t.get("addr:city")) if x)
    return ", ".join(x for x in (street, town) if x) or None


# un club (tennis, padel, squash, badminton, pétanque) : « Tennis Club », « TC », « Royal… », « Badmintonclub », « PC »
CLUB_COURT = re.compile(TENNIS_CLUB.pattern + r"|\bclub\b|\bk?tcp?\b|\bcercle\b|vereniging|\bk?bc\b|\bpc\b|"
                        r"petanqueclub|squashclub|badmintonclub|\bvzw\b|\basbl\b", re.I)


NEW_KINDS = {"tennis", "swimming", "golf", "horse", "squash", "petanque", "bike"}


def regles_activite(kind, t, nm, texts, club_txt, site, site_brut=None):
    """Règles des activités ajoutées le 30/11/2026 (tennis, piscines, golf, équitation, squash, pétanque, vélos, paddle) et
    du padel. Renvoie le type (éventuellement avec un libellé plus précis) ou None si le lieu n'est pas une sortie ouverte à tous.
    Le site officiel n'est lu (une fois, gardé en cache) que pour un club de tennis/padel/squash ou un centre équestre.
    « site » : le site du lieu s'il est sûr (le seul qu'on lit), sinon None ; « site_brut » : le site d'OSM tel quel."""
    site_brut = site_brut if site_brut is not None else site
    k0 = kind[0]
    flat = _flat(texts)
    sports = [x.strip() for x in str(t.get("sport") or "").split(";") if x.strip()]
    if len(nm.strip()) < 3 or FERME.search(flat):
        return None                  # « I », « Openluchtzwembad (gesloten) »
    if k0 in NEW_KINDS | {"padel", "billiards"} and re.search(r"h[ôo]tel(?! de ville)", flat):
        return None                  # « Pentahotel » : le billard ou la piscine d'un hôtel est pour ses clients
    nom_dit = re.search(r"padel|tennis", _flat(nm))
    if (k0 in NEW_KINDS - {"bike"} or (k0 == "padel" and not nom_dit)) and (t.get("shop") or t.get("craft") or t.get("office")):
        return None                  # un magasin (cordage de raquettes, articles de sport, sellerie…) n'est pas une sortie
    if k0 in ("tennis", "padel", "squash", "petanque") and PITCH_NUMBER.search(nm):
        return None                  # « Court 1 », « Terrain 3 » : un terrain d'un club, pas un lieu
    if k0 in ("tennis", "padel", "squash"):
        if COURT_SKIP.search(flat) or (not nom_dit and (COURT_OTHER.search(flat) or t.get("leisure") in (
                "stadium", "recreation_ground", "park", "track", "golf_course"))):
            return None              # stade, circuit, club de foot, académie, magasin : pas une location de terrain
        if k0 == "squash" and not re.search(r"squash|badminton", flat) and len(sports) > 3:
            return None              # salle omnisports de la commune (basket, volley, badminton…) : pas une sortie
        if k0 == "tennis" and len(sports) > 4 and "tennis" not in flat:
            return None              # grand complexe (football, athlétisme…) qui a aussi des courts
        # padel : même règle qu'avant le 30/11 (« Padel Club » est ouvert à tous ; « Tennis Club », « Royal… » non)
        if (TENNIS_CLUB.search(club_txt) if k0 == "padel" else CLUB_COURT.search(flat)):
            # un club : gardé seulement si son site montre qu'on peut réserver sans être membre (Playtomic…)
            if not site or not _site_dit(site).get("location"):
                return None
        if k0 == "squash" and "squash" not in sports and "squash" not in flat:
            return ("squash", "Badminton")
        if k0 == "squash" and ("badminton" in sports or "badminton" in flat):
            return ("squash", "Squash & badminton")
    if k0 == "swimming":
        if not (POOL_NAME.search(flat) or BAIGNADE.search(flat) or sports == ["swimming"]) or POOL_SKIP.search(flat) \
                or t.get("tourism") or POOL_GENERIC.match(nm.strip()):
            return None              # piscine d'un camping, d'un hôtel ou d'un parc de vacances, club, école de natation…
        if t.get("access") == "customers" and not site_brut and t.get("leisure") == "swimming_pool":
            return None
        if (not t.get("leisure") or t.get("access") == "permit" or t.get("swimming_pool") in ("plunge", "hot_tub", "wading")
                or re.search(r"fitness|aquagym", _flat(str(t.get("description") or "")))):
            return None              # un bâtiment sans plus, une piscine d'université (sur autorisation), un bassin d'hôtel
        if t.get("leisure") == "swimming_area" or (BAIGNADE.search(flat) and not POOL_NAME.search(flat)):
            return ("swimming", "Baignade en plein air")
    if k0 == "golf":
        if GOLF_SKIP.search(flat) or t.get("access") in ("private", "members"):
            return None              # golf royal ou cercle : pour ses membres ; « Parcours … » : un parcours d'un golf déjà listé
        if t.get("golf") == "driving_range" or re.search(r"\bpractice\b|driving range", flat):
            return ("golf", "Practice de golf")
        if re.search(r"boerengolf|golf ?box|indoor ?golf|simulat", flat):
            return ("golf", "Golf insolite")
    if k0 == "horse":
        if HORSE_SKIP.search(flat + " " + _flat(site_brut or "")):
            return None              # pension, élevage, sellerie, club…
        if not site or not _site_dit(site).get("balade"):
            return None              # on doit pouvoir y venir pour une balade ou une initiation
        return ("horse", "Équitation & balades")
    if k0 == "petanque":
        if not (t.get("indoor") == "yes" or t.get("leisure") == "sports_hall" or "building" in t
                or re.search(r"boulodrome|petanquehal|halle|indoor|couvert", flat)):
            return None              # seulement la pétanque couverte (un terrain dehors n'est pas une sortie)
        if CLUB_COURT.search(flat):
            return None
        return ("petanque", "Pétanque couverte")
    if k0 == "bike":
        reseau = _flat(" ".join(str(t.get(x) or "") for x in ("network", "brand", "operator", "name")))
        if (t.get("bicycle_rental") in ("docking_station", "dropoff_point", "key_dispensing_machine")
                or BIKE_NETWORK.search(reseau) or BIKE_SKIP.search(flat + " " + _flat(site_brut or ""))):
            return None              # borne Villo!, Blue-bike, point vélo d'une gare, hôtel, magasin à la chaîne : pas une sortie
        if t.get("amenity") != "bicycle_rental" and not re.search(r"verhuur|rental|location|huur|rent\b|louer", flat + " " + _flat(site or "")):
            if not site or not _site_dit(site).get("velo"):
                return None          # un magasin de vélos : seulement si son site dit qu'il en loue
        if _tag(t, "rental", "mtb") or re.search(r"\bvtt\b|\bmtb\b|mountain ?bike", flat):
            return ("bike", "Location de VTT")
    if k0 == "kayak" and (re.search(r"\bsup\b|stand.?up|paddle", flat) or _tag(t, "rental", "sup")):
        return ("kayak", "Stand-up paddle")
    if k0 == "bowling" and _tag(t, "sport", "9pin") and not _tag(t, "sport", "10pin") and "bowling" not in flat:
        return ("bowling", "Jeu de quilles")      # les cafés à quilles de Gaume (Karaquillos, La Fraternelle…)
    return kind


def osm_places():
    out = {}
    try:
        belgique = osm_belgium()
        print(f"  Belgique : {len(belgique)} activités OpenStreetMap à trier")
    except Exception as ex:
        print(f"  ! activités de toute la Belgique : {ex}", file=sys.stderr)
        belgique = []
    if not belgique:
        raise RuntimeError("activités de toute la Belgique : pas de réponse d'OpenStreetMap, rien n'est écrit")
    a_lire, rates = list(CITIES), []
    for essai in range(3):                       # OpenStreetMap saturé : les villes ratées sont reprises après une pause
        for c in a_lire:
            try:
                osm_city(*c)
            except Exception as ex:
                print(f"  ! {c[0]} : {ex}", file=sys.stderr)
                rates.append(c)
        if not rates:
            break
        a_lire, rates = rates, []
        print(f"  {len(a_lire)} ville(s) à reprendre dans 3 minutes", file=sys.stderr)
        time.sleep(180)
    else:
        if a_lire:
            # sans ses lieux de ville, une ville perdrait ses bars, musées et clubs dans l'app : on n'écrit rien
            raise RuntimeError("OpenStreetMap n'a pas répondu pour " + ", ".join(c[0] for c in a_lire) + " : rien n'est écrit, à relancer")
    terrains = _terrains(belgique)               # centres sportifs nommés qui ont des terrains de padel ou de tennis
    try:
        trouves = json.loads(REVIEW_FILE.read_text()).get("sites_trouves", {}) if REVIEW_FILE.exists() else {}
        trouves = {k: u for k, u in trouves.items() if isinstance(k, str) and isinstance(u, str) and re.match(r"https://[^\s\"<>]+$", u)}
    except Exception:
        trouves = {}
    for name, lat, lon, town_km in CITIES + [("Belgique", None, None, 0)]:
        els = belgique if name == "Belgique" else osm_city(name, lat, lon, town_km)    # déjà en cache
        n = 0
        for el in els:
            t = el.get("tags", {})
            nm = (t.get("name:fr") or t.get("name") or "").strip()
            plat, plon = _centre(el)
            if name == "Belgique" and f"{el.get('type')}/{el.get('id')}" in terrains:
                t = dict(t, sport=";".join(x for x in [t.get("sport")] + sorted(terrains[f"{el.get('type')}/{el.get('id')}"]) if x))
            # les noms seulement : une description (« pour enfants et adultes ») ferait sauter Walibi
            texts = " | ".join(str(t.get(f) or "") for f in ("name", "name:fr", "name:nl", "name:en", "alt_name", "brand"))
            if not nm or plat is None or SKIP_NAME.search(_flat(texts)) or t.get("access") in ("private", "no", "members"):
                continue
            if SCRIPTS.search(texts) or any(t.get(k) == v for (k, v) in NEVER_TAGS):
                continue             # alphabet mélangé (lettres déguisées) ou lieu pour adultes
            kind = next((OSM_KINDS[(k, v)] for (k, v) in OSM_KINDS if (_tag(t, k, v) if OSM_KINDS[(k, v)][0] in ACT_KINDS
                                                                        else t.get(k) == v)), None)
            if not kind and name == "Belgique" and t.get("amenity") in NAME_KIND_AMENITIES:
                kind = next((k for rx, k in NAME_KINDS if rx.search(nm)), None)      # « Taverne-bowling du Plateau »
            if not kind and name in BAR_CITIES:
                kind = next((BAR_KINDS[(k, v)] for (k, v) in BAR_KINDS if t.get(k) == v), None)
            if not kind or (name == "Belgique") != (kind[0] in ACT_KINDS):
                continue             # chaque lieu vient d'une seule requête : activités (Belgique) ou lieux de ville
            if kind[0] == "sauna" and (t.get("lgbtq") in ("primary", "only") or t.get("male") == "only"
                                       or t.get("nudism") == "obligatory" or SAUNA_SKIP.search(_flat(texts))):
                continue             # saunas pour adultes (lieux de rencontre) : pas pour une app dès 16 ans
            if t.get("disused") or t.get("abandoned") or "disused:amenity" in t:
                continue
            if kind[0] in ("kayak", "wake", "paintball", "ski") and CLUB_NAME.search(_flat(texts)):
                continue             # club réservé aux membres
            # padel : on ne lit que le nom (« Tero Padel Club Louise » est ouvert à tous, même hébergé par un « Royal Tennis Club »)
            club_txt = _flat(t.get("name") or "") if kind[0] == "padel" and "padel" in _flat(t.get("name") or "") else _flat(texts)
            if kind[0] in ("billiards", "bowling", "climbing") and TENNIS_CLUB.search(club_txt):
                continue             # club de billard, de bowling ou d'escalade : pour ses membres
            site = t.get("website") or t.get("contact:website") or t.get("url")
            if site and not site.startswith("http"):
                site = "https://" + site
            # site officiel ou page de réservation trouvés à la main quand OpenStreetMap n'en a pas (lieux_villes_revue.json)
            site = site or trouves.get(f"osm-{el['type']}-{el['id']}")
            # on ne croit ce que dit un site que s'il est celui du lieu (son domaine ressemble à son nom), une page de
            # réservation Playtomic ou un site relu à la main : n'importe qui peut écrire n'importe quel site dans OSM
            sur = bool(site) and (site in trouves.values() or own_site(nm, site)
                                  or bool(re.match(r"https://(www\.)?playtomic\.(com|io)/clubs?/", site)))
            kind = regles_activite(kind, t, nm, texts, club_txt, site if sur else None, site)
            if not kind:
                continue             # club réservé aux membres, piscine d'hôtel, borne Villo!, pension pour chevaux… (30/11/2026)
            bets = KIDS_OR_BETS.search(_flat(texts)) if name == "Belgique" else None
            if bets and not (bets.group(0) == "circus" and kind[0] == "bowling"):
                continue             # ferme pour enfants, plaine de jeux, salle de jeux d'argent (un « Circus Bowling » reste un bowling)
            if kind[0] == "cave" and t.get("tourism") not in ("attraction", "museum") and t.get("fee") not in ("yes",):
                continue             # un trou dans un bois n'est pas une visite : seulement les grottes qu'on visite
            if kind[0] == "ski" and t.get("landuse") != "winter_sports" and t.get("leisure") not in ("sports_centre",):
                continue             # une piste de fond dans un champ n'est pas une sortie : stations et pistes couvertes
            if kind[0] == "climbing" and not (t.get("leisure") in ("sports_centre", "fitness_centre")
                                              or t.get("indoor") == "yes" or "building" in t):
                continue             # un rocher n'est pas une sortie en ville : seulement les salles
            if kind[0] == "sauna" and t.get("amenity") == "public_bath" and t.get("bath:type") not in (None, "thermal", "hammam", "onsen"):
                continue
            if kind[0] in NEEDS_SITE and not site and not (kind[0] == "padel" and "padel" in _flat(nm)
                                                            and not TENNIS_CLUB.search(_flat(nm))):
                continue             # (une salle « … Padel … » qui n'est pas un club de membres passe sans site : 30/11)
            city, _ = nearest_city(plat, plon, max_km=ACT_KM + 1)
            if name == "Belgique" and not city:
                city = nearest_commune(plat, plon) or t.get("addr:city")
                if not city:
                    continue
            pid = f"osm-{el['type']}-{el['id']}"
            review = kind[0] not in NEEDS_REVIEW and kind[0] != "sauna" and any(t.get(k) == v for (k, v) in REVIEW_TAGS)
            out[pid] = {"_review": review,
                "id": pid, "name": nm, "kind": kind[0], "kind_label": kind[1],
                "city": city or t.get("addr:city") or name, "address": osm_address(t),
                "lat": plat, "lon": plon, "website": site, "hours": t.get("opening_hours"),
                "image": None, "wikidata": t.get("wikidata"), "osm_image": t.get("image") or t.get("wikimedia_commons"),
            }
            n += 1
        print(f"  {name} : {n} lieux OpenStreetMap")
        time.sleep(4)            # politesse envers les serveurs gratuits d'OpenStreetMap
    return out


# ------------------------------------------------------------------ Wikidata
def sparql(query):
    url = "https://query.wikidata.org/sparql?format=json&query=" + quote(query)
    return curl_json(url, timeout=120)["results"]["bindings"]


MUSEUMS_Q = """SELECT ?item ?itemLabel ?coord ?image ?site ?links ?admLabel WHERE {
  ?item wdt:P31/wdt:P279* wd:Q33506 ; wdt:P17 wd:Q31 ; wdt:P625 ?coord .
  FILTER NOT EXISTS { ?item wdt:P576 ?end } FILTER NOT EXISTS { ?item wdt:P3999 ?closed }
  OPTIONAL { ?item wdt:P18 ?image } OPTIONAL { ?item wdt:P856 ?site } OPTIONAL { ?item wdt:P131 ?adm }
  ?item wikibase:sitelinks ?links .
  SERVICE wikibase:label { bd:serviceParam wikibase:language "fr,nl,en". } }"""


NOT_VISIT = re.compile(r"^(ancienne )?maison (personnelle )?et atelier|^maison personnelle", re.I)


def wd_coord(s):
    m = re.match(r"Point\(([-\d.]+) ([-\d.]+)\)", s)
    return (float(m.group(2)), float(m.group(1))) if m else (None, None)


def wikidata_photos(qids):
    """Photo Commons (P18) des lieux OpenStreetMap reliés à Wikidata (salles de concert, cinémas, théâtres…)."""
    qids = sorted({q for q in qids if isinstance(q, str) and re.fullmatch(r"Q[0-9]{1,12}", q)})
    out = {}
    for i in range(0, len(qids), 150):
        vals = " ".join("wd:" + q for q in qids[i:i + 150])
        try:
            # ordre fixe : la même photo à chaque passage (sinon un 2e P18 ajouté par n'importe qui pourrait passer devant)
            rows = sparql("SELECT ?item ?image WHERE { VALUES ?item { " + vals + " } ?item wdt:P18 ?image . } ORDER BY ?item ?image")
        except Exception as ex:
            print(f"  ! Wikidata (photos) : {ex}", file=sys.stderr)
            continue
        for r in rows:
            out.setdefault(r["item"]["value"].rsplit("/", 1)[-1], []).append(r["image"]["value"])
    return out


def wikidata_museums():
    rows = sparql(MUSEUMS_Q)
    items = {}
    for r in rows:
        qid = r["item"]["value"].rsplit("/", 1)[-1]
        lat, lon = wd_coord(r["coord"]["value"])
        if lat is None:
            continue
        label = r["itemLabel"]["value"]
        if re.fullmatch(r"Q[0-9]+", label) or NOT_VISIT.search(label):
            continue                                  # pas de nom lisible, ou maison d'artiste privée (rangée « musée » par erreur)
        it = items.setdefault(qid, {"qid": qid, "name": label, "lat": lat, "lon": lon, "links": int(r["links"]["value"]),
                                    "images": [], "site": None, "town": None})
        town = r.get("admLabel", {}).get("value", "")
        if town and not it["town"] and not re.fullmatch(r"Q[0-9]+", town):
            it["town"] = re.sub(r"[\x00-\x1f\x7f]", " ", town).strip()[:60]
        if "image" in r and r["image"]["value"] not in it["images"]:
            it["images"].append(r["image"]["value"])
        if "site" in r and not it["site"]:
            it["site"] = r["site"]["value"]
    return items


# Incontournables : les lieux les plus connus de chaque ville (nombre de langues de Wikipédia), seulement des types
# qu'on visite (place, cathédrale, beffroi, parc, château…). Les musées sont à part ; jamais une gare, une école,
# une institution, un événement ou une commune.
SIGHTS_Q = """SELECT ?item ?itemLabel ?coord ?links (SAMPLE(?img) AS ?image) (SAMPLE(?s) AS ?site)
  (GROUP_CONCAT(DISTINCT ?cl; separator="|") AS ?classes) WHERE {
  SERVICE wikibase:around { ?item wdt:P625 ?coord . bd:serviceParam wikibase:center "Point(%LON% %LAT%)"^^geo:wktLiteral .
                            bd:serviceParam wikibase:radius "%R%" . }
  ?item wdt:P18 ?img ; wikibase:sitelinks ?links . FILTER(?links >= %MIN%)
  FILTER NOT EXISTS { ?item wdt:P576 ?end }
  OPTIONAL { ?item wdt:P856 ?s }
  ?item wdt:P31 ?c . ?c rdfs:label ?cl FILTER(LANG(?cl)="en")
  SERVICE wikibase:label { bd:serviceParam wikibase:language "fr,nl,en". }
} GROUP BY ?item ?itemLabel ?coord ?links ORDER BY DESC(?links) LIMIT 250"""
SIGHT_OK = re.compile(r"grand place|town square|square|plaza|market square|cathedral|basilica|abbey|beguinage|béguinage|"
                      r"belfry|palace|château|castle|citadel|fort\b|fortress|town hall|city hall|urban park|\bpark\b|"
                      r"botanical garden|garden|zoo|aquarium|amusement park|theme park|opera house|theatre|concert hall|"
                      r"world heritage site|shopping arcade|arcade|covered passage|observation tower|tower|monument|"
                      r"memorial|landmark|tourist attraction|statue|sculpture|fountain|lake|viewpoint|harbour|"
                      r"beach|promenade|lighthouse|windmill|mill|atomium|exhibition hall|historic site|art nouveau|"
                      r"townhouse|manor house|mansion|gate|city gate|bridge|cemetery|church building", re.I)
SIGHT_NO = re.compile(r"municipality|city\b|big city|village|region|province|arrondissement|district|neighbo|"
                      r"university|school|college|academy|conservatory|institute|hospital|railway|station|metro|tram|"
                      r"government|parliament|senate|ministry|embassy|court of|headquarters|office building|"
                      r"organization|company|business|bank|broadcast|newspaper|library|archive|event|attack|treaty|"
                      r"war|battle|conference|festival|team|club|stadium|arena|prison|barracks|military|skyscraper|"
                      r"museum|gallery|hotel|restaurant|brewery|shop\b|street|road|motorway|stream|river\b|"
                      r"mosque|synagogue|temple|cemetery|administration|tower block|office|water tower|residential|science park|"
                     r"exhibition|transmitter|business park|industrial|factory", re.I)


# Brasseries qu'on peut visiter (visite guidée, salle de dégustation ou taverne sur place), choisies à la main :
# Wikidata ne dit pas si une brasserie reçoit le public. Valeur = nom affiché (None : celui de Wikidata).
BREWERIES = {
    "Q2345368": "Brasserie Cantillon",          # Bruxelles, musée bruxellois de la gueuze
    "Q97275006": "Brussels Beer Project",       # bar de la rue Dansaert
    "Q2754830": "Brasserie Timmermans",
    "Q1227102": "Oud Beersel",
    "Q2684279": "De Koninck, Antwerp City Brewery",
    "Q1179933": "Brouwerij De Halve Maan",
    "Q101422066": "Bourgogne des Flandres",
    "Q2473159": "Brouwerij Het Anker",
    "Q123133196": "Brasserie C",
    "Q105635811": "Kasteel Brouwerij Vanhonsebrouck",
    "Q2320696": "Brouwerij De Brabandere",
    "Q2164364": "Brouwerij Omer Vander Ghinste",
    "Q14622653": "Brasserie St-Feuillien",
    "Q3095874": "Brouwerij Hof ten Dormaal",
    "Q60849584": "Moulin-brasserie de l'abbaye de Floreffe",
}
BREW_KM = 15


def wikidata_breweries():
    q = ("SELECT ?item ?coord ?image ?site ?links WHERE { VALUES ?item { %s } ?item wdt:P625 ?coord ; wikibase:sitelinks ?links . "
         "OPTIONAL { ?item wdt:P18 ?image } OPTIONAL { ?item wdt:P856 ?site } }") % " ".join("wd:" + k for k in BREWERIES)
    out = {}
    for r in sparql(q):
        qid = r["item"]["value"].rsplit("/", 1)[-1]
        lat, lon = wd_coord(r["coord"]["value"])
        city = nearest_city(lat, lon, BREW_KM)[0] if lat is not None else None
        if not city:
            continue
        x = out.setdefault("wd-" + qid, {"id": "wd-" + qid, "name": BREWERIES[qid], "kind": "brewery",
                                         "kind_label": "Brasserie à visiter", "city": city, "address": None, "lat": lat,
                                         "lon": lon, "website": None, "hours": None, "image": None, "_images": [],
                                         "_links": int(r["links"]["value"])})
        if "image" in r and r["image"]["value"] not in x["_images"]:
            x["_images"].append(r["image"]["value"])
        if "site" in r and not x["website"]:
            x["website"] = r["site"]["value"].replace("http://", "https://", 1)
    print(f"  {len(out)} brasseries à visiter")
    return out


def wikidata_sights():
    out = {}
    for name, lat, lon, town_km in CITIES:
        minlinks = 8 if name in ("Bruxelles", "Anvers", "Gand", "Bruges", "Liège") else 3    # villes moyennes : moins connues à l'étranger
        q = SIGHTS_Q.replace("%LON%", str(lon)).replace("%LAT%", str(lat)).replace("%R%", str(town_km)).replace("%MIN%", str(minlinks))
        try:
            rows = sparql(q)
        except Exception as ex:
            print(f"  ! incontournables {name} : {ex}", file=sys.stderr)
            continue
        n = 0
        for r in rows:
            label, classes = r["itemLabel"]["value"], r["classes"]["value"]
            if re.fullmatch(r"Q[0-9]+", label) or not SIGHT_OK.search(classes) or SIGHT_NO.search(classes):
                continue
            if re.search(r"church building", classes, re.I) and not re.search(r"cathedral|basilica|abbey|heritage", classes, re.I) \
                    and int(r["links"]["value"]) < 30:
                continue          # une église ordinaire n'est pas un incontournable
            plat, plon = wd_coord(r["coord"]["value"])
            if plat is None:
                continue
            qid = r["item"]["value"].rsplit("/", 1)[-1]
            if any(x["city"] == name and x["name"].lower() == label.lower() and _km([x["lat"], x["lon"]], [plat, plon]) < 0.3
                   for x in out.values()):
                continue          # même lieu deux fois (deux éléments Wikidata pour la même porte)
            out["wd-" + qid] = {"id": "wd-" + qid, "name": label[0].upper() + label[1:], "kind": "sight",
                                "kind_label": "Incontournable", "city": name, "address": None, "lat": plat, "lon": plon,
                                "website": r.get("site", {}).get("value"), "hours": None, "image": None,
                                "_images": [r["image"]["value"]], "_links": int(r["links"]["value"])}
            n += 1
            if n >= 15:
                break
        print(f"  {name} : {n} incontournables")
        time.sleep(2)
    return out


def commons_meta(file_urls):
    """Pour des fichiers Commons (adresse Special:FilePath) : miniature 1000 px, auteur et licence. Gardé en cache."""
    todo = [u for u in file_urls if "cm|" + u not in _cache]
    for i in range(0, len(todo), 40):
        batch = todo[i:i + 40]
        titles = "|".join("File:" + unquote(u.rsplit("/", 1)[-1]).replace("_", " ") for u in batch)
        url = ("https://commons.wikimedia.org/w/api.php?action=query&format=json&prop=imageinfo"
               "&iiprop=url|size|extmetadata&iiurlwidth=1000&titles=" + quote(titles))
        try:
            data = curl_json(url, timeout=60)
        except Exception as ex:
            print(f"  ! Commons : {ex}", file=sys.stderr)
            continue
        norm = {n["to"]: n["from"] for n in data.get("query", {}).get("normalized", [])}
        by_title = {}
        for p in data.get("query", {}).get("pages", {}).values():
            ii = (p.get("imageinfo") or [{}])[0]
            meta = ii.get("extmetadata", {})
            lic = meta.get("LicenseShortName", {}).get("value", "")
            artist = re.sub(r"<[^>]+>", "", meta.get("Artist", {}).get("value", "")).strip() or "auteur inconnu"
            ok = (bool(ii.get("thumburl")) and bool(OK_LICENSES.match(lic)) and not BAD_TITLE.search(p.get("title", ""))
                  and ii.get("width", 0) >= 800 and ii.get("height", 0) >= 450)
            by_title[norm.get(p.get("title"), p.get("title"))] = (
                {"url": ii["thumburl"], "credit": f"{artist[:60]} / Wikimedia Commons, {lic}"} if ok else None)
        for u in batch:
            t = "File:" + unquote(u.rsplit("/", 1)[-1]).replace("_", " ")
            _cache["cm|" + u] = by_title.get(t)
        save_cache()
        time.sleep(1)
    return {u: _cache.get("cm|" + u) for u in file_urls}


# ------------------------------------------------------------------ photos des sites officiels
LOCAL_HOST = re.compile(r"^https?://(localhost|127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|169\.254\.|0\.|\[|[^/]*\.local\b)", re.I)


def site_photo(name, site):
    key = "site|" + site
    if key in _cache:
        return _cache[key]
    img = None
    if not LOCAL_HOST.match(site) and own_site(name, site):
        r = subprocess.run(["curl", "-sL", "--max-time", "15", "--max-redirs", "3", "--proto", "=http,https", "--proto-redir",
                            "=http,https", "--max-filesize", "3000000", "-A", "Mozilla/5.0 (Vivyo)", "--", site], capture_output=True)
        page = r.stdout.decode("utf-8", "ignore")
        try:
            img = best_image(page, site) if page else None
        except Exception:
            img = None
        if img and not is_image(img):
            img = None
    _cache[key] = img
    return img


def checked(url):
    if re.match(r"https://(upload|thumb)\.wikimedia\.org/", url):
        return True               # miniature donnée par l'API de Commons : pas besoin de la retélécharger (et Commons freine)
    key = "ok|" + url
    if key not in _cache:
        _cache[key] = is_image(url)
    return _cache[key]


# ------------------------------------------------------------------ assemblage
def main():
    started = time.time()
    print("Musées (Wikidata)…")
    museums = wikidata_museums()
    print(f"  {len(museums)} musées en Belgique")
    print("Incontournables (Wikidata)…")
    sights = wikidata_sights()
    print("Brasseries à visiter (Wikidata)…")
    breweries = wikidata_breweries()
    print("OpenStreetMap, ville par ville…")
    osm = osm_places()

    lieux = dict(sights)
    lieux.update(breweries)
    # 1) musées Wikidata : ceux « en ville » vont dans le guide de la ville, les autres gardent leur commune
    #    (l'app les montre « autour de moi » ; une commune devient un guide à partir de 8 lieux avec photo)
    for qid, m in museums.items():
        city, _ = nearest_city(m["lat"], m["lon"])
        city = city or m.get("town")
        if city:
            lieux["wd-" + qid] = {"id": "wd-" + qid, "name": m["name"], "kind": "museum", "kind_label": "Musée", "city": city,
                                  "address": None, "lat": m["lat"], "lon": m["lon"], "website": m["site"], "hours": None,
                                  "image": None, "_images": m["images"], "_links": m["links"]}
    try:
        chosen = json.loads((HERE / "lieux_choisis.json").read_text())["lieux"]
    except Exception:
        chosen = []
    # 2) OpenStreetMap : un musée qui a son Wikidata complète la fiche (adresse, horaires, site) ; le reste s'ajoute
    wd_imgs = wikidata_photos(p.get("wikidata") for p in osm.values() if p.get("wikidata") not in museums)
    for pid, p in osm.items():
        q = p.pop("wikidata", None)
        if q and "wd-" + q in lieux:
            w = lieux["wd-" + q]
            w["address"] = w["address"] or p["address"]
            w["hours"] = w["hours"] or p["hours"]
            w["website"] = w["website"] or p["website"]
            continue
        if q and q in museums and museums[q]["images"]:
            p["_images"] = museums[q]["images"]
        elif q and wd_imgs.get(q):
            p["_images"] = wd_imgs[q]
        if p["kind"] == "bar" and any(c.get("kind") == "bar" and c.get("lat") is not None and c.get("lon") is not None
                                      and _same_place(c.get("name"), p["name"], _km([c["lat"], c["lon"]], [p["lat"], p["lon"]]))
                                      for c in chosen):
            continue             # déjà choisi à la main (lieux_choisis.json), avec sa vraie photo et son texte
        dup = next((x for x in lieux.values() if x["kind"] == p["kind"] and (
            _same_place(x["name"], p["name"], _km([x["lat"], x["lon"]], [p["lat"], p["lon"]])) if p["kind"] == "bar"
            else _km([x["lat"], x["lon"]], [p["lat"], p["lon"]]) < 0.15
            # 30/11 : le même club noté deux fois (le club et ses courts, deux entrées d'un parc) à moins d'1 km
            or (p["kind"] in ACT_KINDS and _km([x["lat"], x["lon"]], [p["lat"], p["lon"]]) < 1.0 and _meme_activite(x, p)))), None)
        if dup:
            dup["address"] = dup["address"] or p["address"]
            dup["hours"] = dup["hours"] or p["hours"]
            continue
        lieux[pid] = p

    # revue à l'œil (lieux_villes_revue.json) : lieux exclus, et images de site refusées (logo, texte, affiche…)
    revue = json.loads(REVIEW_FILE.read_text()) if REVIEW_FILE.exists() else {}
    for k in revue.get("exclus", []):
        lieux.pop(k, None)
    refused = set(revue.get("photo_refusee", []))
    # meilleure photo Commons choisie à l'œil (celle de Wikidata est un logo, une bouteille, un portrait…)
    for k, f in revue.get("photo_choisie", {}).items():
        if k in lieux and isinstance(f, str) and f.startswith("http://commons.wikimedia.org/wiki/Special:FilePath/"):
            lieux[k]["_images"] = [f] + [u for u in lieux[k].get("_images", []) if u != f]

    # photo du site officiel choisie à l'œil sur une planche (celle que le robot prendrait seul est un logo, une affiche…).
    # Elle remplace tout le reste ; si elle disparaît du site, le lieu n'a plus de photo (jamais un retour au choix automatique)
    site_choice = {k: u for k, u in revue.get("photo_site", {}).items()
                   if isinstance(k, str) and isinstance(u, str) and re.match(r"https://[^\s\"<>]+$", u) and not LOCAL_HOST.match(u)}

    # 3) photos : Commons (photo du lieu dans Wikidata), sinon tag image d'OSM, sinon site officiel
    files = [u for x in lieux.values() for u in x.get("_images", [])[:2]]
    meta = commons_meta(files)
    print("Photos des sites officiels…")
    n_site = 0
    for x in lieux.values():
        if x["id"] in site_choice:
            x.pop("osm_image", None)
            x["image"] = site_choice[x["id"]] if checked(site_choice[x["id"]]) else None
            x["image_credit"] = None
            continue
        if x["id"] in refused:
            x.pop("osm_image", None)
            continue
        for u in x.get("_images", [])[:2]:
            m = meta.get(u)
            if m and checked(m["url"]):
                x["image"], x["image_credit"] = m["url"], m["credit"]
                break
        x.pop("osm_image", None)     # le tag « image » d'OSM n'est pas utilisé : n'importe qui peut y mettre n'importe quoi
        if not x["image"] and x.get("website"):
            img = site_photo(x["name"], x["website"])
            n_site += 1
            if n_site % 50 == 0:
                save_cache()
                print(f"  {n_site} sites lus")
            if img:
                x["image"] = img
    save_cache()

    # 4) ordre : par ville, les musées les plus connus d'abord (nombre de langues de Wikipédia)
    out, pending, n_kind = [], [], {}
    for x in lieux.values():
        # un site glissé dans OpenStreetMap ou Wikidata par n'importe qui : gardé seulement si son domaine ressemble au nom
        # du lieu ou a été relu à la main (lieux_villes_revue.json, « sites_ok »)
        if x["id"].startswith(("osm-", "wd-")) and x.get("website") and not own_site(x["name"], x["website"]):
            x["website"] = None
        # saunas : seulement ceux relus à l'œil (lieux_villes_revue.json, « saunas_ok ») ; un nouveau attend la revue
        if x["kind"] == "sauna" and x["id"] not in revue.get("saunas_ok", []):
            continue
        # clubs et karaokés (ou un lieu qui en porte le tag) : seulement ceux relus à la main (« clubs_ok »)
        if (x["kind"] in NEEDS_REVIEW or x.pop("_review", False)) and x["id"] not in revue.get("clubs_ok", []):
            pending.append(x)
            continue
        x.pop("_review", None)
        if not (49.49 <= x["lat"] <= 51.51 and 2.54 <= x["lon"] <= 6.41):
            continue             # hors de Belgique (coordonnées fausses dans Wikidata ou OpenStreetMap)
        n_kind[(x["city"], x["kind"])] = n_kind.get((x["city"], x["kind"]), 0) + 1
        if n_kind[(x["city"], x["kind"])] > MAX_PER_KIND:
            continue             # plafond : des centaines de faux lieux ne doivent pas gonfler le fichier de l'app
        # données venues d'ailleurs : seulement des liens web normaux (pas javascript:, tel:, une autre app…)
        if x.get("website") and not re.match(r"https?://[^\s\"<>]+$", x["website"]):
            x["website"] = None
        if x.get("image") and not re.match(r"https://[^\s\"<>]+$", x["image"]):
            x["image"] = None
        for f in ("name", "address", "hours"):
            if isinstance(x.get(f), str):
                x[f] = re.sub(r"[\x00-\x1f\x7f]", " ", x[f]).strip()[:200] or None
        if not x.get("name"):
            continue
        x.pop("_images", None)
        links = x.pop("_links", 0)
        x.update({"pitch": None, "offer": None, "partner": False, "instagram": None})
        x["_rank"] = -links
        out.append(x)
    # relecture : tout ce qui est nouveau ou a changé (nom, ville, site, photo) depuis la version enregistrée dans git
    sig = lambda x: (x["id"], x.get("name"), x.get("city"), x.get("website"), x.get("image"))
    try:
        committed = subprocess.run(["git", "-C", str(HERE), "show", "HEAD:lieux_villes.json"], capture_output=True, text=True).stdout
        before = {sig(x) for x in json.loads(committed)["lieux"]}
    except Exception:
        before = set()
    order = {c[0]: i for i, c in enumerate(CITIES)}
    out.sort(key=lambda x: (order.get(x["city"], 99), x["kind"], x["_rank"], x["name"]))
    for x in out:
        x.pop("_rank")
    OUT.write_text(json.dumps({
        "generated": datetime.now().isoformat(timespec="seconds"),
        "_aide": "Généré par build_lieux_villes.py (Wikidata + OpenStreetMap). Ne pas modifier à la main : "
                 "les lieux choisis à la main vont dans lieux_choisis.json.",
        "lieux": out}, ensure_ascii=False, indent=1), encoding="utf-8")
    with_img = sum(1 for x in out if x.get("image"))
    # Wikidata et OpenStreetMap sont modifiables par n'importe qui : chaque nouveau lieu avec photo se relit à l'œil
    # (planche) avant d'être poussé ; les refus vont dans lieux_villes_revue.json
    fresh = [x for x in out if sig(x) not in before]
    print(f"{sum(1 for x in fresh if x.get('image'))} lieux avec photo à relire (nouveaux ou changés depuis git) :")
    for x in fresh:
        if x.get("image"):
            print(f"  {x['city']} · {x['kind']} · {x['name']} · {x['image']}")
    print(f"{sum(1 for x in fresh if not x.get('image'))} lieux sans photo à relire (nom, ville, site) :")
    for x in fresh:
        if not x.get("image"):
            print(f"  {x['id']} · {x['city']} · {x['kind']} · {x['name']} · {x.get('website')}")
    print(f"{len(pending)} clubs ou karaokés en attente de relecture (« clubs_ok ») :")
    for x in pending:
        print(f"  {x['id']} · {x['city']} · {x['kind']} · {x['name']} · {x.get('website')}")
    print(f"{len(out)} lieux, dont {with_img} avec une vraie photo, en {int(time.time() - started)} s → {OUT.name}")


if __name__ == "__main__":
    main()
