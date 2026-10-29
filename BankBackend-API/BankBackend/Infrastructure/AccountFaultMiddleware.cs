using System.Text.Json;

namespace Bank.Infrastructure;

// The host mounts an out-of-band control directory; no fault-control HTTP API exists.
public sealed class AccountFaultMiddleware(RequestDelegate next, IConfiguration configuration)
{
    private sealed record Control(int DelayMs, bool Fail, DateTimeOffset ExpiresAtUtc);

    public async Task InvokeAsync(HttpContext context)
    {
        if (configuration.GetValue<bool>("FaultInjection:Enabled") &&
            context.Request.Path.Equals("/internal/transfers/execute", StringComparison.OrdinalIgnoreCase))
        {
            Control? control = null;
            try
            {
                var json = await File.ReadAllTextAsync(configuration["FaultInjection:ControlFile"]!, context.RequestAborted);
                control = JsonSerializer.Deserialize<Control>(json, new JsonSerializerOptions(JsonSerializerDefaults.Web));
            }
            catch (IOException) { }
            catch (JsonException) { }
            if (control is not null && control.ExpiresAtUtc > DateTimeOffset.UtcNow)
            {
                await Task.Delay(Math.Clamp(control.DelayMs, 0, 10000), context.RequestAborted);
                if (control.Fail)
                {
                    context.Response.StatusCode = 503;
                    await context.Response.WriteAsJsonAsync(new { error = "Account service unavailable." }, context.RequestAborted);
                    return;
                }
            }
        }
        await next(context);
    }
}
