"""Enregistrement, évaluation et confrontation des mentions.

Une mention n'est jamais supprimée. Chaque évaluation lui donne :
  thèmes + état  →  lieu (géocodé au Bénin)  →  relations avec les autres mentions  →  score  →  statut

RELATIONS (entre deux mentions de MÉDIAS différents, à moins de 1,5 km, avec au moins un thème commun) :
  appuie     même fait : états compatibles, publiées à moins de 30 jours (7 pour un incident)
  contredit  l'une dément l'autre (à 7 jours), ou elles affirment des choses incompatibles au même moment
             (ex. « pont rouvert » puis, 2 jours après, « pont fermé »)
  suit       même sujet qui évolue : annonce → en cours → terminé, incident → rétabli
SCORE (0 à 1) :
  base selon le type de source : officielle 0,6 · presse 0,4 · ajout manuel 0,5 (quel que soit le site)
        · réseau social collecté automatiquement 0,2 · autre 0,3
  + 0,2 si la source est en liste blanche
  + 0,2 si le lieu est un objet ou un quartier, + 0,1 si c'est une commune
  + 0,2 si au moins un autre média l'appuie, + 0,1 de plus à partir de deux
  − 0,3 par contradiction venant d'une source au moins aussi fiable, − 0,1 sinon
STATUT :
  rejete      source en liste noire
  hors_sujet  aucun thème, ou avis administratif
  sans_lieu   aucun lieu béninois trouvé
  valide      score ≥ seuil                       → envoyée à GIDAT
  conteste    contredite et sous le seuil        → pas envoyée ; RETIRÉE de GIDAT si elle y était
  candidat    sinon                               → attend un appui
Un statut ou un lieu fixé à la main n'est jamais écrasé.
"""
import datetime as dt
import json
import math
import uuid

from . import filtres, lieux, net, themes
from .db import maintenant

BASE_TYPE = {"officielle": 0.6, "presse": 0.4, "manuel": 0.5, "social": 0.2, "autre": 0.3}
RANG_TYPE = {"officielle": 3, "manuel": 2, "presse": 2, "autre": 1, "social": 0}
BONUS_PREC = {"objet": 0.2, "quartier": 0.2, "commune": 0.1}
DISTANCE_M = 1500
PROGRESSION = {"annonce": 0, "en_cours": 1, "termine": 2}
OUVERTS = ("candidat", "sans_lieu", "conteste")
_TRES_TOT = dt.datetime.min.replace(tzinfo=dt.timezone.utc)


def ajouter(con, collecteur, url, titre, publie_le=None, source_nom=None, media_url=None, note=None,
            domaine_source=None, lieu=None, theme=None, resume=None):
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
                                collecte_le, media_url, note, lieu, lieu_force, theme, resume)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (str(uuid.uuid4()), url_c, collecteur, dom, source_nom, titre, tn, publie_le, maintenant(),
         media_url, note, lieu, 1 if lieu else 0, theme, (resume or "")[:600] or None))
    return cur.lastrowid


def ajouter_ou_trouver(con, collecteur, url, titre, **k):
    """(id, nouvelle) : la mention existante (même URL, ou même titre sur le même site) ou la nouvelle."""
    i = ajouter(con, collecteur, url, titre, **k)
    if i:
        return i, True
    url_c = net.canonique(url)
    r = con.execute("SELECT id FROM mention WHERE url = ?", (url_c,)).fetchone()
    if not r:
        dom = k.get("domaine_source") or net.domaine(url_c)
        r = con.execute("SELECT id FROM mention WHERE titre_norm = ? AND domaine = ?",
                        (net.norm_titre(titre), dom)).fetchone()
    return (r[0] if r else None), False


# ---------------------------------------------------------------------------- outils
def _type_source(con, dom, collecteur):
    r = con.execute("SELECT type, liste FROM source WHERE domaine = ?", (dom,)).fetchone()
    t = r["type"] if r and r["type"] else None
    if collecteur == "manuel" and t != "officielle":
        t = "manuel"      # ajouté à la main : c'est déjà un choix de l'utilisateur, même pour un réseau social
    return (t or "autre"), (r["liste"] if r else None)


def _date(s):
    try:
        d = dt.datetime.fromisoformat((s or "").replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return None


def _media(domaine):
    """Nom du média sans son extension : beninwebtv.com et beninwebtv.bj → beninwebtv."""
    parties = (domaine or "").split(".")
    return parties[-2] if len(parties) >= 2 else (domaine or "")


def _distance_m(a_lat, a_lon, b_lat, b_lon):
    x = math.radians(b_lon - a_lon) * math.cos(math.radians((a_lat + b_lat) / 2))
    y = math.radians(b_lat - a_lat)
    return 6_371_000 * math.hypot(x, y)


def _themes(m):
    return set((m["themes"] or m["theme"] or "").split(",")) - {""}


# ---------------------------------------------------------------------------- étape 1 : situer
def _situer(con, m, geo):
    """Thèmes, état et lieu. Le titre (et la note) comptent d'abord ; le résumé ne fait que compléter."""
    principal = " ".join(x for x in (m["titre"], m["note"]) if x)
    tout = " ".join(x for x in (principal, m["resume"]) if x)
    if m["collecteur"] == "manuel" and m["theme"]:
        ths = [m["theme"]] + [t for t in themes.themes(tout) if t != m["theme"] and t != "administratif"]
    else:
        ths = themes.themes(principal)
        if ths != ["administratif"]:
            ths += [t for t in themes.themes(tout) if t not in ths and t != "administratif"]
    if not ths:
        # Aucun thème reconnu : ceux de la catégorie de la requête qui l'a trouvée (sujets définis par l'utilisateur)
        for r in con.execute("""SELECT DISTINCT c.themes FROM mention_requete mr JOIN requete q ON q.id = mr.requete_id
                                JOIN categorie c ON c.id = q.categorie_id WHERE mr.mention_id = ?""", (m["id"],)):
            for t in json.loads(r[0] or "[]"):
                if t not in ths:
                    ths.append(t)
    et = themes.etat(principal) or themes.etat(tout)
    donnees = filtres.extraire(tout)
    lieu, prec, lat, lon = m["lieu"], m["geo_prec"], m["lat"], m["lon"]
    if lat is None:
        loc = lieux.localiser(principal, geo, lieu_force=m["lieu"] if m["lieu_force"] else None)
        if not loc and m["resume"] and not m["lieu_force"]:
            loc = lieux.localiser(m["resume"], geo)
        if loc:
            lieu, prec, lat, lon = loc
    con.execute("""UPDATE mention SET theme = ?, themes = ?, etat = ?, lieu = ?, geo_prec = ?, lat = ?, lon = ?,
                   donnees = ? WHERE id = ?""",
                (ths[0] if ths else None, ",".join(ths) or None, et, lieu, prec, lat, lon,
                 json.dumps(donnees, ensure_ascii=False) if donnees else None, m["id"]))


# ---------------------------------------------------------------------------- étape 2 : relier
def _type_relation(a, b):
    """Relation entre deux mentions déjà jugées proches (lieu, thème, médias différents), ou None."""
    da, db = _date(a["publie_le"] or a["collecte_le"]), _date(b["publie_le"] or b["collecte_le"])
    jours = abs((da - db).total_seconds()) / 86400 if da and db else 0
    ea, eb = a["etat"], b["etat"]
    if (ea == "dementi") != (eb == "dementi"):
        return "contredit" if jours <= 7 else None
    fenetre = 7 if "incident" in (ea, eb) else 30
    if ea == eb or ea is None or eb is None:
        return "appuie" if jours <= fenetre else None
    # États différents : évolution normale dans le temps, ou contradiction si l'ordre est impossible
    avant, apres = (a, b) if (da or _TRES_TOT) <= (db or _TRES_TOT) else (b, a)
    e1, e2 = avant["etat"], apres["etat"]
    if e1 in PROGRESSION and e2 in PROGRESSION:
        if PROGRESSION[e2] >= PROGRESSION[e1]:
            return "suit" if jours <= 365 else None
        return "contredit" if jours <= 3 else "suit"   # « terminé » puis « en cours » 3 jours après : incohérent
    if {e1, e2} == {"incident", "termine"}:
        if e1 == "incident":
            return "suit" if jours <= 60 else None    # incident puis rétabli : évolution
        return "contredit" if jours <= 2 else "suit"  # « rétabli » puis incident 2 jours après : à vérifier
    return "suit" if jours <= 60 else None


def _voisines(con, m):
    """Mentions proches (moins de 1,5 km, thème commun, autre média), sauf rejetées / hors sujet."""
    if m["lat"] is None:
        return []
    d = 0.02   # ~2 km : préfiltre, puis distance exacte
    ths = _themes(m)
    out = []
    for r in con.execute("""SELECT * FROM mention WHERE id != ? AND lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?
                            AND COALESCE(statut, '') NOT IN ('rejete', 'hors_sujet')""",
                         (m["id"], m["lat"] - d, m["lat"] + d, m["lon"] - d, m["lon"] + d)):
        if _media(r["domaine"]) == _media(m["domaine"]) or not (ths & _themes(r)):
            continue
        if _distance_m(m["lat"], m["lon"], r["lat"], r["lon"]) <= DISTANCE_M:
            out.append(r)
    return out


def _relier(con, m):
    """Recalcule les relations de m ; renvoie les ids des voisines (à renoter)."""
    con.execute("DELETE FROM relation WHERE a = ? OR b = ?", (m["id"], m["id"]))
    ids = []
    for r in _voisines(con, m):
        t = _type_relation(m, r)
        if t:
            a, b = sorted((m["id"], r["id"]))
            con.execute("INSERT OR REPLACE INTO relation (a, b, type) VALUES (?, ?, ?)", (a, b, t))
        ids.append(r["id"])
    return ids


def relations(con, i):
    """[(type, mention)] d'une mention, par date, pour l'affichage et l'export."""
    return [(r["type"], r) for r in con.execute(
        """SELECT rel.type AS type, m.* FROM relation rel
           JOIN mention m ON m.id = CASE WHEN rel.a = ? THEN rel.b ELSE rel.a END
           WHERE rel.a = ? OR rel.b = ? ORDER BY COALESCE(m.publie_le, m.collecte_le)""", (i, i, i))]


# ---------------------------------------------------------------------------- étape 3 : noter
def _noter(con, i, seuil):
    m = con.execute("SELECT * FROM mention WHERE id = ?", (i,)).fetchone()
    ths, lieu, prec, lat = _themes(m), m["lieu"], m["geo_prec"], m["lat"]
    type_src, liste = _type_source(con, m["domaine"], m["collecteur"])
    score = BASE_TYPE.get(type_src, 0.3) + (0.2 if liste == "blanche" else 0.0)
    raisons = [f"source {type_src}" + (" (liste blanche)" if liste == "blanche" else "")]
    if lat is not None:
        score += BONUS_PREC.get(prec, 0.0)
        raisons.append(f"lieu {prec} : {lieu}")
    if m["etat"]:
        raisons.append(f"état {m['etat']}")

    rel = relations(con, i)
    appuis = [r for t, r in rel if t == "appuie" and r["statut"] != "rejete"]
    contra = [r for t, r in rel if t == "contredit" and r["statut"] != "rejete"]
    medias = {_media(r["domaine"]) for r in appuis}
    if medias:
        score += 0.2 + (0.1 if len(medias) >= 2 else 0.0)
        raisons.append(f"appuyée par {len(medias)} média(s)")
    for r in contra:
        t_r, _l = _type_source(con, r["domaine"], r["collecteur"])
        score -= 0.3 if RANG_TYPE.get(t_r, 1) >= RANG_TYPE.get(type_src, 1) else 0.1
    if contra:
        raisons.append(f"contredite par {len(contra)} mention(s)")
    score = round(max(0.0, min(score, 1.0)), 2)

    if liste == "noire":
        statut, raisons = "rejete", ["source en liste noire"]
    elif not ths or ths & themes.NON_ENVOYES:
        statut = "hors_sujet"
        raisons.append(f"thème {m['theme']}" if ths else "aucun thème reconnu")
    elif lat is None:
        statut = "sans_lieu"
        raisons.append("aucun lieu béninois trouvé")
    elif score >= seuil:
        statut = "valide"
    else:
        statut = "conteste" if contra else "candidat"

    if m["statut_force"]:
        statut = m["statut"]
        raisons.append("statut fixé à la main")
        if statut == "valide" and lat is None:
            raisons.append("SANS COORDONNÉES : non envoyable (enetenv lieu <id> \"<lieu>\")")
    avant = (m["statut"], m["score"], m["n_appuis"] or 0, m["n_contra"] or 0)
    apres = (statut, score, len(medias), len(contra))
    con.execute("UPDATE mention SET score = ?, statut = ?, raison = ?, n_appuis = ?, n_contra = ? WHERE id = ?",
                (score, statut, " · ".join(raisons), len(medias), len(contra), i))
    # Déjà chez GIDAT et quelque chose a changé (statut, score, appuis) : elle repartira (mise à jour ou retrait)
    if m["deja_envoye"] and avant != apres:
        con.execute("UPDATE mention SET envoye_le = NULL WHERE id = ?", (i,))
    return statut


def evaluer(con, m, geo, seuil):
    """Réévalue une seule mention (ligne sqlite3.Row) et ses voisines."""
    _situer(con, m, geo)
    m = con.execute("SELECT * FROM mention WHERE id = ?", (m["id"],)).fetchone()
    for j in _relier(con, m):
        _noter(con, j, seuil)
    return _noter(con, m["id"], seuil)


def evaluer_tout(con, geo, seuil):
    """Réévalue les mentions ouvertes (nouvelles, candidates, sans lieu, contestées), puis renote leurs
    voisines : une nouvelle mention peut appuyer ou contredire une mention déjà validée, même déjà envoyée."""
    ouvertes = con.execute(f"""SELECT * FROM mention WHERE statut IS NULL
                               OR statut IN ({",".join("?" * len(OUVERTS))}) ORDER BY id""", OUVERTS).fetchall()
    ids_ouverts = {m["id"] for m in ouvertes}
    for m in ouvertes:
        _situer(con, m, geo)
        con.commit()
    a_noter = set(ids_ouverts)
    for i in sorted(ids_ouverts):
        m = con.execute("SELECT * FROM mention WHERE id = ?", (i,)).fetchone()
        a_noter.update(_relier(con, m))
    bilan = {}
    for i in sorted(a_noter):
        s = _noter(con, i, seuil)
        if i in ids_ouverts:
            bilan[s] = bilan.get(s, 0) + 1
    con.commit()
    return bilan
