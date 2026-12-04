"""Mise à jour depuis GitHub (Releases) : `enetenv update`.

1. demande à GitHub la dernière version publiée ;
2. si elle est plus récente, télécharge le zip et vérifie son empreinte SHA-256 (fournie par GitHub) ;
3. le décompresse dans un dossier temporaire et lance installer.ps1 dans un PowerShell administrateur :
   Windows affiche la demande d'autorisation (UAC), l'utilisateur approuve.
L'installateur arrête le service, remplace les programmes, relance le service et l'icône ; données et
réglages sont gardés.
"""
import hashlib
import json
import os
import re
import tempfile
import zipfile

from . import VERSION, net

DEPOT = "gidat-bj/enetenv"


def _tuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", v or "")[:3])


def derniere():
    """(version 'vX.Y.Z', url du zip, sha256 attendu ou None, url de la page)."""
    r = json.loads(net.get(f"https://api.github.com/repos/{DEPOT}/releases/latest",
                           entetes={"Accept": "application/vnd.github+json"}))
    for a in r.get("assets", []):
        if a["name"].endswith("-windows.zip"):
            dig = a.get("digest") or ""
            return (r["tag_name"], a["browser_download_url"],
                    dig.split(":", 1)[1] if dig.startswith("sha256:") else None, r.get("html_url"))
    raise RuntimeError("aucun paquet Windows dans la dernière version")


def disponible():
    """Version plus récente disponible, ou None."""
    v, *_ = derniere()
    return v if _tuple(v) > _tuple(VERSION) else None


def lancer(forcer=False, echo=print):
    v, url, sha_attendu, page = derniere()
    if _tuple(v) <= _tuple(VERSION) and not forcer:
        echo(f"Déjà à jour (v{VERSION}).")
        return False
    echo(f"Nouvelle version : {v} (installée : v{VERSION})")
    if page:
        echo(f"  notes : {page}")
    echo("Téléchargement…")
    donnees = net.get(url, timeout=300)
    sha = hashlib.sha256(donnees).hexdigest()
    if sha_attendu and sha != sha_attendu:
        raise RuntimeError("empreinte SHA-256 différente de celle publiée par GitHub : téléchargement refusé")
    echo(f"  {len(donnees) // 1024 // 1024} Mo · SHA-256 {'vérifiée' if sha_attendu else 'non publiée'} : {sha[:16]}…")
    dossier = tempfile.mkdtemp(prefix=f"enetenv-{v}-")
    chemin_zip = os.path.join(dossier, "paquet.zip")
    with open(chemin_zip, "wb") as f:
        f.write(donnees)
    with zipfile.ZipFile(chemin_zip) as z:
        for n in z.namelist():   # refuse tout chemin qui sortirait du dossier
            if n.startswith(("/", "\\")) or ".." in n.replace("\\", "/").split("/"):
                raise RuntimeError(f"chemin suspect dans le paquet : {n}")
        z.extractall(dossier)
    installateur = os.path.join(dossier, "installer.ps1")
    if not os.path.exists(installateur):
        raise RuntimeError("installer.ps1 absent du paquet")
    if os.name != "nt":
        echo(f"(hors Windows) paquet prêt dans {dossier}")
        return True
    # Petit script lanceur à côté de l'installateur : la fenêtre reste ouverte à la fin pour lire le résultat
    lanceur = os.path.join(dossier, "lancer-maj.ps1")
    with open(lanceur, "w", encoding="utf-8-sig") as f:
        f.write('& "$PSScriptRoot\\installer.ps1" -MiseAJour\r\n'
                'Write-Host ""\r\n'
                'Read-Host "Entrée pour fermer cette fenêtre"\r\n')
    echo("Windows va demander l'autorisation d'installer (administrateur) : approuve pour continuer.")
    import ctypes
    code = ctypes.windll.shell32.ShellExecuteW(
        None, "runas", "powershell.exe", f'-NoProfile -ExecutionPolicy Bypass -File "{lanceur}"', dossier, 1)
    if code <= 32:
        raise RuntimeError("installation annulée (autorisation refusée) ou PowerShell introuvable")
    echo("✔ installation lancée dans la fenêtre administrateur.")
    return True
