param(
    [ValidateRange(0,10000)][int]$DelayMs = 0,
    [switch]$Fail,
    [ValidateRange(1,180)][int]$DurationSeconds = 30,
    [switch]$Clear
)
$ErrorActionPreference = "Stop"
& "$PSScriptRoot/Assert-ExperimentIdle.ps1"
$taskRoot = Split-Path $PSScriptRoot -Parent
$taskDirectory = Join-Path $taskRoot "experiments/control"
[System.IO.Directory]::CreateDirectory($taskDirectory) | Out-Null
$taskControl = @{ delayMs = $DelayMs; fail = [bool]$Fail; expiresAtUtc = [DateTimeOffset]::UtcNow.AddSeconds($DurationSeconds).ToString("o") }
if ($Clear) { $taskControl.delayMs = 0; $taskControl.fail = $false; $taskControl.expiresAtUtc = "2000-01-01T00:00:00Z" }
$taskFile = Join-Path $taskDirectory "account-fault.json"
$taskTemporary = Join-Path $taskDirectory ([Guid]::NewGuid().ToString("N") + ".tmp")
[System.IO.File]::WriteAllText($taskTemporary, ($taskControl | ConvertTo-Json), [System.Text.UTF8Encoding]::new($false))
Move-Item -LiteralPath $taskTemporary -Destination $taskFile -Force
$taskControl | ConvertTo-Json -Compress
