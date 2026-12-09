"""Connecteurs : chaque type de source sait chercher des articles à partir de paramètres et de filtres.

Interface commune :
    chercher(params, filtres, curseur, ctx) -> (articles, nouveau_curseur, info)
  articles : [{titre, lien, publie, resume, media, source_nom, domaine}]
  curseur  : état propre au connecteur entre deux passages (dernière date vue…)
  info     : {"url": requête réellement envoyée, ...} pour l'aperçu dans l'interface
  ctx      : {"secrets": {...}}

SCHEMAS décrit les paramètres de chaque connecteur : l'interface en fait des formulaires, sans code
spécifique. Ajouter un type de source = ajouter une fonction et son schéma ici.
"""
import datetime as dt
import email.utils
import html
import json
import re
import time
import urllib.parse
import xml.etree.ElementTree as ET

from . import filtres as F
from . import net

SCHEMAS = {
    "gnews": {
        "libelle": "Google Actualités",
        "aide": "Recherche dans Google Actualités (flux RSS). Les filtres sont traduits en opérateurs Google : "
                "\"phrase\", OR, -exclure, site:, intitle:, when:.",
        "textuels_a_la_source": True,
        "champs": [
            {"cle": "edition", "libelle": "Édition", "type": "choix", "defaut": "BJ:fr",
             "choix": ["BJ:fr", "FR:fr", "CI:fr", "SN:fr", "TG:fr", "NE:fr", "BF:fr", "NG:en", "GH:en", "US:en"]},
            {"cle": "strict", "libelle": "Revérifier les mots dans le titre et le résumé", "type": "booleen",
             "defaut": False, "aide": "Google cherche aussi dans le texte complet ; coché = plus précis, moins de résultats"},
        ],
    },
    "gdelt": {
        "libelle": "GDELT (presse mondiale)",
        "aide": "Articles de presse du monde entier (3 derniers jours par défaut). Une requête toutes les 5 s au plus.",
        "textuels_a_la_source": True,
        "champs": [
            {"cle": "pays", "libelle": "Pays de la source (code FIPS)", "type": "texte", "defaut": "BN",
             "aide": "BN = Bénin ; vide = tous les pays"},
            {"cle": "max", "libelle": "Nombre maximal d'articles", "type": "nombre", "defaut": 75},
        ],
    },
    "rss": {
        "libelle": "Flux RSS / Atom",
        "aide": "Un ou plusieurs flux (médias, institutions…). Tous les filtres sont appliqués localement.",
        "textuels_a_la_source": False,
        "champs": [
            {"cle": "urls", "libelle": "Adresses des flux (une par ligne)", "type": "liste", "requis": True},
        ],
    },
    "wordpress": {
        "libelle": "Site WordPress",
        "aide": "Lit l'API publique d'un site WordPress (comme sirat.bj) : articles, pages, documents PDF.",
        "textuels_a_la_source": False,
        "champs": [
            {"cle": "site", "libelle": "Adresse du site", "type": "url", "requis": True, "aide": "ex. https://www.sirat.bj"},
            {"cle": "contenus", "libelle": "Contenus", "type": "multichoix", "defaut": ["posts", "pdf"],
             "choix": ["posts", "pages", "pdf"]},
            {"cle": "nom", "libelle": "Nom de la source", "type": "texte"},
        ],
    },
    "youtube": {
        "libelle": "YouTube",
        "aide": "Vidéos récentes (API officielle). Clé gratuite à renseigner dans Réglages > Secrets. "
                "Chaque passage coûte 100 unités sur 10 000 par jour.",
        "textuels_a_la_source": True,
        "champs": [
            {"cle": "region", "libelle": "Région", "type": "texte", "defaut": "BJ"},
            {"cle": "langue", "libelle": "Langue", "type": "texte", "defaut": "fr"},
        ],
    },
}


def _iso(d):
    return d.astimezone(dt.timezone.utc).replace(microsecond=0).isoformat() if d else None


def texte_html(s, n=600):
    t = html.unescape(re.sub(r"<[^>]+>", " ", s or ""))
    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r"\s+([.,])", r"\1", t)   # espace laissée par une balise retirée (pas « : » ni « ? » en français)
    t = re.sub(r"\s*(?:Lire la suite|Read more|\[…\]|\[\.\.\.\])\s*$", "", t)
    return t[:n] or None


def date_flux(s):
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
                d["titre"] = texte_html(e.text, 300)
            elif nom == "link":
                d["lien"] = d["lien"] or (e.get("href") if e.get("href") else (e.text or "").strip()) or None
            elif nom in ("pubDate", "published", "updated", "date") and not d["publie"]:
                d["publie"] = date_flux(e.text)
            elif nom in ("description", "summary") and not d["resume"]:
                d["resume"] = texte_html(e.text)
            elif nom in ("enclosure", "content", "thumbnail") and e.get("url") and not d["media"]:
                if (e.get("type") or "image").split("/")[0] in ("image", "video") or nom == "thumbnail":
                    d["media"] = e.get("url")
        if d["titre"] and d["lien"]:
            out.append(d)
    return out


def _avec_domaine(a, domaine=None):
    a["domaine"] = domaine or net.domaine(a.get("lien") or "")
    return a


# ---------------------------------------------------------------------------- Google Actualités
def gnews(params, filtres, curseur, ctx):
    q = F.requete_google(filtres)
    if not q:
        raise ValueError("ajoute au moins un mot, une phrase ou un site")
    ed = (params.get("edition") or "BJ:fr").split(":")
    pays, langue = ed[0], ed[1] if len(ed) > 1 else "fr"
    if "when:" not in q:
        q += " when:30d"
    url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(
        {"q": q, "hl": langue, "gl": pays, "ceid": f"{pays}:{langue}"})
    racine = ET.fromstring(net.get(url))
    out = []
    for it in racine.iter("item"):
        titre = (it.findtext("title") or "").strip()
        src = it.find("source")
        src_nom = (src.text or "").strip() if src is not None else None
        src_url = src.get("url") if src is not None else None
        if src_nom and titre.endswith(" - " + src_nom):
            titre = titre[: -len(src_nom) - 3].strip()
        lien = (it.findtext("link") or "").strip()
        if titre and lien:
            out.append(_avec_domaine({"titre": titre, "lien": lien, "publie": date_flux(it.findtext("pubDate")),
                                      "resume": texte_html(it.findtext("description")), "media": None,
                                      "source_nom": src_nom}, net.domaine(src_url) if src_url else None))
    return out, curseur, {"url": url, "requete": q}


# ---------------------------------------------------------------------------- GDELT
_dernier_gdelt = [0.0]


def gdelt(params, filtres, curseur, ctx):
    q = F.requete_gdelt(filtres)
    if params.get("pays"):
        q = (q + f" sourcecountry:{params['pays']}").strip()
    if not q:
        raise ValueError("ajoute au moins un mot, un site ou un pays")
    jours = F.valeurs(filtres, "periode_jours")
    attente = 6 - (time.monotonic() - _dernier_gdelt[0])
    if attente > 0:
        time.sleep(attente)
    url = "https://api.gdeltproject.org/api/v2/doc/doc?" + urllib.parse.urlencode({
        "query": q, "mode": "artlist", "format": "json", "maxrecords": int(params.get("max") or 75),
        "timespan": f"{min(jours)}d" if jours else "3d", "sort": "datedesc"})
    brut = net.get(url, timeout=60).decode("utf-8", "replace").strip()
    _dernier_gdelt[0] = time.monotonic()
    if not brut.startswith("{"):
        raise ValueError(f"GDELT : {brut[:150]}")
    out = []
    for a in json.loads(brut).get("articles", []):
        publie = None
        if a.get("seendate"):
            try:
                publie = _iso(dt.datetime.strptime(a["seendate"], "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc))
            except ValueError:
                pass
        if a.get("url") and a.get("title"):
            out.append(_avec_domaine({"titre": html.unescape(a["title"]).strip(), "lien": a["url"], "publie": publie,
                                      "resume": None, "media": a.get("socialimage") or None,
                                      "source_nom": a.get("domain")}))
    return out, curseur, {"url": url, "requete": q}


# ---------------------------------------------------------------------------- RSS
def rss(params, filtres, curseur, ctx):
    urls = params.get("urls") or []
    if isinstance(urls, str):
        urls = [u.strip() for u in urls.splitlines() if u.strip()]
    if not urls:
        raise ValueError("indique au moins une adresse de flux")
    out, erreurs = [], []
    for u in urls:
        try:
            for a in lire_flux(net.get(u)):
                out.append(_avec_domaine(dict(a, source_nom=None)))
        except Exception as e:   # noqa: BLE001 — un flux en panne n'empêche pas les autres
            erreurs.append(f"{u} : {e}")
    if erreurs and not out:
        raise ValueError(" · ".join(erreurs)[:400])
    return out, curseur, {"url": " · ".join(urls), "erreurs": erreurs}


# ---------------------------------------------------------------------------- WordPress
def wordpress(params, filtres, curseur, ctx):
    site = (params.get("site") or "").rstrip("/")
    if not site.startswith("http"):
        raise ValueError("adresse du site invalide")
    dom = net.domaine(site)
    contenus = params.get("contenus") or ["posts", "pdf"]
    recherche = F.requete_simple([f for f in filtres if f["type"] in ("tous_mots", "phrase")])
    curseur = dict(curseur or {})
    out, urls = [], []
    for c in contenus:
        chemin, filtre = {"posts": ("posts", ""), "pages": ("pages", ""),
                          "pdf": ("media", "&mime_type=application/pdf")}.get(c, (None, None))
        if not chemin:
            continue
        apres = curseur.get(c)
        plus_recent = apres
        for page in range(1, 31):
            url = f"{site}/wp-json/wp/v2/{chemin}?per_page=100&page={page}&orderby=date&order=desc{filtre}"
            if apres:
                url += "&after=" + urllib.parse.quote(apres)
            if recherche:
                url += "&search=" + urllib.parse.quote(recherche.replace('"', ""))
            if page == 1:
                urls.append(url)
            try:
                items = json.loads(net.get(url))
            except Exception:   # noqa: BLE001 — WordPress répond 400 après la dernière page
                if page == 1:
                    raise
                break
            if not isinstance(items, list) or not items:
                break
            for it in items:
                lien = it.get("source_url") if chemin == "media" else it.get("link")
                titre = html.unescape(re.sub(r"<[^>]+>", "", (it.get("title") or {}).get("rendered") or "")).strip()
                if not lien or not titre:
                    continue
                d_gmt, d_loc = (it.get("date_gmt") or "")[:19], (it.get("date") or "")[:19]
                resume = texte_html((it.get("excerpt") or {}).get("rendered")) if chemin != "media" else None
                out.append(_avec_domaine({"titre": titre, "lien": lien,
                                          "publie": d_gmt + "+00:00" if d_gmt else None, "resume": resume,
                                          "media": None, "source_nom": params.get("nom") or dom}, dom))
                if d_loc and (not plus_recent or d_loc > plus_recent):
                    plus_recent = d_loc
            if len(items) < 100:
                break
        if plus_recent:
            curseur[c] = plus_recent
    return out, curseur, {"url": " · ".join(urls)}


# ---------------------------------------------------------------------------- YouTube
def youtube(params, filtres, curseur, ctx):
    cle = (ctx.get("secrets") or {}).get("youtube_cle")
    if not cle:
        raise ValueError("clé YouTube absente (Réglages > Secrets)")
    q = F.requete_simple(filtres)
    if not q:
        raise ValueError("ajoute au moins un mot")
    curseur = dict(curseur or {})
    apres = curseur.get("apres") or _iso(dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=7))
    debut = _iso(dt.datetime.now(dt.timezone.utc))
    url = "https://www.googleapis.com/youtube/v3/search?" + urllib.parse.urlencode({
        "part": "snippet", "q": q, "type": "video", "order": "date", "maxResults": 25,
        "regionCode": params.get("region") or "BJ", "relevanceLanguage": params.get("langue") or "fr",
        "publishedAfter": apres.replace("+00:00", "Z"), "key": cle})
    try:
        items = json.loads(net.get(url)).get("items", [])
    except Exception as e:   # noqa: BLE001
        raise ValueError(str(e).replace(cle, "***")) from None
    out = []
    for it in items:
        vid, sn = (it.get("id") or {}).get("videoId"), it.get("snippet") or {}
        if vid:
            out.append({"titre": html.unescape(sn.get("title") or ""), "lien": f"https://www.youtube.com/watch?v={vid}",
                        "publie": date_flux(sn.get("publishedAt")), "resume": texte_html(sn.get("description")),
                        "media": ((sn.get("thumbnails") or {}).get("high") or {}).get("url"),
                        "source_nom": sn.get("channelTitle"), "domaine": "youtube.com"})
    curseur["apres"] = debut
    return out, curseur, {"url": url.replace(cle, "***"), "requete": q}


FONCTIONS = {"gnews": gnews, "gdelt": gdelt, "rss": rss, "wordpress": wordpress, "youtube": youtube}


def chercher(type_, params, filtres, curseur, ctx):
    if type_ not in FONCTIONS:
        raise ValueError(f"connecteur inconnu : {type_}")
    return FONCTIONS[type_](params or {}, filtres, curseur or {}, ctx)
