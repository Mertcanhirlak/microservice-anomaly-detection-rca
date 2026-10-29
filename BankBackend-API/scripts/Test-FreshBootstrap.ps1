$ErrorActionPreference = "Stop"
& "$PSScriptRoot/Assert-ExperimentIdle.ps1"
$taskRoot = Split-Path $PSScriptRoot -Parent
$taskOutput = Join-Path (Split-Path $taskRoot -Parent) "validation/service-split/fresh-bootstrap"
[System.IO.Directory]::CreateDirectory($taskOutput) | Out-Null
$taskProject = "mikroservis-ml-bootstrap-" + [Guid]::NewGuid().ToString("N").Substring(0,8)
if ($taskProject -notmatch '^mikroservis-ml-bootstrap-[a-f0-9]{8}$') { throw "Gecici ortam adi gecersiz." }
$taskOldProject = $env:COMPOSE_PROJECT_NAME
$taskOverride = Join-Path $taskOutput "compose.fresh.yml"
[System.IO.File]::WriteAllText($taskOverride, "services:`n  account-db:`n    ports: !reset []`n", [System.Text.UTF8Encoding]::new($false))
$taskChecks = [System.Collections.Generic.List[object]]::new()
$taskPassed = $false
Push-Location $taskRoot
try {
    $env:COMPOSE_PROJECT_NAME = $taskProject
    & rtk proxy docker compose -p $taskProject -f compose.microservices.yml -f $taskOverride up -d --wait account-db customer-db risk-db redis
    if ($LASTEXITCODE -ne 0) { throw "Gecici veritabanlari baslatilamadi." }
    & "$PSScriptRoot/Migrate-ServiceData.ps1" -EvidenceDirectory $taskOutput
    $taskSpecifications = @(
        @("account-db", "bank_accounts", "SELECT (SELECT COUNT(*) FROM hesaplar)||'|'||(SELECT SUM(bakiye) FROM hesaplar)||'|'||(SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='public' AND table_name IN ('musteriler','risk_masasi'))||'|'||(SELECT COUNT(*) FROM service_split_migrations WHERE version=2)", "3|117500.50|0|1"),
        @("customer-db", "bank_customers", "SELECT COUNT(*)||'|'||COUNT(*) FILTER(WHERE length(sifre)=64)||'|'||(SELECT COUNT(*) FROM service_split_migrations WHERE version=2) FROM musteriler", "3|3|1"),
        @("risk-db", "bank_risk", "SELECT (SELECT COUNT(*) FROM risk_masasi)||'|'||(SELECT COUNT(*) FROM processed_events)||'|'||(SELECT COUNT(*) FROM service_split_migrations WHERE version=2)", "0|0|1")
    )
    foreach ($taskSpec in $taskSpecifications) {
        $taskActual = (& rtk proxy docker compose -p $taskProject -f compose.microservices.yml exec -T $taskSpec[0] psql -U postgres -d $taskSpec[1] -Atc $taskSpec[2]) -join "`n"
        if ($LASTEXITCODE -ne 0) { throw "Taze kurulum sorgusu basarisiz." }
        $taskOk = $taskActual.Trim() -eq $taskSpec[3]
        $taskChecks.Add(@{ database=$taskSpec[1]; passed=$taskOk; actual=$taskActual.Trim(); expected=$taskSpec[3] })
        if (-not $taskOk) { throw "Taze kurulum sonucu uyusmuyor: $taskActual" }
    }
    & "$PSScriptRoot/Migrate-ServiceData.ps1" -EvidenceDirectory $taskOutput
    $taskPassed = $true
} finally {
    # Only the GUID-named project created by this test is removed; main volumes are untouched.
    & rtk proxy docker compose -p $taskProject -f compose.microservices.yml -f $taskOverride down -v
    $taskCleanup = $LASTEXITCODE -eq 0
    $env:COMPOSE_PROJECT_NAME = $taskOldProject
    Pop-Location
    @{ passed=($taskPassed -and $taskCleanup); checks=$taskChecks; cleanup=$taskCleanup; temporaryProject=$taskProject; recordedAtUtc=[DateTime]::UtcNow.ToString("o") } |
        ConvertTo-Json -Depth 8 | Set-Content -Encoding UTF8 (Join-Path $taskOutput "acceptance.json")
}
if (-not $taskPassed -or -not $taskCleanup) { throw "Taze kurulum testi tamamlanamadi." }
Write-Host "Bos hacimden kurulum, veri sahipligi ve tekrar baslatma dogrulandi."
