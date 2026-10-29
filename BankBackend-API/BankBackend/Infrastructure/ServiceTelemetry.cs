using System.Diagnostics;
using System.Diagnostics.Metrics;
using Microsoft.AspNetCore.Routing;
using OpenTelemetry.Exporter;
using OpenTelemetry.Metrics;
using OpenTelemetry.Resources;
using OpenTelemetry.Trace;

namespace Bank.Infrastructure;

// Linked into the small service hosts; contains no business or database models.
public static class ServiceTelemetry
{
    public const string SourceName = "Bank.Operations";
    public static readonly ActivitySource Activities = new(SourceName);
    private static readonly Meter Meter = new("Bank.Service", "1.1.0");
    private static readonly Histogram<double> Duration = Meter.CreateHistogram<double>("bank.request.duration", "s");
    private static readonly Counter<long> Requests = Meter.CreateCounter<long>("bank.requests", "{request}");

    public static void AddBankTelemetry(this WebApplicationBuilder builder, string serviceName)
    {
        if (!builder.Configuration.GetValue<bool>("Telemetry:Enabled")) return;
        var endpoint = new Uri(builder.Configuration["OTEL_EXPORTER_OTLP_ENDPOINT"] ?? "http://localhost:4317");
        Meter.CreateObservableCounter("bank.process.cpu.time", () =>
        {
            using var process = Process.GetCurrentProcess();
            return process.TotalProcessorTime.TotalSeconds;
        }, "s");
        Meter.CreateObservableGauge("bank.process.memory", () =>
        {
            using var process = Process.GetCurrentProcess();
            return process.WorkingSet64;
        }, "By");
        builder.Services.AddOpenTelemetry()
            .ConfigureResource(resource => resource.AddService(serviceName, serviceVersion: "0.2.0")
                .AddAttributes(new Dictionary<string, object> { ["deployment.environment.name"] = "local-pilot" }))
            .WithTracing(tracing => tracing
                .SetSampler(new AlwaysOnSampler())
                .AddSource(SourceName, "Yarp.ReverseProxy")
                .AddAspNetCoreInstrumentation(options => options.Filter = context => context.Request.Path != "/health")
                .AddHttpClientInstrumentation()
                .AddOtlpExporter(options => { options.Endpoint = endpoint; options.Protocol = OtlpExportProtocol.Grpc; }))
            .WithMetrics(metrics => metrics
                .AddMeter("Bank.Service")
                // Duration is recorded in seconds; SDK defaults are too coarse
                // for this application's sub-second requests.
                .AddView("bank.request.duration", new ExplicitBucketHistogramConfiguration
                {
                    Boundaries = [0, 0.005, 0.01, 0.025, 0.05, 0.075, 0.1, 0.25, 0.5, 0.75, 1, 2.5, 5, 7.5, 10]
                })
                .AddAspNetCoreInstrumentation()
                .AddHttpClientInstrumentation()
                .AddRuntimeInstrumentation()
                .AddOtlpExporter((options, reader) =>
                {
                    options.Endpoint = endpoint;
                    options.Protocol = OtlpExportProtocol.Grpc;
                    reader.PeriodicExportingMetricReaderOptions.ExportIntervalMilliseconds = 5000;
                }));
    }

    public static void UseBankTelemetry(this WebApplication app)
    {
        if (!app.Configuration.GetValue<bool>("Telemetry:Enabled")) return;
        app.Use(async (context, next) =>
        {
            var start = Stopwatch.GetTimestamp();
            context.Response.OnStarting(() =>
            {
                if (Activity.Current is { } activity)
                    context.Response.Headers["X-Trace-Id"] = activity.TraceId.ToHexString();
                return Task.CompletedTask;
            });
            try { await next(context); }
            finally
            {
                // Templates prevent account IDs, raw URLs or experiment labels becoming features.
                var route = (context.GetEndpoint() as RouteEndpoint)?.RoutePattern.RawText ?? "unmatched";
                TagList tags = new() { { "http.request.method", context.Request.Method },
                    { "http.route", route }, { "http.response.status_code", context.Response.StatusCode } };
                Duration.Record(Stopwatch.GetElapsedTime(start).TotalSeconds, tags);
                Requests.Add(1, tags);
            }
        });
    }
}
