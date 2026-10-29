using System.Security.Claims;
using BankBackend.DTOs;
using BankBackend.Services;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

namespace BankBackend.Controllers;

[ApiController]
[Authorize]
[ApiExplorerSettings(IgnoreApi = true)]
public sealed class InternalTransfersController(TransferService transfers, IConfiguration configuration, IServiceProvider services) : ControllerBase
{
    [HttpPost("/internal/transfers/execute")]
    public async Task<IActionResult> Execute(TransferDto request, CancellationToken cancellationToken)
    {
        if (!configuration.GetValue<bool>("Microservices:Enabled")) return NotFound();
        if (!Guid.TryParse(Request.Headers["Idempotency-Key"], out var key) || key == Guid.Empty)
            return BadRequest(new { error = "A GUID Idempotency-Key is required." });
        if (!int.TryParse(User.FindFirstValue(ClaimTypes.NameIdentifier), out var customerId)) return Forbid();
        var isAdmin = User.IsInRole("ADMIN") || User.IsInRole("PATRON");
        if (configuration.GetValue<bool>("Microservices:SeparatedData"))
        {
            var actor = await services.GetRequiredService<Bank.Infrastructure.ServiceDirectory>().FindAsync(customerId, cancellationToken);
            if (actor?.AktifMi != true) return StatusCode(403);
            isAdmin = Bank.Infrastructure.ServiceCalls.IsAdmin(actor);
        }
        var result = await transfers.ExecuteAsync(request, key, customerId, isAdmin, cancellationToken);
        return StatusCode(result.StatusCode, result.Basarili
            ? (object)new { message = result.Mesaj, newBalance = result.YeniBakiye }
            : new { error = result.Mesaj });
    }
}
