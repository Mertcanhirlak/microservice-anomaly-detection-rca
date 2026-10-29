using System.Net;
using System.Net.Http.Json;
using System.Security.Claims;
using System.Security.Cryptography;
using System.Text;
using Microsoft.AspNetCore.Authentication.JwtBearer;
using Microsoft.IdentityModel.Tokens;

namespace Bank.Infrastructure;

public sealed record CustomerSummary(int MusteriId, string Ad, string Soyad, string Rol, bool AktifMi);
public sealed record CustomerBatch(int[] Ids);
public sealed record AccountSummary(int AccountCount, decimal TotalBalance, int MovementCount);
public sealed record CountSummary(int Count);
public sealed record RiskDecision(bool Allowed, bool Suspicious, string RuleVersion);
public sealed record MovementEvent(Guid EventId, int MovementId, int? SenderAccountId, int? ReceiverAccountId,
    decimal Amount, DateTimeOffset OccurredAtUtc);
public sealed class DependencyException(int statusCode, string message) : Exception(message)
{
    public int StatusCode { get; } = statusCode;
}

public static class ServiceCalls
{
    public static void AddServiceCalls(this WebApplicationBuilder builder)
    {
        foreach (var (name, setting, fallback) in new[] {
            ("customers", "CustomerUrl", "http://bank-customer:8080/"),
            ("risk", "RiskUrl", "http://bank-risk:8080/"),
            ("accounts", "AccountUrl", "http://bank-account:8080/") })
            builder.Services.AddHttpClient(name, client =>
            {
                client.BaseAddress = new Uri(builder.Configuration["Services:" + setting] ?? fallback);
                client.Timeout = TimeSpan.FromSeconds(name == "accounts" ? 5 : 3);
                client.DefaultRequestHeaders.Add("X-Service-Key", builder.Configuration["Services:InternalKey"]!);
            }).ConfigurePrimaryHttpMessageHandler(() => new SocketsHttpHandler { AllowAutoRedirect = false });
        builder.Services.AddScoped<ServiceDirectory>();
    }

    public static void AddServiceAuthentication(this WebApplicationBuilder builder)
    {
        builder.Services.AddAuthentication(JwtBearerDefaults.AuthenticationScheme).AddJwtBearer(options =>
            options.TokenValidationParameters = new TokenValidationParameters
            {
                ValidateIssuer = true, ValidateAudience = true, ValidateLifetime = true, ValidateIssuerSigningKey = true,
                ValidIssuer = builder.Configuration["JwtSettings:Issuer"], ValidAudience = builder.Configuration["JwtSettings:Audience"],
                IssuerSigningKey = new SymmetricSecurityKey(Encoding.UTF8.GetBytes(builder.Configuration["JwtSettings:Secret"]!))
            });
        builder.Services.AddAuthorization(options => options.AddPolicy("admin", policy => policy.RequireRole("ADMIN", "PATRON")));
    }

    public static void UseServiceBoundary(this WebApplication app)
    {
        app.Use(async (context, next) =>
        {
            if (context.Request.Path.StartsWithSegments("/internal"))
            {
                var expected = app.Configuration["Services:InternalKey"] ?? "";
                var supplied = context.Request.Headers["X-Service-Key"].ToString();
                if (expected.Length < 32 || !CryptographicOperations.FixedTimeEquals(Encoding.UTF8.GetBytes(expected), Encoding.UTF8.GetBytes(supplied)))
                {
                    context.Response.StatusCode = 401;
                    return;
                }
            }
            try { await next(context); }
            catch (DependencyException error)
            {
                context.Response.StatusCode = error.StatusCode;
                await context.Response.WriteAsJsonAsync(new { error = error.Message });
            }
        });
    }

    public static async Task<T?> ReadAsync<T>(this HttpClient client, string path, CancellationToken cancellationToken)
    {
        try
        {
            using var response = await client.GetAsync(path, cancellationToken);
            if (response.StatusCode == HttpStatusCode.NotFound) return default;
            if (!response.IsSuccessStatusCode) throw new DependencyException(503, "Bağımlı servis isteği tamamlanamadı.");
            return await response.Content.ReadFromJsonAsync<T>(cancellationToken);
        }
        catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
        { throw new DependencyException(504, "Bağımlı servis yanıtı zaman aşımına uğradı."); }
        catch (HttpRequestException) { throw new DependencyException(503, "Bağımlı servise ulaşılamıyor."); }
    }

    public static async Task<T?> PostReadAsync<T>(this HttpClient client, string path, object value, CancellationToken cancellationToken)
    {
        try
        {
            using var response = await client.PostAsJsonAsync(path, value, cancellationToken);
            if (!response.IsSuccessStatusCode) throw new DependencyException(503, "Bağımlı servis isteği tamamlanamadı.");
            return await response.Content.ReadFromJsonAsync<T>(cancellationToken);
        }
        catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
        { throw new DependencyException(504, "Bağımlı servis yanıtı zaman aşımına uğradı."); }
        catch (HttpRequestException) { throw new DependencyException(503, "Bağımlı servise ulaşılamıyor."); }
    }

    public static int ActorId(this ClaimsPrincipal user) => int.TryParse(user.FindFirstValue(ClaimTypes.NameIdentifier), out var id) ? id : 0;
    public static bool IsAdmin(this CustomerSummary actor) => actor.Rol is "ADMIN" or "PATRON";
}

public sealed class ServiceDirectory(IHttpClientFactory clients)
{
    public Task<CustomerSummary?> FindAsync(int id, CancellationToken cancellationToken = default) =>
        clients.CreateClient("customers").ReadAsync<CustomerSummary>($"internal/customers/{id}", cancellationToken);

    public async Task<Dictionary<int, CustomerSummary>> BatchAsync(IEnumerable<int> ids, CancellationToken cancellationToken = default)
    {
        var distinct = ids.Distinct().ToArray();
        if (distinct.Length == 0) return [];
        var result = new List<CustomerSummary>();
        foreach (var batch in distinct.Chunk(500))
            result.AddRange(await clients.CreateClient("customers").PostReadAsync<List<CustomerSummary>>(
                "internal/customers/batch", new CustomerBatch(batch), cancellationToken) ?? []);
        return result.ToDictionary(customer => customer.MusteriId);
    }
}
