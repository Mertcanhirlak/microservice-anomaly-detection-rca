using Microsoft.AspNetCore.Mvc;
using Microsoft.AspNetCore.Authorization;
using Bank.Infrastructure;
using BankBackend.DTOs;
using BankBackend.Services;
using System.Threading.Tasks;

namespace BankBackend.Controllers
{
    /// <summary>
    /// Transfer Controller - Handles money transfers between accounts
    /// </summary>
    [Route("api/[controller]")]
    [ApiController]
    [Authorize]
    public class TransferController : ControllerBase
    {
        private readonly TransferService _transferService;
        private readonly IConfiguration _configuration;
        private readonly AccountActorLookup _actors;

        public TransferController(TransferService transferService, IConfiguration configuration, AccountActorLookup actors)
        {
            _transferService = transferService;
            _configuration = configuration;
            _actors = actors;
        }

        /// <summary>
        /// Execute money transfer between accounts
        /// </summary>
        [HttpPost("execute")]
        public async Task<IActionResult> ExecuteTransfer([FromBody] TransferDto request, CancellationToken cancellationToken)
        {
            if (_configuration.GetValue<bool>("Microservices:Enabled")) return NotFound();
            var actor = await _actors.FindAsync(User.ActorId(), cancellationToken);
            if (actor?.AktifMi != true) return Forbid();
            if (!OperationRequestHeaders.TryGetOptionalKey(Request.Headers, out var operationId))
                return BadRequest(new { error = "A GUID Idempotency-Key is required when the header is supplied." });
            var legacyPending = Request.Headers.ContainsKey("X-Transfer-Legacy-Pending");
            if (legacyPending && !operationId.HasValue)
                return BadRequest(new { error = "A GUID Idempotency-Key is required to look up a pending transfer." });
            if (operationId.HasValue) Response.Headers["Idempotency-Key"] = operationId.Value.ToString();

            var sonuc = await _transferService.ExecuteAsync(request, operationId, actor.MusteriId,
                actor.IsAdmin(), cancellationToken, receiptOnly: legacyPending);

            if (sonuc.Basarili)
            {
                return Ok(new { Message = sonuc.Mesaj, NewBalance = sonuc.YeniBakiye });
            }

            if (sonuc.StatusCode == StatusCodes.Status412PreconditionFailed)
                return StatusCode(sonuc.StatusCode, new { code = "transfer_receipt_unavailable", error = sonuc.Mesaj });
            return StatusCode(sonuc.StatusCode, new { Error = sonuc.Mesaj });
        }
    }
}
