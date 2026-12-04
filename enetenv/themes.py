"""Classement d'un titre par thème (règles simples, sur texte sans accents)."""
import re

from .net import sans_accents

# Ordre = priorité : le premier thème reconnu l'emporte.
THEMES = [
    ("administratif", r"\bami\b|manifestation d.interet|appel d.offres|\bdao\b|recrutement|avis de vacance|"
                      r"attribution provisoire|resultats? de|liste restreinte|archives?\b"),
    ("peage", r"peage|pesage"),
    ("travaux_routiers", r"echangeur|\bpont\b|bitum|asphalt|pavage|pavee?s?\b|voirie|chaussee|\broute\b|routier|"
                         r"rehabilitation|refection|elargissement|dedoublement|carrefour|rond.point|giratoire|"
                         r"contre.allee|\bvoie\b|travaux"),
    ("assainissement", r"assainissement|caniveau|collecteur|drainage|dalot|eaux pluviales|bassin"),
    ("inondation", r"inond|crue|montee des eaux|sinistre"),
    ("dechets", r"dechet|ordure|insalubr|depotoir|decharge"),
    ("electricite", r"coupure|delestage|\bsbee\b|electricit"),
    ("eau", r"\bsoneb\b|eau potable|adduction d.eau|forage"),
]
_THEMES = [(t, re.compile(m)) for t, m in THEMES]
# Thèmes qui ne décrivent pas un fait localisable : gardés en base, jamais envoyés.
NON_ENVOYES = {"administratif"}


def theme(texte):
    n = sans_accents(texte or "")
    for t, m in _THEMES:
        if m.search(n):
            return t
    return None
