using System.Text.Json;
using Bank.Infrastructure;
using Microsoft.AspNetCore.Http;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.Logging.Abstractions;

namespace BankBackend.Tests;

public class ServiceFaultMiddlewareTests
{
    [Theory]
    [InlineData("bank-gateway", "/api/Hesaplars/1")]
    [InlineData("bank-transfer", "/api/Transfer/execute")]
    [InlineData("bank-account", "/internal/transfers/execute")]
    [InlineData("bank-customer", "/internal/customers/2/active")]
    [InlineData("bank-risk", "/internal/risk/evaluate")]
    public async Task LiveLeaseAppliesOnlyToSelectedService(string service, string path)
    {
        Assert.False(await Invoke(service, path));
    }

    [Theory]
    [InlineData("expired")]
    [InlineData("future")]
    [InlineData("dead-heartbeat")]
    [InlineData("oversized-window")]
    [InlineData("unknown-scope")]
    [InlineData("health")]
    [InlineData("different-route")]
    public async Task InactiveOrOutOfScopeControlAllowsRequest(string condition)
    {
        Assert.True(await Invoke("bank-transfer", condition == "health" ? "/health" :
            condition == "different-route" ? "/api/Other" : "/api/Transfer/execute", condition));
    }

    private static async Task<bool> Invoke(string service, string path, string condition = "active")
    {
        var directory = Path.Combine(Path.GetTempPath(), "bank-fault-unit-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(directory);
        var file = Path.Combine(directory, service.Replace("bank-", "") + "-fault.json");
        try
        {
            var now = DateTimeOffset.UtcNow;
            File.WriteAllText(file, JsonSerializer.Serialize(new
            {
                fail = true, delayMs = 0,
                startsAtUtc = condition == "future" ? now.AddMinutes(1) : now.AddSeconds(-5),
                expiresAtUtc = condition == "expired" ? now.AddSeconds(-1) :
                    condition == "oversized-window" ? now.AddMinutes(4) : now.AddMinutes(1),
                validUntilUtc = condition == "dead-heartbeat" ? now.AddSeconds(-1) : now.AddSeconds(15),
                scope = condition == "unknown-scope" ? "all" : "business"
            }));
            var config = new ConfigurationBuilder().AddInMemoryCollection(new Dictionary<string, string?>
            {
                ["FaultInjection:Enabled"] = "true", ["FaultInjection:Directory"] = directory
            }).Build();
            bool called = false;
            var middleware = new ServiceFaultMiddleware(_ => { called = true; return Task.CompletedTask; },
                config, NullLogger<ServiceFaultMiddleware>.Instance, service);
            var context = new DefaultHttpContext();
            context.Request.Path = path;
            context.Response.Body = new MemoryStream();
            await middleware.InvokeAsync(context);
            Assert.Equal(called ? 200 : 503, context.Response.StatusCode);
            return called;
        }
        finally
        {
            File.Delete(file);
            Directory.Delete(directory); // Only the explicitly created, empty directory.
        }
    }
}
