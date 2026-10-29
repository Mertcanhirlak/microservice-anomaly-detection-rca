using Bank.Infrastructure;
using BankBackend.Data;
using BankBackend.Interfaces;
using BankBackend.Models;
using Microsoft.EntityFrameworkCore;

namespace BankBackend.Services;

// Reuses the original account model/API; customer data is an HTTP projection.
public sealed class SeparatedAccountService(BankDbContext database, ServiceDirectory directory) : IHesapService
{
    private async Task<List<Hesaplar>> EnrichAsync(List<Hesaplar> accounts)
    {
        var people = await directory.BatchAsync(accounts.Select(account => account.MusteriId));
        foreach (var account in accounts)
            if (people.TryGetValue(account.MusteriId, out var person))
                account.Musteri = new Musteriler { MusteriId = person.MusteriId, Ad = person.Ad, Soyad = person.Soyad,
                    Rol = person.Rol, TcKimlikNo = "", Sifre = null! };
        return accounts;
    }

    public async Task<IEnumerable<Hesaplar>> TumHesaplariGetirAsync() =>
        await EnrichAsync(await database.Hesaplars.AsNoTracking().OrderBy(account => account.HesapId).ToListAsync());

    public async Task<Hesaplar?> IdIleHesapGetirAsync(int id) =>
        (await EnrichAsync(await database.Hesaplars.AsNoTracking().Where(account => account.HesapId == id).ToListAsync())).SingleOrDefault();

    public async Task<IEnumerable<Hesaplar>> MusteriHesaplariniGetirAsync(int musteriId) =>
        await EnrichAsync(await database.Hesaplars.AsNoTracking().Where(account => account.MusteriId == musteriId).OrderBy(account => account.HesapId).ToListAsync());

    public async Task<IEnumerable<Hesaplar>> MusteriVadesizHesaplariniGetirAsync(int musteriId) =>
        await EnrichAsync(await database.Hesaplars.AsNoTracking().Where(account => account.MusteriId == musteriId &&
            (account.HesapTuru == "VADESIZ" || account.HesapTuru == null)).OrderBy(account => account.HesapId).ToListAsync());

    public async Task<Hesaplar> HesapOlusturAsync(Hesaplar account)
    {
        if ((await directory.FindAsync(account.MusteriId))?.AktifMi != true)
            throw new DependencyException(400, "Aktif müşteri bulunamadı.");
        if (account.HesapId != 0 || account.Bakiye < 0 || decimal.Round(account.Bakiye ?? 0, 2) != (account.Bakiye ?? 0))
            throw new DependencyException(400, "Hesap kimliği veya bakiye geçersiz.");
        account.HesapNo = string.IsNullOrWhiteSpace(account.HesapNo) ? "TR" + Guid.NewGuid().ToString("N")[..16] : account.HesapNo;
        if (account.HesapNo.Length > 20 || account.HesapTuru?.Length > 20) throw new DependencyException(400, "Hesap bilgileri çok uzun.");
        account.HesapTuru ??= "VADESIZ"; account.Bakiye ??= 0; account.AktifMi ??= true;
        account.OlusturmaTarihi = DateTime.UtcNow; account.Musteri = null;
        database.Hesaplars.Add(account);
        await database.SaveChangesAsync();
        return account;
    }

    public async Task<bool> HesapGuncelleAsync(int id, Hesaplar input)
    {
        await using var transaction = await database.Database.BeginTransactionAsync();
        var account = await LockedAsync(id);
        if (account is null || id != input.HesapId) return false;
        if (account.MusteriId != input.MusteriId || account.Bakiye != input.Bakiye)
            throw new DependencyException(409, "Hesap sahibi ve bakiye bu uçtan değiştirilemez. Para yatırma/çekme işlemini kullanın.");
        if (input.HesapTuru?.Length > 20) throw new DependencyException(400, "Hesap türü geçersiz.");
        account.HesapTuru = input.HesapTuru ?? account.HesapTuru;
        account.AktifMi = input.AktifMi ?? account.AktifMi;
        await database.SaveChangesAsync(); await transaction.CommitAsync(); return true;
    }

    public async Task<bool> HesapSilAsync(int id)
    {
        await using var transaction = await database.Database.BeginTransactionAsync();
        var account = await LockedAsync(id);
        if (account is null) return false;
        if (account.Bakiye.GetValueOrDefault() != 0) throw new DependencyException(409, "Bakiyesi sıfır olmayan hesap kapatılamaz.");
        account.AktifMi = false;
        await database.SaveChangesAsync(); await transaction.CommitAsync(); return true;
    }

    private async Task<Hesaplar?> LockedAsync(int id) => (await database.Hesaplars
        .FromSqlInterpolated($"SELECT * FROM hesaplar WHERE hesap_id={id} FOR UPDATE").ToListAsync()).SingleOrDefault();

    public Task<bool> ParaYatirAsync(int hesapId, decimal miktar) => AtmAsync(hesapId, miktar, false);
    public Task<bool> ParaCekAsync(int hesapId, decimal miktar) => AtmAsync(hesapId, miktar, true);

    private async Task<bool> AtmAsync(int id, decimal amount, bool withdrawal)
    {
        if (amount <= 0 || decimal.Round(amount, 2) != amount) return false;
        await using var transaction = await database.Database.BeginTransactionAsync();
        var account = await LockedAsync(id);
        if (account is null || account.AktifMi != true || account.Bakiye is null || (withdrawal && account.Bakiye < amount)) return false;
        account.Bakiye += withdrawal ? -amount : amount;
        database.IslemHareketleris.Add(new IslemHareketleri { GonderenHesapId = withdrawal ? id : null,
            AliciHesapId = withdrawal ? null : id, Miktar = amount, IslemTarihi = DateTime.UtcNow,
            Aciklama = withdrawal ? "ATM Para Çekme" : "ATM Para Yatırma" });
        await database.SaveChangesAsync(); await transaction.CommitAsync(); return true;
    }
}
