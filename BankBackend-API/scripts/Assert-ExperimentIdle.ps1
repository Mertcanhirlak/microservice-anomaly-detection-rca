$taskExperimentRoot = Split-Path $PSScriptRoot -Parent
$taskExperimentLock = Join-Path $taskExperimentRoot "experiments/control/experiment.lock"
$taskFaultStudyLock = Join-Path $taskExperimentRoot "experiments/control/fault-study.lock"
if (Test-Path -LiteralPath $taskFaultStudyLock) {
    $taskBatchOwner = Get-Content -LiteralPath $taskFaultStudyLock -Raw | ConvertFrom-Json
    if ($taskBatchOwner.kind -eq "collection-campaign") {
        throw "Etkin veya yarim kalmis veri toplama paketi var. Collect-Data.ps1 -Action Status ile inceleyin; olu sahip icin -Action Recover kullanin. Kilidi elle silmeyin."
    }
    if ($taskBatchOwner.kind -eq "cpu-quota-study") {
        throw "Etkin veya yarim kalmis CPU paketi var. Collect-CpuStudy.ps1 -Action Status ile inceleyin; olu sahip icin -Action Recover kullanin. Kilidi elle silmeyin."
    }
    if ($taskBatchOwner.kind -eq "live-validation") {
        throw "Etkin veya yarim kalmis canli pilot var. Collect-LiveValidation.ps1 -Action Status ile inceleyin; olu sahip icin -Action Recover kullanin. Kilidi elle silmeyin."
    }
    throw "Etkin veya yarim kalmis ariza calismasi var. Yeni baslatma/test/elle ariza ayari yapilamaz. collection.json kaydini inceleyin; olu sahip icin scripts/fault_study.py recover komutunu kullanin."
}
if (Test-Path -LiteralPath $taskExperimentLock) {
    throw "Etkin veya yarim kalmis deney oturumu var. Deney bitmeden baslatma/test/elle ariza ayari yapilamaz. experiments/runs/ manifestini inceleyin; yarim oturum icin experiment.py recover komutunu kullanin."
}
