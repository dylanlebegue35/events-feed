"""Règles des lieux (30/11/2026), utilisées par build_events.py (build_places, restos_osm) :

1. libelle_resto() : un libellé précis pour chaque resto (« Restaurant mexicain », « Brasserie », « Restaurant gastronomique »…),
   comme sur TheFork, d'abord d'après le tag « cuisine » d'OpenStreetMap, sinon d'après le nom (« Pizzeria Da Mario »,
   « Sushi Kyo », « Taverne du Lac »). Dans le doute, on garde « Restaurant » : un mauvais libellé est pire qu'aucun.
   L'app (1.4.1) range les restos en familles d'après des mots du libellé (TypesLieux.swift) : chaque libellé ci-dessous
   contient un de ces mots, sauf ceux listés dans TYPES-POUR-APP.md.

2. fusionner_doublons() : demande de Dylan (30/11, Vielsalm) : « Goûts et Merveilles » est le restaurant de « Contes de Salme »
   (même site, contesdesalme.be, 17 m plus loin). Règle : même site web (même domaine) à moins de 150 m = un seul lieu ;
   on garde le meilleur nom (celui qui correspond au site) et la meilleure photo.
"""
import math
import re
import unicodedata
from urllib.parse import urlsplit

# ------------------------------------------------------------------ 1. libellés des restos

# tag « cuisine » d'OpenStreetMap -> libellé (les valeurs d'OSM sont en anglais, séparées par « ; »)
CUISINES = {
    "italian": "Restaurant italien", "pizza": "Pizzeria", "pasta": "Restaurant italien", "italian_pizza": "Pizzeria",
    "neapolitan": "Pizzeria", "french": "Restaurant français", "regional": "Cuisine belge", "belgian": "Cuisine belge",
    "local": "Cuisine belge", "brasserie": "Brasserie", "bistro": "Bistro", "friture": "Friterie", "fries": "Friterie",
    "chinese": "Restaurant chinois", "cantonese": "Restaurant chinois", "sichuan": "Restaurant chinois", "dim_sum": "Restaurant chinois",
    "asian": "Restaurant asiatique", "wok": "Restaurant asiatique", "noodle": "Restaurant asiatique", "dumpling": "Restaurant asiatique",
    "japanese": "Restaurant japonais", "sushi": "Sushi", "ramen": "Ramen", "thai": "Restaurant thaï",
    "vietnamese": "Restaurant vietnamien", "pho": "Restaurant vietnamien", "korean": "Restaurant coréen",
    "taiwanese": "Restaurant asiatique", "indonesian": "Restaurant asiatique", "malaysian": "Restaurant asiatique",
    "filipino": "Restaurant asiatique", "cambodian": "Restaurant asiatique", "tibetan": "Restaurant asiatique",
    "indian": "Restaurant indien", "nepalese": "Restaurant indien et népalais", "pakistani": "Restaurant indien et pakistanais",
    "bangladeshi": "Restaurant indien", "sri_lankan": "Restaurant indien",
    "lebanese": "Restaurant libanais", "syrian": "Restaurant syrien", "turkish": "Restaurant turc", "kurdish": "Restaurant turc",
    "greek": "Restaurant grec", "moroccan": "Restaurant marocain", "couscous": "Restaurant marocain",
    "tunisian": "Restaurant tunisien", "algerian": "Restaurant algérien", "maghreb": "Restaurant marocain",
    "persian": "Restaurant iranien", "iranian": "Restaurant iranien", "afghan": "Restaurant afghan",
    "middle_eastern": "Restaurant oriental", "arab": "Restaurant oriental", "israeli": "Restaurant oriental",
    "armenian": "Restaurant oriental", "georgian": "Restaurant géorgien", "egyptian": "Restaurant oriental",
    "african": "Restaurant africain", "ethiopian": "Restaurant éthiopien", "eritrean": "Restaurant éthiopien",
    "senegalese": "Restaurant africain", "congolese": "Restaurant africain", "cameroonian": "Restaurant africain",
    "west_african": "Restaurant africain", "caribbean": "Restaurant antillais",
    "creole": "Restaurant créole",
    "mexican": "Restaurant mexicain", "tex-mex": "Restaurant mexicain", "tacos": "Restaurant mexicain", "taco": "Restaurant mexicain",
    "burrito": "Restaurant mexicain", "peruvian": "Restaurant péruvien", "brazilian": "Restaurant brésilien",
    "argentinian": "Restaurant argentin", "argentine": "Restaurant argentin", "colombian": "Restaurant colombien",
    "latin_american": "Restaurant latino", "american": "Restaurant américain",
    "spanish": "Restaurant espagnol", "tapas": "Tapas", "portuguese": "Restaurant portugais",
    "mediterranean": "Cuisine méditerranéenne", "german": "Restaurant allemand",
    "austrian": "Restaurant autrichien", "swiss": "Restaurant suisse",
    "polish": "Restaurant polonais", "russian": "Restaurant russe",
    "ukrainian": "Restaurant ukrainien", "romanian": "Restaurant roumain",
    "hungarian": "Restaurant hongrois", "dutch": "Restaurant néerlandais",
    "british": "Restaurant britannique", "irish": "Pub irlandais",
    "scandinavian": "Restaurant scandinave", "european": "Cuisine européenne",
    "burger": "Burgers", "steak_house": "Grill", "grill": "Grill", "meat": "Grill", "barbecue": "Grill", "bbq": "Grill",
    "chicken": "Grill", "rotisserie": "Grill", "seafood": "Poissons et fruits de mer", "fish": "Poissons et fruits de mer",
    "oyster": "Poissons et fruits de mer", "mussels": "Poissons et fruits de mer", "fish_and_chips": "Poissons et fruits de mer",
    "vegan": "Restaurant végétarien", "vegetarian": "Restaurant végétarien",
    "international": "Cuisine du monde", "fusion": "Cuisine fusion", "world": "Cuisine du monde",
    "fine_dining": "Restaurant gastronomique", "gourmet": "Restaurant gastronomique", "gastronomic": "Restaurant gastronomique",
    "kebab": "Pitas et kebabs", "doner": "Pitas et kebabs", "pita": "Pitas et kebabs", "gyros": "Restaurant grec",
    "sandwich": "Sandwicherie", "bagel": "Sandwicherie", "crepe": "Crêperie", "pancake": "Crêperie",
    "breakfast": "Brunch", "brunch": "Brunch", "fondue": "Fondue et raclette",
    "raclette": "Fondue et raclette", "poke": "Poké bowls",
    "hawaiian": "Poké bowls", "buffet": "Restaurant à buffet",
}

# Le nom, quand OpenStreetMap ne dit rien (ou quand Google dit seulement « Restaurant »). Dans l'ordre : la première
# règle qui correspond gagne (« Sushi Wok » est un resto à sushis ; « Pizzeria Napoli » une pizzeria).
# Le texte est comparé sans accents, en minuscules (voir _plat).
NOMS = [
    (r"\bgastronom|\bfine dining\b|\betoile\b", "Restaurant gastronomique"),
    (r"\bsushi|\bmaki\b|\bsashimi", "Sushi"),
    (r"\bramen\b", "Ramen"),
    (r"\bpizz|\bpinsa\b", "Pizzeria"),
    (r"\b(trattoria|osteria|ristorante|pasta|pastificio|italia|italiano|napoli|roma|sicilia|toscan[ae]?|piadin|gelateria|"
     r"antipasti|cucina|mamma mia|la dolce vita|bella vita|vapiano)\b|^(il|lo|da|dal|del|della|al|alla) ", "Restaurant italien"),
    (r"\b(japan|japon|japonais|izakaya|yakitori|teppan(yaki)?|tokyo|kyoto|osaka|samoura[iï]|wasabi|sakura|udon|gyoza|bento)\b",
     "Restaurant japonais"),
    (r"\b(thai|thailand|bangkok|siam|phuket|chiang mai)\b", "Restaurant thaï"),
    (r"\b(viet|vietnam|pho|saigon|hano[iï]|banh mi)\b", "Restaurant vietnamien"),
    (r"\b(korea|coree|coreen|seoul|bibimbap|kimchi|k-?food)\b", "Restaurant coréen"),
    (r"\b(chinois|chinese|chine|china|beijing|pekin|shanghai|canton|cantonais|hong kong|dim sum|mandarin|sichuan|szechuan)\b",
     "Restaurant chinois"),
    (r"\b(wok|bao|asia|asian|asiatique|noodles?|nouilles)\b", "Restaurant asiatique"),
    (r"\b(nepal|nepalais|himalaya|everest|katmandou|kathmandu)\b", "Restaurant indien et népalais"),
    (r"\b(india|inde|indien|tandoori?|curry|masala|maharaja|maharadja|taj mahal|bombay|mumbai|delhi|punjab|bollywood|"
     r"namaste|kashmir|cachemire|bengal)\b", "Restaurant indien"),
    (r"\b(mexic\w*|taco\w*|taqueria|burrito\w*|tex[- ]?mex|cantina|mariachi|azteca|sombrero|quesadilla|tortilla)\b",
     "Restaurant mexicain"),
    (r"\b(peru|perou|peruvien|ceviche|inca)\b", "Restaurant péruvien"),
    (r"\b(brasil|brazil|bresil|bresilien|rodizio|churrascaria)\b", "Restaurant brésilien"),
    (r"\b(argentin\w*|buenos aires|gaucho|parrilla|pampa)\b", "Restaurant argentin"),
    (r"\b(liban|libanais|lebanese|beyrouth|beirut|cedre|byblos|baalbek)\b", "Restaurant libanais"),
    (r"\b(tunis\w*|carthage|djerba|sousse|hammamet|sidi bou)\b", "Restaurant tunisien"),
    (r"\b(alger\w*|kabyl\w*|oran|constantine)\b", "Restaurant algérien"),
    (r"\b(maroc\w*|marrakech|marrakesh|fes|casablanca|agadir|tajine|tagine|couscous|atlas|riad|essaouira|tanger)\b",
     "Restaurant marocain"),
    (r"\b(syri\w*|damas|alep|aleppo)\b", "Restaurant syrien"),
    (r"\b(afghan\w*|kaboul|kabul)\b", "Restaurant afghan"),
    (r"\b(persan|perse|persia\w*|iran\w*|shiraz|tehran|teheran)\b", "Restaurant iranien"),
    (r"\b(ethiopi\w*|eritre\w*|abyssin\w*|addis)\b", "Restaurant éthiopien"),
    (r"\b(afri\w*|congo\w*|senegal\w*|camero?un\w*|kinshasa|dakar|abidjan|ivoir\w*|baobab|teranga|mama africa|yassa|mafe)\b",
     "Restaurant africain"),
    (r"\b(grec|grecque|greek|griek\w*|athen\w*|athena|santorin\w*|mykonos|crete|olymp\w*|acropol\w*|souvlaki|gyros|taverna|"
     r"syrtaki|sirtaki|zorba|hellas|ellada|kreta)\b", "Restaurant grec"),
    (r"\b(turc|turque|turkish|turk\w*|istanbul|anatoli\w*|bosphore|bosporus|ankara|izmir|lahmacun|pide)\b", "Restaurant turc"),
    (r"\b(kebab|kebap|doner|döner|durum|pitta?|shawarma|chawarma)\b", "Pitas et kebabs"),
    (r"\b(tapas|bodega|paella|iberic\w*|sevill\w*|madrid|barcelon\w*|andalu\w*|espan\w*|espagnol\w*|spanish|spaans)\b",
     "Restaurant espagnol"),
    (r"\b(portug\w*|lisbo\w*|bacalhau|churrasqueira|algarve)\b", "Restaurant portugais"),
    (r"\b(vegan|veggie|vegetari\w*|vegeta\w*|plant[- ]based)\b", "Restaurant végétarien"),
    (r"\b(poke|poké|hawai\w*)\b", "Poké bowls"),
    (r"\b(burger\w*|smash)\b", "Burgers"),
    (r"\b(steak\w*|grill\w*|bbq|barbecue|churrasc\w*|rotisserie|smokehouse|beefbar|beef|boucherie|vleesrestaurant|"
     r"spare ?ribs?|ribs)\b", "Grill"),
    (r"\b(poisson\w*|fish|seafood|crabe|homard|lobster|oyster|huitre\w*|moules|maree|marée|zeevruchten|visrestaurant|vishuis|"
     r"mosselen|fruits de mer|ecailler)\b", "Poissons et fruits de mer"),
    (r"\b(crepe\w*|creperie|galette\w*|pannenkoek\w*|pancake\w*|gaufre\w*|wafel\w*)\b", "Crêperie"),
    (r"\b(friterie|frituur|fritkot|frit\w*|friture)\b", "Friterie"),
    (r"\b(sandwich\w*|panini|bagel\w*|broodjes?)\b", "Sandwicherie"),
    (r"\b(brunch|breakfast|petit[- ]dejeuner|ontbijt)\b", "Brunch"),
    (r"\b(fondue|raclette|savoyard|savoie)\b", "Fondue et raclette"),
    (r"\b(brasserie|taverne|tavern)\b", "Brasserie"),
    (r"\b(bistro|bistrot)\b", "Bistro"),
]
_NOMS = [(re.compile(rx), lab) for rx, lab in NOMS]
# libellés de Google qui ne disent rien du resto (« Hôtel », « Station-service »…) : traités comme « Restaurant »
LIBELLES_VIDES = re.compile(r"^(restaurant|h[ôo]tel|complexe h[ôo]telier|station-service|[ée]picerie|magasin d'alimentation|"
                            r"boucherie|boulangerie|espace [ée]v[ée]nementiel|club de sport|[ée]tang de p[êe]che|temple.*|"
                            r"salle de r[ée]ception|traiteur|lieu|restauration)$", re.I)


def _plat(s):
    t = unicodedata.normalize("NFKD", str(s or ""))
    return "".join(c for c in t if unicodedata.category(c) not in ("Mn", "Cf", "Cc")).casefold().replace("’", "'")


def libelle_resto(cuisines=(), name="", label=None):
    """Le libellé d'un resto : d'abord le tag « cuisine » d'OSM, puis le libellé de Google s'il est précis, puis le nom."""
    for c in cuisines or ():
        c = str(c).strip().lower().replace(" ", "_")
        if c in CUISINES:
            return CUISINES[c]
    if label and not LIBELLES_VIDES.match(str(label).strip()):
        return label
    t = _plat(name)
    for rx, lab in _NOMS:
        if rx.search(t):
            return lab
    return "Restaurant"


# Ce que le resto dit de lui-même dans le titre et la description de son site (« Restaurant italien à Namur »,
# « Japans restaurant in Gent ») : lu en même temps que sa carte (restos_cartes), jamais le reste de la page (une
# brasserie peut servir des « pâtes à l'italienne »). Le mot qui vient en premier dans le texte gagne.
SITE_MOTS = [
    (r"gastronomi\w*|fine dining|[ée]toil[ée] (au )?michelin|michelin", "Restaurant gastronomique"),
    (r"italien\w*|italiaans\w*|italian|trattoria|osteria", "Restaurant italien"),
    (r"pizz\w*", "Pizzeria"),
    (r"japonais\w*|japans\w*|japanese|izakaya", "Restaurant japonais"),
    (r"sushi\w*", "Sushi"),
    (r"chinois\w*|chinees\w*|chinese", "Restaurant chinois"),
    (r"tha[iï]\b|tha[iï]landais\w*|thais\w*", "Restaurant thaï"),
    (r"vietnam\w*", "Restaurant vietnamien"),
    (r"cor[ée]en\w*|korean|koreaans\w*", "Restaurant coréen"),
    (r"indien\w*|indiaas\w*|indian\b|n[ée]palais\w*|nepalese", "Restaurant indien"),
    (r"libanais\w*|libanees\w*|lebanese", "Restaurant libanais"),
    (r"grec\b|grecque|grieks\w*|greek", "Restaurant grec"),
    (r"turc\b|turque|turks\w*|turkish", "Restaurant turc"),
    (r"marocain\w*|marokkaans\w*|moroccan", "Restaurant marocain"),
    (r"tunisien\w*|tunisian|tunesisch\w*", "Restaurant tunisien"),
    (r"alg[ée]rien\w*|algerian", "Restaurant algérien"),
    (r"mexicain\w*|mexicaans\w*|mexican", "Restaurant mexicain"),
    (r"p[ée]ruvien\w*|peruvian|peruaans\w*", "Restaurant péruvien"),
    (r"br[ée]silien\w*|brazilian|braziliaans\w*", "Restaurant brésilien"),
    (r"argentin\w*", "Restaurant argentin"),
    (r"africain\w*|afrikaans\w*|african", "Restaurant africain"),
    (r"[ée]thiopien\w*|ethiopian|ethiopisch\w*", "Restaurant éthiopien"),
    (r"espagnol\w*|spaans\w*|spanish|tapas", "Restaurant espagnol"),
    (r"portugais\w*|portugees\w*|portuguese", "Restaurant portugais"),
    (r"v[ée]g[ée]tarien\w*|vegetari\w*|v[ée]g[ée]talien\w*|vegan\w*", "Restaurant végétarien"),
    (r"restaurant de poissons?|poissonnerie|fruits de mer|seafood|visrestaurant|zeevruchten", "Poissons et fruits de mer"),
    (r"steak ?house|grill\w*|rotisserie|r[ôo]tisserie|restaurant de viandes?|vleesrestaurant", "Grill"),
    (r"burgers?", "Burgers"),
    (r"cr[êe]perie|cr[êe]pes|pannenkoeken\w*", "Crêperie"),
    (r"friterie|frituur|fritkot", "Friterie"),
    (r"fusion", "Cuisine fusion"),
    (r"cuisine belge|belgische keuken|belgian (food|cuisine)|cuisine du terroir|streekgerechten", "Cuisine belge"),
    (r"cuisine fran[çc]aise|franse keuken|french (food|cuisine|restaurant)|restaurant fran[çc]ais", "Restaurant français"),
    (r"brasserie", "Brasserie"),
    (r"bistro\w*", "Bistro"),
]
_SITE_MOTS = [(re.compile(r"(?<![a-z])(" + rx + ")", re.I), lab) for rx, lab in SITE_MOTS]


def cuisine_du_site(page):
    """Le type de cuisine annoncé dans le titre et la description d'une page d'accueil de resto, ou None."""
    if not page:
        return None
    import html as _html
    head = page[:200_000]
    morceaux = re.findall(r"(?is)<title[^>]*>(.{0,300}?)</title>", head)
    morceaux += re.findall(r'(?is)<meta[^>]{0,200}(?:name|property)=["\'](?:description|og:description|og:title)["\'][^>]{0,40}'
                           r'content=["\']([^"\']{0,400})', head)
    morceaux += re.findall(r'(?is)<meta[^>]{0,40}content=["\']([^"\']{0,400})["\'][^>]{0,40}(?:name|property)='
                           r'["\'](?:description|og:description|og:title)["\']', head)
    texte = _plat(_html.unescape(" | ".join(morceaux)))
    if not texte.strip():
        return None
    trouves = [(m.start(), lab) for rx, lab in _SITE_MOTS for m in [rx.search(texte)] if m]
    return min(trouves)[1] if trouves else None


# ------------------------------------------------------------------ 2. doublons : même site à moins de 150 m

# sites partagés par des lieux qui n'ont rien à voir (réseaux sociaux, plateformes de réservation, hébergeurs, annuaires)
PLATEFORMES = re.compile(r"(^|\.)(facebook\.com|fb\.me|fb\.com|instagram\.com|linktr\.ee|linktree\.com|tiktok\.com|twitter\.com|"
                         r"x\.com|google\.[a-z.]+|goo\.gl|g\.page|business\.site|wixsite\.com|wix\.com|weebly\.com|jimdo\w*\.com|"
                         r"wordpress\.com|blogspot\.com|webnode\.\w+|site123\.me|tripadvisor\.\w+|thefork\.\w+|lafourchette\.com|"
                         r"resengo\.com|zenchef\.com|formitable\.com|opentable\.\w+|ubereats\.com|deliveroo\.\w+|takeaway\.com|"
                         r"just-eat\.\w+|booking\.com|airbnb\.\w+|playtomic\.io|yelp\.\w+|ardennesrestos\.com|"
                         r"bit\.ly|linkr\.bio|beacons\.ai|carrd\.co|sites\.google\.com)$", re.I)
# un domaine partagé par plus de 3 lieux est un portail, une chaîne ou une institution (musées de Bruges, Beaux-Arts…) :
# deux de ses lieux voisins sont souvent deux lieux différents (Musée Oldmasters et Musée Fin-de-Siècle, à 0 m)
MAX_LIEUX_PAR_DOMAINE = 3
FUSION_KM = 0.15
# familles : on ne fusionne que dans une même famille (un café dans une salle d'escalade, la brasserie d'un cinéma :
# deux sorties différentes au même endroit, gardées toutes les deux)
FAMILLES = {"restaurant": "table", "bar": "table", "brunch": "table", "brewery": "table",
            "museum": "culture", "sight": "culture", "theatre": "culture", "cinema": "culture", "concert": "culture"}


def _famille(kind):
    return FAMILLES.get(kind, "activite" if kind not in ("club", "karaoke", "sauna", "insolite") else kind)


def _site(url):
    """(domaine sans www, chemin simplifié) ; chemin vide = page d'accueil (« /fr », « /index.php » comptent comme l'accueil)."""
    try:
        s = urlsplit(str(url or "").strip())
        host = (s.hostname or "").lower().removeprefix("www.")
    except ValueError:
        return None, None
    if not host or "." not in host:
        return None, None
    path = re.sub(r"/+$", "", s.path.lower())
    path = re.sub(r"/(index|home|accueil|start)(\.(php|html?|aspx?))?$", "", path)
    path = re.sub(r"^/(fr|nl|en|de|be|fr-be|nl-be|be-fr|be-nl)(?=/|$)", "", path)
    path = re.sub(r"^/cms$", "", path)
    return host, path


def _km(a, b):
    p = math.pi / 180
    x = (b[1] - a[1]) * p * math.cos((a[0] + b[0]) / 2 * p)
    y = (b[0] - a[0]) * p
    return 6371 * math.hypot(x, y)


# un nom d'association (« Mu.ZEE - De vrienden van het Kunstmuseum », « Studiecentrum voor… ») n'est pas le nom du lieu
ASSOCIATION = re.compile(r"vrienden|\bamis d|friends of|studiecentrum|\basbl\b|\bvzw\b|vereniging|fondation|stichting", re.I)


def _rang(p, own_site):
    """Plus petit = meilleure fiche : partenaire, choisie à la main, nom qui correspond au site, page d'accueil, photo, avis."""
    host, path = _site(p.get("website"))
    try:
        nom_du_site = bool(own_site(p.get("name"), p.get("website")))
    except Exception:
        nom_du_site = False
    return (0 if p.get("partner") is True else 1,
            0 if str(p.get("id", "")).startswith("vivyo-") else 1,
            1 if ASSOCIATION.search(_plat(p.get("name"))) else 0,
            0 if p.get("kind") == "brewery" else 1,      # la brasserie qu'on visite plutôt que son bar
            # une fiche connue de Google (ou notée) passe avant une fiche d'OpenStreetMap toute neuve : un nœud OSM créé exprès
            # avec le même site et le « bon » nom ne doit pas remplacer un vrai lieu (revue de sécurité du 30/11)
            0 if str(p.get("id", "")).startswith("g-") or (p.get("reviews") or 0) else 1,
            0 if nom_du_site else 1,
            0 if path == "" else 1,
            0 if p.get("image") else 1,
            -(p.get("reviews") or 0) if isinstance(p.get("reviews"), (int, float)) else 0,
            str(p.get("id", "")))


def fusionner_doublons(lieux, own_site=lambda name, url: False):
    """Même domaine de site, à moins de 150 m, même famille de lieux = un seul lieu. Renvoie (lieux, fusions) ;
    fusions = [(nom gardé, nom retiré, domaine)] pour le rapport. La fiche gardée prend la photo de l'autre si elle n'en a pas."""
    par_domaine = {}
    for i, p in enumerate(lieux):
        host, path = _site(p.get("website"))
        if host and not PLATEFORMES.search(host) and p.get("lat") is not None and p.get("lon") is not None:
            par_domaine.setdefault(host, []).append((i, path))
    retires, fusions = set(), []
    for host, xs in par_domaine.items():
        if len(xs) < 2 or len(xs) > MAX_LIEUX_PAR_DOMAINE:
            continue
        for a in range(len(xs)):
            for b in range(a + 1, len(xs)):
                (i, pi), (j, pj) = xs[a], xs[b]
                if i in retires or j in retires:
                    continue
                p, q = lieux[i], lieux[j]
                if _famille(p.get("kind")) != _famille(q.get("kind")):
                    continue
                choisi = lambda x: x.get("partner") is True or str(x.get("id", "")).startswith("vivyo-")
                if choisi(p) and choisi(q):
                    continue           # deux lieux choisis à la main : c'est voulu, on n'en retire aucun
                if _famille(p.get("kind")) == "activite" and p.get("kind") != q.get("kind"):
                    continue           # le mur d'escalade et la location de vélos d'un même centre : deux sorties
                if not (pi == pj or pi == "" or pj == ""):
                    continue           # deux pages différentes d'un même site (/catherine1, /catherine2) : deux lieux
                if pi != pj and _famille(p.get("kind")) == "culture":
                    continue           # un musée et la page d'un autre musée sur le même site (Gourmandise, Postes restantes)
                try:
                    d = _km((float(p["lat"]), float(p["lon"])), (float(q["lat"]), float(q["lon"])))
                except (TypeError, ValueError):
                    continue
                if d >= FUSION_KM:
                    continue
                garde, autre = (i, j) if _rang(p, own_site) <= _rang(q, own_site) else (j, i)
                g, o = lieux[garde], lieux[autre]
                if not g.get("image") and o.get("image"):
                    g["image"], g["image_credit"] = o["image"], o.get("image_credit")
                for f in ("address", "hours", "menu", "booking", "instagram"):
                    if not g.get(f) and o.get(f):
                        g[f] = o[f]
                retires.add(autre)
                fusions.append((g.get("name"), o.get("name"), host))
    # garde-fou : une règle qui fusionnerait d'un coup des centaines de lieux (site mal rempli partout dans OpenStreetMap,
    # bug) ne retire rien ; le rapport du robot le signale. Le 30/11, la règle en fusionnait 32 sur 8 500.
    if len(fusions) > max(80, len(lieux) // 50):
        return lieux, [("", "", f"garde-fou : {len(fusions)} fusions demandées, aucune faite")]
    return [p for k, p in enumerate(lieux) if k not in retires], fusions


def corriger_doublons_relus(lieux, relus):
    """Doublons vus à l'œil que la règle ci-dessus ne peut pas voir (un bar Google et la même adresse rangée « arcade » par
    OpenStreetMap : deux familles). `relus` = lieux_villes_revue.json → « doublons » : {id retiré: {"garde": id, "kind",
    "kind_label"}}. Rien n'est retiré si la fiche à garder n'est pas là : le lieu ne disparaît jamais."""
    par_id = {p.get("id"): p for p in lieux}
    retires = set()
    for retire, regle in relus.items():
        garde = par_id.get(regle.get("garde"))
        if garde is not None:           # fiche à garder absente : rien n'est retiré
            garde.update({f: regle[f] for f in ("kind", "kind_label") if regle.get(f)})
            retires.add(retire)
    return [p for p in lieux if p.get("id") not in retires]


# ------------------------------------------------------------------ 3. lieux ajoutés à la main (lieux_choisis.json)

def remplace_par_choisi(p, chosen, bar_km=0.3):
    """La fiche p (OpenStreetMap ou guide d'une ville) est-elle remplacée par un lieu choisi à la main ?
    - un coup de cœur « vivyo-… » (quelques-uns, relus un par un) : même type à moins de 300 m (bars : bar_km) ;
    - un lieu « ajout-… » (des centaines, 1/12/2026) : seulement les fiches qu'il nomme dans « remplace ». En ville, deux escape
      games sont souvent à 70 m l'un de l'autre : une simple distance en ferait disparaître un vrai."""
    pid = p.get("id")
    try:
        lat, lon = float(p["lat"]), float(p["lon"])
    except (KeyError, TypeError, ValueError):
        return False
    for c in chosen:
        if str(c.get("id", "")).startswith("ajout-"):
            if pid in (c.get("remplace") or []):
                return True
            continue
        try:
            d = _km((lat, lon), (float(c["lat"]), float(c["lon"])))
        except (KeyError, TypeError, ValueError):
            continue
        if p.get("kind") == c.get("kind") and d < (bar_km if p.get("kind") == "bar" else 0.3):
            return True
    return False
