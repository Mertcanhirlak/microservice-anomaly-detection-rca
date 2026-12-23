param([switch]$NoBuild)

$ErrorActionPreference = "Stop"
$taskRepoRoot = Split-Path $PSScriptRoot -Parent
Push-Location $taskRepoRoot
try {
    $taskComposeArgs = @("compose", "-f", "compose.baseline.yml", "up", "-d")
    if (-not $NoBuild) { $taskComposeArgs += "--build" }
    if (Get-Command rtk -ErrorAction SilentlyContinue) {
        & rtk proxy docker @taskComposeArgs
    } else {
        & docker @taskComposeArgs
    }
    if ($LASTEXITCODE -ne 0) { throw "Docker kurulumu basarisiz. Docker Desktop'in calistigini kontrol edin." }

    $taskReady = $false
    $taskDeadline = [DateTime]::UtcNow.AddSeconds(60)
    while ([DateTime]::UtcNow -lt $taskDeadline) {
        try {
            $taskResponse = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:18080/health" -TimeoutSec 3
            if ($taskResponse.StatusCode -eq 200) { $taskReady = $true; break }
        } catch { }
        Start-Sleep -Seconds 1
    }
    if (-not $taskReady) { throw "API 60 saniye icinde hazir olmadi. Compose loglarini kontrol edin." }
    Write-Host "BankBackend hazir: http://localhost:18080"
    Write-Host "Swagger: http://localhost:18080/swagger"
} finally {
    Pop-Location
}
