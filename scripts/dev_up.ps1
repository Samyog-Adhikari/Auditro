# Start Quality Review Gate services natively on Windows (No Docker)
param(
    [switch]$WithWorker
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

if (-not (Test-Path ".env")) {
    Write-Host "No .env found; copy .env.example to .env and configure PostgreSQL/Redis first." -ForegroundColor Yellow
}

$VenvPython = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
    Write-Host "Syncing Python 3.12 virtual environment with uv..."
    python -m uv sync --python 3.12
}

if ($WithWorker) {
    Write-Host "Starting Celery worker in background job..."
    Start-Job -Name "gate-worker" -ScriptBlock {
        param($Dir)
        Set-Location $Dir
        & "$Dir\.venv\Scripts\celery.exe" -A gate.celery_app:celery_app worker -Q default,mail,drive,rules,notify --pool=solo --loglevel=INFO
    } -ArgumentList $Root | Out-Null
}

Write-Host "Starting Flask web server at http://127.0.0.1:8000 ..."
& "$Root\.venv\Scripts\flask.exe" --app gate.wsgi:app run --host 127.0.0.1 --port 8000
