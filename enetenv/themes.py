"""Thèmes et état d'une mention (règles sur texte sans accents).

THÈMES — une mention peut en avoir plusieurs (le premier trouvé, dans l'ordre ci-dessous, est le thème
principal). Un thème « composé » exige à la fois un OBJET et un FAIT (ex. un pont + effondré).

ÉTAT — ce que la mention affirme :
  dementi   la source dit que c'est faux (« démenti », « infox », « rumeur »…)
  termine   achevé, inauguré, rétabli, rouvert, remis en service
  incident  un problème constaté : coupure, effondrement, inondation, incendie, accident…
  annonce   prévu, annoncé, lancement à venir
  en_cours  travaux ou situation en cours
L'état sert à confronter les sources entre elles (appuis et contradictions, voir pipeline.py).
"""
import re

from .net import sans_accents

# Hors périmètre de GIDAT : gardés en base, jamais envoyés.
ADMINISTRATIF = r"\bami\b|manifestation d.interet|appel d.offres|\bdao\b|recrutement|avis de vacance|" \
                r"attribution provisoire|liste restreinte|\barchives\b|concours direct|resultats? (?:de|du) concours"

OUVRAGES = r"pont|route|chaussee|voie|dalot|buse|ouvrage|passerelle|echangeur|digue|mur de soutenement|" \
           r"batiment|immeuble|maison|ecole|college|lycee|salle de classe|marche|toiture|clocher|eglise|mosquee"
DEGATS = r"effondr|ecroul|detruit|destruction|endommag|fissur|affaiss|\bcede\b|emport|arrache|decoiff|" \
         r"nids?.de.poule|crevasse|impraticable|coupee? en deux|sinistr"

# (code, libellé, motif « fait », motif « objet » facultatif)
THEMES = [
    ("degat_infrastructure", "Ouvrage endommagé", DEGATS, OUVRAGES),
    ("inondation", "Inondation", r"inond|\bcrues?\b|montee des eaux|submerg|sous les eaux|pieds dans l.eau|"
                                 r"eaux? stagnantes?|debordement", None),
    ("erosion", "Érosion, éboulement", r"erosion|avancee de la mer|ensablement|glissement de terrain|"
                                       r"eboulement|ravin", None),
    ("incendie", "Incendie", r"incendie|\bfeu\b|flammes|brule|calcine|sapeurs.pompiers|explosion", None),
    ("accident", "Accident de la route", r"accident|collision|carambolage|renverse|derapage|percute|"
                                         r"sortie de route|camion couche", None),
    ("electricite", "Électricité", r"electri|delestage|\bsbee\b|poteau|transformateur|haute tension|"
                                   r"panne de courant|courant coupe|obscurite|eclairage public|lampadaire", None),
    ("eau", "Eau potable", r"\bsoneb\b|eau potable|penurie d.eau|coupure d.eau|manque d.eau|forage|"
                           r"borne.fontaine|adduction d.eau|chateau d.eau", None),
    ("telecom", "Télécoms, internet", r"internet|reseau mobile|perturbation (?:du|des) reseaux?|fibre optique|"
                                      r"\bmtn\b|\bmoov\b|celtiis|antenne relais|connexion", None),
    ("meteo", "Pluie, orage, vent", r"\bpluies?\b|pluvieu|averse|orage|tornade|vent violent|tempete|grele|"
                                    r"foudre|precipitation|meteo", None),
    ("chaleur", "Chaleur, harmattan", r"canicule|chaleur|temperatures? (?:record|elevee)|harmattan|"
                                      r"brume seche|poussiere", None),
    ("peage", "Péage, pesage", r"peage|pesage", None),
    ("circulation", "Circulation", r"embouteillage|bouchon|circulation (?:perturbee|bloquee|difficile|interrompue|"
                                   r"alternee)|deviation|route barree|fermeture (?:de la|du|des) (?:route|voie|pont|axe)|"
                                   r"axe ferme|interdit aux", None),
    ("travaux_routiers", "Travaux routiers", r"echangeur|\bpont\b|bitum|asphalt|pavage|pavee?s?\b|voirie|chaussee|"
                                             r"\broutes?\b|routier|rehabilitation|refection|elargissement|"
                                             r"dedoublement|carrefour|rond.point|giratoire|contre.allee|\bvoie\b|"
                                             r"travaux", None),
    ("assainissement", "Assainissement", r"assainissement|caniveau|collecteur|drainage|dalot|eaux pluviales|"
                                         r"bassin de retention|curage|egout", None),
    ("dechets", "Déchets, salubrité", r"dechet|ordure|insalubr|depotoir|decharge|salubrite|plastique", None),
    ("environnement", "Environnement", r"pollution|abattage|deforestation|mangrove|reboisement|qualite de l.air|"
                                       r"biodiversite|aire protegee|foret classee|lagune polluee|hydrocarbure", None),
    ("sante_publique", "Santé publique", r"cholera|epidemie|\bdengue\b|paludisme|\bmpox\b|rougeole|vaccination|"
                                         r"centre de sante|hopital|\bchu\b|maternite", None),
    ("agriculture", "Agriculture, élevage", r"recolte|semis|culture|cultivateur|agricult|criquet|secheresse|"
                                            r"transhumance|betail|elevage|peche|pecheur", None),
    ("urbanisme", "Urbanisme, foncier", r"demolition|deguerpi|lotissement|titre foncier|foncier|permis de construire|"
                                        r"logements sociaux|cite |amenagement urbain|marche (?:moderne|central)", None),
    ("transport", "Transport", r"\bgare\b|\bbus\b|\bsotrab\b|zemidjan|\bzem\b|taxi.moto|transport en commun|"
                               r"aeroport|port autonome|\bport de cotonou\b|chemin de fer|ferroviaire", None),
]
BASE = {code: (lib, f, o) for code, lib, f, o in THEMES}
LIBELLES = {code: lib for code, lib, _f, _o in THEMES}
LIBELLES["administratif"] = "Administratif (non envoyé)"
_THEMES = [(c, re.compile(f), re.compile(o) if o else None) for c, _l, f, o in THEMES]
_ADMIN = re.compile(ADMINISTRATIF)
NON_ENVOYES = {"administratif"}

# ---------------------------------------------------------------------------- thèmes modifiables (v0.4)
# Table theme_perso : un thème de base peut être modifié ou désactivé ; de nouveaux thèmes peuvent être créés.
# Mots-clés : séparés par des virgules, sans accents ni majuscules à respecter ; « * » = n'importe quelle fin
# (« inond* » trouve inondation, inondé…). Mode « regex » pour une expression régulière complète.
SCHEMA = """
CREATE TABLE IF NOT EXISTS theme_perso (
  code TEXT PRIMARY KEY, libelle TEXT NOT NULL,
  mots TEXT, objets TEXT, mode TEXT NOT NULL DEFAULT 'mots',   -- mots | regex
  actif INTEGER NOT NULL DEFAULT 1, ordre INTEGER DEFAULT 100, modifie_le TEXT
);
"""
_version_chargee = [None]


def mots_vers_regex(mots):
    termes = [t.strip() for t in re.split(r"[,;\n]", sans_accents(mots or "")) if t.strip()]
    if not termes:
        return None
    alt = "|".join(re.escape(t).replace(r"\*", "[a-z0-9]*") for t in termes)
    return r"(?<![a-z0-9])(?:" + alt + r")(?![a-z0-9])"


def _motif(mode, texte):
    if not texte:
        return None
    return re.compile(texte if mode == "regex" else mots_vers_regex(texte))


def recharger(con, forcer=False):
    """Recompose la liste des thèmes : base du programme + modifications de l'utilisateur."""
    global _THEMES, LIBELLES
    con.executescript(SCHEMA)
    v = con.execute("SELECT max(modifie_le) || count(*) FROM theme_perso").fetchone()[0]
    if v == _version_chargee[0] and not forcer:
        return
    perso = {r["code"]: r for r in con.execute("SELECT * FROM theme_perso ORDER BY ordre, code")}
    liste, libs = [], {}
    for code, lib, f, o in THEMES:
        r = perso.pop(code, None)
        if r is None:
            liste.append((code, re.compile(f), re.compile(o) if o else None))
            libs[code] = lib
        elif r["actif"]:
            fait = _motif(r["mode"], r["mots"]) if r["mots"] else re.compile(f)
            obj = _motif(r["mode"], r["objets"]) if r["objets"] else None
            liste.append((code, fait, obj))
            libs[code] = r["libelle"]
    for code, r in perso.items():     # thèmes créés par l'utilisateur
        if r["actif"] and r["mots"]:
            liste.append((code, _motif(r["mode"], r["mots"]), _motif(r["mode"], r["objets"]) if r["objets"] else None))
            libs[code] = r["libelle"]
    libs["administratif"] = "Administratif (non envoyé)"
    _THEMES, LIBELLES = liste, libs
    _version_chargee[0] = v


def liste_complete(con):
    """Pour l'interface : chaque thème, sa définition de base et sa version personnalisée."""
    recharger(con)
    perso = {r["code"]: dict(r) for r in con.execute("SELECT * FROM theme_perso")}
    out = []
    for code, lib, f, o in THEMES:
        out.append({"code": code, "libelle": lib, "base": True, "motif_base": f, "objets_base": o,
                    "perso": perso.pop(code, None)})
    for code, r in perso.items():
        out.append({"code": code, "libelle": r["libelle"], "base": False, "perso": r})
    return out


def enregistrer(con, d):
    code = re.sub(r"[^a-z0-9_]+", "_", sans_accents(d.get("code") or d.get("libelle") or "")).strip("_")
    if not code or not (d.get("libelle") or "").strip():
        raise ValueError("code et libellé obligatoires")
    mode = "regex" if d.get("mode") == "regex" else "mots"
    for champ in ("mots", "objets"):
        if d.get(champ) and mode == "regex":
            try:
                re.compile(d[champ])
            except re.error as e:
                raise ValueError(f"expression régulière invalide ({champ}) : {e}") from None
    if code not in BASE and not (d.get("mots") or "").strip():
        raise ValueError("un nouveau thème a besoin d'au moins un mot-clé")
    from .db import maintenant
    con.execute("""INSERT INTO theme_perso (code, libelle, mots, objets, mode, actif, modifie_le)
                   VALUES (?,?,?,?,?,?,?) ON CONFLICT (code) DO UPDATE SET libelle = excluded.libelle,
                   mots = excluded.mots, objets = excluded.objets, mode = excluded.mode, actif = excluded.actif,
                   modifie_le = excluded.modifie_le""",
                (code, d["libelle"].strip(), (d.get("mots") or "").strip() or None,
                 (d.get("objets") or "").strip() or None, mode, 1 if d.get("actif", True) else 0, maintenant()))
    return code


def reinitialiser(con, code):
    """Revient à la définition de base (supprime la personnalisation d'un thème de base)."""
    con.execute("DELETE FROM theme_perso WHERE code = ?", (code,))

ETATS = [
    ("dementi", r"dement|\binfox\b|\bintox\b|fake news|fausse (?:information|alerte|nouvelle)|rumeur|"
                r"sans fondement|\bfaux\b|n.(?:a|est) (?:jamais|pas) (?:ete )?(?:effondre|coupe|ferme|inonde|detruit)"),
    ("termine", r"acheve|termine|inaugur|mis en service|mise en service|livre|reception (?:des|definitive)|rouvert|"
                r"reouverture|retabli|retour (?:du|de l.) (?:courant|eau)|reprise de (?:la fourniture|la circulation)|"
                r"de nouveau (?:praticable|ouvert)|remis en"),
    ("incident", r"effondr|ecroul|coupure|delestage|panne|inond|incendie|accident|ferme|fermeture|bloque|degat|"
                 r"sinistr|detruit|endommag|emport|impraticable|penurie|perturb|interrompu|alerte"),
    ("annonce", r"prevu|annonce|lancement|debutera|demarrera|sera (?:construit|rehabilite|lance|ferme)|"
                r"va (?:etre|demarrer|commencer)|projet de|bientot|prochainement|a partir du"),
    ("en_cours", r"en cours|se poursuiv|avancent|avancement|chantier|demarre|ont debute|travaux de|"
                 r"est en construction|sont en construction"),
]
_ETATS = [(e, re.compile(m)) for e, m in ETATS]


def themes(texte):
    """Liste des thèmes reconnus (thème principal en premier). ['administratif'] pour un avis administratif."""
    n = sans_accents(texte or "")
    if _ADMIN.search(n):
        return ["administratif"]
    out = []
    for code, fait, objet in _THEMES:
        if fait.search(n) and (objet is None or objet.search(n)):
            out.append(code)
    return out


def theme(texte):
    """Thème principal (compatibilité)."""
    t = themes(texte)
    return t[0] if t else None


def etat(texte):
    n = sans_accents(texte or "")
    for e, m in _ETATS:
        if m.search(n):
            return e
    return None
