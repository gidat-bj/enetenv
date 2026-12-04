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
            "site": m.get("og:site_name") or None}


def manuel(con, url, note=None, lieu=None, date=None, theme=None, titre=None):
    """Ajout d'un lien à la main (Facebook, YouTube, article…). Renvoie (id, métadonnées) ; id None = déjà connu."""
    md = metadonnees(url)
    t = titre or md.get("titre") or note or url
    publie = date or md.get("publie")
    i = ajouter(con, "manuel", url, t, publie_le=publie, source_nom=md.get("site"), media_url=md.get("image"),
                note=note, lieu=lieu, theme=theme)
    con.commit()
    return i, md
