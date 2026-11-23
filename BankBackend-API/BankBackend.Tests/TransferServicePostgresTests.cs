using BankBackend.Data;
using BankBackend.DTOs;
using BankBackend.Models;
using BankBackend.Services;
using Microsoft.EntityFrameworkCore;
using Npgsql;

namespace BankBackend.Tests;

// These checks use real PostgreSQL transactions; EF's in-memory provider cannot
// verify rollback, triggers or competing requests. Each test owns its own schema.
public sealed class PostgreSqlFactAttribute : FactAttribute
{
    public PostgreSqlFactAttribute()
    {
        if (string.IsNullOrWhiteSpace(Environment.GetEnvironmentVariable("BANK_TEST_CONNECTION")))
        {
            Skip = "Set BANK_TEST_CONNECTION to run PostgreSQL integration checks.";
        }
    }
}

public sealed class TransferServicePostgresTests
{
    [PostgreSqlFact]
    public async Task ReceiptOnlyTransferNeverCreatesAMovementAndCanReplayAReceipt()
    {
        await using var database = await TestDatabase.CreateAsync();
        var key = Guid.NewGuid();
        var request = database.Request(100m);

        async Task<TransferSonucDto> Execute(bool receiptOnly)
        {
            await using var context = database.CreateContext();
            return await new TransferService(context).ExecuteAsync(request, key, database.CustomerId, false,
                receiptOnly: receiptOnly);
        }

        Assert.Equal(412, (await Execute(true)).StatusCode);
        Assert.Equal((100000m, 0m, 0), await database.ReadStateAsync());
        Assert.Equal(0, await database.ReceiptCountAsync());
        var committed = await Execute(false);
        var replay = await Execute(true);
        Assert.True(replay.Basarili);
        Assert.Equal(committed.YeniBakiye, replay.YeniBakiye);
        Assert.Equal((99900m, 100m, 1), await database.ReadStateAsync());
        Assert.Equal(1, await database.ReceiptCountAsync());
    }

    [PostgreSqlFact]
    public async Task SuccessfulTransfer_ConservesTotalBalanceAndWritesOneMovement()
    {
        await using var database = await TestDatabase.CreateAsync();
        await using var context = database.CreateContext();

        var result = await new TransferService(context).ParaTransferiYapAsync(
            database.Request(125.25m));

        Assert.True(result.Basarili, result.Mesaj);
        var state = await database.ReadStateAsync();
        Assert.Equal(99874.75m, state.Sender);
        Assert.Equal(125.25m, state.Receiver);
        Assert.Equal(100000m, state.Sender + state.Receiver);
        Assert.Equal(1, state.Movements);
    }

    [PostgreSqlFact]
    public async Task InsufficientBalance_LeavesBothBalancesAndHistoryUnchanged()
    {
        await using var database = await TestDatabase.CreateAsync();
        await using var context = database.CreateContext();

        var result = await new TransferService(context).ParaTransferiYapAsync(
            database.Request(200000m));

        Assert.False(result.Basarili);
        var state = await database.ReadStateAsync();
        Assert.Equal(100000m, state.Sender);
        Assert.Equal(0m, state.Receiver);
        Assert.Equal(0, state.Movements);
    }

    [PostgreSqlFact]
    public async Task DatabaseWriteFailure_RollsBackBalancesAndHistory()
    {
        await using var database = await TestDatabase.CreateAsync();
        await using var context = database.CreateContext();
        await context.Database.ExecuteSqlRawAsync(
            "ALTER TABLE islem_hareketleri ADD CONSTRAINT reject_test_movement " +
            "CHECK (aciklama <> 'ROLLBACK_TEST')");
        var request = database.Request(100m);
        request.Aciklama = "ROLLBACK_TEST";

        var exception = await Assert.ThrowsAsync<DbUpdateException>(() =>
            new TransferService(context).ParaTransferiYapAsync(request));
        var postgres = Assert.IsType<PostgresException>(exception.InnerException);
        Assert.Equal(PostgresErrorCodes.CheckViolation, postgres.SqlState);
        Assert.Equal("reject_test_movement", postgres.ConstraintName);
        var state = await database.ReadStateAsync();
        Assert.Equal(100000m, state.Sender);
        Assert.Equal(0m, state.Receiver);
        Assert.Equal(0, state.Movements);
    }

    [PostgreSqlFact]
    public async Task LargeTransfer_CreatesRiskRecordInTheSameDatabase()
    {
        await using var database = await TestDatabase.CreateAsync();
        await using var context = database.CreateContext();

        var result = await new TransferService(context).ParaTransferiYapAsync(
            database.Request(60000m));

        Assert.True(result.Basarili, result.Mesaj);
        await using var verification = database.CreateContext();
        var risk = await verification.RiskMasasis.SingleAsync();
        Assert.Equal(database.SenderId, risk.HesapId);
        Assert.Contains("60000", risk.SupheliOlay);
        var state = await database.ReadStateAsync();
        Assert.Equal(40000m, state.Sender);
        Assert.Equal(60000m, state.Receiver);
        Assert.Equal(1, state.Movements);
    }

    [PostgreSqlFact]
    public async Task ConcurrentTransfers_ApplyEverySuccessfulDebitAndCreditExactlyOnce()
    {
        await using var database = await TestDatabase.CreateAsync();

        var results = await Task.WhenAll(Enumerable.Range(0, 20).Select(async _ =>
        {
            await using var context = database.CreateContext();
            return await new TransferService(context).ParaTransferiYapAsync(database.Request(100m));
        }));

        Assert.All(results, result => Assert.True(result.Basarili, result.Mesaj));
        var state = await database.ReadStateAsync();
        Assert.Equal(98000m, state.Sender);
        Assert.Equal(2000m, state.Receiver);
        Assert.Equal(20, state.Movements);
    }

    [PostgreSqlFact]
    public async Task OppositeDirectionTransfers_CompleteWithoutDeadlockOrLostUpdates()
    {
        await using var database = await TestDatabase.CreateAsync();
        await using (var setup = database.CreateContext())
        {
            var receiver = await setup.Hesaplars.FindAsync(database.ReceiverId);
            receiver!.Bakiye = 100000m;
            await setup.SaveChangesAsync();
        }

        var results = await Task.WhenAll(Enumerable.Range(0, 40).Select(async i =>
        {
            await using var context = database.CreateContext();
            var request = database.Request(100m);
            if (i % 2 == 1)
            {
                (request.GonderenId, request.AliciId) = (request.AliciId, request.GonderenId);
            }
            return await new TransferService(context).ParaTransferiYapAsync(request);
        }));

        Assert.All(results, result => Assert.True(result.Basarili, result.Mesaj));
        var state = await database.ReadStateAsync();
        Assert.Equal(100000m, state.Sender);
        Assert.Equal(100000m, state.Receiver);
        Assert.Equal(40, state.Movements);
    }

    [PostgreSqlFact]
    public async Task ConcurrentSameKey_WritesOnlyOneMovementAndReceipt()
    {
        await using var database = await TestDatabase.CreateAsync();
        var key = Guid.NewGuid();
        var results = await Task.WhenAll(Enumerable.Range(0, 12).Select(async _ =>
        {
            await using var context = database.CreateContext();
            return await new TransferService(context).ExecuteAsync(database.Request(100m), key, database.CustomerId, false);
        }));
        Assert.All(results, result => { Assert.True(result.Basarili); Assert.Equal(99900m, result.YeniBakiye); });
        var state = await database.ReadStateAsync();
        Assert.Equal((99900m, 100m, 1), state);
        Assert.Equal(1, await database.ReceiptCountAsync());
    }

    [PostgreSqlFact]
    public async Task SameKeyDifferentPayload_ReturnsConflictWithoutAnotherDebit()
    {
        await using var database = await TestDatabase.CreateAsync();
        var key = Guid.NewGuid();
        await using (var first = database.CreateContext())
            Assert.True((await new TransferService(first).ExecuteAsync(database.Request(100m), key, database.CustomerId, false)).Basarili);
        await using var second = database.CreateContext();
        var result = await new TransferService(second).ExecuteAsync(database.Request(101m), key, database.CustomerId, false);
        Assert.False(result.Basarili);
        Assert.Equal(409, result.StatusCode);
        Assert.Equal((99900m, 100m, 1), await database.ReadStateAsync());
    }

    [PostgreSqlFact]
    public async Task AnotherActorCannotReadOrReuseAReceipt()
    {
        await using var database = await TestDatabase.CreateAsync();
        var key = Guid.NewGuid();
        await using (var first = database.CreateContext())
            Assert.True((await new TransferService(first).ExecuteAsync(database.Request(100m), key, database.CustomerId, false)).Basarili);
        await using var second = database.CreateContext();
        var result = await new TransferService(second).ExecuteAsync(database.Request(100m), key, database.CustomerId + 100, true);
        Assert.Equal(403, result.StatusCode);
        Assert.Null(result.YeniBakiye);
        Assert.Equal((99900m, 100m, 1), await database.ReadStateAsync());
    }

    [PostgreSqlFact]
    public async Task CustomerCannotDebitAnAccountTheyDoNotOwn()
    {
        await using var database = await TestDatabase.CreateAsync();
        await using var context = database.CreateContext();
        var result = await new TransferService(context).ExecuteAsync(database.Request(100m), Guid.NewGuid(), database.CustomerId + 100, false);
        Assert.Equal(403, result.StatusCode);
        Assert.Equal((100000m, 0m, 0), await database.ReadStateAsync());
    }

    [PostgreSqlFact]
    public async Task FailedDatabaseWrite_DoesNotSaveAReceiptAndSameKeyCanBeRetried()
    {
        await using var database = await TestDatabase.CreateAsync();
        var key = Guid.NewGuid();
        var request = database.Request(100m);
        request.Aciklama = "ROLLBACK_TEST";
        await using (var setup = database.CreateContext())
            await setup.Database.ExecuteSqlRawAsync("ALTER TABLE islem_hareketleri ADD CONSTRAINT reject_test_movement CHECK (aciklama <> 'ROLLBACK_TEST')");
        await using (var failed = database.CreateContext())
            await Assert.ThrowsAsync<DbUpdateException>(() => new TransferService(failed).ExecuteAsync(request, key, database.CustomerId, false));
        Assert.Equal(0, await database.ReceiptCountAsync());
        Assert.Equal((100000m, 0m, 0), await database.ReadStateAsync());
        await using (var setup = database.CreateContext())
            await setup.Database.ExecuteSqlRawAsync("ALTER TABLE islem_hareketleri DROP CONSTRAINT reject_test_movement");
        await using var retry = database.CreateContext();
        Assert.True((await new TransferService(retry).ExecuteAsync(request, key, database.CustomerId, false)).Basarili);
        Assert.Equal((99900m, 100m, 1), await database.ReadStateAsync());
        Assert.Equal(1, await database.ReceiptCountAsync());
    }

    [PostgreSqlFact]
    public async Task FractionalCentAmount_IsRejectedBeforeAnyWrites()
    {
        await using var database = await TestDatabase.CreateAsync();
        await using var context = database.CreateContext();
        var result = await new TransferService(context).ExecuteAsync(database.Request(0.001m), Guid.NewGuid(), database.CustomerId, false);
        Assert.Equal(400, result.StatusCode);
        Assert.Equal((100000m, 0m, 0), await database.ReadStateAsync());
        Assert.Equal(0, await database.ReceiptCountAsync());
    }

    [PostgreSqlFact]
    public async Task BusinessRejection_IsReplayedEvenAfterBalanceChanges()
    {
        await using var database = await TestDatabase.CreateAsync();
        var key = Guid.NewGuid();
        await using (var first = database.CreateContext())
            Assert.Equal(400, (await new TransferService(first).ExecuteAsync(database.Request(200000m), key, database.CustomerId, false)).StatusCode);
        await using (var setup = database.CreateContext())
            await setup.Database.ExecuteSqlRawAsync("UPDATE hesaplar SET bakiye = 300000");
        await using var retry = database.CreateContext();
        Assert.Equal(400, (await new TransferService(retry).ExecuteAsync(database.Request(200000m), key, database.CustomerId, false)).StatusCode);
        Assert.Equal((300000m, 300000m, 0), await database.ReadStateAsync());
        Assert.Equal(1, await database.ReceiptCountAsync());
    }

    [PostgreSqlFact]
    public async Task DisabledAccount_IsRejected()
    {
        await using var database = await TestDatabase.CreateAsync();
        await using var context = database.CreateContext();
        await context.Database.ExecuteSqlInterpolatedAsync($"UPDATE hesaplar SET aktif_mi = false WHERE hesap_id = {database.ReceiverId}");
        Assert.Equal(400, (await new TransferService(context).ExecuteAsync(database.Request(100m), Guid.NewGuid(), database.CustomerId, false)).StatusCode);
        Assert.Equal((100000m, 0m, 0), await database.ReadStateAsync());
    }

    [PostgreSqlFact]
    public async Task CommittedTransferAndReplay_ProduceOneOutboxEvent()
    {
        await using var database = await TestDatabase.CreateAsync();
        await database.InstallOutboxAsync();
        var key = Guid.NewGuid();
        for (var replay = 0; replay < 2; replay++)
        {
            await using var context = database.CreateAccountContext();
            Assert.True((await new TransferService(context).ExecuteAsync(database.Request(60000m), key, database.CustomerId, false)).Basarili);
        }
        await using var verification = database.CreateContext();
        Assert.Equal(1, await verification.Database.SqlQueryRaw<int>("SELECT COUNT(*)::integer AS \"Value\" FROM risk_outbox").SingleAsync());
        Assert.Equal(60000m, await verification.Database.SqlQueryRaw<decimal>("SELECT (payload->>'amount')::numeric AS \"Value\" FROM risk_outbox").SingleAsync());
        Assert.Equal(0, await verification.RiskMasasis.CountAsync());
        Assert.Equal((40000m, 60000m, 1), await database.ReadStateAsync());
    }

    [PostgreSqlFact]
    public async Task RolledBackTransfer_DoesNotLeaveAnOutboxEvent()
    {
        await using var database = await TestDatabase.CreateAsync();
        await database.InstallOutboxAsync();
        await using var context = database.CreateAccountContext();
        // The AFTER INSERT event is produced before this explicit outer transaction rollback.
        await using (var transaction = await context.Database.BeginTransactionAsync())
        {
            context.IslemHareketleris.Add(new IslemHareketleri { GonderenHesapId = database.SenderId, AliciHesapId = database.ReceiverId, Miktar = 60000m });
            await context.SaveChangesAsync();
            Assert.Equal(1, await context.Database.SqlQueryRaw<int>("SELECT COUNT(*)::integer AS \"Value\" FROM risk_outbox").SingleAsync());
            await transaction.RollbackAsync();
        }
        await using var verification = database.CreateContext();
        Assert.Equal(0, await verification.Database.SqlQueryRaw<int>("SELECT COUNT(*)::integer AS \"Value\" FROM risk_outbox").SingleAsync());
        Assert.Equal((100000m, 0m, 0), await database.ReadStateAsync());
    }

    [PostgreSqlFact]
    public async Task ConcurrentAtmAndTransfer_PreserveEveryWriteAndProduceMatchingEvents()
    {
        await using var database = await TestDatabase.CreateAsync();
        await database.InstallOutboxAsync();
        // The ATM path does not consult the directory once the caller is authorized.
        var operations = Enumerable.Range(0, 20).Select(async index =>
        {
            await using var context = database.CreateAccountContext();
            if (index % 2 == 0)
                return (await new TransferService(context).ExecuteAsync(database.Request(100m), Guid.NewGuid(), database.CustomerId, false)).Basarili;
            return (await new AtmService(context).ExecuteAsync(database.SenderId, 10m, false, null, 0)).StatusCode == 200;
        });
        Assert.All(await Task.WhenAll(operations), value => Assert.True(value));
        Assert.Equal((99100m, 1000m, 20), await database.ReadStateAsync());
        await using var verification = database.CreateContext();
        Assert.Equal(20, await verification.Database.SqlQueryRaw<int>("SELECT COUNT(*)::integer AS \"Value\" FROM risk_outbox").SingleAsync());
    }

    [PostgreSqlFact]
    public async Task ConcurrentAtmRetriesInBothModes_WriteOnceAndReplayTheCommittedBalance()
    {
        foreach (var separated in new[] { false, true })
        {
            await using var database = await TestDatabase.CreateAsync();
            var depositKey = Guid.NewGuid();
            var withdrawalKey = Guid.NewGuid();

            async Task<AtmResult> Execute(decimal amount, bool withdrawal, Guid key, int? actor = null)
            {
                await using var context = separated ? database.CreateAccountContext() : database.CreateContext();
                return await new AtmService(context).ExecuteAsync(database.SenderId, amount, withdrawal, key,
                    actor ?? database.CustomerId);
            }

            var deposits = await Task.WhenAll(Enumerable.Range(0, 8).Select(_ => Execute(20m, false, depositKey)));
            Assert.All(deposits, result => Assert.Equal(new AtmResult(200, 100020m), result));
            var withdrawals = await Task.WhenAll(Enumerable.Range(0, 8).Select(_ => Execute(7m, true, withdrawalKey)));
            Assert.All(withdrawals, result => Assert.Equal(new AtmResult(200, 100013m), result));
            Assert.Equal(new AtmResult(200, 100020m), await Execute(20.00m, false, depositKey));
            Assert.Equal(409, (await Execute(21m, false, depositKey)).StatusCode);
            Assert.Equal(409, (await Execute(20m, true, depositKey)).StatusCode);
            Assert.Equal(403, (await Execute(20m, false, depositKey, database.CustomerId + 1)).StatusCode);
            Assert.Equal((100013m, 0m, 2), await database.ReadStateAsync());
            Assert.Equal(2, await database.ReceiptCountAsync());
        }
    }

    [PostgreSqlFact]
    public async Task AtmReceiptAndMovementRollBackTogetherAndTheKeyCanBeRetried()
    {
        await using var database = await TestDatabase.CreateAsync();
        var key = Guid.NewGuid();
        await using (var setup = database.CreateContext())
            await setup.Database.ExecuteSqlRawAsync("ALTER TABLE transfer_requests ADD CONSTRAINT reject_test_receipt CHECK (false)");

        await using (var attempt = database.CreateContext())
            await Assert.ThrowsAsync<PostgresException>(() =>
                new AtmService(attempt).ExecuteAsync(database.SenderId, 25m, false, key, database.CustomerId));

        Assert.Equal((100000m, 0m, 0), await database.ReadStateAsync());
        Assert.Equal(0, await database.ReceiptCountAsync());
        await using (var recovery = database.CreateContext())
            await recovery.Database.ExecuteSqlRawAsync("ALTER TABLE transfer_requests DROP CONSTRAINT reject_test_receipt");

        await using var retry = database.CreateContext();
        Assert.Equal(new AtmResult(200, 100025m),
            await new AtmService(retry).ExecuteAsync(database.SenderId, 25m, false, key, database.CustomerId));
        Assert.Equal((100025m, 0m, 1), await database.ReadStateAsync());
        Assert.Equal(1, await database.ReceiptCountAsync());
    }

    [PostgreSqlFact]
    public async Task ConcurrentLegacyAtmOperationsWithDifferentKeys_PreserveEveryWrite()
    {
        await using var database = await TestDatabase.CreateAsync();
        var results = await Task.WhenAll(Enumerable.Range(0, 12).Select(async _ =>
        {
            await using var context = database.CreateContext();
            return await new AtmService(context).ExecuteAsync(database.SenderId, 1m, false, Guid.NewGuid(), database.CustomerId);
        }));
        Assert.All(results, result => Assert.Equal(200, result.StatusCode));
        Assert.Equal((100012m, 0m, 12), await database.ReadStateAsync());
        Assert.Equal(12, await database.ReceiptCountAsync());
    }

    private sealed class TestDatabase : IAsyncDisposable
    {
        private readonly string _adminConnection;
        private readonly string _connection;
        private readonly string _schema;

        public int SenderId { get; private set; }
        public int CustomerId { get; private set; }
        public int ReceiverId { get; private set; }

        private TestDatabase(string connection)
        {
            _adminConnection = connection;
            _schema = "baseline_test_" + Guid.NewGuid().ToString("N");
            _connection = new NpgsqlConnectionStringBuilder(connection)
            {
                SearchPath = _schema,
                Pooling = false
            }.ConnectionString;
        }

        public static async Task<TestDatabase> CreateAsync()
        {
            // Match Program.cs while the baseline schema uses timestamp without time zone.
            AppContext.SetSwitch("Npgsql.EnableLegacyTimestampBehavior", true);
            var database = new TestDatabase(Environment.GetEnvironmentVariable("BANK_TEST_CONNECTION")!);
            await using var connection = new NpgsqlConnection(database._adminConnection);
            await connection.OpenAsync();
            await using var command = new NpgsqlCommand($"CREATE SCHEMA \"{database._schema}\"", connection);
            await command.ExecuteNonQueryAsync();
            try
            {
                await using var context = database.CreateContext();
                await context.Database.ExecuteSqlRawAsync(
                    await File.ReadAllTextAsync(Path.Combine(AppContext.BaseDirectory, "Sql", "schema.sql")));
                await context.Database.ExecuteSqlRawAsync(
                    await File.ReadAllTextAsync(Path.Combine(AppContext.BaseDirectory, "Sql", "functions.sql")));
                await context.Database.ExecuteSqlRawAsync(
                    await File.ReadAllTextAsync(Path.Combine(AppContext.BaseDirectory, "Sql", "receipts.sql")));
                var customer = new Musteriler
                {
                    Ad = "Baseline", Soyad = "Test", TcKimlikNo = "70000000001", Sifre = "test-only"
                };
                context.Musterilers.Add(customer);
                await context.SaveChangesAsync();
                database.CustomerId = customer.MusteriId;
                var sender = new Hesaplar { MusteriId = customer.MusteriId, HesapNo = "TEST-SENDER", Bakiye = 100000m };
                var receiver = new Hesaplar { MusteriId = customer.MusteriId, HesapNo = "TEST-RECEIVER", Bakiye = 0m };
                context.Hesaplars.AddRange(sender, receiver);
                await context.SaveChangesAsync();
                database.SenderId = sender.HesapId;
                database.ReceiverId = receiver.HesapId;
                return database;
            }
            catch
            {
                await database.DisposeAsync();
                throw;
            }
        }

        public BankDbContext CreateContext() => new(new DbContextOptionsBuilder<BankDbContext>()
            .UseNpgsql(_connection).Options);

        public AccountDbContext CreateAccountContext() => new(new DbContextOptionsBuilder<BankDbContext>()
            .UseNpgsql(_connection).Options);

        public async Task InstallOutboxAsync()
        {
            await using var context = CreateContext();
            await context.Database.ExecuteSqlRawAsync("DROP TRIGGER IF EXISTS trg_SupheliIslem ON islem_hareketleri");
            await context.Database.ExecuteSqlRawAsync(await File.ReadAllTextAsync(Path.Combine(AppContext.BaseDirectory, "Sql", "outbox.sql")));
        }

        public TransferDto Request(decimal amount) => new()
        {
            GonderenId = SenderId, AliciId = ReceiverId, Miktar = amount, Aciklama = "Baseline transfer"
        };

        public async Task<int> ReceiptCountAsync()
        {
            await using var context = CreateContext();
            return await context.Database.SqlQueryRaw<int>("SELECT COUNT(*)::integer AS \"Value\" FROM transfer_requests").SingleAsync();
        }

        public async Task<(decimal Sender, decimal Receiver, int Movements)> ReadStateAsync()
        {
            await using var context = CreateContext();
            var accounts = await context.Hesaplars.AsNoTracking().ToDictionaryAsync(x => x.HesapId);
            return (accounts[SenderId].Bakiye!.Value, accounts[ReceiverId].Bakiye!.Value,
                await context.IslemHareketleris.CountAsync());
        }

        public async ValueTask DisposeAsync()
        {
            await using var connection = new NpgsqlConnection(_adminConnection);
            await connection.OpenAsync();
            await using var command = new NpgsqlCommand($"DROP SCHEMA IF EXISTS \"{_schema}\" CASCADE", connection);
            await command.ExecuteNonQueryAsync();
        }
    }
}
