param(
    [ValidateSet("Plan", "Run", "Validate", "Recover")][string]$Action = "Plan",
    [string]$Config = "experiments/configs/pilot-healthy.json",
    [string]$RunPath,
    [string]$PythonPath
)
$ErrorActionPreference = "Stop"
$taskRoot = Split-Path $PSScriptRoot -Parent
if (-not $PythonPath) {
    $taskBundledPython = Join-Path $env:USERPROFILE ".cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe"
    if (Test-Path -LiteralPath $taskBundledPython) { $PythonPath = $taskBundledPython }
    else { $PythonPath = (Get-Command python -ErrorAction Stop).Source }
}
Push-Location $taskRoot
try {
    if ($Action -in @("Plan", "Run")) {
        & rtk proxy $PythonPath scripts/experiment.py $Action.ToLowerInvariant() --config $Config
    } else {
        if (-not $RunPath) { throw "Validate/Recover icin -RunPath gerekli." }
        & rtk proxy $PythonPath scripts/experiment.py $Action.ToLowerInvariant() --run $RunPath
    }
    $taskExitCode = $LASTEXITCODE
} finally { Pop-Location }
exit $taskExitCode
