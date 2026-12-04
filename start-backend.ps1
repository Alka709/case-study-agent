# Start the Jaarvis Case Study Agent backend
# Dev mode (auto-reload):  .\start-backend.ps1
# Prod mode (multi-user):  .\start-backend.ps1 -Prod
param(
    [switch]$Prod
)

$PY = "C:\Users\alka2\AppData\Local\Programs\Python\Python312\python.exe"
$BACKEND = Join-Path $PSScriptRoot "backend"

Set-Location $BACKEND

Write-Host "Starting Jaarvis Case Study Agent backend on http://localhost:8001" -ForegroundColor Cyan
Write-Host "API documentation: http://localhost:8001/docs" -ForegroundColor Cyan
Write-Host ""
Write-Host "Press Ctrl+C to stop." -ForegroundColor Yellow
Write-Host ""

if ($Prod) {
    & $PY -m uvicorn app.main:app --host 0.0.0.0 --port 8001
} else {
    & $PY -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8001
}
