using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;
using Microsoft.EntityFrameworkCore;
using Npgsql;
using Bank.Infrastructure;
using BankBackend.Interfaces;
using BankBackend.Models;
using BankBackend.Services;

namespace BankBackend.Controllers
{
    /// <summary>
    /// Account Management Controller
    /// Handles account operations including deposits, withdrawals, and balance queries
    /// </summary>
    [Route("api/[controller]")]
    [ApiController]
    [Microsoft.AspNetCore.Authorization.Authorize] // NOW REQUIRES TOKEN AUTHENTICATION
    public class HesaplarsController : ControllerBase
    {
        private readonly IHesapService _hesapService;
        private readonly AtmService _atmService;

        public HesaplarsController(IHesapService hesapService, AtmService atmService)
        {
            _hesapService = hesapService;
            _atmService = atmService;
        }

        /// <summary>
        /// Lists all accounts with customer details
        /// </summary>
        /// <returns>Account list with customer information</returns>
        [HttpGet]
        public async Task<ActionResult<IEnumerable<Hesaplar>>> GetHesaplars()
        {
            var hesaplar = await _hesapService.TumHesaplariGetirAsync();
            return Ok(hesaplar);
        }

        /// <summary>
        /// Get account by ID
        /// </summary>
        [HttpGet("{id}")]
        public async Task<ActionResult<Hesaplar>> GetHesaplar(int id)
        {
            var hesap = await _hesapService.IdIleHesapGetirAsync(id);

            if (hesap == null)
            {
                return NotFound();
            }

            return hesap;
        }

        /// <summary>
        /// Get all accounts for a specific customer
        /// </summary>
        [HttpGet("Musteri/{musteriId}")]
        public async Task<ActionResult<IEnumerable<Hesaplar>>> GetHesaplarByMusteri(int musteriId)
        {
            var musteriHesaplari = await _hesapService.MusteriHesaplariniGetirAsync(musteriId);

            if (musteriHesaplari == null || !musteriHesaplari.Any())
            {
                // Returning empty list is safer, won't cause client errors
                return Ok(new List<Hesaplar>());
            }

            return Ok(musteriHesaplari);
        }

        /// <summary>
        /// Get demand deposit accounts for a specific customer
        /// </summary>
        [HttpGet("Musteri/{musteriId}/Vadesiz")]
        public async Task<ActionResult<IEnumerable<Hesaplar>>> GetVadesizHesaplarByMusteri(int musteriId)
        {
            var vadesizHesaplar = await _hesapService.MusteriVadesizHesaplariniGetirAsync(musteriId);
            return Ok(vadesizHesaplar);
        }

        /// <summary>
        /// Update account information
        /// </summary>
        [HttpPut("{id}")]
        public async Task<IActionResult> PutHesaplar(int id, Hesaplar hesaplar)
        {
            if (id != hesaplar.HesapId)
            {
                return BadRequest();
            }

            try
            {
                var sonuc = await _hesapService.HesapGuncelleAsync(id, hesaplar);
                if (!sonuc) return NotFound();
            }
            catch (Bank.Infrastructure.DependencyException error)
            {
                return StatusCode(error.StatusCode, new { error = error.Message });
            }
            catch (DbUpdateException error) when (IsAccountNumberConflict(error))
            {
                return AccountNumberConflict();
            }

            return NoContent();
        }

        /// <summary>
        /// Create new account
        /// </summary>
        [HttpPost]
        public async Task<ActionResult<Hesaplar>> PostHesaplar(Hesaplar hesaplar)
        {
            if (hesaplar.HesapId != 0) return BadRequest(new { error = "Hesap kimliği sunucu tarafından oluşturulur." });
            try
            {
                var yeniHesap = await _hesapService.HesapOlusturAsync(new Hesaplar
                {
                    MusteriId = hesaplar.MusteriId,
                    HesapNo = hesaplar.HesapNo,
                    HesapTuru = hesaplar.HesapTuru,
                    Bakiye = hesaplar.Bakiye ?? 0,
                    AktifMi = hesaplar.AktifMi,
                    OlusturmaTarihi = hesaplar.OlusturmaTarihi
                });
                return CreatedAtAction("GetHesaplar", new { id = yeniHesap.HesapId }, yeniHesap);
            }
            catch (Bank.Infrastructure.DependencyException error)
            {
                return StatusCode(error.StatusCode, new { error = error.Message });
            }
            catch (DbUpdateException error) when (IsAccountNumberConflict(error))
            {
                return AccountNumberConflict();
            }
        }

        private static bool IsAccountNumberConflict(DbUpdateException error) =>
            error.InnerException is PostgresException
            {
                SqlState: PostgresErrorCodes.UniqueViolation,
                TableName: "hesaplar",
                ConstraintName: "hesaplar_hesap_no_key"
            };

        private ConflictObjectResult AccountNumberConflict() => Conflict(new
        {
            code = "account_number_conflict",
            error = "Bu hesap numarası zaten kullanılıyor."
        });

        /// <summary>
        /// Deposit money to account
        /// </summary>
        [HttpPost("ParaYatir")]
        public Task<IActionResult> ParaYatir(int hesapId, decimal miktar, CancellationToken cancellationToken) =>
            ExecuteAtmAsync(hesapId, miktar, false, cancellationToken);

        /// <summary>
        /// Withdraw money from account
        /// </summary>
        [HttpPost("ParaCek")]
        public Task<IActionResult> ParaCek(int hesapId, decimal miktar, CancellationToken cancellationToken) =>
            ExecuteAtmAsync(hesapId, miktar, true, cancellationToken);

        private async Task<IActionResult> ExecuteAtmAsync(int accountId, decimal amount, bool withdrawal, CancellationToken cancellationToken)
        {
            if (!OperationRequestHeaders.TryGetOptionalKey(Request.Headers, out var operationId))
                return BadRequest(new { error = "A GUID Idempotency-Key is required when the header is supplied." });

            var result = await _atmService.ExecuteAsync(accountId, amount, withdrawal, operationId, User.ActorId(), cancellationToken);
            return result.StatusCode switch
            {
                200 => Ok(new { Mesaj = withdrawal ? "Withdrawal successful." : "Deposit successful.", YeniBakiye = result.Balance }),
                400 => BadRequest(withdrawal ? "Withdrawal failed. Insufficient balance or account not found."
                    : "Deposit failed. Account not found or invalid amount."),
                409 => Conflict(new { error = "Aynı işlem anahtarı farklı içerikle kullanılamaz." }),
                _ => StatusCode(result.StatusCode)
            };
        }

        /// <summary>
        /// Delete account by ID
        /// </summary>
        [HttpDelete("{id}")]
        public async Task<IActionResult> DeleteHesaplar(int id)
        {
            var sonuc = await _hesapService.HesapSilAsync(id);
            if (!sonuc) return NotFound();

            return NoContent();
        }
    }
}
