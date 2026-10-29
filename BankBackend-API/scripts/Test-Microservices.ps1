param([switch]$HttpOnly, [string]$PythonPath)
$ErrorActionPreference = "Stop"
& "$PSScriptRoot/Assert-ExperimentIdle.ps1"
$taskRoot = Split-Path $PSScriptRoot -Parent
$taskOutput = Join-Path (Split-Path $taskRoot -Parent) "validation/service-split"
[System.IO.Directory]::CreateDirectory($taskOutput) | Out-Null
Push-Location $taskRoot
$taskOldConnection = $env:BANK_TEST_CONNECTION
try {
    if (-not $HttpOnly) {
        $env:BANK_TEST_CONNECTION = "Host=127.0.0.1;Port=15434;Database=bank_accounts;Username=postgres;Password=services-local-only"
        & rtk proxy dotnet test BankBackend.Tests/BankBackend.Tests.csproj -c Release --logger "trx;LogFileName=service-split-tests.trx" --results-directory $taskOutput
        if ($LASTEXITCODE -ne 0) { throw "PostgreSQL testleri basarisiz." }
    }
    if (-not $PythonPath) {
        $taskBundledPython = Join-Path $env:USERPROFILE ".cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe"
        if (Test-Path -LiteralPath $taskBundledPython) { $PythonPath = $taskBundledPython }
        else { $PythonPath = (Get-Command python -ErrorAction Stop).Source }
    }
    & rtk proxy $PythonPath scripts/verify_microservices.py --output $taskOutput
    if ($LASTEXITCODE -ne 0) { throw "HTTP/telemetri kontrolleri basarisiz. acceptance.json dosyasini inceleyin." }
    & rtk proxy $PythonPath scripts/verify_service_split.py
    if ($LASTEXITCODE -ne 0) { throw "Servis ayrimi kontrolleri basarisiz. service-ownership-acceptance.json dosyasini inceleyin." }
} finally {
    $env:BANK_TEST_CONNECTION = $taskOldConnection
    Pop-Location
}
