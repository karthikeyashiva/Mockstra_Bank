# Mockstra Bank — Production Waitress Preflight & Single-Process Launcher (Windows)
# Usage:
#   powershell -ExecutionPolicy Bypass -File deploy\start_production_waitress.ps1 [-HostAddr 127.0.0.1] [-Port 5000] [-Threads 4] [-CheckOnly]

param(
    [string]$HostAddr = "127.0.0.1",
    [int]$Port = 5000,
    [int]$Threads = 4,
    [switch]$CheckOnly
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$BackendDir = Join-Path $RepoRoot "backend"
$FrontendDist = Join-Path $RepoRoot "frontend\dist\index.html"
$EnvFile = Join-Path $BackendDir ".env"

if (-not (Test-Path $EnvFile)) {
    throw "Missing backend\.env. Populate production values from backend\.env.production.example before launching."
}

if (-not (Test-Path $FrontendDist)) {
    Write-Warning "frontend\dist\index.html not found. Run 'cd frontend; npm run build' before exposing behind Nginx/Caddy."
}

$PythonExe = (Get-Command python -ErrorAction SilentlyContinue).Source
if (-not $PythonExe) {
    $FallbackPy = "C:\Users\putth\AppData\Local\Programs\Python\Python314\python.exe"
    if (Test-Path $FallbackPy) {
        $PythonExe = $FallbackPy
    } else {
        throw "Python executable not found in PATH."
    }
}

Push-Location $BackendDir
try {
    Write-Host "[1/2] Running Mockstra WSGI & Dual-SQLite preflight (--check)..." -ForegroundColor Cyan
    & $PythonExe "wsgi.py" --check
    if ($LASTEXITCODE -ne 0) {
        throw "wsgi.py --check failed with exit code $LASTEXITCODE"
    }

    if ($CheckOnly) {
        Write-Host "[OK] Production preflight passed cleanly (CheckOnly mode)." -ForegroundColor Green
        exit 0
    }

    Write-Host "[2/2] Starting single-process multi-threaded Waitress on ${HostAddr}:${Port} (threads=${Threads})..." -ForegroundColor Cyan
    & $PythonExe "wsgi.py" --host $HostAddr --port $Port --threads $Threads
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
