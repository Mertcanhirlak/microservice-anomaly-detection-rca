param([ValidateRange(1024, 65535)][int]$Port = 18100, [switch]$Background)
$ErrorActionPreference = "Stop"
$taskRoot = Split-Path $PSScriptRoot -Parent
$taskPython = (Resolve-Path -LiteralPath (Join-Path $taskRoot "../tmp/ml_venv/Scripts/python.exe")).Path
$taskUrl = "http://127.0.0.1:$Port"
& "$PSScriptRoot/Assert-ExperimentIdle.ps1"
try {
    $taskExisting = Invoke-RestMethod -Uri "$taskUrl/health" -TimeoutSec 2
    if ($taskExisting.service -eq "bank-ml-analysis" -and $taskExisting.ready) {
        Write-Host "ML API zaten hazir: $taskUrl"
        return
    }
    throw "Bu portta baska bir servis var."
} catch {
    if ($_.Exception.Message -eq "Bu portta baska bir servis var.") { throw }
}
if (-not $Background) {
    Push-Location $taskRoot
    try {
        if (Get-Command rtk -ErrorAction SilentlyContinue) {
            & rtk proxy $taskPython -X utf8 -B scripts/ml_api.py serve --port $Port
        } else {
            & $taskPython -X utf8 -B scripts/ml_api.py serve --port $Port
        }
    }
    finally { Pop-Location }
    exit $LASTEXITCODE
}
$taskState = Join-Path $taskRoot "../tmp/ml-api"
[void][System.IO.Directory]::CreateDirectory($taskState)
$taskTag = [DateTime]::UtcNow.ToString("yyyyMMddTHHmmssfff")
$taskOut = Join-Path $taskState "$Port-$taskTag.out.log"
$taskErr = Join-Path $taskState "$Port-$taskTag.err.log"
$taskInstance = [Guid]::NewGuid().ToString()
$taskProcess = Start-Process -FilePath $taskPython -WorkingDirectory $taskRoot -WindowStyle Hidden -PassThru `
    -ArgumentList @("-X", "utf8", "-B", "scripts/ml_api.py", "serve", "--port", $Port, "--instance-id", $taskInstance) `
    -RedirectStandardOutput $taskOut -RedirectStandardError $taskErr
$taskDeadline = [DateTime]::UtcNow.AddSeconds(45)
while ([DateTime]::UtcNow -lt $taskDeadline) {
    $taskProcess.Refresh()
    if ($taskProcess.HasExited) { throw "ML API baslatilamadi. Gunluk: $taskErr" }
    try {
        $taskHealth = Invoke-RestMethod -Uri "$taskUrl/health" -TimeoutSec 2
        if ($taskHealth.service -eq "bank-ml-analysis" -and $taskHealth.ready -and $taskHealth.instance_id -eq $taskInstance) {
            $taskServerProcess = Get-Process -Id $taskHealth.pid
            $taskOwner = @{ pid = $taskHealth.pid; port = $Port; instance_id = $taskInstance;
                process_start_utc = $taskServerProcess.StartTime.ToUniversalTime().ToString("o");
                launcher_pid = $taskProcess.Id; stdout = $taskOut; stderr = $taskErr }
            [System.IO.File]::WriteAllText((Join-Path $taskState "$Port-owner.json"), ($taskOwner | ConvertTo-Json))
            Write-Host "ML API hazir: $taskUrl"
            Write-Host "Arka planda calisiyor. Durdurmak icin scripts/Stop-MLApi.ps1 -Port $Port"
            return
        }
    } catch { }
    Start-Sleep -Seconds 1
}
throw "ML API 45 saniyede hazir olmadi. Baslatilan surec: $($taskProcess.Id). Gunluk: $taskErr"
