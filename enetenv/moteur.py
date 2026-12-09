"""Un cycle de collecte : requêtes → évaluation → (envoi automatique). Utilisé par le service et la CLI."""
import datetime as dt
import json
import logging
import logging.handlers
import threading

from . import VERSION, config, connecteurs, envoi, lieux, modele, net, pipeline, themes
from . import filtres as F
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


def _ctx():
    return {"secrets": modele.secrets()}


def _maintenant_dt():
    return dt.datetime.now(dt.timezone.utc)


def executer_requete(con, req, log, test=False):
    """Lance une requête. test=True : n'enregistre rien et renvoie un aperçu de ce qui serait gardé.
    Renvoie un bilan : {articles, gardes, nouvelles, deja_connues, ecartes, raisons, info, apercu?}."""
    schema = connecteurs.SCHEMAS.get(req["connecteur"], {})
    filtres = F.normaliser(req["filtres"])
    textuels = not schema.get("textuels_a_la_source") or bool(req["params"].get("strict"))
    ctx = _ctx()
    ctx["con"] = con
    articles, curseur, info = connecteurs.chercher(req["connecteur"], req["params"], filtres,
                                                   {} if test else req.get("curseur"), ctx)
    bilan = {"articles": len(articles), "gardes": 0, "nouvelles": 0, "deja_connues": 0, "ecartes": 0,
             "raisons": {}, "info": info}
    apercu = []
    maint = _maintenant_dt()
    for a in articles:
        ok, raison = F.verifier(a, filtres, textuels=textuels, maintenant=maint)
        if not ok:
            bilan["ecartes"] += 1
            bilan["raisons"][raison] = bilan["raisons"].get(raison, 0) + 1
            if test:
                apercu.append(dict(a, garde=False, raison=raison))
            continue
        bilan["gardes"] += 1
        if test:
            texte = " ".join(x for x in (a["titre"], a.get("resume")) if x)
            connu = con.execute("SELECT id FROM mention WHERE url = ?", (net.canonique(a["lien"]),)).fetchone()
            loc = lieux.connus(texte)
            obj = lieux.objets(texte)
            apercu.append(dict(a, garde=True, deja=bool(connu), themes=themes.themes(texte), etat=themes.etat(texte),
                               lieu=(obj[0][1] if obj else (loc[0][0] if loc else None)),
                               donnees=F.extraire(texte)))
            continue
        i, nouvelle = pipeline.ajouter_ou_trouver(
            con, req["connecteur"], a["lien"], a["titre"], publie_le=a.get("publie"), source_nom=a.get("source_nom"),
            media_url=a.get("media"), resume=a.get("resume"), domaine_source=a.get("domaine"))
        if not i:
            continue
        con.execute("INSERT OR IGNORE INTO mention_requete (mention_id, requete_id, trouve_le) VALUES (?, ?, ?)",
                    (i, req["id"], maintenant()))
        bilan["nouvelles" if nouvelle else "deja_connues"] += 1
    if test:
        bilan["apercu"] = apercu[:200]
        return bilan
    con.execute("""UPDATE requete SET curseur = ?, derniere_execution = ?, derniere_erreur = NULL, dernier_bilan = ?
                   WHERE id = ?""",
                (json.dumps(curseur), maintenant(),
                 json.dumps({k: v for k, v in bilan.items() if k != "info"}, ensure_ascii=False), req["id"]))
    con.commit()
    return bilan


def _dues(con, cfg, toutes):
    """Requêtes actives à lancer maintenant (toutes, ou celles dont l'intervalle est écoulé)."""
    out = []
    for r in modele.requetes(con):
        c = con.execute("SELECT actif, archive FROM categorie WHERE id = ?", (r["categorie_id"],)).fetchone()
        if not r["actif"] or not c or not c["actif"] or c["archive"]:
            continue
        if toutes or not r["derniere_execution"]:
            out.append(r)
            continue
        iv = modele.intervalle(con, r, int(cfg.get("intervalle_minutes", 360)))
        try:
            fait = dt.datetime.fromisoformat(r["derniere_execution"])
        except ValueError:
            fait = None
        if fait is None or (_maintenant_dt() - fait).total_seconds() >= iv * 60 - 30:
            out.append(r)
    return out


def cycle(push=None, echo=None, toutes=True, requete_id=None):
    """Lance les requêtes (toutes, celles qui sont dues, ou une seule), réévalue, puis envoie si demandé.
    Un seul cycle à la fois (verrou) : un clic « Collecter » pendant une collecte attend la fin."""
    with _verrou:
        cfg = config.charger()
        con = connexion()
        log = _logger(con, echo)
        bilan = {"debut": maintenant(), "nouvelles": {}, "requetes": 0, "erreurs": 0, "statuts": {},
                 "envoyes": 0, "erreur": None}
        etat_ecrire(con, "en_cours", "1")
        con.commit()
        try:
            liste = [modele.requete(con, requete_id)] if requete_id else _dues(con, cfg, toutes)
            for req in liste:
                if not req:
                    continue
                try:
                    b = executer_requete(con, req, log)
                    bilan["requetes"] += 1
                    if b["nouvelles"]:
                        bilan["nouvelles"][req["nom"]] = b["nouvelles"]
                except Exception as e:   # noqa: BLE001 — une requête en panne n'arrête pas les autres
                    bilan["erreurs"] += 1
                    con.execute("UPDATE requete SET derniere_execution = ?, derniere_erreur = ? WHERE id = ?",
                                (maintenant(), str(e)[:500], req["id"]))
                    con.commit()
                    log("avert", f"requête « {req['nom']} » : {e}")
            if not liste and not toutes:
                return bilan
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
            total = sum(bilan["nouvelles"].values())
            log("info", f"collecte : {bilan['requetes']} requête(s), {total} nouvelle(s) mention(s)"
                + (f", {bilan['erreurs']} requête(s) en erreur" if bilan["erreurs"] else "")
                + " · évaluées : " + (", ".join(f"{k} {v}" for k, v in bilan["statuts"].items()) or "aucune"))
            if push if push is not None else cfg.get("push_auto"):
                bilan["envoyes"] = envoi.envoyer(con, cfg, log)
        except Exception as e:   # noqa: BLE001 — le service ne doit jamais tomber
            bilan["erreur"] = str(e)
            log("erreur", f"cycle interrompu : {e}")
        finally:
            bilan["fin"] = maintenant()
            etat_ecrire(con, "en_cours", None)
            if bilan["requetes"] or bilan["erreur"]:
                etat_ecrire(con, "dernier_cycle", bilan["fin"])
                etat_ecrire(con, "derniere_erreur", bilan["erreur"])
            con.commit()
            con.close()
        return bilan


def tester(d):
    """Aperçu d'une requête (enregistrée ou non) sans rien enregistrer."""
    params, filtres = modele.valider_requete(d)
    con = connexion()
    try:
        req = {"id": None, "connecteur": d["connecteur"], "params": params, "filtres": filtres, "curseur": {}}
        return executer_requete(con, req, lambda *a: None, test=True)
    finally:
        con.close()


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
