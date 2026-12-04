"""Export JSONL (même principe que wood) et envoi à GIDAT par SSH : `ssh <hôte> ingest-enetenv < export`.

Seules les mentions VALIDÉES et pas encore envoyées partent. Un envoi raté laisse l'export en
attente dans exports/ ; il repartira au prochain envoi. Côté serveur, une mention renvoyée deux
fois ne crée pas de doublon (UUID unique).
"""
import hashlib
import json
import os
import platform
import shutil
import subprocess

from . import VERSION, config
from .db import maintenant


def _appareil():
    """Identifiant stable du PC, sans révéler son nom."""
    return "pc-" + hashlib.sha256(platform.node().encode()).hexdigest()[:10]


def exporter(con):
    """Écrit un export : les mentions validées pas encore envoyées, et les mises à jour / RETRAITS des mentions
    que GIDAT a déjà reçues (contestées, rejetées à la main…). Renvoie (chemin, nombre) ou (None, 0)."""
    from .pipeline import relations
    lignes = con.execute("""SELECT * FROM mention WHERE envoye_le IS NULL AND lat IS NOT NULL
                            AND (statut = 'valide' OR deja_envoye = 1) ORDER BY id""").fetchall()
    if not lignes:
        return None, 0
    config.EXPORTS.mkdir(parents=True, exist_ok=True)
    horo = maintenant().replace(":", "").replace("-", "").replace("+0000", "Z")[:15] + "Z"
    chemin = config.EXPORTS / f"enetenv_{horo}_{len(lignes)}.jsonl"
    tmp = chemin.with_suffix(".part")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(json.dumps({"t": "meta", "producteur": "enetenv", "version": VERSION,
                            "appareil": _appareil(), "genere": maintenant()}) + "\n")
        for m in lignes:
            rel = relations(con, m["id"])
            f.write(json.dumps({
                "t": "mention", "id": m["uuid"], "url": m["url"], "collecteur": m["collecteur"],
                "domaine": m["domaine"], "source": m["source_nom"], "titre": m["titre"],
                "publie": m["publie_le"], "collecte": m["collecte_le"], "media": m["media_url"],
                "note": m["note"], "theme": m["theme"], "themes": (m["themes"] or "").split(",") if m["themes"] else [],
                "etat": m["etat"], "lieu": m["lieu"], "prec": m["geo_prec"],
                "lat": m["lat"], "lon": m["lon"], "score": m["score"], "raison": m["raison"],
                "appuis": [r["uuid"] for t, r in rel if t == "appuie"],
                "contredit": [r["uuid"] for t, r in rel if t == "contredit"],
                "suit": [r["uuid"] for t, r in rel if t == "suit"],
                "retire": m["statut"] != "valide",
            }, ensure_ascii=False) + "\n")
    os.replace(tmp, chemin)
    con.executemany("UPDATE mention SET envoye_le = ? WHERE id = ?",
                    [(f"export:{chemin.name}", m["id"]) for m in lignes])
    con.commit()
    return chemin, len(lignes)


def securiser_cle(log=None):
    """Windows : OpenSSH refuse une clé privée qu'un autre compte que SYSTEM / Administrateurs peut lire.
    /reset remplace TOUTES les autorisations de la clé par celles du dossier « ssh » (SYSTEM + Administrateurs
    seulement) — y compris l'autorisation au nom de l'utilisateur que ssh-keygen ajoute —, puis le
    propriétaire devient SYSTEM. Le service tournant en SYSTEM, il peut toujours le faire lui-même."""
    if os.name != "nt" or not config.CLE_PUSH.exists():
        return
    for args in (["/reset"], ["/setowner", "*S-1-5-18"]):
        r = subprocess.run(["icacls", str(config.CLE_PUSH), *args], capture_output=True)
        if r.returncode != 0 and log:
            log("avert", f"icacls {' '.join(args)} : {(r.stdout + r.stderr).decode('utf-8', 'replace').strip()[:200]}")


def _ssh(cfg):
    g = cfg.get("gidat") or {}
    if not g.get("hote"):
        raise RuntimeError("hôte GIDAT non configuré (enetenv config gidat.hote <adresse>)")
    exe = shutil.which("ssh") or r"C:\Windows\System32\OpenSSH\ssh.exe"
    cmd = [exe, "-o", "BatchMode=yes", "-o", "ConnectTimeout=30",
           "-o", "StrictHostKeyChecking=accept-new",
           "-o", f"UserKnownHostsFile={config.SSH / 'known_hosts'}",
           "-p", str(g.get("port") or 22)]
    if config.CLE_PUSH.exists():
        cmd += ["-i", str(config.CLE_PUSH), "-o", "IdentitiesOnly=yes"]
    return cmd + [f"{g.get('utilisateur') or 'root'}@{g['hote']}", "ingest-enetenv"]


def envoyer(con, cfg, log):
    """Exporte les nouveautés puis envoie tous les exports en attente. Renvoie le nombre d'exports envoyés."""
    exporter(con)
    attente = sorted(config.EXPORTS.glob("*.jsonl"))
    if not attente:
        log("info", "rien à envoyer")
        return 0
    securiser_cle(log)
    cmd = _ssh(cfg)
    envoyes = 0
    for f in attente:
        with open(f, "rb") as fh:
            r = subprocess.run(cmd, stdin=fh, capture_output=True, timeout=600)
        sortie = (r.stdout + r.stderr).decode("utf-8", "replace").strip()
        if r.returncode != 0:
            raise RuntimeError(f"échec de l'envoi de {f.name} (code {r.returncode}) : {sortie[-400:]}")
        (config.EXPORTS / "envoyes").mkdir(exist_ok=True)
        shutil.move(str(f), config.EXPORTS / "envoyes" / f.name)
        con.execute("UPDATE mention SET envoye_le = ?, deja_envoye = 1 WHERE envoye_le = ?",
                    (maintenant(), f"export:{f.name}"))
        con.commit()
        envoyes += 1
        log("info", f"export {f.name} envoyé à GIDAT")
    return envoyes
