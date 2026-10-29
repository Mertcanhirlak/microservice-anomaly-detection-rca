using Bank.Infrastructure;

var builder = WebApplication.CreateBuilder(args);
builder.AddBankTelemetry("bank-gateway");
builder.Services.AddReverseProxy().LoadFromConfig(builder.Configuration.GetSection("ReverseProxy"));
var app = builder.Build();
app.UseBankTelemetry();
// Block before proxy selection, including the legacy fallback cluster.
app.Use(async (context, next) =>
{
    if (context.Request.Path.StartsWithSegments("/internal"))
    {
        context.Response.StatusCode = 404;
        return;
    }
    await next(context);
});
app.MapGet("/health", () => Results.Ok(new { status = "ready", service = "bank-gateway" }));
app.UseMiddleware<ServiceFaultMiddleware>("bank-gateway");
app.MapReverseProxy();
app.Run();
