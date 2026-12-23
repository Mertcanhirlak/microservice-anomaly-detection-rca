param([ValidateRange(1, 300)][int]$MaxMinutes = 60, [switch]$Background, [ValidateRange(1024, 65535)][int]$Port = 18100)
$ErrorActionPreference = "Stop"
$taskRoot = Split-Path $PSScriptRoot -Parent
$taskPython = (Resolve-Path -LiteralPath (Join-Path $taskRoot "../tmp/ml_venv/Scripts/python.exe")).Path
$taskUrl = "http://127.0.0.1:$Port"
& "$PSScriptRoot/Assert-ExperimentIdle.ps1"
& "$PSScriptRoot/Start-MLApi.ps1" -Background -Port $Port
$taskHealth = Invoke-RestMethod -Uri "$taskUrl/health" -TimeoutSec 3
if (-not $taskHealth.live_monitor_supported) { throw "ML API eski surumde. Stop-MLApi.ps1 ile durdurup yeniden baslatin." }
try {
    $null = Invoke-RestMethod -Uri "$taskUrl/demo-windows" -TimeoutSec 3
} catch {
    throw "$taskUrl adresinde guncel demo ucu yok. API'yi guncelleyin veya -Port 18101 secenegini kullanin."
}
$taskState = Join-Path $taskRoot "../tmp/ml-live"
[void][System.IO.Directory]::CreateDirectory($taskState)
try {
    $taskStatus = Invoke-RestMethod -Uri "$taskUrl/monitor/status" -TimeoutSec 3
    if ($taskStatus.active) { Write-Host "Canli izleme zaten calisiyor: $taskUrl/"; return }
} catch { }
if (-not $Background) {
    Push-Location $taskRoot
    try {
        if (Get-Command rtk -ErrorAction SilentlyContinue) {
            & rtk proxy $taskPython -X utf8 -B scripts/live_monitor.py run --url $taskUrl --max-minutes $MaxMinutes
        } else {
            & $taskPython -X utf8 -B scripts/live_monitor.py run --url $taskUrl --max-minutes $MaxMinutes
        }
    }
    finally { Pop-Location }
    exit $LASTEXITCODE
}
$taskInstance = [Guid]::NewGuid().ToString()
$taskTag = [DateTime]::UtcNow.ToString("yyyyMMddTHHmmssfff")
$taskOut = Join-Path $taskState "$taskTag.out.log"
$taskErr = Join-Path $taskState "$taskTag.err.log"
$taskProcess = Start-Process -FilePath $taskPython -WorkingDirectory $taskRoot -WindowStyle Hidden -PassThru `
    -ArgumentList @("-X", "utf8", "-B", "scripts/live_monitor.py", "run", "--url", $taskUrl, "--max-minutes", $MaxMinutes, "--instance-id", $taskInstance) `
    -RedirectStandardOutput $taskOut -RedirectStandardError $taskErr
$taskDeadline = [DateTime]::UtcNow.AddSeconds(40)
while ([DateTime]::UtcNow -lt $taskDeadline) {
    $taskProcess.Refresh()
    if ($taskProcess.HasExited) { throw "Canli izleme baslatilamadi. Gunluk: $taskErr" }
    try {
        $taskStatus = Invoke-RestMethod -Uri "$taskUrl/monitor/status" -TimeoutSec 3
        if ($taskStatus.instance_id -eq $taskInstance -and $taskStatus.active) {
            Write-Host "Canli izleme hazir: $taskUrl/"
            Write-Host "Ilk pencere yaklasik 25-35 saniye, ML gecmisi yaklasik 85-95 saniye sonra hazir olur."
            Write-Host "Calisma klasoru: $($taskStatus.run)"
            return
        }
        if ($taskStatus.instance_id -eq $taskInstance -and $taskStatus.status -eq "failed") { throw "Canli izleme hatasi: $($taskStatus.error)" }
    } catch {
        if ($_.Exception.Message.StartsWith("Canli izleme hatasi:")) { throw }
    }
    Start-Sleep -Seconds 1
}
throw "Canli izleme zamaninda hazir olmadi. Baslatilan surec: $($taskProcess.Id). Gunluk: $taskErr"
