param(
    [ValidateSet("Start", "Check", "Resume", "Status", "Stop", "Verify", "Recover")]
    [string]$Action = "Start",
    [string]$StudyPath
)
$ErrorActionPreference = "Stop"
$taskRoot = Split-Path $PSScriptRoot -Parent
$taskPython = Join-Path $taskRoot "../tmp/ml_venv/Scripts/python.exe"
if (-not (Test-Path -LiteralPath $taskPython -PathType Leaf)) { throw "Projenin tmp/ml_venv Python ortami bulunamadi." }

function Invoke-Pilot {
    $taskSavedPreference = $ErrorActionPreference
    try {
        $ErrorActionPreference = "Continue"
        & rtk proxy $taskPython -X utf8 scripts/matched_pilot.py @args
        if ($LASTEXITCODE -ne 0) { throw "Deney komutu durdu. Kayit ve kilit durumunu yukaridaki ciktiyla inceleyin." }
    } finally {
        $ErrorActionPreference = $taskSavedPreference
    }
}

function Test-DockerEngine {
    $taskSavedPreference = $ErrorActionPreference
    try {
        $ErrorActionPreference = "Continue"
        & rtk proxy docker info --format '{{.ServerVersion}}' 2>$null | Out-Null
        return $LASTEXITCODE -eq 0
    } finally {
        $ErrorActionPreference = $taskSavedPreference
    }
}

Push-Location $taskRoot
try {
    if ($Action -notin @("Start", "Check")) {
        if (-not $StudyPath) { throw "Bu islem icin -StudyPath gerekli." }
        $StudyPath = (Resolve-Path -LiteralPath $StudyPath).Path
        $taskPlan = Get-Content -LiteralPath (Join-Path $StudyPath "pilot.json") -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($taskPlan.profile -ne "r2-followup") { throw "Bir r2 takip paketi secin." }
    }
    if ($Action -in @("Status", "Stop", "Verify", "Recover")) {
        Invoke-Pilot $Action.ToLowerInvariant() --pilot $StudyPath
        return
    }

    & "$PSScriptRoot/Assert-ExperimentIdle.ps1"
    if ($Action -eq "Resume") {
        $taskState = (Invoke-Pilot status --pilot $StudyPath) -join [Environment]::NewLine | ConvertFrom-Json
        if ($taskState.status -ne "paused") { throw "Yalniz temiz duraklamis paket devam edebilir." }
    }
    if (-not (Test-DockerEngine)) {
        $taskDesktop = Join-Path $env:LOCALAPPDATA "Programs/DockerDesktop/Docker Desktop.exe"
        if (-not (Test-Path -LiteralPath $taskDesktop)) { throw "Docker Desktop'i acin ve motor hazir olunca tekrar calistirin." }
        Start-Process -FilePath $taskDesktop -WindowStyle Hidden
        $taskDeadline = [DateTime]::UtcNow.AddSeconds(120)
        while ([DateTime]::UtcNow -lt $taskDeadline -and -not (Test-DockerEngine)) { Start-Sleep -Seconds 3 }
        if (-not (Test-DockerEngine)) { throw "Docker motoru hazir olmadi. Docker Desktop hata ekranini inceleyin." }
    }
    # Start the existing containers with their recorded images and volumes.
    $taskSavedPreference = $ErrorActionPreference
    try {
        $ErrorActionPreference = "Continue"
        & rtk proxy docker compose -f compose.microservices.yml start
        if ($LASTEXITCODE -ne 0) { throw "Mevcut Docker konteynerleri baslatilamadi." }
    } finally {
        $ErrorActionPreference = $taskSavedPreference
    }

    if ($Action -in @("Start", "Check")) {
        $taskPlan = (Invoke-Pilot plan --followup) -join [Environment]::NewLine | ConvertFrom-Json
        $StudyPath = $taskPlan.pilot
    }
    Write-Host "Paket: $StudyPath"
    $taskRun = @("run", "--pilot", $StudyPath)
    if ($Action -eq "Check") { $taskRun += "--check-only" }
    Invoke-Pilot @taskRun
    $taskState = (Invoke-Pilot status --pilot $StudyPath) -join [Environment]::NewLine | ConvertFrom-Json
    if ($taskState.status -eq "completed") {
        Invoke-Pilot prepare --pilot $StudyPath
        $taskName = Split-Path $StudyPath -Leaf
        $taskOutput = Join-Path $taskRoot "models/runs/$taskName-evaluation"
        Invoke-Pilot score --pilot $StudyPath --output $taskOutput
        Write-Host "Hazir. Paket: $StudyPath"
        Write-Host "Model degerlendirmesi: $taskOutput"
    } elseif ($taskState.status -eq "paused") {
        Write-Host "Temiz duraklama ($($taskState.pause_reason)). Devam icin -Action Resume -StudyPath ile bu klasoru verin."
    } else {
        throw "Beklenmeyen paket durumu: $($taskState.status)"
    }
} finally {
    Pop-Location
}
