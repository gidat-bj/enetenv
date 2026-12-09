"""Base locale SQLite. Rien n'y est jamais supprimé : une mention écartée garde son statut et sa raison."""
import datetime as dt
import sqlite3

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS mention (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  uuid         TEXT UNIQUE NOT NULL,
  url          TEXT UNIQUE NOT NULL,           -- URL canonique (sans paramètres de pistage)
  collecteur   TEXT NOT NULL,                  -- sirat, gnews, manuel…
  domaine      TEXT,                           -- domaine de la source (sirat.bj, lanation.bj…)
  source_nom   TEXT,
  titre        TEXT,
  titre_norm   TEXT,
  publie_le    TEXT,                           -- date de publication (ISO, UTC)
  collecte_le  TEXT NOT NULL,
  media_url    TEXT,                           -- image ou vidéo associée : lien seulement, jamais téléchargée
  note         TEXT,
  theme        TEXT,
  lieu         TEXT,                           -- nom du lieu retenu
  lieu_force   INTEGER DEFAULT 0,              -- 1 = lieu fixé à la main
  geo_prec     TEXT,                           -- objet / quartier / commune
  lat REAL, lon REAL,
  score        REAL,
  statut       TEXT,                           -- valide, candidat, sans_lieu, hors_sujet, rejete
  statut_force INTEGER DEFAULT 0,              -- 1 = statut fixé à la main
  raison       TEXT,
  envoye_le    TEXT
);
CREATE INDEX IF NOT EXISTS mention_statut ON mention (statut);
CREATE INDEX IF NOT EXISTS mention_titre ON mention (titre_norm, domaine);

CREATE TABLE IF NOT EXISTS source (
  domaine TEXT PRIMARY KEY,
  type    TEXT,                                -- officielle, presse, social, autre
  liste   TEXT,                                -- blanche, noire ou NULL
  note    TEXT
);

CREATE TABLE IF NOT EXISTS geocache (
  requete TEXT PRIMARY KEY, lat REAL, lon REAL, type TEXT, nom TEXT, le TEXT
);

CREATE TABLE IF NOT EXISTS etat (cle TEXT PRIMARY KEY, valeur TEXT);

-- Relations entre mentions d'un même lieu et d'un même thème (recalculées à chaque évaluation)
--   appuie    même fait (état compatible), autre média, dates proches
--   contredit l'une dément l'autre, ou elles affirment des états incompatibles au même moment
--   suit      même sujet, état qui évolue dans le temps (annonce → en cours → terminé ; incident → rétabli)
CREATE TABLE IF NOT EXISTS relation (
  a INTEGER NOT NULL, b INTEGER NOT NULL, type TEXT NOT NULL, PRIMARY KEY (a, b)
);
CREATE INDEX IF NOT EXISTS relation_b ON relation (b);

CREATE TABLE IF NOT EXISTS journal (
  id INTEGER PRIMARY KEY AUTOINCREMENT, le TEXT NOT NULL, niveau TEXT, message TEXT
);
"""

# Colonnes ajoutées après la 0.1 : ajoutées à une base existante au démarrage
COLONNES_AJOUTEES = [
    ("mention", "resume", "TEXT"),            # résumé fourni par la source (RSS…) : sert à l'analyse, jamais envoyé
    ("mention", "themes", "TEXT"),            # tous les thèmes reconnus, séparés par des virgules
    ("mention", "etat", "TEXT"),              # annonce, en_cours, termine, incident, dementi
    ("mention", "n_appuis", "INTEGER DEFAULT 0"),
    ("mention", "n_contra", "INTEGER DEFAULT 0"),
    ("mention", "deja_envoye", "INTEGER DEFAULT 0"),   # 1 = GIDAT l'a déjà reçue (un retrait devra lui être signalé)
    ("mention", "donnees", "TEXT"),           # JSON : données extraites (numéros, montants, routes…), jamais envoyé
]

SOURCES_CONNUES = [
    ("sirat.bj", "officielle", "blanche", "Société des Infrastructures Routières et de l'Aménagement du Territoire"),
    ("gouv.bj", "officielle", "blanche", "Gouvernement du Bénin"),
    ("presidence.bj", "officielle", "blanche", None),
    ("cadredevie.bj", "officielle", None, None),
    ("lanation.bj", "presse", None, None),
    ("ortb.bj", "presse", None, None),
    ("24haubenin.info", "presse", None, None),
    ("banouto.bj", "presse", None, None),
    ("beninwebtv.com", "presse", None, None),
    ("beninwebtv.bj", "presse", None, None),
    ("lanouvelletribune.info", "presse", None, None),
    ("fraternitebj.info", "presse", None, None),
    ("matinlibre.com", "presse", None, None),
    ("africa-news.bj", "presse", None, None),
    ("facebook.com", "social", None, None),
    ("fb.watch", "social", None, None),
    ("instagram.com", "social", None, None),
    ("tiktok.com", "social", None, None),
    ("youtube.com", "social", None, None),
    ("youtu.be", "social", None, None),
    ("x.com", "social", None, None),
    ("twitter.com", "social", None, None),
]


def maintenant():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def connexion(lecture_seule=False):
    if lecture_seule:
        con = sqlite3.connect(f"file:{config.BASE}?mode=ro", uri=True, timeout=30)
    else:
        config.DATA.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(config.BASE, timeout=30)
        con.row_factory = sqlite3.Row      # avant la préparation : les modules lisent les lignes par nom
        con.execute("PRAGMA journal_mode=WAL")
        con.executescript(SCHEMA)
        for table, col, typ in COLONNES_AJOUTEES:
            if col not in [r[1] for r in con.execute(f"PRAGMA table_info({table})")]:
                con.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
        con.execute("CREATE INDEX IF NOT EXISTS mention_geo ON mention (lat, lon)")
        from . import lieux, modele, robot, themes
        modele.preparer(con)
        robot.preparer(con)
        themes.recharger(con)
        lieux.recharger(con)
        con.executemany("INSERT OR IGNORE INTO source (domaine, type, liste, note) VALUES (?,?,?,?)",
                        SOURCES_CONNUES)
        con.commit()
    con.row_factory = sqlite3.Row
    return con


def etat_lire(con, cle, defaut=None):
    r = con.execute("SELECT valeur FROM etat WHERE cle = ?", (cle,)).fetchone()
    return r[0] if r else defaut


def etat_ecrire(con, cle, valeur):
    con.execute("INSERT INTO etat (cle, valeur) VALUES (?, ?) ON CONFLICT (cle) DO UPDATE SET valeur = excluded.valeur",
                (cle, None if valeur is None else str(valeur)))


def noter(con, niveau, message):
    con.execute("INSERT INTO journal (le, niveau, message) VALUES (?, ?, ?)", (maintenant(), niveau, message))
