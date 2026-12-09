"""Ajout manuel d'un lien (Facebook, TikTok, YouTube, article…) avec ses métadonnées Open Graph.
Les autres sources passent par les requêtes (voir connecteurs.py)."""
import html
from html.parser import HTMLParser

from . import net
from .pipeline import ajouter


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
