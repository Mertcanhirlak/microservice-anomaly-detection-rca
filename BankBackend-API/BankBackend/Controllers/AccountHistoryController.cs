using Bank.Infrastructure;
using BankBackend.Data;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.EntityFrameworkCore;

namespace BankBackend.Controllers;

[ApiController, Authorize, Route("api/IslemHareketleri")]
public sealed class AccountHistoryController(BankDbContext database, ServiceDirectory directory) : ControllerBase
{
    [HttpGet("Musteri/{musteriId:int}")]
    public async Task<IActionResult> History(int musteriId, CancellationToken ct)
    {
        var accountIds = await database.Hesaplars.Where(account => account.MusteriId == musteriId).Select(account => account.HesapId).ToListAsync(ct);
        var rows = await database.IslemHareketleris.AsNoTracking()
            .Include(movement => movement.GonderenHesap).Include(movement => movement.AliciHesap)
            .Where(movement => (movement.GonderenHesapId.HasValue && accountIds.Contains(movement.GonderenHesapId.Value)) ||
                (movement.AliciHesapId.HasValue && accountIds.Contains(movement.AliciHesapId.Value)))
            .OrderByDescending(movement => movement.IslemTarihi).ThenByDescending(movement => movement.IslemId).Take(20).ToListAsync(ct);
        var owners = await directory.BatchAsync(rows.SelectMany(movement => new[] { movement.GonderenHesap, movement.AliciHesap })
            .Where(account => account is not null).Select(account => account!.MusteriId), ct);
        return Ok(rows.Select(movement =>
        {
            var outgoing = movement.GonderenHesapId.HasValue && accountIds.Contains(movement.GonderenHesapId.Value);
            var other = outgoing ? movement.AliciHesap : movement.GonderenHesap;
            var prefix = outgoing ? "Sent to" : "Received from";
            var description = other is not null && owners.TryGetValue(other.MusteriId, out var person)
                ? $"{prefix} {person.Ad} {person.Soyad} ({other.HesapNo})" : outgoing ? "ATM Withdrawal" : "ATM Deposit";
            if (!string.IsNullOrEmpty(movement.Aciklama) && movement.Aciklama != "Para Transferi") description += $" ({movement.Aciklama})";
            return new { movement.IslemId, tarih = movement.IslemTarihi.HasValue ? DateTime.SpecifyKind(movement.IslemTarihi.Value, DateTimeKind.Utc) : (DateTime?)null,
                movement.Miktar, aciklama = description, gonderenId = movement.GonderenHesapId, aliciId = movement.AliciHesapId };
        }));
    }

    [HttpGet("GunlukIslemHacmi")]
    public async Task<IActionResult> Volume(CancellationToken ct) => Ok(await database.IslemHareketleris
        .Where(movement => movement.IslemTarihi >= DateTime.UtcNow.AddDays(-7)).GroupBy(movement => movement.IslemTarihi!.Value.Date)
        .Select(group => new { tarih = group.Key, islemSayisi = group.Count() }).OrderBy(row => row.tarih).ToListAsync(ct));
}

[ApiController, ApiExplorerSettings(IgnoreApi = true)]
public sealed class AccountSummaryController(BankDbContext database) : ControllerBase
{
    [HttpGet("/internal/accounts/summary")]
    public async Task<IActionResult> Summary(CancellationToken ct) => Ok(new AccountSummary(await database.Hesaplars.CountAsync(ct),
        await database.Hesaplars.SumAsync(account => account.Bakiye, ct) ?? 0, await database.IslemHareketleris.CountAsync(ct)));
}
