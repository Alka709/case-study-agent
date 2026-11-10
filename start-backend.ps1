# Start the Jaarvis Case Study Agent backend
# Run from the project root: .\start-backend.ps1

$PY = "C:\Users\alka2\AppData\Local\Programs\Python\Python312\python.exe"
$BACKEND = Join-Path $PSScriptRoot "backend"

Set-Location $BACKEND

Write-Host "Starting Jaarvis Case Study Agent backend on http://localhost:8000" -ForegroundColor Cyan
Write-Host "API documentation: http://localhost:8000/docs" -ForegroundColor Cyan
Write-Host ""
Write-Host "Press Ctrl+C to stop." -ForegroundColor Yellow
Write-Host ""

& $PY -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
