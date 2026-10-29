$taskExperimentRoot = Split-Path $PSScriptRoot -Parent
$taskExperimentLock = Join-Path $taskExperimentRoot "experiments/control/experiment.lock"
if (Test-Path -LiteralPath $taskExperimentLock) {
    throw "Etkin veya yarim kalmis deney oturumu var. Deney bitmeden baslatma/test/elle ariza ayari yapilamaz. experiments/runs/ manifestini inceleyin; yarim oturum icin experiment.py recover komutunu kullanin."
}
