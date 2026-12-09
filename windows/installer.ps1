#Requires -RunAsAdministrator
<#
  Installe (ou met à jour) eNetenv sur Windows.
  À lancer depuis le dossier décompressé de la version téléchargée sur GitHub (Releases),
  dans un PowerShell ouvert en administrateur :

      powershell -ExecutionPolicy Bypass -File .\installer.ps1

  Ce que fait le script :
    1. arrête l'ancienne version (service et icône) si elle existe ;
    2. copie les programmes dans C:\Program Files\eNetenv et l'ajoute au PATH ;
    3. prépare C:\ProgramData\eNetenv (données ; lisible par les utilisateurs, clé SSH réservée au système) ;
    4. demande l'adresse du serveur GIDAT (la première fois) et crée la clé d'envoi dédiée ;
    5. installe et démarre le service « eNetenv » (démarrage automatique, relance en cas d'arrêt) ;
    6. lance l'icône de la zone de notification et la lance à chaque ouverture de session.
  Les données ne sont jamais effacées par une mise à jour.
#>
param([string]$HoteGidat = "", [switch]$MiseAJour)

$ErrorActionPreference = "Stop"
$src  = $PSScriptRoot
$dest = Join-Path $env:ProgramFiles "eNetenv"
$data = Join-Path $env:ProgramData "eNetenv"
$svc  = Join-Path $dest "enetenv-service.exe"
$exe  = Join-Path $dest "enetenv.exe"

foreach ($f in "enetenv.exe", "enetenv-tray.exe", "enetenv-service.exe", "enetenv-service.xml") {
    if (-not (Test-Path (Join-Path $src $f))) { throw "Fichier manquant dans le dossier : $f" }
}

Write-Host "eNetenv : installation dans $dest" -ForegroundColor Cyan

# 1. arrêt de l'existant
if (Get-Service -Name eNetenv -ErrorAction SilentlyContinue) {
    Write-Host " - arrêt et retrait de l'ancien service"
    & $svc stop 2>$null | Out-Null
    Start-Sleep -Seconds 3
    & $svc uninstall 2>$null | Out-Null
    Start-Sleep -Seconds 2
}
Get-Process -Name "enetenv-tray", "enetenv" -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue

# 2. programmes
New-Item -ItemType Directory -Force -Path $dest | Out-Null
# Un programme peut rester verrouillé quelques secondes après son arrêt (ex. « enetenv update ») : on réessaie.
foreach ($f in "enetenv.exe", "enetenv-tray.exe", "enetenv-service.exe", "enetenv-service.xml") {
    for ($i = 1; $i -le 10; $i++) {
        try { Copy-Item -Force -Path (Join-Path $src $f) -Destination $dest -ErrorAction Stop; break }
        catch { if ($i -eq 10) { throw }; Start-Sleep -Seconds 2 }
    }
}
foreach ($f in "LISEZMOI.txt", "desinstaller.ps1") {
    if (Test-Path (Join-Path $src $f)) { Copy-Item -Force (Join-Path $src $f) $dest }
}
$path = [Environment]::GetEnvironmentVariable("Path", "Machine")
if (($path -split ";") -notcontains $dest) {
    [Environment]::SetEnvironmentVariable("Path", ($path.TrimEnd(";") + ";" + $dest), "Machine")
    Write-Host " - $dest ajouté au PATH (nouveaux terminaux)"
}

# 3. dossier de données et droits
#    SYSTEM (S-1-5-18) et Administrateurs (S-1-5-32-544) : contrôle total ; Utilisateurs (S-1-5-32-545) : lecture.
#    ssh\ : SYSTEM et Administrateurs uniquement (OpenSSH refuse une clé lisible par d'autres).
New-Item -ItemType Directory -Force -Path $data, (Join-Path $data "ssh"), (Join-Path $data "logs") | Out-Null
icacls $data /inheritance:r /grant:r "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-544:(OI)(CI)F" "*S-1-5-32-545:(OI)(CI)RX" | Out-Null
icacls (Join-Path $data "ssh") /inheritance:r /grant:r "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-544:(OI)(CI)F" | Out-Null
# prive\ : secrets (clé YouTube, clés R2…), même protection que la clé SSH
New-Item -ItemType Directory -Force -Path (Join-Path $data "prive") | Out-Null
icacls (Join-Path $data "prive") /inheritance:r /grant:r "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-544:(OI)(CI)F" | Out-Null

& $exe etat *> $null   # crée config.json, la base et le jeton de l'API locale s'ils manquent

# 4. serveur GIDAT et clé d'envoi
$hoteActuel = (& $exe config gidat.hote) -replace '"', ''
if ($HoteGidat) {
    & $exe config gidat.hote $HoteGidat | Out-Null
} elseif (-not $MiseAJour -and (-not $hoteActuel -or $hoteActuel -eq "null")) {
    $HoteGidat = Read-Host "Adresse du serveur GIDAT (IP ou nom ; Entrée pour plus tard)"
    if ($HoteGidat) { & $exe config gidat.hote $HoteGidat | Out-Null }
}
if ($MiseAJour -and (Test-Path (Join-Path $data "ssh\enetenv_push"))) {
    Write-Host " - clé d'envoi existante gardée"
} else {
    & $exe cle
}
# OpenSSH (lancé par le service, donc en SYSTEM) refuse une clé privée dont le propriétaire n'est pas
# SYSTEM ou Administrateurs, ou qu'un autre compte peut lire : propriétaire SYSTEM, accès SYSTEM + Administrateurs.
$cle = Join-Path $data "ssh\enetenv_push"
if (Test-Path $cle) {
    icacls $cle /reset | Out-Null                      # retire aussi l'autorisation à ton nom mise par ssh-keygen
    icacls $cle /setowner "*S-1-5-18" | Out-Null
    Write-Host " - droits de la clé d'envoi : SYSTEM et Administrateurs uniquement"
}

# 5. service
Write-Host " - installation du service"
& $svc install | Out-Null
& $svc start | Out-Null
Start-Sleep -Seconds 3
$s = Get-Service -Name eNetenv
Write-Host " - service eNetenv : $($s.Status), démarrage $($s.StartType)"

# 6. icône : à chaque ouverture de session, et tout de suite (sans les droits administrateur, via l'Explorateur)
$tray = Join-Path $dest "enetenv-tray.exe"
Set-ItemProperty -Path "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run" -Name "eNetenv" -Value "`"$tray`""
Start-Process -FilePath "explorer.exe" -ArgumentList "`"$tray`""

Write-Host ""
Write-Host "✔ eNetenv est installé." -ForegroundColor Green
Write-Host "  Tableau de bord : http://127.0.0.1:8766   ·   icône « e » en bas à droite"
Write-Host "  Dans un NOUVEAU terminal : enetenv etat · enetenv liste · enetenv ajouter <lien> --lieu ""carrefour Vèdoko"""
if (-not $MiseAJour) { Write-Host "  N'oublie pas d'ajouter la ligne « command=... » ci-dessus sur le serveur GIDAT." }
Write-Host "  Version installée : $(& $exe --version)"
