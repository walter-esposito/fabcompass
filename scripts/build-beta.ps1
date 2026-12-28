# Installatore beta di FabCompass sul PC (stessi passi di .github/workflows/beta.yml).
#   powershell -ExecutionPolicy Bypass -File scripts\build-beta.ps1 [-SkipEngine] [-SkipInstaller] [-Clean]
# Servono: engine\.venv con requirements.txt, Node 20, Rust (MSVC).
# Spazio: ~2 GB per il motore (engine\build + engine\dist) e ~3 GB per Tauri
# (frontend\src-tauri\target). -Clean li cancella alla fine, tenendo solo l'installatore.
param([switch]$SkipEngine, [switch]$SkipInstaller, [switch]$Clean)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot

Write-Host "== 1/3 Pagina (frontend/dist)"
Push-Location "$root\frontend"
npm run build
if ($LASTEXITCODE) { throw "build della pagina fallita" }
Pop-Location

if (-not $SkipEngine) {
  Write-Host "== 2/3 Motore (PyInstaller)"
  Push-Location "$root\engine"
  if (-not (Test-Path orca_profiles\VERSIONE)) { & .\.venv\Scripts\python.exe scripts\orca_profiles_bundle.py }
  & .\.venv\Scripts\python.exe -m PyInstaller orcaforge-engine.spec --noconfirm
  if ($LASTEXITCODE) { throw "PyInstaller fallito" }
  Pop-Location
}

if (-not $SkipInstaller) {
  Write-Host "== 3/3 Installatore (Tauri, NSIS)"
  Push-Location "$root\frontend"
  npx tauri build
  if ($LASTEXITCODE) { throw "tauri build fallito" }
  Pop-Location
  $out = Get-ChildItem "$root\frontend\src-tauri\target\release\bundle\nsis\*.exe" | Select-Object -First 1
  New-Item -ItemType Directory -Force "$root\release" | Out-Null
  Copy-Item $out.FullName "$root\release\" -Force
  Write-Host "Installatore: $root\release\$($out.Name) ($([math]::Round($out.Length/1MB)) MB)"
}

if ($Clean) {
  Remove-Item -Recurse -Force "$root\engine\build", "$root\frontend\src-tauri\target" -ErrorAction SilentlyContinue
  Write-Host "Cartelle temporanee della build cancellate."
}
