"""Reconnaissance des lieux béninois dans un titre et géocodage (OpenStreetMap / Nominatim).

Ordre de préférence :
  1. un OBJET nommé : « carrefour Vèdoko », « pont de Kpédékpo », « échangeur de Godomey »…
  2. un quartier ou lieu-dit connu (Godomey, Akassato, Ganhi…)
  3. une commune (les 77 communes du Bénin)
Le géocodage est limité au Bénin (countrycodes=bj), mis en cache pour toujours (échecs compris),
et respecte la charte Nominatim : 1 requête par seconde au plus, logiciel identifié.
"""
import json
import re
import time
import urllib.parse

from . import net
from .db import maintenant

COMMUNES = """Banikoara Gogounou Kandi Karimama Malanville Ségbana
Boukoumbé Cobly Kérou Kouandé Matéri Natitingou Pehunco Tanguiéta Toucountouna
Abomey-Calavi Allada Kpomassè Ouidah Sô-Ava Toffo Tori-Bossito Zè
Bembèrèkè Kalalé N'Dali Nikki Parakou Pèrèrè Sinendé Tchaourou
Bantè Dassa-Zoumè Glazoué Ouèssè Savalou Savè
Aplahoué Djakotomey Dogbo Klouékanmè Lalo Toviklin
Bassila Copargo Djougou Ouaké
Cotonou
Athiémé Bopa Comè Grand-Popo Houéyogbé Lokossa
Adjarra Adjohoun Aguégués Akpro-Missérété Avrankou Bonou Dangbo Porto-Novo Sèmè-Podji
Adja-Ouèrè Ifangni Kétou Pobè Sakété
Abomey Agbangnizoun Bohicon Covè Djidja Ouinhi Za-Kpota Zagnanado Zogbodomey""".split()

# Quartiers, arrondissements et lieux-dits souvent cités (à compléter au fil de l'eau)
QUARTIERS = """Godomey Akassato Calavi Togba Ouèdo Zinvié Pahou Hêvié Glo-Djigbé Ekpè Djèrègbé Sèmè
Vèdoko Ganhi Cadjèhoun Fidjrossè Agla Akpakpa Houéyiho Gbégamey Zogbo Dantokpa Missèbo Jéricho
Sainte-Rita Fifadji Sètovi Ahogbohoué Haie-Vive Gbèdjromèdé Zongo Tokpa Ladji Avotrou Djidjè Kouhounou
Ouando Djèffa Tokpa-Domè Arconville Houègbo Sirarou Kpédékpo Ahozon Hillacondji Igolo Krakè Illara
Akpakpa-Dodomey Placodji Xwlacodji Dédokpo Agontinkon Ménontin Houénoussou Sékandji""".split()

# Mots-clés qui annoncent un objet nommé : le ou les mots suivants (en majuscule) sont son nom
OBJETS = r"(carrefour|pont|echangeur|peage|poste de peage|gare|marche|stade|rond-point|giratoire|boulevard|avenue|voie|route|corniche|lagune|lac|bassin|quartier)"
LIAISON = r"(?:\s+(?:de la|de l'|du|des|de|d'|a|au))?\s+"
MOTS_VIDES = {"de", "du", "des", "la", "le", "les", "l", "a", "au", "aux", "et", "sur", "dans", "pour", "en",
              "vers", "entre", "d", "par", "avec"}


def _motif(nom):
    return re.compile(r"(?<![a-z0-9])" + re.escape(net.sans_accents(nom)).replace(r"\-", "[ -]?") + r"(?![a-z0-9])")


_COMMUNES = [(n, _motif(n), "commune") for n in COMMUNES]
_QUARTIERS = [(n, _motif(n), "quartier") for n in QUARTIERS]
_OBJET = re.compile(OBJETS + LIAISON)


def objets(titre):
    """Objets nommés : « pont de Kpédékpo » → ('pont', 'Kpédékpo'). Le nom = mots suivants commençant
    par une majuscule dans le titre original (2 mots au plus)."""
    n = net.sans_accents(titre)
    trouves = []
    for m in _OBJET.finditer(n):
        reste = titre[m.end():]
        mots = []
        for mot in re.findall(r"[\w'\-]+", reste)[:3]:
            if mot.lower() in MOTS_VIDES or not mot[0].isupper() or mot.isdigit():
                break
            mots.append(mot.strip("'-"))
            if len(mots) == 2:
                break
        if mots:
            nom = " ".join(mots)
            if nom.isupper() and len(nom) > 3:
                nom = nom.title()
            trouves.append((m.group(1), nom))
    return trouves


def connus(titre):
    """Quartiers puis communes cités dans le titre (dans cet ordre de précision).
    Un nom inclus dans un nom plus long trouvé au même endroit est écarté :
    « Abomey-Calavi » donne la commune, pas le quartier « Calavi » ni la commune « Abomey »."""
    n = net.sans_accents(titre)
    trouves = []
    for nom, motif, prec in _QUARTIERS + _COMMUNES:
        for m in motif.finditer(n):
            trouves.append((m.start(), m.end(), nom, prec))
    garde = [t for t in trouves
             if not any(a <= t[0] and t[1] <= b and (b - a) > (t[1] - t[0]) for a, b, _n, _p in trouves)]
    vus, out = set(), []
    for prec_voulue in ("quartier", "commune"):
        for _a, _b, nom, prec in garde:
            if prec == prec_voulue and nom not in vus:
                vus.add(nom)
                out.append((nom, prec))
    return out


class Geocodeur:
    def __init__(self, con, contact=""):
        self.con = con
        self.contact = contact
        self._dernier = 0.0

    def chercher(self, requete):
        """(lat, lon, type, nom complet) ou None. Résultat (même vide) mis en cache."""
        cle = net.sans_accents(requete).strip()
        r = self.con.execute("SELECT lat, lon, type, nom FROM geocache WHERE requete = ?", (cle,)).fetchone()
        if r:
            return None if r["lat"] is None else (r["lat"], r["lon"], r["type"], r["nom"])
        attente = 1.1 - (time.monotonic() - self._dernier)
        if attente > 0:
            time.sleep(attente)
        params = {"q": requete, "format": "jsonv2", "countrycodes": "bj", "limit": 1}
        if self.contact:
            params["email"] = self.contact
        url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode(params)
        try:
            res = json.loads(net.get(url, timeout=30))
        except Exception:   # noqa: BLE001 — réseau indisponible : on ne met PAS l'échec en cache
            self._dernier = time.monotonic()
            return None
        self._dernier = time.monotonic()
        val = (float(res[0]["lat"]), float(res[0]["lon"]), res[0].get("type"), res[0].get("display_name")) if res else None
        self.con.execute("INSERT OR REPLACE INTO geocache (requete, lat, lon, type, nom, le) VALUES (?,?,?,?,?,?)",
                         (cle, *(val or (None, None, None, None)), maintenant()))
        self.con.commit()
        return val


def localiser(titre, geo, lieu_force=None):
    """Meilleure localisation : (nom, précision, lat, lon) ou None.
    lieu_force : lieu donné à la main, géocodé tel quel (précision « objet »)."""
    if lieu_force:
        # « carrefour Vèdoko » tel quel, puis « Vèdoko », puis un quartier/une commune contenus dans le nom
        essais = [lieu_force] + [nom for _t, nom in objets(lieu_force)] + [nom for nom, _p in connus(lieu_force)]
        for essai in dict.fromkeys(essais):
            r = geo.chercher(f"{essai}, Bénin")
            if r:
                return (lieu_force, "objet", r[0], r[1])
        return None
    for _type, nom in objets(titre):
        for essai in (nom, nom.split()[0]) if " " in nom else (nom,):
            r = geo.chercher(f"{essai}, Bénin")
            if r:
                return (essai, "objet", r[0], r[1])
    for nom, prec in connus(titre):
        r = geo.chercher(f"{nom}, Bénin")
        if r:
            return (nom, prec, r[0], r[1])
    return None
