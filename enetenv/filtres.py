"""Filtres de requête : briques combinables, traduites pour la source quand elle sait les appliquer,
appliquées localement sinon (et toujours pour les filtres « après collecte »).

Un filtre est un dict {"type": ..., "valeur": ...}. La valeur est une liste de termes (ou un texte, un nombre,
un booléen selon le type). Tous les filtres d'une requête doivent être satisfaits (ET logique).

Les MOTIFS extraient des données des titres et résumés (numéros, montants, routes…) : ils servent de filtre
(« au moins un numéro de téléphone ») et sont enregistrés avec chaque mention (données extraites, jamais
envoyées à GIDAT).
"""
import re

from .net import sans_accents

# type → (libellé, nature de la valeur, aide, appliqué à la source si possible ?)
TYPES = {
    "tous_mots":     ("Tous ces mots", "termes", "chaque mot doit apparaître", True),
    "phrase":        ("Phrase exacte", "termes", "chaque phrase doit apparaître telle quelle", True),
    "un_de":         ("Au moins un de", "termes", "au moins un de ces mots ou expressions (OU)", True),
    "exclure":       ("Aucun de ces mots", "termes", "écarte les résultats qui en contiennent un", True),
    "dans_titre":    ("Dans le titre", "termes", "ces mots doivent être dans le titre", True),
    "site":          ("Sites", "termes", "seulement ces sites (vide = tous les sites)", True),
    "exclure_site":  ("Sites exclus", "termes", "jamais ces sites", True),
    "periode_jours": ("Période (jours)", "nombre", "ne garder que les publications des N derniers jours", True),
    "langue":        ("Langue", "texte", "fr, en… (sources qui le permettent)", True),
    "libre":         ("Requête libre", "texte", "texte ajouté tel quel à la requête (opérateurs de la source)", True),
    "regex":         ("Expression régulière", "texte", "doit correspondre au titre ou au résumé", False),
    "regex_exclure": ("Expression régulière à exclure", "texte", "écarte si elle correspond", False),
    "motif":         ("Contient une donnée", "termes", "au moins une donnée de ces types (voir motifs)", False),
    "lieu_requis":   ("Lieu béninois obligatoire", "booleen", "écarte ce qui n'est pas localisable", False),
}

# Motifs d'extraction (texte sans accents, minuscules). Chaque motif renvoie la chaîne trouvée.
MOTIFS = {
    "telephone": ("Numéro de téléphone", r"(?:\+229|00229)?\s?(?:01\s?)?(?:\d{2}[\s.-]?){4}\d{2}\b|\b\d{4}\b(?=\s*\(?(?:numero vert|appel gratuit))"),
    "numero_vert": ("Numéro vert / court", r"numero (?:vert|gratuit|court)[^0-9]{0,15}(\d{3,6})"),
    "communique": ("N° de communiqué / d'acte", r"\bn\s?[°o]\s?\d[\w/.\-]*"),
    "route": ("Route (RN, RNIE…)", r"\b(?:rnie|rn|rd|rp)\s?-?\s?\d{1,3}\b"),
    "pk": ("Point kilométrique", r"\bpk\s?\d+(?:\s?\+\s?\d{1,3})?"),
    "distance": ("Longueur / distance", r"\b\d+(?:[.,]\d+)?\s?(?:km|kilometres?|metres|m)\b"),
    "montant": ("Montant (FCFA…)", r"\b\d[\d\s.,]*\s?(?:milliards?|millions?)?\s?(?:fcfa|f\s?cfa|xof|euros?|€|\$|dollars?)"),
    "pourcentage": ("Pourcentage", r"\b\d+(?:[.,]\d+)?\s?%"),
    "date": ("Date", r"\b\d{1,2}(?:er)?\s(?:janvier|fevrier|mars|avril|mai|juin|juillet|aout|septembre|octobre|"
                     r"novembre|decembre)(?:\s20\d\d)?\b|\b\d{1,2}/\d{1,2}/20\d\d\b"),
    "heure": ("Heure", r"\b\d{1,2}\s?h\s?\d{0,2}\b"),
    "email": ("Adresse e-mail", r"\b[\w.+-]+@[\w-]+\.[\w.]+\b"),
    "url": ("Lien web", r"\bhttps?://\S+"),
    "nombre_personnes": ("Nombre de personnes", r"\b\d[\d\s]*\s(?:personnes|morts?|blesses?|sinistres?|victimes|menages|"
                                                r"familles|habitants|deplaces)\b"),
    "duree": ("Durée", r"\b\d+\s(?:jours?|semaines?|mois|ans?|heures?)\b"),
}
_MOTIFS = {k: re.compile(m) for k, (_l, m) in MOTIFS.items()}


def extraire(texte):
    """Toutes les données reconnues : {motif: [valeurs]} (valeurs dédoublonnées, 10 au plus par motif)."""
    n = sans_accents(texte or "")[:4000]
    out = {}
    for k, m in _MOTIFS.items():
        vals = []
        for x in m.finditer(n):
            v = (x.group(1) if x.groups() and x.group(1) else x.group(0)).strip(" .,;")
            if v and v not in vals:
                vals.append(v)
            if len(vals) >= 10:
                break
        if vals:
            out[k] = vals
    return out


# ---------------------------------------------------------------------------- lecture des filtres
def _termes(v):
    if v is None:
        return []
    if isinstance(v, str):
        return [t.strip() for t in re.split(r"[,;\n]", v) if t.strip()]
    return [str(t).strip() for t in v if str(t).strip()]


def normaliser(filtres):
    """Liste de filtres propre : types connus, valeurs typées, filtres vides retirés."""
    out = []
    for f in filtres or []:
        t = f.get("type")
        if t not in TYPES:
            continue
        nature = TYPES[t][1]
        v = f.get("valeur")
        if nature == "termes":
            v = _termes(v)
            if not v:
                continue
        elif nature == "nombre":
            try:
                v = int(v)
            except (TypeError, ValueError):
                continue
            if v <= 0:
                continue
        elif nature == "booleen":
            v = bool(v) and v not in ("0", "false", "non")
            if not v:
                continue
        else:
            v = str(v or "").strip()
            if not v:
                continue
            if t in ("regex", "regex_exclure"):
                try:
                    re.compile(v)
                except re.error as e:
                    raise ValueError(f"expression régulière invalide ({v}) : {e}") from None
        out.append({"type": t, "valeur": v})
    return out


def valeurs(filtres, t):
    """Toutes les valeurs d'un type (les listes sont concaténées)."""
    out = []
    for f in filtres:
        if f["type"] == t:
            out.extend(f["valeur"] if isinstance(f["valeur"], list) else [f["valeur"]])
    return out


# ---------------------------------------------------------------------------- traduction pour les sources
def _guillemets(t):
    t = t.replace('"', "")
    return f'"{t}"' if " " in t else t


def requete_google(filtres):
    """Opérateurs compris par Google Actualités : "…", OR, -, site:, intitle:, when:Nd."""
    p = []
    p += [_guillemets(t) for t in valeurs(filtres, "tous_mots")]
    p += [f'"{t}"' for t in valeurs(filtres, "phrase")]
    for f in filtres:
        if f["type"] == "un_de":
            p.append("(" + " OR ".join(_guillemets(t) for t in f["valeur"]) + ")")
    p += [f"intitle:{_guillemets(t)}" for t in valeurs(filtres, "dans_titre")]
    p += [f"-{_guillemets(t)}" for t in valeurs(filtres, "exclure")]
    sites = valeurs(filtres, "site")
    if sites:
        p.append("(" + " OR ".join(f"site:{s}" for s in sites) + ")" if len(sites) > 1 else f"site:{sites[0]}")
    p += [f"-site:{s}" for s in valeurs(filtres, "exclure_site")]
    jours = valeurs(filtres, "periode_jours")
    if jours:
        p.append(f"when:{min(jours)}d")
    p += valeurs(filtres, "libre")
    return " ".join(p).strip()


def requete_gdelt(filtres):
    """Syntaxe GDELT DOC : "…", (a OR b), -mot, domain:, -domain:, sourcelang:."""
    p = []
    p += [_guillemets(t) for t in valeurs(filtres, "tous_mots")]
    p += [f'"{t}"' for t in valeurs(filtres, "phrase")]
    for f in filtres:
        if f["type"] == "un_de":
            termes = [_guillemets(t) for t in f["valeur"]]
            p.append("(" + " OR ".join(termes) + ")" if len(termes) > 1 else termes[0])
    p += [f"-{_guillemets(t)}" for t in valeurs(filtres, "exclure")]
    sites = valeurs(filtres, "site")
    if sites:
        p.append("(" + " OR ".join(f"domain:{s}" for s in sites) + ")" if len(sites) > 1 else f"domain:{sites[0]}")
    p += [f"-domain:{s}" for s in valeurs(filtres, "exclure_site")]
    langues = {"fr": "french", "en": "english", "french": "french", "english": "english"}
    p += [f"sourcelang:{langues.get(x.lower(), x.lower())}" for x in valeurs(filtres, "langue")]
    p += valeurs(filtres, "libre")
    return " ".join(p).strip()


def requete_simple(filtres):
    """Pour les sources à recherche simple (YouTube, WordPress) : mots et phrases, OU avec |, exclusions."""
    p = []
    p += [_guillemets(t) for t in valeurs(filtres, "tous_mots")]
    p += [f'"{t}"' for t in valeurs(filtres, "phrase")]
    for f in filtres:
        if f["type"] == "un_de":
            p.append("|".join(_guillemets(t) for t in f["valeur"]))
    p += [f"-{_guillemets(t)}" for t in valeurs(filtres, "exclure")]
    p += valeurs(filtres, "libre")
    return " ".join(p).strip()


# ---------------------------------------------------------------------------- application locale
def _contient(n, terme):
    t = sans_accents(terme).strip()
    if not t:
        return True
    return re.search(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])", n) is not None


def _domaine_ok(domaine, motif):
    d, m = (domaine or "").lower(), motif.lower().removeprefix("www.")
    return d == m or d.endswith("." + m)


def verifier(item, filtres, textuels=True, maintenant=None):
    """(True, None) si l'article passe tous les filtres, sinon (False, raison).
    textuels=False : les filtres de texte ont déjà été appliqués par la source (Google, GDELT…)."""
    titre = sans_accents(item.get("titre") or "")
    tout = titre + " " + sans_accents(item.get("resume") or "")
    if textuels:
        for t in valeurs(filtres, "tous_mots"):
            if not _contient(tout, t):
                return False, f"mot absent : {t}"
        for t in valeurs(filtres, "phrase"):
            if sans_accents(t) not in tout:
                return False, f"phrase absente : {t}"
        for f in filtres:
            if f["type"] == "un_de" and not any(_contient(tout, t) for t in f["valeur"]):
                return False, "aucun des mots « au moins un de »"
        for t in valeurs(filtres, "exclure"):
            if _contient(tout, t):
                return False, f"mot exclu : {t}"
        for t in valeurs(filtres, "dans_titre"):
            if not _contient(titre, t):
                return False, f"pas dans le titre : {t}"
        sites = valeurs(filtres, "site")
        if sites and not any(_domaine_ok(item.get("domaine"), s) for s in sites):
            return False, "site non retenu"
    for s in valeurs(filtres, "exclure_site"):
        if _domaine_ok(item.get("domaine"), s):
            return False, f"site exclu : {s}"
    jours = valeurs(filtres, "periode_jours")
    if jours and item.get("publie") and maintenant:
        import datetime as dt
        try:
            d = dt.datetime.fromisoformat(item["publie"].replace("Z", "+00:00"))
            if d.tzinfo is None:
                d = d.replace(tzinfo=dt.timezone.utc)
            if (maintenant - d).days > min(jours):
                return False, "trop ancien"
        except ValueError:
            pass
    for r in valeurs(filtres, "regex"):
        if not re.search(r, tout, re.I):
            return False, "expression régulière non trouvée"
    for r in valeurs(filtres, "regex_exclure"):
        if re.search(r, tout, re.I):
            return False, "expression régulière exclue"
    if valeurs(filtres, "lieu_requis"):
        from . import lieux
        brut = (item.get("titre") or "") + " " + (item.get("resume") or "")
        if not (lieux.connus(brut) or lieux.objets(brut)):
            return False, "aucun lieu béninois reconnu"
    motifs = valeurs(filtres, "motif")
    if motifs:
        donnees = extraire((item.get("titre") or "") + " " + (item.get("resume") or ""))
        if not any(m in donnees for m in motifs):
            return False, "aucune des données demandées"
    return True, None
