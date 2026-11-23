using System.Diagnostics;
using System.Net;
using System.Net.Http.Headers;
using System.Text;
using Bank.Infrastructure;
using BankBackend.DTOs;
using Microsoft.AspNetCore.Authentication.JwtBearer;
using Microsoft.IdentityModel.Tokens;

var builder = WebApplication.CreateBuilder(args);
builder.AddBankTelemetry("bank-transfer");
builder.AddServiceCalls();
builder.Services.AddAuthentication(JwtBearerDefaults.AuthenticationScheme).AddJwtBearer(options =>
{
    options.TokenValidationParameters = new TokenValidationParameters
    {
        ValidateIssuer = true, ValidateAudience = true, ValidateLifetime = true, ValidateIssuerSigningKey = true,
        ValidIssuer = builder.Configuration["JwtSettings:Issuer"],
        ValidAudience = builder.Configuration["JwtSettings:Audience"],
        IssuerSigningKey = new SymmetricSecurityKey(Encoding.UTF8.GetBytes(builder.Configuration["JwtSettings:Secret"]!))
    };
});
builder.Services.AddAuthorization();
var app = builder.Build();
const string transferHandlerEntered = "bank.transfer.handler_entered";
app.UseBankTelemetry();
app.Use(async (context, next) =>
{
    var serverActivity = Activity.Current;
    await next(context);
    if (context.Response.StatusCode == 503 &&
        string.Equals(context.Request.Path.Value, "/api/Transfer/execute", StringComparison.OrdinalIgnoreCase))
    {
        serverActivity?.SetTag("bank.transfer.response_stage",
            context.Items.ContainsKey(transferHandlerEntered) ? "handler" : "before_handler");
    }
});
app.UseServiceBoundary();
app.UseAuthentication();
app.UseAuthorization();
app.UseMiddleware<ServiceFaultMiddleware>("bank-transfer");
app.MapGet("/health", () => Results.Ok(new { status = "ready", service = "bank-transfer" }));
app.MapPost("/api/Transfer/execute", async (TransferDto transfer, HttpContext context,
    IHttpClientFactory clients, ILoggerFactory loggerFactory) =>
{
    context.Items[transferHandlerEntered] = true;
    if (!Guid.TryParse(context.Request.Headers["Idempotency-Key"], out var key) || key == Guid.Empty)
        return Results.BadRequest(new { error = "A GUID Idempotency-Key is required." });
    context.Response.Headers["Idempotency-Key"] = key.ToString();
    if (transfer.GonderenId <= 0 || transfer.AliciId <= 0 || transfer.GonderenId == transfer.AliciId ||
        transfer.Miktar <= 0 || transfer.Miktar >= 1000000 || decimal.Round(transfer.Miktar, 2) != transfer.Miktar ||
        transfer.Aciklama?.Length > 100)
        return Results.BadRequest(new { error = "Invalid sender, receiver, amount or description." });

    using var activity = ServiceTelemetry.Activities.StartActivity("transfer.execute");
    using var request = new HttpRequestMessage(HttpMethod.Post, "internal/transfers/execute");
    request.Headers.Authorization = AuthenticationHeaderValue.Parse(context.Request.Headers.Authorization.ToString());
    request.Headers.Add("Idempotency-Key", key.ToString());
    request.Content = JsonContent.Create(transfer);
    try
    {
        var actor = await context.RequestServices.GetRequiredService<ServiceDirectory>().FindAsync(context.User.ActorId(), context.RequestAborted);
        if (actor?.AktifMi != true) return Results.Json(new { error = "Aktif müşteri bulunamadı." }, statusCode: 403);
        var decision = await clients.CreateClient("risk").PostReadAsync<RiskDecision>("internal/risk/evaluate", transfer, context.RequestAborted);
        if (decision?.Allowed != true) return Results.Json(new { error = "Transfer risk politikası tarafından reddedildi." }, statusCode: 422);
        using var response = await clients.CreateClient("accounts").SendAsync(request, context.RequestAborted);
        var body = await response.Content.ReadAsStringAsync(context.RequestAborted);
        if (response.StatusCode >= HttpStatusCode.InternalServerError) activity?.SetStatus(ActivityStatusCode.Error);
        return Results.Content(body, "application/json", statusCode: (int)response.StatusCode);
    }
    catch (OperationCanceledException) when (!context.RequestAborted.IsCancellationRequested)
    {
        activity?.SetStatus(ActivityStatusCode.Error, "dependency timeout");
        return Results.Json(new { error = "Account response timed out. Retry the SAME request with the SAME Idempotency-Key." }, statusCode: 504);
    }
    catch (HttpRequestException exception)
    {
        activity?.SetStatus(ActivityStatusCode.Error, "dependency unavailable");
        loggerFactory.CreateLogger("AccountClient").LogWarning(exception, "Account dependency unavailable");
        return Results.Json(new { error = "Account service unavailable. Retain the Idempotency-Key." }, statusCode: 503);
    }
}).RequireAuthorization();
app.Run();
