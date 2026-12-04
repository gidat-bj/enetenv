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
import urllib.error
import urllib.request
import zipfile

from . import VERSION, net

DEPOT = "gidat-bj/enetenv"


def _tuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", v or "")[:3])


def _entetes(cfg_jeton):
    h = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if cfg_jeton:
        h["Authorization"] = f"Bearer {cfg_jeton}"
    return h


def _jeton():
    from . import config
    return (config.charger().get("github_token") or "").strip()


def derniere():
    """(version 'vX.Y.Z', url API du zip, sha256 attendu ou None, url de la page)."""
    jeton = _jeton()
    try:
        r = json.loads(net.get(f"https://api.github.com/repos/{DEPOT}/releases/latest", entetes=_entetes(jeton)))
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 404):
            raise RuntimeError(
                "GitHub refuse l'accès aux versions (dépôt privé ?). Soit rendre le dépôt public, soit donner un "
                "jeton en lecture seule : enetenv config github_token <jeton> (terminal administrateur)") from e
        raise
    for a in r.get("assets", []):
        if a["name"].endswith("-windows.zip"):
            dig = a.get("digest") or ""
            return (r["tag_name"], a["url"] if jeton else a["browser_download_url"],
                    dig.split(":", 1)[1] if dig.startswith("sha256:") else None, r.get("html_url"))
    raise RuntimeError("aucun paquet Windows dans la dernière version")


class _SansRedirection(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def _telecharger(url):
    """Avec jeton : l'API répond par une redirection vers un lien signé, qu'il faut suivre SANS le jeton."""
    jeton = _jeton()
    if not jeton:
        return net.get(url, timeout=300)
    h = _entetes(jeton)
    h.update({"Accept": "application/octet-stream", "User-Agent": net.UA})
    ouvreur = urllib.request.build_opener(_SansRedirection)
    try:
        with ouvreur.open(urllib.request.Request(url, headers=h), timeout=60) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        if e.code in (301, 302, 303, 307, 308) and e.headers.get("Location"):
            return net.get(e.headers["Location"], timeout=300)
        raise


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
    donnees = _telecharger(url)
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
