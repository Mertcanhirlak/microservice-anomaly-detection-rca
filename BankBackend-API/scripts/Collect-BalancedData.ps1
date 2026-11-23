param(
    [ValidateSet("Start", "Plan", "Run", "Status", "Stop", "Verify", "Recover", "Prepare")][string]$Action = "Start",
    [ValidateRange(1,30)][int]$CollectionDay = 1,
    [string]$CampaignPath,
    [switch]$Pilot,
    [int]$Repeats = 1,
    [Nullable[int]]$Seed,
    [int]$MaxSessions = 0,
    [int]$MaxMinutes = 240,
    [int]$MinFreeGiB = 10,
    [int]$MaxGrowthGiB = 8,
    [string]$PythonPath,
    [switch]$SkipPrepare
)
$ErrorActionPreference = "Stop"
function Test-BalancedDocker {
    $taskSavedPreference = $ErrorActionPreference
    try {
        # RTK diagnostics on stderr are not Docker failure; use the native exit code.
        $ErrorActionPreference = "Continue"
        & rtk proxy docker info --format '{{.ServerVersion}}' 2>$null | Out-Null
        return $LASTEXITCODE -eq 0
    } catch { return $false }
    finally { $ErrorActionPreference = $taskSavedPreference }
}
if ($Action -in @("Start", "Run")) {
    & "$PSScriptRoot/Assert-ExperimentIdle.ps1"
    if ($Action -eq "Run") {
        if (-not $CampaignPath) { throw "Devam icin -CampaignPath gerekli." }
        $taskSavedState = Get-Content -LiteralPath (Join-Path $CampaignPath "state.json") -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($taskSavedState.status -ne "paused") { throw "Yalniz temiz paused paket surdurulur; tamamlanmis/basarisiz paket tekrar calistirilmaz." }
    }
    if (-not (Test-BalancedDocker)) {
        $taskDockerDesktop = Join-Path $env:LOCALAPPDATA "Programs/DockerDesktop/Docker Desktop.exe"
        if (-not (Test-Path -LiteralPath $taskDockerDesktop)) { throw "Docker Desktop'i acip motor hazir olduktan sonra yeniden deneyin; henuz veri plani olusturulmadi." }
        Write-Host "Docker Desktop baslatiliyor; motorun hazir olmasi bekleniyor..."
        Start-Process -FilePath $taskDockerDesktop -WindowStyle Hidden
        $taskDeadline = [DateTime]::UtcNow.AddSeconds(120)
        while ([DateTime]::UtcNow -lt $taskDeadline -and -not (Test-BalancedDocker)) { Start-Sleep -Seconds 3 }
        if (-not (Test-BalancedDocker)) { throw "Docker motoru hazir olmadi. Docker Desktop durumunu inceleyin; veri plani olusturulmadi." }
    }
    & "$PSScriptRoot/Start-Microservices.ps1" -NoBuild
    if ($LASTEXITCODE -ne 0) { throw "Mikroservis ortami hazirlanamadi." }
}
$taskOptions = @{
    Action = $Action; Package = $(if ($Pilot) { "balanced-pilot" } else { "balanced-healthy" });
    CollectionDay = $CollectionDay; Repeats = $Repeats; MaxSessions = $MaxSessions;
    MaxMinutes = $MaxMinutes; MinFreeGiB = $MinFreeGiB; MaxGrowthGiB = $MaxGrowthGiB
}
if ($CampaignPath) { $taskOptions.CampaignPath = $CampaignPath }
if ($null -ne $Seed) { $taskOptions.Seed = $Seed }
if ($PythonPath) { $taskOptions.PythonPath = $PythonPath }
if ($SkipPrepare) { $taskOptions.SkipPrepare = $true }
Write-Host "Dengeli saglikli paket: 4 trafik x 3 islem karisimi, egitim/dogrulama ayri."
Write-Host "Duraklatma iki oturumluk surec grubunun sonunda uygulanir. Gun indeksi gercek farkli tarih kaniti degildir."
& "$PSScriptRoot/Collect-Data.ps1" @taskOptions
exit $LASTEXITCODE
