param([switch]$HttpOnly, [string]$OutputDirectory)

$ErrorActionPreference = "Stop"
$taskRepoRoot = Split-Path $PSScriptRoot -Parent
$taskReportDir = if ($OutputDirectory) { [IO.Path]::GetFullPath($OutputDirectory) }
    else { Join-Path (Split-Path $taskRepoRoot -Parent) "validation/baseline" }
$taskBaseUrl = "http://127.0.0.1:18080"
$taskChecks = [System.Collections.Generic.List[object]]::new()
$taskCreatedAccounts = [System.Collections.Generic.List[object]]::new()
$taskPassed = $false
$taskCleanup = "not_needed"
$taskFailure = $null
$taskTransferKey = $null

function Invoke-BaselineRequest {
    param([string]$Path, [string]$Method = "GET", $Body = $null, [string]$Token = "",
        [string]$OperationKey = "", [switch]$LegacyPending)
    $taskRequest = @{ Uri = "$taskBaseUrl$Path"; Method = $Method; UseBasicParsing = $true; TimeoutSec = 15; Headers = @{} }
    if ($Token) { $taskRequest.Headers.Authorization = "Bearer $Token" }
    if ($OperationKey) { $taskRequest.Headers["Idempotency-Key"] = $OperationKey }
    if ($LegacyPending) { $taskRequest.Headers["X-Transfer-Legacy-Pending"] = "1" }
    if ($null -ne $Body) {
        $taskRequest.ContentType = "application/json"
        $taskRequest.Body = ConvertTo-Json -InputObject $Body -Depth 8 -Compress
    }
    try {
        $taskResponse = Invoke-WebRequest @taskRequest
        $taskData = $null
        if ($taskResponse.Headers["Content-Type"] -match "json") {
            $taskData = $taskResponse.Content | ConvertFrom-Json
        }
        return [pscustomobject]@{ Status = [int]$taskResponse.StatusCode; Data = $taskData; Text = $taskResponse.Content }
    } catch {
        if ($null -eq $_.Exception.Response) { throw }
        return [pscustomobject]@{ Status = [int]$_.Exception.Response.StatusCode; Data = $null; Text = "" }
    }
}

function Assert-Baseline {
    param([string]$Name, [bool]$Condition)
    $taskChecks.Add([pscustomobject]@{ name = $Name; passed = $Condition })
    if (-not $Condition) { throw "Kontrol basarisiz: $Name" }
    Write-Host "PASS $Name"
}

function Get-RedisClientCount {
    $taskInfo = & rtk proxy docker compose -f compose.baseline.yml exec -T redis redis-cli INFO clients
    if ($LASTEXITCODE -ne 0) { throw "Redis baglantilari okunamadi." }
    $taskMatch = [regex]::Match(($taskInfo -join "`n"), "connected_clients:(\d+)")
    if (-not $taskMatch.Success) { throw "Redis istemci sayisi bulunamadi." }
    return [int]$taskMatch.Groups[1].Value
}

Push-Location $taskRepoRoot
try {
    New-Item -ItemType Directory -Force -Path $taskReportDir | Out-Null
    if (-not $HttpOnly) {
        $taskPreviousConnection = $env:BANK_TEST_CONNECTION
        try {
            # The test fixture creates and drops only GUID-named test schemas.
            $env:BANK_TEST_CONNECTION = "Host=127.0.0.1;Port=15433;Database=bank_db;Username=postgres;Password=baseline-local-only"
            & rtk proxy dotnet test BankBackend.Tests/BankBackend.Tests.csproj -c Release --logger "trx;LogFileName=baseline-tests.trx" --results-directory $taskReportDir --disable-build-servers --verbosity minimal
            Assert-Baseline "dotnet_unit_and_postgres_tests" ($LASTEXITCODE -eq 0)
        } finally {
            if ($null -eq $taskPreviousConnection) { Remove-Item Env:BANK_TEST_CONNECTION -ErrorAction SilentlyContinue }
            else { $env:BANK_TEST_CONNECTION = $taskPreviousConnection }
        }
    }

    foreach ($taskPath in @("/health", "/", "/dashboard.html", "/admin_dashboard.html", "/swagger/v1/swagger.json")) {
        $taskResponse = Invoke-BaselineRequest $taskPath
        Assert-Baseline "GET $taskPath" ($taskResponse.Status -eq 200)
        if ($taskPath -eq "/admin_dashboard.html") {
            Assert-Baseline "admin_uses_canonical_customer_routes" (-not $taskResponse.Text.Contains("/api/Musterilers"))
        }
    }

    $taskResponse = Invoke-BaselineRequest "/api/Hesaplars"
    Assert-Baseline "anonymous_account_request_rejected" ($taskResponse.Status -eq 401)
    $taskResponse = Invoke-BaselineRequest "/api/Auth/giris" "POST" @{ tcKimlikNo = "11111111111"; sifre = "wrong-password" }
    Assert-Baseline "wrong_password_rejected" ($taskResponse.Status -eq 401)

    $taskResponse = Invoke-BaselineRequest "/api/Auth/giris" "POST" @{ tcKimlikNo = "11111111111"; sifre = "12345" }
    Assert-Baseline "admin_login" ($taskResponse.Status -eq 200 -and $taskResponse.Data.rol -eq "ADMIN")
    $taskAdmin = $taskResponse.Data
    $taskToken = $taskAdmin.token
    $taskResponse = Invoke-BaselineRequest "/api/Auth/giris" "POST" @{ tcKimlikNo = "22222222222"; sifre = "12345" }
    Assert-Baseline "customer_login" ($taskResponse.Status -eq 200 -and $taskResponse.Data.rol -eq "MUSTERI")
    $taskCustomer = $taskResponse.Data

    foreach ($taskPath in @("/api/musteriler", "/api/musteriler/Istatistik", "/api/Hesaplars", "/api/IslemHareketleri/GunlukIslemHacmi", "/api/RiskMasasi")) {
        $taskResponse = Invoke-BaselineRequest -Path $taskPath -Token $taskToken
        Assert-Baseline "authenticated GET $taskPath" ($taskResponse.Status -eq 200)
    }

    # Use temporary, clearly identified accounts instead of modifying seed balances.
    foreach ($taskBalance in @(1000, 0)) {
        $taskAccountNo = "HSM" + [Guid]::NewGuid().ToString("N").Substring(0, 12)
        $taskOwner = if ($taskBalance -gt 0) { $taskCustomer } else { $taskAdmin }
        $taskResponse = Invoke-BaselineRequest -Path "/api/Hesaplars" -Method "POST" -Token $taskToken -Body @{
            musteriId = $taskOwner.musteriId; hesapNo = $taskAccountNo; bakiye = $taskBalance
        }
        Assert-Baseline "create_temporary_account_$taskBalance" ($taskResponse.Status -eq 201)
        if ($taskResponse.Data.hesapNo -ne $taskAccountNo -or $taskResponse.Data.hesapId -le 0) {
            throw "Gecici hesap kimligi dogrulanamadi."
        }
        $taskCreatedAccounts.Add([pscustomobject]@{ id = [int]$taskResponse.Data.hesapId; number = $taskAccountNo })
    }
    $taskSender = $taskCreatedAccounts[0].id
    $taskReceiver = $taskCreatedAccounts[1].id
    $taskDuplicate = Invoke-BaselineRequest "/api/Hesaplars" -Method "POST" -Token $taskCustomer.token -Body @{
        musteriId = $taskCustomer.musteriId; hesapNo = $taskCreatedAccounts[0].number; bakiye = 0
    }
    if ($taskDuplicate.Status -eq 201) {
        $taskCreatedAccounts.Add([pscustomobject]@{ id = [int]$taskDuplicate.Data.hesapId; number = $taskCreatedAccounts[0].number })
    }
    Assert-Baseline "duplicate_account_create_returns_conflict" ($taskDuplicate.Status -eq 409)
    $taskDuplicateUpdate = Invoke-BaselineRequest "/api/Hesaplars/$taskSender" -Method "PUT" -Token $taskToken -Body @{
        hesapId = $taskSender; musteriId = $taskCustomer.musteriId; hesapNo = $taskCreatedAccounts[1].number; bakiye = 1000
    }
    if ($taskDuplicateUpdate.Status -eq 204) { $taskCreatedAccounts[0].number = $taskCreatedAccounts[1].number }
    Assert-Baseline "duplicate_account_update_returns_conflict" ($taskDuplicateUpdate.Status -eq 409)
    $taskOwnRead = Invoke-BaselineRequest "/api/Hesaplars/$taskSender" -Token $taskCustomer.token
    Assert-Baseline "customer_reads_own_account_without_credentials" ($taskOwnRead.Status -eq 200 -and $taskOwnRead.Data.bakiye -eq 1000 -and
        $null -eq $taskOwnRead.Data.musteri.sifre)
    Assert-Baseline "customer_reads_own_history" ((Invoke-BaselineRequest "/api/IslemHareketleri/Musteri/$($taskCustomer.musteriId)" -Token $taskCustomer.token).Status -eq 200)
    Assert-Baseline "anonymous_history_rejected" ((Invoke-BaselineRequest "/api/IslemHareketleri/Musteri/$($taskCustomer.musteriId)").Status -eq 401)
    Assert-Baseline "customer_cannot_read_other_account" ((Invoke-BaselineRequest "/api/Hesaplars/$taskReceiver" -Token $taskCustomer.token).Status -eq 403)
    Assert-Baseline "customer_cannot_read_other_history" ((Invoke-BaselineRequest "/api/IslemHareketleri/Musteri/$($taskAdmin.musteriId)" -Token $taskCustomer.token).Status -eq 403)
    Assert-Baseline "customer_cannot_list_all_accounts" ((Invoke-BaselineRequest "/api/Hesaplars" -Token $taskCustomer.token).Status -eq 403)
    Assert-Baseline "customer_cannot_read_transaction_volume" ((Invoke-BaselineRequest "/api/IslemHareketleri/GunlukIslemHacmi" -Token $taskCustomer.token).Status -eq 403)
    Assert-Baseline "customer_cannot_change_role" ((Invoke-BaselineRequest "/api/musteriler/$($taskCustomer.musteriId)/Rol" -Method "PUT" -Token $taskCustomer.token -Body "MUSTERI").Status -eq 403)
    Assert-Baseline "customer_cannot_access_other_atm" ((Invoke-BaselineRequest "/api/Hesaplars/ParaYatir?hesapId=$taskReceiver&miktar=1" -Method "POST" -Token $taskCustomer.token).Status -eq 403)

    $taskOwnNumber = "HSM" + [Guid]::NewGuid().ToString("N").Substring(0, 12)
    $taskNewOwn = Invoke-BaselineRequest "/api/Hesaplars" -Method "POST" -Token $taskCustomer.token -Body @{
        musteriId = $taskCustomer.musteriId; hesapNo = $taskOwnNumber; bakiye = 0
    }
    if ($taskNewOwn.Status -eq 201 -and $taskNewOwn.Data.hesapNo -eq $taskOwnNumber -and $taskNewOwn.Data.hesapId -gt 0) {
        $taskCreatedAccounts.Add([pscustomobject]@{ id = [int]$taskNewOwn.Data.hesapId; number = $taskOwnNumber })
    }
    Assert-Baseline "customer_opens_own_zero_balance_account" ($taskCreatedAccounts.Count -eq 3 -and $taskNewOwn.Data.bakiye -eq 0)
    $taskNewOwnId = $taskNewOwn.Data.hesapId
    $taskDeposit = Invoke-BaselineRequest "/api/Hesaplars/ParaYatir?hesapId=$taskNewOwnId&miktar=10" -Method "POST" -Token $taskCustomer.token
    $taskWithdrawal = Invoke-BaselineRequest "/api/Hesaplars/ParaCek?hesapId=$taskNewOwnId&miktar=10" -Method "POST" -Token $taskCustomer.token
    Assert-Baseline "customer_can_use_own_atm" ($taskDeposit.Status -eq 200 -and $taskDeposit.Data.yeniBakiye -eq 10 -and
        $taskWithdrawal.Status -eq 200 -and $taskWithdrawal.Data.yeniBakiye -eq 0)

    $taskTransfer = @{
        gonderenId = $taskSender; aliciId = $taskReceiver; miktar = 123.45; aciklama = "Baseline HTTP verification"
    }
    Assert-Baseline "anonymous_transfer_rejected" ((Invoke-BaselineRequest "/api/Transfer/execute" -Method "POST" -Body $taskTransfer).Status -eq 401)
    $taskResponse = Invoke-BaselineRequest -Path "/api/Transfer/execute" -Method "POST" -Token $taskCustomer.token -Body $taskTransfer
    Assert-Baseline "successful_http_transfer" ($taskResponse.Status -eq 200)
    $taskSenderResponse = Invoke-BaselineRequest -Path "/api/Hesaplars/$taskSender" -Token $taskToken
    $taskReceiverResponse = Invoke-BaselineRequest -Path "/api/Hesaplars/$taskReceiver" -Token $taskToken
    Assert-Baseline "http_transfer_balances" ([decimal]$taskSenderResponse.Data.bakiye -eq 876.55 -and [decimal]$taskReceiverResponse.Data.bakiye -eq 123.45)

    $taskResponse = Invoke-BaselineRequest -Path "/api/Transfer/execute" -Method "POST" -Token $taskToken -Body @{
        gonderenId = $taskSender; aliciId = $taskReceiver; miktar = 2000; aciklama = "Insufficient funds check"
    }
    Assert-Baseline "insufficient_balance_http_rejected" ($taskResponse.Status -eq 400)
    $taskSenderResponse = Invoke-BaselineRequest -Path "/api/Hesaplars/$taskSender" -Token $taskToken
    $taskReceiverResponse = Invoke-BaselineRequest -Path "/api/Hesaplars/$taskReceiver" -Token $taskToken
    Assert-Baseline "rejected_transfer_preserves_balances" ([decimal]$taskSenderResponse.Data.bakiye -eq 876.55 -and [decimal]$taskReceiverResponse.Data.bakiye -eq 123.45)

    $taskResponse = Invoke-BaselineRequest -Path "/api/Transfer/execute" -Method "POST" -Token $taskCustomer.token -Body @{
        gonderenId = $taskReceiver; aliciId = $taskSender; miktar = 1; aciklama = "Baseline ownership verification"
    }
    Assert-Baseline "other_account_cannot_be_debited_by_customer" ($taskResponse.Status -eq 403)
    $taskOtherAccount = Invoke-BaselineRequest "/api/Hesaplars/$taskReceiver" -Token $taskToken
    Assert-Baseline "denied_account_actions_preserve_balance" ([decimal]$taskOtherAccount.Data.bakiye -eq 123.45)

    $taskTransferKey = [Guid]::NewGuid().ToString()
    $taskKeyedTransfer = @{gonderenId=$taskSender; aliciId=$taskNewOwnId; miktar=3.25; aciklama="Baseline idempotency check"}
    $taskLegacy = Invoke-BaselineRequest "/api/Transfer/execute" -Method "POST" -Token $taskCustomer.token -Body $taskKeyedTransfer -OperationKey $taskTransferKey -LegacyPending
    Assert-Baseline "unknown_legacy_transfer_does_not_execute" ($taskLegacy.Status -eq 412)
    $taskInvalidKey = Invoke-BaselineRequest "/api/Transfer/execute" -Method "POST" -Token $taskCustomer.token -Body $taskKeyedTransfer -OperationKey "invalid"
    Assert-Baseline "invalid_transfer_key_rejected" ($taskInvalidKey.Status -eq 400)
    $taskKeyedFirst = Invoke-BaselineRequest "/api/Transfer/execute" -Method "POST" -Token $taskCustomer.token -Body $taskKeyedTransfer -OperationKey $taskTransferKey
    $taskKeyedReplay = Invoke-BaselineRequest "/api/Transfer/execute" -Method "POST" -Token $taskCustomer.token -Body $taskKeyedTransfer -OperationKey $taskTransferKey
    Assert-Baseline "keyed_transfer_replays_original_balance" ($taskKeyedFirst.Status -eq 200 -and
        $taskKeyedReplay.Status -eq 200 -and [decimal]$taskKeyedReplay.Data.newBalance -eq 873.30)
    $taskLegacy = Invoke-BaselineRequest "/api/Transfer/execute" -Method "POST" -Token $taskCustomer.token -Body $taskKeyedTransfer -OperationKey $taskTransferKey -LegacyPending
    Assert-Baseline "known_legacy_transfer_replays_receipt" ($taskLegacy.Status -eq 200 -and [decimal]$taskLegacy.Data.newBalance -eq 873.30)
    $taskForeignKey = Invoke-BaselineRequest "/api/Transfer/execute" -Method "POST" -Token $taskToken -Body $taskKeyedTransfer -OperationKey $taskTransferKey
    Assert-Baseline "different_actor_cannot_replay_transfer" ($taskForeignKey.Status -eq 403)
    $taskKeyedTransfer.miktar = 1
    $taskConflict = Invoke-BaselineRequest "/api/Transfer/execute" -Method "POST" -Token $taskCustomer.token -Body $taskKeyedTransfer -OperationKey $taskTransferKey
    Assert-Baseline "changed_keyed_transfer_returns_conflict" ($taskConflict.Status -eq 409)
    $taskKeyedReceiver = Invoke-BaselineRequest "/api/Hesaplars/$taskNewOwnId" -Token $taskCustomer.token
    Assert-Baseline "only_one_keyed_transfer_is_credited" ([decimal]$taskKeyedReceiver.Data.bakiye -eq 3.25)

    $taskResponse = Invoke-BaselineRequest -Path "/api/Ai/analyze" -Method "POST" -Token $taskToken -Body @{ musteriId = $taskAdmin.musteriId; language = "tr" }
    Assert-Baseline "financial_advisor_demo_mode" ($taskResponse.Status -eq 200 -and $taskResponse.Data.baslik -match "Demo")

    $taskClientsBefore = Get-RedisClientCount
    1..5 | ForEach-Object {
        $taskResponse = Invoke-BaselineRequest -Path "/api/musteriler" -Token $taskToken
        if ($taskResponse.Status -ne 200) { throw "Redis okuma kontrolunde HTTP hatasi." }
    }
    $taskClientsAfter = Get-RedisClientCount
    Assert-Baseline "redis_connections_do_not_grow_per_request" ($taskClientsAfter -le $taskClientsBefore)
    $taskPassed = $true
} catch {
    $taskFailure = $_.Exception.Message
    Write-Host $taskFailure
} finally {
    if ($taskCreatedAccounts.Count -gt 0) {
        try {
            # Every predicate is restricted to accounts created by this invocation.
            $taskPredicates = @($taskCreatedAccounts | ForEach-Object { "(hesap_id = $($_.id) AND hesap_no = '$($_.number)')" }) -join " OR "
            $taskOwned = "SELECT hesap_id FROM hesaplar WHERE $taskPredicates"
            $taskReceiptCleanup = if ($taskTransferKey) { "DELETE FROM transfer_requests WHERE operation_id = '$taskTransferKey';" } else { "" }
            $taskSql = "BEGIN; $taskReceiptCleanup DELETE FROM risk_masasi WHERE hesap_id IN ($taskOwned); DELETE FROM islem_hareketleri WHERE gonderen_hesap_id IN ($taskOwned) OR alici_hesap_id IN ($taskOwned); DELETE FROM hesaplar WHERE $taskPredicates; COMMIT;"
            & rtk proxy docker compose -f compose.baseline.yml exec -T bank-db psql -v ON_ERROR_STOP=1 -U postgres -d bank_db -c $taskSql | Out-Null
            if ($LASTEXITCODE -ne 0) { throw "Gecici hesaplar temizlenemedi." }
            $taskCleanup = "passed"
        } catch {
            $taskCleanup = "failed"
            $taskPassed = $false
            $taskFailure = $_.Exception.Message
        }
    }
    [pscustomobject]@{
        checked_at_utc = [DateTime]::UtcNow.ToString("o")
        base_url = $taskBaseUrl
        passed = $taskPassed
        checks = @($taskChecks.ToArray())
        fixture_cleanup = $taskCleanup
        redis_clients_before = $taskClientsBefore
        redis_clients_after = $taskClientsAfter
        failure = $taskFailure
    } | ConvertTo-Json -Depth 8 | Set-Content -Encoding UTF8 (Join-Path $taskReportDir "http-checks.json")
    Pop-Location
}
if (-not $taskPassed) { exit 1 }
Write-Host "Tum baslangic kontrolleri gecti. Gecici hesaplar temizlendi."
