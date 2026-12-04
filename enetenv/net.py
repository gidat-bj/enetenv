"""Accès réseau et normalisation (URL, texte)."""
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

from . import VERSION

UA = f"eNetenv/{VERSION} (+https://github.com/gidat-bj/enetenv)"

# Paramètres de pistage retirés de l'URL canonique
PISTAGE = re.compile(r"^(utm_|fbclid$|gclid$|igshid$|mibextid$|si$|ref$|ref_src$|__cft__|__tn__|s$)")


def get(url, timeout=30, essais=2, entetes=None):
    """GET simple avec identification claire du logiciel. Renvoie les octets."""
    h = {"User-Agent": UA, "Accept-Language": "fr"}
    h.update(entetes or {})
    derniere = None
    for i in range(essais):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403, 404, 410):
                raise
            derniere = e
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            derniere = e
        time.sleep(2 * (i + 1))
    raise derniere


def canonique(url):
    """URL canonique : schéma et hôte en minuscules, sans fragment ni paramètres de pistage."""
    p = urllib.parse.urlsplit(url.strip())
    hote = (p.hostname or "").lower()
    if hote.startswith("www."):
        hote = hote[4:]
    if hote in ("m.facebook.com", "web.facebook.com", "mobile.facebook.com"):
        hote = "facebook.com"
    q = [(k, v) for k, v in urllib.parse.parse_qsl(p.query, keep_blank_values=True) if not PISTAGE.match(k)]
    chemin = p.path.rstrip("/") or "/"
    port = f":{p.port}" if p.port and p.port not in (80, 443) else ""
    return urllib.parse.urlunsplit(((p.scheme or "https").lower(), hote + port, chemin,
                                    urllib.parse.urlencode(q), ""))


def domaine(url):
    """Domaine « enregistrable » simplifié : www. retiré, sous-domaines gardés pour .bj (ex. presidence.bj)."""
    hote = (urllib.parse.urlsplit(url).hostname or "").lower()
    if hote.startswith("www."):
        hote = hote[4:]
    parties = hote.split(".")
    if len(parties) > 2 and parties[-2] not in ("gouv", "co", "com", "org"):
        hote = ".".join(parties[-2:])
    elif len(parties) > 3:
        hote = ".".join(parties[-3:])
    return hote


def sans_accents(t):
    """Minuscules sans accents, longueur conservée caractère par caractère (pour garder les positions)."""
    out = []
    for c in t:
        d = unicodedata.normalize("NFKD", c)
        base = "".join(x for x in d if not unicodedata.combining(x)) or c
        out.append(base[0] if base else c)
    return "".join(out).lower().replace("’", "'")


def norm_titre(t):
    """Titre réduit à ses mots (pour repérer les doublons repris d'un site à l'autre)."""
    return re.sub(r"[^a-z0-9]+", " ", sans_accents(t or "")).strip()
