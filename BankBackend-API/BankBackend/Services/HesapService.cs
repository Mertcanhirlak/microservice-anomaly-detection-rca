using Bank.Infrastructure;
using BankBackend.Data;
using BankBackend.Interfaces;
using BankBackend.Models;
using Microsoft.EntityFrameworkCore;
using System.Text;

namespace BankBackend.Services
{
    public class HesapService : IHesapService
    {
        private readonly BankDbContext _context;

        public HesapService(BankDbContext context)
        {
            _context = context;
        }

        public async Task<IEnumerable<Hesaplar>> TumHesaplariGetirAsync()
        {
            return await ReadAccountsAsync(_context.Hesaplars);
        }

        public async Task<Hesaplar?> IdIleHesapGetirAsync(int id)
        {
            return (await ReadAccountsAsync(_context.Hesaplars.Where(h => h.HesapId == id))).SingleOrDefault();
        }

        public async Task<IEnumerable<Hesaplar>> MusteriHesaplariniGetirAsync(int musteriId)
        {
            return await ReadAccountsAsync(_context.Hesaplars.Where(h => h.MusteriId == musteriId)
                .OrderBy(h => h.HesapId));
        }

        public async Task<IEnumerable<Hesaplar>> MusteriVadesizHesaplariniGetirAsync(int musteriId)
        {
            // "VADESIZ" veya null olanları getir (geriye dönük uyumluluk için null kontrolü)
            return await ReadAccountsAsync(_context.Hesaplars
                .Where(h => h.MusteriId == musteriId && (h.HesapTuru == "VADESIZ" || h.HesapTuru == null))
                .OrderBy(h => h.HesapId));
        }

        private static async Task<List<Hesaplar>> ReadAccountsAsync(IQueryable<Hesaplar> query)
        {
            var accounts = await query.AsNoTracking().Include(account => account.Musteri).ToListAsync();
            foreach (var account in accounts)
            {
                if (account.Musteri is { } customer)
                {
                    customer.Sifre = null!;
                    customer.TcKimlikNo = "";
                }
            }
            return accounts;
        }

        public async Task<Hesaplar> HesapOlusturAsync(Hesaplar hesap)
        {
            // 1. Otomatik Hesap No Üretimi (TR + 10 Hane Random)
            if (string.IsNullOrEmpty(hesap.HesapNo))
            {
                hesap.HesapNo = HesapNoUret();
            }

            // 2. Varsayılan Değerler
            if (hesap.OlusturmaTarihi == null) hesap.OlusturmaTarihi = DateTime.UtcNow;
            if (hesap.AktifMi == null) hesap.AktifMi = true;
            if (string.IsNullOrEmpty(hesap.HesapTuru)) hesap.HesapTuru = "VADESIZ";

            // 3. Ekleme
            _context.Hesaplars.Add(hesap);
            await _context.SaveChangesAsync();

            return hesap;
        }

        public async Task<bool> HesapGuncelleAsync(int id, Hesaplar hesap)
        {
            if (id != hesap.HesapId) return false;

            await using var transaction = await _context.Database.BeginTransactionAsync();
            var existing = (await _context.Hesaplars
                .FromSqlInterpolated($"SELECT * FROM hesaplar WHERE hesap_id = {id} FOR UPDATE")
                .ToListAsync()).SingleOrDefault();
            if (existing is null) return false;
            if (existing.MusteriId != hesap.MusteriId || existing.Bakiye != hesap.Bakiye)
                throw new DependencyException(409, "Hesap sahibi ve bakiye bu uçtan değiştirilemez.");

            existing.HesapNo = hesap.HesapNo;
            existing.HesapTuru = hesap.HesapTuru;
            existing.AktifMi = hesap.AktifMi;
            existing.OlusturmaTarihi = hesap.OlusturmaTarihi;
            await _context.SaveChangesAsync();
            await transaction.CommitAsync();
            return true;
        }

        public async Task<bool> HesapSilAsync(int id)
        {
            var hesap = await _context.Hesaplars.FindAsync(id);
            if (hesap == null) return false;

            // İlişkili kayıtları temizle (IslemHareketleri ve RiskMasasi)
            var iliskiliIslemler = await _context.IslemHareketleris
                .Where(i => i.GonderenHesapId == id || i.AliciHesapId == id)
                .ToListAsync();

            foreach (var islem in iliskiliIslemler)
            {
                if (islem.GonderenHesapId == id) islem.GonderenHesapId = null;
                if (islem.AliciHesapId == id) islem.AliciHesapId = null;
            }

            var riskKayitlari = await _context.RiskMasasis
                .Where(r => r.HesapId == id)
                .ToListAsync();

            foreach (var risk in riskKayitlari)
            {
                risk.HesapId = null;
            }

            _context.Hesaplars.Remove(hesap);
            await _context.SaveChangesAsync();
            return true;
        }

        private string HesapNoUret()
        {
            var random = new Random();
            var sb = new StringBuilder("TR");
            for (int i = 0; i < 10; i++)
            {
                sb.Append(random.Next(0, 10));
            }
            return sb.ToString();
        }
    }
}
