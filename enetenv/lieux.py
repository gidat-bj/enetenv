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


# ---------------------------------------------------------------------------- répertoire personnel (v0.4)
# Lieux ajoutés ou corrigés par l'utilisateur, avec leurs coordonnées : ils passent AVANT le répertoire de
# base et avant OpenStreetMap. Sert aussi à corriger un lieu qu'OpenStreetMap place mal.
SCHEMA = """
CREATE TABLE IF NOT EXISTS lieu_perso (
  id INTEGER PRIMARY KEY AUTOINCREMENT, nom TEXT NOT NULL, alias TEXT,
  type TEXT NOT NULL DEFAULT 'objet',          -- objet, quartier, commune
  lat REAL NOT NULL, lon REAL NOT NULL, actif INTEGER NOT NULL DEFAULT 1, note TEXT, modifie_le TEXT
);
"""
_PERSO = []
_version_perso = [None]


def recharger(con):
    global _PERSO
    con.executescript(SCHEMA)
    v = con.execute("SELECT max(modifie_le) || count(*) FROM lieu_perso").fetchone()[0]
    if v == _version_perso[0]:
        return
    liste = []
    for r in con.execute("SELECT * FROM lieu_perso WHERE actif = 1"):
        for n in [r["nom"]] + [a.strip() for a in (r["alias"] or "").split(",") if a.strip()]:
            liste.append((r["nom"], _motif(n), r["type"], r["lat"], r["lon"], len(n)))
    liste.sort(key=lambda x: -x[5])      # les noms les plus longs d'abord (« carrefour Vèdoko » avant « Vèdoko »)
    _PERSO = liste
    _version_perso[0] = v


def perso(texte):
    """Lieu du répertoire personnel trouvé dans le texte : (nom, précision, lat, lon) ou None."""
    n = net.sans_accents(texte or "")
    for nom, motif, type_, lat, lon, _l in _PERSO:
        if motif.search(n):
            return (nom, type_ if type_ in ("objet", "quartier", "commune") else "objet", lat, lon)
    return None


def lieu_enregistrer(con, d):
    nom = (d.get("nom") or "").strip()
    try:
        lat, lon = float(d["lat"]), float(d["lon"])
    except (KeyError, TypeError, ValueError):
        raise ValueError("latitude et longitude obligatoires (nombres)") from None
    if not nom:
        raise ValueError("le nom est obligatoire")
    if not (0.5 <= lat <= 13 and 0.5 <= lon <= 4.2):
        raise ValueError("ces coordonnées ne sont pas au Bénin")
    from .db import maintenant
    vals = (nom, (d.get("alias") or "").strip() or None, d.get("type") or "objet", lat, lon,
            1 if d.get("actif", True) else 0, d.get("note"), maintenant())
    if d.get("id"):
        con.execute("""UPDATE lieu_perso SET nom = ?, alias = ?, type = ?, lat = ?, lon = ?, actif = ?, note = ?,
                       modifie_le = ? WHERE id = ?""", (*vals, int(d["id"])))
        return int(d["id"])
    return con.execute("""INSERT INTO lieu_perso (nom, alias, type, lat, lon, actif, note, modifie_le)
                          VALUES (?,?,?,?,?,?,?,?)""", vals).lastrowid


def rechercher(q, contact=""):
    """Candidats OpenStreetMap pour un nom (sans cache) : aide à remplir les coordonnées dans l'interface."""
    params = {"q": f"{q}, Bénin", "format": "jsonv2", "countrycodes": "bj", "limit": 6}
    if contact:
        params["email"] = contact
    res = json.loads(net.get("https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode(params)))
    return [{"nom": r.get("display_name"), "lat": float(r["lat"]), "lon": float(r["lon"]), "type": r.get("type")}
            for r in res]


def localiser(titre, geo, lieu_force=None):
    """Meilleure localisation : (nom, précision, lat, lon) ou None.
    Ordre : répertoire personnel, objet nommé, quartier, commune.
    lieu_force : lieu donné à la main, géocodé tel quel (précision « objet »)."""
    trouve = perso(lieu_force or titre)
    if trouve:
        return (lieu_force or trouve[0], "objet" if lieu_force else trouve[1], trouve[2], trouve[3])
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
