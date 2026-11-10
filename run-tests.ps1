# Run all backend tests
# Run from the project root: .\run-tests.ps1

$PY = "C:\Users\alka2\AppData\Local\Programs\Python\Python312\python.exe"
$BACKEND = Join-Path $PSScriptRoot "backend"

Set-Location $BACKEND
Write-Host "Running Jaarvis Case Study Agent backend tests..." -ForegroundColor Cyan
Write-Host ""

& $PY -m pytest tests -v
