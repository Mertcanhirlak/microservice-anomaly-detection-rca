using BankBackend.Controllers;
using BankBackend.Data;
using BankBackend.DTOs;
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

public sealed class AccountActorLookup(BankDbContext database, ServiceDirectory? directory)
{
    public async Task<CustomerSummary?> FindAsync(int actorId, CancellationToken cancellationToken)
    {
        if (actorId <= 0) return null;
        if (directory is not null) return await directory.FindAsync(actorId, cancellationToken);

        return await database.Musterilers
            .Where(customer => customer.MusteriId == actorId)
            .Select(customer => new CustomerSummary(customer.MusteriId, customer.Ad, customer.Soyad,
                customer.Rol ?? "MUSTERI", true))
            .SingleOrDefaultAsync(cancellationToken);
    }
}

public sealed class AccountAccessFilter(AccountActorLookup actors, BankDbContext database) : IAsyncActionFilter
{
    public async Task OnActionExecutionAsync(ActionExecutingContext context, ActionExecutionDelegate next)
    {
        var action = (ControllerActionDescriptor)context.ActionDescriptor;
        var controller = action.ControllerTypeInfo.Name;
        if (controller is not (nameof(HesaplarsController) or nameof(AccountHistoryController) or
            nameof(IslemHareketleriController) or nameof(AiController) or nameof(MusterilersController) or nameof(RiskMasasiController)))
        {
            await next();
            return;
        }

        var http = context.HttpContext;
        if (http.User.Identity?.IsAuthenticated != true) { context.Result = new UnauthorizedResult(); return; }
        var actor = await actors.FindAsync(http.User.ActorId(), http.RequestAborted);
        if (actor?.AktifMi != true) { context.Result = new StatusCodeResult(403); return; }

        var admin = actor.IsAdmin();
        var args = context.ActionArguments;
        var allowed = (controller, action.MethodInfo.Name) switch
        {
            (nameof(MusterilersController) or nameof(RiskMasasiController), _) => admin,
            (nameof(HesaplarsController), nameof(HesaplarsController.GetHesaplars) or
                nameof(HesaplarsController.PutHesaplar) or nameof(HesaplarsController.DeleteHesaplar)) => admin,
            (nameof(AccountHistoryController), nameof(AccountHistoryController.Volume)) => admin,
            (nameof(IslemHareketleriController), nameof(IslemHareketleriController.GetGunlukIslemHacmi)) => admin,
            (nameof(HesaplarsController), nameof(HesaplarsController.GetHesaplarByMusteri) or nameof(HesaplarsController.GetVadesizHesaplarByMusteri)) or
            (nameof(AccountHistoryController), nameof(AccountHistoryController.History)) or
            (nameof(IslemHareketleriController), nameof(IslemHareketleriController.GetSonIslemler)) =>
                admin || (args.TryGetValue("musteriId", out var owner) && owner is int ownerId && ownerId == actor.MusteriId),
            (nameof(HesaplarsController), nameof(HesaplarsController.GetHesaplar)) =>
                admin || await OwnsAccountAsync(context, "id", actor.MusteriId),
            (nameof(HesaplarsController), nameof(HesaplarsController.ParaYatir) or nameof(HesaplarsController.ParaCek)) =>
                admin || await OwnsAccountAsync(context, "hesapId", actor.MusteriId),
            (nameof(HesaplarsController), nameof(HesaplarsController.PostHesaplar)) =>
                admin || (args.TryGetValue("hesaplar", out var body) && body is Hesaplar account &&
                    account.MusteriId == actor.MusteriId && account.Bakiye.GetValueOrDefault() == 0),
            (nameof(AiController), nameof(AiController.GetFinancialAdvice)) =>
                admin || (args.TryGetValue("request", out var analysis) && analysis is AiAnalysisRequestDto request && request.MusteriId == actor.MusteriId),
            (nameof(AiController), nameof(AiController.Chat)) =>
                admin || (args.TryGetValue("request", out var chat) && chat is AiChatRequestDto request && request.MusteriId == actor.MusteriId),
            _ => false
        };
        if (!allowed) { context.Result = new StatusCodeResult(403); return; }
        await next();
    }

    private async Task<bool> OwnsAccountAsync(ActionExecutingContext context, string parameter, int ownerId) =>
        context.ActionArguments.TryGetValue(parameter, out var value) && value is int accountId && accountId > 0 &&
        await database.Hesaplars.AnyAsync(account => account.HesapId == accountId && account.MusteriId == ownerId,
            context.HttpContext.RequestAborted);
}
