$ErrorActionPreference = "Stop"
$taskRoot = Split-Path $PSScriptRoot -Parent
$taskPython = (Resolve-Path -LiteralPath (Join-Path $taskRoot "../tmp/ml_venv/Scripts/python.exe")).Path
Push-Location $taskRoot
try {
    if (Get-Command rtk -ErrorAction SilentlyContinue) {
        & rtk proxy $taskPython -X utf8 -B scripts/live_monitor.py stop
    } else {
        & $taskPython -X utf8 -B scripts/live_monitor.py stop
    }
}
finally { Pop-Location }
if ($LASTEXITCODE -ne 0) { throw "Durdurma istegi yazilamadi." }
$taskOwnerPath = Join-Path $taskRoot "../tmp/ml-live/owner.json"
$taskDeadline = [DateTime]::UtcNow.AddSeconds(30)
while ([DateTime]::UtcNow -lt $taskDeadline) {
    try {
        $taskOwnerJson = Get-Content -LiteralPath $taskOwnerPath -Raw -ErrorAction Stop
    } catch [System.Management.Automation.ItemNotFoundException] {
        Write-Host "Canli izleme durdu. ML API ve Docker calismaya devam ediyor."
        return
    }
    $taskOwner = $taskOwnerJson | ConvertFrom-Json
    if (-not (Get-Process -Id $taskOwner.pid -ErrorAction SilentlyContinue)) { Write-Host "Calisan canli izleyici yok."; return }
    Start-Sleep -Seconds 1
}
throw "Durdurma istendi. Izleyici durumunu ve gunlugunu kontrol edin."
