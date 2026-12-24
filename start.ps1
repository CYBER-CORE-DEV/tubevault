$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "Creating Python virtual environment..."
    python -m venv .venv
    & ".\.venv\Scripts\pip.exe" install -r backend\requirements.txt
}

if (-not (Test-Path "frontend\dist\index.html")) {
    Write-Host "Building frontend..."
    Push-Location frontend
    if (-not (Test-Path "node_modules")) {
        npm install
    }
    npm run build
    Pop-Location
}

Write-Host "Starting TubeVault on http://127.0.0.1:8000 ..."
Start-Process "http://127.0.0.1:8000"
& ".\.venv\Scripts\uvicorn.exe" backend.main:app --host 127.0.0.1 --port 8000
