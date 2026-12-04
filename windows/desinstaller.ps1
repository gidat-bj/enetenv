#Requires -RunAsAdministrator
<#
  Désinstalle eNetenv. Les données (C:\ProgramData\eNetenv) sont GARDÉES,
  sauf avec -SupprimerDonnees.

      powershell -ExecutionPolicy Bypass -File "C:\Program Files\eNetenv\desinstaller.ps1"
#>
param([switch]$SupprimerDonnees)

$ErrorActionPreference = "Continue"
$dest = Join-Path $env:ProgramFiles "eNetenv"
$data = Join-Path $env:ProgramData "eNetenv"
$svc  = Join-Path $dest "enetenv-service.exe"

if (Get-Service -Name eNetenv -ErrorAction SilentlyContinue) {
    & $svc stop 2>$null | Out-Null
    Start-Sleep -Seconds 3
    & $svc uninstall 2>$null | Out-Null
}
Get-Process -Name "enetenv-tray", "enetenv" -ErrorAction SilentlyContinue | Stop-Process -Force
Remove-ItemProperty -Path "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run" -Name "eNetenv" -ErrorAction SilentlyContinue

$path = [Environment]::GetEnvironmentVariable("Path", "Machine")
[Environment]::SetEnvironmentVariable("Path", (($path -split ";") | Where-Object { $_ -and $_ -ne $dest }) -join ";", "Machine")

Set-Location $env:TEMP
Remove-Item -Recurse -Force $dest -ErrorAction SilentlyContinue
if ($SupprimerDonnees) {
    Remove-Item -Recurse -Force $data -ErrorAction SilentlyContinue
    Write-Host "✔ eNetenv désinstallé, données supprimées." -ForegroundColor Green
} else {
    Write-Host "✔ eNetenv désinstallé. Données gardées dans $data (-SupprimerDonnees pour les effacer)." -ForegroundColor Green
}
