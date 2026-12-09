# One-time setup for IntelliDoc AI on Windows (PowerShell 7+).
# Creates the Python 3.12 environments with uv, installs ML + backend dependencies, and installs the frontend packages.
# Usage (from the repo root):  pwsh -File scripts/setup.ps1
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

function Require($cmd, $hint) {
    if (-not (Get-Command $cmd -ErrorAction SilentlyContinue)) { throw "$cmd not found. $hint" }
}
Require uv   'Install uv: https://docs.astral.sh/uv/getting-started/installation/'
Require node 'Install Node.js 20+ (node 24 tested).'
Require npm  'Install Node.js 20+ (includes npm).'

Write-Host '==> Python 3.12 (PaddleOCR has no wheels for 3.13+/3.14)' -ForegroundColor Cyan
uv python install 3.12

$torchIndex = 'https://download.pytorch.org/whl/cpu'   # CPU build; much smaller than the default CUDA build

Write-Host '==> ML environment (ml/.venv)' -ForegroundColor Cyan
Push-Location ml
if (-not (Test-Path .venv)) { uv venv -p 3.12 .venv }
uv pip install --python .venv torch --index-url $torchIndex
uv pip install --python .venv -e '.[all,dev]'
Pop-Location

Write-Host '==> Backend environment (backend/.venv, includes the ML package)' -ForegroundColor Cyan
Push-Location backend
if (-not (Test-Path .venv)) { uv venv -p 3.12 .venv }
uv pip install --python .venv torch --index-url $torchIndex
uv pip install --python .venv -e '.[dev]'
uv pip install --python .venv -e '../ml[all]'
if (-not (Test-Path .env) -and (Test-Path .env.example)) { Copy-Item .env.example .env; Write-Host '    created backend/.env from .env.example (edit it to add LLM keys)' }
Pop-Location

Write-Host '==> Frontend packages' -ForegroundColor Cyan
Push-Location frontend
npm install
Pop-Location

Write-Host ''
Write-Host 'Setup complete. Start the app with:  pwsh -File scripts/run_dev.ps1' -ForegroundColor Green
Write-Host 'First run downloads the embedding model (~90 MB) and PaddleOCR models (~20 MB) if they are not cached yet.'
