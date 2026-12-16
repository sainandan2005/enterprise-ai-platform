# Starts infrastructure (postgres, qdrant, neo4j, embedding & reranker services) in Docker,
# then seeds the database/graph/demo documents and runs the backend and frontend locally.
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

if ($pg -ne "healthy" -or $qd -ne "healthy" -or $nj -ne "healthy") {
    throw "Infrastructure did not become healthy within 5 minutes (postgres=$pg qdrant=$qd neo4j=$nj)."
}

Write-Host "==> Waiting for embedding/reranker models to load..." -ForegroundColor Cyan
# The seed step indexes sample documents, which needs a live embedding service.
# Model loading can take a while on first run (weights download); warn but do
# not block backend startup if the AI services are still warming up.
$modelDeadline = (Get-Date).AddMinutes(10)
do {
    Start-Sleep -Seconds 3
    $emb = docker inspect --format "{{.State.Health.Status}}" eap-embedding-service 2>$null
    $rr = docker inspect --format "{{.State.Health.Status}}" eap-reranker-service 2>$null
    Write-Host "    embedding=$emb reranker=$rr"
} while (($emb -ne "healthy" -or $rr -ne "healthy") -and (Get-Date) -lt $modelDeadline)

if ($emb -ne "healthy" -or $rr -ne "healthy") {
    Write-Host "WARNING: embedding/reranker not healthy yet (embedding=$emb reranker=$rr)." -ForegroundColor Yellow
    Write-Host "         Seed will skip sample-document indexing; re-run 'python -m app.seed' from backend once they are healthy." -ForegroundColor Yellow
}

Write-Host "==> Installing backend dependencies and seeding data..." -ForegroundColor Cyan
Push-Location "$root\backend"
try {
    python -m pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) { throw "pip install failed (exit $LASTEXITCODE)" }
    # Seeds demo users, business tables, the Neo4j demo graph (merge-only), and
    # chunks/embeds/indexes the 8 sample documents into Qdrant. Safe to re-run:
    # existing users keep their passwords and existing graph data is preserved.
    python -m app.seed
    if ($LASTEXITCODE -ne 0) {
        throw "app.seed failed (exit $LASTEXITCODE). Check the seed output above; set SEED_DEFAULT_PASSWORD in .env if APP_ENV is not development."
    }
    Start-Process -FilePath "python" -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload" -WorkingDirectory "$root\backend"
} finally {
    Pop-Location
}

Write-Host "==> Installing frontend dependencies..." -ForegroundColor Cyan
Push-Location "$root\frontend"
try {
    npm install
    Start-Process -FilePath "npm" -ArgumentList "run", "dev" -WorkingDirectory "$root\frontend"
} finally {
    Pop-Location
}

Write-Host ""
Write-Host "Platform starting:" -ForegroundColor Green
Write-Host "  Frontend:  http://localhost:3000"
Write-Host "  Backend:   http://localhost:8000  (docs: http://localhost:8000/docs)"
Write-Host "  Qdrant:    http://localhost:6333/dashboard"
Write-Host "  Neo4j:     http://localhost:7474"
Write-Host ""
Write-Host "Demo users:" -ForegroundColor Yellow
Write-Host "  admin@corp.local (Administrator)  hr@corp.local (HR)"
Write-Host "  finance@corp.local (Finance)      eng@corp.local (Engineering)"
Write-Host "  employee@corp.local (Employee)"
Write-Host "  Passwords are '<SEED_DEFAULT_PASSWORD>-<role-lower>' (e.g. '<base>-administrator')." -ForegroundColor Yellow
Write-Host "  SEED_DEFAULT_PASSWORD is read from backend/.env or the repo-root .env." -ForegroundColor Yellow
Write-Host "  If it was unset, the seed step above printed a one-time generated development password." -ForegroundColor Yellow
Write-Host "  Existing demo accounts are never re-passworded by seeding." -ForegroundColor Yellow
