# Single-command End-to-End Local Launcher (PostgreSQL API + Next.js Mobile-First PWA)
param(
    [int]$ApiPort = 8000,
    [int]$WebPort = 3000,
    [switch]$DemoMode
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

if (Test-Path ".local\api") {
    $env:MEDAI_API_URL = (Get-Content ".local\api" -Raw).Trim()
    Write-Host "[MedAI] Using local PostgreSQL RLS API URL from .local\api" -ForegroundColor Cyan
} else {
    Write-Warning "[MedAI] .local\api not found; backend will use SQLite demo fallback."
}

$env:NEXT_PUBLIC_API_URL = "http://127.0.0.1:$ApiPort"
$env:NEXT_PUBLIC_SYNTHETIC_DEMO = if ($DemoMode) { "true" } else { "false" }

Write-Host "[MedAI] Starting FastAPI + PostgreSQL RLS + AI Bridge on http://127.0.0.1:$ApiPort ..." -ForegroundColor Green
$apiProc = Start-Process -FilePath "uv" -ArgumentList @("run", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", "$ApiPort") -PassThru -NoNewWindow

Write-Host "[MedAI] Starting Next.js Mobile-First PWA on http://127.0.0.1:$WebPort (DEMO=$($env:NEXT_PUBLIC_SYNTHETIC_DEMO)) ..." -ForegroundColor Green
$webProc = Start-Process -FilePath "npm.cmd" -WorkingDirectory "$Root\frontend" -ArgumentList @("run", "start", "--", "-p", "$WebPort") -PassThru -NoNewWindow

Write-Host "`nMedAI End-to-End Stack Running:" -ForegroundColor Yellow
Write-Host "  API & Swagger : http://127.0.0.1:$ApiPort/docs"
Write-Host "  Health Check  : http://127.0.0.1:$ApiPort/health"
Write-Host "  Web / PWA App : http://127.0.0.1:$WebPort/login"
Write-Host "Press Ctrl+C to stop both services."

try {
    Wait-Process -Id $apiProc.Id, $webProc.Id
} finally {
    Stop-Process -Id $apiProc.Id, $webProc.Id -Force -ErrorAction SilentlyContinue
}
