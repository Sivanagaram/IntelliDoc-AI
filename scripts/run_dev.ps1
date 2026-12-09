# Start IntelliDoc AI for local development (Windows, PowerShell 7+).
# Opens two terminal windows:
#   1. backend  - embedded PostgreSQL + migrations + API on :8000 + pipeline worker (backend/scripts/dev.py)
#   2. frontend - Vite dev server on :5173 (proxies /api to :8000)
# Stop: press Ctrl+C in each window (the backend window shuts the worker and PostgreSQL down cleanly).
# Usage (from the repo root):  pwsh -File scripts/run_dev.ps1  [-NoBrowser]
param([switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot

if (-not (Test-Path "$root/backend/.venv/Scripts/python.exe")) { throw 'backend/.venv missing - run scripts/setup.ps1 first.' }
if (-not (Test-Path "$root/frontend/node_modules")) { throw 'frontend/node_modules missing - run scripts/setup.ps1 first.' }
foreach ($port in 8000, 5173) {
    if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) { throw "Port $port is already in use - stop the other process first." }
}

$shell = if (Get-Command pwsh -ErrorAction SilentlyContinue) { 'pwsh' } else { 'powershell' }
Start-Process $shell -WorkingDirectory "$root/backend" -ArgumentList '-NoExit', '-Command', '$host.UI.RawUI.WindowTitle = "IntelliDoc backend"; .\.venv\Scripts\python.exe scripts\dev.py'
Start-Process $shell -WorkingDirectory "$root/frontend" -ArgumentList '-NoExit', '-Command', '$host.UI.RawUI.WindowTitle = "IntelliDoc frontend"; npm run dev'

Write-Host 'Waiting for the API (http://127.0.0.1:8000/health) ...'
$deadline = (Get-Date).AddMinutes(4)
while ((Get-Date) -lt $deadline) {
    try { if ((Invoke-RestMethod http://127.0.0.1:8000/health -TimeoutSec 2).status -eq 'ok') { break } } catch { Start-Sleep 2 }
}
Write-Host ''
Write-Host 'IntelliDoc AI is starting:' -ForegroundColor Green
Write-Host '  App       http://localhost:5173   (register an organisation on first visit)'
Write-Host '  API docs  http://127.0.0.1:8000/docs'
Write-Host '  Health    http://127.0.0.1:8000/health/ready   (ml.warm becomes true after the embedding model loads)'
Write-Host '  Samples   ml/samples/  (upload these to try the pipeline)'
if (-not $NoBrowser) { Start-Process 'http://localhost:5173' }
