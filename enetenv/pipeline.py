"""Enregistrement et évaluation des mentions.

Une mention n'est jamais supprimée. Chaque évaluation lui donne :
  thème → lieu (géocodé au Bénin) → score → statut (+ raison).

Score (0 à 1) :
  base selon le type de source : officielle 0,6 · presse 0,4 · ajout manuel 0,5 (quel que soit le site)
        · réseau social collecté automatiquement 0,2 · autre 0,3
  + 0,2 si la source est en liste blanche
  + 0,2 si le lieu est un objet ou un quartier, + 0,1 si c'est une commune
  + 0,2 si la mention est corroborée : même thème, même lieu, autre domaine, à ±30 jours
Statut :
  rejete      source en liste noire
  hors_sujet  aucun thème reconnu, ou thème non localisable (avis administratifs…)
  sans_lieu   aucun lieu béninois trouvé
  valide      score ≥ seuil   → envoyée à GIDAT
  candidat    sinon           → reste ici, sera réévaluée (une corroboration peut arriver plus tard)
Un statut ou un lieu fixé à la main (enetenv statut / enetenv lieu) n'est jamais écrasé.
"""
import datetime as dt
import uuid

from . import lieux, net, themes
from .db import maintenant

BASE_TYPE = {"officielle": 0.6, "presse": 0.4, "manuel": 0.5, "social": 0.2, "autre": 0.3}
BONUS_PREC = {"objet": 0.2, "quartier": 0.2, "commune": 0.1}


def ajouter(con, collecteur, url, titre, publie_le=None, source_nom=None, media_url=None, note=None,
            domaine_source=None, lieu=None, theme=None):
    """Insère une mention si elle est nouvelle (même URL, ou même titre déjà vu sur le même domaine).
    Renvoie l'id de la nouvelle mention, ou None si c'est un doublon."""
    url_c = net.canonique(url)
    dom = domaine_source or net.domaine(url_c)
    tn = net.norm_titre(titre)
    if con.execute("SELECT 1 FROM mention WHERE url = ?", (url_c,)).fetchone():
        return None
    if tn and con.execute("SELECT 1 FROM mention WHERE titre_norm = ? AND domaine = ?", (tn, dom)).fetchone():
        return None
    cur = con.execute(
        """INSERT INTO mention (uuid, url, collecteur, domaine, source_nom, titre, titre_norm, publie_le,
                                collecte_le, media_url, note, lieu, lieu_force, theme)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (str(uuid.uuid4()), url_c, collecteur, dom, source_nom, titre, tn, publie_le, maintenant(),
         media_url, note, lieu, 1 if lieu else 0, theme))
    return cur.lastrowid


def _type_source(con, dom, collecteur):
    r = con.execute("SELECT type, liste FROM source WHERE domaine = ?", (dom,)).fetchone()
    t = r["type"] if r and r["type"] else None
    if collecteur == "manuel" and t != "officielle":
        t = "manuel"      # ajouté à la main : c'est déjà un choix de l'utilisateur, même pour un réseau social
    return (t or "autre"), (r["liste"] if r else None)


def _date(s):
    try:
        return dt.datetime.fromisoformat((s or "").replace("Z", "+00:00"))
    except ValueError:
        return None


def _media(domaine):
    """Nom du média sans son extension : beninwebtv.com et beninwebtv.bj → beninwebtv."""
    parties = (domaine or "").split(".")
    return parties[-2] if len(parties) >= 2 else (domaine or "")


def _corroboree(con, m):
    """Corroborée = même thème, même lieu, à ±30 jours, par un AUTRE média (pas le même sous un autre domaine)."""
    if not m["lieu"] or not m["theme"]:
        return False
    d = _date(m["publie_le"] or m["collecte_le"])
    for r in con.execute("""SELECT publie_le, collecte_le, domaine FROM mention
                            WHERE id != ? AND theme = ? AND lower(lieu) = lower(?)
                              AND COALESCE(statut, '') NOT IN ('rejete', 'hors_sujet')""",
                         (m["id"], m["theme"], m["lieu"])):
        if _media(r["domaine"]) == _media(m["domaine"]):
            continue
        d2 = _date(r["publie_le"] or r["collecte_le"])
        if d is None or d2 is None or abs((d - d2).total_seconds()) <= 30 * 86400:
            return True
    return False


def _situer(con, m, geo):
    """Étape 1 : thème et lieu."""
    texte = " ".join(x for x in (m["titre"], m["note"]) if x)
    if m["collecteur"] == "manuel" and m["theme"]:
        th = m["theme"]                               # thème donné à la main : gardé tel quel
    else:
        th = themes.theme(texte) or m["theme"]
    lieu, prec, lat, lon = m["lieu"], m["geo_prec"], m["lat"], m["lon"]
    if lat is None:
        loc = lieux.localiser(texte, geo, lieu_force=m["lieu"] if m["lieu_force"] else None)
        if loc:
            lieu, prec, lat, lon = loc
    con.execute("UPDATE mention SET theme = ?, lieu = ?, geo_prec = ?, lat = ?, lon = ? WHERE id = ?",
                (th, lieu, prec, lat, lon, m["id"]))


def _noter(con, i, seuil):
    """Étape 2 : score et statut (après que toutes les mentions ouvertes ont été situées,
    pour que la corroboration voie les nouvelles venues)."""
    m = con.execute("SELECT * FROM mention WHERE id = ?", (i,)).fetchone()
    th, lieu, prec, lat = m["theme"], m["lieu"], m["geo_prec"], m["lat"]
    type_src, liste = _type_source(con, m["domaine"], m["collecteur"])
    score = BASE_TYPE.get(type_src, 0.3) + (0.2 if liste == "blanche" else 0.0)
    raisons = [f"source {type_src}" + (" (liste blanche)" if liste == "blanche" else "")]
    if lat is not None:
        score += BONUS_PREC.get(prec, 0.0)
        raisons.append(f"lieu {prec} : {lieu}")
    if _corroboree(con, m):
        score += 0.2
        raisons.append("corroborée")
    score = round(min(score, 1.0), 2)

    if liste == "noire":
        statut, raisons = "rejete", ["source en liste noire"]
    elif not th or th in themes.NON_ENVOYES:
        statut = "hors_sujet"
        raisons.append(f"thème {th}" if th else "aucun thème reconnu")
    elif lat is None:
        statut = "sans_lieu"
        raisons.append("aucun lieu béninois trouvé")
    else:
        statut = "valide" if score >= seuil else "candidat"

    if m["statut_force"]:
        statut = m["statut"]
        raisons.append("statut fixé à la main")
        if statut == "valide" and lat is None:
            raisons.append("SANS COORDONNÉES : non envoyable (enetenv lieu <id> \"<lieu>\")")
    con.execute("UPDATE mention SET score = ?, statut = ?, raison = ? WHERE id = ?",
                (score, statut, " · ".join(raisons), i))
    return statut


def evaluer(con, m, geo, seuil):
    """Réévalue une seule mention (ligne sqlite3.Row)."""
    _situer(con, m, geo)
    return _noter(con, m["id"], seuil)


def evaluer_tout(con, geo, seuil, seulement_ouvertes=True):
    """Réévalue les mentions non définitives (nouvelles, candidates, sans lieu)."""
    filtre = "WHERE statut IS NULL OR statut IN ('candidat', 'sans_lieu')" if seulement_ouvertes else ""
    ouvertes = con.execute(f"SELECT * FROM mention {filtre} ORDER BY id").fetchall()
    for m in ouvertes:
        _situer(con, m, geo)
        con.commit()
    bilan = {}
    for m in ouvertes:
        s = _noter(con, m["id"], seuil)
        bilan[s] = bilan.get(s, 0) + 1
    con.commit()
    return bilan
