param(
    [ValidateSet("Start", "CounterPilot", "NominalPilot", "HealthyQuota", "CapacityCheck", "StableFaults", "DoseCheck", "ConfirmDose", "Check", "Plan", "Continuation", "Resume", "Status", "Stop", "Verify", "Recover", "Finish")]
    [string]$Action = "Start",
    [string]$StudyPath,
    [string]$CheckPath,
    [string]$AdditionalCheckPath,
    [ValidateSet(1, 2)][int]$CollectionDay = 1,
    [string]$CalibrationStudyPath,
    [string]$CapacityStudyPath,
    [string]$DoseStudyPath,
    [ValidateSet(72, 102)][int]$WarmupSeconds = 102,
    [ValidateSet("bank-account", "bank-transfer")][string]$CheckTarget,
    [ValidateRange(20, 300)][int]$MaxMinutes = 270
)
$ErrorActionPreference = "Stop"
$taskRoot = Split-Path $PSScriptRoot -Parent
$taskPython = Join-Path $taskRoot "../tmp/ml_venv/Scripts/python.exe"
if (-not (Test-Path -LiteralPath $taskPython -PathType Leaf)) { throw "Projenin Python ortami bulunamadi." }

function Test-DockerEngine {
    $taskPriorPreference = $ErrorActionPreference
    try {
        $ErrorActionPreference = "Continue"
        & rtk proxy docker info --format '{{.ServerVersion}}' 2>$null | Out-Null
        return $LASTEXITCODE -eq 0
    } finally {
        $ErrorActionPreference = $taskPriorPreference
    }
}

$taskArguments = @($Action.ToLowerInvariant())
if ($Action -eq "CounterPilot") { $taskArguments = @("counter-pilot") }
if ($Action -eq "NominalPilot") { $taskArguments = @("nominal-pilot") }
$taskNewActions = @("Start", "CounterPilot", "NominalPilot")
if ($Action -in ($taskNewActions + "Plan")) {
    if (-not $CheckPath) { throw "Dogrulanmis on kosu icin -CheckPath gerekli." }
    $taskArguments += @("--check-study", (Resolve-Path -LiteralPath $CheckPath).Path)
    if ($AdditionalCheckPath) {
        $taskArguments += @("--check-study", (Resolve-Path -LiteralPath $AdditionalCheckPath).Path)
    } elseif ($Action -eq "NominalPilot") {
        throw "NominalPilot icin iki kabul edilmis on kosu gerekli."
    }
}
if ($Action -eq "HealthyQuota") {
    $taskArguments = @("healthy-quota", "--day", $CollectionDay)
    if ($CollectionDay -eq 2) {
        if (-not $CalibrationStudyPath) { throw "Ikinci gun icin tamamlanan birinci gunun paket yolu gerekli." }
        $taskArguments += @("--calibration-study", (Resolve-Path -LiteralPath $CalibrationStudyPath).Path)
    }
    $taskNewActions += "HealthyQuota"
}
if ($Action -eq "CapacityCheck") {
    $taskArguments = @("capacity-check")
    $taskNewActions += "CapacityCheck"
}
if ($Action -in @("StableFaults", "DoseCheck")) {
    if (-not $CapacityStudyPath) { throw "Tamamlanan kapasite paketinin yolu gerekli." }
    $taskMode = if ($Action -eq "DoseCheck") { "dose-check" } else { "stable-faults" }
    $taskArguments = @($taskMode, "--baseline-study", (Resolve-Path -LiteralPath $CapacityStudyPath).Path,
                      "--warmup-seconds", $WarmupSeconds)
    $taskNewActions += $Action
}
if ($Action -eq "ConfirmDose") {
    if (-not $DoseStudyPath) { throw "ConfirmDose icin tamamlanan doz pilotunun yolu gerekli." }
    $taskArguments = @("confirm-dose", "--dose-study", (Resolve-Path -LiteralPath $DoseStudyPath).Path)
    $taskNewActions += "ConfirmDose"
}
if ($Action -eq "Check" -and $CheckTarget) { $taskArguments += @("--target", $CheckTarget) }
if ($Action -notin ($taskNewActions + @("Check", "Plan"))) {
    if (-not $StudyPath) { throw "Bu islem icin -StudyPath gerekli." }
    $taskArguments += @("--study", (Resolve-Path -LiteralPath $StudyPath).Path)
}
if ($Action -in ($taskNewActions + @("Check", "Resume", "Recover")) -and -not (Test-DockerEngine)) {
    $taskDesktop = Join-Path $env:LOCALAPPDATA "Programs/DockerDesktop/Docker Desktop.exe"
    if (-not (Test-Path -LiteralPath $taskDesktop)) { throw "Docker Desktop'i acin ve motor hazir olunca tekrar calistirin." }
    Start-Process -FilePath $taskDesktop -WindowStyle Hidden
    $taskDeadline = [DateTime]::UtcNow.AddSeconds(120)
    while ([DateTime]::UtcNow -lt $taskDeadline -and -not (Test-DockerEngine)) { Start-Sleep -Seconds 3 }
    if (-not (Test-DockerEngine)) { throw "Docker motoru hazir olmadi. Docker Desktop durumunu inceleyin." }
}
if ($Action -in ($taskNewActions + @("Check", "Resume"))) { $taskArguments += @("--max-minutes", $MaxMinutes) }
Push-Location $taskRoot
try {
    $ErrorActionPreference = "Continue"
    & rtk proxy $taskPython -X utf8 scripts/cpu_study.py @taskArguments
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
