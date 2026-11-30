# Types de lieux à intégrer dans l'app (robot du 30/11/2026)

Pour la session de l'app (`EventApp.swiftpm`). Le robot `events-feed` (branche `activites-30-11`) publie dans `places.json` :

- 7 nouveaux `kind` d'activités ;
- des libellés de restos plus précis (`kind_label`).

Rien n'est à changer dans l'app pour que ça marche : c'est pour que ce soit beau et complet.

## Ce que fait l'app en ligne (1.4 / 1.4.1) avec un `kind` inconnu

Vérifié dans le code de la 1.4.1 (`git show HEAD`).

- **Rien ne casse.** Le lieu est lu comme les autres (`BundledEvents.swift`) ; `_safe_place` du robot accepte ces `kind`.
- **Icône** : `mappin.circle.fill` (`Place.symbol`, `default`).
- **Titre** : le `kind_label` français du robot, dans toutes les langues (« Piscine » en néerlandais).
- **Rubrique** : son titre est ce même libellé (`Place.groupTitle`, `default: label`).
- **Ordre** : après les types connus (`kindOrder`, rang 99).
- **« À faire autour »** : ces lieux n'y apparaissent pas, car `AFaireAutourView.activites` ne les contient pas.
- **Carte** : ils n'y apparaissent pas non plus (seulement les filtres Bars et Restos).
- **Ailleurs** : ils apparaissent dans « Quand tu veux » (pastilles par type, guides des villes), dans la recherche des lieux et dans la bande « Entre potes, sans attendre » (tous les lieux proches, avec photo d'abord).

## 1. Les 7 nouveaux types d'activités

À ajouter dans :

- `AFaireAutourView.activites` ;
- `Filtre.types` ;
- `type(pour:)` ;
- `Place.symbol` ;
- `Place.groupTitle` ;
- `AppState.kindOrder`, par exemple juste après `"padel"`.

| `kind` | Titre de rubrique FR | NL | EN | DE | SF Symbol | Filtre |
|---|---|---|---|---|---|---|
| `tennis` | Tennis | Tennis | Tennis | Tennis | `tennisball.fill` | En plein air |
| `swimming` | Piscines | Zwembaden | Swimming pools | Schwimmbäder | `figure.pool.swim` | S'il pleut |
| `golf` | Golf et practice | Golf en driving range | Golf and driving ranges | Golf und Driving Range | `figure.golf` | En plein air |
| `horse` | Équitation et balades à cheval | Paardrijden en ritten te paard | Horse riding | Reiten und Ausritte | `figure.equestrian.sports` | En plein air, Sensations |
| `squash` | Squash et badminton | Squash en badminton | Squash and badminton | Squash und Badminton | `figure.squash` | S'il pleut |
| `petanque` | Pétanque couverte | Overdekte petanque | Indoor pétanque | Boule in der Halle | `smallcircle.filled.circle.fill` | S'il pleut |
| `bike` | Location de vélos et de VTT | Fiets- en mountainbikeverhuur | Bike and mountain bike rental | Fahrrad- und Mountainbike-Verleih | `bicycle` | En plein air |

### Libellés par lieu (`kind_label`, en français)

| `kind` | Libellés possibles |
|---|---|
| `tennis` | « Tennis » |
| `swimming` | « Piscine » |
| `golf` | « Golf », « Practice de golf », « Golf insolite » (boerengolf, golf en salle) |
| `horse` | « Équitation & balades » |
| `squash` | « Squash », « Badminton », « Squash & badminton » |
| `petanque` | « Pétanque couverte » |
| `bike` | « Location de vélos », « Location de VTT » |

Sur les cartes, l'app affiche ce libellé tel quel, en français. Mieux : afficher un libellé traduit par `kind`, le même que le titre de rubrique mais au singulier :

| `kind` | FR | NL | EN | DE |
|---|---|---|---|---|
| `tennis` | Tennis | Tennis | Tennis | Tennis |
| `swimming` | Piscine | Zwembad | Swimming pool | Schwimmbad |
| `golf` | Golf | Golf | Golf | Golf |
| `horse` | Équitation | Paardrijden | Horse riding | Reiten |
| `squash` | Squash et badminton | Squash en badminton | Squash and badminton | Squash und Badminton |
| `petanque` | Pétanque | Petanque | Pétanque | Boule |
| `bike` | Location de vélos | Fietsverhuur | Bike rental | Fahrradverleih |

### Mots de recherche pour `type(pour:)`

Mots sans accents, en minuscules ; la recherche compare le début du texte tapé.

| `kind` | Mots |
|---|---|
| `tennis` | `tennis`, `tennisbaan`, `tennisplatz`, `court de tennis` |
| `swimming` | `piscine`, `nager`, `natation`, `zwembad`, `zwemmen`, `swimming`, `swim`, `pool`, `schwimmbad`, `schwimmen`, `hallenbad` |
| `golf` | `golf`, `practice`, `driving range`, `golfbaan`, `golfplatz`, `boerengolf` (placer après `minigolf`) |
| `horse` | `cheval`, `chevaux`, `equitation`, `balade a cheval`, `manege`, `poney`, `paard`, `paardrijden`, `manege`, `horse`, `riding`, `pferd`, `reiten`, `ausritt` |
| `squash` | `squash`, `badminton` |
| `petanque` | `petanque`, `boules`, `boulodrome`, `jeu de boules`, `boule` |
| `bike` | `velo`, `vtt`, `location velo`, `location de velo`, `fiets`, `fietsverhuur`, `mountainbike`, `mtb`, `bike`, `ebike`, `e-bike`, `fahrrad`, `radverleih` |

Attention aux préfixes qui se marchent dessus : `velo` attrape aussi « velodrome », et `pool` ne doit pas passer avant un autre type. À vérifier à l'intégration.

### Filtres d'« À faire autour »

À ajouter dans `Filtre.types` :

- **Sensations** : `horse` ;
- **S'il pleut** : `swimming`, `squash`, `petanque` ;
- **En plein air** : `tennis`, `golf`, `horse`, `bike`.

### Le paddle

Pas de nouveau type pour le stand-up paddle. C'est `kind = "kayak"` avec le libellé « Stand-up paddle » : il apparaît donc déjà dans la 1.4.

Dans `type(pour:)`, ajouter `paddle`, `sup`, `stand up` aux mots de `kayak`.

## 2. Libellés des restos (`kind_label` des lieux `kind = "restaurant"`)

Le robot donne maintenant un libellé précis, comme sur TheFork. Il le tire du tag `cuisine` d'OpenStreetMap, sinon du nom (« Taqueria El Sol »), sinon du titre du site du resto. Dans le doute, il garde « Restaurant ».

Libellés produits : « Bistro », « Brasserie », « Brunch », « Burgers », « Crêperie », « Cuisine belge », « Cuisine du monde », « Cuisine européenne », « Cuisine fusion », « Cuisine méditerranéenne », « Fondue et raclette », « Friterie », « Grill », « Pitas et kebabs », « Pizzeria », « Poissons et fruits de mer », « Poké bowls », « Pub irlandais », « Ramen », « Restaurant afghan », « Restaurant africain », « Restaurant algérien », « Restaurant allemand », « Restaurant américain », « Restaurant antillais », « Restaurant argentin », « Restaurant asiatique », « Restaurant autrichien », « Restaurant britannique », « Restaurant brésilien », « Restaurant chinois », « Restaurant colombien », « Restaurant coréen », « Restaurant créole », « Restaurant espagnol », « Restaurant français », « Restaurant gastronomique », « Restaurant grec », « Restaurant géorgien », « Restaurant hongrois », « Restaurant indien », « Restaurant indien et népalais », « Restaurant indien et pakistanais », « Restaurant iranien », « Restaurant italien », « Restaurant japonais », « Restaurant latino », « Restaurant libanais », « Restaurant marocain », « Restaurant mexicain », « Restaurant néerlandais », « Restaurant oriental », « Restaurant polonais », « Restaurant portugais », « Restaurant péruvien », « Restaurant roumain », « Restaurant russe », « Restaurant scandinave », « Restaurant suisse », « Restaurant syrien », « Restaurant thaï », « Restaurant tunisien », « Restaurant turc », « Restaurant ukrainien », « Restaurant vietnamien », « Restaurant végétarien », « Restaurant à buffet », « Restaurant éthiopien », « Sandwicherie », « Sushi », « Tapas ».

Les libellés de Google restent quand ils sont précis : « Restaurant de grillades », « Restaurant de sushis »… Les libellés de Google qui ne parlent pas de cuisine sont remplacés : « Hôtel », « Station-service », « Boulangerie », « Épicerie »…

### Déjà rangés par l'app 1.4.1 (`TypesLieux.swift`)

Tous les autres libellés contiennent un mot d'une famille. Par exemple, « Restaurant tunisien » va dans « Méditerranée et Orient », « Restaurant gastronomique » dans « Gastronomique », et « Pitas et kebabs » dans « Burgers et snacks ».

### Pas encore rangés : mots à ajouter dans `TypesLieux.restos`

Sans ces mots, ces restos n'apparaissent que dans « Tous », comme aujourd'hui.

**Famille « Cuisines du monde »** (`monde`), ajouter `latino`, `antillais`, `creole`, `iranien`, `persan`, `afghan`, `georgien`, `buffet`, `poke`, `allemand`, `autrichien`, `suisse`, `polonais`, `russe`, `ukrainien`, `roumain`, `hongrois`, `neerlandais`, `britannique`, `scandinave`, `irlandais`, pour :

- « Restaurant latino », « Restaurant antillais », « Restaurant créole », « Restaurant iranien », « Restaurant afghan », « Restaurant géorgien » ;
- « Restaurant à buffet », « Poké bowls » ;
- « Restaurant allemand », « Restaurant autrichien », « Restaurant suisse », « Restaurant polonais », « Restaurant russe », « Restaurant ukrainien », « Restaurant roumain », « Restaurant hongrois », « Restaurant néerlandais », « Restaurant britannique », « Restaurant scandinave » ;
- « Pub irlandais ».

**Famille « Belge et français »** (`belge`) : ajouter `fondue`, `raclette`, `savoyard` pour « Fondue et raclette ».

**Famille « Burgers et snacks »** (`burger`) : ajouter `creperie`, `crepe` pour « Crêperie ».

**Nouvelle famille « Végétarien »** : `id: "vege"`, symbole `leaf.fill`, mots `vegetarien`, `vegan`, `vegetalien`, `veggie`, pour « Restaurant végétarien ». Traductions : Vegetarisch (NL), Vegetarian (EN), Vegetarisch (DE).

L'ordre compte : le premier mot qui correspond gagne. « gastro » vient avant « italien ».

## 3. Doublons

Plus rien à faire côté app. Le robot fusionne deux lieux qui ont le même site web à moins de 150 m. Exemple : Goûts et Merveilles est fusionné dans Contes de Salme, à Vielsalm.

Un lieu fusionné disparaît de `places.json`. Une sortie entre potes ou un favori qui pointait vers son `id` ne retrouve plus le lieu, comme pour un lieu fermé.
