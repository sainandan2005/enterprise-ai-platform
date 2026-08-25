# Starts infrastructure (postgres, qdrant, neo4j, embedding & reranker services) in Docker,
# then runs the backend and frontend locally for development.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot

Write-Host "==> Starting infrastructure containers..." -ForegroundColor Cyan
docker compose -f "$root\docker-compose.yml" up -d postgres qdrant neo4j embedding-service reranker-service

Write-Host "==> Waiting for services to become healthy..." -ForegroundColor Cyan
$deadline = (Get-Date).AddMinutes(5)
do {
    Start-Sleep -Seconds 3
    $pg = docker inspect --format "{{.State.Health.Status}}" eap-postgres 2>$null
    $qd = docker inspect --format "{{.State.Health.Status}}" eap-qdrant 2>$null
    $nj = docker inspect --format "{{.State.Health.Status}}" eap-neo4j 2>$null
    Write-Host "    postgres=$pg qdrant=$qd neo4j=$nj"
} while (($pg -ne "healthy" -or $qd -ne "healthy" -or $nj -ne "healthy") -and (Get-Date) -lt $deadline)

Write-Host "==> Installing backend dependencies..." -ForegroundColor Cyan
Push-Location "$root\backend"
python -m pip install -r requirements.txt
python -m app.seed
Start-Process -FilePath "python" -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload" -WorkingDirectory "$root\backend"
Pop-Location

Write-Host "==> Installing frontend dependencies..." -ForegroundColor Cyan
Push-Location "$root\frontend"
npm install
Start-Process -FilePath "npm" -ArgumentList "run", "dev" -WorkingDirectory "$root\frontend"
Pop-Location

Write-Host ""
Write-Host "Platform starting:" -ForegroundColor Green
Write-Host "  Frontend:  http://localhost:3000"
Write-Host "  Backend:   http://localhost:8000  (docs: http://localhost:8000/docs)"
Write-Host "  Qdrant:    http://localhost:6333/dashboard"
Write-Host "  Neo4j:     http://localhost:7474"
Write-Host ""
Write-Host "Demo users (password 'password123'):" -ForegroundColor Yellow
Write-Host "  admin@corp.local (Administrator)  hr@corp.local (HR)"
Write-Host "  finance@corp.local (Finance)      eng@corp.local (Engineering)"
Write-Host "  employee@corp.local (Employee)"
