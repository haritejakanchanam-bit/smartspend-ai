<#
.SYNOPSIS
    OWASP ZAP Baseline Scan for SmartSpend AI
    Runs against LOCAL app only using official ZAP Docker image
    Reports saved to security/reports/

.DESCRIPTION
    This script runs the OWASP ZAP baseline scan against a locally running
    SmartSpend AI application using the official ZAP Docker image.
    
    Exit codes (custom mapping based on ZAP results):
    0 = PASS (no alerts found)
    1 = FAIL (at least one High-risk alert found)
    2 = WARNINGS ONLY (only Low/Medium/Informational alerts)
    3 = SCAN ERROR (scan failed to run)

.PARAMETER TargetUrl
    The URL to scan. Defaults to http://host.docker.internal:5173 (frontend)

.PARAMETER ReportDir
    Directory for reports. Defaults to security/reports

.EXAMPLE
    ./scripts/zap-baseline-scan.ps1

.EXAMPLE
    ./scripts/zap-baseline-scan.ps1 -TargetUrl http://localhost:8000

.EXAMPLE
    $env:TARGET_URL="http://localhost:8000"; ./scripts/zap-baseline-scan.ps1
#>

[CmdletBinding()]
param(
    [string]$TargetUrl = $env:TARGET_URL ?? "http://host.docker.internal:5173",
    [string]$ReportDir = "security/reports",
    [string]$ZapImage = "zaproxy/zap-stable:latest"
)

$ErrorActionPreference = "Stop"

$timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
$safeTarget = $TargetUrl -replace '[^a-zA-Z0-9]', '_'
$reportFile = Join-Path $ReportDir "zap-baseline-${safeTarget}-${timestamp}.html"
$jsonReportFile = Join-Path $ReportDir "zap-baseline-${safeTarget}-${timestamp}.json"

Write-Host "=== SmartSpend AI OWASP ZAP Baseline Scan ===" -ForegroundColor Green
Write-Host "Target: $TargetUrl"
Write-Host "Report directory: $ReportDir"
Write-Host "ZAP image: $ZapImage"
Write-Host ""

# Check if Docker is available
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Write-Host "ERROR: Docker is not installed or not in PATH" -ForegroundColor Red
    Write-Host "Please install Docker Desktop for Windows:" -ForegroundColor Yellow
    Write-Host "  https://docs.docker.com/desktop/install/windows-install/"
    exit 3
}

# Create report directory
if (-not (Test-Path $ReportDir)) {
    New-Item -ItemType Directory -Path $ReportDir -Force | Out-Null
}

# Check if target is reachable
Write-Host "Checking target availability..." -ForegroundColor Yellow
try {
    $response = Invoke-WebRequest -Uri "$TargetUrl/health" -Method Head -TimeoutSec 10 -ErrorAction Stop
    if ($response.StatusCode -ne 200) {
        throw "Non-200 response"
    }
    Write-Host "Target is reachable" -ForegroundColor Green
}
catch {
    Write-Host "WARNING: Target $TargetUrl may not be running" -ForegroundColor Yellow
    Write-Host "Make sure the frontend (port 5173) and backend (port 8000) are running locally." -ForegroundColor Yellow
    Write-Host "Run this script after starting both services:" -ForegroundColor Yellow
    Write-Host "  cd frontend; npm run dev"
    Write-Host "  cd backend; uvicorn app.main:app --reload"
    $continue = Read-Host "Continue anyway? (y/N)"
    if ($continue -notmatch '^[Yy]$') {
        exit 3
    }
}

# Pull latest ZAP image
Write-Host "Pulling ZAP Docker image..." -ForegroundColor Yellow
docker pull $ZapImage

# Run ZAP baseline scan
Write-Host "Running ZAP baseline scan against $TargetUrl..." -ForegroundColor Green

# On Windows, host.docker.internal works natively with Docker Desktop
$dockerArgs = @(
    "run", "--rm",
    "-v", "$(Get-Location)/$ReportDir:/zap/wrk/:rw",
    $ZapImage,
    "zap-baseline.py",
    "-t", $TargetUrl,
    "-r", $(Split-Path $reportFile -Leaf),
    "-J", $(Split-Path $jsonReportFile -Leaf),
    "-d"
)

$exitCode = 0
try {
    & docker @dockerArgs
    $exitCode = $LASTEXITCODE
}
catch {
    Write-Host "Docker command failed: $_" -ForegroundColor Red
    exit 3
}

# Map ZAP exit codes to custom mapping:
# ZAP native: 0=no alerts, 1=alerts found, 2=scan error
# Custom: 0=pass (no alerts), 1=FAIL (High alerts), 2=warnings only, 3=scan error

$finalExitCode = 3  # default to scan error

if (Test-Path $jsonReportFile) {
    $json = Get-Content $jsonReportFile -Raw | ConvertFrom-Json
    $alerts = $json.site[0].alerts ?? @()
    
    if ($alerts.Count -eq 0) {
        $finalExitCode = 0  # PASS - no alerts
    }
    else {
        $highAlerts = $alerts | Where-Object { $_.riskdesc -like 'High*' }
        if ($highAlerts.Count -gt 0) {
            $finalExitCode = 1  # FAIL - at least one High alert
        }
        else {
            $finalExitCode = 2  # WARNINGS ONLY
        }
    }
}
else {
    # JSON report not found - check ZAP native exit code
    switch ($exitCode) {
        0 { $finalExitCode = 0 }  # No alerts
        1 { $finalExitCode = 2 }  # Alerts found but couldn't parse - assume warnings
        2 { $finalExitCode = 3 }  # Scan error
        default { $finalExitCode = 3 }
    }
}

# Display results
Write-Host ""
switch ($finalExitCode) {
    0 { Write-Host "`nZAP baseline scan: PASS (no alerts found)" -ForegroundColor Green }
    1 { Write-Host "`nZAP baseline scan: FAIL (High-risk alerts found)" -ForegroundColor Red }
    2 { Write-Host "`nZAP baseline scan: WARNINGS (Low/Medium/Informational alerts only)" -ForegroundColor Yellow }
    3 { Write-Host "`nZAP baseline scan: SCAN ERROR" -ForegroundColor Red }
}

Write-Host ""
Write-Host "Reports saved to:"
Write-Host "  HTML: $reportFile"
Write-Host "  JSON: $jsonReportFile"
Write-Host ""

# Display summary if JSON report exists
if (Test-Path $jsonReportFile) {
    Write-Host "Quick Summary:" -ForegroundColor Yellow
    $json = Get-Content $jsonReportFile -Raw | ConvertFrom-Json
    $alerts = $json.site[0].alerts ?? @()
    
    $high = ($alerts | Where-Object { $_.riskdesc -like 'High*' }).Count
    $medium = ($alerts | Where-Object { $_.riskdesc -like 'Medium*' }).Count
    $low = ($alerts | Where-Object { $_.riskdesc -like 'Low*' }).Count
    $info = ($alerts | Where-Object { $_.riskdesc -like 'Informational*' }).Count
    
    Write-Host "  High: $high"
    Write-Host "  Medium: $medium"
    Write-Host "  Low: $low"
    Write-Host "  Informational: $info"
    
    if ($high -gt 0) {
        Write-Host "`nHigh-risk findings:"
        $alerts | Where-Object { $_.riskdesc -like 'High*' } | ForEach-Object {
            Write-Host "  - $($_.name): $($_.url)"
        }
    }
}

exit $finalExitCode
