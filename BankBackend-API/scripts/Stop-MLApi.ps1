param([ValidateRange(1024, 65535)][int]$Port = 18100)
$ErrorActionPreference = "Stop"
$taskRoot = Split-Path $PSScriptRoot -Parent
$taskOwnerPath = Join-Path $taskRoot "../tmp/ml-api/$Port-owner.json"
if (-not (Test-Path -LiteralPath $taskOwnerPath)) { throw "Bu API icin arka plan sahip kaydi yok. On plandaki sunucuyu Ctrl+C ile durdurun." }
$taskOwner = Get-Content -LiteralPath $taskOwnerPath -Raw | ConvertFrom-Json
$taskProcess = Get-Process -Id $taskOwner.pid -ErrorAction SilentlyContinue
if (-not $taskProcess) {
    Remove-Item -LiteralPath $taskOwnerPath
    Write-Host "ML API zaten durmus."
    return
}
if ($taskProcess.StartTime.ToUniversalTime().ToString("o") -ne $taskOwner.process_start_utc) {
    throw "PID baska bir surece ait. Durdurma reddedildi."
}
try {
    $taskHealth = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/health" -TimeoutSec 2
    if ($taskHealth.service -ne "bank-ml-analysis" -or $taskHealth.instance_id -ne $taskOwner.instance_id -or $taskHealth.pid -ne $taskOwner.pid) {
        throw "Porttaki servis sahip kaydiyla eslesmiyor."
    }
} catch {
    if ($_.Exception.Message -eq "Porttaki servis sahip kaydiyla eslesmiyor.") { throw }
}
Stop-Process -Id $taskOwner.pid
Remove-Item -LiteralPath $taskOwnerPath
Write-Host "ML API durduruldu. Docker servisleri calismaya devam ediyor."
