param(
    [ValidateSet("Start", "Plan", "Run", "Status", "Stop", "Verify", "Recover", "Prepare")][string]$Action = "Start",
    [ValidateSet("pilot", "development", "healthy-train", "healthy-validation", "fault-development", "balanced-healthy", "balanced-pilot")][string]$Package = "development",
    [ValidateRange(1,30)][int]$CollectionDay = 1,
    [string]$CampaignPath,
    [int]$Repeats = 0,
    [Nullable[int]]$Seed,
    [int]$MaxSessions = 0,
    [int]$MaxMinutes = 240,
    [int]$MinFreeGiB = 10,
    [int]$MaxGrowthGiB = 8,
    [string]$PythonPath,
    [switch]$SkipPrepare
)
$ErrorActionPreference = "Stop"
$taskRoot = Split-Path $PSScriptRoot -Parent
if (-not $PythonPath) {
    $PythonPath = Join-Path $taskRoot "../tmp/ml_venv/Scripts/python.exe"
}
if (-not (Test-Path -LiteralPath $PythonPath)) { throw "Python ortami bulunamadi. -PythonPath ile kurulu Python yolunu verin." }
Push-Location $taskRoot
try {
    if ($Action -in @("Start", "Plan")) {
        $taskArguments = @("scripts/collection_campaign.py", "plan", "--profile", $Package,
            "--min-free-gib", $MinFreeGiB, "--max-growth-gib", $MaxGrowthGiB, "--collection-day", $CollectionDay)
        if ($Repeats -ne 0) { $taskArguments += @("--repeats", $Repeats) }
        if ($null -ne $Seed) { $taskArguments += @("--seed", $Seed) }
        $taskPlanOutput = & rtk proxy $PythonPath @taskArguments
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        $taskPlan = ($taskPlanOutput -join "`n") | ConvertFrom-Json
        $CampaignPath = $taskPlan.campaign_path
        Write-Output ($taskPlanOutput -join "`n")
        if ($Action -eq "Plan") { exit 0 }
    }
    if (-not $CampaignPath) { throw "Bu islem icin -CampaignPath gerekli." }
    $taskOperation = if ($Action -eq "Start") { "run" } else { $Action.ToLowerInvariant() }
    $taskArguments = @("scripts/collection_campaign.py", $taskOperation, "--campaign", $CampaignPath)
    if ($taskOperation -eq "run") {
        $taskArguments += @("--max-minutes", $MaxMinutes)
        if ($MaxSessions -ne 0) { $taskArguments += @("--max-sessions", $MaxSessions) }
        Write-Output "Kampanya: $CampaignPath"
        Write-Output "Duraklatmak icin ikinci terminalde ayni betigi -Action Stop -CampaignPath ile calistirin."
        Write-Output "Normal duraklatma mevcut oturum bittiginde uygulanir."
    }
    & rtk proxy $PythonPath @taskArguments
    $taskExitCode = $LASTEXITCODE
    if ($taskExitCode -eq 0 -and $taskOperation -eq "run" -and -not $SkipPrepare) {
        $taskStatusOutput = & rtk proxy $PythonPath scripts/collection_campaign.py status --campaign $CampaignPath
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        $taskState = ($taskStatusOutput -join "`n") | ConvertFrom-Json
        if ($taskState.status -eq "completed") {
            Write-Output "Toplama tamamlandi. Parquet, ozellik tablolari ve veri kalite raporu hazirlaniyor."
            & rtk proxy $PythonPath scripts/collection_campaign.py prepare --campaign $CampaignPath
            $taskExitCode = $LASTEXITCODE
        }
    }
} finally { Pop-Location }
exit $taskExitCode
