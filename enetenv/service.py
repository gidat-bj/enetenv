"""Service : collecte à intervalle régulier + petit tableau de bord / API sur 127.0.0.1.

Lancé par le service Windows (WinSW) avec `enetenv service`, ou à la main pour tester.
API locale (127.0.0.1 uniquement) :
  GET  /              tableau de bord (HTML)
  GET  /api/etat      état du service et compteurs (JSON)
  GET  /api/mentions  dernières mentions (JSON) ?statut=valide&n=50
  GET  /api/mention   détail d'une mention ?id=12 · GET /api/sources : sites et classement
  POST /api/collecte  lance une collecte          ┐
  POST /api/envoi     envoie à GIDAT              │ en-tête X-Enetenv-Token obligatoire
  POST /api/ajouter   {"url", "note", "lieu"…}    │ (jeton dans %ProgramData%\\eNetenv\\api.token)
  POST /api/mention   {"id", "lieu"?, "statut"?}  │ un site web ne peut pas envoyer cet en-tête
  POST /api/source    {"domaine", "liste", "type"}┘ à 127.0.0.1 : protège des requêtes forgées
"""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from . import VERSION, config, moteur, sources
from .db import connexion, etat_ecrire, etat_lire, maintenant

_arret = threading.Event()
_reveil = threading.Event()


def etat():
    con = connexion()
    try:
        compte = dict(con.execute("SELECT COALESCE(statut, 'nouveau'), count(*) FROM mention GROUP BY 1").fetchall())
        return {
            "version": VERSION, "maintenant": maintenant(),
            "en_cours": bool(etat_lire(con, "en_cours")),
            "dernier_cycle": etat_lire(con, "dernier_cycle"),
            "derniere_erreur": etat_lire(con, "derniere_erreur"),
            "dernier_envoi": etat_lire(con, "dernier_envoi"),
            "a_envoyer": con.execute("SELECT count(*) FROM mention WHERE statut = 'valide' AND envoye_le IS NULL"
                                     ).fetchone()[0],
            "mentions": compte, "total": sum(compte.values()),
            "intervalle_minutes": config.charger()["intervalle_minutes"],
            "maj_dispo": etat_lire(con, "maj_dispo"),
        }
    finally:
        con.close()


def mentions(statut=None, n=50):
    con = connexion()
    try:
        sql = ("SELECT id, statut, score, theme, themes, etat, n_appuis, n_contra, lieu, geo_prec, titre, domaine, "
               "publie_le, url, raison FROM mention")
        args = []
        if statut:
            sql += " WHERE statut = ?"
            args.append(statut)
        sql += " ORDER BY COALESCE(publie_le, collecte_le) DESC LIMIT ?"
        args.append(int(n))
        return [dict(r) for r in con.execute(sql, args).fetchall()]
    finally:
        con.close()


def detail(i):
    con = connexion()
    try:
        m = con.execute("SELECT * FROM mention WHERE id = ?", (i,)).fetchone()
        return dict(m) if m else None
    finally:
        con.close()


def liens(i):
    """Relations d'une mention : [{type, id, titre, domaine, publie_le, etat, statut, url}]."""
    from .pipeline import relations
    con = connexion()
    try:
        return [{"type": t, "id": r["id"], "titre": r["titre"], "domaine": r["domaine"], "publie_le": r["publie_le"],
                 "etat": r["etat"], "statut": r["statut"], "url": r["url"]} for t, r in relations(con, i)]
    finally:
        con.close()


def liste_sources():
    con = connexion()
    try:
        return [dict(r) for r in con.execute("""
            SELECT s.domaine, s.type, s.liste, count(m.id) AS n FROM source s
            LEFT JOIN mention m ON m.domaine = s.domaine GROUP BY s.domaine
            UNION ALL
            SELECT m.domaine, NULL, NULL, count(*) FROM mention m
            WHERE m.domaine NOT IN (SELECT domaine FROM source) GROUP BY m.domaine
            ORDER BY 4 DESC, 1""").fetchall()]
    finally:
        con.close()


def modifier_mention(i, lieu=None, statut=None):
    con = connexion()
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


def regler_source(domaine, liste=None, type_=None):
    con = connexion()
    try:
        con.execute("""INSERT INTO source (domaine, type, liste) VALUES (?, ?, ?)
                       ON CONFLICT (domaine) DO UPDATE SET liste = excluded.liste,
                         type = COALESCE(excluded.type, source.type)""", (domaine, type_, liste or None))
        # Les mentions de ce domaine sont réévaluées (sauf statut fixé à la main)
        con.execute("""UPDATE mention SET statut = NULL WHERE domaine = ? AND statut_force = 0
                       AND envoye_le IS NULL""", (domaine,))
        con.commit()
    finally:
        con.close()
    return moteur.reevaluer()


PAGE = """<!doctype html><html lang="fr"><head><meta charset="utf-8"><title>eNetenv</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
body{font:14px system-ui,sans-serif;margin:0;background:#0f1115;color:#e6e6e6}
header{padding:14px 20px;background:#171a21;display:flex;gap:16px;align-items:center;flex-wrap:wrap}
h1{font-size:18px;margin:0}h1 b{color:#8ab4f8}
.k{display:flex;gap:10px;flex-wrap:wrap;padding:14px 20px}
.c{background:#171a21;border-radius:10px;padding:10px 14px;min-width:110px}.c b{font-size:20px;display:block}
button{background:#2b3240;color:#fff;border:0;border-radius:8px;padding:8px 12px;cursor:pointer}
button:hover{background:#3a4456}select{background:#171a21;color:#e6e6e6;border:1px solid #333;border-radius:6px;padding:6px}
table{border-collapse:collapse;width:100%}td,th{padding:6px 10px;border-bottom:1px solid #222;text-align:left;vertical-align:top}
th{color:#9aa0a6;font-weight:500}a{color:#8ab4f8}.s{font-size:12px;padding:2px 6px;border-radius:5px;background:#2b3240}
.valide{background:#1e4620}.candidat{background:#4a3b12}.conteste{background:#5b2a12}
.lien{cursor:pointer;color:#8ab4f8}.rel td{background:#141821;font-size:13px}.rejete,.hors_sujet{background:#3a1f1f}.sans_lieu{background:#2f2f3a}
#msg{color:#f6c26b}td.a{white-space:nowrap}td.a button{padding:4px 8px;margin:1px;font-size:13px}main{padding:0 20px 30px}small{color:#9aa0a6}
</style></head><body>
<header><h1><b>eNetenv</b> · veille web Bénin</h1><span id="etat"></span>
<button onclick="act('collecte')">Collecter maintenant</button>
<button onclick="act('envoi')">Envoyer à GIDAT</button><span id="msg"></span></header>
<div class="k" id="k"></div>
<main><p><select id="f" onchange="charger()"><option value="">toutes</option><option>valide</option>
<option>candidat</option><option>conteste</option><option>sans_lieu</option><option>hors_sujet</option><option>rejete</option></select></p>
<table><thead><tr><th>Statut</th><th>Publié</th><th>Thème</th><th>Lieu</th><th>Titre</th><th>Source</th><th>Revue</th></tr></thead>
<tbody id="t"></tbody></table></main>
<script>
const JETON=__JETON__;
const esc=s=>(s??'').toString().replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
async function act(a){document.getElementById('msg').textContent='…';
 const r=await fetch('/api/'+a,{method:'POST',headers:{'X-Enetenv-Token':JETON}});
 const j=await r.json();document.getElementById('msg').textContent=j.erreur?('✗ '+j.erreur):('✔ '+(j.message||'fait'));maj();charger();}
async function maj(){const e=await (await fetch('/api/etat')).json();
 document.getElementById('etat').innerHTML=(e.en_cours?'⏳ collecte en cours':'● actif')+' · v'+esc(e.version)+
  ' · dernier cycle '+esc((e.dernier_cycle||'jamais').slice(0,16).replace('T',' '))+
  (e.derniere_erreur?' · <span style="color:#f28b82">⚠ '+esc(e.derniere_erreur)+'</span>':'')+
  (e.maj_dispo?' · <span style="color:#f6c26b">⬆ '+esc(e.maj_dispo)+' disponible : enetenv update</span>':'');
 const m=e.mentions;document.getElementById('k').innerHTML=
  [['total',e.total],['validées',m.valide||0],['à envoyer',e.a_envoyer],['candidates',m.candidat||0],
   ['contestées',m.conteste||0],['sans lieu',m.sans_lieu||0],['hors sujet',m.hors_sujet||0],['rejetées',m.rejete||0]]
  .map(([a,b])=>'<div class="c"><b>'+b+'</b>'+a+'</div>').join('');}
async function charger(){const f=document.getElementById('f').value;
 const l=await (await fetch('/api/mentions?n=200&statut='+f)).json();
 document.getElementById('t').innerHTML=l.map(m=>'<tr><td><span class="s '+esc(m.statut)+'">'+esc(m.statut)+
  '</span><br><small>#'+m.id+' · '+(m.score??'')+'</small></td><td>'+esc((m.publie_le||'').slice(0,10))+'</td><td>'+
  esc(m.theme)+'</td><td>'+esc(m.lieu)+'<br><small>'+esc(m.geo_prec)+'</small></td><td><a href="'+esc(m.url)+
  '" target="_blank" rel="noopener noreferrer">'+esc(m.titre)+'</a><br><small>'+
  (m.etat?'<b>'+esc(m.etat)+'</b> · ':'')+esc((m.themes||'').replace(/,/g,', '))+
  ((m.n_appuis||m.n_contra)?' · <span class="lien" onclick="liens(this,'+m.id+')">⇄ '+(m.n_appuis||0)+' appui(s)'+
  (m.n_contra?' · ⚠ '+m.n_contra+' contradiction(s)':'')+'</span>':'')+
  '<br>'+esc(m.raison)+'</small></td><td>'+
  esc(m.domaine)+'</td><td class="a"><button title="Valider (sera envoyée à GIDAT)" onclick="statut('+m.id+',&quot;valide&quot;)">✔</button>'+
  '<button title="Rejeter (ne sera jamais envoyée)" onclick="statut('+m.id+',&quot;rejete&quot;)">✗</button>'+
  '<button title="Revenir à l&#39;automatique" onclick="statut('+m.id+',&quot;&quot;)">↺</button>'+
  '<button title="Corriger le lieu" onclick="lieu('+m.id+')">📍</button></td></tr>').join('');}
async function post(u,c){document.getElementById('msg').textContent='…';
 const r=await fetch(u,{method:'POST',headers:{'X-Enetenv-Token':JETON,'Content-Type':'application/json'},body:JSON.stringify(c)});
 const j=await r.json();document.getElementById('msg').textContent=j.erreur?('✗ '+j.erreur):'✔ réévaluée';maj();charger();}
async function liens(el,id){const tr=el.closest('tr');
 if(tr.nextSibling&&tr.nextSibling.classList&&tr.nextSibling.classList.contains('rel')){tr.nextSibling.remove();return;}
 const l=await (await fetch('/api/relations?id='+id)).json();
 const n=document.createElement('tr');n.className='rel';
 n.innerHTML='<td></td><td colspan="6">'+l.map(r=>'<div>'+({appuie:'✔ appuie',contredit:'⚠ contredit',suit:'→ suite'}[r.type]||r.type)+
  ' · '+esc((r.publie_le||'').slice(0,10))+' · '+esc(r.etat||'')+' · <a href="'+esc(r.url)+
  '" target="_blank" rel="noopener noreferrer">'+esc(r.titre)+'</a> <small>'+esc(r.domaine)+' · #'+r.id+'</small></div>').join('')+'</td>';
 tr.after(n);}
function statut(id,s){post('/api/mention',{id:id,statut:s});}
function lieu(id){const l=prompt('Lieu précis (ex. carrefour Vèdoko, pont de Kpédékpo). Vide = automatique :');
 if(l!==null)post('/api/mention',{id:id,lieu:l.trim()});}
maj();charger();setInterval(maj,15000);
</script></body></html>"""


class _Gestionnaire(BaseHTTPRequestHandler):
    server_version = f"eNetenv/{VERSION}"

    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        b = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def _hote_local(self):
        # Refuse les requêtes dont l'en-tête Host n'est pas local (protection contre le « DNS rebinding »)
        h = (self.headers.get("Host") or "").split(":")[0]
        return h in ("127.0.0.1", "localhost")

    def do_GET(self):  # noqa: N802
        if not self._hote_local():
            return self._json({"erreur": "hôte refusé"}, 403)
        u = urlsplit(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if u.path == "/":
                b = PAGE.replace("__JETON__", json.dumps(config.jeton())).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(b)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Frame-Options", "DENY")
                self.end_headers()
                self.wfile.write(b)
            elif u.path == "/api/etat":
                self._json(etat())
            elif u.path == "/api/mention":
                self._json(detail(int(q.get("id", 0))) or {"erreur": "introuvable"})
            elif u.path == "/api/relations":
                self._json(liens(int(q.get("id", 0))))
            elif u.path == "/api/sources":
                self._json(liste_sources())
            elif u.path == "/api/mentions":
                self._json(mentions(q.get("statut") or None, min(int(q.get("n", 50)), 1000)))
            else:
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
            corps = json.loads(self.rfile.read(n) or b"{}") if n else {}
        except ValueError:
            return self._json({"erreur": "JSON invalide"}, 400)
        p = urlsplit(self.path).path
        try:
            if p == "/api/collecte":
                if corps.get("attendre"):
                    self._json(moteur.cycle(push=corps.get("push")))
                elif moteur.occupe():
                    self._json({"lance": False, "erreur": None, "message": "une collecte est déjà en cours"})
                else:
                    threading.Thread(target=moteur.cycle, kwargs={"push": corps.get("push")}, daemon=True).start()
                    self._json({"lance": True, "erreur": None, "message": "collecte lancée"})
            elif p == "/api/envoi":
                self._json(moteur.envoyer_maintenant())
            elif p == "/api/ajouter":
                con = connexion()
                try:
                    i, md = sources.manuel(con, corps["url"], note=corps.get("note"), lieu=corps.get("lieu"),
                                           date=corps.get("date"), theme=corps.get("theme"),
                                           titre=corps.get("titre"))
                finally:
                    con.close()
                moteur.reevaluer()
                self._json({"id": i, "meta": md, "doublon": i is None})
            elif p == "/api/mention":
                self._json({"statuts": modifier_mention(int(corps["id"]), corps.get("lieu"), corps.get("statut"))})
            elif p == "/api/source":
                self._json({"statuts": regler_source(corps["domaine"], corps.get("liste"), corps.get("type"))})
            else:
                self._json({"erreur": "introuvable"}, 404)
        except KeyError as e:
            self._json({"erreur": f"champ manquant : {e}"}, 400)
        except Exception as e:   # noqa: BLE001
            self._json({"erreur": str(e)}, 500)


def _verifier_maj(log):
    """Une fois par jour au plus : y a-t-il une version plus récente sur GitHub ? (signalée, jamais installée seule)"""
    from . import maj
    con = connexion()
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
    log = moteur.journal()
    time.sleep(20)   # laisse Windows finir de démarrer (réseau) avant la première collecte
    while not _arret.is_set():
        _verifier_maj(log)
        try:
            b = moteur.cycle()
            log.info("cycle terminé : %s", b)
        except Exception:   # noqa: BLE001
            log.exception("cycle en échec")
        attente = max(5, int(config.charger().get("intervalle_minutes", 360))) * 60
        _reveil.wait(attente)
        _reveil.clear()


def lancer():
    config.preparer()
    log = moteur.journal()
    con = connexion()
    etat_ecrire(con, "en_cours", None)    # un arrêt brutal pendant une collecte a pu laisser l'indicateur levé
    etat_ecrire(con, "maj_verifiee", None)  # vérifier la version dès le démarrage (après une mise à jour)
    con.commit()
    con.close()
    port = int(config.charger().get("port", 8766))
    serveur = ThreadingHTTPServer(("127.0.0.1", port), _Gestionnaire)
    serveur.daemon_threads = True
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    threading.Thread(target=_boucle, daemon=True).start()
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
        serveur.shutdown()
        log.info("service eNetenv arrêté")
