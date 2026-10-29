param([string[]]$RunPath = @(), [string]$PythonPath)
$ErrorActionPreference = "Stop"
$taskRoot = Split-Path $PSScriptRoot -Parent
if (-not $PythonPath) {
    $taskBundledPython = Join-Path $env:USERPROFILE ".cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe"
    if (Test-Path -LiteralPath $taskBundledPython) { $PythonPath = $taskBundledPython }
    else { $PythonPath = (Get-Command python -ErrorAction Stop).Source }
}
Push-Location $taskRoot
try {
    & rtk proxy $PythonPath -m unittest discover -s experiments/tests -v
    if ($LASTEXITCODE -ne 0) { throw "Veri hatti birim testleri basarisiz." }
    foreach ($taskRun in $RunPath) {
        & rtk proxy $PythonPath scripts/experiment.py validate --run $taskRun
        if ($LASTEXITCODE -ne 0) { throw "Oturum kalite/butunluk kontrolu basarisiz: $taskRun" }
    }
} finally { Pop-Location }
