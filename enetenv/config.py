"""Emplacements et réglages.

Windows : tout est dans %ProgramData%\\eNetenv (base, journal, clé d'envoi, réglages).
Ailleurs (développement, tests) : ~/.enetenv, ou le dossier donné par ENETENV_DATA.
"""
import json
import os
import pathlib
import secrets


def _dossier_donnees():
    if os.environ.get("ENETENV_DATA"):
        return pathlib.Path(os.environ["ENETENV_DATA"])
    if os.name == "nt":
        return pathlib.Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "eNetenv"
    return pathlib.Path.home() / ".enetenv"


DATA = _dossier_donnees()
BASE = DATA / "enetenv.db"
JOURNAUX = DATA / "logs"
EXPORTS = DATA / "exports"
SSH = DATA / "ssh"
CLE_PUSH = SSH / "enetenv_push"
PRIVE = DATA / "prive"            # secrets (clés d'API, R2) : SYSTEM et Administrateurs uniquement
FICHIER_CONFIG = DATA / "config.json"
FICHIER_JETON = DATA / "api.token"

DEFAUT = {
    # Collecte automatique (service) : toutes les N minutes.
    "intervalle_minutes": 360,
    # Envoi automatique des mentions validées vers GIDAT après chaque collecte.
    "push_auto": False,
    # Score minimal pour qu'une mention soit « validée » (et donc envoyable).
    "seuil": 0.7,
    # Port local du tableau de bord / de l'API (127.0.0.1 uniquement).
    "port": 8766,
    # Adresse e-mail de contact transmise à OpenStreetMap/Nominatim (recommandé par leur charte).
    "contact": "",
    "gidat": {"hote": "", "utilisateur": "root", "port": 22},
    # Robots d'exploration : marche/arrêt et vitesse globale (pages par minute, tous robots confondus)
    "robot": {"actif": True, "pages_par_minute": 30},
    # Règles du score (modifiables dans Réglages > Score)
    "score": {
        "base": {"officielle": 0.6, "presse": 0.4, "manuel": 0.5, "social": 0.2, "autre": 0.3},
        "liste_blanche": 0.2,
        "precision": {"objet": 0.2, "quartier": 0.2, "commune": 0.1},
        "appui": 0.2, "appui_2_medias": 0.1,
        "contradiction_forte": 0.3, "contradiction_faible": 0.1,
        "distance_m": 1500, "fenetre_jours": 30, "fenetre_incident_jours": 7,
    },
    "sources": {
        "sirat": {"actif": True},
        "gnews": {"actif": True, "requetes": [
            "travaux route Bénin", "échangeur Cotonou", "pont Bénin", "réhabilitation route Bénin", "pavage Bénin",
            "inondation Cotonou", "inondation Bénin", "pluie Cotonou", "orage Bénin", "érosion côtière Bénin",
            "coupure électricité Bénin", "SBEE coupure", "poteau électrique Bénin", "coupure d'eau SONEB",
            "incendie Cotonou", "incendie Bénin marché", "accident Bénin route", "pont effondré Bénin",
            "assainissement Cotonou", "déchets Cotonou", "déguerpissement Cotonou", "réseau internet Bénin perturbation",
        ]},
        # Flux RSS/Atom : ajouter ou désactiver avec « enetenv config » (voir README)
        "rss": {"actif": True, "flux": [
            {"nom": "Bénin Web TV", "url": "https://www.beninwebtv.com/feed/"},
            {"nom": "24 Heures au Bénin", "url": "https://www.24haubenin.info/?page=backend"},
            {"nom": "La Nouvelle Tribune", "url": "https://lanouvelletribune.info/feed/"},
            {"nom": "Matin Libre", "url": "https://matinlibre.com/feed/"},
            {"nom": "Banouto", "url": "https://www.banouto.bj/feed/"},
            {"nom": "La Nation", "url": "https://lanation.bj/feed/"},
            {"nom": "ORTB", "url": "https://ortb.bj/feed/"},
        ]},
        "gdelt": {"actif": True, "requetes": [
            "sourcecountry:BN",
            '(Cotonou OR "Abomey-Calavi" OR "Porto-Novo" OR Parakou) sourcelang:french',
            '"Bénin" (inondation OR "coupure" OR incendie OR effondrement OR "pont")',
        ]},
        # YouTube : renseigner une clé d'API (gratuite) pour l'activer : enetenv config sources.youtube.cle <clé>
        "youtube": {"cle": "", "requetes": ["Cotonou inondation", "Bénin pont route travaux", "Cotonou incendie",
                                            "Bénin coupure électricité"]},
    },
}


def _fusion(base, ajout):
    out = dict(base)
    for k, v in ajout.items():
        out[k] = _fusion(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
    return out


ANCIENNES_REQUETES_GNEWS = [   # valeurs par défaut de la 0.1 : remplacées par les nouvelles si jamais modifiées
    "travaux route Bénin", "échangeur Cotonou", "pont travaux Bénin", "réhabilitation route Bénin", "pavage Bénin",
    "assainissement travaux Cotonou", "inondation Cotonou", "déchets Cotonou",
]


def charger():
    """Réglages : valeurs par défaut complétées par config.json (créé au premier lancement)."""
    if FICHIER_CONFIG.exists():
        try:
            cfg = _fusion(DEFAUT, json.loads(FICHIER_CONFIG.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return dict(DEFAUT)
        if cfg["sources"]["gnews"].get("requetes") == ANCIENNES_REQUETES_GNEWS:
            cfg["sources"]["gnews"]["requetes"] = DEFAUT["sources"]["gnews"]["requetes"]
        return cfg
    return dict(DEFAUT)


def sauver(cfg):
    DATA.mkdir(parents=True, exist_ok=True)
    tmp = FICHIER_CONFIG.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, FICHIER_CONFIG)


def preparer():
    """Crée les dossiers, le fichier de réglages et le jeton de l'API locale s'ils manquent."""
    for d in (DATA, JOURNAUX, EXPORTS, EXPORTS / "envoyes"):
        d.mkdir(parents=True, exist_ok=True)
    if not FICHIER_CONFIG.exists():
        sauver(DEFAUT)
    if not FICHIER_JETON.exists():
        FICHIER_JETON.write_text(secrets.token_urlsafe(24), encoding="ascii")


def jeton():
    try:
        return FICHIER_JETON.read_text(encoding="ascii").strip()
    except OSError:
        return ""
