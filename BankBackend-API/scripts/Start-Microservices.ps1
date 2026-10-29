param([switch]$NoBuild)
$ErrorActionPreference = "Stop"
& "$PSScriptRoot/Assert-ExperimentIdle.ps1"
$taskRoot = Split-Path $PSScriptRoot -Parent
Push-Location $taskRoot
try {
    foreach ($taskDirectory in @("experiments/archive", "experiments/receipts")) {
        [System.IO.Directory]::CreateDirectory((Join-Path $taskRoot $taskDirectory)) | Out-Null
    }
    & "$PSScriptRoot/Set-AccountFault.ps1" -Clear
    foreach ($taskService in @("gateway", "transfer", "customer", "risk")) {
        [System.IO.File]::WriteAllText((Join-Path $taskRoot ("experiments/control/" + $taskService + "-fault.json")), '{"delayMs":0,"fail":false,"expiresAtUtc":"2000-01-01T00:00:00Z"}')
    }
    & rtk proxy docker compose -f compose.microservices.yml up -d --wait account-db customer-db risk-db redis
    if ($LASTEXITCODE -ne 0) { throw "Veritabanlari baslatilamadi." }
    & "$PSScriptRoot/Migrate-ServiceData.ps1"
    $taskArgs = @("proxy", "docker", "compose", "-f", "compose.microservices.yml", "up", "-d")
    if (-not $NoBuild) { $taskArgs += "--build" }
    & rtk @taskArgs
    if ($LASTEXITCODE -ne 0) { throw "Mikroservisler baslatilamadi." }
    $taskReady = $false
    $taskDeadline = [DateTime]::UtcNow.AddSeconds(90)
    while ([DateTime]::UtcNow -lt $taskDeadline) {
        try {
            $taskResponse = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:18081/health" -TimeoutSec 3
            $taskLogin = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:18081/" -TimeoutSec 3
            $taskPrometheus = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:19090/-/ready" -TimeoutSec 3
            $taskJaeger = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:16686/api/v3/services" -TimeoutSec 3
            $taskAuth = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:18081/api/Auth/giris" -Method Post -ContentType "application/json" -Body '{"tcKimlikNo":"11111111111","sifre":"12345"}' -TimeoutSec 5
            if ($taskResponse.StatusCode -eq 200 -and $taskLogin.StatusCode -eq 200 -and $taskPrometheus.StatusCode -eq 200 -and $taskJaeger.StatusCode -eq 200 -and $taskAuth.StatusCode -eq 200) { $taskReady = $true; break }
        } catch { }
        Start-Sleep -Seconds 1
    }
    if (-not $taskReady) { throw "Servisler 90 saniye icinde hazir olmadi; Compose loglarini kontrol edin." }
    & rtk proxy docker compose -f compose.microservices.yml kill -s SIGHUP prometheus
    if ($LASTEXITCODE -ne 0) { throw "Prometheus ayarlari yeniden yuklenemedi." }
    Write-Host "Banka: http://localhost:18081"
    Write-Host "Izler: http://localhost:16686"
    Write-Host "Metrikler: http://localhost:19090"
} finally { Pop-Location }
