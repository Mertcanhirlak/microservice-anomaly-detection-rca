param(
    [ValidateRange(1024, 65535)][int]$Port = 18101,
    [ValidateRange(22, 120)][int]$MaxMinutes = 90,
    [string]$StudyPath,
    [switch]$Balanced
)

$ErrorActionPreference = "Stop"
$taskRoot = Split-Path $PSScriptRoot -Parent
$taskPython = (Resolve-Path -LiteralPath (Join-Path $taskRoot "../tmp/ml_venv/Scripts/python.exe")).Path
& "$PSScriptRoot/Assert-ExperimentIdle.ps1"
if ($StudyPath -and $Balanced) { throw "Kayitli paket kendi trafik profilini kullanir. -Balanced yalniz yeni paket icin gecerlidir." }
if ($StudyPath) { $StudyPath = (Resolve-Path -LiteralPath $StudyPath).Path }

Push-Location $taskRoot
try {
    & rtk proxy docker info --format "{{.OSType}} {{.CgroupVersion}}" | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Docker Desktop Linux motoruna erisim gerekli." }
    if (Test-Path -LiteralPath "../tmp/ml-live/owner.json") {
        & "$PSScriptRoot/Stop-LiveMonitor.ps1"
    }
    if (-not $StudyPath) {
        & rtk proxy docker compose -f compose.microservices.yml build bank-transfer
        if ($LASTEXITCODE -ne 0) { throw "Transfer imaji olusturulamadi." }
        & "$PSScriptRoot/Start-Microservices.ps1" -NoBuild

        $taskProfile = if ($Balanced) { "balanced" } else { "write-heavy" }
        $taskPlan = & rtk proxy $taskPython -X utf8 -B scripts/evaluate_live_application_faults.py plan --guarded-http-check --guarded-http-profile $taskProfile
        if ($LASTEXITCODE -ne 0) { throw "Yeni paket kaydedilemedi." }
        $StudyPath = $taskPlan | ConvertFrom-Json
    }
    $taskProtocol = Get-Content -LiteralPath (Join-Path $StudyPath "protocol.json") -Raw | ConvertFrom-Json
    if ($taskProtocol.scope -ne "technical_guarded_http_source_check") { throw "Bu komut icin yeni HTTP kaynak paketi bekleniyor." }
    $taskState = Get-Content -LiteralPath (Join-Path $StudyPath "state.json") -Raw | ConvertFrom-Json
    $taskAction = if ($taskState.status -eq "completed") { "Evaluate" } else { "Run" }
    Write-Host "Paket: $StudyPath"
    & "$PSScriptRoot/Collect-LiveValidation.ps1" -Action $taskAction -StudyPath $StudyPath -Port $Port -MaxMinutes $MaxMinutes
} finally {
    Pop-Location
}
