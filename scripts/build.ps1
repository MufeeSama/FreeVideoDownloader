$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    throw "uv is required: https://docs.astral.sh/uv/"
}
if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
    throw "Node.js and npm are required."
}

if (-not (Test-Path "node_modules")) {
    npm ci
}
npm run build

uv sync --group dev

$distPath = (Resolve-Path "dist").Path
$assetsPath = (Resolve-Path "app/assets").Path
$iconPath = (Resolve-Path "app/assets/icon.ico").Path

uv run pyinstaller `
    --noconfirm `
    --clean `
    --onefile `
    --windowed `
    --name FreeVideoDownloader `
    --icon $iconPath `
    --distpath "build/pyinstaller" `
    --workpath "build/pyinstaller-work" `
    --specpath "build" `
    --add-data "$distPath;dist" `
    --add-data "$assetsPath;assets" `
    --collect-all webview `
    --collect-all pystray `
    --hidden-import clr `
    launcher.py

New-Item -ItemType Directory -Force -Path "release" | Out-Null
Copy-Item "build/pyinstaller/FreeVideoDownloader.exe" "release/FreeVideoDownloader.exe" -Force
Write-Host "Built release/FreeVideoDownloader.exe"
