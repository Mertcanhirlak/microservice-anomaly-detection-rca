using System.Text.Json;

namespace Bank.Infrastructure;

// Control and receipts are out-of-band files, never span attributes or model metrics.
public sealed class ServiceFaultMiddleware(RequestDelegate next, IConfiguration configuration,
    ILogger<ServiceFaultMiddleware> logger, string serviceName)
{
    private sealed record Control(int DelayMs, bool Fail, DateTimeOffset ExpiresAtUtc,
        DateTimeOffset? StartsAtUtc = null, DateTimeOffset? ValidUntilUtc = null,
        string? LeaseId = null, string Scope = "transfer");
    private readonly object gate = new();
    private string? lease;
    private DateTimeOffset first, last, written;
    private long hits;
    private bool pending;

    private bool Matches(PathString path, string scope)
    {
        if (path == "/health" || scope is not ("transfer" or "business")) return false;
        var value = path.Value ?? "";
        bool Prefix(string prefix) => path.StartsWithSegments(prefix, StringComparison.OrdinalIgnoreCase);
        return serviceName switch
        {
            "bank-account" => value.Equals("/internal/transfers/execute", StringComparison.OrdinalIgnoreCase) ||
                (scope == "business" && (Prefix("/api/Hesaplars") || Prefix("/api/IslemHareketleri"))),
            "bank-transfer" => value.Equals("/api/Transfer/execute", StringComparison.OrdinalIgnoreCase),
            "bank-customer" => Prefix("/internal/customers") || (scope == "business" && (Prefix("/api/musteriler") || Prefix("/api/Auth"))),
            "bank-risk" => value.Equals("/internal/risk/evaluate", StringComparison.OrdinalIgnoreCase) ||
                (scope == "business" && value.Equals("/internal/risk/events", StringComparison.OrdinalIgnoreCase)),
            "bank-gateway" => Prefix("/api"),
            _ => false
        };
    }

    private void Receipt(string? currentLease, DateTimeOffset now, bool applied)
    {
        if (!Guid.TryParse(currentLease, out _)) return;
        lock (gate)
        {
            if (lease != currentLease) { lease = currentLease; hits = 0; first = now; written = DateTimeOffset.MinValue; }
            if (applied) { hits++; last = now; pending = true; }
            if (!pending || (applied && now - written < TimeSpan.FromSeconds(1))) return;
            var directory = configuration["FaultInjection:ReceiptDirectory"];
            if (string.IsNullOrEmpty(directory)) return;
            try
            {
                var destination = Path.Combine(directory, serviceName + ".json");
                var temporary = destination + ".tmp";
                File.WriteAllText(temporary, JsonSerializer.Serialize(new
                {
                    leaseId = lease, service = serviceName, firstAppliedAtUtc = first,
                    lastAppliedAtUtc = last, hitCount = hits, recordedAtUtc = now
                }));
                File.Move(temporary, destination, true);
                written = now; pending = false;
            }
            catch (IOException error) { logger.LogWarning(error, "Experiment receipt could not be saved"); }
        }
    }

    public async Task InvokeAsync(HttpContext context)
    {
        if (!configuration.GetValue<bool>("FaultInjection:Enabled") || context.Request.Path == "/health")
        { await next(context); return; }
        Control? control = null;
        try
        {
            var directory = configuration["FaultInjection:Directory"] ?? "/experiment-control";
            var file = Path.Combine(directory, serviceName.Replace("bank-", "") + "-fault.json");
            control = JsonSerializer.Deserialize<Control>(await File.ReadAllTextAsync(file, context.RequestAborted),
                new JsonSerializerOptions(JsonSerializerDefaults.Web));
        }
        catch (IOException) { }
        catch (JsonException) { }
        var now = DateTimeOffset.UtcNow;
        var active = control is not null && control.ExpiresAtUtc > now &&
            (!control.StartsAtUtc.HasValue || control.StartsAtUtc <= now) &&
            (!control.ValidUntilUtc.HasValue || control.ValidUntilUtc > now) &&
            (control.StartsAtUtc.HasValue ? control.ExpiresAtUtc - control.StartsAtUtc <= TimeSpan.FromSeconds(180)
                : control.ExpiresAtUtc - now <= TimeSpan.FromSeconds(180)) && Matches(context.Request.Path, control.Scope);
        if (active && (control!.DelayMs > 0 || control.Fail))
        {
            Receipt(control.LeaseId, now, true);
            await Task.Delay(Math.Clamp(control.DelayMs, 0, 10000), context.RequestAborted);
            if (control.Fail)
            {
                context.Response.StatusCode = 503;
                await context.Response.WriteAsJsonAsync(new { error = "Service unavailable." }, context.RequestAborted);
                return;
            }
        }
        else if (lease is not null) Receipt(lease, now, false);
        await next(context);
    }
}
