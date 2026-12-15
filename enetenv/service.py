"""Service : collecte selon la fréquence de chaque requête + tableau de bord et API sur 127.0.0.1.

Lancé par le service Windows (WinSW) avec `enetenv service`, ou à la main pour tester.
Toutes les routes GET sont en lecture seule. Les routes POST exigent l'en-tête X-Enetenv-Token
(jeton dans %ProgramData%\\eNetenv\\api.token) : un site web ne peut pas envoyer cet en-tête à
127.0.0.1, ce qui protège des requêtes forgées. L'en-tête Host doit être local (anti « DNS rebinding »).
"""
import json
import mimetypes
import pathlib
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from . import VERSION, config, connecteurs, filtres, lieux, modele, moteur, robot, sauvegarde, sources, themes
from .db import connexion, etat_ecrire, etat_lire, maintenant

_arret = threading.Event()
_reveil = threading.Event()
UI = pathlib.Path(__file__).parent / "ui"
FICHIERS_UI = {"/": "index.html", "/app.js": "app.js", "/app.css": "app.css", "/suivi": "suivi.html"}


def _con():
    return connexion()


# ---------------------------------------------------------------------------- lecture
def etat():
    con = _con()
    try:
        compte = dict(con.execute("SELECT COALESCE(statut, 'nouveau'), count(*) FROM mention GROUP BY 1").fetchall())
        return {
            "version": VERSION, "maintenant": maintenant(),
            "en_cours": bool(etat_lire(con, "en_cours")) or moteur.occupe(),
            "dernier_cycle": etat_lire(con, "dernier_cycle"),
            "derniere_erreur": etat_lire(con, "derniere_erreur"),
            "dernier_envoi": etat_lire(con, "dernier_envoi"),
            "a_envoyer": con.execute("""SELECT count(*) FROM mention WHERE envoye_le IS NULL AND lat IS NOT NULL
                                        AND (statut = 'valide' OR deja_envoye = 1)""").fetchone()[0],
            "mentions": compte, "total": sum(compte.values()),
            "requetes_actives": con.execute("SELECT count(*) FROM requete WHERE actif = 1 AND archive = 0").fetchone()[0],
            "requetes_erreur": con.execute("""SELECT count(*) FROM requete WHERE actif = 1 AND archive = 0
                                              AND derniere_erreur IS NOT NULL""").fetchone()[0],
            "intervalle_minutes": config.charger()["intervalle_minutes"],
            "maj_dispo": etat_lire(con, "maj_dispo"),
        }
    finally:
        con.close()


def mentions(q):
    con = _con()
    try:
        sql = ["""SELECT DISTINCT m.id, m.statut, m.score, m.theme, m.themes, m.etat, m.n_appuis, m.n_contra, m.lieu,
                         m.geo_prec, m.titre, m.domaine, m.source_nom, m.publie_le, m.collecte_le, m.url, m.raison,
                         m.collecteur, m.statut_force, m.lieu_force
                  FROM mention m"""]
        where, args = [], []
        if q.get("categorie") or q.get("requete"):
            sql.append("JOIN mention_requete mr ON mr.mention_id = m.id JOIN requete r ON r.id = mr.requete_id")
            if q.get("categorie"):
                where.append("r.categorie_id = ?")
                args.append(int(q["categorie"]))
            if q.get("requete"):
                where.append("r.id = ?")
                args.append(int(q["requete"]))
        if q.get("statut"):
            where.append("m.statut = ?")
            args.append(q["statut"])
        if q.get("theme"):
            where.append("(',' || COALESCE(m.themes, '') || ',') LIKE ?")
            args.append(f"%,{q['theme']},%")
        if q.get("etat"):
            where.append("m.etat = ?")
            args.append(q["etat"])
        if q.get("manuel"):
            where.append("m.collecteur = 'manuel'")
        if q.get("q"):
            where.append("(m.titre LIKE ? OR m.lieu LIKE ? OR m.domaine LIKE ?)")
            args += [f"%{q['q']}%"] * 3
        if where:
            sql.append("WHERE " + " AND ".join(where))
        n, off = min(int(q.get("n", 50)), 500), int(q.get("offset", 0))
        total = con.execute("SELECT count(*) FROM (" + " ".join(sql) + ")", args).fetchone()[0]
        sql.append("ORDER BY COALESCE(m.publie_le, m.collecte_le) DESC LIMIT ? OFFSET ?")
        return {"total": total, "lignes": [dict(r) for r in con.execute(" ".join(sql), args + [n, off])]}
    finally:
        con.close()


def detail(i):
    con = _con()
    try:
        m = con.execute("SELECT * FROM mention WHERE id = ?", (i,)).fetchone()
        if not m:
            return None
        d = dict(m)
        d["donnees"] = json.loads(m["donnees"]) if m["donnees"] else {}
        d["requetes"] = [dict(r) for r in con.execute(
            """SELECT r.id, r.nom, c.id AS categorie_id, c.nom AS categorie, c.couleur FROM mention_requete mr
               JOIN requete r ON r.id = mr.requete_id JOIN categorie c ON c.id = r.categorie_id
               WHERE mr.mention_id = ?""", (i,))]
        return d
    finally:
        con.close()


def liens(i):
    from .pipeline import relations
    con = _con()
    try:
        return [{"type": t, "id": r["id"], "titre": r["titre"], "domaine": r["domaine"], "publie_le": r["publie_le"],
                 "etat": r["etat"], "statut": r["statut"], "url": r["url"]} for t, r in relations(con, i)]
    finally:
        con.close()


def liste_sources():
    con = _con()
    try:
        return [dict(r) for r in con.execute("""
            SELECT s.domaine, s.type, s.liste, count(m.id) AS n, sum(m.statut = 'valide') AS valides FROM source s
            LEFT JOIN mention m ON m.domaine = s.domaine GROUP BY s.domaine
            UNION ALL
            SELECT m.domaine, NULL, NULL, count(*), sum(m.statut = 'valide') FROM mention m
            WHERE m.domaine NOT IN (SELECT domaine FROM source) GROUP BY m.domaine
            ORDER BY 4 DESC, 1""").fetchall()]
    finally:
        con.close()


def categories():
    con = _con()
    try:
        stats = modele.stats_requetes(con)
        out = []
        for c in modele.categories(con, archives=True):
            reqs = modele.requetes(con, c["id"], archives=True)
            for r in reqs:
                r["stats"] = stats.get(r["id"])
                r.pop("curseur", None)
            c["requetes"] = reqs
            c["n_mentions"] = con.execute("""SELECT count(DISTINCT mr.mention_id) FROM mention_requete mr
                                             JOIN requete r ON r.id = mr.requete_id WHERE r.categorie_id = ?""",
                                          (c["id"],)).fetchone()[0]
            out.append(c)
        return out
    finally:
        con.close()


def stats_jours(jours=30):
    """Mentions trouvées par jour et par catégorie (une mention compte dans chaque catégorie qui l'a trouvée)."""
    con = _con()
    try:
        periode = f"-{int(jours)} days"
        lignes = con.execute("""SELECT date(mr.trouve_le) AS jour, r.categorie_id AS cat,
                                       count(DISTINCT mr.mention_id) AS n
                                FROM mention_requete mr JOIN requete r ON r.id = mr.requete_id
                                WHERE mr.trouve_le >= date('now', ?) GROUP BY 1, 2 ORDER BY 1""", (periode,)).fetchall()
        par_statut = dict(con.execute("""SELECT COALESCE(statut, 'nouveau'), count(*) FROM mention
                                         WHERE collecte_le >= date('now', ?) GROUP BY 1""", (periode,)).fetchall())
        par_theme = [dict(r) for r in con.execute("""SELECT theme, count(*) AS n FROM mention
                     WHERE theme IS NOT NULL AND statut IN ('valide', 'candidat', 'conteste')
                     GROUP BY theme ORDER BY n DESC LIMIT 12""")]
        return {"jours": [dict(r) for r in lignes], "statuts": par_statut, "themes": par_theme}
    finally:
        con.close()


def journal(n=200):
    con = _con()
    try:
        return [dict(r) for r in con.execute("SELECT le, niveau, message FROM journal ORDER BY id DESC LIMIT ?", (n,))]
    finally:
        con.close()


REGLAGES = {   # réglages modifiables depuis l'interface : clé → type
    "intervalle_minutes": int, "seuil": float, "push_auto": bool, "contact": str,
    "gidat.hote": str, "gidat.utilisateur": str, "gidat.port": int,
}


def reglages():
    cfg = config.charger()
    return {"score": cfg["score"], "score_defaut": config.DEFAUT["score"],
            "valeurs": {"intervalle_minutes": cfg["intervalle_minutes"], "seuil": cfg["seuil"],
                        "push_auto": cfg["push_auto"], "contact": cfg.get("contact", ""), "port": cfg["port"],
                        "gidat": cfg.get("gidat", {})},
            "secrets": modele.secrets_masques(), "donnees": str(config.DATA)}


def regler_score(score):
    """Nouvelles règles de score : validées, enregistrées, puis réévaluation de tout ce qui n'est pas encore envoyé."""
    cfg = config.charger()
    base = config.DEFAUT["score"]
    propre = {}
    for k, v in base.items():
        if isinstance(v, dict):
            propre[k] = {kk: float(score.get(k, {}).get(kk, vv)) for kk, vv in v.items()}
        else:
            propre[k] = type(v)(score.get(k, v))
    if not 100 <= propre["distance_m"] <= 50_000:
        raise ValueError("distance entre 100 m et 50 km")
    cfg["score"] = propre
    config.sauver(cfg)
    con = _con()
    try:
        con.execute("UPDATE mention SET statut = NULL WHERE envoye_le IS NULL AND statut_force = 0")
        con.commit()
    finally:
        con.close()
    return moteur.reevaluer()


def regler(valeurs):
    cfg = config.charger()
    for cle, v in valeurs.items():
        if cle not in REGLAGES:
            raise ValueError(f"réglage inconnu : {cle}")
        t = REGLAGES[cle]
        v = (v in (True, "true", "1", 1, "oui")) if t is bool else t(v)
        if cle == "intervalle_minutes" and v < 15:
            raise ValueError("intervalle minimal : 15 minutes")
        if cle == "seuil" and not 0 < v <= 1:
            raise ValueError("le seuil doit être entre 0 et 1")
        noeud, parties = cfg, cle.split(".")
        for p in parties[:-1]:
            noeud = noeud.setdefault(p, {})
        noeud[parties[-1]] = v
    config.sauver(cfg)


# ---------------------------------------------------------------------------- écriture
def modifier_mention(i, lieu=None, statut=None):
    con = _con()
    try:
        if lieu is not None:
            con.execute("""UPDATE mention SET lieu = ?, lieu_force = ?, lat = NULL, lon = NULL, geo_prec = NULL,
                           envoye_le = NULL, statut = CASE WHEN statut_force = 1 THEN statut ELSE NULL END
                           WHERE id = ?""", (lieu or None, 1 if lieu else 0, i))
        if statut is not None:
            con.execute("UPDATE mention SET statut = ?, statut_force = ?, envoye_le = NULL WHERE id = ?",
                        (statut or None, 1 if statut else 0, i))
        con.commit()
    finally:
        con.close()
    return moteur.reevaluer()


def _tout_reevaluer():
    """Après un changement de thèmes ou de lieux : thème, lieu et statut recalculés pour ce qui n'est pas envoyé."""
    con = _con()
    try:
        con.execute("""UPDATE mention SET lat = NULL, lon = NULL, geo_prec = NULL,
                         lieu = CASE WHEN lieu_force = 1 THEN lieu ELSE NULL END,
                         statut = CASE WHEN statut_force = 1 THEN statut ELSE NULL END
                       WHERE envoye_le IS NULL""")
        con.commit()
    finally:
        con.close()
    return moteur.reevaluer()


def schemas():
    _con().close()      # ouvrir une connexion recharge les thèmes personnalisés
    return {"connecteurs": connecteurs.SCHEMAS,
            "filtres": {k: {"libelle": v[0], "nature": v[1], "aide": v[2]} for k, v in filtres.TYPES.items()},
            "motifs": {k: v[0] for k, v in filtres.MOTIFS.items()},
            "themes": themes.LIBELLES}


def _en_fond(f, *a):
    """Réévaluations longues (géolocalisation à 1 lieu/s) : lancées en arrière-plan, l'interface reste fluide."""
    threading.Thread(target=f, args=a, daemon=True).start()
    return {"lance": True}


def etat_sauvegardes(lister_distant=False):
    con = _con()
    try:
        dests = sauvegarde.destinations(con)
        bilan = etat_lire(con, "derniere_sauvegarde_bilan")
        der = etat_lire(con, "derniere_sauvegarde")
        err = etat_lire(con, "derniere_sauvegarde_erreur")
    finally:
        con.close()
    return {"reglages": sauvegarde.reglages(), "phrase": bool(modele.secrets().get("sauvegarde_phrase")),
            "destinations": dests, "derniere": der, "bilan": json.loads(bilan) if bilan else None, "erreur": err,
            "en_cours": _sauvegarde_en_cours.locked(),
            **(sauvegarde.lister() if lister_distant else {})}


_sauvegarde_en_cours = threading.Lock()


def lancer_sauvegarde():
    """Sauvegarde (pas deux à la fois). Les erreurs sont notées dans le journal et l'état."""
    if not _sauvegarde_en_cours.acquire(blocking=False):
        return
    con = _con()
    try:
        log = moteur._logger(con)
        try:
            sauvegarde.sauvegarder(log)
            etat_ecrire(con, "derniere_sauvegarde_erreur", None)
        except Exception as e:   # noqa: BLE001
            etat_ecrire(con, "derniere_sauvegarde_erreur", f"{maintenant()} : {e}")
            etat_ecrire(con, "derniere_sauvegarde", maintenant())   # évite de réessayer en boucle : prochain essai à l'échéance
            log("erreur", f"sauvegarde impossible : {e}")
        con.commit()
    finally:
        con.close()
        _sauvegarde_en_cours.release()


def etat_robots():
    con = _con()
    try:
        top = [dict(r) for r in con.execute("""SELECT domaine, count(*) AS n, sum(etat = 'ok') AS ok,
                   sum(etat = 'interdit') AS interdit, max(visite_le) AS vu FROM page GROUP BY domaine
                   ORDER BY n DESC LIMIT 40""")]
        return {"reglages": config.charger()["robot"], "robots": robot.stats(con), "sites": top}
    finally:
        con.close()


def chercher_index(q, perimetre=None):
    con = _con()
    try:
        f = [{"type": "phrase", "valeur": [q.strip('"')]}] if q.startswith('"') else [{"type": "tous_mots", "valeur": q.split()}]
        req, lignes = robot.chercher(con, filtres.normaliser(f), perimetre or None, limite=50)
        return {"requete": req, "pages": [{"url": p["url"], "titre": p["titre"], "domaine": p["domaine"],
                                           "extrait": p["extrait"], "change_le": p["change_le"], "etat": p["etat"]}
                                          for p in lignes]}
    finally:
        con.close()


def liste_themes():
    con = _con()
    try:
        return themes.liste_complete(con)
    finally:
        con.close()


def liste_lieux():
    con = _con()
    try:
        perso = [dict(r) for r in con.execute("SELECT * FROM lieu_perso ORDER BY nom")]
        appris = [dict(r) for r in con.execute("""SELECT g.requete, g.lat, g.lon, g.nom, g.le,
                  (SELECT count(*) FROM mention m WHERE m.lat = g.lat AND m.lon = g.lon) AS n
                  FROM geocache g WHERE g.lat IS NOT NULL ORDER BY n DESC LIMIT 300""")]
        return {"perso": perso, "appris": appris}
    finally:
        con.close()


def regler_source(domaine, liste=None, type_=None):
    con = _con()
    try:
        con.execute("""INSERT INTO source (domaine, type, liste) VALUES (?, ?, ?)
                       ON CONFLICT (domaine) DO UPDATE SET liste = excluded.liste,
                         type = COALESCE(excluded.type, source.type)""", (domaine, type_, liste or None))
        con.execute("""UPDATE mention SET statut = NULL WHERE domaine = ? AND statut_force = 0
                       AND envoye_le IS NULL""", (domaine,))
        con.commit()
    finally:
        con.close()
    return moteur.reevaluer()


def _ecrire(fonction, *args):
    con = _con()
    try:
        r = fonction(con, *args)
        con.commit()
        return r
    finally:
        con.close()


# ---------------------------------------------------------------------------- HTTP
class _Gestionnaire(BaseHTTPRequestHandler):
    server_version = f"eNetenv/{VERSION}"

    def log_message(self, *a):
        pass

    def _envoyer(self, corps, type_, code=200):
        self.send_response(code)
        self.send_header("Content-Type", type_)
        self.send_header("Content-Length", str(len(corps)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(corps)

    def _json(self, obj, code=200):
        self._envoyer(json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8", code)

    def _hote_local(self):
        return (self.headers.get("Host") or "").split(":")[0] in ("127.0.0.1", "localhost")

    def do_GET(self):  # noqa: N802
        if not self._hote_local():
            return self._json({"erreur": "hôte refusé"}, 403)
        u = urlsplit(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if u.path in FICHIERS_UI:
                f = UI / FICHIERS_UI[u.path]
                corps = f.read_bytes()
                if f.name == "index.html":
                    corps = corps.replace(b"__JETON__", json.dumps(config.jeton()).encode())
                type_ = (mimetypes.guess_type(f.name)[0] or "text/plain") + "; charset=utf-8"
                return self._envoyer(corps, type_)
            routes = {
                "/api/etat": lambda: etat(),
                "/api/mentions": lambda: mentions(q),
                "/api/mention": lambda: detail(int(q.get("id", 0))) or {"erreur": "introuvable"},
                "/api/relations": lambda: liens(int(q.get("id", 0))),
                "/api/sources": lambda: liste_sources(),
                "/api/categories": lambda: categories(),
                "/api/stats": lambda: stats_jours(int(q.get("jours", 30))),
                "/api/journal": lambda: journal(min(int(q.get("n", 200)), 1000)),
                "/api/reglages": lambda: reglages(),
                "/api/themes": lambda: liste_themes(),
                "/api/robots": lambda: etat_robots(),
                "/api/robots/chercher": lambda: chercher_index(q.get("q", ""), q.get("perimetre")),
                "/api/sauvegardes": lambda: etat_sauvegardes(q.get("distant") == "1"),
                "/api/lieux": lambda: liste_lieux(),
                "/api/schemas": lambda: schemas(),
            }
            if u.path in routes:
                return self._json(routes[u.path]())
            self._json({"erreur": "introuvable"}, 404)
        except Exception as e:   # noqa: BLE001
            self._json({"erreur": str(e)}, 500)

    def do_POST(self):  # noqa: N802
        if not self._hote_local():
            return self._json({"erreur": "hôte refusé"}, 403)
        if not config.jeton() or self.headers.get("X-Enetenv-Token") != config.jeton():
            return self._json({"erreur": "jeton manquant ou invalide"}, 403)
        n = int(self.headers.get("Content-Length") or 0)
        try:
            c = json.loads(self.rfile.read(n) or b"{}") if n else {}
        except ValueError:
            return self._json({"erreur": "JSON invalide"}, 400)
        p = urlsplit(self.path).path
        try:
            if p == "/api/collecte":
                kw = {"push": c.get("push"), "requete_id": c.get("requete_id")}
                if c.get("attendre"):
                    return self._json(moteur.cycle(**kw))
                if moteur.occupe():
                    return self._json({"lance": False, "erreur": None, "message": "une collecte est déjà en cours"})
                threading.Thread(target=moteur.cycle, kwargs=kw, daemon=True).start()
                return self._json({"lance": True, "erreur": None, "message": "collecte lancée"})
            if p == "/api/envoi":
                return self._json(moteur.envoyer_maintenant())
            if p == "/api/ajouter":
                con = _con()
                try:
                    i, md = sources.manuel(con, c["url"], note=c.get("note"), lieu=c.get("lieu"), date=c.get("date"),
                                           theme=c.get("theme"), titre=c.get("titre"))
                finally:
                    con.close()
                moteur.reevaluer()
                return self._json({"id": i, "meta": md, "doublon": i is None})
            if p == "/api/mention":
                return self._json({"statuts": modifier_mention(int(c["id"]), c.get("lieu"), c.get("statut"))})
            if p == "/api/source":
                return self._json({"statuts": regler_source(c["domaine"], c.get("liste"), c.get("type"))})
            if p == "/api/categorie":
                return self._json({"id": _ecrire(modele.categorie_enregistrer, c)})
            if p == "/api/categorie/archiver":
                _ecrire(modele.categorie_archiver, int(c["id"]), bool(c.get("archive", True)))
                return self._json({"ok": True})
            if p == "/api/requete":
                return self._json({"id": _ecrire(modele.requete_enregistrer, c)})
            if p == "/api/requete/archiver":
                _ecrire(modele.requete_archiver, int(c["id"]), bool(c.get("archive", True)))
                return self._json({"ok": True})
            if p == "/api/requete/tester":
                return self._json(moteur.tester(c))
            if p == "/api/reglages":
                regler(c.get("valeurs") or {})
                return self._json({"ok": True})
            if p == "/api/score":
                return self._json(_en_fond(regler_score, c.get("score") or {}))
            if p == "/api/theme":
                code = _ecrire(themes.enregistrer, c)
                return self._json({"code": code, **(_en_fond(_tout_reevaluer) if c.get("reevaluer") else {})})
            if p == "/api/theme/reinitialiser":
                _ecrire(themes.reinitialiser, c["code"])
                return self._json({"ok": True})
            if p == "/api/themes/appliquer":
                return self._json(_en_fond(_tout_reevaluer))
            if p == "/api/lieu":
                i = _ecrire(lieux.lieu_enregistrer, c)
                return self._json({"id": i, **(_en_fond(_tout_reevaluer) if c.get("reevaluer", True) else {})})
            if p == "/api/robot":
                return self._json({"id": _ecrire(robot.enregistrer, c)})
            if p == "/api/robot/reglages":
                cfg = config.charger()
                cfg["robot"] = {"actif": bool(c.get("actif", True)),
                                "pages_par_minute": max(1, min(int(c.get("pages_par_minute") or 30), 600))}
                config.sauver(cfg)
                return self._json({"ok": True})
            if p == "/api/sauvegarde/lancer":
                if _sauvegarde_en_cours.locked():
                    return self._json({"lance": False, "message": "une sauvegarde est déjà en cours"})
                return self._json(_en_fond(lancer_sauvegarde))
            if p == "/api/sauvegarde/reglages":
                sauvegarde.regler(c)
                return self._json({"ok": True})
            if p == "/api/sauvegarde/phrase":
                ph = c.get("phrase") or ""
                if len(ph) < 12:
                    raise ValueError("phrase secrète : 12 caractères au moins")
                modele.secret_ecrire("sauvegarde_phrase", ph)
                return self._json({"ok": True})
            if p == "/api/destination":
                return self._json({"id": _ecrire(sauvegarde.destination_enregistrer, c)})
            if p == "/api/destination/supprimer":
                _ecrire(sauvegarde.destination_supprimer, int(c["id"]))
                return self._json({"ok": True})
            if p == "/api/destination/tester":
                return self._json(_ecrire(sauvegarde.tester, int(c["id"])))
            if p == "/api/sauvegarde/restaurer":
                if c.get("confirmation") != "RESTAURER":
                    raise ValueError("confirmation manquante : tape RESTAURER")
                with moteur._verrou:   # aucune collecte pendant le remplacement de la base
                    con = _con()
                    log = moteur._logger(con)
                    con.close()
                    return self._json(sauvegarde.restaurer(c["id"], c.get("phrase") or None, log))
            if p == "/api/lieu/chercher":
                return self._json(lieux.rechercher(c.get("q") or "", config.charger().get("contact", "")))
            if p == "/api/secret":
                import re as _re
                if not _re.fullmatch(r"[a-z0-9_]{2,40}", str(c.get("cle", ""))):
                    raise ValueError("nom de secret invalide (lettres minuscules, chiffres, _)")
                modele.secret_ecrire(c["cle"], (c.get("valeur") or "").strip())
                return self._json({"ok": True})
            if p == "/api/maj":
                from . import maj
                v = maj.disponible()
                _ecrire(lambda con: etat_ecrire(con, "maj_dispo", v))
                return self._json({"maj_dispo": v})
            self._json({"erreur": "introuvable"}, 404)
        except (KeyError, ValueError) as e:
            self._json({"erreur": str(e)}, 400)
        except Exception as e:   # noqa: BLE001
            self._json({"erreur": str(e)}, 500)


# ---------------------------------------------------------------------------- boucle
def _verifier_maj(log):
    """Une fois par jour au plus : y a-t-il une version plus récente sur GitHub ? (signalée, jamais installée seule)"""
    from . import maj
    con = _con()
    try:
        dernier = etat_lire(con, "maj_verifiee")
        if dernier and dernier[:10] == maintenant()[:10]:
            return
        etat_ecrire(con, "maj_dispo", maj.disponible())
        etat_ecrire(con, "maj_verifiee", maintenant())
        con.commit()
    except Exception as e:   # noqa: BLE001
        log.info("vérification de mise à jour impossible : %s", e)
    finally:
        con.close()


def _boucle():
    """Toutes les 5 minutes : lance les requêtes dont la fréquence est atteinte (chacune la sienne)."""
    log = moteur.journal()
    time.sleep(20)   # laisse Windows finir de démarrer (réseau)
    while not _arret.is_set():
        _verifier_maj(log)
        try:
            b = moteur.cycle(toutes=False)
            if b.get("requetes"):
                log.info("cycle terminé : %s", b)
        except Exception:   # noqa: BLE001
            log.exception("cycle en échec")
        try:
            if sauvegarde.due():
                lancer_sauvegarde()
        except Exception:   # noqa: BLE001
            log.exception("sauvegarde automatique en échec")
        _reveil.wait(300)
        _reveil.clear()


def _securiser_prive():
    """Windows : le dossier des secrets n'est lisible que par SYSTEM et les Administrateurs."""
    import os
    import subprocess
    config.PRIVE.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        subprocess.run(["icacls", str(config.PRIVE), "/inheritance:r", "/grant:r", "*S-1-5-18:(OI)(CI)F",
                        "*S-1-5-32-544:(OI)(CI)F"], capture_output=True)


def lancer():
    config.preparer()
    _securiser_prive()
    log = moteur.journal()
    con = _con()
    etat_ecrire(con, "en_cours", None)    # un arrêt brutal pendant une collecte a pu laisser l'indicateur levé
    etat_ecrire(con, "maj_verifiee", None)
    con.commit()
    con.close()
    port = int(config.charger().get("port", 8766))
    serveur = ThreadingHTTPServer(("127.0.0.1", port), _Gestionnaire)
    serveur.daemon_threads = True
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    threading.Thread(target=_boucle, daemon=True).start()
    threading.Thread(target=robot.boucle, args=(lambda: config.charger()["robot"], log), daemon=True).start()
    log.info("service eNetenv %s démarré · http://127.0.0.1:%s", VERSION, port)
    print(f"eNetenv {VERSION} · tableau de bord http://127.0.0.1:{port} · Ctrl+C pour arrêter", flush=True)
    try:
        while not _arret.is_set():
            _arret.wait(1)
    except KeyboardInterrupt:
        pass
    finally:
        _arret.set()
        _reveil.set()
        robot._arret.set()
        serveur.shutdown()
        log.info("service eNetenv arrêté")
