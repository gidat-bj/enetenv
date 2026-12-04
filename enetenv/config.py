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
    "sources": {
        "sirat": {"actif": True},
        "gnews": {
            "actif": True,
            "requetes": [
                "travaux route Bénin",
                "échangeur Cotonou",
                "pont travaux Bénin",
                "réhabilitation route Bénin",
                "pavage Bénin",
                "assainissement travaux Cotonou",
                "inondation Cotonou",
                "déchets Cotonou",
            ],
        },
    },
}


def _fusion(base, ajout):
    out = dict(base)
    for k, v in ajout.items():
        out[k] = _fusion(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
    return out


def charger():
    """Réglages : valeurs par défaut complétées par config.json (créé au premier lancement)."""
    if FICHIER_CONFIG.exists():
        try:
            return _fusion(DEFAUT, json.loads(FICHIER_CONFIG.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return dict(DEFAUT)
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
