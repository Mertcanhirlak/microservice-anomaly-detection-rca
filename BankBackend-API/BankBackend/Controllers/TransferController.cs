using Microsoft.AspNetCore.Mvc;
using BankBackend.DTOs;
using BankBackend.Interfaces;
using System.Threading.Tasks;

namespace BankBackend.Controllers
{
    /// <summary>
    /// Transfer Controller - Handles money transfers between accounts
    /// </summary>
    [Route("api/[controller]")]
    [ApiController]
    public class TransferController : ControllerBase
    {
        private readonly ITransferService _transferService;
        private readonly IConfiguration _configuration;

        public TransferController(ITransferService transferService, IConfiguration configuration)
        {
            _transferService = transferService;
            _configuration = configuration;
        }

        /// <summary>
        /// Execute money transfer between accounts
        /// </summary>
        [HttpPost("execute")]
        public async Task<IActionResult> ExecuteTransfer([FromBody] TransferDto request)
        {
            if (_configuration.GetValue<bool>("Microservices:Enabled")) return NotFound();
            var sonuc = await _transferService.ParaTransferiYapAsync(request);

            if (sonuc.Basarili)
            {
                return Ok(new { Message = sonuc.Mesaj, NewBalance = sonuc.YeniBakiye });
            }

            return BadRequest(new { Error = sonuc.Mesaj });
        }
    }
}
