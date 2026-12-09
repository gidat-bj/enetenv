"""Robots d'exploration : construisent un INDEX LOCAL de pages web, interrogeable comme une source.

Deux périmètres :
  benin  part des sites de départ et ne suit que les liens vers des sites béninois (.bj) ou des sites
         autorisés (ceux de départ et ceux que tu ajoutes). PRIORITAIRE.
  monde  part des sites de départ et suit aussi les liens vers d'autres sites, dans la limite d'une
         profondeur et d'un nombre de pages par site.

Règles de politesse (celles des moteurs de recherche) :
  - robots.txt respecté (un site qui interdit les robots n'est pas visité : LinkedIn, Facebook… l'interdisent) ;
  - au plus une page par seconde et par site (ou le Crawl-delay demandé par le site) ;
  - budget global de pages par minute, réglable ; robot clairement identifié.
De chaque page sont gardés : titre, date, extrait du texte (3 000 caractères), liens. Les PDF sont notés
(titre = texte du lien) sans être téléchargés. Les pages d'accueil et de liste sont revisitées souvent
(nouveautés), les autres rarement.
"""
import datetime as dt
import hashlib
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from html.parser import HTMLParser

from . import VERSION, net
from .db import connexion, maintenant

UA = f"eNetenv-robot/{VERSION} (+https://github.com/gidat-bj/enetenv)"
TAILLE_MAX = 2_000_000
EXTRAIT = 3000
IGNORER = re.compile(r"\.(?:jpe?g|png|gif|webp|svg|ico|css|js|mp4|mp3|avi|mov|zip|rar|7z|exe|apk|docx?|xlsx?|pptx?|woff2?|ttf)$", re.I)
JAMAIS = re.compile(r"/(?:wp-admin|wp-login|login|connexion|panier|cart|checkout|feed|xmlrpc)\b|[?&](?:replytocom|share|print)=", re.I)

SCHEMA = """
CREATE TABLE IF NOT EXISTS robot (
  id INTEGER PRIMARY KEY AUTOINCREMENT, nom TEXT NOT NULL,
  perimetre TEXT NOT NULL DEFAULT 'benin',        -- benin | monde
  graines TEXT,                                   -- adresses de départ, une par ligne
  domaines TEXT,                                  -- sites autorisés en plus (benin), une par ligne
  profondeur INTEGER NOT NULL DEFAULT 3, pages_par_site INTEGER NOT NULL DEFAULT 2000,
  priorite INTEGER NOT NULL DEFAULT 1, actif INTEGER NOT NULL DEFAULT 1, cree_le TEXT, modifie_le TEXT
);
CREATE TABLE IF NOT EXISTS page (
  id INTEGER PRIMARY KEY AUTOINCREMENT, robot_id INTEGER NOT NULL, url TEXT NOT NULL UNIQUE, domaine TEXT,
  titre TEXT, texte TEXT, publie TEXT, profondeur INTEGER NOT NULL DEFAULT 0,
  etat TEXT NOT NULL DEFAULT 'a_visiter',          -- a_visiter, ok, pdf, interdit, erreur, ignore
  code INTEGER, empreinte TEXT, decouvert_le TEXT, visite_le TEXT, change_le TEXT, prochaine TEXT, erreurs INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS page_file ON page (etat, prochaine);
CREATE INDEX IF NOT EXISTS page_domaine ON page (domaine);
CREATE INDEX IF NOT EXISTS page_change ON page (change_le);
CREATE VIRTUAL TABLE IF NOT EXISTS page_fts USING fts5(titre, texte, content='page', content_rowid='id',
  tokenize='unicode61 remove_diacritics 2');
CREATE TRIGGER IF NOT EXISTS page_fts_i AFTER INSERT ON page BEGIN
  INSERT INTO page_fts(rowid, titre, texte) VALUES (new.id, new.titre, new.texte); END;
CREATE TRIGGER IF NOT EXISTS page_fts_d AFTER DELETE ON page BEGIN
  INSERT INTO page_fts(page_fts, rowid, titre, texte) VALUES ('delete', old.id, old.titre, old.texte); END;
CREATE TRIGGER IF NOT EXISTS page_fts_u AFTER UPDATE OF titre, texte ON page BEGIN
  INSERT INTO page_fts(page_fts, rowid, titre, texte) VALUES ('delete', old.id, old.titre, old.texte);
  INSERT INTO page_fts(rowid, titre, texte) VALUES (new.id, new.titre, new.texte); END;
"""

GRAINES_BENIN = """https://www.gouv.bj/
https://www.presidence.bj/
https://www.sirat.bj/
https://www.beninwebtv.com/
https://www.24haubenin.info/
https://lanouvelletribune.info/
https://matinlibre.com/
https://www.banouto.bj/
https://lanation.bj/
https://ortb.bj/"""


def preparer(con):
    con.executescript(SCHEMA)
    if not con.execute("SELECT 1 FROM robot LIMIT 1").fetchone():
        con.execute("""INSERT INTO robot (nom, perimetre, graines, profondeur, pages_par_site, priorite, actif, cree_le)
                       VALUES ('Robot Bénin', 'benin', ?, 4, 5000, 1, 1, ?)""", (GRAINES_BENIN, maintenant()))
        con.execute("""INSERT INTO robot (nom, perimetre, graines, profondeur, pages_par_site, priorite, actif, cree_le)
                       VALUES ('Robot Monde', 'monde', '', 2, 300, 2, 0, ?)""", (maintenant(),))
        semer(con)


def _lignes(t):
    return [x.strip() for x in (t or "").splitlines() if x.strip() and not x.strip().startswith("#")]


def _dom(url):
    h = (urllib.parse.urlsplit(url).hostname or "").lower()
    return h[4:] if h.startswith("www.") else h


def normaliser(url, base=None):
    """URL absolue, http(s), sans fragment ni paramètres de pistage ; None si à ignorer."""
    try:
        u = urllib.parse.urljoin(base, url.strip()) if base else url.strip()
    except ValueError:
        return None
    p = urllib.parse.urlsplit(u)
    if p.scheme not in ("http", "https") or not p.hostname:
        return None
    if IGNORER.search(p.path) or JAMAIS.search(u):
        return None
    return net.canonique(u)


def semer(con):
    """Ajoute à la file les adresses de départ de chaque robot (sans doublon)."""
    for r in con.execute("SELECT * FROM robot"):
        for g in _lignes(r["graines"]):
            u = normaliser(g)
            if u:
                con.execute("""INSERT OR IGNORE INTO page (robot_id, url, domaine, profondeur, etat, decouvert_le, prochaine)
                               VALUES (?, ?, ?, 0, 'a_visiter', ?, ?)""", (r["id"], u, _dom(u), maintenant(), maintenant()))
                # une adresse de départ déjà connue redevient prioritaire si elle appartient à ce robot
                con.execute("UPDATE page SET profondeur = 0 WHERE url = ? AND robot_id = ?", (u, r["id"]))


# ---------------------------------------------------------------------------- lecture d'une page
class _Lecteur(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.titre, self.meta, self.liens, self.morceaux = "", {}, [], []
        self._ignore, self._dans_titre, self._lien, self._texte_lien = 0, False, None, []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style", "noscript", "svg", "nav", "footer", "header", "form"):
            self._ignore += 1
        elif tag == "title":
            self._dans_titre = True
        elif tag == "meta":
            k = (a.get("property") or a.get("name") or a.get("itemprop") or "").lower()
            if k and a.get("content") and k not in self.meta:
                self.meta[k] = a["content"]
        elif tag == "a" and a.get("href"):
            self._lien, self._texte_lien = a["href"], []
        elif tag in ("p", "br", "li", "h1", "h2", "h3", "div", "tr"):
            self.morceaux.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "svg", "nav", "footer", "header", "form") and self._ignore:
            self._ignore -= 1
        elif tag == "title":
            self._dans_titre = False
        elif tag == "a" and self._lien:
            self.liens.append((self._lien, " ".join(self._texte_lien).strip()))
            self._lien = None

    def handle_data(self, d):
        if self._dans_titre:
            self.titre += d
        if self._lien is not None:
            self._texte_lien.append(d.strip())
        if not self._ignore:
            self.morceaux.append(d)


def lire_html(octets, url):
    p = _Lecteur()
    try:
        p.feed(octets.decode("utf-8", "replace"))
    except Exception:   # noqa: BLE001 — HTML cassé : on garde ce qui a été lu
        pass
    texte = re.sub(r"[ \t\r\f\v]+", " ", "".join(p.morceaux))
    texte = re.sub(r"\s*\n\s*", "\n", texte).strip()
    m = p.meta
    titre = (m.get("og:title") or p.titre or "").strip()
    publie = m.get("article:published_time") or m.get("datepublished") or m.get("date") or m.get("dc.date")
    desc = m.get("og:description") or m.get("description") or ""
    return {"titre": re.sub(r"\s+", " ", titre)[:300], "texte": ((desc + "\n") if desc else "") + texte[:EXTRAIT],
            "publie": publie, "liens": [(normaliser(h, url), t) for h, t in p.liens]}


# ---------------------------------------------------------------------------- robots.txt et politesse
_robots = {}
_dernier = {}
_verrou = threading.Lock()


def _hote(url):
    """Hôte avec son port : clé de politesse et de robots.txt (un site = un hôte)."""
    return urllib.parse.urlsplit(url).netloc.lower()


def _regles(hote, schema="https"):
    r = _robots.get(hote)
    if r and time.time() - r[0] < 86400:
        return r[1]
    rp = urllib.robotparser.RobotFileParser()
    try:
        req = urllib.request.Request(f"{schema}://{hote}/robots.txt", headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=15) as f:
            rp.parse(f.read(300_000).decode("utf-8", "replace").splitlines())
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            rp.disallow_all = True
        else:
            rp.allow_all = True
    except Exception:   # noqa: BLE001 — site injoignable : on réessaiera plus tard
        rp.allow_all = True
    _robots[hote] = (time.time(), rp)
    return rp


def autorise(url):
    p = urllib.parse.urlsplit(url)
    return _regles(p.netloc.lower(), p.scheme).can_fetch(UA, url)


def _delai(hote):
    rp = _robots.get(hote, (0, None))[1]
    d = rp.crawl_delay(UA) if rp else None
    return min(max(float(d or 1), 1.0), 30.0)


def _pret(hote):
    return time.monotonic() - _dernier.get(hote, 0) >= _delai(hote)


# ---------------------------------------------------------------------------- périmètre
def _dans_perimetre(robot, url, dom_parent, profondeur, con):
    d = _dom(url)
    if robot["perimetre"] == "benin":
        autorises = {_dom(g) for g in _lignes(robot["graines"])} | {x.lower().removeprefix("www.")
                                                                     for x in _lignes(robot["domaines"])}
        if not (d.endswith(".bj") or any(d == a or d.endswith("." + a) for a in autorises)):
            return False
    else:
        if d != dom_parent and profondeur > robot["profondeur"]:
            return False
    if profondeur > robot["profondeur"] + (2 if robot["perimetre"] == "benin" and d == dom_parent else 0):
        return False
    n = con.execute("SELECT count(*) FROM page WHERE domaine = ? AND robot_id = ?", (d, robot["id"])).fetchone()[0]
    return n < robot["pages_par_site"]


# ---------------------------------------------------------------------------- une visite
def _prochaine(profondeur, change):
    """Pages d'accueil et de liste : revisitées toutes les 6 h ; autres : 30 jours (7 si elles changent)."""
    h = 6 if profondeur <= 1 else (24 * 7 if change else 24 * 30)
    return (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=h)).replace(microsecond=0).isoformat()


def visiter(con, page, robot):
    url, dom = page["url"], page["domaine"]
    if not autorise(url):
        con.execute("UPDATE page SET etat = 'interdit', visite_le = ?, prochaine = ? WHERE id = ?",
                    (maintenant(), _prochaine(9, False), page["id"]))
        return "interdit"
    _dernier[_hote(url)] = time.monotonic()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,application/xhtml+xml",
                                                   "Accept-Language": "fr,en;q=0.5"})
        with urllib.request.urlopen(req, timeout=25) as r:
            type_ = (r.headers.get("Content-Type") or "").lower()
            final = normaliser(r.geturl()) or url
            if "pdf" in type_:
                con.execute("UPDATE page SET etat = 'pdf', code = ?, visite_le = ?, prochaine = ? WHERE id = ?",
                            (r.status, maintenant(), _prochaine(9, False), page["id"]))
                return "pdf"
            if "html" not in type_:
                con.execute("UPDATE page SET etat = 'ignore', code = ?, visite_le = ?, prochaine = ? WHERE id = ?",
                            (r.status, maintenant(), _prochaine(9, False), page["id"]))
                return "ignore"
            octets = r.read(TAILLE_MAX)
    except urllib.error.HTTPError as e:
        con.execute("""UPDATE page SET etat = 'erreur', code = ?, erreurs = erreurs + 1, visite_le = ?, prochaine = ?
                       WHERE id = ?""", (e.code, maintenant(), _prochaine(9, False), page["id"]))
        return "erreur"
    except Exception:   # noqa: BLE001
        con.execute("""UPDATE page SET etat = CASE WHEN erreurs >= 2 THEN 'erreur' ELSE 'a_visiter' END,
                       erreurs = erreurs + 1, visite_le = ?, prochaine = ? WHERE id = ?""",
                    (maintenant(), (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=2)).isoformat(), page["id"]))
        return "erreur"
    d = lire_html(octets, final)
    emp = hashlib.sha1((d["titre"] + d["texte"]).encode()).hexdigest()
    change = emp != page["empreinte"]
    con.execute("""UPDATE page SET etat = 'ok', code = 200, titre = ?, texte = ?, publie = COALESCE(?, publie),
                   empreinte = ?, visite_le = ?, change_le = CASE WHEN ? THEN ? ELSE change_le END, prochaine = ?,
                   erreurs = 0 WHERE id = ?""",
                (d["titre"] or None, d["texte"], d["publie"], emp, maintenant(), 1 if change else 0, maintenant(),
                 _prochaine(page["profondeur"], change), page["id"]))
    if page["profondeur"] < robot["profondeur"] + 2:
        for lien, texte_lien in d["liens"][:400]:
            if not lien or lien == url:
                continue
            if not _dans_perimetre(robot, lien, dom, page["profondeur"] + 1, con):
                continue
            est_pdf = lien.lower().split("?")[0].endswith(".pdf")
            con.execute("""INSERT OR IGNORE INTO page (robot_id, url, domaine, profondeur, etat, titre, decouvert_le, prochaine,
                           change_le) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (robot["id"], lien, _dom(lien), page["profondeur"] + 1, "pdf" if est_pdf else "a_visiter",
                         (texte_lien or None) if est_pdf else None, maintenant(), maintenant(),
                         maintenant() if est_pdf else None))
    return "ok"


def pas(con, budget_restant):
    """Visite au plus une page parmi celles qui sont dues, en respectant le délai par site et la priorité
    des robots (Bénin d'abord). Renvoie le résultat ou None si rien n'est prêt."""
    candidats = con.execute("""
        SELECT p.*, r.priorite FROM page p JOIN robot r ON r.id = p.robot_id
        WHERE r.actif = 1 AND p.etat IN ('a_visiter', 'ok') AND p.prochaine <= ?
        ORDER BY r.priorite, p.profondeur, p.prochaine LIMIT 200""", (maintenant(),)).fetchall()
    for c in candidats:
        if _pret(_hote(c["url"])):
            robot = con.execute("SELECT * FROM robot WHERE id = ?", (c["robot_id"],)).fetchone()
            r = visiter(con, c, robot)
            con.commit()
            return r
    return None


# ---------------------------------------------------------------------------- boucle et statistiques
_arret = threading.Event()


def boucle(reglages, log):
    """Tourne en continu dans le service : `pages_par_minute` au plus, pause si désactivé."""
    con = connexion()
    try:
        while not _arret.is_set():
            r = reglages()
            if not r.get("actif", True):
                _arret.wait(30)
                continue
            intervalle = 60.0 / max(1, int(r.get("pages_par_minute", 30)))
            debut = time.monotonic()
            try:
                res = pas(con, None)
            except Exception as e:   # noqa: BLE001
                log.warning("robot : %s", e)
                res = None
            if res is None:
                _arret.wait(5)
            else:
                _arret.wait(max(0.0, intervalle - (time.monotonic() - debut)))
    finally:
        con.close()


def stats(con):
    out = []
    for r in con.execute("SELECT * FROM robot ORDER BY priorite, id"):
        d = dict(r)
        d.update({k: v for k, v in zip(("total", "indexees", "a_visiter", "pdf", "interdites", "erreurs"), con.execute(
            """SELECT count(*), sum(etat = 'ok'), sum(etat = 'a_visiter'), sum(etat = 'pdf'), sum(etat = 'interdit'),
                      sum(etat = 'erreur') FROM page WHERE robot_id = ?""", (r["id"],)).fetchone(), strict=True)})
        d["sites"] = con.execute("SELECT count(DISTINCT domaine) FROM page WHERE robot_id = ?", (r["id"],)).fetchone()[0]
        d["derniere_visite"] = con.execute("SELECT max(visite_le) FROM page WHERE robot_id = ?", (r["id"],)).fetchone()[0]
        d["par_heure"] = con.execute("SELECT count(*) FROM page WHERE robot_id = ? AND visite_le >= ?",
                                     (r["id"], (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=1)).isoformat())).fetchone()[0]
        out.append(d)
    return out


def enregistrer(con, d):
    nom = (d.get("nom") or "").strip()
    if not nom:
        raise ValueError("le nom du robot est obligatoire")
    per = "monde" if d.get("perimetre") == "monde" else "benin"
    graines = "\n".join(u for u in (normaliser(x) for x in _lignes(d.get("graines"))) if u)
    vals = (nom, per, graines, "\n".join(_lignes(d.get("domaines"))), max(0, min(int(d.get("profondeur") or 3), 10)),
            max(10, int(d.get("pages_par_site") or 2000)), int(d.get("priorite") or 1), 1 if d.get("actif", True) else 0,
            maintenant())
    if d.get("id"):
        con.execute("""UPDATE robot SET nom = ?, perimetre = ?, graines = ?, domaines = ?, profondeur = ?, pages_par_site = ?,
                       priorite = ?, actif = ?, modifie_le = ? WHERE id = ?""", (*vals, int(d["id"])))
        i = int(d["id"])
    else:
        i = con.execute("""INSERT INTO robot (nom, perimetre, graines, domaines, profondeur, pages_par_site, priorite, actif,
                           modifie_le, cree_le) VALUES (?,?,?,?,?,?,?,?,?,?)""", (*vals, maintenant())).lastrowid
    semer(con)
    return i


# ---------------------------------------------------------------------------- recherche dans l'index
def _terme(t):
    t = t.replace('"', " ").strip()
    return f'"{t}"' if t else None


def requete_fts(filtres):
    """Traduit les filtres de texte en requête FTS5 (sans accents grâce au tokenizer)."""
    from . import filtres as F
    et = [x for x in (_terme(t) for t in F.valeurs(filtres, "tous_mots") + F.valeurs(filtres, "phrase")) if x]
    for f in filtres:
        if f["type"] == "un_de":
            alt = [x for x in (_terme(t) for t in f["valeur"]) if x]
            if alt:
                et.append("(" + " OR ".join(alt) + ")")
    et += [f"titre : {x}" for x in (_terme(t) for t in F.valeurs(filtres, "dans_titre")) if x]
    q = " AND ".join(et)
    for x in (_terme(t) for t in F.valeurs(filtres, "exclure")):
        if x and q:
            q += f" NOT {x}"
    return q


def chercher(con, filtres, robot=None, depuis=None, limite=300):
    """Pages de l'index qui correspondent aux filtres de texte. robot : id, « benin », « monde » ou None (tous)."""
    q = requete_fts(filtres)
    if not q:
        raise ValueError("ajoute au moins un mot ou une phrase (tous ces mots, phrase exacte, au moins un de…)")
    sql = """SELECT p.*, snippet(page_fts, 1, '', '', ' … ', 40) AS extrait FROM page_fts
             JOIN page p ON p.id = page_fts.rowid JOIN robot r ON r.id = p.robot_id
             WHERE page_fts MATCH ? AND p.etat IN ('ok', 'pdf')"""
    args = [q]
    if robot in ("benin", "monde"):
        sql += " AND r.perimetre = ?"
        args.append(robot)
    elif robot:
        sql += " AND r.id = ?"
        args.append(int(robot))
    from . import filtres as F
    sites = F.valeurs(filtres, "site")
    if sites:
        sql += " AND (" + " OR ".join("p.domaine = ? OR p.domaine LIKE ?" for _ in sites) + ")"
        for x in sites:
            x = x.lower().removeprefix("www.")
            args += [x, "%." + x]
    if depuis:
        sql += " AND p.change_le > ?"
        args.append(depuis)
    sql += " ORDER BY COALESCE(p.publie, p.change_le) DESC LIMIT ?"
    args.append(limite)
    return q, con.execute(sql, args).fetchall()
