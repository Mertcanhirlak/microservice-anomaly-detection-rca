using BankBackend.Controllers;
using BankBackend.Data;
using BankBackend.Models;
using Microsoft.AspNetCore.Mvc;
using Microsoft.AspNetCore.Mvc.ApplicationParts;
using Microsoft.AspNetCore.Mvc.Controllers;
using Microsoft.AspNetCore.Mvc.Filters;
using Microsoft.EntityFrameworkCore;

namespace Bank.Infrastructure;

public sealed class BankControllerBoundary(bool separated) : IApplicationFeatureProvider<ControllerFeature>
{
    public void PopulateFeature(IEnumerable<ApplicationPart> parts, ControllerFeature feature)
    {
        Type[] hidden = separated
            ? [typeof(AuthController), typeof(MusterilersController), typeof(RiskMasasiController), typeof(IslemHareketleriController)]
            : [typeof(AccountHistoryController), typeof(AccountSummaryController)];
        foreach (var controller in feature.Controllers.Where(controller => hidden.Contains(controller.AsType())).ToList())
            feature.Controllers.Remove(controller);
    }
}

public sealed class AccountAccessFilter(ServiceDirectory directory, BankDbContext database) : IAsyncActionFilter
{
    public async Task OnActionExecutionAsync(ActionExecutingContext context, ActionExecutionDelegate next)
    {
        var controller = ((ControllerActionDescriptor)context.ActionDescriptor).ControllerName;
        if (controller is not ("Hesaplars" or "AccountHistory" or "Ai")) { await next(); return; }
        var http = context.HttpContext;
        if (http.User.Identity?.IsAuthenticated != true) { context.Result = new UnauthorizedResult(); return; }
        var actor = await directory.FindAsync(http.User.ActorId(), http.RequestAborted);
        if (actor?.AktifMi != true) { context.Result = new StatusCodeResult(403); return; }
        if (actor.IsAdmin()) { await next(); return; }
        var allowed = true;
        if (controller == "Hesaplars")
        {
            var method = http.Request.Method;
            if (method is "PUT" or "DELETE") allowed = false;
            else if (context.ActionArguments.TryGetValue("hesaplar", out var body) && body is Hesaplar account)
                allowed = account.MusteriId == actor.MusteriId && account.Bakiye.GetValueOrDefault() == 0;
            else if (context.ActionArguments.TryGetValue("musteriId", out var owner)) allowed = (int)owner! == actor.MusteriId;
            else
            {
                var accountId = context.ActionArguments.TryGetValue("id", out var id) ? (int)id! :
                    context.ActionArguments.TryGetValue("hesapId", out var atmId) ? (int)atmId! : 0;
                allowed = await database.Hesaplars.AnyAsync(account => account.HesapId == accountId && account.MusteriId == actor.MusteriId, http.RequestAborted);
            }
        }
        else if (controller == "AccountHistory")
            allowed = context.ActionArguments.TryGetValue("musteriId", out var owner) && (int)owner! == actor.MusteriId;
        else if (controller == "Ai")
        {
            var request = context.ActionArguments.Values.FirstOrDefault();
            var owner = request?.GetType().GetProperty("MusteriId")?.GetValue(request);
            allowed = owner is int id && id == actor.MusteriId;
        }
        if (!allowed) { context.Result = new StatusCodeResult(403); return; }
        await next();
    }
}
