"""Collecteurs. Chacun ne lit que des TITRES, dates, liens et métadonnées publiques ;
aucun document, image ou vidéo n'est téléchargé ni conservé."""
import datetime as dt
import email.utils
import html
import json
import re
import urllib.parse
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

from . import net
from .db import etat_lire, etat_ecrire
from .pipeline import ajouter

SIRAT = "https://www.sirat.bj/wp-json/wp/v2"


def _iso(d):
    return d.astimezone(dt.timezone.utc).replace(microsecond=0).isoformat() if d else None


# ---------------------------------------------------------------------------- SIRAT
def sirat(con, log):
    """Communiqués et documents (PDF) + actualités publiés par la SIRAT, via l'API WordPress publique.
    Premier passage : tout l'historique ; ensuite, seulement ce qui est paru depuis le dernier passage."""
    nouveaux = 0
    for type_, cle, filtre in (("media", "sirat_media_apres", "&mime_type=application/pdf"),
                               ("posts", "sirat_posts_apres", "")):
        apres = etat_lire(con, cle)
        plus_recent = apres
        page = 1
        while page <= 30:
            url = f"{SIRAT}/{type_}?per_page=100&page={page}&orderby=date&order=desc{filtre}"
            if apres:
                url += "&after=" + urllib.parse.quote(apres)
            try:
                items = json.loads(net.get(url))
            except Exception as e:   # noqa: BLE001 — WordPress répond 400 après la dernière page
                if page == 1:
                    log("avert", f"SIRAT {type_} : {e}")
                break
            if not items:
                break
            for it in items:
                lien = it.get("source_url") if type_ == "media" else it.get("link")
                titre = html.unescape(re.sub(r"<[^>]+>", "", (it.get("title") or {}).get("rendered") or "")).strip()
                if not lien or not titre:
                    continue
                date_gmt = (it.get("date_gmt") or "")[:19]
                date = (it.get("date") or "")[:19]          # heure du site : celle qu'utilise le filtre « after »
                publie = date_gmt + "+00:00" if date_gmt else None
                if ajouter(con, "sirat", lien, titre, publie_le=publie, source_nom="SIRAT SA",
                           domaine_source="sirat.bj"):
                    nouveaux += 1
                if date and (not plus_recent or date > plus_recent):
                    plus_recent = date
            con.commit()
            if len(items) < 100:
                break
            page += 1
        if plus_recent:
            etat_ecrire(con, cle, plus_recent)
            con.commit()
    return nouveaux


# ---------------------------------------------------------------------------- Google Actualités
def gnews(con, log, requetes):
    """Flux RSS de Google Actualités, édition Bénin en français. Le titre se termine par « - Source »."""
    nouveaux = 0
    for q in requetes:
        url = ("https://news.google.com/rss/search?" +
               urllib.parse.urlencode({"q": f"{q} when:30d", "hl": "fr", "gl": "BJ", "ceid": "BJ:fr"}))
        try:
            racine = ET.fromstring(net.get(url))
        except Exception as e:   # noqa: BLE001
            log("avert", f"Google Actualités « {q} » : {e}")
            continue
        for it in racine.iter("item"):
            titre = (it.findtext("title") or "").strip()
            lien = (it.findtext("link") or "").strip()
            src = it.find("source")
            src_nom = (src.text or "").strip() if src is not None else None
            src_url = src.get("url") if src is not None else None
            if src_nom and titre.endswith(" - " + src_nom):
                titre = titre[: -len(src_nom) - 3].strip()
            try:
                publie = _iso(email.utils.parsedate_to_datetime(it.findtext("pubDate")))
            except (TypeError, ValueError):
                publie = None
            if lien and titre and ajouter(con, "gnews", lien, titre, publie_le=publie, source_nom=src_nom,
                                          domaine_source=net.domaine(src_url) if src_url else None):
                nouveaux += 1
        con.commit()
    return nouveaux


# ---------------------------------------------------------------------------- ajout manuel
class _Meta(HTMLParser):
    def __init__(self):
        super().__init__()
        self.meta, self.titre, self._dans_titre = {}, "", False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta":
            cle = (a.get("property") or a.get("name") or "").lower()
            if cle and a.get("content") and cle not in self.meta:
                self.meta[cle] = a["content"]
        elif tag == "title":
            self._dans_titre = True

    def handle_endtag(self, tag):
        if tag == "title":
            self._dans_titre = False

    def handle_data(self, data):
        if self._dans_titre:
            self.titre += data


def metadonnees(url):
    """Titre, image, date et nom du site d'après les balises Open Graph de la page, si elle est lisible
    sans connexion. Les réseaux sociaux renvoient souvent peu de chose : ce n'est pas bloquant."""
    try:
        p = _Meta()
        p.feed(net.get(url, timeout=20, essais=1)[:2_000_000].decode("utf-8", "replace"))
    except Exception:   # noqa: BLE001
        return {}
    m = p.meta
    return {"titre": html.unescape(m.get("og:title") or p.titre.strip()) or None,
            "image": m.get("og:image") or m.get("og:video") or None,
            "publie": m.get("article:published_time") or m.get("og:updated_time") or None,
            "site": m.get("og:site_name") or None,
            "resume": html.unescape(m.get("og:description") or m.get("description") or "")[:600] or None}


def manuel(con, url, note=None, lieu=None, date=None, theme=None, titre=None):
    """Ajout d'un lien à la main (Facebook, YouTube, article…). Renvoie (id, métadonnées) ; id None = déjà connu."""
    md = metadonnees(url)
    t = titre or md.get("titre") or note or url
    publie = date or md.get("publie")
    i = ajouter(con, "manuel", url, t, publie_le=publie, source_nom=md.get("site"), media_url=md.get("image"),
                note=note, lieu=lieu, theme=theme, resume=md.get("resume"))
    con.commit()
    return i, md


# ---------------------------------------------------------------------------- flux RSS / Atom (médias, sites)
def _texte_html(s, n=600):
    t = html.unescape(re.sub(r"<[^>]+>", " ", s or ""))
    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r"\s+([.,])", r"\1", t)   # espace laissée par une balise retirée (pas « : » ni « ? » en français)
    t = re.sub(r"\s*(?:Lire la suite|Read more|\[…\]|\[\.\.\.\])\s*$", "", t)
    return t[:n] or None


def _date_flux(s):
    if not s:
        return None
    try:
        return _iso(email.utils.parsedate_to_datetime(s))
    except (TypeError, ValueError):
        pass
    try:
        d = dt.datetime.fromisoformat(s.strip().replace("Z", "+00:00"))
        return _iso(d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc))
    except ValueError:
        return None


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def lire_flux(octets):
    """Articles d'un flux RSS 2.0 ou Atom : [{titre, lien, publie, resume, media}]."""
    racine = ET.fromstring(octets)
    out = []
    for it in racine.iter():
        if _local(it.tag) not in ("item", "entry"):
            continue
        d = {"titre": None, "lien": None, "publie": None, "resume": None, "media": None}
        for e in it:
            nom = _local(e.tag)
            if nom == "title":
                d["titre"] = _texte_html(e.text, 300)
            elif nom == "link":
                d["lien"] = d["lien"] or (e.get("href") if e.get("href") else (e.text or "").strip()) or None
            elif nom in ("pubDate", "published", "updated", "date") and not d["publie"]:
                d["publie"] = _date_flux(e.text)
            elif nom in ("description", "summary") and not d["resume"]:
                d["resume"] = _texte_html(e.text)
            elif nom in ("enclosure", "content", "thumbnail") and e.get("url") and not d["media"]:
                if (e.get("type") or "image").split("/")[0] in ("image", "video") or nom == "thumbnail":
                    d["media"] = e.get("url")
        if d["titre"] and d["lien"]:
            out.append(d)
    return out


def rss(con, log, flux):
    """Flux RSS/Atom configurés (médias béninois, sites institutionnels…)."""
    nouveaux = 0
    for f in flux:
        if not f.get("actif", True):
            continue
        try:
            articles = lire_flux(net.get(f["url"]))
        except Exception as e:   # noqa: BLE001 — un flux en panne n'arrête pas les autres
            log("avert", f"flux {f.get('nom') or f['url']} : {e}")
            continue
        for a in articles:
            if ajouter(con, "rss", a["lien"], a["titre"], publie_le=a["publie"], source_nom=f.get("nom"),
                       media_url=a["media"], resume=a["resume"], domaine_source=f.get("domaine")):
                nouveaux += 1
        con.commit()
    return nouveaux


# ---------------------------------------------------------------------------- GDELT (presse mondiale)
def gdelt(con, log, requetes):
    """API DOC de GDELT : articles de presse du monde entier, filtrés par les requêtes (Bénin, lieux…).
    GDELT demande au plus une requête toutes les 5 secondes."""
    import time
    nouveaux = 0
    for i, q in enumerate(requetes):
        if i:
            time.sleep(6)
        url = ("https://api.gdeltproject.org/api/v2/doc/doc?" +
               urllib.parse.urlencode({"query": q, "mode": "artlist", "format": "json", "maxrecords": 75,
                                       "timespan": "3d", "sort": "datedesc"}))
        try:
            brut = net.get(url, timeout=60).decode("utf-8", "replace").strip()
            arts = json.loads(brut).get("articles", []) if brut.startswith("{") else []
            if not brut.startswith("{"):
                log("avert", f"GDELT « {q} » : {brut[:120]}")
        except Exception as e:   # noqa: BLE001
            log("avert", f"GDELT « {q} » : {e}")
            continue
        for a in arts:
            publie = None
            if a.get("seendate"):
                try:
                    publie = _iso(dt.datetime.strptime(a["seendate"], "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc))
                except ValueError:
                    pass
            if a.get("url") and a.get("title") and ajouter(
                    con, "gdelt", a["url"], html.unescape(a["title"]).strip(), publie_le=publie,
                    source_nom=a.get("domain"), media_url=a.get("socialimage") or None):
                nouveaux += 1
        con.commit()
    return nouveaux


# ---------------------------------------------------------------------------- YouTube (clé d'API facultative)
def youtube(con, log, cle, requetes):
    """Vidéos récentes (API YouTube Data v3, région Bénin, français). Clé gratuite : console Google Cloud.
    Chaque recherche coûte 100 unités sur 10 000 par jour : garder peu de requêtes."""
    if not cle:
        return 0
    apres = etat_lire(con, "youtube_apres") or _iso(dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=7))
    nouveaux, debut = 0, _iso(dt.datetime.now(dt.timezone.utc))
    for q in requetes:
        url = ("https://www.googleapis.com/youtube/v3/search?" + urllib.parse.urlencode({
            "part": "snippet", "q": q, "type": "video", "order": "date", "maxResults": 25,
            "regionCode": "BJ", "relevanceLanguage": "fr", "publishedAfter": apres.replace("+00:00", "Z"),
            "key": cle}))
        try:
            items = json.loads(net.get(url)).get("items", [])
        except Exception as e:   # noqa: BLE001
            log("avert", f"YouTube « {q} » : {str(e).replace(cle, '***')}")
            continue
        for it in items:
            vid, sn = (it.get("id") or {}).get("videoId"), it.get("snippet") or {}
            if not vid:
                continue
            vignette = ((sn.get("thumbnails") or {}).get("high") or {}).get("url")
            if ajouter(con, "youtube", f"https://www.youtube.com/watch?v={vid}", html.unescape(sn.get("title") or ""),
                       publie_le=_date_flux(sn.get("publishedAt")), source_nom=sn.get("channelTitle"),
                       media_url=vignette, resume=_texte_html(sn.get("description")), domaine_source="youtube.com"):
                nouveaux += 1
        con.commit()
    etat_ecrire(con, "youtube_apres", debut)
    con.commit()
    return nouveaux
