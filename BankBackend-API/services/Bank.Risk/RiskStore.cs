using System.Globalization;
using System.Security.Cryptography;
using System.Text;
using Bank.Infrastructure;
using Npgsql;

namespace Bank.Risk;

public sealed record RiskProfile(int RiskId, int? HesapId, string? SupheliOlay, DateTime OlayTarihi);

public sealed class RiskStore(NpgsqlDataSource database)
{
    public async Task<int> CountAsync(CancellationToken ct)
    {
        await using var query = database.CreateCommand("SELECT COUNT(*)::integer FROM risk_masasi");
        return (int)(await query.ExecuteScalarAsync(ct))!;
    }

    public async Task<List<RiskProfile>> ListAsync(CancellationToken ct)
    {
        await using var query = database.CreateCommand("SELECT risk_id,hesap_id,supheli_olay,olay_tarihi FROM risk_masasi ORDER BY olay_tarihi DESC, risk_id DESC LIMIT 500");
        await using var reader = await query.ExecuteReaderAsync(ct);
        var rows = new List<RiskProfile>();
        while (await reader.ReadAsync(ct)) rows.Add(new RiskProfile(reader.GetInt32(0), reader.IsDBNull(1) ? null : reader.GetInt32(1),
            reader.IsDBNull(2) ? null : reader.GetString(2), reader.GetDateTime(3)));
        return rows;
    }

    public async Task<bool> ReceiveAsync(MovementEvent movement, CancellationToken ct)
    {
        // Canonical values make a replay independent of JSON property order/decimal spelling.
        var canonical = string.Join("|", movement.MovementId.ToString(CultureInfo.InvariantCulture),
            movement.SenderAccountId?.ToString(CultureInfo.InvariantCulture) ?? "", movement.ReceiverAccountId?.ToString(CultureInfo.InvariantCulture) ?? "",
            movement.Amount.ToString("G29", CultureInfo.InvariantCulture), movement.OccurredAtUtc.UtcTicks.ToString(CultureInfo.InvariantCulture));
        var fingerprint = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(canonical)));
        await using var connection = await database.OpenConnectionAsync(ct);
        await using var transaction = await connection.BeginTransactionAsync(ct);
        await using var insert = new NpgsqlCommand("INSERT INTO processed_events(event_id,fingerprint) VALUES(@id,@fingerprint) ON CONFLICT DO NOTHING RETURNING event_id", connection, transaction);
        insert.Parameters.AddWithValue("id", movement.EventId); insert.Parameters.AddWithValue("fingerprint", fingerprint);
        var created = await insert.ExecuteScalarAsync(ct) is Guid;
        if (!created)
        {
            await using var prior = new NpgsqlCommand("SELECT fingerprint FROM processed_events WHERE event_id=@id", connection, transaction);
            prior.Parameters.AddWithValue("id", movement.EventId);
            var same = (string?)await prior.ExecuteScalarAsync(ct) == fingerprint;
            await transaction.CommitAsync(ct);
            return same;
        }
        if (movement.Amount > 50000)
        {
            await using var alert = new NpgsqlCommand("INSERT INTO risk_masasi(hesap_id,supheli_olay,olay_tarihi,event_id) VALUES(@account,@reason,@time,@id)", connection, transaction);
            alert.Parameters.AddWithValue("account", (object?)movement.SenderAccountId ?? movement.ReceiverAccountId ?? (object)DBNull.Value);
            alert.Parameters.AddWithValue("reason", "High Amount Transfer: " + movement.Amount.ToString(CultureInfo.InvariantCulture));
            alert.Parameters.AddWithValue("time", movement.OccurredAtUtc.UtcDateTime);
            alert.Parameters.AddWithValue("id", movement.EventId);
            await alert.ExecuteNonQueryAsync(ct);
        }
        await transaction.CommitAsync(ct);
        return true;
    }
}
