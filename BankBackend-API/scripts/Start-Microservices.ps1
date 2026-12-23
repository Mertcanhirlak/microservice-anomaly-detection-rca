param([switch]$NoBuild, [switch]$Reproduction)
$ErrorActionPreference = "Stop"
& "$PSScriptRoot/Assert-ExperimentIdle.ps1"
$taskRoot = Split-Path $PSScriptRoot -Parent
$taskPriorProject = $env:COMPOSE_PROJECT_NAME
$taskHasRtk = [bool](Get-Command rtk -ErrorAction SilentlyContinue)
$taskCompose = @("compose", "-f", "compose.microservices.yml")
function Invoke-Docker([string[]]$DockerArgs) {
    if ($taskHasRtk) { & rtk proxy docker @DockerArgs } else { & docker @DockerArgs }
}
$taskGatewayPort = 18081
$taskPrometheusPort = 19090
$taskJaegerPort = 16686
Push-Location $taskRoot
try {
    if ($Reproduction) {
        $env:COMPOSE_PROJECT_NAME = "mikroservis-ml-release-20261123"
        $taskCompose += @("-f", "compose.reproduction.yml")
        $taskGatewayPort = 28081
        $taskPrometheusPort = 29090
        $taskJaegerPort = 26686
    }
    foreach ($taskDirectory in @("experiments/archive", "experiments/receipts")) {
        [System.IO.Directory]::CreateDirectory((Join-Path $taskRoot $taskDirectory)) | Out-Null
    }
    & "$PSScriptRoot/Set-AccountFault.ps1" -Clear
    foreach ($taskService in @("gateway", "transfer", "customer", "risk")) {
        [System.IO.File]::WriteAllText((Join-Path $taskRoot ("experiments/control/" + $taskService + "-fault.json")), '{"delayMs":0,"fail":false,"expiresAtUtc":"2000-01-01T00:00:00Z"}')
    }
    Invoke-Docker ($taskCompose + @("up", "-d", "--wait", "account-db", "customer-db", "risk-db", "redis"))
    if ($LASTEXITCODE -ne 0) { throw "Veritabanlari baslatilamadi." }
    $taskMigrationArgs = @{}
    if ($Reproduction) { $taskMigrationArgs.EvidenceDirectory = (Join-Path $taskRoot "../tmp/reproduction-migration") }
    & "$PSScriptRoot/Migrate-ServiceData.ps1" @taskMigrationArgs
    $taskArgs = $taskCompose + @("up", "-d")
    if (-not $NoBuild) { $taskArgs += "--build" }
    Invoke-Docker $taskArgs
    if ($LASTEXITCODE -ne 0) { throw "Mikroservisler baslatilamadi." }
    $taskReady = $false
    $taskDeadline = [DateTime]::UtcNow.AddSeconds(90)
    $taskGateway = "http://127.0.0.1:$taskGatewayPort"
    $taskPrometheusUrl = "http://127.0.0.1:$taskPrometheusPort"
    $taskJaegerUrl = "http://127.0.0.1:$taskJaegerPort"
    while ([DateTime]::UtcNow -lt $taskDeadline) {
        try {
            $taskResponse = Invoke-WebRequest -UseBasicParsing -Uri "$taskGateway/health" -TimeoutSec 3
            $taskLogin = Invoke-WebRequest -UseBasicParsing -Uri "$taskGateway/" -TimeoutSec 3
            $taskPrometheus = Invoke-WebRequest -UseBasicParsing -Uri "$taskPrometheusUrl/-/ready" -TimeoutSec 3
            $taskJaeger = Invoke-WebRequest -UseBasicParsing -Uri "$taskJaegerUrl/api/v3/services" -TimeoutSec 3
            $taskAuth = Invoke-WebRequest -UseBasicParsing -Uri "$taskGateway/api/Auth/giris" -Method Post -ContentType "application/json" -Body '{"tcKimlikNo":"11111111111","sifre":"12345"}' -TimeoutSec 5
            if ($taskResponse.StatusCode -eq 200 -and $taskLogin.StatusCode -eq 200 -and $taskPrometheus.StatusCode -eq 200 -and $taskJaeger.StatusCode -eq 200 -and $taskAuth.StatusCode -eq 200) { $taskReady = $true; break }
        } catch { }
        Start-Sleep -Seconds 1
    }
    if (-not $taskReady) { throw "Servisler 90 saniye icinde hazir olmadi; Compose loglarini kontrol edin." }
    Invoke-Docker ($taskCompose + @("kill", "-s", "SIGHUP", "prometheus"))
    if ($LASTEXITCODE -ne 0) { throw "Prometheus ayarlari yeniden yuklenemedi." }
    Write-Host "Banka: $taskGateway"
    Write-Host "Izler: $taskJaegerUrl"
    Write-Host "Metrikler: $taskPrometheusUrl"
} finally {
    $env:COMPOSE_PROJECT_NAME = $taskPriorProject
    Pop-Location
}
