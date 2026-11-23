param(
    [ValidateSet("Plan", "ContinuePlan", "Preflight", "Run", "Status", "Stop", "Review", "Recover", "Evaluate")][string]$Action = "Run",
    [string]$StudyPath,
    [ValidateRange(20, 120)][int]$MaxMinutes = 90,
    [ValidateRange(1, 12)][int]$MaxPairs,
    [switch]$StartServices,
    [ValidateRange(1024, 65535)][int]$Port = 18100
)
$ErrorActionPreference = "Stop"
$taskRoot = Split-Path $PSScriptRoot -Parent
$taskPython = (Resolve-Path -LiteralPath (Join-Path $taskRoot "../tmp/ml_venv/Scripts/python.exe")).Path
if ($Action -ne "Plan" -and -not $StudyPath) { throw "-StudyPath gerekli." }
if ($StudyPath) { $StudyPath = (Resolve-Path -LiteralPath $StudyPath).Path }
if ($StartServices -and $Action -ne "Run") { throw "-StartServices yalniz -Action Run ile kullanilir." }
if ($MaxPairs -and $Action -ne "Run") { throw "-MaxPairs yalniz -Action Run ile kullanilir." }
if ($StartServices) {
    $taskState = Get-Content -LiteralPath (Join-Path $StudyPath "state.json") -Raw | ConvertFrom-Json
    if ($taskState.status -notin @("planned", "paused")) { throw "Yeni veya temiz duraklatilmis bir paket gerekli." }
    & rtk proxy docker info --format "{{.OSType}}" | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Docker Desktop Linux motorunu acin ve ayni komutu tekrar calistirin." }
    & "$PSScriptRoot/Start-Microservices.ps1" -NoBuild
}
if ($Action -in @("Run", "Preflight")) {
    & "$PSScriptRoot/Assert-ExperimentIdle.ps1"
    $taskLiveOwner = Join-Path $taskRoot "../tmp/ml-live/owner.json"
    if (Test-Path -LiteralPath $taskLiveOwner) {
        & "$PSScriptRoot/Stop-LiveMonitor.ps1"
    }
    & "$PSScriptRoot/Start-MLApi.ps1" -Background -Port $Port
    $taskUrl = "http://127.0.0.1:$Port"
    $taskHealth = Invoke-RestMethod -Uri "$taskUrl/health" -TimeoutSec 5
    if (-not $taskHealth.live_validation_supported) {
        throw "ML API eski surumde. Once Stop-MLApi.ps1, sonra Start-MLApi.ps1 -Background calistirin."
    }
}
$taskArguments = @($Action.ToLowerInvariant())
if ($StudyPath) {
    $taskArguments += @("--study", $StudyPath)
}
if ($Action -eq "Run") { $taskArguments += @("--max-minutes", $MaxMinutes) }
if ($MaxPairs) { $taskArguments += @("--max-pairs", $MaxPairs) }
if ($Action -in @("Run", "Preflight")) { $taskArguments += @("--port", $Port) }
Push-Location $taskRoot
try {
    if ($Action -eq "Evaluate") {
        $taskState = Get-Content -LiteralPath (Join-Path $StudyPath "state.json") -Raw | ConvertFrom-Json
        $taskProtocol = Get-Content -LiteralPath (Join-Path $StudyPath "protocol.json") -Raw | ConvertFrom-Json
        if ($taskState.status -ne "completed" -or -not $taskProtocol.application_faults) {
            throw "Tamamlanmis bir uygulama arizasi paketi gerekli."
        }
        $ErrorActionPreference = "Continue"
        if (-not (Test-Path -LiteralPath (Join-Path $StudyPath "review.json"))) {
            & rtk proxy $taskPython -X utf8 -B scripts/live_validation.py review --study $StudyPath
            if ($LASTEXITCODE -ne 0) { throw "Teknik inceleme durdu. Toplama kayitlari korundu." }
        }
        & rtk proxy $taskPython -X utf8 -B scripts/evaluate_live_application_faults.py evaluate --study $StudyPath
        if ($LASTEXITCODE -ne 0) { throw "Degerlendirme durdu. Toplama kayitlari korundu." }
        return
    }
    if ($Action -eq "Run") {
        $taskState = Get-Content -LiteralPath (Join-Path $StudyPath "state.json") -Raw | ConvertFrom-Json
        $taskProtocol = Get-Content -LiteralPath (Join-Path $StudyPath "protocol.json") -Raw | ConvertFrom-Json
        $taskCount = @($taskState.sessions | Where-Object { $_.audit.passed }).Count
        $taskTotal = @($taskProtocol.rows).Count
        Write-Host "Kabul edilen: $taskCount/$taskTotal. Hazirliktan sonra kalan oturumlar calisacak."
        Write-Host "Paket: $StudyPath"
        Write-Host "Canli panel: $taskUrl/"
        Write-Host "PowerShell ve Docker acik kalsin. Durum baska pencereden -Action Status ile okunabilir."
    }
    $ErrorActionPreference = "Continue"
    & rtk proxy $taskPython -X utf8 -B scripts/live_validation.py @taskArguments
    if ($LASTEXITCODE -ne 0) { throw "Canli pilot durdu. Kayitlar korundu; hatali oturum otomatik tekrarlanmaz." }
    if ($Action -eq "Run") {
        $taskState = Get-Content -LiteralPath (Join-Path $StudyPath "state.json") -Raw | ConvertFrom-Json
        if ($taskState.status -eq "completed") {
            if ($taskProtocol.application_faults) {
                & rtk proxy $taskPython -X utf8 -B scripts/evaluate_live_application_faults.py evaluate --study $StudyPath
                if ($LASTEXITCODE -ne 0) { throw "Toplama tamamlandi. Yalnizca degerlendirme icin -Action Evaluate kullanin." }
            }
            Write-Host "TAMAMLANDI: $taskTotal/$taskTotal oturum. Teknik inceleme: $StudyPath/review.json"
        } else {
            Write-Host "Guvenli cift sinirinda durakladi. Ayni Run komutu kalan ciftlerden devam eder."
        }
    }
} finally {
    Pop-Location
}
