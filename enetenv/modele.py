"""Catégories, requêtes et secrets : tout ce que l'utilisateur configure depuis l'interface.

  catégorie  un sujet de veille (« Inondations Grand Nokoué »), avec ses thèmes GIDAT et sa fréquence
  requête    une recherche dans une catégorie : un connecteur (Google Actualités, RSS, WordPress…),
             ses paramètres et ses filtres
  mention_requete  quelle(s) requête(s) ont trouvé chaque mention (une mention peut l'être par plusieurs)

Les SECRETS (clé YouTube, clés R2…) sont dans un fichier à part, dans le dossier « prive » réservé à
SYSTEM et aux Administrateurs : ils ne sont jamais renvoyés en clair par l'API.
"""
import json
import os

from . import config, connecteurs, filtres as F
from .db import etat_lire, maintenant

SCHEMA = """
CREATE TABLE IF NOT EXISTS categorie (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  nom TEXT NOT NULL, description TEXT, couleur TEXT DEFAULT '#8ab4f8',
  themes TEXT,                         -- JSON : thèmes GIDAT donnés aux mentions sans thème reconnu
  intervalle_minutes INTEGER,          -- NULL = réglage général
  actif INTEGER NOT NULL DEFAULT 1, archive INTEGER NOT NULL DEFAULT 0, ordre INTEGER DEFAULT 0,
  cree_le TEXT, modifie_le TEXT
);
CREATE TABLE IF NOT EXISTS requete (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  categorie_id INTEGER NOT NULL REFERENCES categorie(id),
  nom TEXT NOT NULL, connecteur TEXT NOT NULL,
  params TEXT, filtres TEXT, curseur TEXT,
  intervalle_minutes INTEGER,          -- NULL = celui de la catégorie
  actif INTEGER NOT NULL DEFAULT 1, archive INTEGER NOT NULL DEFAULT 0,
  derniere_execution TEXT, derniere_erreur TEXT, dernier_bilan TEXT,
  cree_le TEXT, modifie_le TEXT
);
CREATE TABLE IF NOT EXISTS mention_requete (
  mention_id INTEGER NOT NULL, requete_id INTEGER NOT NULL, trouve_le TEXT,
  PRIMARY KEY (mention_id, requete_id)
);
CREATE INDEX IF NOT EXISTS mention_requete_r ON mention_requete (requete_id);
"""

COULEURS = ["#60a5fa", "#34d399", "#f472b6", "#fbbf24", "#a78bfa", "#22d3ee", "#fb7185", "#a3e635"]


def preparer(con):
    con.executescript(SCHEMA)
    if not con.execute("SELECT 1 FROM categorie LIMIT 1").fetchone() and not etat_lire(con, "modele_migre"):
        migrer_depuis_config(con)


# ---------------------------------------------------------------------------- secrets
def _fichier_secrets():
    return config.PRIVE / "secrets.json"


def secrets():
    try:
        return json.loads(_fichier_secrets().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def secret_ecrire(cle, valeur):
    config.PRIVE.mkdir(parents=True, exist_ok=True)
    s = secrets()
    if valeur:
        s[cle] = valeur
    else:
        s.pop(cle, None)
    tmp = _fichier_secrets().with_suffix(".tmp")
    tmp.write_text(json.dumps(s, indent=1), encoding="utf-8")
    os.replace(tmp, _fichier_secrets())


def secrets_masques():
    """Quels secrets sont renseignés (sans leur valeur)."""
    return {k: True for k, v in secrets().items() if v}


# ---------------------------------------------------------------------------- catégories
def _json(v, defaut):
    try:
        return json.loads(v) if v else defaut
    except ValueError:
        return defaut


def categorie_dict(r):
    d = dict(r)
    d["themes"] = _json(r["themes"], [])
    return d


def categories(con, archives=False):
    sql = "SELECT * FROM categorie" + ("" if archives else " WHERE archive = 0") + " ORDER BY ordre, id"
    return [categorie_dict(r) for r in con.execute(sql)]


def categorie_enregistrer(con, d):
    """Crée (sans id) ou met à jour une catégorie. Renvoie son id."""
    nom = (d.get("nom") or "").strip()
    if not nom:
        raise ValueError("le nom de la catégorie est obligatoire")
    themes = [t.strip() for t in (d.get("themes") or []) if str(t).strip()]
    iv = d.get("intervalle_minutes") or None
    iv = max(15, int(iv)) if iv else None
    if d.get("id"):
        con.execute("""UPDATE categorie SET nom = ?, description = ?, couleur = ?, themes = ?, intervalle_minutes = ?,
                       actif = ?, modifie_le = ? WHERE id = ?""",
                    (nom, d.get("description"), d.get("couleur") or "#60a5fa", json.dumps(themes), iv,
                     1 if d.get("actif", True) else 0, maintenant(), int(d["id"])))
        return int(d["id"])
    n = con.execute("SELECT count(*) FROM categorie").fetchone()[0]
    cur = con.execute("""INSERT INTO categorie (nom, description, couleur, themes, intervalle_minutes, actif, ordre,
                         cree_le, modifie_le) VALUES (?,?,?,?,?,?,?,?,?)""",
                      (nom, d.get("description"), d.get("couleur") or COULEURS[n % len(COULEURS)], json.dumps(themes),
                       iv, 1 if d.get("actif", True) else 0, n, maintenant(), maintenant()))
    return cur.lastrowid


def categorie_archiver(con, i, archive=True):
    """Une catégorie n'est jamais supprimée : archivée, elle et ses requêtes cessent de tourner ;
    leurs mentions restent."""
    con.execute("UPDATE categorie SET archive = ?, modifie_le = ? WHERE id = ?", (1 if archive else 0, maintenant(), i))
    con.execute("UPDATE requete SET archive = ? WHERE categorie_id = ?", (1 if archive else 0, i))


# ---------------------------------------------------------------------------- requêtes
def requete_dict(r):
    d = dict(r)
    d["params"] = _json(r["params"], {})
    d["filtres"] = _json(r["filtres"], [])
    d["curseur"] = _json(r["curseur"], {})
    d["dernier_bilan"] = _json(r["dernier_bilan"], None)
    return d


def requetes(con, categorie_id=None, archives=False):
    sql, args = "SELECT * FROM requete WHERE 1 = 1", []
    if not archives:
        sql += " AND archive = 0"
    if categorie_id:
        sql += " AND categorie_id = ?"
        args.append(int(categorie_id))
    return [requete_dict(r) for r in con.execute(sql + " ORDER BY categorie_id, id", args)]


def requete(con, i):
    r = con.execute("SELECT * FROM requete WHERE id = ?", (i,)).fetchone()
    return requete_dict(r) if r else None


def valider_requete(d):
    if d.get("connecteur") not in connecteurs.SCHEMAS:
        raise ValueError("type de source inconnu")
    params = d.get("params") or {}
    for c in connecteurs.SCHEMAS[d["connecteur"]]["champs"]:
        if c.get("requis") and not params.get(c["cle"]):
            raise ValueError(f"paramètre obligatoire : {c['libelle']}")
    return params, F.normaliser(d.get("filtres"))


def requete_enregistrer(con, d):
    nom = (d.get("nom") or "").strip()
    if not nom:
        raise ValueError("le nom de la requête est obligatoire")
    if not d.get("categorie_id"):
        raise ValueError("catégorie manquante")
    params, filtres = valider_requete(d)
    iv = d.get("intervalle_minutes") or None
    iv = max(15, int(iv)) if iv else None
    if d.get("id"):
        avant = requete(con, int(d["id"]))
        # Si la recherche change, on repart de zéro pour le curseur (sinon on raterait des résultats)
        curseur = avant["curseur"] if (avant and avant["connecteur"] == d["connecteur"]
                                       and avant["params"] == params and avant["filtres"] == filtres) else {}
        con.execute("""UPDATE requete SET categorie_id = ?, nom = ?, connecteur = ?, params = ?, filtres = ?,
                       curseur = ?, intervalle_minutes = ?, actif = ?, modifie_le = ? WHERE id = ?""",
                    (int(d["categorie_id"]), nom, d["connecteur"], json.dumps(params, ensure_ascii=False),
                     json.dumps(filtres, ensure_ascii=False), json.dumps(curseur), iv,
                     1 if d.get("actif", True) else 0, maintenant(), int(d["id"])))
        return int(d["id"])
    cur = con.execute("""INSERT INTO requete (categorie_id, nom, connecteur, params, filtres, curseur,
                         intervalle_minutes, actif, cree_le, modifie_le) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                      (int(d["categorie_id"]), nom, d["connecteur"], json.dumps(params, ensure_ascii=False),
                       json.dumps(filtres, ensure_ascii=False), "{}", iv, 1 if d.get("actif", True) else 0,
                       maintenant(), maintenant()))
    return cur.lastrowid


def requete_archiver(con, i, archive=True):
    con.execute("UPDATE requete SET archive = ?, modifie_le = ? WHERE id = ?", (1 if archive else 0, maintenant(), i))


def intervalle(con, req, defaut):
    if req.get("intervalle_minutes"):
        return req["intervalle_minutes"]
    c = con.execute("SELECT intervalle_minutes FROM categorie WHERE id = ?", (req["categorie_id"],)).fetchone()
    return (c and c[0]) or defaut


def stats_requetes(con):
    """Par requête : mentions trouvées, par statut, sur 7 jours, et part utile (validées + candidates)."""
    out = {}
    for r in con.execute("""
        SELECT mr.requete_id AS rid, count(*) AS n,
               sum(m.statut = 'valide') AS valide, sum(m.statut = 'candidat') AS candidat,
               sum(m.statut = 'conteste') AS conteste, sum(m.statut = 'sans_lieu') AS sans_lieu,
               sum(m.statut = 'hors_sujet') AS hors_sujet, sum(m.statut = 'rejete') AS rejete,
               sum(mr.trouve_le >= datetime('now', '-7 days')) AS n7
        FROM mention_requete mr JOIN mention m ON m.id = mr.mention_id GROUP BY mr.requete_id"""):
        d = dict(r)
        d["utile"] = round(((d["valide"] or 0) + (d["candidat"] or 0)) / d["n"], 2) if d["n"] else None
        out[d["rid"]] = d
    return out


# ---------------------------------------------------------------------------- reprise de l'existant (≤ 0.2)
def migrer_depuis_config(con):
    """Transforme les sources codées en dur des versions 0.1–0.2 en catégories et requêtes modifiables."""
    from .db import etat_ecrire
    cfg = config.charger()
    src = cfg.get("sources", {})

    def cat(nom, desc, themes=None):
        return categorie_enregistrer(con, {"nom": nom, "description": desc, "themes": themes or []})

    def req(cid, nom, conn, params, filtres, actif=True):
        rid = requete_enregistrer(con, {"categorie_id": cid, "nom": nom, "connecteur": conn, "params": params,
                                        "filtres": filtres, "actif": actif})
        return rid

    c = cat("Officiel", "Communiqués et actualités des institutions")
    rid = req(c, "SIRAT : communiqués et actualités", "wordpress",
              {"site": "https://www.sirat.bj", "contenus": ["posts", "pdf"], "nom": "SIRAT SA"}, [],
              actif=src.get("sirat", {}).get("actif", True))
    curseur = {k: v for k, v in (("posts", etat_lire(con, "sirat_posts_apres")),
                                 ("pdf", etat_lire(con, "sirat_media_apres"))) if v}
    if curseur:
        con.execute("UPDATE requete SET curseur = ? WHERE id = ?", (json.dumps(curseur), rid))

    flux = src.get("rss", {}).get("flux", [])
    if flux:
        c = cat("Presse béninoise", "Flux RSS des médias béninois")
        for f in flux:
            req(c, f.get("nom") or f["url"], "rss", {"urls": [f["url"]]}, [],
                actif=src.get("rss", {}).get("actif", True) and f.get("actif", True))

    reqs = src.get("gnews", {}).get("requetes", [])
    if reqs:
        c = cat("Google Actualités", "Recherches reprises de la configuration précédente")
        for q in reqs:
            req(c, q, "gnews", {"edition": "BJ:fr"}, [{"type": "libre", "valeur": q}],
                actif=src.get("gnews", {}).get("actif", True))

    reqs = src.get("gdelt", {}).get("requetes", [])
    if reqs:
        c = cat("Presse mondiale", "GDELT : la presse du monde entier qui parle du Bénin")
        for q in reqs:
            pays = "BN" if "sourcecountry:BN" in q else ""
            reste = q.replace("sourcecountry:BN", "").strip()
            req(c, q[:60], "gdelt", {"pays": pays}, [{"type": "libre", "valeur": reste}] if reste else [],
                actif=src.get("gdelt", {}).get("actif", True))

    yt = src.get("youtube", {})
    if yt.get("cle"):
        secret_ecrire("youtube_cle", yt["cle"])
    if yt.get("requetes"):
        c = cat("Vidéos", "YouTube : vidéos récentes au Bénin")
        for q in yt["requetes"]:
            req(c, q, "youtube", {"region": "BJ", "langue": "fr"}, [{"type": "libre", "valeur": q}],
                actif=bool(yt.get("cle")))
    # Mentions déjà collectées : rattachées à la catégorie de leur collecteur d'origine (au mieux)
    lien = {"sirat": "wordpress", "rss": "rss", "gnews": "gnews", "gdelt": "gdelt", "youtube": "youtube"}
    for coll, conn in lien.items():
        r = con.execute("SELECT id FROM requete WHERE connecteur = ? ORDER BY id LIMIT 1", (conn,)).fetchone()
        if r:
            con.execute("""INSERT OR IGNORE INTO mention_requete (mention_id, requete_id, trouve_le)
                           SELECT id, ?, collecte_le FROM mention WHERE collecteur = ?""", (r[0], coll))
    etat_ecrire(con, "modele_migre", maintenant())
    con.commit()
