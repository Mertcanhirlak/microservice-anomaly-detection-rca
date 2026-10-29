using Bank.Infrastructure;
using Bank.Risk;
using BankBackend.DTOs;
using Npgsql;

var builder = WebApplication.CreateBuilder(args);
builder.AddBankTelemetry("bank-risk");
builder.AddServiceAuthentication();
builder.AddServiceCalls();
builder.Services.AddSingleton(NpgsqlDataSource.Create(builder.Configuration.GetConnectionString("RiskConnection")!));
builder.Services.AddScoped<RiskStore>();
var app = builder.Build();
app.UseBankTelemetry();
app.UseServiceBoundary();
app.UseAuthentication();
app.Use(async (context, next) =>
{
    if (context.Request.Path.StartsWithSegments("/api") && context.User.Identity?.IsAuthenticated == true)
    {
        var actor = await context.RequestServices.GetRequiredService<ServiceDirectory>().FindAsync(context.User.ActorId(), context.RequestAborted);
        if (actor?.AktifMi != true || !actor.IsAdmin()) { context.Response.StatusCode = 403; return; }
    }
    await next(context);
});
app.UseAuthorization();
app.UseMiddleware<ServiceFaultMiddleware>("bank-risk");
app.MapGet("/health", async (RiskStore store, CancellationToken ct) => { await store.CountAsync(ct); return Results.Ok(new { service = "bank-risk" }); });
app.MapPost("/internal/risk/evaluate", (TransferDto transfer) => Results.Ok(new RiskDecision(
    transfer.Miktar > 0 && transfer.Miktar <= builder.Configuration.GetValue<decimal?>("RiskPolicy:MaximumTransfer")!.GetValueOrDefault(999999.99m),
    transfer.Miktar > 50000, "amount-v1")));
app.MapPost("/internal/risk/events", async (MovementEvent movement, RiskStore store, CancellationToken ct) =>
{
    if (movement.EventId == Guid.Empty || movement.MovementId <= 0 || movement.Amount <= 0 ||
        decimal.Round(movement.Amount, 2) != movement.Amount || movement.OccurredAtUtc == default ||
        (movement.SenderAccountId is null && movement.ReceiverAccountId is null)) return Results.BadRequest();
    return await store.ReceiveAsync(movement, ct) ? Results.NoContent() : Results.Conflict(new { error = "Olay kimliği farklı içerikle kullanılamaz." });
});
app.MapGet("/internal/risk/summary", async (RiskStore store, CancellationToken ct) => Results.Ok(new CountSummary(await store.CountAsync(ct))));
app.MapGet("/api/RiskMasasi", async (RiskStore store, CancellationToken ct) => Results.Ok(await store.ListAsync(ct))).RequireAuthorization("admin");
app.MapGet("/api/RiskMasasi/istatistikler", async (RiskStore store, IHttpClientFactory clients, CancellationToken ct) =>
{
    var accounts = await clients.CreateClient("accounts").ReadAsync<AccountSummary>("internal/accounts/summary", ct);
    var customers = await clients.CreateClient("customers").ReadAsync<CountSummary>("internal/customers/summary", ct);
    return Results.Ok(new { data = new { musteriSayisi = customers!.Count, toplamMevduat = accounts!.TotalBalance,
        islemSayisi = accounts.MovementCount, hesaplanmaTarihi = DateTime.UtcNow }, kaynak = "Servis özetleri" });
}).RequireAuthorization("admin");
app.Run();
