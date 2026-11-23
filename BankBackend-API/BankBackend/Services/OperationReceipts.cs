using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using BankBackend.Data;
using Microsoft.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore.Storage;

namespace BankBackend.Services;

internal sealed record OperationReceipt(int ActorId, string Fingerprint, string ResponseJson);

internal static class OperationReceipts
{
    public static string Fingerprint(string request) =>
        Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(request)));

    public static async Task<OperationReceipt?> LockAndFindAsync(BankDbContext database, IDbContextTransaction transaction,
        Guid operationId, CancellationToken cancellationToken)
    {
        // Lock equal keys before the first receipt exists.
        await database.Database.ExecuteSqlInterpolatedAsync(
            $"SELECT pg_advisory_xact_lock(hashtextextended({operationId.ToString()}, 0))", cancellationToken);
        await using var lookup = database.Database.GetDbConnection().CreateCommand();
        lookup.Transaction = transaction.GetDbTransaction();
        lookup.CommandText = "SELECT actor_id, fingerprint, response_json FROM transfer_requests WHERE operation_id = @id";
        var id = lookup.CreateParameter();
        id.ParameterName = "id";
        id.Value = operationId;
        lookup.Parameters.Add(id);
        await using var reader = await lookup.ExecuteReaderAsync(cancellationToken);
        return await reader.ReadAsync(cancellationToken)
            ? new OperationReceipt(reader.GetInt32(0), reader.GetString(1), reader.GetString(2))
            : null;
    }

    public static Task WriteAsync<T>(BankDbContext database, Guid operationId, int actorId, string fingerprint,
        T result, CancellationToken cancellationToken)
    {
        var json = JsonSerializer.Serialize(result);
        return database.Database.ExecuteSqlInterpolatedAsync(
            $"INSERT INTO transfer_requests (operation_id, actor_id, fingerprint, response_json) VALUES ({operationId}, {actorId}, {fingerprint}, CAST({json} AS jsonb))",
            cancellationToken);
    }

    public static async Task EnsureTableAsync(BankDbContext database)
    {
        var exists = await database.Database.SqlQueryRaw<bool>(
            """SELECT to_regclass('transfer_requests') IS NOT NULL AS "Value" """).SingleAsync();
        if (exists) return;

        await using var transaction = await database.Database.BeginTransactionAsync();
        await database.Database.ExecuteSqlRawAsync("SELECT pg_advisory_xact_lock(hashtextextended('bank-operation-receipts-schema', 0))");
        using var resource = typeof(OperationReceipts).Assembly.GetManifestResourceStream("BankBackend.Sql.operation_receipts.sql")
            ?? throw new InvalidOperationException("Operation receipt schema is missing.");
        using var reader = new StreamReader(resource);
        await database.Database.ExecuteSqlRawAsync(await reader.ReadToEndAsync());
        await transaction.CommitAsync();
    }
}
