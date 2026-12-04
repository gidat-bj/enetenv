"""Un cycle de collecte : sources → évaluation → (envoi automatique). Utilisé par le service et la CLI."""
import logging
import logging.handlers
import threading

from . import VERSION, config, envoi, lieux, pipeline, sources
from .db import connexion, etat_ecrire, etat_lire, maintenant, noter

_verrou = threading.Lock()


def journal():
    lg = logging.getLogger("enetenv")
    if not lg.handlers:
        config.JOURNAUX.mkdir(parents=True, exist_ok=True)
        h = logging.handlers.RotatingFileHandler(config.JOURNAUX / "enetenv.log", maxBytes=2_000_000,
                                                 backupCount=5, encoding="utf-8")
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        lg.addHandler(h)
        lg.setLevel(logging.INFO)
    return lg


def _logger(con, echo=None):
    lg = journal()

    def log(niveau, msg):
        getattr(lg, {"avert": "warning", "erreur": "error"}.get(niveau, "info"))(msg)
        noter(con, niveau, msg)
        con.commit()
        if echo:
            echo(f"{'⚠ ' if niveau != 'info' else ''}{msg}")
    return log


def occupe():
    return _verrou.locked()


def cycle(push=None, echo=None):
    """Collecte toutes les sources actives, réévalue, puis envoie si demandé. Renvoie un bilan (dict).
    Un seul cycle à la fois (verrou) : un clic « Collecter » pendant une collecte attend la fin."""
    with _verrou:
        cfg = config.charger()
        con = connexion()
        log = _logger(con, echo)
        bilan = {"debut": maintenant(), "nouvelles": {}, "statuts": {}, "envoyes": 0, "erreur": None}
        etat_ecrire(con, "en_cours", "1")
        con.commit()
        try:
            src = cfg["sources"]
            if src.get("sirat", {}).get("actif"):
                bilan["nouvelles"]["sirat"] = sources.sirat(con, log)
            if src.get("gnews", {}).get("actif"):
                bilan["nouvelles"]["gnews"] = sources.gnews(con, log, src["gnews"].get("requetes", []))
            if src.get("rss", {}).get("actif"):
                bilan["nouvelles"]["rss"] = sources.rss(con, log, src["rss"].get("flux", []))
            if src.get("gdelt", {}).get("actif"):
                bilan["nouvelles"]["gdelt"] = sources.gdelt(con, log, src["gdelt"].get("requetes", []))
            if src.get("youtube", {}).get("cle"):
                bilan["nouvelles"]["youtube"] = sources.youtube(con, log, src["youtube"]["cle"],
                                                                src["youtube"].get("requetes", []))
            geo = lieux.Geocodeur(con, cfg.get("contact", ""))
            if etat_lire(con, "version_eval") != VERSION:
                # Nouvelle version : les règles ont pu changer. On recalcule thème, lieu et statut de
                # tout ce qui n'a pas encore été envoyé (hors lieux et statuts fixés à la main).
                con.execute("""UPDATE mention SET lat = NULL, lon = NULL, geo_prec = NULL,
                                 lieu = CASE WHEN lieu_force = 1 THEN lieu ELSE NULL END
                               WHERE envoye_le IS NULL AND lieu_force = 0""")
                con.execute("UPDATE mention SET statut = NULL WHERE envoye_le IS NULL AND statut_force = 0")
                etat_ecrire(con, "version_eval", VERSION)
                con.commit()
                log("info", f"version {VERSION} : réévaluation des mentions non envoyées")
            bilan["statuts"] = pipeline.evaluer_tout(con, geo, cfg["seuil"])
            log("info", "collecte : " + ", ".join(f"{k} +{v}" for k, v in bilan["nouvelles"].items())
                + " · évaluées : " + (", ".join(f"{k} {v}" for k, v in bilan["statuts"].items()) or "aucune"))
            if push if push is not None else cfg.get("push_auto"):
                bilan["envoyes"] = envoi.envoyer(con, cfg, log)
        except Exception as e:   # noqa: BLE001 — le service ne doit jamais tomber pour une source en panne
            bilan["erreur"] = str(e)
            log("erreur", f"cycle interrompu : {e}")
        finally:
            bilan["fin"] = maintenant()
            etat_ecrire(con, "en_cours", None)
            etat_ecrire(con, "dernier_cycle", bilan["fin"])
            etat_ecrire(con, "derniere_erreur", bilan["erreur"])
            con.commit()
            con.close()
        return bilan


def envoyer_maintenant(echo=None):
    with _verrou:
        cfg = config.charger()
        con = connexion()
        log = _logger(con, echo)
        try:
            n = envoi.envoyer(con, cfg, log)
            etat_ecrire(con, "dernier_envoi", maintenant())
            return {"envoyes": n, "erreur": None}
        except Exception as e:   # noqa: BLE001
            log("erreur", str(e))
            return {"envoyes": 0, "erreur": str(e)}
        finally:
            con.commit()
            con.close()


def reevaluer(echo=None):
    """Réévalue une mention modifiée à la main (lieu, statut) — et les autres mentions ouvertes."""
    with _verrou:
        cfg = config.charger()
        con = connexion()
        try:
            return pipeline.evaluer_tout(con, lieux.Geocodeur(con, cfg.get("contact", "")), cfg["seuil"])
        finally:
            con.close()
