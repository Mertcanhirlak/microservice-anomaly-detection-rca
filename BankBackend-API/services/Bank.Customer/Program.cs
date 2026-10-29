using System.IdentityModel.Tokens.Jwt;
using System.Security.Claims;
using System.Text;
using System.Text.RegularExpressions;
using Bank.Customer;
using Bank.Infrastructure;
using BankBackend.Interfaces;
using BankBackend.Services;
using Microsoft.IdentityModel.Tokens;
using Npgsql;
using StackExchange.Redis;

var builder = WebApplication.CreateBuilder(args);
builder.AddBankTelemetry("bank-customer");
builder.AddServiceAuthentication();
builder.AddServiceCalls();
builder.Services.AddSingleton(NpgsqlDataSource.Create(builder.Configuration.GetConnectionString("CustomerConnection")!));
builder.Services.AddScoped<CustomerStore>();
builder.Services.AddSingleton<IConnectionMultiplexer>(_ =>
{
    var options = ConfigurationOptions.Parse(builder.Configuration.GetConnectionString("RedisConnection")!);
    options.AbortOnConnectFail = false;
    return ConnectionMultiplexer.Connect(options);
});
builder.Services.AddSingleton<ICacheService, CacheService>();
var app = builder.Build();
app.UseBankTelemetry();
app.UseServiceBoundary();
app.Use(async (context, next) =>
{
    try { await next(context); }
    catch (PostgresException error) when (error.SqlState == PostgresErrorCodes.UniqueViolation)
    { context.Response.StatusCode = 409; await context.Response.WriteAsJsonAsync(new { error = "Bu kimlik numarası zaten kayıtlı." }); }
});
app.UseAuthentication();
app.Use(async (context, next) =>
{
    if (context.User.Identity?.IsAuthenticated == true && context.Request.Path.StartsWithSegments("/api") &&
        !context.Request.Path.StartsWithSegments("/api/Auth/giris"))
    {
        var actor = await context.RequestServices.GetRequiredService<CustomerStore>().FindAsync(context.User.ActorId(), context.RequestAborted);
        if (actor?.Profile.AktifMi != true) { context.Response.StatusCode = 403; return; }
        var identity = (ClaimsIdentity)context.User.Identity;
        foreach (var claim in identity.FindAll(ClaimTypes.Role).ToList()) identity.RemoveClaim(claim);
        identity.AddClaim(new Claim(ClaimTypes.Role, actor.Profile.Rol));
    }
    await next(context);
});
app.UseAuthorization();
app.UseMiddleware<ServiceFaultMiddleware>("bank-customer");
app.MapGet("/health", async (CustomerStore store, CancellationToken ct) => { await store.CountAsync(ct); return Results.Ok(new { service = "bank-customer" }); });
app.MapPost("/api/Auth/giris", async (LoginInput input, CustomerStore store, CancellationToken ct) =>
{
    if (string.IsNullOrEmpty(input.TcKimlikNo) || string.IsNullOrEmpty(input.Sifre)) return Results.BadRequest();
    var actor = (await store.QueryAsync("tc_kimlik_no=@tc AND aktif_mi", ct, ("tc", input.TcKimlikNo))).SingleOrDefault();
    if (actor is null || (actor.Password.Trim() != CustomerStore.Hash(input.Sifre) && actor.Password.Trim() != input.Sifre)) return Results.Unauthorized();
    var customer = actor.Profile;
    var claims = new[] { new Claim(JwtRegisteredClaimNames.Sub, customer.MusteriId.ToString()),
        new Claim(ClaimTypes.Role, customer.Rol), new Claim("AdSoyad", customer.Ad + " " + customer.Soyad) };
    var jwt = new JwtSecurityToken(builder.Configuration["JwtSettings:Issuer"], builder.Configuration["JwtSettings:Audience"], claims,
        expires: DateTime.UtcNow.AddMinutes(60), signingCredentials: new SigningCredentials(
            new SymmetricSecurityKey(Encoding.UTF8.GetBytes(builder.Configuration["JwtSettings:Secret"]!)), SecurityAlgorithms.HmacSha256));
    return Results.Ok(new { customer.MusteriId, customer.Ad, customer.Soyad, customer.Rol, token = new JwtSecurityTokenHandler().WriteToken(jwt), mesaj = "Login Successful" });
});
var api = app.MapGroup("/api/musteriler").RequireAuthorization("admin");
api.MapGet("", async (CustomerStore store, ICacheService cache, CancellationToken ct) =>
{
    var profiles = await cache.GetAsync<List<CustomerProfile>>("customer:active-list");
    if (profiles is null)
    {
        profiles = (await store.QueryAsync("aktif_mi", ct)).Select(row => row.Profile).ToList();
        await cache.SetAsync("customer:active-list", profiles, TimeSpan.FromSeconds(30));
    }
    return Results.Ok(profiles);
});
api.MapGet("/{id:int}", async (int id, CustomerStore store, CancellationToken ct) =>
    await store.FindAsync(id, ct) is { Profile.AktifMi: true } found ? Results.Ok(found.Profile) : Results.NotFound());
api.MapGet("/Ara", async (string? term, CustomerStore store, CancellationToken ct) =>
{
    var value = (term ?? "").Trim();
    return Results.Ok((await store.QueryAsync("aktif_mi AND (ad ILIKE @term OR soyad ILIKE @term OR tc_kimlik_no LIKE @term OR musteri_id::text=@id)", ct,
        ("term", "%" + value + "%"), ("id", value))).Select(row => row.Profile));
});
api.MapGet("/Istatistik", async (CustomerStore store, IHttpClientFactory clients, CancellationToken ct) =>
{
    var accounts = await clients.CreateClient("accounts").ReadAsync<AccountSummary>("internal/accounts/summary", ct);
    var risks = await clients.CreateClient("risk").ReadAsync<CountSummary>("internal/risk/summary", ct);
    return Results.Ok(new { toplamMusteri = await store.CountAsync(ct), toplamPara = accounts!.TotalBalance,
        toplamIslem = accounts.MovementCount, toplamRisk = risks!.Count });
});
static bool Valid(CustomerInput input, bool creating) => !string.IsNullOrWhiteSpace(input.Ad) && input.Ad.Length <= 50 &&
    !string.IsNullOrWhiteSpace(input.Soyad) && input.Soyad.Length <= 50 && Regex.IsMatch(input.TcKimlikNo ?? "", "^[0-9]{11}$") &&
    (!creating || !string.IsNullOrEmpty(input.Sifre)) && (input.Sifre is null || input.Sifre.Length <= 100) &&
    (input.Rol ?? "MUSTERI").ToUpperInvariant() is "MUSTERI" or "ADMIN" or "PATRON";
api.MapPost("", async (CustomerInput input, CustomerStore store, ICacheService cache, CancellationToken ct) =>
{
    if (!Valid(input, true)) return Results.BadRequest(new { error = "Müşteri bilgileri geçersiz." });
    var id = await store.CreateAsync(input, ct);
    await cache.RemoveAsync("customer:active-list");
    return Results.Created($"/api/musteriler/{id}", (await store.FindAsync(id, ct))!.Profile);
});
api.MapPut("/{id:int}", async (int id, CustomerInput input, CustomerStore store, ICacheService cache, CancellationToken ct) =>
{
    if (id != input.MusteriId || !Valid(input, false)) return Results.BadRequest();
    if (!await store.UpdateAsync(id, input, ct)) return Results.NotFound();
    await cache.RemoveAsync("customer:active-list"); return Results.NoContent();
});
api.MapPut("/{id:int}/Rol", async (int id, [Microsoft.AspNetCore.Mvc.FromBody] string role, CustomerStore store, ICacheService cache, CancellationToken ct) =>
{
    role = role.ToUpperInvariant();
    if (role is not ("MUSTERI" or "ADMIN" or "PATRON")) return Results.BadRequest();
    if (!await store.RoleAsync(id, role, ct)) return Results.NotFound();
    await cache.RemoveAsync("customer:active-list"); return Results.Ok(new { mesaj = "Rol güncellendi." });
});
api.MapDelete("/{id:int}", async (int id, HttpContext context, CustomerStore store, ICacheService cache, CancellationToken ct) =>
{
    if (id == context.User.ActorId()) return Results.Conflict(new { error = "Oturumunuzdaki kullanıcıyı pasifleştiremezsiniz." });
    if (!await store.DeactivateAsync(id, ct)) return Results.NotFound();
    await cache.RemoveAsync("customer:active-list"); return Results.NoContent();
});
app.MapGet("/internal/customers/{id:int}", async (int id, CustomerStore store, CancellationToken ct) =>
    await store.FindAsync(id, ct) is { } found ? Results.Ok(found.Summary) : Results.NotFound());
app.MapPost("/internal/customers/batch", async (CustomerBatch batch, CustomerStore store, CancellationToken ct) =>
    batch.Ids.Length > 500 ? Results.BadRequest() : Results.Ok((await store.QueryAsync("musteri_id=ANY(@ids)", ct, ("ids", batch.Ids))).Select(row => row.Summary)));
app.MapGet("/internal/customers/summary", async (CustomerStore store, CancellationToken ct) => Results.Ok(new CountSummary(await store.CountAsync(ct))));
app.Run();
