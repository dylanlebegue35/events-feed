#!/usr/bin/env python3
"""Sites refusés et contrôle des sites (13/12/2026). Sans réseau."""
import gzip, json, pathlib, sys, tempfile, time

FEED = pathlib.Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FEED))
import build_events as be       # noqa: E402
import controle_sites as C      # noqa: E402

ok = ko = 0


def verif(nom, cond):
    global ok, ko
    print(("OK   " if cond else "ÉCHEC ") + nom)
    ok, ko = ok + bool(cond), ko + (not cond)


refus = {"mort.fr", "casino-repris.com"}
lieux = [{"website": "https://www.mort.fr/a", "image": "https://mort.fr/p.jpg", "image_credit": "x", "name": "A"},
         {"website": "https://bon.fr/", "menu": "https://casino-repris.com/carte.pdf", "booking": None, "name": "B"},
         {"website": "http://[abîmé", "name": "C"}, {"website": "https://pasmort.fr/", "name": "D"}]
n = be.retirer_sites_refuses(lieux, refus)
verif("un domaine refusé perd son lien et sa photo, avec ou sans « www »",
      n == 1 and lieux[0]["website"] is None and lieux[0]["image"] is None and lieux[0]["image_credit"] is None)
verif("une carte sur un domaine refusé est retirée, le bon site reste", lieux[1]["menu"] is None and lieux[1]["website"] == "https://bon.fr/")
verif("un nom qui se termine pareil n'est pas refusé ; une adresse abîmée ne bloque rien", lieux[3]["website"] and lieux[2]["website"])
verif("les listes publiées ne contiennent plus aucun domaine refusé", all(
    not be.site_refuse(p.get("website"), set(json.loads((FEED / revue).read_text()).get("sites_refuses", [])))
    for revue, motifs in (("lieux_villes_revue.json", ("places.json", "hebergements.json")), ("fr/lieux_revue.json", ("fr/villes/*/places.json",)))
    for motif in motifs for f in FEED.glob(motif) for p in json.loads(f.read_text()).get("places", [])))

tmp = pathlib.Path(tempfile.mkdtemp(prefix="vivyo-sites-"))
(tmp / "bombe").write_bytes(gzip.compress(b"a" * 100_000_000))
verif("une page compressée piégée (100 Mo) est coupée à 400 000 caractères", len(C.decoder(str(tmp / "bombe"))) == C.MAX_PAGE)
debut = time.time()
t = C.titre_de("<title>" * 60_000)
verif("des milliers de <title> jamais fermés ne bloquent pas", time.time() - debut < 1 and len(t) <= 120)
verif("le titre normal est lu", C.titre_de("<html><Title x=1> Chez Luc </TITLE>") == "Chez Luc")
verif("un nom qui commence par « - » n'est jamais donné à dig", C.existe("-fsecret.txt") is True and C.NOM_HOTE.fullmatch("-f.txt") is None)
verif("Pornic n'est pas du porno, ni un escorteur une escorte", not C.SPAM.search("Restaurant à Pornic, le navire escorteur"))
verif("les titres repris par des paris sont vus", all(C.SPAM_TITRE.search(x) for x in ("KASTATOTO : menu", "IPTV Belgique #1", "爱游戏官方")))
verif("une adresse privée n'est jamais lue", C.lire("http://127.0.0.1/")[4] == "adresse privée" and C.lire("file:///etc/hosts")[4] == "adresse illisible")

print(f"\n{ok} OK, {ko} échec(s)")
sys.exit(1 if ko else 0)
