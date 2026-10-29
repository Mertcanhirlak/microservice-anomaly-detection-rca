using System.Text;
using Bank.Infrastructure;
using Npgsql;

namespace BankBackend.Services;

public sealed class RiskOutboxPublisher(IConfiguration configuration, IHttpClientFactory clients, ILogger<RiskOutboxPublisher> logger) : BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        await using var database = NpgsqlDataSource.Create(configuration.GetConnectionString("BankConnection")!);
        while (!stoppingToken.IsCancellationRequested)
        {
            var sent = false;
            try
            {
                await using var connection = await database.OpenConnectionAsync(stoppingToken);
                await using var transaction = await connection.BeginTransactionAsync(stoppingToken);
                await using var pending = new NpgsqlCommand("SELECT event_id,payload::text FROM risk_outbox WHERE delivered_at IS NULL AND next_attempt_at <= CURRENT_TIMESTAMP ORDER BY created_at LIMIT 1 FOR UPDATE SKIP LOCKED", connection, transaction);
                Guid? eventId = null; string? payload = null;
                await using (var reader = await pending.ExecuteReaderAsync(stoppingToken))
                    if (await reader.ReadAsync(stoppingToken)) { eventId = reader.GetGuid(0); payload = reader.GetString(1); }
                if (eventId.HasValue)
                {
                    try
                    {
                        using var span = ServiceTelemetry.Activities.StartActivity("accounts.publish-movement");
                        using var content = new StringContent(payload!, Encoding.UTF8, "application/json");
                        using var response = await clients.CreateClient("risk").PostAsync("internal/risk/events", content, stoppingToken);
                        sent = response.IsSuccessStatusCode;
                        if (!sent) { span?.SetStatus(System.Diagnostics.ActivityStatusCode.Error); logger.LogWarning("Risk event delivery returned {StatusCode}", (int)response.StatusCode); }
                    }
                    catch (HttpRequestException error) { logger.LogWarning(error, "Risk event delivery unavailable"); }
                    catch (OperationCanceledException) when (!stoppingToken.IsCancellationRequested) { logger.LogWarning("Risk event delivery timed out"); }
                    await using var update = new NpgsqlCommand(sent
                        ? "UPDATE risk_outbox SET delivered_at=CURRENT_TIMESTAMP,attempts=attempts+1 WHERE event_id=@id"
                        : "UPDATE risk_outbox SET attempts=attempts+1,next_attempt_at=CURRENT_TIMESTAMP + make_interval(secs => LEAST(30, attempts+1)) WHERE event_id=@id", connection, transaction);
                    update.Parameters.AddWithValue("id", eventId.Value);
                    await update.ExecuteNonQueryAsync(stoppingToken);
                }
                await transaction.CommitAsync(stoppingToken);
            }
            catch (OperationCanceledException) when (stoppingToken.IsCancellationRequested) { break; }
            catch (Exception error) { logger.LogWarning(error, "Risk outbox polling failed"); }
            if (!sent) await Task.Delay(1000, stoppingToken);
        }
    }
}
