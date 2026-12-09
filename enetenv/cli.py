"""Ligne de commande. Quand le service tourne, les actions passent par lui (un seul écrivain sur la base) ;
sinon elles s'exécutent directement (droits administrateur nécessaires sous Windows)."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
import webbrowser

from . import VERSION, config

V, J, R, G, N = "\033[32m", "\033[33m", "\033[31m", "\033[90m", "\033[0m"
if os.name == "nt":
    os.system("")   # active les couleurs ANSI dans la console Windows


class ServiceAbsent(Exception):
    pass


def api(chemin, corps=None, timeout=30):
    port = config.charger().get("port", 8766)
    req = urllib.request.Request(f"http://127.0.0.1:{port}{chemin}",
                                 data=None if corps is None else json.dumps(corps).encode(),
                                 headers={"X-Enetenv-Token": config.jeton(), "Content-Type": "application/json"},
                                 method="GET" if corps is None else "POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read())
        except ValueError:
            return {"erreur": f"HTTP {e.code}"}
    except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
        raise ServiceAbsent(str(e)) from e


def _local(msg="service injoignable : exécution directe"):
    print(f"{G}({msg}){N}")


def c_etat(a):
    try:
        e = api("/api/etat")
        print(f"{V}● service actif{N} · v{e['version']}" + (f" · {J}collecte en cours{N}" if e["en_cours"] else ""))
    except ServiceAbsent:
        _local("service arrêté ou injoignable")
        from .service import etat
        e = etat()
    print(f"  dernier cycle : {(e['dernier_cycle'] or 'jamais')[:16].replace('T', ' ')} UTC"
          f" · toutes les {e['intervalle_minutes']} min")
    if e.get("derniere_erreur"):
        print(f"  {R}⚠ {e['derniere_erreur']}{N}")
    m = e["mentions"]
    print(f"  mentions : {e['total']} · validées {m.get('valide', 0)} (à envoyer : {e['a_envoyer']})"
          f" · candidates {m.get('candidat', 0)} · contestées {m.get('conteste', 0)} · sans lieu {m.get('sans_lieu', 0)}"
          f" · hors sujet {m.get('hors_sujet', 0)} · rejetées {m.get('rejete', 0)}")
    print(f"  dernier envoi à GIDAT : {(e.get('dernier_envoi') or 'jamais')[:16].replace('T', ' ')}")
    if e.get("maj_dispo"):
        print(f"  {J}⬆ nouvelle version {e['maj_dispo']} disponible : enetenv update{N}")
    print(f"  données : {config.DATA}")


def c_collecte(a):
    try:
        print("Collecte en cours (le premier passage peut être long : géolocalisation à 1 lieu/s)…")
        b = api("/api/collecte", {"attendre": True, "push": a.envoi or None}, timeout=3 * 3600)
    except ServiceAbsent:
        _local()
        from . import moteur
        b = moteur.cycle(push=a.envoi or None, echo=print)
    if b.get("erreur"):
        print(f"{R}✗ {b['erreur']}{N}")
    print(f"{V}✔{N} nouvelles : " + (", ".join(f"{k} +{v}" for k, v in b.get("nouvelles", {}).items()) or "—"))
    print("  évaluées : " + (", ".join(f"{k} {v}" for k, v in b.get("statuts", {}).items()) or "aucune"))
    if b.get("envoyes"):
        print(f"  {b['envoyes']} export(s) envoyé(s) à GIDAT")


def c_envoyer(a):
    try:
        r = api("/api/envoi", {}, timeout=900)
    except ServiceAbsent:
        _local()
        from . import moteur
        r = moteur.envoyer_maintenant(echo=print)
    print(f"{R}✗ {r['erreur']}{N}" if r.get("erreur") else f"{V}✔{N} {r['envoyes']} export(s) envoyé(s) à GIDAT")


def c_liste(a):
    try:
        lignes = api(f"/api/mentions?n={a.n}&statut={a.statut or ''}")["lignes"]
    except ServiceAbsent:
        from .service import mentions
        lignes = mentions({"statut": a.statut, "n": a.n})["lignes"]
    couleurs = {"valide": V, "candidat": J, "conteste": R, "rejete": R, "hors_sujet": G, "sans_lieu": G}
    for m in lignes:
        c = couleurs.get(m["statut"], "")
        print(f"{c}#{m['id']:<5} {m['statut'] or 'nouveau':<10}{N} {m['score'] or 0:>4} "
              f"{(m['publie_le'] or '')[:10]}  {m['theme'] or '-':<16} {(m['lieu'] or '-')[:18]:<18} "
              f"{(m['titre'] or '')[:70]}  {G}{m['domaine']}{N}")
    if not lignes:
        print("Aucune mention.")


def c_voir(a):
    try:
        m = api(f"/api/mention?id={a.id}")
    except ServiceAbsent:
        from .service import detail
        m = detail(a.id) or {"erreur": "introuvable"}
    if m.get("erreur"):
        sys.exit(f"mention #{a.id} introuvable")
    for k, v in m.items():
        if v not in (None, ""):
            print(f"  {k:<13} {v}")
    try:
        rel = api(f"/api/relations?id={a.id}")
    except ServiceAbsent:
        from .service import liens
        rel = liens(a.id)
    if rel:
        print("\n  Relations :")
        for r in rel:
            sym = {"appuie": f"{V}✔ appuie   {N}", "contredit": f"{R}⚠ contredit{N}", "suit": f"{G}→ suite    {N}"}
            print(f"   {sym.get(r['type'], r['type'])} #{r['id']:<5} {(r['publie_le'] or '')[:10]} "
                  f"{r['etat'] or '-':<9} {(r['titre'] or '')[:70]}  {G}{r['domaine']}{N}")


def c_ajouter(a):
    corps = {"url": a.url, "note": a.note, "lieu": a.lieu, "date": a.date, "theme": a.theme, "titre": a.titre}
    try:
        r = api("/api/ajouter", corps, timeout=600)
    except ServiceAbsent:
        _local()
        from . import moteur, sources
        from .db import connexion
        con = connexion()
        i, md = sources.manuel(con, **{k: v for k, v in corps.items()})
        con.close()
        moteur.reevaluer()
        r = {"id": i, "meta": md, "doublon": i is None}
    if r.get("erreur"):
        sys.exit(f"{R}✗ {r['erreur']}{N}")
    if r["doublon"]:
        print(f"{J}déjà connu{N} (même lien ou même titre sur ce site)")
        return
    md = r.get("meta") or {}
    print(f"{V}✔ ajouté #{r['id']}{N}" + (f" · « {md['titre']} »" if md.get("titre") else " (page illisible sans connexion : titre = note)"))
    print(f"  {G}enetenv voir {r['id']}{N} pour le détail (thème, lieu, score, statut)")


def _modifier(corps):
    try:
        r = api("/api/mention", corps, timeout=600)
    except ServiceAbsent:
        _local()
        from .service import modifier_mention
        r = {"statuts": modifier_mention(corps["id"], corps.get("lieu"), corps.get("statut"))}
    if r.get("erreur"):
        sys.exit(f"{R}✗ {r['erreur']}{N}")
    print(f"{V}✔{N} mention #{corps['id']} mise à jour et réévaluée")


def c_lieu(a):
    _modifier({"id": a.id, "lieu": a.nom})


def c_statut(a):
    _modifier({"id": a.id, "statut": "" if a.statut == "auto" else a.statut})


def c_source(a):
    if not a.domaine:
        try:
            lignes = api("/api/sources")
        except ServiceAbsent:
            from .service import liste_sources
            lignes = liste_sources()
        for r in lignes:
            c = V if r["liste"] == "blanche" else R if r["liste"] == "noire" else ""
            print(f"  {c}{r['domaine']:<28}{N} {r['type'] or '-':<11} {r['liste'] or '':<8} {r['n']} mention(s)")
        return
    corps = {"domaine": a.domaine.lower(), "liste": None if a.liste == "neutre" else a.liste, "type": a.type}
    try:
        r = api("/api/source", corps, timeout=600)
    except ServiceAbsent:
        _local()
        from .service import regler_source
        r = {"statuts": regler_source(corps["domaine"], corps["liste"], corps["type"])}
    print(f"{R}✗ {r['erreur']}{N}" if r.get("erreur") else f"{V}✔{N} {corps['domaine']} : {a.liste}")


def c_config(a):
    cfg = config.charger()
    if not a.cle:
        print(json.dumps(cfg, ensure_ascii=False, indent=2))
        print(f"{G}fichier : {config.FICHIER_CONFIG}{N}")
        return
    noeud, parties = cfg, a.cle.split(".")
    for p in parties[:-1]:
        noeud = noeud.setdefault(p, {})
    if a.valeur is None:
        print(json.dumps(noeud.get(parties[-1]), ensure_ascii=False, indent=2))
        return
    try:
        val = json.loads(a.valeur)
    except ValueError:
        val = a.valeur
    noeud[parties[-1]] = val
    try:
        config.sauver(cfg)
    except PermissionError:
        sys.exit(f"{R}✗ écriture refusée : ouvre le terminal en administrateur{N}")
    print(f"{V}✔{N} {a.cle} = {json.dumps(val, ensure_ascii=False)}  {G}(pris en compte au prochain cycle){N}")


def c_cle(a):
    """Crée la clé d'envoi dédiée (sans passphrase) et affiche la ligne à ajouter sur le serveur GIDAT."""
    config.SSH.mkdir(parents=True, exist_ok=True)
    if not config.CLE_PUSH.exists():
        kg = shutil.which("ssh-keygen") or r"C:\Windows\System32\OpenSSH\ssh-keygen.exe"
        try:
            subprocess.run([kg, "-q", "-t", "ed25519", "-N", "", "-C", "enetenv-push", "-f", str(config.CLE_PUSH)],
                           check=True)
        except (OSError, subprocess.CalledProcessError) as e:
            sys.exit(f"{R}✗ ssh-keygen : {e}. Installe le « Client OpenSSH » (Paramètres > Applications > "
                     f"Fonctionnalités facultatives) et lance ce terminal en administrateur.{N}")
    from .envoi import securiser_cle
    securiser_cle(lambda _n, m: print(f"{J}⚠ {m}{N}"))
    cle = config.CLE_PUSH.with_suffix(".pub").read_text().strip()
    print(f"{V}✔ clé d'envoi :{N} {config.CLE_PUSH}\n")
    print("À faire UNE fois sur le serveur GIDAT (session root) — cette clé ne pourra QUE déposer des mentions :\n")
    print(f"echo 'command=\"/usr/local/bin/gidat ingest-enetenv\",no-pty,no-port-forwarding,"
          f"no-X11-forwarding,no-agent-forwarding {cle}' >> ~/.ssh/authorized_keys\n")


def c_ouvrir(a):
    webbrowser.open(f"http://127.0.0.1:{config.charger().get('port', 8766)}/")


def c_journal(a):
    f = config.JOURNAUX / "enetenv.log"
    if not f.exists():
        sys.exit("journal vide")
    with open(f, encoding="utf-8", errors="replace") as fh:
        print("".join(fh.readlines()[-a.n:]), end="")


def c_update(a):
    from . import maj
    try:
        maj.lancer(forcer=a.forcer)
    except Exception as e:   # noqa: BLE001
        sys.exit(f"{R}✗ mise à jour impossible : {e}{N}")


def c_themes(a):
    from .themes import LIBELLES
    for code, lib in LIBELLES.items():
        print(f"  {code:<22} {lib}")


def c_sauvegarder(a):
    from . import sauvegarde
    try:
        m = sauvegarde.sauvegarder(lambda n, msg: print(("⚠ " if n != "info" else "") + msg))
    except Exception as e:   # noqa: BLE001
        sys.exit(f"{R}✗ {e}{N}")
    print(f"{V}✔ sauvegarde {m['id']}{N} · {len(m['morceaux'])} morceau(x) · copies sur R2 : {m['copies_atteintes']}")


def c_sauvegardes(a):
    from . import sauvegarde
    r = sauvegarde.lister()
    for m in r["sauvegardes"]:
        print(f"  {m['id']}  {m.get('taille_archive', 0) // 1024:>7} Ko  {', '.join(m['ou'])}  "
              f"{G}{json.dumps(m.get('contenu'), ensure_ascii=False)}{N}")
    for e in r["erreurs"]:
        print(f"  {R}⚠ {e}{N}")
    if not r["sauvegardes"]:
        print("Aucune sauvegarde.")


def c_restaurer(a):
    from . import sauvegarde
    if input(f"Remplacer la base actuelle par la sauvegarde {a.id} ? Tape RESTAURER : ").strip() != "RESTAURER":
        sys.exit("annulé")
    try:
        r = sauvegarde.restaurer(a.id, log=lambda n, msg: print(msg))
    except Exception as e:   # noqa: BLE001
        sys.exit(f"{R}✗ {e}{N}")
    print(f"{V}✔ restaurée{N} · ancienne base gardée : {r['ancienne_base']} · redémarre le service : "
          f"enetenv-service restart (ou services.msc)")


def c_service(a):
    from .service import lancer
    lancer()


def main(argv=None):
    # Sortie redirigée (installateur PowerShell, service) : Windows utilise alors cp1252, qui n'a pas
    # « ✔ ». On garde l'encodage mais on remplace ce qu'il ne sait pas écrire au lieu de planter.
    for flux in (sys.stdout, sys.stderr):
        try:
            flux.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(prog="enetenv", description=f"eNetenv {VERSION} — veille web géolocalisée sur le Bénin")
    ap.add_argument("--version", action="version", version=f"eNetenv {VERSION}")
    s = ap.add_subparsers(dest="cmd", metavar="commande")
    s.add_parser("etat", help="état du service et compteurs").set_defaults(f=c_etat)
    p = s.add_parser("collecte", help="lance une collecte maintenant")
    p.add_argument("--envoi", action="store_true", help="et envoie à GIDAT ensuite")
    p.set_defaults(f=c_collecte)
    s.add_parser("envoyer", help="envoie les mentions validées à GIDAT").set_defaults(f=c_envoyer)
    p = s.add_parser("liste", help="dernières mentions")
    p.add_argument("--statut", choices=["valide", "candidat", "conteste", "sans_lieu", "hors_sujet", "rejete"])
    p.add_argument("-n", type=int, default=30)
    p.set_defaults(f=c_liste)
    p = s.add_parser("voir", help="détail d'une mention")
    p.add_argument("id", type=int)
    p.set_defaults(f=c_voir)
    p = s.add_parser("ajouter", help="ajoute un lien à la main (Facebook, YouTube, article…)")
    p.add_argument("url")
    p.add_argument("--note", help="ce que montre le lien (sert de titre si la page est illisible)")
    p.add_argument("--lieu", help="lieu précis, ex. « carrefour Vèdoko »")
    p.add_argument("--date", help="date de publication, ex. 2026-11-28")
    p.add_argument("--theme", help="ex. meteo, inondation, degat_infrastructure, electricite, eau, telecom, incendie, "
                                    "accident, circulation, travaux_routiers… (liste : enetenv themes)")
    p.add_argument("--titre")
    p.set_defaults(f=c_ajouter)
    p = s.add_parser("lieu", help="fixe le lieu d'une mention (\"\" pour revenir à l'automatique)")
    p.add_argument("id", type=int)
    p.add_argument("nom")
    p.set_defaults(f=c_lieu)
    p = s.add_parser("statut", help="force le statut d'une mention")
    p.add_argument("id", type=int)
    p.add_argument("statut", choices=["valide", "rejete", "auto"])
    p.set_defaults(f=c_statut)
    p = s.add_parser("source", help="liste les sources, ou classe un domaine")
    p.add_argument("domaine", nargs="?")
    p.add_argument("liste", nargs="?", choices=["blanche", "noire", "neutre"], default="neutre")
    p.add_argument("--type", choices=["officielle", "presse", "social", "autre"])
    p.set_defaults(f=c_source)
    p = s.add_parser("config", help="affiche ou modifie un réglage, ex. config gidat.hote 1.2.3.4")
    p.add_argument("cle", nargs="?")
    p.add_argument("valeur", nargs="?")
    p.set_defaults(f=c_config)
    s.add_parser("cle", help="crée la clé d'envoi vers GIDAT (administrateur)").set_defaults(f=c_cle)
    s.add_parser("themes", help="liste des thèmes reconnus").set_defaults(f=c_themes)
    s.add_parser("ouvrir", help="ouvre le tableau de bord dans le navigateur").set_defaults(f=c_ouvrir)
    p = s.add_parser("journal", help="dernières lignes du journal")
    p.add_argument("-n", type=int, default=40)
    p.set_defaults(f=c_journal)
    s.add_parser("sauvegarder", help="sauvegarde maintenant (local + R2), administrateur").set_defaults(f=c_sauvegarder)
    s.add_parser("sauvegardes", help="liste des sauvegardes (local et R2)").set_defaults(f=c_sauvegardes)
    p = s.add_parser("restaurer", help="restaure une sauvegarde (administrateur, service arrêté de préférence)")
    p.add_argument("id")
    p.set_defaults(f=c_restaurer)
    p = s.add_parser("update", help="installe la dernière version publiée sur GitHub (demande l'autorisation)")
    p.add_argument("--forcer", action="store_true", help="réinstalle même si la version est déjà la dernière")
    p.set_defaults(f=c_update)
    s.add_parser("service", help="(utilisé par le service Windows) collecte en continu + tableau de bord"
                 ).set_defaults(f=c_service)
    a = ap.parse_args(argv)
    if not getattr(a, "f", None):
        ap.print_help()
        return
    if a.cmd not in ("service",):
        try:
            config.preparer()
        except PermissionError:
            pass
    a.f(a)


if __name__ == "__main__":
    main()
