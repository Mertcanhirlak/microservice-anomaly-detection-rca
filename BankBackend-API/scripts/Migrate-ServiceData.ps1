param([string]$EvidenceDirectory)
$ErrorActionPreference = "Stop"
& "$PSScriptRoot/Assert-ExperimentIdle.ps1"
$taskRoot = Split-Path $PSScriptRoot -Parent
$taskOldEncoding = $OutputEncoding
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$taskHasRtk = [bool](Get-Command rtk -ErrorAction SilentlyContinue)
function Invoke-Docker([string[]]$DockerArgs) {
    if ($taskHasRtk) { & rtk proxy docker @DockerArgs } else { & docker @DockerArgs }
}
function Invoke-BankSql([string]$Service, [string]$Database, [string]$Sql) {
    $taskLines = if ($taskHasRtk) {
        $Sql | & rtk proxy docker compose -f compose.microservices.yml exec -T $Service psql -U postgres -d $Database -X -v ON_ERROR_STOP=1 -q -t -A
    } else {
        $Sql | & docker compose -f compose.microservices.yml exec -T $Service psql -U postgres -d $Database -X -v ON_ERROR_STOP=1 -q -t -A
    }
    if ($LASTEXITCODE -ne 0) { throw "$Service SQL adimi basarisiz." }
    return ($taskLines -join "`n").Trim()
}
Push-Location $taskRoot
try {
    $taskMarker = Invoke-BankSql "account-db" "bank_accounts" "SELECT COALESCE(to_regclass('public.service_split_migrations')::text,'');"
    if ($taskMarker) {
        $taskDone = Invoke-BankSql "account-db" "bank_accounts" "SELECT COUNT(*) FROM service_split_migrations WHERE version=2;"
        if ($taskDone -eq "1") {
            foreach ($taskTarget in @(@("customer-db","bank_customers"),@("risk-db","bank_risk"))) {
                if ((Invoke-BankSql $taskTarget[0] $taskTarget[1] "SELECT COUNT(*) FROM service_split_migrations WHERE version=2;") -ne "1") {
                    throw "Veri hacimleri arasinda gecis surumu uyusmuyor. Yedekten kurtarma gerekiyor; eski veriler yeniden uygulanmadi."
                }
            }
            Write-Host "Veri ayrimi v2 zaten tamamlanmis; yeniden ice aktarilmadi."
            return
        }
    }
    Invoke-Docker @("compose", "-f", "compose.microservices.yml", "stop", "bank-gateway", "bank-transfer", "bank-account", "bank-customer", "bank-risk")
    if ($LASTEXITCODE -ne 0) { throw "Yazar servisler durdurulamadi." }
    $taskEvidence = if ($EvidenceDirectory) { [System.IO.Path]::GetFullPath($EvidenceDirectory) } else { Join-Path (Split-Path $taskRoot -Parent) "validation/service-split" }
    $taskBackups = Join-Path $taskEvidence "backups"
    [System.IO.Directory]::CreateDirectory($taskBackups) | Out-Null
    $taskStamp = [DateTime]::UtcNow.ToString("yyyyMMdd-HHmmss")
    Invoke-Docker @("compose", "-f", "compose.microservices.yml", "exec", "-T", "account-db", "pg_dump", "-U", "postgres", "-d", "bank_accounts", "-Fc", "-f", "/tmp/before-service-split.dump")
    if ($LASTEXITCODE -ne 0) { throw "Gecis oncesi yedek alinamadi." }
    $taskContainer = (Invoke-Docker @("compose", "-f", "compose.microservices.yml", "ps", "-q", "account-db")).Trim()
    $taskBackup = Join-Path $taskBackups ("account-before-v2-" + $taskStamp + ".dump")
    Invoke-Docker @("cp", ($taskContainer + ":/tmp/before-service-split.dump"), $taskBackup)
    if ($LASTEXITCODE -ne 0) { throw "Yedek yerel klasore kopyalanamadi." }
    $taskSourceCustomers = Invoke-BankSql "account-db" "bank_accounts" "SELECT COALESCE(to_regclass('public.musteriler')::text,'');"
    $taskCustomerCount = 0; $taskRiskCount = 0
    if ($taskSourceCustomers) {
        $taskCustomers = Invoke-BankSql "account-db" "bank_accounts" "SELECT COALESCE(json_agg(row_to_json(m)), '[]'::json) FROM musteriler m;"
        $taskCustomerRows = ConvertFrom-Json -InputObject $taskCustomers
        $taskCustomerCount = $taskCustomerRows.Count
        $taskEscaped = $taskCustomers.Replace("'", "''")
        Invoke-BankSql "customer-db" "bank_customers" @"
INSERT INTO musteriler(musteri_id,ad,soyad,tc_kimlik_no,sifre,rol,kayit_tarihi)
SELECT musteri_id,ad,soyad,tc_kimlik_no,sifre,COALESCE(rol,'MUSTERI'),kayit_tarihi
FROM json_populate_recordset(NULL::musteriler, '$taskEscaped'::json)
ON CONFLICT(musteri_id) DO UPDATE SET ad=EXCLUDED.ad,soyad=EXCLUDED.soyad,tc_kimlik_no=EXCLUDED.tc_kimlik_no,sifre=EXCLUDED.sifre,rol=EXCLUDED.rol,kayit_tarihi=EXCLUDED.kayit_tarihi;
"@ | Out-Null
        if ((Invoke-BankSql "customer-db" "bank_customers" "SELECT COUNT(*) FROM musteriler;") -ne [string]$taskCustomerCount) { throw "Musteri satir sayisi dogrulanamadi." }
    } else {
        Invoke-BankSql "customer-db" "bank_customers" (Get-Content -Raw -Encoding UTF8 "infrastructure/sql/customer/02-demo-seed.sql") | Out-Null
        $taskCustomerCount = 3
    }
    $taskSourceRisk = Invoke-BankSql "account-db" "bank_accounts" "SELECT COALESCE(to_regclass('public.risk_masasi')::text,'');"
    if ($taskSourceRisk) {
        $taskRisks = Invoke-BankSql "account-db" "bank_accounts" "SELECT COALESCE(json_agg(row_to_json(r)), '[]'::json) FROM risk_masasi r;"
        $taskRiskRows = ConvertFrom-Json -InputObject $taskRisks
        $taskRiskCount = $taskRiskRows.Count
        $taskEscaped = $taskRisks.Replace("'", "''")
        Invoke-BankSql "risk-db" "bank_risk" @"
INSERT INTO risk_masasi(risk_id,hesap_id,supheli_olay,olay_tarihi)
SELECT risk_id,hesap_id,supheli_olay,olay_tarihi FROM json_populate_recordset(NULL::risk_masasi, '$taskEscaped'::json)
ON CONFLICT(risk_id) DO NOTHING;
"@ | Out-Null
        if ((Invoke-BankSql "risk-db" "bank_risk" "SELECT COUNT(*) FROM risk_masasi;") -ne [string]$taskRiskCount) { throw "Risk satir sayisi dogrulanamadi." }
    }
    foreach ($taskTarget in @(@("customer-db","bank_customers","musteriler","musteri_id"),@("risk-db","bank_risk","risk_masasi","risk_id"))) {
        $taskTable = $taskTarget[2]; $taskId = $taskTarget[3]
        Invoke-BankSql $taskTarget[0] $taskTarget[1] "SELECT setval(pg_get_serial_sequence('$taskTable','$taskId'),GREATEST(COALESCE((SELECT MAX($taskId) FROM $taskTable),0)+1,1),false); INSERT INTO service_split_migrations(version) VALUES(2) ON CONFLICT DO NOTHING;" | Out-Null
    }
    Invoke-Docker @("compose", "-f", "compose.microservices.yml", "exec", "-T", "account-db", "psql", "-U", "postgres", "-d", "bank_accounts", "-X", "-v", "ON_ERROR_STOP=1", "-f", "/migrations/05-account-split.sql")
    if ($LASTEXITCODE -ne 0) { throw "Hesap semasi ayrilamadi. Yedek: $taskBackup" }
    @{ version=2; completedAtUtc=[DateTime]::UtcNow.ToString("o"); backup=$taskBackup; customers=$taskCustomerCount; risks=$taskRiskCount; legacyTables="legacy_archive" } |
        ConvertTo-Json | Set-Content -Encoding UTF8 (Join-Path $taskEvidence "migration.json")
    Write-Host "Musteri ve risk verileri ayrildi. Yedek: $taskBackup"
} finally { $OutputEncoding = $taskOldEncoding; Pop-Location }
