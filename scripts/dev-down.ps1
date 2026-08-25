# Stops all platform services.
$root = Split-Path -Parent $PSScriptRoot
docker compose -f "$root\docker-compose.yml" down
Get-Process -Name "uvicorn" -ErrorAction SilentlyContinue | Stop-Process -Force
Write-Host "All services stopped." -ForegroundColor Green
