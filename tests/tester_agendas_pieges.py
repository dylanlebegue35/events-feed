"""Revue du 29/12 : un agenda WordPress piraté (faux événement, lien de renvoi, image, liens dans le texte). Sans réseau."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import build_events as be

resultats = []


def verif(nom, ok):
    resultats.append(bool(ok))
    print("OK  " if ok else "ÉCHEC", nom)


def fiche(source, heure, titre="Angèle en concert", **plus):
    return {"id": f"{source}-{heure}", "title": titre, "source": source, "venue": "Forest National", "city": "Bruxelles",
            "lat": 50.81, "lon": 4.33, "start": f"2027-03-01T{heure}:00", "end": "2027-03-01T23:00:00", "summary": "",
            "url": "https://vrai.be", "image": None, **plus}


A = {"Agenda piraté"}
faux = fiche("Agenda piraté", "00:00", url="https://pirate.be", summary="Achetez vite " * 20, image="https://pirate.be/a.jpg")
vrai = fiche("Ticketmaster", "20:00", summary="Le concert.")
u = be.sans_doublons([dict(faux), dict(vrai)], set(), A)
verif("un faux à 00 h 00 n'efface pas le vrai concert", [e["source"] for e in u] == ["Ticketmaster"])
u = be.sans_doublons([dict(faux, title="Angèle en concert live"), dict(vrai)], set(), A)
verif("titre presque pareil : la fiche sûre reste, lien et résumé intacts",
      len(u) == 1 and u[0]["url"] == "https://vrai.be" and u[0]["summary"] == "Le concert.")
u = be.sans_doublons([fiche("Facebook", "18:00"), fiche("Agenda piraté", "20:00")], set(), A)
verif("agenda et Facebook à égalité, comme avant : la première date reste", [e["source"] for e in u] == ["Facebook"])
u = be.sans_doublons([fiche("Facebook", "18:00", interested=900, interested_at="2026-12-29"), dict(vrai)], set(), A)
verif("fiche officielle gardée, avec les intéressés Facebook", u[0]["source"] == "Ticketmaster" and u[0]["interested"] == 900)
for t in ("pirate.be/billets", "+32-903 12 345", "0903 - 12 345", "(0)903 12 345", "070 12 34 56"):
    verif("retiré : " + t, be._wp_sans_contact("Infos " + t) == "Infos")
verif("un numéro de Charleroi et une date restent", be._wp_sans_contact("071/59.71.04 le 09/01/2027") == "071/59.71.04 le 09/01/2027")
for lien in ("https://l.facebook.com/l.php?u=https://pirate.be", "https://vrai.be/redirect?url=x", "https://vrai.be?goto=pirate.be"):
    verif("renvoi refusé : " + lien, be._wp_renvoi(lien))
for lien in ("https://vrai.be", "https://vrai.be/evenement/angele/?lang=fr", "https://www.facebook.com/events/123456/"):
    verif("lien normal gardé : " + lien, not be._wp_renvoi(lien))
verif("adresses et numéros surtaxés retirés",
      be._wp_sans_contact("Billets sur https://pirate.be/x ou www.pirate.be au 0903 12 345") == "Billets sur ou au")
verif("« Apache.be » et un numéro fixe restent", be._wp_sans_contact("Apache.be, 081 22 33 44") == "Apache.be, 081 22 33 44")
e = [fiche("Agenda piraté", "20:00", image="https://pirate.be/a.jpg"),
     fiche("Agenda piraté", "21:00", image=be.RAW_BASE + "ext-a.jpg"), fiche("Ticketmaster", "22:00", image="https://s1.ticketm.net/a.jpg")]
e.append(fiche("Agenda piraté", "23:00", city="Liège 0903 12 345", summary="Voir www.pirate.be", url="https://pirate.be",
               tickets="https://pirate.be/payer"))
be.nettoyer_agendas(e, {"Agenda piraté": "https://salle.be"})
p = e.pop()
verif("après relecture des pages : textes et liens nettoyés",
      (p["city"], p["summary"], p["url"], p.get("tickets")) == ("Liège", "Voir", "https://salle.be", None))
verif("d'un agenda, seule notre copie de l'image est publiée",
      [x["image"] for x in e] == [None, be.RAW_BASE + "ext-a.jpg", "https://s1.ticketm.net/a.jpg"])
print(f"{sum(resultats)}/{len(resultats)} contrôles OK")
sys.exit(0 if all(resultats) else 1)
