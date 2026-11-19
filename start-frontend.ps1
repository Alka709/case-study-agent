# Start the Jaarvis Case Study Agent frontend
# Run from the project root: .\start-frontend.ps1

$FRONTEND = Join-Path $PSScriptRoot "frontend"
Set-Location $FRONTEND

Write-Host "Starting Jaarvis Case Study Agent frontend on http://localhost:5175" -ForegroundColor Cyan
Write-Host "Make sure the backend is running first on port 8001." -ForegroundColor Yellow
Write-Host ""

npm run dev
